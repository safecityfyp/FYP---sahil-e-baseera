"""Build a new multi-camera comparison without reading model embeddings or rankings."""

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from datetime import datetime
from functools import lru_cache
from hashlib import file_digest, sha256
import json
from pathlib import Path
from random import Random
import sys
from urllib.parse import unquote

from PIL import Image

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
HANDOFF = PROJECT / "Handoff"
OUTPUT = HANDOFF / "A1_A4_Independent_Graph"
SINGLE_CAMERA = HERE.parent / "A1_A4_Independent_Gallery_20261130"
SOURCE_MEDIA = HANDOFF / "A1_A4_Multi_Camera_Discovery"
CATALOG = HERE.parent / "A1_A4_Multi_Camera_Discovery_20261130" / "Track_Index.json"
REVIEW_NAME = "SafeCity_A1_A4_Independent_Graph_Review"
DATE = "2026-10-09"
SEED = 261130
WINDOWS = (
    ("Japan Gate", "A2-D04", ("A2-D02", "A1-CH6", "A3-CH5"), ("16:33", "17:23", "17:47")),
    ("A Chowk", "A3-CH2", ("A3-CH3", "A4-CH2", "A3-CH13"), ("16:37", "16:53", "17:23")),
    ("Graveyard", "A1-CH3", ("A1-CH6", "A1-CH1", "A3-CH1"), ("17:12", "17:25", "17:39")),
    ("Main entrance", "A4-CH2", ("A4-CH8", "A4-CH10", "A3-CH8"), ("16:43", "17:06", "17:51")),
)
STRATA = ("first_nearby", "second_nearby", "wider_time_sample")
VIEW_LABELS = {
    "A2-D04": "Japan Gate exit view",
}

sys.path.insert(0, str(SINGLE_CAMERA))
from build_independent_review import previous_tracks


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path):
    with path.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def track_key(view):
    return view["camera"], view["clip"], int(view["track"])


def clock(stamp):
    return datetime.fromisoformat(stamp).timestamp()


def previously_seen():
    seen, controls = previous_tracks()
    for name in ("A1_A4_Independent_Gallery", "A1_A4_Multi_Camera_Discovery", "A1_A4_Graph_Search_Review"):
        manifest = load(HANDOFF / name / "Review_manifest.json")
        for group in manifest.get("cohorts", manifest.get("cases", [])):
            entries = [*group.get("queries", []), *group.get("anchors", []), *group["gallery"]]
            if "query" in group:
                entries.append(group["query"])
            seen.update(track_key(v.get("sighting", v)) for v in entries)
    graph = HERE.parent / "A1_A4_Graph_Search_20261130"
    for case in load(graph / "Replay_Results.json")["cases"]:
        seen.add(track_key(case["query"]))
        seen.update(tuple(target["track_key"]) for target in case["targets"])
        for results in case["top"].values():
            seen.update(track_key(h) for h in results["hits"])
    return seen, controls


def media_path(uri):
    return (SOURCE_MEDIA / unquote(uri)).resolve(strict=True)


@lru_cache(maxsize=None)
def shape_eligible(uri):
    with Image.open(media_path(uri)) as crop:
        width, height = crop.size
    return min(width, height) >= 100 and max(width, height) >= 175 and 0.42 <= width / height <= 3.6


def track_rows(index, exclusions, controls):
    needed = {cam for _, origin, dest, _ in WINDOWS for cam in (origin, *dest)}
    windows = [clock(f"{DATE}T{t}:00") for _, _, _, times in WINDOWS for t in times]
    rows = defaultdict(list)
    for view in index["gallery"]:
        camera = view["camera"]
        if camera not in needed or track_key(view) in exclusions:
            continue
        time = clock(view["images"][0]["stamp"])
        if not any(abs(time - t) <= 800 for t in windows):
            continue
        if any(abs(time - t) < 50 for t in controls.get(camera, ())):
            continue
        rows[camera].append((time, view))
    return {cam: sorted(items, key=lambda x: (x[0], track_key(x[1]))) for cam, items in rows.items()}


def sample_near(rows, when, used, limit):
    times = [t for t, _ in rows]
    a, b = bisect_left(times, when - limit), bisect_right(times, when + limit)
    return [(t, v) for t, v in rows[a:b] if track_key(v) not in used]


def choose_gallery(query_time, cameras, rows, used, rng):
    result = []
    for camera in cameras:
        options = sample_near(rows[camera], query_time, used, 540)
        nearby = sorted(
            ((t, v) for t, v in options if abs(t - query_time) <= 300),
            key=lambda x: (abs(x[0] - query_time), track_key(x[1])),
        )
        wider = [(t, v) for t, v in options if 120 <= abs(t - query_time) <= 540]
        close = []
        for t, v in nearby:
            if shape_eligible(v["images"][0]["path"]):
                close.append((t, v))
            if len(close) == 2:
                break
        if len(close) < 2:
            return None
        close_keys = {track_key(x[1]) for x in close}
        rng.shuffle(wider)
        wide = next(((t, v) for t, v in wider if track_key(v) not in close_keys
                     and shape_eligible(v["images"][0]["path"])), None)
        if wide is None:
            return None
        chosen = close + [wide]
        result.extend((t, v, stratum) for (t, v), stratum in zip(chosen, STRATA, strict=True))
    return result


def public_view(view, label):
    path = media_path(view["source"])
    photos = [{**im, "path": media_path(im["path"]).as_uri()} for im in view["images"]]
    return {
        "id": label, "camera": view["camera"], "clip": view["clip"], "track": view["track"],
        "source": path.as_uri(), "elapsed": view["elapsed"], "images": photos,
        "site_label": VIEW_LABELS.get(view["camera"]),
    }


def build(index, excluded, controls):
    rows = track_rows(index, excluded, controls)
    used = set()
    rng = Random(SEED)
    groups = []
    picks = {}
    for number, (name, origin, cameras, times) in enumerate(WINDOWS, 1):
        label = f"IG{number}"
        queries = []
        for center in times:
            anchor = clock(f"{DATE}T{center}:00")
            # Two distinct temporal slots per bin, chosen without comparing vehicle pixels.
            for target in (anchor - 50, anchor + 50):
                options = sorted(sample_near(rows[origin], target, used, 140),
                                 key=lambda x: (abs(x[0] - target), track_key(x[1])))
                for t, query in options:
                    if any(abs(t - clock(v["images"][0]["stamp"])) < 30 for v in queries):
                        continue
                    if not shape_eligible(query["images"][0]["path"]):
                        continue
                    forbidden = used | {track_key(query)}
                    gallery = choose_gallery(t, cameras, rows, forbidden, rng)
                    if gallery is not None:
                        break
                else:
                    raise ValueError(f"No eligible new query at {origin} near {center}")
                qid = f"{label}-Q{len(queries) + 1:02d}"
                gallery.sort(key=lambda x: (x[1]["camera"], x[0], track_key(x[1])))
                entries = []
                for i, (time, candidate, stratum) in enumerate(gallery, 1):
                    gid = f"{qid}-G{i:02d}"
                    entries.append(public_view(candidate, gid))
                    picks[gid] = {"stratum": stratum, "raw_signed_gap_seconds": round(time - t, 3)}
                    used.add(track_key(candidate))
                used.add(track_key(query))
                queries.append({**public_view(query, qid), "gallery": entries})
        groups.append({"id": label, "name": name, "query_camera": origin, "cameras": list(cameras), "queries": queries})
    shown = [track_key(v) for c in groups for q in c["queries"] for v in (q, *q["gallery"])]
    if len(shown) != len(used) or set(shown) & excluded:
        raise ValueError("A displayed track was reused")
    return groups, picks


def render(groups):
    template = (SINGLE_CAMERA / "review_template.html").read_text(encoding="utf-8")
    source = json.dumps(groups, sort_keys=True)
    version = sha256(source.encode("utf-8")).hexdigest()[:12]
    a, b = template.index("<header>"), template.index("</header>") + len("</header>")
    template = template[:a] + (
        "<header><h1>A1–A4 independent graph review</h1>"
        "<p>Each query has nine candidate tracks across three cameras. Tick every card showing the same physical vehicle. "
        "After checking the gallery, choose <strong>All matches marked</strong>, <strong>No match</strong>, "
        "or <strong>Uncertain</strong> for a lookalike you cannot resolve.</p>"
        "<p>Flag tracks that mix vehicles or have no usable crop. Use the source links and open crops at full size "
        "when the model, color or viewing angle makes two cars hard to tell apart. Mark possible duplicate passages in the notes.</p></header>"
    ) + template[b:]
    updates = (
        ("A1–A4 shared-gallery identity review", "A1–A4 independent graph review"),
        ("Camera pair", "Camera group"),
        ("sc-a1-a4-independent-gallery-20261130-v1", f"sc-a1-a4-independent-graph-{version}"),
        ("SafeCity_A1_A4_Independent_Gallery_Review.csv", REVIEW_NAME + ".csv"),
        ("const duplicates = new Map(cohorts.flatMap(c => c.visual_checks.duplicate_fragments || []).map(f => [f.exclude, f]));",
         "const activeGallery = () => cohort.queries[selected].gallery;\nconst duplicates = new Map();"),
        ("<section aria-label=\"Shared gallery\">", "<section aria-label=\"Candidate gallery\">"),
        ("<h2>Shared gallery</h2>", "<h2>Candidate gallery</h2>"),
        ("cohort.gallery.filter", "activeGallery().filter"),
        ("cohort.gallery.map", "activeGallery().map"),
        ("cohort.gallery_camera+' · '+retainedCount+' retained tracks · chronological order'",
         "cohort.cameras.length+' cameras · '+retainedCount+' retained tracks · grouped by camera'"),
        ("(cohort.visual_checks.match_cues||[])", "[]"),
        ("(cohort.visual_checks.query_recheck||[])", "[]"),
        ("c.query_camera+' → '+c.gallery_camera", "c.name+' · '+c.query_camera"),
        ("selected===0?'disabled':'')", "selected===0&&cohort===cohorts[0]?'disabled':'')"),
        ("selected+1===cohort.queries.length?'disabled':'')",
         "selected+1===cohort.queries.length&&cohort===cohorts.at(-1)?'disabled':'')"),
        ("selected--;render();",
         "if(selected===0){cohort=cohorts[cohorts.indexOf(cohort)-1];selected=cohort.queries.length-1;}else selected--;render();"),
        ("selected++;render();",
         "if(selected+1===cohort.queries.length){cohort=cohorts[cohorts.indexOf(cohort)+1];selected=0;}else selected++;render();"),
        ("for (const g of c.gallery)", "for (const g of c.queries.flatMap(q=>q.gallery))"),
        ("for (const entry of cohort.queries)", "for (const entry of [cohort.queries[selected]])"),
        ("esc(view.camera)+' · '+esc(view.images[0].stamp.substring(11,19))",
         "esc(view.camera)+' · '+esc(view.images[0].stamp.substring(11,19))+(view.site_label?' · '+esc(view.site_label):'')"),
    )
    for old, new in updates:
        if old not in template:
            raise ValueError(f"Review template does not contain {old}")
        template = template.replace(old, new)
    return template.replace("/*__COHORTS__*/", source.replace("</", "<\\/")), version


def main():
    excluded, controls = previously_seen()
    groups, picks = build(load(CATALOG), excluded, controls)
    html, version = render(groups)
    manifest = {
        "status": "frozen_candidates_awaiting_identity_review", "version": version,
        "recording_date": DATE, "source_catalog_sha256": digest(CATALOG), "selection_seed": SEED,
        "excluded_previously_seen_track_keys": len(excluded),
        "selection": "Two fresh car queries near each of three preselected time bins per origin. "
                     "For each query, choose the two closest raw timestamps within 300 seconds and one seeded "
                     "track from 120–540 seconds per destination camera. Image dimensions screen crop quality. "
                     "No appearance scores, graph travel windows or camera-time corrections select candidates.",
        "origin_windows": {label: times for label, _, _, times in WINDOWS},
        "candidate_provenance": picks, "cohorts": groups,
    }
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / "Review_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (OUTPUT / (REVIEW_NAME + ".html")).write_text(html, encoding="utf-8")
    print(version, len(excluded), "excluded prior keys")
    print(len(groups), "camera groups,", sum(len(c["queries"]) for c in groups), "queries,", len(picks), "candidates")
    print(Counter(x["stratum"] for x in picks.values()))


if __name__ == "__main__":
    main()
