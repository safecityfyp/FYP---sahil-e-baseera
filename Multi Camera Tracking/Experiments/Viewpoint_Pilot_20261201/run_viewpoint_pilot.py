"""Compare one versus two reviewed crops and generate local Qwen viewpoint suggestions."""
import argparse
from hashlib import file_digest, sha256
import json
from pathlib import Path
from statistics import mean, median
import subprocess
import sys
from time import perf_counter

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
EXPERIMENTS = HERE.parent
INDEPENDENT = PROJECT / "Handoff" / "A1_A4_Independent_Graph"
FROZEN = INDEPENDENT / "Frozen_Masked_Manifest.json"
LEDGER = INDEPENDENT / "Reviewed_identity_links.json"
VIEW_REVIEW_IDS = ("IG1-Q03", "IG2-Q05", "IG3-Q03", "IG3-Q05", "IG4-Q03")
MODEL = "siglip2-vehicle"

sys.path[:0] = [
    str(EXPERIMENTS / "A1_A4_Independent_Graph_20261130"),
    str(EXPERIMENTS / "Local_VLM_Triage_20261201"),
    str(PROJECT / ".ModelForRun"),
]
from benchmark_independent_graph import file_uri, summarize, write
from benchmark_vric import model_for
from extract_vehicles import select_gpu
from run import ask, pick_port, server_command, wait_server


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def inputs():
    plan = json.loads(FROZEN.read_text(encoding="utf-8"))
    ledger = json.loads(LEDGER.read_text(encoding="utf-8"))
    if digest(LEDGER) != plan["ledger_sha256"] or plan["queries"] != ledger["queries"]:
        raise ValueError("Reviewed labels differ from the frozen gallery")
    rows = {}
    for key, record in plan["inputs"].items():
        view = record["view"]
        photos = view["images"][:2]
        if not photos:
            raise ValueError(f"Missing reviewed crops for {key}")
        paths = [file_uri(image["path"]) for image in photos]
        if paths[0] != Path(record["source"]).resolve() or digest(paths[0]) != record["sha256"]:
            raise ValueError(f"Original crop differs from the frozen primary for {key}")
        rows[key] = {"view": view, "photos": photos, "paths": paths}
    return plan["queries"], rows


def encode_crops(rows):
    select_gpu(1)
    import torch

    paths = list(dict.fromkeys(path for row in rows.values() for path in row["paths"]))
    if len(paths) > 500:
        raise ValueError("Pilot crop budget exceeded")
    print(f"Encoding {len(paths)} original crops on GPU 1", flush=True)
    encode, weights, _ = model_for(MODEL)
    features = {}
    with torch.inference_mode():
        for start in range(0, len(paths), 16):
            batch = paths[start:start + 16]
            images = []
            for path in batch:
                with Image.open(path) as crop:
                    images.append(crop.convert("RGB"))
            values = np.asarray(encode(images), dtype=np.float32)
            lengths = np.linalg.norm(values, axis=1)
            if not np.isfinite(lengths).all() or np.any(lengths <= 0):
                raise ValueError("Invalid Occurra embeddings")
            features.update(zip(batch, values / lengths[:, None], strict=True))
    vectors = {key: np.stack([features[path] for path in row["paths"]]) for key, row in rows.items()}
    return vectors, len(paths), digest(weights)


def ranking(query, gallery):
    hits = sorted(gallery, key=lambda hit: (-hit["score"], hit["id"]))
    ranks = [rank for rank, hit in enumerate(hits, 1) if hit["match"]]
    return {
        "id": query["id"],
        "status": query["status"],
        "positive_ranks": ranks,
        "top_score": hits[0]["score"],
        "hits": hits,
        "ap": mean(i / rank for i, rank in enumerate(ranks, 1)) if ranks else None,
    }


def score(queries, rows):
    start = perf_counter()
    vectors, count, weights_hash = encode_crops(rows)
    rules = {"single_crop": [], "two_crop_max": [], "two_crop_mean_embedding": []}
    centroids = {}
    for key, matrix in vectors.items():
        centroid = matrix.mean(axis=0)
        centroids[key] = centroid / np.linalg.norm(centroid)
    positive_deltas = []
    for query in queries:
        q = query["id"]
        scored = {rule: [] for rule in rules}
        for g in query["retained_gallery_ids"]:
            match = g in query["verified_matches"]
            pair = vectors[q] @ vectors[g].T
            highest_pair = tuple(map(int, np.unravel_index(pair.argmax(), pair.shape)))
            scores = {
                "single_crop": float(pair[0, 0]),
                "two_crop_max": float(pair[highest_pair]),
                "two_crop_mean_embedding": float(centroids[q] @ centroids[g]),
            }
            for rule, value in scores.items():
                scored[rule].append({"id": g, "match": match, "score": value})
            if match:
                positive_deltas.append({"query": q, "candidate": g, "scores": scores,
                                        "max_pair_display_positions": [i + 1 for i in highest_pair]})
        for rule in rules:
            rules[rule].append(ranking(query, scored[rule]))
    metrics = {}
    for rule, ranks in rules.items():
        stats = summarize(ranks)
        best = max(
            (r["correct_rank1_accepts"] for r in stats["threshold_curve"]
             if r["no_match_false_accepts"] == r["wrong_rank1_accepts"] == 0),
            default=0,
        )
        stats["retrospective_correct_accepts_at_zero_errors"] = best
        metrics[rule] = stats
        print(rule, "rank1", stats["rank_1"], "rank3", stats["rank_3"],
              "mAP", round(stats["mAP"], 4), "accepted", best, flush=True)
    write(HERE / "Results.json", {
        "status": "development_pilot_original_crops",
        "scope": "Previously labeled independent A1-A4 galleries. The same original crops and retained tracks are used across scoring rules. Plates may be visible, and previously fixed masked-image cutoffs are inapplicable.",
        "reviewed_input_sha256": digest(FROZEN), "identity_ledger_sha256": digest(LEDGER),
        "input_images": count, "tracks_with_two_crops": sum(len(row["paths"]) == 2 for row in rows.values()),
        "track_count": len(rows), "gallery_pairs": sum(len(q["retained_gallery_ids"]) for q in queries),
        "checkpoint_sha256": weights_hash, "model": MODEL, "wall_seconds": round(perf_counter() - start, 3),
        "metrics": metrics, "verified_positive_comparisons": positive_deltas, "rankings": rules,
    })


def suggest_views(queries, rows):
    chosen = {q["id"]: q for q in queries if q["id"] in VIEW_REVIEW_IDS}
    if len(chosen) != len(VIEW_REVIEW_IDS):
        raise ValueError("Expected previously reviewed reference cases are missing")
    cases = []
    durations = []
    port = pick_port()
    url = f"http://127.0.0.1:{port}"
    command = server_command(port, "Vulkan2", 1024)
    command[command.index("--mmproj-device") + 1] = "none"
    command.extend(["--no-mmproj-offload", "--no-warmup"])
    log = HERE / "viewpoint_server.log"
    with log.open("wb") as output:
        proc = subprocess.Popen(command, cwd=Path(command[0]).parent, stdout=output, stderr=subprocess.STDOUT,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            wait_server(proc, url, log)
            for query_id in VIEW_REVIEW_IDS:
                query = chosen[query_id]
                targets = [(query_id, "Query"), *((s, "Verified match") for s in query["verified_matches"])]
                tracks = []
                for key, role in targets:
                    row = rows[key]
                    view = row["view"]
                    images = []
                    for photo, path in zip(row["photos"], row["paths"], strict=True):
                        observed, seconds = ask(url, [path])
                        if observed["view"] not in {"front", "rear", "side", "uncertain"}:
                            raise ValueError(f"Unexpected VLM viewpoint for {key}")
                        images.append({**photo, "suggested_view": observed["view"], "crop_sha256": digest(path)})
                        durations.append(seconds)
                    tracks.append({
                        "entry": key, "role": role, "camera": view["camera"],
                        "clip": view["clip"], "track": view["track"], "images": images,
                    })
                cases.append({"query": query_id, "tracks": tracks})
                print(query_id, [(t["entry"], [v["suggested_view"] for v in t["images"]]) for t in tracks], flush=True)
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)
    results = {
        "model": "Qwen3-VL-2B-Instruct Q8_0",
        "scope": "Suggested views on selected human-reviewed matches. View suggestions await confirmation.",
        "reviewed_input_sha256": digest(FROZEN),
        "crop_count": len(durations), "median_seconds_per_crop": median(durations), "cases": cases,
    }
    write(HERE / "Viewpoint_Suggestions.json", results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=["score", "views"])
    task = parser.parse_args().task
    queries, rows = inputs()
    {"score": score, "views": suggest_views}[task](queries, rows)


if __name__ == "__main__":
    main()
