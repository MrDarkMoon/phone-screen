"""Phone Screen: your Android phone's screen in VR, on top of the real phone.

The real phone shows a tracking pattern (pattern.py) that the headset's cameras find
(markers.py); the phone's motion sensor (sensors.py) keeps its turning smooth between
sightings. Its picture comes over Wi-Fi from scrcpy's server (video.py) and is drawn as
a SteamVR overlay at the phone's pose (sharedtex.py).
"""
import logging
import os
import subprocess
import sys
import collections
import threading
import time
from pathlib import Path

import numpy as np
import openvr

import facetrack
import fusion
import hand
import headhist
import home
import learn
import light
import markers
import pattern
import phonelink
import sensors
import sharedtex
import solve
import train
import video

HOME = Path.home()
LOG_DIR = HOME / '.local/state/phone-screen'
log = logging.getLogger('phone-screen')

HOLD = 0.4          # keep showing the screen this long after the cameras lose it
HOLD_SENSORS = 2.0  # ...or this long while the phone's own sensors still say how it's turned
LIGHT_LEAD = 0.03   # light only: how far ahead to draw (the learned lead swings about too much)
LIGHT_HOLD = 0.8    # light only: how long the screen stays, where it was, once the dots are gone
LIGHT_COVERED = 5.0 # ...and how long while a finger covers just one of them and the phone hasn't moved
LEVEL = 210         # the pattern's starting brightness (Brightness learns a better one)


def say(text):
    try:
        subprocess.Popen(['clip-tts', 'say', text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def mat34(M):
    m = openvr.HmdMatrix34_t()
    for r in range(3):
        for c in range(4):
            m.m[r][c] = float(M[r, c])
    return m


def from34(m):
    M = np.eye(4)
    for r in range(3):
        for c in range(4):
            M[r, c] = m.m[r][c]
    return M


class PositionFilter:
    """Median of the last 3 sightings (drops one-frame jumps), then a One Euro filter:
    heavy smoothing while the phone is still, little while it moves."""

    def __init__(self, min_cutoff=0.8, beta=3.0, d_cutoff=1.0):
        self.min_cutoff, self.beta, self.d_cutoff = min_cutoff, beta, d_cutoff
        self.recent = []
        self.x = self.dx = self.t = None

    @staticmethod
    def _alpha(cutoff, dt):
        tau = 1.0 / (2 * np.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def __call__(self, t, x):
        self.recent = (self.recent + [x])[-3:]
        x = np.median(np.array(self.recent), axis=0)
        if self.x is None:
            self.x, self.dx, self.t = x, np.zeros(3), t
            return x
        dt = max(t - self.t, 1e-3)
        self.t = t
        dx = (x - self.x) / dt
        self.dx = self.dx + self._alpha(self.d_cutoff, dt) * (dx - self.dx)
        cutoff = self.min_cutoff + self.beta * np.linalg.norm(self.dx)
        self.x = self.x + self._alpha(cutoff, dt) * (x - self.x)
        return self.x


class Brightness:
    """Learns the pattern brightness the cameras like best: every few seconds it tries a
    step brighter or dimmer, and keeps it if the markers were seen more (hill climbing)."""
    STEP, LOW, HIGH, TRIAL = 12, 190, 255, 3.0   # below ~150 the cameras lose the markers

    def __init__(self, level):
        self.level = min(self.HIGH, max(self.LOW, level))
        self.best = None            # (score, level) to beat
        self.trial_start = None
        self.score = 0.0
        self.direction = -1

    def sighting(self, p):
        self.score += min(p['cams'], 3) * (1 + p['corners'] / 8)

    def update(self, now, phone_seen):
        """Returns a new level to show, or None."""
        if self.trial_start is None:
            self.trial_start, self.score = now, 0.0
            return None
        if now - self.trial_start < self.TRIAL:
            return None
        score, self.trial_start, self.score = self.score, now, 0.0
        if not phone_seen:
            return None                 # nothing to judge by: keep it as it is
        if self.best is None or score >= self.best[0] * 0.95:
            self.best = (score, self.level)
        else:                           # worse: go back, and try the other way next
            self.level = self.best[1]
            self.direction = -self.direction
            self.best = (self.best[0] * 0.9, self.level)   # forget slowly: the room changes
            return self.level
        nxt = min(self.HIGH, max(self.LOW, self.level + self.direction * self.STEP))
        if nxt == self.level:
            self.direction = -self.direction
            return None
        self.level = nxt
        return nxt


def orthonormal(R):
    u, _, vt = np.linalg.svd(R)
    return u @ vt


class App:
    def __init__(self):
        self.ov = openvr.IVROverlay()
        self.sys = openvr.VRSystem()
        self.handle = self.ov.createOverlay('phonescreen.screen', 'Phone screen')
        self.ov.setOverlaySortOrder(self.handle, 5)
        self.tex = sharedtex.SharedTexture(self.ov, self.handle)
        # PHONE_LIGHT=1: the pattern only for the first moments (it shows which way the phone points),
        # then a black screen with two steady dots (light.py), the motion sensors, and nothing else
        self.light_mode = os.environ.get('PHONE_LIGHT') == '1'
        self.tracker = light.LightTracker() if self.light_mode else markers.MarkerTracker()
        self.dots = light.DotFinder()
        self.dot_sent = 0.0
        self.hand = hand.Hand()     # your hand over the phone, painted onto the VR picture
        self.hand_version = 0
        self.switch = light.DotSwitch()
        self.fingers = {}           # touches on the real screen: pointer -> (x, y) in mm
        self.buttons = video.ButtonsOff(log=log.info)
        self.buttons_next = 0.0
        self.accq = collections.deque()
        # our phone app (android/): the pattern, the sensors and the touches
        self.page = self.sensors = phonelink.PhoneLink(
            log=log.info, on_touch=self.on_touch, on_accel=lambda t, a: self.accq.append((t, a)),
            on_phone=self.on_phone)
        port = phonelink.PORT
        self.page_seen = False
        threading.Thread(target=self.keep_reverse, args=(port,), daemon=True).start()
        # apps run on a virtual display the size of the real screen; only VR shows it
        log.info('phone: %s', pattern.current.describe())
        self.video = video.PhoneVideo(max_size=900, log=log.info, new_display=pattern.current.display,
                                     audio=True)
        self.home = home.Home(self.video, log=log.info)
        self.home_version = -1
        threading.Thread(target=self.watch_apps, daemon=True).start()
        self.fusion = fusion.PositionFusion()
        if self.light_mode:         # measured 2026-12-29: 30 steady sightings a second follow best like this
            self.fusion.accel_noise, self.fusion.vel_damp = 8.0, 0.5
            self.fusion.max_ahead = 0.09
        self.learner = learn.Learner(self.sensors, log=log.info)
        self.bright = Brightness(self.learner.v['level'])
        self.trainer = train.Trainer(self.learner, log=log.info)
        self.training_shown = False
        self.raw_pose = None        # the tracker's estimate before the trained correction
        self.taps = {}              # training: pointer -> (time, x, y) it went down
        self.offset = None          # heading of the sensors' frame in the VR world, radians
        self.centre = None
        self.cam_R = None           # the screen's axes from the last sighting, world
        self.pose = None
        self.seen = 0.0
        self.shown = False
        self.frame_no = -1
        self.uploaded = 0.0
        self.stats = [0, 0, 0, 0]   # sightings: markers in one camera, in two or more; outline only; face
        self.rec = open(LOG_DIR / 'track.csv', 'w', buffering=1) if os.environ.get('PHONE_REC') else None
        self.face = facetrack.FaceTracker(log=log.info)
        self.facelearn = {'yunet': facetrack.FaceLearner(self.learner.v, log=log.info),
                          'phone': facetrack.FaceLearner(self.learner.v, log=log.info, prefix='fbox_',
                                                         what="the phone's face box")}
        self.page.face = self.face
        # the phone sends it only when its stream starts; until then, the last one (or a guess)
        self.face.caminfo(*self.learner.v.get('caminfo', (640, 480, 380.0, 380.0, 320.0, 240.0, 270)))
        self.face.on_info = lambda info: self.learner.v.__setitem__('caminfo', list(info))
        self.cam_on = False
        self.face_done = 0          # face results handled so far
        self.marker_sights = collections.deque(maxlen=60)  # (time, centre, axes): the face learns from these
        self.sightq = collections.deque()
        self.dotq = collections.deque()     # light only: (time, centre, covariance, cameras)
        self.drops = collections.Counter()  # what happened to camera finds, for the log
        self.heads = headhist.HeadHistory(self.sys)
        self.learner.start_timing(self.heads)
        threading.Thread(target=self.sight_loop, daemon=True).start()

    def on_touch(self, action, pts):
        """Touches on the real screen (the pattern page) go to the apps' virtual display;
        in training, a tap says the phone is lined up."""
        w, h = pattern.current.screen_mm
        for pt in pts:
            if action == 'up':
                self.fingers.pop(pt['id'], None)
            else:
                self.fingers[pt['id']] = ((pt['x'] - 0.5) * w, (0.5 - pt['y']) * h)
        if self.trainer.active:
            for pt in pts:
                if action == 'down':
                    self.taps[pt['id']] = (time.monotonic(), pt['x'], pt['y'])
                elif action == 'up' and pt['id'] in self.taps:
                    t0, x0, y0 = self.taps.pop(pt['id'])
                    if time.monotonic() - t0 < 0.5 and abs(pt['x'] - x0) + abs(pt['y'] - y0) < 0.05:
                        self.trainer.tap(self.raw_pose)
            return
        a = {'down': video.DOWN, 'up': video.UP, 'move': video.MOVE}[action]
        for pt in pts:
            pid, p = int(pt['id']) & 0xffff, float(pt.get('p') or 1.0)
            if not self.home.touch(action, pid, pt['x'], pt['y'], p):
                self.video.touch(a, pid, pt['x'], pt['y'], p)

    def on_phone(self, phone):
        """The app said hello with a different phone (or layout) than the one we started with."""
        if phone.display != self.video.new_display:
            self.video.set_display(phone.display)

    def keep_reverse(self, port):
        """adb reverse brings the phone's 127.0.0.1:port here. It's lost when the phone's
        Wi-Fi debugging reconnects, so it's set again whenever the phone isn't connected:
        often at first, then less often the longer it stays away."""
        away = 0
        while True:
            if self.page.connected:
                away = 0
            else:
                video.adb('reverse', 'tcp:%d' % port, 'tcp:%d' % port)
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

    def cam_time(self, name, stamp_ns):
        """When a camera's picture was really taken (our clock): its stamp, less its delay."""
        return stamp_ns / 1e9 - self.learner.delay(name)

    def sight_loop(self):
        """The cameras' side, in its own thread: a full search can take 80 ms, and the
        screen mustn't wait for it. Each sighting goes to the main loop with its fitted pose.
        Every camera's picture gets the head's pose at its own moment (headhist.py)."""
        while True:
            try:
                p, stamp = self.tracker.step()
            except Exception:
                log.exception('camera search failed')
                time.sleep(1)
                continue
            if p is None:
                time.sleep(0.003)
                continue
            self.drops['found'] += 1
            if p['kind'] == 'light':
                self.dot_sight(p)
                continue
            items = p['cam_obs'] if p['kind'] == 'markers' else p['outlines']
            times = [self.cam_time(o['name'], o['stamp']) for o in items]
            heads = [self.heads.at(t) for t in times]
            if any(h is None for h in heads):
                self.drops['no head pose'] += 1
                continue
            tc = float(np.mean(times))
            try:
                fitted = self.refine(p, heads, tc)
            except (np.linalg.LinAlgError, ValueError) as e:
                self.drops[str(e)[:30]] += 1
                continue
            self.sightq.append((tc, heads[0], p, fitted))
            if p['kind'] == 'markers':     # the timing learner: is the phone lying still?
                still = self.sensors.still()
                for o in p['cam_obs']:
                    self.learner.timing_sample(o['name'], o['stamp'] / 1e9, o['centre'], still)

    def lead(self):
        return LIGHT_LEAD if self.light_mode else self.learner.v['lead']

    def dot_sight(self, p):
        """Light only: where the dot is, and from it (and the sensors' turn) the screen's centre."""
        times = [self.cam_time(o['name'], o['stamp']) for o in p['obs']]
        heads = [self.heads.at(t) for t in times]
        if any(h is None for h in heads) or self.offset is None or not self.sensors.fresh():
            self.drops['no head pose or sensors'] += 1
            return
        S = self.sensors.R_at(float(np.mean(times)))
        r = self.dots.find(p['obs'], heads, times, S)
        if r is None:
            self.drops[self.dots.why] += 1
            if self.dots.held and np.mean(times) - self.dots.held < 0.05 and len(p['obs']) == 2:
                self.see_hand(p, heads, S, self.dots.last[1])       # the phone lies still under the hand
            return
        t, centre, cov, cams, dots = r
        self.offset = self.dots.yaw         # the two dots keep the heading right
        self.drops['%d dots, %d cameras' % (dots, cams)] += 1
        self.dotq.append((t, centre, cov, cams, S))
        if len(p['obs']) == 2:
            self.see_hand(p, heads, S, centre)

    def see_hand(self, p, heads, S, centre):
        try:
            self.hand.look([(o['image'], o['cam'], H) for o, H in zip(p['obs'], heads)],
                           sensors.yaw_matrix(self.offset) @ S, centre)
        except Exception:
            log.exception('hand picture failed')
            return
        now = time.monotonic()
        if self.tracker.light_only and self.switch.update(now, self.hand.over, self.hand.lit,
                                                          list(self.fingers.values()), now - self.seen):
            self.page.send(self.switch.line())
            self.dots.dark = self.switch.off
            self.drops['light switched'] += 1
            if self.rec:
                self.rec.write('L,%.4f,%s,%s\n' % (now, self.switch.off, ','.join('%.0f' % v for v in self.hand.over)))

    def light_step(self, now):
        """Light only: from the pattern to the dot once the heading is sure, and the dot's sightings."""
        if not getattr(self.page, 'tracking', False):
            if self.tracker.light_only:
                self.tracker.light_only = False
                self.fingers.clear()
                self.marker_sights.clear()
                self.offset = None      # the sensors may start from another heading next time
                self.dot_sent = 0.0
                log.info('light only: off')
            return
        if not self.tracker.light_only:
            if now - self.dot_sent > 5:     # an app left over from before may still show the dot
                self.dot_sent = now
                self.page.send('light -1')
                self.page.send('cam off')
            if self.drops['bad fit'] > 15 and not any(now - m[0] < 1 for m in self.marker_sights):
                self.offset = None
                self.drops['bad fit'] = 0
                log.info('light only: the heading does not fit the pattern, learning it again')
            near = [m for m in self.marker_sights if now - m[0] < 3]
            if len(near) >= 30 and self.offset is not None and self.sensors.fresh():
                # the heading from all of the pattern's sightings together
                num = den = 0.0
                for t, _, C in near:
                    Q = self.sensors.R_at(t)
                    num += np.sum(Q[2] * C[0] - Q[0] * C[2])
                    den += np.sum(Q[0] * C[0] + Q[2] * C[2])
                self.offset = float(np.arctan2(num, den))
                self.dots.expect(now, near[-1][1], self.offset)
                self.tracker.light_only = True
                self.switch = light.DotSwitch()
                self.dots.dark = None
                self.page.send(self.switch.line())
                log.info('light only: on')
                say('Light only, now.')
        while self.dotq:
            t, centre, cov, cams, S = self.dotq.popleft()
            self.stats[cams - 1] += 1
            self.learner.sighted(t, centre)
            if self.rec:
                self.rec.write('F,%.5f,light%d,%.5f,%.5f,%.5f,%s\n' % (t, cams, *centre, ','.join('%.4g' % v for v in cov.ravel())))
                self.rec.write('Y,%.5f,%.5f,%d,%s\n' % (t, self.offset, cams, ','.join('%.5f' % v for v in S.ravel())))
            self.fusion.sight(t, centre, None, cov=cov)
            self.seen = now

    def refine(self, p, heads, tc):
        """One fit over every corner every camera saw (solve.py), in the world: each camera's
        rays placed by the head's pose at that camera's moment. It leans on the phone's own
        sense of its turn; with no markers readable it uses the screen's lit outline.
        Returns the screen's centre and axes in the world, the fit's angle error, and the
        centre in the (first camera's) head frame."""
        prior = None
        if self.sensors.fresh() and self.offset is not None:
            prior = sensors.yaw_matrix(self.offset) @ self.sensors.R_at(tc)
        if p['kind'] == 'outline':
            return self.from_outlines(p, heads, prior)
        pts, rays, orgs = [], [], []
        for o, H in zip(p['cam_obs'], heads):
            pts.append(o['points'])
            rays.append(o['rays'] @ H[:3, :3].T)
            orgs.append(o['origins'] @ H[:3, :3].T + H[:3, 3])
        H0 = heads[0]
        R0 = prior if prior is not None else H0[:3, :3] @ p['R']
        t0 = H0[:3, :3] @ p['centre'] + H0[:3, 3]
        R, t, _, rms = solve.fit(np.concatenate(pts), np.concatenate(rays), np.concatenate(orgs), R0, t0,
                                 R_prior=prior)
        if rms > 0.003 or not (0.12 < np.linalg.norm(t - H0[:3, 3]) < 1.2):
            raise ValueError('bad fit')
        for ol in p['outlines']:        # the same frame's outline: how much does the glow widen it?
            H = self.heads.at(self.cam_time(ol['name'], ol['stamp']))
            if H is None:
                continue
            res = solve.Outline(ol['rays'], ol['origin'], pattern.current.screen_m).residual(H[:3, :3].T @ R, H[:3, :3].T @ (t - H[:3, 3]))
            self.learner.glow_seen(ol['name'], float(np.median(res)))
        return t, R, rms, H0[:3, :3].T @ (t - H0[:3, 3])

    def from_outlines(self, p, heads, prior):
        """Where the screen is from its lit outline, its turn known from the phone's sensors."""
        if prior is None:
            raise ValueError('no turn to fit the outline with')
        fits = []
        for ol, H in zip(p['outlines'], heads):
            Hr = H[:3, :3]
            o = solve.Outline(ol['rays'], ol['origin'], pattern.current.screen_m)
            t, rms = o.fit(Hr.T @ prior, margin=self.learner.glow(ol['name']))
            if rms < 0.004 and 0.15 < np.linalg.norm(t) < 2.0:
                fits.append((rms, Hr @ t + H[:3, 3]))
        if not fits:
            raise ValueError('no outline fitted')
        w = np.array([1 / (r + 5e-4) for r, _ in fits])
        t = np.sum([wi * f[1] for wi, f in zip(w, fits)], axis=0) / w.sum()
        H0 = heads[0]
        return t, prior, min(r for r, _ in fits), H0[:3, :3].T @ (t - H0[:3, 3])

    def learn_heading(self, C, t):
        """Line the phone's sensor frame up with the world, from axes C sighted at time t."""
        S = self.sensors.R_at(t)
        a = np.arctan2(np.sum(S[2] * C[0] - S[0] * C[2]), np.sum(S[0] * C[0] + S[2] * C[2]))
        err = np.linalg.norm(sensors.yaw_matrix(a) @ S - C)
        if err > 0.35:          # the cameras and the sensor disagree: a bad sighting
            return
        if self.offset is None:
            self.offset = a
            log.info('heading learned (fit %.2f)', err)
        else:
            d = (a - self.offset + np.pi) % (2 * np.pi) - np.pi
            self.offset += 0.05 * d

    def orientation(self):
        """The screen's axes in the world: x right, y up (portrait), z out of the screen."""
        if self.sensors.fresh() and self.offset is not None:
            R = sensors.yaw_matrix(self.offset) @ self.sensors.R_ahead(time.monotonic() + self.lead())
        elif self.cam_R is not None:
            R = self.cam_R
        else:
            return None
        return R

    def picture_turn(self, landscape):
        """Quarter turns from the phone's portrait to the picture, the same way as picture_axes."""
        if not landscape or self.raw_pose is None:
            return 0
        return 1 if self.raw_pose[1, 0] > 0 else -1

    @staticmethod
    def picture_axes(R, landscape):
        """Overlay axes: x right, y up as the picture shows (landscape: whichever side is higher)."""
        x, y, z = R[:, 0], R[:, 1], R[:, 2]
        if landscape:
            x, y = (-y, x) if x[1] > 0 else (y, -x)
        return np.stack([x, y, z], axis=1)

    def step(self):
        now = time.monotonic()
        req = LOG_DIR / 'snap-request'     # touch this file to get selfie-camera pictures from the phone
        if req.exists() and hasattr(self.page, 'snap'):
            req.unlink()
            self.page.snap(4)
        if self.rec:            # P: the head's pose now, for working out the cameras' timing later
            hp = self.sys.getDeviceToAbsoluteTrackingPose(openvr.TrackingUniverseStanding, 0, 1)[0]
            if hp.bPoseIsValid:
                self.rec.write('P,%.5f,%s\n' % (now, ','.join('%.6f' % v for v in
                                                              from34(hp.mDeviceToAbsoluteTracking)[:3].ravel())))
        if self.page.connected and not self.page_seen:
            self.page.set_level(self.bright.level)
        self.page_seen = self.page.connected
        if not self.light_mode:
            self.learner.update(now, self.bright.level)
        level = self.bright.update(now, now - self.seen < 1.0)
        if level is not None:
            self.page.set_level(level)
        while self.accq:
            t, a = self.accq.popleft()
            if self.offset is not None and not self.light_mode:   # the dot alone does better than with it
                aw = sensors.yaw_matrix(self.offset) @ a
                self.fusion.accel(t, aw)
                if self.rec:    # A: an acceleration, world frame, as the fusion gets it (replay.py)
                    self.rec.write('A,%.5f,%.4f,%.4f,%.4f\n' % (t, *aw))
        frame = self.video.frame
        landscape = bool(frame and frame[1] > frame[2]) and self.home.mode == 'app'
        if self.light_mode:
            self.light_step(now)
            if now > self.buttons_next:
                self.buttons_next = now + 2
                self.buttons.set(bool(getattr(self.page, 'tracking', False)))
        while self.sightq:
            tc, head, p, (centre, R_fit, rms, t_head) = self.sightq.popleft()
            self.stats[2 if p['kind'] == 'outline' else min(p['cams'], 2) - 1] += 1
            outline = p['kind'] == 'outline'
            C = None if outline else head[:3, :3] @ p['R']   # the cameras' own idea of the turn: the heading learns from it
            self.cam_R = R_fit
            self.bright.sighting(p)
            if self.sensors.fresh() and C is not None:
                self.learn_heading(C, tc)
            if self.rec:        # H: the same sighting in the head's frame (exposure time, centre)
                self.rec.write('H,%.5f,%.5f,%.5f,%.5f\n' % (tc, *t_head))
                for name, st, tcam, n in p.get('percam', []):     # C: each camera's own fit (frame time, centre)
                    self.rec.write('C,%s,%.5f,%d,%.5f,%.5f,%.5f\n' % (name, st / 1e9, n, *tcam))
            if self.rec:        # S: a sighting (when, cameras, centre, fit error, screen axes)
                self.rec.write('S,%.4f,%.4f,%d,%.5f,%.5f,%.5f,%.5f,%s\n' % (
                    now, tc, p['cams'], *centre, rms, ','.join('%.5f' % v for v in R_fit.T.ravel())))
            kind = 'outline' if outline else p['cams']
            self.learner.sighted(tc, centre)
            if not outline:
                self.marker_sights.append((tc, centre, R_fit))
            sigma = self.learner.sigma(kind)
            if self.rec:        # F: a sighting as the fusion gets it (time, kind, centre, noise)
                self.rec.write('F,%.5f,%s,%.5f,%.5f,%.5f,%.5f\n' % (tc, kind, *centre, sigma))
            y = self.fusion.sight(tc, centre, sigma)
            self.learner.sighting(tc, C, kind, y, self.fusion.pred_var)
            self.seen = now
        if not self.light_mode:
            self.face_step(now)
        hold = HOLD_SENSORS if self.sensors.fresh() and self.offset is not None else HOLD
        if self.light_mode and self.tracker.light_only:
            covered = now - self.dots.held < 0.3    # one light covered, the other right where it was
            hold = LIGHT_COVERED if covered else LIGHT_HOLD
            if now - self.seen > 0.25 and not covered and self.hand.cut is not None:
                self.hand.clear_hand()
        self.centre = self.fusion.position(now + self.lead())
        if self.rec:            # N: where the fusion says the phone is (now, how far ahead, centre)
            self.rec.write('N,%.5f,%.4f%s\n' % (now, self.lead(), '' if self.centre is None else
                                               ',%.5f,%.5f,%.5f' % tuple(self.centre)))
        if self.centre is not None and now - self.seen < hold:
            R0 = self.orientation()
            if R0 is not None:
                raw = np.eye(4)
                raw[:3, :3], raw[:3, 3] = R0, self.centre
                self.raw_pose = raw
                trimmed = raw @ self.trainer.trim()         # what training taught
                R = self.picture_axes(trimmed[:3, :3], landscape)
                M = np.eye(4)
                M[:3, :3] = R
                M[:3, 3] = trimmed[:3, 3] + R[:, 2] * 0.002
                self.pose = M
                self.learner.drawn(now, M[:3, 3])
                if self.rec:        # D: what's drawn (when, centre, screen axes)
                    self.rec.write('D,%.4f,%.5f,%.5f,%.5f,%s\n' % (
                        now, *M[:3, 3], ','.join('%.5f' % v for v in R.T.ravel())))
                if not self.trainer.active:
                    sw, sh = pattern.current.screen_m
                    self.ov.setOverlayWidthInMeters(self.handle, float(sh if landscape else sw))
                    self.ov.setOverlayTransformAbsolute(self.handle, openvr.TrackingUniverseStanding, mat34(M))
        if self.training_step():
            return
        if self.home.mode != 'app':
            if self.home.version != self.home_version or self.hand.version != self.hand_version:
                self.home_version, self.hand_version = self.home.version, self.hand.version
                self.tex.show(self.hand.shown(self.home.image()))
            self.frame_no = -1
        elif frame and (self.video.frame_no != self.frame_no or self.hand.version != self.hand_version) \
                and now - self.uploaded > 0.03:
            self.frame_no, self.hand_version = self.video.frame_no, self.hand.version
            self.uploaded = now
            try:
                self.tex.show(self.hand.shown(frame[0], self.picture_turn(landscape)))
            except Exception as e:
                log.info('picture %dx%d not shown: %s', frame[1], frame[2], e)
                self.uploaded = now + 2.0
        show = (frame is not None or self.home.mode != 'app') and self.pose is not None and now - self.seen < hold
        if show != self.shown:
            self.shown = show
            (self.ov.showOverlay if show else self.ov.hideOverlay)(self.handle)
            log.info('screen %s', 'shown' if show else 'hidden')

    def face_step(self, now):
        """The selfie camera's view (facetrack.py): learn the face while the markers say where
        the phone is; when they don't, the face says it."""
        tracking = getattr(self.page, 'tracking', False)
        if tracking and not self.cam_on:
            self.page.send('cam on')
        self.cam_on = tracking
        while self.face.count > self.face_done and self.face.results:
            self.face_done = self.face.count
            t, rays, width, f, source = self.face.results[-1]
            facelearn = self.facelearn[source]
            head = self.heads.at(t)
            if head is None:
                continue
            near = [m for m in self.marker_sights if abs(m[0] - t) < 0.03]
            if near:                    # the markers know where the phone was: learn from it
                _, centre, R = min(near, key=lambda m: abs(m[0] - t))
                C = centre + R @ pattern.current.cam
                facelearn.add(head, C, [R @ r for r in rays])
                nb = facelearn.nose()
                if nb is not None:
                    facelearn.size_seen(np.linalg.norm(head[:3, :3] @ nb[0] + head[:3, 3] - C), width, f)
                continue
            if self.marker_sights and t - self.marker_sights[-1][0] < 0.15:
                continue                # the markers will be back in a moment
            nb, k = facelearn.nose(), facelearn.face_k()
            if nb is None or k is None or self.offset is None or not self.sensors.fresh():
                continue
            N, mirrored, _ = nb
            R = sensors.yaw_matrix(self.offset) @ self.sensors.R_at(t)
            r = R @ rays[mirrored]
            s = k * f / width                               # how far the face is
            C = head[:3, :3] @ N + head[:3, 3] - s * r      # the camera, back along the ray from the nose
            centre = C - R @ pattern.current.cam
            lat, dep = 0.004 + 0.02 * s, 0.08 * s           # surer across than in depth
            cov = np.eye(3) * lat ** 2 + np.outer(r, r) * (dep ** 2 - lat ** 2)
            if self.rec:        # F with a covariance: a face sighting
                self.rec.write('F,%.5f,face,%.5f,%.5f,%.5f,%s\n' % (t, *centre, ','.join('%.4g' % v for v in cov.ravel())))
            self.fusion.sight(t, centre, None, cov=cov)
            self.stats[3] += 1
            self.seen = now

    def training_step(self):
        """Training mode (train.py): a see-through copy held still. True while it's on."""
        want = getattr(self.page, 'training', False)
        if want and not self.trainer.active and self.raw_pose is not None:
            self.trainer.start(self.raw_pose)
        elif not want and self.trainer.active:
            self.trainer.stop()
        if not self.trainer.active:
            if self.training_shown:         # back to the normal picture
                self.training_shown = False
                self.ov.setOverlayAlpha(self.handle, 1.0)
                self.home_version = self.frame_no = -1
            return False
        if not self.training_shown:
            self.training_shown = True
            self.tex.show(self.trainer.image)
            self.ov.setOverlayAlpha(self.handle, 0.55)
            self.ov.setOverlayWidthInMeters(self.handle, float(pattern.current.screen_m[0]))
        T = self.trainer.target.copy()
        T[:3, 3] += T[:3, 2] * 0.002
        self.ov.setOverlayTransformAbsolute(self.handle, openvr.TrackingUniverseStanding, mat34(T))
        if not self.shown:
            self.shown = True
            self.ov.showOverlay(self.handle)
        return True

    def run(self, exit_idle=None):
        """exit_idle: return once the phone app hasn't been tracking for this many seconds
        (the daemon runs it that way)."""
        last_log = time.monotonic()
        sensor_count = 0
        active = time.monotonic()
        while True:
            t0 = time.monotonic()
            if getattr(self.page, 'tracking', True):
                active = t0
            elif exit_idle and t0 - active > exit_idle:
                log.info('the phone stopped tracking: closing')
                self.close()
                return
            self.step()
            if t0 - last_log > 30:
                log.info('last 30 s: marker sightings by one camera %d, by more %d; outline only %d; face %d; '
                         'sensor readings %d; pattern level %d; glow %s', *self.stats,
                         self.sensors.count - sensor_count, self.bright.level,
                         {k[5:]: round(v * 1e3, 2) for k, v in self.learner.v.items() if k.startswith('glow_')})
                log.info('camera finds: %s; face pictures %d', dict(self.drops), self.face.count)
                self.drops.clear()
                sensor_count = self.sensors.count
                self.stats = [0, 0, 0, 0]
                last_log = t0
            time.sleep(max(0.0, 1 / 90 - (time.monotonic() - t0)))


    def close(self):
        """Put the headset back as it was: no overlay, no picture stream from the phone."""
        if not self.light_mode:
            self.learner.save()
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
