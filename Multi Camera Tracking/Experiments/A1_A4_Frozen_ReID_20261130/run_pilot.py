"""Score the frozen A1–A4 development shortlists on one verified crop per track."""

import argparse
import gc
import json
import sys
import time
from itertools import combinations
from pathlib import Path
from statistics import mean

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0, str(PROJECT / ".ModelForRun"))
from benchmark_a1_pairs import ENCODERS, fastreid
from benchmark_vric import model_for, sha256
from extract_vehicles import select_gpu

MANIFEST = PROJECT / "Handoff" / "A1_A4_ReID_Gallery_Pilot" / "Frozen_Pilot_Manifest.json"
PRIMARY = "masked"
VARIANT = "motorcycle-box"
ENSEMBLE = "clip-fast-ensemble"


def load_pilot():
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if manifest["stage"] != "frozen_development_pilot":
        raise ValueError("Expected a frozen development gallery")

    cases = []
    images = {}

    def add_tracks(label, view):
        data = view["appearance_input"]
        variants = {PRIMARY: data}
        if view["kind"] == "motorcycle":
            variants[VARIANT] = data["motorcycle_detection_box"]
        for variant, item in variants.items():
            key = (variant, label)
            path = (MANIFEST.parent / item["path"]).resolve(strict=True)
            if key in images or sha256(path) != item["sha256"]:
                raise ValueError(f"Duplicate or modified crop {key}: {path}")
            images[key] = path

    for case in manifest["cases"]:
        query = case["id"]
        add_tracks(query, case["query"])
        gallery = {}
        for candidate in case["gallery"]:
            if candidate["excluded_reason"]:
                continue
            if candidate["sighting"]["camera"] == case["query"]["camera"]:
                raise ValueError(f"Same-camera entry {candidate['id']}")
            add_tracks(candidate["id"], candidate["sighting"])
            gallery[candidate["id"]] = candidate["decision"]
        if set(gallery.values()) != {"same", "different"}:
            raise ValueError(f"Incomplete judgments for {query}")
        cases.append((query, case["vehicle_class"], gallery))

    counts = manifest["counts"]
    if (len(cases), len(images)) != (counts["queries"], counts["appearance_images"] + counts["motorcycle_detection_box_images"]):
        raise ValueError("Frozen input counts disagree with manifest")
    return cases, images


def encode_model(name, images, batch_size, torch):
    started = time.perf_counter()
    encode, weights, description = fastreid() if name == "fastreid" else model_for(name)
    torch.cuda.synchronize()
    load_s = time.perf_counter() - started
    vectors = {}
    started = time.perf_counter()
    with torch.inference_mode():
        for start in range(0, len(images), batch_size):
            batch = list(images.items())[start:start + batch_size]
            rgb = []
            for _, path in batch:
                with Image.open(path) as source:
                    rgb.append(source.convert("RGB"))
            result = encode(rgb)
            if isinstance(result, torch.Tensor):
                result = result.float().cpu().numpy()
            if result.ndim != 2 or len(result) != len(batch) or not np.isfinite(result).all():
                raise ValueError(f"Invalid embeddings from {name}: {result.shape}")
            norms = np.linalg.norm(result, axis=1, keepdims=True)
            if not np.isfinite(norms).all() or np.any(norms <= 0):
                raise ValueError(f"Invalid embedding norms from {name}")
            vectors.update(zip((key for key, _ in batch), result / norms, strict=True))
    torch.cuda.synchronize()
    seconds = time.perf_counter() - started
    return vectors, {
        "weights_path": str(weights),
        "weights_sha256": sha256(weights),
        "configuration": description,
        "embedding_dimensions": result.shape[1],
        "model_load_seconds": load_s,
        "cold_batch_seconds_including_decode": seconds,
        "images": len(vectors),
    }


def score_cases(cases, cosine, variant):
    results = []
    for query, vehicle_class, judgments in cases:
        if variant == VARIANT and vehicle_class != "motorcycle":
            continue
        scores = {candidate: cosine(variant, query, candidate) for candidate in judgments}
        ranked = sorted(scores, key=lambda candidate: (-scores[candidate], candidate))
        positive_ranks = [rank for rank, candidate in enumerate(ranked, 1) if judgments[candidate] == "same"]
        results.append({
            "query": query,
            "vehicle_class": vehicle_class,
            "rank_1": positive_ranks[0] == 1,
            "positive_ranks": positive_ranks,
            "average_precision": mean(hit / rank for hit, rank in enumerate(positive_ranks, 1)),
            "ranking": [
                {"rank": rank, "candidate": candidate, "cosine": scores[candidate], "decision": judgments[candidate]}
                for rank, candidate in enumerate(ranked, 1)
            ],
        })
    return results


def summarize(rows):
    def random_ap(row):
        positions = range(1, len(row["ranking"]) + 1)
        draws = combinations(positions, len(row["positive_ranks"]))
        return mean(mean(hit / rank for hit, rank in enumerate(draw, 1)) for draw in draws)

    return {
        "queries": len(rows),
        "rank_1_hits": sum(row["rank_1"] for row in rows),
        "rank_1": mean(row["rank_1"] for row in rows),
        "mAP": mean(row["average_precision"] for row in rows),
        "random_rank_1": mean(len(row["positive_ranks"]) / len(row["ranking"]) for row in rows),
        "random_mAP": mean(random_ap(row) for row in rows),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gpu", type=int, default=1)
    parser.add_argument("--batch", type=int, default=8)
    parser.add_argument("--output", type=Path, default=HERE / "rankings.json")
    args = parser.parse_args()
    if args.batch < 1:
        parser.error("--batch must be positive")

    cases, images = load_pilot()
    gpu = select_gpu(args.gpu)
    import onnxruntime as ort
    import torch

    print(f"{len(cases)} queries, {len(images)} images including the bike variant on GPU {gpu['index']}", flush=True)
    configurations, embedding_bank = {}, {}
    for name in ENCODERS:
        embedding_bank[name], configurations[name] = encode_model(name, images, args.batch, torch)
        print(f"Finished {name}: {configurations[name]['cold_batch_seconds_including_decode']:.2f} s encoding", flush=True)
        gc.collect()
        torch.cuda.empty_cache()

    fast_weight = 0.7
    configurations[ENSEMBLE] = {
        "component_configurations": ["clip-reid", "fastreid"],
        "clip_vector_multiplier": 1,
        "fastreid_vector_multiplier": fast_weight,
        "score": "(CLIP + 0.49 * FastReID) / 1.49",
    }

    def cosines_for(name):
        def score(variant, query, candidate):
            vectors = embedding_bank[name]
            return float(vectors[(variant, query)] @ vectors[(variant, candidate)])
        return score

    def ensemble_score(variant, query, candidate):
        clip_score = cosines_for("clip-reid")(variant, query, candidate)
        fast_score = cosines_for("fastreid")(variant, query, candidate)
        return (clip_score + fast_weight**2 * fast_score) / (1 + fast_weight**2)

    configurations_scored = {name: cosines_for(name) for name in ENCODERS}
    configurations_scored[ENSEMBLE] = ensemble_score
    evaluations = {}
    for name, cosine in configurations_scored.items():
        primary = score_cases(cases, cosine, PRIMARY)
        alternative = score_cases(cases, cosine, VARIANT)
        evaluations[name] = {
            "summary": {
                "all": summarize(primary),
                "car": summarize([row for row in primary if row["vehicle_class"] == "car"]),
                "motorcycle": summarize([row for row in primary if row["vehicle_class"] == "motorcycle"]),
                "motorcycle-box": summarize(alternative),
            },
            "masked_rankings": primary,
            "motorcycle_box_rankings": alternative,
        }

    output = {
        "scope": "Development retrieval over each query's explicitly reviewed shortlist",
        "manifest_path": str(MANIFEST),
        "manifest_sha256": sha256(MANIFEST),
        "batch_size": args.batch,
        "gpu": gpu,
        "pytorch": torch.__version__,
        "onnxruntime": ort.__version__,
        "ranking": "Cosine of unit embeddings, with candidate ID as deterministic tie-break",
        "configurations": configurations,
        "evaluations": evaluations,
    }
    temporary = args.output.with_suffix(".tmp")
    temporary.write_text(json.dumps(output, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(args.output)


if __name__ == "__main__":
    main()
