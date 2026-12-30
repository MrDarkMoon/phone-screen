"""The phone's body round its screen in VR, and a sign over it when it lies further away.

SteamVR's overlays are flat, so the body is put together from flat pieces: front, back, four sides
and two pieces for each round corner. Seen from anywhere, the pieces of such a shape that face you
never cover each other: only those are shown, and no depth is needed.

The size comes from the table below, by the model name the phone app sends; for any other phone it's
the screen's own size with a narrow rim.
"""
import math

import cv2
import numpy as np
import openvr

from phonevr.screen import sharedtex

# The corner radii are by eye: Samsung's own number for the S25 Ultra's screen (2.9 mm) looked too square.
# model name starts with: width, height, thickness, corner radius (mm), cameras on the back
BODIES = {
    'SM-S931': (70.5, 146.9, 7.2, 10, 'three'), 'SM-S936': (75.8, 158.4, 7.3, 10, 'three'),
    'SM-S937': (75.6, 158.2, 5.8, 10, 'two'), 'SM-S938': (77.6, 162.8, 8.2, 7.5, 'ultra'),
    'SM-S921': (70.6, 147.0, 7.6, 10, 'three'), 'SM-S926': (75.9, 158.5, 7.7, 10, 'three'),
    'SM-S928': (79.0, 162.3, 8.6, 3, 'ultra'), 'SM-S918': (78.1, 163.4, 8.9, 3, 'ultra'),
    'Pixel 9 Pro XL': (76.6, 162.8, 8.5, 13, 'bar'), 'Pixel 9 Pro': (72.0, 152.8, 8.5, 12, 'bar'),
    'Pixel 9': (72.0, 152.8, 8.5, 12, 'bar'),
}
RIM, THICK, ROUND = 2.2, 8.2, 9.0       # any other phone
METAL = (92, 94, 98)
LAP = 0.4           # mm: how far the front's frame reaches under the screen's edge
FAR = 1.2           # m: further away than this, it gets a sign
FORGET = 120.0      # s: a phone that was picked up unseen: how long the sign stays where it was last


def size_of(phone):
    """(width, height, thickness, corner radius, cameras) in mm."""
    w, h = phone.screen_mm
    for name in sorted(BODIES, key=len, reverse=True):
        b = BODIES[name]
        if phone.name.startswith(name) and 0 < b[0] - w < 9 and 0 < b[1] - h < 14:
            return b
    return w + 2 * RIM, h + 2 * RIM, THICK, ROUND, 'two'


def rounded(w, h, r, k=4):
    """A mask (0-1) of a w x h rectangle with round corners, smooth at the edge."""
    m = np.zeros((h * k, w * k), np.uint8)
    R = int(r * k)
    cv2.rectangle(m, (R, 0), (w * k - 1 - R, h * k - 1), 255, -1)
    cv2.rectangle(m, (0, R), (w * k - 1, h * k - 1 - R), 255, -1)
    for x in (R, w * k - 1 - R):
        for y in (R, h * k - 1 - R):
            cv2.circle(m, (x, y), R, 255, -1)
    return cv2.resize(m, (w, h), interpolation=cv2.INTER_AREA) / 255


def plate(w, h, r, s, colour, edge):
    """An RGBA picture of the front or back: s pixels per mm, with a metal edge."""
    W, H = round(w * s), round(h * s)
    out, e = rounded(W, H, r * s), max(1, round(0.7 * s))
    inner = np.zeros((H, W))
    inner[e:H - e, e:W - e] = rounded(W - 2 * e, H - 2 * e, max(0, r - 0.7) * s)
    img = np.zeros((H, W, 4), np.uint8)
    img[..., :3] = np.array(edge) * (1 - inner[..., None]) + np.array(colour) * inner[..., None]
    img[..., 3] = out * 255
    return img


def back(w, h, r, s, cameras):
    img = plate(w, h, r, s, (58, 60, 64), METAL)

    def lens(x, y, d):
        c = int(x * s), int(y * s)
        cv2.circle(img, c, int(d / 2 * s), (*METAL, 255), -1, cv2.LINE_AA)
        cv2.circle(img, c, int(d / 2.35 * s), (12, 13, 16, 255), -1, cv2.LINE_AA)
        cv2.circle(img, c, int(d / 6 * s), (34, 40, 58, 255), -1, cv2.LINE_AA)
    if cameras == 'bar':
        x0, x1, y, t = int(6 * s), int((w - 6) * s), int(24 * s), int(20 * s)
        cv2.line(img, (x0 + t // 2, y), (x1 - t // 2, y), (*METAL, 255), t, cv2.LINE_AA)
        cv2.line(img, (x0 + t // 2, y), (x1 - t // 2, y), (14, 15, 18, 255), t - int(2 * s), cv2.LINE_AA)
        for x in (17, 32, 47):
            lens(x, 24, 13)
    else:
        for i in range({'two': 2}.get(cameras, 3)):
            lens(14, 15 + 20 * i, 15)
        if cameras == 'ultra':
            lens(32, 24, 7)
            lens(32, 41, 11)
    return img


class Piece:
    def __init__(self, name, picture, w, h, centre, x, y, order=4):
        """A flat piece w x h (mm) at centre (mm, in the phone's axes), its right along x, its up along y."""
        self.name, self.picture, self.w, self.h, self.order = name, picture, w, h, order
        x, y = np.array(x, float), np.array(y, float)
        self.M = np.eye(4)
        self.M[:3, 0], self.M[:3, 1], self.M[:3, 2] = x, y, np.cross(x, y)
        self.M[:3, 3] = np.array(centre, float) / 1000
        self.up = self.colour = None


def pieces(phone):
    """The body, for a phone whose screen is centred at 0, looking along +z."""
    w, h, t, r, cameras = size_of(phone)
    # The front is only a frame, with a hole where the screen is: a whole plate just behind the screen
    # came through it whenever the phone moved, and that was seen as black flicker.
    front, s = plate(w, h, r, 5, (5, 5, 7), METAL), 5
    H, W = front.shape[:2]
    sw, sh = (v - 2 * LAP for v in phone.screen_mm)
    a, b = round(sw * s), round(sh * s)
    x, y = (W - a) // 2, (H - b) // 2
    hole = rounded(a, b, max(0.0, r - (w - sw) / 2) * s)
    front[y:y + b, x:x + a, 3] = front[y:y + b, x:x + a, 3] * (1 - hole)
    out = [Piece('front', front, w, h, (0, 0, -0.2), (1, 0, 0), (0, 1, 0)),
           Piece('back', back(w, h, r, 5, cameras), w, h, (0, 0, -t), (-1, 0, 0), (0, 1, 0))]
    # round the outline: (point, angle it faces, length); its strip's right is along the outline
    a, b = w / 2, h / 2
    strips = [('right', (a, 0), 0, h - 2 * r), ('top', (0, b), 90, w - 2 * r),
              ('left', (-a, 0), 180, h - 2 * r), ('bottom', (0, -b), 270, w - 2 * r)]
    chord, mid = 2 * r * math.sin(math.radians(22.5)), r * math.cos(math.radians(22.5))
    for i, (cx, cy) in enumerate(((a - r, b - r), (r - a, b - r), (r - a, r - b), (a - r, r - b))):
        for k, deg in enumerate((22.5, 67.5)):
            d = math.radians(90 * i + deg)
            strips.append(('corner%d%d' % (i, k), (cx + mid * math.cos(d), cy + mid * math.sin(d)), 90 * i + deg, chord))
    for name, (x, y), deg, length in strips:
        d = math.radians(deg)
        n = np.array([math.cos(d), math.sin(d), 0])
        W, H = max(16, round(length * 4)), 32
        v = np.abs(np.linspace(-1, 1, H))[:, None]
        img = np.zeros((H, W, 4), np.uint8)
        img[..., :3] = np.clip(np.array(METAL) * (1.25 - 0.45 * v ** 3)[..., None], 0, 255)
        img[..., 3] = 255
        if name == 'right':                             # volume and power; the strip runs upwards
            for lo, hi in ((0.70, 0.84), (0.57, 0.64)):
                cv2.rectangle(img, (int(lo * W), 10), (int(hi * W), 21), (70, 72, 76, 255), -1)
                cv2.rectangle(img, (int(lo * W), 10), (int(hi * W), 21), (40, 41, 44, 255), 1)
        # right: along the outline, up: towards the screen, so that it looks outwards
        out.append(Piece(name, img, length + 0.15, t, (x, y, -t / 2), np.cross((0, 0, 1), n), (0, 0, 1)))
    return out


def sign(metres, sure):
    """The sign: a small phone, and how far away it is; a question mark if it was moved unseen."""
    img = np.zeros((96, 256, 4), np.uint8)
    img[..., :3] = 24, 27, 34
    img[..., 3] = rounded(256, 96, 46) * 235
    cv2.rectangle(img, (34, 22), (62, 74), (255, 255, 255, 255), 4, cv2.LINE_AA)
    cv2.line(img, (43, 66), (53, 66), (255, 255, 255, 255), 2, cv2.LINE_AA)
    cv2.putText(img, ('%.1f m' if sure else '? %.1f m') % metres, (80, 62), cv2.FONT_HERSHEY_SIMPLEX,
                1.25 if sure else 1.0, (255, 255, 255, 255), 3, cv2.LINE_AA)
    return img


def facing(at, eye):
    """Axes of a sign at a place that stands upright and looks at the eye."""
    z = eye - at
    z = z / max(np.linalg.norm(z), 1e-6)
    x = np.cross((0, 1, 0), z)
    n = np.linalg.norm(x)
    x = x / n if n > 1e-3 else np.array([1.0, 0, 0])
    return np.stack([x, np.cross(z, x), z], axis=1)


def lit(M):
    """How bright a piece is, by which way it looks: light comes from above."""
    return round(0.7 + 0.3 * float(M[1, 2]), 1)


def turned_to(M, eye):
    return float((eye - M[:3, 3]) @ M[:3, 2]) > 0


def round_corners(img, r):
    """Cut the picture's corners (r: their radius, as a fraction of its shorter side)."""
    h, w = img.shape[:2]
    n = int(r * min(w, h))
    if n < 2:
        return img
    img = np.ascontiguousarray(img).copy()
    m = rounded(2 * n, 2 * n, n)
    for ys, my in ((slice(0, n), slice(0, n)), (slice(h - n, h), slice(n, 2 * n))):
        for xs, mx in ((slice(0, n), slice(0, n)), (slice(w - n, w), slice(n, 2 * n))):
            img[ys, xs, 3] = img[ys, xs, 3] * m[my, mx]
    return img


class Lying:
    """What to show of a phone the cameras don't see: it's still there, unless it was picked up."""
    LOST = 0.3                          # s of being moved, all in all

    def __init__(self):
        self.moved = self.then = 0.0

    def update(self, now, here, seen, stirred, silent):
        """(show the body, show a sign, is the place sure?)"""
        dt, self.then = min(now - self.then, 0.1), now
        if here:
            self.moved = 0.0
            return True, True, True
        if not seen:
            return False, False, False
        if stirred:
            self.moved += dt
        if silent:                      # nobody knows whether it's being moved
            self.moved = max(self.moved, self.LOST)
        if self.moved < self.LOST:
            return True, True, True
        return False, 3.0 < now - seen < FORGET, False


class Body:
    def __init__(self, ov, phone, log=print):
        self.ov, self.log, self.lying = ov, log, Lying()
        self.made, self.pieces, self.keep = None, [], {}
        self.on = set()
        self.out = False            # is the body to be seen?
        self.said = None
        self.sign = self._overlay('sign', 6)
        self.build(phone)

    def _overlay(self, name, order):
        h = self.ov.createOverlay('phonescreen.body.' + name, 'Phone ' + name)
        self.ov.setOverlaySortOrder(h, order)
        self.ov.setOverlayFlag(h, openvr.VROverlayFlags_NoBackside, True)
        self.keep[name] = h, sharedtex.SharedTexture(self.ov, h)
        return h

    def build(self, phone):
        """The pieces for this phone (again, if another one says hello)."""
        self.made = phone.as_dict()
        w, h, t, r, _ = size_of(phone)
        sw = phone.screen_mm[0]
        self.radius = max(0.0, r - (w - sw) / 2) / sw       # of the screen's corners, by its width
        self.pieces = pieces(phone)
        for p in self.pieces:
            if p.name not in self.keep:
                self._overlay(p.name, p.order)
            handle, tex = self.keep[p.name]
            tex.show(p.picture)
            self.ov.setOverlayWidthInMeters(handle, p.w / 1000)
            # the picture's shape is whole pixels: this makes the piece exactly as high as it is
            ph, pw = p.picture.shape[:2]
            self.ov.setOverlayTexelAspect(handle, float((p.w / pw) / (p.h / ph)))
            p.colour = None
        self.log('phone body: %.1f x %.1f x %.1f mm' % (w, h, t))

    def show(self, name, on):
        if on != (name in self.on):
            (self.on.add if on else self.on.discard)(name)
            (self.ov.showOverlay if on else self.ov.hideOverlay)(self.keep[name][0])

    def step(self, now, M, eye, here, seen, stirred, silent, phone, mat34):
        """M: the screen's place and axes (portrait), or None. eye: where the headset is, or None."""
        body, mark, sure = self.lying.update(now, here, seen, stirred, silent)
        if M is None or eye is None:
            body = mark = False
        elif phone.as_dict() != self.made:
            self.build(phone)
        self.out = body
        for p in self.pieces:
            P = M @ p.M if body else None
            on = body and turned_to(P, eye)
            if on:
                h = self.keep[p.name][0]
                self.ov.setOverlayTransformAbsolute(h, openvr.TrackingUniverseStanding, mat34(P))
                c = lit(P)
                if c != p.colour:
                    p.colour = c
                    self.ov.setOverlayColor(h, c, c, c)
            self.show(p.name, on)
        if mark:
            d = float(np.linalg.norm(eye - M[:3, 3]))
            mark = d > (FAR - 0.15 if 'sign' in self.on else FAR) or not sure
            if mark:
                if self.said is None or self.said[1] != sure or abs(d - self.said[0]) > 0.08 and now - self.said[2] > 0.4:
                    self.said = d, sure, now
                    self.keep['sign'][1].show(sign(d, sure))
                S = np.eye(4)
                S[:3, 3] = M[:3, 3] + (0, 0.10 + 0.03 * d, 0)
                S[:3, :3] = facing(S[:3, 3], eye)
                self.ov.setOverlayWidthInMeters(self.sign, 0.075 * min(max(d, 0.8), 6.0))
                self.ov.setOverlayTransformAbsolute(self.sign, openvr.TrackingUniverseStanding, mat34(S))
        self.show('sign', mark)

    def close(self):
        for h, _ in self.keep.values():
            self.ov.hideOverlay(h)
            self.ov.destroyOverlay(h)
        self.keep, self.on, self.pieces = {}, set(), []
