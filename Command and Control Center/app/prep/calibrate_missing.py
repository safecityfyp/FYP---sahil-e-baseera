"""Calibrate cameras that navspeed never calibrated, with navspeed's own calib2, from Codex dense tracks.

For each camera: take its busiest recording, pick the 8-minute window with the most car tracks
(navspeed's own window length), write tracks.npz + meta.json in navspeed's run format, and call
calib2.calibrate(). Output: app/data/calib/<camera>/camera.json (same schema as navspeed runs).
Run with the SafeCity venv:  python calibrate_missing.py [CAMERA ...]
"""
import json
import sys
from pathlib import Path

import numpy as np
import polars as pl

NAV = Path(r"D:\Oc16CCTV\SpeedEstimation\navspeed")
sys.path.insert(0, str(NAV))
import calib2  # noqa: E402

DENSE = Path(r"D:\Oc16CCTV\SafeCity-App\data\v1\tracks_dense")
OUT = Path(r"D:\Oc16CCTV\SafeCity-App\app\data\calib")
WINDOW = 480.0


def main(cams):
    for cam in cams:
        best = None
        for p in DENSE.glob(f"{cam}/*.parquet"):
            d = pl.read_parquet(p).filter(pl.col("track_id").is_not_null())
            if best is None or d.height > best[1].height:
                best = (p, d)
        if best is None:
            print(cam, "no dense tracks"); continue
        p, d = best
        W, H = int(d["width"][0]), int(d["height"][0])
        cars = d.filter(pl.col("class_id") == 2).group_by("track_id").agg(pl.col("elapsed_s").min().alias("t"))
        ts = np.sort(cars["t"].to_numpy())
        starts = np.arange(0, max(1.0, ts.max() - WINDOW), 30.0)
        counts = [((ts >= s) & (ts < s + WINDOW)).sum() for s in starts]
        s0 = float(starts[int(np.argmax(counts))])
        w = d.filter((pl.col("elapsed_s") >= s0) & (pl.col("elapsed_s") < s0 + WINDOW))
        tr = w.select("frame_index", "elapsed_s", "x1", "y1", "x2", "y2", "track_id", "confidence", "class_id").to_numpy().astype(np.float64)
        run = OUT / cam
        run.mkdir(parents=True, exist_ok=True)
        np.savez(run / "tracks.npz", tracks=tr)
        (run / "meta.json").write_text(json.dumps({"camera": cam, "width": W, "height": H, "source": str(p), "window": [s0, s0 + WINDOW],
                                                   "fps": 5.0, "stride": 5, "frames": int(len(np.unique(tr[:, 0]))), "basis": "Codex dense replay, 5 fps PTS sampling"}))
        print(f"{cam}: {p.stem}, window {s0:.0f}-{s0 + WINDOW:.0f} s, {int(max(counts))} car tracks", flush=True)
        calib2.calibrate(run)
        c = json.loads((run / "camera.json").read_text())
        print(f"  -> {c['status']} h={c['params']['h']:.2f} m tilt={c['params']['tilt']:.1f} hfov={c['params']['hfov_deg']:.1f}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:] or ["A4-CH2", "A2-D06", "A2-D08"])
