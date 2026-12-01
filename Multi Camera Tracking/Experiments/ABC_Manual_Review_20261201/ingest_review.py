"""Validate the returned manual decisions and save the original CSV and identity ledger."""
import argparse
from collections import Counter
import csv
from datetime import datetime
from hashlib import sha256
import io
import json
from pathlib import Path

HANDOFF = Path(__file__).resolve().parents[2] / "Handoff" / "ABC_Manual_Review"
FIELDS = ("record_type", "cohort", "entry_id", "camera", "clip", "track", "decision", "matched_gallery_ids", "notes")
FLAGS = {"", "partial", "blurry", "mixed_track", "duplicate", "uncertain"}
OUTCOMES = {"match", "no_match", "uncertain", "exclude_query"}
QUERY_EXCLUSIONS = {"AC4-Q02": "Reviewer reported two different vehicles in the source track."}


def track(view):
    return view["camera"], view["clip"], view["track"]


def read_rows(submission, manifest):
    reader = csv.DictReader(io.StringIO(submission.decode("utf-8-sig"), newline=""), strict=True)
    if tuple(reader.fieldnames or ()) != FIELDS:
        raise ValueError("CSV headers differ from the published review")
    definitions = {}
    for cohort in manifest["cohorts"]:
        for query in cohort["queries"]:
            definitions[query["id"]] = ("query", cohort["id"], *map(str, track(query)))
            for view in query["gallery"]:
                definitions[view["id"]] = ("gallery_crop", cohort["id"], *map(str, track(view)))
    rows = {}
    for row in reader:
        entry = row["entry_id"]
        key = tuple(row[column] for column in ("record_type", "cohort", "camera", "clip", "track"))
        if entry not in definitions or entry in rows or definitions[entry] != key:
            raise ValueError(f"Incorrect or repeated track reference for {entry}")
        if None in row or None in row.values():
            raise ValueError(f"Invalid field count for {entry}")
        if key[0] == "gallery_crop" and (row["decision"] not in FLAGS or row["matched_gallery_ids"]):
            raise ValueError(f"Invalid crop flag for {entry}")
        rows[entry] = row
    if rows.keys() != definitions.keys():
        raise ValueError(f"Missing review rows: {', '.join(sorted(definitions.keys() - rows.keys()))}")
    return rows


def reconcile(query, rows):
    entry = query["id"]
    row = rows[entry]
    outcome = row["decision"]
    selected = row["matched_gallery_ids"].split("|") if row["matched_gallery_ids"] else []
    gallery = {view["id"]: view for view in query["gallery"]}
    flagged = {entry: rows[entry]["decision"] for entry in gallery if rows[entry]["decision"]}
    if outcome not in OUTCOMES or (outcome == "match" and not selected) or (outcome == "no_match" and selected):
        raise ValueError(f"Invalid review outcome for {entry}")
    if len(set(selected)) != len(selected) or set(selected) - gallery.keys() or set(selected) & flagged.keys():
        raise ValueError(f"Invalid match list for {entry}")

    retained = [key for key in gallery if key not in flagged]
    reason = QUERY_EXCLUSIONS.get(entry)
    if reason and "src is mixed track" not in row["notes"].casefold():
        raise ValueError(f"Expected source-track warning for {entry} is absent")
    if not retained:
        reason = "All candidate tracks were flagged."
    eligible = reason is None and outcome in {"match", "no_match"}
    sightings = []
    if eligible and outcome == "match":
        query_time = datetime.fromisoformat(query["images"][0]["stamp"])
        for key in selected:
            view = gallery[key]
            time = datetime.fromisoformat(view["images"][0]["stamp"])
            sightings.append({
                "id": key, "track": track(view), "estimated_time": time.isoformat(),
                "candidate_minus_query_seconds": round((time - query_time).total_seconds(), 3),
            })
    return {
        "id": entry,
        "query": track(query),
        "estimated_time": query["images"][0]["stamp"],
        "submitted_decision": outcome,
        "submitted_matches": selected,
        "notes": row["notes"],
        "verified_matches": sightings,
        "retained_gallery_ids": retained,
        "excluded_gallery": flagged,
        "usable_for_reviewed_gallery": eligible,
        "exclusion_reason": reason,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    submission = args.csv.read_bytes()
    published = (HANDOFF / "Review_manifest.json").read_bytes()
    manifest = json.loads(published)
    rows = read_rows(submission, manifest)
    cohorts = [
        {"id": cohort["id"], "route": cohort["name"],
         "queries": [reconcile(query, rows) for query in cohort["queries"]]}
        for cohort in manifest["cohorts"]
    ]
    outcomes = [query for cohort in cohorts for query in cohort["queries"]]
    summary = {
        "submitted_queries": dict(Counter(q["submitted_decision"] for q in outcomes)),
        "gallery_flags": dict(Counter(flag for q in outcomes for flag in q["excluded_gallery"].values())),
        "unflagged_candidates": sum(len(q["retained_gallery_ids"]) for q in outcomes),
        "usable_queries": dict(Counter(q["submitted_decision"] for q in outcomes if q["usable_for_reviewed_gallery"])),
        "usable_candidate_pairs": sum(len(q["retained_gallery_ids"]) for q in outcomes if q["usable_for_reviewed_gallery"]),
    }
    ledger = {
        "archive_sha256": sha256(submission).hexdigest(),
        "review_sha256": sha256(published).hexdigest(),
        "submitted_rows": len(rows),
        "scope": "Manual decisions cover only the displayed candidates. Gallery usability does not certify a physical-identity split.",
        "summary": summary,
        "cohorts": cohorts,
    }
    archive = HANDOFF / "SafeCity_ABC_Manual_Review.csv"
    if archive.exists() and archive.read_bytes() != submission:
        raise ValueError("A different review submission is already archived")
    if not archive.exists():
        archive.write_bytes(submission)
    output = HANDOFF / "Reviewed_identity_links.json"
    temporary = output.with_suffix(".tmp")
    temporary.write_text(json.dumps(ledger, indent=2) + "\n", encoding="utf-8")
    temporary.replace(output)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
