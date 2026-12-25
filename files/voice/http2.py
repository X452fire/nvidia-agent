"""A small gRPC client on the standard library. NVIDIA's speech services only speak gRPC, and the app adds no packages.

One connection carries many calls. A reader thread hands incoming data to the calls; all TLS work happens under one lock."""
import logging, queue, socket, ssl, struct, threading, time

log = logging.getLogger('room')
MAX_FRAME, WINDOW = 16384, 1 << 20
DATA, HEADERS, RST, SETTINGS, PING, GOAWAY, WINDOW_UPDATE, CONTINUATION = 0, 1, 3, 4, 6, 7, 8, 9
MAX_MESSAGE = 16 << 20  # a longer answer is refused

# RFC 7541: the static header table, and the length of each Huffman code (the codes follow from the lengths)
STATIC = [tuple((e.split('=', 1) + [''])[:2]) for e in (
    ':authority|:method=GET|:method=POST|:path=/|:path=/index.html|:scheme=http|:scheme=https|:status=200|:status=204|:status=206|:status=304|'
    ':status=400|:status=404|:status=500|accept-charset|accept-encoding=gzip, deflate|accept-language|accept-ranges|accept|'
    'access-control-allow-origin|age|allow|authorization|cache-control|content-disposition|content-encoding|content-language|content-length|'
    'content-location|content-range|content-type|cookie|date|etag|expect|expires|from|host|if-match|if-modified-since|if-none-match|if-range|'
    'if-unmodified-since|last-modified|link|location|max-forwards|proxy-authenticate|proxy-authorization|range|referer|refresh|retry-after|'
    'server|set-cookie|strict-transport-security|transfer-encoding|user-agent|vary|via|www-authenticate').split('|')]
LENGTHS = ('ISXXXXXXXTZXXZXXXXXXXXZXXXXXXXXXBFFHIBDGFFDGDBBBAAABBBBBBBCDKBHFIBCCCCCCCCCCCCCCCCCCCCCCDCDIOIJBKABABABBBACCBBBABCBAABCCCCCKGJIXPRPPRRRSRSSSSSTSTTRSTSSSSQRSRSSTRQPRRSSQSRRTQRSSQQRQSRSSPRRRSRRSVVPORSRUVVVWWVTUOQVWWVWTQQVVXWWWPTPQRQQSRRUUTTVSVWVVWWWWWXWWWWWVZ')


def _codes():
    out, code, last = {}, 0, 0
    for size, sym in sorted((ord(c) - 60, i) for i, c in enumerate(LENGTHS)):
        code <<= size - last
        out[size, code], last, code = sym, size, code + 1
    return out

CODES = _codes()


class LinkError(Exception):
    """The call did not work. status is the gRPC status, or 0 if there was none."""
    def __init__(self, text, status=0):
        super().__init__(text)
        self.status = status


def huffman(raw):
    out, code, size = bytearray(), 0, 0
    for byte in raw:
        for i in range(7, -1, -1):
            code, size = code << 1 | byte >> i & 1, size + 1
            sym = CODES.get((size, code))
            if sym is not None:
                if sym == 256: raise ValueError('bad header text')
                out.append(sym)
                code = size = 0
            elif size > 30: raise ValueError('bad header text')
    return bytes(out)


class Headers:
    """Reads the headers of answers (HPACK)."""
    def __init__(self): self.table, self.room = [], 4096

    @staticmethod
    def number(b, i, bits):
        top = (1 << bits) - 1
        n, i, shift = b[i] & top, i + 1, 0
        if n < top: return n, i
        while True:
            n, more, i = n + ((b[i] & 127) << shift), b[i] & 128, i + 1
            if not more: return n, i
            shift += 7
            if shift > 28: raise ValueError('bad header number')

    def text(self, b, i):
        packed = b[i] & 128
        n, i = self.number(b, i, 7)
        if i + n > len(b): raise ValueError('header cut off')
        raw = b[i:i + n]
        return (huffman(raw) if packed else bytes(raw)).decode('utf-8', 'replace'), i + n

    def entry(self, n):
        if 1 <= n <= 61: return STATIC[n - 1]
        return self.table[n - 62]

    def shrink(self):
        while self.table and sum(len(k) + len(v) + 32 for k, v in self.table) > self.room: self.table.pop()

    def read(self, b):
        out, i = [], 0
        while i < len(b):
            c = b[i]
            if c & 128:
                n, i = self.number(b, i, 7)
                out.append(self.entry(n))
            elif c & 224 == 32:
                self.room, i = self.number(b, i, 5)
                self.shrink()
            else:
                n, i = self.number(b, i, 6 if c & 64 else 4)
                if n: name = self.entry(n)[0]
                else: name, i = self.text(b, i)
                value, i = self.text(b, i)
                out.append((name, value))
                if c & 64:
                    self.table.insert(0, (name, value))
                    self.shrink()
        return dict(out)


def pack_headers(pairs):
    """Request headers, never indexed, so that the key is not kept in any table."""
    out = bytearray()
    def text(s):
        raw, n = s.encode(), len(s.encode())
        if n < 127: out.append(n)
        else:
            out.append(127)
            n -= 127
            while n > 127:
                out.append(n & 127 | 128)
                n >>= 7
            out.append(n)
        out.extend(raw)
    for k, v in pairs:
        out.append(16)
        text(k)
        text(v)
    return bytes(out)


class Call:
    """One call. send() messages, done() when there are no more, then iterate over the answers. cancel() ends it at once."""
    def __init__(self, link, sid):
        self.link, self.sid, self.window = link, sid, link.first_window
        self.answers, self.buf, self.status, self.over, self.closed = queue.Queue(), bytearray(), None, False, False

    def send(self, message): self.link.data(self, b'\0' + struct.pack('>I', len(message)) + message, False)

    def done(self):
        if not self.closed: self.link.data(self, b'', True)
        self.closed = True

    def cancel(self):
        if not self.over: self.link.reset(self)
        self.finish(LinkError('cancelled', 1))

    def finish(self, error=None):
        if self.over: return
        self.over = True
        self.link.forget(self)
        self.answers.put(error)

    def feed(self, data):
        self.buf += data
        while len(self.buf) >= 5:
            packed, n = struct.unpack('>BI', self.buf[:5])
            if packed or n > MAX_MESSAGE: return self.finish(LinkError('NVIDIA sent an answer that could not be read'))
            if len(self.buf) < 5 + n: return
            self.answers.put(bytes(self.buf[5:5 + n]))
            del self.buf[:5 + n]

    def head(self, h, last):
        if 'grpc-status' in h:
            code = int(h['grpc-status']) if h['grpc-status'].isdigit() else 2
            self.finish(LinkError(h.get('grpc-message', '')[:200] or 'status %d' % code, code) if code else None)
        elif h.get(':status', '200') != '200': self.finish(LinkError('HTTP %s' % h[':status'][:3]))
        elif last: self.finish()

    def next(self, timeout):
        """The next answer, or None at the end. Raises LinkError when the call failed or nothing came in time."""
        try: got = self.answers.get(timeout=timeout)
        except queue.Empty:
            self.cancel()
            raise LinkError('no answer in time', 4) from None
        if got is None or isinstance(got, Exception): self.answers.put(got)  # stays the last word
        if isinstance(got, Exception): raise got
        return got


class Link:
    """A connection to host:port. secure=False is only for the stand-in in the tests."""
    def __init__(self, host, port=443, secure=True, timeout=10):
        self.host, self.lock, self.ready = host, threading.RLock(), threading.Condition()
        self.out = threading.Lock()  # keeps frames in the order in which they were encrypted
        self.calls, self.next_id, self.dead, self.window, self.first_window, self.frame = {}, 1, None, 65535, 65535, MAX_FRAME
        self.used = time.monotonic()
        try:
            self.sock = socket.create_connection((host, port), timeout)
            self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.tls = None
            if secure:
                ctx = ssl.create_default_context()
                ctx.set_alpn_protocols(['h2'])
                self.inb, self.outb = ssl.MemoryBIO(), ssl.MemoryBIO()
                self.tls = ctx.wrap_bio(self.inb, self.outb, server_hostname=host)
                self._shake()
            self._write(b'PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n' + self._frame(SETTINGS, 0, 0, struct.pack('>HIHIHI', 1, 0, 2, 0, 4, WINDOW)) +
                        self._frame(WINDOW_UPDATE, 0, 0, struct.pack('>I', WINDOW)))
            self.sock.settimeout(None)
        except (OSError, ssl.SSLError) as e:
            if hasattr(self, 'sock'): self.sock.close()
            raise LinkError('no connection to NVIDIA (%s)' % type(e).__name__) from e
        threading.Thread(target=self._read, daemon=True).start()

    def _shake(self):
        while True:
            try:
                self.tls.do_handshake()
                self.sock.sendall(self.outb.read())
                break
            except ssl.SSLWantReadError:
                self.sock.sendall(self.outb.read())
                got = self.sock.recv(65536)
                if not got: raise OSError('closed during the handshake')
                self.inb.write(got)
        if self.tls.selected_alpn_protocol() != 'h2': raise OSError('no HTTP/2')

    @staticmethod
    def _frame(kind, flags, sid, body=b''): return struct.pack('>I', len(body))[1:] + bytes((kind, flags)) + struct.pack('>I', sid) + body

    def _write(self, raw):
        with self.out:
            if self.tls:
                with self.lock:
                    self.tls.write(raw)
                    raw = self.outb.read()
            self.sock.sendall(raw)

    def _safe_write(self, raw):
        if self.dead: raise self.dead
        try: self._write(raw)
        except (OSError, ssl.SSLError) as e:
            self.kill(LinkError('the connection to NVIDIA broke'))
            raise self.dead from e

    def call(self, path, meta):
        with self.ready:
            if self.dead: raise self.dead
            c = Call(self, self.next_id)
            self.next_id += 2
            self.calls[c.sid] = c
            self.used = time.monotonic()
            # sent inside the lock: call numbers must arrive in rising order
            self._safe_write(self._frame(HEADERS, 4, c.sid, pack_headers(
                [(':method', 'POST'), (':scheme', 'https' if self.tls else 'http'), (':path', path), (':authority', self.host),
                 ('te', 'trailers'), ('content-type', 'application/grpc'), ('user-agent', 'grpc-python-lite/1.0')] + list(meta))))
        return c

    def data(self, c, raw, last):
        at = 0
        while True:
            with self.ready:
                while at < len(raw) and not (self.dead or c.over) and min(self.window, c.window) <= 0:
                    if not self.ready.wait(10): raise LinkError('NVIDIA stopped taking data', 4)
                if self.dead: raise self.dead
                if c.over: return  # the answer or an error is already waiting
                n = min(len(raw) - at, self.window, c.window, self.frame) if at < len(raw) else 0
                self.window -= n
                c.window -= n
            end = at + n >= len(raw)
            self._safe_write(self._frame(DATA, 1 if last and end else 0, c.sid, raw[at:at + n]))
            at += n
            if end: return

    def reset(self, c):
        try: self._safe_write(self._frame(RST, 0, c.sid, struct.pack('>I', 8)))
        except LinkError: pass  # the connection is gone, and so is the call

    def forget(self, c):
        with self.ready:
            self.calls.pop(c.sid, None)
            self.ready.notify_all()

    def kill(self, error):
        with self.ready:
            if self.dead: return
            self.dead, calls = error, list(self.calls.values())
            self.ready.notify_all()
        for c in calls: c.finish(error)
        try: self.sock.close()
        except OSError: pass

    def close(self):
        try: self.sock.shutdown(socket.SHUT_RDWR)  # wakes the reader
        except OSError: pass
        self.kill(LinkError('closed', 1))

    def _more(self):
        """The next piece of plain data from the connection."""
        while True:
            if self.tls:
                with self.lock:
                    try:
                        got = self.tls.read(65536)
                        if got: return got
                        raise OSError('closed')
                    except ssl.SSLWantReadError: pass
            raw = self.sock.recv(65536)
            if not raw: raise OSError('closed')
            if not self.tls: return raw
            self.inb.write(raw)

    def _read(self):
        buf, head, block = bytearray(), Headers(), None
        try:
            while True:
                while len(buf) < 9 or len(buf) < 9 + int.from_bytes(buf[:3], 'big'): buf += self._more()
                n, kind, flags, sid = int.from_bytes(buf[:3], 'big'), buf[3], buf[4], int.from_bytes(buf[5:9], 'big') & 0x7fffffff
                if n > MAX_FRAME: raise ValueError('frame too long')
                body = bytes(buf[9:9 + n])
                del buf[:9 + n]
                with self.ready: c = self.calls.get(sid)
                if kind in (DATA, HEADERS) and flags & 8: body = body[1:len(body) - body[0]]
                if kind == DATA:
                    if n: self._write(self._frame(WINDOW_UPDATE, 0, 0, struct.pack('>I', n)) + (self._frame(WINDOW_UPDATE, 0, sid, struct.pack('>I', n)) if c and not flags & 1 else b''))
                    if c:
                        c.feed(body)
                        if flags & 1: c.finish()
                elif kind in (HEADERS, CONTINUATION):
                    if kind == HEADERS: block = (bytearray(body[5:] if flags & 32 else body), flags & 1)
                    else: block[0].extend(body)
                    if len(block[0]) > 65536: raise ValueError('headers too long')
                    if flags & 4:
                        h = head.read(bytes(block[0]))
                        if c: c.head(h, block[1])
                elif kind == RST and c: c.finish(LinkError('NVIDIA ended the call'))
                elif kind == SETTINGS and not flags & 1:
                    with self.ready:
                        for i in range(0, len(body) - 5, 6):
                            k, v = struct.unpack('>HI', body[i:i + 6])
                            if k == 4:
                                for x in self.calls.values(): x.window += v - self.first_window
                                self.first_window = v
                            elif k == 5: self.frame = min(v, MAX_FRAME)
                        self.ready.notify_all()
                    self._write(self._frame(SETTINGS, 1, 0))
                elif kind == PING and not flags & 1: self._write(self._frame(PING, 1, 0, body))
                elif kind == WINDOW_UPDATE:
                    with self.ready:
                        add = int.from_bytes(body, 'big') & 0x7fffffff
                        if not sid: self.window += add
                        elif c: c.window += add
                        self.ready.notify_all()
                elif kind == GOAWAY: raise OSError('NVIDIA closed the connection')
        except (OSError, ssl.SSLError, ValueError, IndexError, TypeError) as e:
            if not self.dead: log.info('speech connection ended: %s', type(e).__name__)
            self.kill(LinkError('the connection to NVIDIA ended'))


# ---------- protobuf: only what the speech services need ----------
def number(n):
    out = bytearray()
    while n > 127:
        out.append(n & 127 | 128)
        n >>= 7
    out.append(n)
    return bytes(out)


def field(n, value):
    if isinstance(value, int): return number(n << 3) + number(value)
    raw = value.encode() if isinstance(value, str) else bytes(value)
    return number(n << 3 | 2) + number(len(raw)) + raw


def fields(raw):
    """[(number, value)]: ints for numbers, bytes for the rest."""
    out, i = [], 0
    def var():
        nonlocal i
        n = shift = 0
        while True:
            n, more, i = n | (raw[i] & 127) << shift, raw[i] & 128, i + 1
            if not more: return n
            shift += 7
            if shift > 63: raise ValueError('bad number')
    try:
        while i < len(raw):
            tag = var()
            kind = tag & 7
            if kind == 0: out.append((tag >> 3, var()))
            elif kind in (1, 5, 2):
                n = {1: 8, 5: 4}.get(kind) or 0
                if kind == 2: n = var()
                if i + n > len(raw): raise ValueError('cut off')
                out.append((tag >> 3, raw[i:i + n]))
                i += n
            else: raise ValueError('unknown kind')
    except (IndexError, ValueError) as e: raise LinkError('NVIDIA sent an answer that could not be read') from e
    return out
