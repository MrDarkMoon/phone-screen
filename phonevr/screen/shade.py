"""What comes down from the top of the phone in VR: the notifications (from the left corner) and
the switches (from the right one), with the notifications under them. Android's own can't be shown: they only exist on the phone's
main display, where the lights are. For a Pixel the notifications are drawn like its own (looks.py),
with what's playing above them."""
import functools
import threading
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from phonevr.phone import notices
from phonevr.screen import looks, panels

W, H = 606, 1350            # the picture's size
BACK, CARD, DIM, WHITE, ON = (18, 21, 28), (38, 43, 55), (160, 166, 178), (245, 246, 250), (66, 122, 240)
FONTS = '/usr/share/fonts/noto/NotoSans-%s.ttf'
TOP = 130                   # where the list starts
TILES = (('bluetooth', 'Bluetooth', 'Bluetooth'), ('data', 'Mobile Daten', 'Mobile data'),
         ('dnd', 'Nicht stören', 'Do not disturb'), ('dark', 'Dunkelmodus', 'Dark mode'),
         ('location', 'Standort', 'Location'), ('nfc', 'NFC', 'NFC'),
         ('torch', 'Taschenlampe', 'Flashlight'), ('saver', 'Energiesparen', 'Battery Saver'))
SLIDER = 36, 606, W - 36, 662
KEYS = [(36 + k * 182, 686, 36 + k * 182 + 170, 762) for k in range(3)]
BELOW = 850                 # where the notifications start under the switches
STOP = 0.03                 # a touch that moves less is a tap


@functools.lru_cache(None)
def font(size, bold=False):
    try:
        return ImageFont.truetype(FONTS % ('Bold' if bold else 'Regular'), size)
    except OSError:
        return ImageFont.load_default(size)


@functools.lru_cache(4096)
def drawable(c):
    """Emoji and the like aren't in the font: they'd be empty boxes."""
    return ord(c) < 0x2000 or 0x2010 <= ord(c) <= 0x2027 or 0x20a0 <= ord(c) <= 0x20bf


def lines(text, f, width, most):
    text = ' '.join(''.join(c if drawable(c) else ' ' for c in text[:400]).split())
    out = []
    while text and len(out) < most:
        n = len(text)
        while n > 1 and f.getlength(text[:n]) > width:
            n = min(n - 1, max(1, int(n * width / f.getlength(text[:n])) + 1))
        if n < len(text):
            space = text.rfind(' ', 0, n + 1)
            n = space if space > n // 2 else n
            if len(out) == most - 1:
                out.append(text[:max(1, n - 1)].rstrip() + '…')
                break
        out.append(text[:n])
        text = text[n:].strip()
    return out


def ago(when, now, german):
    s = max(0, now - when)
    if not when:
        return ''
    if s < 60:
        return 'jetzt' if german else 'now'
    if s < 3600:
        return '%d min' % (s // 60)
    if s < 86400:
        return ('%d Std.' if german else '%d h') % (s // 3600)
    return ('%d T.' if german else '%d d') % (s // 86400)


class Shade:
    def __init__(self, icons, names, go, close, changed, log=print, data=None, link=None, wall=None):
        """icons(): a panels.Icons, names(): {package: name}. go('open', package) or go('settings', page)."""
        self.icons, self.names, self.go, self.close, self.changed = icons, names, go, close, changed
        self.wall = wall
        self.data = data or notices.Notices(self._news, log, link=link, pixel=panels if looks.ready() else None)
        self.panel = None
        self.tall, self.boxes = None, []
        self.strip = None           # the notifications' cards, drawn, and what they were drawn from
        self.last = None            # the notifications as they were
        self.scrolled = self.speed = 0.0
        self.t = None

    def _news(self):
        """Something else to show. Called from the asking thread, which draws the list (0.2 s for a long
        one: the screen would stand still meanwhile), or from the touches', for the switches."""
        panel = self.panel
        if panel == 'notices':
            drawn = self._draw(self._notices)
            if self.panel == panel:
                self.tall, self.boxes = self.last = drawn
        else:
            self.tall = None
        self.changed()

    def _soon(self):
        """The same after a touch. The Pixel's takes a moment to draw, so not in the touches' thread."""
        if self._pixel():
            threading.Thread(target=self._news, daemon=True).start()
        else:
            self._news()

    @staticmethod
    def _draw(what):
        img, boxes = what()
        if isinstance(img, np.ndarray):
            return img, boxes
        return np.dstack([np.asarray(img), np.full((img.height, img.width), 255, np.uint8)]), boxes

    def show(self, panel):
        if panel:
            self.scrolled = self.speed = 0.0
        self.panel, self.t = panel, None
        if panel != 'notices':
            self.tall, self.boxes = None, []
        elif self.data.pixel and self.last:
            self.tall, self.boxes = self.last       # as it was last time, until the phone has answered
        else:
            self.tall, self.boxes = self._draw(self._waiting)
        self.data.want(panel)

    def german(self):
        return bool(self.data.state and self.data.state['german'])

    # ---- drawing

    def image(self):
        tall = self.tall
        if tall is None:
            tall, self.boxes = self._draw(self._controls)
            self.tall = tall
        self.scrolled = min(max(self.scrolled, 0.0), tall.shape[0] - H)
        at = int(self.scrolled)
        if not at:
            return tall[:H]
        if self._pixel():
            return tall[at:at + H]
        out = tall[at:at + H].copy()
        out[:TOP] = tall[:TOP]              # the heading stays
        return out

    def _start(self, title, height=H):
        img = Image.new('RGB', (W, max(H, height)), BACK)
        d = ImageDraw.Draw(img)
        d.text((36, 44), title, WHITE, font(38, True))
        s = self.data.state
        right = time.strftime('%H:%M')
        if s and s['battery'] is not None:
            right += '   %d %%%s' % (s['battery'], ' +' if s['charging'] else '')
        d.text((W - 36, 56), right, DIM, font(24), anchor='ra')
        return img, d

    def _empty(self, d, y=420):
        g = self.german()
        text = (('Das Handy antwortet nicht' if g else "The phone doesn't answer") if self.data.failed else '...')
        d.text((W // 2, y), text, DIM, font(26), anchor='mm')

    def _waiting(self):
        img, d = self._start('Mitteilungen' if self.german() else 'Notifications')
        d.text((W // 2, 420), '...', DIM, font(26), anchor='mm')
        return img, []

    def _pixel(self):
        return self.panel == 'notices' and self.data.pixel

    def _notices(self):
        if self.data.pixel:
            state = dict(self.data.own, torch=self.data.torch)
            tall, spots = looks.shade(state, self.icons(), self.names(), (W, H), self.wall)
            if len(tall) < H:                   # a rounding's worth
                tall = np.vstack([tall, np.repeat(tall[-1:], H - len(tall), 0)])
            return tall, spots
        cards, spots = self._cards()
        img, _ = self._start('Mitteilungen' if self.german() else 'Notifications', TOP + cards.height + 46)
        img.paste(cards, (0, TOP))
        return img, [((x0, y0 + TOP, x1, y1 + TOP), what) for (x0, y0, x1, y1), what in spots]

    def _cards(self):
        """(the notifications as cards one under the other, what's where on it). Kept until they change:
        the volume slider draws the whole panel anew at every step."""
        found = self.data.list
        key = found, self.data.failed, self.german(), int(time.time() // 60), len(self.names())
        if self.strip is None or self.strip[0] != key:
            self.strip = key, self._draw_cards(found)
        return self.strip[1]

    def _draw_cards(self, found):
        icons, names = self.icons(), self.names()
        g, now = self.german(), time.time()
        cards, y = [], 0
        for n in found or []:
            name = names.get(n['package']) or n['package'].split('.')[-1].capitalize()
            title = lines(n['title'] or name, font(26, True), W - 190, 1)
            text = lines(n['text'], font(24), W - 190, 3)
            high = 66 + 34 * len(title) + 32 * len(text)
            cards.append((n, name, title, text, (24, y, W - 24, y + high)))
            y += high + 14
        img = Image.new('RGB', (W, max(y, 160)), BACK)
        d = ImageDraw.Draw(img)
        if found is None or self.data.failed and not found:
            self._empty(d, 80)
        elif not found:
            d.text((W // 2, 80), 'Keine Mitteilungen' if g else 'No notifications', DIM, font(26), anchor='mm')
        for n, name, title, text, box in cards:
            d.rounded_rectangle(box, 26, CARD)
            x0, y0 = box[0], box[1]
            icon = icons.get(n['package'], 64)
            if icon is None:
                d.ellipse((x0 + 20, y0 + 22, x0 + 84, y0 + 86), (86, 94, 116))
                d.text((x0 + 52, y0 + 54), (name or '?')[0].upper(), WHITE, font(30, True), anchor='mm')
            else:
                img.paste(icon, (x0 + 20, y0 + 22), icon)
            d.text((x0 + 104, y0 + 16), ''.join(lines(name, font(20), 300, 1)), DIM, font(20))
            d.text((box[2] - 22, y0 + 16), ago(n['when'], now, g), DIM, font(20), anchor='ra')
            y = y0 + 44
            for l in title:
                d.text((x0 + 104, y), l, WHITE, font(26, True))
                y += 34
            for l in text:
                d.text((x0 + 104, y), l, (206, 210, 220), font(24))
                y += 32
        return img, [(box, ('open', n['package'])) for n, _, _, _, box in cards]

    def _controls(self):
        g, s = self.german(), self.data.state
        cards, spots = self._cards()
        img, d = self._start('Kontrollzentrum' if g else 'Controls', BELOW + cards.height + 60)
        if s is None:
            self._empty(d)
            return img, []
        boxes = []
        for k, (key, de, en) in enumerate(TILES):
            on = self.data.torch if key == 'torch' else s[key]
            if on is None:                  # no light, or not our phone app
                continue
            x, y = 36 + (k % 2) * 274, TOP + (k // 2) * 102
            box = x, y, x + 260, y + 92
            d.rounded_rectangle(box, 30, ON if on else CARD)
            d.text((x + 24, y + 12), de if g else en, WHITE, font(26, True))
            d.text((x + 24, y + 49), ('An' if g else 'On') if on else ('Aus' if g else 'Off'),
                   (222, 230, 250) if on else DIM, font(21))
            boxes.append((box, ('switch', key)))
        if s['volume']:
            n, low, high = s['volume']
            x0, y0, x1, y1 = SLIDER
            d.text((x0, y0 - 42), 'Medienlautstärke' if g else 'Media volume', DIM, font(24))
            d.text((x1, y0 - 42), '%d %%' % round(100 * (n - low) / max(1, high - low)), DIM, font(24), anchor='ra')
            d.rounded_rectangle(SLIDER, 28, CARD)
            if n > low:
                d.rounded_rectangle((x0, y0, x0 + max(56, int((x1 - x0) * (n - low) / (high - low))), y1), 28, ON)
        for k, (box, key) in enumerate(zip(KEYS, notices.MEDIA)):
            d.rounded_rectangle(box, 30, CARD)
            cx, cy = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
            if k == 1:
                d.polygon([(cx - 30, cy - 20), (cx - 30, cy + 20), (cx, cy)], WHITE)
                for x in (cx + 10, cx + 24):
                    d.rectangle((x, cy - 20, x + 7, cy + 20), WHITE)
            else:
                way = 1 if k else -1
                for x in (cx - 14 * way, cx + 10 * way):
                    d.polygon([(x - 12 * way, cy - 20), (x - 12 * way, cy + 20), (x + 12 * way, cy)], WHITE)
                d.rectangle(sorted((cx + 22 * way, cx + 27 * way))[:1] + [cy - 20] + sorted((cx + 22 * way, cx + 27 * way))[1:] + [cy + 20], WHITE)
            boxes.append((box, ('media', key)))
        d.text((36, BELOW - 56), 'Mitteilungen' if g else 'Notifications', WHITE, font(28, True))
        img.paste(cards, (0, BELOW))
        d.text((W // 2, img.height - 30), 'WLAN bleibt an: Darüber läuft VR' if g else 'Wi-Fi stays on: VR runs over it', DIM, font(22), anchor='mm')
        return img, boxes + [((x0, y0 + BELOW, x1, y1 + BELOW), what) for (x0, y0, x1, y1), what in spots]

    # ---- touches

    def scroll(self, pixels):
        self.scrolled += pixels
        self.changed()

    def tick(self, dt):
        if abs(self.speed) > 20 and self.t is None:
            self.scroll(self.speed * dt)
            self.speed *= float(np.exp(-3 * dt))

    def _slide(self, x):
        s = self.data.state
        if s and s['volume']:
            n, low, high = s['volume']
            self.data.volume(round(low + (x * W - SLIDER[0]) / (SLIDER[2] - SLIDER[0]) * (high - low)))
            self._news()

    def touch(self, action, pid, x, y):
        now = time.monotonic()
        if action == 'down' and self.t is None:
            self.speed = 0.0
            on = self.panel == 'controls' and SLIDER[1] - 15 <= y * H + self.scrolled <= SLIDER[3] + 15 and self.data.state
            end = self.tall is None or self.scrolled >= self.tall.shape[0] - H - 2
            self.t = dict(pid=pid, x=x, y=y, last=y, at=now, moving=False, slider=bool(on), end=end)
        t = self.t
        if t is None or t['pid'] != pid:
            return
        dx, dy = x - t['x'], y - t['y']
        if t['slider']:
            self._slide(x)
        elif t['moving'] or max(abs(dx), abs(dy)) > STOP:
            t['moving'] = True
            if abs(dy) > abs(dx):
                step, dt = (t['last'] - y) * H, max(now - t['at'], 1e-3)
                if step:
                    self.scroll(step)
                    self.speed = 0.6 * self.speed + 0.4 * float(np.clip(step / dt, -5000, 5000))
                elif now - t['at'] > 0.08:
                    self.speed = 0.0
        t['last'], t['at'] = y, now
        if action != 'up':
            return
        self.t = None
        if t['slider']:
            return
        if not t['moving']:
            self._tap(t['x'] * W, t['y'] * H)
        elif abs(dx) > 0.2 and abs(dx) > abs(dy):
            if t['x'] < 0.06 or t['x'] > 0.94:
                self.close()                # in from the side: back
            else:
                self.show('controls' if self.panel == 'notices' else 'notices')
                self.changed()
        elif -dy > 0.08 and -dy > abs(dx) and (t['y'] > 0.9 or t['end']):
            self.close()                    # pushed up again

    def _tap(self, x, y):
        if self.tall is None and self.panel == 'controls':
            self.image()                    # what's there to tap may have changed since it was drawn
        if y < TOP and not self._pixel():
            return
        y += self.scrolled
        for (x0, y0, x1, y1), what in reversed(list(self.boxes)):      # the last drawn is on top
            if x0 <= x <= x1 and y0 <= y <= y1:
                if what[0] in ('open', 'settings'):
                    self.go(*what)
                elif what[0] in ('switch', 'torch', 'saver'):
                    self.data.switch(what[-1])
                    self._soon()
                else:
                    self.data.media(what[1])
                    if self._pixel():
                        self._soon()
                return
