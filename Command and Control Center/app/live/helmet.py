"""Helmet check for motorcycle riders, shared by the demo batch (app/prep/helmet_batch.py) and the live worker.

Model: D:/Oc16CCTV/HelmetDetection/model/best.pt, a YOLOv8 detector fine-tuned for two classes, with_helmet and
without_helmet (heads), at 640 px. It is stage 2 of the team's notebook (Sahil_e_Baseera_Helmet_Detection_Headings):
stage 1 there is a YOLO11s motorcycle detector; here stage 1 is our own YOLO26m detection and TrackTrack tracking,
so every check belongs to a tracked motorcycle.

Per motorcycle: the box is expanded to take in the rider (the notebook's factors: 30% each side, 120% up, 10% down),
the helmet model runs on that region, duplicate heads are removed (class-agnostic NMS, IoU 0.45), and over several
frames of the same vehicle a verdict is formed:
  no_helmet  a head without a helmet in at least 2 checked frames, and in at least half the frames with a head
  helmet     helmets in at least 2 frames and never a bare head
  unclear    heads found but the frames disagree
  no_head    the rider's head was never found (too small, occluded, seen from behind at a bad angle)
A pillion rider counts: any bare head on the motorcycle makes the frame "without". Only heads over the motorcycle
count (centre within its width plus 15% each side, and above its middle), so a pedestrian beside it does not.
"""
from pathlib import Path

import numpy as np

MODEL = Path(r"D:\Oc16CCTV\HelmetDetection\model\best.pt")
EXPAND = (0.30, 0.30, 1.20, 0.10)   # left, right, top, bottom, as fractions of the motorcycle box (notebook)
CONF = 0.30                         # notebook threshold for a head
VOTE_CONF = 0.50                    # a head counts toward the verdict from this confidence
IMGSZ = 640
NMS_IOU = 0.45
MIN_BOX_H = 80                      # motorcycle box height at 1080p below which a head is too small to judge
SAMPLE_S = 0.6                      # one check per this many seconds of a track
MAX_CHECKS = 8                      # checks per vehicle
CLASSES = {0: "with_helmet", 1: "without_helmet"}


def load(device):
    """The helmet model on `device` (an Ultralytics YOLO)."""
    from ultralytics import YOLO
    m = YOLO(str(MODEL))
    m.to(f"cuda:{device}" if isinstance(device, int) else device)
    return m


def rider_roi(box, W, H):
    x1, y1, x2, y2 = map(float, box)
    w, h = x2 - x1, y2 - y1
    l, r, t, b = EXPAND
    return (max(0, int(x1 - l * w)), max(0, int(y1 - t * h)), min(int(W), int(x2 + r * w)), min(int(H), int(y2 + b * h)))


def _iou(a, b):
    ix, iy = max(0, min(a[2], b[2]) - max(a[0], b[0])), max(0, min(a[3], b[3]) - max(a[1], b[1]))
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - ix * iy
    return ix * iy / u if u > 0 else 0.0


def nms(dets):
    kept = []
    for d in sorted(dets, key=lambda d: -d[5]):
        if all(_iou(d, k) <= NMS_IOU for k in kept):
            kept.append(d)
    return kept


def detect(model, crops, device=0, half=True):
    """Heads in each crop: [(x1, y1, x2, y2, cls, conf)] in crop pixels, after NMS."""
    if not crops:
        return []
    res = model.predict(crops, imgsz=IMGSZ, conf=CONF, device=device, half=half, verbose=False)
    out = []
    for r in res:
        d = r.boxes.data.float().cpu().numpy() if r.boxes is not None and len(r.boxes) else np.zeros((0, 6))
        out.append(nms([(float(a), float(b), float(c), float(e), int(k), float(s)) for a, b, c, e, s, k in d]))
    return out


def on_rider(dets, roi, box):
    """Heads (crop pixels) that sit over the motorcycle `box` (frame pixels): its riders, not people beside it."""
    bx1, by1, bx2, by2 = box
    w, h = bx2 - bx1, by2 - by1
    keep = []
    for d in dets:
        cx, cy = roi[0] + (d[0] + d[2]) / 2, roi[1] + (d[1] + d[3]) / 2
        if bx1 - 0.15 * w <= cx <= bx2 + 0.15 * w and cy <= by1 + 0.5 * h:
            keep.append(d)
    return keep


def verdict(checks):
    """checks: one list of head detections per checked frame. Returns the vehicle's verdict."""
    with_f = without_f = heads_f = 0
    bare_conf, helm_conf = [], []
    for dets in checks:
        strong = [d for d in dets if d[5] >= VOTE_CONF]
        if not strong:
            continue
        heads_f += 1
        bare = [d[5] for d in strong if d[4] == 1]
        helm = [d[5] for d in strong if d[4] == 0]
        if bare:
            without_f += 1
            bare_conf.append(max(bare))
        if helm:
            with_f += 1
            helm_conf.append(max(helm))
    if without_f >= 2 and without_f >= 0.5 * heads_f:
        state, conf = "no_helmet", float(np.mean(bare_conf))
    elif with_f >= 2 and without_f == 0:
        state, conf = "helmet", float(np.mean(helm_conf))
    elif heads_f == 0:
        state, conf = "no_head", 0.0
    else:
        state, conf = "unclear", float(np.mean(bare_conf or helm_conf))
    return {"state": state, "conf": round(conf, 3), "checked": len(checks), "with_head": heads_f,
            "frames_without": without_f, "frames_with": with_f}
