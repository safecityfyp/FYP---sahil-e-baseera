"""Index saved car tracks with the frozen Occurra NaFlex ONNX encoder."""

import argparse
from collections import Counter, defaultdict
from csv import DictReader
from datetime import datetime
import json
from math import sqrt
from pathlib import Path
from statistics import median
import sys
from time import perf_counter

import numpy as np
from PIL import Image
import polars as pl

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0, str(PROJECT / ".ModelForRun"))
from benchmark_vric import MODELS, sha256, siglip_inputs

RECORDERS = ("A1", "A2", "A3", "A4", "C2", "C3")
ALL_RECORDERS = tuple(f"{group}{number}" for group in "ABC" for number in range(1, 5))
EPOCH = datetime(1970, 1, 1)
WEIGHTS = MODELS / "vehicle_reid_siglip2_naflex_512d.onnx"
EXPECTED_WEIGHTS = "1e8b7ec49712559f6fb9496fd09aaede0607f83936db2c781a98e5f6e6dd630c"
DIMENSIONS = 512
CHUNK_TRACKS = 1024
PLAN = HERE / "tracks.parquet"
WORK = HERE / "Work"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temp.replace(path)


def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(DictReader(stream))


def crop_meta(row, output):
    width = int(row["crop_x2"]) - int(row["crop_x1"])
    height = int(row["crop_y2"]) - int(row["crop_y1"])
    sharpness = float(row["sharpness"])
    image = output / row["path"]
    if min(width, height) <= 0 or sharpness < 0:
        raise ValueError(f"Invalid saved crop {image}")
    return {
        "path": image.relative_to(PROJECT).as_posix(),
        "frame": int(row["frame_index"]),
        "stamp": row["estimated_recording_time"],
        "width": width,
        "height": height,
        "laplacian_variance": sharpness,
        "selection_score": sharpness * sqrt(width * height),
    }


def plan(recorders=RECORDERS):
    if PLAN.exists():
        raise FileExistsError(f"Index plan already exists at {PLAN}")
    inventory = [row for row in read_rows(PROJECT / "CropBatchStatus.csv") if row["nvr"] in recorders]
    assert {r["nvr"] for r in inventory} == set(recorders)
    assert len({r["source"] for r in inventory}) == len(inventory)
    assert all(row["status"] == "complete" for row in inventory)
    totals = {name: Counter() for name in recorders}
    indexed = []
    dropped = []
    missing = []

    for clip in inventory:
        nvr, camera, output = clip["nvr"], clip["camera"], Path(clip["output"])
        stem = Path(clip["source"]).stem
        summary = read_json(output / "Data/summary.json")
        assert summary["camera"] == camera and Path(summary["source"]) == Path(clip["source"])
        assert summary["status"] == "complete" and summary["scope"] == "full clip"
        totals[nvr]["recordings"] += 1
        crops = defaultdict(list)
        for row in read_rows(output / "Data/crops.csv"):
            if row["track_class"] == "car":
                assert row["camera"] == camera
                crops[int(row["track_id"])].append(row)
        for track in read_rows(output / "Data/tracks.csv"):
            if track["track_class"] != "car":
                continue
            assert track["camera"] == camera
            track_id = int(track["track_id"])
            listed = crops.pop(track_id, [])
            assert len(listed) == int(track["crop_count"]), (camera, stem, track_id, len(listed))
            saved = []
            for row in listed:
                if (output / row["path"]).is_file():
                    saved.append(row)
                else:
                    missing.append((camera, stem, track_id, row["path"]))
                    totals[nvr]["missing_listed_crops"] += 1
            count = len(saved)
            totals[nvr]["car_tracks"] += 1
            if count < 2:
                totals[nvr][f"dropped_{count}_crops"] += 1
                dropped.append([camera, stem, track_id, count, len(listed)])
                continue
            views = [crop_meta(row, output) for row in saved]
            qualifying = [view for view in views if view["width"] >= 80 and view["height"] >= 50]
            if qualifying:
                selected = sorted(qualifying, key=lambda v: (-v["selection_score"], v["frame"]))[:2]
                rule = "top_two" if len(selected) == 2 else "one_qualified"
            else:
                selected = [max(views, key=lambda v: (v["width"] * v["height"], v["selection_score"], -v["frame"]))]
                rule = "largest_fallback"
            totals[nvr]["indexed"] += 1
            totals[nvr][rule] += 1
            totals[nvr]["encoded_crops"] += len(selected)
            seconds = median((datetime.fromisoformat(v["stamp"]) - EPOCH).total_seconds() for v in views)
            indexed.append({
                "nvr": nvr, "camera": camera, "clip_stem": stem, "track_id": track_id,
                "source_mp4": clip["source"], "time_seconds": seconds, "saved_crop_count": count,
                "size_qualified_count": len(qualifying), "selection_rule": rule, "selected_crops": selected,
            })
        assert not crops, (camera, stem, list(crops)[:10])

    indexed.sort(key=lambda r: (r["camera"], r["clip_stem"], r["track_id"]))
    all_keys = [(r["camera"], r["clip_stem"], r["track_id"]) for r in indexed]
    assert len(set(all_keys)) == len(all_keys)
    table = pl.DataFrame(indexed, infer_schema_length=None).with_row_index("embedding_row")
    temp = PLAN.with_suffix(".tmp")
    table.write_parquet(temp)
    temp.replace(PLAN)
    write_json(HERE / "Selection_Audit.json", {
        "inventory_sha256": sha256(PROJECT / "CropBatchStatus.csv"),
        "recorders": {nvr: dict(totals[nvr]) for nvr in recorders},
        "total": dict(sum(totals.values(), Counter())),
        "dropped_track_columns": ["camera", "clip_stem", "track_id", "available_crops", "manifest_crops"],
        "dropped_tracks": dropped,
        "missing_crop_columns": ["camera", "clip_stem", "track_id", "clip_relative_path"],
        "missing_listed_crops": missing,
        "plan_sha256": sha256(PLAN),
        "time_basis": "Median filename-plus-PTS timestamp across all saved crops in the track, before clock correction.",
        "size_basis": "Native saved JPEG coordinates, including export padding.",
    })
    print(json.dumps(dict(sum(totals.values(), Counter()))), flush=True)


def normalized(vectors):
    lengths = np.linalg.norm(vectors, axis=-1, keepdims=True)
    if not np.isfinite(lengths).all() or (lengths <= 0).any():
        raise ValueError("Invalid embedding norms")
    return vectors / lengths


def encode_chunk(rows, session, batch_size):
    crop_lists = [row["selected_crops"] for row in rows]
    paths = [PROJECT / view["path"] for views in crop_lists for view in views]
    results = []
    for first in range(0, len(paths), batch_size):
        rgb = []
        for path in paths[first:first + batch_size]:
            with Image.open(path) as image:
                rgb.append(image.convert("RGB"))
        values = session.run(None, siglip_inputs(rgb))[0].astype(np.float32, copy=False)
        if values.shape != (len(rgb), DIMENSIONS):
            raise ValueError(f"Unexpected Occurra output shape {values.shape}")
        results.append(normalized(values))
    crop_vectors = np.concatenate(results)
    offsets = np.cumsum([0] + [len(views) for views in crop_lists])
    track_vectors = np.stack([crop_vectors[a:b].mean(axis=0) for a, b in zip(offsets[:-1], offsets[1:])])
    return normalized(track_vectors), len(paths)


def chunk_path(chunk):
    return WORK / f"chunk_{chunk:04d}.npy"


def check_vectors(vectors, rows):
    return vectors.shape == (rows, DIMENSIONS) and vectors.dtype == np.float32 and np.allclose(
        np.linalg.norm(vectors, axis=1), 1, rtol=0, atol=1e-5
    )


def encode(gpu_index, worker, workers, batch):
    from extract_vehicles import select_gpu
    gpu = select_gpu(gpu_index)
    import torch
    import onnxruntime as ort

    audit = read_json(HERE / "Selection_Audit.json")
    if sha256(PLAN) != audit["plan_sha256"] or sha256(WEIGHTS) != EXPECTED_WEIGHTS:
        raise ValueError("Track plan or model checkpoint differs from its recorded hash")
    table = pl.read_parquet(PLAN, columns=["selected_crops"])
    WORK.mkdir(exist_ok=True)
    ort.preload_dlls()
    session = ort.InferenceSession(str(WEIGHTS), providers=["CUDAExecutionProvider", "CPUExecutionProvider"])
    if session.get_providers()[0] != "CUDAExecutionProvider":
        raise RuntimeError("Occurra CUDA provider unavailable")
    started = perf_counter()
    seconds = 0.0
    crop_count = 0
    chunks = range(worker, (table.height + CHUNK_TRACKS - 1) // CHUNK_TRACKS, workers)
    print(f"GPU {gpu_index}: {len(chunks)} chunks, batch {batch}", flush=True)
    for i, chunk in enumerate(chunks, 1):
        rows = table.slice(chunk * CHUNK_TRACKS, CHUNK_TRACKS).to_dicts()
        path = chunk_path(chunk)
        if path.is_file() and check_vectors(np.load(path, allow_pickle=False), len(rows)):
            print(f"GPU {gpu_index}: {i}/{len(chunks)} reused chunk {chunk}", flush=True)
            continue
        tick = perf_counter()
        pooled, crops = encode_chunk(rows, session, batch)
        temp = path.with_suffix(".tmp")
        with temp.open("wb") as handle:
            np.save(handle, pooled, allow_pickle=False)
        temp.replace(path)
        crop_count += crops
        seconds += perf_counter() - tick
        print(f"GPU {gpu_index}: {i}/{len(chunks)} chunk {chunk}, {crops} crops, "
              f"{round(perf_counter()-started, 1)}s elapsed", flush=True)
    write_json(WORK / f"worker_{worker}.json", {
        "gpu": gpu, "batch": batch, "crop_count_this_run": crop_count,
        "encoding_seconds_this_run": round(seconds, 2), "wall_seconds": round(perf_counter()-started, 2),
        "torch": torch.__version__, "onnxruntime": ort.__version__,
    })


def finalize():
    audit = read_json(HERE / "Selection_Audit.json")
    assert sha256(PLAN) == audit["plan_sha256"]
    height = audit["total"]["indexed"]
    array = np.empty((height, DIMENSIONS), dtype=np.float32)
    for chunk, start in enumerate(range(0, height, CHUNK_TRACKS)):
        end = min(start + CHUNK_TRACKS, height)
        vectors = np.load(chunk_path(chunk), allow_pickle=False)
        assert check_vectors(vectors, end - start), chunk
        array[start:end] = vectors
    output = HERE / "embeddings.npy"
    temp = output.with_suffix(".tmp")
    with temp.open("wb") as handle:
        np.save(handle, array, allow_pickle=False)
    temp.replace(output)
    assert check_vectors(np.load(output, allow_pickle=False, mmap_mode="r"), height)
    write_json(HERE / "Index_Manifest.json", {
        "track_index": PLAN.name, "embedding_index": output.name, "row_count": height,
        "shape": list(array.shape), "dtype": str(array.dtype), "track_sha256": sha256(PLAN),
        "embeddings_sha256": sha256(output), "weights": str(WEIGHTS),
        "weights_sha256": EXPECTED_WEIGHTS,
        "model": "Frozen Occurra SigLIP2 NaFlex 512d ONNX, existing bilinear NaFlex preprocessing",
        "pooling": "L2 normalize each crop, average selected crop vectors, L2 normalize track vector",
        "coverage": list(audit["recorders"]), "selection_audit": "Selection_Audit.json",
        "workers": [read_json(path) for path in sorted(WORK.glob("worker_*.json"))],
    })
    print(f"Verified reusable index with shape {array.shape}", flush=True)


def main():
    global HERE, PLAN, WORK
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=HERE)
    commands = parser.add_subparsers(dest="command", required=True)
    planner = commands.add_parser("plan")
    planner.add_argument("--recorders", nargs="+", choices=ALL_RECORDERS, default=RECORDERS)
    commands.add_parser("finalize")
    worker = commands.add_parser("encode")
    worker.add_argument("--gpu", type=int, required=True)
    worker.add_argument("--worker", type=int, required=True)
    worker.add_argument("--workers", type=int, default=2)
    worker.add_argument("--batch", type=int, default=32)
    args = parser.parse_args()
    HERE = args.output.resolve()
    HERE.mkdir(parents=True, exist_ok=True)
    PLAN = HERE / "tracks.parquet"
    WORK = HERE / "Work"
    if args.command == "plan":
        plan(args.recorders)
    elif args.command == "encode":
        encode(args.gpu, args.worker, args.workers, args.batch)
    else:
        finalize()


if __name__ == "__main__":
    main()
