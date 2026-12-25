"""The white glow around the screen while the screen agent works.

Four thin windows along the edges of each screen, drawn here and not by a web page, so there is nothing that could fail to load.
Clicks go through them, they never get the keyboard, and pictures of the screen leave them out. One thread owns them: it asks again and
again whether a task is still running, puts them back on top, and makes them new if they are gone or the screens change.
Windows removes them by itself when the app ends in any way.
"""
import contextlib, ctypes, logging, threading, time
from ctypes import wintypes as W

import numpy as np

from .win import GLOW as CLASS

log = logging.getLogger('room')
WIDE, LINE, ROUND = 60, 4, 14     # at 100% scaling: how far the glow reaches, the solid line at the very edge, the corners
FADE_IN, FADE_OUT = 0.25, 0.35    # seconds
FRAME, REST, CHECK = 0.015, 0.1, 0.5  # seconds between two looks while fading and otherwise; between two checks of the windows
STYLE = 0x80000 | 0x20 | 0x8 | 0x80 | 0x08000000  # layered, clicks go through, always on top, not in Alt+Tab, never active
UNSEEN = 0x11                     # left out of every picture of the screen (Windows 10 from 2004 on)

user32, gdi32, kernel32 = ctypes.WinDLL('user32', use_last_error=True), ctypes.WinDLL('gdi32', use_last_error=True), ctypes.WinDLL('kernel32', use_last_error=True)
P, I = ctypes.c_void_p, ctypes.c_int
PROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
EACH = ctypes.WINFUNCTYPE(W.BOOL, P, P, ctypes.POINTER(W.RECT), W.LPARAM)


class WindowClass(ctypes.Structure):
    _fields_ = [('size', W.UINT), ('style', W.UINT), ('proc', PROC), ('x', I), ('y', I), ('app', P), ('icon', P), ('cursor', P), ('back', P),
                ('menu', W.LPCWSTR), ('name', W.LPCWSTR), ('small', P)]
class Blend(ctypes.Structure):
    _fields_ = [('op', ctypes.c_ubyte), ('flags', ctypes.c_ubyte), ('alpha', ctypes.c_ubyte), ('format', ctypes.c_ubyte)]
class BitmapHead(ctypes.Structure):
    _fields_ = [('size', W.DWORD), ('w', W.LONG), ('h', W.LONG), ('planes', W.WORD), ('bits', W.WORD), ('packing', W.DWORD), ('bytes', W.DWORD),
                ('x', W.LONG), ('y', W.LONG), ('used', W.DWORD), ('important', W.DWORD)]


for dll, f, args, back in (
        (kernel32, 'GetModuleHandleW', [W.LPCWSTR], P), (user32, 'RegisterClassExW', [P], W.ATOM), (user32, 'DefWindowProcW', [W.HWND, W.UINT, W.WPARAM, W.LPARAM], ctypes.c_ssize_t),
        (user32, 'CreateWindowExW', [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, I, I, I, I, P, P, P, P], W.HWND), (user32, 'DestroyWindow', [W.HWND], W.BOOL),
        (user32, 'IsWindowVisible', [W.HWND], W.BOOL), (user32, 'SetWindowPos', [W.HWND, P, I, I, I, I, W.UINT], W.BOOL),
        (user32, 'SetWindowDisplayAffinity', [W.HWND, W.DWORD], W.BOOL), (user32, 'GetWindowDisplayAffinity', [W.HWND, P], W.BOOL),
        (user32, 'UpdateLayeredWindow', [W.HWND, P, P, P, P, P, W.DWORD, P, W.DWORD], W.BOOL), (user32, 'PeekMessageW', [P, P, W.UINT, W.UINT, W.UINT], W.BOOL),
        (user32, 'DispatchMessageW', [P], ctypes.c_ssize_t), (user32, 'EnumDisplayMonitors', [P, P, EACH, W.LPARAM], W.BOOL),
        (user32, 'GetForegroundWindow', [], W.HWND), (user32, 'GetWindowRect', [W.HWND, P], W.BOOL), (user32, 'GetDC', [W.HWND], P), (user32, 'ReleaseDC', [W.HWND, P], I),
        (gdi32, 'CreateCompatibleDC', [P], P), (gdi32, 'CreateDIBSection', [P, P, W.UINT, P, P, W.DWORD], P), (gdi32, 'SelectObject', [P, P], P),
        (gdi32, 'DeleteObject', [P], W.BOOL), (gdi32, 'DeleteDC', [P], W.BOOL)):
    getattr(dll, f).argtypes, getattr(dll, f).restype = args, back


def _need(ok, what):
    if not ok: raise OSError('%s failed (%d)' % (what, ctypes.get_last_error()))
    return ok


@PROC
def _proc(hwnd, message, w, l):
    if message == 0x84: return -1  # what is here? nothing: the window below
    if message == 0x21: return 3   # do not become active
    return user32.DefWindowProcW(hwnd, message, w, l)


# ---------- the picture ----------
def paint(size, box, scale):
    """The glow of one screen, cut to box (left, top, right, bottom inside that screen): rows of blue, green, red, alpha, already multiplied by alpha.
    White at the edge, then fading out, over a soft shadow, because white alone could not be seen on a white window."""
    (w, h), (l, t, r, b) = size, box
    x, y = np.arange(l, r) + .5, np.arange(t, b) + .5
    x, y = np.minimum(x, w - x)[None, :], np.minimum(y, h - y)[:, None]
    corner = ROUND * scale
    d = np.where((x < corner) & (y < corner), corner - np.hypot(corner - x, corner - y), np.minimum(x, y)) / scale
    end = np.clip((WIDE - d) / (WIDE * .5), 0, 1)
    white = np.where(d <= LINE, 1, .92 * np.exp(-np.maximum(d - LINE, 0) / 15)) * end
    shadow = .4 * np.exp(-(np.maximum(d, 0) / 34) ** 2) * end
    out = np.empty((b - t, r - l, 4), np.uint8)
    out[..., :3] = np.round(white * 255)[..., None]
    out[..., 3] = np.round((white + shadow * (1 - white)) * 255)
    return out


def strips(w, h, scale):
    """The four parts along the edges, not overlapping."""
    n = min(round(WIDE * scale), w // 2, h // 2)
    return [(0, 0, w, n), (0, h - n, w, h), (0, n, n, h - n), (w - n, n, w, h - n)]


def screens():
    """[((left, top, right, bottom), scale)] of every screen, the main one first."""
    found, shcore = [], ctypes.WinDLL('shcore')
    def one(monitor, _, r, __):
        x, y, r = W.UINT(96), W.UINT(96), r.contents
        shcore.GetDpiForMonitor(P(monitor), 0, ctypes.byref(x), ctypes.byref(y))
        found.append(((r.left, r.top, r.right, r.bottom), x.value / 96))
        return True
    _need(user32.EnumDisplayMonitors(None, None, EACH(one), 0), 'EnumDisplayMonitors')
    return sorted(found, key=lambda s: s[0][:2] != (0, 0))


def in_front():
    r = W.RECT()
    user32.GetWindowRect(user32.GetForegroundWindow(), ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def covered(rect, all_screens):
    """The screens that a window is on. One that it only touches does not count. Minimised or unknown: the main screen."""
    def shared(s): return max(0, min(rect[2], s[0][2]) - max(rect[0], s[0][0])) * max(0, min(rect[3], s[0][3]) - max(rect[1], s[0][1]))
    parts = [shared(s) for s in all_screens]
    if not any(parts): return all_screens[:1]
    return [s for s, n in zip(all_screens, parts) if n >= .05 * sum(parts)]


# ---------- the windows ----------
class Strip:
    """One of the four windows. All calls must come from the thread that made it."""
    def __init__(self, screen, box, scale):
        self.hwnd = self.dc = self.bitmap = None
        self.at, self.size = W.POINT(screen[0] + box[0], screen[1] + box[1]), W.SIZE(box[2] - box[0], box[3] - box[1])
        try:
            self.hwnd = _need(user32.CreateWindowExW(STYLE, CLASS, None, 0x80000000, self.at.x, self.at.y, self.size.cx, self.size.cy, None, None, kernel32.GetModuleHandleW(None), None), 'CreateWindowEx')
            seen = W.DWORD()
            self.unseen = bool(user32.SetWindowDisplayAffinity(self.hwnd, UNSEEN) and user32.GetWindowDisplayAffinity(self.hwnd, ctypes.byref(seen)) and seen.value == UNSEEN)
            self.dc = _need(gdi32.CreateCompatibleDC(None), 'CreateCompatibleDC')
            place, head = P(), BitmapHead(40, self.size.cx, -self.size.cy, 1, 32)
            self.bitmap = _need(gdi32.CreateDIBSection(self.dc, ctypes.byref(head), 0, ctypes.byref(place), None, 0), 'CreateDIBSection')
            raw = paint((screen[2] - screen[0], screen[3] - screen[1]), box, scale).tobytes()
            ctypes.memmove(place, raw, len(raw))
            self.old = gdi32.SelectObject(self.dc, self.bitmap)
            self.show(0)
            self.on_top()
        except BaseException:
            self.close()
            raise

    def show(self, alpha):
        start, blend = W.POINT(0, 0), Blend(0, 0, alpha, 1)
        _need(user32.UpdateLayeredWindow(self.hwnd, None, ctypes.byref(self.at), ctypes.byref(self.size), self.dc, ctypes.byref(start), 0, ctypes.byref(blend), 2), 'UpdateLayeredWindow')

    def on_top(self): _need(user32.SetWindowPos(self.hwnd, P(-1), 0, 0, 0, 0, 0x1 | 0x2 | 0x10 | 0x40 | 0x200), 'SetWindowPos')  # same size and place, not active, visible
    def fine(self): return bool(user32.IsWindowVisible(self.hwnd))

    def close(self):
        if self.hwnd: user32.DestroyWindow(self.hwnd)
        if self.dc and self.bitmap: gdi32.SelectObject(self.dc, getattr(self, 'old', None))
        if self.bitmap: gdi32.DeleteObject(self.bitmap)
        if self.dc: gdi32.DeleteDC(self.dc)
        self.hwnd = self.dc = self.bitmap = None


class Edge:
    """The glow of one screen."""
    def __init__(self, screen, scale):
        self.level, self.strips = 0.0, []
        try:
            for box in strips(screen[2] - screen[0], screen[3] - screen[1], scale): self.strips.append(Strip(screen, box, scale))
        except BaseException:
            self.close()
            raise
        self.unseen = all(s.unseen for s in self.strips)

    def show(self, alpha):
        for s in self.strips: s.show(alpha)
    def on_top(self):
        for s in self.strips: s.on_top()
    def fine(self): return all(s.fine() for s in self.strips)
    def close(self):
        for s in self.strips: s.close()


def prepare():
    """Once for each thread that makes windows: real pixels, and the kind of window."""
    try:
        user32.SetThreadDpiAwarenessContext.argtypes, user32.SetThreadDpiAwarenessContext.restype = [P], P
        user32.SetThreadDpiAwarenessContext(P(-4))
    except AttributeError: pass  # an old Windows
    if not user32.RegisterClassExW(ctypes.byref(WindowClass(ctypes.sizeof(WindowClass), 0, _proc, 0, 0, kernel32.GetModuleHandleW(None), None, None, None, None, CLASS, None))) \
            and ctypes.get_last_error() != 1410: raise OSError('RegisterClassEx failed (%d)' % ctypes.get_last_error())  # 1410: it is there already


def pump():
    """Answers Windows, which otherwise takes the windows for frozen."""
    m = W.MSG()
    while user32.PeekMessageW(ctypes.byref(m), None, 0, 0, 1): user32.DispatchMessageW(ctypes.byref(m))


class Glow:
    """start() when a task begins, stop() when it ends. Neither waits, and neither can fail: a missing glow must not end a task."""
    def __init__(self, edge=Edge, screens=screens, prepare=prepare, pump=pump, front=in_front):
        self.edge, self.screens, self.prepare, self.pump, self.front = edge, screens, prepare, pump, front
        self.lock, self.wake, self.dark = threading.Lock(), threading.Event(), threading.Event()
        self.where, self.thread, self.edges, self.at_once, self.closed, self.hide = None, None, {}, False, False, 0

    def start(self, where):
        """where() is asked all the time: the rectangle of the window in work, () if there is none yet, None when the task is over or the glow is switched off."""
        with self.lock:
            if self.closed: return
            self.where, self.at_once = where, False
            if self.thread is None:
                self.thread = threading.Thread(target=self._run, daemon=True, name='screen-glow')
                try: self.thread.start()
                except RuntimeError as e:
                    self.thread = None
                    log.warning('glow: no thread: %s', e)
        self.wake.set()

    def stop(self):
        self.where = None
        self.wake.set()

    def close(self):
        """The app ends: gone at once, for good."""
        with self.lock: self.closed, self.at_once, self.where, t = True, True, None, self.thread
        self.wake.set()
        if t: t.join(1)

    @contextlib.contextmanager
    def clear(self):
        """While a picture is taken. Windows leaves the glow out by itself; only where it cannot do that, the glow goes dark for a moment."""
        if all(e.unseen for e in list(self.edges.values())):
            yield
            return
        with self.lock: self.hide += 1
        self.dark.clear()
        self.wake.set()
        try:
            if not self.dark.wait(.5): log.warning('glow: still there while a picture was taken')
            time.sleep(.04)  # until the screen shows it
            yield
        finally:
            with self.lock: self.hide -= 1
            self.wake.set()

    # ---------- the thread ----------
    def _wanted(self):
        where = self.where
        rect = where() if where else None
        if rect is None: return []
        return covered(rect or self.front(), self.all)

    def _drop(self, key):
        e = self.edges.pop(key, None)
        if e: e.close()

    def _run(self):
        last, checked, told, self.all, ready = time.monotonic(), 0, False, [], False
        while True:
            fading = False
            try:
                if not ready:
                    self.prepare()
                    ready = True
                now = time.monotonic()
                step = min(now - last, FRAME * 3)  # after a rest the fading starts at its beginning
                if now - checked >= CHECK:
                    checked, self.all = now, self.screens()
                    for key in [k for k, e in self.edges.items() if k not in self.all or not e.fine()]: self._drop(key)
                    for e in self.edges.values(): e.on_top()
                want = self._wanted()
                for key in want:
                    if key not in self.edges:
                        self.edges[key] = self.edge(*key)
                        log.info('glow: shown on the screen at %s, left out of pictures: %s', key[0], self.edges[key].unseen)
                hide = self.hide > 0
                for key, e in list(self.edges.items()):
                    goal, before = float(key in want), e.level
                    e.level = min(1, before + step / FADE_IN) if goal else max(0, before - step / FADE_OUT)
                    if self.at_once or not goal and e.level <= 0:
                        self._drop(key)
                        continue
                    fading |= e.level != goal
                    if hide or e.level != before or getattr(e, 'hidden', False): e.show(0 if hide else round(255 * e.level * e.level * (3 - 2 * e.level)))
                    e.hidden = hide
                if hide: self.dark.set()
                last = now
                self.pump()
            except Exception as e:  # tried again: the next moment Windows may allow it
                if not told: log.warning('glow: %r', e, exc_info=True)
                told, last, checked = True, time.monotonic(), 0
                for key in list(self.edges): self._drop(key)
                self.wake.wait(CHECK)
            with self.lock:
                if self.where is None and not self.edges:
                    self.thread = None
                    return
            self.wake.wait(FRAME if fading else REST)
            self.wake.clear()


GLOW = Glow()
