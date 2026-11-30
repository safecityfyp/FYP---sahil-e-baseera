"""Select fixed cross-NVR galleries from time and crop metadata before model scoring."""

import json
import sys
from bisect import bisect_left
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
HANDOFF = PROJECT / "Handoff"
BASE = HANDOFF / "A1_A4_Independent_Gallery"
INITIAL = HANDOFF / "A1_A4_Cross_Camera_Review"
sys.path[:0] = [str(INITIAL), str(HANDOFF / "A1_A4_ReID_Gallery_Pilot")]
from build_review import key, load, relink
from prepare import canonical
from render_review import GRAPH, moving_tracks, read_csv, read_transitions, sighting, track_key

GALLERY_LIMIT = 24
QUERY_LIMIT = 16
VISUAL_CHECKS = {
    "T1": {
        "match_cues": [
            {"query": "T1-Q03", "gallery": "T1-G07",
             "basis": "Same plate and rear-window decals visible in both recordings."},
        ],
        "query_recheck": [
            {"query": "T1-Q14", "basis": "Only one crop, with most of the car outside the crop."},
            {"query": "T1-Q13", "basis": "Possible repeat of T1-Q11 from the same camera. Compare rear trim and wheels."},
        ],
    },
    "T2": {
        "duplicate_fragments": [
            {"exclude": "T2-G09", "retain": "T2-G10",
             "basis": "One passage through foliage. The vehicle crosses behind the tree between 238.8 s and 240.4 s, and the tracker changes ID."},
        ],
    },
    "T3": {
        "match_cues": [
            {"query": "T3-Q09", "gallery": "T3-G11",
             "basis": "Plate and rear body details agree across recordings."},
        ],
    },
}
COHORTS = (
    ("A1-CH3", "A3-CH1", "16:38:00", "16:58:00"),
    ("A2-D04", "A3-CH5", "17:01:00", "17:15:00"),
    ("A4-CH2", "A3-CH3", "17:37:00", "17:45:00"),
)


def previous_tracks():
    used = set()
    controls = {}
    for dir_name in ("A1_A4_Cross_Camera_Review", "A1_A4_Cross_Camera_Review_Round2"):
        data = load(HANDOFF / dir_name / "Review_manifest.json")
        for c in data["cases"]:
            used.update(key(v) for v in (c["query"], *c["candidates"]))
        for view in data.get("known_drive", []):
            used.add(key(view))
            controls.setdefault(view["camera"], []).append(clock(view["images"][0]["stamp"]))
    for dir_name, filename in (
        ("A1_A4_ReID_Gallery_Pilot", "Frozen_Pilot_Manifest.json"),
        ("A1_A4_Cross_NVR_Expansion", "Review_manifest.json"),
    ):
        for c in load(HANDOFF / dir_name / filename)["cases"]:
            used.update(key(v) for v in (c["query"], *(g["sighting"] for g in c["gallery"])))
            used.update(key(v) for v in c.get("scored_pool", []))
    for reference in load(INITIAL / "A1_remapped_references.json")["references"]:
        for side in ("query", "candidate"):
            used.update(key(option["new_crop"]) for option in reference[side]["options"])
    return used, controls


def clock(stamp):
    return datetime.fromisoformat(stamp).timestamp()


def crop_eligible(row):
    x1, y1, x2, y2 = row["box"]
    width, height = x2-x1, y2-y1
    return min(width, height) >= 90 and max(width, height) >= 175 and 0.38 <= width / height <= 4


def collection(camera, start, finish, excluded, controls):
    records = moving_tracks(camera, "car", tuple(controls.get(camera, ())))
    return [row for row in records if start <= row["time"] <= finish
            and track_key(row) not in excluded
            and any(crop_eligible(v) for v in row["views"])]


def select_cohort(index, route, transitions, excluded, controls, crosswalk):
    a, b, start, end = route
    edge = transitions[a, b]
    begin = clock(f"2026-10-09T{start}")
    finish = clock(f"2026-10-09T{end}")
    gallery_pool = collection(b, begin, finish, excluded, controls)
    gallery = gallery_pool[:GALLERY_LIMIT]
    if len(gallery) < 18:
        raise ValueError(f"{b} has only {len(gallery)} eligible gallery tracks from {start} to {end}")
    # Both passage directions are plausible in unsynchronized local camera clocks.
    slack = float(edge["t_typical_s"]) + 55
    window_start = gallery[0]["time"] - slack
    window_end = gallery[-1]["time"] + slack
    query_pool = collection(a, window_start, window_end, excluded, controls)
    if len(query_pool) < 10:
        raise ValueError(f"{a} has only {len(query_pool)} eligible queries for gallery {b}")
    count = min(QUERY_LIMIT, len(query_pool))
    queries = [query_pool[round(i*(len(query_pool)-1)/(count-1))] for i in range(count)]
    prefix = f"T{index}"

    def describe(group, rows):
        result = []
        for j, row in enumerate(rows, 1):
            views = sorted(row["views"], key=lambda v: not crop_eligible(v))
            view = relink(sighting(views), BASE)
            site = crosswalk[view["camera"]]
            view.update(site=site["site_id"], site_confidence=site["confidence"])
            for relative in (view["source"], *(x["path"] for x in view["images"])):
                if not (BASE / unquote(relative)).is_file():
                    raise FileNotFoundError(relative)
            result.append({"id": f"{prefix}-{group}{j:02d}", **view})
        return result

    return {
        "id": prefix,
        "visual_checks": VISUAL_CHECKS[prefix],
        "query_camera": a,
        "gallery_camera": b,
        "road_distance_m": float(edge["road_distance_m"]),
        "typical_travel_s": float(edge["t_typical_s"]),
        "planned_gallery_window": [start, end],
        "actual_gallery_window": [gallery[0]["crop"]["timestamp"], gallery[-1]["crop"]["timestamp"]],
        "source_pool_count": len(query_pool),
        "gallery_pool_count": len(gallery_pool),
        "queries": describe("Q", queries),
        "gallery": describe("G", gallery),
    }


def main():
    known, controls = previous_tracks()
    transitions = read_transitions()
    crosswalk = {canonical(r["nvr_channel"]): r for r in read_csv(GRAPH / "nvr_channel_map.csv")}
    cohorts = [select_cohort(i, route, transitions, known, controls, crosswalk)
               for i, route in enumerate(COHORTS, 1)]
    displayed = [key(view) for c in cohorts for group in ("queries", "gallery") for view in c[group]]
    if len(set(displayed)) != len(displayed) or set(displayed) & known:
        raise ValueError("Track keys overlap within the sample or with candidate discovery")
    manifest = {
        "stage": "fixed_sample_awaiting_identity_review",
        "scope": "Passenger vehicle development and held-out planning with independently chosen shared gallery tracks",
        "recording_date": "2026-10-09",
        "selection": (
            "Fixed graph-linked camera pairs and clock intervals. Take the first 24 eligible moving car gallery tracks "
            "in timestamp order, then sample queries at equally spaced track indices in the gallery interval padded "
            "by approximate graph travel time plus 55 seconds. Exclude previously shown or scored development track keys "
            "and crops near the known drive reference. Exact track exclusions do not prove physical identity disjointness. "
            "No model embeddings or visual similarity scores select the query or gallery."
        ),
        "development_track_keys_excluded": len(known),
        "models_planned": ["clip-reid", "siglip2-vehicle"],
        "cohorts": cohorts,
    }
    BASE.mkdir(parents=True, exist_ok=True)
    (BASE / "Review_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    template = (HERE / "review_template.html").read_text(encoding="utf-8")
    (BASE / "A1_A4_Independent_Gallery_Review.html").write_text(
        template.replace("/*__COHORTS__*/", json.dumps(cohorts).replace("</", "<\\/")), encoding="utf-8")
    for c in cohorts:
        print(c["id"], c["query_camera"], c["gallery_camera"],
              len(c["queries"]), len(c["gallery"]), c["actual_gallery_window"])
    print(len(displayed), "unique track keys;", len(known), "development keys excluded")


if __name__ == "__main__":
    main()
