"""Every app on the phone: package, name and icon, read quietly through adb (applist.jar, built
from android/tools). Kept in home/apps.bin, and read again when it's a day old."""
import io
import struct
import time
from pathlib import Path

import video

JAR = Path(__file__).resolve().parent / 'applist.jar'
CACHE = Path.home() / '.local/share/phone-screen/home/apps.bin'
ICON = 144                  # px


def key(label):
    return label.replace('\xad', '').strip().lower()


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
    tmp = CACHE.with_suffix('.new')
    tmp.write_bytes(data)
    tmp.replace(CACHE)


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


def old():
    try:
        return time.time() - CACHE.stat().st_mtime > 86400
    except OSError:
        return True
