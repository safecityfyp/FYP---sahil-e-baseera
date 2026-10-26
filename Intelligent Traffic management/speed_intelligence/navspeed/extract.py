"""GPU stage: detect and track vehicles, keep the best views of each vehicle,
build a clean background frame and read the NVR clock.

Outputs per video (in out_dir):
  detections.csv   frame, t, track, cls, conf, x1, y1, x2, y2
  crops/<track>_<frame>.jpg + crops.csv (track, frame, x1..y2 of the crop in the frame)
  background.jpg   per-pixel median of sampled frames (road markings, lens lines)
  meta.json        fps, size, OSD start time and accuracy, timing
"""
import csv
import json
import os
import time
from collections import defaultdict

import cv2
import numpy as np

from .config import COCO_VEHICLES, EXTRACT
from .video import OSDReader, is_decoder_garbage, osd_offset, probe


def load_detector(size="medium", batch=8):
    import rfdetr
    cls = {"nano": rfdetr.RFDETRNano, "small": rfdetr.RFDETRSmall, "medium": rfdetr.RFDETRMedium,
           "base": rfdetr.RFDETRBase, "large": rfdetr.RFDETRLarge}[size]
    model = cls()
    try:
        import torch
        if torch.cuda.is_available():
            model.inference(compile=True, batch_size=batch, dtype=torch.float16)
    except Exception as exc:  # optimisation is optional
        print("inference optimisation skipped:", exc)
    return model


class CropKeeper:
    """Keeps the N largest, unclipped views per track (plates and attributes need size)."""

    def __init__(self, n, max_side):
        self.n, self.max_side = n, max_side
        self.items = defaultdict(list)  # track -> [(area, frame, box, crop)]

    def offer(self, track, frame_idx, box, frame):
        x1, y1, x2, y2 = box
        area = (x2 - x1) * (y2 - y1)
        lst = self.items[track]
        if len(lst) >= self.n and area <= lst[-1][0]:
            return
        H, W = frame.shape[:2]
        px, py = 0.06 * (x2 - x1), 0.06 * (y2 - y1)
        cx1, cy1 = int(max(0, x1 - px)), int(max(0, y1 - py))
        cx2, cy2 = int(min(W, x2 + px)), int(min(H, y2 + py))
        crop = frame[cy1:cy2, cx1:cx2]
        s = self.max_side / max(crop.shape[:2])
        if s < 1:
            crop = cv2.resize(crop, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        lst.append((area, frame_idx, (cx1, cy1, cx2, cy2), crop.copy()))
        lst.sort(key=lambda r: -r[0])
        del lst[self.n:]

    def flush(self, tracks, out_dir, writer):
        for tid in list(tracks):
            for _, fi, box, crop in self.items.pop(tid, []):
                name = f"{tid}_{fi}.jpg"
                cv2.imwrite(os.path.join(out_dir, "crops", name), crop, [cv2.IMWRITE_JPEG_QUALITY, 95])
                writer.writerow([tid, fi, *box, name])


def run(video_path, out_dir, cfg=None, max_seconds=None, log_every=1000, default_date=None):
    """default_date: datetime.date used when OCR cannot read the OSD date."""
    import supervision as sv

    cfg = dict(EXTRACT, **(cfg or {}))
    os.makedirs(os.path.join(out_dir, "crops"), exist_ok=True)
    fps, n_frames, W, H = probe(video_path)
    stride = cfg["stride"]
    model = load_detector(cfg["detector"], cfg["batch"])
    tracker = sv.ByteTrack(track_activation_threshold=cfg["track_activation"],
                           lost_track_buffer=int(cfg["lost_buffer_s"] * fps / stride),
                           minimum_matching_threshold=cfg["match_threshold"],
                           frame_rate=int(round(fps / stride)))
    osd = OSDReader()
    osd_frames, bg_frames = [], []
    bg_every = max(1, n_frames // cfg["background_samples"])
    keeper = CropKeeper(cfg["crops_per_track"], cfg["crop_max_side"])
    last_seen = {}

    det_f = open(os.path.join(out_dir, "detections.csv"), "w", newline="")
    crop_f = open(os.path.join(out_dir, "crops.csv"), "w", newline="")
    dw, cw = csv.writer(det_f), csv.writer(crop_f)
    dw.writerow(["frame", "t", "track", "cls", "conf", "x1", "y1", "x2", "y2"])
    cw.writerow(["track", "frame", "x1", "y1", "x2", "y2", "file"])

    cap = cv2.VideoCapture(video_path)
    batch, batch_idx = [], []
    t0, fi, first_good = time.time(), -1, None

    timing = defaultdict(float)

    def process(frames, idxs):
        tp = time.time()
        imgs = [f[:, :, ::-1] for f in frames]
        imgs += [imgs[-1]] * (cfg["batch"] - len(imgs))
        dets = model.predict(imgs, threshold=cfg["det_threshold"])[: len(frames)]
        timing["detect"] += time.time() - tp
        tp = time.time()
        if not isinstance(dets, list):
            dets = [dets]
        for frame, idx, d in zip(frames, idxs, dets):
            keep = np.isin(d.class_id, list(COCO_VEHICLES))
            d = d[keep]
            d = tracker.update_with_detections(d)
            t = idx / fps
            for box, cid, conf, tid in zip(d.xyxy, d.class_id, d.confidence, d.tracker_id):
                x1, y1, x2, y2 = (float(v) for v in box)
                dw.writerow([idx, f"{t:.3f}", int(tid), COCO_VEHICLES[int(cid)], f"{conf:.3f}",
                             f"{x1:.1f}", f"{y1:.1f}", f"{x2:.1f}", f"{y2:.1f}"])
                last_seen[int(tid)] = idx
                clipped = x1 < 2 or y1 < 2 or x2 > W - 2 or y2 > H - 2
                if not clipped and min(x2 - x1, y2 - y1) >= cfg["min_crop_side"] and conf >= 0.4:
                    keeper.offer(int(tid), idx, (x1, y1, x2, y2), frame)
            gone = [k for k, v in last_seen.items() if idx - v > 3 * cfg["lost_buffer_s"] * fps]
            keeper.flush(gone, out_dir, cw)
            for k in gone:
                last_seen.pop(k)
        timing["track_crops"] += time.time() - tp

    while True:
        td = time.time()
        ok, frame = cap.read()
        timing["decode"] += time.time() - td
        if not ok:
            break
        fi += 1
        if max_seconds and fi / fps > max_seconds:
            break
        if first_good is None:
            if is_decoder_garbage(frame):
                continue
            first_good = fi
        t = fi / fps
        if t - first_good / fps <= cfg["osd_probe_s"]:
            osd_frames.append((t, frame[: max(48, int(H * 0.13))].copy()))
        if fi % bg_every == 0 and len(bg_frames) < cfg["background_samples"]:
            bg_frames.append(cv2.resize(frame, (W // 2, H // 2)))
        if fi % stride:
            continue
        batch.append(frame)
        batch_idx.append(fi)
        if len(batch) == cfg["batch"]:
            process(batch, batch_idx)
            batch, batch_idx = [], []
        if fi % log_every == 0:
            el = time.time() - t0
            print(f"{os.path.basename(video_path)} frame {fi}/{n_frames} {fi / max(el, 1e-6):.1f} fps", flush=True)
    if batch:
        process(batch, batch_idx)
    keeper.flush(list(keeper.items), out_dir, cw)
    cap.release()
    det_f.close()
    crop_f.close()

    if bg_frames:
        bg = np.median(np.stack(bg_frames), axis=0).astype(np.uint8)
        cv2.imwrite(os.path.join(out_dir, "background.jpg"), cv2.resize(bg, (W, H)))
    to = time.time()
    osd_samples = osd.read_boundary(osd_frames)
    timing["osd"] = time.time() - to
    start, acc = osd_offset(osd_samples, default_date)
    meta = dict(video=os.path.basename(video_path), fps=fps, frames=fi + 1, width=W, height=H,
                stride=stride, first_decoded_frame=first_good,
                osd_start=start.isoformat() if start else None, osd_accuracy_s=acc,
                osd_samples=[(round(t, 3), r[0] if r else None) for t, r in osd_samples],
                detector=f"rfdetr-{cfg['detector']}", seconds=round(time.time() - t0, 1),
                timing={k: round(v, 1) for k, v in timing.items()})
    with open(os.path.join(out_dir, "meta.json"), "w") as f:
        json.dump(meta, f, indent=1)
    return meta
