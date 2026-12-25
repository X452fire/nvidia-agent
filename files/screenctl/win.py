"""Windows itself: which windows there are, whose they are, and which one is in front."""
import ctypes, os
from ctypes import wintypes as W
from dataclasses import dataclass

user32, kernel32, dwm = ctypes.WinDLL('user32', use_last_error=True), ctypes.WinDLL('kernel32', use_last_error=True), ctypes.WinDLL('dwmapi')
GLOW = 'NvidiaAgentGlow'  # the kind of window that glow.py makes. It lies over everything, so it must never count as a window here
EACH = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
for f, args, back in (
        ('GetForegroundWindow', [], W.HWND), ('GetWindowTextW', [W.HWND, W.LPWSTR, ctypes.c_int], ctypes.c_int),
        ('GetClassNameW', [W.HWND, W.LPWSTR, ctypes.c_int], ctypes.c_int), ('GetWindowRect', [W.HWND, ctypes.POINTER(W.RECT)], W.BOOL),
        ('GetWindowThreadProcessId', [W.HWND, ctypes.POINTER(W.DWORD)], W.DWORD), ('IsWindow', [W.HWND], W.BOOL), ('IsWindowVisible', [W.HWND], W.BOOL),
        ('IsIconic', [W.HWND], W.BOOL), ('SetForegroundWindow', [W.HWND], W.BOOL), ('ShowWindow', [W.HWND, ctypes.c_int], W.BOOL),
        ('EnumWindows', [EACH, W.LPARAM], W.BOOL), ('EnumChildWindows', [W.HWND, EACH, W.LPARAM], W.BOOL), ('GetWindow', [W.HWND, W.UINT], W.HWND),
        ('GetDpiForWindow', [W.HWND], W.UINT), ('OpenInputDesktop', [W.DWORD, W.BOOL, W.DWORD], W.HANDLE), ('CloseDesktop', [W.HANDLE], W.BOOL),
        ('GetUserObjectInformationW', [W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD, ctypes.POINTER(W.DWORD)], W.BOOL)):
    getattr(user32, f).argtypes, getattr(user32, f).restype = args, back
kernel32.OpenProcess.argtypes, kernel32.OpenProcess.restype = [W.DWORD, W.BOOL, W.DWORD], W.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes, kernel32.CloseHandle.argtypes = [W.HANDLE, W.DWORD, W.LPWSTR, ctypes.POINTER(W.DWORD)], [W.HANDLE]


@dataclass
class Window:
    hwnd: int
    title: str
    process: str  # file name in small letters; empty when Windows does not say
    cls: str
    rect: tuple
    pid: int = 0
    small: bool = False  # minimised


def _text(call, hwnd):
    b = ctypes.create_unicode_buffer(512)
    call(hwnd, b, 512)
    return b.value


def _pid(hwnd):
    n = W.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(n))
    return n.value


def _process(pid):
    h = kernel32.OpenProcess(0x1000, False, pid)  # only the right to ask for the name
    if not h: return ''
    try:
        b, n = ctypes.create_unicode_buffer(1024), W.DWORD(1024)
        return os.path.basename(b.value).lower() if kernel32.QueryFullProcessImageNameW(h, 0, b, ctypes.byref(n)) else ''
    finally: kernel32.CloseHandle(h)


def _rect(hwnd):
    r = W.RECT()
    if dwm.DwmGetWindowAttribute(W.HWND(hwnd), 9, ctypes.byref(r), ctypes.sizeof(r)): user32.GetWindowRect(hwnd, ctypes.byref(r))  # 9: without the invisible border
    return r.left, r.top, r.right, r.bottom


def window(hwnd):
    if not hwnd or not user32.IsWindow(hwnd): return None
    pid = _pid(hwnd)
    process = _process(pid)
    if process == 'applicationframehost.exe':  # a frame around a Store app: the app inside counts
        inside = []
        user32.EnumChildWindows(hwnd, EACH(lambda h, _: inside.append(h) or True), 0)
        process = next((p for p in (_process(_pid(h)) for h in inside if _pid(h) != pid) if p), process)
    return Window(hwnd, _text(user32.GetWindowTextW, hwnd), process, _text(user32.GetClassNameW, hwnd), _rect(hwnd), pid, bool(user32.IsIconic(hwnd)))


def foreground(): return window(user32.GetForegroundWindow())


def _hidden(hwnd):
    """Store apps keep windows that count as visible but are not on the screen."""
    n = W.DWORD()
    dwm.DwmGetWindowAttribute(W.HWND(hwnd), 14, ctypes.byref(n), 4)
    return bool(n.value)


def windows():
    """Every window on the screen, the front one first. Minimised ones are included."""
    found = []
    user32.EnumWindows(EACH(lambda h, _: found.append(h) or True), 0)
    out = []
    for h in found:
        if not user32.IsWindowVisible(h) or _hidden(h): continue
        w = window(h)
        if w and w.cls not in ('Progman', 'WorkerW', 'Shell_TrayWnd', 'Shell_SecondaryTrayWnd', GLOW) and (w.small or w.rect[2] - w.rect[0] > 8 and w.rect[3] - w.rect[1] > 8): out.append(w)
    return out


def popups(target):
    """Open menus, lists and small windows that belong to the same program as this window."""
    return [w for w in windows() if w.pid == target.pid and w.hwnd != target.hwnd and not w.small
            and (w.cls in ('#32768', 'ComboLBox') or user32.GetWindow(w.hwnd, 4) == target.hwnd)]


def locked():
    """True while Windows shows its own secure screen: a permission prompt, the lock screen or the sign-in."""
    h = user32.OpenInputDesktop(0, False, 1)
    if not h: return True
    try:
        b, n = ctypes.create_unicode_buffer(64), W.DWORD()
        return not user32.GetUserObjectInformationW(h, 2, b, 128, ctypes.byref(n)) or b.value.lower() != 'default'
    finally: user32.CloseDesktop(h)
