"""Turns a file into text and pictures that a model can use. Nothing here talks to the network.

Needs pypdf, openpyxl and Pillow (requirements.txt). Scanned PDF pages are drawn by Windows' built-in PDF engine.
"""
import base64, io, logging, os, re, subprocess, tempfile, threading, time, zipfile
from xml.etree import ElementTree

log = logging.getLogger('room')

MAX_FILE = 20 * 1024 * 1024      # one file
TEXT_LIMIT = 100_000             # characters taken from one file
MAX_PAGES, MAX_SCANNED = 300, 6  # PDF pages read as text / drawn as pictures
SIDE, THUMB, MAX_PIXELS = 1536, 160, 60_000_000
IMAGES = {'.png', '.jpg', '.jpeg', '.webp', '.gif'}
OLD = {'.doc': '.docx', '.xls': '.xlsx'}
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


class Unreadable(ValueError):
    """The file cannot be used. The message is meant for the user."""


def powershell(script, env, timeout):
    exe = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
    return subprocess.run([exe, '-NoProfile', '-NonInteractive', '-STA', '-Command', script], env={**os.environ, **env}, timeout=timeout,
                          capture_output=True, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)


# ---------- text ----------
def decode(data):
    """Text of a file as (text, encoding), or Unreadable if it is not text."""
    for bom, enc in ((b'\xef\xbb\xbf', 'utf-8-sig'), (b'\xff\xfe', 'utf-16'), (b'\xfe\xff', 'utf-16')):
        if data.startswith(bom):
            try: return data.decode(enc), enc
            except UnicodeDecodeError: break
    if b'\0' in data or sum(data[:8000].count(bytes([c])) for c in (1, 2, 3, 4, 5, 6, 14, 15, 16)) > 2:
        raise Unreadable('This type of file is not supported.')
    for enc in ('utf-8', 'cp1252'):
        try: return data.decode(enc), enc
        except UnicodeDecodeError: pass
    raise Unreadable('This type of file is not supported.')


def shorten(text):
    """(text, note). Long text keeps its start and its end."""
    if len(text) <= TEXT_LIMIT: return text, ''
    head = int(TEXT_LIMIT * 0.8)
    cut = len(text) - TEXT_LIMIT
    return '%s\n[... %d characters left out ...]\n%s' % (text[:head], cut, text[head - TEXT_LIMIT:]), 'Long file: only part of it is used.'


# ---------- pictures ----------
def open_image(data):
    from PIL import Image, ImageOps
    try:
        im = Image.open(io.BytesIO(data), formats=('PNG', 'JPEG', 'WEBP', 'GIF'))
        if im.size[0] * im.size[1] > MAX_PIXELS: raise Unreadable('This image has too many pixels.')
        im = ImageOps.exif_transpose(im)  # for an animation this is the first frame
        if im.mode != 'RGB':
            im = im.convert('RGBA')
            im = Image.alpha_composite(Image.new('RGBA', im.size, 'white'), im).convert('RGB')
        return im
    except Unreadable: raise
    except Exception as e:  # PIL raises many kinds of errors on damaged files
        log.warning('image could not be read: %r', e)
        raise Unreadable('This image is damaged or not a PNG, JPG, WEBP or GIF.') from e


def as_url(im, side, quality):
    im = im.copy()
    im.thumbnail((side, side))
    out = io.BytesIO()
    im.save(out, 'JPEG', quality=quality)
    return 'data:image/jpeg;base64,' + base64.b64encode(out.getvalue()).decode()


# ---------- PDF ----------
DRAW_PAGES = r'''
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType = WindowsRuntime]
$tasks = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 }
$ofResult = $tasks | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
$ofAction = $tasks | Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' } | Select-Object -First 1
function Wait-Result($op, $type) { $t = $ofResult.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(); $t.Result }
$file = Wait-Result ([Windows.Storage.StorageFile]::GetFileFromPathAsync($env:ROOM_PDF)) ([Windows.Storage.StorageFile])
$pdf = Wait-Result ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($file)) ([Windows.Data.Pdf.PdfDocument])
foreach ($n in $env:ROOM_PAGES.Split(',')) {
  $page = $pdf.GetPage([uint32]$n)
  $opt = New-Object Windows.Data.Pdf.PdfPageRenderOptions
  $scale = [int]$env:ROOM_SIDE / [Math]::Max($page.Size.Width, $page.Size.Height)
  $opt.DestinationWidth = [uint32][Math]::Max(1, $page.Size.Width * $scale)
  $opt.DestinationHeight = [uint32][Math]::Max(1, $page.Size.Height * $scale)
  $out = [System.IO.File]::Open("$env:ROOM_PDF.$n.png", 'Create', 'ReadWrite')
  $stream = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($out)
  $ofAction.Invoke($null, @($page.RenderToStreamAsync($stream, $opt))).Wait()
  $stream.Dispose(); $out.Dispose(); $page.Dispose()
}
'''


def draw_pages(data, numbers):
    """Pictures of the given PDF pages (counted from 0). Empty pages are left out."""
    with tempfile.TemporaryDirectory(prefix='room-pdf-') as tmp:
        path = os.path.join(os.path.realpath(tmp), 'file.pdf')
        with open(path, 'wb') as f: f.write(data)
        try:
            p = powershell(DRAW_PAGES, {'ROOM_PDF': path, 'ROOM_PAGES': ','.join(map(str, numbers)), 'ROOM_SIDE': str(SIDE)}, 60)
        except (OSError, subprocess.TimeoutExpired) as e:
            log.warning('PDF pages could not be drawn: %r', e)
            raise Unreadable('This PDF is scanned, and its pages could not be turned into pictures.') from e
        out = []
        for n in numbers:
            try:
                with open('%s.%d.png' % (path, n), 'rb') as f: im = open_image(f.read())
            except (OSError, Unreadable): continue  # the exit code below says that something went wrong
            if any(hi - lo > 3 for lo, hi in im.getextrema()): out.append((n, im))  # Windows may draw an empty page in two almost equal shades
        if p.returncode:
            log.warning('PDF pages could not be drawn: %s', p.stderr.decode('utf8', 'replace')[:1500])
            if not out: raise Unreadable('This PDF is scanned, and its pages could not be turned into pictures.')
        return out


def read_pdf(data):
    try:
        from pypdf import PdfReader
    except ImportError as e:
        raise Unreadable('PDFs cannot be read (pypdf is missing: pip install -r requirements.txt).') from e
    done = 0
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(''): raise Unreadable('This PDF is protected with a password.')
        total = len(reader.pages)
        texts, bare, size, started = [], [], 0, time.monotonic()
        for i in range(min(total, MAX_PAGES)):
            try: t = (reader.pages[i].extract_text() or '').strip()
            except Exception as e:  # one broken page should not lose the others
                log.warning('PDF page %d: %r', i + 1, e)
                t = ''
            if len(t) < 20: bare.append(i)
            if t: texts.append('[Page %d]\n%s' % (i + 1, t))
            size, done = size + len(t), i + 1
            if size > TEXT_LIMIT or time.monotonic() - started > 40: break
    except Unreadable: raise
    except Exception as e:
        log.warning('PDF could not be read: %r', e)
        locked = 'cryptography' in str(e) or 'ecrypt' in str(e)
        raise Unreadable('This PDF is protected and cannot be opened.' if locked else 'This PDF is damaged and cannot be read.') from e
    notes, images = [], []
    if done < total: notes.append('Only the first %d of %d pages are used.' % (done, total))
    if bare:
        try: images = draw_pages(data, bare[:MAX_SCANNED])
        except Unreadable:
            if not texts: raise
            notes.append('Pages without text could not be shown: %d.' % len(bare))
        if images: notes.append('Scanned pages read as pictures: %d.' % len(images))
        if len(bare) > MAX_SCANNED: notes.append('More pages without text, left out: %d.' % (len(bare) - MAX_SCANNED))
    if not texts and not images: raise Unreadable('This PDF is empty.')
    text, cut = shorten('\n\n'.join(texts))
    return {'kind': 'pdf', 'text': text, 'images': [('page %d' % (n + 1), as_url(im, SIDE, 85)) for n, im in images],
            'thumb': as_url(images[0][1], THUMB, 70) if images else '', 'note': ' '.join(filter(None, notes + [cut]))}


# ---------- Word and Excel ----------
def check_zip(data):
    """Refuses files that unpack to something huge."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > 200 * 1024 * 1024: raise Unreadable('This file is too big once it is unpacked.')
    except zipfile.BadZipFile as e: raise Unreadable('This file is damaged or protected with a password.') from e


W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'

def read_docx(data):
    check_zip(data)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z: body = ElementTree.fromstring(z.read('word/document.xml')).find(W + 'body')
    except (KeyError, ElementTree.ParseError, zipfile.BadZipFile) as e: raise Unreadable('This Word file is damaged.') from e

    def line(p):
        return ''.join(n.text or '' if n.tag == W + 't' else '\t' if n.tag == W + 'tab' else '\n' if n.tag in (W + 'br', W + 'cr') else ''
                       for n in p.iter())
    out = []
    for block in body if body is not None else []:
        if block.tag == W + 'tbl':
            out += [' | '.join(' '.join(line(p) for p in c.iter(W + 'p')) for c in row.iter(W + 'tc')) for row in block.iter(W + 'tr')]
        else: out += [line(p) for p in ([block] if block.tag == W + 'p' else block.iter(W + 'p'))]
    return '\n'.join(out)


def read_xlsx(data):
    check_zip(data)
    try:
        from openpyxl import load_workbook
    except ImportError as e:
        raise Unreadable('Excel files cannot be read (openpyxl is missing: pip install -r requirements.txt).') from e
    out, size = [], 0
    try:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        for sheet in book.worksheets:
            out.append('[Sheet: %s]' % sheet.title)
            for row in sheet.iter_rows(values_only=True):
                cells = ['' if v is None else str(v) for v in row]
                while cells and not cells[-1]: cells.pop()
                if not cells: continue
                out.append(' | '.join(cells))
                size += len(out[-1])
                if size > TEXT_LIMIT * 2: return '\n'.join(out)  # shorten() cuts it and says so
    except Exception as e:  # openpyxl raises many kinds of errors on damaged files
        log.warning('Excel file could not be read: %r', e)
        raise Unreadable('This Excel file is damaged or protected.') from e
    return '\n'.join(out)


# ---------- one door for all of them ----------
HEAVY = threading.Semaphore(2)  # big files are read two at a time

def read(name, data, limit=MAX_FILE):
    """{'kind', 'text', 'images': [(label, data URL)], 'thumb', 'note'} for a file, or Unreadable with a clear reason."""
    ext = os.path.splitext(name)[1].lower()
    if not data: raise Unreadable('This file is empty.')
    if len(data) > limit: raise Unreadable('This file is too big. The limit is %d MB.' % (limit // 1024 // 1024))
    if ext in OLD: raise Unreadable('Old Office files are not supported. Save it as %s first.' % OLD[ext])
    with HEAVY:
        if ext in IMAGES:
            im = open_image(data)
            return {'kind': 'image', 'text': '', 'images': [('image', as_url(im, SIDE, 88))], 'thumb': as_url(im, THUMB, 70), 'note': ''}
        if ext == '.pdf' or data.startswith(b'%PDF-'): return read_pdf(data)
        kind = 'word' if ext == '.docx' else 'excel' if ext in ('.xlsx', '.xlsm') else 'text'
        text = read_docx(data) if kind == 'word' else read_xlsx(data) if kind == 'excel' else decode(data)[0]
    if not text.strip(): raise Unreadable('There is no text in this file.')
    text, note = shorten(text)
    return {'kind': kind, 'text': text, 'images': [], 'thumb': '', 'note': note}


def clean_name(name):
    return re.sub(r'[\x00-\x1f<>:"/\\|?*]', '_', str(name)).strip()[:120] or 'file'
