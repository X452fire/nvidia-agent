"""The file tools of the main brain: what it may do on this PC, when the user must agree, the activity log and undo.

The AI may use every drive and folder that the user's Windows account can open, apart from an optional deny list.
Every action is planned first (nothing is changed), then approved if needed, then run. main.py sets `store`.
"""
import ctypes, difflib, hashlib, logging, os, re, shutil, stat, struct, sys, threading, time, uuid
from ctypes import wintypes

import attach
from settings import FOLDER as DATA

log = logging.getLogger('room')
store = None  # the store function of main.py

HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.realpath(os.path.expanduser('~'))
BACKUPS = os.path.join(DATA, 'backups')
RESULT_CHARS, PREVIEW_CHARS, WRITE_CHARS = 40_000, 20_000, 1_000_000
LOG_ITEMS, LIST_ITEMS, HITS, SEARCH_SECS, READ_MAX = 300, 300, 50, 45, 100 * 1024 * 1024
HIDDEN = '[hidden: looks like a key or password]'
LOCK = threading.RLock()  # one file action at a time


class Refused(Exception):
    """The action is not possible or not allowed. The message goes to the model and into the log."""


# ---------- which paths ----------
class GUID(ctypes.Structure):
    _fields_ = [('a', wintypes.DWORD), ('b', wintypes.WORD), ('c', wintypes.WORD), ('d', ctypes.c_ubyte * 8)]


def known_folder(guid, fallback):
    """Where Windows keeps Documents and so on (they may have been moved to OneDrive)."""
    g, out = GUID.from_buffer_copy(uuid.UUID(guid).bytes_le), ctypes.c_wchar_p()
    try:
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(out)) == 0 and out.value:
            return os.path.realpath(out.value)
    except OSError as e: log.warning('known folder lookup failed: %s', e)
    finally: ctypes.windll.ole32.CoTaskMemFree(out)
    return os.path.join(HOME, fallback)


USUAL = [known_folder('FDD39AD0-238F-46AF-ADB4-6C85480369C7', 'Documents'), known_folder('B4BFCC3A-DB2C-424C-B029-7FE99A87C641', 'Desktop'),
         known_folder('374DE290-123F-4565-9164-39C4925E467B', 'Downloads')]
APP, RUNTIME = os.path.dirname(HERE), os.path.dirname(os.path.realpath(sys.executable))
# These folders themselves (not what is in them) are never moved or deleted: Windows or this app would stop working.
VITAL = sorted({os.path.realpath(p) for p in [
    os.environ.get('SystemRoot') or r'C:\Windows', *(os.environ.get(v) for v in ('ProgramFiles', 'ProgramFiles(x86)', 'ProgramW6432', 'ProgramData')),
    os.environ.get('APPDATA'), os.environ.get('LOCALAPPDATA'), HOME, APP, HERE, RUNTIME, DATA, BACKUPS, *USUAL] if p})
LATE = {'appdata', 'windows', 'program files', 'program files (x86)', 'programdata', '$recycle.bin'}  # searched after everything else
# Files that hold passwords or keys can be listed, moved and deleted, but their text is never sent to a model.
SECRET_DIR = {'.ssh', '.aws', '.azure', '.gnupg', '.kube'}
SECRET_NAME = re.compile(r'^(\.env(\..*)?|.*\.(pem|key|pfx|p12|ppk|kdbx?|keystore|jks|env)|id_(rsa|dsa|ecdsa|ed25519).*|'
                         r'\.(netrc|npmrc|pypirc|pgpass|git-credentials|credentials\.json|claude\.json)|_netrc|wallet\.dat|service[-_]?account.*\.json|.*recovery[ _-]?codes?.*|'
                         r'(.*[ _.-])?(creds?|credentials?|secrets?|passwords?|passwd|passcodes?|tokens?|api[ _-]?keys?|keys)([_-][^. ]*)?'
                         r'(\.(txt|json|ya?ml|ini|cfg|conf|toml|xml|csv|docx?|xlsx?|bak))?)$', re.I)
SECRET_TEXT = re.compile(r'nvapi-[\w-]{16,}|\bsk-[\w-]{20,}|\bgh[pousr]_\w{20,}|\bgithub_pat_\w{20,}|\bxox[abprs]-[\w-]{10,}|\bAKIA[0-9A-Z]{16}\b|\bAIza[\w-]{30,}|'
                         r'\bglpat-[\w-]{16,}|\beyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(-----END [A-Z ]*PRIVATE KEY-----|\Z)', re.S)
# "access_token": "ya29..." and the like: a value with a digit in quotes, next to a telling name
SECRET_FIELD = re.compile(r"""(["']?[\w-]*(?:password|passwd|secret|token|api_?key|private_?key)[\w-]*["']?\s*[:=]\s*)(["'])(?=[^"'\s]*\d)[^"'\s]{7,}\2""", re.I)
RUNS_CODE = {'windowspowershell', 'powershell', '.git', '.vscode', '.idea', 'autorun.inf', 'desktop.ini'}
PLAIN = {'.txt', '.md', '.csv', '.log', '.html', '.json'}  # what may change in the app's own folder without asking
NOT_TEXT = attach.IMAGES | set(attach.OLD) | {'.pdf', '.docx', '.xlsx', '.xlsm', '.pptx', '.zip', '.exe', '.dll', '.lnk', '.mp3', '.mp4'}


def within(path, folder):
    p, f = os.path.normcase(path), os.path.normcase(folder).rstrip('\\')
    return p == f or p.startswith(f + '\\')


def denied(path):
    """True if the user put this place on the deny list."""
    return any(within(path, d) for d in settings()['deny'])


def secret(path):
    """True for files whose text is a password or key, going by their name or folder."""
    *folders, name = path[3:].lower().split('\\')
    return bool(SECRET_NAME.match(name)) or name in SECRET_DIR or any(f in SECRET_DIR for f in folders)


def drives():
    bits = ctypes.windll.kernel32.GetLogicalDrives()
    return [chr(65 + i) + ':\\' for i in range(26) if bits >> i & 1]


def resolve(path):
    """The real, full path, with links followed. Refuses what is not a normal path on this PC."""
    if not isinstance(path, str) or not path.strip(): raise Refused('No path was given.')
    p = path.strip().strip('"').replace('/', '\\')
    if p == '~' or p.startswith('~\\'): p = HOME + p[1:]
    if re.fullmatch(r'[A-Za-z]:', p): p += '\\'
    if p.startswith('\\\\'): raise Refused('Use a path with a drive letter. Network and device paths are not allowed.')
    if not re.match(r'[A-Za-z]:\\', p): raise Refused('Give the full path, for example %s\\file.txt' % USUAL[0])
    if re.search(r'[\x00-\x1f<>:"|?*]', p[2:]): raise Refused('This path has characters that are not allowed.')
    if any(re.fullmatch(r'(con|prn|aux|nul|com\d|lpt\d)(\..*)?', part.strip(), re.I) for part in p[3:].split('\\')): raise Refused('Windows reserves this name.')
    full = os.path.abspath(p)
    real = os.path.realpath(full)
    if not re.match(r'[A-Za-z]:\\', real):
        if ctypes.windll.kernel32.GetDriveTypeW(full[:3]) != 4: raise Refused('This link leads to the network, which is not allowed.')
        real = full  # a network drive that the user connected under a letter
    if any(denied(x) for x in (full, real)): raise Refused('Not allowed: the user put this folder on the deny list.')
    return real


def is_link(path):
    """Links and junctions lead elsewhere. OneDrive's own marks are not links."""
    try: return getattr(os.lstat(path), 'st_reparse_tag', 0) in (stat.IO_REPARSE_TAG_SYMLINK, stat.IO_REPARSE_TAG_MOUNT_POINT)
    except OSError: return True


# ---------- settings ----------
def settings():
    s = store('get', 'files')
    s = s if isinstance(s, dict) else {}
    deny = s.get('deny')
    return {'mode': 'auto' if s.get('mode') == 'auto' else 'manual', 'deny': deny if isinstance(deny, list) else []}


def change_settings(b):
    s = settings()
    if 'mode' in b:
        if b['mode'] not in ('manual', 'auto'): raise ValueError('The mode is manual or auto.')
        s['mode'] = b['mode']
    if 'deny' in b:
        if not isinstance(b['deny'], list) or len(b['deny']) > 50: raise ValueError('The folder list is not valid.')
        out = []
        for f in b['deny']:
            f = f.strip().strip('"').replace('/', '\\') if isinstance(f, str) else ''
            if not re.match(r'[A-Za-z]:\\', f): raise ValueError('Give the full path of a folder, such as %s' % USUAL[0])
            real = os.path.realpath(f)
            if real not in s['deny'] and not os.path.isdir(real): raise ValueError('This folder does not exist: ' + real[:200])
            if real not in out: out.append(real)
        s['deny'] = out
    store('set', 'files', s)
    return s


# ---------- small helpers ----------
def redact(text):
    return SECRET_FIELD.sub(lambda m: m[1] + m[2] + HIDDEN + m[2], SECRET_TEXT.sub(HIDDEN, text))


def size_text(n):
    return '%d bytes' % n if n < 1024 else '%.1f KB' % (n / 1024) if n < 1024 ** 2 else '%.1f MB' % (n / 1024 ** 2)


def stamp(path):
    """Changes when the file or folder changes, so that what was approved is what is done."""
    try:
        s = os.stat(path)
        return s.st_size, s.st_mtime_ns, stat.S_ISDIR(s.st_mode)
    except OSError: return None


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''): h.update(block)
    return h.hexdigest()


def cut(text, limit):
    if len(text) <= limit: return text
    return text[:limit] + '\n[... %d more characters are not shown]' % (len(text) - limit)


def load(path):
    if os.path.getsize(path) > READ_MAX: raise Refused('This file is too big. The limit is %d MB.' % (READ_MAX // 1024 // 1024))
    with open(path, 'rb') as f: return f.read()


def backup(path):
    """Copies a file aside before it is changed. Without a good copy nothing is changed."""
    os.makedirs(BACKUPS, exist_ok=True)
    to = os.path.join(BACKUPS, '%s-%s-%s' % (time.strftime('%Y%m%d-%H%M%S'), uuid.uuid4().hex[:6], os.path.basename(path)[-100:]))
    shutil.copy2(path, to)
    if digest(to) != digest(path): raise Refused('The backup failed, so nothing was changed.')
    return to


def write(path, data):
    """Writes a file. If that fails halfway, the old content is put back."""
    old = load(path) if os.path.exists(path) else None
    try:
        with open(path, 'wb') as f: f.write(data)
    except OSError:
        if old is not None:
            with open(path, 'wb') as f: f.write(old)
        raise


def walk(folder, deadline):
    """Files below a folder, without following links and without the deny list. Program and system folders come last."""
    deny = settings()['deny']
    closed = lambda p: any(within(p, d) for d in deny)
    todo = [folder]
    late = []
    while todo or late:
        if not todo: todo, late = late, []
        for root, dirs, names in os.walk(todo.pop(0)):
            if time.monotonic() > deadline: return
            keep = sorted(d for d in dirs if d.lower() not in ('node_modules', '.git', '__pycache__') and not closed(os.path.join(root, d))
                          and not is_link(os.path.join(root, d)))
            late += [os.path.join(root, d) for d in keep if d.lower() in LATE]
            dirs[:] = [d for d in keep if d.lower() not in LATE]
            for n in sorted(names):
                p = os.path.join(root, n)
                if not is_link(p): yield p


# ---------- Recycle Bin ----------
class FileOp(ctypes.Structure):
    _fields_ = [('hwnd', wintypes.HWND), ('func', wintypes.UINT), ('source', ctypes.c_void_p), ('target', ctypes.c_void_p), ('flags', wintypes.WORD),
                ('aborted', wintypes.BOOL), ('mappings', ctypes.c_void_p), ('title', wintypes.LPCWSTR)]

CLOUD_ONLY = 0x400000  # OneDrive keeps this file online; Windows would not put it in the local bin


def bin_limit(root):
    """Bytes that fit in the Recycle Bin of a drive; 0 if it deletes at once."""
    import winreg
    name = ctypes.create_unicode_buffer(60)
    if not ctypes.windll.kernel32.GetVolumeNameForVolumeMountPointW(root, name, 60): return 0
    guid = re.search(r'\{.*\}', name.value)
    places = [r'Software\Microsoft\Windows\CurrentVersion\Explorer\BitBucket\Volume\%s' % (guid.group() if guid else '')]
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Policies\Explorer') as k:
            if winreg.QueryValueEx(k, 'NoRecycleFiles')[0]: return 0
    except OSError: pass  # no such policy, the usual case
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, places[0]) as k:
            if winreg.QueryValueEx(k, 'NukeOnDelete')[0]: return 0
            return winreg.QueryValueEx(k, 'MaxCapacity')[0] * 1024 * 1024
    except OSError: return 1024 ** 3  # never set for this drive: Windows uses a default of several GB


def bin_items(root):
    """Index files ($I...) in the user's Recycle Bin on a drive."""
    out, top = set(), os.path.join(root, '$Recycle.Bin')
    for sid in os.listdir(top) if os.path.isdir(top) else []:
        try: out |= {os.path.join(top, sid, n) for n in os.listdir(os.path.join(top, sid)) if n.upper().startswith('$I')}
        except OSError: pass  # the bin of another user
    return out


def bin_origin(index):
    """The path that an item in the Recycle Bin came from."""
    try:
        with open(index, 'rb') as f: d = f.read()
        if struct.unpack_from('<q', d)[0] == 2: return d[28:28 + struct.unpack_from('<i', d, 24)[0] * 2].decode('utf-16-le').rstrip('\0')
        return d[24:].decode('utf-16-le').split('\0')[0]
    except (OSError, struct.error, UnicodeDecodeError): return ''


def measure(path):
    """(files, folders, bytes, cloud-only files) of a file or folder."""
    if not os.path.isdir(path): st = os.stat(path); return 1, 0, st.st_size, [path] if st.st_file_attributes & CLOUD_ONLY else []
    files = folders = total = 0
    cloud = []
    for root, dirs, names in os.walk(path):
        dirs[:] = [d for d in dirs if not is_link(os.path.join(root, d))]
        folders += len(dirs)
        for n in names:
            st = os.lstat(os.path.join(root, n))
            files, total = files + 1, total + st.st_size
            if st.st_file_attributes & CLOUD_ONLY: cloud.append(os.path.join(root, n))
    return files, folders, total, cloud


def recycle(path):
    """Moves a file or folder to the Recycle Bin and returns where it is there. Never deletes for good."""
    root = path[:3]
    if within(path, root + '$Recycle.Bin'): raise Refused('This is already in the Recycle Bin. Only the user can empty it.')
    if len(path) > 255: raise Refused('This path is too long for the Recycle Bin, so nothing was deleted.')
    if ctypes.windll.kernel32.GetDriveTypeW(root) != 3: raise Refused('This drive has no Recycle Bin, so nothing was deleted.')
    _, _, size, cloud = measure(path)
    if size >= bin_limit(root): raise Refused('This does not fit in the Recycle Bin or the bin is switched off, so nothing was deleted.')
    if cloud:
        if sum(os.path.getsize(p) for p in cloud) > 200 * 1024 * 1024: raise Refused('Too much of this is stored only online in OneDrive, so nothing was deleted.')
        for p in cloud: digest(p)  # reading it brings it to this PC, so that the bin can keep it
    before = bin_items(root)
    source = ctypes.create_unicode_buffer(path + '\0')
    # FO_DELETE; allow undo, no question, silent, no error window, but warn if Windows would delete it for good
    op = FileOp(None, 3, ctypes.addressof(source), None, 0x40 | 0x10 | 0x4 | 0x400 | 0x4000, False, None, None)
    failed = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    index, end = None, time.monotonic() + 3  # the bin may show the item a moment after Windows says it is done
    while not index:
        index = next((i for i in bin_items(root) - before if os.path.normcase(bin_origin(i)) == os.path.normcase(path)), None)
        if index or failed or op.aborted or time.monotonic() > end: break
        time.sleep(0.05)
    if os.path.lexists(path): raise Refused('Windows could not delete this. It may be open in a program.')
    if failed or op.aborted or not index: raise Refused('Windows reported a problem while deleting. Look for the item in the Recycle Bin.')
    return {'kind': 'bin', 'index': index, 'data': os.path.join(os.path.dirname(index), '$R' + os.path.basename(index)[2:]), 'to': path}


# ---------- the tools ----------
S = {'type': 'string'}
PATH = {'type': 'string', 'description': 'Full path'}
TOOLS = {  # title: name of the card; props and need: the arguments
    'list_folder': {'title': 'List a folder', 'props': {'path': PATH, 'newest_first': {'type': 'boolean', 'description': 'Sort by date, newest on top'},
                                                         'filter': {'type': 'string', 'description': 'Only names with this text, such as .pdf'}},
                    'need': ['path'], 'about': 'List the files and folders in any folder or drive, with size and date of the last change.'},
    'read_file': {'title': 'Read a file', 'props': {'path': PATH, 'start_line': {'type': 'integer', 'description': 'For long files: first line to read'}}, 'need': ['path'],
                  'about': 'Read any text, code, PDF, Word, Excel or picture file on the PC.'},
    'search_files': {'title': 'Search files', 'props': {'folder': PATH, 'text': {'type': 'string', 'description': 'Text to find in names and contents'}}, 'need': ['folder', 'text'],
                     'about': 'Find files below any folder or drive whose name or text contains some words. Ignores upper and lower case.'},
    'create_file': {'title': 'Create a file', 'props': {'path': PATH, 'content': S, 'overwrite': {'type': 'boolean', 'description': 'Replace an existing file'}}, 'need': ['path', 'content'],
                    'about': 'Create a text file with the given content. Missing folders are made too.'},
    'edit_file': {'title': 'Edit a file', 'props': {'path': PATH, 'old_text': {'type': 'string', 'description': 'Exact text that occurs once in the file'}, 'new_text': S},
                  'need': ['path', 'old_text', 'new_text'], 'about': 'Replace one exact piece of text in a text file. Read the file first.'},
    'create_folder': {'title': 'Create a folder', 'props': {'path': PATH}, 'need': ['path'], 'about': 'Create a folder.'},
    'move_item': {'title': 'Move or rename', 'props': {'path': PATH, 'new_path': {'type': 'string', 'description': 'Full new path, with the name'}}, 'need': ['path', 'new_path'],
                  'about': 'Move or rename a file or folder.'},
    'delete_item': {'title': 'Delete', 'props': {'path': PATH}, 'need': ['path'], 'about': 'Move a file or folder to the Recycle Bin.'},
}


def about():
    """What the main brain must know about this PC."""
    deny = settings()['deny']
    return ('\nWith the file tools you can use every folder on every drive of this PC (%s), like File Explorer. You are not limited to any folder. '
            'If an earlier reply in this chat says that you cannot open some folder, that is out of date: use the tool. Never say that a file or folder is '
            'out of reach unless a tool result in this turn says so.'
            '\nHome is %s, Documents is %s, Desktop is %s, Downloads is %s.' % (', '.join(drives()), HOME, *USUAL)
            + ('\nThe user closed these folders to you: ' + ', '.join(deny) if deny else ''))


class Plan:
    """One checked action. `run` does it and returns the text for the model."""
    def __init__(self, name, path, run, to='', change=False, preview='', kind='text', note=''):
        self.id, self.name, self.title, self.path, self.to = uuid.uuid4().hex[:12], name, TOOLS[name]['title'], path, to
        self.run, self.change, self.preview, self.kind, self.note, self.undo, self.images = run, change, preview, kind, note, None, []
        self.seen = stamp(path), stamp(to) if to else None

    def go(self):
        if self.change and (stamp(self.path), stamp(self.to) if self.to else None) != self.seen:
            raise Refused('This changed on disk in the meantime, so nothing was done. Look at it again.')
        for p in filter(None, (self.path, self.to)):
            if resolve(p) != p: raise Refused('This path now leads somewhere else, so nothing was done.')
        return self.run(self)


def why_ask(plan):
    """The reason why the user must agree first, or '' if the action may simply run."""
    if settings()['mode'] != 'auto': return 'Manual mode asks before every file action.'
    for p in filter(None, (plan.path, plan.to)) if plan.change else ():
        plain = within(p, HERE) and (plan.name == 'create_folder' or (os.path.splitext(p)[1].lower() in PLAIN and not os.path.isdir(p)
                                                                      and os.path.basename(p).lower() != 'index.html'))
        own = any(within(p, x) for x in (APP, RUNTIME, DATA, BACKUPS)) and not plain
        if own or any(part.lower() in RUNS_CODE for part in p.split('\\')): return 'This can change how a program works, so it always needs your OK.'
    return ''


def must_exist(path, folder=False):
    if not os.path.lexists(path): raise Refused('This does not exist: ' + path)
    if folder and not os.path.isdir(path): raise Refused('This is a file, not a folder: ' + path)


def must_be_free_to_change(path):
    """Whole main folders cannot be moved or deleted, only what is in them. A closed folder protects the folders around it too."""
    if len(path) <= 3 or any(within(x, path) for x in VITAL): raise Refused('Windows or this app needs this folder itself, so it is not moved or deleted. What is in it can be.')
    if any(within(d, path) for d in settings()['deny']): raise Refused('This holds a folder that the user put on the deny list.')


def writable(path, text):
    if os.path.splitext(path)[1].lower() in NOT_TEXT: raise Refused('Only text files can be written, not %s files.' % os.path.splitext(path)[1])
    if len(text) > WRITE_CHARS: raise Refused('This text is too long for one file.')
    if HIDDEN in text: raise Refused('The text contains a hidden key. Writing it would destroy the real one.')


def diff(old, new):
    lines = list(difflib.unified_diff(old.splitlines(), new.splitlines(), 'before', 'after', lineterm='', n=2))[2:]
    return cut('\n'.join(lines) or '(only spaces or line endings change)', PREVIEW_CHARS)


def plan(name, a, known):
    """Checks one call and prepares it. `known`: files this job has read or written, so it does not edit blindly."""
    try: return PLANS[name](a, known)
    except OSError as e:
        log.warning('%s could not be prepared: %r', name, e)
        raise Refused('Windows does not allow this: %s.' % (e.strerror or 'unknown reason')) from e


def plan_list(a, known):
    path, only = resolve(a['path']), a.get('filter', '').strip().lstrip('*').lower()
    must_exist(path, folder=True)

    def run(_):
        deny, rows = settings()['deny'], []
        with os.scandir(path) as it:
            for e in it:
                if only not in e.name.lower() or any(within(e.path, d) for d in deny): continue
                try: st, folder = e.stat(follow_symlinks=False), e.is_dir()
                except OSError: continue  # it was removed a moment ago
                rows.append((folder, e.name, st.st_size, st.st_mtime))
        rows.sort(key=(lambda r: -r[3]) if a.get('newest_first') else (lambda r: (not r[0], r[1].lower())))
        out = ['%s  (%s%s)' % (n + '\\' if folder else n, '' if folder else size_text(size) + ', ', time.strftime('%Y-%m-%d %H:%M', time.localtime(at)))
               for folder, n, size, at in rows[:LIST_ITEMS]]
        if len(rows) > LIST_ITEMS: out.append('[... %d more. Use filter or newest_first to see the ones you need.]' % (len(rows) - LIST_ITEMS))
        return '\n'.join(out) or ('Nothing here has this in its name.' if only else 'This folder is empty.')
    return Plan('list_folder', path, run, note=', '.join(filter(None, ['newest first' if a.get('newest_first') else '', 'only ' + only if only else ''])))


def plan_read(a, known):
    path = resolve(a['path'])
    must_exist(path)
    if os.path.isdir(path): raise Refused('This is a folder. Use list_folder.')
    if secret(path): raise Refused('This file seems to hold passwords or keys, so its text is not sent to a model. It can be listed, moved and deleted.')
    start = max(1, a.get('start_line') or 1)

    def run(p):
        data = load(path)
        try: got = attach.read(os.path.basename(path), data, READ_MAX) if data else {'kind': '', 'text': '', 'images': [], 'note': ''}
        except attach.Unreadable as e: raise Refused(str(e)) from e
        if got['kind'] == 'text': got = {**got, 'text': attach.decode(data)[0].replace('\r\n', '\n'), 'note': ''}
        lines = redact(got['text']).split('\n')
        text = '\n'.join(lines[start - 1:])
        if len(text) > RESULT_CHARS:
            shown = text[:RESULT_CHARS].count('\n')
            text = text[:RESULT_CHARS] + '\n[... cut here. The file has %d lines. Go on with start_line %d.]' % (len(lines), start + max(shown, 1))
        known.add(path)
        p.note, p.images = got['note'], got['images'] if start == 1 else []
        if p.images: text += '\n[%d pictures from this file are shown after the tool results.]' % len(p.images)
        return (got['note'] + '\n' if got['note'] else '') + (text.strip('\n') or 'This file is empty.')
    return Plan('read_file', path, run, note=size_text(os.path.getsize(path)))


def plan_search(a, known):
    folder, want = resolve(a['folder']), a['text'].strip().lower()
    must_exist(folder, folder=True)
    if not want: raise Refused('Say what to look for.')

    def run(_):
        hits, end = [], time.monotonic() + SEARCH_SECS
        for f in walk(folder, end):
            if len(hits) >= HITS or time.monotonic() > end: break
            named, line = want in os.path.basename(f).lower(), ''
            try: st = os.stat(f)
            except OSError: continue  # removed a moment ago, or closed to this account
            if st.st_size < 1024 * 1024 and not secret(f) and not st.st_file_attributes & CLOUD_ONLY and os.path.splitext(f)[1].lower() not in NOT_TEXT:
                try:
                    text = redact(attach.decode(load(f))[0])
                    line = next(('line %d: %s' % (i, l.strip()[:200]) for i, l in enumerate(text.splitlines(), 1) if want in l.lower()), '')
                except (attach.Unreadable, OSError): pass  # not text, or in use: only its name counts
            if named or line: hits.append('%s  (%s)' % (f, time.strftime('%Y-%m-%d', time.localtime(st.st_mtime))) + ('\n    ' + line if line else ''))
        late = time.monotonic() > end
        return ('\n'.join(hits) or 'Nothing found.') + ('\n[Stopped early: there is more to search. Use a smaller folder.]' if late or len(hits) >= HITS else '')
    return Plan('search_files', folder, run, note='Looks for: ' + a['text'].strip()[:200])


def plan_create(a, known):
    path, text = resolve(a['path']), a['content']
    writable(path, text)
    old, enc = None, 'utf-8'
    if os.path.isdir(path): raise Refused('A folder with this name exists.')
    if os.path.lexists(path):
        if a.get('overwrite') is not True: raise Refused('This file exists. Use edit_file, or overwrite: true to replace all of it.')
        if path not in known: raise Refused('Read this file first, then you can replace it.')
        try: old, enc = attach.decode(load(path))
        except attach.Unreadable as e: raise Refused('This is not a text file, so it is not replaced.') from e
    parent = os.path.dirname(path)
    if os.path.lexists(parent) and not os.path.isdir(parent): raise Refused('The folder of this path is a file.')

    def run(p):
        saved = backup(path) if old is not None else ''
        os.makedirs(parent, exist_ok=True)
        data = text.encode('utf-8' if enc == 'cp1252' else enc)
        if old is None:
            with open(path, 'xb') as f: f.write(data)
        else: write(path, data)
        known.add(path)
        p.undo = {'kind': 'backup', 'backup': saved, 'hash': digest(path)} if saved else {'kind': 'new', 'hash': digest(path)}
        return 'Replaced the file.' if saved else 'Created the file (%s).' % size_text(len(data))
    if old is None: return Plan('create_file', path, run, change=True, preview=cut(text, PREVIEW_CHARS), note='New file, %s' % size_text(len(text.encode('utf-8', 'replace'))))
    small = len(old) + len(text) < 200_000
    return Plan('create_file', path, run, change=True, kind='diff' if small else 'text', preview=diff(old, text) if small else cut(text, PREVIEW_CHARS), note='Replaces the whole file. A backup is kept.')


def plan_edit(a, known):
    path, find, put = resolve(a['path']), a['old_text'], a['new_text']
    must_exist(path)
    if os.path.isdir(path): raise Refused('This is a folder.')
    if path not in known: raise Refused('Read this file first, then edit it.')
    writable(path, put)
    if HIDDEN in find: raise Refused('The text contains a hidden key, so it cannot be matched.')
    if not find: raise Refused('old_text is empty.')
    data = load(path)
    try: text, enc = attach.decode(data)
    except attach.Unreadable as e: raise Refused('Only text files can be edited.') from e
    if '\r\n' in text: find, put = (re.sub(r'\r?\n', '\r\n', t) for t in (find, put))
    n = text.count(find)
    if n != 1: raise Refused('old_text was not found. Read the file again and copy it exactly.' if not n else 'old_text occurs %d times. Take more text around it.' % n)
    if find == put: raise Refused('old_text and new_text are the same.')
    at = text.index(find)
    try: new = (text[:at] + put + text[at + len(find):]).encode(enc)
    except UnicodeEncodeError as e: raise Refused('This file cannot hold some of the new characters.') from e
    top, end = max(0, text.rfind('\n', 0, max(0, at - 200)) + 1), at + len(find)  # the diff only needs the surroundings
    stop = text.find('\n', end + 200)
    stop = len(text) if stop < 0 else stop

    def run(p):
        if load(path) != data: raise Refused('This file changed in the meantime, so nothing was done. Read it again.')
        saved = backup(path)
        write(path, new)
        p.undo = {'kind': 'backup', 'backup': saved, 'hash': digest(path)}
        return 'Edited the file.'
    return Plan('edit_file', path, run, change=True, kind='diff', preview=diff(text[top:stop], text[top:at] + put + text[end:stop]),
                note='From line %d. A backup is kept.' % (text.count('\n', 0, at) + 1))


def plan_folder(a, known):
    path = resolve(a['path'])
    if os.path.lexists(path): raise Refused('This already exists.')

    def run(_):
        os.makedirs(path)
        return 'Created the folder.'
    return Plan('create_folder', path, run, change=True)


def plan_move(a, known):
    path, to = resolve(a['path']), resolve(a['new_path'])
    must_exist(path)
    must_be_free_to_change(path)
    if secret(path) and not secret(to): raise Refused('This holds passwords or keys, so its new name must still show that.')
    same = os.path.normcase(path) == os.path.normcase(to)
    if path == to and os.path.basename(a['new_path'].strip().rstrip('\\/')) in ('', os.path.basename(path)): raise Refused('The old and the new path are the same.')
    if same: to = os.path.join(os.path.dirname(path), os.path.basename(a['new_path'].strip().rstrip('\\/')))  # only upper and lower case change
    elif os.path.lexists(to): raise Refused('Something with this name is already there: ' + to)
    if not same and within(to, path): raise Refused('A folder cannot be moved into itself.')
    if path[:2].lower() != to[:2].lower() and measure(path)[3]: raise Refused('Part of this is stored only online in OneDrive.')

    def run(p):
        os.makedirs(os.path.dirname(to), exist_ok=True)
        shutil.move(path, to)
        if path in known: known.add(to)
        p.undo = {'kind': 'move', 'from': to, 'to': path}
        return 'Moved to ' + to
    made = Plan('move_item', path, run, to='' if same else to, change=True, note='New name: ' + os.path.basename(to) if same else '')
    return made


def plan_delete(a, known):
    path = resolve(a['path'])
    must_exist(path)
    must_be_free_to_change(path)
    files, folders, size, _ = measure(path)
    note = 'Goes to the Recycle Bin: %s' % (size_text(size) if not os.path.isdir(path) else '%d files in %d folders, %s' % (files, folders + 1, size_text(size)))

    def run(p):
        p.undo = recycle(path)
        return 'Moved to the Recycle Bin.'
    return Plan('delete_item', path, run, change=True, note=note)


PLANS = {'list_folder': plan_list, 'read_file': plan_read, 'search_files': plan_search, 'create_file': plan_create, 'edit_file': plan_edit,
         'create_folder': plan_folder, 'move_item': plan_move, 'delete_item': plan_delete}


# ---------- activity log and undo ----------
def entries():
    v = store('get', 'filelog')
    return v if isinstance(v, list) else []


def shown(e):
    return {**{k: e.get(k, '') for k in ('id', 't', 'action', 'path', 'to', 'result', 'state')}, 'undo': bool(e.get('undo')) and e['state'] == 'done'}


def note_down(entry, **more):
    """Adds or updates a log entry and returns it as the page shows it."""
    with LOCK:
        entry.update(more)
        rows = [e for e in entries() if e['id'] != entry['id']]
        store('set', 'filelog', (rows + [entry])[-LOG_ITEMS:])
    return shown(entry)


def record(action, path, to='', result='', state='started'):
    return {'id': uuid.uuid4().hex[:12], 't': int(time.time()), 'action': action, 'path': path, 'to': to, 'result': result, 'state': state, 'undo': None}


def perform(p):
    """Runs a planned action. It is in the log before it starts, so that no change goes unrecorded. Returns (text, log entry, worked)."""
    entry = record(p.title, p.path, p.to, 'Started')
    with LOCK:
        note_down(entry)
        try: text, state = p.go(), 'done'
        except Refused as e: text, state = str(e), 'failed'
        except OSError as e:
            log.warning('%s failed: %r', p.name, e)
            text, state = 'Windows does not allow this: %s.' % (e.strerror or 'unknown reason'), 'failed'
        result = text if p.change or state == 'failed' else 'Done'
        return text, note_down(entry, result=result[:300], state=state, undo=p.undo if state == 'done' else None), state == 'done'


def undo(entry_id):
    """Takes one logged change back. The user asks for this with a click, so there is no further question."""
    with LOCK:
        e = next((x for x in entries() if x['id'] == entry_id), None)
        if not e or not e.get('undo') or e['state'] != 'done': raise ValueError('This cannot be undone.')
        u, path = e['undo'], e['path']
        try:
            if u['kind'] in ('backup', 'new'):
                if not os.path.isfile(path): raise ValueError('The file is no longer there.')
                if digest(path) != u['hash']: raise ValueError('The file was changed again after this, so undo would lose that change.'
                                                               + (' The older version is saved at ' + u['backup'] if u['kind'] == 'backup' else ''))
                if u['kind'] == 'new': recycle(path)
                else:
                    if not os.path.isfile(u['backup']): raise ValueError('The backup is gone.')
                    backup(path)
                    with open(u['backup'], 'rb') as f: write(path, f.read())
            elif u['kind'] == 'bin':
                if not os.path.lexists(u['data']): raise ValueError('It is no longer in the Recycle Bin.')
                if os.path.lexists(u['to']): raise ValueError('Something with this name is there again.')
                os.makedirs(os.path.dirname(u['to']), exist_ok=True)
                os.rename(u['data'], u['to'])
                try: os.remove(u['index'])  # the bin's own label for an item that has left it
                except OSError as err: log.warning('bin label left behind: %s', err)
            else:
                if not os.path.lexists(u['from']): raise ValueError('The item is no longer there.')
                if os.path.lexists(u['to']) and os.path.normcase(u['from']) != os.path.normcase(u['to']): raise ValueError('Something with the old name is there again.')
                os.makedirs(os.path.dirname(u['to']), exist_ok=True)
                shutil.move(u['from'], u['to'])
        except Refused as err: raise ValueError(str(err)) from err
        except OSError as err:
            log.warning('undo failed: %r', err)
            raise ValueError('Windows does not allow this: %s.' % (err.strerror or 'unknown reason')) from err
        note_down(e, state='undone', undo=None)
        note_down(record('Undo: ' + e['action'], path, e['to'], 'Taken back', 'done'))
    return [shown(x) for x in entries()]
