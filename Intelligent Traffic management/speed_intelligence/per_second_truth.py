"""Per-second comparison: system speed of the reference car vs the GPS Track sheet
(SafeCity - Master Camera List.xlsx, sheet "GPS Track", Time PKT / Speed km/h) at the
same camera-clock second. Also looks up the sheet speed for every per-camera still.

python per_second_truth.py --runs <extract dirs> --xlsx "<xlsx>" --stills "<Car On Each Camera dir>" --out results
"""
import argparse
import csv
import datetime as dt
import json
import os
import re

import numpy as np
import openpyxl

from navspeed import tracks as T
from navspeed.camera import Camera
from navspeed.speed import track_speed


def load_sheet(path):
    ws = openpyxl.load_workbook(path, read_only=True)["GPS Track"]
    out = {}
    for r in ws.iter_rows(min_row=2, values_only=True):
        if r[1] is not None and r[4] is not None:
            out[r[1].replace(microsecond=0)] = (float(r[4]), float(r[2]), float(r[3]))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", nargs="+", required=True)
    ap.add_argument("--xlsx", required=True)
    ap.add_argument("--stills", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    sheet = load_sheet(a.xlsx)
    refs = json.load(open(os.path.join(a.out, "reference_tracks.json")))
    rows = []
    for run in a.runs:
        name = os.path.basename(run.rstrip("/\\"))
        if name not in refs:
            continue
        meta, tracks = T.load(run)
        cal = json.load(open(os.path.join(a.out, name, "calibration.json")))
        W, H = meta["width"], meta["height"]
        x = cal["x"]
        cam = Camera(W, H, x[0] * W, x[1], x[2], x[3])
        start = dt.datetime.fromisoformat(meta["osd_start"])
        for tid in refs[name]:
            r = track_speed(cam, tracks[tid])
            if not r or not r.get("measurable"):
                continue
            clock = [start + dt.timedelta(seconds=float(t)) for t in r["times"]]
            secs = sorted({c.replace(microsecond=0) for c in clock})
            for s in secs:
                m = np.array([c.replace(microsecond=0) == s for c in clock])
                est = float(np.mean(r["v"][m]) * 3.6)
                gps = sheet.get(s)
                rows.append(dict(camera_video=name, track=tid, date=s.date().isoformat(), camera_clock=s.time().isoformat(),
                                 frames_in_second=int(m.sum()), system_kmh=round(est, 1),
                                 sheet_gps_kmh=gps[0] if gps else None,
                                 difference_kmh=round(est - gps[0], 1) if gps else None,
                                 gps_lat=gps[1] if gps else None, gps_lon=gps[2] if gps else None))
    with open(os.path.join(a.out, "per_second_vs_sheet.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    stills = []
    for fn in sorted(os.listdir(a.stills)):
        m = re.match(r"(.+?)_\((\d\d)-(\d\d)-(\d\d)(_estimated)?\)", fn)
        if not m:
            continue
        s = dt.datetime(2026, 10, 9, int(m[2]), int(m[3]), int(m[4]))
        gps = sheet.get(s)
        stills.append(dict(camera=m[1], date=s.date().isoformat(), camera_clock=s.time().isoformat(),
                           clock_estimated=bool(m[5]), sheet_gps_kmh=gps[0] if gps else None,
                           gps_lat=gps[1] if gps else None, gps_lon=gps[2] if gps else None, image=fn))
    with open(os.path.join(a.out, "cultus_stills_vs_sheet.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(stills[0]))
        w.writeheader()
        w.writerows(stills)
    for r in rows:
        print(r["camera_video"], r["track"], r["camera_clock"], r["frames_in_second"], r["system_kmh"], r["sheet_gps_kmh"], r["difference_kmh"])


if __name__ == "__main__":
    main()
