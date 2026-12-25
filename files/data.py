"""The app's own database: messages, topic threads, notes and branches. One file, one connection, one lock."""
import json, logging, os, sqlite3, threading, time
from contextlib import contextmanager

LOCK = threading.RLock()
log = logging.getLogger('room')
_con = None
SCHEMA = '''
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, thread INTEGER NOT NULL, role TEXT NOT NULL,
  text TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'done', extra TEXT NOT NULL DEFAULT '{}', imported INTEGER NOT NULL DEFAULT 0, emb BLOB, by TEXT);
CREATE INDEX IF NOT EXISTS by_thread ON messages(thread, id);
CREATE TABLE IF NOT EXISTS threads(id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '',
  created REAL NOT NULL, last_active REAL NOT NULL, summarised INTEGER NOT NULL DEFAULT 0, pending TEXT, archived INTEGER NOT NULL DEFAULT 0, prev INTEGER);
CREATE TABLE IF NOT EXISTS summaries(upto INTEGER PRIMARY KEY, text TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS notes(id TEXT PRIMARY KEY, text TEXT NOT NULL, source TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL, emb BLOB, by TEXT);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
'''


def open_db(path=':memory:'):
    """Open the database. A damaged file is set aside, never overwritten. Returns the new name of a file set aside, or ''."""
    global _con
    aside = ''
    with LOCK:
        if _con: _con.close()
        try: _con = _connect(path)
        except sqlite3.DatabaseError as e:
            if isinstance(e, sqlite3.OperationalError): raise  # locked, or no access: not damaged
            aside = '%s.damaged-%d' % (path, time.time())
            log.error('%s is damaged (%s); set aside as %s', path, e, aside)
            os.replace(path, aside)
            _con = _connect(path)
    return aside


def _connect(path):
    con = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10)
    try:
        con.row_factory = sqlite3.Row
        con.execute('PRAGMA secure_delete=ON')  # cleared chat does not stay readable in the file
        if con.execute('PRAGMA quick_check').fetchone()[0] != 'ok': raise sqlite3.DatabaseError('quick_check failed')
        con.executescript(SCHEMA)
    except BaseException:
        con.close()
        raise
    return con


@contextmanager
def write():
    """All changes inside happen together, or not at all."""
    with LOCK:
        if not _con: open_db()
        if _con.in_transaction:
            yield _con
            return
        _con.execute('BEGIN IMMEDIATE')
        try: yield _con
        except BaseException:
            _con.execute('ROLLBACK')
            raise
        _con.execute('COMMIT')


def rows(sql, *args):
    with LOCK:
        if not _con: open_db()
        return [dict(r) for r in _con.execute(sql, args)]


def one(sql, *args):
    return next(iter(rows(sql, *args)), None)


def get(key, default=None):
    r = one('SELECT value FROM meta WHERE key=?', key)
    return json.loads(r['value']) if r else default


def put(key, value):
    with write() as c: c.execute('INSERT OR REPLACE INTO meta VALUES(?,?)', (key, json.dumps(value)))
