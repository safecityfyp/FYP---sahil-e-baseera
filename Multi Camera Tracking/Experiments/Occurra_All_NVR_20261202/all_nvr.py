"""Merge occurrence indexes and run the larger, reviewed all-NVR Occurra test."""

import argparse
from collections import Counter, defaultdict
from pathlib import Path
import sys

import numpy as np
import polars as pl

HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "Occurra_Full_NVR_20261202"
ADDED = HERE / "New_NVRs"
sys.path.insert(0, str(BASE))
from index_tracks import ALL_RECORDERS, EXPECTED_WEIGHTS, PROJECT, check_vectors, read_json, sha256, write_json
from search_report import ALL_WINDOWS, END, EPOCH, EVIDENCE, HANDOFF, START, aggregate, catalog, html, key, markdown
from search_report import search, track_key

TOP_K = 10
COHORT_SIZE = 26
INDEXES = (BASE, ADDED)
SOURCES = dict(EVIDENCE)
REVIEW_GROUPS = (
    ("Main_Road_Review", "Main-road review"),
    ("ABC_Manual_Review", "A–C manual review"),
    ("Hard_Query_Gallery", "Hard query/gallery review"),
    ("A1_A4_Independent_Graph", "Independent graph gallery"),
)
PAIR_GROUPS = (
    ("A1_A4_Cross_Camera_Review", "A1–A4 cross-camera review"),
    ("A1_A4_Cross_Camera_Review_Round2", "A1–A4 cross-camera review, round 2"),
    ("A1_A4_Cross_NVR_Expansion", "A1–A4 cross-NVR expansion"),
)
for folder, _ in (*REVIEW_GROUPS, *PAIR_GROUPS, ("A1_A4_Independent_Gallery", "")):
    for filename in ("Reviewed_identity_links.json", "Review_manifest.json"):
        SOURCES[f"{folder}/{filename}"] = HANDOFF / folder / filename


def index_plan():
    audits = [read_json(folder / "Selection_Audit.json") for folder in INDEXES]
    assert all(a["inventory_sha256"] == sha256(PROJECT / "CropBatchStatus.csv") for a in audits)
    for folder, audit in zip(INDEXES, audits, strict=True):
        assert sha256(folder / "tracks.parquet") == audit["plan_sha256"]
    recorders = {recorder: counts for audit in audits for recorder, counts in audit["recorders"].items()}
    assert len(recorders) == sum(len(a["recorders"]) for a in audits) == 12
    assert set(recorders) == set(ALL_RECORDERS)
    total = dict(sum((Counter(a["total"]) for a in audits), Counter()))
    assert total["recordings"] == 247
    tables = [pl.read_parquet(folder / "tracks.parquet") for folder in INDEXES]
    joined = pl.concat([table.drop("embedding_row") for table in tables]).with_row_index("source_row")
    joined = joined.sort(["camera", "clip_stem", "track_id"])
    assert joined.select(pl.struct(["camera", "clip_stem", "track_id"]).n_unique()).item() == joined.height
    assert total["indexed"] == joined.height
    return joined, {
        "inventory_sha256": audits[0]["inventory_sha256"], "recorders": recorders, "total": total,
        "dropped_track_columns": audits[0]["dropped_track_columns"],
        "dropped_tracks": [t for a in audits for t in a["dropped_tracks"]],
        "missing_crop_columns": audits[0]["missing_crop_columns"],
        "missing_listed_crops": [c for a in audits for c in a["missing_listed_crops"]],
    }


def normalized_key(value):
    return track_key(value) if isinstance(value, dict) else (value[0], value[1], int(value[2]))


def reviewed_links():
    positive = []
    negative = []
    anchors = []
    for case in catalog():
        q = case["query"]
        anchors.append((case["id"], case["name"], case["source"], q))
        positive.extend((q, target, case["source"], case["id"]) for target in sorted(case["known"]))
        negative.extend((q, target) for target in sorted(case["different"]))

    for folder, source in REVIEW_GROUPS:
        location = HANDOFF / folder
        ledger = read_json(location / "Reviewed_identity_links.json")
        manifest = read_json(location / "Review_manifest.json")
        cards = {query["id"]: query for cohort in manifest["cohorts"] for query in cohort["queries"]}
        cases = ledger["queries"] if "queries" in ledger else [q for g in ledger["cohorts"] for q in g["queries"]]
        for case in cases:
            if not case["verified_matches"] or case.get("usable_for_reviewed_gallery") is False:
                continue
            identifier = case["id"]
            q = normalized_key(case["query"])
            card = cards[identifier]
            assert track_key(card) == q, identifier
            gallery = {hit["id"]: track_key(hit) for hit in card["gallery"]}
            matched_ids = set()
            anchors.append((identifier, f"Verified car {identifier}", source, q))
            for match in case["verified_matches"]:
                candidate = match if isinstance(match, str) else match["id"]
                matched_ids.add(candidate)
                if not isinstance(match, str):
                    assert gallery[candidate] == normalized_key(match["track"]), candidate
                positive.append((q, gallery[candidate], source, candidate))
            negative.extend((q, gallery[c]) for c in case["retained_gallery_ids"] if c not in matched_ids)

    for folder, source in PAIR_GROUPS:
        ledger = read_json(HANDOFF / folder / "Reviewed_identity_links.json")
        for record in ledger["judgments"]:
            if record["status"] not in ("accepted_positive", "accepted_negative"):
                continue
            q, hit = (normalized_key(record[x]) for x in ("query", "candidate"))
            if record["status"] == "accepted_positive":
                identifier = record.get("pair_id", record.get("query_id"))
                positive.append((q, hit, source, record.get("gallery_id", identifier)))
                anchors.append((identifier, f"Verified car {identifier}", source, q))
            else:
                negative.append((q, hit))

    folder = "A1_A4_Independent_Gallery"
    for record in read_json(HANDOFF / folder / "Reviewed_identity_links.json")["accepted_positive_links"]:
        q, hit = (normalized_key(record[x]) for x in ("query", "candidate"))
        positive.append((q, hit, "A1–A4 independent shared gallery", record["gallery_id"]))
        anchors.append((record["query_id"], f"Verified car {record['query_id']}", "A1–A4 independent shared gallery", q))
    return positive, negative, anchors


def freeze_cohort(plan, audit):
    available = {key(row): row["time_seconds"] for row in plan.iter_rows(named=True)}
    indexed_keys = set(available)
    dropped = {tuple(row[:3]) for row in audit["dropped_tracks"]}
    car_keys = indexed_keys | dropped
    assert not indexed_keys & dropped
    start, end = (START - EPOCH).total_seconds(), (END - EPOCH).total_seconds()
    positive, negative, anchors = reviewed_links()
    graph = defaultdict(set)
    evidence = defaultdict(list)
    for a, b, source, reference in positive:
        if a in car_keys and b in car_keys:
            graph[a].add(b)
            graph[b].add(a)
            evidence[a].append((a, b, source, reference))

    negative_graph = defaultdict(set)
    for a, b in negative:
        if a in car_keys and b in car_keys:
            negative_graph[a].add(b)
            negative_graph[b].add(a)

    claimed = set()
    chosen = []
    conflicts = []
    for identifier, name, source, anchor in anchors:
        if anchor not in graph or anchor in claimed:
            continue
        cluster = {anchor}
        visit = [anchor]
        while visit:
            neighbours = graph[visit.pop()] - cluster
            cluster.update(neighbours)
            visit.extend(neighbours)
        rejected = set().union(*(negative_graph[a] for a in cluster))
        if cluster & rejected:
            conflicts.append({"case": identifier, "conflicting_keys": sorted(cluster & rejected)})
            claimed.update(cluster)
            continue
        if len({a[0] for a in cluster & indexed_keys}) < 2:
            continue
        if anchor not in available or not start <= available[anchor] < end:
            continue
        # Honor the original, reviewed query image when one exists in the shared time span.
        claimed.update(cluster)
        chosen.append({
            "id": identifier, "name": name, "source": source, "query": anchor,
            "known": sorted(cluster - {anchor}), "different": sorted(rejected),
            "positive_evidence": sorted(set(item for a in cluster for item in evidence[a])),
        })
        if len(chosen) == COHORT_SIZE:
            break
    assert 20 <= len(chosen) <= 30
    assert len({c["id"] for c in chosen}) == len(chosen)
    write_json(HERE / "Cohort.json", {
        "scope": "One query per connected component of reviewed same-car links. No ranking scores used for selection.",
        "cases": chosen, "conflicted_components_held": conflicts,
        "sources": {n: {"path": p.relative_to(PROJECT).as_posix(), "sha256": sha256(p)}
                    for n, p in SOURCES.items()},
    })
    return chosen


def combine(plan, audit):
    shards = [read_json(folder / "Index_Manifest.json") for folder in INDEXES]
    vectors = []
    for folder, manifest in zip(INDEXES, shards, strict=True):
        index_path = folder / manifest["embedding_index"]
        assert EXPECTED_WEIGHTS == manifest["weights_sha256"]
        assert sha256(folder / manifest["track_index"]) == manifest["track_sha256"]
        assert sha256(index_path) == manifest["embeddings_sha256"]
        vectors.append(np.load(index_path, allow_pickle=False, mmap_mode="r"))
    merged = np.concatenate(vectors)[plan["source_row"].to_numpy()]
    assert check_vectors(merged, plan.height)
    tracks = plan.drop("source_row").with_row_index("embedding_row")
    parquet = HERE / "tracks.parquet"
    staged = parquet.with_suffix(".tmp")
    tracks.write_parquet(staged)
    staged.replace(parquet)
    array = HERE / "embeddings.npy"
    staged = array.with_suffix(".tmp")
    with staged.open("wb") as handle:
        np.save(handle, merged, allow_pickle=False)
    staged.replace(array)
    audit["plan_sha256"] = sha256(parquet)
    write_json(HERE / "Selection_Audit.json", audit)
    write_json(HERE / "Index_Manifest.json", {
        "track_index": parquet.name, "embedding_index": array.name, "row_count": len(merged),
        "shape": list(merged.shape), "dtype": str(merged.dtype), "coverage": list(ALL_RECORDERS),
        "track_sha256": audit["plan_sha256"], "embeddings_sha256": sha256(array),
        "weights_sha256": EXPECTED_WEIGHTS, "model": shards[0]["model"], "pooling": shards[0]["pooling"],
        "selection_audit": "Selection_Audit.json",
        "source_indexes": [{"path": folder.relative_to(PROJECT).as_posix(), "coverage": manifest["coverage"],
                            "tracks": manifest["row_count"], "track_sha256": manifest["track_sha256"],
                            "embeddings_sha256": manifest["embeddings_sha256"]}
                           for folder, manifest in zip(INDEXES, shards, strict=True)],
        "new_workers": shards[1]["workers"],
    })
    print(f"Combined and verified {len(merged):,} track vectors across all NVRs.", flush=True)


def report():
    index = read_json(HERE / "Index_Manifest.json")
    cohort = read_json(HERE / "Cohort.json")
    audit = read_json(HERE / "Selection_Audit.json")
    plan = pl.read_parquet(HERE / "tracks.parquet")
    assert sha256(HERE / "tracks.parquet") == index["track_sha256"]
    assert sha256(HERE / "embeddings.npy") == index["embeddings_sha256"]
    vectors = np.load(HERE / "embeddings.npy", allow_pickle=False, mmap_mode="r")
    assert plan.height == len(vectors) and check_vectors(vectors, len(vectors))
    rows = plan.to_dicts()
    cases = [{**c, "query": tuple(c["query"]), "known": set(map(tuple, c["known"])),
              "different": set(map(tuple, c["different"]))} for c in cohort["cases"]]
    results = search(cases, rows, vectors, audit, top_k=TOP_K, all_recorded_times=True)
    coverage = {}
    for nvr in ALL_RECORDERS:
        coverage[nvr] = {"indexed": audit["recorders"][nvr]["indexed"]}
        for mode in ALL_WINDOWS:
            counts = [c["windows"][mode]["gallery_by_recorder"].get(nvr, 0) for c in results]
            coverage[nvr][mode] = [min(counts), max(counts)]
    data = {
        "index_sha256": index["embeddings_sha256"], "selection": audit["total"], "top_k": TOP_K,
        "windows": ALL_WINDOWS, "gallery_time_local_estimate": [START.isoformat(), END.isoformat()],
        "short_window_seconds": 900, "same_camera_exclusion_seconds": 30,
        "cohort_sha256": sha256(HERE / "Cohort.json"),
        "cohort_note": "One query was chosen per connected group of previously verified same-car links. "
                       "The groups share no track keys. Separate groups could include an unlinked repeat visit.",
        "recorder_coverage": coverage,
        "verified_dropped": [{"query": c["id"], **t} for c in results for t in c["targets"]
                             if t["embedding_row"] is None],
        "summary": aggregate(results, ALL_WINDOWS, TOP_K), "queries": results,
    }
    write_json(HERE / "Results.json", data)
    (HERE / "Results.md").write_text(markdown(data), encoding="utf-8")
    (HERE / "Contact_Sheet.html").write_text(html(data, rows), encoding="utf-8")
    print(f"Completed three exact top-{TOP_K} rankings for {len(cases)} verified identity groups.")
    for mode, result in data["summary"].items():
        print(mode, result["queries_with_known_top10"], "queries with known top-10", result["known_at_10"],
              "/", result["known_total"], "known tracks")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("cohort", "combine", "report"))
    command = parser.parse_args().command
    if command == "report":
        report()
        return
    plan, audit = index_plan()
    if command == "combine":
        combine(plan, audit)
        return
    cases = freeze_cohort(plan, audit)
    row_keys = {key(row) for row in plan.iter_rows(named=True)}
    for case in cases:
        present = sum(target in row_keys for target in case["known"])
        print(case["id"], case["query"][0], len(case["known"]), "known", present, "indexed", case["source"])


if __name__ == "__main__":
    main()
