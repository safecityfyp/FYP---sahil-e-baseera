"""Search the full field of view across A1 cameras, with optional local VLM review."""
import argparse
import csv
import hashlib
import json
import subprocess
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from extract_vehicles import select_gpu
from handoff_pilot import (A1, ROOT, Crop, ask_vlm, pair_sheet, pick_port,
                           representative_crops, server_command, wait_server)

DINO = ROOT / "runtime" / "dinov2"
WEIGHTS = ROOT / "models" / "DINOv2" / "dinov2_vits14_pretrain.pth"
CACHE = ROOT / "runtime" / "a1_full_view_embeddings.npz"
CLIP_CLOCK_OFFSETS = {
    "NVR_ch3_main_20261009170001_20261009180000": 4,
    "NVR_ch10_main_20261009170003_20261009180000": 4,
}


@dataclass
class Track:
    camera: str
    clip: str
    identifier: int
    start: float
    end: float
    crops: list


def read_tracks(exports):
    tracks = []
    missing = []
    signature = hashlib.sha256()
    revision = (DINO / "revision.txt").read_text().strip()
    signature.update(f"v1|{revision}|".encode())
    with WEIGHTS.open("rb") as checkpoint:
        signature.update(hashlib.file_digest(checkpoint, "sha256").digest())
    manifests = sorted({manifest.resolve() for root in exports for manifest in root.glob("*/Data/crops.csv")})
    for manifest in manifests:
        clip = manifest.parent.parent
        with manifest.open("rb") as handle:
            signature.update(clip.name.encode())
            signature.update(hashlib.file_digest(handle, "sha256").digest())
        summary = json.loads((manifest.parent / "summary.json").read_text(encoding="utf-8"))
        epoch = datetime.fromisoformat(summary["estimated_recording_start"]).timestamp()
        epoch += CLIP_CLOCK_OFFSETS.get(clip.name, 0)
        grouped = defaultdict(list)
        with manifest.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                if row["track_class"] == "car":
                    path = clip / row["path"]
                    if not path.is_file():
                        missing.append(str(path))
                        signature.update(("missing:" + str(path)).encode())
                        continue
                    crop = Crop(path, float(row["elapsed_s"]), (), float(row["quality_score"]))
                    grouped[int(row["track_id"])].append(crop)
        for number, crops in grouped.items():
            crops.sort(key=lambda item: item.elapsed)
            tracks.append(Track(summary["camera"], clip.name, number, epoch + crops[0].elapsed,
                                epoch + crops[-1].elapsed, crops))
    if not tracks or len({track.camera for track in tracks}) < 2:
        raise ValueError("Supply exports from at least two cameras")
    if len(by_track(tracks)) != len(tracks):
        raise ValueError("An export has a duplicate camera/clip/track identity")
    return tracks, signature.hexdigest(), missing


def pixels(crop):
    with Image.open(crop.path) as source:
        image = ImageOps.pad(source.convert("RGB"), (224, 224), Image.Resampling.BICUBIC,
                             color=(124, 116, 104))
        return np.asarray(image, dtype=np.uint8)


def build_index(tracks, signature, gpu):
    if CACHE.exists():
        with np.load(CACHE, allow_pickle=False) as cache:
            if cache["signature"].item() == signature and len(cache["features"]) == len(tracks):
                return cache["features"]
    gpu_info = select_gpu(gpu)
    import torch
    import torch.nn.functional as functional

    if not torch.cuda.is_available():
        raise RuntimeError("DINOv2 needs the selected CUDA GPU")
    revision = (DINO / "revision.txt").read_text().strip()
    model = torch.hub.load(str(DINO / f"dinov2-{revision}"), "dinov2_vits14",
                           source="local", pretrained=False)
    model.load_state_dict(torch.load(WEIGHTS, weights_only=True, map_location="cpu"), strict=True)
    model.eval().cuda().half()
    print(f"Embedding on GPU {gpu_info['index']} at {gpu_info['pci_bus_id']}", flush=True)
    items = [(index, crop) for index, track in enumerate(tracks)
             for crop in representative_crops(track.crops)]
    features = np.zeros((len(tracks), 384), dtype=np.float32)
    mean = torch.tensor([.485, .456, .406], device="cuda", dtype=torch.float16)[None, :, None, None]
    std = torch.tensor([.229, .224, .225], device="cuda", dtype=torch.float16)[None, :, None, None]
    batch_size = 96
    with ThreadPoolExecutor(max_workers=8) as pool, torch.inference_mode():
        for start in range(0, len(items), batch_size):
            batch = items[start:start + batch_size]
            frames = list(pool.map(pixels, (crop for _, crop in batch)))
            tensor = torch.from_numpy(np.stack(frames)).to("cuda", dtype=torch.float16)
            tensor = (tensor.permute(0, 3, 1, 2) / 255 - mean) / std
            vectors = functional.normalize(model(tensor).float()).cpu().numpy()
            np.add.at(features, [index for index, _ in batch], vectors)
            if start == 0 or start // batch_size % 30 == 0:
                print(f"Embedded {min(start + batch_size, len(items))}/{len(items)} crops", flush=True)
    features /= np.maximum(np.linalg.norm(features, axis=1, keepdims=True), 1e-8)
    staged = CACHE.with_suffix(".new.npz")
    np.savez(staged, signature=np.array(signature), features=features)
    staged.replace(CACHE)
    print(f"Indexed {len(tracks)} tracks from {len(items)} crops", flush=True)
    return features


def by_track(tracks):
    return {(track.camera, track.clip, track.identifier): index for index, track in enumerate(tracks)}


def reference_clip(tracks, camera, session):
    clips = sorted({track.clip for track in tracks if track.camera == camera})
    return clips[0 if session == "early" else 1]


def describe(track, score, query):
    return {"camera": track.camera, "clip": track.clip, "track": track.identifier,
            "gap_s": round(track.start - query.end, 2), "similarity": round(float(score), 5)}


def search(tracks, features, args, url):
    manifest = json.loads(args.cases.read_text(encoding="utf-8-sig"))
    lookup = by_track(tracks)
    cams = np.array([track.camera for track in tracks])
    starts = np.array([track.start for track in tracks])
    summaries = []
    evidence = args.output / "Evidence"
    evidence.mkdir()
    if args.query:
        camera, video, track = args.query
        query_id = (camera.upper(), Path(video).stem, int(track))
        if query_id not in lookup:
            raise ValueError(f"Car track not found: {query_id}")
        manifest = [{"name": "query", "query_id": query_id, "expected": []}]
    for case in manifest:
        if "query_id" in case:
            source_index = lookup[tuple(case["query_id"])]
            origin = tracks[source_index].camera
            references = case.get("reference_ids", [])
            expected = {lookup[tuple(key)] for key in references}
            target, target_clip = references[0][:2] if references else (None, None)
        elif not case["expected"]:
            continue
        else:
            origin = f'A1-CH{case["source"]}'
            target = f'A1-CH{13 - case["source"]}'
            clip = reference_clip(tracks, origin, case["session"])
            target_clip = reference_clip(tracks, target, case["session"])
            source_index = lookup[origin, clip, case["track"]]
            expected = {lookup[target, target_clip, track_id] for track_id in case["expected"]}
        query = tracks[source_index]
        possible = (cams != origin) & (starts >= query.end - 10) & (starts <= query.end + args.window)
        scores = features @ features[source_index]
        ids = np.flatnonzero(possible)
        ordered = ids[np.argsort(-scores[ids], kind="stable")]
        target_ordered = [idx for idx in ordered if cams[idx] == target]
        rank = next((rank for rank, idx in enumerate(ordered, 1) if idx in expected), None)
        target_rank = next((rank for rank, idx in enumerate(target_ordered, 1) if idx in expected), None)
        def shortlist(indices, group, review, limit=None):
            selected = []
            for number, idx in enumerate(indices[:limit or args.top_k], 1):
                detail = describe(tracks[idx], scores[idx], query)
                if review and number <= args.vlm_k:
                    sheet = pair_sheet(query.crops, tracks[idx].crops)
                    path = evidence / f'{case["name"]}_{group}_{number:02}.jpg'
                    sheet.save(path, quality=90)
                    detail.update(ask_vlm(url, sheet), evidence=path.relative_to(args.output).as_posix())
                selected.append(detail)
            return selected

        entry = {"case": case["name"], "query": describe(query, 1, query),
                 "candidate_count": len(ordered), "reference_camera": target,
                 "reference_clip": target_clip, "reference_tracks": case["expected"],
                 "all_camera_reference_rank": rank, "target_camera_reference_rank": target_rank,
                 "top_candidates": shortlist(ordered, "wide", not args.time_bands)}
        if args.time_bands:
            gaps = starts[ordered] - query.end
            groups = []
            for name, mask in [
                ("near", gaps <= 15),
                ("medium", (gaps > 15) & (gaps <= 120)),
                ("long", gaps > 120),
            ]:
                indices = ordered[mask]
                band_rank = next((i for i, idx in enumerate(indices, 1) if idx in expected), None)
                groups.append({"band": name, "candidate_count": len(indices),
                               "reference_rank": band_rank,
                               "candidates": shortlist(indices, name, True)})
            entry["time_bands"] = groups
        if args.per_camera_k:
            entry["per_camera"] = {
                camera: shortlist(ordered[cams[ordered] == camera], camera, not args.time_bands, args.per_camera_k)
                for camera in sorted(set(cams[ordered]))
            }
        summaries.append(entry)
        rank_note = f", reference rank {rank}, {target} rank {target_rank}" if target else ""
        print(f'{case["name"]}: {len(ordered)} candidates{rank_note}', flush=True)
    return summaries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--window", type=int, default=600)
    parser.add_argument("--time-bands", action="store_true",
                        help="Review short, medium and long gaps as separate candidate lists")
    parser.add_argument("--top-k", type=int, default=20)
    parser.add_argument("--vlm-k", type=int, default=3)
    parser.add_argument("--exports", type=Path, nargs="+", default=[A1],
                        help="NVR export directories containing per-video folders")
    parser.add_argument("--cases", type=Path, default=ROOT / "handoff_cases.json")
    parser.add_argument("--query", nargs=3, metavar=("CAMERA", "VIDEO", "TRACK"),
                        help="Search from a car track instead of replaying the A1 benchmark")
    parser.add_argument("--per-camera-k", type=int, default=0,
                        help="Also report a separate shortlist for every candidate camera")
    parser.add_argument("--gpu", type=int, default=1)
    parser.add_argument("--device", default="Vulkan2")
    args = parser.parse_args()
    if args.window < 1 or not 1 <= args.top_k or not 0 <= args.vlm_k <= args.top_k or args.per_camera_k < 0:
        parser.error("Use a positive window and shortlist, with VLM review no larger than the shortlist")
    tracks, signature, missing = read_tracks(args.exports)
    print(f'Read {len(tracks)} car tracks. Missing referenced JPEGs: {len(missing)}.', flush=True)
    features = build_index(tracks, signature, args.gpu)
    args.output.mkdir(parents=True)
    port = pick_port()
    url = f"http://127.0.0.1:{port}"
    log = args.output / "vlm.log"
    with log.open("w", encoding="utf-8") as handle:
        process = subprocess.Popen(server_command(port, args.device, 1024), stdout=handle,
                                   stderr=subprocess.STDOUT)
        try:
            wait_server(process, url, log)
            result = search(tracks, features, args, url)
        finally:
            process.terminate()
            process.wait(timeout=20)
    summary = {"car_tracks": len(tracks), "cameras": sorted({track.camera for track in tracks}),
               "clips": len({track.clip for track in tracks}), "search_seconds": [-10, args.window],
               "missing_referenced_jpegs": len(missing), "results": result}
    if missing:
        (args.output / "missing_crops.txt").write_text("\n".join(missing) + "\n", encoding="utf-8")
    (args.output / "results.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()

