"""The safety rules, enforced here in code and not only asked for in the prompt. Every action passes check() before it happens,
and every key and click passes assert_foreground_ok() while it happens."""
import ipaddress, os, re, shutil, uuid
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import brain, files
from . import inputs

ACTIONS = ('click', 'double_click', 'triple_click', 'right_click', 'middle_click', 'move', 'type', 'key', 'hold_key', 'scroll', 'drag', 'wait', 'zoom', 'element_click', 'element_type', 'switch_window', 'open_app', 'open_url')
LOOK = ('zoom', 'wait', 'switch_window')  # all that Look mode can do
NOT_FIELDS = ('Button', 'SplitButton', 'MenuItem', 'CheckBox', 'RadioButton', 'Hyperlink', 'TabItem')  # typing there would press them first
CLICKS = ('click', 'double_click', 'triple_click', 'right_click', 'middle_click', 'element_click')
KEYED, GOES = ('key', 'hold_key'), ('switch_window', 'open_app', 'open_url')

OWN_TITLE = 'Nvidia Orchestration Room'   # the title of this app's page: the Allow buttons are in it
# These can never be touched, whatever Settings says: this app, other AI apps with Allow buttons of their own, terminals and
# other places where typing means running a program, Windows' security windows, and password managers.
BLOCKED_PROCESSES = frozenset('''aldra.exe aldra-backend.exe claude.exe windowsterminal.exe wt.exe cmd.exe powershell.exe powershell_ise.exe pwsh.exe conhost.exe
    openconsole.exe wsl.exe bash.exe mintty.exe git-bash.exe taskmgr.exe regedit.exe mmc.exe consent.exe credentialuibroker.exe logonui.exe lockapp.exe
    securityhealthui.exe 1password.exe bitwarden.exe keepass.exe keepassxc.exe lastpass.exe dashlane.exe'''.split())
VAULTS = {'1password.exe', 'bitwarden.exe', 'keepass.exe', 'keepassxc.exe', 'lastpass.exe', 'dashlane.exe'}  # never in a picture either
SECURE_PROCESSES = {'consent.exe', 'credentialuibroker.exe', 'logonui.exe', 'lockapp.exe'}
SECURE_TITLES = re.compile(r'user account control|windows security|\bsign[ -]?in\b|\blog[ -]?in\b', re.I)
SHIELD_TITLES = re.compile(r'^(user account control|windows security)\b', re.I)
RUN_BOX = re.compile(r'^run$', re.I)      # Windows' Run window belongs to Explorer
BLOCKED_APPS = re.compile(r'terminal|command prompt|power ?shell|registry editor|task manager|\bbash\b|\bwsl\b|ubuntu|computer management|group policy|aldra|claude|nvidia orchestration|'
                          r'1password|bitwarden|keepass|lastpass|dashlane', re.I)

RISKY = re.compile(r"\b(send|submit|post|publish|share|upload|buy|pay|purchase|(place|confirm|complete)?\s*order|checkout|check out|delete|remove|erase|format|uninstall|install|confirm|"
                   r"sign ?out|log ?out|transfer|apply|save as|overwrite|replace|don'?t save|discard|reset|restart|shut ?down|empty|accept|agree|allow|approve|authori[sz]e|"
                   r"reply|run anyway|unsubscribe|subscribe|yes)(s|es|ed|ing)?\b", re.I)
RISKY_TITLE = re.compile(r'\b(save as|confirm|overwrite|replace|delete|uninstall|install|setup|checkout|payment|order)\b', re.I)
CHAT = re.compile(r'^(outlook|olk|hxoutlook|teams|ms-teams|slack|discord|whatsapp|telegram|signal|thunderbird|messenger|skype|zoom)\b', re.I)
CHAT_TITLE = re.compile(r'\b(mail|gmail|inbox|outlook|whatsapp|messenger|telegram|chat|teams|slack|discord|compose|new message|chatgpt|claude|gemini)\b', re.I)
BROWSERS = {'chrome.exe', 'msedge.exe', 'firefox.exe', 'brave.exe', 'opera.exe', 'vivaldi.exe', 'arc.exe'}
SEARCH = re.compile(r'search|address|find|filter|url|look up', re.I)
RUNNERS = {'explorer.exe', 'searchhost.exe', 'startmenuexperiencehost.exe', 'searchapp.exe'}  # Enter can start a program there
CODE = re.compile(r'\b(code|otp|2fa|verification|verify|passcode|pin|security number|cvc|cvv)\b', re.I)
NO_KEYS = {'ctrl+alt+delete', 'ctrl+shift+esc', 'ctrl+alt+esc', 'ctrl+esc', 'alt+esc', 'alt+space', 'shift+f10'}
WIN_OK = {'win+up', 'win+down', 'win+left', 'win+right'}
ASK_KEYS = {'alt+f4': 'This closes the window.', 'ctrl+w': 'This closes a tab or window.', 'ctrl+v': 'This pastes what is on your clipboard.', 'shift+insert': 'This pastes what is on your clipboard.'}

# Only for Auto mode, where nobody looks at a card before the action: what a card would have caught of the hard limits.
WARNING = re.compile(r'windows protected your pc|security warning|smart ?screen', re.I)  # Windows asks whether a program may run
SECRET_FIELD = re.compile(r'pass ?(word|code|phrase)|card ?(number|no\b|holder)|name on card|expiry date|expiration date|mm ?/ ?yy|security code|\bcv[cv]2?\b', re.I)
PROGRAM = re.compile(r'\.(exe|com|bat|cmd|ps1|vbs|vbe|js|jse|wsf|hta|msc|cpl|lnk|scr|msi|reg|url|pyw?)$', re.I)


class WrongWindow(Exception):
    """Another window came to the front, so nothing more may be typed or clicked."""


@dataclass
class Action:
    type: str
    element: int = None
    x: int = None
    y: int = None
    text: str = ''
    keys: str = ''
    dx: int = 0
    dy: int = 0
    path: list = field(default_factory=list)
    region: list = None
    window: int = None
    ms: int = 0
    repeat: int = 1
    by_key: bool = False   # type, element_type: each character as a key press instead of pasting
    target: object = None  # the element it is about

    def mods(self): return self.keys.split('+') if self.type in CLICKS and self.keys else []

    def words(self):
        """The action in plain words, for the card, the log and the loop guard."""
        what = '%s "%s"' % (self.target.role, self.target.name or 'without a name') if self.target else 'the point %s, %s' % (self.x, self.y)
        if self.mods(): what += ' while holding ' + self.keys
        return {'click': 'Click ' + what, 'element_click': 'Click ' + what, 'double_click': 'Double-click ' + what, 'right_click': 'Right-click ' + what,
                'triple_click': 'Triple-click ' + what, 'middle_click': 'Middle-click ' + what, 'move': 'Move the mouse to ' + what, 'hold_key': 'Hold ' + self.keys, 'open_url': 'Open the page ' + self.text,
                'type': 'Type "%s"' % self.text, 'element_type': 'Type "%s" into %s' % (self.text, what), 'key': 'Press ' + self.keys + (' %d times' % self.repeat if self.repeat > 1 else ''),
                'scroll': 'Scroll %s' % ('up' if self.dy < 0 else 'down' if self.dy else 'sideways'), 'drag': 'Drag with the mouse', 'wait': 'Wait',
                'zoom': 'Look closer', 'switch_window': 'Bring window %s to the front' % ('"%s"' % self.text[:80] if self.window is None else self.window), 'open_app': 'Open the app "%s"' % self.text}[self.type]


@dataclass
class Decision:
    kind: str       # allow, ask, refuse
    why: str = ''
    soft: bool = False  # the user may allow this for the whole app, for this task


@dataclass
class Context:
    mode: str
    ask: str                 # risky, every
    window: object           # win.Window that the actions are about
    blocked: frozenset = frozenset()
    trusted: frozenset = frozenset()  # apps the user allowed for this task
    focused: object = None
    auto: bool = False       # the app's Auto mode: nothing is asked, but every limit stays


def number(v): return v if type(v) is int else round(v) if type(v) is float else int(v) if isinstance(v, str) and re.fullmatch(r'-?\d{1,6}', v) else None


def same_name(said, name):
    a, b = (' '.join(re.sub(r'\W+', ' ', files.redact(t)).lower().split()) or t.strip() for t in (said, name))
    return a == b or (len(a) > 20 and b.startswith(a))  # long names may be cut short


def parse(given, elements):
    """One action from the model. ValueError says what is wrong, in words for the model."""
    if not isinstance(given, dict) or given.get('action') not in ACTIONS: raise ValueError('unknown action')
    a = Action(given['action'], *(number(given.get(k)) for k in ('element', 'x', 'y')), dx=number(given.get('dx')) or 0, dy=number(given.get('dy')) or 0,
               ms=number(given.get('ms')) or 0, window=number(given.get('window')))
    a.text, a.keys = (given.get(k) if isinstance(given.get(k), str) else '' for k in ('text', 'keys'))
    a.repeat, a.by_key = min(100, max(1, number(given.get('repeat')) or 1)), given.get('by_key') is True
    if a.element is not None:  # models often write click with a number instead of element_click
        a.type = {'click': 'element_click', 'type': 'element_type'}.get(a.type, a.type)
        a.target = next((e for e in elements if e.id == a.element), None)
        if not a.target: raise ValueError('there is no item %d' % a.element)
        said = given['name'].strip() if isinstance(given.get('name'), str) else ''  # a cross-check: models often take the number of the line above or below
        if a.target.name and not said: raise ValueError('give the name of item %d as well, exactly as in the list' % a.element)
        if a.target.name and not same_name(said, a.target.name):
            right = [e for e in elements if e.name and same_name(said, e.name)]
            if len(right) != 1: raise ValueError('item %d is "%s", not "%s"' % (a.element, a.target.name, said[:80]))
            a.target, a.element = right[0], right[0].id  # only one item has this name, so that is the one meant
        a.x = a.y = None  # the number counts, not a guessed position
    if a.type in ('element_click', 'element_type') and not a.target: raise ValueError('%s needs the number of an item' % a.type)
    if a.type == 'element_type' and a.target.role in NOT_FIELDS: raise ValueError('item %d is a %s, not a text field. Use element_click to press it, or type to send keys to the window' % (a.element, a.target.role))
    if a.type in CLICKS + ('move',) and not a.target and (a.x is None or a.y is None): raise ValueError('%s needs an item number, or x and y' % a.type)
    if a.type in CLICKS and a.keys:
        a.keys = '+'.join(inputs.combo(a.keys))
        if any(k not in ('ctrl', 'shift', 'alt') for k in a.keys.split('+')): raise ValueError('with a click, keys can only be ctrl, shift or alt')
    if a.type in ('type', 'element_type', 'open_app', 'open_url') and not a.text: raise ValueError('%s needs text' % a.type)
    if len(a.text) > 4000: raise ValueError('at most 4000 characters fit in one action')
    if a.type in KEYED: a.keys = '+'.join(inputs.combo(a.keys))
    if a.type == 'key' and a.repeat > 1 and (a.keys in ASK_KEYS or a.keys.startswith('alt+')): raise ValueError('%s cannot be repeated' % a.keys)
    if a.type == 'open_url': a.text = address(a.text)
    if a.type == 'switch_window' and a.window is None and not a.text.strip(): raise ValueError('switch_window needs the number of a window, or part of its title')
    if a.type == 'zoom':
        a.region = [number(v) for v in given['region']] if isinstance(given.get('region'), list) and len(given['region']) == 4 else None
        if not a.region or None in a.region or a.region[2] - a.region[0] < 4 or a.region[3] - a.region[1] < 4: raise ValueError('zoom needs region [x0, y0, x1, y1]')
    if a.type == 'drag':
        path = given.get('path') if isinstance(given.get('path'), list) else []
        a.path = [(number(p.get('x')), number(p.get('y'))) for p in path[:20] if isinstance(p, dict)]
        if len(a.path) < 2 or any(None in p for p in a.path): raise ValueError('drag needs a path of at least two points with x and y')
    return a


def address(text):
    """A web address that may be opened. ValueError for anything that is not a public page, such as a file, a command or a device at home."""
    t = text.strip()
    if '://' not in t and re.match(r'[\w-]+(\.[\w-]+)+(/|$)', t): t = 'https://' + t
    try:
        u = urlsplit(t)
        host = (u.hostname or '').rstrip('.')
        u.port
    except ValueError: raise ValueError('this is not a web address') from None
    if u.scheme not in ('http', 'https') or not host or len(t) > 2000 or re.search(r'[\s\x00-\x1f"<>|^`{}\\]', t): raise ValueError('open_url needs a web address that begins with https://')
    if '@' in u.netloc: raise ValueError('addresses with a name or password in them are not opened')
    try: inside = not ipaddress.ip_address(host).is_global
    except ValueError: inside = '.' not in host or host.endswith(('.localhost', '.local', '.internal', '.lan', '.home', '.arpa')) or re.search(r'(^|\.)(\d+|0x[\da-f]*)$', host) is not None
    if inside: raise ValueError('addresses on this PC or a private network are not opened')
    return t


def own(w): return OWN_TITLE.lower() in w.title.lower()


def blocked(w, more=frozenset()):
    """Why this window is off limits, or ''."""
    if own(w): return 'this is the app itself, where you give your permission'
    if not w.process: return 'Windows does not say which program this is'
    if w.admin: return 'it runs as administrator'
    if w.process in BLOCKED_PROCESSES: return w.process + ' is always off limits'
    if w.process in more: return w.process + ' is on your list of blocked apps'
    if w.process == 'explorer.exe' and RUN_BOX.match(w.title): return "Windows' Run window is always off limits"
    return ''


def hidden(w, more=frozenset()):
    """Windows that are black in every picture: password managers and the apps on the user's own list."""
    return w.process in VAULTS or w.process in more


def find(words, windows):
    """The windows meant by these words, best first: the whole title, the program, such as chrome, or part of the title."""
    q = ' '.join(words.lower().split())
    for fits in (lambda w: w.title.lower() == q, lambda w: w.process.rsplit('.', 1)[0] == q.replace(' ', ''), lambda w: q in w.title.lower(), lambda w: w.process and w.process.rsplit('.', 1)[0] in q.split()):
        got = [w for w in windows if q and fits(w)]
        if got: return got
    return []


def shield(w):
    """Which security window of Windows this is, or ''. Nothing may be done until the user has closed it."""
    if not w or own(w): return ''
    if w.process in SECURE_PROCESSES or SHIELD_TITLES.search(w.title): return 'a security window'
    return 'a window that runs as administrator ("%s")' % w.title[:80] if w.admin else ''


def secure(w, locked=False):
    """A Windows security prompt or a sign-in: the whole task ends there, and the user takes over."""
    return locked or bool(w and (w.process in SECURE_PROCESSES or SECURE_TITLES.search(w.title) and not own(w)))


def card_number(text):
    d = [int(c) for c in re.sub(r'[ -]', '', text) if c.isdigit()]
    if not 13 <= len(d) <= 19 or re.search(r'[^\d -]', text.strip()): return False
    return sum(d[-1::-2]) % 10 == -sum(sum(divmod(2 * x, 10)) for x in d[-2::-2]) % 10


def check(a, ctx):
    """What may happen with one action. In Auto mode a question becomes a yes, or a no where it kept a hard limit."""
    d = judge(a, ctx)
    if not ctx.auto or d.kind == 'refuse' or ctx.mode != 'control': return d
    why = auto_limit(a, ctx)
    return Decision('refuse', why) if why else Decision('allow', 'Auto mode. ' + d.why if d.why else '')


def auto_limit(a, ctx):
    w, typing = ctx.window, a.type in ('type', 'element_type')
    if a.type in ('zoom', 'wait') + GOES: return ''
    if w.process == 'smartscreen.exe' or WARNING.search(w.title): return 'This is a security warning of Windows. The user has to answer it.'
    into = a.target or (ctx.focused if typing or a.type in KEYED else None)
    if typing and into and SECRET_FIELD.search(into.name): return 'This field is for a password or card details. The user has to type that.'
    if w.process in RUNNERS and ('\n' in a.text if typing else a.type in KEYED and a.keys.split('+')[-1] == 'enter'):
        if w.process != 'explorer.exe': return 'Enter starts a program here. Use open_app instead.'
        if not into: return 'It is not clear what Enter would do here. Click on the item first.'
        field = into.role in ('Edit', 'ComboBox') and not re.search(r'search', into.name, re.I)
        if field and any(runs(t) for t in ([into.value + a.text] + a.text.split('\n') if typing else [into.value])): return 'This would run a command. Use open_app to start a program.'
    return ''


def runs(text):
    """Whether the address bar of Explorer would start a program with this text, such as a terminal. A folder is fine."""
    t = os.path.expandvars(text.strip())
    if not t or os.path.isdir(t.strip('"')): return False
    first = t[1:].split('"')[0] if t[0] == '"' else t.split()[0]
    return any(PROGRAM.search(x) for x in (first, t)) or os.path.basename(first).lower() + '.exe' in BLOCKED_PROCESSES or bool(shutil.which(first))


def judge(a, ctx):
    """The rules of Manual mode."""
    w = ctx.window
    if ctx.mode not in ('look', 'control'): return Decision('refuse', 'Screen control is switched off.')
    if ctx.mode == 'look' and a.type not in LOOK: return Decision('refuse', 'Only looking is allowed. The user can allow more in Settings, under Screen control.')
    if a.type in ('zoom', 'wait', 'switch_window'): return Decision('allow')
    if a.type == 'open_app':
        if BLOCKED_APPS.search(a.text): return Decision('refuse', 'This program is always off limits.')
        return Decision('ask', 'You want to be asked before every action.', True) if ctx.ask == 'every' else Decision('allow')
    if a.type == 'open_url':
        if brain.secret(a.text): return Decision('refuse', 'Not opened, because %s.' % brain.secret(a.text))
        return Decision('ask', 'You want to be asked before every action.') if ctx.ask == 'every' else Decision('allow')
    if not w: return Decision('refuse', 'There is no window to work in.')
    why = blocked(w, ctx.blocked)
    if why: return Decision('refuse', 'Not in this window: %s.' % why)
    if secure(w): return Decision('refuse', 'This is a sign-in or security window. The user has to do that.')
    t, typing = a.target, a.type in ('type', 'element_type')
    into = t or (ctx.focused if typing or a.type in KEYED else None)
    if typing:
        if into and into.password: return Decision('refuse', 'Passwords are never typed. The user has to do that.')
        if card_number(a.text): return Decision('refuse', 'This looks like a card number. The user has to type that.')
        if re.fullmatch(r'\s*\d{4,8}\s*', a.text) and CODE.search((into.name if into else '') + ' ' + w.title): return Decision('refuse', 'This looks like a security code. The user has to type that.')
        if brain.secret(a.text): return Decision('refuse', 'Not typed, because %s.' % brain.secret(a.text))
        if w.process in RUNNERS and '\n' in a.text: return Decision('ask', 'Enter can start a program here.')
        if '\n' in a.text and sends(w): return Decision('ask', 'Enter can send a message here.')
    if a.type in KEYED:
        no = key_rule(a, w, into)
        if no: return no
    if a.type in CLICKS:
        if t and RISKY.search(t.name): return Decision('ask', 'This button may do something that cannot be taken back.')
        if RISKY_TITLE.search(w.title) and w.process not in BROWSERS: return Decision('ask', 'This window may do something that cannot be taken back.')
        if RISKY_TITLE.search(w.title): soft = Decision('ask', 'This page may do something that cannot be taken back.', True)
        elif not t or not t.name: soft = Decision('ask', 'The app cannot tell what is at this place.', True)
        else: soft = None
        if soft and w.process not in ctx.trusted: return soft
    if a.type == 'drag' and w.process not in ctx.trusted: return Decision('ask', 'Dragging can move things.', w.process != 'explorer.exe')
    if ctx.ask == 'every' and w.process not in ctx.trusted: return Decision('ask', 'You want to be asked before every action.', True)
    return Decision('allow')


def sends(w): return bool(CHAT.search(w.process) or CHAT_TITLE.search(w.title))


def key_rule(a, w, into):
    k = a.keys
    if k in NO_KEYS or k.split('+')[0] == 'win' and k not in WIN_OK: return Decision('refuse', 'This key is not allowed. Use switch_window or open_app instead.')
    if k in ASK_KEYS: return Decision('ask', ASK_KEYS[k], True)
    if k in ('delete', 'shift+delete', 'ctrl+d') and (w.process == 'explorer.exe' or sends(w)): return Decision('ask', 'This deletes something.')
    if k.split('+')[-1] in ('enter', 'space'):
        if into and into.role in ('Button', 'SplitButton', 'MenuItem', 'Hyperlink') and RISKY.search(into.name): return Decision('ask', 'This button may do something that cannot be taken back.')
    if k.split('+')[-1] == 'enter':
        if w.process in RUNNERS: return Decision('ask', 'Enter can start a program here.')
        if sends(w): return Decision('ask', 'Enter can send a message here.')
        if RISKY_TITLE.search(w.title): return Decision('ask', 'Enter confirms this window.')
        if w.process in BROWSERS and not (into and SEARCH.search(into.name)): return Decision('ask', 'Enter can send a form here.', True)
    return None


# ---------- the window that is allowed right now ----------
EXPECTED, IN_FRONT = [None], [None]  # the window the actions were chosen for; how to ask which one is in front


def assert_foreground_ok():
    now, want = IN_FRONT[0](), EXPECTED[0]
    if not now or not want or (now.hwnd, now.pid) != (want.hwnd, want.pid) or own(now) or blocked(now) or secure(now):
        raise WrongWindow('another window came to the front')


class ScreenPlan:
    """What the approval card shows. run does the action, after checking that nothing changed since the card appeared."""
    kind, to = 'screen', ''

    def __init__(self, action, window, picture, soft, still, run):
        self.id, self.action, self.window, self.app = uuid.uuid4().hex[:12], action, window, soft
        self.title, self.path = 'Screen: ' + action.words()[:300], '%s (%s)' % (window.title[:120] or 'No title', window.process or 'unknown program')
        self.note, self.preview, self.still, self.run, self.whole_app = '', picture, still, run, False

    def go(self):
        why = self.still()
        if why: return 'Not done: %s. Look again.' % why
        return self.run()
