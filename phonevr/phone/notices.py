"""The phone's notifications and its quick switches, asked for and set over adb. They are only
kept in memory, and never written to the log."""
import queue
import re
import threading
import time

from phonevr.phone import video

FRESH = 3.0                 # seconds between looks while a panel is open
LIST = (r"dumpsys notification --noredact | sed -n '/^  Notification List:/,/^  [A-Z][A-Za-z ]*:$/p' | "
        r"grep -E '^    NotificationRecord\(|^      flags=|^ +when=|^ +android\.(title|text|bigText)=|^      mImportance='")
STATE = ('echo bluetooth=$(settings get global bluetooth_on); echo data=$(settings get global mobile_data); '
         'echo dnd=$(settings get global zen_mode); echo dark=$(cmd uimode night); '
         'echo location=$(settings get secure location_mode); echo nfc=$(dumpsys nfc 2>/dev/null | grep -m1 mState=); '
         'echo volume=$(cmd media_session volume --stream 3 --get 2>/dev/null | tail -1); '
         "echo battery=$(dumpsys battery | grep -m1 '^  level:'); echo charging=$(dumpsys battery | grep -c 'powered: true'); "
         'echo locale=$(getprop persist.sys.locale)')
# Not here: Wi-Fi and flight mode, which would cut off the Frame, and the torch, which adb can't switch.
SWITCHES = {'bluetooth': ('cmd bluetooth_manager disable', 'cmd bluetooth_manager enable'),
            'data': ('svc data disable', 'svc data enable'),
            'dnd': ('cmd notification set_dnd off', 'cmd notification set_dnd on'),
            'dark': ('cmd uimode night no', 'cmd uimode night yes'),
            'location': ('cmd location set-location-enabled false', 'cmd location set-location-enabled true'),
            'nfc': ('cmd nfc disable-nfc', 'cmd nfc enable-nfc')}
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
                dnd=v.get('dnd', '').strip() in ('1', '2', '3'), dark=v.get('dark', '').strip().endswith('yes'),
                location=v.get('location', '').strip() not in ('', '0', 'null'), nfc=v.get('nfc', '').strip().endswith('=on'),
                volume=tuple(int(n) for n in volume.groups()) if volume else None,
                battery=int(level[0]) if level else None, charging=v.get('charging', '0').strip() not in ('', '0'),
                german=v.get('locale', '').startswith('de'))


class Notices:
    """Looks after `wanted` ('notices', 'controls' or None) in its own thread; `changed` is called when there's news."""

    def __init__(self, changed, log=print, shell=None):
        self.changed, self.log = changed, log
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
            if self.thread is None:
                self.thread = threading.Thread(target=self._work, daemon=True)
                self.thread.start()
            self.jobs.put(None)

    def switch(self, name):
        if self.state is None:
            return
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
        self.jobs.put('cmd media_session dispatch %s' % key)

    def _work(self):
        while True:
            try:
                job = self.jobs.get(timeout=FRESH if self.wanted else None)
            except queue.Empty:
                job = None
            try:
                if job:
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
        """The switches always (battery and language are on both panels), the list if it's wanted."""
        before = self.list, self.state, self.failed
        s = self.shell.run(STATE)
        s = state(s) if s else None
        if not self.jobs.empty():
            return                                  # switched meanwhile: that answer is old
        found = self.shell.run(LIST) if self.wanted == 'notices' else ''
        self.failed = s is None or found is None
        self.state = s or self.state
        if self.wanted == 'notices' and found is not None:
            self.list = parse(found)
        if (self.list, self.state, self.failed) != before or not self.told:
            self.told = True
            self.changed()
