"""Pictures of the real screen, as the user sees it at that moment. Nothing is ever drawn or photographed out of sight: what is covered or minimised is not in them."""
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


def empty(im): return all(hi - lo < 4 for lo, hi in im.resize((64, 40)).getextrema())


def clipped(box):
    """The part of this rectangle that is on the screens."""
    left, top, width, height = (user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))
    return max(left, box[0]), max(top, box[1]), min(left + width, box[2]), min(top + height, box[3])


def monitors():
    """The rectangle of every screen, the main one first."""
    return [rect for rect, _ in glow.screens()]


def desktop(rect, hidden=lambda w: False):
    """One whole screen, live. Windows for which hidden() is true are blacked out where they show."""
    with glow.GLOW.clear(): im = on_screen(rect)
    return Frame(black_out(im, rect, hidden), rect[:2]) if im else None


def grab(target):
    """The place where this window is, live, with its open menus. Only for comparing before and after: whatever lies over it is in it too."""
    parts = [target] + win.popups(target)
    box = clipped((min(p.rect[0] for p in parts), min(p.rect[1] for p in parts), max(p.rect[2] for p in parts), max(p.rect[3] for p in parts)))
    with glow.GLOW.clear(): im = on_screen(box)
    return Frame(im, box[:2]) if im else None


def black_out(im, box, hidden):
    there = [w for w in win.windows() if not w.small]
    if not any(map(hidden, there)): return im
    keep = Image.new('L', im.size, 255)
    d = ImageDraw.Draw(keep)
    for w in reversed([w for w in there if hidden(w) or not win.see_through(w.hwnd)]):  # from the back to the front
        d.rectangle([w.rect[0] - box[0], w.rect[1] - box[1], w.rect[2] - box[0] - 1, w.rect[3] - box[1] - 1], fill=0 if hidden(w) else 255)
    return Image.composite(im, Image.new('RGB', im.size), keep)


def part(frame, rect):
    """The piece of a screen where this window is. All of it when the window is not on that screen."""
    l, t, r, b = (min(max(v - frame.origin[i % 2], 0), (frame.w, frame.h)[i % 2]) for i, v in enumerate(rect))
    return Frame(frame.img.crop((l, t, r, b)), (frame.origin[0] + l, frame.origin[1] + t)) if r > l and b > t else frame


def mask_secrets(frame, rects):
    d = ImageDraw.Draw(frame.img)
    for l, t, r, b in rects: d.rectangle([l - frame.origin[0], t - frame.origin[1], r - frame.origin[0], b - frame.origin[1]], fill='black')


def fit(frame): return min(1, MODEL_SIDE / max(frame.w, frame.h))


def to_model(im): return attach.as_url(im, MODEL_SIDE, 80)


def thumb(frame): return frame.img.convert('L').resize((64, 40)).tobytes()


def differ(a, b):
    """How different two thumbnails are, 0 to 1."""
    return sum(abs(x - y) > 12 for x, y in zip(a, b)) / max(1, len(a))
