"""Prepare a bounded Cat B development split from earlier manual reviews."""
from hashlib import file_digest
import json
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
HANDOFF = PROJECT / "Handoff"
MANIFEST = HERE / "Pilot_Split.json"
RESERVED = HANDOFF / "Hard_Query_Gallery" / "Review_manifest.json"
RESERVED_INPUTS = HERE.parent / "Hard_Query_Gallery_20261201" / "Frozen_Reviewed_Gallery.json"
TRAINING = ("A1_A4_Independent_Graph",)
VALIDATION = ("ABC_Manual_Review", "Main_Road_Review")
ABC_VALIDATION = {"AC4-Q01", "AC4-Q03"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path):
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


def save(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def track(view):
    return view["camera"], view["clip"], int(view["track"])


def views(doc):
    return {v["id"]: v for cohort in doc["cohorts"] for q in cohort["queries"] for v in (q, *q["gallery"])}


def view_record(view, count):
    paths = []
    for item in view["images"][:count]:
        url = urlsplit(item["path"])
        if url.scheme != "file" or url.netloc:
            raise ValueError("Expected a local original crop")
        path = Path(url2pathname(url.path)).resolve(strict=True)
        paths.append({"path": str(path), "frame": item["frame"], "sha256": digest(path)})
    if not paths:
        raise ValueError(f"No evidence for {view['id']}")
    return {"key": list(track(view)), "images": paths}


def load_batch(folder, training):
    base = HANDOFF / folder
    review_file = base / "Review_manifest.json"
    ledger_file = base / "Reviewed_identity_links.json"
    ledger = read(ledger_file)
    if digest(review_file) != ledger["review_sha256"]:
        raise ValueError(f"Published review has changed for {folder}")
    entries = views(read(review_file))
    rows = ledger.get("queries") or [r for c in ledger["cohorts"] for r in c["queries"]]
    cases = []
    for row in rows:
        if training and row["status"] != "match":
            continue
        if not training and (not row["usable_for_reviewed_gallery"]
                             or (folder == "ABC_Manual_Review" and row["id"] not in ABC_VALIDATION)):
            continue
        query = entries[row["id"]]
        matches = {g["id"] if isinstance(g, dict) else g for g in row["verified_matches"]}
        gallery = []
        for candidate_id in row["retained_gallery_ids"]:
            candidate = entries[candidate_id]
            matched = candidate_id in matches
            if matched and candidate["camera"] == query["camera"]:
                continue
            gallery.append({
                "id": candidate_id, "match": matched,
                **view_record(candidate, 2 if training and matched else 1),
            })
        expect_match = bool(matches)
        if not gallery or (expect_match and not any(g["match"] for g in gallery)):
            raise ValueError(f"Expected usable cross-camera gallery for {row['id']}")
        if training and all(g["match"] for g in gallery):
            raise ValueError(f"Training query has no reviewed lookalikes: {row['id']}")
        cases.append({
            "id": row["id"], "source": folder, "status": "match" if expect_match else "no_match",
            "query": view_record(query, 2 if training else 1), "gallery": gallery,
        })
    return cases, {"review_sha256": digest(review_file), "labels_sha256": digest(ledger_file)}


def tracks(cases):
    return {tuple(v["key"]) for q in cases for v in [q["query"], *q["gallery"]]}


def crop_hashes(cases):
    return {image["sha256"] for q in cases for v in [q["query"], *q["gallery"]] for image in v["images"]}


def assemble():
    selected, history = {}, {}
    for label, names in (("training", TRAINING), ("development_validation", VALIDATION)):
        selected[label] = []
        for folder in names:
            cases, source = load_batch(folder, training=label == "training")
            selected[label].extend(cases)
            history[folder] = source
    training, validation = selected["training"], selected["development_validation"]
    holdout = {track(v) for v in views(read(RESERVED)).values()}
    frozen = read(RESERVED_INPUTS)
    if frozen["source_review_sha256"] != digest(RESERVED):
        raise ValueError("Reserved review and frozen inputs differ")
    holdout_hashes = {v["sha256"] for v in frozen["paths"].values()}
    fit_hashes, validation_hashes = crop_hashes(training), crop_hashes(validation)
    if (tracks(training) & tracks(validation) or fit_hashes & validation_hashes
            or holdout & (tracks(training) | tracks(validation))
            or holdout_hashes & (fit_hashes | validation_hashes)):
        raise ValueError("A crop or track crosses pilot data partitions")
    counts = {
        label: {"queries": len(group), "tracks": len(tracks(group)), "crops": len(crop_hashes(group)),
                "match_queries": sum(q["status"] == "match" for q in group)}
        for label, group in selected.items()
    }
    output = {
        "scope": "Development pipeline check on older reviews. Tracks and crop hashes are disjoint where checked. This split is not eligible as a final identity-disjoint evaluation.",
        "latest_hard_gallery": {
            "review_sha256": digest(RESERVED), "excluded_tracks": len(holdout),
            "use": "Metadata reservation only. No gallery images encoded or scored.",
        },
        "review_sources": history,
        "counts": counts,
        **selected,
    }
    if MANIFEST.exists() and read(MANIFEST) != output:
        raise ValueError("Existing pilot split differs from the review inputs")
    if not MANIFEST.exists():
        save(MANIFEST, output)
    return output


if __name__ == "__main__":
    print(json.dumps(assemble()["counts"], indent=2))
