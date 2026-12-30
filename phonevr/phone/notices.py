"""The phone's notifications and its quick switches, asked for and set over adb. They are only
kept in memory, and never written to the log."""
import queue
import re
import threading
import time

from phonevr.phone import applist, video

FRESH = 3.0                 # seconds between looks while a panel is open
LIST = (r"dumpsys notification --noredact | sed -n '/^  Notification List:/,/^  [A-Z][A-Za-z ]*:$/p' | "
        r"grep -E '^    NotificationRecord\(|^      flags=|^ +when=|^ +android\.(title|text|bigText)=|^      mImportance='")
STATE = ('echo bluetooth=$(settings get global bluetooth_on); echo data=$(settings get global mobile_data); '
         'echo dnd=$(settings get global zen_mode); echo saver=$(settings get global low_power); echo dark=$(cmd uimode night); '
         'echo location=$(settings get secure location_mode); echo nfc=$(dumpsys nfc 2>/dev/null | grep -m1 mState=); '
         'echo volume=$(cmd media_session volume --stream 3 --get 2>/dev/null | tail -1); '
         "echo battery=$(dumpsys battery | grep -m1 '^  level:'); echo charging=$(dumpsys battery | grep -c 'powered: true'); "
         'echo locale=$(getprop persist.sys.locale)')
# Not here: Wi-Fi and flight mode, which would cut off the Frame. The torch adb can't switch, but our phone app can.
SWITCHES = {'bluetooth': ('cmd bluetooth_manager disable', 'cmd bluetooth_manager enable'),
            'data': ('svc data disable', 'svc data enable'),
            'dnd': ('cmd notification set_dnd off', 'cmd notification set_dnd on'),
            'dark': ('cmd uimode night no', 'cmd uimode night yes'),
            'location': ('cmd location set-location-enabled false', 'cmd location set-location-enabled true'),
            'nfc': ('cmd nfc disable-nfc', 'cmd nfc enable-nfc'),
            'saver': ('cmd power set-mode 0', 'cmd power set-mode 1')}
MEDIA = 'previous', 'play-pause', 'next'
OURS = 'app.phonescreen'


def parse(text):
    """[dict(package, title, text, when (seconds), quiet)] newest first, the quiet ones last."""
    out, one = [], None
    for line in text.split('\n'):
        m = re.match(r'    NotificationRecord\(.*?\bpkg=(\S+)', line)
        if m:
            one = dict(package=m[1], title='', text='', when=0.0, quiet=False, group=False, hidden=False)
            out.append(one)
            continue
        if one is None:
            continue
        line = line.strip()
        m = re.match(r'android\.(title|text|bigText)=\w+ \((.*?)\)?$', line)
        if m:
            k = 'text' if m[1] == 'bigText' else m[1]
            one[k] = one[k] or m[2].strip()
        elif line.startswith('when='):
            n = re.findall(r'\d{12,}', line)
            one['when'] = int(n[0]) / 1000 if n else 0.0
        elif line.startswith('flags='):
            one['group'] = one['group'] or 'GROUP_SUMMARY' in line
        elif line.startswith('mImportance='):
            one['quiet'], one['hidden'] = 'LOW' in line or 'MIN' in line, 'MIN' in line or 'NONE' in line
    single = {n['package'] for n in out if not n['group']}
    out = [n for n in out if (n['title'] or n['text']) and not n['hidden'] and n['package'] != OURS
           and not (n['group'] and n['package'] in single)]
    return sorted(out, key=lambda n: (n['quiet'], -n['when']))


def state(text):
    v = dict(line.split('=', 1) for line in text.split('\n') if '=' in line)
    if not v:
        return None
    volume = re.search(r'volume is (\d+) in range \[(\d+)\.\.(\d+)\]', v.get('volume', ''))
    level = re.search(r'\d+', v.get('battery', ''))
    return dict(bluetooth=v.get('bluetooth', '').strip() == '1', data=v.get('data', '').strip() == '1',
                dnd=v.get('dnd', '').strip() in ('1', '2', '3'), saver=v.get('saver', '').strip() == '1',
                dark=v.get('dark', '').strip().endswith('yes'),
                location=v.get('location', '').strip() not in ('', '0', 'null'), nfc=v.get('nfc', '').strip().endswith('=on'),
                volume=tuple(int(n) for n in volume.groups()) if volume else None,
                battery=int(level[0]) if level else None, charging=v.get('charging', '0').strip() not in ('', '0'),
                german=v.get('locale', '').startswith('de'))


class Notices:
    """Looks after `wanted` ('notices', 'controls' or None) in its own thread; `changed` is called when there's news."""

    def __init__(self, changed, log=print, shell=None, link=None, pixel=None):
        """link: the phone app (phonelink.py), for the flashlight. pixel: for a phone whose own pull-down
        we draw (looks.py), what asks for and reads all that's on that one (panels.py)."""
        self.changed, self.log = changed, log
        self.link, self.pixel = link, pixel
        self.own = {}               # what the Pixel's pull-down shows
        self.tools = False          # applist.jar is on the phone
        self.ask_media = False
        self.shell = shell or video.Shell()
        self.wanted = None
        self.list = None            # None: not asked yet
        self.state = None
        self.failed = False
        self.told = False           # has the open panel been told yet?
        self.jobs = queue.Queue()
        self.thread = None

    def want(self, panel):
        self.wanted, self.told = panel, False
        if panel:
            self.ask_media = True
            if self.thread is None:
                self.thread = threading.Thread(target=self._work, daemon=True)
                self.thread.start()
            self.jobs.put(None)

    @property
    def torch(self):
        """The flashlight: on, off, or None if we don't know."""
        return getattr(self.link, 'torch', None)

    def _torch(self):
        want = not self.link.torch
        self.link.send('torch %d' % want)
        for _ in range(20):                 # the phone says when it has changed
            time.sleep(0.05)
            if self.link.torch == want:
                break
        self.told = False

    def switch(self, name):
        if name == 'torch':
            if self.torch is not None:
                self.jobs.put(self._torch)
            return
        if name == 'saver' and self.wanted == 'notices':        # the tile on the Pixel's pull-down
            on = not self.own.get('saver')
            self.own = dict(self.own, saver=on)
        elif self.state is None:
            return
        else:
            on = self.state[name] = not self.state[name]
        self.log('controls: %s %s' % (name, 'on' if on else 'off'))
        self.jobs.put(SWITCHES[name][on])

    def volume(self, n):
        low, high = self.state['volume'][1:]
        n = max(low, min(high, n))
        if n != self.state['volume'][0]:
            self.state['volume'] = n, low, high
            self.jobs.put('cmd media_session volume --stream 3 --set %d' % n)

    def media(self, key):
        self.ask_media = True
        if key == 'play-pause' and self.own.get('media'):       # at once; then what it really did
            self.own = dict(self.own, media=dict(self.own['media'], playing=not self.own['media']['playing']))
        self.jobs.put('cmd media_session dispatch %s' % key)

    def _work(self):
        while True:
            try:
                job = self.jobs.get(timeout=FRESH if self.wanted else None)
            except queue.Empty:
                job = None
            try:
                if callable(job):
                    job()
                elif job:
                    while job.startswith('cmd media_session volume') and not self.jobs.empty() and \
                            str(self.jobs.queue[0]).startswith('cmd media_session volume'):
                        job = self.jobs.get()       # only where the slider is now
                    if self.shell.run(job + ' >/dev/null 2>&1; echo $?') != '0\n':
                        self.log('controls: the phone refused: %s' % job)
                    time.sleep(0.3)                 # it takes a moment to show
                if self.jobs.empty() and self.wanted:
                    self.look()
            except Exception as e:
                self.log('controls: %s' % type(e).__name__)

    def look(self):
        """The switches and the notifications: they're on both panels."""
        if self.pixel and self.wanted == 'notices':
            return self.look_pixel()
        before = self.list, self.state, self.failed
        s = self.shell.run(STATE)
        s = state(s) if s else None
        if not self.jobs.empty():
            return                                  # switched meanwhile: that answer is old
        self.failed = s is None
        self.state = s or self.state
        if self.wanted == 'controls' and not self.told:
            self.told = True
            self.changed()                          # the switches at once; the list takes the phone longer
        found = self.shell.run(LIST)
        if not self.jobs.empty():
            return
        self.failed = s is None or found is None
        if found is not None:
            self.list = parse(found)
        if (self.list, self.state, self.failed) != before or not self.told:
            self.told = True
            self.changed()

    def look_pixel(self):
        """Quick things first: what's playing takes the phone over a second to say, so it's only asked
        when the panel opens and after a key."""
        p, before = self.pixel, self.own
        quick, notes = self.shell.run(p.STATE), self.shell.run(p.NOTES)
        if not self.jobs.empty():
            return
        self.failed = quick is None or notes is None
        if not self.failed:
            self.own = dict(p.read_state(quick), notes=p.read_notes(notes), media=before.get('media'))
        if self.own != before or not self.told:
            self.told = True
            self.changed()
        if self.ask_media:
            self.ask_media = False
            if not self.tools:
                video.adb('push', str(applist.JAR), '/data/local/tmp/ps-tools.jar', timeout=20)
            out = self.shell.run(p.PLAYING) or ''
            self.tools = 'done' in out
            if self.tools and self.jobs.empty():
                self.own = dict(self.own, media=p.parse_media(out))
                self.changed()
