"""The real screen, mouse and keyboard, in one place. The tests put a stand-in here."""
import logging, os, subprocess, threading, time

import attach
from . import capture, glow, inputs, takeover, uia, win
from .policy import BLOCKED_APPS

log = logging.getLogger('room')
user32 = win.user32
SHORT = 30  # characters that are typed key by key; longer texts are pasted


class Screen:
    front, windows, locked = staticmethod(win.foreground), staticmethod(win.windows), staticmethod(win.barrier)
    grab, desktop, monitors, glow = staticmethod(capture.grab), staticmethod(capture.desktop), staticmethod(capture.monitors), glow.GLOW
    focused, same, point = staticmethod(uia.focused), staticmethod(uia.same), staticmethod(uia.point)
    invoke = set_text = staticmethod(lambda *a: False)  # no shortcuts past the mouse and keyboard: the user sees each action, and programs react as usual
    move, click, scroll, key, hold, held, cursor = (staticmethod(f) for f in (inputs.glide, inputs.click, inputs.scroll, inputs.key, inputs.hold, inputs.held, inputs.cursor))
    names = None  # what the Start menu can open: {name: id}

    def __init__(self):
        self.hands = takeover.Watcher()
        threading.Thread(target=self.warm, daemon=True).start()

    def warm(self):
        """The list of the Start menu takes a second or two, so it is read before it is needed."""
        try: self.apps()
        except (OSError, subprocess.TimeoutExpired) as e: log.info('Start menu not read yet: %r', e)

    def drag(self, path):
        inputs.glide(*path[0])
        inputs.drag(path)

    def type_text(self, text, stopped=None, by_key=False):
        """Short texts go key by key, longer ones through the clipboard, which is faster and does not garble them. Line breaks at the end are the Enter key."""
        body = text.replace('\r\n', '\n').rstrip('\n')
        if by_key or '\t' in body or len(body) <= SHORT and '\n' not in body: return inputs.press_text(text)
        before = uia.content()
        if not inputs.paste(body, (lambda: uia.content() != before) if before is not None else None):
            log.info('pasting did not work here, so the text is typed')
            inputs.press_text(body)
        if text.endswith('\n'): inputs.press_text('\n' * (len(text.replace('\r\n', '\n')) - len(body)))

    def refresh(self, w): return win.window(w.hwnd)
    def snapshot(self, w): return uia.snapshot([w.hwnd] + [p.hwnd for p in win.popups(w)])
    at = staticmethod(win.at)

    def activate(self, w):
        """Brings a window to the front on the real screen. True only when Windows says it is there."""
        if w.small:
            user32.ShowWindow(w.hwnd, 9)
            time.sleep(.15)
        if win.is_front(w.hwnd): return True
        inputs.nudge()
        if win.bring_front(w.hwnd): return True
        for how in (6, 9):  # Windows refused: minimising and opening it again forces it
            user32.ShowWindow(w.hwnd, how)
            time.sleep(.15)
        return win.bring_front(w.hwnd)

    def apps(self):
        if self.names is None:
            got = attach.powershell("[Console]::OutputEncoding = [Text.Encoding]::UTF8; Get-StartApps | ForEach-Object { $_.Name + \"`t\" + $_.AppID }", {}, 20)
            self.names = dict(line.split('\t', 1) for line in got.stdout.decode('utf8', 'replace').splitlines() if '\t' in line)
        return self.names

    def open_app(self, name):
        """Starts something from the Start menu, by its name there. No paths, no commands, no arguments."""
        want = ' '.join(name.lower().split())
        try: names = self.apps()
        except (OSError, subprocess.TimeoutExpired) as e:
            log.warning('Start menu not read: %r', e)
            return 'Not opened: the Start menu could not be read.'
        fits = [n for n in names if n.lower() == want] or [n for n in names if want in n.lower()]
        if len(fits) != 1: return 'Not opened: %s' % ('the Start menu has more than one: ' + ', '.join(fits[:8]) if fits else 'the Start menu has no app called "%s".' % name[:60])
        if BLOCKED_APPS.search(fits[0]) or BLOCKED_APPS.search(names[fits[0]]): return 'Not opened: this program is always off limits.'
        subprocess.Popen(['explorer.exe', 'shell:AppsFolder\\' + names[fits[0]]])
        return 'Opened "%s".' % fits[0]

    def open_url(self, url):
        """In the user's own browser. policy.address has checked it."""
        inputs.nudge()  # so that the browser may come to the front
        try: os.startfile(url)
        except OSError as e:
            log.warning('address not opened: %r', e)
            return 'Not opened: Windows has no browser for it.'
        return 'Opened %s.' % url[:200]
