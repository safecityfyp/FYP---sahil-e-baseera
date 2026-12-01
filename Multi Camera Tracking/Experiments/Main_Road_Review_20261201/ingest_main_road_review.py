"""Record manual track matches and preserve matched frames from mixed tracks."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
HANDOFF = HERE.parents[1] / "Handoff" / "Main_Road_Review"
sys.path.insert(0, str(HERE.parent / "ABC_Manual_Review_20261201"))
from ingest_review import read_rows, reconcile, track

MIXED_MATCHES = {
    "MR2-Q01": "MR2-Q01-G05",
    "MR2-Q02": "MR2-Q02-G03",
    "MR2-Q03": "MR2-Q03-G05",
}


def frame_matches(query, candidate):
    if len(query["images"]) != 2 or len(candidate["images"]) != 2:
        raise ValueError(f"{query['id']} needs two displayed frames per track")
    return [
        {"display_position": position, "query_frame": first, "candidate_frame": second}
        for position, (first, second) in enumerate(zip(query["images"], candidate["images"], strict=True), 1)
    ]


def review_query(query, rows):
    result = reconcile(query, rows)
    mixed_id = MIXED_MATCHES.get(query["id"])
    if mixed_id:
        if result["submitted_matches"] != [mixed_id] or "mixed" not in result["notes"].casefold():
            raise ValueError(f"The mixed-track evidence for {query['id']} differs from the review")
        candidate = next(view for view in query["gallery"] if view["id"] == mixed_id)
        result["usable_for_reviewed_gallery"] = False
        result["exclusion_reason"] = "Reviewer reported two distinct vehicles in both tracks."
        result["verified_matches"] = []
        result["retained_gallery_ids"].remove(mixed_id)
        result["excluded_gallery"][mixed_id] = "mixed_track_reported_in_query_notes"
        result["manual_frame_evidence"] = {
            "candidate_id": mixed_id,
            "candidate_track": track(candidate),
            "pairs": frame_matches(query, candidate),
            "scope": "Reviewer matched crops by position in the review. Physical identities remain to be separated.",
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("submission", type=Path)
    args = parser.parse_args()
    csv_bytes = args.submission.read_bytes()
    manifest_bytes = (HANDOFF / "Review_manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    rows = read_rows(csv_bytes, manifest)
    groups = [
        {"id": c["id"], "route": c["name"], "queries": [review_query(query, rows) for query in c["queries"]]}
        for c in manifest["cohorts"]
    ]
    queries = [q for group in groups for q in group["queries"]]
    usable = [q for q in queries if q["usable_for_reviewed_gallery"]]
    triplets = [
        q["id"] for q in usable if len({m["track"][0] for m in q["verified_matches"]}) == 2
    ]
    summary = {
        "submitted_rows": len(rows),
        "submitted_match_queries": sum(q["submitted_decision"] == "match" for q in queries),
        "submitted_matching_tracks": sum(len(q["submitted_matches"]) for q in queries),
        "usable_queries": len(usable),
        "usable_candidate_pairs": sum(len(q["retained_gallery_ids"]) for q in usable),
        "clean_matched_track_links": sum(len(q["verified_matches"]) for q in usable),
        "three_camera_queries": triplets,
        "mixed_query_candidate_pairs": sum("manual_frame_evidence" in q for q in queries),
        "manual_frame_links_in_mixed_tracks": sum(
            len(q.get("manual_frame_evidence", {}).get("pairs", ())) for q in queries
        ),
    }
    ledger = {
        "archive_sha256": sha256(csv_bytes).hexdigest(),
        "review_sha256": sha256(manifest_bytes).hexdigest(),
        "scope": "Human decisions on graph- and Occurra-nominated candidates. Clean links do not certify a distinct physical-identity split.",
        "summary": summary,
        "cohorts": groups,
    }
    archive = HANDOFF / "SafeCity_Main_Road_Review.csv"
    if archive.exists() and archive.read_bytes() != csv_bytes:
        raise ValueError("A different review submission is already archived")
    if not archive.exists():
        archive.write_bytes(csv_bytes)
    destination = HANDOFF / "Reviewed_identity_links.json"
    temporary = destination.with_suffix(".tmp")
    temporary.write_text(json.dumps(ledger, indent=2) + "\n", encoding="utf-8")
    temporary.replace(destination)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
