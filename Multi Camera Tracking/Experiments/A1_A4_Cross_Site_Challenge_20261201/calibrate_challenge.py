"""Ingest the blind challenge, reuse existing masks, and calibrate a held-out test rule."""

import argparse
from collections import Counter
import csv
import io
import math
from pathlib import Path

from PIL import Image

from build_cross_site_review import HERE, MULTI, OUTPUT, REVIEW_NAME, SINGLE, digest, load, local_path, track_key
from benchmark_independent_graph import contact_sheets, score, write, write_masks

PUBLISHED = OUTPUT / "Review_manifest.json"
LEDGER = OUTPUT / "Reviewed_identity_links.json"
FROZEN = OUTPUT / "Frozen_Masked_Manifest.json"
ARCHIVE = OUTPUT / f"{REVIEW_NAME}.csv"
RESULT = HERE / "Results.json"
PRIOR = HERE.parent / "A1_A4_Independent_Graph_20261130" / "Results.json"
STRESS = HERE.parent / "A1_A4_Independent_Gallery_20261130" / "Masked_Shared_Gallery_Results.json"
METHODS = ("appearance", "graph")
FIELDS = ("gallery_id", "query_id", "query_camera", "query_clip", "query_track", "candidate_camera",
          "candidate_clip", "candidate_track", "decision", "crop_quality", "notes")


def parse_review(path, manifest):
    data = path.read_bytes()
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""))
    if tuple(reader.fieldnames or ()) != FIELDS:
        raise ValueError("Column names differ from the published review")
    expected = {v["id"]: (c, v) for c in manifest["cases"] for v in c["gallery"] if v["review_status"] == "needs_review"}
    rows = {}
    for r in reader:
        key = r["gallery_id"]
        if key not in expected or key in rows:
            raise ValueError(f"Unexpected or repeated candidate {key}")
        case, candidate = expected[key]
        if [r[k] for k in FIELDS[1:8]] != [case["id"], *map(str, track_key(case["query"])),
                                           *map(str, track_key(candidate["sighting"]))]:
            raise ValueError(f"Query or candidate keys were changed for {key}")
        if r["decision"] not in {"same", "different", "uncertain"} or r["crop_quality"] not in {
            "usable", "partial", "blurry", "uncertain", "mixed_track",
        }:
            raise ValueError(f"Unrecognized or missing review response for {key}")
        rows[key] = r
    if expected.keys() != rows.keys():
        raise ValueError("There are missing candidate rows")
    if ARCHIVE.exists() and ARCHIVE.read_bytes() != data:
        raise ValueError("The archive already has a different submission")
    ARCHIVE.write_bytes(data)
    return rows


def prior_masks():
    shared = load(SINGLE / "Frozen_Shared_Gallery_Manifest.json")["inputs"]
    multi = load(MULTI / "Frozen_Masked_Manifest.json")["inputs"]
    return {
        **{id: (SINGLE / v["png"], v["png_sha256"], v["source_crop_sha256"]) for id, v in shared.items()},
        **{id: (MULTI / v["masked"], v["masked_sha256"], v["sha256"]) for id, v in multi.items()},
    }


def asset(view):
    path = local_path(view["images"][0]["path"], OUTPUT)
    with Image.open(path) as image:
        size = image.size
    return {"source": str(path), "size": size, "sha256": digest(path), "view": view}


def reused_asset(view, prior_id, uri, masks):
    a = asset(view)
    path, masked_hash, source_hash = masks[prior_id]
    if not path.samefile(local_path(uri, OUTPUT)) or digest(path) != masked_hash or a["sha256"] != source_hash:
        raise ValueError(f"The reused crop for {prior_id} differs from its frozen mask")
    return {**a, "masked": str(path.resolve()), "masked_sha256": masked_hash, "reused_mask_from": prior_id}


def prepare(csv_path, work):
    manifest = load(PUBLISHED)
    rows = parse_review(csv_path, manifest)
    old = prior_masks()
    new, reused, queries, decisions = {}, {}, [], []
    for c in manifest["cases"]:
        id = c["id"]
        reused[id] = reused_asset(c["query"], c["previous_query_id"], c["reused_query_mask"], old)
        matches, gallery, held = [], [], {}
        unresolved = False
        for g in c["gallery"]:
            label = g["id"]
            view = g["sighting"]
            if g["review_status"] != "needs_review":
                status = g["review_status"]
                reused[label] = reused_asset(view, g["previous_id"], g["reused_mask"], old)
            else:
                r = rows[label]
                if r["crop_quality"] != "usable":
                    status = f"held_{r['crop_quality']}"
                elif r["decision"] == "uncertain":
                    status = "held_identity_unresolved"
                    unresolved = True
                else:
                    status = {"same": "verified_same", "different": "verified_different"}[r["decision"]]
                    new[label] = asset(view)
                decisions.append({**r, "status": status})
            if status.startswith("held_"):
                held[label] = status
                continue
            gallery.append(label)
            if status == "verified_same":
                matches.append(label)
        q_status = "uncertain" if unresolved else "match" if matches else "no_match"
        queries.append({"id": id, "group": c["query"]["site"], "status": q_status, "verified_matches": matches,
                        "retained_gallery_ids": gallery, "excluded_gallery": held, "reused_query": c["previous_query_id"]})
    write(LEDGER, {
        "source_sha256": digest(ARCHIVE), "manifest_sha256": digest(PUBLISHED), "judgments": decisions,
        "queries": queries,
    })
    good = [q for q in queries if q["status"] != "uncertain"]
    labels = {label for q in good for label in (q["id"], *q["retained_gallery_ids"])}
    new = {k: v for k, v in sorted(new.items(), key=lambda x: (x[1]["view"]["camera"], x[0])) if k in labels}
    reused = {k: v for k, v in reused.items() if k in labels}
    work.mkdir(parents=True, exist_ok=True)
    write(work / "Plan.json", {"ledger_sha256": digest(LEDGER), "inputs": new, "queries": good})
    write(work / "Reused.json", reused)
    write(work / "Layout.json", contact_sheets({"inputs": new}, work, masked=False))
    print("Labels", Counter(r["status"] for r in decisions), "queries", Counter(q["status"] for q in queries))
    print(len(new), "new crops and", len(reused), "existing masks")


def freeze(work):
    plan = write_masks(work, output=OUTPUT, ledger=LEDGER)
    plan["inputs"].update(load(work / "Reused.json"))
    write(FROZEN, plan)


def counts(rows, cut):
    summary = Counter()
    for r in rows:
        above = r["top_score"] >= cut
        if r["status"] == "no_match":
            summary["no_match_queries"] += 1
            summary["no_match_false_accepts"] += above
        else:
            summary["match_queries"] += 1
            summary["correct_accepts"] += above and r["positive_ranks"][0] == 1
            summary["wrong_id_accepts"] += above and r["positive_ranks"][0] != 1
    return dict(summary)


def calibrate():
    current, prior = load(RESULT), load(PRIOR)
    if current["model"]["sha256"] != prior["model"]["sha256"] or current["graph_weight"] != prior["graph_weight"]:
        raise ValueError("The two calibration batches used different model or graph settings")
    methods = {}
    for mode in METHODS:
        pools = {"challenge": current["rankings"][mode], "earlier_multi_camera": prior["rankings"][mode]}
        incorrect = [r for rows in pools.values() for r in rows
                     if r["status"] == "no_match" or r["positive_ranks"][0] != 1]
        hardest = max(incorrect, key=lambda r: r["top_score"])
        cut = (math.floor(hardest["top_score"] * 10000) + 1) / 10000
        per_batch = {name: counts(rows, cut) for name, rows in pools.items()}
        if any(v["no_match_false_accepts"] or v["wrong_id_accepts"] for v in per_batch.values()):
            raise ValueError("The provisional policy admits a known incorrect first result")
        methods[mode] = {"threshold": cut, "max_incorrect_top_score": hardest["top_score"],
                         "limiting_query": hardest["id"], "limiting_candidate": hardest["hits"][0]["id"],
                         "by_calibration_batch": per_batch}
    # The wider cross-site challenge is the primary criterion. Favor appearance for a tie.
    best = max(METHODS, key=lambda m: methods[m]["by_calibration_batch"]["challenge"]["correct_accepts"])
    stress = load(STRESS)["rankings"]["siglip2-vehicle"]
    stress_rows = [{**r, "status": "no_match" if r["known_no_match"] else "match"} for r in stress]
    cross_scope = counts(stress_rows, methods["appearance"]["threshold"])
    write(HERE / "Held_Out_Test_Rule.json", {
        "status": "frozen_for_held_out_recordings_only", "selected": best, "accept_if": "top_score >= threshold",
        "policy": "Thresholds are the first 0.0001 increment above the highest incorrect first result in "
                  "the two checked multi-camera development batches. Select the method with more correct challenge "
                  "accepts. Prefer appearance if tied. Batch counts are separate because some identities repeat.",
        "otherwise": "no reliable match", "methods": methods, "graph_weight": current["graph_weight"],
        "model_sha256": current["model"]["sha256"], "challenge_results_sha256": digest(RESULT),
        "prior_results_sha256": digest(PRIOR),
        "earlier_single_destination_stress_check": {
            "role": "Retrospective comparison after freezing the cutoff on the multi-camera calibration data",
            "method": "appearance", "source_sha256": digest(STRESS),
            **cross_scope,
        },
    })
    print("Frozen shadow-test selection:", best, methods)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("prepare", "freeze", "score"))
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--work", type=Path)
    args = parser.parse_args()
    if args.stage == "score":
        score(output=OUTPUT, result_path=RESULT)
        calibrate()
    elif args.work is None:
        parser.error("--work is required to prepare or freeze")
    elif args.stage == "freeze":
        freeze(args.work)
    elif args.csv is None:
        parser.error("--csv is required to prepare")
    else:
        prepare(args.csv, args.work)


if __name__ == "__main__":
    main()
