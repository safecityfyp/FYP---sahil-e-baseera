"""Read plates for every readable-size vehicle on the plate-capable cameras, via the app's /api/anpr.

Order: largest vehicles first (most readable). Skips tracks already read (cached JSON).
Needs the app server on 127.0.0.1:8770. Run with the SafeCity venv:
  python anpr_batch.py [--workers 4] [--min-h 220]
"""
import argparse
import json
import os
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import polars as pl

DENSE = Path(r"D:\Oc16CCTV\SafeCity-App\data\v1\tracks_dense")
CACHE = Path(r"D:\Oc16CCTV\SafeCity-App\app\data\anpr")
CAMS = ["A4-CH2", "A4-CH6", "A2-D06", "A3-CH4", "A2-D02", "A2-D04", "A2-D07", "A2-D08"]   # gate + High/Possible ANPR feeds


def jobs(min_h):
    out = []
    for cam in CAMS:
        for p in DENSE.glob(f"{cam}/*.parquet"):
            d = pl.read_parquet(p).filter(pl.col("track_id").is_not_null() & pl.col("class_id").is_in([2, 3, 5, 7]))
            if d.height == 0:
                continue
            H = d["height"][0]
            g = d.group_by("track_id").agg(((pl.col("y2") - pl.col("y1")) * 1080 / H).max().alias("h"),
                                           (pl.col("elapsed_s").max() - pl.col("elapsed_s").min()).alias("dur"))
            for tid, h, dur in g.filter((pl.col("h") >= min_h) & (pl.col("dur") >= 1.0) & (pl.col("dur") <= 30.0)).iter_rows():
                if not (CACHE / cam / p.stem / f"{tid}.json").exists():
                    out.append((h, cam, p.stem, int(tid)))
    return sorted(out, reverse=True)


def run(job):
    h, cam, clip, tid = job
    req = urllib.request.Request("http://127.0.0.1:8770/api/anpr", data=json.dumps({"camera": cam, "clip": clip, "track": tid}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=900) as r:
            d = json.load(r)
            return cam, clip, tid, d.get("plate_text"), d.get("status")
    except Exception as e:  # keep going
        return cam, clip, tid, None, f"error {e}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=max(2, (os.cpu_count() or 4) // 4))
    ap.add_argument("--min-h", type=float, default=220)
    a = ap.parse_args()
    todo = jobs(a.min_h)
    print(f"{len(todo)} tracks to read with {a.workers} workers", flush=True)
    t0, done, plates = time.time(), 0, 0
    with ThreadPoolExecutor(a.workers) as ex:
        for cam, clip, tid, plate, status in ex.map(run, todo):
            done += 1
            plates += bool(plate)
            if done % 10 == 0 or plate:
                print(f"{done}/{len(todo)} {cam} {tid} {plate or '-'} {status} ({plates} plates, {time.time() - t0:.0f}s)", flush=True)
    print(f"finished: {done} tracks, {plates} plates, {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
