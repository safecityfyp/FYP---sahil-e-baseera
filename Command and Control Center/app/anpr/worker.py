"""ANPR worker: plate detection + OCR + fusion for one vehicle track, using anpr_core unchanged.

Runs in app/.venv-anpr (fast-plate-ocr 1.1.0, open-image-models 0.6.0, onnxruntime, opencv, numpy),
the versions pinned in the team's Kaggle notebook.

  python worker.py --check
  python worker.py --dir <crops dir with manifest.json> --out <result dir> --track <id>
  python worker.py --serve     (live mode: load the models once, then read one JSON job per stdin line,
                                {"dir", "out", "track"}, and answer "@A " + summary JSON per job)
"""
import argparse
import os
import json
import sys
import time
from pathlib import Path

ANPR = Path(r"D:\Oc16CCTV\ANPR")
sys.path.insert(0, str(ANPR))


ORT_THREADS = 4      # onnxruntime defaults to one spinning thread per core (32 here): ~15 core-seconds per vehicle


def limit_onnxruntime(ort):
    """Every model session (anpr_core, fast-plate-ocr, open-image-models) gets 4 threads and no spin-waiting.
    Applied by wrapping InferenceSession here, so anpr_core itself stays unchanged."""
    Base = ort.InferenceSession
    if getattr(Base, "_limited", False):
        return

    class Limited(Base):
        _limited = True

        def __init__(self, path_or_bytes, sess_options=None, *args, **kw):
            so = sess_options or ort.SessionOptions()
            so.intra_op_num_threads = ORT_THREADS
            so.inter_op_num_threads = 1
            so.add_session_config_entry("session.intra_op.allow_spinning", "0")
            super().__init__(path_or_bytes, so, *args, **kw)
    ort.InferenceSession = Limited


def load_models():
    # GPU plate reading (onnxruntime-gpu 1.32 with pip CUDA 13 / cuDNN 9, installed 4 Dec): readers use GPU 0, which
    # only decodes video; detection and Re-ID run on GPU 1. Without the GPU build this falls back to the CPU.
    os.environ.setdefault("CUDA_VISIBLE_DEVICES", "0")
    import onnxruntime as ort
    if hasattr(ort, "preload_dlls"):
        try:
            ort.preload_dlls()
        except Exception:
            pass
    limit_onnxruntime(ort)
    import anpr_core as A
    from fast_plate_ocr import LicensePlateRecognizer
    device = "cuda" if "CUDAExecutionProvider" in ort.get_available_providers() else "cpu"
    plate_det = A.PlateDetectorEnsemble(A.CFG["plate_models"], A.CFG["plate_conf"], device)
    ocr = LicensePlateRecognizer(A.CFG["ocr_model"], device=device)
    return A, plate_det, ocr, device


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--dir")
    ap.add_argument("--out")
    ap.add_argument("--track", type=int)
    ap.add_argument("--serve", action="store_true")
    a = ap.parse_args()
    if a.check:
        load_models()
        print("ok")
        return
    models = load_models()
    if a.serve:
        print("@A " + json.dumps({"ready": True, "device": models[3]}), flush=True)
        for line in sys.stdin:
            job = json.loads(line)
            try:
                res = read_track(models, job["dir"], job["out"], int(job["track"]), fast=bool(job.get("fast")))
                print("@A " + json.dumps({k: res[k] for k in ("plate_text", "confidence", "status", "n_reads", "frames_used", "elapsed_s")}),
                      flush=True)
            except Exception as e:  # one bad job must not stop the server
                print("@A " + json.dumps({"error": str(e)}), flush=True)
        return
    res = read_track(models, a.dir, a.out, a.track)
    print(json.dumps({k: res[k] for k in ("plate_text", "confidence", "status", "n_reads")}))


FAST_STEP = 4         # live reads: frames per round, largest vehicle crops first
FAST_MAX = 8          # live reads: at most this many frames per vehicle


def read_track(models, dir_, out_, track, fast=False):
    """Read one vehicle's plate. Full mode reads every frame. Fast mode (live) reads the largest crops first,
    FAST_STEP at a time: it stops when the first round finds no plate at all, when the fused read is already
    confident, or after FAST_MAX frames."""
    import cv2
    import numpy as np
    A, plate_det, ocr, device = models
    d = Path(dir_)
    man = json.loads((d / "manifest.json").read_text())
    cfg = A.CFG
    t0 = time.time()
    reads, rows = [], []
    best = (0.0, None, None, None)
    frames = man["frames"]
    if fast:
        imgs = [(f, cv2.imread(str(d / f["file"]))) for f in frames]
        imgs = sorted([x for x in imgs if x[1] is not None], key=lambda x: -x[1].shape[0])[:FAST_MAX]
        rounds = [imgs[i:i + FAST_STEP] for i in range(0, len(imgs), FAST_STEP)]
    else:
        rounds = [[(f, cv2.imread(str(d / f["file"]))) for f in frames[i:i + 16]] for i in range(0, len(frames), 16)]
    used, stop = 0, None
    for rnd in rounds:
        batch = [f for f, _ in rnd]
        crops = [c for _, c in rnd]
        used += len(batch)
        found = len(rows)
        dets = plate_det(crops)
        imgs, meta = [], []
        for f, vc, ds in zip(batch, crops, dets):
            if not ds:
                continue
            vh = vc.shape[0]
            px1, py1, px2, py2, pc = max(ds, key=lambda q: q[4] * (0.8 + 0.4 * ((q[1] + q[3]) / 2) / max(vh, 1)))
            ph = py2 - py1
            if ph < cfg["min_plate_h"]:
                continue
            pimg, _ = A.crop_pad(vc, (px1, py1, px2, py2), *cfg["plate_crop_pad"])
            if pimg.size == 0 or pimg.shape[0] < 6 or pimg.shape[1] < 12:
                continue
            sh = A.sharpness(pimg)
            q = pc * min(1.0, ph / 40.0) * min(1.0, 0.35 + sh / 400.0)
            if q > best[0]:
                best = (q, pimg.copy(), vc.copy(), f["t"])
            rect = A.deskew(pimg)
            variants = [("raw", pimg), ("enh", A.enhance(rect))]
            two = A.two_row_to_one(A.enhance(rect))
            if two is not None:
                variants.append(("2row", two))
            for name, im in variants:
                imgs.append(cv2.cvtColor(im, cv2.COLOR_BGR2RGB))
                meta.append((f["t"], name, ph, sh, pc, q))
        preds = ocr.run(imgs, return_confidence=True) if imgs else []
        for (t, name, ph, sh, pc, q), p in zip(meta, preds):
            raw = p.plate or ""
            probs = np.asarray(p.char_probs, dtype=np.float32)[:len(raw)]
            norm, cost, valid = A.pk_normalize(raw)
            w = q * (1.0 if valid else 0.35) * (0.85 ** max(0, cost if cost < 99 else 3))
            rows.append({"t": t, "variant": name, "raw": raw, "norm": norm, "valid": bool(valid),
                         "mean_prob": round(float(probs.mean()) if len(probs) else 0.0, 3), "plate_px_h": round(float(ph), 1), "weight": round(float(w), 4)})
            if valid and len(norm) == len(probs):
                reads.append((norm, probs, w))
        if fast:
            if used == len(batch) and not reads:
                stop = "no plate in the largest crops" if len(rows) == found else "no readable plate in the largest crops"
                break
            text, conf, _ = A.fuse_reads(reads[: cfg["max_reads_per_track"] * 10])
            if text is not None and conf >= max(cfg["emit_min_conf"], 0.85) and len(reads) >= 3:
                stop = "confident"
                break
    text, conf, support = A.fuse_reads(reads[: cfg["max_reads_per_track"] * 10])
    out = Path(out_)
    out.mkdir(parents=True, exist_ok=True)
    best_png = None
    if best[1] is not None:
        best_png = out / f"{track}_plate.png"
        cv2.imwrite(str(best_png), best[1])
        cv2.imwrite(str(out / f"{track}_card.jpg"), A.plate_card(best[1], best[2], text or "", conf))
    plate_h = best[1].shape[0] if best[1] is not None else 0
    emit = text is not None and conf >= cfg["emit_min_conf"]
    res = {
        "camera": man["camera"], "clip": man["clip"], "track": track,
        "plate_text": text if emit else None, "best_guess": text, "confidence": round(conf, 3), "support": support,
        "n_frames": len(frames), "frames_used": used, "mode": "fast" if fast else "full", "stopped": stop,
        "n_reads": len(reads), "n_ocr": len(rows),
        "status": ("confirmed" if emit and len(reads) >= 3 and plate_h >= 24 else "review") if emit else "no_reliable_read",
        "best_plate_png": str(best_png) if best_png else None, "best_plate_t": best[3], "best_plate_px_h": int(plate_h),
        "top_reads": sorted(rows, key=lambda r: -r["weight"])[:12],
        "device": device, "elapsed_s": round(time.time() - t0, 1), "pipeline": "anpr_core v2 (plate ensemble + fast-plate-ocr + pk_normalize + fuse_reads)",
    }
    (out / f"{track}.json").write_text(json.dumps(res, indent=1))
    return res


if __name__ == "__main__":
    main()
