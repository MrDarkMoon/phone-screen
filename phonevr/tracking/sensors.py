"""How the phone is turned, from its motion sensors (Android's game rotation vector). It
knows which way is down; its heading is arbitrary and drifts, so that comes from the dots
(light.py). The readings arrive through phonelink.py, already put onto our clock.
"""
import collections
import time

import numpy as np

from phonevr.tracking.solve import log_rot, rodrigues

# Android's world frame (x east-ish, y north-ish, z up) -> SteamVR's (x right, y up, z back)
VR_FROM_ANDROID = np.array([[1.0, 0, 0], [0, 0, 1.0], [0, -1.0, 0]])

SLOW_TURN = 0.1        # rad/s: slower turning than this is mostly not carried forward


def quat_to_matrix(x, y, z, w):
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def yaw_matrix(a):
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, 0, s], [0, 1.0, 0], [-s, 0, c]])


class PhoneSensors:
    def __init__(self):
        self.when = 0.0             # our time at the last reading
        self.count = 0
        self.history = collections.deque(maxlen=400)    # (time, turn) for the last ~2 s; the turn's columns
                                                        # are the phone's axes: x screen-right, y screen-up, z out

    def rotation(self, t, x, y, z, w):
        """One reading at time t (our clock); w is -1 if the phone didn't send it."""
        if w < 0:
            w = np.sqrt(max(0.0, 1 - x * x - y * y - z * z))
        self.history.append((t, VR_FROM_ANDROID @ quat_to_matrix(x, y, z, w)))
        self.when = time.monotonic()
        self.count += 1

    def fresh(self, max_age=0.5):
        return bool(self.history) and time.monotonic() - self.when < max_age

    def R_at(self, t):
        """The turn nearest to time t (our clock)."""
        best = None
        for tt, R in reversed(list(self.history)):
            if best is None or abs(tt - t) < abs(best[0] - t):
                best = (tt, R)
            if tt < t:
                break
        return best[1]

    def turned(self, span=1.0):
        """How far the phone has turned in the last second or so (rad)."""
        h = list(self.history)
        if not h:
            return 0.0
        old = next(R for t, R in h if t >= h[-1][0] - span)
        return float(np.linalg.norm(log_rot(old.T @ h[-1][1])))

    def silent(self, t):
        """How much older than time t the newest reading is (s): the Wi-Fi stutters at times."""
        return t - self.history[-1][0]

    def R_ahead(self, t):
        """The turn carried forward to time t at the rate it's turning now (a straight line
        through the last 0.1 s; hardly at all if it's nearly still, so it doesn't shake)."""
        h = list(self.history)[-20:]
        t1, R1 = h[-1]
        if t1 - h[0][0] < 0.01:
            return R1
        T = np.array([tt for tt, _ in h]) - t1
        V = np.array([log_rot(R1.T @ R) for _, R in h])         # in the phone's own axes
        T0 = T - T.mean()
        w = T0 @ V / (T0 @ T0)                                  # turning rate, rad/s
        w *= (w @ w) ** 2 / ((w @ w) ** 2 + SLOW_TURN ** 4)
        return R1 @ rodrigues(w * max(-0.08, min(t - t1, 0.12)))
