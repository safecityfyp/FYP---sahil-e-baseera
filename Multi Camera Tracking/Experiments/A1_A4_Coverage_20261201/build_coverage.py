"""Match the recorded A-only footage inventory to the existing Naval Anchorage road graph."""

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timedelta
from itertools import combinations, product
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
MAPPING = Path("D:/FYP - Resource/Mapping/graph_output")
HANDOFF = PROJECT / "Handoff"
OUTPUT = HANDOFF / "A1_A4_Coverage"


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def canonical(camera):
    return re.sub(r"-D(\d+)$", lambda m: f"-D{int(m[1]):02d}", camera)


def merged(ranges):
    result = []
    for start, end in sorted(ranges):
        if result and start <= result[-1][1]:
            result[-1] = (result[-1][0], max(result[-1][1], end))
        else:
            result.append((start, end))
    return result


def coverage():
    a1 = PROJECT / "Experiments/A1_Full_Paired_20261129/runs"
    name = "yolo26m_tracktrack_tuned"
    summaries = [a1 / name / clip / "Data/summary.json"
                 for clip in load(a1 / "status.json")["completed"][name]]
    other = PROJECT / "Experiments/A2_A4_Rollout_20261129/full_status.json"
    summaries += [Path(item["output"]) / "Data/summary.json" for item in load(other)["completed"].values()]
    raw = {p.resolve() for nvr in ("A1", "A2", "A3", "A4") for p in (PROJECT.parent / "Footages" / nvr).glob("*.mp4")}
    clips = defaultdict(list)
    seen = set()
    for path in summaries:
        row = load(path)
        src = Path(row["source"]).resolve(strict=True)
        if (src in seen or row["status"] != "complete" or row["config"] != name
                or src.stat().st_size != row["source_bytes"]):
            raise ValueError(f"Unverified footage summary {path}")
        seen.add(src)
        if row.get("estimated_recording_start"):
            start = datetime.fromisoformat(row["estimated_recording_start"])
        else:
            start = datetime.strptime(re.search(r"2026\d{10}", src.stem).group(), "%Y%m%d%H%M%S")
        end = start + timedelta(seconds=row["last_decoded_elapsed_s"])
        clips[canonical(row["camera"])].append((start, end))
    if seen != raw:
        raise ValueError("Footage inventory and completed export summaries differ")
    return clips


def track_key(row):
    if not isinstance(row, dict):
        camera, clip, track = row
    else:
        camera, clip, track = row["camera"], row["clip"], row["track"]
    return canonical(camera), clip, int(track)


def verified_pairs(indexed_keys):
    links = set()

    def assign(a, b):
        a, b = track_key(a), track_key(b)
        if a in indexed_keys and b in indexed_keys and a[0] != b[0]:
            links.add(tuple(sorted((a, b))))

    for folder in ("A1_A4_Cross_Camera_Review", "A1_A4_Cross_Camera_Review_Round2", "A1_A4_Cross_NVR_Expansion"):
        for row in load(HANDOFF / folder / "Reviewed_identity_links.json")["judgments"]:
            if row["status"] == "accepted_positive" and row.get("role") != "cultus_control":
                assign(row["query"], row["candidate"])
    for row in load(HANDOFF / "A1_A4_Multi_Camera_Discovery/Reviewed_identity_links.json")["judgments"]:
        if row["status"] == "verified_same" and row["query_id"] != "M00":
            assign(row["query"], row["candidate"])
    for row in load(HANDOFF / "A1_A4_Graph_Search_Review/Reviewed_identity_links.json")["judgments"]:
        if row["status"] == "known_same" and row["query_id"] != "M00":
            assign(row["query_key"], row["candidate_key"])
    single = load(HANDOFF / "A1_A4_Independent_Gallery/Frozen_Shared_Gallery_Manifest.json")
    multi = load(HANDOFF / "A1_A4_Independent_Graph/Frozen_Masked_Manifest.json")
    for cohort in single["cohorts"]:
        for q in cohort["queries"]:
            for g in q["matches"]:
                assign(single["inputs"][q["id"]], single["inputs"][g])
    for q in multi["queries"]:
        for g in q["verified_matches"]:
            assign(multi["inputs"][q["id"]]["view"], multi["inputs"][g]["view"])
    return links


def longest_overlap(a, b, channels, times=None):
    best = None
    for left, right in product(a, b):
        for w1, w2 in product(channels[left], channels[right]):
            start, end = (max(w1[0], w2[0]), min(w1[1], w2[1]))
            if start >= end:
                continue
            size = (end - start).total_seconds()
            if best is not None and size <= best["seconds"]:
                continue
            hit_counts = None
            if times is not None:
                hit_counts = [sum(start <= t <= end for t in times[cam]) for cam in (left, right)]
                if not all(hit_counts):
                    continue
            best = {"seconds": size, "channels": [left, right],
                    "start": start.isoformat(timespec="seconds"), "end": end.isoformat(timespec="seconds")}
            if hit_counts is not None:
                best["tracks_in_overlap"] = hit_counts
    return best


def build():
    footage = coverage()
    channel_times = {camera: merged(intervals) for camera, intervals in footage.items()}
    raw = load(MAPPING / "topology_graph.json")
    with (MAPPING / "nvr_channel_map.csv").open(encoding="utf-8-sig", newline="") as f:
        crosswalk = {canonical(r["nvr_channel"]): r for r in csv.DictReader(f)}
    index = load(PROJECT / "Experiments/A1_A4_Multi_Camera_Discovery_20261130/Track_Index.json")
    indexed_times = defaultdict(list)
    for v in index["gallery"]:
        indexed_times[v["camera"]].append(datetime.fromisoformat(v["images"][0]["stamp"]))
    pairs = verified_pairs({track_key(v) for v in index["gallery"]})
    by_site = defaultdict(list)
    unmapped = []
    per_nvr = defaultdict(lambda: {"recordings": 0, "channels": 0, "index_channels": 0})
    for camera, windows in sorted(channel_times.items()):
        map_row = crosswalk[camera]
        row = {"id": camera, "name": map_row["name_on_camera"], "confidence": map_row["confidence"],
               "recordings": len(footage[camera]), "car_tracks": len(indexed_times.get(camera, [])),
               "windows": [[t.isoformat(timespec="seconds") for t in w] for w in windows]}
        s = per_nvr[camera.split("-")[0]]
        s["recordings"] += row["recordings"]
        s["channels"] += 1
        s["index_channels"] += row["car_tracks"] > 0
        if map_row["site_id"]:
            by_site[map_row["site_id"]].append(row)
        else:
            unmapped.append(row)
    stations = {}
    for station in raw["nodes"]:
        id = station["id"]
        if id in by_site:
            lines = by_site[id]
            stations[id] = {"id": id, "name": station["site_name"], "coord": [station["lon"], station["lat"]],
                            "channels": lines, "indexed_channels": sum(c["car_tracks"] > 0 for c in lines)}
    reviewed = Counter()
    for left, right in pairs:
        a, b = sorted((crosswalk[left[0]]["site_id"], crosswalk[right[0]]["site_id"]))
        if a and b and a != b:
            reviewed[a, b] += 1
    edges = []
    for road in raw["edges"]:
        a, b = sorted((road["source"], road["target"]))
        if road["kind"] != "road_link" or not {a, b} <= stations.keys():
            continue
        channels = [[r["id"] for r in by_site[s]] for s in (a, b)]
        possible = longest_overlap(*channels, channel_times)
        indexed = longest_overlap(*channels, channel_times, indexed_times)
        edges.append({"a": a, "b": b, "roads": road["roads"], "meters": road["distance_m"],
                      "typical_s": road["t_typical_s"], "min_s": road["t_min_s"],
                      "geometry": json.loads(road["geometry"]), "footage": possible, "indexed": indexed,
                      "reviewed_track_pairs": reviewed[a, b]})
    edges.sort(key=lambda e: (e["a"], e["b"]))
    coverage_window = [min(r[0] for w in channel_times.values() for r in w).isoformat(timespec="seconds"),
                       max(r[1] for w in channel_times.values() for r in w).isoformat(timespec="seconds")]
    mapped = sum(len(station["channels"]) for station in stations.values())
    no_direct = sorted(stations.keys() - {id for e in edges for id in (e["a"], e["b"])})
    direct = {(e["a"], e["b"]) for e in edges}
    return {
        "time_basis": "Approximate filename start plus last decoded frame elapsed time. Overlap is the longest "
                      "continuous shared interval for any pair of cameras, with no inferred direction.",
        "site_link_basis": "Direct road links from the complete site graph, retaining only sites with A1–A4 recordings.",
        "review_basis": "Deduplicated accepted positive pairs with both car track keys in the index. Cultus controls are "
                        "omitted. A reviewed pair confirms the two sightings.",
        "recording_window": coverage_window, "nvr": per_nvr,
        "recordings": sum(len(w) for w in footage.values()),
        "channels": len(footage), "index_channels": len([k for k, v in indexed_times.items() if v]),
        "tracks": len(index["gallery"]), "mapped_channels": mapped,
        "mapped_index_channels": sum(s["indexed_channels"] for s in stations.values()),
        "stations": stations, "edges": edges, "unmapped": unmapped, "no_direct_links": no_direct,
        "reviewed_cross_site_pairs": [
            {"a": a, "b": b, "track_pairs": n, "direct_link": (a, b) in direct}
            for (a, b), n in sorted(reviewed.items())
        ],
    }


def basemap(stations):
    osm = load(MAPPING / "raw/osm_roads.json")["elements"]
    latitude = [s["coord"][1] for s in stations.values()]
    longitude = [s["coord"][0] for s in stations.values()]
    lo, hi = (min(longitude) - 0.003, max(longitude) + 0.003)
    bottom, top = (min(latitude) - 0.003, max(latitude) + 0.003)
    coords = {n["id"]: [round(n["lon"], 6), round(n["lat"], 6)] for n in osm if n["type"] == "node"}
    roads = {"minor": [], "major": []}
    for item in osm:
        if item["type"] != "way":
            continue
        points = [coords[k] for k in item["nodes"] if k in coords]
        if len(points) < 2 or not any(lo <= x <= hi and bottom <= y <= top for x, y in points):
            continue
        kind = item.get("tags", {}).get("highway", "")
        layer = "major" if kind.startswith(("trunk", "primary", "secondary", "tertiary")) else "minor"
        roads[layer].append(points)
    return {k: {"type": "MultiLineString", "coordinates": v} for k, v in roads.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--visual", type=Path, required=True)
    args = parser.parse_args()
    data = build()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / "Coverage.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    payload = json.dumps({**data, "roads": basemap(data["stations"])}, ensure_ascii=True, separators=(",", ":"))
    template = (HERE / "coverage_template.html").read_text(encoding="utf-8")
    html = template.replace("COVERAGE_DATA", payload.replace("</", "<\\/"))
    args.visual.write_text(html, encoding="utf-8")
    print(f"{len(data['stations'])} mapped sites, {len(data['edges'])} links, "
          f"{sum(bool(e['indexed']) for e in data['edges'])} overlap links with indexed tracks, "
          f"{len(data['reviewed_cross_site_pairs'])} reviewed distinct-site pairs")
    print("visual bytes", args.visual.stat().st_size)


if __name__ == "__main__":
    main()
