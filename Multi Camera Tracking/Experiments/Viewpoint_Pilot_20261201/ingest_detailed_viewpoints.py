"""Reconcile the detailed angle review and store its simplified labels."""
import argparse
from collections import Counter
import json
from pathlib import Path

from run_detailed_viewpoints import FINE, HERE, REVIEW, digest, key, records, validate, write

SOURCE = HERE / "Detailed_Viewpoint_Results.json"
SIMPLIFIED = {
    "front_only": "front_only",
    "front_left": "front_side",
    "front_right": "front_side",
    "front_oblique_unknown_side": "front_side",
    "left_side": "side_only",
    "right_side": "side_only",
    "side_unknown": "side_only",
    "rear_only": "rear_only",
    "rear_left": "rear_side",
    "rear_right": "rear_side",
    "rear_oblique_unknown_side": "rear_side",
    "uncertain": "uncertain",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("submission", type=Path)
    args = parser.parse_args()
    original = json.loads(SOURCE.read_text(encoding="utf-8"))
    reviewed, archive_hash = validate(
        args.submission, original, allowed_views=FINE, archive_name="SafeCity_Detailed_Viewpoint_Review.csv",
    )
    entries = []
    for case, track, photo in records(original):
        guess = photo["suggested_view"]
        human = reviewed[key(track, photo)]
        entries.append({
            "case": case, "entry": track["entry"], "camera": track["camera"],
            "clip": track["clip"], "track": track["track"], "frame": photo["frame"],
            "crop_sha256": photo["crop_sha256"],
            "detailed_guess": guess, "detailed_review": human,
            "simplified_guess": SIMPLIFIED[guess], "simplified_review": SIMPLIFIED[human],
            "prior_broad_review": photo["reviewed_coarse"],
        })
    summary = {
        "reviewed_crops": len(entries),
        "exact_detailed_agreements": sum(r["detailed_guess"] == r["detailed_review"] for r in entries),
        "simplified_agreements": sum(r["simplified_guess"] == r["simplified_review"] for r in entries),
        "broad_agreements": sum(FINE[r["detailed_guess"]] == FINE[r["detailed_review"]] for r in entries),
        "reviewed_label_counts": dict(Counter(r["simplified_review"] for r in entries)),
        "broad_label_changes_from_prior_review": sum(
            FINE[r["detailed_review"]] != r["prior_broad_review"] for r in entries
        ),
    }
    write(REVIEW / "Reviewed_viewpoints.json", {
        "archive_sha256": archive_hash, "detailed_suggestions_sha256": digest(SOURCE),
        "scope": "Manual views with left and right merged. Agreement uses the prior detailed output.",
        "summary": summary, "entries": entries,
    })
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
