"""Try changes to the position filter (fusion.py) without a headset: runs a recorded
track.csv (made on the Frame with PHONE_REC=1) through it.

    venv/bin/python main.py replay [track.csv] [--set ACCEL_NOISE=4 ...]

Prints how far the drawn screen was from where the cameras then saw the phone, in the
recording and in the replay (which draws 90 times a second, each sighting arriving 45 ms
after it was taken).
"""
import argparse
from pathlib import Path

import numpy as np

from phonevr.tracking import fusion

LEAD, LATE = 0.03, 0.045


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('track', nargs='?', default=Path.home() / '.local/state/phone-screen/track.csv')
    ap.add_argument('--set', action='append', default=[], metavar='NAME=VALUE')
    a = ap.parse_args()
    for kv in a.set:
        name, _, v = kv.partition('=')
        if not hasattr(fusion, name):
            ap.error('fusion.py has no ' + name)
        setattr(fusion, name, float(v))
    F, D = [], []
    for line in open(a.track):
        r = line.rstrip('\n').split(',')
        if r[0] == 'F' and len(r) == 15 and r[2].startswith('light'):
            F.append([float(r[1])] + [float(v) for v in r[3:]])
        elif r[0] == 'D' and len(r) >= 5:
            D.append([float(v) for v in r[1:5]])
    if len(F) < 30:
        raise SystemExit('no light sightings in %s' % a.track)
    F, D = np.array(F), np.array(D)

    def error(name, D):
        P = np.stack([np.interp(D[:, 0] + LEAD, F[:, 0], F[:, k]) for k in (1, 2, 3)], axis=1)
        near = np.array([np.abs(F[:, 0] - t).min() < 0.05 for t in D[:, 0] + LEAD])
        e = 1e3 * np.linalg.norm(P - D[:, 1:], axis=1)[near]
        print('%-9s off by %.1f mm (median), %.1f (90%%), %.1f (99%%)' % (name, *np.percentile(e, (50, 90, 99))))
    if len(D):
        error('recorded', D[D[:, 0] > F[0, 0]])
    f, k, out = fusion.PositionFusion(), 0, []
    for now in np.arange(F[0, 0] + LATE, F[-1, 0], 1 / 90):
        while k < len(F) and F[k, 0] + LATE <= now:
            f.sight(F[k, 0], F[k, 1:4], F[k, 4:].reshape(3, 3))
            k += 1
        out.append([now, *f.position(now + LEAD)])
    error('replayed', np.array(out))


if __name__ == '__main__':
    main()
