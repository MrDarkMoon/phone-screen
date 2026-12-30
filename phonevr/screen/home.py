"""The home screen Real Phone VR shows in VR: a copy of the phone's real one (homecap.py).

Tap an app and it opens on the hidden display; tap a folder and it opens. While an app
is open, touches go to it, except the phone's usual gestures: swipe up from the bottom
edge to come home, swipe in from either side edge to go back. They happen on letting go, once
the sign that follows the finger has turned white; moving back calls them off. Far up from the
bottom edge shows the open apps instead. On the home screen, a swipe up opens the list of all apps
(applist.py). Down from the top left corner come the notifications, from the top right one the
switches (shade.py). Android's own launcher, which lies under the apps there, is never shown.
"""
import json
import threading
import time
from pathlib import Path

import cv2
import numpy as np

from phonevr.phone import applist, device, video
from phonevr.screen import shade

DIR = Path.home() / '.local/share/phone-screen/home'
EDGE = 0.06                 # side edge zones for the gestures, as a fraction
SWIPE = 0.08                # how far a gesture must go
TOP = 0.05                  # the zone the notifications and switches are pulled down from
BOTTOM = 0.10               # the bottom zone is deeper: the phone's own bar lies in the last 5%
CLAIM = 0.02                # this far the gesture's way, and it is one, however slow the rest
SHORT = 0.015               # Android takes a slow swipe from the side away from us after a millimetre or so:
                            # one that ends this far in, without having turned round, still counts
HOLD_BACK = 0.25            # an edge touch that hasn't set out as a gesture by now is a touch
TAP = 0.06, 0.04            # a touch that moves no more than this (across, up or down) is a tap
NEAR = 3.0                  # mm: a tap this close beside an icon is meant for it
FAR_UP = 0.4                # home, from here on: the open apps
GLIDE = 14.0                # 1/s: how quickly a page slides into place


class Home:
    def __init__(self, phone, size=(404, 900), log=print):
        self.phone, self.size, self.log = phone, size, log
        try:
            self.data = json.loads((DIR / 'home.json').read_text())
        except OSError:     # no copy made yet (homecap.py): a plain screen
            self.data = {'pages': [{'image': None, 'items': []}]}
        self.images = {}
        self.page = 0
        self.folder = None          # the open folder's item
        self.mode = 'home'          # 'home', 'folder', 'list' or 'app'
        self.under = 'home'         # what to show until the app is there
        self.up = False             # there's an app on its display, not just Android's launcher
        self.list = None            # (the app list's whole picture, its apps with their boxes)
        self.scrolled = self.speed = 0.0        # how far down the list is, pixels, and how fast it runs on
        self.version = 0            # changes whenever the picture to show changes
        self.touches = {}           # pointer -> dict(start, last, t0, held)
        self.opened = 0.0
        self.slide = 0.0            # how far the page is pushed aside, in pages (right is +)
        self.ticked = time.monotonic()
        self.hint = None            # the gesture under way: ('back', 'home', 'notices' or 'controls', x, y, how far 0-1, does letting go do it)
        self.note = None            # (text, until when): said on the screen for a moment
        self.shown_no = 0           # the app pictures there were when the last app was opened
        self.shade = shade.Shade(lambda: applist.icons(self.data['pages']), self._names, self._open_notice, self.close_panel,
                                 self._changed, log)
        self.lock = threading.RLock()       # fingers and the controller come from different threads

    def _changed(self):
        self.version += 1

    def _names(self):
        names = {a['package']: a['label'] for a in applist.load()}
        names.update({it['package']: it['label'] for it, _ in applist.on_home(self.data['pages']) if it.get('package')})
        return names

    def open_panel(self, panel):
        self.hint, self.slide = None, 0.0
        self.shade.show(panel)
        self.version += 1

    def close_panel(self):
        self.shade.show(None)
        self.version += 1

    def _open_notice(self, package, name):
        for a in applist.load():
            if a['package'] == package:
                self._open(a)
                return
        self.say('Nicht in VR / Not in VR')         # Android's own, mostly

    def _where(self):
        return self.shade.panel or self.mode

    def image(self):
        if self.shade.panel:
            return self.shade.image()
        if self.under == 'list' and self.list:
            at = int(self.scrolled)
            return self.list[0][at:at + self.size[1]]
        if self.mode != 'home' or not self.slide:
            return self._image()
        w, n = self.size[0], len(self.data['pages'])
        other = self._image((self.page + (1 if self.slide < 0 else -1)) % n)
        pair = [self._image(), other] if self.slide < 0 else [other, self._image()]
        at = int(-self.slide * w) if self.slide < 0 else int((1 - self.slide) * w)
        return np.hstack(pair)[:, at:at + w]

    def _image(self, page=None):
        name = self.folder['image'] if self.under == 'folder' else self.data['pages'][self.page if page is None else page]['image']
        img = self.images.get(name)
        if img is None and name is None:
            img = self.images[name] = np.full((self.size[1], self.size[0], 4), (24, 28, 36, 255), np.uint8)
        if img is None:
            bgr = cv2.imread(str(DIR / name))
            img = cv2.cvtColor(cv2.resize(bgr, self.size, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGBA)
            self.images[name] = img
        return img

    def _show(self, mode, folder=None):
        if self.shade.panel:
            self.shade.show(None)
        self.mode = mode
        if mode != 'app':
            self.under, self.folder = mode, folder
        self.slide, self.hint = 0.0, None
        self.version += 1

    def go_home(self):
        self._show('home')

    def live(self, now, frame_no):
        """Show the apps' display? Not until something new is on it: before, it's the last app's picture."""
        if self.mode != 'app' or self.shade.panel:
            return False
        since = now - self.opened
        return self.up and (since > 1.5 or since > 0.25 and frame_no != self.shown_no) or since > 6

    def on_top(self, launcher):
        """What has the focus on the apps' display: Android's bare launcher, or an app?"""
        if self.mode != 'app':
            return
        if not launcher:
            if not self.up:
                self.up, self.note = True, None
                self.version += 1
        elif self.up or time.monotonic() - self.opened > 5:
            self.log('home: the app is closed' if self.up else 'home: the app did not open')
            self.go_home()

    def _to_app(self):
        self.up = False
        self.opened, self.shown_no = time.monotonic(), getattr(self.phone, 'frame_no', 0)
        self._show('app')

    def app_list(self):
        apps = applist.load()
        if not apps:
            self.say('Apps ...')            # not fetched yet
            return
        if self.list is None or len(self.list[1]) != len(apps):
            self.list = applist.draw(apps, applist.icons(self.data['pages']), *self.size)
        self.scrolled = self.speed = 0.0
        self._show('list')

    def scroll_list(self, pixels):
        self.scrolled = float(np.clip(self.scrolled + pixels, 0, len(self.list[0]) - self.size[1]))
        self.version += 1

    def say(self, text, seconds=2.0):
        self.note = text, time.monotonic() + seconds
        self.version += 1

    def back(self):
        """The controller's back button."""
        with self.lock:
            if self.shade.panel:
                self.close_panel()
            elif self.mode == 'app':
                self.phone.key(4)
            else:
                self.go_home()

    def tick(self, now):
        """Now and then: slide a page into place, and give an app a touch that's held still at the edge."""
        with self.lock:
            dt, self.ticked = now - self.ticked, now
            if self.note and now > self.note[1]:
                self.note = None
                self.version += 1
            if self.slide and not self.touches:
                self.slide *= float(np.exp(-GLIDE * dt))
                if abs(self.slide) < 0.004:
                    self.slide = 0.0
                self.version += 1
            if self.shade.panel:
                self.shade.tick(dt)
            elif self.mode == 'list' and abs(self.speed) > 20 and not self.touches:
                self.scroll_list(self.speed * dt)
                self.speed *= float(np.exp(-3 * dt))
            for pid, t in list(self.touches.items()):
                if self.mode == 'app' and t['edge'] and not t['claimed'] and not t['forwarded'] and now - t['t0'] > HOLD_BACK:
                    self._forward(pid, t)

    def hinted(self, img):
        """An app's picture with the sign of the gesture under way: an arrow at the side, a bar at the bottom."""
        hint, note = self.hint, self.note
        if note:
            img = np.ascontiguousarray(img).copy()
            h, w = img.shape[:2]
            size = w / 640
            (tw, th), _ = cv2.getTextSize(note[0], cv2.FONT_HERSHEY_SIMPLEX, size, 2)
            x0, y0 = (w - tw) // 2, int(0.88 * h)
            cv2.rectangle(img, (x0 - 14, y0 - th - 14), (x0 + tw + 14, y0 + 16), (30, 34, 44, 255), -1)
            cv2.putText(img, note[0], (x0, y0), cv2.FONT_HERSHEY_SIMPLEX, size, (255, 255, 255, 255), 2, cv2.LINE_AA)
        if hint is None:
            return img
        kind, x, y, far, counts = hint
        img = np.ascontiguousarray(img).copy()
        h, w = img.shape[:2]
        colour = (255, 255, 255, 255) if counts else (150, 150, 150, 255)
        u = min(w, h) / 100
        if kind == 'back':
            left = x < 0.5
            cx, cy = int(9 * far * u) if left else w - 1 - int(9 * far * u), int(y * h)
            cv2.circle(img, (cx, cy), int(8 * u), (30, 34, 44, 255), -1, cv2.LINE_AA)
            tip = np.array([[2, -4], [-2, 0], [2, 4]]) * u + (cx, cy)
            cv2.polylines(img, [tip.astype(np.int32)], False, colour, max(2, int(1.2 * u)), cv2.LINE_AA)
        else:
            cy, half = int((3 + 9 * far) * u if kind != 'home' else h - 1 - (3 + 9 * far) * u), int((12 + 8 * far) * u)
            for thick, c in ((int(4 * u), (30, 34, 44, 255)), (max(2, int(2 * u)), colour)):
                cv2.line(img, (w // 2 - half, cy), (w // 2 + half, cy), c, thick, cv2.LINE_AA)
        return img

    def _hit(self, items, x, y):
        W, H = device.current.px              # the real screen, pixels (the copy's coordinates)
        px, py = x * W, y * H
        for it in items:
            x0, y0, x1, y1 = it['box']
            if x0 <= px <= x1 and y0 <= py <= y1:
                return it
        mm, best = W / device.current.screen_mm[0], None
        for it in items:
            x0, y0, x1, y1 = it['box']
            away = float(np.hypot(max(x0 - px, 0, px - x1), max(y0 - py, 0, py - y1))) / mm
            if it['kind'] != 'package' and away < NEAR and (best is None or away < best[0]):
                best = away, it
        return best and best[1]

    def _open(self, it):
        pkg = it.get('package')
        if not pkg:
            self.log('home: tapped something with no app known for it')
            self.say('Nicht in VR / Not in VR')
            return
        self.log('home: opening %s (%s)' % (it['label'], pkg))
        if it.get('activity'):
            self.phone.wake_app(it['activity'])
        else:
            self.phone.start_app(pkg)
        self.say(applist.plain(it['label'])[:20] + ' ...')
        self._to_app()

    @staticmethod
    def _among(items, y):
        """Is this height between the items, where a tap has just missed one?"""
        H = device.current.px[1]
        return bool(items) and min(i['box'][1] for i in items) <= y * H <= max(i['box'][3] for i in items)

    def _tap(self, x, y):
        if self.mode == 'list':
            px, py = x * self.size[0], y * self.size[1] + self.scrolled
            for a, (x0, y0, x1, y1) in self.list[1]:
                if x0 <= px < x1 and y0 <= py < y1:
                    self._open(a)
            return
        if self.mode == 'folder':
            it = self._hit(self.folder.get('items', []), x, y)
            if it:
                self._open(it)
            elif not self._among(self.folder.get('items', []), y):      # beside the icons: outside the folder
                self.go_home()
            return
        it = self._hit(self.data['pages'][self.page]['items'], x, y)
        if it is None:
            return
        if it['kind'] == 'folder':
            self._show('folder', it)
        else:
            self._open(it)

    def touch(self, action, pid, x, y, p):
        """A touch on the shown picture. Returns True if it was used here, False if it goes to the app."""
        with self.lock:
            return self._touch(action, pid, x, y, p)

    def _touch(self, action, pid, x, y, p):
        now = time.monotonic()
        if action == 'down':
            edge = not self.shade.panel and (x < EDGE or x > 1 - EDGE or y > 1 - BOTTOM or y < TOP)
            self.touches[pid] = dict(start=(x, y), t0=now, edge=edge, held=[], forwarded=False, claimed=None, mode=self._where())
        t = self.touches.get(pid)
        if t is None:
            return self._where() != 'app'
        dx, dy = x - t['start'][0], y - t['start'][1]
        if t['mode'] != self._where():      # it opened or closed something: the rest of it is nothing new
            if action == 'up':
                del self.touches[pid]
            return True
        if t['edge'] and not t['forwarded'] and self._gesture(action, pid, t, x, y):
            return True
        if self.shade.panel:
            if action == 'up':
                del self.touches[pid]
            self.shade.touch(action, pid, x, y)
            return True
        if self.mode == 'list':
            h = self.size[1]
            if action == 'down':
                self.speed = 0.0
                t['moving'], t['y'], t['at'] = False, y, now
            elif t.get('moving') or abs(dy) > TAP[1] / 2:
                t['moving'] = True
                step, dt = (t['y'] - y) * h, max(now - t['at'], 1e-3)
                self.scroll_list(step)
                if step:
                    self.speed = 0.6 * self.speed + 0.4 * float(np.clip(step / dt, -4000, 4000))
                elif now - t['at'] > 0.08:
                    self.speed = 0.0
                t['y'], t['at'] = y, now
            if action == 'up':
                del self.touches[pid]
                if not t.get('moving') and abs(dx) < TAP[0]:
                    self._tap(*t['start'])
            return True
        if self.mode != 'app':
            pages = len(self.data['pages'])
            turning = self.mode == 'home' and pages > 1 and abs(dx) > TAP[0] and abs(dx) > abs(dy)
            if action == 'up':
                del self.touches[pid]
                if abs(dx) < TAP[0] and abs(dy) < TAP[1]:
                    self.slide = 0.0
                    self._tap(*t['start'])              # where it was aimed, not where it slid to
                elif self.mode == 'home' and -dy > 0.12 and -dy > abs(dx):
                    self.app_list()
                elif self.mode == 'home' and dy > 0.12 and dy > abs(dx):
                    self.open_panel('notices' if t['start'][0] < 0.5 else 'controls')
                elif turning and abs(dx) > 0.2:
                    way = 1 if dx < 0 else -1
                    self.page = (self.page + way) % pages
                    self.slide += way                   # the new page goes on from where it was pushed to
                    self.version += 1
            elif turning:
                self.slide = float(np.clip(dx, -0.99, 0.99))
                self.version += 1
            return True
        # an app is open
        if t['edge'] and not t['forwarded']:
            t['held'].append((action, x, y, p))
            if now - t['t0'] < HOLD_BACK and action != 'up':
                return True                             # still deciding
            self._forward(pid, t)
            if action == 'up':
                del self.touches[pid]
            return True
        if action == 'up':
            del self.touches[pid]
        return False

    def _gesture(self, action, pid, t, x, y):
        """Home (up from the bottom edge), back (in from a side edge), and what's pulled down from the top. True if this touch is one."""
        sx, sy = t['start']
        up, across = sy - y, x - sx if sx < 0.5 else sx - x
        # on the home screen itself a swipe from the side turns the page
        side = (sx < EDGE or sx > 1 - EDGE) and self.mode != 'home'
        if t['claimed'] is None:
            if sy > 1 - BOTTOM and up > CLAIM and up > abs(x - sx):
                t['claimed'] = 'home'
            elif sy < TOP and -up > CLAIM and -up > abs(x - sx):
                t['claimed'] = 'notices' if sx < 0.5 else 'controls'
            elif side and across > (SHORT if action == 'up' else CLAIM) and across > abs(y - sy):
                t['claimed'] = 'back'
        if not t['claimed']:
            return False
        gone = {'home': up, 'back': across}.get(t['claimed'], -up)
        t['most'] = max(t.get('most', 0.0), gone)
        far = min(1.0, max(0.0, gone / SWIPE))
        counts = far >= 1 or t['claimed'] == 'back' and gone >= max(SHORT, 0.9 * t['most'])
        self.hint = (t['claimed'], sx, y, far, counts)
        self.version += 1
        if action == 'up':
            del self.touches[pid]
            self.hint = None
            if counts:
                if t['claimed'] in ('notices', 'controls'):
                    self.open_panel(t['claimed'])
                elif t['claimed'] == 'back' and self.mode == 'app':
                    self.phone.key(4)                   # BACK
                else:
                    if self.mode == 'home':
                        self.app_list()
                    elif self.mode == 'app' and gone > FAR_UP:
                        if device.current.plain:        # no launcher there that could show the open apps
                            self.app_list()
                        else:
                            self.phone.key(187)         # APP_SWITCH: the open apps
                    else:
                        self.go_home()
        return True

    def _forward(self, pid, t):
        """Not a gesture: let the app have it."""
        for a, x, y, p in t['held']:
            self.phone.touch({'down': video.DOWN, 'move': video.MOVE, 'up': video.UP}[a], pid, x, y, p)
        t['forwarded'], t['held'] = True, []
