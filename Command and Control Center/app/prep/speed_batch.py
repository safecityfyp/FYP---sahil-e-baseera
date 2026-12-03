"""Per-track vehicle speed for every dense-tracked clip, using navspeed and its per-camera calibrations.

Reads (read-only):
  data/v1/tracks_dense/<camera>/<clip>.parquet     Codex dense replay (5 fps PTS sampling, native xyxy)
  D:/Oc16CCTV/SpeedEstimation/configs/<cam>.json   navspeed automatic calibrations (camera_model)
  data/v1/cases/S51_calibration/camera.json        C4-D03 calibration made by the Codex prep
Writes:
  app/data/speed/<camera>/<clip>.json              per-track per-second speeds and a summary

The estimator is navspeed's own (class-sized 3D box on the ground plane, Jacobian-weighted
Kalman/RTS smoothing, distance per whole second). Nothing here re-calibrates a camera.

Run: <SafeCity venv python> speed_batch.py [--only CAMERA] [--force]
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

import numpy as np
import polars as pl

ROOT = Path(r"D:\Oc16CCTV\SafeCity-App")
DENSE = ROOT / "data" / "v1" / "tracks_dense"
OUT = ROOT / "app" / "data" / "speed"
NAVSPEED = Path(r"D:\Oc16CCTV\SpeedEstimation")
EXTRA_CALIB = {"C4-D03": ROOT / "data" / "v1" / "cases" / "S51_calibration" / "camera.json"}

sys.path.insert(0, str(NAVSPEED / "navspeed"))
from geometry import Camera  # noqa: E402
from speed import per_second, track_positions  # noqa: E402

MIN_ROWS = 6          # navspeed's own minimum
MIN_SPAN_S = 1.2


def short(cam):
    return re.sub(r"-(D|CH)0*(\d+)$", lambda m: f"-{m.group(1)}{m.group(2)}", cam)


def load_calibration(cam):
    p = EXTRA_CALIB.get(cam)
    if not (p and p.exists()):
        p = ROOT / "app" / "data" / "calib" / cam / "camera.json"   # calibrate_missing.py (navspeed calib2 on dense tracks)
    if p.exists():
        c = json.loads(p.read_text())
        return {"params": c["params"], "status": c["status"], "method": c.get("method"), "path": str(p)}
    p = NAVSPEED / "configs" / f"{short(cam)}.json"
    if not p.exists():
        return None
    c = json.loads(p.read_text())
    return {"params": c["camera_model"], "status": c.get("calibration_status"), "method": c.get("calibration_method"), "path": str(p)}


def run_clip(pq, cal, force=False):
    cam = pq.parent.name
    out = OUT / cam / (pq.stem + ".json")
    if out.exists() and not force:
        return out, None
    t0 = time.time()
    df = pl.read_parquet(pq).filter(pl.col("track_id").is_not_null())
    if df.height == 0:
        return out, "no tracks"
    W_d, H_d = int(df["width"][0]), int(df["height"][0])
    p = cal["params"]
    cam_model = Camera(p["width"], p["height"], p["f"], p["tilt"], p["roll"], p["h"], p.get("k1", 0.0))
    sx, sy = p["width"] / W_d, p["height"] / H_d   # calibration resolution vs dense box resolution
    arr = df.select("frame_index", "elapsed_s", "x1", "y1", "x2", "y2", "track_id", "confidence", "class_id").to_numpy().astype(np.float64)
    arr[:, [2, 4]] *= sx
    arr[:, [3, 5]] *= sy
    order = np.lexsort((arr[:, 1], arr[:, 6]))
    arr = arr[order]
    ids, starts = np.unique(arr[:, 6], return_index=True)
    bounds = list(starts) + [len(arr)]
    tracks = []
    for k, tid in enumerate(ids):
        rows = arr[bounds[k]:bounds[k + 1]]
        if len(rows) < MIN_ROWS or rows[-1, 1] - rows[0, 1] < MIN_SPAN_S:
            continue
        try:
            r = track_positions(cam_model, rows, p["width"], p["height"])
        except Exception as e:  # a degenerate track must not stop the clip
            r = None
        if r is None:
            continue
        secs = per_second(r, lambda t: t)
        if not secs:
            continue
        # far-field gate inputs: median box height (scaled to 1080p) and ground distance per second
        hb = (r["boxes"][:, 3] - r["boxes"][:, 1]) * (1080.0 / p["height"])
        dd = np.linalg.norm(r["pos"], axis=1)
        for sx_ in secs:
            m = (r["t"] >= sx_["osd_s"]) & (r["t"] < sx_["osd_s"] + 1)
            sx_["box_h"] = float(np.median(hb[m])) if m.any() else 0.0
            sx_["dist"] = float(np.median(dd[m])) if m.any() else 999.0
        v = np.array([s["speed_kmh"] for s in secs])
        good = [s for s in secs if s["n"] >= 3 and s["resid"] < 0.5 and s["box_h"] >= 40 and s["dist"] <= 60]
        gv = np.sort(np.array([s["speed_kmh"] for s in good]))[::-1] if good else np.array([])
        tracks.append({
            "track_id": int(tid), "cls": r["cls"],
            "first_s": round(float(rows[0, 1]), 3), "last_s": round(float(rows[-1, 1]), 3), "rows": int(len(rows)),
            "seconds": [[s["osd_s"], round(s["speed_kmh"], 2), s["n"], round(s["resid"], 3), round(s["box_h"], 1), round(s["dist"], 1)] for s in secs],
            "v_max": round(float(v.max()), 2),
            "v_peak2": round(float(gv[1]), 2) if len(gv) >= 2 else None,   # second-highest well-fitted second
            "v_median": round(float(np.median(v)), 2),
        })
    out.parent.mkdir(parents=True, exist_ok=True)
    json.dump({"camera": cam, "clip_stem": pq.stem, "dense": str(pq), "box_resolution": [W_d, H_d],
               "calibration": {k: cal[k] for k in ("status", "method", "path")}, "estimator": "navspeed speed.track_positions + per_second",
               "time_basis": "elapsed seconds from first decoded PTS", "tracks": tracks,
               "elapsed_wall_s": round(time.time() - t0, 1)}, open(out, "w"), separators=(",", ":"))
    return out, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    done = skipped = 0
    for pq in sorted(DENSE.glob("*/*.parquet")):
        cam = pq.parent.name
        if a.only and cam != a.only:
            continue
        cal = load_calibration(cam)
        if not cal:
            print(f"{cam} {pq.stem}: no calibration, skipped", flush=True)
            skipped += 1
            continue
        t = time.time()
        out, err = run_clip(pq, cal, a.force)
        print(f"{cam} {pq.stem}: {'error ' + err if err else 'ok'} {time.time() - t:.1f}s -> {out.name}", flush=True)
        done += 1
    print(f"done {done}, skipped {skipped}")


if __name__ == "__main__":
    main()
