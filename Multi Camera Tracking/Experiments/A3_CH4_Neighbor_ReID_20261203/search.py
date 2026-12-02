"""Reproduce A3-CH4 seed searches against the frozen all-NVR Occurra index."""

from __future__ import annotations

import base64
import csv
from datetime import datetime, timezone
from html import escape
from io import BytesIO
from pathlib import Path

import numpy as np
import polars as pl
from PIL import Image, ImageOps

PROJECT = Path(r"D:\Oc16CCTV\SafeCity-Vehicle-ReID")
INDEX = PROJECT / "Experiments/Occurra_All_NVR_20261202"
OUT = Path(__file__).resolve().parent
CLIP = "NVR_ch4_main_20261009170001_20261009180001"
SEEDS = [
    ("Maroon Toyota Passo", 2914),
    ("Silver Honda City", 2144),
    ("White Kia Sportage", 605),
    ("White compact 4x4", 2936),
]


def stamp(epoch: float) -> str:
    # The index stores naive recording clock times as UTC-like epoch seconds.
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%H:%M:%S")


def thumb(path: Path) -> str:
    with Image.open(path) as original:
        im = ImageOps.exif_transpose(original).convert("RGB")
        im.thumbnail((260, 180))
        bio = BytesIO()
        im.save(bio, format="JPEG", quality=77, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(bio.getvalue()).decode("ascii")


def main() -> None:
    rows = pl.read_parquet(INDEX / "tracks.parquet").to_dicts()
    vectors = np.load(INDEX / "embeddings.npy", mmap_mode="r")
    matrix = np.asarray(vectors)
    assert matrix.shape[0] == len(rows)
    row_by_key = {(r["camera"], r["clip_stem"], r["track_id"]): r for r in rows}
    out_rows = []
    summary = []
    html = ["<!doctype html><html><head><meta charset='utf-8'><title>A3-CH4 vehicle Re-ID review</title>",
            "<style>body{font:15px system-ui;margin:28px;max-width:1500px;color:#18212b}h2{margin-top:45px}"
            ".lead{background:#eaf4ff;padding:16px;border-radius:12px}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(270px,1fr));gap:12px}"
            ".card{border:1px solid #cbd5e1;border-radius:10px;padding:8px}.card img{width:100%;height:180px;object-fit:contain;background:#eee}"
            ".meta{font-size:13px;line-height:1.5}.note{color:#526071}code{overflow-wrap:anywhere}"
            "</style></head><body><h1>A3-CH4 cross-camera Re-ID review</h1>"
            "<p>Frozen Occurra ONNX two-crop track embeddings. Cosine is a similarity score, not an identity probability. "
            "Times use filename start plus video PTS; each camera clock may differ. The location of A3-CH4 is unresolved in the survey map. "
            "Candidates require human identity review.</p>"]
    for name, track_id in SEEDS:
        q = row_by_key[("A3-CH4", CLIP, track_id)]
        scores = matrix @ matrix[q["embedding_row"]]
        eligible = [i for i, r in enumerate(rows) if r["camera"] != "A3-CH4"]
        all_ranked = sorted(eligible, key=lambda i: float(scores[i]), reverse=True)
        global_ranks = {i: rank + 1 for rank, i in enumerate(all_ranked)}
        gallery_60 = [i for i in eligible if abs(rows[i]["time_seconds"] - q["time_seconds"]) <= 60]
        gallery_300 = [i for i in eligible if abs(rows[i]["time_seconds"] - q["time_seconds"]) <= 300]
        near_ranked = sorted(gallery_60, key=lambda i: float(scores[i]), reverse=True)
        wide_ranked = sorted(gallery_300, key=lambda i: float(scores[i]), reverse=True)
        near_ranks = {i: rank + 1 for rank, i in enumerate(near_ranked)}
        wide_ranks = {i: rank + 1 for rank, i in enumerate(wide_ranked)}
        selected = list(dict.fromkeys(near_ranked[:10] + wide_ranked[:6] + all_ranked[:5]))
        # Include the known short-interval camera leads even when a wider window displaces them.
        if track_id == 2914:
            selected += [i for i in wide_ranked if rows[i]["camera"] in ("C2-D08", "C2-D06", "C3-D01")][:5]
        selected = list(dict.fromkeys(selected))
        q_path = PROJECT / q["selected_crops"][0]["path"]
        summary.append((name, track_id, stamp(q["time_seconds"]), len(eligible), len(gallery_60), len(gallery_300)))
        html += [f"<h2>{escape(name)} · A3-CH4 track {track_id}</h2>",
                 f"<div class='lead'><img src='{thumb(q_path)}' style='float:left;width:260px;margin-right:16px'>"
                 f"<b>Estimated query time:</b> {stamp(q['time_seconds'])}<br><b>Gallery:</b> {len(eligible):,} other-camera tracks; "
                 f"{len(gallery_60):,} within ±60 s; {len(gallery_300):,} within ±5 min.<br>"
                 f"<b>Source:</b> <code>{escape(q['clip_stem'])} / track {track_id}</code><br>"
                 "Compare the vehicle shape, trim, plate, occupants and travel order. Different cameras can have clock offsets."
                 "<div style='clear:both'></div></div><div class='grid'>"]
        for i in selected:
            r = rows[i]
            delta = r["time_seconds"] - q["time_seconds"]
            path = PROJECT / r["selected_crops"][0]["path"]
            tags = []
            if i in near_ranks:
                tags.append(f"±60 s rank {near_ranks[i]}")
            if i in wide_ranks:
                tags.append(f"±5 min rank {wide_ranks[i]}")
            tags.append(f"global rank {global_ranks[i]}")
            html += [f"<div class='card'><img src='{thumb(path)}'><div class='meta'><b>{escape(r['camera'])} · track {r['track_id']}</b><br>"
                     f"{stamp(r['time_seconds'])} · {delta:+.1f} s · cosine {float(scores[i]):.3f}<br>"
                     f"{escape(' · '.join(tags))}<br><code>{escape(r['clip_stem'])}</code></div></div>"]
            out_rows.append({
                "query_name": name, "query_camera": q["camera"], "query_clip": q["clip_stem"],
                "query_track_id": track_id, "query_time_estimated": stamp(q["time_seconds"]),
                "query_crop": str(q_path), "candidate_camera": r["camera"],
                "candidate_clip": r["clip_stem"], "candidate_track_id": r["track_id"],
                "candidate_time_estimated": stamp(r["time_seconds"]), "delta_seconds": round(delta, 1),
                "cosine_score": round(float(scores[i]), 4), "global_rank": global_ranks[i],
                "rank_within_60s": near_ranks.get(i, ""), "rank_within_5min": wide_ranks.get(i, ""),
                "candidate_crop": str(path), "same_vehicle_yes_no_unsure": "", "review_notes": "",
            })
        html.append("</div>")
    html.append("</body></html>")
    (OUT / "A3_CH4_ReID_Review.html").write_text("".join(html), encoding="utf-8")
    with (OUT / "A3_CH4_ReID_Review.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(out_rows[0]))
        writer.writeheader()
        writer.writerows(out_rows)
    for line in summary:
        print(line)
    print("Review rows:", len(out_rows))


if __name__ == "__main__":
    main()
