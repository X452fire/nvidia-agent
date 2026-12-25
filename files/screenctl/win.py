"""Windows itself: which windows there are, whose they are, and which one is in front."""
import ctypes, os, time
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
user32.WindowFromPoint.argtypes, user32.WindowFromPoint.restype = [W.POINT], W.HWND
user32.GetAncestor.argtypes, user32.GetAncestor.restype = [W.HWND, W.UINT], W.HWND
user32.GetWindowLongW.argtypes, user32.GetWindowLongW.restype = [W.HWND, ctypes.c_int], ctypes.c_long
user32.AttachThreadInput.argtypes, user32.BringWindowToTop.argtypes = [W.DWORD, W.DWORD, W.BOOL], [W.HWND]
advapi32, kernel32.GetCurrentProcess.restype = ctypes.WinDLL('advapi32', use_last_error=True), W.HANDLE
advapi32.OpenProcessToken.argtypes, advapi32.GetTokenInformation.argtypes = [W.HANDLE, W.DWORD, ctypes.POINTER(W.HANDLE)], [W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD, ctypes.POINTER(W.DWORD)]
advapi32.GetSidSubAuthorityCount.argtypes, advapi32.GetSidSubAuthorityCount.restype = [ctypes.c_void_p], ctypes.POINTER(ctypes.c_ubyte)
advapi32.GetSidSubAuthority.argtypes, advapi32.GetSidSubAuthority.restype = [ctypes.c_void_p, W.DWORD], ctypes.POINTER(W.DWORD)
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
    admin: bool = False  # runs with more rights than this app, so Windows would drop every click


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


LEVELS = {}  # {(pid, program): whether it has more rights}


def _level(process):
    token = W.HANDLE()
    if not advapi32.OpenProcessToken(process, 8, ctypes.byref(token)): return 0x3000 if ctypes.get_last_error() == 5 else None  # not even this is allowed: more rights than this app
    try:
        n, b = W.DWORD(), ctypes.create_string_buffer(256)
        if not advapi32.GetTokenInformation(token, 25, b, 256, ctypes.byref(n)): return None
        sid = ctypes.c_void_p.from_buffer(b).value
        return advapi32.GetSidSubAuthority(sid, advapi32.GetSidSubAuthorityCount(sid).contents.value - 1).contents.value
    finally: kernel32.CloseHandle(token)


def _admin(pid, process):
    """Whether this program runs as administrator while this app does not."""
    if (pid, process) not in LEVELS:
        if len(LEVELS) > 500: LEVELS.clear()
        h = kernel32.OpenProcess(0x1000, False, pid)
        theirs = _level(h) if h else None
        if h: kernel32.CloseHandle(h)
        LEVELS[pid, process] = theirs is not None and theirs > (_level(kernel32.GetCurrentProcess()) or 0x2000)
    return LEVELS[pid, process]


def _rect(hwnd):
    r = W.RECT()
    if dwm.DwmGetWindowAttribute(W.HWND(hwnd), 9, ctypes.byref(r), ctypes.sizeof(r)): user32.GetWindowRect(hwnd, ctypes.byref(r))  # 9: without the invisible border
    return r.left, r.top, r.right, r.bottom


def window(hwnd):
    if not hwnd or not user32.IsWindow(hwnd): return None
    pid = _pid(hwnd)
    process = host = _process(pid)
    if process == 'applicationframehost.exe':  # a frame around a Store app: the app inside counts
        inside = []
        user32.EnumChildWindows(hwnd, EACH(lambda h, _: inside.append(h) or True), 0)
        process = next((p for p in (_process(_pid(h)) for h in inside if _pid(h) != pid) if p), process)
    cls = _text(user32.GetClassNameW, hwnd)
    title = '' if cls == GLOW else _text(user32.GetWindowTextW, hwnd)  # asking the glow would wait until its own thread answers, a tenth of a second each time
    return Window(hwnd, title, process, cls, _rect(hwnd), pid, bool(user32.IsIconic(hwnd)), _admin(pid, host))


def foreground(): return window(user32.GetForegroundWindow())
def at(x, y): return window(user32.GetAncestor(user32.WindowFromPoint(W.POINT(x, y)), 2))


def see_through(hwnd):
    """Overlays: they may let what is behind them show, so they never count as covering it."""
    return bool(user32.GetWindowLongW(hwnd, -20) & 0x80020)  # layered or click-through


def is_front(hwnd):
    """Whether this window, or a dialog that belongs to it, is the one in front on the real screen."""
    h = user32.GetForegroundWindow()
    return bool(h) and (h == hwnd or user32.GetAncestor(h, 3) == hwnd)


def bring_front(hwnd):
    """Asks Windows for it. If Windows refuses, once more with the input of the window in front attached, as the taskbar does."""
    def there(seconds=.15):
        end = time.monotonic() + seconds
        while not is_front(hwnd):
            if time.monotonic() > end: return False
            time.sleep(.01)
        return True
    user32.SetForegroundWindow(hwnd)
    if there(): return True
    front, me = user32.GetForegroundWindow(), kernel32.GetCurrentThreadId()
    other = user32.GetWindowThreadProcessId(front, None) if front else 0
    if other and other != me and user32.AttachThreadInput(me, other, True):
        try:
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        finally: user32.AttachThreadInput(me, other, False)
    return there()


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


def barrier():
    """What Windows shows instead of the normal screen, in words, or ''."""
    h = user32.OpenInputDesktop(0, False, 1)
    if not h: return 'its lock screen or a permission prompt'
    try:
        b, n = ctypes.create_unicode_buffer(64), W.DWORD()
        name = b.value.lower() if user32.GetUserObjectInformationW(h, 2, b, 128, ctypes.byref(n)) else ''
    finally: user32.CloseDesktop(h)
    return '' if name == 'default' else 'the screen saver' if name == 'screen-saver' else 'its lock screen or a permission prompt'
