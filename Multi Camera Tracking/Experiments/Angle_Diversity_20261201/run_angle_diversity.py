"""Mask newly selected alternates and compare equal-budget query views."""
import argparse
import json
import math
from pathlib import Path
from statistics import mean
import sys
from types import SimpleNamespace

from PIL import Image, ImageDraw, ImageOps

from prepare_angle_tracks import HERE, PROJECT, SOURCE, TRIPLETS, digest

sys.path[:0] = [str(HERE.parent / "A1_A4_Independent_Graph_20261130"), str(PROJECT / ".ModelForRun")]
from benchmark_independent_graph import summarize, write
from benchmark_a1_pairs import embeddings
from extract_vehicles import select_gpu

ALTERNATES = HERE / "Alternate_Crops.json"
PLATE_BOXES = HERE / "Plate_Boxes.json"
INDEX = HERE / "Masked_Alternates.json"
MODELS = ("siglip2-vehicle", "clip-reid")
MODES = ("one_crop", "two_same_angle", "two_different_angles")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def mask():
    crops, boxes = load(ALTERNATES), load(PLATE_BOXES)
    if crops.keys() != boxes.keys():
        raise ValueError("Missing plate mask decisions")
    masked = HERE / "Masked_Alternates"
    masked.mkdir(exist_ok=True)
    checks = {}
    for key, entry in crops.items():
        source = Path(entry["path"])
        if digest(source) != entry["sha256"]:
            raise ValueError(f"Alternate changed: {key}")
        x, y, width, height = entry["preview"]
        with Image.open(source) as image:
            crop = image.convert("RGB")
        drawer = ImageDraw.Draw(crop)
        native = []
        for a, b, c, d in boxes[key]:
            clamped = max(a, x), max(b, y), min(c, x + width), min(d, y + height)
            left, top, right, bottom = clamped
            if not (left < right and top < bottom):
                raise ValueError(f"Invalid mask for {key}")
            coords = [
                math.floor((left - x) * crop.width / width),
                math.floor((top - y) * crop.height / height),
                math.ceil((right - x) * crop.width / width),
                math.ceil((bottom - y) * crop.height / height),
            ]
            drawer.rectangle((coords[0], coords[1], coords[2] - 1, coords[3] - 1), fill=(96, 96, 96))
            native.append(coords)
        out = masked / f"{key}.png"
        crop.save(out)
        crops[key].update(mask=str(out), mask_sha256=digest(out), native_mask_xyxy=native)
        sheet = checks.setdefault(entry["sheet"], Image.new("RGB", (984, 627), "#dce6ec"))
        preview = ImageOps.contain(crop, (238, 187))
        sheet.paste(preview, (x, y))
        ImageDraw.Draw(sheet).text((x, y - 16), key, fill="#162a34")
    for name, sheet in checks.items():
        sheet.save(HERE / f"Checked_{name.replace('.jpg', '.png')}")
    write(INDEX, crops)


def normalized_mean(a, b):
    import numpy as np

    pair = a + b
    return pair / np.linalg.norm(pair)


def controlled_queries(frozen, alts):
    view_labels_path = PROJECT / "Handoff" / "Viewpoint_Review" / "Reviewed_viewpoints.json"
    views = load(view_labels_path)
    confirmed = {(entry["entry"], entry["frame"]): entry["simplified_review"] for entry in views["entries"]}
    queries = []
    for original in frozen["queries"]:
        key = original["id"]
        if key not in TRIPLETS:
            continue
        primary = frozen["inputs"][key]["view"]["images"][0]["frame"]
        base, same, varied, different = TRIPLETS[key]
        labels = [(primary, base), (same, base), (different, varied)]
        if any(confirmed.get((key, frame), view) != view for frame, view in labels):
            raise ValueError(f"Angle decisions contradict the user's verified labels for {key}")
        for role, number, label in (("same", same, base), ("different", different, varied)):
            row = alts[f"{key}-{role}"]
            if (row["frame"], row["view"]) != (number, label):
                raise ValueError(f"Alternate selection mismatch for {key}-{role}")
        queries.append({
            **original,
            "angles": [
                {"frame": frame, "label": view,
                 "basis": "user_reviewed" if (key, frame) in confirmed else "visual_crop_check"}
                for frame, view in labels
            ],
        })
    return queries, digest(view_labels_path)


def score(*, original_crops=False):
    frozen = load(SOURCE)
    alternate_index = ALTERNATES if original_crops else INDEX
    alts = load(alternate_index)
    ledger = SOURCE.with_name("Reviewed_identity_links.json")
    if digest(ledger) != frozen["ledger_sha256"]:
        raise ValueError("Frozen gallery labels changed")
    queries, viewpoint_hash = controlled_queries(frozen, alts)
    ids = {i for q in queries for i in (q["id"], *q["retained_gallery_ids"])}
    paths = {}
    for key in sorted(ids):
        entry = frozen["inputs"][key]
        path = Path(entry["source"]) if original_crops else SOURCE.parent / entry["masked"]
        expected = entry["sha256"] if original_crops else entry["masked_sha256"]
        if digest(path) != expected:
            raise ValueError(f"Primary crop changed for {key}")
        paths[key] = path
    for name, crop in alts.items():
        path = Path(crop["path"] if original_crops else crop["mask"])
        expected = crop["sha256"] if original_crops else crop["mask_sha256"]
        if digest(path) != expected:
            raise ValueError(f"Alternate crop changed for {name}")
        paths[name] = path
    gpu = select_gpu(1)
    inputs = [(key, SimpleNamespace(path=path, quality=1)) for key, path in paths.items()]
    metrics, rankings, checkpoints = {}, {}, {}
    for model in MODELS:
        vectors, checkpoints[model] = embeddings(model, inputs, 16)
        model_ranks = {mode: [] for mode in MODES}
        for q in queries:
            key = q["id"]
            anchor = vectors[key]
            query_vectors = {
                "one_crop": anchor,
                "two_same_angle": normalized_mean(anchor, vectors[f"{key}-same"]),
                "two_different_angles": normalized_mean(anchor, vectors[f"{key}-different"]),
            }
            for mode, vector in query_vectors.items():
                hits = [
                    {"id": g, "match": g in q["verified_matches"], "score": float(vector @ vectors[g])}
                    for g in q["retained_gallery_ids"]
                ]
                hits.sort(key=lambda g: (-g["score"], g["id"]))
                ranks = [i for i, hit in enumerate(hits, 1) if hit["match"]]
                model_ranks[mode].append({
                    "id": key, "status": q["status"], "hits": hits, "positive_ranks": ranks,
                    "ap": mean(j / rank for j, rank in enumerate(ranks, 1)) if ranks else None,
                })
        rankings[model] = model_ranks
        metrics[model] = {}
        for mode, rows in model_ranks.items():
            stats = summarize(rows)
            zero_errors = [p for p in stats["threshold_curve"]
                           if p["wrong_rank1_accepts"] == p["no_match_false_accepts"] == 0]
            peak = max(p["correct_rank1_accepts"] for p in zero_errors)
            metrics[model][mode] = {
                "rank_1": stats["rank_1"], "rank_3": stats["rank_3"], "mAP": stats["mAP"],
                "match_queries": stats["match_queries"], "no_match_queries": stats["no_match_queries"],
                "highest_no_match_score": max(r["hits"][0]["score"] for r in rows if r["status"] == "no_match"),
                "retrospective_correct_accepts_at_zero_errors": peak,
            }
            print(model, mode, metrics[model][mode], flush=True)
    name = "Original_Crop_Results.json" if original_crops else "Results.json"
    write(HERE / name, {
        "scope": "Controlled development comparison on previously reviewed galleries. Gallery features stay fixed. Alternates were chosen by observed angle. The development cutoff uses the same batch.",
        "input_variant": "original_crops" if original_crops else "plate_masked",
        "frozen_gallery_sha256": digest(SOURCE), "user_viewpoints_sha256": viewpoint_hash,
        "alternate_index_sha256": digest(alternate_index), "gpu": gpu, "models": checkpoints,
        "input_crops": len(inputs), "candidate_pairs": sum(len(q["retained_gallery_ids"]) for q in queries),
        "queries": queries, "metrics": metrics, "rankings": rankings,
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("mask", "score"))
    parser.add_argument("--original", action="store_true")
    args = parser.parse_args()
    if args.stage == "mask":
        mask()
    else:
        score(original_crops=args.original)
