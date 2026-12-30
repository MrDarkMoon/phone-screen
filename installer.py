"""Sets up Real Phone VR on the Steam Frame, step by step, and can be run again at any time: what's
done already is skipped. get.sh starts it; so does "Real Phone VR setup" in the menu.

  --check     only say what's there and what's missing
  --remove    take Real Phone VR off the headset again

It uses nothing outside Python's own library, as it runs before our packages are there.
"""
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from phonevr import frametop

HERE = Path(__file__).resolve().parent
PKG = 'app.phonescreen'
MENU = Path.home() / '.local/share/applications/real-phone-vr-setup.desktop'
ENV = dict(os.environ, XDG_RUNTIME_DIR='/run/user/%d' % os.getuid())
TITLE = 'Real Phone VR'
HOME_COPY = Path.home() / '.local/share/phone-screen/home/home.json'


GERMAN = next((os.environ[k] for k in ('LC_ALL', 'LC_MESSAGES', 'LANG') if os.environ.get(k)), '').startswith('de')


def tr(text):
    """The German for one of our sentences (installer_de.py), if that's the headset's language."""
    if GERMAN:
        from phonevr.installer_de import german
        return german(text)
    return text


class Stop(Exception):
    """Setup can't go on; the message says what to do."""

    def __init__(self, text):
        super().__init__(tr(text))


# ---- asking and telling: windows where there's a desktop, or else the terminal

WINDOWS = bool(shutil.which('kdialog') and (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')))


def kdialog(*args):
    return subprocess.run(['kdialog', '--title', TITLE] + list(args), capture_output=True, text=True)


def say(text):
    print('  ' + tr(text), flush=True)


def tell(text):
    text = tr(text)
    if WINDOWS:
        kdialog('--msgbox', text)
    else:
        print('\n' + text)
        input(tr('Press Enter to go on. '))


def ask(text, yes='Yes', no='No'):
    text, yes, no = tr(text), tr(yes), tr(no)
    if WINDOWS:
        return kdialog('--yesno', text, '--yes-label', yes, '--no-label', no).returncode == 0
    print('\n' + text)
    return input('%s? [%s] ' % (yes, 'j/n' if GERMAN else 'y/n')).strip().lower()[:1] in ('y', 'j')


def enter(text):
    """A typed answer, or None if they gave up."""
    text = tr(text)
    if WINDOWS:
        r = kdialog('--inputbox', text)
        return r.stdout.strip() if r.returncode == 0 else None
    print('\n' + text)
    return input('> ').strip() or None


# ---- the steps

def sh(*args, timeout=None):
    return subprocess.run([str(a) for a in args], env=ENV, capture_output=True, text=True, timeout=timeout, cwd=HERE)


def adb_path():
    ours = HERE / 'adb/adb'
    there = str(ours) if os.access(ours, os.X_OK) else shutil.which('adb')
    if not there:
        raise Stop('adb is missing. Please run the install command again: it brings it.')
    return there


def adb(*args, timeout=30):
    try:
        return sh(adb_path(), *args, timeout=timeout)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 1, '', 'the phone did not answer')


def packages():
    ok = sh(HERE / 'venv/bin/python', '-c', 'import av, cv2, numpy, openvr, PIL') if (HERE / 'venv/bin/python').exists() else None
    if ok and ok.returncode == 0 and (HERE / 'scrcpy-server-v4.1').exists():
        return
    say('Getting the Python packages (about 100 MB, a minute or two)...')
    if subprocess.run([str(HERE / 'scripts/setup.sh')], env=ENV, cwd=HERE).returncode:
        raise Stop('The Python packages could not be fetched. Check the internet connection and run the setup again.')


def camera():
    """Frametop reads the headset's cameras for us."""
    d = frametop.find()
    if d is None:
        tell('Real Phone VR sees your phone through the headset\'s cameras, and it needs Frametop for that.\n\n'
             'Install Frametop first, with "Hand tracking" ticked:\n'
             'https://github.com/Frametop/frametop#install-on-the-headset\n\n'
             'Then run this setup again.')
        if WINDOWS and ask('Open the Frametop page now?', 'Open it', 'Not now'):
            subprocess.Popen(['xdg-open', 'https://github.com/Frametop/frametop#install-on-the-headset'],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        raise Stop('Frametop is not installed yet.')
    if not camera_allowed(d):
        raise Stop('Frametop is there, but it isn\'t allowed to read the cameras yet. Run its installer again, '
                   'with "Hand tracking" ticked, and then this setup.')


def camera_allowed(d):
    getcap = shutil.which('getcap') or '/usr/sbin/getcap'
    try:
        return 'cap_sys_ptrace' in sh(getcap, d / 'hands/build/ft-camd').stdout
    except OSError:
        return True             # can't tell


def phones():
    """The connected phones' adb names. A name can have spaces in it."""
    out = adb('devices').stdout
    return [line.split('\t')[0] for line in out.splitlines() if line.endswith('\tdevice')]


def seen(kind):
    """Phones on the network that offer '_adb-tls-pairing' or '_adb-tls-connect': [ip:port]."""
    out = adb('mdns', 'services').stdout
    found = []
    for line in out.splitlines():
        m = re.search(kind + r'\S*\s+(\S+:\d+)\s*$', line)
        if m and m.group(1) not in found:
            found.append(m.group(1))
    return found


def try_connect(wait=0):
    """A phone that has been paired before connects by itself; this hurries it along."""
    end = time.time() + wait
    while True:
        if phones():
            return True
        for where in seen('_adb-tls-connect'):
            adb('connect', where, timeout=10)
        if phones():
            return True
        if time.time() >= end:
            return False
        time.sleep(1)


HOW = '''Get your phone ready. It must be on the same Wi-Fi as the headset.

1. Open the phone's Settings, then "About phone". Tap "Build number" seven times.
2. Go back, and find "Developer options" (often under "System").
3. Turn on "Wireless debugging", and tap its name to open it.
4. Tap "Pair device with pairing code". Leave that open.

On a Samsung, "Auto Blocker" (Settings, Security and privacy) has to be off for this. It protects the phone, so turn it back on when you're done with VR.

Then press OK here.'''


def phone():
    sh('systemd-run', '--user', '--scope', '--quiet', '--collect', adb_path(), 'start-server')
    say('Looking for your phone...')
    if not try_connect(8):
        while True:
            tell(HOW)
            say('Looking for the pairing code on the network...')
            end, where = time.time() + 60, []
            while not where and time.time() < end:
                where = seen('_adb-tls-pairing')
                time.sleep(1)
            if len(where) == 1:
                where = where[0]
            else:
                where = enter('Type the "IP address & port" that the phone shows under the pairing code, '
                              'with the dots and the colon (such as 192.168.1.20:37123):')
            code = where and enter('Type the six numbers the phone shows:')
            if where and code:
                r = adb('pair', where, re.sub(r'\D', '', code), timeout=30)
                if 'Successfully paired' in r.stdout:
                    say('Paired. Connecting...')
                    if try_connect(20):
                        break
                    tell('The phone is paired, but it has not connected yet. Turn "Wireless debugging" off '
                         'and on again on the phone, then press OK.')
                    if try_connect(20):
                        break
            if not ask('That did not work. The code changes each time, so close it on the phone and open it again.\n\n'
                       'Try again?', 'Try again', 'Stop'):
                raise Stop('The phone is not connected yet.')
    names = phones()
    ids = {adb('-s', n, 'shell', 'getprop', 'ro.serialno').stdout.strip(): n for n in names}
    ids.pop('', None)
    if len(ids) > 1:
        raise Stop('More than one phone is connected. Turn off "Wireless debugging" on the others, and run the setup again.')
    if not ids:
        raise Stop('The phone stopped answering. Unlock it, and run the setup again.')
    name = next(iter(ids.values()))
    sdk = adb('-s', name, 'shell', 'getprop', 'ro.build.version.sdk').stdout.strip()
    if sdk.isdigit() and int(sdk) < 33:
        raise Stop('This phone has an older Android. Real Phone VR needs Android 13 or newer.')
    say('Phone: ' + adb('-s', name, 'shell', 'getprop', 'ro.product.model').stdout.strip())
    return name


def our_apk():
    """The phone app that came with this version, and its number."""
    apk = HERE / 'PhoneScreen.apk'
    if apk.exists():
        return apk, int((HERE / 'PhoneScreen.version').read_text())
    old = [(int(m.group(1)), p) for p in (HERE / 'dist').glob('PhoneScreen-v*.apk') if (m := re.search(r'-v(\d+)\.apk$', p.name))]
    return (max(old)[1], max(old)[0]) if old else (None, 0)


def installed(name):
    m = re.search(r'versionCode=(\d+)', adb('-s', name, 'shell', 'dumpsys package ' + PKG).stdout)
    return int(m.group(1)) if m else 0


def app(name):
    apk, new = our_apk()
    old = installed(name)
    if apk is None or old >= new:
        allow_debugging(name)
        return
    if not ask('%s the Real Phone VR app on your phone now?' % ('Update' if old else 'Install')
               + ('\n\nIf the phone is tracking, that will stop.' if old else ''), 'Update' if old else 'Install', 'Not now'):
        raise Stop('The app is not on the phone yet.')
    say('Putting the app on the phone (look at the phone: it may ask you to allow it)...')
    # -g: the "Nearby devices" permission too, for the Bluetooth link
    r = adb('-s', name, 'install', '-r', '-g', apk, timeout=180)
    if 'UPDATE_INCOMPATIBLE' in r.stdout + r.stderr:
        if not ask('The phone has a Real Phone VR app from another builder, and it can\'t be updated.\n\n'
                   'Remove that one and install this one?', 'Replace it', 'Stop'):
            raise Stop('The app was left as it was.')
        adb('-s', name, 'uninstall', PKG)
        r = adb('-s', name, 'install', '-g', apk, timeout=180)
    if installed(name) < new:
        raise Stop('The phone did not take the app. On a Samsung, Auto Blocker may be in the way. ' + ((r.stderr or r.stdout).strip().splitlines() or ['no answer'])[-1])


    allow_debugging(name)


def allow_debugging(name):
    """The phone app may then switch wireless debugging on when tracking starts; the headset switches it
    off again at the end. It uses the right for nothing else."""
    adb('-s', name, 'shell', 'pm grant --user 0 %s android.permission.WRITE_SECURE_SETTINGS' % PKG)


def service():
    r = sh(HERE / 'scripts/install.sh')
    if r.returncode:
        raise Stop('The background service could not be started: ' + r.stderr.strip()[-200:])
    MENU.parent.mkdir(parents=True, exist_ok=True)
    MENU.write_text('[Desktop Entry]\nType=Application\nName=Real Phone VR setup\nIcon=phone\nCategories=Utility;\n'
                    'Comment=Connect a phone, or put things right\nTerminal=true\nExec=python3 "%s"\n' % (HERE / 'installer.py'))


def home_screen(name):
    if (HOME_COPY).exists():
        return
    if not ask('Copy your phone\'s home screen, so it looks the same in VR?\n\n'
               'It takes over the phone for a minute or two. Unlock it first, and don\'t touch it until it\'s done. '
               'The copy stays on this headset.', 'Copy it', 'Skip'):
        return
    say('Copying the home screen. Please leave the phone alone...')
    env = dict(ENV, PHONE_SERIAL=name)
    r = subprocess.run([str(HERE / 'venv/bin/python'), '-u', 'main.py', 'home'], env=env, cwd=HERE, capture_output=True, text=True)
    if r.returncode or not (HOME_COPY).exists():
        tell('The home screen could not be copied. Everything else still works: swipe up in VR to see all your apps.')


def check():
    d = frametop.find()
    rows = [('Python packages', (HERE / 'venv/bin/python').exists() and sh(HERE / 'venv/bin/python', '-c', 'import av, cv2, numpy, openvr, PIL').returncode == 0),
            ('Frametop with hand tracking', d is not None and camera_allowed(d)),
            ('Background service', sh('systemctl', '--user', 'is-active', 'phone-screen.service').stdout.strip() == 'active')]
    try:
        names = phones()
        rows.append(('Phone connected', bool(names)))
        if names:
            rows.append(('App on the phone (version %d of %d)' % (installed(names[0]), our_apk()[1]), installed(names[0]) >= our_apk()[1] > 0))
    except Stop as e:
        rows.append((str(e), False))
    rows.append(('Copy of the home screen', (HOME_COPY).exists()))
    for name, ok in rows:
        print('  %s  %s' % ('ok     ' if ok else 'MISSING', name))
    return all(ok for _, ok in rows)


def remove():
    if not ask('Take Real Phone VR off this headset?\n\nThe app on your phone stays: remove it there like any other app.',
               'Remove it', 'Keep it'):
        return
    sh(HERE / 'scripts/install.sh', 'remove')
    MENU.unlink(missing_ok=True)
    if (HERE / '.git').exists():
        say('The service is off. The folder is a git checkout, so it was left: %s' % HERE)
        return
    for d in (HERE, Path.home() / '.config/phone-screen', Path.home() / '.local/state/phone-screen'):
        shutil.rmtree(d, ignore_errors=True)
    say('Removed.')


def main():
    if '--check' in sys.argv:
        sys.exit(0 if check() else 1)
    if '--remove' in sys.argv:
        return remove()
    print('Real Phone VR setup\n')
    try:
        packages()
        camera()
        name = phone()
        app(name)
        home_screen(name)
        service()
    except Stop as e:
        print('\nNot finished: %s' % e)
        if WINDOWS:
            kdialog('--sorry', '%s\n\nYou can start the setup again from the menu or with the same command.' % e)
        sys.exit(1)
    except (KeyboardInterrupt, EOFError):
        print('\nStopped. Run it again whenever you like: it goes on from here.')
        sys.exit(1)
    adb('-s', name, 'shell', 'am start -n %s/.MainActivity' % PKG)
    tell('All done!\n\nThe app is open on your phone. Put the headset on and press "Start tracking" on the phone. '
         'Its screen appears in VR, right on top of the phone.\n\nTo stop, hold three fingers on the phone for two seconds.')


if __name__ == '__main__':
    main()
