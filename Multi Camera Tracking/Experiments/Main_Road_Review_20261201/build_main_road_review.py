"""Use graph travel windows and frozen appearance to nominate manual-review candidates."""
from datetime import datetime, timedelta
from functools import cache
import json
import math
from pathlib import Path
import sys
from time import perf_counter

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
EXPERIMENTS = HERE.parent
HANDOFF = PROJECT / "Handoff"
OUTPUT = HANDOFF / "Main_Road_Review"
TITLE = "SafeCity main-road manual review"
NAME = "SafeCity_Main_Road_Review"
sys.path.insert(0, str(EXPERIMENTS / "ABC_Manual_Review_20261201"))
from build_abc_review import (
    DATE, GRAPH, canonical, clock, crop_eligible, exclusions, load, moving_tracks,
    path_from_uri, public_view, read_csv, render, row_key, track_key,
)

sys.path.insert(0, str(PROJECT / ".ModelForRun"))
from benchmark_vric import model_for, sha256
from extract_vehicles import select_gpu, timestamp_from_name

# Each route lists a left candidate camera, a query camera, a right candidate camera, and its path.
CORRIDORS = (
    ("New Circular ⇄ Takhti Post", ("A3-CH6", "C1-D08", "C1-D02"),
     ("S02", "S04"), ("17:08", "17:23", "17:36")),
    ("Takhti Post ⇄ Block K ⇄ Phase 2 Circular", ("C1-D08", "C2-D02", "C2-D04"),
     ("S04", "S05", "S06", "S07", "S08"), ("17:16", "17:26", "17:46")),
    ("Phase 2 Circular ⇄ Glorious ⇄ 63 Kanal", ("C2-D04", "C2-D05", "C3-D02"),
     ("S08", "S09", "S10"), ("17:13", "17:31", "17:48")),
    ("Commercial 2 entrance and chowk", ("A1-CH2", "B3-CH3", "A1-CH6"),
     ("S33", "S34"), ("17:09", "17:25", "17:43")),
)
MAX_IMAGES = 1000
MODEL = "siglip2-vehicle"


def eligible_tracks(cameras):
    seen, controls = exclusions()
    submitted = load(HANDOFF / "ABC_Manual_Review" / "Review_manifest.json")
    for cohort in submitted["cohorts"]:
        for query in cohort["queries"]:
            seen.update(track_key(v) for v in [query, *query["gallery"]])
    return {
        camera: [
            row for row in moving_tracks(camera, "car", ())
            if row_key(row) not in seen and crop_eligible(row["crop"])
            and all(abs(row["time"] - moment) >= 90 for moment in controls.get(camera, ()))
        ]
        for camera in sorted(cameras)
    }


def route_geometry():
    sites = {row["site_id"]: row for row in read_csv(GRAPH / "sites.csv")}
    links = {
        frozenset((row["a"], row["b"])): row
        for row in read_csv(GRAPH / "topology_edges.csv") if row["kind"] == "road_link"
    }
    cameras = {canonical(row["nvr_channel"]): row for row in read_csv(GRAPH / "nvr_channel_map.csv")}
    for name, channels, path, windows in CORRIDORS:
        location = {camera: cameras[camera]["site_id"] for camera in channels}
        cumulative = {path[0]: 0.0}
        geometry = []
        for a, b in zip(path, path[1:]):
            link = links[frozenset((a, b))]
            distance = float(link["distance_m"])
            cumulative[b] = cumulative[a] + distance
            geometry.append({
                "from": a, "to": b, "road_m": distance,
                "straight_m": float(link["straight_m"]),
            })
        left, anchor, right = channels
        assert [cumulative[location[camera]] for camera in channels] == sorted(
            cumulative[location[camera]] for camera in channels
        )
        distances = {
            cam: abs(cumulative[location[anchor]] - cumulative[location[cam]]) for cam in (left, right)
        }
        first, last = sites[path[0]], sites[path[-1]]
        dx = float(last["lon"]) - float(first["lon"])
        dy = float(last["lat"]) - float(first["lat"])
        direct = 111_195 * math.hypot(dy, dx * math.cos(math.radians(float(first["lat"]))))
        yield {
            "name": name, "origin": anchor, "destinations": [left, right], "distances": distances,
            "windows": windows, "sites": list(path), "geometry": geometry,
            "road_m": round(cumulative[path[-1]], 1), "endpoint_straight_m": round(direct, 1),
            "overhead_ratio": round(cumulative[path[-1]] / direct, 3),
            "mapping": {cam: {key: cameras[cam][key] for key in ("site_id", "confidence", "description")}
                        for cam in channels},
            "site_labels": {cam: sites[location[cam]]["site_name"] for cam in channels},
        }


def clock_offsets():
    references = load(HANDOFF / "A1_A4_Cross_Camera_Review" / "Cultus_alignment.json")
    additional = load(EXPERIMENTS / "ABC_Manual_Review_20261201" / "Reference_Clocks.json")["checks"]
    offsets = {
        (canonical(row["camera"]), Path(row["source"]).stem): row["overlay_minus_filename_estimate_s"]
        for row in references if row.get("capture_confidence") in ("Confirmed reference match", "Strong visual match")
    }
    offsets.update({
        (row["camera"], Path(row["source"]).stem): row["overlay_minus_filename_plus_pts_s"]
        for row in additional if row["status"] == "frame_aligned"
    })
    return offsets


def opportunities(routes, tracks, offsets):
    def corrected(row):
        return row["time"] + offsets.get(row_key(row)[:2], 0.0)

    for route in routes:
        for time in route["windows"]:
            center = clock(f"{DATE}T{time}:00")
            options = []
            for query in tracks[route["origin"]]:
                qtime = corrected(query)
                if abs(qtime - center) > 65:
                    continue
                pair = {}
                for camera, distance in route["distances"].items():
                    low = max(0, distance / (60 / 3.6) - 22)
                    high = max(45, distance / (12 / 3.6) + 40)
                    nearby = [
                        (row, corrected(row) - qtime) for row in tracks[camera]
                        if low <= abs(corrected(row) - qtime) <= high
                    ]
                    if not nearby:
                        break
                    pair[camera] = nearby
                if len(pair) == 2:
                    options.append((query, pair))
            yield route, time, options


def embed(plans):
    todo = {}
    for _, _, options in plans:
        for query, pairs in options:
            todo[row_key(query)] = query["crop"]["jpg"]
            for candidates in pairs.values():
                todo.update((row_key(row), row["crop"]["jpg"]) for row, _ in candidates)
    if not 0 < len(todo) <= MAX_IMAGES:
        raise ValueError(f"Review inference budget exceeded or empty: {len(todo)} crops")
    gpu = select_gpu(1)
    import torch

    encode, weights, _ = model_for(MODEL)
    vectors = {}
    keys = list(todo)
    print(f"Encoding {len(keys)} already-exported crops on GPU {gpu['index']}", flush=True)
    with torch.inference_mode():
        for i in range(0, len(keys), 32):
            batch = keys[i:i + 32]
            images = []
            for key in batch:
                with Image.open(todo[key]) as source:
                    images.append(source.convert("RGB"))
            values = np.asarray(encode(images), dtype=np.float32)
            norms = np.linalg.norm(values, axis=1)
            if not np.all(np.isfinite(norms)) or np.any(norms == 0):
                raise ValueError("Invalid model output")
            vectors.update(zip(batch, values / norms[:, None], strict=True))
    return vectors, sha256(weights)


def rank(query, candidates, vectors, used):
    vector = vectors[row_key(query)]
    ranked = [(float(vector @ vectors[row_key(row)]), delta, row)
              for row, delta in candidates if row_key(row) not in used]
    return sorted(ranked, key=lambda item: (-item[0], abs(item[1]), row_key(item[2])))


def choose(options, vectors, used):
    best = None
    for query, pair in options:
        if row_key(query) in used:
            continue
        groups = [rank(query, candidates, vectors, used)[:3] for candidates in pair.values()]
        if not all(groups):
            continue
        score = max(group[0][0] for group in groups) + 0.25 * min(group[0][0] for group in groups)
        if best is None or score > best[0]:
            best = score, query, groups
    return best


def public_page(groups):
    html, _ = render(groups)
    a, b = html.index("<header>"), html.index("</header>") + len("</header>")
    html = html[:a] + (
        f"<header><h1>{TITLE}</h1><p>Each query has up to three candidates from each of two cameras. "
        "Tick every candidate that shows the same physical car, then choose "
        "<strong>All matches marked</strong>, <strong>No match</strong>, or <strong>Uncertain</strong>.</p>"
        "<p>Open the source video for lookalikes or mixed tracks. Flag unusable crops and "
        "note any former review identity or apparent road direction. Times shown come from the "
        "recordings. The A3-CH6 site mapping is provisional.</p>"
        "<p>Your choices are saved in this browser. Export the CSV when you finish.</p></header>"
    ) + html[b:]
    return (html.replace("A1–A4 independent graph review", TITLE)
            .replace("sc-a1-a4-independent-graph-", "sc-main-road-review-")
            .replace("SafeCity_A1_A4_Independent_Graph_Review.csv", NAME + ".csv"))


@cache
def clip_range(camera, clip):
    nvr = camera.split("-")[0]
    export = PROJECT / "Exports" / "YOLO26m_TrackTrack" / nvr
    if nvr == "A1":
        export = EXPERIMENTS / "A1_Full_Paired_20261129" / "runs" / "yolo26m_tracktrack_tuned"
    meta = load(export / clip / "Data" / "summary.json")
    stamp = meta.get("estimated_recording_start")
    start = datetime.fromisoformat(stamp) if stamp else timestamp_from_name(Path(clip))
    return start, start + timedelta(seconds=meta["last_decoded_elapsed_s"])


def verify_overlaps(cohorts):
    overlaps = {}
    for cohort in cohorts:
        for query in cohort["queries"]:
            ranges = []
            for view in [query, *query["gallery"]]:
                start, end = clip_range(view["camera"], view["clip"])
                if not all(start <= datetime.fromisoformat(photo["stamp"]) <= end for photo in view["images"]):
                    raise ValueError(f"Crop outside the decoded recording for {view['id']}")
                ranges.append((start, end))
            overlap = min(end for _, end in ranges) - max(start for start, _ in ranges)
            if overlap.total_seconds() <= 0:
                raise ValueError(f"No common nominal coverage for {query['id']}")
            overlaps[query["id"]] = round(overlap.total_seconds(), 3)
    return overlaps


def main():
    started = perf_counter()
    routes = list(route_geometry())
    needed = {cam for route in routes for cam in [route["origin"], *route["destinations"]]}
    offsets = clock_offsets()
    plans = list(opportunities(routes, eligible_tracks(needed), offsets))
    print("Query options:", [(route["origin"], time, len(options)) for route, time, options in plans], flush=True)
    if any(not options for _, _, options in plans):
        raise ValueError("A route window lacks timed candidates on one of its cameras")
    vectors, weights_hash = embed(plans)
    used = set()
    cohorts = []
    nominations = {}
    for number, route in enumerate(routes, 1):
        group_id = f"MR{number}"
        cohort = {"id": group_id, "name": route["name"], "query_camera": route["origin"],
                  "cameras": route["destinations"], "queries": []}
        cohorts.append(cohort)
        for index, (_, time, options) in enumerate((plan for plan in plans if plan[0] is route), 1):
            result = choose(options, vectors, used)
            if result is None:
                raise ValueError(f"No unique gallery in {route['name']} around {time}")
            _, query, groups = result
            query_id = f"{group_id}-Q{index:02d}"
            view = public_view(query, query_id, route["site_labels"][route["origin"]])
            used.add(row_key(query))
            view["gallery"] = []
            nominations[query_id] = {}
            for gallery in groups:
                for score, delta, row in sorted(gallery, key=lambda item: item[1]):
                    candidate_id = f"{query_id}-G{len(view['gallery']) + 1:02d}"
                    cam = row["crop"]["camera"]
                    view["gallery"].append(public_view(row, candidate_id, route["site_labels"][cam]))
                    nominations[query_id][candidate_id] = {
                        "cosine": round(score, 6), "estimated_delta_seconds": round(delta, 3),
                        "query_clip_aligned": row_key(query)[:2] in offsets,
                        "candidate_clip_aligned": row_key(row)[:2] in offsets,
                    }
                    used.add(row_key(row))
            cohort["queries"].append(view)
    views = [v for c in cohorts for q in c["queries"] for v in [q, *q["gallery"]]]
    assert len(views) == len(used) == len({track_key(v) for v in views})
    crop_count = sum(len(v["images"]) for v in views)
    for view in views:
        for uri in (view["source"], *(photo["path"] for photo in view["images"])):
            if not path_from_uri(uri).is_file():
                raise FileNotFoundError(uri)
    manifest = {
        "status": "discovery_candidates_awaiting_manual_review",
        "basis": (
            "Graph road lengths set a symmetric time window with clock slack. Existing "
            "clip-specific overlay corrections were applied where available. Occurra "
            "cosine on one original crop nominated tracks. No candidate is a verified identity."
        ),
        "model": MODEL, "model_sha256": weights_hash,
        "embedded_crops": len(vectors), "shown_crops": crop_count,
        "routes": routes, "nominations": nominations, "cohorts": cohorts,
        "nominal_clip_overlap_seconds": verify_overlaps(cohorts),
    }
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / "Review_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (OUTPUT / f"{NAME}.html").write_text(public_page(cohorts), encoding="utf-8")
    print(f"{len(views)} distinct tracks, {crop_count} crop previews, {perf_counter() - started:.1f}s")


if __name__ == "__main__":
    main()
