"""Reconcile the hard-case review and prepare an audit of query track views."""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageOps

from build_hard_gallery import HERE, HANDOFF, OUTPUT, digest, make_exclusions, path_from_uri

sys.path.insert(0, str(HERE.parent / "ABC_Manual_Review_20261201"))
from ingest_review import read_rows, reconcile, track

SUBMISSION = "SafeCity_Hard_Query_Gallery_Review.csv"
MIXED = ("HQ1-Q01", "HQ1-Q01-G04")
LEDGER = OUTPUT / "Reviewed_identity_links.json"
PUBLISHED = OUTPUT / "Review_manifest.json"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, value):
    staged = path.with_suffix(".tmp")
    staged.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    staged.replace(path)


def crop_rows(view):
    source = path_from_uri(view["images"][0]["path"])
    clip = source.parents[3]
    with (clip / "Data" / "crops.csv").open(newline="", encoding="utf-8-sig") as file:
        return [
            {"frame": int(r["frame_index"]), "path": str(clip / r["path"]),
             "estimated_time": r["estimated_recording_time"], "quality_score": float(r["quality_score"])}
            for r in csv.DictReader(file) if int(r["track_id"]) == view["track"]
        ]


def ingest(file):
    payload = file.read_bytes()
    manifest = load(PUBLISHED)
    rows = read_rows(payload, manifest)
    old_keys, _, _ = make_exclusions()
    views = {v["id"]: v for c in manifest["cohorts"] for q in c["queries"] for v in (q, *q["gallery"])}
    current_keys = {track(view) for view in views.values()}
    if len(views) != len(current_keys) or old_keys & current_keys:
        raise ValueError("A reviewed track repeats in this gallery or an earlier review")
    results = []
    for c in manifest["cohorts"]:
        for query in c["queries"]:
            row = reconcile(query, rows)
            if query["id"] == MIXED[0]:
                candidate = MIXED[1]
                if candidate not in row["submitted_matches"] or "mixed" not in row["notes"].casefold():
                    raise ValueError("The submitted mixed-track note has changed")
                row["verified_matches"] = [m for m in row["verified_matches"] if m["id"] != candidate]
                row["retained_gallery_ids"].remove(candidate)
                row["excluded_gallery"][candidate] = "mixed_track_reported_in_query_notes"
                row["frame_only_evidence"] = {
                    "candidate": candidate,
                    "candidate_track": track(views[candidate]),
                    "first_reviewed_crop": views[candidate]["images"][0],
                }
                if not row["verified_matches"]:
                    row["usable_for_reviewed_gallery"] = False
                    row["exclusion_reason"] = "Only mixed-track evidence was confirmed."
            row["cohort"] = c["id"]
            results.append(row)
    archive = OUTPUT / SUBMISSION
    if archive.exists() and archive.read_bytes() != payload:
        raise ValueError("A different submission is already archived")
    if not archive.exists():
        archive.write_bytes(payload)
    ledger = {
        "review_sha256": digest(PUBLISHED), "archive_sha256": sha256(payload).hexdigest(),
        "rows": len(rows), "checked_track_keys": len(current_keys),
        "prior_track_keys_checked": len(old_keys),
        "physical_identity_status": "No earlier reviewed track keys. Physical identity separation needs audit before training.",
        "queries": results,
    }
    write(LEDGER, ledger)
    eligible = [q for q in results if q["usable_for_reviewed_gallery"]]
    prepare_audit(eligible, views)
    print("rows", len(rows), "usable", len(eligible), "links", sum(len(q["verified_matches"]) for q in eligible),
          "gallery pairs", sum(len(q["retained_gallery_ids"]) for q in eligible))


def tile(draw, sheet, path, caption, index, columns):
    width, height = 172, 145
    x, y = (index % columns) * width + 3, (index // columns) * height
    with Image.open(path) as source:
        photo = ImageOps.contain(source.convert("RGB"), (width - 6, height - 23))
        sheet.paste(photo, (x, y + 18))
    draw.text((x, y + 3), caption, fill="#152a37")


def prepare_audit(queries, views):
    staged = {}
    for start in range(0, len(queries), 6):
        group = queries[start:start + 6]
        sheet = Image.new("RGB", (8 * 172, len(group) * 145), "#e2eaef")
        draw = ImageDraw.Draw(sheet)
        for ri, q in enumerate(group):
            view = views[q["id"]]
            rows = crop_rows(view)
            anchor = view["images"][0]["frame"]
            for ci, photo in enumerate(rows):
                info = f"{q['id']} {photo['frame']}{'*' if photo['frame'] == anchor else ''}"
                tile(draw, sheet, photo["path"], info, 8 * ri + ci, 8)
            staged[q["id"]] = {"anchor": anchor, "crops": rows}
        sheet.save(HERE / f"Query_Audit_{start // 6 + 1}.jpg", quality=91)
    links = [v for q in queries if q["verified_matches"] for v in
             (q["id"], *(p["id"] for p in q["verified_matches"]))]
    sheet = Image.new("RGB", (8 * 172, ((len(links) + 7) // 8) * 145), "#e2eaef")
    draw = ImageDraw.Draw(sheet)
    for i, key in enumerate(links):
        view = views[key]
        tile(draw, sheet, path_from_uri(view["images"][0]["path"]), key, i, 8)
    sheet.save(HERE / "Identity_Audit.jpg", quality=91)
    write(HERE / "Query_Crop_Index.json", staged)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("submission", type=Path)
    ingest(parser.parse_args().submission)
