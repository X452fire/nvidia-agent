"""Vectors for notes and messages, and how close is close.

The real vectors come from NVIDIA's embedding model. While that is not available, a simple word vector made here takes its
place: it only sees shared words, not meaning. The two kinds are never compared with each other.
"""
import logging, re, zlib

import numpy as np

import data

log = logging.getLogger('room')
WORDS, WORD_DIMS = 'words', 512
STOP = set('''a an the and or of to in on for with at by from as is are was were be been it its this that these those he she they his her their
them him i me my we our you your has have had will would can could should do does did not no so but if then than into about over after before
also just more most very get got what when where which who why how there here user users asked answer please want wants tell sentence sentences short reply'''.split())

# The usual limits, tuned on OpenAI's text-embedding-3-small. Another model has another scale, so they are moved to it:
# LOW and HIGH are about what unrelated and reworded sentences score on that model.
LOW, HIGH = 0.10, 0.78
DEFAULTS = {'stay': 0.80, 'merge': 0.86, 'near': 0.72, 'recall': 0.15, 'scale': 1.0}
# Word vectors, measured on example notes: high enough that only nearly equal lines count as the same.
BY_WORDS = {'stay': 0.45, 'merge': 0.86, 'near': 0.80, 'recall': 0.12, 'scale': 0.45}
PROBE = [  # (a line, the same said differently, a different fact that looks alike)
    ('Sam is learning to play the piano', 'Sam has started taking piano lessons', 'Sam is learning to play chess'),
    ('The team meeting is every Monday at 9', 'There is a weekly team meeting on Mondays at nine', 'The team meeting is every Friday at 9'),
    ('My sister lives in Leeds', 'Leeds is where my sister has her home', 'My sister lives in York'),
    ('The user prefers dark mode in apps', 'Dark themes are what the user likes in software', 'The user prefers light mode in apps'),
    ('We are saving money for a trip to Japan', 'They put money aside to travel to Japan', 'We are saving money for a new car'),
    ('The website is built with React', 'React is the framework used for the site', 'The website is built with Vue')]


def words(text):
    out = []
    for w in re.findall(r'[^\W_]+', text.lower()):
        if len(w) < 3 or w in STOP: continue
        for end in ('ing', 'ed', 'es', 's'):
            if w.endswith(end) and len(w) - len(end) >= 3:
                w = w[:-len(end)]
                break
        out.append(w)
    return out


def unit(v):
    v = np.asarray(v, dtype=np.float32)
    n = float(np.linalg.norm(v))
    return v / n if n else v


def word_vec(text):
    """Shared words, plus a little for shared parts of words."""
    v = np.zeros(WORD_DIMS, dtype=np.float32)
    for w in words(text):
        for part, much in [(w, 1.0)] + [('#' + w[i:i + 4], 0.3) for i in range(len(w) - 3)]:
            h = zlib.crc32(part.encode())
            v[h % WORD_DIMS] += much if h >> 20 & 1 else -much
    return unit(np.sign(v) * np.sqrt(np.abs(v)))


def pack(v): return np.asarray(v, dtype=np.float32).tobytes()
def unpack(b): return np.frombuffer(b, dtype=np.float32)


def limits(by):
    """The limits for one kind of vector. The usual ones until the model has been measured."""
    if by == WORDS: return BY_WORDS
    return data.get('limits:' + by) or DEFAULTS


def measure(by, embed):
    """Once per embedding model: see how it scores known pairs and move the limits to its scale. embed(texts) -> vectors."""
    if by == WORDS or data.get('limits:' + by): return
    got = [unit(v) for v in embed([t for row in PROBE for t in row])]
    trio = [got[i:i + 3] for i in range(0, len(got), 3)]
    same = [float(a @ b) for a, b, _ in trio]
    alike = [float(a @ c) for a, _, c in trio]
    other = [float(trio[i][0] @ trio[j][0]) for i in range(len(trio)) for j in range(i)]
    lo, hi = float(np.mean(other)), float(np.mean(same))
    if hi - lo < 0.05:
        log.warning('%s hardly tells sentences apart; keeping the usual limits', by)
        return
    move = lambda t: lo + (t - LOW) / (HIGH - LOW) * (hi - lo)
    merge = min(0.99, max(move(DEFAULTS['merge']), max(alike) + 0.02))  # two different facts must never count as one
    data.put('limits:' + by, {'stay': round(min(0.97, move(DEFAULTS['stay'])), 3), 'merge': round(merge, 3), 'near': round(min(merge, max(move(DEFAULTS['near']), max(alike) + 0.01)), 3),
                              'recall': round(move(DEFAULTS['recall']), 3), 'scale': round((hi - lo) / (HIGH - LOW), 3)})
