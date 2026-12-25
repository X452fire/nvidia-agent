"""Mouse and keyboard through SendInput. Every function first asks CHECK whether the right window is still in front."""
import ctypes, math, time
from ctypes import wintypes as W

from . import clip, dpi, scale

user32 = dpi.user32
CHECK = [None]   # set by the agent; raises when input would reach the wrong window
LAST = [None]    # where the mouse was left, so a move by the user can be noticed
MARK = 0x4E564147  # goes along with everything sent here, so takeover.py can tell it from the user's own input
SENT_AT = [0.0]  # when something was last sent
PACE = .02       # seconds between two real key presses: faster ones got lost in Notepad


class Mouse(ctypes.Structure):
    _fields_ = [('dx', W.LONG), ('dy', W.LONG), ('data', W.DWORD), ('flags', W.DWORD), ('time', W.DWORD), ('extra', ctypes.c_size_t)]
class Key(ctypes.Structure):
    _fields_ = [('vk', W.WORD), ('scan', W.WORD), ('flags', W.DWORD), ('time', W.DWORD), ('extra', ctypes.c_size_t)]
class Either(ctypes.Union):
    _fields_ = [('mouse', Mouse), ('key', Key)]
class Input(ctypes.Structure):
    _fields_ = [('type', W.DWORD), ('u', Either)]


KEYS = {'enter': 13, 'return': 13, 'tab': 9, 'esc': 27, 'escape': 27, 'space': 32, 'backspace': 8, 'delete': 46, 'del': 46, 'insert': 45, 'home': 36, 'end': 35,
        'pageup': 33, 'pgup': 33, 'pagedown': 34, 'pgdn': 34, 'up': 38, 'down': 40, 'left': 37, 'right': 39, 'ctrl': 17, 'control': 17, 'shift': 16, 'alt': 18,
        'win': 91, 'plus': 0xBB, 'minus': 0xBD, 'comma': 0xBC, 'period': 0xBE, **{'f%d' % i: 111 + i for i in range(1, 13)},
        **{c: ord(c.upper()) for c in 'abcdefghijklmnopqrstuvwxyz0123456789'},
        **dict(zip("-=,.;/`[\\]'", (0xBD, 0xBB, 0xBC, 0xBE, 0xBA, 0xBF, 0xC0, 0xDB, 0xDC, 0xDD, 0xDE)))}
HOLD = ('ctrl', 'control', 'shift', 'alt', 'win')
WIDE = {33, 34, 35, 36, 37, 38, 39, 40, 45, 46, 91}  # keys that Windows wants marked as extended
BUTTONS = {'left': (2, 4), 'right': (8, 16), 'middle': (32, 64)}


def combo(text):
    """'Ctrl+S' as ['ctrl', 's']. ValueError for keys that do not exist."""
    names = [n.strip() for n in text.lower().replace(' ', '').split('+') if n.strip()]
    if not names or any(n not in KEYS for n in names) or any(n not in HOLD for n in names[:-1]): raise ValueError('unknown key: ' + text[:40])
    return [{'control': 'ctrl', 'return': 'enter', 'escape': 'esc', 'del': 'delete'}.get(n, n) for n in names]


def _check():
    if CHECK[0] is None: raise RuntimeError('input without a safety check')
    CHECK[0]()


def _send(*items):
    SENT_AT[0] = time.monotonic()
    if user32.SendInput(len(items), (Input * len(items))(*items), ctypes.sizeof(Input)) != len(items): raise OSError('Windows did not accept the input')


def _mouse(flags, x=0, y=0, data=0): return Input(0, Either(mouse=Mouse(x, y, data & 0xFFFFFFFF, flags, 0, MARK)))
def _key(vk, up=False): return Input(1, Either(key=Key(vk, 0, (2 if up else 0) | (1 if vk in WIDE else 0), 0, MARK)))


def cursor():
    p = W.POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def _to(px, py):
    _send(_mouse(0x8000 | 0x4000 | 1, *scale.to_absolute(px, py, dpi.virtual())))  # absolute, over all screens, move
    LAST[0] = px, py


def move(px, py):
    _check()
    _to(px, py)


def glide(px, py):
    """To a place in a short, visible movement, at most a tenth of a second."""
    x, y = cursor()
    n = min(8, int(math.hypot(px - x, py - y) // 40))
    for i in range(1, n):
        _check()
        part = i / n * (2 - i / n)  # slower towards the end
        _to(round(x + (px - x) * part), round(y + (py - y) * part))
        time.sleep(.012)
    move(px, py)


def click(px, py, button='left', count=1):
    move(px, py)
    time.sleep(0.03)
    _check()
    down, up = BUTTONS[button]
    for _ in range(count):
        _send(_mouse(down), _mouse(up))
        time.sleep(0.05)


def drag(path):
    move(*path[0])
    time.sleep(.06)
    _check()
    _send(_mouse(2))
    try:
        time.sleep(.06)  # programs only take it for dragging when the button is down for a moment
        for (x0, y0), (x1, y1) in zip(path, path[1:]):
            for i in range(1, 21):
                _check()
                _to(round(x0 + (x1 - x0) * i / 20), round(y0 + (y1 - y0) * i / 20))
                time.sleep(0.012)
        time.sleep(.06)
    finally: _send(_mouse(4))


def scroll(px, py, dx=0, dy=0):
    """In notches. Negative dy is up."""
    move(px, py)
    if dy: _send(_mouse(0x800, data=-dy * 120))
    if dx: _send(_mouse(0x1000, data=dx * 120))


def type_text(text, stopped=lambda: False):
    for i, c in enumerate(text.replace('\r\n', '\n')):
        if i % 8 == 0:
            if stopped(): return
            _check()
        if c in '\n\t':
            _send(_key(13 if c == '\n' else 9), _key(13 if c == '\n' else 9, True))
        else:
            b = c.encode('utf-16-le')  # two halves for characters such as emoji
            units = [int.from_bytes(b[k:k + 2], 'little') for k in range(0, len(b), 2)]
            _send(*[Input(1, Either(key=Key(0, u, 4, 0, MARK))) for u in units], *[Input(1, Either(key=Key(0, u, 6, 0, MARK))) for u in units])
        time.sleep(0.008)


def press_text(text):
    """Character by character with the real keys of the keyboard layout in use, for programs that react to each key. Characters without a key go as Unicode."""
    layout = user32.GetKeyboardLayout(user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None))
    for c in text.replace('\r\n', '\n'):
        _check()
        keys = _keys_for(c, layout)
        if keys:
            down = [Input(1, Either(key=Key(vk, user32.MapVirtualKeyW(vk, 0), 0, 0, MARK))) for vk in keys]
            up = [Input(1, Either(key=Key(vk, user32.MapVirtualKeyW(vk, 0), 2, 0, MARK))) for vk in reversed(keys)]
            _send(*down, *up)
        else:
            b = c.encode('utf-16-le')
            units = [int.from_bytes(b[k:k + 2], 'little') for k in range(0, len(b), 2)]
            _send(*[Input(1, Either(key=Key(0, u, 4, 0, MARK))) for u in units], *[Input(1, Either(key=Key(0, u, 6, 0, MARK))) for u in units])
        time.sleep(PACE)


def _keys_for(c, layout):
    """The keys that make this character, such as [shift, a]. None when the layout has none, or only one that waits for a second key (accents)."""
    if c in '\n\t': return [13 if c == '\n' else 9]
    if len(c.encode('utf-16-le')) != 2: return None
    n = user32.VkKeyScanExW(c, layout)
    vk, state = n & 0xFF, n >> 8 & 0xFF
    if n == -1 or vk == 0xFF or state > 7 or user32.MapVirtualKeyExW(vk, 2, layout) & 0x80000000: return None
    if c.isalpha() and user32.GetKeyState(20) & 1: state ^= 1  # caps lock is on
    return [k for bit, k in ((1, 16), (2, 17), (4, 18)) if state & bit] + [vk]


def paste(text, arrived=None):
    """Puts a text in through the clipboard, whose content is put back afterwards. arrived() says whether the program has taken it; without it
    there is a pause instead. False: the text did not get there."""
    saved = clip.save()
    if saved is None: return False  # it could not be put back, so it stays untouched
    _check()
    ours = clip.put(text)
    try:
        if ours is None: return False
        key('ctrl+v')
        end = time.monotonic() + (1.5 if arrived else .6)
        while time.monotonic() < end:
            if arrived and arrived(): return True
            time.sleep(.04)
        return not arrived
    finally: clip.restore(saved, ours) if ours is not None else clip.restore(saved, user32.GetClipboardSequenceNumber())


def held(names, act):
    """Does act() while these keys are down. They are let go of in any case."""
    down = []
    try:
        for n in names:
            _check()
            _send(_key(KEYS[n]))
            down.append(n)
        act()
    finally:
        for n in reversed(down): _send(_key(KEYS[n], True))


def hold(text, seconds):
    def rest():
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            _check()
            time.sleep(min(.05, max(0, end - time.monotonic())))
    held(combo(text), rest)


def key(text):
    names = combo(text)
    _check()
    held = []
    try:
        for n in names[:-1]:
            _send(_key(KEYS[n]))
            held.append(n)
        _send(_key(KEYS[names[-1]]), _key(KEYS[names[-1]], True))
    finally:
        for n in reversed(held): _send(_key(KEYS[n], True))


for f, args, back in (('GetKeyboardLayout', [W.DWORD], ctypes.c_void_p), ('VkKeyScanExW', [W.WCHAR, ctypes.c_void_p], ctypes.c_short), ('MapVirtualKeyExW', [W.UINT, W.UINT, ctypes.c_void_p], W.UINT),
                      ('MapVirtualKeyW', [W.UINT, W.UINT], W.UINT), ('GetKeyState', [ctypes.c_int], ctypes.c_short), ('GetClipboardSequenceNumber', [], W.DWORD)):
    getattr(user32, f).argtypes, getattr(user32, f).restype = args, back


def nudge():
    """A mouse event that moves nothing. After it Windows lets this program bring a window to the front."""
    _send(_mouse(1))
