"""Keeps the drawn phone from sliding about. The cameras' sightings jitter by a few millimetres, most
of all when only one of them sees the phone. Held still, the place and turn are smoothed strongly;
the faster the phone moves, the less, so that it doesn't lag behind (the "one euro" filter)."""
import numpy as np

from phonevr.tracking.solve import log_rot, rodrigues


class Steady:
    STILL = 1.2, 1.5            # Hz: how strongly it's smoothed at rest: place, turn
    LOOSEN = 110.0, 22.0        # Hz more per m/s, per rad/s
    SPEED = 1.5                 # Hz: how fast the speed itself is followed
    NOISE = 0.05, 0.10          # m/s, rad/s: speed that jitter alone makes: it doesn't count
    JUMP = 0.04, 0.35           # m, rad: this far off, it's somewhere else: go there at once
    GAP = 0.3                   # s

    def __init__(self):
        self.t = None
        self.off = np.zeros(2)          # for the log: sum of squares of what was smoothed away at rest
        self.n = 0

    def step(self, t, place, R):
        """The place and turn to draw at time t."""
        if self.t is None or not 0 <= t - self.t < self.GAP:
            return self._jump(t, place, R)
        dt, self.t = t - self.t, t
        if dt < 1e-4:
            return self.p, self.R
        # carried along at its smoothed speed first, or slow moves would lag; then towards the new sighting
        on, onR = self.p + self.v * dt, self.R @ rodrigues(self.w * dt)
        dp, dr = place - on, log_rot(onR.T @ R)
        if np.linalg.norm(dp) > self.JUMP[0] or np.linalg.norm(dr) > self.JUMP[1]:
            return self._jump(t, place, R)
        k = 1 - np.exp(-2 * np.pi * self.SPEED * dt)
        self.v += k * ((place - self.raw[0]) / dt - self.v)
        self.w += k * (log_rot(self.raw[1].T @ R) / dt - self.w)
        self.raw = place, R
        speed = np.linalg.norm(self.v), np.linalg.norm(self.w)
        a, b = (1 - np.exp(-2 * np.pi * (s + l * max(0.0, v - n)) * dt)
                for s, l, v, n in zip(self.STILL, self.LOOSEN, speed, self.NOISE))
        self.p, self.R = on + a * dp, onR @ rodrigues(b * dr)
        if speed[0] < 0.03 and speed[1] < 0.2:
            self.off += dp @ dp, dr @ dr
            self.n += 1
        return self.p, self.R

    def _jump(self, t, place, R):
        self.t, self.p, self.R, self.raw = t, place, R, (place, R)
        self.v, self.w = np.zeros(3), np.zeros(3)
        return place, R

    def report(self):
        """(mm, degrees) smoothed away while it was held still, since the last report."""
        mm, deg = np.sqrt(self.off / max(self.n, 1)) * (1000, 57.3)
        self.off, self.n = np.zeros(2), 0
        return mm, deg
