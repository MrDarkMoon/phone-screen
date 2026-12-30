"""Every app on the phone: package, name and icon, read quietly through adb (applist.jar, built
from android/tools). Kept in home/apps.bin, and read again when it's a day old. Apps that a Samsung has
put to sleep aren't listed by Android; they're added by the name of their package, without an icon."""
import io
import json
import struct
import time
import unicodedata
from pathlib import Path

from phonevr.phone import video

JAR = Path(__file__).resolve().parent / 'applist.jar'
CACHE = Path.home() / '.local/share/phone-screen/home/apps.bin'
ASLEEP = CACHE.with_name('asleep.json')         # {package: the activity that wakes it}
ICON = 144                  # px


def key(label):
    return label.replace('\xad', '').strip().lower()


def plain(text):
    """What OpenCV's font can write."""
    for a, b in (('ä', 'ae'), ('ö', 'oe'), ('ü', 'ue'), ('Ä', 'Ae'), ('Ö', 'Oe'), ('Ü', 'Ue'), ('ß', 'ss')):
        text = text.replace(a, b)
    return unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode().strip()


def fetch():
    video.adb('push', str(JAR), '/data/local/tmp/ps-applist.jar')
    out = video.adb('shell', 'CLASSPATH=/data/local/tmp/ps-applist.jar app_process / AppList '
                    '/data/local/tmp/ps-apps.bin %d' % ICON, timeout=90)
    if 'done' not in out.stdout:
        raise RuntimeError('app list: ' + (out.stdout + out.stderr).strip()[-200:])
    data = video.adb_bytes('exec-out', 'cat', '/data/local/tmp/ps-apps.bin')
    video.adb('shell', 'rm -f /data/local/tmp/ps-apps.bin /data/local/tmp/ps-applist.jar')
    if not parse(data):
        raise RuntimeError('app list: empty')
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    for file, new in ((ASLEEP, json.dumps(sleeping()).encode()), (CACHE, data)):
        tmp = file.with_suffix('.new')
        tmp.write_bytes(new)
        tmp.replace(file)


def sleeping():
    """{package: its start activity} of apps the phone has put to sleep (Samsung's deep sleep).
    Opening them wakes them, as on the phone itself."""
    off = {line.strip()[8:] for line in video.adb('shell', 'pm list packages -d').stdout.splitlines()}
    out = video.adb('shell', 'cmd package query-activities --brief -a android.intent.action.MAIN '
                    '-c android.intent.category.LAUNCHER').stdout
    return read_starts(out, off)


def read_starts(out, off):
    starts = {}
    for line in out.splitlines():
        pkg, slash, _ = line.strip().partition('/')
        if slash and pkg in off:
            starts.setdefault(pkg, line.strip())
    return starts


def asleep():
    try:
        return json.loads(ASLEEP.read_text())
    except (OSError, ValueError):
        return {}


def parse(data):
    """[(package, name, icon as PNG)], by name."""
    f, apps, seen = io.BytesIO(data), [], set()

    def utf():
        return f.read(struct.unpack('>H', f.read(2))[0]).decode('utf-8', 'replace')
    while f.tell() < len(data):
        pkg, label = utf(), utf()
        png = f.read(struct.unpack('>i', f.read(4))[0])
        if (pkg, label) not in seen:
            seen.add((pkg, label))
            apps.append((pkg, label.replace('\xad', '').strip(), png))
    return sorted(apps, key=lambda a: key(a[1]))


def load():
    try:
        return parse(CACHE.read_bytes())
    except (OSError, struct.error):
        return []


def with_sleepers(apps, sleepers, known):
    """The list with the sleeping apps in it. known: {package: name} from the home screen's copy; for
    the others the package says what they're called, more or less."""
    have, out = {a[0] for a in apps}, list(apps)
    for pkg in sleepers:
        if pkg in have or 'webapk' in pkg and pkg not in known:     # a website's shortcut, named by a number only
            continue
        parts = [p for p in pkg.split('.') if p not in ('com', 'de', 'org', 'net', 'android', 'app', 'apps', 'mobile', 'sec')]
        out.append((pkg, known.get(pkg) or (parts or [pkg])[-1].capitalize(), b''))
    return sorted(out, key=lambda a: key(a[1]))


def old():
    try:
        return time.time() - CACHE.stat().st_mtime > 86400
    except OSError:
        return True
