"""Evidence video: every measured vehicle with its speed, error bar, tag and plate."""
import csv
import os
import shutil
import subprocess

import cv2
import numpy as np


COLOURS = {"Over 30": (40, 40, 230), "Possibly over 30": (0, 165, 255), "": (80, 200, 80)}


def render(video_path, run_dir, speeds_csv, out_path, start_s=0.0, end_s=None, width=1280, highlight=None, frame_shift=0):
    """frame_shift: this decoder's frame index minus the extractor's for the same picture
    (decoders differ in how many undecodable lead-in frames they emit; align them by the OSD clock)."""
    rows = {int(r["track"]): r for r in csv.DictReader(open(speeds_csv))}
    boxes = {}
    with open(os.path.join(run_dir, "detections.csv")) as f:
        for r in csv.DictReader(f):
            boxes.setdefault(int(r["frame"]), []).append((int(r["track"]), [float(r[k]) for k in ("x1", "y1", "x2", "y2")]))
    cap = cv2.VideoCapture(video_path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    W, H = int(cap.get(3)), int(cap.get(4))
    s = width / W
    tmp = out_path + ".raw.mp4"
    wr = cv2.VideoWriter(tmp, cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, int(H * s) // 2 * 2))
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
        img = cv2.resize(frame, (width, int(H * s) // 2 * 2))
        for tid, b in last.items():
            r = rows.get(tid)
            x1, y1, x2, y2 = (int(v * s) for v in b)
            if r is None or r.get("measurable") != "True":
                cv2.rectangle(img, (x1, y1), (x2, y2), (160, 160, 160), 1)
                continue
            col = COLOURS.get(r.get("tag", ""), (80, 200, 80))
            thick = 3 if highlight and tid == highlight else 2
            cv2.rectangle(img, (x1, y1), (x2, y2), col, thick)
            label = f"{float(r['speed_kmh']):.0f}+/-{float(r['error_kmh']):.0f} km/h"
            if r.get("plate"):
                label += f" {r['plate']}"
            if highlight and tid == highlight:
                label = "REF " + label
            cv2.putText(img, label, (x1, max(14, y1 - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 3)
            cv2.putText(img, label, (x1, max(14, y1 - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, col, 1)
        wr.write(img)
    wr.release()
    cap.release()
    if shutil.which("ffmpeg"):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", tmp, "-c:v", "libx264", "-preset", "veryfast",
                        "-crf", "26", "-pix_fmt", "yuv420p", out_path], check=False)
        if os.path.exists(out_path):
            os.remove(tmp)
            return out_path
    os.replace(tmp, out_path)
    return out_path
