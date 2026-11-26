import argparse
import csv
import hashlib
import json
import math
import os
import re
import subprocess
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent
VEHICLES = {2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}
TRUCK_CONFIDENCE = 0.80
TRUCK_MIN_OBSERVATIONS = 3
TRUCK_MIN_VOTE_SHARE = 0.85
RIDER_CONFIDENCE = 0.35


def belongs_to_car(truck, cars):
    left, top, right, bottom = truck
    truck_area = (right - left) * (bottom - top)
    for x1, y1, x2, y2 in cars:
        overlap = max(0, min(right, x2) - max(left, x1)) * max(0, min(bottom, y2) - max(top, y1))
        union = truck_area + (x2 - x1) * (y2 - y1) - overlap
        if union > 0 and overlap / union >= 0.55:
            return True
    return False


def match_riders(vehicles, people):
    bikes = {index: box for index, (box, category) in enumerate(zip(vehicles.xyxy, vehicles.cls))
             if category == 3}
    matches = {}
    for person, confidence in zip(people.xyxy, people.conf):
        if confidence < RIDER_CONFIDENCE:
            continue
        px1, py1, px2, py2 = map(float, person)
        person_width = px2 - px1
        person_height = py2 - py1
        if person_width <= 0 or person_height <= 0:
            continue
        center = (px1 + px2) / 2
        best = None
        for index, (x1, y1, x2, y2) in bikes.items():
            width, height = float(x2 - x1), float(y2 - y1)
            if width <= 0 or height <= 0:
                continue
            overlap = min(px2, x2) - max(px1, x1)
            relative_bottom = (py2 - y1) / height
            torso = py1 + 0.60 * person_height
            if (overlap < 0.30 * min(width, person_width)
                    or not x1 + 0.04 * width <= center <= x2 - 0.04 * width
                    or not 0.18 <= relative_bottom <= 1.12
                    or torso > y1 + 0.57 * height
                    or not 0.38 <= person_height / height <= 3.4):
                continue
            score = float(confidence) + overlap / min(width, person_width)
            score -= abs(center - (x1 + x2) / 2) / width + abs(relative_bottom - 0.62) * 0.35
            if best is None or score > best[0]:
                best = (score, index)
        if best is not None:
            matches.setdefault(best[1], []).append((person, float(confidence)))
    return matches


CROP_FIELDS = [
    "path", "camera", "track_id", "track_class", "detection_class",
    "frame_index", "elapsed_s", "estimated_recording_time", "confidence",
    "x1", "y1", "x2", "y2", "crop_x1", "crop_y1", "crop_x2", "crop_y2",
    "sharpness", "quality_score", "rider_count", "rider_confidence",
    "rider_x1", "rider_y1", "rider_x2", "rider_y2",
]
TRACK_FIELDS = [
    "camera", "track_id", "track_class", "first_s", "last_s",
    "tracked_observations", "eligible_observations", "crop_count", "best_crop",
    "class_votes", "export_status", "high_confidence_truck_observations",
]


def options():
    parser = argparse.ArgumentParser(description="Extract vehicle crops and single-camera tracks.")
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--camera", required=True, help="Camera label, e.g. A1-CH1")
    parser.add_argument("--output", required=True, type=Path, help="New output directory")
    parser.add_argument("--model", type=Path, default=ROOT / "models" / "yolo11m.pt")
    parser.add_argument("--gpu", type=int, default=1, help="Physical GPU index from nvidia-smi")
    parser.add_argument("--sample-fps", type=float, default=5)
    parser.add_argument("--imgsz", type=int, default=960)
    parser.add_argument("--batch", type=int, default=12)
    parser.add_argument("--max-crops", type=int, default=8)
    parser.add_argument("--stop-after", type=float, help="Optional test duration in seconds")
    args = parser.parse_args()
    for name in ("sample_fps", "imgsz", "batch", "max_crops", "stop_after"):
        value = getattr(args, name)
        if value is not None and (not math.isfinite(value) or value <= 0):
            parser.error(f"--{name.replace('_', '-')} must be positive and finite")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", args.camera):
        parser.error("--camera must use letters, digits, hyphens or underscores")
    args.source = args.source.resolve(strict=True)
    args.model = args.model.resolve(strict=True)
    return args


def select_gpu(index):
    query = subprocess.check_output([
        "nvidia-smi", "-i", str(index),
        "--query-gpu=index,name,uuid,pci.bus_id,display_active,memory.total,driver_version",
        "--format=csv,noheader,nounits",
    ], text=True).strip()
    fields = ("index", "name", "uuid", "pci_bus_id", "display_active", "vram_mib", "driver")
    gpu = dict(zip(fields, next(csv.reader([query], skipinitialspace=True)), strict=True))
    os.environ["CUDA_VISIBLE_DEVICES"] = gpu["uuid"]
    config = ROOT / "runtime" / "ultralytics"
    config.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("YOLO_CONFIG_DIR", str(config))
    return gpu


def timestamp_from_name(source):
    match = re.search(r"_(\d{14})(?!\d)", source.stem)
    return datetime.strptime(match[1], "%Y%m%d%H%M%S") if match else None


def write_csv(path, fields, rows):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def select_crops(candidates, limit):
    ranked = sorted(candidates, key=lambda candidate: candidate[0], reverse=True)
    if len(ranked) <= limit:
        return sorted(ranked, key=lambda candidate: candidate[1]["frame_index"])
    # Keep a strong representative and spread the remaining crops across the track.
    chronological = sorted(ranked, key=lambda candidate: candidate[1]["frame_index"])
    best = ranked[0]
    picked = {best[1]["frame_index"]: best}
    for index in range(limit):
        start = index * len(chronological) // limit
        stop = (index + 1) * len(chronological) // limit
        candidate = max(chronological[start:stop], key=lambda item: item[0])
        picked.setdefault(candidate[1]["frame_index"], candidate)
    if len(picked) > limit:
        weakest = min((item for item in picked.values() if item is not best), key=lambda item: item[0])
        del picked[weakest[1]["frame_index"]]
    return sorted(picked.values(), key=lambda candidate: candidate[1]["frame_index"])


def record_observations(cv2, frame, tracks, tracked, detections, riders, cars, args, frame_index, elapsed, start_time):
    height, width = frame.shape[:2]
    for _, _, _, _, identifier, confidence, category, detection_index in tracked:
        left, top, right, bottom = detections[int(detection_index)]
        track_id = int(identifier)
        label = VEHICLES[int(category)]
        track = tracks.setdefault(track_id, {
            "first": elapsed, "last": elapsed, "observations": 0, "eligible": 0,
            "votes": Counter(), "candidates": {}, "truck_observations": 0,
        })
        track["last"] = elapsed
        track["observations"] += 1
        track["votes"][label] += float(confidence)

        x1, y1 = max(0, math.floor(left)), max(0, math.floor(top))
        x2, y2 = min(width, math.ceil(right)), min(height, math.ceil(bottom))
        box_width, box_height = x2 - x1, y2 - y1
        if confidence < 0.30 or box_width < 36 or box_height < 28:
            continue
        if label == "truck":
            if confidence < TRUCK_CONFIDENCE or belongs_to_car((x1, y1, x2, y2), cars):
                continue
            track["truck_observations"] += 1
        riders_here = riders.get(int(detection_index), []) if label == "motorcycle" else []
        if label == "motorcycle" and not riders_here:
            continue
        track["eligible"] += 1

        joint_x1, joint_y1, joint_x2, joint_y2 = x1, y1, x2, y2
        rider_bounds = ("", "", "", "")
        if riders_here:
            rx1 = max(0, math.floor(min(box[0] for box, _ in riders_here)))
            ry1 = max(0, math.floor(min(box[1] for box, _ in riders_here)))
            rx2 = min(width, math.ceil(max(box[2] for box, _ in riders_here)))
            ry2 = min(height, math.ceil(max(box[3] for box, _ in riders_here)))
            rider_bounds = (rx1, ry1, rx2, ry2)
            joint_x1, joint_y1 = min(x1, rx1), min(y1, ry1)
            joint_x2, joint_y2 = max(x2, rx2), max(y2, ry2)
        pad_x = round((joint_x2 - joint_x1) * 0.05)
        pad_y = round((joint_y2 - joint_y1) * 0.05)
        cx1, cy1 = max(0, joint_x1 - pad_x), max(0, joint_y1 - pad_y)
        cx2, cy2 = min(width, joint_x2 + pad_x), min(height, joint_y2 + pad_y)
        vehicle = frame[y1:y2, x1:x2]
        gray = cv2.cvtColor(vehicle, cv2.COLOR_BGR2GRAY)
        sharpness = float(cv2.Laplacian(gray, cv2.CV_32F).var())
        touches_edge = x1 <= 1 or y1 <= 1 or x2 >= width - 1 or y2 >= height - 1
        score = float(confidence) * math.sqrt(box_width * box_height)
        score *= (0.75 + min(sharpness, 350) / 700) * (0.55 if touches_edge else 1)
        bucket = int(elapsed - track["first"])
        candidate_key = (label, bucket)
        previous = track["candidates"].get(candidate_key)
        if previous is not None and previous[0] >= score:
            continue

        ok, image = cv2.imencode(".jpg", frame[cy1:cy2, cx1:cx2], [cv2.IMWRITE_JPEG_QUALITY, 95])
        if not ok:
            raise RuntimeError(f"Could not encode crop for track {track_id}, frame {frame_index}")
        row = {
            "camera": args.camera, "track_id": track_id, "detection_class": label,
            "frame_index": frame_index, "elapsed_s": round(elapsed, 6),
            "estimated_recording_time": (
                (start_time + timedelta(seconds=elapsed)).isoformat(timespec="milliseconds")
                if start_time else ""
            ),
            "confidence": round(float(confidence), 5),
            "x1": x1, "y1": y1, "x2": x2, "y2": y2,
            "crop_x1": cx1, "crop_y1": cy1, "crop_x2": cx2, "crop_y2": cy2,
            "sharpness": round(sharpness, 2), "quality_score": round(score, 3),
            "rider_count": len(riders_here),
            "rider_confidence": round(max(conf for _, conf in riders_here), 5) if riders_here else "",
            **dict(zip(("rider_x1", "rider_y1", "rider_x2", "rider_y2"), rider_bounds, strict=True)),
        }
        track["candidates"][candidate_key] = (score, row, image.tobytes())


def export_tracks(args, tracks):
    crop_rows, track_rows = [], []
    for track_id, track in sorted(tracks.items()):
        label = track["votes"].most_common(1)[0][0]
        vote_share = track["votes"][label] / track["votes"].total()
        allowed = label != "truck" or (track["truck_observations"] >= TRUCK_MIN_OBSERVATIONS
                                       and vote_share >= TRUCK_MIN_VOTE_SHARE)
        eligible = [candidate for (kind, _), candidate in track["candidates"].items() if kind == label]
        candidates = select_crops(eligible, args.max_crops) if allowed else []
        export_status = ("exported" if candidates else "truck_filter" if not allowed
                         else "no_eligible_rider_crop" if label == "motorcycle" else "no_eligible_crop")
        best_crop = ""
        if candidates:
            folder = Path("Crops") / label / f"{args.camera}_track_{track_id:05d}"
            (args.output / folder).mkdir(parents=True)
            best = max(candidates, key=lambda candidate: candidate[0])
            for candidate in candidates:
                _, row, jpeg = candidate
                relative = folder / f"frame_{row['frame_index']:07d}.jpg"
                (args.output / relative).write_bytes(jpeg)
                row.update(path=relative.as_posix(), track_class=label)
                if candidate is best:
                    best_crop = row["path"]
                crop_rows.append(row)
        track_rows.append({
            "camera": args.camera, "track_id": track_id, "track_class": label,
            "first_s": round(track["first"], 6), "last_s": round(track["last"], 6),
            "tracked_observations": track["observations"],
            "eligible_observations": track["eligible"], "crop_count": len(candidates),
            "best_crop": best_crop,
            "class_votes": json.dumps({key: round(value, 3) for key, value in track["votes"].items()}),
            "export_status": export_status, "high_confidence_truck_observations": track["truck_observations"],
        })
    write_csv(args.output / "Data" / "crops.csv", CROP_FIELDS, crop_rows)
    write_csv(args.output / "Data" / "tracks.csv", TRACK_FIELDS, track_rows)
    return crop_rows, track_rows


def main():
    args = options()
    gpu = select_gpu(args.gpu)

    import av
    import cv2
    import torch
    import ultralytics
    from ultralytics import YOLO
    from ultralytics.trackers.byte_tracker import BYTETracker

    if not torch.cuda.is_available() or torch.cuda.device_count() != 1:
        raise RuntimeError("Could not isolate the selected GPU for CUDA inference")
    torch.empty(1, device="cuda:0").fill_(1)
    torch.cuda.synchronize()
    print(f"GPU {gpu['index']} | {gpu['name']} | {gpu['pci_bus_id']} | display {gpu['display_active']}", flush=True)
    args.output.mkdir(parents=True, exist_ok=False)
    for name in ("Data", "Crops", "Overview"):
        (args.output / name).mkdir()
    start_time = timestamp_from_name(args.source)
    start_wall = time.perf_counter()
    detector = YOLO(str(args.model))
    tracker = BYTETracker(SimpleNamespace(
        track_high_thresh=0.25, track_low_thresh=0.10, new_track_thresh=0.25,
        track_buffer=30, match_thresh=0.80, fuse_score=True,
    ), frame_rate=max(1, round(args.sample_fps)))
    pending, tracks = [], {}
    detection_counts = Counter()
    infer_time = 0.0
    sampled_frames = 0

    def process_batch():
        nonlocal infer_time, sampled_frames
        inference_start = time.perf_counter()
        results = detector.predict(
            [item[2] for item in pending], device=torch.device("cuda:0"), half=True, classes=[0, *VEHICLES],
            conf=0.10, imgsz=args.imgsz, verbose=False,
        )
        infer_time += time.perf_counter() - inference_start
        for (index, elapsed, frame), result in zip(pending, results, strict=True):
            boxes = result.boxes.cpu().numpy()
            people = boxes[boxes.cls == 0]
            vehicles = boxes[boxes.cls != 0]
            detection_counts.update(VEHICLES[int(category)] for category in vehicles.cls)
            riders = match_riders(vehicles, people)
            cars = vehicles.xyxy[(vehicles.cls == 2) & (vehicles.conf >= 0.32)]
            tracked = tracker.update(vehicles)
            record_observations(cv2, frame, tracks, tracked, vehicles.xyxy, riders, cars, args,
                                index, elapsed, start_time)
        sampled_frames += len(pending)
        pending.clear()

    decoded = 0
    last_elapsed = None
    next_sample = 0.0
    last_progress = -30.0
    with av.open(str(args.source)) as container:
        stream = container.streams.video[0]
        stream.thread_type = "AUTO"
        fps = float(stream.average_rate) if stream.average_rate else None
        duration = float(stream.duration * stream.time_base) if stream.duration is not None else None
        video = {
            "width": stream.width, "height": stream.height, "codec": stream.codec_context.name,
            "nominal_fps": fps, "stream_duration_s": duration,
            "declared_frame_count": stream.frames or None,
        }
        first_pts = None
        for index, frame in enumerate(container.decode(stream)):
            if frame.time is None and fps is None:
                raise RuntimeError(f"Missing frame timestamp and nominal FPS at frame {index}")
            if first_pts is None:
                first_pts = frame.time - index / fps if frame.time is not None and fps else frame.time
            elapsed = frame.time - first_pts if frame.time is not None else index / fps
            if args.stop_after is not None and elapsed >= args.stop_after:
                break
            decoded = index + 1
            last_elapsed = elapsed
            if elapsed + 0.000001 < next_sample:
                continue
            pending.append((index, elapsed, frame.to_ndarray(format="bgr24")))
            next_sample = (math.floor((elapsed + 0.000001) * args.sample_fps) + 1) / args.sample_fps
            if len(pending) >= args.batch:
                process_batch()
                if elapsed - last_progress >= 30:
                    wall = time.perf_counter() - start_wall
                    print(f"Video {elapsed:.1f}s | analyzed {sampled_frames} frames | "
                          f"{len(tracks)} track IDs | {wall:.1f}s wall time", flush=True)
                    last_progress = elapsed
        if pending:
            process_batch()
    if not decoded:
        raise RuntimeError("No video frames were decoded")

    crop_rows, track_rows = export_tracks(args, tracks)
    wall = time.perf_counter() - start_wall
    exported_tracks = [row for row in track_rows if row["crop_count"]]
    with args.model.open("rb") as model_file:
        model_hash = hashlib.file_digest(model_file, "sha256").hexdigest()
    summary = {
        "status": "complete",
        "scope": "limited duration" if args.stop_after else "full clip",
        "source": str(args.source), "camera": args.camera, "source_bytes": args.source.stat().st_size,
        "estimated_recording_start": start_time.isoformat() if start_time else None,
        "timestamp_basis": "Frame presentation time relative to first frame plus filename start time",
        "video": video, "gpu": gpu,
        "versions": {"torch": torch.__version__, "cuda": torch.version.cuda, "ultralytics": ultralytics.__version__,
                     "opencv": cv2.__version__, "pyav": av.__version__},
        "model": str(args.model), "model_sha256": model_hash, "tracker": "ByteTrack",
        "settings": {
            "sample_fps": args.sample_fps, "imgsz": args.imgsz, "batch": args.batch, "half": True,
            "detector_confidence": 0.10, "crop_confidence": 0.30, "min_box_px": [36, 28],
            "max_crops_per_track": args.max_crops, "stop_after_s": args.stop_after,
            "motorcycle_rider_confidence": RIDER_CONFIDENCE,
            "truck_crop_confidence": TRUCK_CONFIDENCE, "truck_min_observations": TRUCK_MIN_OBSERVATIONS,
            "truck_min_vote_share": TRUCK_MIN_VOTE_SHARE,
        },
        "decoded_frames": decoded, "sampled_frames": sampled_frames,
        "last_decoded_elapsed_s": round(last_elapsed, 6),
        "candidate_detections_by_class": dict(detection_counts),
        "all_tracker_ids": len(track_rows), "exported_tracks": len(exported_tracks),
        "exported_tracks_by_class": dict(Counter(row["track_class"] for row in exported_tracks)),
        "crops": len(crop_rows), "crops_by_class": dict(Counter(row["track_class"] for row in crop_rows)),
        "wall_s": round(wall, 2), "detector_call_s": round(infer_time, 2),
        "peak_torch_allocated_gpu_mib": round(torch.cuda.max_memory_allocated() / 2**20, 1),
    }
    with (args.output / "Data" / "summary.json").open("w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2)
    print(f"Complete | {decoded} decoded | {sampled_frames} analyzed | "
          f"{len(exported_tracks)} exported tracks | {len(crop_rows)} JPEGs | {wall:.1f}s", flush=True)


if __name__ == "__main__":
    main()




