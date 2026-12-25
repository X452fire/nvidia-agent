"""Notices the user's own mouse, keyboard, touch screen or pen, so the screen agent can stop at once.

Windows Raw Input tells what a device did, not where the cursor ended up. It cannot slow the mouse down, and it works while any program is in
front. What this app sends itself carries a mark (inputs.MARK) and never counts. Only deliberate input counts: a key, a button, two notches
of the wheel, or the mouse going a clear way in one direction. A bumped desk goes back and forth, so it cancels itself out.
Using this app's own page does not count: that is where Stop, Resume and Allow are.
"""
import collections, ctypes, logging, math, threading, time
from ctypes import wintypes as W

from . import inputs, policy, win

log = logging.getLogger('room')
FAR, FLICK, WINDOW, LEAST, STRAIGHT = 120, 320, .6, .08, .3  # mouse counts, or this far at once; seconds; how straight the way must be
NOTCHES, WHEEL_TIME, TOUCHES, TOUCH_TIME = 240, 1, 2, .5
QUIET = .5  # so long after our own input, unmarked input without a device still counts as ours


class Detector:
    """Whether input is meant. Without Windows, so it can be tested."""
    def __init__(self): self.moves, self.turns, self.touched, self.last = collections.deque(), collections.deque(), collections.deque(), None

    def reset(self):
        for q in (self.moves, self.turns, self.touched): q.clear()

    def move(self, dx, dy, t, far=FAR, flick=FLICK):
        q = self.moves
        q.append((t, dx, dy))
        while t - q[0][0] > WINDOW: q.popleft()
        x = y = way = best = 0
        when, walked = t, 1
        for ti, a, b in q:
            x, y, way = x + a, y + b, way + math.hypot(a, b)
            if math.hypot(x, y) > best: best, when, walked = math.hypot(x, y), ti, way
        return best >= far and best >= STRAIGHT * walked and (best >= flick or when - q[0][0] >= LEAST)

    def move_to(self, x, y, t):
        """Devices that send a position, such as a remote desktop."""
        last, self.last = self.last, (x, y)
        return bool(last) and self.move(x - last[0], y - last[1], t, 100, 250)

    def wheel(self, n, t):
        self.turns.append((t, n))
        while t - self.turns[0][0] > WHEEL_TIME: self.turns.popleft()
        return abs(sum(n for _, n in self.turns)) >= NOTCHES

    def touch(self, t):
        self.touched.append(t)
        while t - self.touched[0] > TOUCH_TIME: self.touched.popleft()
        return len(self.touched) >= TOUCHES


def over_page():
    x, y = inputs.cursor()
    w = win.at(x, y)
    return bool(w and policy.own(w))


def page_in_front():
    w = win.foreground()
    return bool(w and policy.own(w))


class Watcher:
    """at: when the user last took over, what: how, in words. any: their last key, click or turn of the wheel anywhere, typed: their last key.
    works: False means the caller must watch the cursor instead."""
    def __init__(self, over_page=over_page, page_in_front=page_in_front):
        self.over_page, self.page_in_front = over_page, page_in_front
        self.found, self.at, self.any, self.typed, self.what, self.works, self.window, self.thread = Detector(), 0, 0, 0, '', False, None, None

    def feed(self, kind, ours, device, t, a=0, b=0):
        """One event. kind: move (a, b: the way), place (a, b: the position), wheel (a: how far), button, key, touch."""
        if ours or not device and t - inputs.SENT_AT[0] < QUIET: return False
        if kind not in ('move', 'place'): self.any = t
        if kind == 'key': self.typed = t
        d = self.found
        hit = {'move': lambda: d.move(a, b, t), 'place': lambda: d.move_to(a, b, t), 'wheel': lambda: d.wheel(a, t), 'touch': lambda: d.touch(t)}.get(kind, lambda: True)()
        if not hit: return False
        d.reset()
        if self.page_in_front() if kind == 'key' else self.over_page(): return False
        self.what = {'key': 'used the keyboard', 'touch': 'used the touch screen', 'button': 'used the mouse', 'wheel': 'used the mouse'}.get(kind, 'moved the mouse')
        self.at = t  # last, because the agent waits for this one
        return True

    # ---------- Windows ----------
    def start(self):
        """Begins to listen. Returns within a second, whether it works or not."""
        self.stop()
        self.found, self.at, self.any, self.typed, self.works = Detector(), 0, 0, 0, False
        ready = threading.Event()
        self.thread = threading.Thread(target=self._run, args=(ready,), daemon=True, name='screen-takeover')
        self.thread.start()
        ready.wait(1)

    def stop(self):
        t, self.thread = self.thread, None
        if t and self.window: user32.PostMessageW(self.window, 0x10, 0, 0)  # closes the window, which ends the thread
        if t and t is not threading.current_thread(): t.join(1)

    def _run(self, ready):
        try:
            hinst = kernel32.GetModuleHandleW(None)
            proc = PROC(self._message)
            name = 'NvidiaAgentTakeover%d' % threading.get_ident()
            if not user32.RegisterClassW(ctypes.byref(WindowClass(proc=proc, app=hinst, name=name))): raise OSError('RegisterClass failed (%d)' % ctypes.get_last_error())
            self.window = user32.CreateWindowExW(0, name, None, 0, 0, 0, 0, 0, W.HWND(-3), None, hinst, None)  # -3: a window for messages only, never seen
            if not self.window: raise OSError('CreateWindowEx failed (%d)' % ctypes.get_last_error())
            kinds = [(1, 2), (1, 6), (13, 4), (13, 2)]  # mouse, keyboard, touch screen, pen
            for n in (4, 2):
                if user32.RegisterRawInputDevices((Device * n)(*[Device(p, u, 0x100, self.window) for p, u in kinds[:n]]), n, ctypes.sizeof(Device)): break
            else: raise OSError('RegisterRawInputDevices failed (%d)' % ctypes.get_last_error())
            self.works = True
            ready.set()
            m = W.MSG()
            while user32.GetMessageW(ctypes.byref(m), None, 0, 0) > 0: user32.DispatchMessageW(ctypes.byref(m))
            user32.RegisterRawInputDevices((Device * n)(*[Device(p, u, 1, None) for p, u in kinds[:n]]), n, ctypes.sizeof(Device))  # 1: no longer
            user32.UnregisterClassW(name, hinst)
        except Exception as e: log.warning('takeover: watching the cursor instead: %r', e)
        finally:
            self.works, self.window = False, None
            ready.set()

    def _message(self, hwnd, msg, wparam, lparam):
        try:
            if msg == 0xFF: self._raw(lparam)
            elif msg == 0x10: user32.DestroyWindow(hwnd)
            elif msg == 2: user32.PostQuitMessage(0)
        except Exception as e: log.warning('takeover: %r', e)
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam) if msg != 0x10 else 0

    def _raw(self, handle):
        size = W.UINT(1024)
        got = user32.GetRawInputData(ctypes.c_void_p(handle), 0x10000003, BUFFER, ctypes.byref(size), HEAD)
        if got in (0, 0xFFFFFFFF) or got < HEAD: return
        raw, t = BUFFER.raw[:got], time.monotonic()
        kind, device, d = int.from_bytes(raw[:4], 'little'), any(raw[8:16]), raw[HEAD:]
        n = lambda a, b, signed=False: int.from_bytes(d[a:b], 'little', signed=signed)
        if kind == 0 and len(d) >= 24:  # mouse: flags, buttons, wheel, x, y, mark
            ours, buttons, x, y = n(20, 24) == inputs.MARK, n(4, 6), n(12, 16, True), n(16, 20, True)
            if x or y:
                if n(0, 2) & 1:
                    left, top, w, h = inputs.dpi.virtual() if n(0, 2) & 2 else (0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))
                    self.feed('place', ours, device, t, left + x / 65535 * w, top + y / 65535 * h)
                else: self.feed('move', ours, device, t, x, y)
            if buttons & 0x155: self.feed('button', ours, device, t)
            if buttons & 0xC00: self.feed('wheel', ours, device, t, n(6, 8, True))
        elif kind == 1 and len(d) >= 16:  # keyboard: scan code, flags, reserved, key, message, mark
            if not n(2, 4) & 1 and n(6, 8) not in (0, 255): self.feed('key', n(12, 16) == inputs.MARK, device, t)
        elif kind == 2: self.feed('touch', False, device, t)


PROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
P, I = ctypes.c_void_p, ctypes.c_int
class WindowClass(ctypes.Structure):
    _fields_ = [('style', W.UINT), ('proc', PROC), ('x', I), ('y', I), ('app', P), ('icon', P), ('cursor', P), ('back', P), ('menu', W.LPCWSTR), ('name', W.LPCWSTR)]
class Device(ctypes.Structure):
    _fields_ = [('page', W.USHORT), ('usage', W.USHORT), ('flags', W.DWORD), ('window', W.HWND)]
HEAD, BUFFER = 8 + 2 * ctypes.sizeof(P), ctypes.create_string_buffer(1024)
user32, kernel32 = ctypes.WinDLL('user32', use_last_error=True), ctypes.WinDLL('kernel32', use_last_error=True)  # its own handles, so these types do not disturb others
for f, args, back in (('DefWindowProcW', [W.HWND, W.UINT, W.WPARAM, W.LPARAM], ctypes.c_ssize_t), ('GetRawInputData', [P, W.UINT, P, ctypes.POINTER(W.UINT), W.UINT], W.UINT),
                      ('CreateWindowExW', [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, I, I, I, I, W.HWND, P, P, P], W.HWND), ('RegisterClassW', [P], W.ATOM), ('UnregisterClassW', [W.LPCWSTR, P], W.BOOL),
                      ('PostMessageW', [W.HWND, W.UINT, W.WPARAM, W.LPARAM], W.BOOL), ('DestroyWindow', [W.HWND], W.BOOL), ('RegisterRawInputDevices', [P, W.UINT, W.UINT], W.BOOL)):
    getattr(user32, f).argtypes, getattr(user32, f).restype = args, back
kernel32.GetModuleHandleW.argtypes, kernel32.GetModuleHandleW.restype = [W.LPCWSTR], P
