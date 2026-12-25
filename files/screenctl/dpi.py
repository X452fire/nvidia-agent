"""Screen sizes in real pixels. Without this Windows gives a scaled-down screen, and every click would miss."""
import ctypes

user32 = ctypes.WinDLL('user32', use_last_error=True)


def make_aware():
    """Call once, before the first window: per monitor (v2), else the older way. Returns the rectangle of all screens together."""
    try:
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        if not user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)): ctypes.WinDLL('shcore').SetProcessDpiAwareness(2)
    except (AttributeError, OSError): pass  # an old Windows; coordinates still fit at 100% scaling
    return virtual()


def virtual():
    """(left, top, width, height) of all screens together. Left and top are negative with a screen to the left or above."""
    return tuple(user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))
