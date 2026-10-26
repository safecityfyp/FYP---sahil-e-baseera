"""Find the reference car (Cultus LEA-2940) in a video and score the system against GPS."""
import datetime as dt

import numpy as np

from .config import REFERENCE_CAR
from .plates import edit_distance


def video_clock(meta):
    return dt.datetime.fromisoformat(meta["osd_start"])


def find_reference(rows, meta, gt, max_plate_dist=2):
    """Candidates for the reference car: plate close to LEA2940 first, then silver/grey
    small hatchbacks while the GPS says the car was moving nearby. Returns sorted list."""
    start = video_clock(meta)
    cands = []
    for r in rows:
        if r["cls"] != "car":
            continue
        d = edit_distance(r.get("plate") or "", REFERENCE_CAR["plate"]) if r.get("plate") else 99
        score = 0.0
        if d <= max_plate_dist:
            score += 3 - d
        if r.get("colour") in ("silver", "grey"):
            score += 0.5
        if r.get("body") == "small hatchback":
            score += 0.5
        if score >= 3 or (d <= max_plate_dist):
            cands.append(dict(r, plate_distance=d, score=score))
        elif score >= 1.0:
            cands.append(dict(r, plate_distance=d, score=score))
    cands.sort(key=lambda c: -c["score"])
    for c in cands:
        c["clock_t0"] = (start + dt.timedelta(seconds=c["t0"])).time().isoformat(timespec="seconds")
        c["clock_t1"] = (start + dt.timedelta(seconds=c["t1"])).time().isoformat(timespec="seconds")
    return cands


def score_pass(row, meta, gt, shifts=(-1.0, 0.0, 1.0)):
    """Compare the measured pass with the mean GPS speed over the same clock interval."""
    if not row.get("measurable"):
        return None
    start = video_clock(meta)
    a = start + dt.timedelta(seconds=row["zone_t0"])
    b = start + dt.timedelta(seconds=row["zone_t1"])
    gps = {s: gt.speed_between(a, b, s) * 3.6 for s in shifts}
    est = row["speed_kmh"]
    return dict(track=row["track"], clock_start=a.time().isoformat(timespec="milliseconds"),
                clock_end=b.time().isoformat(timespec="milliseconds"), duration_s=row["zone_t1"] - row["zone_t0"],
                estimate_kmh=est, error_bar_kmh=row["error_kmh"], gps_kmh=round(gps[0.0], 1),
                error_kmh=round(est - gps[0.0], 1),
                gps_range_kmh=[round(min(gps.values()), 1), round(max(gps.values()), 1)],
                within_error_bar=bool(abs(est - gps[0.0]) <= row["error_kmh"]),
                gps_series=[(t.time().isoformat(), round(v, 1)) for t, v in gt.series(a, b, pad=1.0)])
