"""Annotated output video: every tracked vehicle with its speed, error bar, tag and plate,
a header with camera, NVR clock and running counts, and a legend."""
import csv
import datetime as dt
import os
import shutil
import subprocess

import cv2

from . import __version__

GREY, GREEN, AMBER, RED, WHITE = (170, 170, 170), (80, 200, 80), (0, 165, 255), (40, 40, 230), (255, 255, 255)
TAG_COLOURS = {"Over 30": RED, "Possibly over 30": AMBER, "": GREEN}
FONT = cv2.FONT_HERSHEY_SIMPLEX


def _text(img, txt, org, scale, col, thick=1):
    cv2.putText(img, txt, org, FONT, scale, (0, 0, 0), thick + 2, cv2.LINE_AA)
    cv2.putText(img, txt, org, FONT, scale, col, thick, cv2.LINE_AA)


def _header(img, camera, clock, counts, notice):
    w = img.shape[1]
    cv2.rectangle(img, (0, 0), (w, 34), (25, 25, 25), -1)
    _text(img, f"{camera}   {clock}", (10, 23), 0.6, WHITE)
    right = f"measured {counts['measured']}   Over 30: {counts['over']}   Possibly: {counts['possibly']}   navspeed {__version__}"
    (tw, _), _ = cv2.getTextSize(right, FONT, 0.5, 1)
    _text(img, right, (w - tw - 10, 23), 0.5, WHITE)
    if notice:
        cv2.rectangle(img, (0, 34), (w, 60), (0, 0, 120), -1)
        _text(img, notice, (10, 53), 0.55, WHITE)


def _legend(img):
    """Bottom right: the NVR prints the camera name bottom left."""
    h, w = img.shape[:2]
    items = [("Over 30 (whole error bar above 30)", RED), ("Possibly over 30", AMBER), ("30 km/h or below", GREEN),
             ("Tracked, not measurable here", GREY)]
    x0 = w - 300
    y = h - 12 - 20 * (len(items) - 1)
    for txt, col in items:
        cv2.rectangle(img, (x0, y - 10), (x0 + 14, y + 2), col, -1)
        _text(img, txt, (x0 + 22, y), 0.45, WHITE)
        y += 20


def render(video_path, run_dir, speeds_csv, out_path, camera="", osd_start=None, start_s=0.0, end_s=None,
           width=1280, highlight=(), frame_shift=0, notice=""):
    """frame_shift: this decoder's frame index minus the extractor's for the same picture
    (decoders differ in how many undecodable lead-in frames they emit; align them by the OSD clock).
    highlight: track ids of the reference car, labelled REF."""
    rows = {int(r["track"]): r for r in csv.DictReader(open(speeds_csv))} if os.path.exists(speeds_csv) else {}
    boxes = {}
    with open(os.path.join(run_dir, "detections.csv")) as f:
        for r in csv.DictReader(f):
            boxes.setdefault(int(r["frame"]), []).append((int(r["track"]), [float(r[k]) for k in ("x1", "y1", "x2", "y2")]))
    cap = cv2.VideoCapture(video_path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    if not 1 <= fps <= 60:
        fps = 25.0
    W, H = int(cap.get(3)), int(cap.get(4))
    s = width / W
    size = (width, int(H * s) // 2 * 2)
    tmp = out_path + ".raw.mp4"
    wr = cv2.VideoWriter(tmp, cv2.VideoWriter_fourcc(*"mp4v"), fps, size)
    start = dt.datetime.fromisoformat(osd_start) if osd_start else None
    seen, counts = set(), dict(measured=0, over=0, possibly=0)
    fi, last = -1 - frame_shift, {}
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        fi += 1
        t = fi / fps
        if t < start_s:
            continue
        if end_s and t > end_s:
            break
        if fi in boxes:
            last = {tid: b for tid, b in boxes[fi]}
        img = cv2.resize(frame, size)
        for tid, b in last.items():
            r = rows.get(tid)
            x1, y1, x2, y2 = (int(v * s) for v in b)
            if r is None or r.get("measurable") != "True":
                cv2.rectangle(img, (x1, y1), (x2, y2), GREY, 1)
                continue
            if tid not in seen and t >= float(r.get("zone_t1") or 0):
                seen.add(tid)
                counts["measured"] += 1
                counts["over"] += r.get("tag") == "Over 30"
                counts["possibly"] += r.get("tag") == "Possibly over 30"
            col = TAG_COLOURS.get(r.get("tag", ""), GREEN)
            ref = tid in highlight
            cv2.rectangle(img, (x1, y1), (x2, y2), col, 3 if ref or r.get("tag") else 2)
            label = f"{float(r['speed_kmh']):.0f}+/-{float(r['error_kmh']):.0f} km/h"
            if r.get("plate"):
                label += f"  {r['plate']}"
            if ref:
                label = "REF Cultus  " + label
            _text(img, label, (x1, max(48, y1 - 6)), 0.5, col)
        clock = (start + dt.timedelta(seconds=t)).strftime("%d-%m-%Y %H:%M:%S") if start else f"t={t:.1f}s"
        _header(img, camera, clock, counts, notice)
        _legend(img)
        wr.write(img)
    wr.release()
    cap.release()
    if shutil.which("ffmpeg"):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", tmp, "-c:v", "libx264", "-preset", "veryfast",
                        "-crf", "26", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out_path], check=False)
        if os.path.exists(out_path):
            os.remove(tmp)
            return out_path
    os.replace(tmp, out_path)
    return out_path
