"""What Windows knows about the buttons, fields and texts of a window (UI Automation), read in one go.

All calls run on one thread of their own with a time limit, because a program that hangs would otherwise hang this app too.
"""
import logging, queue, sys, threading, time
from dataclasses import dataclass, field

log = logging.getLogger('room')

LIMIT, TEXTS, TEXT_CHARS, WAIT = 80, 60, 3000, 3
FIRST = 11  # item numbers have two digits: models mixed up item 5 with the button "Five" of a calculator, and now that is refused instead of a wrong click
KINDS = {50000: 'Button', 50002: 'CheckBox', 50003: 'ComboBox', 50004: 'Edit', 50005: 'Hyperlink', 50007: 'ListItem', 50011: 'MenuItem', 50013: 'RadioButton',
         50015: 'Slider', 50019: 'TabItem', 50024: 'TreeItem', 50030: 'Document', 50031: 'SplitButton', 50029: 'DataItem'}
TEXT, ROWS = 50020, ('ListItem', 'TreeItem', 'DataItem')
NAME, KIND, RECT, ENABLED, FOCUSED, PASSWORD, OFFSCREEN, VALUE, READONLY, SELECTED, TOGGLED = (
    30005, 30003, 30001, 30010, 30008, 30019, 30022, 30045, 30046, 30079, 30086)
PATTERNS = {'invoke': 10000, 'value': 10002, 'text': 10014}


@dataclass
class Element:
    id: int
    role: str
    name: str
    rect: tuple
    enabled: bool = True
    password: bool = False
    value: str = ''
    hwnd: int = 0
    patterns: list = field(default_factory=list)
    focused: bool = False
    state: str = ''     # selected, ticked, not ticked
    raw: object = None  # the live element, only for this module


class Worker:
    """The thread. After a timeout it is left behind and a new one takes over."""
    def __init__(self): self.jobs, self.lock = None, threading.Lock()

    def _loop(self, jobs):
        try:
            sys.coinit_flags = 0  # the first import sets up this thread; it must be the free-threaded kind asked for below
            import comtypes, comtypes.client
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
            lib = comtypes.client.GetModule('UIAutomationCore.dll')
            api = comtypes.client.CreateObject(lib.CUIAutomation, interface=lib.IUIAutomation)
        except Exception as e:  # without it the pictures still work
            log.warning('UI Automation does not work: %r', e)
            api = lib = None
        while True:
            fn, box, done = jobs.get()
            try: box.append(fn(api, lib) if api else None)
            except Exception as e: box.append(e)
            done.set()
            fn = box = done = None  # so nothing of the last job is kept

    def run(self, fn, wait=WAIT):
        """The result, or TimeoutError."""
        with self.lock:
            if self.jobs is None:
                self.jobs = queue.Queue()
                threading.Thread(target=self._loop, args=(self.jobs,), daemon=True, name='uia').start()
            box, done = [], threading.Event()
            self.jobs.put((fn, box, done))
            if not done.wait(wait):
                self.jobs = None
                raise TimeoutError('the program did not answer')
        if isinstance(box[0], Exception): raise box[0]
        return box[0]

WORK = Worker()


def _either(api, kinds): return api.CreateOrConditionFromArray([api.CreatePropertyCondition(KIND, k) for k in kinds])


def _read(api, hwnd, limit):
    want = api.CreateCacheRequest()
    for p in (NAME, KIND, RECT, ENABLED, FOCUSED, PASSWORD, OFFSCREEN, VALUE, READONLY, SELECTED, TOGGLED): want.AddProperty(p)
    for p in PATTERNS.values(): want.AddPattern(p)
    root = api.ElementFromHandle(hwnd)
    box = root.CurrentBoundingRectangle
    found = root.FindAllBuildCache(4, _either(api, [*KINDS, TEXT]), want)
    items, texts = [], []
    for i in range(found.Length):
        e = found.GetElement(i)
        get, r = e.GetCachedPropertyValue, e.CachedBoundingRectangle
        rect = r.left, r.top, r.right, r.bottom
        secret = bool(e.CachedIsPassword)
        if e.CachedIsOffscreen or not (e.CachedIsEnabled or secret) or r.right - r.left < 2 or r.bottom - r.top < 2: continue
        if r.right <= box.left or r.left >= box.right or r.bottom <= box.top or r.top >= box.bottom: continue
        name = ' '.join((e.CachedName or '').split())
        if e.CachedControlType == TEXT:
            if name: texts.append((rect, name))
            continue
        has = [k for k, p in PATTERNS.items() if e.GetCachedPattern(p)]
        if get(READONLY) and 'value' in has: has.remove('value')
        value = '' if secret or 50000 == e.CachedControlType else str(get(VALUE) or '')
        state = 'selected' if get(SELECTED) is True else {0: 'not ticked', 1: 'ticked'}.get(get(TOGGLED), '') if e.CachedControlType in (50002, 50000) else ''
        items.append(Element(0, KINDS[e.CachedControlType], name[:80], rect, True, secret, value[:2000], hwnd, has, bool(e.CachedHasKeyboardFocus), state, e))
    return items, texts


def _document(api, lib, items):
    """The start of the text of a document or a large field, which has no value of its own."""
    for e in items:
        if e.role in ('Document', 'Edit') and not e.value and not e.password and 'text' in e.patterns:
            try: e.value = e.raw.GetCurrentPattern(PATTERNS['text']).QueryInterface(lib.IUIAutomationTextPattern).DocumentRange.GetText(TEXT_CHARS).strip()
            except Exception as x: log.info('text of a document could not be read: %r', x)
            return


def order(items, limit=LIMIT):
    """Top to bottom, then left to right, numbered. When there are too many, the rows of lists go first: a dialog with many files must still show
    its name field and buttons. Password fields always stay in, because the picture is blacked out there."""
    place = lambda e: (e.rect[1] // 12, e.rect[0])
    items = sorted(items, key=place)
    if len(items) > limit:
        items.sort(key=lambda e: e.role in ROWS)
        items = sorted(items[:limit], key=place) + [e for e in items[limit:] if e.password]
    for i, e in enumerate(items, FIRST): e.id = i
    return items


def snapshot(hwnds, limit=LIMIT):
    """(elements, texts) of these windows. Empty when the program shows nothing or does not answer."""
    def read(api, lib):
        items, texts = [], []
        for h in hwnds:
            for attempt in (1, 2, 3):
                try:
                    a, b = _read(api, h, limit)
                    break
                except Exception as e:  # a COM error, seen while a window was still opening
                    log.info('elements not read, attempt %d: %r', attempt, e)
                    a, b = [], []
                    time.sleep(0.05)
            known = {(e.role, e.name, e.rect) for e in items}  # an open menu can also be listed under its window
            items, texts = items + [e for e in a if (e.role, e.name, e.rect) not in known], texts + b
        _document(api, lib, items)
        return items, texts
    try: got = WORK.run(read)
    except Exception as e:  # COM errors have no common base with the others; the picture still works
        log.warning('elements could not be read: %r', e)
        got = None
    items, texts = got or ([], [])
    items, out, seen, left = order(items, limit), [], {e.name for e in items}, TEXT_CHARS
    for _, t in sorted(texts, key=lambda t: (t[0][1] // 12, t[0][0])):
        if t in seen or left <= 0 or len(out) >= TEXTS: continue
        seen.add(t)
        out.append(t[:300])
        left -= len(out[-1])
    return items, out


def same(el):
    """True while the element is still there, in the same place, with the same name."""
    def look(api, lib):
        r = el.raw.CurrentBoundingRectangle
        return (r.left, r.top, r.right, r.bottom) == el.rect and ' '.join((el.raw.CurrentName or '').split())[:80] == el.name and bool(el.raw.CurrentIsEnabled)
    try: return bool(WORK.run(look))
    except Exception: return False  # gone, or it does not answer: both mean look again


def invoke(el):
    """Presses the element without the mouse. False when it cannot; then the caller clicks on it."""
    if 'invoke' not in el.patterns: return False
    def press(api, lib):
        el.raw.GetCurrentPattern(PATTERNS['invoke']).QueryInterface(lib.IUIAutomationInvokePattern).Invoke()
        return True
    try: return bool(WORK.run(press))
    except TimeoutError: return True  # it opened something that waits for an answer
    except Exception as e:
        log.info('invoke failed: %r', e)
        return False


def set_text(el, text):
    """Replaces the content of a simple field. False when that did not work, or when the content is more than one line."""
    if el.role not in ('Edit', 'ComboBox') or 'value' not in el.patterns or '\n' in el.value or '\r' in el.value or '\n' in text: return False
    def put(api, lib):
        v = el.raw.GetCurrentPattern(PATTERNS['value']).QueryInterface(lib.IUIAutomationValuePattern)
        v.SetValue(text)
        return v.CurrentValue == text
    try: return bool(WORK.run(put))
    except Exception as e:
        log.info('text could not be set: %r', e)
        return False


def focused():
    """The element that would get the keys, or None."""
    def look(api, lib):
        e = api.GetFocusedElement()
        r = e.CurrentBoundingRectangle
        return Element(0, KINDS.get(e.CurrentControlType, 'Other'), ' '.join((e.CurrentName or '').split())[:80], (r.left, r.top, r.right, r.bottom), True, bool(e.CurrentIsPassword),
                       '' if e.CurrentIsPassword else str(e.GetCurrentPropertyValue(VALUE) or '')[:2000])
    try: return WORK.run(look)
    except Exception as e:
        log.info('focus unknown: %r', e)
        return None


def point(el):
    """Where to click on the element: the place that the program names, otherwise its middle."""
    l, t, r, b = el.rect
    def look(api, lib):
        p, ok = el.raw.GetClickablePoint()
        return (p.x, p.y) if ok else None
    try: at = WORK.run(look, 1)
    except Exception: at = None  # many programs do not name one
    return at if at and l <= at[0] < r and t <= at[1] < b else ((l + r) // 2, (t + b) // 2)


def content(most=200000):
    """The text in the field that has the keyboard, to see whether something arrived. None when it cannot be read."""
    def look(api, lib):
        e = api.GetFocusedElement()
        if e.CurrentIsPassword: return None
        p = e.GetCurrentPattern(PATTERNS['text'])
        if p: return p.QueryInterface(lib.IUIAutomationTextPattern).DocumentRange.GetText(most)
        p = e.GetCurrentPattern(PATTERNS['value'])
        return p.QueryInterface(lib.IUIAutomationValuePattern).CurrentValue if p else None
    try: return WORK.run(look, 1)
    except Exception as e:
        log.info('content of the field unknown: %r', e)
        return None
