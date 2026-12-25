"""Stand-in for NVIDIA's speech services: a tiny gRPC server without encryption. HEARS is what it 'recognises', call by call."""
import math, socket, struct, threading, time
from voice import http2 as H
HEARS, LOG = [], []          # texts, or an int to fail with that gRPC status; every call as a dict
SET = {'word': .04, 'speak_fail': 0, 'speak_delay': 0, 'hear_delay': 0, 'window': 65535, 'drop': False, 'partial': True}
LINKS = []

def huff(s):  # the server packs its words, like NVIDIA's does
    back = {v: k for k, v in H.CODES.items()}; bits = ''.join(format(back[b][1], '0%db' % back[b][0]) for b in s.encode())
    bits += '1' * (-len(bits) % 8); return bytes(int(bits[i:i+8], 2) for i in range(0, len(bits), 8))
def lit(k, v): return b'\x40' + b''.join(bytes([128 | len(huff(x))]) + huff(x) for x in (k, v))

class Peer:
    def __init__(self, sock):
        self.s, self.lock, self.calls, self.head, self.win = sock, threading.Lock(), {}, H.Headers(), 65535
        self.cond = threading.Condition(); LINKS.append(self)
        threading.Thread(target=self.run, daemon=True).start()
    def put(self, kind, flags, sid, body=b''):
        with self.lock: self.s.sendall(H.Link._frame(kind, flags, sid, body))
    def data(self, sid, raw):
        for i in range(0, len(raw), 9000):
            part = raw[i:i+9000]
            with self.cond:
                self.cond.wait_for(lambda: self.win >= len(part), 10); self.win -= len(part)
            self.put(H.DATA, 0, sid, part)
    def answer(self, sid, msg): self.data(sid, b'\0' + struct.pack('>I', len(msg)) + msg)
    def end(self, sid, status=0, text=''): self.put(H.HEADERS, 5, sid, lit('grpc-status', str(status)) + (lit('grpc-message', text) if text else b''))
    def run(self):
        buf = bytearray()
        def more():
            got = self.s.recv(65536)
            if not got: raise OSError
            buf.extend(got)
        try:
            while len(buf) < 24: more()
            assert bytes(buf[:24]) == b'PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n'; del buf[:24]
            self.put(H.SETTINGS, 0, 0, struct.pack('>HI', 4, SET['window'])); self.put(H.PING, 0, 0, b'12345678')
            while True:
                while len(buf) < 9 or len(buf) < 9 + int.from_bytes(buf[:3], 'big'): more()
                n, kind, flags, sid = int.from_bytes(buf[:3], 'big'), buf[3], buf[4], int.from_bytes(buf[5:9], 'big')
                body = bytes(buf[9:9+n]); del buf[:9+n]
                if kind == H.HEADERS:
                    h = self.head.read(body); c = self.calls[sid] = {'h': h, 'buf': bytearray(), 'sound': 0, 'cancelled': False, 'peer': self, 't': time.time(), 'texts': []}
                    LOG.append(c); c['what'] = 'hear' if 'asr' in h[':path'] else 'speak'
                    if c['what'] == 'hear': c['text'] = HEARS.pop(0) if HEARS else ''
                elif kind == H.DATA and sid in self.calls:
                    c = self.calls[sid]; c['buf'] += body
                    if n: self.put(H.WINDOW_UPDATE, 0, 0, struct.pack('>I', n)); self.put(H.WINDOW_UPDATE, 0, sid, struct.pack('>I', n))
                    while len(c['buf']) >= 5 and len(c['buf']) >= 5 + struct.unpack('>I', c['buf'][1:5])[0]:
                        size = struct.unpack('>I', c['buf'][1:5])[0]; self.message(sid, c, bytes(c['buf'][5:5+size])); del c['buf'][:5+size]
                    if flags & 1: threading.Thread(target=self.finish, args=(sid, c), daemon=True).start()
                elif kind == H.RST and sid in self.calls: self.calls[sid]['cancelled'] = True
                elif kind == H.WINDOW_UPDATE and not sid:
                    with self.cond: self.win += int.from_bytes(body, 'big'); self.cond.notify_all()
        except (OSError, AssertionError): pass
    def message(self, sid, c, m):
        f = H.fields(m)
        if c['what'] == 'speak': c['ask'] = dict(f); c['said'] = c['ask'][1].decode(); return
        for n, v in f:
            if n == 1: c['config'] = v
            else:
                c['sound'] += len(v)
                if isinstance(c['text'], int): self.end(sid, c['text'], 'made to fail'); self.calls.pop(sid, None); return
                if SET['partial'] and c['sound'] > 8000 and c['text'] and not c.get('part'):
                    c['part'] = True; self.answer(sid, words(c['text'].split()[0], False))
    def finish(self, sid, c):
        try:
            if c['what'] == 'hear':
                if isinstance(c['text'], int) or c['cancelled']: return
                time.sleep(SET['hear_delay'])
                if c['text']: self.answer(sid, words(c['text'], True))
                return self.end(sid)
            time.sleep(SET['speak_delay'])
            if SET['speak_fail']: return self.end(sid, SET['speak_fail'], 'made to fail')
            n = int(22050 * SET['word'] * len(c['said'].split())); raw = b''.join(struct.pack('<h', int(6000 * math.sin(i / 8))) for i in range(n))
            for i in range(0, len(raw), 20001):  # an odd size, so that samples are split
                if c['cancelled']: return
                self.answer(sid, H.field(1, raw[i:i+20001]))
            self.end(sid)
        except OSError: pass

def words(text, final): return H.field(1, H.field(1, H.field(1, text)) + (H.field(2, 1) if final else b''))
def spoken(): return [c['said'] for c in LOG if c['what'] == 'speak' and 'said' in c]
def start():
    srv = socket.create_server(('127.0.0.1', 0))
    def loop():
        while True: Peer(srv.accept()[0])
    threading.Thread(target=loop, daemon=True).start(); return srv.getsockname()[1]
