"""Where the phone is now, from the cameras' sightings (a Kalman filter on position and
velocity). Each sighting is from a moment ago; the estimate is carried forward to the
moment the screen is drawn for. The phone's accelerometer was tried here and made it worse.
"""
import numpy as np

ACCEL_NOISE = 8.0           # m/s^2: how suddenly a hand moves the phone
SLOW = 0.02                 # m/s: below this it's held still, not carried forward (steadier in the hand)
VEL_DAMP = 0.5              # 1/s: velocity fades
MAX_AHEAD = 0.11            # s: never carry the estimate further than this past the last sighting
MAX_BACK = 0.08             # s: nor further back than this before it


class PositionFusion:
    def __init__(self):
        self.reset()

    def reset(self):
        self.t = self.x = self.P = None         # x: position, velocity
        self.far = 0                            # sightings in a row far off the track

    def _start(self, t, pos, cov):
        self.t, self.x, self.far = t, np.r_[pos, 0, 0, 0], 0
        self.P = np.diag([float(np.trace(cov) / 3)] * 3 + [0.25] * 3)

    def sight(self, t, pos, cov):
        """The phone's centre at time t, with its 3x3 covariance."""
        if self.x is None or t - self.t > 1.0:
            return self._start(t, pos, cov)
        dt = min(max(t - self.t, 0.0), 0.1)
        F = np.eye(6)
        F[:3, 3:] = np.eye(3) * dt
        F[3:, 3:] *= np.exp(-VEL_DAMP * dt)
        G = np.vstack([np.eye(3) * 0.5 * dt * dt, np.eye(3) * dt])
        x, P = F @ self.x, F @ self.P @ F.T + G @ G.T * ACCEL_NOISE ** 2
        S = P[:3, :3] + cov
        y = pos - x[:3]
        if y @ np.linalg.solve(S, y) > 50:      # far off the track: the odd one out, or a jump
            self.far += 1
            if self.far >= 4:
                self._start(t, pos, cov)        # several in a row: it really is somewhere else
            return
        K = P[:, :3] @ np.linalg.inv(S)
        self.t, self.x, self.far = t, x + K @ y, 0
        self.P = P - K @ P[:3]

    def position(self, t):
        """The centre at time t (now, or a little ahead), or None."""
        if self.x is None:
            return None
        v = self.x[3:]
        return self.x[:3] + v * ((v @ v) ** 2 / ((v @ v) ** 2 + SLOW ** 4)) * min(max(t - self.t, -MAX_BACK), MAX_AHEAD)
