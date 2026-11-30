"""Validate a frozen blind review, mask its crops, and compare the two ranking methods."""

import argparse
from collections import Counter
import csv
from hashlib import sha256
import io
import json
import math
from pathlib import Path
from statistics import mean
import sys
from types import SimpleNamespace
from urllib.parse import unquote, urlsplit

from PIL import Image, ImageDraw, ImageOps

from build_independent_graph_review import HERE, OUTPUT, PROJECT, digest, load, track_key

sys.path.insert(0, str(HERE.parent / "A1_A4_Graph_Search_20261130"))
from search import GRAPH, MODEL, REFERENCE, WEIGHT, RoadPrior, sample_time, travel_fit

ARCHIVE = OUTPUT / "SafeCity_A1_A4_Independent_Graph_Review.csv"
PUBLISHED = OUTPUT / "Review_manifest.json"
LEDGER = OUTPUT / "Reviewed_identity_links.json"
FROZEN = OUTPUT / "Frozen_Masked_Manifest.json"
CROPS = OUTPUT / "Masked_Crops"
SOURCE_CHECKS = {
    "IG2-Q05-G05": {
        "retain": "IG2-Q05-G04",
        "reason": "The A3-CH3 source shows one blue hatchback passing behind the central tree. "
                  "At 1320.8 s it is before the tree (track 2321), and at 1324.0 s it is after it (track 2328). "
                  "Retain the clear earlier, continuous view and count the passage once.",
    },
}
FLAGS = {"", "partial", "blurry", "mixed_track", "duplicate", "uncertain"}
FIELDS = ("record_type", "cohort", "entry_id", "camera", "clip", "track", "decision", "matched_gallery_ids", "notes")
TILE_W, TILE_H = 180, 153
COLS, PER_PAGE = 6, 24


def write(path, data):
    partial = path.with_suffix(".tmp")
    partial.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    partial.replace(path)


def read_submission(source):
    published = load(PUBLISHED)
    data = source.read_bytes()
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""))
    if tuple(reader.fieldnames or ()) != FIELDS:
        raise ValueError("CSV headers differ from the frozen review")
    queries = [(c["id"], q) for c in published["cohorts"] for q in c["queries"]]
    definitions = {}
    for group, q in queries:
        definitions[q["id"]] = ("query", group, q)
        for g in q["gallery"]:
            definitions[g["id"]] = ("gallery_crop", group, g)
    rows = {}
    for row in reader:
        entry = row["entry_id"]
        if entry not in definitions or entry in rows:
            raise ValueError(f"Unknown or repeated review entry {entry}")
        kind, group, view = definitions[entry]
        fields = [row[k] for k in ("record_type", "cohort", "camera", "clip", "track")]
        if fields != [kind, group, *map(str, track_key(view))]:
            raise ValueError(f"Track information was changed for {entry}")
        if kind == "gallery_crop" and (row["decision"] not in FLAGS or row["matched_gallery_ids"]):
            raise ValueError(f"Invalid gallery crop flag for {entry}")
        rows[entry] = row
    if set(rows) != set(definitions):
        raise ValueError(f"Missing {len(definitions.keys() - rows.keys())} review entries")

    outcomes = []
    for group, q in queries:
        row = rows[q["id"]]
        decision = row["decision"]
        indicated = row["matched_gallery_ids"].split("|") if row["matched_gallery_ids"] else []
        all_gallery = {g["id"]: g for g in q["gallery"]}
        if len(set(indicated)) != len(indicated) or set(indicated) - all_gallery.keys():
            raise ValueError(f"Invalid match list for {q['id']}")
        if ((decision == "match" and not indicated) or (decision == "no_match" and indicated)
                or decision not in {"match", "no_match", "uncertain", "exclude_query"}):
            raise ValueError(f"Invalid query decision for {q['id']}")
        excluded = {g: rows[g]["decision"] for g in all_gallery if rows[g]["decision"]}
        for old, record in SOURCE_CHECKS.items():
            if old not in all_gallery:
                continue
            keep = record["retain"]
            if not {old, keep}.issubset(indicated) or keep in excluded:
                raise ValueError("Duplicate-passage evidence and the submitted labels differ")
            excluded[old] = "source_confirmed_duplicate"
        retained = [g for g in all_gallery if g not in excluded]
        matches = [g for g in indicated if g in retained]
        if decision == "match" and (not matches or any(excluded[g] != "source_confirmed_duplicate"
                                                         for g in indicated if g in excluded)):
            decision = "uncertain"
        outcomes.append({
            "id": q["id"], "group": group, "query": track_key(q), "status": decision,
            "submitted_decision": row["decision"], "submitted_matches": indicated,
            "verified_matches": matches, "retained_gallery_ids": retained,
            "excluded_gallery": excluded, "notes": row["notes"],
        })
    if ARCHIVE.exists() and ARCHIVE.read_bytes() != data:
        raise ValueError("This review already has a different archived submission")
    ARCHIVE.write_bytes(data)
    write(LEDGER, {
        "archive_sha256": sha256(data).hexdigest(), "review_sha256": digest(PUBLISHED),
        "source_confirmed_fragments": SOURCE_CHECKS,
        "submitted_rows": len(rows), "queries": outcomes,
    })
    return published, outcomes


def file_uri(url):
    u = urlsplit(url)
    if u.scheme != "file" or u.netloc:
        raise ValueError("Expected a local file link")
    return Path(unquote(u.path).lstrip("/")).resolve(strict=True)


def prepare(source, work):
    published, outcomes = read_submission(source)
    views = {v["id"]: v for c in published["cohorts"] for q in c["queries"] for v in (q, *q["gallery"])}
    chosen = {v for q in outcomes if q["status"] in {"match", "no_match"} for v in (q["id"], *q["retained_gallery_ids"])}
    inputs = {}
    for v in sorted(chosen, key=lambda i: (views[i]["camera"], i)):
        photo = views[v]["images"][0]
        path = file_uri(photo["path"])
        with Image.open(path) as im:
            size = im.size
        inputs[v] = {"source": str(path), "size": size, "sha256": digest(path), "view": views[v]}
    plan = {"ledger_sha256": digest(LEDGER), "inputs": inputs,
            "queries": [q for q in outcomes if q["status"] in {"match", "no_match"}]}
    work.mkdir(parents=True, exist_ok=True)
    write(work / "Plan.json", plan)
    layout = contact_sheets(plan, work, masked=False)
    write(work / "Layout.json", layout)
    print(len(inputs), "cropped vehicles,", len(plan["queries"]), "labeled queries",
          Counter(v["status"] for v in outcomes), Counter(x for q in outcomes for x in q["excluded_gallery"].values()))


def contact_sheets(plan, work, *, masked, output=OUTPUT):
    inputs = list(plan["inputs"].items())
    layout = {}
    for start in range(0, len(inputs), PER_PAGE):
        group = inputs[start:start + PER_PAGE]
        sheet = Image.new("RGB", (TILE_W * COLS, TILE_H * math.ceil(len(group) / COLS)), "#d7d7d7")
        draw = ImageDraw.Draw(sheet)
        for i, (key, asset) in enumerate(group):
            index = start + i
            x, y = (i % COLS) * TILE_W + 3, (i // COLS) * TILE_H + 19
            path = output / asset["masked"] if masked else Path(asset["source"])
            with Image.open(path) as im:
                thumb = ImageOps.contain(im.convert("RGB"), (TILE_W - 6, TILE_H - 23))
            sheet.paste(thumb, (x, y))
            draw.text((x, y - 16), f'{index:03d} {asset["view"]["camera"]}', fill="black")
            layout[f"{index:03d}"] = {"id": key, "box": [x, y, x + thumb.width, y + thumb.height]}
        stem = "masked" if masked else "original"
        sheet.save(work / f"{stem}_{start // PER_PAGE:02d}.png")
    return layout


def write_masks(work, *, ledger=LEDGER, output=OUTPUT):
    plan = load(work / "Plan.json")
    coords = load(work / "Coordinates.json")
    layout = load(work / "Layout.json")
    if plan["ledger_sha256"] != digest(ledger) or coords.keys() != layout.keys():
        raise ValueError("Crop plan or manual mask decisions are incomplete")
    crops = output / CROPS.name
    crops.mkdir(exist_ok=True)
    for index, tile in layout.items():
        asset = plan["inputs"][tile["id"]]
        path = Path(asset["source"])
        if digest(path) != asset["sha256"]:
            raise ValueError(f"Source crop changed for {tile['id']}")
        with Image.open(path) as im:
            photo = im.convert("RGB")
        draw = ImageDraw.Draw(photo)
        x, y, end_x, end_y = tile["box"]
        sx, sy = photo.width / (end_x - x), photo.height / (end_y - y)
        rectangles = []
        for a, b, c, d in coords[index]:
            a, b, c, d = max(a, x), max(b, y), min(c, end_x), min(d, end_y)
            if not (a < c and b < d):
                raise ValueError(f"Mask does not intersect image {index}")
            rect = [math.floor((a-x)*sx), math.floor((b-y)*sy),
                    math.ceil((c-x)*sx), math.ceil((d-y)*sy)]
            draw.rectangle((rect[0], rect[1], rect[2]-1, rect[3]-1), fill=(96, 96, 96))
            rectangles.append(rect)
        dest = crops / f"{tile['id']}.png"
        photo.save(dest)
        asset.update(masked=dest.relative_to(output).as_posix(), masked_sha256=digest(dest), native_mask_xyxy=rectangles)
    contact_sheets(plan, work, masked=True, output=output)
    return plan


def freeze(work):
    plan = write_masks(work)
    write(FROZEN, plan)


def graph_bonus(graph, query, gallery):
    route = graph.route(query["camera"], gallery["camera"])
    if route is None:
        return 0.0
    a, b = graph.clock(query), graph.clock(gallery)
    gap = sample_time(gallery) + b.offset - sample_time(query) - a.offset
    return WEIGHT * float(travel_fit(route, gap, a.aligned and b.aligned, "both"))


def summarize(rows):
    present = [r for r in rows if r["status"] == "match"]
    absent = [r for r in rows if r["status"] == "no_match"]
    negatives = [r["hits"][0]["score"] for r in absent]
    positives = [r["hits"][0]["score"] for r in present]
    rank1 = [r["hits"][0]["score"] for r in present if r["positive_ranks"][0] == 1]
    wrong = [r["hits"][0]["score"] for r in present if r["positive_ranks"][0] != 1]
    curve = []
    for threshold in [None, *sorted(set(negatives + positives), reverse=True)]:
        cut = math.inf if threshold is None else threshold
        curve.append({
            "threshold": threshold,
            "correct_rank1_accepts": sum(score >= cut for score in rank1),
            "wrong_rank1_accepts": sum(score >= cut for score in wrong),
            "no_match_false_accepts": sum(score >= cut for score in negatives),
        })
    return {
        "match_queries": len(present), "no_match_queries": len(absent), "rank_1": len(rank1),
        "rank_3": sum(r["positive_ranks"][0] <= 3 for r in present),
        "mAP": mean(r["ap"] for r in present),
        "match_presence_auroc": mean((p > n) + 0.5 * (p == n) for p in positives for n in negatives),
        "best_correct_rank1_by_false_accept_budget": {
            k: max(r["correct_rank1_accepts"] for r in curve if r["no_match_false_accepts"] <= k)
            for k in (0, 1, 2, 3)
        },
        "threshold_curve": curve,
    }


def score(*, output=OUTPUT, result_path=HERE / "Results.json"):
    frozen, ledger = output / FROZEN.name, output / LEDGER.name
    plan = load(frozen)
    if plan["ledger_sha256"] != digest(ledger):
        raise ValueError("Frozen input was prepared from a different review")
    sys.path.insert(0, str(PROJECT / ".ModelForRun"))
    from extract_vehicles import select_gpu
    from benchmark_a1_pairs import embeddings

    images = []
    for label, asset in plan["inputs"].items():
        path = output / asset["masked"]
        if digest(path) != asset["masked_sha256"]:
            raise ValueError(f"Masked crop changes detected for {label}")
        images.append((label, SimpleNamespace(path=path, quality=1)))
    gpu = select_gpu(1)
    vectors, encoder = embeddings(MODEL, images, 16)
    graph = RoadPrior()
    results = {"appearance": [], "graph": []}
    for q in plan["queries"]:
        label = q["id"]
        query = plan["inputs"][label]["view"]
        pool = []
        for g in q["retained_gallery_ids"]:
            cosine = float(vectors[label] @ vectors[g])
            if not math.isfinite(cosine):
                raise ValueError(f"Invalid similarity for {label} and {g}")
            gallery = plan["inputs"][g]["view"]
            pool.append({"id": g, "match": g in q["verified_matches"], "cosine": cosine,
                         "graph_bonus": graph_bonus(graph, query, gallery)})
        for mode in results:
            hits = [{**g, "score": g["cosine"] + g["graph_bonus"] * (mode == "graph")} for g in pool]
            hits.sort(key=lambda g: (-g["score"], g["id"]))
            ranks = [i for i, g in enumerate(hits, 1) if g["match"]]
            results[mode].append({
                "id": label, "group": q["group"], "status": q["status"],
                "positive_ranks": ranks, "top_score": hits[0]["score"], "hits": hits,
                "ap": mean(i/r for i, r in enumerate(ranks, 1)) if ranks else None,
            })
    metrics = {name: summarize(rows) for name, rows in results.items()}
    write(result_path, {
        "manifest_sha256": digest(frozen), "gpu": gpu, "model": encoder, "graph_weight": WEIGHT,
        "graph_sources": {p.name: digest(p) for p in (
            GRAPH / "nvr_channel_map.csv", GRAPH / "nvr_transitions.csv", GRAPH / "site_distance_matrix.csv",
            REFERENCE / "Cultus_alignment.json",
        )},
        "metrics": metrics, "rankings": results,
    })
    for name, values in metrics.items():
        print(name, {k: v for k, v in values.items() if k != "threshold_curve"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("prepare", "freeze", "score"))
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--work", type=Path)
    args = parser.parse_args()
    if args.stage == "score":
        score()
    elif args.work is None:
        parser.error("--work is required to prepare or freeze the crops")
    elif args.stage == "freeze":
        freeze(args.work)
    elif args.csv is None:
        parser.error("--csv is required when preparing the crops")
    else:
        prepare(args.csv, args.work)


if __name__ == "__main__":
    main()
