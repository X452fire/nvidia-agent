"""From a point in the picture the model saw to a point on the screen, and to what SendInput wants."""


def to_screen(x, y, frame, scale):
    """scale: picture pixels per screen pixel."""
    return round(x / scale) + frame.origin[0], round(y / scale) + frame.origin[1]


def to_absolute(px, py, virtual):
    """0 to 65535 over all screens together. Rounded up, because Windows rounds down on the way back."""
    left, top, width, height = virtual
    return tuple(min(65535, max(0, -(-(p - start) * 65536 // size))) for p, start, size in ((px, left, width), (py, top, height)))
