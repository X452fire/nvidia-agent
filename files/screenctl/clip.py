"""The clipboard, for typing longer texts by pasting them. What the user had copied is saved first and put back afterwards.

The text is marked so that Windows keeps it out of the clipboard history (Win+V) and does not send it to other devices.
"""
import ctypes, time
from ctypes import wintypes as W

user32, kernel32 = ctypes.WinDLL('user32', use_last_error=True), ctypes.WinDLL('kernel32', use_last_error=True)
P = ctypes.c_void_p
for f, args, back in (('OpenClipboard', [W.HWND], W.BOOL), ('EnumClipboardFormats', [W.UINT], W.UINT), ('GetClipboardData', [W.UINT], P), ('SetClipboardData', [W.UINT, P], P),
                      ('RegisterClipboardFormatW', [W.LPCWSTR], W.UINT), ('GetClipboardSequenceNumber', [], W.DWORD)):
    getattr(user32, f).argtypes, getattr(user32, f).restype = args, back
for f, args, back in (('GlobalAlloc', [W.UINT, ctypes.c_size_t], P), ('GlobalLock', [P], P), ('GlobalUnlock', [P], W.BOOL), ('GlobalSize', [P], ctypes.c_size_t), ('GlobalFree', [P], P)):
    getattr(kernel32, f).argtypes, getattr(kernel32, f).restype = args, back
HANDLES = {2, 3, 9, 14, 0x80, 0x82, 0x83, 0x8E}  # pictures as handles, not as memory. Windows makes them again from the memory kind
MOST = 64 * 1024 * 1024
PRIVATE = ('ExcludeClipboardContentFromMonitorProcessing', 'CanIncludeInClipboardHistory', 'CanUploadToCloud')


def _open():
    for _ in range(20):  # another program may hold it for a moment
        if user32.OpenClipboard(None): return True
        time.sleep(.02)
    return False


def _put(kind, data):
    h = kernel32.GlobalAlloc(2, max(1, len(data)))
    if not h: return False
    p = kernel32.GlobalLock(h)
    if p:
        ctypes.memmove(p, data, len(data))
        kernel32.GlobalUnlock(h)
        if user32.SetClipboardData(kind, h): return True
    kernel32.GlobalFree(h)
    return False


def save():
    """Everything on it, as [(kind, bytes)]. None when it cannot be kept, and then it must not be touched."""
    if not _open(): return None
    out, total, kind = [], 0, 0
    try:
        while True:
            kind = user32.EnumClipboardFormats(kind)
            if not kind: return out
            if kind in HANDLES: continue
            h = user32.GetClipboardData(kind)
            n = kernel32.GlobalSize(h) if h else 0
            p = kernel32.GlobalLock(h) if n else None
            if not p: continue
            try:
                total += n
                if total > MOST: return None
                out.append((kind, ctypes.string_at(p, n)))
            finally: kernel32.GlobalUnlock(h)
    finally: user32.CloseClipboard()


def put(text):
    """Puts a text on it. Returns a number for restore(), or None when that did not work."""
    if not _open(): return None
    try:
        user32.EmptyClipboard()
        ok = _put(13, (text.replace('\r\n', '\n').replace('\n', '\r\n') + '\0').encode('utf-16-le'))
        for name in PRIVATE: _put(user32.RegisterClipboardFormatW(name), bytes(4))
    finally: user32.CloseClipboard()
    return user32.GetClipboardSequenceNumber() if ok else None


def restore(saved, ours):
    """Puts back what was there, unless something new was copied in the meantime."""
    if saved is None or user32.GetClipboardSequenceNumber() != ours or not _open(): return False
    try:
        user32.EmptyClipboard()
        return all([_put(kind, data) for kind, data in saved])
    finally: user32.CloseClipboard()
