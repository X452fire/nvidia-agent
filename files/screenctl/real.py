"""The real screen, mouse and keyboard, in one place. The tests put a stand-in here."""
import ctypes, logging, subprocess, time
from ctypes import wintypes as W

import attach
from . import capture, glow, inputs, uia, win
from .policy import BLOCKED_APPS

log = logging.getLogger('room')
user32 = win.user32
user32.WindowFromPoint.argtypes, user32.WindowFromPoint.restype = [W.POINT], W.HWND
user32.GetAncestor.argtypes, user32.GetAncestor.restype = [W.HWND, W.UINT], W.HWND


class Screen:
    front, windows, locked = staticmethod(win.foreground), staticmethod(win.windows), staticmethod(win.locked)
    grab, glow = staticmethod(capture.grab), glow.GLOW
    focused, same, invoke, set_text = staticmethod(uia.focused), staticmethod(uia.same), staticmethod(uia.invoke), staticmethod(uia.set_text)
    click, drag, scroll, type_text, key, cursor = (staticmethod(f) for f in (inputs.click, inputs.drag, inputs.scroll, inputs.type_text, inputs.key, inputs.cursor))
    names = None  # what the Start menu can open: {name: id}

    def refresh(self, w): return win.window(w.hwnd)
    def snapshot(self, w): return uia.snapshot([w.hwnd] + [p.hwnd for p in win.popups(w)])
    def at(self, x, y): return win.window(user32.GetAncestor(user32.WindowFromPoint(W.POINT(x, y)), 2))

    def activate(self, w):
        """Brings a window to the front. True when it is there."""
        if w.small: user32.ShowWindow(w.hwnd, 9)
        for attempt in range(3):
            if user32.GetForegroundWindow() == w.hwnd: return True
            inputs.nudge()
            user32.SetForegroundWindow(w.hwnd)
            time.sleep(0.15)
        return user32.GetForegroundWindow() == w.hwnd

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
