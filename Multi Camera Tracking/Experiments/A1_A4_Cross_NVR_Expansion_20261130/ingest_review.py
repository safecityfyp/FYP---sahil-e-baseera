"""Validate and reconcile the submitted A1–A4 cross-NVR identity review."""

import argparse
import csv
import hashlib
import io
import json
from collections import Counter, defaultdict
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[2]
HANDOFF = PROJECT / "Handoff"
FOLDER = HANDOFF / "A1_A4_Cross_NVR_Expansion"
FIELDS = ("gallery_id query_id query_camera query_clip query_track candidate_camera candidate_clip "
          "candidate_track decision crop_quality notes").split()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def key(view):
    return view["camera"], view["clip"], int(view["track"])


def load_json(file):
    return json.loads(file.read_text(encoding="utf-8-sig"))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def accepted_prior_pairs():
    for folder in ("A1_A4_Cross_Camera_Review", "A1_A4_Cross_Camera_Review_Round2"):
        ledger = load_json(HANDOFF / folder / "Reviewed_identity_links.json")
        for row in ledger["judgments"]:
            if row["status"] in {"accepted_positive", "accepted_negative"}:
                yield row["pair_id"], key(row["query"]), key(row["candidate"]), row["status"]
    pilot = load_json(HANDOFF / "A1_A4_ReID_Gallery_Pilot" / "Frozen_Pilot_Manifest.json")
    for case in pilot["cases"]:
        for row in case["gallery"]:
            if not row["excluded_reason"]:
                status = "accepted_positive" if row["decision"] == "same" else "accepted_negative"
                yield row["id"], key(case["query"]), key(row["sighting"]), status


def verify_and_group(judgments, corroborated):
    prior = list(accepted_prior_pairs())
    combined = prior + [(row["gallery_id"], key(row["query"]), key(row["candidate"]), row["status"])
                        for row in judgments if row["status"] in {"accepted_positive", "accepted_negative"}]
    combined += [(row["id"], key(row["a"]), key(row["b"]), "accepted_positive") for row in corroborated]
    groups = {}

    def root(track):
        groups.setdefault(track, track)
        while groups[track] != track:
            track = groups[track]
        return track

    for _, query, candidate, disposition in combined:
        if disposition == "accepted_positive":
            groups[root(candidate)] = root(query)
    for label, query, candidate, disposition in combined:
        if disposition == "accepted_negative":
            require(root(query) != root(candidate), f"Positive and negative paths contradict at {label}")

    controls = load_json(HANDOFF / "A1_A4_Cross_Camera_Review" / "Review_manifest.json")["known_drive"]
    control_roots = {root(key(v)) for v in controls}
    snapshots = defaultdict(lambda: {"links": [], "tracks": set()})
    for row in judgments:
        if row["status"] == "accepted_positive":
            query, target = key(row["query"]), key(row["candidate"])
            group = root(query)
            require(group not in control_roots, f"Reference-drive vehicle entered new group {row['gallery_id']}")
            snapshots[group]["links"].append(row["gallery_id"])
            snapshots[group]["tracks"].update([query, target])
    for row in corroborated:
        group = root(key(row["a"]))
        require(group in snapshots, "Corroborated link has no reviewed group")
        snapshots[group]["links"].append(row["id"])
        snapshots[group]["tracks"].update([key(row["a"]), key(row["b"])])
    return [{"identity_group": "XN-ID-" + str(i).zfill(2),
             "confirmed_expansion_links": data["links"], "track_keys": sorted(data["tracks"])}
            for i, data in enumerate(snapshots.values(), 1)]


def disposition(item, decision, quality):
    query = item[:4]
    if query == "XN15":
        return "held_mixed_query", "Both source crops show different vehicles under one query track."
    if item == "XN04-04":
        return "held_mixed_candidate", "A2-D07 track 1440 switches between two white Altos in the source passage."
    if item == "XN04-02":
        return "held_identity_unresolved", "Foliage obscures decisive cues on the trailing Alto. Nearby mixed track 1440 is not corroboration."
    if item == "XN17-01":
        require(decision == "same" and quality == "usable", "Expected original XN17-01 label for reviewed correction")
        return "accepted_negative", "Reviewer note says the cars differ. Front and rear plates in the crops visibly differ."
    if quality == "mixed_track":
        return "held_mixed_candidate", "Reviewer marked the candidate track as mixed."
    if quality != "usable":
        return "held_crop_quality", f"Reviewer marked crop quality as {quality}."
    if decision == "uncertain":
        return "held_identity_unresolved", "Reviewer marked identity as uncertain."
    status = "accepted_positive" if decision == "same" else "accepted_negative"
    evidence = {
        "XN04-05": "Matching rear-window decals and plate corroborate the return sighting.",
        "XN09-02": "Reviewer verified identity and noted motion blur.",
        "XN21-02": "Reviewer verified identity. Dusk motion blur and headlight glare limit independently readable details.",
    }
    return status, evidence.get(item, "Reviewer judgment with at least one usable crop.")


def reconcile(submitted):
    manifest_bytes = (FOLDER / "Review_manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    expected = {entry["id"]: (case, entry) for case in manifest["cases"] for entry in case["gallery"]}
    seen = set()
    cases = defaultdict(list)
    judgments = []
    reader = csv.DictReader(io.StringIO(submitted.decode("utf-8-sig"), newline=""))
    require(reader.fieldnames == FIELDS, "The CSV columns differ from the exported review format")
    for row in reader:
        item = row["gallery_id"]
        require(None not in row and None not in row.values(), f"Malformed row for {item}")
        require(item in expected and item not in seen, f"Unknown or duplicate gallery ID {item}")
        seen.add(item)
        case, entry = expected[item]
        query, target = case["query"], entry["sighting"]
        require(query["camera"].split("-")[0] != target["camera"].split("-")[0],
                f"Non-cross-NVR review comparison {item}")
        require(row["query_id"] == case["id"], f"Query ID mismatch for {item}")
        for prefix, view in (("query", query), ("candidate", target)):
            check = (row[f"{prefix}_camera"], row[f"{prefix}_clip"], int(row[f"{prefix}_track"]))
            require(check == key(view), f"{prefix} track mismatch for {item}")
        decision, quality = row["decision"], row["crop_quality"]
        require(decision in {"same","different","uncertain"}, f"Missing or invalid decision for {item}")
        require(quality in {"usable","partial","blurry","mixed_track","uncertain"},
                f"Missing or invalid crop quality for {item}")
        status, reason = disposition(item, decision, quality)
        preferred = 1 if item in {"XN19-05", "XN21-03"} else 0
        require(preferred < len(target["images"]), f"No preferred alternate image for {item}")
        judgment = {"gallery_id": item, "query_id": case["id"], "class": case["vehicle_class"],
                    "submitted_decision": decision, "submitted_crop_quality": quality, "submitted_notes": row["notes"],
                    "status": status, "basis": reason, "query": query, "candidate": target,
                    "preferred_candidate_image_index": preferred, "nomination": entry["nomination"],
                    "estimated_delta_s": entry["estimated_delta_s"]}
        judgments.append(judgment)
        cases[case["id"]].append(judgment)
    require(set(expected) == seen, f"Incomplete review export. Missing {len(set(expected)-seen)} rows")

    case_summary = []
    for label, rows in cases.items():
        count = Counter(row["status"] for row in rows)
        positives = count["accepted_positive"]
        negatives = count["accepted_negative"]
        if positives:
            status = "has_confirmed_cross_nvr_match"
        elif negatives == len(rows):
            status = "all_five_confirmed_different"
        else:
            status = "incomplete_shortlist_due_to_held_entries"
        route = sorted({rows[0][side]["camera"].split("-")[0] for side in ("query", "candidate")})
        case_summary.append({"query_id": label, "class": rows[0]["class"], "nvr_pair": route,
                             "positive_links": positives, "negative_links": negatives,
                             "held_pairs": len(rows) - positives - negatives, "status": status})

    a = expected["XN04-05"][0]["query"]
    b = expected["XN07-04"][1]["sighting"]
    extra = [{"id": "XN-X01", "a": a, "b": b,
              "basis": "Rear plate, rear-window decals and trim match across the archived crops. XN07-04 remains a different vehicle relative to the XN07 pickup query."}]
    group = verify_and_group(judgments, extra)
    status_counts = Counter(row["status"] for row in judgments)
    raw_counts = Counter(row["submitted_decision"] for row in judgments)
    return {
        "scope": "Human-reviewed discovery batch. An all-different shortlist documents only the five inspected candidates.",
        "review_manifest_sha256": sha(manifest_bytes),
        "review_csv_sha256": sha(submitted),
        "counts": status_counts,
        "raw_decisions": raw_counts,
        "query_counts": Counter(case["status"] for case in case_summary),
        "track_audit": [
            {"case": "XN04", "source": expected["XN04-04"][1]["sighting"]["source"],
             "clip": "D07_20261009162820", "camera": "A2-D07", "ambiguous_track_ids": [1439, 1440],
             "elapsed_s": [1635.22, 1635.42, 1636.62, 1637.02, 1638.82, 1639.22],
             "finding": "1439 and 1440 target distinct cars at the start, and 1440 attaches to the trailing car after foliage."},
            {"case": "XN15", "finding": "Two shown query frames belong to different cars. All comparisons held."},
            {"case": "XN17", "finding": "Preserved the raw dropdown and used the reviewer's explicit plate mismatch note, supported by the crop inspection."},
        ],
        "corroborated_cross_case_links": extra,
        "new_identity_groups": group,
        "queries": case_summary,
        "judgments": judgments,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    submitted = args.csv.read_bytes()
    result = reconcile(submitted)
    archive = FOLDER / "SafeCity_A1_A4_Cross_NVR_Expansion_Review.csv"
    if archive.exists():
        require(archive.read_bytes() == submitted, f"Archive already has a different submission: {archive}")
    else:
        archive.write_bytes(submitted)
    result["review_csv"] = archive.name
    output = FOLDER / "Reviewed_identity_links.json"
    temp = output.with_suffix(".tmp")
    temp.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(output)
    print("Judgments:", dict(result["counts"]))
    print("Queries:", dict(result["query_counts"]))
    print("Identity groups:", len(result["new_identity_groups"]))
    for query in result["queries"]:
        print(query["query_id"], "/".join(query["nvr_pair"]), query["class"], query["status"],
              query["positive_links"], query["negative_links"], query["held_pairs"])


if __name__ == "__main__":
    main()
