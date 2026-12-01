"""Build a bounded, manually labeled cross-NVR gallery from verified exports."""
from datetime import datetime
import json
from pathlib import Path
import sys
from urllib.parse import unquote, urlsplit
from urllib.request import url2pathname

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
HANDOFF = PROJECT / "Handoff"
OUTPUT = HANDOFF / "ABC_Manual_Review"
TITLE = "SafeCity A–B and A–C manual review"
REVIEW_NAME = "SafeCity_ABC_Manual_Review"
sys.path.insert(0, str(PROJECT / "Experiments" / "A1_A4_Independent_Graph_20261130"))
from build_independent_graph_review import clock, load, previously_seen, render, track_key
from build_independent_review import crop_eligible, moving_tracks
from render_review import GRAPH, read_csv, read_transitions, source, visual_distance
from prepare import canonical

ROUTES = (
    ("Bhatta Gate ↔ Speed Radar", "A1-CH5", "B1-CH16", ("17:08", "17:29", "17:46")),
    ("Commercial 2 Chowk ↔ Road Entrance", "A1-CH6", "B3-CH3", ("17:11", "17:33", "17:50")),
    ("S Chowk ↔ Q Chowk", "A2-D07", "B4-D05", ("17:09", "17:25", "17:52")),
    ("New Circular ↔ Takhti Post", "A3-CH6", "C1-D02", ("17:09", "17:22", "17:35")),
)
DATE = "2026-10-09"
WIDE = 300
NEAR = 150


def row_key(row):
    crop = row["crop"]
    return crop["camera"], crop["clip"], crop["id"]


def exclusions():
    seen, controls = previously_seen()
    for saved in ("A1_A4_Independent_Graph", "A1_A4_Cross_Site_Challenge"):
        manifest = load(HANDOFF / saved / "Review_manifest.json")
        cases = manifest.get("cases", [query for c in manifest.get("cohorts", []) for query in c["queries"]])
        for case in cases:
            seen.add(track_key(case.get("query", case)))
            seen.update(track_key(entry.get("sighting", entry)) for entry in case["gallery"])
    for row in read_csv(GRAPH / "nvr_channel_map.csv"):
        if row["sighting_time"] and "estimated" not in row["car_sighting"].lower():
            when = f"{DATE}T{row['sighting_time']}"
            controls.setdefault(canonical(row["nvr_channel"]), []).append(clock(when))
    return seen, controls


def public_view(row, identifier, site):
    crop = row["crop"]
    return {
        "id": identifier,
        "camera": crop["camera"],
        "clip": crop["clip"],
        "track": crop["id"],
        "source": Path(source(crop["camera"], crop["clip"])).as_uri(),
        "elapsed": crop["elapsed"],
        "site_label": site,
        "images": [
            {
                "path": Path(c["jpg"]).as_uri(),
                "frame": c["frame"],
                "elapsed": c["elapsed"],
                "stamp": c["timestamp"],
            } for c in row["views"]
        ],
    }


def gallery_for(query, pool, used):
    when = query["time"]
    candidates = [row for row in pool if abs(row["time"] - when) <= WIDE and row_key(row) not in used]
    selected = []
    for direction in (-1, 1):
        side = sorted(
            (row for row in candidates if (row["time"] - when) * direction > 0),
            key=lambda row: abs(row["time"] - when),
        )
        near = [row for row in side if abs(row["time"] - when) <= NEAR]
        wider = [row for row in side if abs(row["time"] - when) > NEAR]
        if len(near) < 2 or not wider:
            return []
        appearance = lambda row: visual_distance(query, row)
        closest = near[0]
        similar = min(near[1:13], key=appearance)
        lookalike = min(wider[:14], key=appearance)
        selected.extend(((closest, "near_time"), (similar, "near_lookalike"), (lookalike, "wider_lookalike")))
    return sorted(selected, key=lambda pair: pair[0]["time"])


def build():
    seen, controls = exclusions()
    used = set(seen)
    route_evidence = read_transitions()
    cameras = {camera for _, origin, destination, _ in ROUTES for camera in (origin, destination)}
    pools = {}
    for camera in sorted(cameras):
        rows = moving_tracks(camera, "car", ())
        pools[camera] = [
            row for row in rows
            if row_key(row) not in seen and crop_eligible(row["crop"])
            and all(abs(row["time"] - when) >= 90 for when in controls.get(camera, ()))
        ]
        print(camera, len(rows), len(pools[camera]), flush=True)
    groups = []
    provenance = {}
    for number, (name, origin, destination, windows) in enumerate(ROUTES, start=1):
        identifier = f"AC{number}"
        edge = route_evidence[origin, destination]
        a, b = name.split(" ↔ ")
        group = {
            "id": identifier,
            "name": name,
            "query_camera": origin,
            "cameras": [destination],
            "queries": [],
        }
        groups.append(group)
        for number_in_group, when in enumerate(windows, start=1):
            center = clock(f"{DATE}T{when}:00")
            query_pool = sorted(
                (row for row in pools[origin] if abs(row["time"] - center) <= 240),
                key=lambda row: (abs(row["time"] - center), row_key(row)),
            )
            query_label = f"{identifier}-Q{number_in_group:02d}"
            for query in query_pool:
                if row_key(query) not in used:
                    picks = gallery_for(query, pools[destination], used)
                    if picks:
                        break
            else:
                raise ValueError(f"No six-card gallery for {query_label} near {when}:00")
            view = public_view(query, query_label, a)
            view["gallery"] = []
            used.add(row_key(query))
            provenance[query_label] = {"window_center": when, "candidates": {}}
            for index, (candidate, stratum) in enumerate(picks, start=1):
                label = f"{query_label}-G{index:02d}"
                view["gallery"].append(public_view(candidate, label, b))
                used.add(row_key(candidate))
                provenance[query_label]["candidates"][label] = {
                    "stratum": stratum,
                    "raw_time_delta_s": round(candidate["time"] - query["time"], 3),
                }
            group["queries"].append(view)
        provenance[identifier] = {"graph_edge": edge}
    return groups, provenance, len(seen)


def page(groups):
    html, _ = render(groups)
    begin = html.index("<header>")
    finish = html.index("</header>", begin) + len("</header>")
    html = html[:begin] + (
        f"<header><h1>{TITLE}</h1>"
        "<p>Each query has six candidates from a different recorder. Tick every card showing "
        "the same physical car, then choose <strong>All matches marked</strong>. Choose "
        "<strong>No match</strong> if none of these six shows the same car. Choose "
        "<strong>Uncertain</strong> when a plausible match cannot be resolved.</p>"
        "<p>Open any crop at full size or use its source video. Flag partial crops, mixed "
        "tracks and duplicate fragments. Note any car you recognize from earlier reviews. "
        "Times are approximate recording times. The New Circular mapping is provisional.</p>"
        "<p>Your selections are saved in this browser. Export the CSV when you finish.</p></header>"
    ) + html[finish:]
    return (
        html.replace("A1–A4 independent graph review", TITLE)
        .replace("sc-a1-a4-independent-graph-", "sc-abc-manual-review-")
        .replace("SafeCity_A1_A4_Independent_Graph_Review.csv", REVIEW_NAME + ".csv")
    )


def path_from_uri(uri):
    return Path(url2pathname(urlsplit(uri).path))


def main():
    groups, provenance, excluded_count = build()
    origins = [query for group in groups for query in group["queries"]]
    candidates = [view for query in origins for view in query["gallery"]]
    views = origins + candidates
    assert len({track_key(view) for view in views}) == len(views)
    assert len({view["id"] for view in views}) == len(views)
    assert all(len(query["gallery"]) == 6 for query in origins)
    all_uris = {
        uri for view in views for uri in [view["source"], *(image["path"] for image in view["images"])]
    }
    for uri in all_uris:
        assert path_from_uri(uri).is_file(), unquote(uri)
    manifest = {
        "status": "awaiting_manual_review",
        "recording_date": DATE,
        "time_basis": "Clip filename plus frame PTS. Time is approximate across cameras.",
        "selection": (
            "Four nominally overlapping mapped routes. Fixed reference times. Three per direction, "
            "using nearest time, coarse center color and aspect among other near tracks, "
            "and the same coarse appearance among wider tracks. No Qwen, Re-ID or graph travel score."
        ),
        "near_seconds": NEAR,
        "max_candidate_seconds": WIDE,
        "excluded_previous_track_count": excluded_count,
        "control_exclusion_seconds": 90,
        "queries": len(origins),
        "candidates": len(candidates),
        "crop_views": sum(len(view["images"]) for view in views),
        "unique_media_links": len(all_uris),
        "route_and_selection_provenance": provenance,
        "cohorts": groups,
    }
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / "Review_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (OUTPUT / f"{REVIEW_NAME}.html").write_text(page(groups), encoding="utf-8")
    print({key: manifest[key] for key in ("queries", "candidates", "crop_views", "unique_media_links")})


if __name__ == "__main__":
    main()
