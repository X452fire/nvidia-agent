"""Pictures of one window. Only the window in question is taken, never the whole desktop, because the picture goes to NVIDIA."""
import ctypes, itertools, time
from ctypes import wintypes as W
from dataclasses import dataclass, field

from PIL import Image, ImageDraw

import attach
from . import glow, win

MODEL_SIDE = 1280
gdi32, user32 = ctypes.WinDLL('gdi32'), win.user32
for f in ('CreateCompatibleDC', 'CreateCompatibleBitmap', 'SelectObject'): getattr(gdi32, f).restype = ctypes.c_void_p
gdi32.CreateCompatibleDC.argtypes, gdi32.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p], [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
gdi32.SelectObject.argtypes, gdi32.DeleteObject.argtypes, gdi32.DeleteDC.argtypes = [ctypes.c_void_p] * 2, [ctypes.c_void_p], [ctypes.c_void_p]
gdi32.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, W.UINT, W.UINT, ctypes.c_void_p, ctypes.c_void_p, W.UINT]
gdi32.BitBlt.argtypes = [ctypes.c_void_p, *[ctypes.c_int] * 4, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, W.DWORD]
user32.GetDC.argtypes, user32.GetDC.restype, user32.ReleaseDC.argtypes = [W.HWND], ctypes.c_void_p, [W.HWND, ctypes.c_void_p]
user32.PrintWindow.argtypes = [W.HWND, ctypes.c_void_p, W.UINT]
COUNT = itertools.count(1)


@dataclass
class Frame:
    img: Image.Image  # full resolution
    origin: tuple     # where its top left corner is on the screen
    id: int = field(default_factory=lambda: next(COUNT))
    taken: float = field(default_factory=time.monotonic)

    @property
    def w(self): return self.img.width
    @property
    def h(self): return self.img.height


class BitmapInfo(ctypes.Structure):
    _fields_ = [('size', W.DWORD), ('w', W.LONG), ('h', W.LONG), ('planes', W.WORD), ('bits', W.WORD), ('packing', W.DWORD), ('bytes', W.DWORD),
                ('x', W.LONG), ('y', W.LONG), ('used', W.DWORD), ('important', W.DWORD), ('colours', W.DWORD * 3)]


def drawn(w, h, draw):
    """A picture of this size that draw(to, screen) paints on. None when that fails."""
    if w < 1 or h < 1: return None
    screen = user32.GetDC(None)
    dc = gdi32.CreateCompatibleDC(screen)
    bitmap = gdi32.CreateCompatibleBitmap(screen, w, h)
    old = gdi32.SelectObject(dc, bitmap)
    try:
        ok = draw(dc, screen)
        gdi32.SelectObject(dc, old)
        info, raw = BitmapInfo(40, w, -h, 1, 32), ctypes.create_string_buffer(w * h * 4)
        if not ok or not gdi32.GetDIBits(screen, bitmap, 0, h, raw, ctypes.byref(info), 0): return None
    finally:
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(dc)
        user32.ReleaseDC(None, screen)
    return Image.frombuffer('RGB', (w, h), raw.raw, 'raw', 'BGRX', 0, 1)


def on_screen(box):
    """What the screen shows there, on any screen. Copies only this part, so it is several times faster than a picture of everything."""
    l, t, r, b = box
    return drawn(r - l, b - t, lambda to, screen: gdi32.BitBlt(to, 0, 0, r - l, b - t, screen, l, t, 0x40CC0020))


def printed(target):
    """The window's own picture, also when other windows cover it. None when the program does not draw one."""
    r = W.RECT()
    user32.GetWindowRect(target.hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    im = drawn(w, h, lambda to, screen: user32.PrintWindow(target.hwnd, to, 2))
    if not im: return None
    part = own_scale(target.hwnd)
    if part < 1: im = im.crop((0, 0, round(w * part), round(h * part))).resize((w, h), Image.LANCZOS)  # it draws small and Windows enlarges it
    l, t, rr, b = target.rect
    return im.crop((l - r.left, t - r.top, rr - r.left, b - r.top))


def own_scale(hwnd):
    """Below 1 for programs that ignore the scaling of the screen: they draw at 100% although the screen shows them larger."""
    shcore, user32.MonitorFromWindow.restype = ctypes.WinDLL('shcore'), ctypes.c_void_p
    x, y = W.UINT(), W.UINT()
    if shcore.GetDpiForMonitor(ctypes.c_void_p(user32.MonitorFromWindow(W.HWND(hwnd), 2)), 0, ctypes.byref(x), ctypes.byref(y)) or not x.value: return 1
    return min(1, (user32.GetDpiForWindow(hwnd) or x.value) / x.value)


def empty(im): return all(hi - lo < 4 for lo, hi in im.resize((64, 40)).getextrema())


def grab(target):
    """In front: what is really on the screen, with its open menus. Otherwise its own picture."""
    front = win.foreground()
    parts = [target] + win.popups(target)
    if front and any(front.hwnd == p.hwnd for p in parts):
        left, top, width, height = (user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))
        box = (max(left, min(p.rect[0] for p in parts)), max(top, min(p.rect[1] for p in parts)),
               min(left + width, max(p.rect[2] for p in parts)), min(top + height, max(p.rect[3] for p in parts)))
        with glow.GLOW.clear(): im = on_screen(box)
        return Frame(cover(im, box, parts), box[:2]) if im else None
    im = printed(target)
    return Frame(im, target.rect[:2]) if im else None


def cover(im, box, parts):
    """Blacks out everything in the picture that is not one of these windows, such as a window that lies over them."""
    keep, mine = Image.new('L', im.size, 0), {p.hwnd for p in parts}
    d = ImageDraw.Draw(keep)
    for w in reversed(win.windows()):  # from the back to the front
        if not w.small: d.rectangle([w.rect[0] - box[0], w.rect[1] - box[1], w.rect[2] - box[0] - 1, w.rect[3] - box[1] - 1], fill=255 if w.hwnd in mine else 0)
    return Image.composite(im, Image.new('RGB', im.size), keep)


def mask_secrets(frame, rects):
    d = ImageDraw.Draw(frame.img)
    for l, t, r, b in rects: d.rectangle([l - frame.origin[0], t - frame.origin[1], r - frame.origin[0], b - frame.origin[1]], fill='black')


def fit(frame): return min(1, MODEL_SIDE / max(frame.w, frame.h))


def to_model(im): return attach.as_url(im, MODEL_SIDE, 80)


def thumb(frame): return frame.img.convert('L').resize((64, 40)).tobytes()


def differ(a, b):
    """How different two thumbnails are, 0 to 1."""
    return sum(abs(x - y) > 12 for x, y in zip(a, b)) / max(1, len(a))
