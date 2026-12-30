"""The list of all apps, and what the phone says about its open apps and notifications.
(looks.py draws the open apps and the pull-down.)"""
import base64
import io
import re

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

BG, WHITE, BLUE = (18, 20, 26), (240, 242, 246), (120, 170, 255)
FONTS = ('/usr/share/fonts/noto/NotoSans-%s.ttf', '/usr/share/fonts/truetype/noto/NotoSans-%s.ttf')
STAR = re.compile('[\U00010000-\U0010ffff\u2066-\u2069\u200b-\u200f\ufe0f]')     # emoji and marks the font lacks


def font(size, weight='Regular'):
    for f in FONTS:
        try:
            return ImageFont.truetype(f % weight, size)
        except OSError:
            pass
    return ImageFont.load_default(size)


def fit(text, f, width):
    text = ' '.join(STAR.sub('', text).split())
    if f.getlength(text) <= width:
        return text
    while text and f.getlength(text + '…') > width:
        text = text[:-1]
    return text.rstrip() + '…'


def rgba(im):
    return np.array(im.convert('RGBA'))


class Icons:
    def __init__(self, apps):
        self.png = {}
        for pkg, _, png in apps:
            self.png.setdefault(pkg, png)
        self.done = {}
        self.names = {}             # for the letter on an app without an icon

    def get(self, pkg, size):
        k = (pkg, size)
        if k not in self.done:
            try:
                self.done[k] = Image.open(io.BytesIO(self.png[pkg])).convert('RGBA').resize((size, size), Image.LANCZOS)
            except (KeyError, OSError):
                self.done[k] = None
        return self.done[k]

    def draw(self, im, pkg, x, y, size):
        i = self.get(pkg, size)
        if i:
            im.paste(i, (x, y), i)
        else:
            d = ImageDraw.Draw(im)
            d.ellipse((x, y, x + size, y + size), fill=(80, 88, 104))
            d.text((x + size / 2, y + size / 2), self.names.get(pkg, '')[:1].upper(), fill=WHITE, font=font(size // 2, 'Medium'), anchor='mm')


def letter(label):
    c = label[:1].upper()
    return c if 'A' <= c <= 'Z' else '#'


class AppGrid:
    """All apps by name, four across, with a rail of letters down the right side."""
    COLS, ROW, TOP, RAIL = 4, 112, 56, 28

    def __init__(self, apps, icons, size):
        self.apps, (self.W, self.H) = apps, size
        self.cell = (self.W - self.RAIL) // self.COLS
        rows = -(-len(apps) // self.COLS)
        self.height = max(rows * self.ROW + 20, 1)
        im = Image.new('RGB', (self.W, self.height), BG)
        d, f = ImageDraw.Draw(im), font(13)
        self.letters = {}
        for i, (pkg, label, _) in enumerate(apps):
            x, y = (i % self.COLS) * self.cell, (i // self.COLS) * self.ROW
            icons.draw(im, pkg, x + (self.cell - 58) // 2, y + 8, 58)
            t = fit(label, f, self.cell - 6)
            d.text((x + (self.cell - f.getlength(t)) / 2, y + 72), t, fill=WHITE, font=f)
            self.letters.setdefault(letter(label), y)
        self.strip = rgba(im)
        head = Image.new('RGB', (self.W, self.TOP), BG)
        ImageDraw.Draw(head).text((16, 12), 'All apps', fill=WHITE, font=font(22, 'Medium'))
        self.head = rgba(head)
        rail = Image.new('RGB', (self.RAIL, self.H - self.TOP), BG)
        d, f = ImageDraw.Draw(rail), font(13, 'Medium')
        self.order = sorted(self.letters, key=lambda c: self.letters[c])
        step = (self.H - self.TOP) / max(1, len(self.order))
        for i, c in enumerate(self.order):
            d.text(((self.RAIL - f.getlength(c)) / 2, i * step + step / 2 - 9), c, fill=BLUE, font=f)
        self.rail = rgba(rail)
        self.most = max(0, self.height - (self.H - self.TOP))

    def picture(self, scroll):
        out = np.empty((self.H, self.W, 4), np.uint8)
        out[:] = (*BG, 255)
        out[:self.TOP] = self.head
        s = int(min(max(scroll, 0), self.most))
        part = self.strip[s:s + self.H - self.TOP]
        out[self.TOP:self.TOP + len(part)] = part
        out[self.TOP:, -self.RAIL:] = self.rail
        return out

    def on_rail(self, x):
        return x > self.W - self.RAIL - 6

    def rail_scroll(self, y):
        """Where the letter beside a finger at y starts."""
        if not self.order:
            return 0
        i = int((y - self.TOP) / (self.H - self.TOP) * len(self.order))
        return min(self.letters[self.order[min(max(i, 0), len(self.order) - 1)]], self.most)

    def hit(self, x, y, scroll):
        if y < self.TOP or x >= self.cell * self.COLS:
            return None
        i = int((y - self.TOP + scroll) // self.ROW) * self.COLS + int(x // self.cell)
        return self.apps[i][:2] if 0 <= i < len(self.apps) else None


# ---- what the phone says (dumpsys)

NOTES = 'dumpsys notification --noredact | sed -n "/Notification List:/,/^  [A-Z]/p" | grep -E "^ *(NotificationRecord\\(|flags=|when=|android\\.(title|text|template)=)"'
PLAYING = 'CLASSPATH=/data/local/tmp/ps-tools.jar app_process / Status'
STATE = 'dumpsys battery | grep -m1 " level:"; cmd wifi status | grep -oE -m1 "SSID: \\"[^\\"]*\\""; dumpsys bluetooth_manager | grep -m1 ConnectionState; echo saver $(settings get global low_power)'
TASKS = 'dumpsys activity activities | grep -E "^Display #|^  \\* Task\\{|Hist +#"'


def value(line):
    m = re.match(r'\s*[\w.]+=\w+ \((.*)\)\s*$', line)
    return m.group(1) if m else ''


def read_notes(out):
    notes, n = [], None
    for line in out.splitlines():
        s = line.strip()
        if s.startswith('NotificationRecord('):
            m = re.search(r'pkg=(\S+).*importance=(\d)', s)
            n = dict(package=m.group(1), title='', text='', low=int(m.group(2)) < 2, flags='', when=0) if m else None
            if n:
                notes.append(n)
        elif n is None:
            continue
        elif s.startswith('flags='):
            n['flags'] = n['flags'] or s
        elif s.startswith('when='):
            n['when'] = int(re.match(r'when=(\d*)', s).group(1) or 0)
        elif s.startswith('android.title='):
            n['title'] = value(s)
        elif s.startswith('android.text='):
            n['text'] = value(s)
        elif 'MediaStyle' in s:
            n['low'] = True         # it's in the Playing card
    seen, out = set(), []
    for n in notes:
        k = n['package'], n['title'], n['text']
        if n['low'] or 'GROUP_SUMMARY' in n['flags'] or 'ONGOING' in n['flags'] or not (n['title'] or n['text']) or k in seen:
            continue
        seen.add(k)
        out.append(n)
    return out


def read_state(out):
    level, wifi = re.search(r'level: (\d+)', out), re.search(r'SSID: "([^"]*)"', out)
    return dict(battery=int(level.group(1)) if level else None, wifi=wifi and wifi.group(1),
                bluetooth='STATE_CONNECTED' in out, saver='saver 1' in out)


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


def read_tasks(out):
    """[(task id, package)] on the apps' display, the one used last first."""
    tasks, here, tid = [], False, None
    for line in out.splitlines():
        if line.startswith('Display #'):
            here, tid = not line.startswith('Display #0'), None
        elif here and line.startswith('  * Task{'):
            m = re.search(r'#(\d+) .*type=standard', line)
            tid = int(m.group(1)) if m else None
        elif here and tid is not None and 'Hist' in line:
            m = re.search(r' u\d+ ([\w.]+)/', line)
            if m:
                tasks.append((tid, m.group(1)))
                tid = None
    return tasks


def shrink(frame, w=260):
    img, fw, fh = frame
    return cv2.resize(img, (w, max(1, round(w * fh / fw))), interpolation=cv2.INTER_AREA)
