"""The home screen Real Phone VR shows in VR: a copy of the phone's real one (homecap.py), with our
own list of all apps (panels.py), open apps (looks.py) and pull-down (shade.py), as only the real
display has those.

Tap an app and it opens on the hidden display; tap a folder and it opens. The gestures:
  up on the home screen                   all apps
  down on it, or from the top of an app   on the left what's playing and the notifications,
                                          on the right the switches
  up from the bottom edge                 home; stop and hold there: the open apps
  in from a side edge                     back
They happen on letting go, once the sign that follows the finger has turned white; moving back calls
them off. While an app is open every other touch goes to it. Android's own launcher, which lies under
the apps there, is never shown.
"""
import json
import queue
import re
import threading
import time
from pathlib import Path

import cv2
import numpy as np

from phonevr.phone import applist, device, video
from phonevr.screen import looks, panels, shade

DIR = Path.home() / '.local/share/phone-screen/home'
EDGE = 0.05                 # side edge zones for the gestures, as a fraction
SWIPE = 0.08                # how far a gesture must go
TOP = 0.05                  # the zone the notifications and switches are pulled down from
BOTTOM = 0.10               # the bottom zone is deeper: the phone's own bar lies in the last 5%
CLAIM = 0.02                # this far the gesture's way, and it is one, however slow the rest
SHORT = 0.015               # Android takes a slow swipe from the side away from us after a millimetre or so:
                            # one that ends this far in, without having turned round, still counts
HOLD_BACK = 0.25            # an edge touch that hasn't set out as a gesture by now is a touch
PAUSE = 0.35                # s: a finger that stops this long after swiping up wants the open apps
STILL = 0.004               # a finger that moves less than this has stopped
TAP = 0.06, 0.04            # a touch that moves no more than this (across, up or down) is a tap
NEAR = 3.0                  # mm: a tap this close beside an icon is meant for it
GLIDE = 14.0                # 1/s: how quickly a page slides into place
LISTS = 'apps', 'recents'   # our own screens that scroll


class Home:
    def __init__(self, phone, size=(404, 900), log=print, link=None):
        self.phone, self.size, self.log = phone, size, log
        try:
            self.data = json.loads((DIR / 'home.json').read_text())
        except OSError:     # no copy made yet (homecap.py): a plain screen
            self.data = {'pages': [{'image': None, 'items': []}]}
        self.images = {}
        self.page = 0
        self.folder = None          # the open folder's item
        self.fpage = 0              # and its page
        self.mode = 'home'          # 'home', 'folder', 'apps', 'recents' or 'app'
        self.under = 'home'         # what to show until the app is there
        self.up = False             # there's an app on its display, not just Android's launcher
        self.current = None         # the open app
        self.scroll = self.speed = 0.0      # of the list that's shown, px and px/s
        self.version = 0            # changes whenever the picture to show changes
        self.touches = {}           # pointer -> dict(start, t0, held...)
        self.opened = 0.0
        self.slide = 0.0            # how far the page is pushed aside, in pages (right is +)
        self.lifted = None          # (index, px): a card of the open apps being pushed up
        self.ticked = time.monotonic()
        self.hint = None            # the gesture under way: ('back', 'home', 'notices' or 'controls', x, y, how far 0-1, does letting go do it)
        self.note = None            # (text, until when): said on the screen for a moment
        self.shown_no = 0           # the app pictures there were when the last app was opened
        self.tasks = []             # the open apps: [(task id, package)]
        wall = looks.backdrop(DIR / (self.data['pages'][0]['image'] or 'none'))
        self.cards = looks.Recents(size, wall)
        self.shots = {}             # package -> a small picture of it as it was left
        self.apps, self.icons, self.names, self.grid, self.asleep = [], panels.Icons([]), {}, None, {}
        self.jobs = queue.Queue()   # what needs the phone's answer, done in its own thread
        self.shell = None
        self.lock = threading.RLock()       # fingers and the controller come from different threads
        self._use_apps()
        self.shade = shade.Shade(lambda: self.icons, lambda: self.names, self._from_shade, self.close_panel,
                                 self._changed, log, link=link, wall=wall)
        threading.Thread(target=self._work, daemon=True).start()
        self.jobs.put(self._renew_apps)

    def _changed(self):
        self.version += 1

    # ---- the phone's answers

    def _work(self):
        while True:
            job = self.jobs.get()
            try:
                job()
            except Exception as e:
                self.log('home: %s' % e)

    def _ask(self, cmd):
        if self.shell is None:
            self.shell = video.Shell()
        return self.shell.run(cmd) or ''

    def _renew_apps(self):
        if applist.old():
            applist.fetch()
            self._use_apps()
            self.log('home: %d apps in the list' % len(self.apps))
            self.version += 1

    def _use_apps(self):
        """The app list, and with it the right app behind each name on the home screen's copy."""
        apps = applist.load()
        if not apps:
            return
        known = {i['package']: i['label'] for p in self.data['pages'] for it in p['items']
                 for i in [it] + [i for f in self._pages(it) for i in f['items']] if i['kind'] == 'app' and i.get('package')}
        asleep = applist.asleep()
        apps = applist.with_sleepers(apps, asleep, known)
        icons, names = panels.Icons(apps), {}
        for pkg, label, _ in apps:
            names.setdefault(pkg, label)
        icons.names = names
        grid = panels.AppGrid(apps, icons, self.size)
        by_name = {}
        for pkg, label, _ in apps:
            by_name.setdefault(applist.key(label), []).append(pkg)

        def right(items):
            for it in items:
                pkgs = by_name.get(applist.key(it['label'])) if it['kind'] == 'app' else None
                if pkgs and it.get('package') not in pkgs:
                    it['package'] = pkgs[0]
                elif not pkgs and it['kind'] == 'app' and it.get('package') not in names:
                    it['package'] = None
        for p in self.data['pages']:
            right(p['items'])
            for it in p['items']:
                for f in self._pages(it):
                    right(f['items'])
        self.apps, self.icons, self.names, self.grid, self.asleep = apps, icons, names, grid, asleep

    def _look_tasks(self):
        self.tasks = panels.read_tasks(self._ask(panels.TASKS))
        self.version += 1

    def _settings(self, page):
        """A page of the phone's settings, on the hidden display."""
        found = re.findall(r'^Display #([1-9]\d*)', self._ask(panels.TASKS), re.M)
        if found:
            self._ask('am start --display %s -a android.settings.%s' % (found[-1], page))

    def _close(self, tasks):
        for tid, pkg in tasks:
            self._ask('am stack remove %d' % tid)
            self.log('home: closed %s' % pkg)
        self._look_tasks()

    # ---- the pull-down (shade.py)

    def open_panel(self, panel):
        self.hint, self.slide = None, 0.0
        self.shade.show(panel)
        self.version += 1

    def close_panel(self):
        self.shade.show(None)
        self.version += 1

    def _from_shade(self, kind, what):
        """Something on it was tapped that opens an app, or a page of the settings."""
        if kind == 'settings':
            self._leave_app()
            self.jobs.put(lambda: self._settings(what))
            self._to_app('com.android.settings')
        elif what in self.names:
            self._open(what)
        else:
            self.say('Not in VR')           # Android's own, mostly

    def _where(self):
        return self.shade.panel or self.mode

    # ---- the picture

    @staticmethod
    def _pages(it):
        """A folder's pages (older copies have only the first)."""
        if it['kind'] != 'folder':
            return []
        return it.get('pages') or [dict(image=it.get('image'), items=it.get('items', []))]

    def image(self):
        if self.shade.panel:
            return self.shade.image()
        if self.under == 'apps' and self.grid:
            return self.grid.picture(self.scroll)
        if self.under == 'recents':
            return self.cards.picture(self.tasks, self.icons, self.shots, self.scroll, self.lifted)
        turning = self.slide and self.mode in ('home', 'folder')
        if not turning:
            return self._image()
        w = self.size[0]
        other = self._image(1 if self.slide < 0 else -1)
        pair = [self._image(), other] if self.slide < 0 else [other, self._image()]
        at = int(-self.slide * w) if self.slide < 0 else int((1 - self.slide) * w)
        return np.hstack(pair)[:, at:at + w]

    def _image(self, on=0):
        """The page shown, or the one so many further on."""
        if self.under == 'folder':
            pages, at = self._pages(self.folder), self.fpage
        else:
            pages, at = self.data['pages'], self.page
        name = pages[(at + on) % len(pages)]['image']
        img = self.images.get(name)
        if img is None:
            bgr = cv2.imread(str(DIR / name)) if name else None
            if bgr is None:
                img = np.full((self.size[1], self.size[0], 4), (24, 28, 36, 255), np.uint8)
            else:
                img = cv2.cvtColor(cv2.resize(bgr, self.size, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGBA)
            self.images[name] = img
        return img

    def _leave_app(self):
        """A last look at the open app, for its card."""
        if self.mode == 'app' and self.up and self.current and self.phone.frame:
            try:
                self.shots[self.current] = panels.shrink(self.phone.frame)
            except Exception:
                pass

    def _show(self, mode, folder=None):
        if self.shade.panel:
            self.shade.show(None)
        if mode != 'app':
            self._leave_app()
            self.under, self.folder, self.fpage, self.scroll = mode, folder, 0, 0.0
        self.mode = mode
        self.slide, self.speed, self.hint, self.lifted = 0.0, 0.0, None, None
        self.version += 1

    def go_home(self):
        self._show('home')

    def _show_apps(self):
        if self.grid:
            self._show('apps')
        else:
            self.say('Apps ...')            # not fetched yet

    def _show_recents(self):
        self._show('recents')
        self.jobs.put(self._look_tasks)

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

    def _to_app(self, pkg):
        self.up, self.current = False, pkg
        self.opened, self.shown_no = time.monotonic(), getattr(self.phone, 'frame_no', 0)
        self._show('app')

    def _most(self):
        """How far the list that's shown can scroll."""
        if self.mode == 'apps':
            return self.grid.most if self.grid else 0
        if self.mode == 'recents':
            return looks.recents_most(self.tasks, self.size)
        return 0

    def _scroll_to(self, s):
        s = min(max(s, 0.0), self._most())
        if s != self.scroll:
            self.scroll = s
            self.version += 1

    def wheel(self, dx, dy):
        """The controller's stick. False: it's for the open app."""
        with self.lock:
            if self.shade.panel:
                self.shade.scroll(-dy * 90)
            elif self.mode == 'app':
                return False
            elif self.mode == 'recents':
                self._scroll_to(self.scroll + (dy - dx) * 60)
            elif self.mode == 'apps':
                self._scroll_to(self.scroll - dy * 60)
            return True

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
        """For each of the headset's pictures: pages slide into place, lists glide on, a held swipe is
        noticed, and an app gets a touch that's held still at the edge."""
        with self.lock:
            dt, self.ticked = min(now - self.ticked, 0.05), now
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
            elif self.mode in LISTS and abs(self.speed) > 20 and not self.touches:
                self._scroll_to(self.scroll + self.speed * dt)
                self.speed *= 0.05 ** dt
                if self.scroll in (0.0, self._most()):
                    self.speed = 0.0
            for pid, t in list(self.touches.items()):
                if t['claimed'] == 'home' and t.get('counts') and now - t['moved'] > PAUSE and t['mode'] == self._where():
                    t['mode'] = None                # it has done its work: the rest of it does nothing
                    self._show_recents()
                elif self.mode == 'app' and t['edge'] and not t['claimed'] and not t['forwarded'] and now - t['t0'] > HOLD_BACK:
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

    def _open(self, pkg):
        if not pkg:
            self.log('home: tapped something with no app known for it')
            self.say('Not in VR')
            return
        self.log('home: opening %s' % pkg)
        self._leave_app()
        if pkg in self.asleep:
            self.phone.wake_app(self.asleep[pkg])
        else:
            self.phone.start_app(pkg)
        self.say(applist.plain(self.names.get(pkg, 'App'))[:20] + ' ...')
        self._to_app(pkg)

    @staticmethod
    def _among(items, y):
        """Is this height between the items, where a tap has just missed one?"""
        H = device.current.px[1]
        return bool(items) and min(i['box'][1] for i in items) <= y * H <= max(i['box'][3] for i in items)

    # ---- the touches

    def _tap(self, x, y):
        px, py = x * self.size[0], y * self.size[1]
        if self.mode == 'apps':
            app = self.grid and self.grid.hit(px, py, self.scroll)
            if app:
                self._open(app[0])
        elif self.mode == 'recents':
            hit = looks.recents_hit(self.tasks, px, py, self.size, self.scroll)
            if hit and hit[0] == 'open':
                self._open(self.tasks[hit[1]][1])
            elif hit:
                self._discard(None)
            else:
                self.go_home()
        elif self.mode == 'folder':
            items = self._pages(self.folder)[self.fpage]['items']
            it = self._hit(items, x, y)
            if it:
                self._open(it.get('package'))
            elif not self._among(items, y):         # beside the icons: outside the folder
                self.go_home()
        else:
            it = self._hit(self.data['pages'][self.page]['items'], x, y)
            if it and it['kind'] == 'folder':
                self._show('folder', it)
            elif it:
                self._open(it.get('package'))

    def _discard(self, i):
        gone = list(self.tasks) if i is None else [self.tasks[i]]
        self.tasks = [t for t in self.tasks if t not in gone]
        self.lifted = None
        self._scroll_to(self.scroll)
        self.version += 1
        self.jobs.put(lambda: self._close(gone))

    def touch(self, action, pid, x, y, p):
        """A touch on the shown picture. Returns True if it was used here, False if it goes to the app."""
        with self.lock:
            try:
                return self._touch(action, pid, x, y, p)
            finally:
                if action == 'up':
                    self.touches.pop(pid, None)

    def _touch(self, action, pid, x, y, p):
        now = time.monotonic()
        if action == 'down':
            # our lists reach nearly to the bottom, where only the phone's own bar is spared
            bottom = 0.05 if self.mode in LISTS else BOTTOM
            edge = not self.shade.panel and (x < EDGE or x > 1 - EDGE or y > 1 - bottom or y < TOP)
            self.touches[pid] = dict(start=(x, y), last=(x, y, now), t0=now, moved=now, edge=edge, bottom=bottom, held=[],
                                     forwarded=False, claimed=None, mode=self._where(), scroll=self.scroll, way=None)
            if self.mode in LISTS:
                self.speed = 0.0
        t = self.touches.get(pid)
        if t is None:
            return self._where() != 'app'
        if t['mode'] != self._where():      # it opened or closed something: the rest of it is nothing new
            return True
        if abs(x - t['last'][0]) + abs(y - t['last'][1]) > STILL:
            t['moved'] = now
        try:
            if t['edge'] and not t['forwarded'] and self._gesture(action, t, x, y):
                return True
            if self.shade.panel:
                self.shade.touch(action, pid, x, y)
                return True
            if self.mode in LISTS:
                self._list_touch(action, t, x, y, now)
                return True
            if self.mode != 'app':
                self._page_touch(action, t, x, y)
                return True
            if t['edge'] and not t['forwarded']:
                t['held'].append((action, x, y, p))
                if now - t['t0'] < HOLD_BACK and action != 'up':
                    return True                             # still deciding
                self._forward(pid, t)
                return True
            return False
        finally:
            if abs(x - t['last'][0]) + abs(y - t['last'][1]) > STILL or now - t['last'][2] > 0.05:
                t['last'] = (x, y, now)

    def _page_touch(self, action, t, x, y):
        """On the home screen or in a folder: taps, and turning the pages."""
        dx, dy = x - t['start'][0], y - t['start'][1]
        if self.mode == 'folder':
            last = len(self._pages(self.folder)) - 1
            more = self.fpage < last if dx < 0 else self.fpage > 0
        else:
            more = len(self.data['pages']) > 1
        turning = more and abs(dx) > TAP[0] and abs(dx) > abs(dy)
        if action != 'up':
            if turning or self.slide:
                self.slide = float(np.clip(dx, -0.99, 0.99)) if turning else 0.0
                self.version += 1
            return
        if abs(dx) < TAP[0] and abs(dy) < TAP[1]:
            self.slide = 0.0
            self._tap(*t['start'])                  # where it was aimed, not where it slid to
        elif turning and abs(dx) > 0.2:
            way = 1 if dx < 0 else -1
            if self.mode == 'folder':
                self.fpage += way
            else:
                self.page = (self.page + way) % len(self.data['pages'])
            self.slide = float(np.clip(dx, -0.99, 0.99)) + way      # the new page goes on from where it was pushed to
            self.version += 1
        elif abs(dy) > SWIPE and abs(dy) > abs(dx):
            if self.mode == 'folder':
                self.go_home()
            elif dy < 0:
                self._show_apps()
            else:
                self.open_panel('notices' if t['start'][0] < 0.5 else 'controls')

    def _list_touch(self, action, t, x, y, now):
        """On the list of all apps (up and down, or by the letters at the side) or the open apps (sideways;
        up pushes one away)."""
        W, H = self.size
        sx, sy = t['start']
        dx, dy = (x - sx) * W, (y - sy) * H
        apps = self.mode == 'apps'
        if t['way'] is None:
            if apps and self.grid.on_rail(sx * W) and sy * H > self.grid.TOP:
                t['way'] = 'rail'
            elif max(abs(dx), abs(dy)) > 0.03 * W:
                t['way'] = 'side' if abs(dx) > abs(dy) else 'list'
        way, step = t['way'], max(now - t['last'][2], 1e-3)
        if action != 'up':
            along = None
            if way == 'rail':
                self._scroll_to(self.grid.rail_scroll(y * H))
            elif apps and way == 'list':
                self._scroll_to(t['scroll'] - dy)
                along = -(y - t['last'][1]) * H
            elif not apps and way == 'side':
                self._scroll_to(t['scroll'] + dx)
                along = (x - t['last'][0]) * W
            elif not apps and way == 'list':
                hit = looks.recents_hit(self.tasks, sx * W, sy * H, self.size, t['scroll'])
                if hit and hit[0] == 'open':
                    self.lifted = hit[1], dy
                    self.version += 1
            if along is not None and step > 0.004 and along:
                self.speed = 0.6 * self.speed + 0.4 * float(np.clip(along / step, -4000, 4000))
            return
        if way is None:
            self.speed = 0.0
            self._tap(sx, sy)
            return
        if way == 'rail' or now - t['moved'] > 0.1:
            self.speed = 0.0                        # it stopped before it left: no glide
        if self.lifted:
            i, far = self.lifted
            if far < -0.12 * H and i < len(self.tasks):
                self._discard(i)
            else:
                self.lifted = None
                self.version += 1
        elif apps and way == 'list' and dy > SWIPE * H and t['scroll'] <= 0:
            self.go_home()                          # pulled down from the top of the list

    def _gesture(self, action, t, x, y):
        """Home (up from the bottom edge), back (in from a side edge), and what's pulled down from the top. True if this touch is one."""
        sx, sy = t['start']
        up, across = sy - y, x - sx if sx < 0.5 else sx - x
        # on the home screen itself a swipe from the side turns the page; the open apps move sideways too
        side = (sx < EDGE or sx > 1 - EDGE) and self.mode not in ('home', 'recents')
        if t['claimed'] is None:
            if sy > 1 - t['bottom'] and up > CLAIM and up > abs(x - sx):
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
        counts = t['counts'] = far >= 1 or t['claimed'] == 'back' and gone >= max(SHORT, 0.9 * t['most'])
        self.hint = (t['claimed'], sx, y, far, counts)
        self.version += 1
        if action == 'up':
            self.hint = None
            if counts:
                if t['claimed'] in ('notices', 'controls'):
                    self.open_panel(t['claimed'])
                elif t['claimed'] == 'back' and self.mode == 'app':
                    self.phone.key(4)               # BACK
                elif self.mode == 'home':
                    self._show_apps()
                else:
                    self.go_home()
        return True

    def _forward(self, pid, t):
        """Not a gesture: let the app have it."""
        for a, x, y, p in t['held']:
            self.phone.touch({'down': video.DOWN, 'move': video.MOVE, 'up': video.UP}[a], pid, x, y, p)
        t['forwarded'], t['held'] = True, []
