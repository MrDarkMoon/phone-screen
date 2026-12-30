"""The phone: its screen's real size, as its app reports it (the hello line), so nothing
here is fixed to one phone. The last phone seen is kept in ~/.config/phone-screen/phone.json.
With nothing known yet, the numbers are a Pixel 9 Pro XL's, the phone this was made on.
"""
import json
from pathlib import Path

FILE = Path.home() / '.config/phone-screen/phone.json'

# as the phone itself reports it (dumpsys display): 70.00 x 156.00 mm
DEFAULT = dict(
    name='Pixel 9 Pro XL (default)',
    px=(1008, 2244),
    xdpi=365.76, ydpi=365.369,
    dpi=360,                                        # Android's density, for the apps' display
)


def _num(s, kind=float):
    try:
        return kind(s)
    except ValueError:
        return None


class Phone:
    def __init__(self, d=None):
        d = dict(DEFAULT, **(d or {}))
        self.name = d['name']
        self.px = tuple(int(v) for v in d['px'])
        self.xdpi, self.ydpi = float(d['xdpi']), float(d['ydpi'])
        self.dpi = int(d['dpi'])

    def as_dict(self):
        return dict(name=self.name, px=list(self.px), xdpi=self.xdpi, ydpi=self.ydpi, dpi=self.dpi)

    def __eq__(self, other):
        return isinstance(other, Phone) and self.as_dict() == other.as_dict()

    # ---- what the rest of the code uses

    @property
    def screen_mm(self):
        return (self.px[0] / self.xdpi * 25.4, self.px[1] / self.ydpi * 25.4)

    @property
    def screen_m(self):
        w, h = self.screen_mm
        return (w / 1000, h / 1000)

    @property
    def display(self):
        """The apps' virtual display for scrcpy: the real screen's shape, and apps as large as there. At
        most 1950 pixels long: the video has fewer anyway, and Samsung's app list and task bar, which
        have a fixed size in pixels, come out larger."""
        s = min(1.0, 1950 / max(self.px))
        w, h = (int(v * s) // 2 * 2 for v in self.px)
        return '%dx%d/%d' % (w, h, round(self.dpi * s))

    @property
    def plain(self):
        """Leave Android's launcher off the apps' display? Samsung's is the DeX desktop: with it there, apps
        start as in DeX, with its task bar. Ours does without: it has its own home screen and app list."""
        return self.name.startswith('SM-')

    # ---- from the app

    @classmethod
    def from_hello(cls, words):
        """The app's hello line: hello W H XDPI YDPI [key=value ...]. Returns (phone, notes),
        notes saying what was left at its default and why."""
        d, notes = {}, []
        if len(words) >= 5:
            w, h, xd, yd = _num(words[1], int), _num(words[2], int), _num(words[3]), _num(words[4])
            if w and h and xd and yd:
                d.update(px=(w, h), xdpi=xd, ydpi=yd)
        for kv in words[5:]:
            k, _, v = kv.partition('=')
            try:
                if k == 'px':
                    d['px'] = tuple(int(x) for x in v.split('x'))
                elif k == 'dpi':
                    d['dpi'] = int(v)
                elif k == 'name':
                    d['name'] = v.replace('_', ' ')
            except ValueError:
                notes.append('could not read %s' % kv)
        if 'name' not in d:
            d['name'] = 'phone'
        p = cls(d)
        w, h = p.screen_mm
        if not (35 < w < 130 and 70 < h < 260):     # a panel that reports a wrong density
            notes.append('screen %.0f x %.0f mm looks wrong: using the default size' % (w, h))
            p.xdpi, p.ydpi = p.px[0] / DEFAULT['px'][0] * DEFAULT['xdpi'], p.px[1] / DEFAULT['px'][1] * DEFAULT['ydpi']
        return p, notes

    def describe(self):
        return '%s: %dx%d px, %.1f x %.1f mm' % (self.name, *self.px, *self.screen_mm)

    # ---- kept between runs

    @classmethod
    def load(cls):
        try:
            return cls(json.loads(FILE.read_text()))
        except (OSError, ValueError, KeyError, TypeError):
            return cls()

    def save(self):
        FILE.parent.mkdir(parents=True, exist_ok=True)
        FILE.write_text(json.dumps(self.as_dict(), indent=1))


current = Phone.load()          # the phone in use; phonelink.py replaces it when the app says hello
