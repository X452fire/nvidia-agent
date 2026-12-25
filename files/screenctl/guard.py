"""Notices when the agent goes round in circles, which no error message would show."""
from .capture import differ


def points(actions): return [(a.x, a.y) for a in actions if a.x is not None and a.y is not None]


class LoopGuard:
    KEEP, WINDOW = 6, 4

    def __init__(self): self.steps, self.told = [], False

    def alike(self, a, b):
        """Two steps are the same when at least 2 of 4 things match: the plan, the actions, the places, the screen."""
        near = bool(a[2]) and len(a[2]) == len(b[2]) and all(abs(p[0] - q[0]) <= 50 and abs(p[1] - q[1]) <= 50 for p, q in zip(a[2], b[2]))
        return (bool(a[0]) and a[0] == b[0]) + (bool(a[1]) and a[1] == b[1]) + near + (differ(a[3], b[3]) < 0.05 if a[3] and b[3] else False) >= 2

    def record(self, plan, actions, shot):
        """actions: with x and y filled in where they point at something. shot: a thumbnail."""
        now = (' '.join(plan.lower().split()), [a.words() for a in actions], points(actions), shot)
        self.steps = (self.steps + [(now, any(self.alike(now, old) for old, _ in self.steps))])[-self.KEEP:]

    def verdict(self):
        """'ok', 'repeat' at two repeats within four steps, 'stuck' at a third one after that warning."""
        n = sum(again for _, again in self.steps[-self.WINDOW:])
        if n < 2:
            self.told = False
            return 'ok'
        if self.told and self.steps[-1][1]: return 'stuck'
        self.told = True
        return 'repeat'
