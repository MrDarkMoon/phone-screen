"""The headset's two big tracking cameras: their newest pictures from ft-camd's ring
(Frametop), and how to turn a pixel into a direction. The head frame is OpenVR's:
+x right, +y up, -z forward, metres.
"""
import json
import os
import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.environ.get('FRAMETOP', os.path.expanduser('~/frametop')), 'hands/tools'))
import calib  # noqa: E402
from ring import Ring  # noqa: E402

SENSORS = {'4-0036': 'slam_right', '4-0060': 'slam_left'}      # which of the ring's cameras is which
DELAYS = Path.home() / '.config/phone-screen/learned.json'     # delay_<camera>: s
DELAY = 0.008                   # s from a picture being taken to its time stamp, if nothing better is known

_masks = {}


def lens_mask(cam):
    """Pixels within 80 degrees of the optical axis. In the dark the headset lights the room
    in IR, and the lens rim glows."""
    m = _masks.get(cam.name)
    if m is None:
        v, u = np.mgrid[0:cam.height:4, 0:cam.width:4]
        ang = cam.angle_from_axis(np.stack([u.ravel(), v.ravel()], axis=1).astype(float))
        small = (ang.reshape(u.shape) < 80).astype(np.uint8) * 255
        m = _masks[cam.name] = cv2.resize(small, (cam.width, cam.height), interpolation=cv2.INTER_NEAREST)
    return m


class Cameras:
    def __init__(self):
        self.calib = calib.load()
        try:
            known = json.loads(DELAYS.read_text())
        except (OSError, ValueError):
            known = {}
        self.delays = {n: float(known.get('delay_' + n, DELAY)) for n in SENSORS.values()}
        self.checked = 0.0
        self._open()

    def _open(self):
        """(Re)attach to ft-camd's ring; it makes a new one each time it starts."""
        self.last, self.cams = {}, []
        try:
            self.ring = Ring()
        except (OSError, RuntimeError, ValueError):
            self.ring = None
            return
        for rc in self.ring.cams:
            name = next((n for k, n in SENSORS.items() if k in rc.name), None)
            if name and not rc.name.endswith('-dark'):
                self.cams.append((rc, self.calib[name]))

    def new(self):
        """The cameras' new pictures of one moment: [(camera, picture, when it was taken, our
        clock)], or [] if there's nothing new."""
        now = time.monotonic()
        if now - self.checked > 2.0:
            self.checked = now
            if self.ring is None or not self.ring.alive(2.0):
                self._open()
        if self.ring is None or all(self.ring.latest(rc) == self.last.get(rc.index) for rc, _ in self.cams):
            return []
        time.sleep(0.004)               # the other camera's picture of the same moment
        out = []
        for rc, cam in self.cams:
            f = self.ring.read(rc)
            if f is not None and f.frame != self.last.get(rc.index):
                self.last[rc.index] = f.frame
                out.append((cam, f.image, f.dqbuf_ns / 1e9 - self.delays[cam.name]))
        return out
