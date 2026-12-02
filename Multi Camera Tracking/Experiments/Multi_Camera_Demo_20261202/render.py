"""Render reviewed multi-camera vehicle sightings over their original CCTV footage.

The bright box is snapped to a fresh YOLO detection near an interpolated box from
the reviewed track's exported crop manifest. Other YOLO vehicles are subdued.
The Re-ID number is a frozen Occurra cosine score, never a probability.
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timedelta
from fractions import Fraction
import json
import math
from pathlib import Path
import re
import sys

import av
import cv2
import numpy as np
import polars as pl

PROJECT = Path(r"D:\Oc16CCTV\SafeCity-Vehicle-ReID")
EXP = PROJECT / "Experiments" / "Multi_Camera_Demo_20261202"
DEST = PROJECT / "Handoff" / "Multi_Camera_Demos_20261202"
INDEX = PROJECT / "Experiments" / "Occurra_All_NVR_20261202"
MODEL_ROOT = PROJECT / ".ModelForRun"
W, H, FPS = 1280, 720, 10
SEGMENT_SECONDS = 30
BATCH = 8
CHOICES = {
    "M00": ("A2-D04", "A3-CH1", "A4-CH6"),
    "M01": ("A2-D07", "A3-CH13", "A4-CH10"),
    "M03": ("A2-D04", "A3-CH3", "A4-CH8"),
}
EXTRA_IDS = ["M04", "MR3-Q03", "M02", "MR1-Q03", "MR3-Q01"]
ALL_IDS = list(CHOICES) + EXTRA_IDS
NAMES = {
    "M00": "Grey Suzuki Cultus",
    "M01": "White Suzuki Alto",
    "M03": "White Toyota sedan",
}
CAMERA_CLASS = {2, 3, 5, 7}


def track_row(camera: str, stem: str, track_id: int) -> tuple[dict, list[dict], dict]:
    nvr = camera.split("-")[0]
    if nvr == "A1":
        folder = PROJECT / "Experiments" / "A1_Full_Paired_20261129" / "runs" / "yolo26m_tracktrack_tuned" / stem
    else:
        folder = PROJECT / "Exports" / "YOLO26m_TrackTrack" / nvr / stem
    data = folder / "Data"
    with (data / "tracks.csv").open(newline="", encoding="utf-8-sig") as f:
        track = next(r for r in csv.DictReader(f) if r["camera"] == camera and int(r["track_id"]) == track_id)
    with (data / "crops.csv").open(newline="", encoding="utf-8-sig") as f:
        anchors = [r for r in csv.DictReader(f) if r["camera"] == camera and int(r["track_id"]) == track_id]
    anchors.sort(key=lambda r: float(r["elapsed_s"]))
    if not anchors:
        raise ValueError(f"No target box anchors: {camera}/{stem}/{track_id}")
    summary = json.loads((data / "summary.json").read_text(encoding="utf-8"))
    return track, anchors, summary


def indexed_row(table: pl.DataFrame, key: list) -> dict:
    camera, stem, track_id = key
    found = table.filter((pl.col("camera") == camera) & (pl.col("clip_stem") == stem) & (pl.col("track_id") == track_id))
    if found.height != 1:
        raise ValueError(f"Missing or duplicate indexed track {key}")
    return found.row(0, named=True)


def make_cases(all_reviewed: bool = False, selected_ids: list[str] | None = None) -> list[dict]:
    selected_ids = list(CHOICES) if selected_ids is None else selected_ids
    cohort = json.loads((INDEX / "Cohort.json").read_text(encoding="utf-8"))
    table = pl.read_parquet(INDEX / "tracks.parquet")
    vectors = np.load(INDEX / "embeddings.npy", mmap_mode="r")
    cases = []
    for case in cohort["cases"]:
        if case["id"] not in selected_ids:
            continue
        if not all_reviewed and case["id"] not in CHOICES:
            raise ValueError("Extra reviewed cases require --all-reviewed")
        query = indexed_row(table, case["query"])
        selected = []
        keys = [case["query"]] + case["known"] if all_reviewed else case["known"]
        for key in keys:
            if not all_reviewed and key[0] not in CHOICES[case["id"]]:
                continue
            if not all_reviewed and case["id"] == "M01" and key[0] == "A3-CH13" and key[2] != 7384:
                continue
            found = table.filter((pl.col("camera") == key[0]) &
                                 (pl.col("clip_stem") == key[1]) & (pl.col("track_id") == key[2]))
            track, anchors, summary = track_row(*key)
            midpoint = (float(track["first_s"]) + float(track["last_s"])) / 2
            source_start = (datetime.fromisoformat(summary["estimated_recording_start"])
                            if summary.get("estimated_recording_start") else
                            datetime.strptime(re.search(r"_(\d{14})(?:_|$)", key[1]).group(1), "%Y%m%d%H%M%S"))
            score = (float(np.dot(vectors[query["embedding_row"]], vectors[found["embedding_row"][0]]))
                     if found.height == 1 and key != case["query"] else None)
            selected.append({
                "camera": key[0], "clip_stem": key[1], "track_id": key[2],
                "source": summary["source"], "source_start": source_start,
                "recorded_midpoint": source_start + timedelta(seconds=midpoint),
                "first_s": float(track["first_s"]), "last_s": float(track["last_s"]),
                "anchors": anchors, "occura_cosine": score,
                "score_note": "seed" if key == case["query"] else
                              ("fewer than two available crops" if score is None else "frozen Occurra cosine to seed"),
            })
        expected = len(keys) if all_reviewed else 3
        if len(selected) != expected:
            raise ValueError(f"Expected {expected} reviewed sightings for {case['id']}: {len(selected)}")
        selected.sort(key=lambda x: x["recorded_midpoint"])
        cases.append({"id": case["id"], "name": NAMES.get(case["id"], case["name"]),
                      "query": case["query"], "segments": selected})
    if len(cases) != len(selected_ids):
        raise ValueError("Missing selected reviewed vehicles")
    return cases


def expected_box(anchors: list[dict], t: float, first: float, last: float) -> np.ndarray | None:
    if t < first - 0.1 or t > last + 0.1:
        return None
    times = np.array([float(a["elapsed_s"]) for a in anchors])
    boxes = np.array([[float(a[k]) for k in ("x1", "y1", "x2", "y2")] for a in anchors])
    return np.array([np.interp(t, times, boxes[:, j]) for j in range(4)])


def iou(a: np.ndarray, b: np.ndarray) -> float:
    x1, y1 = np.maximum(a[:2], b[:2])
    x2, y2 = np.minimum(a[2:], b[2:])
    overlap = max(0, x2 - x1) * max(0, y2 - y1)
    aa = max(0, a[2] - a[0]) * max(0, a[3] - a[1])
    bb = max(0, b[2] - b[0]) * max(0, b[3] - b[1])
    return overlap / max(aa + bb - overlap, 1)


def target_detection(boxes: np.ndarray, classes: np.ndarray, expected: np.ndarray | None) -> int | None:
    if expected is None or len(boxes) == 0:
        return None
    candidates = [(iou(expected, box), j) for j, box in enumerate(boxes) if classes[j] == 2]
    if not candidates:
        return None
    best, j = max(candidates)
    return j if best >= 0.14 else None


def fit(frame: np.ndarray) -> tuple[np.ndarray, float, int, int]:
    h, w = frame.shape[:2]
    scale = min(W / w, H / h)
    sw, sh = round(w * scale), round(h * scale)
    left, top = (W - sw) // 2, (H - sh) // 2
    canvas = np.zeros((H, W, 3), np.uint8)
    canvas[top:top + sh, left:left + sw] = cv2.resize(frame, (sw, sh), interpolation=cv2.INTER_AREA)
    return canvas, scale, left, top


def xy(box: np.ndarray, scale: float, left: int, top: int) -> tuple[tuple[int, int], tuple[int, int]]:
    return (round(box[0] * scale + left), round(box[1] * scale + top)), (round(box[2] * scale + left), round(box[3] * scale + top))


def pill(canvas: np.ndarray, x: int, y: int, label: str, *,
         color: tuple[int, int, int] = (255, 255, 255), font: float = 0.55,
         height: int = 27) -> int:
    face = cv2.FONT_HERSHEY_SIMPLEX
    size, baseline = cv2.getTextSize(label, face, font, 1)
    width = size[0] + 20
    x = min(max(0, x), W - width)
    y = min(max(0, y), H - height)
    radius = height // 2
    region = canvas[y:y + height, x:x + width]
    backing = region.copy()
    cv2.rectangle(backing, (radius, 0), (width - radius - 1, height - 1), (9, 18, 26), -1)
    cv2.circle(backing, (radius, radius), radius, (9, 18, 26), -1)
    cv2.circle(backing, (width - radius - 1, radius), radius, (9, 18, 26), -1)
    cv2.addWeighted(backing, 0.88, region, 0.12, 0, dst=region)
    cv2.putText(canvas, label, (x + 10, y + (height + size[1] - baseline) // 2),
                face, font, color, 1, cv2.LINE_AA)
    return width


def draw(frame: np.ndarray, boxes: np.ndarray, classes: np.ndarray, target: int | None,
         segment: dict, case: dict, camera_number: int, elapsed: float) -> np.ndarray:
    canvas, scale, left, top = fit(frame)
    fade = canvas.copy()
    for j, box in enumerate(boxes):
        if j == target or classes[j] not in CAMERA_CLASS:
            continue
        a, b = xy(box, scale, left, top)
        cv2.rectangle(fade, a, b, (190, 190, 190), 2, cv2.LINE_AA)
    canvas = cv2.addWeighted(fade, 0.36, canvas, 0.64, 0)
    active = target is not None
    stamp = segment["source_start"] + timedelta(seconds=segment["window_start"] + elapsed)
    score = (f"Re-ID cos {segment['occura_cosine']:.3f} vs seed"
             if segment["occura_cosine"] is not None else
             ("A1 seed (manual)" if segment["score_note"] == "seed" else "Re-ID N/A (one crop)"))
    if active:
        a, b = xy(boxes[target], scale, left, top)
        cv2.rectangle(canvas, (max(0, a[0]), max(0, a[1])),
                      (min(W - 1, b[0]), min(H - 1, b[1])), (0, 230, 255), 3, cv2.LINE_AA)
        pill(canvas, min(max(5, a[0]), W - 92), min(H - 30, max(77, a[1] - 28)),
             "TARGET", color=(0, 230, 255), font=0.49, height=23)
    pill(canvas, 10, 10, f"{case['name']}  |  {segment['camera']}  |  {camera_number}/{len(case['segments'])}",
         font=0.60, height=29)
    pill(canvas, 10, 43, f"est. {stamp:%Y-%m-%d %H:%M:%S}  |  T{segment['track_id']}  |  {score}",
         font=0.51, height=26)
    pill(canvas, 10, H - 35, "IN VIEW" if active else "OUT OF VIEW",
         color=(0, 230, 255) if active else (210, 214, 217), font=0.48, height=25)
    pill(canvas, W - 150, H - 35, f"{elapsed:04.1f} / {segment['window_duration']:.1f}s",
         font=0.48, height=25)
    return canvas


def frames_for_window(source: str, start: float, count: int):
    with av.open(source) as inp:
        stream = inp.streams.video[0]
        stream.thread_type = "SLICE"
        stream.thread_count = 1
        duration = float(stream.duration * stream.time_base) if stream.duration else None
        first = next(inp.decode(stream))
        origin = first.pts
        if duration is not None and start + count / FPS > duration + 0.2:
            raise ValueError(f"Requested window exceeds source duration: {source}")
        seek_pts = origin + round(max(0, start - 2) / float(stream.time_base))
        inp.seek(seek_pts, stream=stream, backward=True)
        output = 0
        last_frame = None
        for decoded in inp.decode(stream):
            if decoded.pts is None:
                continue
            t = float((decoded.pts - origin) * stream.time_base)
            if t < start - 0.08:
                continue
            if t > start + count / FPS + 0.2:
                break
            if last_frame is None:
                last_frame = decoded.to_ndarray(format="bgr24")
            while output < count and t >= start + output / FPS - 0.02:
                image = decoded.to_ndarray(format="bgr24")
                yield start + output / FPS, image
                output += 1
            if output >= count:
                break
        if output != count:
            raise ValueError(f"Only decoded {output}/{count} requested frames from {source}")


def render_case(case: dict, model, outdir: Path, only_first: bool = False,
                all_reviewed: bool = False) -> dict:
    name = case["name"].replace(" ", "_")
    label = f"{len(case['segments'])}_reviewed_sightings" if all_reviewed else "3_cameras"
    output = outdir / f"{case['id']}_{name}_{label}.mp4"
    result = {"vehicle": case["name"], "case_id": case["id"], "seed": case["query"],
              "output": str(output), "segments": []}
    segments = case["segments"][:1] if only_first else case["segments"]
    outdir.mkdir(parents=True, exist_ok=True)
    with av.open(str(output), "w") as container:
        stream = container.add_stream("libx264", rate=FPS)
        stream.width, stream.height, stream.pix_fmt = W, H, "yuv420p"
        stream.codec_context.thread_count = 2
        stream.options = {"crf": "21", "preset": "veryfast", "movflags": "+faststart"}
        packet_count = 0
        for number, segment in enumerate(segments, 1):
            with av.open(segment["source"]) as source:
                video = source.streams.video[0]
                duration = float(video.duration * video.time_base) if video.duration else 3600.0
            if all_reviewed:
                start = max(0.0, segment["first_s"] - 1.0)
                count = math.ceil((min(duration - 0.11, segment["last_s"] + 1.0) - start) * FPS)
            else:
                midpoint = (segment["first_s"] + segment["last_s"]) / 2
                start = max(0.0, min(midpoint - SEGMENT_SECONDS / 2, duration - SEGMENT_SECONDS - 0.2))
                count = SEGMENT_SECONDS * FPS
            if count < 1:
                raise ValueError(f"Empty window for {segment['camera']}/{segment['track_id']}")
            segment["window_start"] = start
            segment["window_duration"] = count / FPS
            seg_report = {k: segment[k] for k in ("camera", "clip_stem", "track_id", "source", "first_s", "last_s", "occura_cosine", "score_note", "window_start", "window_duration")}
            seg_report["window_start_clock"] = (segment["source_start"] + timedelta(seconds=start)).isoformat(timespec="seconds")
            seg_report["output_frames"] = 0
            seg_report["target_box_frames"] = 0
            seg_report["other_vehicle_boxes"] = 0
            batch = []

            def flush_batch():
                nonlocal packet_count
                if not batch:
                    return
                images = [item[1] for item in batch]
                if seg_report["output_frames"] % 80 == 0:
                    print(f"{case['id']} {segment['camera']} {seg_report['output_frames']}/{count} frames", flush=True)
                detections = model.predict(images, imgsz=960, conf=0.12, classes=[2, 3, 5, 7],
                                           device=0, half=True, verbose=False)
                if seg_report["output_frames"] % 80 == 0:
                    print(f"{case['id']} {segment['camera']} inference complete at {seg_report['output_frames']}", flush=True)
                for (t, image), pred in zip(batch, detections, strict=True):
                    boxes = pred.boxes.xyxy.cpu().numpy()
                    classes = pred.boxes.cls.int().cpu().numpy()
                    expected = expected_box(segment["anchors"], t, segment["first_s"], segment["last_s"])
                    target = target_detection(boxes, classes, expected)
                    annotated = draw(image, boxes, classes, target, segment, case, number, t - start)
                    vf = av.VideoFrame.from_ndarray(annotated, format="bgr24")
                    vf.pts = packet_count
                    vf.time_base = Fraction(1, FPS)
                    for packet in stream.encode(vf):
                        container.mux(packet)
                    packet_count += 1
                    seg_report["output_frames"] += 1
                    seg_report["target_box_frames"] += int(target is not None)
                    seg_report["other_vehicle_boxes"] += len(boxes) - int(target is not None)
                batch.clear()

            for item in frames_for_window(segment["source"], start, count):
                batch.append(item)
                if len(batch) == BATCH:
                    flush_batch()
            flush_batch()
            result["segments"].append(seg_report)
            print(json.dumps({"vehicle": case["id"], "camera": segment["camera"],
                              "frames": seg_report["output_frames"],
                              "target_frames": seg_report["target_box_frames"]}), flush=True)
        for packet in stream.encode():
            container.mux(packet)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", choices=ALL_IDS + ["all", "top5"], default="all")
    parser.add_argument("--pilot", action="store_true", help="Render the first 30-second camera only into the experiment folder")
    parser.add_argument("--all-reviewed", action="store_true", help="Use every reviewed query and positive track, trimmed to track span plus one second on each side")
    parser.add_argument("--out-dir", type=Path, help="Write videos and manifest to this staging folder")
    args = parser.parse_args()
    sys.path.insert(0, str(MODEL_ROOT / "runtime" / "pilot_ultralytics_8_4_0"))
    from ultralytics import YOLO
    import torch
    print(f"CUDA devices visible: {torch.cuda.device_count()} / {torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU'}", flush=True)
    model = YOLO(str(MODEL_ROOT / "models" / "yolo26m.pt"))
    selected_ids = (EXTRA_IDS if args.case == "top5" else
                    (ALL_IDS if args.case == "all" and args.all_reviewed else list(CHOICES))
                    if args.case == "all" else [args.case])
    chosen = make_cases(all_reviewed=args.all_reviewed, selected_ids=selected_ids)
    outdir = args.out_dir if args.out_dir is not None else (EXP / "Pilot" if args.pilot else DEST)
    reports = []
    for case in chosen:
        reports.append(render_case(case, model, outdir, only_first=args.pilot,
                                   all_reviewed=args.all_reviewed))
    manifest = outdir / ("All_Reviewed_Manifest.json" if args.all_reviewed else "Render_Manifest.json")
    if not args.pilot and args.case != "all" and manifest.exists():
        prior = json.loads(manifest.read_text(encoding="utf-8"))
        reports.extend(item for item in prior if item["case_id"] not in {r["case_id"] for r in reports})
        reports.sort(key=lambda r: ALL_IDS.index(r["case_id"]))
    manifest.write_text(json.dumps(reports, indent=2, default=str) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
