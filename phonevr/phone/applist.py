"""The list of all the phone's apps, drawn here (Android's own would bring Samsung's DeX desktop with
it). Names and packages come from the phone and are kept in FILE; the icons are cut out of the home
screen's copy, and an app that isn't on it gets its first letter."""
import json
import re
import unicodedata
import zlib
from pathlib import Path

import cv2
import numpy as np

DIR = Path.home() / '.local/share/phone-screen/home'
FILE = Path.home() / '.local/share/phone-screen/apps.json'
COLUMNS, ROW, TOP, ICON = 4, 118, 64, 62        # pixels of a picture 404 wide
BACK = (24, 28, 36, 255)


def plain(text):
    """What OpenCV's font can write."""
    for a, b in (('ä', 'ae'), ('ö', 'oe'), ('ü', 'ue'), ('Ä', 'Ae'), ('Ö', 'Oe'), ('Ü', 'Ue'), ('ß', 'ss')):
        text = text.replace(a, b)
    return unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode().strip()


def on_home(pages):
    """[(item, the picture it's in)] of the home screen's apps, those in folders too."""
    for page in pages:
        for it in page['items']:
            if it['kind'] == 'app':
                yield it, page['image']
            for sub in it.get('items', []) if it['kind'] == 'folder' else []:
                if sub['kind'] == 'app':
                    yield sub, it['image']


def fetch(pages):
    """Ask the phone for its apps, and keep them. The sleeping ones come without names."""
    from phonevr.phone import homecap
    names = homecap.app_list()
    if not names:
        return False
    apps = [dict(kind='app', label=k, package=v) for k, v in names.items()]
    known = {it['package']: it['label'] for it, _ in on_home(pages) if it.get('package')}
    for pkg, activity in homecap.sleeping().items():
        if 'webapk' in pkg and pkg not in known:        # a website's shortcut, named by a number only
            continue
        parts = [p for p in pkg.split('.') if p not in ('com', 'de', 'org', 'net', 'android', 'app', 'apps', 'mobile', 'sec')]
        apps.append(dict(kind='app', label=known.get(pkg) or (parts or [pkg])[-1].capitalize(), package=pkg, activity=activity))
    seen, out = set(), []
    for a in sorted(apps, key=lambda a: plain(a['label']).lower()):
        if a['package'] not in seen:
            seen.add(a['package'])
            out.append(a)
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(out))
    return True


def load():
    try:
        return json.loads(FILE.read_text())
    except (OSError, ValueError):
        return []


def icons(pages):
    """{package: its icon, ICON square, RGB}"""
    out, pictures = {}, {}
    for it, name in on_home(pages):
        if not it.get('package') or not name or it['package'] in out:
            continue
        if name not in pictures:
            pictures[name] = cv2.imread(str(DIR / name))
        img = pictures[name]
        x0, y0, x1, y1 = it['box']
        if img is None:
            continue
        # the icon: a square in the middle of the item, above its name
        side = int(0.62 * (x1 - x0))
        cx, cy = (x0 + x1) // 2, y0 + int(0.41 * (y1 - y0))
        cut = img[max(0, cy - side // 2):cy + side // 2, max(0, cx - side // 2):cx + side // 2]
        if cut.size:
            out[it['package']] = cv2.cvtColor(cv2.resize(cut, (ICON, ICON), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)
    return out


def words(label, width=13):
    """The label on at most two lines."""
    lines = ['']
    for w in re.split(r'\s+', plain(label)) or ['']:
        if lines[-1] and len(lines[-1]) + 1 + len(w) > width:
            lines.append(w)
        else:
            lines[-1] = (lines[-1] + ' ' + w).strip()
    lines = lines[:2]
    return [l if len(l) <= width else l[:width - 1] + '.' for l in lines]


def draw(apps, cut, width, height):
    """(the whole list as one tall picture; the apps with their boxes in it)"""
    rows = (len(apps) + COLUMNS - 1) // COLUMNS
    img = np.full((max(height, TOP + rows * ROW + 40), width, 4), BACK, np.uint8)
    font = cv2.FONT_HERSHEY_SIMPLEX
    cv2.putText(img, 'Apps', (20, 42), font, 0.9, (255, 255, 255, 255), 2, cv2.LINE_AA)
    mask = np.zeros((ICON, ICON), np.uint8)
    r = 16
    cv2.rectangle(mask, (r, 0), (ICON - r, ICON), 255, -1)
    cv2.rectangle(mask, (0, r), (ICON, ICON - r), 255, -1)
    for c in ((r, r), (ICON - r - 1, r), (r, ICON - r - 1), (ICON - r - 1, ICON - r - 1)):
        cv2.circle(mask, c, r, 255, -1)
    out, cell = [], width / COLUMNS
    for n, a in enumerate(apps):
        x, y = int(n % COLUMNS * cell), TOP + n // COLUMNS * ROW
        cx = int(x + cell / 2)
        icon = cut.get(a['package'])
        if icon is None:
            hue = zlib.crc32(a['package'].encode()) % 180
            icon = np.full((ICON, ICON, 3), cv2.cvtColor(np.uint8([[[hue, 130, 150]]]), cv2.COLOR_HSV2RGB)[0, 0], np.uint8)
            letter = (plain(a['label']) or '?')[0].upper()
            (w, h), _ = cv2.getTextSize(letter, font, 1.2, 3)
            cv2.putText(icon, letter, ((ICON - w) // 2, (ICON + h) // 2), font, 1.2, (255, 255, 255), 3, cv2.LINE_AA)
        spot = img[y:y + ICON, cx - ICON // 2:cx - ICON // 2 + ICON]
        spot[..., :3][mask > 0] = icon[mask > 0]
        for k, line in enumerate(words(a['label'])):
            (w, _), _ = cv2.getTextSize(line, font, 0.4, 1)
            cv2.putText(img, line, (cx - w // 2, y + ICON + 17 + 16 * k), font, 0.4, (235, 235, 235, 255), 1, cv2.LINE_AA)
        out.append((a, (x, y - 8, int(x + cell), y + ROW - 8)))
    return img, out
