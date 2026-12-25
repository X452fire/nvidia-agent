"""The loop: look, decide, check, act, wait until the screen is calm, look again."""
import json, logging, threading, time

import attach, files
from . import audit, capture, inputs, kill, marks, policy, scale, stable
from .guard import LoopGuard
from .policy import Context, ScreenPlan, WrongWindow
from .prompts import describe, system
from .win import Window

log = logging.getLogger('room')
BATCH, KEEP_PICTURES, MOST_PICTURES = 6, 2, 4
FAR, CALM, GIVE_UP = 40, 5, 120  # pixels the user must move the mouse to take over; seconds of rest before going on; seconds until the task ends
LIVE = {'shot': '', 'running': False}  # what the page shows while a task runs


class Halted(Exception): """The user or the emergency stop ended the task."""
class Blind(Exception): """No model could look at the picture. The task goes on with the list of items."""


class Finish(Exception):
    def __init__(self, text, ok=False): self.text, self.ok = text, ok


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
        self.target, self.pinned, self.frame, self.part = None, False, None, 1
        self.items, self.others, self.zoomed, self.results, self.plan, self.short = [], [], None, [], '', ''
        self.blind, self.denied, self.trusted, self.silent = False, 0, set(), False
        self.black, self.front_then = 0, 0  # black pictures in a row; the window that was in front when the batch began
        self.messages = [{'role': 'system', 'content': system(self.opt['mode'], auto())}, {'role': 'user', 'content': 'Task: ' + goal}]

    # ---------- stopping ----------
    def alive(self):
        if self.job.cancel.is_set() or kill.tripped(): raise Halted()
        now = self.setup()
        if now['mode'] == 'off': raise Finish('Screen control was switched off in Settings.')
        if self.opt['mode'] == 'control' and now['mode'] != 'control': raise Finish('Control was switched off in Settings.')

    def taken_over(self):
        """The user moved the mouse: wait until they are done. True when there was such a break."""
        last = inputs.LAST[0]
        if not last: return False
        x, y = self.screen.cursor()
        if abs(x - last[0]) <= FAR and abs(y - last[1]) <= FAR: return False
        audit.write(self.job.id, self.calls, 'paused')
        self.note('Paused because you moved the mouse. It goes on when the mouse has been still for %d seconds.' % CALM)
        self.job.asking, begun, still, spot = True, time.monotonic(), time.monotonic(), (x, y)
        try:
            while time.monotonic() - still < CALM:
                self.alive()
                if time.monotonic() - begun > GIVE_UP: raise Finish('Stopped, because the user took over the mouse.')
                now = self.screen.cursor()
                if now != spot: spot, still = now, time.monotonic()
                time.sleep(0.1)
        finally: self.job.asking = False
        inputs.LAST[0] = None
        return True

    def note(self, text=''):
        count = 'Step %d of %d' % (self.calls, self.steps)
        self.job.step(self.sid, note=text or self.plan, count=count, calls=self.calls, tokens=self.tokens)

    # ---------- looking ----------
    def off_limits(self, w): return policy.blocked(w, self.opt['blocked'])

    def pick(self):
        """The window to work in: the one in front, unless that is off limits (such as this app). Then the one before it."""
        front = self.screen.front()
        if policy.secure(front, self.screen.locked()):
            raise Finish('A Windows security window or a sign-in is showing%s. The user has to handle that, and can then ask again.' % (': "%s"' % front.title[:100] if front and front.title else ''))
        now = self.target and self.screen.refresh(self.target)
        if self.pinned and now and not now.small: return now
        self.pinned = False
        if front and not self.off_limits(front) and front.cls not in ('Progman', 'WorkerW', 'Shell_TrayWnd'): return front
        if now and not now.small and not self.off_limits(now): return now
        return next((w for w in self.screen.windows() if not w.small and not self.off_limits(w)), None)

    def look(self):
        """One look at the screen: the message for the model."""
        new = self.pick()
        fresh = not self.target or not new or new.hwnd != self.target.hwnd
        self.target = new
        self.others = list(enumerate([w for w in self.screen.windows() if not (new and w.hwnd == new.hwnd) and w.title and not self.off_limits(w)][:15], 1))
        if not new:
            self.items, texts, self.frame = [], [], None
            return self.empty()
        for attempt in range(4):
            self.items, texts = self.screen.snapshot(new)
            if len(self.items) > 3 or not fresh: break
            time.sleep(0.4)  # browsers build their list only after the first question
            self.alive()
        self.frame = self.screen.grab(new)
        secrets = [e.rect for e in self.items if e.password]
        picture = None
        if self.frame:
            capture.mask_secrets(self.frame, secrets)
            self.part = capture.fit(self.frame)
            marked, _ = marks.draw(self.frame, self.items, self.part)
            LIVE['shot'] = attach.as_url(marked, 520, 60)
            blank = capture.empty(self.frame.img)
            if not self.blind and not blank: picture = marked
            if self.opt['keep']: audit.keep(marked, '%s-%02d' % (self.job.id, self.calls + 1))
            self.black = self.black + 1 if blank and not self.items else 0
            if self.black >= 2: raise Finish('The window only gives a black picture. Windows or the program does not allow looking at it.')
        audit.write(self.job.id, self.calls + 1, 'look', window=new.title, process=new.process, items=len(self.items), picture=bool(picture),
                    screen=audit.digest(self.frame.img) if self.frame else '')
        text = describe(self.calls + 1, self.steps, new, picture.size if picture else (0, 0), self.items, texts, self.others, self.results, picture)
        self.short = 'window "%s", %d items' % (files.redact(new.title)[:80], len(self.items))
        if not picture:
            self.zoomed = None
            if not self.items and not texts and not self.others: raise Finish('Nothing can be read in this window: it lists no items, and no model can look at pictures right now.')
            return text
        parts = [{'type': 'text', 'text': text}, {'type': 'image_url', 'image_url': {'url': capture.to_model(picture)}}]
        if self.zoomed: parts += [{'type': 'text', 'text': 'The part you zoomed into:'}, {'type': 'image_url', 'image_url': {'url': capture.to_model(self.zoomed)}}]
        self.zoomed = None
        return parts

    def empty(self):
        self.short = 'no window'
        return 'Step %d of %d. No window is open that you may use.%s%s' % (
            self.calls + 1, self.steps, ' Last results: ' + ' '.join(self.results) if self.results else '',
            ' Windows you can switch to: ' + ', '.join('%d "%s"' % (n, w.title[:80]) for n, w in self.others) if self.others else '')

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
            new = self.screen.grab(self.target)
            if not new or new.origin != self.frame.origin or capture.differ(self.around(self.frame, a), self.around(new, a)) > 0.05: return 'the place on the screen looks different now'
        return ''

    def around(self, frame, a):
        x, y = round(a.x / self.part), round(a.y / self.part)
        return frame.img.crop((x - 40, y - 25, x + 40, y + 25)).convert('L').resize((40, 25)).tobytes()

    def place(self, a):
        if a.target: return (a.target.rect[0] + a.target.rect[2]) // 2, (a.target.rect[1] + a.target.rect[3]) // 2
        if a.x is None: return tuple((self.target.rect[i] + self.target.rect[i + 2]) // 2 for i in (0, 1))
        return scale.to_screen(a.x, a.y, self.frame, self.part)

    def reaches(self, x, y):
        """A window that always stays on top could lie over the place."""
        w = self.screen.at(x, y)
        return bool(w and w.pid == self.target.pid)

    def on_picture(self, points):
        """Why positions cannot be used, or ''."""
        if self.blind or not self.frame: return 'there is no picture, so use an item number'
        w, h = round(self.frame.w * self.part), round(self.frame.h * self.part)
        return '' if all(0 <= x < w and 0 <= y < h for x, y in points) else 'that is outside the picture (%dx%d)' % (w, h)

    def do(self, a):
        """The action itself. The text says what happened."""
        s, stopped = self.screen, lambda: self.job.cancel.is_set() or kill.tripped()
        if a.type == 'key': s.key(a.keys)
        elif a.type == 'drag':
            path = [scale.to_screen(x, y, self.frame, self.part) for x, y in a.path]
            if not all(self.reaches(*p) for p in path): return 'Not done: another window is in the way.'
            s.drag(path)
        elif a.type == 'scroll':
            spot = self.place(a)
            if not self.reaches(*spot): return 'Not done: another window is in the way.'
            s.scroll(*spot, max(-20, min(20, a.dx)), max(-20, min(20, a.dy)))
        elif a.type in policy.CLICKS:
            if a.type == 'element_click' and a.target.role in ('Button', 'SplitButton', 'MenuItem', 'Hyperlink') and s.invoke(a.target): return 'Pressed.'
            spot = self.place(a)
            if not self.reaches(*spot): return 'Not done: another window is in the way.'
            s.click(*spot, 'right' if a.type == 'right_click' else 'left', 2 if a.type == 'double_click' else 1)
        else:
            if a.type == 'element_type':
                if s.set_text(a.target, a.text): return 'Typed.'
                spot = self.place(a)
                if not self.reaches(*spot): return 'Not done: another window is in the way.'
                s.click(*spot)
                time.sleep(0.1)
            now = s.focused()  # checked again at the last moment: the keys go there
            if not now: return 'Not done: it is not clear where the text would go. Click on the field first.'
            if now.password: return 'Refused: passwords are never typed. The user has to do that.'
            if a.type == 'element_type':
                if a.target.role in ('Edit', 'ComboBox') and '\n' not in a.target.value and '\r' not in a.target.value: s.key('ctrl+a')
                else: s.key('ctrl+end')  # longer texts are added to, never replaced
            s.type_text(a.text, stopped)
        return 'Done.'

    def act(self, a, first):
        """Checks and does one action: (what happened, whether the batch may go on)."""
        self.alive()
        if a.type == 'wait':
            self.job.cancel.wait(min(5, max(0.1, a.ms / 1000)))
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
        if self.taken_over(): return 'Not done: the user moved the mouse in the meantime.', False
        sees = self.target and self.screen.front() and self.screen.front().hwnd == self.target.hwnd
        now = self.target and (self.screen.refresh(self.target) or None)
        focus = self.screen.focused() if sees and a.type in ('type', 'key') else None
        said = policy.check(a, Context(self.opt['mode'], self.setup()['ask'], now, self.opt['blocked'], frozenset(self.trusted), focus, auto()))
        self.log(a, 'refused' if said.kind == 'refuse' else 'check', decision=said.kind, why=said.why)
        if said.kind == 'refuse': return 'Refused: ' + said.why, False
        if a.type in ('switch_window', 'open_app') and said.kind == 'allow': return self.go_to(a), False
        if a.type not in ('switch_window', 'open_app'):
            points = a.path or ([(a.x, a.y)] if a.x is not None and not a.target else [])
            if points:
                wrong = self.on_picture(points)
                if wrong: return 'Not done: %s.' % wrong, False
                if not first: return 'Not done: look again before using x and y, because the screen may have changed.', False
        run = (lambda: self.go_to(a)) if a.type == 'open_app' else (lambda: self.do(a))
        still = (lambda: '') if a.type == 'open_app' else (lambda: self.changed(a))
        plan = ScreenPlan(a, now or start_menu(a), self.preview(a), said.soft, still, run)
        if said.kind == 'ask':
            self.job.step(self.sid, note='Waiting for your OK')
            ok = self.job.ask(self.sid, plan, said.why)
            inputs.LAST[0] = None  # the click on Allow moved the mouse
            self.log(a, 'answer', allowed=ok, whole_app=plan.whole_app)
            self.note()
            if not ok:
                self.denied += 1
                if self.denied > 1: raise Finish('Stopped, because the user did not allow it: %s.' % a.words())
                return 'The user said no to: %s. Do not try it another way.' % a.words(), False
            if plan.whole_app and said.soft and now: self.trusted.add(now.process)
            self.alive()
            self.front_then = self.screen.front().hwnd if self.screen.front() else 0
        text = plan.go()
        self.log(a, 'done', result=text)
        if not text.startswith(('Done', 'Pressed', 'Typed', 'Opened')): return text, False
        time.sleep(0.05)
        front = self.screen.front()
        moved = not front or a.type != 'open_app' and front.hwnd != self.target.hwnd
        return text, not moved and a.type != 'open_app'

    def go_to(self, a):
        """switch_window and open_app."""
        if a.type == 'open_app':
            before = {w.hwnd for w in self.screen.windows()}
            text, end = self.screen.open_app(a.text), time.monotonic() + 8
            while text.startswith('Opened') and time.monotonic() < end:
                self.alive()
                new = [w for w in self.screen.windows() if w.hwnd not in before and not w.small and not self.off_limits(w)]
                if new:
                    self.target, self.pinned = new[0], self.opt['mode'] == 'look'
                    self.screen.activate(new[0])
                    break
                time.sleep(0.2)
            return text
        w = dict(self.others).get(a.window)
        now = w and self.screen.refresh(w)
        if not now: return 'Not done: there is no window %s.' % a.window
        if self.off_limits(now): return 'Refused: this window is off limits.'
        if self.opt['mode'] == 'look':
            if now.small: return 'Not done: this window is minimised, so there is nothing to see. Only the user can open it.'
            self.target, self.pinned = now, True
            return 'Looking at it now.'
        if not self.screen.activate(now): return 'Not done: Windows did not bring it to the front.'
        self.target = now
        return 'Done.'

    def preview(self, a):
        if not self.frame or a.type == 'open_app': return ''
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
                if not self.target and a.type not in ('switch_window', 'open_app', 'wait'): raise ValueError('no window is open to work in')
                if a.type not in ('switch_window', 'open_app'): policy.EXPECTED[0] = self.target
                said, go_on = self.act(a, first)
                if a.target: a.x, a.y = self.place(a)  # for the loop guard
                done.append(a)
                first = first and a.type == 'wait'
                self.results.append('%s: %s' % (a.words()[:160], said))
            except ValueError as e:
                self.results.append('Not done: %s.' % e)
                go_on = False
            except WrongWindow as e:
                self.results.append('Stopped in the middle: %s.' % e)
                go_on = False
            except OSError as e:
                self.results.append('Not done: %s.' % e)
                go_on = False
            if not go_on:
                if len(given[:BATCH]) > i + 1: self.results.append('The other actions were not done. Look at the screen again first.')
                break
        if len(given) > BATCH: self.results.append('Only the first %d actions count.' % BATCH)
        return done

    def settle(self):
        if not self.target: return True
        def shot():
            f = self.screen.grab(self.target)
            return capture.thumb(f) if f else None
        return stable.wait(shot, stopped=lambda: self.job.cancel.is_set() or kill.tripped())

    def report(self, text, ok=False):
        """What the main brain gets. The last results help when the task ended early."""
        if ok: return text
        return text + (' Last: ' + ' '.join(self.results[-3:]) if self.results else '')

    def run(self):
        """(result text, whether the goal was reached)"""
        try:
            while self.calls < self.steps:
                self.alive()
                self.taken_over()
                seen = self.look()
                self.messages.append({'role': 'user', 'content': seen, 'short': self.short})
                self.trim()
                self.calls += 1
                self.note(self.plan or 'Looking at the screen')
                reply = self.ask_model()
                self.tokens += reply.get('tokens') or 0
                self.alive()
                calls = reply['calls'][:BATCH]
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
                if any(a.type not in ('zoom', 'wait') for a in done) and not self.settle() and not self.job.cancel.is_set(): self.results.append('The screen is still changing.')
                if end: self.results.append('done was not accepted yet: check the screen first.')
                self.answer(reply, calls)
                self.guard.record(self.plan, done, capture.thumb(self.frame) if self.frame else None)
                verdict = self.guard.verdict()
                if verdict == 'repeat': self.messages.append({'role': 'user', 'content': '[From the app: you are repeating yourself. Try another route, or call done with ok=false.]'})
                if verdict == 'stuck': raise Finish('Stopped: no progress after repeated attempts.')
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
    policy.IN_FRONT[0], inputs.CHECK[0], inputs.LAST[0] = screen.front, policy.assert_foreground_ok, None
    over = threading.Event()
    kill.start_listener(job.stop, over.is_set)
    task = Task(job, sid, goal, decide, setup, screen)
    audit.write(job.id, 0, 'start', goal=goal, mode=task.opt['mode'], ask='never (Auto mode)' if auto() else task.opt['ask'])
    def where():
        """For the glow: the window in work, or None as soon as the task is stopped, also while the loop still waits for something."""
        if over.is_set() or job.cancel.is_set() or kill.tripped() or not setup()['glow']: return None
        return task.target.rect if task.target else ()
    try:
        screen.glow.start(where)
        text, ok = task.run()
        audit.write(job.id, task.calls, 'end', result=text, ok=ok)
        return text, ok
    except Halted:
        audit.write(job.id, task.calls, 'stopped')
        raise
    finally:
        over.set()
        screen.glow.stop()
        inputs.CHECK[0] = policy.EXPECTED[0] = policy.IN_FRONT[0] = inputs.LAST[0] = None
        LIVE.update(shot='', running=False)
        if job.cancel.is_set(): job.step(sid, count='Step %d of %d' % (task.calls, task.steps))
