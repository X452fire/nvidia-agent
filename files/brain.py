"""The Second Brain: short notes about the user, each with its vector, sorted into stable branches.

Notes are found and saved here; the calls to NVIDIA come in as functions from main.py.
"""
import hashlib, re, threading, time, uuid

import numpy as np

import branches, data, files, threads, vectors

MAX_NOTES, NOTE_CHARS, AUTO_CHARS = 1000, 1200, 300
TOP, AUTO_MAX, AUTO_WORDS = 6, 3, 3
COLOURS = 12  # one per primary branch, kept for as long as the branch lives

AUTO_PROMPT = '''You keep the user's Second Brain: long-term memory made of short notes about their life. Read the latest exchange between the user and their assistant and pick out what is worth remembering for weeks or months: facts about the user and their world, such as projects and ideas, plans and goals, decisions, achievements, studies and work, preferences, important people, places, dates, habits, and things they own or use.
Rules:
- Only what the user said or confirmed about themselves or their world. Not general knowledge, not what the assistant looked up, wrote or did, not one-off requests or commands ("write a poem", "summarise this file"), not things only true for a moment, and never secrets (passwords, codes, keys, card or account numbers).
- A request can mention a lasting fact on the way. Keep the fact, not the request: from "My brother Tom moves to Oslo in May, write him a card" keep "The user's brother Tom moves to Oslo in May".
- If an existing note below already says it, leave it out. If you have new detail for one, give its id as update_id and write the full improved line.
- Each note is one standalone line in the third person ("The user ...", or their name if they gave it), under 200 characters. Today is %s: turn "tomorrow" or "next month" into a date, but never add a year or a detail the user did not say.
- If the user asks to remember something, always save it (unless it is a secret), even if it seems small.
- At most %d notes; usually none or one. When in doubt, leave it out.
%s
Reply with only JSON: {"notes": [{"text": "...", "update_id": "only when updating"}]}, or {"notes": []} when there is nothing.'''
LABEL_PROMPT = '''You name groups of personal notes for a mind map. Give each group one topic label of 1-3 words that covers all its notes, such as "University", "Project ideas" or "Family".
%s
Reply with only a JSON object from group number to label, such as {"1": "Family", "2": "Hobbies"}.''' % threads.DATA_RULE

SECRET_WORDS = re.compile(r'\b(pass(word|wd|code|phrase)|pwd|pin (code|number)|otp|one[- ]time code|2fa code|cvv|cvc|security code|api[ _-]?key|secret key|private key|'
                          r'access token|recovery (code|phrase)|seed phrase|sort code|routing number|account number|iban)\b.{0,20}?(\bis\b|[:=]|\d)|\bPINs?\b.{0,12}\d', re.I)
TOKEN = re.compile(r'(?<![\\/\w.-])(?=[\w+-]*\d)(?=[\w+-]*[A-Za-z])[\w+-]{28,}(?![\\/\w.-])')
UNDO, SORTING = {}, threading.Lock()


class Refused(ValueError): pass


def secret(text):
    """Why a text must not be saved, or ''."""
    for m in re.finditer(r'(?:\d[ -]?){13,19}', text):
        d = [int(x) for x in re.sub(r'\D', '', m[0])][::-1]
        if (sum(d[::2]) + sum(sum(divmod(2 * x, 10)) for x in d[1::2])) % 10 == 0: return 'it looks like a card number'
    if SECRET_WORDS.search(text): return 'it looks like a password, code or account detail'
    if files.redact(text) != text or TOKEN.search(text): return 'it looks like a key or token'
    return ''


def notes(): return data.rows('SELECT * FROM notes ORDER BY created, id')
def count(): return data.one('SELECT COUNT(*) n FROM notes')['n']


def close_to(text, by, vec, among):
    """[(how close from 0 = just related to 1 = the same, similarity, which limits, note)], best first. Each note is compared by NVIDIA's
    vectors if both have them, else by shared words."""
    plain, out = None, []
    for n in among:
        if vec is not None and n['emb'] and n['by'] == by: sim, lim = float(vectors.unit(vec) @ vectors.unpack(n['emb'])), vectors.limits(by)
        else:
            if plain is None: plain = vectors.word_vec(text)
            sim, lim = float(plain @ vectors.word_vec(n['text'])), vectors.BY_WORDS
        out.append(((sim - lim['recall']) / (1 - lim['recall']), sim, lim, n))
    return sorted(out, key=lambda x: -x[0])


def recall(text, by, vec, top=TOP):
    """The notes that fit a message: [(similarity, note)]."""
    return [(sim, n) for score, sim, _, n in close_to(text, by, vec, notes())[:top] if score >= 0]


def save(text, source='you', by=None, vec=None, update_id=None):
    """Add or update a note. Returns {'op': added | updated | unchanged | unsure, 'note', 'undo'}. A note that already exists is not saved twice;
    an automatic note that is close to another but not surely the same is left out."""
    text = ' '.join(text.split()) if source == 'auto' else text.strip()
    if not text: raise Refused('The note is empty.')
    if len(text) > (AUTO_CHARS if source == 'auto' else NOTE_CHARS): raise Refused('The note is too long. The limit is %d characters.' % NOTE_CHARS)
    why = secret(text)
    if why: raise Refused('Not saved: %s. The Second Brain does not keep secrets.' % why)
    now, blob = time.time(), (vectors.pack(vectors.unit(vec)), by) if vec is not None and by != vectors.WORDS else (None, None)
    with data.write() as c:
        def change(n):
            if n['text'] == text: return {'op': 'unchanged', 'note': n['id'], 'undo': ''}
            c.execute('UPDATE notes SET text=?, updated=?, emb=?, by=? WHERE id=?', (text, now, *blob, n['id']))
            return {'op': 'updated', 'note': n['id'], 'undo': _undo(n)}
        have = notes()
        if update_id:
            n = next((n for n in have if n['id'] == update_id), None)
            if not n: raise Refused('This note no longer exists.')
            if source != 'auto' or _builds_on(text, n['text']): return change(n)  # else the model named the wrong note: treat it as a new one
        for _, sim, lim, n in close_to(text, by, vec, have)[:3]:
            if sim >= lim['merge'] or n['text'].lower() == text.lower():
                return change(n) if set(vectors.words(text)) > set(vectors.words(n['text'])) else {'op': 'unchanged', 'note': n['id'], 'undo': ''}
            if sim >= lim['near'] and source == 'auto': return {'op': 'unsure', 'note': n['id'], 'undo': ''}
        nid = uuid.uuid4().hex[:8]
        c.execute('INSERT INTO notes VALUES(?,?,?,?,?,?,?)', (nid, text, source, now, now, *blob))
        if len(have) >= MAX_NOTES:  # the oldest automatic note makes room
            c.execute('DELETE FROM notes WHERE id=?', (next((n for n in have if n['source'] != 'you'), have[0])['id'],))
        return {'op': 'added', 'note': nid, 'undo': _undo({'id': nid, 'added': True})}


def _builds_on(new, old):
    """An automatic update must keep at least half of the words of the note it replaces, or a mix-up would wipe out a good note."""
    was = set(vectors.words(old))
    return len(was & set(vectors.words(new))) * 2 >= len(was)


def _undo(old):
    token = uuid.uuid4().hex[:12]
    UNDO[token] = old
    while len(UNDO) > 50: UNDO.pop(next(iter(UNDO)))
    return token


def forget_old_chat():
    """Notes that are only copies of old chat go when the chat is cleared."""
    with data.write() as c: c.execute("DELETE FROM notes WHERE source='old chat'")


def delete(nid):
    with data.write() as c:
        n = data.one('SELECT * FROM notes WHERE id=?', nid)
        if not n: raise Refused('This note no longer exists.')
        c.execute('DELETE FROM notes WHERE id=?', (nid,))
        return _undo(n)


def undo(token):
    n = UNDO.pop(token, None)
    if not n: raise Refused('This can no longer be undone.')
    with data.write() as c:
        c.execute('DELETE FROM notes WHERE id=?', (n['id'],))
        if not n.get('added'): c.execute('INSERT INTO notes VALUES(?,?,?,?,?,?,?)', [n[k] for k in ('id', 'text', 'source', 'created', 'updated', 'emb', 'by')])


def import_old(old):
    """Once: the notes from before the Second Brain, as they are."""
    with data.write() as c:
        if data.get('imported_notes'): return
        now = time.time()
        for i, n in enumerate(old):
            if isinstance(n, dict) and isinstance(n.get('text'), str) and n['text'].strip():
                c.execute('INSERT OR IGNORE INTO notes VALUES(?,?,?,?,?,NULL,NULL)', (str(n.get('id') or uuid.uuid4().hex[:8]), n['text'], 'old chat' if n.get('auto') else 'you', now + i / 1000, now + i / 1000))
        data.put('imported_notes', True)


def learn(exchange, said, by, vec, ask, embed):
    """The memory pass after a turn: at most 3 new facts. embed(texts) -> (by, vectors). Returns [(what happened, text)]."""
    if len(re.findall(r'\w+', said)) < AUTO_WORDS: return []
    near = [n for _, n in recall(said, by, vec, 8)]
    known = '\n'.join('[%s] %s' % (n['id'], n['text'][:300]) for n in near) or '(none)'
    question = (AUTO_PROMPT % (time.strftime('%d %b %Y'), AUTO_MAX, threads.DATA_RULE), threads.as_data('Existing notes closest to this exchange:\n%s\n\n%s' % (known, exchange)))
    try: got = threads.ask_json(ask, *question).get('notes')
    except ValueError: return []
    found = [(threads.clean(n.get('text'), AUTO_CHARS + 1), n.get('update_id')) for n in (got if isinstance(got, list) else []) if isinstance(n, dict)]
    found, out = [(t, u) for t, u in found if t and not secret(t)][:AUTO_MAX], []
    if not found: return []
    by, vecs = embed([t for t, _ in found])
    for (text, uid), v in zip(found, vecs or [None] * len(found)):
        try: r = save(text, 'auto', by, v, uid if uid in {n['id'] for n in near} else None)
        except Refused: continue
        if r['op'] in ('added', 'updated'): out.append((r['op'], text))
    return out


def without_vector(by, limit=32): return data.rows('SELECT * FROM notes WHERE by IS NOT ? LIMIT ?', by, limit)


def set_vectors(got, by, vecs):
    with data.write() as c:
        for n, v in zip(got, vecs): c.execute('UPDATE notes SET emb=?, by=? WHERE id=? AND text=?', (vectors.pack(vectors.unit(v)), by, n['id'], n['text']))


# ---------- branches ----------
def space(have):
    """Which vectors the branches and the map use: NVIDIA's as soon as half of the notes have them, else words."""
    kinds = [n['by'] for n in have if n['by']]
    top = max(set(kinds), key=kinds.count) if kinds else None
    return top if top and kinds.count(top) * 2 >= len(have) else vectors.WORDS


def in_space(have, by):
    return {n['id']: vectors.word_vec(n['text']) if by == vectors.WORDS else vectors.unpack(n['emb']) for n in have if by == vectors.WORDS or n['by'] == by}


def sort(ask=None):
    """Bring the branches in line with the notes. With `ask` a small model names them, else keywords do. Unchanged notes cost nothing."""
    with SORTING:
        have = notes()
        by = space(have)
        vecs, text = {k: v for k, v in in_space(have, by).items() if v.any()}, {n['id']: n['text'] for n in have}
        mark = hashlib.sha1('\n'.join([by] + sorted('%s:%s' % (n['id'], n['updated']) for n in have if n['id'] in vecs)).encode()).hexdigest()
        b = data.get('branches')
        fresh = not b or b['space'] != by
        if fresh: b = {**branches.empty(), 'space': by, 'mark': ''}
        if b['mark'] != mark:
            if vecs:
                s = branches.Sorter(b, vecs, vectors.limits(by)['scale'])
                s.build() if fresh or not b['nodes'] and not b['pool'] else s.update()
            else: b.update(branches.empty())
            b['mark'] = mark
        todo = branches.unnamed(b, bool(ask))
        names = {}
        if todo and ask:
            listing = '\n\n'.join('Group %d:\n%s' % (i + 1, '\n'.join('- ' + text[n][:200] for n in ids[:12])) for i, (_, ids) in enumerate(todo))
            try: names = threads.ask_json(ask, LABEL_PROMPT, threads.as_data(listing))
            except ValueError: pass
        for i, (k, ids) in enumerate(todo):
            label, node = threads.clean(names.get(str(i + 1)), 40), b['nodes'][k]
            node.update(label=label or node['label'] or branches.keyword_label([text[n] for n in ids], vectors.STOP), named=ids, keywords=not label)
        used = {v.get('slot') for v in branches.of_kind(b, 'primary').values()}
        for v in branches.of_kind(b, 'primary').values():
            if 'slot' not in v: used.add(v.setdefault('slot', next(i for i in range(COLOURS + 1) if i not in used)))
        if b != data.get('branches'): data.put('branches', b)
        return b


def needs_names():
    """True while some branch is still named by keywords, so that a small model should name it."""
    return any(v.get('keywords') for v in (data.get('branches') or branches.empty())['nodes'].values())


# ---------- the page ----------
def flat(vecs):
    """The two main directions of the vectors (PCA): [(x, y)] and how much of the spread they show, from 0 to 1."""
    x = np.array(vecs, dtype=np.float64)
    x = x - x.mean(axis=0)
    if len(x) < 3: return [(float(i), 0.0) for i in range(len(x))], 0.0
    _, s, axes = np.linalg.svd(x, full_matrices=False)
    axes = axes[:2]
    axes = axes * np.sign(axes[np.arange(len(axes)), np.abs(axes).argmax(axis=1)])[:, None]  # a fixed direction, so the picture never flips
    return [tuple(map(float, p)) for p in x @ axes.T], float((s[:2] ** 2).sum() / max((s ** 2).sum(), 1e-12))


def page(status):
    """Everything the Second Brain page shows."""
    b, have = sort(), notes()
    by, where = b['space'], branches.place(b)
    vecs = in_space(have, by)
    ids = [i for i in vecs if vecs[i].any()]
    points, share = flat([vecs[i] for i in ids]) if ids else ([], 0.0)
    at = dict(zip(ids, points))
    prim = branches.of_kind(b, 'primary')
    return {'notes': [{'id': n['id'], 'text': n['text'], 'source': n['source'], 'created': n['created'], 'updated': n['updated'], 'embedded': bool(n['emb']),
                       'branch': where.get(n['id'], (None, None))[0], 'leaf': where.get(n['id'], (None, None))[1], 'at': at.get(n['id'])} for n in reversed(have)],
            'branches': [{'id': k, 'label': v['label'], 'slot': v['slot'], 'size': len(branches.notes_of(b, k))} for k, v in sorted(prim.items(), key=lambda x: x[1]['created'])],
            'leaves': {k: v['label'] for k, v in branches.of_kind(b, 'leaf').items()},
            'vectors': {'by': by, 'words': by == vectors.WORDS, 'dims': len(next(iter(vecs.values()), ())), 'embedded': sum(bool(n['emb']) for n in have), 'share': share, **status}}


def look(nid):
    """One note with its vector and its nearest neighbours."""
    n = data.one('SELECT * FROM notes WHERE id=?', nid)
    if not n: raise Refused('This note no longer exists.')
    by = n['by'] or vectors.WORDS
    vecs = in_space(notes(), by)
    v = vecs.pop(nid)
    near = sorted(((round(float(v @ u), 3), i) for i, u in vecs.items()), reverse=True)[:6]
    return {'id': nid, 'by': by, 'words': by == vectors.WORDS, 'dims': len(v), 'filled': int(np.count_nonzero(v)), 'vector': [round(float(x), 3) for x in v],
            'near': [{'id': i, 'sim': s} for s, i in near if s > 0], 'limits': {k: vectors.limits(by)[k] for k in ('merge', 'recall')}}
