"""Words: what of an answer is read aloud, and what a few short spoken phrases mean."""
import re

HINT = ('\n\n[From the app, not the user: the user said this aloud, so it was written down by speech recognition and can contain wrongly heard words. If a wrong word would change '
        'what you do, above all before you change, move or delete anything, ask first. '
        'Use your tools exactly as for a typed message: call them first, then answer. Search the web for anything that may have changed, such as news, sports, prices or who holds a post, and look into the folder before you say '
        'what is or is not in it. Never say that you looked, checked or found something unless you called a tool for it in this reply. '
        'Your reply is read aloud: talk like on the phone, in one to three short plain sentences. No headings, lists, tables, links or emoji. Write names, numbers and file names as usual, such as notes.txt. '
        'Code always goes in a ``` block, which is shown but not read aloud; say in one sentence what it does.]')
HEARD_ONLY = '\n[The user interrupted here and heard only this much. Do not continue or repeat it unless they ask.]'
UNHEARD = '(The user spoke before this answer was heard.)'
LONGEST = 1200   # characters of one answer that are read aloud
PIECE = 280      # characters in one request for speech
ACKS = ("I'm on it.", 'Let me check.', 'One moment.', 'Let me see.', 'Working on it.')
LATER = ("Got it. I'll do that next.", "Okay, I'll do that right after this.", "Sure, that's next.")
TOLD = ("Okay, I'll work that in.", "Got it, I'm changing that.")  # new words for a screen task that is running
PAUSED, RESUMED = 'Paused. Say continue when I should go on.', 'Okay, going on.'
OK_ON_SCREEN = 'I need your okay on the screen for this.'
FAILED = "That didn't work. The details are on the screen."
STOPPED = "Okay, I stopped."
NOTHING_YET = "I haven't said anything yet."
REST = 'The rest is on the screen.'
BYE = 'Bye for now.'
FIXED = {*ACKS, *LATER, *TOLD, PAUSED, RESUMED, OK_ON_SCREEN, FAILED, STOPPED, NOTHING_YET, BYE}

_norm = lambda t: re.sub(r"[^a-z0-9' ]+", ' ', t.lower().replace('\u2019', "'")).split()
_FILL = {'please', 'okay', 'ok', 'now', 'thanks', 'thank', 'you', 'so', 'well', 'oh', 'alright', 'all', 'right', 'just', 'hey', 'much', 'very', 'then', 'for', 'today'}
_BYE = {'bye', 'goodbye', 'bye bye', 'good bye', 'good night', 'see you', 'see you later', 'talk to you later', "that's it", 'end voice chat', 'end the voice chat', 'stop voice chat',
        'stop listening', 'hang up', 'end the call'}
_STOP = {'stop', 'stop it', 'stop that', 'wait stop', 'cancel', 'cancel that', 'cancel it', 'never mind', 'nevermind', 'forget it', 'stop talking', 'be quiet', 'quiet', 'shut up', 'enough', "that's enough"}
_AGAIN = {'say that again', 'say it again', 'repeat that', 'repeat it', 'can you repeat that', 'could you repeat that', 'can you say that again', 'could you say that again', 'what did you say',
          'come again', 'pardon', 'sorry what', 'once more'}
_NOISE = {'uh', 'um', 'hmm', 'mm', 'mhm', 'mm hmm', 'ah', 'oh', 'er', 'eh', 'huh', 'uh huh'}


def meaning(text):
    """'' for nothing said, 'bye', 'stop' or 'again' for these short phrases, else 'request'."""
    words = _norm(text)
    if not words or ' '.join(words) in _NOISE or all(w in _NOISE for w in words): return ''
    if len(words) > 7: return 'request'
    for kind, known in (('stop', _STOP), ('again', _AGAIN), ('bye', _BYE)):
        if ' '.join(words) in known: return kind
        a = list(words)
        while a and a[0] in _FILL: a.pop(0)
        while a and a[-1] in _FILL: a.pop()
        if ' '.join(a) in known: return kind
        if a and len(a) % 2 == 0 and a[:len(a) // 2] == a[len(a) // 2:] and ' '.join(a[:len(a) // 2]) in known: return kind  # "stop, stop"
    return 'request'


def is_echo(text, spoken):
    """Whether this is the AI's own voice, picked up by the microphone: at least 60% of its words were just said."""
    words, own = _norm(text), set(_norm(spoken))
    return len(words) >= 3 and sum(w in own for w in words) >= .6 * len(words)


def speakable(md):
    """An answer without everything that only makes sense on a screen."""
    t = re.split(r'\n\s*(?:#+\s*|\*\*)?(?:Sources?|Pages)(?: looked at)?(?::|\*\*)*\s*(?:\n|$)', '\n' + md, maxsplit=1, flags=re.I)[0]
    t = re.sub(r'(?s)```.*?(?:```|$)', '\nThe code is on the screen.\n', t)
    t = re.sub(r'(?m)(?:^[ \t]*\|.*\|[ \t]*$\n?)+', '\nThe table is on the screen.\n', t)
    t = re.sub(r'!\[[^\]]*\]\([^)]*\)', '', t)
    t = re.sub(r'\[([^\]]+)\]\((?:[^()]|\([^)]*\))*\)', r'\1', t)
    t = re.sub(r'<?https?://\S+', 'the link on the screen', t)
    t = re.sub(r'(?m)^\s*(?:#{1,6}\s+|>\s?|[-*+]\s+|\d{1,2}[.)]\s+)', '', t)
    t = re.sub(r'(?m)^\s*(?:[-*_]\s*){3,}$', '', t)
    t = re.sub(r'(\*\*|__|~~|`)', '', t)
    t = re.sub(r'(?<!\w)[*_](\S(?:[^*_\n]*\S)?)[*_](?!\w)', r'\1', t)
    t = re.sub('[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]', '', t)
    for a, b in (('\u2192', ' to '), ('\u2014', ', '), ('\u00d7', ' times '), ('\u2248', ' about ')): t = t.replace(a, b)
    lines = [' '.join(l.split()) for l in t.split('\n')]
    return ' '.join(l if l[-1] in '.!?:;,' else l + '.' for l in lines if re.search(r'\w', l)).strip()


_END = re.compile(r'[.!?]["\')\u201d\u2019]*(?=\s)')
_SHORT = re.compile(r'(?:(?:^|\n)\s*\d{1,2}|\b(?:Mr|Mrs|Ms|Dr|Prof|St|vs|etc|approx|No|Inc|Ltd|Jr|Sr)|\b[A-Za-z]|e\.g|i\.e)\.$')


def _cut_word(text, m):
    """A full stop that ends a short form or a list number, not a sentence."""
    return text[m.start()] == '.' and bool(_SHORT.search(text[max(0, m.start() - 12):m.start() + 1]))


def sentences(text):
    """Split into sentences; the last one may be unfinished."""
    out, at = [], 0
    for m in _END.finditer(text):
        if _cut_word(text, m): continue
        out.append(text[at:m.end()].strip())
        at = m.end()
    return out, text[at:].strip()


def pieces(text):
    """Text in parts that are each asked for once: whole sentences together, and long sentences cut at a comma or space."""
    done, rest = sentences(text)
    out = []
    for s in done + ([rest] if rest else []):
        while len(s) > PIECE:
            at = max(s.rfind(', ', 60, PIECE), s.rfind('; ', 60, PIECE)) + 1 or s.rfind(' ', 60, PIECE) or PIECE
            if at <= 0: at = PIECE
            out.append(s[:at].strip())
            s = s[at:].strip()
        if out and len(out[-1]) + len(s) < PIECE and len(out) > 1: out[-1] += ' ' + s  # the first stays short, so that it is heard soon
        elif s: out.append(s)
    return out


def ready(raw):
    """The part of an answer that is still being written and can already be spoken: whole sentences, nothing inside unfinished code or a table."""
    if raw.count('```') % 2: raw = raw[:raw.rfind('```')]
    ends = [m.end() for m in _END.finditer(raw) if not _cut_word(raw, m)]
    raw = raw[:max(ends[-1:] + [raw.rfind('\n') + 1])]
    return speakable(re.sub(r'(?m)(?:^[ \t]*\|.*\n?)+\Z', '', raw))


def heard(parts):
    """What the user really heard. parts: [(text, share that was played)]"""
    out = []
    for text, share in parts:
        if share >= .97: out.append(text)
        elif share > 0:
            words = text.split()
            n = int(len(words) * share)
            if n: out.append(' '.join(words[:n]))
            break
        else: break
    return ' '.join(out)


def progress(steps):
    """One specific sentence about the work that is going on, or '' if there is nothing specific to say."""
    live = [s for s in steps if s['status'] in ('waiting', 'running', 'retrying', 'queued')]
    agents = [s for s in steps if s.get('agent')]
    if agents and any(s.get('agent') for s in live):
        done, n = sum(s['status'] == 'done' for s in agents), len(agents)
        if n == 1: return 'My helper is still working on it.'
        return '%s of my %d helpers %s done so far.' % (done, n, 'is' if done == 1 else 'are') if done else 'My %d helpers are working on it.' % n
    says = {'coder': "I'm still writing the code.", 'reasoner': "I'm still thinking this through.", 'web': "I'm still looking things up on the web.",
            'files': "I'm still going through your files.", 'screen': "I'm still working in the window on your screen."}
    return next((says[s['role']] for s in reversed(live) if s['role'] in says), '')
