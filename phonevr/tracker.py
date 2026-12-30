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
import threading
import time
from pathlib import Path

import cv2
import numpy as np
import openvr

from phonevr.phone import device, phonelink, video
from phonevr.screen import body, home, pointer, sharedtex
from phonevr.tracking import cameras, dimmer, fusion, hand, headhist, light, steady
from phonevr.tracking.sensors import yaw_matrix

HOME = Path.home()
LOG_DIR = HOME / '.local/state/phone-screen'
log = logging.getLogger('phone-screen')

UNSEEN = 15.0       # s: not found for so long, the phone isn't in use in VR: its Home gesture works again
LEAD = 0.03         # s: how far ahead to draw, if SteamVR doesn't say when the next picture is shown
TRIM = -0.045       # s: match the phone as seen: the headset's camera picture of it is this much late (measured 2026-12-30)
HOLD = 1.2          # s: how long the screen stays, where it was, once the lights are gone
STILL = 4.0         # s: ...and if the phone isn't being turned
FADE_OUT, FADE_IN = 0.35, 0.12      # s: it never goes or comes at a stroke: that looks like flicker
SILENT = 2.0        # s: how long the phone's sensors may be silent while its lights are seen
COVERED = 5.0       # s: ...and while a hand covers some of them and the phone hasn't moved




def mat34(M):
    m = openvr.HmdMatrix34_t()
    for r in range(3):
        for c in range(4):
            m.m[r][c] = float(M[r, c])
    return m


# which window has the focus on the apps' display
FOCUS = ("D=$(dumpsys display | grep -oE 'DisplayInfo.\"scrcpy[^,]*, displayId [0-9]+' | grep -oE '[0-9]+$' | tail -1); "
         "dumpsys window displays | grep -E 'mDisplayId=|mCurrentFocus=' | grep -A9 \"mDisplayId=$D \" | grep -m1 mCurrentFocus=")


def bare(focus):
    """Is it Android's own launcher, with no app over it? (Its app list and open apps are other
    windows.) Pixels: SecondaryDisplayLauncher; Samsung: DeX's SecondaryLauncher."""
    return bool(focus) and ('SecondaryDisplayLauncher' in focus or 'SecondaryLauncher' in focus)


# Samsung's Auto Blocker ends Wi-Fi debugging, and us with it, when it switches itself back on. The
# phone app isn't allowed to read when that is, but adb is.
BLOCKER = ('echo "$(cut -d. -f1 /proc/uptime) $(settings get secure rampart_auto_enabled_deadline_elapsed) '
           '$(settings get secure rampart_main_switch_enabled) $(settings get secure rampart_auto_enabled_switch_enabled)"')
WARN = 5                        # minutes before


def blocker_in(answer):
    """Minutes until Auto Blocker switches itself on, or None if it won't (or this is no Samsung)."""
    try:
        up, deadline, on, auto = (int(v) for v in answer.split())
    except (AttributeError, ValueError):
        return None
    left = deadline / 1000 - up
    return left / 60 if not on and auto and left > 0 else None


class App:
    def __init__(self):
        self.ov = openvr.IVROverlay()
        self.sys = openvr.VRSystem()
        self.handle = self.ov.createOverlay('phonescreen.screen', 'Phone screen')
        self.ov.setOverlaySortOrder(self.handle, 5)
        self.ov.setOverlayFlag(self.handle, openvr.VROverlayFlags_NoBackside, True)
        self.tex = sharedtex.SharedTexture(self.ov, self.handle)
        self.body = self.pose = None        # pose: where the phone's screen is, or was last (4x4, portrait)
        if os.environ.get('PHONE_BODY') != '0':
            try:
                self.body = body.Body(self.ov, device.current, log.info)
            except Exception:
                log.exception('no phone body')
        self.rec = open(LOG_DIR / 'track.csv', 'w', buffering=1) if os.environ.get('PHONE_REC') else None
        self.sideways = 0           # quarter turns from portrait to the picture
        self.fingers = {}           # touches on the real screen: pointer -> (x, y) mm from its centre
        self.phone = phonelink.PhoneLink(log=log.info, on_touch=self.on_touch, on_phone=self.on_phone)
        threading.Thread(target=self.keep_reverse, daemon=True).start()
        # apps run on a virtual display the size of the real screen; only VR shows it
        log.info('phone: %s', device.current.describe())
        self.video = video.PhoneVideo(max_size=900, log=log.info, new_display=device.current.display, audio=True)
        self.home = home.Home(self.video, log=log.info, link=self.phone)
        threading.Thread(target=self.watch_apps, daemon=True).start()
        threading.Thread(target=self.watch_blocker, daemon=True).start()
        self.buttons = video.ButtonsOff(log=log.info)
        self.buttons_next = 0.0
        self.ending = False         # Auto Blocker is about to cut us off: the Home button has to be back by then
        hmd = openvr.k_unTrackedDeviceIndex_Hmd
        self.period = 1 / (self.sys.getFloatTrackedDeviceProperty(hmd, openvr.Prop_DisplayFrequency_Float) or 90.0)
        self.to_light = self.sys.getFloatTrackedDeviceProperty(hmd, openvr.Prop_SecondsFromVsyncToPhotons_Float)

        self.pointer = pointer.Pointer(self.ov, self.sys, self.handle, self.touch, self.scroll, self.home.back, log.info)
        self.cams = cameras.Cameras()
        self.heads = headhist.HeadHistory(self.sys)
        self.fusion = fusion.PositionFusion()
        self.steady = steady.Steady()
        self.hand = hand.Hand()
        self.start = 0              # which of the app's starts self.finder belongs to
        self.finder, self.switch = light.DotFinder(), light.DotSwitch()
        self.wander, self.rest, self.dimmer = light.Wander(), light.Rest(), dimmer.Dimmer(log.info)
        self.sights = collections.deque()   # (time, centre, covariance): from the cameras' thread
        self.counts = collections.Counter() # what became of the camera pictures, for the log
        self.lights_sent = 0.0

        self.seen = 0.0             # when the phone was last found
        self.placed = self.shown = False
        self.visible = False                # is its overlay shown (maybe black)?
        self.let_go = -1.0                  # what self.seen was when the screen was let go
        self.alpha, self.faded = 0.0, 0.0   # how solid the screen is; when that was last changed
        self.blinks = 0
        self.wide = self.texel = None       # the shape the picture must have (width / height); the one its pixels have now
        self.home_version = self.hand_version = self.frame_no = -1
        self.uploaded = self.pictured = self.gap = 0.0      # gap: the longest wait for a new picture, s
        self.pictures = 0
        threading.Thread(target=self.sight_loop, daemon=True).start()

    # ---- the phone's side

    def on_touch(self, action, pid, x, y, p):
        """A touch on the real screen goes to our home screen, or to the app on the virtual display."""
        w, h = device.current.screen_mm
        if action == 'up':
            self.fingers.pop(pid, None)
        else:
            self.fingers[pid] = (x - 0.5) * w, (0.5 - y) * h
        if self.sideways:               # the picture lies across the phone (picture_axes): so do its touches
            x, y = (y, 1 - x) if self.sideways > 0 else (1 - y, x)
        self.touch(action, pid, x, y, p)

    def touch(self, action, pid, x, y, p):
        """A touch at (x, y) of the shown picture, 0-1: a finger's, or the controller's."""
        if not self.home.touch(action, pid, x, y, p):
            self.video.touch({'down': video.DOWN, 'up': video.UP, 'move': video.MOVE}[action], pid & 0xffff, x, y, p)

    def scroll(self, x, y, dx, dy):
        if not self.home.wheel(dx, dy):
            self.video.scroll(x, y, dx, dy)

    def on_phone(self, phone):
        """The app said hello with a different phone than the one we started with."""
        if light.places(phone.screen_mm) != light.AT_FIRST:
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
                if video.adb('reverse', 'tcp:%d' % phonelink.PORT, 'tcp:%d' % phonelink.PORT).returncode:
                    video.reconnect(log.info)
                away += 1
            time.sleep(5 if away < 12 else 20)

    def watch_blocker(self):
        """Say it in VR, and on the phone's start screen, before Auto Blocker ends the session."""
        shell, warned = video.Shell(), False
        while True:
            time.sleep(20)
            if not self.phone.tracking:
                continue
            left = blocker_in(shell.run(BLOCKER))
            self.phone.send('blocker %d' % (-1 if left is None else left))
            self.ending = left is not None and left < 1.5
            if left is None or left > WARN:
                warned = False
            elif not warned:
                warned = True
                log.info('Auto Blocker switches itself on in %.0f min', left)
                self.home.say('Auto Blocker: %d min' % round(left), 8.0)

    def watch_apps(self):
        """Back to our home screen when the open app closes (Android shows its own launcher).
        Asked through one adb shell kept open, not a new adb each time."""
        shell, empty = video.Shell(), 0
        while True:
            time.sleep(0.6 if self.home.up else 0.2)
            if self.home.mode != 'app' or time.monotonic() - self.home.opened < 0.4:
                continue
            opened, focus = self.home.opened, shell.run(FOCUS)
            if not focus or opened != self.home.opened:
                continue
            # nothing has the focus: no launcher there (device.plain) and no app, or one app follows another
            empty = empty + 1 if 'mCurrentFocus=null' in focus else 0
            if 'Window{' in focus or empty >= 3 and device.current.plain:
                self.home.on_top(empty > 0 or bare(focus))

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
                    self.rest, self.dimmer = light.Rest(), dimmer.Dimmer(log.info)
                    self.phone.send('bright 1')
                    self.lights_sent = 0.0
                self.care(time.monotonic())
                if not self.switch.started and not self.rest.resting and time.monotonic() - self.lights_sent > 2:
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

    def care(self, now):
        """Spare the phone's screen: the lights wander, and go out while nobody uses it."""
        moved = self.wander.step(now)
        if moved:
            self.hand.moved()
        was = self.rest.resting
        rest = self.rest.update(now, self.seen, bool(self.fingers) or self.phone.turned() > 0.035)
        if rest != was or moved and not rest:
            self.phone.send(light.Rest.DARK if rest else self.switch.line())

        b = self.dimmer.update(now, self.seen)
        if b is not None:
            self.phone.send('bright %.2f' % b)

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
            self.dimmer.sample(now, dots)
            if self.rec:        # A: how far the sensors' tilt was put right (degrees), and how silent they were
                self.rec.write('A,%.4f,%.2f,%.3f,%d\n' % (t, f.lean, silent, dots))
                # F: a sighting (time, cameras, centre, covariance); Y: the heading, the sensors' turn
                self.rec.write('F,%.5f,light%d,%.5f,%.5f,%.5f,%s\n' % (t, cams, *centre, ','.join('%.4g' % v for v in cov.ravel())))
                self.rec.write('Y,%.5f,%.5f,%d,%s\n' % (t, f.yaw, cams, ','.join('%.5f' % v for v in S.ravel())))
        else:
            self.counts[f.why] += 1
            self.dimmer.sample(now, 0)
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
        app = self.home.live(now, self.video.frame_no)
        lost = now - self.seen
        here = lost < (COVERED if covered else STILL if self.phone.turned() < 0.05 else HOLD) and self.phone.fresh(SILENT)
        if lost > HOLD:
            # once let go it stays away until the lights are found: a hand over them that comes and goes
            # isn't a reason to show it again
            here = here and self.let_go != self.seen
            if not here:
                self.let_go = self.seen
        if here:
            landscape = bool(app and frame and frame[1] > frame[2])
            R = self.finder.R           # as the lights showed it, if the sensors have gone quiet
            if R is None or self.phone.silent(now) < 0.12:
                R = yaw_matrix(self.finder.yaw) @ self.phone.R_ahead(aim)
            centre, R = self.steady.step(aim, self.fusion.position(aim), R)
            self.pose = np.eye(4)
            self.pose[:3, :3], self.pose[:3, 3] = R, centre
            R, self.sideways = self.picture_axes(R, landscape)
            M = np.eye(4)
            M[:3, :3] = R
            M[:3, 3] = centre + R[:, 2] * (0.0001 if self.body else 0.002)  # just over the body's front (body.py)
            sw, sh = device.current.screen_m
            self.wide = sh / sw if landscape else sw / sh
            self.ov.setOverlayWidthInMeters(self.handle, float(sh if landscape else sw))
            self.ov.setOverlayTransformAbsolute(self.handle, openvr.TrackingUniverseStanding, mat34(M))
            self.placed = True
            if self.rec:            # D: what's drawn (when it's seen, less LEAD; centre, screen axes)
                self.rec.write('D,%.4f,%.5f,%.5f,%.5f,%s\n' % (aim - LEAD, *M[:3, 3], ','.join('%.5f' % v for v in R.T.ravel())))
        self.draw_body(now, here)       # right after the screen, so that SteamVR gets both places at once
        self.home.tick(now)
        self.paint(now, app, frame)
        show = here and self.placed and (frame is not None or not app)
        self.fade(now, show)
        self.pointer.step(now, self.fusion.position(aim) if show else None)
        if now > self.buttons_next:
            self.buttons_next = now + 2
            self.buttons.set(self.phone.tracking and now - self.seen < UNSEEN and not self.ending)

    def fade(self, now, show):
        """Bring the screen in, or let it go, over a moment. With a phone body round it, it goes black
        and stays as the body's front, which has a hole there; without one it becomes see-through."""
        dt, self.faded = min(now - self.faded, 0.05), now
        alpha = min(1.0, self.alpha + dt / FADE_IN) if show else max(0.0, self.alpha - dt / FADE_OUT)
        if show and 0 < self.alpha < 1 and not self.shown:
            self.blinks += 1            # it came back before it was gone
        if alpha != self.alpha:
            self.alpha = alpha
            if self.body:
                self.ov.setOverlayColor(self.handle, alpha, alpha, alpha)
            else:
                self.ov.setOverlayAlpha(self.handle, alpha)
        visible = alpha > 0 or bool(self.body and self.body.out)
        if visible != self.visible:
            self.visible = visible
            (self.ov.showOverlay if visible else self.ov.hideOverlay)(self.handle)
        if show != self.shown:
            self.shown = show
            log.info('screen %s', 'shown' if show else 'hidden (lights lost for %.1f s)' % (now - self.seen))

    def draw_body(self, now, here):
        """The phone's body round the screen; it stays where the phone was put down."""
        if not self.body:
            return
        try:
            head = self.heads.at(now)
            self.body.step(now, self.pose, None if head is None else head[:3, 3], here,
                           self.seen if self.phone.tracking else 0.0, self.phone.turned() > 0.035,
                           not self.phone.fresh(SILENT), device.current, mat34)
        except Exception:               # the screen matters more
            log.exception('phone body switched off')
            broken, self.body = self.body, None
            self.ov.setOverlayColor(self.handle, 1, 1, 1)
            self.ov.setOverlayAlpha(self.handle, self.alpha)
            try:
                broken.close()
            except Exception:
                pass

    def rounded(self, img):
        """The picture as it's shown: just as high as the screen, whatever its pixels say, with round corners."""
        if self.wide:
            texel = round(self.wide * img.shape[0] / img.shape[1], 4)
            if texel != self.texel:
                self.texel = texel
                self.ov.setOverlayTexelAspect(self.handle, texel)
        return body.round_corners(img, self.body.radius) if self.body else img

    def paint(self, now, app, frame):
        """A new picture, when the app's (or our home screen) or the hand over it has changed."""
        hand_version = self.hand.version
        if not app:
            if self.home.version != self.home_version or hand_version != self.hand_version:
                self.home_version, self.hand_version = self.home.version, hand_version
                img = self.rounded(self.home.hinted(self.hand.shown(self.home.image())))
                self.pointer.picture(img.shape[1], img.shape[0])
                self.tex.show(img)
            self.frame_no = -1
        elif frame and (self.video.frame_no != self.frame_no or hand_version != self.hand_version
                        or self.home.version != self.home_version) and now - self.uploaded > 0.012:
            if self.video.frame_no != self.frame_no:
                self.pictures += 1
                self.gap = max(self.gap, now - self.pictured)
                self.pictured = now
            self.frame_no, self.hand_version, self.uploaded = self.video.frame_no, hand_version, now
            self.home_version = self.home.version
            try:
                img = self.rounded(self.home.hinted(self.hand.shown(frame[0], self.sideways)))
                self.pointer.picture(img.shape[1], img.shape[0])
                self.tex.show(img)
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
                log.info('last 30 s: %s; sensor readings %d, first by %s, longest wait %.0f ms; %d app pictures, longest wait %.0f ms',
                         dict(self.counts), self.phone.count - readings, dict(self.phone.first), 1e3 * self.phone.gap,
                         self.pictures, 1e3 * self.gap)
                log.info('smoothed away while held still: %.1f mm, %.2f degrees', *self.steady.report())
                log.info('hand: %s; blinks saved: %d', self.hand.report(), self.blinks)
                self.blinks = 0
                self.pictures, self.gap = 0, 0.0
                self.phone.first.clear()
                self.phone.gap = 0.0
                self.counts.clear()
                readings, logged = self.phone.count, t0
            time.sleep(max(0.0, following - time.monotonic()))

    def close(self):
        """Put the headset and the phone back as they were."""
        self.buttons.set(False)
        if self.body:
            self.body.close()
        self.ov.hideOverlay(self.handle)
        self.ov.destroyOverlay(self.handle)
        self.video.stop = True
        if self.video.proc:
            self.video.proc.kill()
        video.adb('shell', 'pkill -f com.genymobile.scrcpy')
        if self.phone.lent and not self.phone.tracking:     # last of all: this cuts us off, so the Home button has to be back by now
            if video.ButtonsOff.restore():
                video.adb('shell', 'settings put global adb_wifi_enabled 0')
                log.info("the phone's Wi-Fi debugging: off again")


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
