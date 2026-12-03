"""Speed helper for the live worker: navspeed's estimator in its own process, so it never stalls detection.

stdin, one JSON line per request:  {"cam": i, "el": t, "params": {...}, "W": w, "H": h, "gate": {...}, "tracks": {tid: rows}}
stdout, one JSON line per reply:   {"cam": i, "el": t, "speeds": {tid: [good second speeds, oldest first]}}
rows are (frame, el, x1, y1, x2, y2, tid, conf, cls) in decoded-frame pixels.
"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(r"D:\Oc16CCTV\SpeedEstimation\navspeed")))
from geometry import Camera  # noqa: E402
from speed import per_second, track_positions  # noqa: E402

_cams = {}


def camera(p):
    key = json.dumps(p, sort_keys=True)
    if key not in _cams:
        _cams[key] = Camera(p["width"], p["height"], p["f"], p["tilt"], p["roll"], p["h"], p.get("k1", 0.0))
    return _cams[key]


def main():
    for line in sys.stdin:
        req = json.loads(line)
        p, g = req["params"], req["gate"]
        cam = camera(p)
        out = {}
        for tid, rows in req["tracks"].items():
            a = np.array(rows, dtype=np.float64)
            a[:, [2, 4]] *= p["width"] / req["W"]
            a[:, [3, 5]] *= p["height"] / req["H"]
            try:
                r = track_positions(cam, a, p["width"], p["height"])
            except Exception:
                r = None
            if r is None:
                continue
            hb = (r["boxes"][:, 3] - r["boxes"][:, 1]) * (1080.0 / p["height"])
            dd = np.linalg.norm(r["pos"], axis=1)
            good = []
            for s in per_second(r, lambda t: t):
                if s["osd_s"] + 1 > a[-1, 1] - 0.4:      # the current second is not complete yet
                    continue
                m = (r["t"] >= s["osd_s"]) & (r["t"] < s["osd_s"] + 1)
                bh = float(np.median(hb[m])) if m.any() else 0.0
                dist = float(np.median(dd[m])) if m.any() else 999.0
                if s["n"] >= 3 and s["resid"] < 0.5 and bh >= g["min_box_h_px"] and dist <= g["max_dist_m"]:
                    good.append([int(s["osd_s"]), round(s["speed_kmh"], 1)])
            if good:
                out[tid] = good
        sys.stdout.write(json.dumps({"cam": req["cam"], "el": req["el"], "speeds": out}) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
