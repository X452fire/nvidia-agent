"""The Second Brain's branches: about ten primary topics with tight sub-topics below them, kept stable as notes come and go.

All similarities are on mean-centred vectors, because every note is about the same person.
`vecs` is {note id: vector}; `scale` moves the usual limits to the scale of the vectors in use.
"""
import re, time, uuid

import numpy as np

LEAF_MAX, MIN_LEAF = 60, 3                     # a sub-topic's size; smaller groups wait in the pool ("Unsorted")
PRIMARY_TARGET, PRIMARY_CAP, PRIMARY_MAX_LEAVES = 10, 12, 9
GROUP_SIM, JOIN_SIM, JOIN_MARGIN, PARENT_SIM = 0.05, 0.40, 0.02, 0.30
POOL_MIN, POOL_LINK_SIM, POOL_GROUP_SIM = 4, 0.40, 0.45
MERGE_LEAF_SIM, MERGE_PRIMARY_SIM, RELABEL_SHARE = 0.80, 0.75, 0.5


def empty(): return {'nodes': {}, 'pool': [], 'alias': {}}
def of_kind(b, kind): return {k: v for k, v in b['nodes'].items() if v['kind'] == kind}
def notes_of(b, pid): return [n for l in of_kind(b, 'leaf').values() if l['parent'] == pid for n in l['notes']]
def place(b): return {n: (l['parent'], lid) for lid, l in of_kind(b, 'leaf').items() for n in l['notes']}


def _add(b, kind, parent=None, notes=None):
    nid = ('b_' if kind == 'primary' else 's_') + uuid.uuid4().hex[:10]
    b['nodes'][nid] = {'kind': kind, 'parent': parent, 'label': '', 'named': [], 'created': time.time(), **({} if notes is None else {'notes': list(notes)})}
    return nid


def _norm(x): return x / np.maximum(np.linalg.norm(x, axis=-1, keepdims=True), 1e-9)


def _link(sim, limit=-np.inf, target=1):
    """Average linkage: merge the two closest groups while there are more than `target` and they are at least `limit` similar."""
    n = len(sim)
    members = {i: [i] for i in range(n)}
    total, size, alive = np.array(sim, dtype=np.float64), np.ones(n), np.ones(n, dtype=bool)
    avg = total.copy()
    if n: np.fill_diagonal(avg, -np.inf)
    while len(members) > max(1, target):
        a, b = sorted(divmod(int(np.argmax(avg)), n))
        if not np.isfinite(avg[a, b]) or avg[a, b] < limit: break
        total[a, :] += total[b, :]
        total[:, a] = total[a, :]
        size[a] += size[b]
        alive[b] = False
        members[a] += members.pop(b)
        row = total[a, :] / (size[a] * size)
        row[~alive] = -np.inf
        row[a] = -np.inf
        avg[a, :] = avg[:, a] = row
        avg[b, :] = avg[:, b] = -np.inf
    return [members[i] for i in sorted(members)]


class Sorter:
    def __init__(self, b, vecs, scale=1.0):
        self.b, self.scale, self.ids = b, scale, list(vecs)
        self.x = np.array([vecs[i] for i in self.ids], dtype=np.float64)
        self.z = _norm(self.x - self.x.mean(axis=0))
        self.row = {n: i for i, n in enumerate(self.ids)}

    def centre(self, ids): return _norm(self.z[[self.row[i] for i in ids]].mean(axis=0))

    def groups(self, ids):
        """Finer groups inside some notes: centred on just these."""
        if len(ids) <= 3: return [ids]
        x = self.x[[self.row[i] for i in ids]]
        x = _norm(x - x.mean(axis=0))
        return sorted(([ids[j] for j in g] for g in _link(x @ x.T, GROUP_SIM * self.scale)), key=len, reverse=True)

    def split(self, ids, depth=0):
        parts = self.groups(ids)
        if len(parts) <= 1 or depth >= 4: return [ids]
        return [q for p in parts for q in (self.split(p, depth + 1) if len(p) > LEAF_MAX else [p])]

    def build(self):
        leaves = []
        for g in self.split(self.ids):
            if len(g) < MIN_LEAF: self.b['pool'] += g
            else: leaves.append(g)
        if leaves:
            c = np.array([self.centre(g) for g in leaves])
            for group in _link(c @ c.T, target=PRIMARY_TARGET):
                pid = _add(self.b, 'primary')
                for i in group: _add(self.b, 'leaf', pid, leaves[i])
        self.settle()

    def update(self):
        """Drop deleted notes, place new ones, then open, split and merge where needed."""
        b = self.b
        for l in of_kind(b, 'leaf').values(): l['notes'] = [i for i in l['notes'] if i in self.row]
        b['pool'] = [i for i in b['pool'] if i in self.row]
        self.tidy()
        placed, leaves = set(place(b)) | set(b['pool']), of_kind(b, 'leaf')
        keys, cents = list(leaves), [self.centre(l['notes']) for l in leaves.values()]
        for nid in self.ids:
            if nid in placed: continue
            s = sorted(((float(c @ self.z[self.row[nid]]), k) for c, k in zip(cents, keys)), reverse=True)
            fits = s and s[0][0] >= JOIN_SIM * self.scale and (len(s) < 2 or s[0][0] - s[1][0] >= JOIN_MARGIN)
            (leaves[s[0][1]]['notes'] if fits else b['pool']).append(nid)
        self.settle()

    def tidy(self):
        for k, l in list(of_kind(self.b, 'leaf').items()):
            if not l['notes']: del self.b['nodes'][k]
        for k in list(of_kind(self.b, 'primary')):
            if not notes_of(self.b, k): del self.b['nodes'][k]

    def settle(self):
        self.open_from_pool()
        self.split_leaves()
        self.merge()
        self.split_primaries()

    def open_from_pool(self):
        b, pool = self.b, self.b['pool']
        if len(pool) < POOL_MIN: return
        z = self.z[[self.row[i] for i in pool]]
        for g in _link(z @ z.T, POOL_LINK_SIM * self.scale):
            ids = [pool[i] for i in g]
            if len(ids) < POOL_MIN: continue
            c = self.centre(ids)
            if float(np.mean([self.z[self.row[i]] @ c for i in ids])) < POOL_GROUP_SIM * self.scale: continue
            near = max(((float(self.centre(notes_of(b, p)) @ c), p) for p in of_kind(b, 'primary')), default=None)
            old = near and (near[0] >= PARENT_SIM * self.scale or len(of_kind(b, 'primary')) >= PRIMARY_CAP)
            _add(b, 'leaf', near[1] if old else _add(b, 'primary'), ids)
            b['pool'] = [i for i in b['pool'] if i not in ids]

    def split_leaves(self):
        for l in list(of_kind(self.b, 'leaf').values()):
            if len(l['notes']) <= LEAF_MAX: continue
            parts = self.groups(l['notes'])
            if len(parts) <= 1: continue
            l['notes'] = parts[0]
            for p in parts[1:]:
                if len(p) < MIN_LEAF: self.b['pool'] += p
                else: _add(self.b, 'leaf', l['parent'], p)

    def merge(self):
        b = self.b
        for kind, limit in (('leaf', MERGE_LEAF_SIM), ('primary', MERGE_PRIMARY_SIM)):
            limit = 1 - (1 - limit) * (1 + (1 - min(1, self.scale)) * 0.5)
            while True:
                nodes = of_kind(b, kind)
                keys = sorted(nodes, key=lambda k: nodes[k]['created'])
                if len(keys) < 2: break
                c = np.array([self.centre(nodes[k]['notes'] if kind == 'leaf' else notes_of(b, k)) for k in keys])
                s = c @ c.T
                np.fill_diagonal(s, -9)
                i, j = sorted(divmod(int(np.argmax(s)), len(keys)))
                if s[i, j] < limit: break
                keep, gone = keys[i], keys[j]  # the older one stays, so its colour and name do too
                if kind == 'leaf': nodes[keep]['notes'] += nodes[gone]['notes']
                else:
                    for l in of_kind(b, 'leaf').values():
                        if l['parent'] == gone: l['parent'] = keep
                del b['nodes'][gone]
                b['alias'][gone] = keep
            self.tidy()

    def split_primaries(self):
        b = self.b
        for pid in list(of_kind(b, 'primary')):
            kids = [k for k, l in of_kind(b, 'leaf').items() if l['parent'] == pid]
            if len(kids) <= PRIMARY_MAX_LEAVES or len(of_kind(b, 'primary')) >= PRIMARY_CAP: continue
            c = np.array([self.centre(b['nodes'][k]['notes']) for k in kids])
            halves = sorted(_link(c @ c.T, target=2), key=lambda h: sum(len(b['nodes'][kids[i]]['notes']) for i in h), reverse=True)
            new = _add(b, 'primary')
            for i in halves[1]: b['nodes'][kids[i]]['parent'] = new


def resolve(b, bid):
    """A branch id, or an old one that was merged away, as the id it has now."""
    seen = set()
    while bid not in b['nodes'] and bid in b['alias'] and bid not in seen:
        seen.add(bid)
        bid = b['alias'][bid]
    return bid if bid in b['nodes'] else None


def keyword_label(texts, stop):
    count = {}
    for t in texts:
        for w in set(re.findall(r"[^\W\d_]{4,}", t.lower())) - stop: count[w] = count.get(w, 0) + 1
    return ' & '.join(w.capitalize() for w in sorted(count, key=lambda w: (-count[w], w))[:2]) or 'Notes'


def unnamed(b, model):
    """Branches that need a name: new ones, much changed ones, and (when a model can do it) ones named by keywords so far."""
    out = []
    for k, v in b['nodes'].items():
        ids, before = set(v['notes'] if v['kind'] == 'leaf' else notes_of(b, k)), set(v['named'])
        if not v['label'] or len(before ^ ids) / max(1, len(before | ids)) >= RELABEL_SHARE or (model and v.get('keywords')): out.append((k, sorted(ids)))
    return out
