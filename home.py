"""The home screen Real Phone VR shows in VR: a copy of the phone's real one (homecap.py), and our
own all-apps list (panels.py), open apps and pull-down (looks.py), as only the real display has those.

Tap an app and it opens on the hidden display; tap a folder and it opens. The gestures:
  up on the home screen                   all apps
  down on it, or from the top of an app   what's playing, and the notifications
  up from the bottom edge                 home; stop and hold there: the open apps
  in from a side edge                     back
While an app is open every other touch goes to it.
"""
import json
import queue
import re
import threading
import time
from pathlib import Path

import cv2
import numpy as np

import applist
import device
import looks
import panels
import video

DIR = Path.home() / '.local/share/phone-screen/home'
EDGE = 0.04                 # side edge zones for the gestures, as a fraction
SWIPE = 0.08                # how far a gesture must go
BOTTOM = 0.10               # the bottom zone is deeper: the phone's own bar lies in the last 5%
TOP = 0.05
HOLD_BACK = 0.25            # an edge touch that hasn't become a gesture by now is a touch
PAUSE = 0.35                # s: a finger that stops this long after swiping up wants the open apps
STILL = 0.03                # a touch that moves less is a tap


class Home:
    def __init__(self, phone, size=(404, 900), log=print, link=None):
        self.phone, self.size, self.log = phone, size, log
        self.link = link            # the phone app (phonelink.py), for the flashlight
        try:
            self.data = json.loads((DIR / 'home.json').read_text())
        except OSError:     # no copy made yet (homecap.py): a plain screen
            self.data = {'pages': [{'image': None, 'items': []}]}
        self.images = {}
        self.page = 0
        self.folder = None          # the open folder's item
        self.fpage = 0              # and its page
        self.mode = 'home'          # 'home', 'folder', 'apps', 'recents', 'shade' or 'app'
        self.under = 'home'         # what the pull-down was pulled over
        self.version = 0            # changes whenever the picture to show changes
        self.touches = {}           # pointer -> dict(start, last, t0, held...)
        self.opened = 0.0
        self.current = None         # the open app
        self.scroll = self.speed = 0.0      # of the list that's shown, px and px/s
        self.ticked = time.monotonic()
        self.slide = None           # (index, px): a card of the open apps being pushed up
        self.tasks, self.state = [], {}
        self.strip, self.spots = None, []       # the pull-down's picture, and what's where on it
        self.wall = looks.backdrop(DIR / (self.data['pages'][0]['image'] or 'none'))
        self.cards = looks.Recents(size, self.wall)
        self.tools = False          # applist.jar is on the phone
        self.shots = {}             # package -> a small picture of it as it was left
        self.apps, self.icons, self.names, self.grid = [], panels.Icons([]), {}, None
        self.jobs = queue.Queue()   # what needs the phone's answer, done in its own thread
        self.shell = None
        self._use_apps()
        threading.Thread(target=self._work, daemon=True).start()
        self.jobs.put(self._renew_apps)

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
        icons, names = panels.Icons(apps), {}
        for pkg, label, _ in apps:
            names.setdefault(pkg, label)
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
        self.apps, self.icons, self.names, self.grid = apps, icons, names, grid

    def _look_shade(self):
        """Quick things first: what's playing takes the phone over a second to say."""
        old = self.state.get('media')
        self.state = dict(panels.read_state(self._ask(panels.STATE)), notes=panels.read_notes(self._ask(panels.NOTES)), media=old)
        self._draw_shade()
        self._look_media()

    def _look_media(self):
        if not self.tools:
            video.adb('push', str(applist.JAR), '/data/local/tmp/ps-tools.jar', timeout=20)
        out = self._ask(panels.PLAYING)
        self.tools = 'done' in out
        if self.tools:
            self.state['media'] = looks.parse_media(out)
            self._draw_shade()

    def _draw_shade(self):
        self.state['torch'] = getattr(self.link, 'torch', None)
        self.strip, self.spots = looks.shade(self.state, self.icons, self.names, self.size, self.wall)
        self.version += 1

    def _look_tasks(self):
        self.tasks = panels.read_tasks(self._ask(panels.TASKS))
        self.version += 1

    def _media_key(self, key):
        self._ask('cmd media_session dispatch ' + key)
        if key == 'play-pause' and self.state.get('media'):
            self.state['media']['playing'] = not self.state['media']['playing']
            self._draw_shade()              # at once; then what it really did
        time.sleep(0.4)
        self._look_media()

    def _settings(self, page):
        """A page of the phone's settings, on the hidden display."""
        found = re.findall(r'^Display #([1-9]\d*)', self._ask(panels.TASKS), re.M)
        if found:
            self._ask('am start --display %s -a android.settings.%s' % (found[-1], page))

    def _torch(self):
        want = not self.link.torch
        self.link.send('torch %d' % want)
        for _ in range(20):                 # the phone says when it has changed
            time.sleep(0.05)
            if self.link.torch == want:
                break
        self._draw_shade()

    def _saver(self):
        self._ask('cmd power set-mode %d' % (not self.state.get('saver')))
        self._look_shade()

    def _close(self, tasks):
        for tid, pkg in tasks:
            self._ask('am stack remove %d' % tid)
            self.log('home: closed %s' % pkg)
        self._look_tasks()

    # ---- the picture

    @staticmethod
    def _pages(it):
        """A folder's pages (older copies have only the first)."""
        if it['kind'] != 'folder':
            return []
        return it.get('pages') or [dict(image=it.get('image'), items=it.get('items', []))]

    def image(self):
        if self.mode == 'apps' and self.grid:
            return self.grid.picture(self.scroll)
        if self.mode == 'recents':
            return self.cards.picture(self.tasks, self.icons, self.shots, self.scroll, self.slide)
        if self.mode == 'shade':
            out = np.empty((self.size[1], self.size[0], 4), np.uint8)
            out[:] = (29, 24, 47, 255)
            if self.strip is not None:
                part = self.strip[int(self.scroll):int(self.scroll) + self.size[1]]
                out[:len(part)] = part
            return out
        name = self._pages(self.folder)[self.fpage]['image'] if self.mode == 'folder' else self.data['pages'][self.page]['image']
        img = self.images.get(name)
        if img is None:
            bgr = cv2.imread(str(DIR / name)) if name else None
            if bgr is None:
                img = np.full((self.size[1], self.size[0], 4), (24, 28, 36, 255), np.uint8)
            else:
                img = cv2.cvtColor(cv2.resize(bgr, self.size, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGBA)
            self.images[name] = img
        return img

    def _show(self, mode, folder=None):
        if self.mode == 'app' and mode != 'app' and self.current and self.phone.frame:
            try:
                self.shots[self.current] = panels.shrink(self.phone.frame)
            except Exception:
                pass
        self.mode, self.folder, self.fpage = mode, folder, 0
        self.scroll, self.speed, self.slide = 0.0, 0.0, None
        self.version += 1

    def go_home(self):
        self._show('home')

    def _show_shade(self):
        self.under = 'app' if self.mode == 'app' else 'home'
        self._show('shade')             # as it was last time, until the phone has answered
        self.jobs.put(self._look_shade)

    def _show_recents(self):
        self._show('recents')
        self.jobs.put(self._look_tasks)

    def _most(self):
        """How far the list that's shown can scroll."""
        if self.mode == 'apps':
            return self.grid.most if self.grid else 0
        if self.mode == 'recents':
            return looks.recents_most(self.tasks, self.size)
        if self.mode == 'shade':
            return max(0, len(self.strip) - self.size[1]) if self.strip is not None else 0
        return 0

    def _scroll_to(self, s):
        s = min(max(s, 0.0), self._most())
        if s != self.scroll:
            self.scroll = s
            self.version += 1

    def tick(self):
        """Called for each of the headset's pictures: lists glide on, and a held swipe is noticed."""
        now = time.monotonic()
        dt, self.ticked = min(now - self.ticked, 0.05), now
        if abs(self.speed) > 20 and not self.touches:
            self._scroll_to(self.scroll + self.speed * dt)
            self.speed *= 0.05 ** dt
            if self.scroll in (0.0, self._most()):
                self.speed = 0.0
        for t in list(self.touches.values()):
            if t.get('up') and not t.get('used') and now - t['moved'] > PAUSE:
                t['used'] = True
                self._show_recents()

    # ---- the touches

    def _hit(self, items, x, y):
        W, H = device.current.px              # the real screen, pixels (the copy's coordinates)
        px, py = x * W, y * H
        for it in items:
            x0, y0, x1, y1 = it['box']
            if x0 <= px <= x1 and y0 <= py <= y1:
                return it
        return None

    def _open(self, pkg):
        if not pkg:
            return
        self.log('home: opening %s' % pkg)
        self.phone.start_app(pkg)
        self.opened = time.monotonic()
        self._show('app')
        self.current = pkg

    def _tap(self, x, y):
        px, py = x * self.size[0], y * self.size[1]
        if self.mode == 'folder':
            it = self._hit(self._pages(self.folder)[self.fpage]['items'], x, y)
            if it and it.get('package'):
                self._open(it['package'])
            elif not it:
                self.go_home()
        elif self.mode == 'apps':
            app = self.grid and self.grid.hit(px, py, self.scroll)
            if app:
                self._open(app[0])
        elif self.mode == 'recents':
            hit = looks.recents_hit(self.tasks, px, py, self.size, self.scroll)
            if not hit:
                return
            if hit[0] == 'open':
                self._open(self.tasks[hit[1]][1])
            else:
                self._discard(None if hit[0] == 'all' else hit[1])
        elif self.mode == 'shade':
            hit = looks.hit(self.spots, px, py + self.scroll)
            if hit and hit[0] == 'open':
                self._open(hit[1])
            elif hit and hit[0] == 'key':
                self.jobs.put(lambda: self._media_key(hit[1]))
            elif hit and hit[0] == 'torch':
                self.jobs.put(self._torch)
            elif hit and hit[0] == 'saver':
                self.jobs.put(self._saver)
            elif hit and hit[0] == 'settings':
                self.jobs.put(lambda: self._settings(hit[1]))
                self.opened = time.monotonic()
                self._show('app')
                self.current = 'com.android.settings'
        else:
            it = self._hit(self.data['pages'][self.page]['items'], x, y)
            if it and it['kind'] == 'folder':
                self._show('folder', it)
            elif it:
                self._open(it.get('package'))

    def _discard(self, i):
        gone = self.tasks if i is None else [self.tasks[i]]
        self.tasks = [t for t in self.tasks if t not in gone]
        self.slide = None
        self._scroll_to(self.scroll)
        self.version += 1
        self.jobs.put(lambda: self._close(gone))

    def _drag(self, t, x, y, now):
        """A finger moving over one of our lists."""
        W, H = self.size
        dx, dy = (x - t['start'][0]) * W, (y - t['start'][1]) * H
        if t.get('way') is None:
            if self.mode == 'apps' and self.grid and self.grid.on_rail(t['start'][0] * W) and t['start'][1] * H > self.grid.TOP:
                t['way'] = 'rail'
            elif max(abs(dx), abs(dy)) > STILL * W:
                t['way'] = 'side' if abs(dx) > abs(dy) else 'list'
        if self.mode == 'recents':          # sideways through the cards; up pushes one away
            if t.get('way') == 'side':
                self._scroll_to(t['scroll'] + dx)
                step = max(now - t['last'][2], 1e-3)
                if step > 0.004:
                    self.speed = 0.6 * self.speed + 0.4 * (x - t['last'][0]) * W / step
            elif t.get('way') == 'list':
                hit = looks.recents_hit(self.tasks, t['start'][0] * W, t['start'][1] * H, self.size, t['scroll'])
                if hit and hit[0] == 'open':
                    self.slide = (hit[1], dy)
                    self.version += 1
        elif t.get('way') == 'rail':
            self._scroll_to(self.grid.rail_scroll(y * H))
        elif t.get('way') == 'list':
            self._scroll_to(t['scroll'] - dy)
            step = max(now - t['last'][2], 1e-3)
            if step > 0.004:
                self.speed = 0.6 * self.speed + 0.4 * -(y - t['last'][1]) * H / step

    def _lift(self, t, x, y, now):
        """A finger leaving one of our own screens."""
        dx, dy = x - t['start'][0], y - t['start'][1]
        sx, sy = t['start']
        if t.get('way') == 'rail':
            self.speed = 0.0
            return
        if abs(dx) < STILL and abs(dy) < STILL:
            self.speed = 0.0
            self._tap(x, y)
            return
        if now - t['moved'] > 0.1:
            self.speed = 0.0                                # it stopped before it left: no glide
        side = abs(dx) > abs(dy)
        if self.mode == 'recents' and self.slide:
            i, far = self.slide
            if far < -0.12 * self.size[1]:
                self._discard(i)
            else:
                self.slide = None
                self.version += 1
        elif self.mode in ('apps', 'shade') and side and (sx < EDGE and dx > SWIPE or sx > 1 - EDGE and -dx > SWIPE):
            self._leave()
        elif self.mode == 'home':
            if side and abs(dx) > 0.2 and len(self.data['pages']) > 1:
                self.page = (self.page + (1 if dx < 0 else -1)) % len(self.data['pages'])
                self.version += 1
            elif not side and dy < -SWIPE and self.grid:
                self._show('apps')
            elif not side and dy > SWIPE:
                self._show_shade()
        elif self.mode == 'folder':
            pages = len(self._pages(self.folder))
            if side and abs(dx) > 0.15:
                self.fpage = min(max(self.fpage + (1 if dx < 0 else -1), 0), pages - 1)
                self.version += 1
            elif not side and abs(dy) > SWIPE:
                self.go_home()
        elif self.mode == 'apps' and dy > SWIPE and t['scroll'] <= 0:
            self.go_home()                                  # pulled down from the top of the list
        elif self.mode == 'shade' and dy < -SWIPE and t['scroll'] >= self._most():
            self._leave()                                   # pushed back up

    def _leave(self):
        if self.mode == 'shade' and self.under == 'app':
            self._show('app')
        else:
            self.go_home()

    def touch(self, action, pid, x, y, p):
        """A touch on the real screen. Returns True if it was used here, False if it goes to the app."""
        now = time.monotonic()
        if action == 'down':
            edge = x < EDGE or x > 1 - EDGE or y > 1 - BOTTOM or y < TOP
            self.speed = 0.0
            self.touches[pid] = dict(start=(x, y), last=(x, y, now), t0=now, moved=now, edge=edge, held=[],
                                     forwarded=False, scroll=self.scroll, ours=self.mode != 'app')
        t = self.touches.get(pid)
        if t is None:
            return self.mode != 'app'
        dx, dy = x - t['start'][0], y - t['start'][1]
        if abs(x - t['last'][0]) + abs(y - t['last'][1]) > 0.004:
            t['moved'] = now
        try:
            if t.get('used'):                               # it has done its work: the rest of it does nothing
                return True
            if t['ours'] or t.get('up'):
                # up from the bottom edge: home, or the open apps if it stops there
                bottom = t['start'][1] > 1 - (BOTTOM if t.get('up') or self.mode == 'home' else TOP)
                if bottom and -dy > SWIPE and abs(dy) > abs(dx):
                    t['up'] = True
                    if action == 'up':
                        if self.mode == 'home':
                            self._show('apps' if self.grid else 'home')
                        else:
                            self.go_home()
                elif t['ours'] and not t.get('up'):
                    if action == 'up':
                        self._lift(t, x, y, now)
                    elif action == 'move' and self.mode in ('apps', 'recents', 'shade'):
                        self._drag(t, x, y, now)
                return True
            if t['edge'] and not t['forwarded']:            # an app is open
                sx, sy = t['start']
                if sy > 1 - BOTTOM and -dy > SWIPE:
                    t['up'] = True                          # home when it leaves (or the open apps: tick)
                    if action == 'up':
                        self.go_home()
                    return True
                if sy < TOP and dy > SWIPE:
                    t['used'] = True
                    self._show_shade()
                    return True
                if (sx < EDGE and dx > SWIPE) or (sx > 1 - EDGE and -dx > SWIPE):
                    t['used'] = True
                    self.phone.key(4)                       # BACK
                    return True
                t['held'].append((action, x, y, p))
                if now - t['t0'] < HOLD_BACK and action != 'up':
                    return True                             # still deciding
                for a, hx, hy, hp in t['held']:             # not a gesture: let the app have it
                    self.phone.touch({'down': video.DOWN, 'move': video.MOVE, 'up': video.UP}[a], pid & 0xffff, hx, hy, hp)
                t['forwarded'] = True
                return True
            return False
        finally:
            t['last'] = (x, y, now)
            if action == 'up':
                self.touches.pop(pid, None)
