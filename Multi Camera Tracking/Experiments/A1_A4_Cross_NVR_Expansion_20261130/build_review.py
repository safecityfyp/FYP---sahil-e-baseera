"""Build a bounded cross-NVR identity review using the locked SafeCity crop exports."""

import json
import random
import sys
from bisect import bisect_left, bisect_right
from collections import Counter
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote

import numpy as np

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
HANDOFF = PROJECT / "Handoff"
OUTPUT = HANDOFF / "A1_A4_Cross_NVR_Expansion"
INITIAL = HANDOFF / "A1_A4_Cross_Camera_Review"
PILOT = HANDOFF / "A1_A4_ReID_Gallery_Pilot"
sys.path[:0] = [str(INITIAL), str(PILOT), str(HERE.parent / "A1_A4_Frozen_ReID_20261130")]

from build_review import key, load, relink
from render_review import GRAPH, moving_tracks, read_csv, read_transitions, sighting, track_key
from run_pilot import encode_model, select_gpu

MODELS = ("clip-reid", "siglip2-vehicle")
SEED = 20261130
POOL_CAP = 24
GALLERY_SIZE = 5
# First-pass contact sheet review found no readable alternate for these tracks.
QUALITY_EXCLUSIONS = {
    ("A1-CH6", "NVR_ch6_main_20261009170002_20261009180000", 7227): "severe motion blur",
    ("A2-D07", "D07_20261009162820", 1438): "vehicle mostly obscured by foliage",
    ("A3-CH1", "NVR_ch1_main_20261009170000_20261009180000", 2479): "roof only",
    ("A1-CH5", "NVR_ch5_main_20261009170002_20261009180000(Faded Footage)", 142): "roof only",
    ("A2-D07", "D07_20261009162820", 3919): "dark crop with vehicle partly hidden by foliage",
    ("A4-CH6", "NVR_ch6_main_20261009170002_20261009180000", 7309): "vehicle heavily occluded by pedestrian",
}
ROUTES = (
    ("A1-CH6", "A2-D04", ("car", "motorcycle", "car")),
    ("A1-CH3", "A2-D07", ("car", "car", "car")),
    ("A1-CH3", "A3-CH1", ("car", "motorcycle", "car")),
    ("A1-CH5", "A3-CH3", ("car", "car", "car")),
    ("A2-D02", "A3-CH5", ("car", "motorcycle", "car")),
    ("A2-D07", "A3-CH1", ("car", "car", "car")),
    ("A3-CH2", "A4-CH6", ("car", "motorcycle", "car")),
    ("A3-CH3", "A4-CH2", ("car", "car", "car")),
)


def prior_review():
    used = set()
    control_times = {}
    for folder in (INITIAL, HANDOFF / "A1_A4_Cross_Camera_Review_Round2"):
        earlier = load(folder / "Review_manifest.json")
        for c in earlier["cases"]:
            used.update(map(key, [c["query"], *c["candidates"]]))
        for view in earlier.get("known_drive", []):
            used.add(key(view))
            time = datetime.fromisoformat(view["images"][0]["stamp"]).timestamp()
            control_times.setdefault(view["camera"], []).append(time)
    for c in load(PILOT / "Frozen_Pilot_Manifest.json")["cases"]:
        used.update(map(key, [c["query"], *(g["sighting"] for g in c["gallery"])]))
    for ref in load(INITIAL / "A1_remapped_references.json")["references"]:
        for side in ("query", "candidate"):
            used.update(key(p["new_crop"]) for p in ref[side]["options"])
    return used, control_times


def pool_for(query, candidates, clocks, distance_hint, radius):
    lo, hi = (bisect_left(clocks, query["time"] - radius),
              bisect_right(clocks, query["time"] + radius))
    window = candidates[lo:hi]
    return sorted(window, key=lambda r: (time_error(query, r, distance_hint), track_key(r)))


def time_error(query, candidate, hint):
    return abs(abs(candidate["time"] - query["time"]) - hint)


def useful_area(row):
    x1, y1, x2, y2 = row["crop"]["box"]
    return (x2 - x1) * (y2 - y1)


def sample_queries(edges, used, controls, rng):
    choices = []
    query_keys = set()
    for a, b, classes in ROUTES:
        for i, kind in enumerate(classes):
            origin, destination = (a, b) if i != 1 else (b, a)
            edge = edges[origin, destination]
            hint = float(edge["t_typical_s"])
            minimum_window_s = 360 if kind == "motorcycle" else 140
            radius = max(minimum_window_s, min(480, float(edge["t_soft_max_s"]) + 80))
            src = [r for r in moving_tracks(origin, kind, tuple(controls.get(origin, ())))
                   if track_key(r) not in used | query_keys]
            dest = [r for r in moving_tracks(destination, kind, tuple(controls.get(destination, ())))
                    if track_key(r) not in used | query_keys]
            clocks = [r["time"] for r in dest]
            left, right = max(src[0]["time"], clocks[0]), min(src[-1]["time"], clocks[-1])
            if left >= right:
                raise ValueError(f"No overlapping tracks for {origin} and {destination}")
            third = (right - left) / 3
            start, finish = left + i * third, left + (i + 1) * third
            possibilities = []
            for query in src:
                if start <= query["time"] <= finish:
                    pool = pool_for(query, dest, clocks, hint, radius)
                    if len(pool) >= GALLERY_SIZE + 3 and time_error(query, pool[0], hint) <= 35:
                        possibilities.append((query, pool))
            if not possibilities:
                raise ValueError(f"No viable query in time band {i + 1} for {origin}/{destination} {kind}")
            high_quality = sorted(possibilities, key=lambda entry: -useful_area(entry[0]))
            query, pool = rng.choice(high_quality[:max(1, len(high_quality) // 3)])
            query_keys.add(track_key(query))
            choices.append((query, pool, edge, radius))
    return choices, query_keys


def bounded_pool(candidates, rng):
    nearest = candidates[:POOL_CAP * 2 // 3]
    rest = candidates[len(nearest):]
    return nearest + rng.sample(rest, k=min(POOL_CAP - len(nearest), len(rest)))


def embed_tracks(groups):
    images = {}
    for query, pool, _, _ in groups:
        for entry in (query, *pool):
            images["native", track_key(entry)] = Path(entry["crop"]["jpg"])
    print(f"Encoding {len(images)} distinct track crops on each model", flush=True)
    gpu = select_gpu(1)
    import torch
    import onnxruntime
    import gc

    features, settings = {}, {}
    for model in MODELS:
        features[model], settings[model] = encode_model(model, images, 16, torch)
        print(f"{model}: {settings[model]['cold_batch_seconds_including_decode']:.2f}s encoding", flush=True)
        gc.collect()
        torch.cuda.empty_cache()
    return features, settings, {"gpu": gpu, "torch": torch.__version__, "onnxruntime": onnxruntime.__version__,
                                "batch_size": 16}


def build_case(index, query, pool, edge, radius, features, used, rng, crosswalk):
    query_key = track_key(query)
    available = [entry for entry in pool if track_key(entry) not in used]
    if len(available) < GALLERY_SIZE + 1:
        raise ValueError(f"Too few unused candidates for {query_key}")
    model_scores, rankings = {}, {}
    for model, vectors in features.items():
        q = vectors["native", query_key]
        model_scores[model] = {track_key(r): float(np.dot(q, vectors["native", track_key(r)])) for r in pool}
        rankings[model] = sorted(available, key=lambda r: (-model_scores[model][track_key(r)], track_key(r)))
    chosen = {}

    def nominate(entry, reason):
        label = track_key(entry)
        _, reasons = chosen.setdefault(label, (entry, []))
        reasons.append(reason)

    nominate(available[0], "graph-time")
    # Reserve a non-model-picked comparison from the same bounded travel window.
    independent = [r for r in available[1:] if track_key(r) not in {track_key(rs[0]) for rs in rankings.values()}]
    nominate(rng.choice(independent), "seeded-window-sample")
    for model, ranked in rankings.items():
        nominate(ranked[0], model)
    for position, candidates in enumerate(zip(*rankings.values(), strict=True), 1):
        for model, entry in zip(MODELS, candidates, strict=True):
            if len(chosen) < GALLERY_SIZE and track_key(entry) not in chosen:
                nominate(entry, f"{model}:rank-{position}")
        if len(chosen) == GALLERY_SIZE:
            break
    used.update(chosen)
    case_id = f"XN{index:02d}"

    def show(row):
        view = relink(sighting(row["views"]), OUTPUT)
        if not all((OUTPUT / unquote(path)).is_file()
                   for path in [view["source"], *(im["path"] for im in view["images"])]):
            raise ValueError(f"Missing media for {track_key(row)}")
        camera = crosswalk[view["camera"]]
        view.update(site=camera["site_id"], site_confidence=camera["confidence"])
        return view

    gallery = []
    display = list(chosen.items())
    rng.shuffle(display)
    for j, (label, (item, reasons)) in enumerate(display, 1):
        gallery.append({
            "id": f"{case_id}-{j:02d}",
            "review_status": "needs_review",
            "sighting": show(item),
            "nomination": reasons,
            "score_by_model": {model: model_scores[model][label] for model in MODELS},
            "estimated_delta_s": round(item["time"] - query["time"], 3),
        })
    audit = [{"camera": ck, "clip": clip, "track": track,
              "cosines": {model: model_scores[model][(ck, clip, track)] for model in MODELS}}
             for ck, clip, track in map(track_key, pool)]
    return {"id": case_id, "vehicle_class": query["crop"]["cls"], "query": show(query),
            "gallery": gallery, "transition": edge, "search_radius_s": radius, "scored_pool": audit}


def render(cases):
    template = (PILOT / "gallery_template.html").read_text(encoding="utf-8")
    shell = (INITIAL / "review_template.html").read_text(encoding="utf-8")
    style = shell.split("<style>", 1)[1].split("</style>", 1)[0]
    header = (
        "<header><h1>A1–A4 cross-NVR vehicle review</h1>"
        "<p>Review the five candidates for each query. Mark whether it is the same physical vehicle "
        "and whether at least one crop is clear enough for Re-ID. A matching model and color alone "
        "are insufficient. Choose <strong>Uncertain</strong> when the identity evidence is weak. "
        "For motorcycles, use Uncertain if rider clothing is your only clue.</p>"
        "<p>If a track mixes vehicles, mark <strong>Mixed track</strong>. The source links open the "
        "recordings near the chosen frames. If two candidates appear to be the same vehicle, note their gallery numbers. You can export progress and continue in the same browser.</p></header>"
    )
    start, end = template.index("<header>"), template.index("</header>") + len("</header>")
    template = template[:start] + header + template[end:]
    template = template.replace("A1–A4 Re-ID pilot gallery review", "A1–A4 cross-NVR vehicle review")
    template = template.replace("safecity-a1-a4-gallery-pilot-v1", "safecity-a1-a4-cross-nvr-expansion-v1")
    template = template.replace("SafeCity_A1_A4_ReID_Gallery_Review.csv", "SafeCity_A1_A4_Cross_NVR_Expansion_Review.csv")
    template = template.replace("Too blurry or small</option>", "Too blurry or small</option><option value=\"mixed_track\">Mixed track</option>")
    template = template.replace("The candidate list will be checked before any scoring. Image links open native crops.",
                                "Image links open native crops. Candidate order is shuffled.")
    public = [{"id": c["id"], "vehicle_class": c["vehicle_class"], "query": c["query"],
               "gallery": [{k: e[k] for k in ("id", "sighting", "review_status")} for e in c["gallery"]]} for c in cases]
    page = template.replace("/*__STYLE__*/", style).replace("/*__DATA__*/", json.dumps(public).replace("</", "<\\/"))
    (OUTPUT / "A1_A4_Cross_NVR_Expansion_Review.html").write_text(page, encoding="utf-8")


def main():
    rng = random.Random(SEED)
    previous, controls = prior_review()
    crosswalk = {}
    from prepare import canonical
    for row in read_csv(GRAPH / "nvr_channel_map.csv"):
        crosswalk[canonical(row["nvr_channel"])] = row
    excluded = previous | QUALITY_EXCLUSIONS.keys()
    choices, queries = sample_queries(read_transitions(), excluded, controls, rng)
    groups = [(q, bounded_pool([e for e in pool if track_key(e) not in queries], rng), edge, radius)
              for q, pool, edge, radius in choices]
    print(f"Prepared {len(groups)} query pools, excluding {len(previous)} previously shown track keys", flush=True)
    features, model_settings, environment = embed_tracks(groups)
    used = excluded | queries
    cases = [build_case(i, *group, features, used, rng, crosswalk) for i, group in enumerate(groups, 1)]
    OUTPUT.mkdir(parents=True, exist_ok=True)
    render(cases)
    manifest = {
        "stage": "human_review_pending",
        "purpose": "Cross-NVR identity discovery on locked exports. This is candidate mining, not held-out performance.",
        "seed": SEED,
        "pool_rule": "Per query: up to 16 candidates closest to the approximate road travel estimate in either time direction, plus up to eight seeded candidates from the remaining time window. Keep the graph-time candidate and one seeded non-model-top candidate in the final five.",
        "model_inputs": "Highest-ranked original export crop per track, no plate mask at nomination stage.",
        "previous_track_keys_excluded": len(previous),
        "visual_exclusions": [{"track_key": k, "reason": reason} for k, reason in QUALITY_EXCLUSIONS.items()],
        "models": model_settings,
        "environment": environment,
        "cases": cases,
    }
    (OUTPUT / "Review_manifest.json").write_text(json.dumps(manifest, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(Counter(c["vehicle_class"] for c in cases), len(cases) * GALLERY_SIZE, "review judgments", flush=True)


if __name__ == "__main__":
    main()
