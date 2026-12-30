"""How bright the phone's screen has to be: no brighter than the cameras need, which spares its eyes
and its OLED. It's dim as soon as the phone is found, and goes down in steps while the lights are
found well. Lost right after a step or again and again, it goes back up. Whenever the phone is lost,
it's full light until it's found again. The level is kept in FILE."""
from pathlib import Path

FILE = Path.home() / '.config/phone-screen/brightness'
FIRST, LEAST = 0.35, 0.08   # to begin with (a Galaxy S25 Ultra was found as well as at full light), and at the least
LOST = 0.7                  # s
CALM = 15.0                 # s of good finding before a darker step
QUICK = 4.0                 # s: lost this soon after dimming, it may have been the dimming


class Dimmer:
    def __init__(self, log=print, file=FILE):
        self.log, self.file = log, file
        try:
            self.level = min(1.0, max(LEAST, float(file.read_text())))
        except (OSError, ValueError):
            self.level = FIRST
        self.now_at, self.since = 1.0, 0.0
        self.calm, self.got, self.missed = 0.0, 0, 0
        self.bad = 0.0              # a level that was too dark: stay above it
        self.strikes = 0

    def sample(self, now, dots):
        """One moment's camera pictures: how many lights they found."""
        self.got += dots > 0
        self.missed += dots == 0

    def _set(self, b, now):
        self.now_at, self.since, self.calm = b, now, now
        self.got = self.missed = 0
        return b

    def _keep(self, level, why):
        self.level = level
        self.log('brightness %.2f: %s' % (level, why))
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            self.file.write_text('%.2f\n' % level)
        except OSError:
            pass

    def update(self, now, seen):
        """The brightness to set now, or None to leave it. seen: when the phone was last found."""
        if now - seen > LOST:
            if self.now_at == 1:
                return None
            if now - self.since < QUICK:
                self.strikes += 1
                if self.strikes >= 2:       # once may be a turned hand
                    self.strikes = 0
                    self.bad = max(self.bad, self.level)
                    self._keep(min(1.0, self.level * 1.4), 'lost at less')
            return self._set(1.0, now)
        if self.now_at != self.level:
            return self._set(self.level, now) if now - self.since > 0.5 else None
        if now - self.calm > CALM:
            well = self.got > 0.9 * (self.got + self.missed)
            self.calm, self.got, self.missed = now, 0, 0
            self.strikes = 0
            lower = max(LEAST, self.level * 0.8)
            if well and lower < self.level and lower > self.bad * 1.2:
                self._keep(lower, 'found well at more')
                return self._set(self.level, now)
        return None
