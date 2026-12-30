"""Real Phone VR: your Android phone's screen in VR, on top of the real phone.

The real phone's screen is black but for six steady lights. The headset's
cameras find those (light.py), and with the phone's motion sensors (sensors.py) they say
where it is and how it's turned. Your hand over the phone is cut out of the same camera
pictures (hand.py). The phone's picture comes over Wi-Fi from scrcpy's server (video.py)
and is drawn as a SteamVR overlay at the phone's pose (sharedtex.py).
"""
import collections
import logging
import os
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np
import openvr

import cameras
import device
import fusion
import hand
import headhist
import home
import light
import phonelink
import sharedtex
import video
from sensors import yaw_matrix

HOME = Path.home()
LOG_DIR = HOME / '.local/state/phone-screen'
log = logging.getLogger('phone-screen')

LEAD = 0.03         # s: how far ahead to draw, if SteamVR doesn't say when the next picture is shown
TRIM = -0.045       # s: match the phone as seen: the headset's camera picture of it is this much late (measured 2026-12-30)
HOLD = 0.8          # s: how long the screen stays, where it was, once the lights are gone
SILENT = 2.0        # s: how long the phone's sensors may be silent while its lights are seen
COVERED = 5.0       # s: ...and while a hand covers some of them and the phone hasn't moved




def mat34(M):
    m = openvr.HmdMatrix34_t()
    for r in range(3):
        for c in range(4):
            m.m[r][c] = float(M[r, c])
    return m


class App:
    def __init__(self):
        self.ov = openvr.IVROverlay()
        self.sys = openvr.VRSystem()
        self.handle = self.ov.createOverlay('phonescreen.screen', 'Phone screen')
        self.ov.setOverlaySortOrder(self.handle, 5)
        self.tex = sharedtex.SharedTexture(self.ov, self.handle)
        self.rec = open(LOG_DIR / 'track.csv', 'w', buffering=1) if os.environ.get('PHONE_REC') else None
        self.fingers = {}           # touches on the real screen: pointer -> (x, y) mm from its centre
        self.phone = phonelink.PhoneLink(log=log.info, on_touch=self.on_touch, on_phone=self.on_phone)
        threading.Thread(target=self.keep_reverse, daemon=True).start()
        # apps run on a virtual display the size of the real screen; only VR shows it
        log.info('phone: %s', device.current.describe())
        self.video = video.PhoneVideo(max_size=900, log=log.info, new_display=device.current.display, audio=True)
        self.home = home.Home(self.video, log=log.info, link=self.phone)
        threading.Thread(target=self.watch_apps, daemon=True).start()
        self.buttons = video.ButtonsOff(log=log.info)
        self.buttons_next = 0.0
        hmd = openvr.k_unTrackedDeviceIndex_Hmd
        self.period = 1 / (self.sys.getFloatTrackedDeviceProperty(hmd, openvr.Prop_DisplayFrequency_Float) or 90.0)
        self.to_light = self.sys.getFloatTrackedDeviceProperty(hmd, openvr.Prop_SecondsFromVsyncToPhotons_Float)

        self.cams = cameras.Cameras()
        self.heads = headhist.HeadHistory(self.sys)
        self.fusion = fusion.PositionFusion()
        self.hand = hand.Hand()
        self.start = 0              # which of the app's starts self.finder belongs to
        self.finder, self.switch = light.DotFinder(), light.DotSwitch()
        self.sights = collections.deque()   # (time, centre, covariance): from the cameras' thread
        self.counts = collections.Counter() # what became of the camera pictures, for the log
        self.lights_sent = 0.0

        self.seen = 0.0             # when the phone was last found
        self.sideways = 0           # quarter turns from portrait to the picture
        self.placed = self.shown = False
        self.home_version = self.hand_version = self.frame_no = -1
        self.uploaded = 0.0
        threading.Thread(target=self.sight_loop, daemon=True).start()

    # ---- the phone's side

    def on_touch(self, action, pid, x, y, p):
        """A touch on the real screen goes to our home screen, or to the app on the virtual display."""
        w, h = device.current.screen_mm
        if action == 'up':
            self.fingers.pop(pid, None)
        else:
            self.fingers[pid] = (x - 0.5) * w, (0.5 - y) * h
        if not self.home.touch(action, pid, x, y, p):
            self.video.touch({'down': video.DOWN, 'up': video.UP, 'move': video.MOVE}[action], pid & 0xffff, x, y, p)

    def on_phone(self, phone):
        """The app said hello with a different phone than the one we started with."""
        if light.places(phone.screen_mm) != light.DOTS_MM:
            log.info('another size of phone: starting again for it')
            self.buttons.set(False)
            os._exit(0)                     # the service starts us again when the app says hello
        if phone.display != self.video.new_display:
            self.video.set_display(phone.display)

    def keep_reverse(self):
        """adb reverse brings the phone's 127.0.0.1:port here. It's lost when the phone's
        Wi-Fi debugging reconnects, so it's set again whenever the phone isn't connected:
        often at first, then less often the longer it stays away."""
        away = 0
        while True:
            if self.phone.connected:
                away = 0
            else:
                video.adb('reverse', 'tcp:%d' % phonelink.PORT, 'tcp:%d' % phonelink.PORT)
                away += 1
            time.sleep(5 if away < 12 else 20)

    def watch_apps(self):
        """Back to our home screen when the open app closes (Android shows its own launcher).
        Asked through one adb shell kept open, not a new adb each time."""
        shell = video.Shell()
        while True:
            time.sleep(1.5)
            if self.home.mode != 'app' or time.monotonic() - self.home.opened < 3:
                continue
            out = shell.run('dumpsys activity activities | grep -A3 "^Display #[1-9]" | grep topResumed')
            if out and 'SecondaryDisplayLauncher' in out:
                self.home.go_home()

    # ---- the cameras' side, in its own thread

    def sight_loop(self):
        while True:
            try:
                if not self.phone.tracking or not self.phone.fresh(SILENT):
                    time.sleep(0.02)
                    continue
                if self.start != self.phone.starts:     # a new start: the sensors' heading may be another
                    self.start = self.phone.starts
                    self.finder, self.switch = light.DotFinder(), light.DotSwitch()
                    self.finder.dark = self.switch.off
                    self.fingers.clear()
                    self.lights_sent = 0.0
                if not self.switch.started and time.monotonic() - self.lights_sent > 2:
                    self.lights_sent = time.monotonic()
                    self.phone.send(self.switch.line())
                obs = light.look(self.cams, self.window)
                if obs:
                    self.sight(obs)
                else:
                    time.sleep(0.003)
            except Exception:
                log.exception('camera search failed')
                time.sleep(1)

    def window(self, cam, t):
        H = self.heads.at(t)
        return None if H is None else self.finder.window(cam, H, t)

    def sight(self, obs):
        """One moment's camera pictures: where the phone is, and the hand over it."""
        times = [o['t'] for o in obs]
        heads = [self.heads.at(t) for t in times]
        if any(h is None for h in heads):
            self.counts['no head pose'] += 1
            return
        f = self.finder
        t = float(np.mean(times))
        S, silent = self.phone.R_at(t), self.phone.silent(t)
        found = f.find(obs, heads, times, S, silent)
        if silent > 0.05:
            self.counts['sensors silent'] += 1
        now = time.monotonic()
        if found:
            t, centre, cov, cams, dots = found
            self.counts['%d lights, %d cameras' % (dots, cams)] += 1
            if f.sure < light.SURE:
                return
            if not self.switch.started:
                self.switch.found()
                f.dark = self.switch.off
                self.phone.send(self.switch.line())
                log.info('phone found')
            self.sights.append((t, centre, cov))
            if self.rec:        # A: how far the sensors' tilt was put right (degrees), and how silent they were
                self.rec.write('A,%.4f,%.2f,%.3f,%d\n' % (t, f.lean, silent, dots))
                # F: a sighting (time, cameras, centre, covariance); Y: the heading, the sensors' turn
                self.rec.write('F,%.5f,light%d,%.5f,%.5f,%.5f,%s\n' % (t, cams, *centre, ','.join('%.4g' % v for v in cov.ravel())))
                self.rec.write('Y,%.5f,%.5f,%d,%s\n' % (t, f.yaw, cams, ','.join('%.5f' % v for v in S.ravel())))
        else:
            self.counts[f.why] += 1
            if self.rec:        # N: nothing found (time, how far off the worst light was, sensor silence, why)
                self.rec.write('N,%.4f,%.1f,%.3f,%s\n' % (t, f.off, silent, f.why))
            if not self.switch.started or times[0] - f.held > 0.05:
                return
            centre = f.last[1]          # some lights are covered, but the phone lies still under the hand
        if len(obs) == 2:
            self.hand.look([(o['image'], o['cam'], H) for o, H in zip(obs, heads)], yaw_matrix(f.yaw) @ f.tilt @ S, centre)
            if self.switch.update(now, self.hand.over, self.hand.lit, list(self.fingers.values()), now - self.seen):
                f.dark = self.switch.off
                self.phone.send(self.switch.line())
                dark = len(self.switch.off - self.switch.UNUSED)
                self.counts['switched to %d dark' % dark] += 1
                if self.rec:    # L: the lights that are dark now, and each one's distance to the hand (mm)
                    self.rec.write('L,%.4f,%s,%s\n' % (now, '+'.join(map(str, sorted(self.switch.off))), ','.join('%.0f' % v for v in self.hand.over)))

    # ---- the screen in VR

    @staticmethod
    def picture_axes(R, landscape):
        """(overlay axes: x right, y up as the picture shows; quarter turns from portrait).
        Landscape: whichever side is higher."""
        x, y, z = R[:, 0], R[:, 1], R[:, 2]
        turn = 0
        if landscape:
            turn = 1 if x[1] > 0 else -1
            x, y = (-y, x) if x[1] > 0 else (y, -x)
        return np.stack([x, y, z], axis=1), turn

    def beat(self):
        """(when the picture we're about to place is seen, when to place the next one): once for each
        of the headset's pictures, always at the same point of its beat."""
        ok, since, _ = self.sys.getTimeSinceLastVsync()
        now = time.monotonic()
        if not ok or not 0 <= since < 0.05:
            return now + LEAD + TRIM, now + self.period
        since %= self.period
        return now - since + 2 * self.period + self.to_light + TRIM, now - since + self.period + 0.002

    def step(self, aim):
        now = time.monotonic()
        while self.sights:
            self.fusion.sight(*self.sights.popleft())
            self.seen = now
        covered = now - self.finder.held < 0.3
        if self.hand.cut is not None and now - self.seen > 0.25 and not covered:
            self.hand.clear_hand()
        frame = self.video.frame
        app = self.home.mode == 'app'
        here = now - self.seen < (COVERED if covered else HOLD) and self.phone.fresh(SILENT)
        if here:
            landscape = bool(app and frame and frame[1] > frame[2])
            R = self.finder.R           # as the lights showed it, if the sensors have gone quiet
            if R is None or self.phone.silent(now) < 0.12:
                R = yaw_matrix(self.finder.yaw) @ self.phone.R_ahead(aim)
            R, self.sideways = self.picture_axes(R, landscape)
            M = np.eye(4)
            M[:3, :3] = R
            M[:3, 3] = self.fusion.position(aim) + R[:, 2] * 0.002
            sw, sh = device.current.screen_m
            self.ov.setOverlayWidthInMeters(self.handle, float(sh if landscape else sw))
            self.ov.setOverlayTransformAbsolute(self.handle, openvr.TrackingUniverseStanding, mat34(M))
            self.placed = True
            if self.rec:            # D: what's drawn (when it's seen, less LEAD; centre, screen axes)
                self.rec.write('D,%.4f,%.5f,%.5f,%.5f,%s\n' % (aim - LEAD, *M[:3, 3], ','.join('%.5f' % v for v in R.T.ravel())))
        self.home.tick()
        self.paint(now, app, frame)
        show = here and self.placed and (frame is not None or not app)
        if show != self.shown:
            self.shown = show
            (self.ov.showOverlay if show else self.ov.hideOverlay)(self.handle)
            log.info('screen %s', 'shown' if show else 'hidden')
        if now > self.buttons_next:
            self.buttons_next = now + 2
            self.buttons.set(self.phone.tracking)

    def paint(self, now, app, frame):
        """A new picture, when the app's (or our home screen) or the hand over it has changed."""
        hand_version = self.hand.version
        if not app:
            if self.home.version != self.home_version or hand_version != self.hand_version:
                self.home_version, self.hand_version = self.home.version, hand_version
                self.tex.show(self.hand.shown(self.home.image()))
            self.frame_no = -1
        elif frame and (self.video.frame_no != self.frame_no or hand_version != self.hand_version) \
                and now - self.uploaded > 0.03:
            self.frame_no, self.hand_version, self.uploaded = self.video.frame_no, hand_version, now
            self.home_version = -1
            try:
                self.tex.show(self.hand.shown(frame[0], self.sideways))
            except Exception as e:
                log.info('picture %dx%d not shown: %s', frame[1], frame[2], e)
                self.uploaded = now + 2.0

    def run(self, exit_idle=None):
        """exit_idle: return once the phone app hasn't been tracking for this many seconds
        (the daemon runs it that way)."""
        logged = active = time.monotonic()
        readings = 0
        while True:
            t0 = time.monotonic()
            if self.phone.tracking:
                active = t0
            elif exit_idle and t0 - active > exit_idle:
                log.info('the phone stopped tracking: closing; since the last count: %s', dict(self.counts))
                self.close()
                return
            aim, following = self.beat()
            self.step(aim)
            if t0 - logged > 30:
                log.info('last 30 s: %s; sensor readings %d, first by %s, longest wait %.0f ms', dict(self.counts),
                         self.phone.count - readings, dict(self.phone.first), 1e3 * self.phone.gap)
                self.phone.first.clear()
                self.phone.gap = 0.0
                self.counts.clear()
                readings, logged = self.phone.count, t0
            time.sleep(max(0.0, following - time.monotonic()))

    def close(self):
        """Put the headset and the phone back as they were."""
        self.buttons.set(False)
        self.ov.hideOverlay(self.handle)
        self.ov.destroyOverlay(self.handle)
        self.video.stop = True
        if self.video.proc:
            self.video.proc.kill()
        video.adb('shell', 'pkill -f com.genymobile.scrcpy')


def main():
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s',
                        handlers=[logging.StreamHandler(),
                                  logging.FileHandler(LOG_DIR / 'phone-screen.log')])
    # SteamOS keeps background services on cores 0-4, the slow ones among them; the pictures come
    # 30 times a second and need the cores that apps get
    try:
        os.sched_setaffinity(0, {3, 4, 5, 6, 7})
    except (OSError, ValueError) as e:
        log.info('staying on cores %s: %s', sorted(os.sched_getaffinity(0)), e)
    cv2.setNumThreads(2)
    # Frametop's desktop session hides SteamVR's path registry behind its own config dir.
    os.environ['XDG_CONFIG_HOME'] = str(HOME / '.config')
    openvr.init(openvr.VRApplication_Background)
    openvr.shutdown()
    openvr.init(openvr.VRApplication_Overlay)
    log.info('started')
    idle = os.environ.get('PHONE_EXIT_IDLE')
    App().run(exit_idle=float(idle) if idle else None)


if __name__ == '__main__':
    sys.exit(main())
