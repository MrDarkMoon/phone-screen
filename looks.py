"""The pull-down and the open apps, drawn like the phone's own (Android 16 on a Pixel). Sizes are
in the phone's pixels, on a screen 1008 wide; drawn at twice our size and reduced, so it's smooth.
The font and the four tile icons come from the phone itself (homecap.py keeps them in home/ui)."""
import base64
import io
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

import panels

UI = Path.home() / '.local/share/phone-screen/home/ui'
WIDE = 1008
ON, OFF, CARD, CHIP = (205, 192, 236), (27, 20, 34), (25, 21, 32), (53, 49, 60)
INK, TEXT, SOFT = (50, 40, 72), (236, 230, 242), (205, 198, 214)
FONTS = {}


def font(size, weight=500):
    k = (int(size), weight)
    if k not in FONTS:
        try:
            f = ImageFont.truetype(str(UI / 'font.ttf'), k[0])
            f.set_variation_by_axes([min(max(k[0] / 2, 6), 144), 100, weight, 0, 100, 0])
        except (OSError, ValueError):
            f = panels.font(k[0], 'Medium' if weight > 450 else 'Regular')
        FONTS[k] = f
    return FONTS[k]


def ago(ms, now=None):
    m = max(0, int(((now or time.time()) - ms / 1000) / 60))
    return 'now' if m < 1 else '%dm' % m if m < 60 else '%dh' % (m // 60) if m < 1440 else '%dd' % (m // 1440)


class Page:
    """A tall picture to draw on in the phone's pixels."""

    def __init__(self, size, height, backdrop=None):
        self.size = size
        self.k = 2 * size[0] / WIDE
        self.height = height
        self.im = Image.new('RGB', (2 * size[0], max(1, round(height * self.k))), (29, 24, 47))
        if backdrop is not None:
            self.im.paste(backdrop.resize(self.im.size), (0, 0))
        self.d = ImageDraw.Draw(self.im)

    def s(self, *v):
        return [round(a * self.k) for a in v]

    def box(self, x0, y0, x1, y1, r, fill, corners=None):
        self.d.rounded_rectangle(self.s(x0, y0, x1, y1), round(r * self.k), fill=fill, corners=corners)

    def text(self, x, y, t, size=34, weight=500, fill=TEXT, width=None, anchor='lm'):
        """Draws a line of text (y: its middle) and says how wide it is."""
        f = font(size * self.k, weight)
        t = panels.fit(t, f, width * self.k) if width else t
        self.d.text(self.s(x, y), t, font=f, fill=fill, anchor=anchor)
        return f.getlength(t) / self.k

    def paste(self, im, x, y, w, h, r=0):
        """A picture, cut to fill a box with round corners."""
        x, y, w, h = self.s(x, y, w, h)
        im = ImageOps.fit(im.convert('RGBA'), (w, h), Image.LANCZOS)
        cut = Image.new('L', (w, h), 0)
        ImageDraw.Draw(cut).rounded_rectangle((0, 0, w - 1, h - 1), round(r * self.k), fill=255)
        a = Image.new('RGB', (w, h), (30, 26, 38))
        a.paste(im, (0, 0), im)
        self.im.paste(a, (x, y), cut)

    def icon(self, icons, pkg, x, y, d):
        i = icons.get(pkg, 144)
        if i:
            self.paste(i, x, y, d, d, d / 2)
        else:
            self.d.ellipse(self.s(x, y, x + d, y + d), fill=CHIP)

    def glyph(self, n, x, y, d, fill):
        try:
            m = Image.open(UI / ('tile%d.png' % n)).convert('L').resize((round(d * self.k),) * 2, Image.LANCZOS)
        except OSError:
            return
        self.im.paste(Image.new('RGB', m.size, fill), tuple(self.s(x, y)), m)

    def done(self):
        w, h = self.size[0], max(1, round(self.height * self.k / 2))
        return np.array(self.im.resize((w, h), Image.LANCZOS).convert('RGBA'))


def backdrop(path):
    """The wallpaper, dark and blurred, as the phone has it behind its panels."""
    try:
        im = Image.open(path).convert('RGB').resize((101, 224))
    except (OSError, AttributeError, TypeError):
        return None
    im = ImageEnhance.Brightness(im.filter(ImageFilter.GaussianBlur(11))).enhance(0.32)
    return Image.blend(im, Image.new('RGB', im.size, (29, 24, 47)), 0.55)


def accent(art):
    """The strongest colour of a cover, made bright, for its play button."""
    p = np.asarray(art.convert('RGB').resize((32, 32)).convert('HSV')).reshape(-1, 3).astype(int)
    good = p[(p[:, 1] > 90) & (p[:, 2] > 90)]
    if len(good) < 20:
        return ON
    hue = np.bincount(good[:, 0] // 16, good[:, 1], 16).argmax() * 16 + 8
    return Image.new('HSV', (1, 1), (int(hue), 130, 250)).convert('RGB').getpixel((0, 0))


def shade(state, icons, names, size, wall=None):
    """The whole pull-down as one tall picture, and what's where on it: [(box, action)] in our
    pixels. state: dict(battery, wifi, bluetooth, saver, torch, media, notes)."""
    notes = state.get('notes') or []
    groups = []
    for n in notes:
        g = next((g for g in groups if g[0]['package'] == n['package']), None)
        g.append(n) if g else groups.append([n])
    media = state.get('media')
    height = 550 + (450 if media else 0) + sum(166 if len(g) == 1 else 104 + 60 * min(len(g), 2) + 4 for g in groups) + 160
    p = Page(size, max(height, size[1] / size[0] * WIDE), wall)
    spots = []

    def spot(x0, y0, x1, y1, *what):
        k = size[0] / WIDE
        spots.append(((x0 * k, y0 * k, x1 * k, y1 * k), what))

    # the top line
    w = p.text(70, 74, time.strftime('%H:%M'), 36, 600)
    p.text(70 + w + 24, 74, time.strftime('%a, %b ') + str(time.localtime().tm_mday), 36, 600)
    level = state.get('battery')
    if level is not None:
        p.box(878, 58, 934, 90, 12, (110, 104, 120))
        p.box(878, 58, 878 + max(16, 56 * level / 100), 90, 12, TEXT)
        p.box(937, 68, 941, 80, 2, TEXT)
        p.text(906, 74, str(level), 25, 700, (20, 16, 26), anchor='mm')
    if state.get('wifi'):
        p.glyph(0, 830, 54, 38, TEXT)

    # the four tiles
    wifi, bt, saver, torch = (state.get(k) for k in ('wifi', 'bluetooth', 'saver', 'torch'))
    tiles = ((36, 148, 'Internet', wifi or 'Not connected', bool(wifi), ('settings', 'WIFI_SETTINGS')),
             (514, 148, 'Bluetooth', 'Connected' if bt else '', bool(bt), ('settings', 'BLUETOOTH_SETTINGS')),
             (36, 328, 'Flashlight', 'On' if torch else '', bool(torch), ('torch',) if torch is not None else None),
             (514, 328, 'Battery Saver', 'On' if saver else '', saver, ('saver',)))
    for i, (x, y, name, line, on, what) in enumerate(tiles):
        whole = on and i != 1               # Bluetooth shows it's on by its button alone
        p.box(x, y, x + 460, y + 162, 56 if whole else 80, ON if whole else OFF)
        if i == 1 and on:
            p.box(x + 18, y + 18, x + 144, y + 144, 40, ON)
        elif i == 2 and not on:
            p.box(x + 18, y + 18, x + 144, y + 144, 63, CHIP)
        p.glyph(i, x + 50, y + 50, 63, INK if on else TEXT)
        ink = INK if whole else TEXT
        p.text(x + 158, y + (64 if line else 81), name, 34, 600, ink, 290)
        if line:
            p.text(x + 158, y + 101, line, 27, 600, ink, 290)
        if what:
            spot(x, y, x + 460, y + 162, *what)
    y = 540

    if media:
        art = media.get('art')
        tone = accent(art) if art else ON
        if art:
            p.paste(ImageEnhance.Brightness(art).enhance(0.5), 36, y, 936, 414, 64)
        else:
            p.box(36, y, 972, y + 414, 64, CARD)
        spot(36, y, 972, y + 414, 'open', media['package'])
        p.icon(icons, media['package'], 70, y + 34, 60)
        p.text(70, y + 190, media['title'], 38, 700, (255, 255, 255), 580)
        p.text(70, y + 240, media['artist'], 33, 500, (255, 255, 255), 580)
        cx, cy = 780, y + 215
        p.box(cx - 66, cy - 46, cx + 66, cy + 46, 40, tone)
        if media['playing']:
            for dx in (-16, 6):
                p.box(cx + dx, cy - 18, cx + dx + 10, cy + 18, 3, (20, 16, 26))
        else:
            p.d.polygon(p.s(cx - 13, cy - 19, cx - 13, cy + 19, cx + 18, cy), fill=(20, 16, 26))
        spot(cx - 80, cy - 70, cx + 80, cy + 70, 'key', 'play-pause')
        acts, by, white = media.get('actions', 0), y + 360, (255, 255, 255)
        x0, x1 = 70, 920
        if acts & 16:                       # previous
            p.d.polygon(p.s(94, by - 13, 94, by + 13, 74, by), fill=white)
            p.box(68, by - 13, 72, by + 13, 1, white)
            spot(36, by - 54, 130, by + 54, 'key', 'previous')
            x0 = 140
        if acts & 32:                       # next
            p.d.polygon(p.s(906, by - 13, 906, by + 13, 926, by), fill=white)
            p.box(928, by - 13, 932, by + 13, 1, white)
            spot(870, by - 54, 972, by + 54, 'key', 'next')
            x1 = 850
        if media.get('duration', 0) > 0:
            at = x0 + (x1 - x0) * min(max(media.get('position', 0) / media['duration'], 0), 1)
            p.box(x0, by - 2, x1, by + 2, 2, (170, 170, 176))
            p.box(x0, by - 3, at, by + 3, 3, white)
            p.box(at - 4, by - 18, at + 4, by + 18, 4, white)
        y += 450

    for n, g in enumerate(groups):
        one = len(g) == 1
        h = 162 if one else 104 + 60 * min(len(g), 2)
        first, last = n == 0, n == len(groups) - 1
        p.box(36, y, 972, y + h, 56 if first or last else 8, CARD, corners=(first, first, last, last) if first or last else None)
        spot(36, y, 972, y + h, 'open', g[0]['package'])
        p.icon(icons, g[0]['package'], 72, y + (h - 88) / 2 if one else y + 36, 88)
        when = ' • ' + ago(g[0]['when']) if g[0].get('when') else ''
        if one:
            w = p.text(198, y + 58, g[0]['title'] or names.get(g[0]['package'], ''), 34, 600, width=600)
            p.text(198 + w, y + 58, when, 30, 450, SOFT)
            p.text(198, y + 102, g[0]['text'], 34, 450, width=720)
        else:
            p.text(198, y + 52, names.get(g[0]['package'], g[0]['package']) + when, 30, 450, SOFT, 600)
            p.box(870, y + 32, 934, y + 74, 21, CHIP)
            p.text(902, y + 53, str(len(g)), 27, 600, anchor='mm')
            for i, q in enumerate(g[:2]):
                w = p.text(198, y + 106 + 60 * i, q['title'], 34, 600, width=440)
                if w < 640:
                    p.text(198 + w + 12, y + 106 + 60 * i, q['text'], 34, 450, width=700 - w)
        y += h + 4
    if not groups:
        p.text(WIDE / 2, y + 60, 'No notifications', 34, 500, SOFT, anchor='mm')
    return p.done(), spots


def hit(spots, x, y):
    """The last thing drawn at (x, y), as it's on top."""
    return next((what for (x0, y0, x1, y1), what in reversed(spots) if x0 <= x <= x1 and y0 <= y <= y1), None)


def parse_media(out):
    """What's playing, as applist.jar's Status prints it."""
    v = dict(line.split('\t', 1) for line in out.splitlines() if '\t' in line)
    if not v.get('title'):
        return None
    m = dict(package=v.get('package', ''), title=v['title'], artist=v.get('artist', ''), playing=v.get('playing') == 'true', art=None)
    for k in ('duration', 'position', 'actions'):
        m[k] = int(v.get(k) or 0)
    if v.get('art'):
        try:
            m['art'] = Image.open(io.BytesIO(base64.b64decode(v['art']))).convert('RGB')
        except (OSError, ValueError):
            pass
    return m


# ---- the open apps: big cards side by side, the last one used on the right, as on the phone

CARD_W, CARD_H, CARD_Y, GAP = 646, 1438, 330, 40        # the phone's pixels
STEP = CARD_W + GAP


def recents_most(tasks, size):
    return max(0, len(tasks)) * STEP * size[0] / WIDE if tasks else 0


def card_x(i, scroll, size):
    """The left side of card i, in the phone's pixels. Scrolling moves the cards to the right."""
    return (WIDE - CARD_W) / 2 - i * STEP + scroll * WIDE / size[0]


class Recents:
    """Each card is drawn once, on a strip of its own; a picture is those strips side by side."""

    def __init__(self, size, wall=None):
        self.size, self.k = size, size[0] / WIDE
        self.wall = wall.resize((1, 224), Image.BOX) if wall else None      # the same from side to side, so strips join up
        self.strips = {}
        self.base = Page(size, size[1] / size[0] * WIDE, self.wall).done()

    def _strip(self, key, draw):
        if key not in self.strips:
            if len(self.strips) > 40:
                self.strips.clear()
            w = round(STEP * self.k)
            p = Page((w, self.size[1]), self.size[1] / self.k, self.wall)
            p.k = 2 * self.k
            p.im = p.im.resize((2 * w, 2 * self.size[1]))
            p.d = ImageDraw.Draw(p.im)
            draw(p)
            self.strips[key] = np.array(p.im.resize((w, self.size[1]), Image.LANCZOS).convert('RGBA'))
        return self.strips[key]

    def _put(self, out, strip, x, up=0):
        W, H = self.size
        x0, x1 = max(x, 0), min(x + strip.shape[1], W)
        if x1 > x0:
            out[:H - up, x0:x1] = strip[up:, x0 - x:x1 - x]

    def picture(self, tasks, icons, shots, scroll, lift=None):
        """lift: (index, how far its card is pushed up, our pixels)."""
        out = self.base.copy()

        def card(p, pkg, shot):
            x = GAP / 2
            if shot is not None:
                p.paste(Image.fromarray(shot[..., :3]), x, CARD_Y, CARD_W, CARD_H, 56)
            else:
                p.box(x, CARD_Y, x + CARD_W, CARD_Y + CARD_H, 56, CARD)
                p.icon(icons, pkg, x + CARD_W / 2 - 90, CARD_Y + CARD_H / 2 - 90, 180)
            p.icon(icons, pkg, x + CARD_W / 2 - 50, CARD_Y - 130, 100)

        def clear(p):
            x = GAP / 2 + CARD_W - 330
            p.box(x, 990, x + 270, 1090, 50, CHIP)
            p.text(x + 135, 1040, 'Clear all', 36, 600, anchor='mm')

        def none(p):
            p.text(STEP / 2, 1040, 'No recent items', 42, 600, anchor='mm')
        for i, (_, pkg) in enumerate(tasks):
            x = round((card_x(i, scroll, self.size) - GAP / 2) * self.k)
            if -STEP * self.k < x < self.size[0]:
                shot = shots.get(pkg)
                up = int(max(-lift[1], 0)) if lift and lift[0] == i else 0
                self._put(out, self._strip((pkg, id(shot)), lambda p: card(p, pkg, shot)), x, min(up, self.size[1] - 1))
        last = round((card_x(len(tasks), scroll, self.size) - GAP / 2) * self.k)
        if not tasks:
            self._put(out, self._strip('none', none), round((WIDE - STEP) / 2 * self.k))
        elif last > -STEP * self.k:
            self._put(out, self._strip('clear', clear), last)
        return out


def recents_hit(tasks, x, y, size, scroll):
    """('all',), ('open', i) or None."""
    k = WIDE / size[0]
    x, y = x * k, y * k
    for i in range(len(tasks)):
        if 0 <= x - card_x(i, scroll, size) <= CARD_W and CARD_Y - 140 <= y <= CARD_Y + CARD_H:
            return 'open', i
    left = card_x(len(tasks), scroll, size) + CARD_W - 330
    return ('all',) if tasks and left - 20 <= x <= left + 290 and 960 <= y <= 1120 else None
