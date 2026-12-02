"""Replay exact cosine search and export a visual, label-aware reality test."""

import argparse
from collections import Counter
from datetime import datetime, timedelta
from functools import lru_cache
from html import escape
from io import BytesIO
from pathlib import Path
import base64

import numpy as np
from PIL import Image
import polars as pl

from index_tracks import EPOCH, HERE, PLAN, PROJECT, read_json, sha256, write_json

HANDOFF = PROJECT / "Handoff"
EXPERIMENTS = PROJECT / "Experiments"
GRAPH_REPLAY = EXPERIMENTS / "A1_A4_Graph_Search_20261130"
EVIDENCE = {
    "replay": GRAPH_REPLAY / "Replay_Results.json",
    "discovery_review": HANDOFF / "A1_A4_Multi_Camera_Discovery/Reviewed_identity_links.json",
    "graph_review": HANDOFF / "A1_A4_Graph_Search_Review/Reviewed_identity_links.json",
    "main_road_review": HANDOFF / "Main_Road_Review/Reviewed_identity_links.json",
    "main_road_candidates": HANDOFF / "Main_Road_Review/Review_manifest.json",
}
START = datetime(2026, 10, 9, 16)
END = START + timedelta(hours=2)
WINDOWS = {"full": "Full two hours", "time": "±15 minutes"}
ALL_WINDOWS = {"all": "All recorded times", **WINDOWS}
CUTS = (0.70, 0.75, 0.80, 0.85)
LABELS = {1: "Verified same", -1: "Verified different", 0: "Unreviewed"}


def track_key(row):
    return row["camera"], row["clip"], int(row["track"])


def catalog():
    source = {name: read_json(path) for name, path in EVIDENCE.items()}
    cases = {}
    for entry in source["replay"]["cases"]:
        query = track_key(entry["query"])
        known = {tuple(t["track_key"]) for t in entry["targets"]}
        negative = {track_key(hit) for mode in entry["top"].values() for hit in mode["hits"]
                    if hit["label"] == "known_different"}
        cases[entry["id"]] = {"id": entry["id"], "name": entry["name"], "query": query,
                              "known": known, "different": negative, "source": "A1–A4 verified reference groups"}
    for row in source["discovery_review"]["judgments"]:
        case = cases[row["query_id"]]
        if row["status"] == "verified_same":
            case["known"].add(track_key(row["candidate"]))
        elif row["status"] == "different_vehicle":
            case["different"].add(track_key(row["candidate"]))
    for row in source["graph_review"]["judgments"]:
        case = cases[row["query_id"]]
        if row["status"] == "known_same":
            case["known"].add(tuple(row["candidate_key"]))
        elif row["status"] == "known_different":
            case["different"].add(tuple(row["candidate_key"]))
    road_name = "Phase 2 Circular–Glorious–63 Kanal"
    road_cards = {q["id"]: q for c in source["main_road_candidates"]["cohorts"] if c["id"] == "MR3"
                  for q in c["queries"]}
    for cohort in source["main_road_review"]["cohorts"]:
        if cohort["id"] != "MR3":
            continue
        for row in cohort["queries"]:
            assert row["usable_for_reviewed_gallery"] and row["verified_matches"]
            card = road_cards[row["id"]]
            assert track_key(card) == tuple(row["query"])
            known = {tuple(match["track"]) for match in row["verified_matches"]}
            retained = set(row["retained_gallery_ids"])
            different = {track_key(g) for g in card["gallery"] if g["id"] in retained and
                         track_key(g) not in known}
            cases[row["id"]] = {"id": row["id"], "name": f"Main-road car {row['id'][-2:]}",
                                "query": tuple(row["query"]), "known": known, "different": different,
                                "source": road_name}
    for case in cases.values():
        case["known"].discard(case["query"])
        assert case["known"] and not case["known"] & case["different"], case["id"]
    assert len(cases) == 10 and len({case["query"] for case in cases.values()}) == 10
    return list(cases.values())


def key(row):
    return row["camera"], row["clip_stem"], row["track_id"]


def format_time(seconds):
    return (EPOCH + timedelta(seconds=float(seconds))).isoformat(timespec="milliseconds")


def threshold_counts(order, scores, labels, cutoff, known_total):
    hits = order[scores[order] >= cutoff]
    accepted = labels[hits]
    true = int((accepted == 1).sum())
    negative = int((accepted == -1).sum())
    unknown = int((accepted == 0).sum())
    return {"cutoff": cutoff, "known_recovered": true, "known_total": known_total,
            "accepted": len(hits), "verified_false_positives": negative, "unreviewed": unknown,
            "false_positive_upper_bound": negative + unknown}


def ranks(allowed, scores, cameras, labels):
    eligible = np.flatnonzero(allowed)
    order = eligible[np.argsort(-scores[eligible], kind="stable")]
    destinations = Counter()
    by_rank = {}
    for global_rank, row in enumerate(order, 1):
        camera = cameras[row]
        destinations[camera] += 1
        by_rank[int(row)] = (global_rank, destinations[camera])
    first_match = next((i for i, row in enumerate(order) if labels[row] == 1), None)
    ahead = labels[order[:first_match]] if first_match is not None else ()
    return order, by_rank, destinations, first_match, int(np.count_nonzero(np.asarray(ahead) == 0))


def search(cases, rows, vectors, audit, top_k=5, all_recorded_times=False):
    row_ids = {key(row): i for i, row in enumerate(rows)}
    counts = {tuple(item[:3]): item[3:] for item in audit["dropped_tracks"]}
    missing_keys = {tuple(item[:3]) for item in audit["missing_listed_crops"]}
    cameras = np.asarray([row["camera"] for row in rows])
    seconds = np.asarray([row["time_seconds"] for row in rows])
    in_scope = (seconds >= (START - EPOCH).total_seconds()) & (seconds < (END - EPOCH).total_seconds())
    results = []

    for case in cases:
        q = row_ids[case["query"]]
        if not in_scope[q]:
            raise ValueError(f"Query anchor outside two-hour window: {case['query']}")
        delta = seconds - seconds[q]
        same_camera_excluded = (cameras == cameras[q]) & (np.abs(delta) <= 30)
        full = in_scope & ~same_camera_excluded
        windows = {"full": full, "time": full & (np.abs(delta) <= 900)}
        options = {"all": ~same_camera_excluded, **windows} if all_recorded_times else windows
        scores = vectors @ vectors[q]
        labels = np.zeros(len(rows), dtype=np.int8)
        labels[[row_ids[x] for x in case["known"] if x in row_ids]] = 1
        labels[[row_ids[x] for x in case["different"] if x in row_ids]] = -1

        targets = {}
        for track in sorted(case["known"]):
            idx = row_ids.get(track)
            drop = counts.get(track)
            targets[track] = {
                "key": track, "embedding_row": idx,
                "cosine": float(scores[idx]) if idx is not None else None,
                "time": format_time(seconds[idx]) if idx is not None else None,
                "delta_seconds": float(delta[idx]) if idx is not None else None,
                "drop_crop_counts": drop, "missing_manifest_crop": track in missing_keys,
                "ranks": {},
            }
        windows = {}
        for mode, allowed in options.items():
            order, by_rank, destinations, first_match, unresolved_ahead = ranks(
                allowed, scores, cameras, labels
            )
            for track, target in targets.items():
                idx = target["embedding_row"]
                if idx is None:
                    excluded = "Fewer than two available crops" if target["drop_crop_counts"] is not None else "Track absent from index"
                elif mode != "all" and not in_scope[idx]:
                    excluded = "Outside 16:00–18:00"
                elif same_camera_excluded[idx]:
                    excluded = "Same camera within ±30 s"
                elif mode == "time" and abs(delta[idx]) > 900:
                    excluded = "Outside ±15 min"
                else:
                    assert allowed[idx] and idx in by_rank, (mode, track)
                    excluded = None
                ranked = by_rank[idx] if excluded is None else (None, None)
                target["ranks"][mode] = {"global": ranked[0], "camera": ranked[1],
                                          "camera_gallery": destinations[track[0]], "excluded": excluded}

            windows[mode] = {
                "gallery_size": len(order), "known_eligible": int((labels[order] == 1).sum()),
                "gallery_by_recorder": dict(Counter(camera.split("-")[0] for camera in cameras[order])),
                f"known_at_{top_k}": int((labels[order[:top_k]] == 1).sum()),
                "first_known_rank": first_match + 1 if first_match is not None else None,
                "unreviewed_ahead_of_first_known": unresolved_ahead,
                "known_different_ahead_of_first_known": int(first_match - unresolved_ahead) if first_match is not None else None,
                f"top{top_k}": [{"embedding_row": int(i), "key": key(rows[i]), "rank": j,
                          "cosine": float(scores[i]), "label": LABELS[labels[i]],
                          "time": format_time(seconds[i]), "delta_seconds": float(delta[i]),
                          "camera_rank": by_rank[int(i)][1]}
                         for j, i in enumerate(order[:top_k], 1)],
                "thresholds": [threshold_counts(order, scores, labels, cutoff, len(targets)) for cutoff in CUTS],
            }
        results.append({
            "id": case["id"], "name": case["name"], "source": case["source"],
            "query_key": case["query"], "query_row": q, "query_time": format_time(seconds[q]),
            "verified_destination_cameras": sorted({t[0] for t in targets if t[0] != cameras[q]}),
            "same_camera_exclusions": int(same_camera_excluded.sum() if all_recorded_times
                                          else (in_scope & same_camera_excluded).sum()),
            "targets": list(targets.values()), "windows": windows,
        })
    return results


def aggregate(results, modes=WINDOWS, top_k=5):
    known = sum(len(case["targets"]) for case in results)
    summaries = {}
    for mode in modes:
        windows = [case["windows"][mode] for case in results]
        sizes = [w["gallery_size"] for w in windows]
        eligible = sum(w["known_eligible"] for w in windows)
        thresholds = []
        for i, cutoff in enumerate(CUTS):
            totals = {k: sum(w["thresholds"][i][k] for w in windows) for k in (
                "known_recovered", "accepted", "verified_false_positives", "unreviewed", "false_positive_upper_bound"
            )}
            thresholds.append({"cutoff": cutoff, **totals})
        summaries[mode] = {
            "gallery_min": min(sizes), "gallery_max": max(sizes), "known_total": known, "known_eligible": eligible,
            f"known_at_{top_k}": sum(w[f"known_at_{top_k}"] for w in windows),
            "queries_with_known_first": sum(w["first_known_rank"] == 1 for w in windows),
            f"queries_with_known_top{top_k}": sum(w[f"known_at_{top_k}"] > 0 for w in windows),
            "thresholds": thresholds,
        }
    return summaries


def fmt_count(value):
    return f"{value:,}"


def ratio(num, denom):
    return f"{num}/{denom} ({num / denom:.1%})" if denom else "—"


def rank_text(target, mode):
    rank = target["ranks"][mode]
    if rank["global"] is None:
        return rank["excluded"]
    return f"#{rank['global']:,} global · #{rank['camera']:,}/{rank['camera_gallery']:,} on camera"


def evidence_text(target):
    if target["cosine"] is not None:
        return f"{target['cosine']:.6f}"
    if target["drop_crop_counts"] is not None:
        actual, listed = target["drop_crop_counts"]
        return f"— ({actual} available, {listed} listed)"
    return "—"


def method(data):
    audit = data["selection"]
    if "all" in data.get("windows", {}):
        return (
            f"Indexed {audit['recordings']} recordings from all 12 NVRs. All recorded times is an unrestricted "
            "gallery. The fixed two-hour comparison uses 9 October 2026, 16:00 inclusive to 18:00 exclusive. "
            "The ±15-minute gallery intersects that interval with each query's ±15-minute window. Every mode "
            "excludes the query camera within ±30 seconds and keeps it eligible at other times. Search is exact "
            "cosine on the same frozen Occurra vectors, with track-key ordering for ties. Times use the median "
            "saved-crop filename-plus-PTS estimate. No graph or camera-clock correction was applied. B2's raw "
            "timestamps have a later clock band, so its tracks enter the unrestricted gallery and can fall "
            "outside the timed galleries."
        )
    return (
        f"All {audit['recordings']} recordings from A1–A4, C2 and C3 were indexed, then searched on "
        "9 October 2026 from 16:00 inclusive through 18:00 exclusive. The ±15-minute gallery is a subset "
        "of the two-hour gallery. The query camera is excluded within ±30 seconds in both. All other eligible "
        "tracks remain searchable, including same-camera tracks at other times. Times use the median saved-crop "
        "filename-plus-PTS estimate and are approximate. The search uses raw cosine, no graph bonus or clock correction. "
        "Equal scores use the sorted track key order."
    )


def result_note():
    return (
        "Recall uses every verified target track in this cohort, including tracks removed by the two-crop minimum or time filters. "
        "Eligible-only recall is also reported. An unreviewed above-threshold hit may be another sighting or a wrong car. "
        "Verified false positives give the lower bound and counting all unreviewed hits as wrong gives the upper bound. "
        "Counts are query–candidate track occurrences. Several tracks can describe one vehicle passage."
    )


def markdown(data):
    audit = data["selection"]
    cases = data["queries"]
    modes = data.get("windows", WINDOWS)
    top_k = data.get("top_k", 5)
    lines = ["# Full-NVR Occurra Re-ID reality test", "", method(data), "",
             f"**{audit['indexed']:,} indexed car tracks, {audit['encoded_crops']:,} encoded JPEGs, {len(cases)} query cars.**",
             "", "## Crop and track selection", "",
             "| Measure | Count |", "| --- | ---: |"]
    for name, value in [
        ("Recorded car track rows", audit["car_tracks"]),
        ("Dropped with no available crop", audit.get("dropped_0_crops", 0)),
        ("Dropped with one available crop", audit.get("dropped_1_crops", 0)),
        ("Indexed using top two size-qualified crops", audit.get("top_two", 0)),
        ("Indexed using one size-qualified crop", audit.get("one_qualified", 0)),
        ("Indexed using largest-crop fallback", audit.get("largest_fallback", 0)),
        ("Manifest-listed JPEGs physically missing", audit.get("missing_listed_crops", 0)),
        ("Verified target tracks rejected by the two-crop rule", len(data["verified_dropped"])),
    ]:
        lines.append(f"| {name} | {value:,} |")
    lines += ["", "The two-crop minimum uses available original JPEGs. Qualified crops are at least 80×50 "
              "native pixels. Within that set, the ranking uses Laplacian variance × √(width × height). "
              "When only one qualifies, the model uses that crop. When none qualifies, it uses the largest available crop. "
              "The code L2-normalizes the individual Occurra vectors, averages them and L2-normalizes the result.", "",
              "## Verified retrieval", ""]
    if data.get("cohort_note"):
        lines.extend([data["cohort_note"], ""])
    header = ["Query", "Verified target tracks"]
    for name in modes.values():
        header.extend([f"{name} gallery", f"{name} best rank"])
    lines.append("| " + " | ".join(header) + " |")
    lines.append("| --- |" + " ---: |" * (len(header) - 1))
    for case in cases:
        cells = [f"{case['id']} · {case['name']}", str(len(case["targets"]))]
        for mode in modes:
            w = case["windows"][mode]
            cells.extend([f"{w['gallery_size']:,}", str(w["first_known_rank"] or "—")])
        lines.append("| " + " | ".join(cells) + " |")
    for mode, name in modes.items():
        summary = data["summary"][mode]
        lines += ["", f"**{name}.** A verified match ranked first on {summary['queries_with_known_first']}/{len(cases)} "
                  f"queries and appeared in the top {top_k} on {summary[f'queries_with_known_top{top_k}']}/{len(cases)}. "
                  f"The top {top_k} contained {summary[f'known_at_{top_k}']}/{summary['known_total']} verified target tracks."]
    if data.get("recorder_coverage"):
        lines += ["", "## Recorder coverage", "",
                  "| Recorder | Indexed tracks | " + " | ".join(modes.values()) + " |",
                  "| --- | ---: |" + " ---: |" * len(modes)]
        for name, info in data["recorder_coverage"].items():
            spans = [f"{info[mode][0]:,}–{info[mode][1]:,}" for mode in modes]
            lines.append(f"| {name} | {info['indexed']:,} | " + " | ".join(spans) + " |")
    lines += ["", "## Acceptance thresholds", "", result_note(), "",
              "| Gallery | Cutoff | Known-track recall | Eligible-only recall | Total hits | Verified false positives | Unreviewed | Possible false positives |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for mode, name in modes.items():
        summary = data["summary"][mode]
        for row in summary["thresholds"]:
            lines.append(f"| {name} | {row['cutoff']:.2f} | {ratio(row['known_recovered'], summary['known_total'])} "
                         f"| {ratio(row['known_recovered'], summary['known_eligible'])} | {row['accepted']:,} "
                         f"| {row['verified_false_positives']:,} | {row['unreviewed']:,} "
                         f"| {row['verified_false_positives']:,}–{row['false_positive_upper_bound']:,} |")
    lines += ["", "## Every verified target track", "",
              "| Query | Camera / source clip / track ID | Cosine | " + " | ".join(modes.values()) + " |",
              "| --- | --- | ---: |" + " --- |" * len(modes)]
    for case in cases:
        for target in case["targets"]:
            positions = " | ".join(rank_text(target, mode) for mode in modes)
            lines.append(f"| {case['id']} | {' / '.join(map(str, target['key']))} | {evidence_text(target)} | {positions} |")
    lines += ["", "## Outputs", "",
              f"- [Visual contact sheet](Contact_Sheet.html) with top-{top_k} lists and per-query cutoffs.",
              "- [Track index](tracks.parquet) and [pooled embeddings](embeddings.npy). Join the Parquet embedding_row "
              "column to the NumPy row number. Crop paths are relative to the project root.",
              "- [Index manifest](Index_Manifest.json), [crop selection audit](Selection_Audit.json) and "
              "[exact search results](Results.json).",
              ""]
    return "\n".join(lines)


@lru_cache(maxsize=400)
def thumb(rel_path):
    with Image.open(PROJECT / rel_path) as original:
        image = original.convert("RGB")
        image.thumbnail((245, 140), Image.Resampling.LANCZOS)
        stream = BytesIO()
        image.save(stream, format="JPEG", quality=86, optimize=True)
    src = "data:image/jpeg;base64," + base64.b64encode(stream.getvalue()).decode("ascii")
    uri = escape((PROJECT / rel_path).as_uri(), quote=True)
    return f'<a href="{uri}"><img src="{src}" alt="Original vehicle crop" loading="lazy"></a>'


def previews(rows, index):
    if index is None:
        return '<span class="muted">No indexed crops</span>'
    return '<div class="previews">' + "".join(thumb(crop["path"]) for crop in rows[index]["selected_crops"]) + "</div>"


def table(headers, rows):
    head = "".join(f"<th>{escape(str(h))}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{v}</td>" for v in row) + "</tr>" for row in rows)
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def html(data, tracks):
    modes = data.get("windows", WINDOWS)
    top_k = data.get("top_k", 5)
    style = """
    :root{color-scheme:light;--ink:#17242e;--muted:#49606e;--line:#d5e0e6;--teal:#006a68}
    *{box-sizing:border-box}body{margin:0;background:#f0f5f7;color:var(--ink);font:15px/1.5 system-ui,sans-serif}
    main{max-width:1550px;margin:auto;padding:32px 26px}h1,h2,h3,p{margin-top:0}h1{font-size:clamp(1.8rem,4vw,3rem);line-height:1.1}
    h2{font-size:1.55rem}h3{margin-bottom:9px}a{color:var(--teal)}
    section,.summary{background:white;border:1px solid var(--line);padding:20px;margin:18px 0;border-radius:12px}
    .jump{display:flex;flex-wrap:wrap;gap:10px}.jump a{border:1px solid var(--line);padding:3px 9px;border-radius:6px}
    .muted{color:var(--muted)}.scored{font-variant-numeric:tabular-nums}
    .hits{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:9px;margin-bottom:16px}
    .card{min-width:0;padding:9px;border:1px solid var(--line);border-radius:8px;background:#fff}
    .Verified-same{border-color:#78a99c;background:#f0fbf5}
    .Verified-different{border-color:#d49b92;background:#fff7f5}.Unreviewed{background:#fffaf0}
    .previews{display:flex;gap:4px;align-items:center}.previews a{flex:1;min-width:0}
    .previews img{display:block;width:100%;height:84px;object-fit:contain;background:#dee7eb;border-radius:3px}
    .query{max-width:420px;margin-bottom:15px}.query img{height:120px}
    .scroll{overflow:auto;margin-bottom:14px}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
    td,th{text-align:left;padding:7px 9px;border-bottom:1px solid var(--line);vertical-align:middle}
    th{background:#eaf1f3}td .previews{min-width:122px;max-width:190px}
    code{font-size:.84em;overflow-wrap:anywhere}.label{font-size:.8rem;font-weight:600;color:var(--muted)}
    @media(max-width:600px){main{padding:16px 8px}section,.summary{padding:12px}.hits{grid-template-columns:repeat(2,minmax(0,1fr))}}
    """
    counts = data["selection"]
    parts = ['<!doctype html><html lang="en"><meta charset="utf-8">',
             '<meta name="viewport" content="width=device-width, initial-scale=1">',
             f"<title>SafeCity · Occurra reality test</title><style>{style}</style><main>",
             "<h1>Occurra full-NVR reality test</h1>",
             f'<p><strong>{counts["indexed"]:,} indexed car tracks · '
             f'{counts["encoded_crops"]:,} crops · {len(data["queries"])} query cars</strong></p>',
             f"<p>{escape(method(data))}</p>",
             '<nav class="jump" aria-label="Jump to query">']
    for case in data["queries"]:
        parts.append(f'<a href="#{case["id"]}">{case["id"]}</a>')
    parts.append("</nav><div class='summary'><h2>Threshold summary</h2>")
    parts.append(f"<p>{escape(result_note())}</p>")
    threshold_headers = ["Gallery", "Cutoff", "Known-track recall", "Eligible-only recall",
                         "Accepted", "Verified false positives", "Unreviewed"]
    threshold_rows = []
    for mode, name in modes.items():
        summary = data["summary"][mode]
        for threshold in summary["thresholds"]:
            threshold_rows.append([name, f"{threshold['cutoff']:.2f}",
                                   ratio(threshold["known_recovered"], summary["known_total"]),
                                   ratio(threshold["known_recovered"], summary["known_eligible"]),
                                   fmt_count(threshold["accepted"]), fmt_count(threshold["verified_false_positives"]),
                                   fmt_count(threshold["unreviewed"])])
    parts.append(table(threshold_headers, threshold_rows) + "</div>")

    for case in data["queries"]:
        qid = case["id"]
        heading = escape(f"{qid} · {case['name']}")
        key_text = escape(" / ".join(map(str, case["query_key"])))
        parts.append(f'<section id="{qid}"><h2>{heading}</h2>'
                     f'<p class="muted">{escape(case["source"])} · Query {case["query_time"][11:]} · '
                     f'Same-camera exclusions {case["same_camera_exclusions"]:,}<br><code>{key_text}</code></p>'
                     f'<div class="query">{previews(tracks, case["query_row"])}</div>')
        for mode, name in modes.items():
            w = case["windows"][mode]
            known = f'first verified match #{w["first_known_rank"]:,}' if w["first_known_rank"] else "no eligible verified match"
            counts = (f" · {w['unreviewed_ahead_of_first_known']:,} unreviewed and "
                      f"{w['known_different_ahead_of_first_known']:,} verified different ahead of it") if w["first_known_rank"] else ""
            parts.append(f"<h3>{name} · {w['gallery_size']:,} tracks</h3><p class='muted'>{known}{counts}</p><div class='hits'>")
            for hit in w[f"top{top_k}"]:
                camera, clip, track = hit["key"]
                label = escape(hit["label"])
                parts.append(f'<article class="card {label.replace(" ", "-")}">'
                             f'<strong>#{hit["rank"]} · {hit["cosine"]:.6f}</strong><br>'
                             f'<span class="label">{label}</span>{previews(tracks, hit["embedding_row"])}'
                             f'<small>{escape(camera)} · track {track} · {hit["delta_seconds"]:+.1f} s<br>'
                             f'<code>{escape(clip)}</code></small></article>')
            parts.append("</div>")
        parts.append("<h3>Verified target tracks</h3>")
        rows = [[escape(" / ".join(map(str, t["key"]))), previews(tracks, t["embedding_row"]),
                 escape(evidence_text(t)), f"{t['delta_seconds']:+.1f} s" if t["delta_seconds"] is not None else "—",
                 *(escape(rank_text(t, mode)) for mode in modes)] for t in case["targets"]]
        parts.append(table(["Target", "Selected crops", "Cosine", "Time gap", *modes.values()], rows))
        case_thresholds = []
        for mode, name in modes.items():
            w = case["windows"][mode]
            for threshold in w["thresholds"]:
                case_thresholds.append([name, f"{threshold['cutoff']:.2f}",
                                        ratio(threshold["known_recovered"], threshold["known_total"]),
                                        ratio(threshold["known_recovered"], w["known_eligible"]),
                                        fmt_count(threshold["accepted"]), fmt_count(threshold["verified_false_positives"]),
                                        fmt_count(threshold["unreviewed"])])
        parts.append("<h3>Thresholds</h3>" + table(threshold_headers, case_thresholds) + "</section>")
    parts.append("</main></html>\n")
    return "\n".join(parts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-queries", action="store_true")
    args = parser.parse_args()
    cases = catalog()
    audit = read_json(HERE / "Selection_Audit.json")
    table = pl.read_parquet(PLAN)
    assert sha256(PLAN) == audit["plan_sha256"]
    rows = table.to_dicts()
    assert all(row["embedding_row"] == i for i, row in enumerate(rows))
    keys = {key(row) for row in rows}
    dropped_keys = {tuple(row[:3]) for row in audit["dropped_tracks"]}
    assert all(case["query"] in keys for case in cases)
    assert all(target in keys or target in dropped_keys for case in cases for target in case["known"])
    for case in cases:
        print(case["id"], len(case["known"]), "known targets,", len(case["known"] & dropped_keys),
              "dropped targets,", len(case["different"]), "verified different tracks")
    if args.check_queries:
        return

    manifest = read_json(HERE / "Index_Manifest.json")
    path = HERE / manifest["embedding_index"]
    assert manifest["track_sha256"] == audit["plan_sha256"] and sha256(path) == manifest["embeddings_sha256"]
    vectors = np.load(path, mmap_mode="r", allow_pickle=False)
    assert len(rows) == len(vectors) == manifest["row_count"]
    results = search(cases, rows, vectors, audit)
    data = {
        "index_sha256": manifest["embeddings_sha256"], "selection": audit["total"],
        "gallery_time_local_estimate": [START.isoformat(), END.isoformat()],
        "short_window_seconds": 900, "same_camera_exclusion_seconds": 30,
        "evidence": {name: {"path": path.relative_to(PROJECT).as_posix(), "sha256": sha256(path)}
                     for name, path in EVIDENCE.items()},
        "verified_dropped": [{"query": c["id"], **t} for c in results for t in c["targets"]
                             if t["embedding_row"] is None],
        "summary": aggregate(results), "queries": results,
    }
    report = markdown(data)
    contact = html(data, rows)
    write_json(HERE / "Results.json", data)
    (HERE / "Results.md").write_text(report, encoding="utf-8")
    (HERE / "Contact_Sheet.html").write_text(contact, encoding="utf-8")
    print(data["summary"])


if __name__ == "__main__":
    main()
