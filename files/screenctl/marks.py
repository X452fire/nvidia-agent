"""Draws a numbered box around every element, so a model can answer with a number instead of a position."""
from PIL import Image, ImageDraw, ImageFont

COLOURS = ('#d01c43', '#0068b5', '#0f7a0f', '#a84300', '#8a1aad', '#1c1c1c')


def font(size):
    try: return ImageFont.truetype('arialbd.ttf', size)
    except OSError: return ImageFont.load_default(size)


def hit(a, b): return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]


def draw(frame, elements, scale, limit=80):
    """(picture in model size, the label boxes). A label goes beside its element if there is room, else inside or below."""
    im = frame.img.resize((max(1, round(frame.w * scale)), max(1, round(frame.h * scale))), Image.LANCZOS) if scale != 1 else frame.img.copy()
    d, f, labels = ImageDraw.Draw(im), font(14), []
    boxes = [[round((v - frame.origin[i % 2]) * scale) for i, v in enumerate(e.rect)] for e in elements[:limit]]
    for e, (l, t, r, b) in zip(elements, boxes):
        colour = COLOURS[e.id % len(COLOURS)]
        d.rectangle((l, t, r, b), outline=colour, width=2)
        w, h = round(d.textlength(str(e.id), font=f)) + 6, 17
        others = [q for q in boxes if q != [l, t, r, b] and not (q[0] <= l and q[1] <= t and q[2] >= r and q[3] >= b)]
        spots = [(l - w, t)] + [(x, y) for y in range(max(t, 0), max(t, 0) + 60, h) for x in range(max(l, 0), max(l, 0) + 200, w + 1)]
        free = lambda x, y, more: x >= 0 and y >= 0 and x + w <= im.width and y + h <= im.height and not any(hit((x, y, x + w, y + h), q) for q in labels + more)
        x, y = next((s for i, s in enumerate(spots) if free(*s, others if i == 0 else [])), (None, None))
        if x is None: continue  # no room at all; the number is still in the list
        labels.append((x, y, x + w, y + h))
        d.rectangle((x, y, x + w - 1, y + h - 1), fill=colour)
        d.text((x + 3, y), str(e.id), fill='white', font=f)
    return im, labels


def spot(frame, rect, side=360):
    """A small picture of the place where something will happen, with a box around it, for the approval card."""
    l, t, r, b = (v - frame.origin[i % 2] for i, v in enumerate(rect))
    x, y = (l + r) // 2, (t + b) // 2
    half_w, half_h = max(260, (r - l) // 2 + 40), max(150, (b - t) // 2 + 40)
    left, top = max(0, x - half_w), max(0, y - half_h)
    part = frame.img.crop((left, top, max(left + 1, min(frame.w, x + half_w)), max(top + 1, min(frame.h, y + half_h))))
    ImageDraw.Draw(part).rectangle((l - left - 3, t - top - 3, r - left + 3, b - top + 3), outline='#ff3b30', width=4)
    part.thumbnail((side * 2, side))
    return part
