"""Query the recorded A1–A4 car index with Occurra and a soft road travel prior."""

import argparse
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from hashlib import file_digest
import json
import math
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
HANDOFF = PROJECT / "Handoff"
DISCOVERY = HANDOFF / "A1_A4_Multi_Camera_Discovery"
REFERENCE = HANDOFF / "A1_A4_Cross_Camera_Review"
CACHE = HERE.parent / "A1_A4_Multi_Camera_Discovery_20261130"
MODEL = "siglip2-vehicle"
WEIGHT = 0.035
CONFIDENCE = {"high": 1.0, "medium": 0.7, "low": 0.35}
EPOCH = datetime(1970, 1, 1)

sys.path.insert(0, str(REFERENCE))
from prepare import GRAPH, canonical, read_csv
from render_review import read_transitions


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def sha256(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def key(view):
    return canonical(view["camera"]), view["clip"], int(view["track"])


def sample_time(view):
    return (datetime.fromisoformat(view["images"][0]["stamp"]) - EPOCH).total_seconds()


@dataclass(frozen=True)
class Route:
    source_site: str
    destination_site: str
    kind: str
    meters: float
    minimum: float
    typical: float
    soft_maximum: float
    reliability: float


@dataclass(frozen=True)
class Clock:
    offset: float = 0.0
    aligned: bool = False


class RoadPrior:
    def __init__(self):
        self.cameras = {canonical(r["nvr_channel"]): r for r in read_csv(GRAPH / "nvr_channel_map.csv")}
        self.edges = read_transitions()
        self.distance = {r[""]: r for r in read_csv(GRAPH / "site_distance_matrix.csv")}
        alignment = load(REFERENCE / "Cultus_alignment.json")
        self.clocks = {}
        for row in alignment:
            clip = Path(row["source"]).stem
            camera_clip = canonical(row["camera"]), clip
            if camera_clip in self.clocks:
                raise ValueError(f"Multiple clock observations for {camera_clip}")
            self.clocks[camera_clip] = Clock(float(row["overlay_minus_filename_estimate_s"]), True)

    def route(self, source, destination):
        start, end = self.cameras.get(source, {}), self.cameras.get(destination, {})
        a, b = start.get("site_id"), end.get("site_id")
        if not a or not b:
            return None
        confidence = min(CONFIDENCE.get(start["confidence"], 0), CONFIDENCE.get(end["confidence"], 0))
        if a == b:
            return Route(a, b, "same site", 0, 0, 0, 12, confidence)
        row = self.edges.get((source, destination))
        if row is not None:
            return Route(a, b, "direct road link", float(row["road_distance_m"]), float(row["t_min_s"]),
                         float(row["t_typical_s"]), float(row["t_soft_max_s"]), confidence)
        value = self.distance.get(a, {}).get(b, "")
        if value == "":
            return None
        meters = float(value)
        if not math.isfinite(meters) or meters <= 0:
            return None
        return Route(a, b, "shortest road distance", meters, meters / (60 / 3.6),
                     meters / (30 / 3.6), meters / (10 / 3.6), confidence * 0.65)

    def clock(self, sighting):
        return self.clocks.get(key(sighting)[:2], Clock())


def travel_fit(route, delta, aligned, direction):
    """Keep every candidate in the ranking, with gentler timing for unaligned clips."""
    # Screenshot-to-overlay alignment does not synchronize different NVR clocks.
    slack = np.where(aligned, 12.0, 45.0)
    clock_weight = np.where(aligned, 1.0, 0.45)
    duration = np.abs(delta)
    miss = np.maximum(np.maximum(route.minimum - duration, duration - route.soft_maximum) - slack, 0)
    decay = np.where(duration < route.minimum, slack, np.maximum(35.0, route.typical / 2) + slack)
    fit = np.exp(-0.5 * (miss / decay) ** 2)
    if direction != "both":
        signed = delta if direction == "after" else -delta
        disagreement = np.maximum(-signed - slack, 0)
        fit *= np.exp(-0.5 * (disagreement / slack) ** 2)
    return route.reliability * clock_weight * fit


class RecordedSearch:
    def __init__(self):
        catalog_path = CACHE / "Track_Index.json"
        vectors_path = CACHE / f"{MODEL}.npy"
        self.model = load(CACHE / f"{MODEL}.json")
        if (sha256(catalog_path) != self.model["catalog_sha256"]
                or sha256(vectors_path) != self.model["embedding_sha256"]):
            raise ValueError("Occurra cache provenance does not match the catalog or features")
        self.catalog = load(catalog_path)
        self.gallery = self.catalog["gallery"]
        self.n = len(self.gallery)
        self.keys = {key(v): i for i, v in enumerate(self.gallery)}
        if len(self.keys) != self.n:
            raise ValueError("Duplicate tracks in the index")
        self.seeds = {}
        for v in (v for c in self.catalog["seeds"] for v in c["anchors"]):
            self.seeds.setdefault(key(v), (self.n + len(self.seeds), v))
        self.vectors = np.load(vectors_path, mmap_mode="r")
        expected_shape = (self.n + self.model["anchor_count"], self.model["feature_dimensions"])
        if self.vectors.shape != expected_shape or self.n != self.model["gallery_count"]:
            raise ValueError("Occurra features do not match the fixed index")
        if len(self.seeds) != self.model["anchor_count"]:
            raise ValueError("Unexpected repeated anchor in the feature index")
        self.graph = RoadPrior()
        raw = np.asarray([sample_time(v) for v in self.gallery], dtype=np.float64)
        clocks = [self.graph.clock(v) for v in self.gallery]
        self.times = raw + np.asarray([c.offset for c in clocks])
        self.aligned = np.asarray([c.aligned for c in clocks])
        by_camera = defaultdict(list)
        for i, item in enumerate(self.gallery):
            by_camera[item["camera"]].append(i)
        self.by_camera = {cam: np.asarray(indices) for cam, indices in by_camera.items()}

    def lookup(self, track):
        if track in self.seeds:
            return self.seeds[track]
        i = self.keys[track]
        return i, self.gallery[i]

    def score(self, track, direction="both"):
        query_index, query = self.lookup(track)
        appearance = self.vectors[:self.n] @ self.vectors[query_index]
        if not np.isfinite(appearance).all():
            raise ValueError("Non-finite Occurra scores in index")
        clock = self.graph.clock(query)
        delta = self.times - (sample_time(query) + clock.offset)
        aligned = self.aligned & clock.aligned
        prior = np.zeros(self.n)
        routes = {}
        for camera, indices in self.by_camera.items():
            route = self.graph.route(query["camera"], camera)
            if route is not None:
                routes[camera] = route
                prior[indices] = travel_fit(route, delta[indices], aligned[indices], direction)
        allowed = np.ones(self.n, dtype=bool)
        if query["camera"] in self.by_camera:
            allowed[self.by_camera[query["camera"]]] = False
        return query, appearance, prior, delta, aligned, routes, np.flatnonzero(allowed)

    def hit(self, i, appearance, prior, delta, aligned, routes, weight):
        v = self.gallery[i]
        route = routes.get(v["camera"])
        return {
            "camera": v["camera"], "clip": v["clip"], "track": v["track"],
            "stamp": v["images"][0]["stamp"], "site": route.destination_site if route else None,
            "road_distance_m": route.meters if route else None,
            "route_kind": route.kind if route else None,
            "expected_travel_seconds": [route.minimum, route.soft_maximum] if route else None,
            "delta_seconds": round(float(delta[i]), 2), "both_clips_overlay_aligned": bool(aligned[i]),
            "occurra": float(appearance[i]), "graph_bonus": float(weight * prior[i]),
            "combined": float(appearance[i] + weight * prior[i]),
            "crop": v["images"][0]["path"], "source": v["source"], "elapsed": v["elapsed"],
        }


def ranked(scores, allowed):
    return allowed[np.argsort(-scores[allowed], kind="stable")]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--track", nargs=3, required=True, metavar=("CAMERA", "CLIP", "TRACK_ID"))
    parser.add_argument("--direction", choices=("before", "both", "after"), default="both")
    parser.add_argument("--top", type=int, default=15)
    parser.add_argument("--weight", type=float, default=WEIGHT, help="Maximum graph bonus in cosine units")
    args = parser.parse_args()
    if not 1 <= args.top or not 0 <= args.weight <= 1:
        parser.error("top must be positive and weight must be in [0, 1]")
    cam, clip, track_id = args.track
    try:
        query_key = canonical(cam), clip, int(track_id)
        search = RecordedSearch()
        query, appearance, prior, delta, aligned, routes, allowed = search.score(query_key, args.direction)
    except (KeyError, ValueError) as exc:
        parser.error(f"Could not load the recorded query: {exc}")
    order = ranked(appearance + args.weight * prior, allowed)
    hits = [search.hit(i, appearance, prior, delta, aligned, routes, args.weight) for i in order[:args.top]]
    print(json.dumps({
        "query": query, "indexed_candidates_other_cameras": len(allowed), "direction": args.direction,
        "clock_time_note": "Signed gaps are approximate. Direction changes the bonus only.",
        "path_base": str(DISCOVERY), "hits": hits,
    }, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
