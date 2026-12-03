"""Helmet check for every motorcycle in the dense-tracked demo recordings (see app/live/helmet.py for the rule).

Reads (read-only):
  data/v1/tracks_dense/<camera>/<clip>.parquet   Codex dense replay (5 fps, native xyxy), class 3 = motorcycle
  data/v1/cameras.json                           the original recording of each clip
Writes:
  app/data/helmet/<camera>/<clip>.json           per motorcycle track: verdict, checks, evidence
  app/data/helmet/<camera>/<clip>/<track>.jpg    the rider region of the clearest check (evidence)

Only motorcycles whose box reaches helmet.MIN_BOX_H px at 1080p for 5+ frames are checked. Frames are decoded
with NVDEC only in short windows around the chosen check times (3 s pre-roll for MPEG-PS seeking).

Run: <SafeCity venv python> helmet_batch.py [--only CAMERA] [--force] [--gpu 1] [--shard k/n]
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import polars as pl

ROOT = Path(r"D:\Oc16CCTV\SafeCity-App")
DENSE = ROOT / "data" / "v1" / "tracks_dense"
OUT = ROOT / "app" / "data" / "helmet"
FFMPEG = r"C:\Users\User\AppData\Local\Packages\Claude_pzs8sxrjxfjjc\LocalCache\Roaming\OmniVoice\media_tools\shims\ffmpeg.exe"
sys.path.insert(0, str(ROOT / "app" / "live"))
sys.path.insert(0, r"D:\Oc16CCTV\SafeCity-Vehicle-ReID\.ModelForRun\runtime\tracktrack_ultralytics_8_4_63")
import helmet as HM  # noqa: E402

FPS = 5
PRE = 3.0
MERGE_GAP = 8.0


def plan(df):
    """Check times per usable motorcycle: largest boxes first, at least SAMPLE_S apart, up to MAX_CHECKS."""
    H = float(df["height"][0])
    m = df.filter(pl.col("class_id") == 3).with_columns(((pl.col("y2") - pl.col("y1")) * 1080 / H).alias("h"))
    out = {}
    for (tid,), g in m.group_by("track_id"):
        if g.height < 5 or g["h"].max() < HM.MIN_BOX_H:
            continue
        picked = []
        for r in g.filter(pl.col("h") >= HM.MIN_BOX_H).sort("h", descending=True).iter_rows(named=True):
            if all(abs(r["elapsed_s"] - p["elapsed_s"]) >= HM.SAMPLE_S for p in picked):
                picked.append(r)
            if len(picked) >= HM.MAX_CHECKS:
                break
        out[int(tid)] = sorted(picked, key=lambda r: r["elapsed_s"])
    return out


MAX_WINDOW = 15.0     # s per decode: raw 1440p frames of a longer window would not fit in memory


def windows(times):
    ws = []
    for t in sorted(times):
        if ws and t - ws[-1][1] <= MERGE_GAP and t - ws[-1][0] <= MAX_WINDOW:
            ws[-1][1] = t
        else:
            ws.append([t, t])
    return ws


def frames(src, t0, t1, W, H):
    """Decoded frames (elapsed, image) at 5 fps from t0 to t1."""
    pre = min(PRE, t0)
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-hwaccel", "cuda", "-ss", f"{t0 - pre:.3f}", "-i", str(src),
           "-ss", f"{pre:.3f}", "-t", f"{t1 - t0 + 0.4:.3f}", "-an", "-sn", "-dn", "-vf", f"fps={FPS},scale={W}:{H}",
           "-pix_fmt", "bgr24", "-f", "rawvideo", "-"]
    p = subprocess.run(cmd, capture_output=True, timeout=600)
    size = W * H * 3
    n = len(p.stdout) // size
    return [(t0 + k / FPS, np.frombuffer(p.stdout, np.uint8, size, k * size).reshape(H, W, 3)) for k in range(n)]


def run_clip(model, pq, src, gpu, force):
    cam, clip = pq.parent.name, pq.stem
    out = OUT / cam / f"{clip}.json"
    if out.exists() and not force:
        return None
    df = pl.read_parquet(pq, columns=["elapsed_s", "width", "height", "track_id", "class_id", "x1", "y1", "x2", "y2"])
    if not df.height:
        return None
    W, H = int(df["width"][0]), int(df["height"][0])
    todo = plan(df)
    checks = {tid: [] for tid in todo}
    best = {}
    need = sorted({round(r["elapsed_s"], 3) for rows in todo.values() for r in rows})
    by_t = {}
    for tid, rows in todo.items():
        for r in rows:
            by_t.setdefault(round(r["elapsed_s"], 3), []).append((tid, r))
    for w0, w1 in windows(need):
        fr = frames(src, w0, w1, W, H)
        if not fr:
            continue
        ft = np.array([t for t, _ in fr])
        crops, meta = [], []
        for t in [x for x in need if w0 <= x <= w1]:
            k = int(np.argmin(np.abs(ft - t)))
            if abs(ft[k] - t) > 0.15:
                continue
            img = fr[k][1]
            for tid, r in by_t[t]:
                x1, y1, x2, y2 = HM.rider_roi((r["x1"], r["y1"], r["x2"], r["y2"]), W, H)
                if x2 - x1 < 16 or y2 - y1 < 16:
                    continue
                crops.append(np.ascontiguousarray(img[y1:y2, x1:x2]))
                meta.append((tid, t, (x1, y1, x2, y2), (r["x1"], r["y1"], r["x2"], r["y2"])))
        for (tid, t, roi, box), dets in zip(meta, HM.detect(model, crops, device=gpu) if crops else []):
            dets = HM.on_rider(dets, roi, box)
            checks[tid].append(dets)
            strong = max((d[5] for d in dets), default=0)
            if strong > best.get(tid, (0,))[0]:
                best[tid] = (strong, t, roi, dets, crops[meta.index((tid, t, roi, box))])
    (OUT / cam / clip).mkdir(parents=True, exist_ok=True)
    tracks = []
    for tid, ch in checks.items():
        v = HM.verdict(ch)
        b = best.get(tid)
        ev = None
        if b:
            cv2.imwrite(str(OUT / cam / clip / f"{tid}.jpg"), b[4], [cv2.IMWRITE_JPEG_QUALITY, 90])
            ev = {"t": b[1], "roi": list(b[2]), "heads": [[round(x, 1) for x in d[:4]] + [d[4], round(d[5], 3)] for d in b[3]],
                  "jpg": str(OUT / cam / clip / f"{tid}.jpg")}
        rows = todo[tid]
        tracks.append({"track_id": tid, **v, "first_s": rows[0]["elapsed_s"], "last_s": rows[-1]["elapsed_s"], "evidence": ev})
    out.write_text(json.dumps({"camera": cam, "clip": clip, "model": str(HM.MODEL), "rule": HM.__doc__.split("A pillion")[0].strip()[-600:],
                               "checked_tracks": len(tracks), "tracks": tracks}, indent=1))
    return len(tracks), sum(t["state"] == "no_helmet" for t in tracks)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--gpu", type=int, default=1)
    ap.add_argument("--shard", default="0/1", help="k/n: this process takes every n-th recording, starting at k")
    a = ap.parse_args()
    cams = {c["camera"]: c for c in json.loads((ROOT / "data" / "v1" / "cameras.json").read_text(encoding="utf-8"))}
    model = HM.load(a.gpu)
    pqs = sorted(DENSE.glob("*/*.parquet"))
    if a.only:
        pqs = [p for p in pqs if p.parent.name == a.only]
    k, n = map(int, a.shard.split("/"))
    pqs = pqs[k::n]
    t0 = time.time()
    for i, pq in enumerate(pqs):
        src = next((k["source"] for k in cams.get(pq.parent.name, {}).get("clips", []) if k["clip_stem"] == pq.stem), None)
        if not src:
            continue
        t = time.time()
        r = run_clip(model, pq, src, a.gpu, a.force)
        if r:
            print(f"[{i + 1}/{len(pqs)}] {pq.parent.name}/{pq.stem}: {r[0]} motorcycles checked, {r[1]} without a helmet, {time.time() - t:.0f} s", flush=True)
    print(f"done in {(time.time() - t0) / 60:.1f} min", flush=True)


if __name__ == "__main__":
    main()
