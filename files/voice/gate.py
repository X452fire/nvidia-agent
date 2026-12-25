"""Finds speech in the microphone sound: when somebody starts, when they are done, and when they talk over the AI.
Only sound between those two moments is sent to NVIDIA. 260 ms of speech are
enough to interrupt, because after a false alarm the AI simply goes on."""
import math
from collections import deque
import numpy as np

RATE, FRAME = 16000, 320                   # 20 ms
LOW, HIGH = 250, 3500                      # the band where speech is loudest
QUIETEST = 10 ** (-52 / 20)                # softer than this is never speech
ABOVE_ROOM = 2.8                           # speech is this many times louder than the room
OPEN_FRAMES, KEEP = 3, 15                  # 60 ms of speech opens; 300 ms from before it is kept
PAUSES = {'quick': 500, 'standard': 800, 'patient': 1200}  # ms of silence that end a turn
CUT_LEVEL, CUT_ABOVE_ECHO, CUT_MS, WARM_MS = .025, 2.6, 260, 250  # talking over the AI: louder than its echo, for 260 ms, not in the first 250 ms it ever plays
GAP = 6                                    # frames of quiet (between syllables) before those 260 ms start to run back
STEADY = 75                                # a level that is never left for 1.5 s is the room, not speech: speech has gaps
LONGEST = 60_000 // 20                     # a turn ends after a minute


class Gate:
    def __init__(self, pause='standard'):
        self.pause, self.room, self.echo = PAUSES[pause] // 20, .002, .008
        self.rest, self.before = b'', deque(maxlen=KEEP + (CUT_MS // 20) + 2 * GAP)
        self.open, self.loud, self.quiet, self.length, self.spoken, self.gaps, self.playing_for = False, 0, 0, 0, 0, 0, 0
        self.known = False  # how loud the AI's echo is here, learned when it first speaks
        self.bins = np.fft.rfftfreq(FRAME, 1 / RATE)
        self.bins = (self.bins >= LOW) & (self.bins <= HIGH)
        self.window, self.levels = np.hanning(FRAME), deque(maxlen=STEADY)

    def level(self, frame):
        """Loudness of the speech band, 0 to 1."""
        x = np.frombuffer(frame, '<i2').astype(np.float64) / 32768
        power = np.abs(np.fft.rfft(x * self.window)[self.bins]) ** 2
        return math.sqrt(2 * float(power.sum()) / (FRAME * float((self.window ** 2).sum())))

    def feed(self, pcm, playing=False):
        """New sound from the microphone. Returns what happened: ('start', sound), ('cut', sound), ('sound', sound), ('end', None)."""
        out, self.rest = [], self.rest + pcm
        while len(self.rest) >= FRAME * 2:
            frame, self.rest = self.rest[:FRAME * 2], self.rest[FRAME * 2:]
            got = self._frame(frame, playing)
            if got and got[0] == 'sound' and out and out[-1][0] in ('sound', 'start', 'cut'): out[-1] = (out[-1][0], out[-1][1] + got[1])
            elif got: out.append(got)
        return out

    def _frame(self, frame, playing):
        level = self.level(frame)
        self.playing_for += bool(playing)
        self.levels.append(level)
        if not playing and len(self.levels) == STEADY: self.room = max(self.room, min(.05, min(self.levels)))
        if self.open:
            self.length += 1
            speech = level > self._bar(playing)
            self.quiet = 0 if speech else self.quiet + 1
            if self.quiet >= self.pause or self.length >= LONGEST:
                self.open, self.loud, self.spoken, self.gaps = False, 0, 0, 0
                self.before.clear()
                return 'end', None
            return 'sound', frame
        self.before.append(frame)
        if playing: return self._over_the_voice(level)
        self.spoken = self.gaps = 0
        if level > self._bar(False):
            self.loud += 1
            if self.loud >= OPEN_FRAMES: return self._start('start', KEEP)
        else:
            self.loud = 0
            self._learn_room(level)

    def _bar(self, playing): return max(QUIETEST, ABOVE_ROOM * self.room, CUT_ABOVE_ECHO * self.echo if playing else 0)

    def _learn_room(self, level):
        """The room's own noise: falls faster than it rises."""
        self.room += (level - self.room) * (.05 if level < self.room else .02)

    def _over_the_voice(self, level):
        self.loud = 0
        if not self.known:  # only once: later on, the user's voice in these moments would be taken for the echo and be ignored
            self.known = self.playing_for * 20 >= WARM_MS
            self.echo = max(self.echo, min(level, .05))
            return None
        if level > max(CUT_LEVEL, CUT_ABOVE_ECHO * self.echo):
            self.spoken, self.gaps = self.spoken + 1, 0
            if self.spoken * 20 >= CUT_MS: return self._start('cut', self.before.maxlen)
        else:
            self.gaps += 1
            if self.gaps > GAP: self.spoken = max(0, self.spoken - 1)
            self.echo += (level - self.echo) * (.03 if level > self.echo else .01)

    def _start(self, what, frames):
        kept = b''.join(list(self.before)[-frames:])
        self.before.clear()
        self.open, self.quiet, self.length, self.loud, self.spoken, self.gaps = True, 0, 0, 0, 0, 0
        self.levels.clear()
        return what, kept

    def was_echo(self):
        """The last interruption was the AI's own voice: be less sensitive to it."""
        self.echo = min(.15, self.echo * 1.4)
