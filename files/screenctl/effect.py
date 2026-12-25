"""Whether an action did anything. Two pictures of the window are compared here; they never leave this app."""
import numpy as np

CLICK, KEY = .45, .5     # seconds in which something should happen
QUIET_KEYS = {'ctrl+c', 'ctrl+insert', 'ctrl+s', 'ctrl+a', 'esc', 'home', 'end', 'ctrl+home', 'ctrl+end', 'shift', 'ctrl', 'alt'}  # often right without anything to see


def grey(frame): return np.asarray(frame.img.convert('L')).astype(np.int16) if frame else None


def differs(a, b, scale=1.25):
    """True when more changed than a blinking text cursor."""
    if a is None or b is None or a.shape != b.shape: return True
    d = np.abs(a - b) > 14
    if not d.any(): return False
    rows, cols = np.flatnonzero(d.any(axis=1)), np.flatnonzero(d.any(axis=0))
    return not (cols[-1] - cols[0] < 4 * scale and rows[-1] - rows[0] < 60 * scale)


def outside(a, b, box):
    """Whether something changed outside this box as well. A button that only lights up under the mouse has not done anything yet."""
    if a.shape != b.shape: return True
    d = np.abs(a - b) > 14
    d[max(0, box[1]):max(0, box[3]), max(0, box[0]):max(0, box[2])] = False
    return bool(d.any())


class NoEffect:
    """Counts, for each window, actions after which nothing changed. The same one is not done a third time; if another way does nothing either, the task ends."""
    MOST = 2

    def __init__(self): self.counts, self.other = {}, {}  # {(window, what): times}; {window: another way failed as well}

    def times(self, window, what): return self.counts.get((window, what), 0)
    def refused(self, window, what): return self.times(window, what) >= self.MOST

    def worked(self, window):
        self.counts = {k: n for k, n in self.counts.items() if k[0] != window}
        self.other.pop(window, None)

    def nothing(self, window, what, chain=True):
        """chain: whether it counts as another way that failed."""
        before = chain and any(k[0] == window and k[1] != what and n >= self.MOST for k, n in self.counts.items())
        self.counts[window, what] = self.times(window, what) + 1
        if before: self.other[window] = True

    def failed(self, window): return '; '.join('%s%s' % (what, ' (%d times)' % n if n > 1 else '') for (w, what), n in self.counts.items() if w == window)

    def tried(self, window):
        """What was tried without any effect, once another way failed as well. Otherwise ''."""
        return self.failed(window) if self.other.get(window) else ''
