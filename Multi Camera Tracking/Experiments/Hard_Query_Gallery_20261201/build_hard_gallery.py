"""Prepare a fresh-track gallery for manual labels, independent of Re-ID scores."""
from datetime import datetime
from hashlib import file_digest
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
EXPERIMENTS = HERE.parent
PROJECT = HERE.parents[1]
HANDOFF = PROJECT / "Handoff"
OUTPUT = HANDOFF / "Hard_Query_Gallery"
REVIEW_NAME = "SafeCity_Hard_Query_Gallery_Review"
TITLE = "SafeCity hard-case vehicle review"
sys.path[:0] = [
    str(EXPERIMENTS / "Main_Road_Review_20261201"),
    str(EXPERIMENTS / "ABC_Manual_Review_20261201"),
]
from build_main_road_review import clock_offsets, clip_range, verify_overlaps
from build_abc_review import (
    DATE, GRAPH, canonical, clock, crop_eligible, exclusions, load, moving_tracks,
    path_from_uri, public_view, read_csv, read_transitions, render, row_key, track_key, visual_distance,
)

# Camera windows are fixed before inspecting a Re-ID result. Include both time directions.
ROUTES = (
    ("Japan Gate · opposite camera views", "A2-D04", "A2-D02", 24, ("16:57", "17:19", "17:37")),
    ("A Chowk · two junction views", "A3-CH2", "A3-CH3", 25, ("16:43", "17:10", "17:47")),
    ("Commercial 2 · A1 to B3", "A1-CH6", "B3-CH3", 56, ("17:06", "17:22", "17:56")),
    ("Main Boulevard · Glorious to 63 Kanal", "C2-D05", "C3-D02", 86, ("17:19", "17:38", "17:54")),
)
RADIUS = 210
WIDE_SECONDS = 240


def digest(path):
    with path.open("rb") as file:
        return file_digest(file, "sha256").hexdigest()


def make_exclusions():
    seen, controls = exclusions()
    previous_links = {}
    for folder in ("ABC_Manual_Review", "Main_Road_Review"):
        base = HANDOFF / folder
        manifest = load(base / "Review_manifest.json")
        ledger = load(base / "Reviewed_identity_links.json")
        views = {view["id"]: view for cohort in manifest["cohorts"] for q in cohort["queries"]
                 for view in [q, *q["gallery"]]}
        seen.update(track_key(v) for v in views.values())
        for group in ledger["cohorts"]:
            for q in group["queries"]:
                if not q["verified_matches"]:
                    continue
                for key in (q["id"], *(m["id"] for m in q["verified_matches"])):
                    view = views[key]
                    previous_links.setdefault(view["camera"], []).append(clock(view["images"][0]["stamp"]))
    return seen, controls, previous_links


def eligible(cameras, blocked, controls, links):
    result = {}
    for camera in sorted(cameras):
        result[camera] = [
            row for row in moving_tracks(camera, "car", ())
            if row_key(row) not in blocked and crop_eligible(row["crop"])
            and all(abs(row["time"] - prior) >= 90 for prior in controls.get(camera, ()))
            and all(abs(row["time"] - prior) >= 45 for prior in links.get(camera, ()))
        ]
    return result


def time_overlap(a, b):
    a0, a1 = clip_range(*row_key(a)[:2])
    b0, b1 = clip_range(*row_key(b)[:2])
    return max(a0, b0) < min(a1, b1)


def candidate_set(query, pool, used, near_seconds, offsets):
    key = row_key(query)
    time = query["time"] + offsets.get(key[:2], 0.0)
    options = []
    for row in pool:
        chosen = row_key(row)
        delta = row["time"] + offsets.get(chosen[:2], 0.0) - time
        if abs(delta) <= WIDE_SECONDS and chosen not in used and time_overlap(query, row):
            options.append((row, delta))
    nearer = [(r, d) for r, d in options if abs(d) <= near_seconds]
    wider = [(r, d) for r, d in options if abs(d) > near_seconds]
    if len(nearer) < 4 or len(wider) < 2:
        return None

    simple = {row_key(r): visual_distance(query, r) for r, _ in options}
    temporal = sorted(nearer, key=lambda item: abs(item[1]))[:2]
    temporal_keys = {row_key(row) for row, _ in temporal}
    color_order = lambda item: (simple[row_key(item[0])], abs(item[1]), row_key(item[0]))
    similar = sorted(
        (item for item in nearer if row_key(item[0]) not in temporal_keys), key=color_order
    )[:3]
    extra = sorted(wider, key=color_order)[:2]
    picks = [
        (row, delta, category, simple[row_key(row)])
        for group, category in ((temporal, "nearest_time"), (similar, "near_lookalike"), (extra, "wider_lookalike"))
        for row, delta in group
    ]
    first = min(simple[row_key(row)] + 0.2 * abs(delta) / near_seconds for row, delta in nearer)
    return first, picks


def choose(origin, destination, window, near, pool, used, offsets):
    center = clock(f"{DATE}T{window}:00")
    anchors = [
        row for row in pool[origin]
        if abs(row["time"] - center) <= RADIUS and row_key(row) not in used
    ]
    result = []
    for anchor in anchors:
        selection = candidate_set(anchor, pool[destination], used, near, offsets)
        if selection:
            quality, picks = selection
            result.append((quality, abs(anchor["time"] - center), row_key(anchor), anchor, picks))
    if not result:
        raise ValueError(f"No fresh gallery for {origin} to {destination} near {window}")
    _, _, _, anchor, picks = min(result, key=lambda item: item[:3])
    return anchor, sorted(picks, key=lambda item: item[1])


def groups():
    blocked, controls, earlier_links = make_exclusions()
    cameras = {cam for _, a, b, _, _ in ROUTES for cam in (a, b)}
    tracks = eligible(cameras, blocked, controls, earlier_links)
    offsets = clock_offsets()
    checks = load(HERE / "Clock_Checks.json")["checks"]
    offsets.update({
        (r["camera"], Path(r["source"]).stem): r["overlay_minus_filename_plus_pts_s"]
        for r in checks if r["status"] == "frame_aligned"
    })
    transitions = read_transitions()
    names = {r["site_id"]: r["site_name"] for r in read_csv(GRAPH / "sites.csv")}
    mapped = {canonical(r["nvr_channel"]): r for r in read_csv(GRAPH / "nvr_channel_map.csv")}
    used = set()
    cohorts, provenance = [], {}
    for number, (name, origin, destination, near_seconds, windows) in enumerate(ROUTES, 1):
        group = f"HQ{number}"
        route = transitions[origin, destination]
        cohort = {"id": group, "name": name, "query_camera": origin,
                  "cameras": [destination], "queries": []}
        cohorts.append(cohort)
        provenance[group] = {"road_m": float(route["road_distance_m"]), "near_seconds": near_seconds}
        for index, window in enumerate(windows, 1):
            query, candidates = choose(origin, destination, window, near_seconds, tracks, used, offsets)
            label = f"{group}-Q{index:02d}"
            view = public_view(query, label, names[mapped[origin]["site_id"]])
            view["gallery"] = []
            used.add(row_key(query))
            details = {"target_time": window, "gallery": {}}
            for rank, (row, delta, category, heuristic) in enumerate(candidates, 1):
                candidate_id = f"{label}-G{rank:02d}"
                view["gallery"].append(public_view(row, candidate_id, names[mapped[destination]["site_id"]]))
                details["gallery"][candidate_id] = {
                    "selection": category, "estimated_delta_s": round(delta, 3),
                    "color_and_aspect_distance": round(heuristic, 6),
                }
                used.add(row_key(row))
            cohort["queries"].append(view)
            provenance[label] = details
    views = [v for c in cohorts for q in c["queries"] for v in [q, *q["gallery"]]]
    assert {track_key(v) for v in views} == used and len(views) == len(used) and not blocked & used
    for view in views:
        for uri in (view["source"], *(p["path"] for p in view["images"])):
            if not path_from_uri(uri).is_file():
                raise FileNotFoundError(uri)
    return cohorts, provenance, len(blocked), views, checks


def page(cohorts):
    html, version = render(cohorts)
    start = html.index("<header>")
    end = html.index("</header>", start) + len("</header>")
    html = html[:start] + (
        f"<header><h1>{TITLE}</h1>"
        "<p>Mark every track showing the same physical car. Then choose <strong>All matches marked</strong>, "
        "<strong>No match</strong> for the displayed gallery, or <strong>Uncertain</strong> when a lookalike "
        "is difficult to resolve.</p>"
        "<p>Open a crop at full size or check the source video. Flag partial crops, duplicate fragments and "
        "mixed tracks. For a confirmed cross-view match, add a short angle note if clear, such as rear only "
        "to front + side. Note cars you recognize from earlier reviews.</p>"
        "<p>Your choices are saved in this browser. Export the CSV when you finish.</p></header>"
    ) + html[end:]
    return (
        html.replace("A1–A4 independent graph review", TITLE)
        .replace("sc-a1-a4-independent-graph-", "sc-hard-query-gallery-")
        .replace("SafeCity_A1_A4_Independent_Graph_Review.csv", REVIEW_NAME + ".csv")
    ), version


def main():
    cohorts, provenance, blocked_count, views, checks = groups()
    html, version = page(cohorts)
    queries = [q for c in cohorts for q in c["queries"]]
    cover = verify_overlaps(cohorts)
    manifest = {
        "status": "awaiting_manual_labels_and_physical_identity_audit",
        "version": version, "recording_date": DATE,
        "scope": "Prospective test candidates. A no-match decision applies only to the displayed gallery.",
        "selection": "Fixed route windows, near-time nominations and coarse crop color/aspect lookalikes. No Re-ID scores.",
        "excluded_earlier_review_or_scoring_track_keys": blocked_count,
        "windows_seconds": {"anchor_radius": RADIUS, "candidate_max": WIDE_SECONDS},
        "counts": {"queries": len(queries), "candidates": len(views) - len(queries),
                   "crops": sum(len(v["images"]) for v in views)},
        "clip_reference_offsets": checks, "nominal_common_overlap_seconds": cover,
        "provenance": provenance, "cohorts": cohorts,
    }
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / "Review_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (OUTPUT / (REVIEW_NAME + ".html")).write_text(html, encoding="utf-8")
    print(manifest["counts"], "minimum nominal overlap", min(cover.values()), "seconds")
    print([(c["name"], [len(q["gallery"]) for q in c["queries"]]) for c in cohorts])


if __name__ == "__main__":
    main()
