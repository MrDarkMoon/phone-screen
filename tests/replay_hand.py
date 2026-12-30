"""Try the hand's cut-out (phonevr/tracking/hand.py) on recorded pictures.

    touch ~/.local/state/phone-screen/record-hand       records for 45 s, while tracking
    venv/bin/python tests/replay_hand.py [SHEET.png] [FIRST STEP]

Says how steady the cut-out is; the sheet shows both cameras' flat pictures and what's painted."""
import pickle
import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from phonevr.tracking import cameras, hand, light  # noqa: E402


def moments(path=hand.RECORD.with_suffix('.pkl')):
    with open(path, 'rb') as f:
        while True:
            try:
                yield pickle.load(f)
            except EOFError:
                return


def run(keep=()):
    cams = {c.name: c for c in cameras.calib.load().values()} if hasattr(cameras.calib.load(), 'values') else {}
    cv2.setNumThreads(2)            # as the tracker has it
    h, dots, rows, stats, took = hand.Hand(), None, [], [], []
    for n, (when, views, R, t, places, _) in enumerate(moments()):
        if places != dots:
            dots = light.DOTS_MM = places
            h.moved()
        full = []
        for name, shape, (x0, y0), crop, H in views:
            img = np.zeros(shape, np.uint8)
            img[y0:y0 + crop.shape[0], x0:x0 + crop.shape[1]] = crop
            full.append((img, cams[name], H))
        a = time.perf_counter()
        h.look(full, R, t)
        took.append(time.perf_counter() - a)
        cut = h.cut
        stats.append(None if cut is None else cut[0].copy())
        if n in keep and h.phone:
            flats = [cv2.cvtColor(cv2.convertScaleAbs(h.flat(i, c, H, R, t), alpha=2), cv2.COLOR_GRAY2BGR) for i, c, H in full]
            back = np.zeros((900, 404, 4), np.uint8)
            back[:] = (120, 60, 90, 255)
            rows.append(np.hstack([cv2.resize(f, (202, 450), interpolation=cv2.INTER_NEAREST) for f in flats]
                                  + [cv2.resize(cv2.cvtColor(h.shown(back), cv2.COLOR_RGBA2BGR), (202, 450))]))
    return stats, rows, took


if __name__ == '__main__':
    total = sum(1 for _ in moments())
    first, step = (int(v) for v in (sys.argv[2:4] if len(sys.argv) > 3 else (total // 20, max(1, total // 12))))
    stats, rows, took = run(range(first, total, step))
    there = [s is not None for s in stats]
    change = [np.abs(a - b).sum() for a, b in zip(stats, stats[1:]) if a is not None and b is not None]
    parts = [cv2.connectedComponents((s > 0.5).astype(np.uint8))[0] - 1 for s in stats if s is not None]
    print('%d pictures: hand in %d, appeared %d times; outline changes by %.0f mm2 a picture (median), %.0f (90%%); in pieces: %.0f%%; %.1f ms each'
          % (len(stats), sum(there), sum(b and not a for a, b in zip(there, there[1:])), *np.percentile(change, (50, 90)),
             100 * np.mean([p > 1 for p in parts]), 1e3 * np.median(took)))
    if len(sys.argv) > 1 and rows:
        rows = rows[:12] + [np.zeros_like(rows[0])] * (-len(rows[:12]) % 4)
        cv2.imwrite(sys.argv[1], np.vstack([np.hstack(rows[i:i + 4]) for i in range(0, len(rows), 4)]))
