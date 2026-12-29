"""How the phone is turned, from its motion sensors (Android's game rotation vector). It
knows which way is down; its heading is arbitrary and drifts, so that comes from the dots
(light.py). The readings arrive through phonelink.py, already put onto our clock.
"""
import collections
import time

import numpy as np

from solve import log_rot, rodrigues

# Android's world frame (x east-ish, y north-ish, z up) -> SteamVR's (x right, y up, z back)
VR_FROM_ANDROID = np.array([[1.0, 0, 0], [0, 0, 1.0], [0, -1.0, 0]])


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

    def R_ahead(self, t):
        """The turn carried forward to time t at the rate it's turning now."""
        h = list(self.history)[-12:]
        (t0, R0), (t1, R1) = h[0], h[-1]
        if t1 - t0 < 0.01:
            return R1
        w = log_rot(R0.T @ R1) / (t1 - t0)              # turning rate, in the phone's own axes
        return R1 @ rodrigues(w * max(0.0, min(t - t1, 0.2)))
