"""The VR home screen's gestures, tried with a pretend phone: no headset or phone needed.

    venv/bin/python tests/test_home.py [FOLDER]     a FOLDER gets pictures of the screens

Uses this headset's own copy of a home screen if there is one, or else a small made-up one."""
import json
import sys
import tempfile
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from phonevr.phone import applist, device, video  # noqa: E402

SHOP = 'com.example.shop'


class Phone:
    frame, frame_no, log = (np.full((900, 404, 4), 90, np.uint8), 404, 900), 5, []

    def start_app(self, p): self.log.append(('start', p))
    def wake_app(self, a): self.log.append(('wake', a))
    def key(self, k): self.log.append(('key', k))
    def touch(self, *a): self.log.append(('touch',) + a[:2])


class Link:
    torch = False

    def send(self, line): self.torch = line == 'torch 1'


class Shell:
    def run(self, cmd, timeout=5):
        if 'Notification List' in cmd:
            return ('    NotificationRecord(0x1: pkg=%s user=0 importance=3)\n      flags=0x10\n      when=%d\n'
                    '                android.title=String (Hello)\n                android.text=String (World)\n' % (SHOP, time.time() * 1000 - 60000))
        if 'bluetooth=' in cmd:
            return ('bluetooth=1\ndata=1\ndnd=0\nsaver=0\ndark=Night mode: yes\nlocation=3\nnfc=mState=on\n'
                    'volume=volume is 5 in range [0..25]\nbattery=  level: 80\ncharging=0\nlocale=en-GB\n')
        if 'level' in cmd:
            return '  level: 80\nSSID: "x"\nConnectionState: STATE_CONNECTED\nsaver 0\n'
        if 'Status' in cmd:
            return 'package\t%s\ntitle\tSong\nartist\tMe\nplaying\ttrue\nactions\t48\nduration\t1000\nposition\t300\ndone\t1\n' % SHOP
        if 'Display #' in cmd:
            return 'Display #0\nDisplay #7\n  * Task{1 #41 x type=standard}\n   Hist #0: ActivityRecord{1 u0 %s/.A}\n' % SHOP
        return '0\n'


video.Shell = Shell
video.adb = lambda *a, **k: type('R', (), dict(returncode=0, stdout='', stderr=''))()
W, H = device.current.px


def made_up():
    """A home screen with an app, a folder of two pages and a sleeping app."""
    app = lambda name, pkg, x, y: dict(kind='app', label=name, package=pkg, box=[x, y, x + 150, y + 200])
    inside = [dict(image=None, items=[app('A%d' % n, 'com.example.a%d' % n, 200, 900)]) for n in range(2)]
    d = Path(tempfile.mkdtemp())
    (d / 'home.json').write_text(json.dumps(dict(pages=[dict(image=None, items=[
        app('Shop', SHOP, 100, 1300), app('Bed', 'com.example.bed', 400, 1300),
        dict(kind='folder', label='Folder: Things', box=[700, 1300, 850, 1500], pages=inside)])])))
    applist.load = lambda: [(p, n, b'') for p, n in [(SHOP, 'Shop'), ('com.example.a0', 'A0'), ('com.example.a1', 'A1')]
                            + [('com.example.x%d' % k, 'X%d' % k) for k in range(80)]]
    applist.asleep = lambda: {'com.example.bed': 'com.example.bed/.Main'}
    applist.old = lambda: False
    return d


from phonevr.screen import home, looks, panels  # noqa: E402

MADE_UP = '--made-up' in sys.argv or not (home.DIR / 'home.json').exists()
if MADE_UP:
    home.DIR = made_up()
    looks.UI = home.DIR / 'ui'
applist.old = lambda: False
OUT = next((Path(a) for a in sys.argv[1:] if not a.startswith('-')), None)
v, link, logs, failed = Phone(), Link(), [], []
h = home.Home(v, log=logs.append, link=link)


def snap(name):
    im = np.ascontiguousarray(h.hinted(h.image()))
    assert im.dtype == np.uint8 and im.shape[2] == 4
    if OUT:
        OUT.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(OUT / (name + '.png')), cv2.cvtColor(cv2.resize(im, (404, 900)), cv2.COLOR_RGBA2BGR))


def settle(s=0.3):
    end = time.monotonic() + s
    while time.monotonic() < end:
        h.tick(time.monotonic())
        time.sleep(0.01)


def swipe(a, b, hold=0.0, n=8):
    used = [h.touch('down', 0, *a, 1)]
    for i in range(1, n + 1):
        time.sleep(0.012)
        used.append(h.touch('move', 0, a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n, 1))
        h.tick(time.monotonic())
    settle(hold)
    return used + [h.touch('up', 0, *b, 1)]


def tap(p):
    h.touch('down', 0, *p, 1)
    time.sleep(0.03)
    h.touch('up', 0, *p, 1)


def middle(it):
    x0, y0, x1, y1 = it['box']
    return (x0 + x1) / 2 / W, (y0 + y1) / 2 / H


def check(what, ok):
    print('ok  ' if ok else 'FAIL', what, '' if ok else (h.mode, h.shade.panel, v.log[-2:]))
    if not ok:
        failed.append(what)


items = h.data['pages'][0]['items']
snap('home')
swipe((.5, .7), (.5, .4)); check('up: all apps', h.mode == 'apps'); snap('apps')
swipe((.4, .8), (.4, .3)); settle(); check('the list scrolls', h.scroll > 300)
swipe((.97, .2), (.97, .6)); check('the letters at the side', h.mode == 'apps')
swipe((.02, .5), (.3, .5)); check('back: home', h.mode == 'home')
swipe((.3, .3), (.3, .6)); settle(1.0); check('down on the left: notifications', h.shade.panel == 'notices'); snap('notices')
swipe((.8, .8), (.3, .8)); check('sideways: switches', h.shade.panel == 'controls'); settle(.8); snap('controls')
check('with the notifications', any(w == ('open', SHOP) for _, w in h.shade.boxes))
tap((.25, .36)); settle(.5); check('flashlight', link.torch)
swipe((.5, .95), (.5, .6)); check('up: closed', h.shade.panel is None and h.mode == 'home')
swipe((.8, .3), (.8, .6)); check('down on the right: switches', h.shade.panel == 'controls')
swipe((.5, .95), (.5, .6))
f = next((i for i in items if i['kind'] == 'folder' and len(h._pages(i)) > 1), None)
if f:
    tap(middle(f)); check('a folder opens', h.mode == 'folder'); snap('folder')
    swipe((.8, .5), (.3, .5)); settle(.6); check('its second page', h.fpage == 1 and h.slide == 0); snap('folder2')
    swipe((.02, .5), (.3, .5)); check('back from it', h.mode == 'home')
a = next(i for i in items if i['kind'] == 'app' and i.get('package') and i['package'] not in h.asleep)
tap(middle(a)); check('an app opens', h.mode == 'app' and v.log[-1] == ('start', a['package'])); snap('opening')
h.on_top(False); check('and is shown', h.live(time.monotonic() + 2, 9))
time.sleep(.45); check('its touches go to it', not any(swipe((.5, .5), (.5, .4))))
swipe((.02, .5), (.3, .5)); check('back goes to it', v.log[-1] == ('key', 4) and h.mode == 'app')
swipe((.3, .01), (.3, .3)); check('pull-down over it', h.shade.panel == 'notices' and h.mode == 'app'); h.close_panel()
swipe((.5, .97), (.5, .6)); check('a swipe up: home', h.mode == 'home')
tap(middle(a)); h.on_top(False); swipe((.5, .97), (.5, .6), hold=.6); settle(.3)
check('held: the open apps', h.mode == 'recents' and h.tasks == [(41, SHOP)]); snap('recents')
tap((.5, .5)); check('a card opens', h.mode == 'app' and h.current == SHOP); h.on_top(False)
swipe((.5, .97), (.5, .6), hold=.6); settle(.3); swipe((.5, .6), (.5, .2)); settle(.2)
check('a card is pushed away', any('closed' in line for line in logs))
h.back(); check("the controller's back button", h.mode == 'home')
if MADE_UP:
    tap(middle(items[1])); check('a sleeping app is woken', v.log[-1] == ('wake', 'com.example.bed/.Main')); h.go_home()
h.shade.data.pixel = panels
h.shade.last = None
h.open_panel('notices'); settle(1.0); check("drawn like a Pixel's", h.shade.last is not None); snap('notices-pixel')
h.close_panel(); h.shade.data.pixel = h.shade.last = None
h.open_panel('notices'); settle(1.0); check("drawn for other phones", bool(h.shade.boxes)); snap('notices-other')
tap((.5, .15)); check('a notification opens its app', SHOP not in h.names or v.log[-1] == ('start', SHOP))
print('%d failed' % len(failed))
sys.exit(bool(failed))
