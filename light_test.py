"""Can the headset's cameras see the phone's infrared light (its proximity sensor's)?

The phone lies still. Its pattern shows for a moment, so the cameras know exactly where it
is; then its screen goes black, with only the infrared light and the motion sensors left on,
while you move your head slowly. Every camera picture is flattened onto the phone's screen
plane, in millimetres. The phone's own light stays at one place on the phone whatever the
head does and whichever camera looks; a reflection or a lamp behind it slides about.

    venv/bin/python light_test.py            the live test (stop phone-screen.service first)
    venv/bin/python light_test.py --look F   go through a saved recording again
    venv/bin/python light_test.py --selftest made-up pictures with a known light in them

Android has no brightness setting for this light: the app only keeps the sensor running at
its fastest, which keeps the light on (it pulses).
"""
import argparse
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np

import pattern

OUT = Path.home() / '.local/state/phone-screen/light'
STEP = 0.5                  # mm per pixel of the flattened picture
EDGE = 12.0                 # mm looked at beyond the screen's edge (the bezel)
PHASES = (('black-still', 5.0), ('black-fast', 10.0), ('grey-fast', 5.0))  # see phase() below


def say(text):
    print(text, flush=True)
    try:
        subprocess.Popen(['clip-tts', 'say', text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def grid():
    """The flattened picture's points on the phone, metres, and its (rows, columns)."""
    w, h = pattern.current.screen_mm
    x = np.arange(-w / 2 - EDGE, w / 2 + EDGE, STEP)
    y = np.arange(h / 2 + EDGE, -h / 2 - EDGE, -STEP)
    X, Y = np.meshgrid(x, y)
    return np.stack([X.ravel(), Y.ravel(), np.zeros(X.size)], axis=1) / 1000, X.shape


def flatten(img, cam, H, R, t, pts, shape):
    """One camera's picture laid onto the phone's plane, or None if the phone isn't in it.
    H: the head's pose; R, t: the phone's, in the world."""
    p = (pts @ R.T + t - H[:3, 3]) @ H[:3, :3]          # head frame
    if np.dot(H[:3, :3].T @ R[:, 2], cam.origin - p.mean(axis=0)) <= 0:
        return None                                     # looking at its back
    uv, depth = cam.project(p)
    inside = (depth > 0.02) & (uv[:, 0] > 1) & (uv[:, 1] > 1) & (uv[:, 0] < cam.width - 2) & (uv[:, 1] < cam.height - 2)
    if inside.mean() < 0.6:
        return None
    uv = uv.astype(np.float32).reshape(shape + (2,))
    return cv2.remap(img, uv[..., 0], uv[..., 1], cv2.INTER_LINEAR, borderValue=0)


def dots(flat):
    """What stands out from its surroundings (a small light, not a broad shine)."""
    f = flat.astype(np.float32)
    d = cv2.GaussianBlur(f, (0, 0), 2) - cv2.GaussianBlur(f, (0, 0), 14)
    m = int((EDGE + 3) / STEP)          # inside the screen only: hands and edges stand out too
    out = np.zeros_like(d)
    out[m:-m, m:-m] = d[m:-m, m:-m]
    return out


def analyse(rows, shape):
    """rows: (camera, time, flattened picture). Prints each camera's steadiest dots.
    Returns {camera: [(x mm, y mm, strength, share of pictures)]}, and the averages."""
    w, h = pattern.current.screen_mm
    found, means = {}, {}
    for name in sorted({r[0] for r in rows}):
        D = np.stack([dots(r[2]) for r in rows if r[0] == name])
        if len(D) < 10:
            continue
        # the light pulses, so an average washes it out: take the brighter pictures of each spot
        top = np.percentile(D, 90, axis=0)
        noise = 1.4826 * np.median(np.abs(top - np.median(top))) + 0.3
        means[name] = top
        work, spots = top.copy(), []
        for _ in range(4):
            i, j = np.unravel_index(np.argmax(work), shape)
            v = float(work[i, j])
            if v < 3 or v < 6 * noise:
                break
            spots.append((-w / 2 - EDGE + j * STEP, h / 2 + EDGE - i * STEP, v,
                          float(np.mean(D[:, i, j] > max(2.0, v / 3)))))
            cv2.circle(work, (int(j), int(i)), int(10 / STEP), -1e3, -1)
        found[name] = spots
        print('%-12s %4d pictures, noise %.1f: %s' % (name, len(D), noise, '; '.join(
            'dot at x %+.0f y %+.0f mm, strength %.0f, in %.0f%%' % (x, y, v, 100 * s) for x, y, v, s in spots)
            or 'no dot'))
    return found, means


def verdict(found):
    """The spots two cameras agree on (within 6 mm): surely on the phone itself."""
    names = sorted(found)
    both = []
    for a in range(len(names)):
        for b in range(a + 1, len(names)):
            for p in found[names[a]]:
                for q in found[names[b]]:
                    if np.hypot(p[0] - q[0], p[1] - q[1]) < 6:
                        both.append((min(p[2], q[2]), (p[0] + q[0]) / 2, (p[1] + q[1]) / 2, names[a], names[b]))
    return sorted(both, reverse=True)


def save(rows, means, tag):
    OUT.mkdir(parents=True, exist_ok=True)
    f = OUT / ('%s.npz' % tag)
    np.savez_compressed(f, cams=[r[0] for r in rows], times=[r[1] for r in rows], flats=np.stack([r[2] for r in rows]))
    if means:
        tiles = []
        for name, m in means.items():
            brightest = max((r for r in rows if r[0] == name), key=lambda r: float(dots(r[2]).max()))[2]
            for im in (brightest, np.clip(m * 8, 0, 255).astype(np.uint8)):
                im = im.copy()
                cv2.putText(im, name, (3, 12), cv2.FONT_HERSHEY_SIMPLEX, 0.4, 255, 1)
                tiles.append(im)
        cv2.imwrite(str(OUT / ('%s.png' % tag)), np.hstack(tiles))
    print('saved', f)


def report(rows, shape, tag):
    found, means = analyse(rows, shape)
    save(rows, means, tag)
    both = verdict(found)
    if both:
        v, x, y, a, b = both[0]
        print('AGREED: dot at x %+.1f y %+.1f mm, strength %.0f (%s, %s)' % (x, y, v, a, b))
    else:
        print('No dot that two cameras agree on.')
    return found, both


def live():
    import openvr
    import headhist
    import learn
    import markers
    import phonelink
    import video

    # Frametop's desktop session hides SteamVR's path registry behind its own config dir
    os.environ['XDG_CONFIG_HOME'] = str(Path.home() / '.config')
    openvr.init(openvr.VRApplication_Background)
    heads = headhist.HeadHistory(openvr.VRSystem())
    link = phonelink.PhoneLink()
    learner = learn.Learner(link)           # only for the cameras' learned delays; never saved
    mt = markers.MarkerTracker()
    if mt.ring is None:
        raise SystemExit('the camera feed (ft-camd) is not running')

    def reverse():
        while not link.connected:
            video.adb('reverse', 'tcp:%d' % phonelink.PORT, 'tcp:%d' % phonelink.PORT)
            time.sleep(5)
    threading.Thread(target=reverse, daemon=True).start()

    def find(seconds, need):
        """The phone's pose in the world from the pattern: the middle of many sightings."""
        got, end = [], time.monotonic() + seconds
        while time.monotonic() < end and len(got) < need:
            p, _ = mt.step()
            if p is None or p['kind'] != 'markers':
                time.sleep(0.003)
                continue
            for name, st, t, _ in p['percam']:
                H = heads.at(st / 1e9 - learner.delay(name))
                if H is not None:
                    got.append((H[:3, :3] @ t + H[:3, 3], H[:3, :3] @ p['R']))
        if len(got) < 8:
            return None
        u, _, vt = np.linalg.svd(np.sum([r for _, r in got], axis=0))
        return np.median([t for t, _ in got], axis=0), u @ vt

    say('Light test. Lay the phone flat, screen up, and press Start tracking.')
    end = time.monotonic() + 300
    while not link.tracking:
        if time.monotonic() > end:
            raise SystemExit('the phone app never started tracking')
        time.sleep(0.1)
    try:
        link.set_level(210)
        say('Phone connected. Look at it, and keep it still.')
        pts, shape = grid()
        stamp, seen = time.strftime('%Y%m%d-%H%M%S'), {}

        def phase(name):
            """black-still: a black screen that shows nothing new (the first run's way);
            black-fast: black, redrawn every frame; grey-fast: the same, very dark grey."""
            link.set_level(0 if name == 'black-still' else 210)
            link.send('light %d' % {'black-still': -1, 'black-fast': 0, 'grey-fast': 12}[name])

        for name, seconds in PHASES:
            link.send('light -1')           # the pattern again: where is the phone now?
            link.set_level(210)
            time.sleep(0.7)
            pose = find(30, 40)
            if pose is None:
                say('I could not find the pattern. The test stopped.')
                return
            R, t = pose[1], pose[0]
            phase(name)
            say({'black-still': 'Part one. Black screen.', 'black-fast': 'Part two. Black, at full speed. Watch the light at the top.',
                 'grey-fast': 'Part three. Nearly black.'}[name])
            time.sleep(1.2)
            rows, last, end = [], {}, time.monotonic() + seconds
            t_start = time.monotonic()
            while time.monotonic() < end:
                for rc, cam in mt.cams:
                    f = mt.ring.read(rc)
                    if f is None or last.get(cam) == f.frame:
                        continue
                    last[cam] = f.frame
                    H = heads.at(f.dqbuf_ns / 1e9 - learner.delay(cam))
                    if H is None:
                        continue
                    flat = flatten(f.image, mt._cam(cam), H, R, t, pts, shape)
                    if flat is not None:
                        rows.append((cam, f.dqbuf_ns, flat))
                time.sleep(0.004)
            print('== %s, from %s for %.0f s; phone still at the end: %s; proximity %s' % (
                name, time.strftime('%H:%M:%S', time.localtime(time.time() - time.monotonic() + t_start)), seconds,
                link.still(), link.prox))
            seen[name] = report(rows, shape, '%s-%s' % (stamp, name))[1] if rows else None
        good = [n for n, both in seen.items() if both]
        print('dots agreed in:', good or 'none')
        say('Done. Thank you. ' + ('I saw a dot in two cameras.' if good else 'I will look at the pictures now.'))
    finally:
        link.send('light -1')
        link.set_level(210)
        link.send('stop')
        time.sleep(0.5)


def selftest():
    """A light 60 mm above the centre, and a lamp's reflection that doesn't belong to the phone."""
    import markers  # noqa: F401  (puts frametop's calib on the path)
    import calib
    import solve
    cams = {n: c for n, c in calib.load().items() if n in ('slam_left', 'slam_right')}
    rng = np.random.default_rng(1)
    pts, shape = grid()
    for truth in ((8.0, 60.0), None):
        rows = []
        R = solve.rodrigues(np.array([-0.9, 0, 0]))
        t = np.array([0.0, -0.22, -0.38])
        for k in range(40):
            H = np.eye(4)
            H[:3, :3] = solve.rodrigues(rng.normal(0, 0.08, 3))
            H[:3, 3] = rng.normal(0, 0.03, 3)
            for name, cam in cams.items():
                img = rng.normal(20, 3, (cam.height, cam.width))
                marks = [((t + rng.normal(0, 0.05, 3)), 120)]                    # a shine that moves about
                if truth and k % 2:                                             # a light that pulses
                    marks.append((R @ np.array([truth[0] / 1e3, truth[1] / 1e3, 0]) + t, 60))
                for P, v in marks:
                    uv, _ = cam.project((P - H[:3, 3]) @ H[:3, :3])
                    dot = np.zeros_like(img)
                    x, y = int(round(uv[0, 0])), int(round(uv[0, 1]))
                    if 3 < x < cam.width - 3 and 3 < y < cam.height - 3:
                        dot[y, x] = v * 2 * np.pi * 1.5 ** 2
                    img += cv2.GaussianBlur(dot, (0, 0), 1.5)
                flat = flatten(np.clip(img, 0, 255).astype(np.uint8), cam, H, R, t, pts, shape)
                if flat is not None:
                    rows.append((name, k, flat))
        print('-- light at', truth)
        both = verdict(analyse(rows, shape)[0])
        if truth:
            assert both and np.hypot(both[0][1] - truth[0], both[0][2] - truth[1]) < 3, both
        else:
            assert not both, both
    print('self-test passed')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--look')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        selftest()
    elif a.look:
        d = np.load(a.look)
        report(list(zip(d['cams'].tolist(), d['times'], d['flats'])), d['flats'].shape[1:], Path(a.look).stem + '-again')
    else:
        try:
            live()
        except (Exception, SystemExit) as e:
            print('stopped:', repr(e))
        finally:
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(0)     # the head-pose thread is still asking SteamVR: a normal exit crashes under it
