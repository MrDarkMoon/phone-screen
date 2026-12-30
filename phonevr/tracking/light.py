"""Tracking by light alone: six steady dots on the phone's black screen (the app's `dots` command), seen by the headset's two big tracking cameras. The dots say where the
phone is and its heading; its tilt comes from its motion sensors.

    venv/bin/python -m phonevr.tracking.light      a made-up phone, moved about, with lamps and reflections
"""


import random
import time

import cv2
import numpy as np

from phonevr.phone import device
from phonevr.tracking import cameras, solve
from phonevr.tracking.sensors import yaw_matrix

# x, y from the screen's centre, and the dot's width: one in each corner, and one at each side, so
# a hand seldom leaves fewer than three. The top two are bigger: with the phone lying flat, that
# tells top from bottom. The side ones' heights are chosen so that no four dots look like another
# four, however the phone is turned (evenly spaced, they would).
# On a smaller screen they move in, clear of its edges and round corners. The app is told where they
# go as soon as it starts, so its own START needn't match.
def layout(screen_mm):
    w, h = screen_mm
    x, y = min(27.0, w / 2 - 8), min(68.0, h / 2 - 7)
    s = y / 68
    return ((-x, y, 8.0), (x, y, 8.0), (-x, -y, 6.0), (x, -y, 6.0), (-x, -12 * s, 6.0), (x, 36 * s, 6.0))


DOTS_MM = layout(device.current.screen_mm)      # the service saves the phone's size before this starts
DOTS = np.array([[x, y, 0.0] for x, y, _ in DOTS_MM]) / 1000
AT_FIRST = DOTS_MM


class Wander:
    """Moves all the lights together, too slowly to notice, so that none burns into an OLED screen:
    a sideways and an up-and-down swing that don't keep step, begun somewhere else every time."""
    EVERY = 10.0                            # s between steps, each about a quarter of a millimetre
    SWINGS = 37 * 60.0, 23 * 60.0           # s
    SPARE = 1.5                             # mm to leave to the screen's edge

    def __init__(self):
        self.began, self.last = [random.uniform(0, s) for s in self.SWINGS], 0.0

    def step(self, now):
        """True if the lights' places have changed."""
        if now - self.last < self.EVERY:
            return False
        self.last = now
        room = [max(0.0, side / 2 - max(abs(d[k]) + d[2] / 2 for d in AT_FIRST) - self.SPARE)
                for k, side in enumerate(device.current.screen_mm)]
        move(*(r * float(np.sin(2 * np.pi * (now + b) / s)) for r, b, s in zip(room, self.began, self.SWINGS)))
        return True


def move(dx, dy):
    global DOTS_MM, DOTS
    DOTS_MM = tuple((x + dx, y + dy, d) for x, y, d in AT_FIRST)
    DOTS = np.array([[x, y, 0.0] for x, y, _ in DOTS_MM]) / 1000


class Rest:
    """The lights go out while the phone lies about unseen, but for a short look every few seconds;
    picked up or touched, they're all back at once."""
    AFTER = 45.0                            # s without being found
    LOOK, ROUND = 1.5, 6.0                  # s lit, out of so many
    DARK = 'dots 0 0 0'

    def __init__(self):
        self.awake = time.monotonic()
        self.resting = False

    def update(self, now, found, stirred):
        """found: when the phone was last found; stirred: it's being moved or touched. True if the
        lights should be out now."""
        self.awake = max(self.awake, found, now if stirred else 0.0)
        idle = now - self.awake - self.AFTER
        self.resting = idle > 0 and idle % self.ROUND < self.ROUND - self.LOOK
        return self.resting


SURE = 4                            # finds in a row at the start before the heading is trusted
NEED = 3                            # this many of them, in their places, or it's not the phone
SAME = 0.020                        # s: pictures this close together are of the same moment


def spots(img, mask, most=40):
    """Small bright round patches: [(x, y, brightness, area)], those that stand
    out most from the dark around them first (a room can have many other bright spots)."""
    f = cv2.GaussianBlur(img, (3, 3), 0) & mask
    peak = int(f.max())
    if peak < 70:
        return []
    _, bw = cv2.threshold(f, max(60, 0.45 * peak), 255, cv2.THRESH_BINARY)
    n, lab, st, _ = cv2.connectedComponentsWithStats(bw)
    out = []
    for k in range(1, n):
        x, y, w, h, area = st[k]
        if not 3 <= area <= 900 or max(w, h) > 3.5 * min(w, h) or area < 0.45 * w * h:
            continue
        # in the dark the lens rim glows, and the mask's edge cuts that into bits like dots
        if not mask[max(0, y - 2):y + h + 2, max(0, x - 2):x + w + 2].all():
            continue
        patch = f[y:y + h, x:x + w].astype(float) * (lab[y:y + h, x:x + w] == k)
        s = patch.sum()
        # a dot on a black screen: dark just around it
        p = max(4, max(w, h) // 2)
        y0, x0 = max(0, y - p), max(0, x - p)
        around = f[y0:y + h + p, x0:x + w + p]
        dark = float(np.median(around))
        if np.percentile(around, 15) > 0.5 * patch.max():
            continue
        out.append(((patch.sum(0) @ np.arange(x, x + w)) / s, (patch.sum(1) @ np.arange(y, y + h)) / s, patch.max(), area, patch.max() - 2 * dark))
    return [q[:4] for q in sorted(out, key=lambda q: -q[4])[:most]]


def look(cams, where=None):
    """What the cameras (cameras.Cameras) see that may be a dot: one dict per camera with a new
    picture and anything bright in it. where(camera, time): the part of the picture to look at
    (x0, y0, x1, y1), or None for all of it."""
    out = []
    for cam, image, t in cams.new():
        box, mask = where and where(cam, t), cameras.lens_mask(cam)
        if box:
            x0, y0, x1, y1 = box
            s = [(x + x0, y + y0, b, a) for x, y, b, a in spots(image[y0:y1, x0:x1], mask[y0:y1, x0:x1])]
        else:
            s = spots(image, mask)
        if s:
            s = np.array(s)
            out.append(dict(t=t, rays=cam.rays(s[:, :2]), origin=cam.origin, bright=s[:, 2], size=s[:, 3],
                            image=image, cam=cam))
    return out


class DotSwitch:
    """Which dots are lit: one under a finger goes dark, so the finger can be seen there, and
    comes back when the finger has gone. Never so many that too few are left to track by."""
    ON_AT, OFF_AT = 17.0, 11.0          # mm from the dot's middle to the finger
    CLEAR = 0.12                        # s: the finger must be gone this long
    LEAST = 0.25                        # s: no quicker flicker than this
    MOST = 2                            # dark at once
    START = frozenset(range(3, len(DOTS_MM)))   # dark at first: the other three, an L, fit only one way round
    UNUSED = frozenset()                # dots never lit (to try fewer of them)

    def __init__(self):
        self.off = self.START
        self.started = False
        self.rest = 0.0
        self.since = [0.0] * len(DOTS_MM)
        self.near = [0.0] * len(DOTS_MM)
        self.covered = [0] * len(DOTS_MM)

    def update(self, now, over, lit, touches, lost):
        """over: mm from each dot to the hand; lit: seen shining; touches: [(x, y)] mm on the
        screen; lost: s without tracking. Returns True if the dots to show have changed."""
        if not self.started:
            return False
        n = len(DOTS_MM)
        d = [min([over[k]] + [float(np.hypot(x - tx, y - ty)) for tx, ty in touches])
             for k, (x, y, _) in enumerate(DOTS_MM)]
        off = set(self.off - self.UNUSED)
        if lost > 0.35 and off:         # the others aren't enough just now: these are needed
            self.rest = now + 1.0
        for k in list(off):
            if d[k] < self.ON_AT:
                self.near[k] = now
            if now < self.rest or (now - self.near[k] >= self.CLEAR and now - self.since[k] >= self.LEAST):
                off.discard(k)
                self.since[k], self.covered[k] = now, 0
        on = [k for k in range(n) if k not in self.off and k not in self.UNUSED]
        seen = sum(lit[k] for k in on)
        for k in range(n):              # hidden while the others show: it's under the finger already
            self.covered[k] = self.covered[k] + 1 if k in on and not lit[k] and seen >= max(NEED, len(on) - 2) else 0
        room = min(self.MOST, n - len(self.UNUSED) - NEED)
        for k in sorted(on, key=lambda k: d[k]):
            if len(off) >= room or now < self.rest:
                break
            if (d[k] <= self.OFF_AT or self.covered[k] >= 3) and now - self.since[k] >= self.LEAST:
                off.add(k)
                self.since[k] = self.near[k] = now
        off = frozenset(off | self.UNUSED)
        if off == self.off:
            return False
        self.off = off
        return True

    def found(self):
        """Which way round the phone is, is sure now: the other dots may shine too."""
        self.started, self.off = True, self.UNUSED

    def line(self):
        return 'dots ' + ' '.join('%g %g %g' % d for k, d in enumerate(DOTS_MM) if k not in self.off)


def cross(o1, d1, o2, d2):
    """Where two rays meet: (middle point, gap between them), or None if behind either."""
    w, b = o1 - o2, d1 @ d2
    den = 1 - b * b
    if den < 1e-6:
        return None
    s = (b * (d2 @ w) - d1 @ w) / den
    t = (d2 @ w - b * (d1 @ w)) / den
    if s < 0.05 or t < 0.05:
        return None
    p, q = o1 + s * d1, o2 + t * d2
    return (p + q) / 2, float(np.linalg.norm(p - q))


class DotFinder:
    """Where the phone is and which way it points, from its dots and the motion sensors.

    The sensors know the phone's tilt; only its heading (the turn about the vertical) is
    unsure. Every sighting fits the screen's centre and that heading together, leaning on
    where they were a moment ago, so one camera is still of use. Two rules keep
    wrong guesses out: at least three of the dots must be seen, at their real distances
    from each other, and the screen they are on must face the camera."""
    KEEP = 0.7                          # s without the dots before looking everywhere
    SPAN = 0.010                        # m: how far off two dots' distance apart may measure
    PLACE = 0.008                       # m: how far off its place among the others a dot may be
    RAY = 0.003                         # rad: how far to trust a spot's direction
    DRIFT = np.radians(2.0)             # the heading's own wandering, per square root of a second
    SLIP = 0.05                         # ...and this share of every turn (quick turns throw the sensors off)

    def __init__(self):
        self.last = None                # (time, centre)
        self.sure = 0                   # finds since the start: it takes a few to trust the heading
        self.vel = np.zeros(3)
        self.yaw, self.yaw_var = 0.0, np.radians(30) ** 2
        self.why = 'no dot'
        self.dark = frozenset()         # dots that are switched off (DotSwitch)
        self.held = 0.0                 # when a dot was last seen just where it should be, others covered
        self.S = None                   # the sensors' turn at the last find
        self.tilt = np.eye(3)           # what to add to it while the sensors are silent, as the dots show
        self.lean = self.off = 0.0
        self.R = None                   # the phone's whole turn at the last find

    @staticmethod
    def facing(R, centre, eye):
        """How squarely the screen faces this eye: 1 straight on, below 0 its back."""
        u = eye - centre
        return float(R[:, 2] @ u / np.linalg.norm(u))

    def window(self, cam, head, t):
        """The part of this camera's picture the phone must be in, if it was seen just now."""
        if self.last is None or not -0.02 < t - self.last[0] < 0.12:
            return None
        c = (self.last[1] + self.vel * (t - self.last[0]) - head[:3, 3]) @ head[:3, :3] - cam.origin
        far = np.linalg.norm(c)
        if far < 0.2:
            return None
        side, up = solve.tangent(c[None] / far)[0] * 0.15
        uv, _ = cam.project(np.array([c + a * side + b * up for a in (-1, 0, 1) for b in (-1, 0, 1)]) + cam.origin)
        if not np.isfinite(uv).all():
            return None
        x0, y0 = np.maximum(uv.min(0), 0).astype(int)
        x1, y1 = np.minimum(uv.max(0) + 1, (cam.width, cam.height)).astype(int)
        return (x0, y0, x1, y1) if x1 - x0 > 60 and y1 - y0 > 60 else None

    def find(self, obs, heads, times, S, silent=0.0):
        """S: the phone's turn from its sensors, heading unknown; silent: how much older than the
        pictures it is (s): then the dots must give the tilt too. Returns (time, centre,
        covariance, cameras, dots) and keeps the heading in self.yaw, or None."""
        t = float(np.mean(times))
        W = [(H[:3, :3] @ o['origin'] + H[:3, 3], o['rays'] @ H[:3, :3].T, o['bright'], o['size'])
             for o, H in zip(obs, heads)]
        together = len(W) == 2 and abs(times[0] - times[1]) < SAME
        self.free = silent > 0.05
        if not self.free:
            self.tilt = np.eye(3)
        S = self.tilt @ S
        self.why = 'no dot'
        fresh = self.last is not None and t - self.last[0] < self.KEEP
        if fresh:
            dt = max(0.0, t - self.last[0])
            r = self._follow(W, t, dt, S)
            if r is not None:
                return r
        if self.last is not None:       # not tracking, but is the phone still where it was?
            want = self.last[1] + DOTS @ (yaw_matrix(self.yaw) @ S).T
            for o, d, _, _ in W:
                v = want - o
                far = np.linalg.norm(v, axis=1)
                if (np.linalg.norm(d[None] - (v / far[:, None])[:, None], axis=2) * far[:, None]).min() < 0.012:
                    self.held = t
        if fresh:
            if dt < 0.15:
                return None             # a frame or two without them is nothing: don't go looking yet
        r = self._search(W, t, S) if together else None
        if r is None and self.sure < SURE:
            self.sure = 0
        return r

    def _more(self):
        """How many dots it takes with little else to go by: one more, if enough are lit."""
        return NEED + 1 if len(DOTS) - len(self.dark) > NEED + 1 else NEED

    def _follow(self, W, t, dt, S):
        guess = self.last[1] + self.vel * min(dt, 0.1)
        R = yaw_matrix(self.yaw) @ S
        turned = np.linalg.norm(solve.log_rot(self.S.T @ S)) if self.S is not None else 0.0
        var = self.yaw_var + self.DRIFT ** 2 * dt + (self.SLIP * turned) ** 2
        gate = 0.035 + 0.8 * dt
        picks = []
        for o, r, _, _ in W:
            v = guess + DOTS @ R.T - o
            dist = np.linalg.norm(v, axis=1)
            shift = r[None] * dist[:, None, None] - v[:, None]          # dot k to spot q, metres
            miss = np.linalg.norm(shift, axis=2)
            best = None
            for k in self.dark:
                shift[k] = miss[k] = 9.0
            for k, q in zip(*np.nonzero(miss < gate)):
                # if this spot is this dot, the others have moved the same way: who agrees?
                rest = np.linalg.norm(shift - shift[k, q], axis=2)
                near = rest.argmin(axis=1)
                got = [(a, near[a]) for a in range(len(DOTS)) if rest[a, near[a]] < self.PLACE + 0.02 * miss[k, q] / gate]
                if len({q for _, q in got}) < len(got):
                    continue
                cost = sum(rest[a, b] for a, b in got) / self.PLACE + miss[k, q] / gate - 2.5 * len(got)
                if best is None or cost < best[0]:
                    best = (cost, got)
            if best and len(best[1]) >= 2:
                picks += [(o, r[q], k) for k, q in best[1]]
        seen = len({k for _, _, k in picks})
        if seen < (NEED if dt < 0.15 else self._more()):
            self.why = 'only %d dots' % seen
            return None
        return self._fit(picks, t, S, guess, self.yaw, var, 0.03 + 0.5 * dt)

    def _search(self, W, t, S):
        """Nothing to go by but the picture: spots laid out as the dots are, tilted as the
        sensors say, on a screen that faces us."""
        (o1, r1, _, z1), (o2, r2, _, z2) = W
        P, ij, size, gap = [], [], [], []
        for i, d1 in enumerate(r1):
            for j, d2 in enumerate(r2):
                c = cross(o1, d1, o2, d2)
                if c and c[1] < 0.008 and 0.12 < np.linalg.norm(c[0] - o1) < 1.2:
                    P.append(c[0])
                    ij.append((i, j))
                    size.append(np.sqrt(z1[i] * z2[j]) * np.linalg.norm(c[0] - o1) ** 2)
                    gap.append(c[1])
        if len(P) < NEED:
            return None
        if len(P) > 40:                 # a crowd: the ones both cameras agree on best
            keep = np.argsort(gap)[:40]
            P, ij, size = ([x[q] for q in keep] for x in (P, ij, size))
        P, eye, best = np.array(P), (o1 + o2) / 2, None
        apart = np.linalg.norm(P[:, None] - P[None], axis=2)
        slope = (P[:, None, 1] - P[None, :, 1]) / np.maximum(apart, 1e-6)
        shining = [k for k in range(len(DOTS)) if k not in self.dark]
        need = self._more()
        for k in shining:
            for l in shining[shining.index(k) + 1:]:
                x = DOTS[k] - DOTS[l]
                span = np.linalg.norm(x)
                e = S @ x / span
                for a, b in zip(*np.nonzero((np.abs(apart - span) < self.SPAN) & (np.abs(slope - e[1]) < 0.2))):
                    u = (P[a] - P[b]) / apart[a, b]
                    yaw = self.yaw
                    if min(np.hypot(u[0], u[2]), np.hypot(e[0], e[2])) > 0.25:
                        yaw = float(np.arctan2(u[0] * e[2] - u[2] * e[0], u[0] * e[0] + u[2] * e[2]))
                    R = yaw_matrix(yaw) @ S
                    c = (P[a] + P[b]) / 2 - R @ (DOTS[k] + DOTS[l]) / 2
                    if self.facing(R, c, eye) < 0.1:
                        continue
                    off = np.linalg.norm(c + DOTS @ R.T - P[:, None], axis=2)       # spot, dot
                    who = off.argmin(axis=0)
                    got = [(d, who[d]) for d in shining if off[who[d], d] < 0.012]
                    if len({q for _, q in got}) < need or len({q for _, q in got}) < len(got):
                        continue
                    top = [size[q] for d, q in got if DOTS[d][1] > 0.05]
                    low = [size[q] for d, q in got if DOTS[d][1] < -0.05]
                    turn = abs((yaw - self.yaw + np.pi) % (2 * np.pi) - np.pi)
                    if self.sure < SURE:
                        turn = 0.0              # no heading to hold on to yet
                    cost = (sum(off[q, d] for d, q in got) / 0.012 + turn / np.radians(60) - 3 * len(got)
                            + (1.0 if top and low and np.mean(top) < np.mean(low) else 0.0))
                    if best is None or cost < best[0]:
                        best = (cost, got, c, yaw, turn)
        if best is None:
            return None
        _, got, c, yaw, turn = best
        picks = [p for d, q in got for p in ((o1, r1[ij[q][0]], d), (o2, r2[ij[q][1]], d))]
        return self._fit(picks, t, S, c, yaw, max(np.radians(10), turn) ** 2, 0.05, again=True)

    def _fit(self, picks, t, S, c0, yaw0, yaw_var, loose, again=False):
        """Centre and heading together (Gauss-Newton), each held to its guess as far as it's sure."""
        O = np.array([p[0] for p in picks])
        D = np.array([p[1] for p in picks])
        X = DOTS[[p[2] for p in picks]] @ S.T           # the dots about the centre, before the heading
        # the sensors have gone quiet: the phone's own turning since then comes from the dots (all of
        # it, if there are enough of them), kept apart from the sensors' heading, which stays as it was
        # Otherwise the dots may still put the sensors' tilt right by a degree or two.
        turning = self.last is not None and not again
        allround = len({p[2] for p in picks}) > NEED
        T = solve.tangent(D)
        weigh = np.r_[np.full(3, 1 / loose), 1 / np.sqrt(yaw_var)]
        if turning:
            most = 0.01 + 2.0 * min(t - self.last[0], 0.1)
            if self.free:
                weigh[3] = 1 / np.radians(0.1)
            weigh = np.r_[weigh, 1 / (most if self.free else 1e-4),
                          np.full(2, 1 / (1e-4 if not allround else most if self.free else np.radians(1.5)))]

        def leaning(q):
            return solve.rodrigues(np.array([q[5], q[4], q[6]])) if turning else np.eye(3)

        def residual(q):
            v = X @ (yaw_matrix(yaw0 + q[3]) @ leaning(q)).T + c0 + q[:3] - O
            v /= np.linalg.norm(v, axis=1, keepdims=True)
            return np.r_[np.einsum('nij,nj->ni', T, v).ravel() / self.RAY, q * weigh]

        n = len(weigh)
        q = np.zeros(n)
        for _ in range(4):
            r0 = residual(q)
            J = np.stack([(residual(q + h) - r0) / 1e-6 for h in np.eye(n) * 1e-6], axis=1)
            q = q - np.linalg.solve(J.T @ J, J.T @ r0)
        seen = residual(q)[:-n]
        if np.sqrt(np.mean(seen ** 2)) > 2.5 or np.abs(seen).max() > 5:           # they can't all be the dots
            self.why, self.off = 'spots that do not fit', float(np.abs(seen).max())
            return None
        C = np.linalg.inv(J.T @ J)
        centre, yaw = c0 + q[:3], yaw0 + q[3]
        S = leaning(q) @ S
        R = yaw_matrix(yaw) @ S
        if min(self.facing(R, centre + R @ DOTS[p[2]], p[0]) for p in picks) < 0.03:
            self.why = 'not facing'                     # a dot can't be seen on a screen that's turned away
            return None
        if not again and self.last is not None and 0.005 < t - self.last[0] < 0.2:
            v = (centre - self.last[1]) / (t - self.last[0])
            self.vel = 0.5 * self.vel + 0.5 * v * min(1.0, 2.0 / max(np.linalg.norm(v), 1e-6))
        elif again or self.last is None or t - self.last[0] >= 0.2:
            self.vel = np.zeros(3)
        self.last, self.S, self.R = (t, centre), S, R
        self.tilt = leaning(q) @ self.tilt
        self.lean = float(np.degrees(np.linalg.norm(q[4:]))) if turning else 0.0     # how far the sensors' tilt was put right
        self.yaw = float((yaw + np.pi) % (2 * np.pi) - np.pi)
        self.sure += 1
        self.yaw_var = float(max(C[3, 3], np.radians(0.3) ** 2))
        cams = len({tuple(p[0]) for p in picks})
        return t, centre, C[:3, :3] + np.eye(3) * 0.0015 ** 2, cams, len({p[2] for p in picks})


def selftest():
    cams = {n: c for n, c in cameras.calib.load().items() if n in cameras.SENSORS.values()}
    rng = np.random.default_rng(3)
    find, rows, lost, quiet = DotFinder(), [], [], []
    find.dark = DotSwitch.START         # as at a real start: three dots, and no idea of the heading
    lamp, true_yaw = np.array([0.5, 0.7, -1.5]), 0.9
    for k in range(240):
        t = k / 30
        H = np.eye(4)
        H[:3, :3] = solve.rodrigues(np.array([0.1 * np.sin(t), 0.15 * np.sin(1.3 * t), 0]))
        H[:3, 3] = [0.03 * np.sin(t), 0, 0]
        c = np.array([0.12 * np.sin(2 * t), -0.2 + 0.05 * np.sin(3 * t), -0.4 + 0.06 * np.cos(1.7 * t)])
        R = solve.rodrigues(np.array([0, 0.5 * np.sin(1.1 * t), 0])) @ solve.rodrigues(
            np.array([-0.6 + 0.4 * np.sin(1.4 * t), 0, 0])) @ solve.rodrigues(np.array([0, 0, 0.6 * np.sin(0.9 * t)]))
        if not 208 < k < 226:               # the sensors go silent for half a second, while the phone turns
            S, heard = yaw_matrix(true_yaw).T @ solve.rodrigues(rng.normal(0, 0.008, 3)) @ R, t
        shine = c + R @ np.array([0.02 * np.sin(5 * t), -0.03, 0])
        both_gone, obs = 100 < k < 104 or 170 < k < 200, []
        for n, cam in cams.items():
            if both_gone or (60 < k < 70 and n == 'slam_left'):
                continue                    # out of one camera's view, or out of both
            img = np.clip(rng.normal(25, 3, (cam.height, cam.width)), 0, 255).astype(np.uint8)

            def px(X):
                uv, depth = cam.project((np.atleast_2d(X) - H[:3, 3]) @ H[:3, :3])
                return uv
            w, h = 0.035, 0.078
            cv2.fillPoly(img, [np.round(px(c + np.array([[-w, -h, 0], [w, -h, 0], [w, h, 0], [-w, h, 0]]) @ R.T)).astype(np.int32)], 8)
            if find.sure >= SURE:
                find.dark = DotSwitch.UNUSED
            # a thumb over one dot, then two (one of them switched off), then a hand over all but two
            gone = find.dark or ({3} if 40 < k < 58 else {3, 5} if 75 < k < 95 else set(range(2, len(DOTS))) if 130 < k < 150 else set())
            for X, rad, v in [(c + R @ x, 4 if x[1] > 0.05 else 3, 250) for q, x in enumerate(DOTS) if q not in gone] + [
                    (lamp, 9, 255), (shine + rng.normal(0, 0.01, 3), 2, 150)]:
                cv2.circle(img, tuple(int(round(q * 16)) for q in px(X)[0]), rad * 16, v, -1, cv2.LINE_AA, 4)
            x0, y0, x1, y1 = find.window(cam, H, t) or (0, 0, cam.width, cam.height)
            s = [(x + x0, y + y0, b, a) for x, y, b, a in spots(img[y0:y1, x0:x1], cameras.lens_mask(cam)[y0:y1, x0:x1])]
            if s:
                s = np.array(s)
                obs.append(dict(rays=cam.rays(s[:, :2]), origin=cam.origin, bright=s[:, 2], size=s[:, 3]))
        r = find.find(obs, [H] * len(obs), [t] * len(obs), S, t - heard) if obs else None
        if r is None:
            lost.append(k)
        else:
            if 208 < k < 226:
                quiet.append(np.degrees(np.linalg.norm(solve.log_rot(find.R.T @ R))))
            rows.append((k, 1e3 * np.linalg.norm(r[1] - c), abs(np.degrees((find.yaw - true_yaw + np.pi) % (2 * np.pi) - np.pi)), r[3], r[4]))
    a = np.array(rows)
    late = a[a[:, 0] > 15]
    print('centre error median %.1f mm, worst %.1f; heading error median %.1f deg, worst %.1f; found %d of %d; not found: %s'
          % (np.median(late[:, 1]), late[:, 1].max(), np.median(late[:, 2]), late[:, 2].max(), len(a), 240, lost))
    print('while the sensors were silent: found %d of 17, turn off by %.1f deg median, %.1f worst' % (len(quiet), np.median(quiet), max(quiet)))
    assert len(quiet) > 14 and max(quiet) < 8
    k = set(a[:, 0])
    assert not k & set(range(134, 150)) and {151, 152, 153} & k and len(k & set(range(41, 58))) > 14
    assert np.median(late[:, 1]) < 4 and late[:, 1].max() < 40 and late[:, 2].max() < 8 and len(lost) < 60
    print('self-test passed')


if __name__ == '__main__':
    selftest()
