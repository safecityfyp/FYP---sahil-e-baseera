"""Replay fixed verified queries and publish the blind review of fresh top-five results."""

from collections import Counter
from copy import deepcopy
from hashlib import sha256 as text_sha256
import json
from time import perf_counter
from urllib.parse import unquote

import numpy as np

from search import (
    DISCOVERY, GRAPH, HANDOFF, HERE, REFERENCE, WEIGHT, RecordedSearch, key, load, ranked, sha256,
)

OUTPUT = HANDOFF / "A1_A4_Graph_Search_Review"
INDEPENDENT = HANDOFF / "A1_A4_Independent_Gallery"
DISCOVERY_LABELS = DISCOVERY / "Reviewed_identity_links.json"
INDEPENDENT_LABELS = INDEPENDENT / "Reviewed_identity_links.json"
BUDGET = 5
CHECKPOINTS = (1, 5, 10, 25, 50)
MODES = ("appearance", "graph")


def known_labels(seed, judgments, links, fixed):
    same = {key(v) for v in (*seed["anchors"], *seed.get("control", []))}
    checked = {}
    for row in judgments:
        if row["query_id"] != seed["id"]:
            continue
        candidate = key(row["candidate"])
        checked[candidate] = row["status"]
        if row["status"] == "verified_same":
            same.add(candidate)
    pairs = [(key(row["query"]), key(row["candidate"])) for row in links]
    changed = True
    while changed:
        old = len(same)
        for a, b in pairs:
            if a in same or b in same:
                same.update((a, b))
        changed = len(same) != old
    different = {candidate for candidate, label in checked.items() if label == "different_vehicle"}
    for cohort in fixed["cohorts"]:
        keys = {label: key(fixed["inputs"][label]) for label in (*[q["id"] for q in cohort["queries"]], *cohort["gallery"])}
        for q in cohort["queries"]:
            if keys[q["id"]] in same:
                different.update(keys[g] for g in cohort["gallery"] if g not in q["matches"])
    if same & different:
        raise ValueError(f"Conflicting identity evidence for {seed['id']}: {same & different}")
    return same, different, checked


def public_view(search, sighting):
    view = deepcopy(sighting)
    for item, field in [(view, "source"), *((im, "path") for im in view["images"])]:
        path = (DISCOVERY / unquote(item[field])).resolve(strict=True)
        item[field] = path.as_uri()
    place = search.graph.cameras.get(view["camera"], {})
    view["site"] = place.get("site_id") or "Site unmapped"
    if view["camera"] == "A2-D04":
        view["site"] += " / Exit gate"
    return view


def summarize(cases):
    rows = [t for case in cases for t in case["targets"]]
    return {
        "queries": len(cases),
        "known_targets": len(rows),
        "indexed_targets": sum(t["indexed"] for t in rows),
        "modes": {
            mode: {
                "global_top_k": {k: sum(t["indexed"] and t[mode]["rank"] <= k for t in rows) for k in CHECKPOINTS},
                "within_camera_top_k": {
                    k: sum(t["indexed"] and t[mode]["camera_rank"] <= k for t in rows) for k in (1, 5)
                },
                "top_5_labels": dict(sum((Counter(c["top"][mode]["labels"]) for c in cases), Counter())),
            } for mode in MODES
        },
    }


def one_case(search, seed, labels):
    same, different, checked = labels
    query_key = key(seed["anchors"][0])
    targets = sorted({t for t in same if t[0] != query_key[0]})

    started = perf_counter()
    query, appearance, prior, delta, aligned, routes, allowed = search.score(query_key)
    scores = {"appearance": appearance, "graph": appearance + WEIGHT * prior}
    orders = {mode: ranked(values, allowed) for mode, values in scores.items()}
    elapsed = 1_000 * (perf_counter() - started)
    positions = {}
    for mode, indices in orders.items():
        ranks = np.zeros(search.n, dtype=int)
        ranks[indices] = np.arange(1, len(indices) + 1)
        positions[mode] = ranks
    details = []
    for target in targets:
        idx = search.keys.get(target)
        if idx is None:
            details.append({"track_key": target, "indexed": False})
            continue
        hit = search.hit(idx, appearance, prior, delta, aligned, routes, WEIGHT)
        hit.update({"track_key": target, "indexed": True})
        for mode in MODES:
            ranks = positions[mode]
            camera_rows = search.by_camera[target[0]]
            hit[mode] = {"rank": int(ranks[idx]), "camera_rank": int(np.sum(ranks[camera_rows] < ranks[idx])) + 1}
        details.append(hit)

    top = {}
    for mode, indices in orders.items():
        rows = []
        for idx in indices[:BUDGET]:
            hit = search.hit(idx, appearance, prior, delta, aligned, routes, WEIGHT)
            identity = key(hit)
            label = "known_same" if identity in same else "known_different" if identity in different else "unknown"
            hit.update({"label": label, "prior_review": checked.get(identity),
                        "appearance_rank": int(positions["appearance"][idx]), "graph_rank": int(positions["graph"][idx])})
            rows.append(hit)
        top[mode] = {"labels": dict(Counter(h["label"] for h in rows)), "hits": rows}
    case = {
        "id": seed["id"], "name": seed["name"], "query": query, "eligible": len(allowed),
        "eligible_cameras": len(search.by_camera) - int(query["camera"] in search.by_camera),
        "mapped_candidates": sum(len(search.by_camera[cam]) for cam in routes if cam != query["camera"]),
        "both_overlays_aligned_candidates": int(np.count_nonzero(aligned[allowed])),
        "targets": details, "top": top, "search_and_two_sorts_ms": round(elapsed, 2),
    }
    fresh = sorted({
        key(hit) for mode in MODES for hit in top[mode]["hits"] if hit["label"] == "unknown" and hit["prior_review"] is None
    })
    review = {
        "id": seed["id"], "name": seed["name"], "vehicle_class": "car", "query": public_view(search, query),
        "gallery": [
            {"id": f'{seed["id"]}-GS{i:02d}', "sighting": public_view(search, search.gallery[search.keys[track]]),
             "review_status": "needs_review"} for i, track in enumerate(fresh, 1)
        ],
    }
    return case, review


def publish_review(cases):
    style = (REFERENCE / "review_template.html").read_text(encoding="utf-8").split("<style>", 1)[1].split("</style>", 1)[0]
    template = (HANDOFF / "A1_A4_ReID_Gallery_Pilot" / "gallery_template.html").read_text(encoding="utf-8")
    start, end = template.index("<header>"), template.index("</header>") + len("</header>")
    header = (
        "<header><h1>A1–A4 graph search review</h1>"
        "<p>Compare the query with each proposed track and mark whether it is the same physical vehicle. "
        "A matching color and model alone are insufficient. Use the native crops or source clips when a plate or trim is unclear.</p>"
        "<p>The sheet includes newly surfaced tracks in the top five of either search. Candidates are grouped by camera, "
        "and method and rank are hidden. A note stating what matched or differed helps resolve lookalikes.</p></header>"
    )
    template = template[:start] + header + template[end:]
    payload = json.dumps(cases, sort_keys=True)
    review_version = text_sha256(payload.encode("utf-8")).hexdigest()[:12]
    changes = [
        ("A1–A4 Re-ID pilot gallery review", "A1–A4 graph search review"),
        ("safecity-a1-a4-gallery-pilot-v1", f"safecity-a1-a4-graph-search-{review_version}"),
        ("SafeCity_A1_A4_ReID_Gallery_Review.csv", "SafeCity_A1_A4_Graph_Search_Review.csv"),
        ("Too blurry or small</option>", 'Too blurry or small</option><option value="mixed_track">Mixed track</option>'),
        ("The candidate list will be checked before any scoring. Image links open native crops.",
         "The displayed time comes from the recording filename and frame timestamp."),
        ("DOLLAR{c.id} · DOLLAR{c.vehicle_class}", "DOLLAR{c.id} · DOLLAR{c.name}"),
        ("DOLLAR{clock(im.elapsed)} into clip", "DOLLAR{im.stamp.slice(11,19)} · DOLLAR{clock(im.elapsed)} into clip"),
        ("'Gallery '+(i+1)", "'Candidate '+id"),
    ]
    for old, new in changes:
        old, new = (s.replace("DOLLAR{", "$" + "{") for s in (old, new))
        if old not in template:
            raise ValueError(f"Review template mismatch: {old}")
        template = template.replace(old, new)
    text = template.replace("/*__STYLE__*/", style).replace("/*__DATA__*/", payload.replace("</", "<\\/"))
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / "SafeCity_A1_A4_Graph_Search_Review.html").write_text(text, encoding="utf-8")
    write_json(OUTPUT / "Review_manifest.json", {"cases": cases, "budget_per_method": BUDGET, "version": review_version})


def write_json(path, data):
    scratch = path.with_suffix(".tmp")
    scratch.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    scratch.replace(path)


def main():
    search = RecordedSearch()
    judgments = load(DISCOVERY_LABELS)["judgments"]
    links = load(INDEPENDENT_LABELS)["accepted_positive_links"]
    fixed_path = INDEPENDENT / "Frozen_Shared_Gallery_Manifest.json"
    fixed = load(fixed_path)
    cases, review = [], []
    for seed in search.catalog["seeds"]:
        labels = known_labels(seed, judgments, links, fixed)
        case, sheet = one_case(search, seed, labels)
        cases.append(case)
        if sheet["gallery"]:
            review.append(sheet)
    publish_review(review)
    result = {
        "scope": "Development replay, incomplete labels in the full original-crop index",
        "indexed_car_tracks": search.n, "indexed_cameras": len(search.by_camera),
        "weight": WEIGHT, "direction": "both",
        "inputs": {p.name: sha256(p) for p in (
            DISCOVERY_LABELS, fixed_path, REFERENCE / "Cultus_alignment.json",
            GRAPH / "nvr_channel_map.csv", GRAPH / "nvr_transitions.csv", GRAPH / "site_distance_matrix.csv",
        )},
        "independent_labels_sha256": sha256(INDEPENDENT_LABELS),
        "features": search.model,
        "clock_offsets_by_clip": [{"camera": cam, "clip": clip, "offset_seconds": val.offset}
                                  for (cam, clip), val in sorted(search.graph.clocks.items())],
        "all": summarize(cases),
        "cultus_control": summarize(cases[:1]),
        "other_vehicles": summarize(cases[1:]),
        "fresh_review_tracks": sum(len(c["gallery"]) for c in review),
        "cases": cases,
    }
    write_json(HERE / "Replay_Results.json", result)
    print(json.dumps({k: result[k] for k in ("all", "cultus_control", "other_vehicles", "fresh_review_tracks")}, indent=2))


if __name__ == "__main__":
    main()
