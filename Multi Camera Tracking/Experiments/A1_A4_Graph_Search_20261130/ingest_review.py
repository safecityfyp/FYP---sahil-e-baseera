"""Validate the blind graph CSV and attach labels to the original ranked hits."""

import argparse
from collections import Counter
import csv
from hashlib import sha256 as digest
import io
import json
from pathlib import Path

from ablation import HERE, MODES, OUTPUT, key, load, sha256, write_json

FIELDS = [
    "gallery_id", "query_id", "query_camera", "query_clip", "query_track",
    "candidate_camera", "candidate_clip", "candidate_track", "decision", "crop_quality", "notes",
]
NOTE_MIXED = {"M05-GS04": "The notes identify the second crop as a different car."}


def read_review(source, manifest):
    data = source.read_bytes()
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""))
    if reader.fieldnames != FIELDS:
        raise ValueError("The CSV headers do not match the published review.")
    expected = {g["id"]: (c, g) for c in manifest["cases"] for g in c["gallery"]}
    verified = {}
    for row in reader:
        label = row["gallery_id"]
        if label not in expected or label in verified:
            raise ValueError(f"Unexpected or duplicate review ID {label}")
        case, item = expected[label]
        identifiers = [case["id"], *map(str, key(case["query"])), *map(str, key(item["sighting"]))]
        if [row[field] for field in FIELDS[1:8]] != identifiers:
            raise ValueError(f"Track identifiers differ for {label}")
        if row["decision"] not in {"same", "different", "uncertain"}:
            raise ValueError(f"Missing or invalid decision for {label}")
        if row["crop_quality"] not in {"usable", "partial", "blurry", "uncertain", "mixed_track"}:
            raise ValueError(f"Missing or invalid crop quality for {label}")
        mixed = row["crop_quality"] == "mixed_track" or label in NOTE_MIXED
        if mixed:
            outcome = "held_mixed_track"
        elif row["crop_quality"] != "usable" or row["decision"] == "uncertain":
            outcome = "unresolved"
        else:
            outcome = {"same": "known_same", "different": "known_different"}[row["decision"]]
        verified[label] = {
            **row, "status": outcome, "reconciliation": NOTE_MIXED.get(label),
            "query_key": key(case["query"]), "candidate_key": key(item["sighting"]),
        }
    if set(expected) != set(verified):
        raise ValueError(f"Review is missing {sorted(expected.keys() - verified.keys())}")
    return data, verified


def updated_rankings(replay, judgments):
    by_pair = {(v["query_id"], v["candidate_key"]): v for v in judgments.values()}
    previously_seen = set()
    for case in replay["cases"]:
        for mode in MODES:
            ranks = case["top"][mode]["hits"]
            for hit in ranks:
                seen = by_pair.get((case["id"], key(hit)))
                outcome = hit["label"]
                if seen:
                    if outcome != "unknown" or hit["prior_review"] is not None:
                        raise ValueError(f"Unexpected prior judgment for {seen['gallery_id']}")
                    previously_seen.add(seen["gallery_id"])
                    outcome = seen["status"]
                hit["reviewed_label"] = "unresolved" if outcome == "unknown" else outcome
                hit["review_id"] = seen["gallery_id"] if seen else None
            case["top"][mode]["reviewed_labels"] = dict(Counter(hit["reviewed_label"] for hit in ranks))
    if previously_seen != judgments.keys():
        raise ValueError("A submitted row is absent from the frozen replay results.")
    return replay["cases"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    manifest_path = OUTPUT / "Review_manifest.json"
    replay_path = HERE / "Replay_Results.json"
    data, judgments = read_review(args.csv, load(manifest_path))
    cases = updated_rankings(load(replay_path), judgments)
    counts = dict(Counter(v["status"] for v in judgments.values()))
    top5 = {
        mode: dict(Counter(hit["reviewed_label"] for c in cases for hit in c["top"][mode]["hits"]))
        for mode in MODES
    }
    top1 = {
        mode: dict(Counter(c["top"][mode]["hits"][0]["reviewed_label"] for c in cases))
        for mode in MODES
    }
    archive = OUTPUT / "SafeCity_A1_A4_Graph_Search_Review.csv"
    if archive.exists() and archive.read_bytes() != data:
        raise ValueError(f"The archived review already contains a different submission: {archive}")
    archive.write_bytes(data)
    write_json(OUTPUT / "Reviewed_identity_links.json", {
        "source_csv": archive.name, "source_sha256": digest(data).hexdigest(),
        "review_manifest_sha256": sha256(manifest_path), "replay_sha256": sha256(replay_path),
        "submitted_counts": counts, "judgments": list(judgments.values()),
    })
    write_json(HERE / "Reviewed_Top_Five.json", {"top_5": top5, "top_1": top1, "cases": cases})
    print(json.dumps({"submitted": counts, "top_5": top5, "top_1": top1}, indent=2))


if __name__ == "__main__":
    main()
