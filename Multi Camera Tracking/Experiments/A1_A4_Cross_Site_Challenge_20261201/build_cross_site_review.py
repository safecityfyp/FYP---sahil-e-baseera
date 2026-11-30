"""Reuse reviewed labels and nominate a small set of visually similar new candidates."""

from collections import Counter
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
import json
import math
from pathlib import Path
from random import Random
import sys
from urllib.parse import unquote, urlsplit

from PIL import Image

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
HANDOFF = PROJECT / "Handoff"
OUTPUT = HANDOFF / "A1_A4_Cross_Site_Challenge"
SINGLE = HANDOFF / "A1_A4_Independent_Gallery"
MULTI = HANDOFF / "A1_A4_Independent_Graph"
REVIEW_NAME = "SafeCity_A1_A4_Cross_Site_Challenge_Review"
SEED = 261201
BANDS = ((0, 150), (150, 540))
CASES = (
    ("T1-Q02", ("A1-CH6", "A2-D04")),
    ("IG1-Q02", ("A1-CH6", "A3-CH1")),
    ("T1-Q04", ("A1-CH6", "A2-D04")),
    ("IG2-Q01", ("A4-CH2", "A3-CH13")),
    ("T1-Q05", ("A1-CH6", "A2-D04")),
    ("IG3-Q01", ("A1-CH6", "A2-D04")),
    ("T1-Q08", ("A1-CH6", "A2-D04")),
    ("T3-Q11", ("A3-CH8", "A3-CH13")),
    ("IG4-Q01", ("A3-CH3", "A3-CH13")),
    ("IG3-Q03", ("A1-CH6", "A2-D04")),
    ("IG4-Q02", ("A3-CH3", "A3-CH13")),
    ("IG3-Q05", ("A1-CH6", "A3-CH1")),
    ("IG3-Q06", ("A1-CH6", "A2-D04")),
    ("IG4-Q03", ("A3-CH3", "A3-CH13")),
)

sys.path.insert(0, str(HERE.parent / "A1_A4_Independent_Graph_20261130"))
from build_independent_graph_review import (
    CATALOG, SOURCE_MEDIA, clock, digest, load, previously_seen, shape_eligible, track_key,
)

from render_review import GRAPH, canonical, read_csv, visual_distance


def local_path(value, base):
    if value.startswith("file:"):
        uri = urlsplit(value)
        if uri.scheme != "file" or uri.netloc:
            raise ValueError("Expected a local path")
        return Path(unquote(uri.path).lstrip("/")).resolve(strict=True)
    return (base / unquote(value)).resolve(strict=True)


def with_paths(node, base):
    view = {k: deepcopy(node[k]) for k in ("camera", "clip", "track", "source", "images")}
    view["source"] = local_path(view["source"], base).as_uri()
    for im in view["images"]:
        im["path"] = local_path(im["path"], base).as_uri()
    view["kind"] = "car"
    view["elapsed"] = view["images"][0]["elapsed"]
    return view


def reviewed_pools():
    published = load(SINGLE / "Review_manifest.json")
    single_frozen = load(SINGLE / "Frozen_Shared_Gallery_Manifest.json")
    published_views = {v["id"]: v for c in published["cohorts"] for v in (*c["queries"], *c["gallery"])}
    masked = {}
    views = {}
    queries = {}
    observed = {track_key(v) for v in published_views.values()}
    for id, asset in single_frozen["inputs"].items():
        view = with_paths(published_views[id], SINGLE)
        selected = asset["source_image_index"]
        view["images"].insert(0, view["images"].pop(selected))
        view["elapsed"] = view["images"][0]["elapsed"]
        views[id] = view
        masked[id] = (SINGLE / asset["png"]).resolve(strict=True)
    for c in single_frozen["cohorts"]:
        for q in c["queries"]:
            queries[q["id"]] = (q["matches"], c["gallery"])

    multi_frozen = load(MULTI / "Frozen_Masked_Manifest.json")
    for id, asset in multi_frozen["inputs"].items():
        views[id] = with_paths(asset["view"], MULTI)
        masked[id] = (MULTI / asset["masked"]).resolve(strict=True)
    for q in multi_frozen["queries"]:
        if q["status"] in {"match", "no_match"}:
            queries[q["id"]] = (q["verified_matches"], q["retained_gallery_ids"])
    observed.update(track_key(v) for c in load(MULTI / "Review_manifest.json")["cohorts"]
                    for q in c["queries"] for v in (q, *q["gallery"]))
    return views, masked, queries, observed


@lru_cache(maxsize=None)
def visual_row(path):
    with Image.open(path) as img:
        w, h = img.size
    return {"crop": {"jpg": str(path)}, "aspect": math.log(w / h)}


def similarity_proxy(query, candidate):
    q, g = (local_path(x["images"][0]["path"], SOURCE_MEDIA) for x in (query, candidate))
    return visual_distance(visual_row(q), visual_row(g))


def shortlist(query, rows_by_time, delta_band, used, blocked_times, rng):
    time = clock(query["images"][0]["stamp"])
    lo, hi = delta_band
    eligible = [(t, v) for t, v in rows_by_time if lo <= abs(t - time) <= hi
                and track_key(v) not in used and not any(abs(t - control) <= 50 for control in blocked_times)]
    rng.shuffle(eligible)
    sample = []
    for t, v in eligible:
        if shape_eligible(v["images"][0]["path"]):
            sample.append((t, v))
        if len(sample) == 16:
            break
    if not sample:
        return None
    t, selected = min(sample, key=lambda x: (similarity_proxy(query, x[1]), track_key(x[1])))
    return selected, {
        "time_band_seconds": [lo, hi], "raw_signed_delta_seconds": round(t - time, 3),
        "crop_color_and_aspect_pool_count": len(sample),
    }


def build():
    views, masks, labeled, earlier = reviewed_pools()
    previously_used, controls = previously_seen()
    fresh_used = set(previously_used) | earlier
    blocked_count = len(fresh_used)
    crosswalk = {canonical(r["nvr_channel"]): r["site_id"] for r in read_csv(GRAPH / "nvr_channel_map.csv")}
    cameras = {c for _, dest in CASES for c in dest}
    by_camera = {cam: [] for cam in cameras}
    for v in load(CATALOG)["gallery"]:
        if v["camera"] in cameras and track_key(v) not in fresh_used:
            by_camera[v["camera"]].append((clock(v["images"][0]["stamp"]), v))
    reserved_known = {track_key(views[id]) for source, _ in CASES for id in (source, *labeled[source][0])}
    rng = Random(SEED)
    cases = []
    for i, (source, destinations) in enumerate(CASES, 1):
        case_id = f"CS{i:02d}"
        q = views[source]
        origin = crosswalk[q["camera"]]
        matches, available = labeled[source]
        for match in matches:
            if origin == crosswalk[views[match]["camera"]]:
                raise ValueError(f"Expected distinct sites for {source}")
        if origin in {crosswalk[c] for c in destinations} or len({crosswalk[c] for c in destinations}) != 2:
            raise ValueError(f"Expected two different destination sites for {source}")
        negatives = sorted((id for id in available if id not in matches
                            and track_key(views[id]) not in reserved_known),
                           key=lambda id: (similarity_proxy(q, views[id]), id))
        existing = []
        used_sites = {crosswalk[c] for c in destinations}
        for key in negatives:
            if crosswalk.get(views[key]["camera"]) not in used_sites:
                existing.append(key)
                break
        existing += [key for key in negatives if key not in existing][:2 - len(existing)]
        if len(existing) != 2:
            raise ValueError(f"Could not reuse two reviewed different vehicles for {source}")
        for key in existing:
            reserved_known.add(track_key(views[key]))
        gallery = []

        def item(sighting, status, annotation):
            return {"id": f"{case_id}-{len(gallery) + 1:02d}", "sighting": sighting,
                    "review_status": status, **annotation}

        for key in (*matches, *existing):
            gallery.append(item(views[key], "verified_same" if key in matches else "verified_different",
                                {"previous_id": key, "reused_mask": masks[key].as_uri()}))
        for cam in destinations:
            for band in BANDS:
                selection = shortlist(q, by_camera[cam], band, fresh_used, controls.get(cam, ()), rng)
                if selection is None:
                    extended = (band[0], band[1] + 120)
                    selection = shortlist(q, by_camera[cam], extended, fresh_used, controls.get(cam, ()), rng)
                if selection is None:
                    raise ValueError(f"No unused quality crop for {source} to {cam} in band {band}")
                v, why = selection
                fresh_used.add(track_key(v))
                gallery.append(item(with_paths(v, SOURCE_MEDIA), "needs_review", {"selection": why}))
        if len({crosswalk[g["sighting"]["camera"]] for g in gallery}) < 3:
            raise ValueError(f"The challenge for {source} must cover at least three destination sites")
        for v in (q, *(g["sighting"] for g in gallery)):
            v["site"] = crosswalk[v["camera"]]
        cases.append({"id": case_id, "vehicle_class": "car", "query": q, "gallery": gallery,
                      "previous_query_id": source, "reused_query_mask": masks[source].as_uri(),
                      "previous_matched_tracks": len(matches)})
    assert len(fresh_used) - blocked_count == len(cases) * 4
    return cases, blocked_count


def publish(cases, blocked):
    template_base = HANDOFF / "A1_A4_ReID_Gallery_Pilot"
    template = (template_base / "gallery_template.html").read_text(encoding="utf-8")
    styles = (HANDOFF / "A1_A4_Cross_Camera_Review" / "review_template.html").read_text(encoding="utf-8")
    style = styles.split("<style>", 1)[1].split("</style>", 1)[0]
    public = [{**{k: c[k] for k in ("id", "vehicle_class", "query")},
               "gallery": [{k: g[k] for k in ("id", "sighting", "review_status")} for g in c["gallery"]]}
              for c in cases]
    payload = json.dumps(public, sort_keys=True)
    version = sha256(payload.encode()).hexdigest()[:12]
    a, b = template.index("<header>"), template.index("</header>") + len("</header>")
    template = template[:a] + (
        "<header><h1>A1–A4 cross-site lookalike review</h1>"
        "<p>Review the four new candidates for each query. The previously verified tracks are shown for reference. "
        "Mark whether each new candidate is the same physical vehicle and whether its track is usable.</p>"
        "<p>Use <strong>Uncertain</strong> for an unresolved match or <strong>Mixed track</strong> when the crops switch vehicles. "
        "Open a crop or source clip when model and color alone are ambiguous.</p></header>"
    ) + template[b:]
    edits = (
        ("A1–A4 Re-ID pilot gallery review", "A1–A4 cross-site lookalike review"),
        ("safecity-a1-a4-gallery-pilot-v1", f"safecity-a1-a4-cross-site-{version}"),
        ("SafeCity_A1_A4_ReID_Gallery_Review.csv", REVIEW_NAME + ".csv"),
        ("Too blurry or small</option>", 'Too blurry or small</option><option value="mixed_track">Mixed track</option>'),
        ("Gallery '+(i+1)", "Candidate '+id"),
        ("The candidate list will be checked before any scoring. Image links open native crops.",
         "Crop links open the original images at full size."),
        ("<article><h2>", '<article id="review-DOLLAR{c.id}"><h2>'),
        ('<div id="cases"></div>', '<nav id="caseNav" aria-label="Jump to query" style="display:flex;gap:10px;flex-wrap:wrap;margin-top:10px"></nav><div id="cases"></div>'),
        ("const targets=cases.flatMap", "document.getElementById('caseNav').innerHTML=cases.map(c=>`<a href=\"#review-DOLLAR{c.id}\">DOLLAR{c.id}</a>`).join('');\nconst targets=cases.flatMap"),
    )
    for old, new in edits:
        if old not in template:
            raise ValueError(f"Review template mismatch for {old}")
        template = template.replace(old, new.replace("DOLLAR{", "$" + "{"))
    html = template.replace("/*__STYLE__*/", style).replace("/*__DATA__*/", payload.replace("</", "<\\/"))
    manifest = {
        "status": "targeted_calibration_challenge_awaiting_new_candidate_review", "version": version,
        "note": "Challenge reuses previously scored queries for development and calibration. "
                "The paper test needs fresh identities.",
        "selection_seed": SEED, "excluded_for_fresh_candidates": blocked,
        "provenance": {path.name: digest(path) for path in (
            SINGLE / "Frozen_Shared_Gallery_Manifest.json", MULTI / "Frozen_Masked_Manifest.json", CATALOG,
        )},
        "cases": cases,
    }
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / "Review_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (OUTPUT / (REVIEW_NAME + ".html")).write_text(html, encoding="utf-8")
    print(version, "queries", len(cases), "excluded track keys", blocked)
    print(Counter(g["review_status"] for c in cases for g in c["gallery"]))


if __name__ == "__main__":
    publish(*build())
