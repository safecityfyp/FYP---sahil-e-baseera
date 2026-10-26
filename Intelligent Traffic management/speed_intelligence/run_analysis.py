"""CPU stages for one or more extracted videos: calibrate, measure speeds, tag, score against GPS.

python run_analysis.py --runs <extract out dir> --gpx "<GPS Logger log file 01.gpx>" --out results
"""
import argparse
import csv
import glob
import json
import os
import time

import numpy as np

from navspeed import calibrate as C
from navspeed import evaluate as E
from navspeed import speed as S
from navspeed import tracks as T
from navspeed.gps import GroundTruth
from navspeed.lines import vertical_segments
import cv2


def write_csv(path, rows):
    if not rows:
        return
    keys = []
    for r in rows:
        for k in r:
            if k not in keys and not isinstance(r[k], (list, dict, np.ndarray)):
                keys.append(k)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", nargs="+", required=True, help="extract output dirs (one per video)")
    ap.add_argument("--gpx", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--boot", type=int, default=12)
    ap.add_argument("--recalibrate", action="store_true")
    a = ap.parse_args()
    gt = GroundTruth(a.gpx)
    os.makedirs(a.out, exist_ok=True)
    summary = {}
    for run in a.runs:
        name = os.path.basename(run.rstrip("/\\"))
        od = os.path.join(a.out, name)
        os.makedirs(od, exist_ok=True)
        meta, tracks = T.load(run)
        W, H = meta["width"], meta["height"]
        cal_path = os.path.join(od, "calibration.json")
        t = time.time()
        if os.path.exists(cal_path) and not a.recalibrate:
            cal = json.load(open(cal_path))
        else:
            bg = cv2.imread(os.path.join(run, "background.jpg"))
            verts = vertical_segments(bg) if bg is not None else None
            cal = C.calibrate(tracks, W, H, n_boot=a.boot, log=lambda *m: print(name, *m, flush=True), verticals=verts)
            if cal is None:
                print(name, "not enough moving cars to calibrate")
                continue
            C.save(cal, cal_path)
        print(name, "calibration", round(time.time() - t), "s", cal["spread"], flush=True)
        rows = S.measure_all(cal, tracks, W, H)
        write_csv(os.path.join(od, "speeds.csv"), rows)
        cands = E.find_reference(rows, meta, gt)
        scored = [dict(c, gt=E.score_pass(c, meta, gt)) for c in cands[:8]]
        json.dump(scored, open(os.path.join(od, "reference_candidates.json"), "w"), indent=1, default=str)
        m = [r for r in rows if r.get("measurable")]
        summary[name] = dict(osd_start=meta["osd_start"], camera=cal["camera"], calibration_spread=cal["spread"],
                             calibration_quality=C.quality(cal),
                             tracks=len(rows), measured=len(m),
                             over_30=sum(r.get("tag") == "Over 30" for r in m),
                             possibly_over_30=sum(r.get("tag") == "Possibly over 30" for r in m),
                             median_speed_kmh=float(np.median([r["speed_kmh"] for r in m])) if m else None,
                             reference=[{k: c.get(k) for k in ("track", "plate", "plate_distance", "colour", "body", "clock_t0", "clock_t1", "speed_kmh", "error_kmh", "score")} | {"gt": c["gt"]} for c in scored[:3]])
        print(json.dumps(summary[name], indent=1, default=str), flush=True)
    json.dump(summary, open(os.path.join(a.out, "summary.json"), "w"), indent=1, default=str)


if __name__ == "__main__":
    main()
