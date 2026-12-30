"""Your real hand over the phone, for the VR screen: with the phone's screen black (light.py),
whatever is in front of it stands out in the headset's camera pictures. Each picture is laid
flat onto the phone's screen and compared with how the bare screen looks (the dots' glow, a
reflection: learned as it goes), the hand is cut out, and shown() paints it onto the VR picture.

A finger that touches the glass is in the same place for both cameras, so it's sharp there;
held above the glass the two views part a little, and it goes soft, like a shadow.
"""
import cv2
import numpy as np

from phonevr.phone import device
from phonevr.tracking import light

STEP = 1.0                      # mm per pixel of the flat picture
DARKEST = 7.0                   # grey levels a hand must stand out by


class Hand:
    def __init__(self):
        self.phone = None
        self.version = 0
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
        self.before = None                                      # where the hand was in the last picture
        self.bare = {}                                          # camera -> the bare screen's look
        self.edge = np.zeros(X.shape, bool)
        self.edge[:3] = self.edge[-3:] = True
        self.edge[:, :3] = self.edge[:, -3:] = True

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
        """(the dots' places, how wary to be, away from any glow) for these dots shining."""
        if lit not in self.states:
            dots, glow = np.zeros(self.shape, bool), np.zeros(self.shape)
            for k, on in enumerate(lit):
                if on:
                    dots |= self.far[k] < light.DOTS_MM[k][2] / 2 + 5
                    glow = np.maximum(glow, np.exp(-(self.far[k] / 22) ** 2))
            self.states[lit] = dots, (1 + 2.2 * glow).astype(np.float32), glow < 0.35
        return self.states[lit]

    def shining(self, flat):
        return tuple(bool(np.max(flat[self.far[k] < 3]) > 140) for k in range(len(self.far)))

    def cut_out(self, flat, name):
        """(solidness, brightness, the bare cut) of a hand in one flat picture, or None."""
        lit = self.shining(flat)
        dots, wary, _ = self.state(lit)
        ok = (~dots).astype(np.float32)
        f = cv2.GaussianBlur(np.minimum(flat, 120).astype(np.float32) * ok, (0, 0), 1.6)
        f /= np.maximum(cv2.GaussianBlur(ok, (0, 0), 1.6), 0.02)
        bare = self.bare.get((name, lit))
        if bare is None:
            level = np.percentile(f[~dots], 40)
            known = [(sum(a != b for a, b in zip(l, lit)), l) for n, l in self.bare if n == name]
            if known:                   # as with the dots nearest to this, less the glow of those now dark
                l = min(known)[1]
                bare = self.bare[name, l].copy()
                for k in range(len(lit)):
                    if l[k] != lit[k]:
                        z = self.far[k] < 32
                        bare[z] = np.minimum(bare[z], level) if not lit[k] else np.maximum(bare[z], level + 12 * (wary[z] - 1))
            else:                       # nothing known yet: as dark as the darker parts (it learns the glow in a moment)
                bare = np.minimum(f, level + 25 * (wary - 1))
            self.bare[name, lit] = bare
        d = f - bare
        shift = np.median(d[~dots])        # the whole picture brighter or darker: not a hand
        d -= np.clip(shift, -8, 8)
        top = np.percentile(d[~dots], 98)         # how much a hand stands out just now
        lim = max(DARKEST, 0.4 * top) * wary
        n, lab, st, _ = cv2.connectedComponentsWithStats(((d > lim) & ~dots).astype(np.uint8))
        keep = np.zeros(self.shape, np.uint8)
        for k in range(1, n):           # a hand reaches in from the edge; a reflection doesn't
            m = lab == k
            if st[k, cv2.CC_STAT_AREA] > 60 and (m & self.edge).sum() > 6:
                keep[m] = 1
        # the bare screen's look, learned away from the hand: right beside it lies its shadow
        near = cv2.dilate(keep, np.ones((41, 41), np.uint8)) > 0
        rate = np.where(near, 0.001, 0.03)
        bare += rate.astype(np.float32) * (f - bare)
        if not keep.any():
            return None
        keep = cv2.morphologyEx(keep, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)).astype(np.float32)
        return cv2.GaussianBlur(keep, (0, 0), 0.8), np.clip(d / max(top, 1), 0, 1), lit

    def look(self, views, R, t):
        """views: [(picture, camera, head pose)] of one moment."""
        c = np.mean([H[:3, 3] for _, _, H in views], axis=0) - t
        if R[:, 2] @ c < 0.4 * np.linalg.norm(c):
            self.clear_hand()           # seen from the side: its rim and the room would come out as a hand
            return
        if self.phone is not device.current:
            self._layout()
        self.take([(self.flat(img, cam, H, R, t), cam.name) for img, cam, H in views])

    def clear_hand(self):
        self.before = None
        if self.cut is not None:
            self.cut = None
            self.version += 1

    def take(self, flats):
        lit = [self.shining(f) for f, _ in flats]
        self.lit = [any(q) for q in zip(*lit)]
        cuts = [self.cut_out(f, name) for f, name in flats]
        self.over = [1e3] * len(self.far)
        if len(cuts) == 2 and all(c is not None for c in cuts):
            both = cv2.erode(((cuts[0][0] > 0.5) & (cuts[1][0] > 0.5)).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
            if both.any():
                self.over = [float(far[both].min()) for far in self.far]
        new = self.agree(cuts) if len(cuts) == 2 and all(c is not None for c in cuts) else None
        if new is not None or self.cut is not None:
            self.cut = new
            self.version += 1

    def agree(self, cuts):
        """One hand out of the two cameras' cut-outs. A real hand is in both, nearly in the same
        place; a reflection, the dots' glare or the phone's rim is in one, or elsewhere in the
        other. Returns (solidness, brightness) or None."""
        A, B = (c[0] > 0.5 for c in cuts)
        clear = self.state(tuple(a or b for a, b in zip(cuts[0][2], cuts[1][2])))[2]
        both = cv2.morphologyEx((A & B).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        n, lab, st, _ = cv2.connectedComponentsWithStats(both)
        core = np.zeros(self.shape, np.uint8)
        for k in range(1, n):
            m = lab == k
            # a fingertip's worth, reaching well in from the edge, and not just glow
            if st[k, cv2.CC_STAT_AREA] >= 90 and self.depth[m].max() >= 9 and (m & clear).sum() >= 50:
                core[m] = 1
        core = (cv2.GaussianBlur(cv2.morphologyEx(core, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8)).astype(np.float32),
                                 (0, 0), 2.0) > 0.45).astype(np.uint8)       # a smooth outline
        was, self.before = self.before, core if core.any() else None
        if not core.any() or was is None:
            return None                 # and it must last longer than a single picture
        if not (cv2.dilate(was, np.ones((25, 25), np.uint8)) & core).any():
            return None
        # held above the glass the two views part: let the outline be either's, close to the part they share
        near = cv2.dilate(core, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))) > 0
        a = np.where(core > 0, 1.0, np.where(near, (A.astype(np.float32) + B) / 2, 0)).astype(np.float32)
        a = cv2.GaussianBlur(a, (0, 0), 0.9)
        w = [c[0] for c in cuts]
        b = (w[0] * cuts[0][1] + w[1] * cuts[1][1]) / np.maximum(w[0] + w[1], 1e-3)
        return a, cv2.GaussianBlur(b.astype(np.float32), (0, 0), 1.0)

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
        a, b = (cv2.resize(c[r0:r1, c0:c1].astype(np.float32), size, interpolation=cv2.INTER_LINEAR) for c in (a, b))
        # the hand, a dark rim round it, and the picture showing through just a little
        rim = cv2.blur(a, (max(3, w // 45),) * 2)
        out = picture.copy()
        rgb = out[y0:y1, x0:x1, :3].astype(np.float32)
        m = a > 0.6
        if m.any():                     # stretch the hand's own light and dark
            lo, hi = np.percentile(b[m], (5, 95))
            b = np.clip((b - lo) / max(hi - lo, 0.15), 0, 1)
        line = np.clip(1 - np.abs(a - 0.6) / 0.35, 0, 1)
        sol = 0.97 * np.clip(a * 1.3, 0, 1)
        rgb *= ((1 - 0.65 * np.clip(rim * 1.5, 0, 1)) * (1 - sol))[..., None]
        rgb += ((115 + 100 * b + 45 * line).clip(0, 255) * sol)[..., None]
        out[y0:y1, x0:x1, :3] = np.clip(rgb, 0, 255).astype(np.uint8)
        return out
