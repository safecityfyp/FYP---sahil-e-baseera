"""Bridge from the app server to the ANPR worker (D:/Oc16CCTV/ANPR/anpr_core.py, unchanged).

The worker runs in its own venv (app/.venv-anpr) because fast-plate-ocr and open-image-models pull
their own onnxruntime, which must not be mixed into the SafeCity venv. The server decodes every frame
of the vehicle's track, crops the vehicle (box interpolated between the 5 fps dense samples) and
hands the crops to the worker; the worker runs plate detection, OCR, Pakistani-format normalising
and multi-frame fusion exactly as anpr_core does, and returns one plate event.
"""
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import cv2
import numpy as np

import media

APP = Path(r"D:\Oc16CCTV\SafeCity-App\app")
VENV_PY = APP / ".venv-anpr" / "Scripts" / "python.exe"
WORKER = APP / "anpr" / "worker.py"
CACHE = APP / "data" / "anpr"
_status = None


def status(refresh=False):
    global _status
    if _status is not None and not refresh:
        return _status
    if not VENV_PY.exists():
        _status = {"available": False, "reason": "ANPR runtime not installed (app/.venv-anpr). Run app/anpr/setup_anpr.ps1 after approving the download."}
        return _status
    try:
        r = subprocess.run([str(VENV_PY), str(WORKER), "--check"], capture_output=True, text=True, timeout=120)
        ok = r.returncode == 0
        _status = {"available": ok, "reason": None if ok else (r.stderr.strip().splitlines() or ["worker check failed"])[-1]}
    except Exception as e:
        _status = {"available": False, "reason": str(e)}
    return _status


def _path(cam, clip, tid):
    return CACHE / cam / clip / f"{int(tid)}.json"


def cached(cam, clip, tid):
    p = _path(cam, clip, tid)
    return json.loads(p.read_text()) if p.exists() else None


def run(cam, clip, tid, source: Path, boxes):
    st = status()
    if not st["available"]:
        return {"error": "ANPR is not available on this machine yet.", "reason": st["reason"]}, 503
    if len(boxes) < 2:
        return {"error": "Track too short for plate reading."}, 400
    b = np.array(boxes, dtype=np.float64)
    # read the plate where it is largest: the 6 s around the tallest box (long tracks are mostly parked vehicles)
    if b[-1, 0] - b[0, 0] > 6.0:
        tc = b[np.argmax(b[:, 4] - b[:, 2]), 0]
        keep = (b[:, 0] >= tc - 3.0) & (b[:, 0] <= tc + 3.0)
        if keep.sum() >= 2:
            b = b[keep]
    out_dir = _path(cam, clip, tid).parent
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="anpr_", dir=APP / "cache"))
    try:
        manifest = []
        for el, img in media.iter_frames(source, b[0, 0], b[-1, 0]):
            x1, y1, x2, y2 = (np.interp(el, b[:, 0], b[:, k]) for k in (1, 2, 3, 4))
            H, W = img.shape[:2]
            px, py = 0.06 * (x2 - x1), 0.06 * (y2 - y1)
            ox, oy = int(max(0, x1 - px)), int(max(0, y1 - py))
            ex, ey = int(min(W, x2 + px)), int(min(H, y2 + py))
            if min(ex - ox, ey - oy) < 36:   # anpr_core min_vehicle_px
                continue
            name = f"{len(manifest):05d}.png"
            cv2.imwrite(str(tmp / name), img[oy:ey, ox:ex])
            manifest.append({"file": name, "t": round(el, 3), "ox": ox, "oy": oy})
        if not manifest:
            return {"error": "The vehicle is never large enough in frame for a plate read."}, 422
        (tmp / "manifest.json").write_text(json.dumps({"camera": cam, "clip": clip, "track": int(tid), "frames": manifest}))
        r = subprocess.run([str(VENV_PY), str(WORKER), "--dir", str(tmp), "--out", str(out_dir), "--track", str(int(tid))],
                           capture_output=True, text=True, timeout=900)
        if r.returncode != 0:
            return {"error": "ANPR worker failed", "detail": r.stderr[-2000:]}, 500
        res = json.loads(Path(out_dir / f"{int(tid)}.json").read_text())
        return res, 200
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
