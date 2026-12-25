"""Everything the agent did or was refused, one line of JSON each. Typed text is shortened, and keys in it are hidden."""
import hashlib, json, logging, os, tempfile, threading, time

import files

log, LOCK = logging.getLogger('room'), threading.Lock()
PATH = os.path.join(files.DATA, 'screen-audit.jsonl')
SHOTS = os.path.join(tempfile.gettempdir(), 'nvidia-agent-screens')
MOST, KEEP_HOURS = 5 * 1024 * 1024, 24


def write(job_id, step, event, **fields):
    line = {'time': time.strftime('%Y-%m-%d %H:%M:%S'), 'job': job_id, 'step': step, 'event': event}
    line.update({k: files.redact(v)[:300] if isinstance(v, str) else v for k, v in fields.items() if v not in (None, '')})
    try:
        with LOCK:
            os.makedirs(os.path.dirname(PATH), exist_ok=True)
            if os.path.exists(PATH) and os.path.getsize(PATH) > MOST: os.replace(PATH, PATH + '.1')
            with open(PATH, 'a', encoding='utf8') as f: f.write(json.dumps(line, ensure_ascii=False) + '\n')
        return True
    except OSError as e:
        log.error('screen audit not written: %s', e)
        return False


def last(n=300):
    try:
        with open(PATH, encoding='utf8') as f: return f.readlines()[-n:]
    except FileNotFoundError: return []


def digest(im): return hashlib.sha256(im.tobytes()).hexdigest()


def tidy():
    """Removes kept screenshots after a day."""
    if not os.path.isdir(SHOTS): return
    for e in os.scandir(SHOTS):
        if e.name.endswith('.jpg') and time.time() - e.stat().st_mtime > KEEP_HOURS * 3600: os.remove(e.path)


def keep(im, name):
    os.makedirs(SHOTS, exist_ok=True)
    im.save(os.path.join(SHOTS, name + '.jpg'), 'JPEG', quality=80)
