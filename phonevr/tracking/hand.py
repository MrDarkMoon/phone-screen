"""Your real hand over the phone, for the VR screen: with the phone's screen black (light.py),
whatever is in front of it stands out in the headset's camera pictures. Each picture is laid
flat onto the phone's screen, the hand is cut out, and shown() paints it onto the VR picture.

A hand is told from everything else by its outline. The glass mirrors the finger, the headset's own
infrared lamps and the room, and some of that is as bright as a hand; but it's soft, and a finger's
edge is sharp. So the outline is looked for at every brightness, and the sharpest one counts.

A finger that touches the glass is in the same place for both cameras; held above it, the two views
part a little, and the outline is drawn half way between them.
"""
import pickle
import time
from pathlib import Path

import cv2
import numpy as np

from phonevr.phone import device
from phonevr.tracking import light

STEP = 1.0                      # mm per pixel of the flat picture
RECORD = Path.home() / '.local/state/phone-screen/record-hand'      # while this file is new, the pictures are kept beside it
RECORD_FOR = 45.0               # s
LEVELS = range(24, 246, 13)     # grey levels at which outlines are looked for
SHARP = 11.0                    # grey levels per mm: how steep a hand's edge is, on average...
STILL_SHARP = 7.5               # ...and where there was a hand a moment ago
PROVE = 3                       # pictures: something new must be there for so long before it's drawn
KEEP = 4                        # pictures: a hand that's lost for no longer never went away


class Hand:
    def __init__(self):
        self.phone = None
        self.version = 0
        self.came = self.pictures = self.there = 0      # for the log: how often the hand appeared, and in how many pictures
        self.cut = None         # (how solid 0-1, brightness 0-1), portrait, or None: no hand

    def _layout(self):
        self.phone = device.current
        w, h = self.phone.screen_mm
        x = np.arange(-w / 2 + STEP / 2, w / 2, STEP)
        y = np.arange(h / 2 - STEP / 2, -h / 2, -STEP)
        X, Y = np.meshgrid(x, y)
        self.shape = X.shape
        self.pts = np.stack([X.ravel(), Y.ravel(), np.zeros(X.size)], axis=1) / 1000
        # the dots shine: their places are filled in from around them, and near them it takes more
        # to be a hand. A dot that's dark (switched off, or under the finger) is no trouble at all.
        self.grid = X, Y
        self.moved()
        self.over = [1e3] * len(light.DOTS_MM)                  # mm from each dot to the hand
        self.lit = [True] * len(light.DOTS_MM)                  # which dots the cameras see shining
        w2, h2 = X.shape[1], X.shape[0]
        i, j = np.mgrid[0:h2, 0:w2]
        self.depth = np.minimum.reduce([i, j, h2 - 1 - i, w2 - 1 - j]) * STEP      # mm in from the edge
        self.forget()
        self.edge = self.depth < 3

    def moved(self):
        """The dots have new places on the screen (light.Wander)."""
        if self.phone is None:
            return
        X, Y = self.grid
        self.far = [np.hypot(X - dx, Y - dy) for dx, dy, _ in light.DOTS_MM]
        self.states = {}                                        # lit dots -> their masks

    def flat(self, img, cam, H, R, t):
        """One camera's picture of the screen's surface (H the head's pose, R, t the phone's)."""
        uv, _ = cam.project((self.pts @ R.T + t - H[:3, 3]) @ H[:3, :3])
        uv = uv.astype(np.float32).reshape(self.shape + (2,))
        return cv2.remap(img, uv[..., 0], uv[..., 1], cv2.INTER_LINEAR, borderValue=0)

    def state(self, lit):
        """(the dots' places, where nothing can be told for their glare) for these dots shining."""
        if lit not in self.states:
            dots, glare = np.zeros(self.shape, bool), np.zeros(self.shape, bool)
            for k, on in enumerate(lit):
                if on:
                    dots |= self.far[k] < light.DOTS_MM[k][2] / 2 + 4
                    glare |= self.far[k] < light.DOTS_MM[k][2] / 2 + 7
            self.states[lit] = dots, glare
        return self.states[lit]

    def shining(self, flat):
        return tuple(bool(np.max(flat[self.far[k] < 3]) > 140) for k in range(len(self.far)))

    def forget(self):
        self.before = None              # the hand in the last picture: how far inside its outline each place is, mm
        self.missing = 0                # pictures without it since
        self.age = np.zeros(self.shape, np.uint8)       # for how many pictures there has been a hand here, or close by
        self.span = None                # its darkest and lightest parts

    def cut_out(self, flat):
        """(where a hand is, the picture without the dots) of one flat picture."""
        dots, glare = self.state(self.shining(flat))
        ok = (~dots).astype(np.float32)
        f = cv2.GaussianBlur(flat.astype(np.float32) * ok, (0, 0), 1.2)
        f /= np.maximum(cv2.GaussianBlur(ok, (0, 0), 1.2), 0.02)
        hole = dots & (cv2.GaussianBlur(ok, (0, 0), 1.2) < 0.05)
        if hole.any():                  # too far from anything seen: from further around
            wide = cv2.GaussianBlur(flat.astype(np.float32) * ok, (0, 0), 5) / np.maximum(cv2.GaussianBlur(ok, (0, 0), 5), 1e-3)
            f[hole] = wide[hole]
        steep = np.hypot(cv2.Sobel(f, cv2.CV_32F, 1, 0, scale=1 / 8), cv2.Sobel(f, cv2.CV_32F, 0, 1, scale=1 / 8)) / STEP
        was = None if self.before is None else self.before > -4
        tell = ~glare & (self.depth >= 4)           # where an outline says something: not at the rim, nor by a dot
        found, top = [], f.max()
        for level in LEVELS:
            if level > top:
                break
            m = (f > level).astype(np.uint8)
            n, lab, st, _ = cv2.connectedComponentsWithStats(m, connectivity=4)
            line = np.flatnonzero((m > cv2.erode(m, np.ones((3, 3), np.uint8), borderValue=1)) & tell)
            at, g = lab.ravel()[line], steep.ravel()[line]
            long = np.bincount(at, minlength=n)
            sharp = np.bincount(at, g, minlength=n) / np.maximum(long, 1)
            good = np.bincount(at, g > 0.45 * SHARP, minlength=n) / np.maximum(long, 1)
            for k in np.flatnonzero((long >= 10) & (sharp >= STILL_SHARP) & (good >= 0.7) & (st[:, cv2.CC_STAT_AREA] >= 30)):
                if k == 0:
                    continue
                x, y, w, h, area = st[k]
                box = slice(y, y + h), slice(x, x + w)
                c = lab[box] == k
                if (c & self.edge[box]).sum() < 4 or (c & ~glare[box]).sum() < 25:      # a hand reaches in from the edge
                    continue
                if sharp[k] < SHARP and (was is None or (c & was[box]).sum() < 0.3 * area):
                    continue
                found.append((sharp[k] * good[k] * min(1.0, long[k] / 25), box, c))
        keep = np.zeros(self.shape, np.uint8)
        for _, box, c in sorted(found, key=lambda q: -q[0]):
            if not keep[box][c].any():
                keep[box][c] = 1
        return keep, f

    def look(self, views, R, t):
        """views: [(picture, camera, head pose)] of one moment."""
        c = np.mean([H[:3, 3] for _, _, H in views], axis=0) - t
        if R[:, 2] @ c < 0.4 * np.linalg.norm(c):
            self.clear_hand()           # seen from the side: its rim and the room would come out as a hand
            return
        if self.phone is not device.current:
            self._layout()
        self.record(views, R, t)
        self.take([(self.flat(img, cam, H, R, t), cam.name) for img, cam, H in views])

    def report(self):
        text = 'in %d of %d pictures, appeared %d times' % (self.there, self.pictures, self.came)
        self.came = self.pictures = self.there = 0
        return text

    def record(self, views, R, t):
        """For working on the cut-out (tests/replay_hand.py): the pictures round the phone, and all it takes
        to lay them flat. Nothing is kept unless RECORD was touched in the last moments."""
        try:
            if not 0 <= time.time() - RECORD.stat().st_mtime < RECORD_FOR:
                return
        except OSError:
            return
        out = []
        for img, cam, H in views:
            uv, _ = cam.project((self.pts[[0, self.shape[1] - 1, -self.shape[1], -1]] @ R.T + t - H[:3, 3]) @ H[:3, :3])
            if not np.isfinite(uv).all():
                return
            x0, y0 = np.maximum(uv.min(0) - 12, 0).astype(int)
            x1, y1 = np.maximum(uv.max(0) + 13, 1).astype(int)
            out.append((cam.name, img.shape, (x0, y0), img[y0:y1, x0:x1].copy(), H))
        with open(RECORD.with_suffix('.pkl'), 'ab') as f:
            pickle.dump((time.time(), out, R, t, light.DOTS_MM, self.phone.screen_mm), f)

    def clear_hand(self):
        if self.phone is not None:
            self.forget()
        if self.cut is not None:
            self.cut = None
            self.version += 1

    def take(self, flats):
        self.lit = [any(q) for q in zip(*(self.shining(f) for f, _ in flats))]
        cuts = [self.cut_out(f) for f, _ in flats]
        self.over = [1e3] * len(self.far)
        if len(cuts) != 2:
            return                      # one camera missed its turn
        both = (cuts[0][0] > 0) & (cuts[1][0] > 0)
        if both.sum() > 20:
            self.over = [float(far[both].min()) for far in self.far]
        new = self.agree(cuts, both)
        self.pictures += 1
        self.there += new is not None
        self.came += new is not None and self.cut is None
        if new is not None or self.cut is not None:
            self.cut = new
            self.version += 1

    @staticmethod
    def inside(m):
        """How far inside the outline each place is, mm (outside: below 0)."""
        return (cv2.distanceTransform(m, cv2.DIST_L2, 3) - cv2.distanceTransform(1 - m, cv2.DIST_L2, 3)) * STEP

    def agree(self, cuts, both):
        """One hand out of the two cameras' cut-outs. A real hand is in both, nearly in the same place;
        what the glass mirrors lies behind it, and so elsewhere in the other. Returns (solidness,
        brightness) or None."""
        masks = [c[0].copy() for c in cuts]
        for a, b in ((0, 1), (1, 0)):               # what only one of them sees
            n, lab = cv2.connectedComponents(masks[a], connectivity=4)
            for k in range(1, n):
                c = lab == k
                if (c & (cuts[b][0] > 0)).sum() < 0.2 * c.sum():
                    masks[a][c] = 0
        now = masks[0] | masks[1]
        n, lab = cv2.connectedComponents(now, connectivity=4)
        age, near = np.zeros_like(self.age), cv2.dilate(self.age, np.ones((31, 31), np.uint8))      # a quick swipe
        for k in range(1, n):
            c = lab == k
            age[c] = min(near[c].max() + 1, 100)
        self.age = np.maximum(age, (self.age * 0.6).astype(np.uint8))      # one missed picture is soon forgiven
        for m in masks:
            m[age < PROVE] = 0
        seen = masks[0].any() and masks[1].any()
        if seen:
            d = np.clip((self.inside(masks[0]) + self.inside(masks[1])) / 2, -12, 12).astype(np.float32)
            d = cv2.GaussianBlur(d, (0, 0), 1.0)
            seen = (d > 0.5).sum() > 15
        if not seen:                                # lost for a picture or two: it's still there
            self.missing += 1
            if self.missing > KEEP or self.cut is None:
                self.before = self.span = None
                return None
            return self.cut[0] * (1 - self.missing / (KEEP + 1)), self.cut[1]
        self.missing = 0
        if self.before is not None:                 # hardly moved: steady the outline
            change = float(np.abs(d - self.before)[(d > -3) | (self.before > -3)].mean())
            d += (self.before - d) * 0.6 * max(0.0, 1 - change / 2.5)
        self.before = d
        a = np.clip(0.5 + d / 1.6, 0, 1)
        w = [c[0].astype(np.float32) + 0.01 for c in cuts]
        b = (w[0] * cuts[0][1] + w[1] * cuts[1][1]) / (w[0] + w[1])
        m = a > 0.6
        if m.any():                                 # stretch the hand's own light and dark, but not anew for each picture
            span = np.percentile(b[m], (5, 95))
            self.span = span if self.span is None else self.span + 0.12 * (span - self.span)
            b = np.clip((b - self.span[0]) / max(self.span[1] - self.span[0], 40), 0, 1)
        return a.astype(np.float32), cv2.GaussianBlur(b.astype(np.float32), (0, 0), 0.8)

    def shown(self, picture, turn=0):
        """The RGBA picture with the hand painted on. turn: quarter turns (np.rot90) from
        portrait to how the picture lies."""
        cut = self.cut
        if cut is None:
            return picture
        h, w = picture.shape[:2]
        a, b = (np.ascontiguousarray(np.rot90(c, turn)) for c in cut)
        ys, xs = np.nonzero(a > 0.02)
        if not len(ys):
            return picture
        # only the part with the hand in it: this runs 30 times a second
        sy, sx = h / a.shape[0], w / a.shape[1]
        r0, r1, c0, c1 = max(0, ys.min() - 4), ys.max() + 5, max(0, xs.min() - 4), xs.max() + 5
        y0, y1, x0, x1 = int(r0 * sy), min(h, int(r1 * sy)), int(c0 * sx), min(w, int(c1 * sx))
        size = (x1 - x0, y1 - y0)
        a, b = (cv2.resize(c[r0:r1, c0:c1].astype(np.float32), size, interpolation=cv2.INTER_CUBIC).clip(0, 1) for c in (a, b))
        # the hand, a dark rim round it, and the picture showing through just a little
        rim = cv2.blur(a, (max(3, w // 45),) * 2)
        out = picture.copy()
        rgb = out[y0:y1, x0:x1, :3].astype(np.float32)
        line = np.clip(1 - np.abs(a - 0.6) / 0.35, 0, 1)
        sol = 0.97 * np.clip(a * 1.3, 0, 1)
        rgb *= ((1 - 0.65 * np.clip(rim * 1.5, 0, 1)) * (1 - sol))[..., None]
        rgb += ((115 + 100 * b + 45 * line).clip(0, 255) * sol)[..., None]
        out[y0:y1, x0:x1, :3] = np.clip(rgb, 0, 255).astype(np.uint8)
        return out
