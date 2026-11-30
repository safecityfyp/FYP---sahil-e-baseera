"""Freeze the labeled multi-camera shortlist and score raw and masked crop variants."""

import argparse
from collections import Counter
import math
from pathlib import Path
from statistics import mean
import sys
from types import SimpleNamespace
from urllib.parse import unquote

from PIL import Image, ImageDraw, ImageOps

from ablation import DISCOVERY, HERE, MODES, OUTPUT, WEIGHT, RecordedSearch, key, load, sha256, write_json

PREPARED = HERE / "Masked_Replay_Manifest.json"
TOP_FIVE = HERE / "Reviewed_Top_Five.json"
MASKED = HERE / "Masked_Replay_Crops"
LABELS = OUTPUT / "Reviewed_identity_links.json"


def plan():
    search = RecordedSearch()
    queries, assets = [], {}
    for case in load(TOP_FIVE)["cases"]:
        query, _, prior, *_ = search.score(key(case["query"]))
        labels = {tuple(t["track_key"]): "known_same" for t in case["targets"] if t["indexed"]}
        for mode in MODES:
            for h in case["top"][mode]["hits"]:
                k = key(h)
                label = h["reviewed_label"]
                if label in {"known_same", "known_different"}:
                    if labels.get(k, label) != label:
                        raise ValueError(f"Conflicting judgments for {case['id']}, {k}")
                    labels[k] = label
        views = [(query, case["id"], None)]
        gallery = []
        for i, (k, label) in enumerate(sorted(labels.items()), 1):
            idx = search.keys[k]
            name = f'{case["id"]}-{i:02d}'
            views.append((search.gallery[idx], name, label))
            gallery.append({"id": name, "label": label, "graph_bonus": WEIGHT * float(prior[idx])})
        queries.append({"id": case["id"], "name": case["name"], "gallery": gallery})
        for view, name, label in views:
            photo = view["images"][0]
            path = (DISCOVERY / unquote(photo["path"])).resolve(strict=True)
            with Image.open(path) as im:
                size = im.size
            assets[name] = {"source": str(path), "size": size, "source_sha256": sha256(path),
                            "track_key": key(view), "stamp": photo["stamp"], "label": label}
    return {
        "reviewed_top_five_sha256": sha256(TOP_FIVE),
        "review_labels_sha256": sha256(LABELS),
        "graph_weight": WEIGHT, "queries": queries, "inputs": assets,
    }


def contact_sheet(prepared, directory, masked=False):
    directory.mkdir(parents=True, exist_ok=True)
    boxes = {}
    width, height = 220, 190
    cells = 12
    tiles = list(prepared["inputs"].items())
    for start in range(0, len(tiles), cells):
        group = tiles[start:start + cells]
        sheet = Image.new("RGB", (width * 4, height * math.ceil(len(group) / 4)), "#dddddd")
        draw = ImageDraw.Draw(sheet)
        for i, (label, asset) in enumerate(group):
            x, y = width * (i % 4), height * (i // 4)
            path = HERE / asset["masked"] if masked else Path(asset["source"])
            with Image.open(path) as crop:
                thumb = ImageOps.contain(crop.convert("RGB"), (width - 6, height - 24))
            x, y = x + 3, y + 19
            sheet.paste(thumb, (x, y))
            draw.text((x, y - 16), label, fill="black")
            boxes[label] = [x, y, x + thumb.width, y + thumb.height]
        stem = "masked" if masked else "original"
        sheet.save(directory / f"{stem}_{start // cells}.png")
    return boxes


def check_labels(prepared):
    if (prepared["reviewed_top_five_sha256"] != sha256(TOP_FIVE)
            or prepared["review_labels_sha256"] != sha256(LABELS)):
        raise ValueError("Review results have changed")


def freeze(directory):
    prepared = load(directory / "Plan.json")
    check_labels(prepared)
    coords = load(directory / "Coordinates.json")
    box_map = load(directory / "Preview_Boxes.json")
    if set(coords) != set(prepared["inputs"]):
        raise ValueError("Expected a manual mask decision for every crop")
    MASKED.mkdir(exist_ok=True)
    for label, asset in prepared["inputs"].items():
        x, y, end_x, end_y = box_map[label]
        with Image.open(asset["source"]) as source:
            photo = source.convert("RGB")
        if sha256(Path(asset["source"])) != asset["source_sha256"] or list(photo.size) != asset["size"]:
            raise ValueError(f"The original photo has changed for {label}")
        paint = ImageDraw.Draw(photo)
        rectangles = []
        sx, sy = photo.width / (end_x - x), photo.height / (end_y - y)
        for a, b, c, d in coords[label]:
            if not (x <= a < c <= end_x and y <= b < d <= end_y):
                raise ValueError(f"Mask lies outside its preview for {label}")
            rect = [math.floor((a - x) * sx), math.floor((b - y) * sy),
                    math.ceil((c - x) * sx), math.ceil((d - y) * sy)]
            paint.rectangle((rect[0], rect[1], rect[2] - 1, rect[3] - 1), fill=(96, 96, 96))
            rectangles.append(rect)
        dest = MASKED / f"{label}.png"
        photo.save(dest)
        asset.update({"masked": dest.relative_to(HERE).as_posix(), "masked_sha256": sha256(dest),
                      "native_mask_xyxy": rectangles})
    write_json(PREPARED, prepared)
    contact_sheet(prepared, directory, masked=True)


def score():
    p = load(PREPARED)
    check_labels(p)
    sys.path.insert(0, str(HERE.parents[1] / ".ModelForRun"))
    from extract_vehicles import select_gpu
    from benchmark_a1_pairs import embeddings

    gpu = select_gpu(1)
    results, configs = {}, {}
    for crop_variant, field, hash_field in [
        ("raw", "source", "source_sha256"), ("masked", "masked", "masked_sha256"),
    ]:
        images = []
        for label, asset in p["inputs"].items():
            file = HERE / asset[field]
            if sha256(file) != asset[hash_field]:
                raise ValueError(f"Frozen crop has changed for {label}")
            images.append((label, SimpleNamespace(path=file, quality=1)))
        vectors, configs[crop_variant] = embeddings("siglip2-vehicle", images, 16)
        for mode in MODES:
            config = f"{crop_variant}_{mode}"
            rows = []
            for case in p["queries"]:
                q = case["id"]
                candidates = []
                for g in case["gallery"]:
                    appearance = float(vectors[q] @ vectors[g["id"]])
                    bonus = g["graph_bonus"] if mode == "graph" else 0
                    candidates.append({**g, "cosine": appearance, "score": appearance + bonus})
                candidates.sort(key=lambda r: (-r["score"], r["id"]))
                positives = [i for i, r in enumerate(candidates, 1) if r["label"] == "known_same"]
                ap = mean(n / rank for n, rank in enumerate(positives, 1))
                rows.append({"query": q, "positive_ranks": positives, "ap": ap, "candidates": candidates})
            results[config] = {
                "rank_1": sum(r["positive_ranks"][0] == 1 for r in rows),
                "rank_3": sum(r["positive_ranks"][0] <= 3 for r in rows),
                "mAP": mean(r["ap"] for r in rows), "rows": rows,
            }
    write_json(HERE / "Masked_Replay_Results.json", {
        "scope": "Reviewed shortlist from the development replay. All seven galleries contain known matches.",
        "manifest_sha256": sha256(PREPARED), "gpu": gpu, "encoders": configs, "metrics": results,
    })
    for mode, info in results.items():
        print(mode, info["rank_1"], info["rank_3"], round(info["mAP"] * 100, 2),
              [(q["query"], q["positive_ranks"]) for q in info["rows"]])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("prepare", "freeze", "score"))
    parser.add_argument("--scratch", type=Path)
    args = parser.parse_args()
    if args.stage == "score":
        score()
    elif args.scratch is None:
        parser.error("prepare and freeze require --scratch")
    elif args.stage == "prepare":
        prepared = plan()
        boxes = contact_sheet(prepared, args.scratch)
        write_json(args.scratch / "Plan.json", prepared)
        write_json(args.scratch / "Preview_Boxes.json", boxes)
        print("Crops and labels", len(boxes), Counter(a["label"] for a in prepared["inputs"].values()))
    else:
        freeze(args.scratch)


if __name__ == "__main__":
    main()
