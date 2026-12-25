"""The loop: look, decide, check, act, wait until the screen is calm, look again."""
import contextlib, json, logging, re, threading, time

import attach, files
from . import audit, capture, effect, inputs, kill, marks, policy, scale, stable
from .guard import LoopGuard
from .policy import Context, ScreenPlan, WrongWindow
from .prompts import describe, system
from .win import Window

log = logging.getLogger('room')
BATCH, KEEP_PICTURES, MOST_PICTURES = 6, 2, 4
FAR, CALM, GIVE_UP = 40, 3, 1800  # pixels the user must move the mouse to take over; seconds of rest before going on; seconds until a paused task ends
WRITING, BARRIER = 3, 300        # seconds after the last key in this app's page; seconds to wait for a security window of Windows
NEWS = '[New message from the user while you were working]'
DONE = ('Done', 'Pressed', 'Typed', 'Opened')
FIELDS = ('Edit', 'Document', 'ComboBox')
SHELL = ('Progman', 'WorkerW', 'Shell_TrayWnd', 'Shell_SecondaryTrayWnd')  # the desktop and the taskbar
IN_WAY = 'Not done: another window is in the way at that place. To work in it, bring it to the front with switch_window.'
CURRENT, MAIL = [None], threading.Lock()  # the task that is running, for messages to it
_POLITE = r"(?:(?:please|ok|okay|now|hey|just|can you|could you)[ ,]*)*"
_REST = r"(?: (?:it|that|this|the|screen|task|control|controlling|clicking|typing|working|everything|mouse|right|now|please|for|a|moment|minute|second|there))*"
STOP = re.compile(_POLITE + r"(?:stop|cancel|abort|quit|halt)" + _REST + r"[ .!]*", re.I)
PAUSE = re.compile(_POLITE + r"(?:pause|wait|hold on|hang on)" + _REST + r"[ .!]*", re.I)
RESUME = re.compile(_POLITE + r"(?:resume|continue|go on|carry on|keep going)" + _REST + r"[ .!]*", re.I)
LIVE = {'shot': '', 'running': False}  # what the page shows while a task runs


class Halted(Exception): """The user or the emergency stop ended the task."""
class Blind(Exception): """No model could look at the picture. The task goes on with the list of items."""


class TakenOver(Exception):
    """The user did something that goes first. begun: in the middle of an action."""
    def __init__(self, what, begun=False): self.what, self.begun = what, begun


class Finish(Exception):
    def __init__(self, text, ok=False): self.text, self.ok = text, ok


def tell(text):
    """A message of the user for the running task: 'stop', 'paused', 'resumed' or 'told', or '' when no task is running. Stopping is left to the caller."""
    with MAIL:
        t = CURRENT[0]
        if not t: return ''
        text = ' '.join(text.split()) if len(text) < 200 else text.strip()
        if STOP.fullmatch(text): return 'stop'
        if PAUSE.fullmatch(text):
            t.held = True
            return 'paused'
        if RESUME.fullmatch(text):
            t.held = False
            t.go.set()
            return 'resumed'
        t.job.said.append(text)
        t.mail.append(text)
        return 'told'


def resume():
    t = CURRENT[0]
    if not t or not t.paused: return False
    t.held = False
    t.go.set()
    return True


def auto():
    """Whether the app is in Auto mode right now. If that cannot be read, no: then it asks."""
    try: return files.settings()['mode'] == 'auto'
    except Exception as e:
        log.warning('mode not read, so the screen agent asks: %r', e)
        return False


class Task:
    def __init__(self, job, sid, goal, decide, setup, screen):
        """decide(messages) asks the model. setup() gives the settings as they are now, so turning it off works at once."""
        self.job, self.sid, self.goal, self.decide, self.setup, self.screen = job, sid, goal, decide, setup, screen
        self.opt = setup()
        self.steps, self.calls, self.tokens, self.guard = self.opt['steps'], 0, 0, LoopGuard()
        self.target, self.frame, self.part = None, None, 1  # always the window that is really in front; the screen it is on, as last seen
        self.monitor, self.secrets = (0, 0, 0, 0), []
        self.items, self.others, self.zoomed, self.results, self.plan, self.short = [], [], None, [], '', ''
        self.blind, self.denied, self.trusted, self.silent = False, 0, set(), False
        self.mail, self.held, self.go, self.paused = [], False, threading.Event(), False  # unread messages; the user asked for a pause; Resume; resting now
        self.seen, self.before, self.effects = 0, None, effect.NoEffect()  # until when the user's input is known; the window before the action
        self.black, self.front_then = 0, 0  # black pictures in a row; the window that was in front when the batch began
        self.messages = [{'role': 'system', 'content': system(self.opt['mode'], auto())}, {'role': 'user', 'content': 'Task: ' + goal}]

    # ---------- stopping ----------
    def alive(self):
        if self.job.cancel.is_set() or kill.tripped(): raise Halted()
        now = self.setup()
        if now['mode'] == 'off': raise Finish('Screen control was switched off in Settings.')
        if self.opt['mode'] == 'control' and now['mode'] != 'control': raise Finish('Control was switched off in Settings.')

    def touched(self):
        """What the user did with the mouse or keyboard since the last look, such as 'moved the mouse', or ''."""
        if self.opt['mode'] == 'look': return ''  # looking is not in the way; see busy()
        hands, last = self.screen.hands, inputs.LAST[0]
        if hands.works: return hands.what if hands.at > self.seen else ''
        if not last: return ''
        x, y = self.screen.cursor()  # without Windows' help only the cursor tells
        return 'moved the mouse' if abs(x - last[0]) > FAR or abs(y - last[1]) > FAR else ''

    def busy(self):
        """Look mode: whether the user is using the PC right now, so that no window may jump in front of them."""
        hands = self.screen.hands
        return hands.works and time.monotonic() - max(hands.any, hands.at) < CALM

    def broke_in(self):
        """What the user did that goes before the next action, or ''."""
        return self.touched() or ('asked for a pause' if self.held else 'sent a new message' if self.mail else '')

    def checked(self):
        """Asked before every key, click and movement, also in the middle of an action."""
        if self.job.cancel.is_set() or kill.tripped(): raise Halted()
        what = self.touched()
        if what: raise TakenOver(what, True)
        policy.assert_foreground_ok()

    @contextlib.contextmanager
    def resting(self, text):
        """Nothing is done for a while. The time does not count, and the glow is off."""
        self.note(text)
        self.job.step(self.sid, paused=text)
        self.job.asking = self.paused = True
        try: yield
        finally:
            self.job.asking = self.paused = False
            self.job.step(self.sid, paused='')
            self.seen, inputs.LAST[0] = time.monotonic(), None

    def pause(self, what):
        """The user has the mouse. Goes on when they have stopped, press Resume or write something; after a pause they asked for only the last two."""
        audit.write(self.job.id, self.calls, 'paused', why=what)
        unread, begun = len(self.mail), time.monotonic()
        still, spot = begun, self.screen.cursor()
        with self.resting('Paused because you %s. %s' % (what, 'Press Resume or write to me to go on.' if self.held else 'It goes on %d seconds after you stop, or when you press Resume.' % CALM)):
            while not self.go.is_set() and len(self.mail) == unread:
                self.alive()
                now, at = time.monotonic(), self.screen.cursor()
                if now - begun > GIVE_UP: raise Finish('Stopped, because it was paused for %d minutes.' % (GIVE_UP // 60))
                if at != spot: spot, still = at, now
                if not self.held and now - max(still, self.screen.hands.any, self.screen.hands.at) >= CALM: break
                time.sleep(0.05)
        self.held = False
        self.go.clear()
        audit.write(self.job.id, self.calls, 'resumed')
        self.results.append('Then the user %s, and there was a pause. The screen may be different now.' % what)

    def let_write(self):
        """The user is typing in the page of this app, such as a new message. Another window now would take the keyboard away from them."""
        def writing():
            front = self.screen.front()
            return front and policy.own(front) and time.monotonic() - self.screen.hands.typed < WRITING and not self.mail
        if not writing(): return
        with self.resting('Waiting while you write'):
            while writing():
                self.alive()
                time.sleep(0.05)
        self.note()

    def wait_normal(self, what):
        """Windows shows something that only the user may answer. Nothing is done until it is gone."""
        audit.write(self.job.id, self.calls, 'security', why=what)
        begun, since = time.monotonic(), None
        with self.resting('Windows is showing %s. Only you can handle that. It goes on when it is gone.' % what):
            while since is None or time.monotonic() - since < 0.5:
                self.alive()
                now = time.monotonic()
                if self.shield(): since = None
                elif since is None: since = now
                if since is None and now - begun > BARRIER: raise Finish('Stopped, because a Windows security window is still showing: %s. The user has to handle that, and can then ask again.' % what)
                time.sleep(0.05)
        audit.write(self.job.id, self.calls, 'resumed')
        self.results.append('Windows showed %s for a while. It is gone now, but nobody told you what the user chose there: the screen has to show it.' % what)

    def shield(self):
        locked = self.screen.locked()
        return (locked if isinstance(locked, str) else 'a security window') if locked else policy.shield(self.screen.front())

    def news(self):
        """Hands new messages of the user to the model."""
        with MAIL: new, self.mail[:] = list(self.mail), []
        for text in new:
            audit.write(self.job.id, self.calls, 'message', words=text)
            self.messages.append({'role': 'user', 'content': NEWS + '\n' + text})

    def note(self, text=''):
        count = 'Step %d of %d' % (self.calls, self.steps)
        self.job.step(self.sid, note=text or self.plan, count=count, calls=self.calls, tokens=self.tokens)

    # ---------- looking ----------
    def off_limits(self, w): return policy.blocked(w, self.opt['blocked'])

    def hidden(self, w): return policy.hidden(w, self.opt['blocked'])

    def pick(self):
        """The window that is in front on the real screen, or None when it is not one to work in, such as this app. Never one behind it."""
        what = self.shield()
        if what: self.wait_normal(what)
        front = self.screen.front()
        if policy.secure(front):
            raise Finish('A sign-in is showing%s. The user has to handle that, and can then ask again.' % (': "%s"' % front.title[:100] if front and front.title else ''))
        if front and policy.own(front) and self.target and self.opt['mode'] == 'control':  # the user pressed Allow or Resume here: back to the work, on the real screen
            now = self.screen.refresh(self.target)
            if now and not now.small and not self.off_limits(now):
                self.let_write()
                if self.screen.activate(now): front = self.screen.front()
        return front if front and not self.off_limits(front) and front.cls not in SHELL else None

    def look(self):
        """One look at the screen: the message for the model."""
        for again in range(3):
            new = self.pick()
            seen = self.see(new)
            after = self.pick()
            if (after and after.hwnd) == (self.target and self.target.hwnd): break  # otherwise a window, such as a dialog, came up meanwhile
        return seen

    def screens(self, w):
        """(the screen this window is on, the other ones), each with its number."""
        all_ = list(enumerate(self.screen.monitors(), 1))
        r = w.rect if w and not w.small else (0, 0, 0, 0)
        shared = lambda m: max(0, min(r[2], m[2]) - max(r[0], m[0])) * max(0, min(r[3], m[3]) - max(r[1], m[1]))
        here = max(all_, key=lambda m: (shared(m[1]), -m[0]))
        return here, [m for m in all_ if m != here]

    def see(self, new):
        """The real screen right now: the window in front with its items, the picture of that screen, and those of the other screens."""
        front = self.screen.front()
        fresh = not self.target or not new or new.hwnd != self.target.hwnd
        self.target = new
        self.others = list(enumerate([w for w in self.screen.windows() if not (new and w.hwnd == new.hwnd) and w.title and not self.off_limits(w)][:25], 1))
        self.items, texts = [], []
        for attempt in range(4 if new else 0):
            self.items, texts = self.screen.snapshot(new)
            if len(self.items) > 3 or not fresh: break
            time.sleep(0.4)  # browsers build their list only after the first question
            self.alive()
        (number, self.monitor), more = self.screens(new or front)
        self.frame, self.secrets = self.screen.desktop(self.monitor, self.hidden), [e.rect for e in self.items if e.password]
        picture, rest = None, []
        if self.frame:
            capture.mask_secrets(self.frame, self.secrets)
            self.part = capture.fit(self.frame)
            marked, _ = marks.draw(self.frame, self.items, self.part)
            LIVE['shot'] = attach.as_url(marked, 760, 60)
            if not self.blind and not capture.empty(self.frame.img): picture = marked
            if self.opt['keep']: audit.keep(marked, '%s-%02d' % (self.job.id, self.calls + 1))
            self.black = self.black + 1 if new and not self.items and capture.empty(self.piece().img) else 0
            if self.black >= 2: raise Finish('The window only gives a black picture. Windows or the program does not allow looking at it.')
            for n, m in more if picture else ():
                f = self.screen.desktop(m, self.hidden)
                if f:
                    capture.mask_secrets(f, self.secrets)
                    rest.append((n, f.img))
        audit.write(self.job.id, self.calls + 1, 'look', window=front.title if front else '', process=front.process if front else '', items=len(self.items), picture=bool(picture),
                    monitor=number, usable=bool(new), screen=audit.digest(self.frame.img) if self.frame else '')
        on = {w.hwnd: self.screens(w)[0][0] for _, w in self.others} if more else {}
        text = describe(self.calls + 1, self.steps, new, picture.size if picture else (0, 0), self.items, texts, self.others, self.results, picture, self.not_usable(front), (number, 1 + len(more)), on)
        self.short = 'window "%s", %d items' % (files.redact(new.title)[:80], len(self.items)) if new else 'no window in front that you may use'
        if not picture:
            self.zoomed = None
            if new and not self.items and not texts and not self.others: raise Finish('Nothing can be read in this window: it lists no items, and no model can look at pictures right now.')
            return text
        parts = [{'type': 'text', 'text': text}, {'type': 'image_url', 'image_url': {'url': capture.to_model(picture)}}]
        for n, im in rest: parts += [{'type': 'text', 'text': 'Screen %d, only to look at (x and y do not count here):' % n}, {'type': 'image_url', 'image_url': {'url': capture.to_model(im)}}]
        if self.zoomed: parts += [{'type': 'text', 'text': 'The part you zoomed into:'}, {'type': 'image_url', 'image_url': {'url': capture.to_model(self.zoomed)}}]
        self.zoomed = None
        return parts

    def piece(self):
        """The window in the picture of the screen."""
        return capture.part(self.frame, self.target.rect) if self.target else self.frame

    def not_usable(self, front):
        """What is in front instead of a window to work in, in words."""
        if not front or front.cls in SHELL: return 'The desktop is in front, no window.'
        return "In front on the user's screen is %s, which you may not use." % ('the window of this app itself' if policy.own(front) else 'a window of ' + (front.process or 'an unknown program'))

    def trim(self):
        """Old screens become one line. In steps, not every turn, so that NVIDIA can reuse the start of the request."""
        looks = [m for m in self.messages if 'short' in m]
        if len(looks) <= MOST_PICTURES: return
        for m in looks[:-KEEP_PICTURES]: m['content'] = '(Earlier screen: %s)' % m.pop('short')

    def for_nvidia(self):
        return [{k: v for k, v in m.items() if k != 'short'} for m in self.messages]

    def ask_model(self):
        try: return self.decide(self.for_nvidia())
        except Blind:
            self.blind = True
            audit.write(self.job.id, self.calls, 'no pictures')
            for m in self.messages:
                if isinstance(m['content'], list): m['content'] = m['content'][0]['text'] + '\n(The picture could not be looked at. Use the numbers, not x and y.)'
            return self.decide(self.for_nvidia())

    # ---------- acting ----------
    def bring_front(self):
        """Puts the window of this task in front again if this app itself or the start of the task is in the way. Another window means: look again."""
        front = self.screen.front()
        if front and front.hwnd == self.target.hwnd: return True
        if front and not self.off_limits(front) and front.hwnd != self.front_then: return False
        return self.screen.activate(self.target)

    def changed(self, a):
        """Why the action no longer fits the screen, or ''. Also brings the window to the front."""
        now = self.screen.refresh(self.target)
        if not now: return 'the window is gone'
        if self.off_limits(now) or policy.secure(now, self.screen.locked()): return 'the window is off limits now'
        if (now.pid, now.rect) != (self.target.pid, self.target.rect): return 'the window moved or changed'
        if not self.bring_front(): return 'another window came to the front'
        if a.target and not self.screen.same(a.target): return 'the item moved or is gone'
        if not a.target and a.x is not None:
            new = self.screen.desktop(self.monitor, self.hidden)
            if new: capture.mask_secrets(new, self.secrets)
            if not new or capture.differ(self.around(self.frame, a), self.around(new, a)) > 0.05: return 'the place on the screen looks different now'
        return ''

    def around(self, frame, a):
        x, y = round(a.x / self.part), round(a.y / self.part)
        return frame.img.crop((x - 40, y - 25, x + 40, y + 25)).convert('L').resize((40, 25)).tobytes()

    def place(self, a):
        if a.target: return self.screen.point(a.target)
        if a.x is None: return tuple((self.target.rect[i] + self.target.rect[i + 2]) // 2 for i in (0, 1))
        return scale.to_screen(a.x, a.y, self.frame, self.part)

    def reaches(self, x, y):
        """A window that always stays on top could lie over the place."""
        w = self.screen.at(x, y)
        return bool(w and w.pid == self.target.pid and not self.off_limits(w) and w.hwnd not in [o.hwnd for _, o in self.others])

    def on_picture(self, points):
        """Why positions cannot be used, or ''."""
        if self.blind or not self.frame: return 'there is no picture, so use an item number'
        w, h = round(self.frame.w * self.part), round(self.frame.h * self.part)
        return '' if all(0 <= x < w and 0 <= y < h for x, y in points) else 'that is outside the picture (%dx%d)' % (w, h)

    def grey(self):
        """The window as it is now, to see what an action changes. None when there is no usable picture."""
        f = self.screen.grab(self.target)
        return (effect.grey(f), f.origin) if f and not capture.empty(f.img) else None

    def do(self, a):
        """The action itself. The text says what happened. The mouse goes to its place first, so that lighting up under it is not taken for an effect."""
        s, stopped = self.screen, lambda: self.job.cancel.is_set() or kill.tripped()
        if a.type in policy.KEYED or a.type == 'type': self.before = self.grey()
        if a.type == 'key':
            for i in range(a.repeat):
                if i: time.sleep(0.03)
                s.key(a.keys)
        elif a.type == 'hold_key': s.hold(a.keys, min(10, max(0.1, (a.ms or 500) / 1000)))
        elif a.type == 'drag':
            path = [scale.to_screen(x, y, self.frame, self.part) for x, y in a.path]
            if not all(self.reaches(*p) for p in path): return IN_WAY
            self.before = self.grey()
            s.drag(path)
        elif a.type == 'type': return self.write(a, stopped)
        else:
            spot = self.place(a)
            if not self.reaches(*spot): return IN_WAY
            if a.type == 'element_type':
                self.before = self.grey()
                if s.set_text(a.target, a.text): return 'Typed.'
                s.move(*spot)
                s.click(*spot)
                time.sleep(0.08)
                return self.write(a, stopped)
            if a.type == 'move': self.before = self.grey()
            s.move(*spot)
            if a.type == 'move': return 'Done.'
            self.before = self.grey()
            if a.type == 'scroll': s.scroll(*spot, max(-20, min(20, a.dx)), max(-20, min(20, a.dy)))
            else:
                if a.type == 'element_click' and not a.keys and a.target.role in ('Button', 'SplitButton', 'MenuItem', 'Hyperlink') and s.invoke(a.target): return 'Pressed.'
                button = {'right_click': 'right', 'middle_click': 'middle'}.get(a.type, 'left')
                press = lambda: s.click(*spot, button, {'double_click': 2, 'triple_click': 3}.get(a.type, 1))
                if a.keys: s.held(a.mods(), press)
                else: press()
        return 'Done.'

    def write(self, a, stopped):
        s = self.screen
        now = s.focused()  # checked again at the last moment: the keys go there
        if not now: return 'Not done: it is not clear where the text would go. Click on the field first.'
        if now.password: return 'Refused: passwords are never typed. The user has to do that.'
        if a.type == 'element_type':
            if a.target.role in ('Edit', 'ComboBox') and '\n' not in a.target.value and '\r' not in a.target.value: s.key('ctrl+a')
            else: s.key('ctrl+end')  # longer texts are added to, never replaced
        s.type_text(a.text, stopped, a.by_key)
        return 'Done.'

    def effect(self, a):
        """Compares the window with how it was before the action: (in words, whether to go on)."""
        window, what, before = self.target.hwnd, a.words()[:120], self.before
        if not before: return ' It could not be checked whether that did anything.', True
        near = None
        if a.type in policy.CLICKS:
            x, y = self.place(a) if not a.target else (0, 0)
            r, (ox, oy) = a.target.rect if a.target else (x - 30, y - 30, x + 30, y + 30), before[1]
            near = r[0] - ox - 4, r[1] - oy - 4, r[2] - ox + 4, r[3] - oy + 4
        end, seen = time.monotonic() + (effect.CLICK if a.type in policy.CLICKS else effect.KEY), False
        while not self.job.cancel.is_set() and not kill.tripped():
            front, now = self.screen.front(), self.grey()
            if not front or front.hwnd != window or not now: seen = True
            else: seen = now[1] != before[1] or effect.differs(before[0], now[0])
            if seen and (not near or not now or effect.outside(before[0], now[0], near)) or time.monotonic() >= end: break
            time.sleep(0.04)
        if seen:
            if a.type != 'move': self.effects.worked(window)
            return ' The screen changed.', True
        if a.type == 'move' or a.type in policy.KEYED and a.keys in effect.QUIET_KEYS or a.type in policy.CLICKS and self.in_field(a): return ' Nothing to see changed, which is normal for this.', True
        self.effects.nothing(window, what, chain=a.type != 'scroll')
        self.log(a, 'no effect', times=self.effects.times(window, what))
        if a.type == 'scroll': return ' Nothing moved: this may be the end.', False
        tried = self.effects.tried(window)
        if tried: raise Finish('Stopped, because nothing worked in the window "%s". Tried without any effect: %s.' % (self.target.title[:100], tried))
        return ' Nothing on the screen changed.' + (' Do not do this a third time: use a different method.' if self.effects.refused(window, what) else ''), False

    def in_field(self, a):
        """A click into a text field often changes nothing but the text cursor."""
        if a.target: return a.target.role in FIELDS
        now = self.screen.focused()
        x, y = self.place(a)
        return bool(now and now.role in FIELDS and now.rect[0] <= x < now.rect[2] and now.rect[1] <= y < now.rect[3])

    def act(self, a, first):
        """Checks and does one action: (what happened, whether the batch may go on)."""
        self.alive()
        if a.type == 'wait':
            end = time.monotonic() + min(5, max(0.1, a.ms / 1000))
            while time.monotonic() < end and not self.broke_in() and not self.job.cancel.wait(min(0.05, max(0.001, end - time.monotonic()))): pass
            return 'Waited.', True
        if a.type == 'zoom':
            wrong = self.on_picture([])
            if wrong: return 'Not done: there is no picture right now.', True
            x0, y0, x1, y1 = (round(v / self.part) for v in a.region)
            part = self.frame.img.crop((max(0, x0), max(0, y0), min(self.frame.w, x1), min(self.frame.h, y1))) if x0 < self.frame.w and y0 < self.frame.h and x1 > 0 and y1 > 0 else None
            if not part: return 'Not done: that is outside the picture.', True
            grow = min(4, capture.MODEL_SIDE / max(part.size))
            self.zoomed = part.resize((max(1, round(part.width * grow)), max(1, round(part.height * grow)))) if grow > 1 else part
            return 'The next look shows it larger.', False
        self.let_write()
        what = self.broke_in()
        if what: raise TakenOver(what)
        what = self.shield()
        if what: return 'Not done: Windows is showing %s.' % what, False
        sees = self.target and self.screen.front() and self.screen.front().hwnd == self.target.hwnd
        now = self.target and (self.screen.refresh(self.target) or None)
        focus = self.screen.focused() if sees and a.type in ('type',) + policy.KEYED else None
        said = policy.check(a, Context(self.opt['mode'], self.setup()['ask'], now, self.opt['blocked'], frozenset(self.trusted), focus, auto()))
        self.log(a, 'refused' if said.kind == 'refuse' else 'check', decision=said.kind, why=said.why)
        if said.kind == 'refuse': return 'Refused: ' + said.why, False
        if a.type in policy.GOES and said.kind == 'allow':
            text = self.go_to(a)
            self.log(a, 'done', result=text)
            return text, False
        if a.type not in policy.GOES:
            if self.effects.refused(self.target.hwnd, a.words()[:120]): return 'Refused: this was done twice and nothing changed. Use a different method, such as a keyboard shortcut, a menu or another item.', False
            points = a.path or ([(a.x, a.y)] if a.x is not None and not a.target else [])
            if points:
                wrong = self.on_picture(points)
                if wrong: return 'Not done: %s.' % wrong, False
                if not first: return 'Not done: look again before using x and y, because the screen may have changed.', False
        run = (lambda: self.go_to(a)) if a.type in policy.GOES else (lambda: self.do(a))
        still = (lambda: '') if a.type in policy.GOES else (lambda: self.changed(a))
        plan = ScreenPlan(a, now or start_menu(a), self.preview(a), said.soft, still, run)
        if said.kind == 'ask':
            self.job.step(self.sid, note='Waiting for your OK')
            ok = self.job.ask(self.sid, plan, said.why)
            self.seen, inputs.LAST[0] = time.monotonic(), None  # the click on Allow moved the mouse
            self.log(a, 'answer', allowed=ok, whole_app=plan.whole_app)
            self.note()
            if not ok:
                self.denied += 1
                if self.denied > 1: raise Finish('Stopped, because the user did not allow it: %s.' % a.words())
                return 'The user said no to: %s. Do not try it another way.' % a.words(), False
            if plan.whole_app and said.soft and now: self.trusted.add(now.process)
            self.alive()
            self.front_then = self.screen.front().hwnd if self.screen.front() else 0
        self.before = None
        text, more, go_on = plan.go(), '', False
        if text.startswith(DONE) and a.type not in policy.GOES:
            more, go_on = self.effect(a)
            front = self.screen.front()
            go_on = go_on and bool(front) and front.hwnd == self.target.hwnd
        self.log(a, 'done', result=text + more)
        return text + more, go_on

    def go_to(self, a):
        """switch_window, open_app and open_url."""
        if a.type != 'switch_window':
            before, then = {w.hwnd: w.title for w in self.screen.windows()}, self.screen.front()
            def shown(w):
                if w.small or self.off_limits(w): return False
                if a.type == 'open_url' and w.process in policy.BROWSERS and before.get(w.hwnd) != w.title: return True  # a new tab
                return w.hwnd not in before or a.type == 'open_app' and w.hwnd == (self.screen.front() or w).hwnd != (then and then.hwnd)  # it was open already
            text, end = self.screen.open_app(a.text) if a.type == 'open_app' else self.screen.open_url(a.text), time.monotonic() + 8
            while text.startswith('Opened') and time.monotonic() < end:
                self.alive()
                if self.touched(): return text
                new = [w for w in self.screen.windows() if shown(w)]
                if new:
                    self.target = new[0]
                    if not self.screen.activate(new[0]): text += ' But Windows did not bring it to the front.'
                    break
                time.sleep(0.1)
            return text
        w = dict(self.others).get(a.window) if a.window is not None else next(iter(policy.find(a.text, [w for w in self.screen.windows() if w.title and not self.off_limits(w)])), None)
        now = w and self.screen.refresh(w)
        if not now: return 'Not done: there is no window %s.' % (a.window if a.window is not None else 'like "%s"' % a.text[:80])
        if self.off_limits(now): return 'Refused: this window is off limits.'
        if self.opt['mode'] == 'look' and self.busy(): return 'Not done: the user is using the mouse or keyboard right now. Wait a moment, then try again.'
        if not self.screen.activate(now): return 'Not done: Windows did not bring it to the front.'
        self.target = now
        return 'Done. "%s" is in front on the user\'s screen now.' % files.redact(now.title)[:80]

    def preview(self, a):
        if not self.frame or a.type in policy.GOES: return ''
        rect = a.target.rect if a.target else None
        if not rect and a.x is not None:
            x, y = self.place(a)
            rect = x - 14, y - 14, x + 14, y + 14
        return attach.as_url(marks.spot(self.frame, rect or self.target.rect), 720, 75)

    def log(self, a, event, **more):
        audit.write(self.job.id, self.calls, event, action=a.type, words=a.words(), window=self.target.title if self.target else '', process=self.target.process if self.target else '', **more)

    def batch(self, calls):
        """Does the actions of one reply, in order, until one of them fails or changes the window."""
        given = [x for c in calls if c['name'] == 'computer_actions' for x in c['args']['actions']]
        self.results, done, first = [], [], True
        front = self.screen.front()
        self.front_then = front.hwnd if front else 0
        policy.EXPECTED[0] = self.target
        for i, raw in enumerate(given[:BATCH]):
            try:
                a = policy.parse(raw, self.items)
                if not self.target and a.type not in policy.GOES + ('wait',): raise ValueError('the window in front is not one you may use. Bring another one to the front with switch_window first')
                if a.type not in policy.GOES: policy.EXPECTED[0] = self.target
                said, go_on = self.act(a, first)
                if a.target: a.x, a.y = (a.target.rect[0] + a.target.rect[2]) // 2, (a.target.rect[1] + a.target.rect[3]) // 2  # for the loop guard
                done.append(a)
                first = first and a.type == 'wait'
                self.results.append('%s: %s' % (a.words()[:160], said))
            except ValueError as e:
                self.results.append('Not done: %s.' % e)
                go_on = False
            except TakenOver as e:
                self.results.append('Broken off in the middle, because the user %s.' % e.what if e.begun else 'Not done: the user %s in the meantime.' % e.what)
                self.log(a, 'broken off' if e.begun else 'dropped', why=e.what)
                go_on = False
            except WrongWindow as e:
                self.results.append('Stopped in the middle: %s.' % e)
                go_on = False
            except OSError as e:
                self.results.append('Not done: %s.' % e)
                go_on = False
            if not go_on:
                if len(given[:BATCH]) > i + 1: self.results.append('The other actions were not done. Look at the screen first, then do them only if they still make sense.')
                break
        if len(given) > BATCH: self.results.append('Only the first %d actions count.' % BATCH)
        return done

    def settle(self):
        if not self.target: return True
        def shot():
            f = self.screen.grab(self.target)
            return capture.thumb(f) if f else None
        return stable.wait(shot, stopped=lambda: self.job.cancel.is_set() or kill.tripped() or bool(self.broke_in()))

    def report(self, text, ok=False):
        """What the main brain gets. The last results help when the task ended early."""
        if ok: return text
        return text + (' Last: ' + ' '.join(self.results[-3:]) if self.results else '')

    def run(self):
        """(result text, whether the goal was reached)"""
        try:
            while self.calls < self.steps:
                self.alive()
                what = self.touched() or ('asked for a pause' if self.held else '')
                if what: self.pause(what)
                self.news()
                seen = self.look()
                self.messages.append({'role': 'user', 'content': seen, 'short': self.short})
                self.trim()
                self.calls += 1
                self.note(self.plan or 'Looking at the screen')
                reply = self.ask_model()
                self.tokens += reply.get('tokens') or 0
                self.alive()
                calls = reply['calls'][:BATCH]
                what = self.broke_in()
                if self.mail or calls and what and any(c['name'] == 'computer_actions' for c in calls):  # chosen before the user did that
                    self.results = ['Not done: the user %s first. Look at the screen, then do it only if it still makes sense.' % what]
                    self.answer(reply, calls) if calls else self.messages.append({'role': 'assistant', 'content': reply['text']})
                    continue
                if not calls:  # plain text instead of a tool call
                    if self.silent: return reply['text'], False
                    self.silent = True
                    self.messages += [{'role': 'assistant', 'content': reply['text']}, {'role': 'user', 'content': '[From the app: use computer_actions to go on, or done to finish with the result.]'}]
                    continue
                actions = [c for c in calls if c['name'] == 'computer_actions']
                end = next((c['args'] for c in calls if c['name'] == 'done'), None)
                if end and not actions: return end['result'], end.get('ok') is not False
                self.plan = next((files.redact(c['args']['plan'])[:300] for c in actions if c['args'].get('plan')), '')
                self.note()
                done = self.batch(actions)
                if any(a.type not in ('zoom', 'wait') for a in done) and not self.broke_in() and not self.settle() and not self.job.cancel.is_set(): self.results.append('The screen is still changing.')
                if end: self.results.append('done was not accepted yet: check the screen first.')
                self.answer(reply, calls)
                self.guard.record(self.plan, done, capture.thumb(self.piece()) if self.frame else None)
                verdict = self.guard.verdict()
                if verdict == 'repeat': self.messages.append({'role': 'user', 'content': '[From the app: you are repeating yourself. Try another route, or call done with ok=false.]'})
                if verdict == 'stuck':
                    tried = self.effects.failed(self.target.hwnd) if self.target else ''
                    raise Finish('Stopped: no progress after repeated attempts.' + (' Tried without any effect: %s.' % tried if tried else ''))
            raise Finish('Stopped at the limit of %d steps, so it may be unfinished.' % self.steps)
        except Finish as e: return self.report(e.text, e.ok), e.ok

    def answer(self, reply, calls):
        """The calls and their results, in the form the models expect."""
        ids = ['s%d_%d' % (self.calls, i) for i in range(len(calls))]
        self.messages.append({'role': 'assistant', 'content': reply['text'], 'tool_calls': [
            {'id': i, 'type': 'function', 'function': {'name': c['name'], 'arguments': json.dumps(c['args'])}} for c, i in zip(calls, ids)]})
        text = '\n'.join('%d. %s' % (n, r) for n, r in enumerate(self.results, 1)) or 'Nothing was done.'
        self.messages += [{'role': 'tool', 'tool_call_id': i, 'content': text if n == 0 else 'See the first result.'} for n, i in enumerate(ids)]


def start_menu(a):
    return Window(0, a.text or 'Start menu', 'Start menu', '', (0, 0, 0, 0))


def run(job, sid, goal, decide, setup, screen):
    """One task from start to end. Input is only possible while it runs."""
    LIVE.update(shot='', running=True)
    policy.IN_FRONT[0], inputs.LAST[0] = screen.front, None
    over = threading.Event()
    kill.start_listener(job.stop, over.is_set)
    task = Task(job, sid, goal, decide, setup, screen)
    inputs.CHECK[0] = task.checked
    audit.write(job.id, 0, 'start', goal=goal, mode=task.opt['mode'], ask='never (Auto mode)' if auto() else task.opt['ask'])
    def where():
        """For the glow: the window in work, or None as soon as the task is stopped, also while the loop still waits for something."""
        if over.is_set() or job.cancel.is_set() or kill.tripped() or task.paused or not setup()['glow']: return None
        return task.target.rect if task.target else ()
    try:
        with MAIL: CURRENT[0] = task
        screen.hands.start()
        screen.glow.start(where)
        text, ok = task.run()
        audit.write(job.id, task.calls, 'end', result=text, ok=ok)
        return text, ok
    except Halted:
        audit.write(job.id, task.calls, 'stopped')
        raise
    finally:
        with MAIL: CURRENT[0] = None  # from here on no message is taken any more
        over.set()
        screen.glow.stop()
        screen.hands.stop()
        inputs.CHECK[0] = policy.EXPECTED[0] = policy.IN_FRONT[0] = inputs.LAST[0] = None
        LIVE.update(shot='', running=False)
        if job.cancel.is_set(): job.step(sid, count='Step %d of %d' % (task.calls, task.steps))
