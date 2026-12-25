"""One voice conversation. NVIDIA's speech services only listen and speak; every request goes to the main brain like a typed one.

    microphone -> Gate -> Utterance (live recognition) -> _mind (what was meant) -> the brain -> _follow (its answer) -> _mouth (speech) -> page

An interruption silences the page at once. Only when real words follow is the answer trimmed to what was heard; after a cough or an echo it goes on."""
import json, logging, queue, threading, time, uuid
from . import speech, spoken
from .gate import Gate, PAUSES
from .http2 import LinkError

log = logging.getLogger('room')
DEFAULTS = {'on': False, 'voice': 'Aria', 'pause': 'standard', 'idle': 2}
IDLES = (1, 2, 5, 10, 15)
SETTINGS = dict(DEFAULTS)
ACK_AFTER, PROGRESS_AFTER, PROGRESS_AGAIN, PROGRESS_MOST = 1.8, 15, 25, 2  # seconds without a word; how many progress lines
PAGE_GONE = 10      # seconds without microphone sound after which the page is taken as closed
FAILS = 3           # so many things in a row that could not be recognised end the voice chat
AHEAD = 3           # clips made before they are needed
LINES = {}          # (voice, text) -> sound of the short fixed lines, so that they play at once
LIVE, LOCK = [None], threading.Lock()


def clean(b, now):
    """Settings from the page or the store, checked."""
    new = {k: b.get(k, now[k]) for k in DEFAULTS}
    if type(new['on']) is not bool: raise ValueError('Voice must be on or off.')
    if new['voice'] not in speech.VOICES: raise ValueError('That voice is not known.')
    if new['pause'] not in PAUSES: raise ValueError('The pause must be quick, standard or patient.')
    if type(new['idle']) is not int or new['idle'] not in IDLES: raise ValueError('Hang up after 1, 2, 5, 10 or 15 minutes.')
    return new


def load(saved):
    try: SETTINGS.update(clean(saved if isinstance(saved, dict) else {}, DEFAULTS))
    except ValueError: SETTINGS.update(DEFAULTS)


class Clip:
    """One piece of speech. Its sound stays until the next answer, so that it can be played again after a false alarm."""
    def __init__(self, n, text, job=None):
        self.n, self.text, self.job, self.sound, self.done, self.dropped, self.shown = n, text, job, bytearray(), False, False, False
        self.cond = threading.Condition()

    def add(self, sound):
        with self.cond:
            self.sound += sound
            self.cond.notify_all()

    def end(self):
        with self.cond:
            self.done = True
            self.cond.notify_all()

    def share(self, ms):
        """How much of it was played after ms. While it is still being made its length is a guess: 2.7 words a second."""
        if self.done: return min(1.0, ms * speech.RATE_OUT * 2 / 1000 / max(1, len(self.sound)))
        return min(.9, ms / 1000 * 2.7 / max(1, len(self.text.split())))


class Utterance:
    """One thing the user says, from the first sound to the pause. All of it is kept until it is recognised, so a failed call can be repeated."""
    def __init__(self, session, sound, cut):
        self.session, self.sound, self.cut, self.ended, self.cond = session, [sound], cut, False, threading.Condition()
        threading.Thread(target=self._run, daemon=True).start()

    def add(self, sound):
        with self.cond:
            if sound: self.sound.append(sound)
            else: self.ended = True
            self.cond.notify_all()

    def _run(self):
        s, text, error = self.session, '', None
        for which in range(len(speech.HEAR)):
            try:
                text, error = self._hear(which), None
                break
            except LinkError as e:
                error = e
                log.warning('speech recognition %s: %s', speech.HEAR[which][0], e)
                if s.over.is_set() or e.status in (7, 16): break
        with self.cond:  # a failure can come back while they are still talking
            while not self.ended and not s.over.is_set(): self.cond.wait(.5)
        s.turns.put((text, self.cut, speech.plain(error) if error else ''))

    def _hear(self, which):
        s, i = self.session, 0
        s.app.count()
        h = speech.Hearing(s.key, lambda t: s.emit('partial', text=t), which)
        while True:
            with self.cond:
                if i >= len(self.sound) and not self.ended: self.cond.wait(.5)
                new, ended = b''.join(self.sound[i:]), self.ended
                i = len(self.sound)
            if s.over.is_set():
                h.cancel()
                return ''
            for at in range(0, len(new), 6400): h.add(new[at:at + 6400])
            if h.over.is_set() and h.error and not h.text(): raise h.error
            if ended: return h.finish()


class Session:
    """app is what the voice may use of the main app: start(text), current(), count(), wait(cancel), trim(job, heard), stop(job)."""
    def __init__(self, app, key, settings):
        self.id, self.app, self.key, self.settings = uuid.uuid4().hex[:12], app, key, dict(settings)
        self.cond, self.events, self.ended = threading.Condition(), [], False  # read by the server like the events of a job
        self.over, self.why = threading.Event(), ''
        self.gate, self.ear, self.feeding = Gate(settings['pause']), None, threading.Lock()
        self.turns, self.queue, self.clips, self.n = queue.Queue(), queue.Queue(), [], 0
        self.lines, self.held, self.at, self.finished = threading.RLock(), False, (0, 0), 0
        self.cut_at, self.later, self.last_reply, self.fails, self.leaving, self.mute = (0, 0), [], '', 0, False, False
        self.told, self.silent, self.state, self.alive, self.busy, self.turn_line = set(), set(), '', time.monotonic(), time.monotonic(), 0
        for f in (self._mouth, self._mind, self._clock): threading.Thread(target=f, daemon=True).start()
        self._show('listening')

    # ---------- the page ----------
    def emit(self, kind, **data):
        with self.cond:
            self.events.append(json.dumps({'t': kind, **data}))
            self.cond.notify_all()

    def _show(self, state):
        if state != self.state:
            self.state = state
            self.emit('state', state=state)

    def feed(self, pcm, clip=0, ms=0, finished=0):
        """Sound from the microphone, with what the page is playing right now and the last clip that it finished."""
        with self.feeding:
            if self.over.is_set(): return
            self.alive = now = time.monotonic()
            if not self.held: self.at, self.finished = (clip, ms), max(self.finished, finished)
            for what, sound in self.gate.feed(pcm, clip > 0):
                if what in ('start', 'cut'):
                    self._hold()
                    self.ear = Utterance(self, sound, what == 'cut')
                elif self.ear: self.ear.add(sound)
                if what == 'end': self.ear = None
            job = self.app.current()
            if self.gate.open or clip or job or not self.turns.empty(): self.busy = now
            self._show('hearing' if self.gate.open else 'speaking' if clip or any(c.shown for c in self._waiting()) and not self.held else 'thinking' if job or self.held else 'listening')

    def clip(self, n):
        with self.lines: return next((c for c in self.clips if c.n == n and not c.dropped), None)

    def end(self, why=''):
        with self.cond:
            if self.over.is_set(): return
            self.over.set()
        self._drop()
        self.emit('end', why=why)
        with self.cond:
            self.ended = True
            self.cond.notify_all()
        self.turns.put(None)
        self.queue.put(None)
        with LOCK:
            if LIVE[0] is self: LIVE[0] = None

    # ---------- speaking ----------
    def say(self, text, job=None):
        """Put text in line to be spoken. job marks it as part of that job's answer."""
        with self.lines:
            if self.over.is_set() or (job and (self.mute or job in self.silent)): return
            if not (job and any(c.job is job for c in self.clips)) and not self._waiting(): self.clips = []
            for part in [text] if text in spoken.FIXED else spoken.pieces(text):
                self.n += 1
                c = Clip(self.n, part, job)
                self.clips.append(c)
                self.queue.put(c)

    def _waiting(self):
        """The pieces that the user has not heard to the end."""
        return [c for c in list(self.clips) if not c.dropped and c.n > self.finished]

    def _warm(self):
        """Make the next "I'm on it" before it is needed. This also shows early whether NVIDIA's voice works."""
        line = spoken.ACKS[(self.turn_line + 1) % len(spoken.ACKS)]
        if (self.settings['voice'], line) in LINES: return
        try: self._make(c := Clip(0, line))
        except LinkError as e:
            log.warning('speech output: %s', e)
            return self.emit('trouble', text=speech.plain(e) + ' Answers may only be on the screen.')
        if not self.over.is_set(): LINES[self.settings['voice'], line] = bytes(c.sound)

    def _mouth(self):
        warmed = -1
        while not self.over.is_set():
            try: c = self.queue.get(timeout=.3)
            except queue.Empty:
                if warmed != self.turn_line and self.app.current() is None:
                    warmed = self.turn_line
                    self._warm()
                continue
            if c is None: return
            while not c.dropped and not self.over.is_set() and sum(bool(x.sound) for x in self._waiting()) >= AHEAD: time.sleep(.1)
            if c.dropped: continue
            key = (self.settings['voice'], c.text)
            try:
                if key in LINES: c.add(LINES[key])
                else: self._make(c)
                self._play(c)
                if c.text in spoken.FIXED and not c.dropped: LINES[key] = bytes(c.sound)
            except LinkError as e:
                if c.dropped or self.over.is_set(): continue
                log.warning('speech output: %s', e)
                c.dropped = True
                if c.job and not self.mute:
                    self.mute = True  # until the next request, so that an answer does not go on after a hole
                    self.emit('trouble', text=speech.plain(e) + ' The answer is only on the screen.')
            finally: c.end()

    def _make(self, c):
        for again in (False, True):
            self.app.wait(self.over)
            def sound(s):
                c.add(s)
                self._play(c)
            try: return speech.speak(self.key, c.text, self.settings['voice'], sound, lambda: c.dropped or self.over.is_set())
            except LinkError as e:
                if e.status == 8: self.app.slow_down()
                if again or c.sound or c.dropped or e.status in (4, 7, 16): raise

    def _play(self, c):
        with self.lines:
            if c.shown or c.dropped or self.held or not c.sound or not c.n: return
            c.shown = True
            self.emit('clip', n=c.n, text=c.text, rate=speech.RATE_OUT, line=c.job is None)

    def _hold(self):
        """Somebody speaks: be silent, and remember where."""
        with self.lines:
            if self.held: return
            self.held, self.cut_at = True, self.at
            self.emit('cut')

    def _go_on(self):
        """It was nothing: play on from the piece that was cut."""
        with self.lines:
            if self.gate.open: return  # they are speaking again
            self.held = False
            first = self.cut_at[0] or self.finished + 1
            for c in self.clips:
                if c.n >= first and not c.dropped:
                    c.shown = False
                    self._play(c)

    def _drop(self):
        """Forget everything that was going to be said."""
        with self.lines:
            for c in self.clips:
                if c.n > self.finished: c.dropped = True

    def _settle(self):
        """The user really spoke. Silence the rest and trim the answer to what they heard. Returns the jobs whose answer was cut."""
        with self.lines:
            n, ms = self.cut_at
            mine = {}
            for c in self.clips:
                if c.job and not c.dropped: mine.setdefault(c.job, []).append(c)
            cut = {}
            for job, clips in mine.items():
                shares = [(c.text, 1.0 if c.n <= self.finished or c.n < n else c.share(ms) if c.n == n else 0.0) for c in clips]
                if job in self.told and all(share >= .97 for _, share in shares): continue
                self.silent.add(job)
                text = spoken.heard(shares)
                if text or job.answered: cut[job] = text  # a running answer of which nothing was heard is simply asked again
            self._drop()
            self.clips, self.held = [], self.gate.open
        for job, text in cut.items():
            self.app.trim(job, text)
            self.emit('trim', job=job.id, heard=text)
        return cut

    # ---------- understanding ----------
    def _mind(self):
        while not self.over.is_set():
            got = self.turns.get()
            if got is None: return
            try: self._turn(*got)
            except Exception:
                log.exception('voice turn failed')
                self.emit('trouble', text='Something went wrong with what you said. Please say it again.')
                self._go_on()

    def _turn(self, text, cut, error, waited=False):
        self.busy = time.monotonic()
        if waited: return self._ask(text)
        if error:
            self.fails += 1
            self.emit('trouble', text=error + ' Please say it again.')
            if self.fails >= FAILS: return self.end(error + ' The voice chat was ended.')
            return self._go_on()
        kind = spoken.meaning(text)
        with self.lines: own = ' '.join(c.text for c in self.clips[-6:] if c.shown)
        if kind and cut and spoken.is_echo(text, own):
            kind = ''
            self.gate.was_echo()
        if text: self.fails = 0
        if not kind:
            self.emit('partial', text='')
            return self._go_on()
        cut_jobs = self._settle()
        self.mute, self.leaving, job = False, False, self.app.current()
        if kind == 'bye':
            self.leaving = True
            self.later.clear()
            self.say(spoken.BYE)
            threading.Timer(4, lambda: self.leaving and self.end('You said goodbye.')).start()  # speaking again cancels it
        elif kind == 'stop':
            self.emit('partial', text='')
            self.later.clear()
            if job:
                self.app.stop(job)
                self.say(spoken.STOPPED)
        elif kind == 'again': self.say(self.last_reply or spoken.NOTHING_YET)
        elif job and (did := self.app.tell(text)):  # a screen task is running: this belongs to it
            self.turn_line += 1
            self.say({'stopped': spoken.STOPPED, 'paused': spoken.PAUSED, 'resumed': spoken.RESUMED}.get(did) or spoken.TOLD[self.turn_line % len(spoken.TOLD)])
        elif job and job not in cut_jobs and (not job.voice or any(s.startswith('call') for s in list(job.steps))):
            self.later.append(text)  # tools are at work: that is never broken off halfway by more speech
            self.emit('later', text=text)
            self.turn_line += 1
            self.say(spoken.LATER[self.turn_line % len(spoken.LATER)])
        else:
            if job:
                if job not in cut_jobs: text = job.text + ' ' + text  # they went on talking before the answer began: one request
                self.app.stop(job)
            self._ask(text)

    def _ask(self, text):
        """Hand a request to the brain, exactly like a typed message."""
        end = time.monotonic() + 15
        while self.app.current() and time.monotonic() < end and not self.over.is_set(): time.sleep(.05)
        if self.over.is_set(): return
        try: job = self.app.start(text)
        except ValueError as e:
            self.emit('trouble', text=str(e))
            return self.say(spoken.FAILED)
        self.emit('job', id=job.id, text=text)
        threading.Thread(target=self._follow, args=(job,), daemon=True).start()

    # ---------- the brain's answer ----------
    def _follow(self, job):
        """Speak the answer while it is being written, and short lines when it takes long."""
        i, raw, said, answer, asking, full = 0, '', '', {}, 0, False
        quiet, acked, lines, final = time.monotonic(), False, 0, None
        while final is None and not self.over.is_set():
            with job.cond:
                if i >= len(job.events) and not job.ended: job.cond.wait(.25)
                new = job.events[i:]
                i += len(new)
                if not new and job.ended: return
            for e in map(json.loads, new):
                if e['t'] == 'step':
                    s, was = e['step'], answer.get(e['step']['id'])
                    answer[s['id']] = s['answer']
                    if (was and not s['answer']) or (s['answer'] and s.get('output') == ''): 
                        raw = said = ''  # that text was not the answer
                        with self.lines:
                            for c in self.clips:
                                if c.job is job: c.job = None
                elif e['t'] == 'delta' and answer.get(e['id']): raw += e['text']
                elif e['t'] == 'ask':
                    asking += 1
                    self.say(spoken.OK_ON_SCREEN)
                elif e['t'] == 'asked': asking, quiet = max(0, asking - 1), time.monotonic()
                elif e['t'] == 'final': final = e
            if job.heard is not None: return  # cut by the user
            now, playing = time.monotonic(), self.held or bool(self._waiting())
            if final is None:
                part = spoken.ready(raw)
                rest = part[len(said):].strip() if part.startswith(said) else ''
                # the first sentence at once; later ones together while there is still something to say, which saves requests
                if rest and not full and (not said or not playing or len(rest) > 200):
                    full = self._part(job, said, rest)
                    said = part
                if playing or said: quiet = now
                elif asking: quiet = now
                elif not acked and now - quiet > ACK_AFTER:
                    acked, quiet = True, now
                    self.say(self._ack())
                elif lines < PROGRESS_MOST and now - quiet > (PROGRESS_AGAIN if lines else PROGRESS_AFTER):
                    line = spoken.progress(list(job.steps.values()))
                    quiet = now
                    if line:
                        lines += 1
                        self.say(line)
        if final is None or job.heard is not None: return
        if final['state'] == 'done':
            text = spoken.speakable(final['text'])
            self.last_reply = text[:spoken.LONGEST]
            rest = text[len(said):].strip() if text.startswith(said) else text
            if rest and not full: self._part(job, said if text.startswith(said) else '', rest)
        elif final['state'] == 'failed': self.say(spoken.FAILED)
        self.told.add(job)

    def _part(self, job, said, rest):
        """Say more of an answer. Returns True when it got too long to read out."""
        room = spoken.LONGEST - len(said)
        if len(rest) <= room:
            self.say(rest, job)
            return False
        done, _ = spoken.sentences(rest[:max(0, room)] + ' ')
        self.say(' '.join(done + [spoken.REST]), job)
        return True

    def _ack(self):
        self.turn_line += 1
        return spoken.ACKS[self.turn_line % len(spoken.ACKS)]

    # ---------- the clock ----------
    def _clock(self):
        while not self.over.wait(.5):
            now = time.monotonic()
            if now - self.alive > PAGE_GONE: return self.end('The microphone stopped sending.')
            if self.later and not self.leaving and not self.app.current():
                text, self.later = ' '.join(self.later), []
                self.turns.put((text, False, '', True))
            if now - self.busy > self.settings['idle'] * 60: return self.end('Nobody spoke for %d minute%s.' % (self.settings['idle'], '' if self.settings['idle'] == 1 else 's'))


def start(app, key):
    with LOCK: old = LIVE[0]
    if old: old.end('Voice was opened somewhere else.')
    s = Session(app, key, SETTINGS)
    with LOCK: LIVE[0] = s
    return s


def live(sid):
    s = LIVE[0]
    return s if s and s.id == sid and not s.over.is_set() else None
