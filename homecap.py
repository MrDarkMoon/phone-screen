"""Copy the phone's real home screen: a picture of each page and each folder, and where
every app is on them, for the home screen Real Phone VR draws in VR (home.py).

Android shows its normal home screen only on the real display, and the real display
shows only the tracking lights, so the hidden display's home is a copy. This takes over the
real screen for a few seconds: home, each page, each folder; then back to the lights.
"""
import json
import re
import sys
import time
from pathlib import Path

import cv2
import numpy as np

import applist
import video

OUT = Path.home() / '.local/share/phone-screen/home'
NODE = re.compile(r'<node [^>]*?text="([^"]*)"[^>]*?package="([^"]*)"[^>]*?content-desc="([^"]*)"'
                  r'[^>]*?clickable="true"[^>]*?bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"')
LAUNCHER = 'com.google.android.apps.nexuslauncher'


def sh(*args):
    return video.adb('shell', *args)


def snap(name):
    """Screenshot of the real display and its clickable items."""
    raw = video.adb_bytes('exec-out', 'screencap', '-p')
    (OUT / (name + '.png')).write_bytes(raw)
    sh('uiautomator', 'dump', '/sdcard/ps-home.xml')
    xml = video.adb('exec-out', 'cat', '/sdcard/ps-home.xml').stdout
    items = []
    for text, pkg, desc, x0, y0, x1, y1 in NODE.findall(xml):
        box = [int(x0), int(y0), int(x1), int(y1)]
        label = text or desc
        if desc.startswith('Folder:'):
            items.append(dict(kind='folder', label=desc, box=box))
        elif pkg == LAUNCHER and text:
            items.append(dict(kind='app', label=label, box=box))
        elif pkg != LAUNCHER and pkg != 'com.android.systemui':
            items.append(dict(kind='package', package=pkg, label=label, box=box))
    return items


def resolve(items, apps):
    """The app behind each name (home.py puts it right again when the app list is newer)."""
    names = {}
    for pkg, label, _ in apps:
        names.setdefault(applist.key(label), pkg)
    for it in items:
        if it['kind'] == 'app':
            it['package'] = names.get(applist.key(it['label']))


def folder(name, apps, log):
    """The open folder's pages: it's flipped through until a page comes twice."""
    pages, last = [], None
    for k in range(8):
        page = name if k == 0 else '%s-%d' % (name, k + 1)
        items = snap(page)
        if any(i['kind'] != 'app' for i in items):          # the swipe closed the folder: that's the home screen
            (OUT / (page + '.png')).unlink()
            break
        resolve(items, apps)
        items = [i for i in items if i['package']]          # the folder's own name isn't an app
        sig = [(i['label'], i['box']) for i in items]
        if sig == last:
            (OUT / (page + '.png')).unlink()
            break
        last = sig
        pages.append(dict(image=page + '.png', items=items))
        if not items:
            break
        x0, x1 = min(i['box'][0] for i in items), max(i['box'][2] for i in items)
        y = (items[0]['box'][1] + items[0]['box'][3]) // 2
        x0, x1 = min(x0, 250), max(x1, 750)
        sh('input', 'swipe', str(x1 - 40), str(y), str(x0 + 40), str(y), '200')
        time.sleep(0.9)
    log('home copy: %s, %d pages, %d apps' % (name, len(pages), sum(len(p['items']) for p in pages)))
    return pages


def ui(log):
    """The phone's own font and the pull-down's first four tile icons, for looks.py."""
    (OUT / 'ui').mkdir(exist_ok=True)
    for where in ('/product/fonts', '/system/fonts'):
        if not video.adb('pull', where + '/GoogleSansFlex-Regular.ttf', str(OUT / 'ui/font.ttf')).returncode:
            break
    sh('cmd', 'statusbar', 'expand-settings')
    time.sleep(1.5)
    img = cv2.imdecode(np.frombuffer(video.adb_bytes('exec-out', 'screencap', '-p'), np.uint8), cv2.IMREAD_COLOR)
    sh('uiautomator', 'dump', '/sdcard/ps-home.xml')
    xml = video.adb('exec-out', 'cat', '/sdcard/ps-home.xml').stdout
    sh('rm', '-f', '/sdcard/ps-home.xml')
    sh('cmd', 'statusbar', 'collapse')
    boxes = re.findall(r'qs_tile_icon"[^>]*?bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', xml)[:4]
    for i, box in enumerate(boxes if img is not None else []):
        x0, y0, x1, y1 = map(int, box)
        p = img[y0:y1, x0:x1].astype(float)
        far = np.linalg.norm(p - np.median(np.r_[p[0], p[-1], p[:, 0], p[:, -1]], 0), axis=2)
        cv2.imwrite(str(OUT / 'ui' / ('tile%d.png' % i)), (np.clip(far / max(np.percentile(far, 97), 1), 0, 1) * 255).astype(np.uint8))
    log('home copy: %d tile icons' % len(boxes))


def capture(log=print):
    OUT.mkdir(parents=True, exist_ok=True)
    applist.fetch()
    apps = applist.load()
    log('home copy: %d apps known' % len(apps))
    sh('input', 'keyevent', 'HOME')
    time.sleep(0.6)
    sh('input', 'keyevent', 'HOME')         # twice: back to the first page
    time.sleep(1.2)
    pages, last = [], None
    for n in range(6):
        items = snap('page%d' % n)
        sig = [(i['label'], i['box']) for i in items]
        if sig == last:
            (OUT / ('page%d.png' % n)).unlink()
            break
        last = sig
        resolve(items, apps)
        for k, it in enumerate(items):
            if it['kind'] != 'folder':
                continue
            x0, y0, x1, y1 = it['box']
            sh('input', 'tap', str((x0 + x1) // 2), str((y0 + y1) // 2))
            time.sleep(1.0)
            it['pages'] = folder('page%d-folder%d' % (n, k), apps, log)
            sh('input', 'keyevent', 'BACK')
            time.sleep(0.8)
        pages.append(dict(image='page%d.png' % n, items=items))
        log('home copy: page %d, %d items' % (n + 1, len(items)))
        sh('input', 'swipe', '900', '1300', '100', '1300', '250')
        time.sleep(1.0)
    sh('input', 'keyevent', 'HOME')
    ui(log)
    (OUT / 'home.json').write_text(json.dumps(dict(pages=pages, when=time.time()), indent=1))
    return pages


if __name__ == '__main__':
    pages = capture()
    for p in pages:
        for it in p['items']:
            print(it['kind'], it['label'][:30], it.get('package'), it['box'])
    sys.exit(0)
