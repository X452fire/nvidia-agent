"""Where the app keeps things on this PC, all under %LOCALAPPDATA%\\NvidiaAgent.

The NVIDIA key goes into Windows Credential Manager, never into a file. Everything else goes into settings.json.
The chat and the notes are in room.db in the same folder (data.py), and the copies made before a file is changed are in backups.
"""
import ctypes, json, logging, os, threading, time
from ctypes import wintypes

FOLDER = os.path.join(os.environ.get('LOCALAPPDATA') or os.path.expanduser('~'), 'NvidiaAgent')
SECRET = 'nvapi_key'          # the one entry that is kept by Windows
CREDENTIAL = 'NvidiaAgent/' + SECRET
NOT_FOUND = 1168
log = logging.getLogger('room')
_lock, _data = threading.RLock(), None


class StoreError(Exception): pass


# ---------- Windows Credential Manager ----------
class _Credential(ctypes.Structure):
    _fields_ = [('Flags', wintypes.DWORD), ('Type', wintypes.DWORD), ('TargetName', wintypes.LPWSTR), ('Comment', wintypes.LPWSTR),
                ('LastWritten', wintypes.FILETIME), ('CredentialBlobSize', wintypes.DWORD), ('CredentialBlob', ctypes.POINTER(ctypes.c_char)),
                ('Persist', wintypes.DWORD), ('AttributeCount', wintypes.DWORD), ('Attributes', ctypes.c_void_p),
                ('TargetAlias', wintypes.LPWSTR), ('UserName', wintypes.LPWSTR)]


_win = ctypes.WinDLL('advapi32', use_last_error=True)
_win.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(_Credential))]
_win.CredWriteW.argtypes = [ctypes.POINTER(_Credential), wintypes.DWORD]
_win.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
_win.CredFree.argtypes, _win.CredFree.restype = [ctypes.c_void_p], None
GENERIC, THIS_PC = 1, 2


def _failed(what):
    code = ctypes.get_last_error()
    if code == NOT_FOUND: return
    log.error('Credential Manager: %s failed with code %d', what, code)
    raise StoreError("Windows' password store (Credential Manager) did not answer. Try again.")


def _read_key():
    found = ctypes.POINTER(_Credential)()
    if not _win.CredReadW(CREDENTIAL, GENERIC, 0, ctypes.byref(found)): return _failed('reading')
    try: return ctypes.string_at(found.contents.CredentialBlob, found.contents.CredentialBlobSize).decode('utf-8')
    finally: _win.CredFree(found)


def _write_key(value):
    raw = value.encode('utf-8')
    c = _Credential(Type=GENERIC, TargetName=CREDENTIAL, CredentialBlobSize=len(raw), Persist=THIS_PC, UserName='NVIDIA',
                    CredentialBlob=ctypes.cast(ctypes.create_string_buffer(raw, len(raw)), ctypes.POINTER(ctypes.c_char)))
    if not _win.CredWriteW(ctypes.byref(c), 0): _failed('saving')


def _remove_key():
    if not _win.CredDeleteW(CREDENTIAL, GENERIC, 0): _failed('removing')


# ---------- settings.json ----------
def _load():
    global _data
    if _data is not None: return _data
    path = os.path.join(FOLDER, 'settings.json')
    try:
        with open(path, encoding='utf-8') as f: found = json.load(f)
        if not isinstance(found, dict): raise ValueError('not an object')
    except FileNotFoundError: found = {}
    except OSError as e:
        log.error('settings could not be read: %s', e)
        raise StoreError('The settings file could not be read. Try again.') from e
    except ValueError as e:  # damaged: set aside, never overwritten
        aside = '%s.damaged-%d' % (path, time.time())
        log.error('settings are damaged (%s); set aside as %s', e, aside)
        try: os.replace(path, aside)
        except OSError as e2: raise StoreError('The settings file is damaged and could not be set aside.') from e2
        found = {}
    _data = found
    return _data


def _save(new):
    """Written to a second file first, so that a crash never leaves half a file."""
    global _data
    path = os.path.join(FOLDER, 'settings.json')
    try:
        os.makedirs(FOLDER, exist_ok=True)
        with open(path + '.new', 'w', encoding='utf-8') as f: json.dump(new, f)
        os.replace(path + '.new', path)
    except OSError as e:
        log.error('settings could not be saved: %s', e)
        raise StoreError('The settings could not be saved. Is the disk full?') from e
    _data = new


def store(op, key, value=None):
    """get, set or remove one entry. Values are plain JSON; what comes back is a copy."""
    with _lock:
        if key == SECRET:
            if op == 'get': return _read_key()
            return _write_key(value) if op == 'set' else _remove_key()
        now = _load()
        if op == 'get': return json.loads(json.dumps(now.get(key)))
        if op == 'set': _save({**now, key: json.loads(json.dumps(value))})
        elif key in now: _save({k: v for k, v in now.items() if k != key})
