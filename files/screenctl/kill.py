"""The emergency stop. It works while any other program has the keyboard."""
import ctypes, threading

user32 = ctypes.WinDLL('user32')
user32.GetAsyncKeyState.restype, user32.GetAsyncKeyState.argtypes = ctypes.c_short, [ctypes.c_int]
CTRL, ALT, PAUSE, BREAK, ESC = 17, 18, 19, 3, 27  # with Ctrl held, the Pause key sends Break
TRIPPED, POLL = threading.Event(), 0.05


def down(vk): return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def pressed(is_down=None):
    """Ctrl+Alt+Pause, or Ctrl+Alt+Esc for keyboards without a Pause key."""
    is_down = is_down or down
    return is_down(CTRL) and is_down(ALT) and any(is_down(k) for k in (PAUSE, BREAK, ESC))


def tripped(): return TRIPPED.is_set()
def trip(): TRIPPED.set()


def start_listener(on_stop, over, is_down=None):
    """Listens until over() is true, and calls on_stop once."""
    TRIPPED.clear()

    def listen():
        while not over():
            if TRIPPED.is_set() or pressed(is_down):
                TRIPPED.set()
                return on_stop()
            TRIPPED.wait(POLL)
    t = threading.Thread(target=listen, daemon=True, name='screen-stop')
    t.start()
    return t
