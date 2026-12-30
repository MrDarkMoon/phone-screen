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
from xml.etree import ElementTree

import cv2
import numpy as np

from phonevr.phone import applist, video

OUT = Path.home() / '.local/share/phone-screen/home'
LAUNCHERS = ('com.google.android.apps.nexuslauncher', 'com.sec.android.app.launcher')     # Pixel, Samsung
FOLDER = re.compile(r'^(folder|ordner)\b|\b(folder|ordner)$', re.I)      # as the launcher describes one (English, German)
NEWS = re.compile(r',\s*\d+\+?\s*(notifications?|benachrichtigung(en)?)\b.*$', re.I)       # "Mail, 3 notifications"


def sh(*args):
    return video.adb('shell', *args)


def snap(name, apps=()):
    """Screenshot of the real display and its clickable items. An app may be called a folder
    too (Samsung's Secure Folder): one of the known apps is never taken for one."""
    raw = video.adb_bytes('exec-out', 'screencap', '-p')
    (OUT / (name + '.png')).write_bytes(raw)
    sh('uiautomator', 'dump', '/sdcard/ps-home.xml')
    xml = video.adb('exec-out', 'cat', '/sdcard/ps-home.xml').stdout
    return parse(xml, apps)


def parse(xml, apps=()):
    """The clickable items on it. A Pixel's icon is one node with the app's name for text; Samsung's
    is a box (icon_container, folder_icon_container) described by the name, with the text inside."""
    items, known = [], {a.lower() for a in apps}
    for node in ElementTree.fromstring(xml[xml.index('<hierarchy'):xml.rindex('>') + 1]).iter('node'):
        a = node.attrib
        if a.get('clickable') != 'true' or a['class'].endswith('EditText'):       # (an open folder's name)
            continue
        pkg, kind = a['package'], a['resource-id'].rpartition('/')[2]
        box = [int(v) for v in re.findall(r'-?\d+', a['bounds'])]
        desc = NEWS.sub('', a['content-desc'])
        label = a['text'] or desc
        if pkg not in LAUNCHERS:
            if pkg != 'com.android.systemui' and (not apps or pkg in apps.values()):      # a widget with an app behind it
                items.append(dict(kind='package', package=pkg, label=label, box=box))
        elif kind == 'folder_icon_container' or FOLDER.search(desc) and label.lower() not in known:
            items.append(dict(kind='folder', label=desc, box=box))
        elif a['text'] or kind == 'icon_container' and desc:
            items.append(dict(kind='app', label=label, box=box))
    return items


# names that say too little of the package's
KNOWN = {'taschenrechner': 'com.sec.android.app.popupcalculator', 'calculator': 'com.sec.android.app.popupcalculator',
            'yt music': 'com.google.android.apps.youtube.music', 'youtube music': 'com.google.android.apps.youtube.music',
            'ebay': 'com.ebay.mobile', 'onedrive': 'com.microsoft.skydrive', 'post & dhl': 'de.dhl.paket',
            'ps app': 'com.scee.psxandroid', 'playstation app': 'com.scee.psxandroid'}


def sleeper(label, asleep):
    """The sleeping app with this name, going by its package's (they're listed without names), if
    just one fits."""
    name = re.sub(r'[^a-z0-9]', '', label)
    if len(name) < 3:
        return None
    for fits in (lambda p: name in p.split('.'), lambda p: len(name) > 3 and '.' + name in p,
                 lambda p: len(name) > 6 and name in p.replace('.', '')):       # com.maker.home: "Maker Home"
        found = [p for p in asleep if fits(p.lower())]
        if found:
            return found[0] if len(found) == 1 else None
    return None


def words(text):
    return ' %s ' % ' '.join(re.findall(r'\w+', text))


def resolve(items, apps, asleep={}):
    norm = {k.replace('\xad', '').lower(): v for k, v in apps.items()}
    for it in items:
        if it['kind'] != 'app':
            continue
        label = it['label'].replace('\xad', '').lower()
        pkg = norm.get(label)
        if pkg is None and (KNOWN.get(label) in asleep or KNOWN.get(label) in apps.values()):
            pkg = KNOWN[label]
        pkg = pkg or sleeper(label, asleep)
        if pkg is None and len(label) > 2:      # "Play Store" is "Google Play Store", "Files" is "Files by Google"...
            near = sorted((k for k in norm if len(k) > 2 and (words(label) in words(k) or words(label).startswith(words(k)))
                           and max(len(k), len(label)) < 3 * min(len(k), len(label)) + 6), key=len)
            pkg = norm[near[0]] if near else None
        it['package'] = pkg
        if pkg in asleep:
            it['activity'] = asleep[pkg]


def folder(name, apps, asleep, log):
    """The open folder's pages: it's flipped through until a page comes twice."""
    pages, last, behind = [], None, None
    for k in range(8):
        page = name if k == 0 else '%s-%d' % (name, k + 1)
        items = snap(page, apps)
        others = sorted(i['label'] for i in items if i['kind'] != 'app')
        behind = others if behind is None else behind
        if others != behind:                                # the swipe closed the folder: that's the home screen
            (OUT / (page + '.png')).unlink()
            break
        items = [i for i in items if i['kind'] == 'app']
        resolve(items, apps, asleep)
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
    apps = {label: pkg for pkg, label, _ in reversed(applist.load())}
    asleep = applist.asleep()
    log('home copy: %d apps known' % len(apps))
    sh('input', 'keyevent', 'HOME')
    time.sleep(0.6)
    sh('input', 'keyevent', 'HOME')         # twice: back to the first page
    time.sleep(1.2)
    pages, last = [], None
    for n in range(6):
        items = snap('page%d' % n, apps)
        sig = [(i['label'], i['box']) for i in items]
        if sig == last:
            (OUT / ('page%d.png' % n)).unlink()
            break
        last = sig
        resolve(items, apps, asleep)
        for k, it in enumerate(items):
            if it['kind'] != 'folder':
                continue
            x0, y0, x1, y1 = it['box']
            sh('input', 'tap', str((x0 + x1) // 2), str((y0 + y1) // 2))
            time.sleep(1.0)
            it['pages'] = folder('page%d-folder%d' % (n, k), apps, asleep, log)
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
