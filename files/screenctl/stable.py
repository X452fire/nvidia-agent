"""Waits until the screen has finished changing. A fixed pause would be too short for slow programs and too long for the rest."""
import time

from .capture import differ


def wait(thumb, quiet=0.35, timeout=4.0, poll=0.1, stopped=lambda: False):
    """thumb() gives a small picture or None. True when it stayed the same for `quiet` seconds, False when time ran out."""
    end, last, since = time.monotonic() + timeout, None, time.monotonic()
    while time.monotonic() < end and not stopped():
        now = thumb()
        if last is None or now is None or differ(last, now) >= 0.015: since = time.monotonic()
        elif time.monotonic() - since >= quiet: return True
        last = now
        time.sleep(poll)
    return False
