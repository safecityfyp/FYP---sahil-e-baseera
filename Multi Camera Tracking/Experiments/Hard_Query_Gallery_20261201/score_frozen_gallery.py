"""Compare frozen checkpoints using the returned gallery and independent development cutoffs."""
import json
import math
from pathlib import Path
from statistics import mean
import sys
from types import SimpleNamespace

import numpy as np

from ingest_gallery import HERE, LEDGER, PUBLISHED, OUTPUT, digest, load, path_from_uri, write

PROJECT = HERE.parents[1]
sys.path.insert(0, str(PROJECT / ".ModelForRun"))
from benchmark_a1_pairs import embeddings
from extract_vehicles import select_gpu

FROZEN = HERE / "Frozen_Reviewed_Gallery.json"
DEVELOPMENT = HERE.parent / "Angle_Diversity_20261201"
EARLIER = PROJECT / "Handoff" / "A1_A4_Independent_Graph" / "Frozen_Masked_Manifest.json"
MODES = ("one_crop", "similar_angle_average", "different_angle_average", "different_angle_separate")
MODELS = ("siglip2-vehicle", "clip-reid")
# Frames were selected by visual inspection before running either encoder on this gallery.
# Each entry contains the anchor category, the similar frame, and the different frame/category.
ALTERNATES = {
    "HQ1-Q01": ("front_side", 34422, 34342, "front_only"),
    "HQ1-Q02": ("front_side", 66511, 66411, "front_only"),
    "HQ2-Q02": ("rear_side", 12976, 13016, "rear_only"),
    "HQ2-Q03": ("side_only", 58752, 58796, "rear_side"),
    "HQ3-Q01": ("side_only", 11330, 11470, "rear_side"),
    "HQ3-Q02": ("front_side", 28695, 28615, "front_only"),
    "HQ3-Q03": ("side_only", 82320, 82430, "rear_side"),
    "HQ4-Q02": ("front_side", 28657, 28637, "front_only"),
}


def frozen_review():
    ledger, manifest = load(LEDGER), load(PUBLISHED)
    if digest(PUBLISHED) != ledger["review_sha256"]:
        raise ValueError("Published gallery changed after the review")
    staged = load(HERE / "Query_Crop_Index.json")
    views = {v["id"]: v for c in manifest["cohorts"] for q in c["queries"] for v in (q, *q["gallery"])}
    queries, paths = [], {}
    for result in ledger["queries"]:
        if not result["usable_for_reviewed_gallery"]:
            continue
        key = result["id"]
        entries = [key, *result["retained_gallery_ids"]]
        for item in entries:
            paths[item] = path_from_uri(views[item]["images"][0]["path"])
        query = {
            "id": key, "status": result["submitted_decision"], "cohort": result["cohort"],
            "gallery": entries[1:], "matches": [m["id"] for m in result["verified_matches"]],
        }
        if key in ALTERNATES:
            base_view, same, different, different_view = ALTERNATES[key]
            options = {r["frame"]: Path(r["path"]) for r in staged[key]["crops"]}
            primary_frame = views[key]["images"][0]["frame"]
            assert len({primary_frame, same, different}) == 3
            paths[key + "-same"], paths[key + "-different"] = options[same], options[different]
            if len({paths[name].parent for name in (key, key+"-same", key+"-different")}) != 1:
                raise ValueError(f"Alternate outside the verified query track: {key}")
            query["view_selection"] = {
                "anchor": {"frame": primary_frame, "view": base_view},
                "similar": {"frame": same, "view": base_view},
                "different": {"frame": different, "view": different_view},
            }
        queries.append(query)
    frozen = {
        "scope": "Fixed manually reviewed shortlists. Track keys are fresh. A complete training/evaluation physical-identity audit remains open.",
        "ledger_sha256": digest(LEDGER), "source_review_sha256": digest(PUBLISHED),
        "queries": queries,
        "paths": {key: {"path": str(path), "sha256": digest(path)} for key, path in paths.items()},
        "identity_audit": {
            "prior_track_keys_checked": ledger["prior_track_keys_checked"],
            "prior_positive_anchors_screened_visually": 21,
            "closer_check": "HQ4-Q01 versus MR3-Q02. The white mirrors on HQ4-Q01 and black mirrors on MR3-Q02 support distinct vehicles.",
            "training_split_status": "Reserve all gallery identities until training-split audit.",
        },
    }
    if FROZEN.exists() and load(FROZEN) != frozen:
        raise ValueError("Frozen gallery differs from the existing record")
    if not FROZEN.exists():
        write(FROZEN, frozen)
    return frozen


def calibration_inputs():
    frozen = load(EARLIER)
    chosen = load(DEVELOPMENT / "Original_Crop_Results.json")
    if chosen["frozen_gallery_sha256"] != digest(EARLIER):
        raise ValueError("Development split changed")
    queries = [
        {"id": q["id"], "status": q["status"], "gallery": q["retained_gallery_ids"],
         "matches": q["verified_matches"]}
        for q in chosen["queries"]
    ]
    paths = {}
    for q in queries:
        for key in [q["id"], *q["gallery"]]:
            entry = frozen["inputs"][key]
            path = Path(entry["source"])
            if digest(path) != entry["sha256"]:
                raise ValueError(f"Development crop changed: {key}")
            paths[key] = path
    alternate = DEVELOPMENT / "Alternate_Crops.json"
    if chosen["alternate_index_sha256"] != digest(alternate):
        raise ValueError("Development alternate index changed")
    for key, row in load(alternate).items():
        path = Path(row["path"])
        if digest(path) != row["sha256"]:
            raise ValueError(f"Development alternate changed: {key}")
        paths[key] = path
    return queries, paths


def unit_mean(a, b):
    out = a + b
    return out / np.linalg.norm(out)


def case_scores(q, vectors, scope, mode):
    key = q["id"]
    anchor = vectors[(scope, key)]
    if mode == "similar_angle_average":
        primary = unit_mean(anchor, vectors[(scope, key + "-same")])
    elif mode == "different_angle_average":
        primary = unit_mean(anchor, vectors[(scope, key + "-different")])
    else:
        primary = anchor
    hits = []
    for g in q["gallery"]:
        candidate = vectors[(scope, g)]
        value = float(primary @ candidate)
        if mode == "different_angle_separate":
            value = max(value, float(vectors[(scope, key + "-different")] @ candidate))
        hits.append({"id": g, "score": value, "match": g in q["matches"]})
    hits.sort(key=lambda hit: (-hit["score"], hit["id"]))
    ranks = [i for i, hit in enumerate(hits, 1) if hit["match"]]
    return {"id": key, "status": q["status"], "hits": hits, "positive_ranks": ranks}


def summarize(rows, cutoff):
    matches = [r for r in rows if r["status"] == "match"]
    absent = [r for r in rows if r["status"] == "no_match"]
    accepted = lambda r: r["hits"][0]["score"] >= cutoff
    aps = [mean(i / rank for i, rank in enumerate(r["positive_ranks"], 1)) for r in matches]
    return {
        "match_queries": len(matches), "no_match_queries": len(absent),
        "rank_1": sum(r["positive_ranks"][0] == 1 for r in matches),
        "mAP": mean(aps),
        "correct_accepts": sum(accepted(r) and r["hits"][0]["match"] for r in matches),
        "wrong_identity_accepts": sum(accepted(r) and not r["hits"][0]["match"] for r in matches),
        "no_match_false_accepts": sum(accepted(r) for r in absent),
        "cutoff": cutoff,
    }


def main():
    frozen = frozen_review()
    development, prior_paths = calibration_inputs()
    test = frozen["queries"]
    supported = [q for q in test if "view_selection" in q]
    test_paths = {key: Path(value["path"]) for key, value in frozen["paths"].items()}
    assert not set(prior_paths.values()) & set(test_paths.values())
    gpu = select_gpu(1)
    all_paths = {(split, key): path for split, batch in (("development", prior_paths), ("test", test_paths))
                 for key, path in batch.items()}
    inputs = [(key, SimpleNamespace(path=path, quality=1)) for key, path in all_paths.items()]
    results, models = {}, {}
    for model in MODELS:
        vectors, meta = embeddings(model, inputs, 16)
        models[model] = meta
        cutoffs, evaluation = {}, {}
        for mode in MODES:
            prior = [case_scores(q, vectors, "development", mode) for q in development]
            highest_wrong = max(r["hits"][0]["score"] for r in prior if not r["hits"][0]["match"])
            cutoffs[mode] = (math.floor(highest_wrong * 10000) + 1) / 10000
            rows = [case_scores(q, vectors, "test", mode) for q in supported]
            evaluation[mode] = {"summary": summarize(rows, cutoffs[mode]), "rows": rows}
        full = [case_scores(q, vectors, "test", "one_crop") for q in test]
        results[model] = {
            "primary_all_queries": {"summary": summarize(full, cutoffs["one_crop"]), "rows": full},
            "view_supported": evaluation,
        }
        print(model, results[model]["primary_all_queries"]["summary"], flush=True)
        for mode, result in evaluation.items():
            print(" ", mode, result["summary"], flush=True)
    write(HERE / "Frozen_Model_Results.json", {
        "frozen_gallery_sha256": digest(FROZEN),
        "development_results_sha256": digest(DEVELOPMENT / "Original_Crop_Results.json"),
        "calibration": "Per model and aggregation, first 0.0001 increment above any wrong top candidate on 11 prior original-crop development galleries.",
        "inputs": {"test_crops": len(test_paths), "development_crops": len(prior_paths)},
        "gpu": gpu, "models": models, "results": results,
    })


if __name__ == "__main__":
    main()
