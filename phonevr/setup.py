"""Guided setup: the camera feed and its rights, the phone (wireless debugging), its app, a copy
of its home screen, and the background service. Run it through ./easy-setup.sh; what's already
done is skipped, so it can be run again at any time.

    ./easy-setup.sh            do what's missing
    ./easy-setup.sh --check    only say what's missing, change nothing
    ./easy-setup.sh --home     only copy the phone's home screen again (new apps, moved icons)
"""
import hashlib
import ipaddress
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from phonevr.paths import ROOT
from phonevr.phone import homecap, video

FRAMETOP = Path(os.environ.get('FRAMETOP', Path.home() / 'frametop'))
FRAMETOP_URL = 'https://github.com/DeeJanuz/frametop.git'
CAMD = FRAMETOP / 'hands/build/ft-camd'
CAPS = 'cap_sys_ptrace', 'cap_perfmon', 'cap_dac_read_search'
PACKAGE = 'app.phonescreen'
APK_VERSION = 17                # with a new app in android/: this, and its sha256
APK_SHA256 = '689238888c308e805044e90ce63ee9dfab3297cc8e88b9bc9572a226de98d3b5'
SEARCH = 60                     # s to look for the phone before asking for its address
GERMAN = next((os.environ[k] for k in ('LC_ALL', 'LC_MESSAGES', 'LANG') if os.environ.get(k)), '').startswith('de')


class Stop(Exception):
    """Can't go on; the text says what to do."""


def tr(en, de):
    return de if GERMAN else en


def say(en, de):
    print(tr(en, de), flush=True)


def ask(en, de):
    try:
        return input(tr(en, de) + ' ').strip()
    except EOFError:
        raise Stop(tr('No answer.', 'Keine Antwort.'))


def run(*cmd, **kw):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, **kw)
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(cmd, 127, '', str(e))


# ---- the camera feed

def has_caps():
    out = run('getcap', str(CAMD)).stdout
    return all(c in out for c in CAPS)


def camera():
    if not CAMD.exists():
        if not FRAMETOP.exists():
            say('Fetching Frametop (the camera feed)...', 'Lade Frametop (für die Kameras)...')
            if subprocess.call(['git', 'clone', '-q', FRAMETOP_URL, str(FRAMETOP)]):
                raise Stop(tr("Couldn't fetch Frametop.", 'Frametop konnte nicht geladen werden.'))
        say('Building the camera feed...', 'Baue den Kameradienst...')
        if subprocess.call(['make', '-s', '-C', str(FRAMETOP / 'hands'), 'build/ft-camd']):
            raise Stop(tr("The camera feed didn't build.", 'Der Kameradienst ließ sich nicht bauen.'))
    if has_caps():
        return
    say("The camera feed needs special rights to read the headset's cameras. They are far-reaching: with\n"
        'them it could also read other programs and files. sudo asks for your password now.\n'
        'To take them back: sudo setcap -r %s' % CAMD,
        'Der Kameradienst braucht Sonderrechte, um die Headset-Kameras zu lesen. Die sind weitreichend: Er\n'
        'könnte damit auch andere Programme und Dateien lesen. sudo fragt jetzt nach deinem Passwort.\n'
        'Rückgängig machen: sudo setcap -r %s' % CAMD)
    subprocess.call(['sudo', 'setcap', ','.join(CAPS) + '+ep', str(CAMD)])
    if not has_caps():
        raise Stop(tr("The rights weren't set.", 'Die Rechte wurden nicht gesetzt.'))


# ---- the phone

def phones():
    """{serial: state} of what adb is connected to."""
    out = video.run_adb('devices').stdout
    return dict(line.split('\t')[:2] for line in out.splitlines() if '\t' in line)


def ready():
    return 'device' in phones().values()


def address(text, ip=None):
    """(ip, port) from "IP:PORT", or from a port alone if the ip is known; None if it's neither."""
    host, _, port = text.rpartition(':')
    host = host or ip or ''
    try:
        ipaddress.IPv4Address(host)
        return (host, port) if port.isdecimal() and 0 < int(port) < 65536 else None
    except ValueError:
        return None


def find_pairing():
    while True:
        say('Looking for the phone...', 'Suche das Handy...')
        end = time.monotonic() + SEARCH
        while time.monotonic() < end:
            found = video.services('pairing')
            if len(found) == 1:
                return found[0]
            if found:
                break
            time.sleep(1)
        if found:
            say('More than one phone is waiting: %s' % ', '.join(':'.join(f) for f in found),
                'Mehrere Handys warten: %s' % ', '.join(':'.join(f) for f in found))
        a = ask('Type the IP address and port from the pairing window (Enter: search again):',
                'Tippe IP-Adresse und Port aus dem Kopplungsfenster ein (Enter: nochmal suchen):')
        if address(a):
            return address(a)


def pair():
    """Pairs a phone; returns its ip."""
    say('On the phone (same Wi-Fi as the Frame):\n'
        '  1. Settings > About phone: tap Build number seven times (once ever).\n'
        '  2. Settings > Developer options > Wireless debugging: on.\n'
        '  3. In there: Pair device with pairing code. Leave that window open.',
        'Am Handy (im selben WLAN wie die Frame):\n'
        '  1. Einstellungen > Telefoninfo (bei Samsung dort: Softwareinformationen): siebenmal auf die\n'
        '     Buildnummer tippen. Nur beim allerersten Mal.\n'
        '  2. Einstellungen > Entwickleroptionen > Debugging über WLAN: einschalten.\n'
        '  3. Darin: Gerät mit Kopplungscode koppeln. Das Fenster offen lassen.')
    while True:
        ip, port = find_pairing()
        code = ask('Found %s. The six digits on the phone:' % ip, '%s gefunden. Die sechs Ziffern am Handy:' % ip)
        code = re.sub(r'\D', '', code)
        if len(code) != 6:
            say('That takes six digits.', 'Das müssen sechs Ziffern sein.')
            continue
        r = video.run_adb('pair', '%s:%s' % (ip, port), input=code + '\n', timeout=30)  # not where others see it (ps)
        if 'Successfully paired' in r.stdout + r.stderr:
            say('Paired.', 'Gekoppelt.')
            return ip
        say("That didn't work. Open the pairing window again: it shows a new code.",
            'Das hat nicht geklappt. Öffne das Kopplungsfenster neu, es zeigt dann einen neuen Code.')


def connect(ip=None, tries=5):
    """Connects to a paired phone (this one, or any that's there). True if it's ready."""
    for _ in range(tries):
        for host, port in video.services('connect'):
            if ip in (None, host):
                video.run_adb('connect', '%s:%s' % (host, port), timeout=15)
        if ready():
            return True
        time.sleep(1)
    return False


def phone():
    if ready() or connect(tries=1):
        return
    if 'unauthorized' in phones().values():
        ask('Allow debugging on the phone, then press Enter.', 'Erlaube das Debugging am Handy und drücke dann Enter.')
        if ready():
            return
    ip = pair()
    while not connect(ip):
        a = address(ask('Type the port under "IP address & Port" on the Wireless debugging page (not the pairing window):',
                        'Tippe den Port unter „IP-Adresse und Port“ auf der Seite „Debugging über WLAN“ ein (nicht den aus dem Kopplungsfenster):'), ip)
        if a:
            video.run_adb('connect', ':'.join(a), timeout=15)
            if ready():
                return


# ---- its app

def app_version():
    m = re.search(r'versionCode=(\d+)', video.adb('shell', 'dumpsys', 'package', PACKAGE).stdout)
    return int(m.group(1)) if m else 0


def allow_debugging():
    """Let the phone app switch Wi-Fi debugging on by itself (from version 13; older ones don't ask)."""
    video.adb('shell', 'pm grant --user 0 %s android.permission.WRITE_SECURE_SETTINGS' % PACKAGE)


def apk():
    """The app built here (android/build.sh), if there is one, or else the one that comes with the
    project, checked against the sum above."""
    own = ROOT / 'android/build/PhoneScreen.apk'
    if own.exists():
        return own
    f = ROOT / 'android' / ('PhoneScreen-v%d.apk' % APK_VERSION)
    if not f.exists() or hashlib.sha256(f.read_bytes()).hexdigest() != APK_SHA256:
        raise Stop(tr("%s is missing or isn't the one expected. Not installed.",
                      '%s fehlt oder ist nicht die erwartete Datei. Nicht installiert.') % f)
    return f


def app():
    if app_version() >= APK_VERSION:
        return
    say('Installing the phone app (say yes on the phone if it asks)...',
        'Installiere die Handy-App (falls das Handy fragt: zustimmen)...')
    r = video.adb('install', '-r', str(apk()))
    if app_version() >= APK_VERSION:
        return
    out = (r.stderr + r.stdout).strip()
    if 'UPDATE_INCOMPATIBLE' in out:
        raise Stop(tr('The phone has the app from another builder. Uninstall that first.',
                      'Auf dem Handy ist die App aus einer anderen Quelle. Deinstalliere die zuerst.'))
    raise Stop(tr("The phone didn't take the app. On a Samsung, Auto Blocker may be in the way (Settings > Security\n"
                  'and privacy); it protects the phone, so turn it back on afterwards.\n%s',
                  'Das Handy hat die App nicht angenommen. Bei Samsung kann die „Automatische Sperre“ im Weg sein\n'
                  '(Einstellungen > Sicherheit und Datenschutz). Sie schützt das Handy, also danach wieder einschalten.\n%s') % out)


# ---- its home screen

def has_home():
    return (homecap.OUT / 'home.json').exists()


def copy_home():
    a = ask("Now a copy of the phone's home screen, for VR. The phone pages through it by itself for a moment, and the\n"
            'pictures stay on the Frame. Unlock the phone, then press Enter (n: not now).',
            'Jetzt die Kopie deines Homescreens für VR. Das Handy blättert dabei kurz von selbst, und die Bilder\n'
            'bleiben auf der Frame. Entsperre das Handy und drücke Enter (n: jetzt nicht).')
    if a.lower().startswith('n'):
        return False
    old, good = homecap.OUT.with_name('home-old'), 0        # the last good copy, until there's a new one
    shutil.rmtree(old, ignore_errors=True)
    if homecap.OUT.exists():
        homecap.OUT.rename(old)
    try:
        pages = homecap.capture(log=lambda text: None)
        apps = [i for p in pages for it in p['items'] for i in [it] + it.get('items', [])]
        good = sum(bool(i.get('package')) for i in apps)
    finally:
        video.adb('shell', 'rm', '-f', '/sdcard/ps-home.xml', '/data/local/tmp/ps-list.jar')
        if not good:
            shutil.rmtree(homecap.OUT, ignore_errors=True)
            if old.exists():
                old.rename(homecap.OUT)
    shutil.rmtree(old, ignore_errors=True)
    if not good:
        raise Stop(tr('No apps were found on the home screen. Was the phone unlocked? If so, its launcher works\n'
                      'differently from the ones known here (Pixel, Samsung).',
                      'Auf dem Homescreen wurden keine Apps gefunden. War das Handy entsperrt? Falls ja, funktioniert\n'
                      'sein Launcher anders als die bekannten (Pixel, Samsung).'))
    say('%d apps on %d pages.' % (good, len(pages)), '%d Apps auf %d Seiten.' % (good, len(pages)))
    return True


# ---- the background service

def service_runs():
    return run('systemctl', '--user', 'is-active', 'phone-screen.service').stdout.strip() == 'active'


def service():
    if not service_runs() and (subprocess.call([str(ROOT / 'scripts/install.sh')], stdout=subprocess.DEVNULL) or not service_runs()):
        raise Stop(tr("The background service didn't start: journalctl --user -u phone-screen",
                      'Der Hintergrunddienst startet nicht: journalctl --user -u phone-screen'))


def check():
    there = ready()
    rows = [(tr('Camera feed', 'Kameradienst'), CAMD.exists()),
            (tr('Camera rights', 'Kamerarechte'), has_caps()),
            (tr('Background service', 'Hintergrunddienst'), service_runs()),
            (tr('Phone connected', 'Handy verbunden'), there),
            (tr('Phone app', 'Handy-App'), app_version() >= APK_VERSION if there else None),
            (tr('Home screen copied', 'Homescreen kopiert'), has_home())]
    for name, ok in rows:
        print('  %s  %s' % ({True: '✓', False: '✗', None: '?'}[ok], name))
    return 0 if all(ok for _, ok in rows) else 1


def main():
    os.environ['XDG_RUNTIME_DIR'] = '/run/user/%d' % os.getuid()     # a desktop session may have set its own
    if '--check' in sys.argv:
        return check()
    if not shutil.which(video.ADB[0]):
        raise Stop(tr('adb is missing.', 'adb fehlt.'))
    if '--home' in sys.argv:
        phone()
        copy_home()
        return 0
    camera()
    service()
    phone()
    say('The phone is connected.', 'Das Handy ist verbunden.')
    app()
    allow_debugging()
    if not has_home():
        copy_home()
    say('\nAll set. With SteamVR running, open the app on the phone and press Start tracking.\n'
        'To stop: three fingers on the screen for two seconds.',
        '\nFertig! Öffne bei laufendem SteamVR die App am Handy und tippe auf „Tracking starten“.\n'
        'Zum Beenden: drei Finger zwei Sekunden auf dem Display halten.')
    return 0


def run_guided():
    """main(), with what went wrong said plainly; returns the exit code."""
    try:
        return main()
    except Stop as e:
        print('\n%s' % e)
        return 1
    except KeyboardInterrupt:
        print()
        return 130
