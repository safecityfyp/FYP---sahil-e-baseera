import argparse
import csv
import json
from collections import Counter
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps


def main():
    parser = argparse.ArgumentParser(description="Verify an export and create its contact sheet.")
    parser.add_argument("run", type=Path)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    run = args.run
    summary = json.loads((run / "Data" / "summary.json").read_text(encoding="utf-8"))
    with (run / "Data" / "crops.csv").open(encoding="utf-8", newline="") as handle:
        crops = list(csv.DictReader(handle))
    with (run / "Data" / "tracks.csv").open(encoding="utf-8", newline="") as handle:
        tracks = list(csv.DictReader(handle))

    listed = {row["path"] for row in crops}
    actual = {path.relative_to(run).as_posix() for path in (run / "Crops").rglob("*.jpg")}
    by_track = Counter(row["track_id"] for row in crops)
    exported = [track for track in tracks if track["best_crop"]]
    if listed != actual or len(listed) != len(crops) or len(crops) != summary["crops"]:
        raise ValueError("Crop manifest and JPEGs disagree")
    if len(exported) != summary["exported_tracks"] or len(tracks) != summary["all_tracker_ids"]:
        raise ValueError("Track manifest and summary disagree")
    crops_by_path = {row["path"]: row for row in crops}
    for track in tracks:
        count = int(track["crop_count"])
        if count != by_track[track["track_id"]] or not 0 <= count <= summary["settings"]["max_crops_per_track"]:
            raise ValueError(f"Bad crop count for track {track['track_id']}")
        if count and crops_by_path[track["best_crop"]]["track_id"] != track["track_id"]:
            raise ValueError(f"Bad representative for track {track['track_id']}")
    for row in crops:
        width = int(row["crop_x2"]) - int(row["crop_x1"])
        height = int(row["crop_y2"]) - int(row["crop_y1"])
        with Image.open(run / row["path"]) as image:
            image.load()
            if image.format != "JPEG" or image.size != (width, height):
                raise ValueError(f"Invalid crop image {row['path']}")
    if not summary["settings"]["stop_after_s"]:
        declared = summary["video"]["declared_frame_count"]
        duration = summary["video"]["stream_duration_s"]
        if declared and summary["decoded_frames"] != declared:
            raise ValueError("Could not verify full frame count")
        if duration and abs(summary["last_decoded_elapsed_s"] - duration) > 1:
            raise ValueError("Decode did not reach the end of the stream")
    for row in crops:
        if row["track_class"] == "motorcycle":
            if int(row["rider_count"]) < 1:
                raise ValueError(f"Motorcycle crop has no matched rider: {row['path']}")
            for low, high in (("x1", "x2"), ("y1", "y2")):
                if not (int(row[f"crop_{low}"]) <= int(row[f"rider_{low}"])
                        <= int(row[f"rider_{high}"]) <= int(row[f"crop_{high}"])):
                    raise ValueError(f"Rider falls outside crop: {row['path']}")
        if row["track_class"] == "truck":
            if row["detection_class"] != "truck" or float(row["confidence"]) < summary["settings"]["truck_crop_confidence"]:
                raise ValueError(f"Invalid truck confidence: {row['path']}")
    print(f"Verified {len(crops)} JPEGs and {len(exported)} exported tracks")
    if not args.verify_only:
        pages = make_contact_sheets(run, summary, exported, crops_by_path)
        print(f"Created {pages} overview pages")


def make_contact_sheets(run, summary, tracks, crops_by_path):
    order = {"car": 0, "bus": 1, "truck": 2, "motorcycle": 3}
    picks = sorted(tracks, key=lambda row: (order[row["track_class"]], float(row["first_s"])))
    columns, cell_width, cell_height = 5, 236, 172
    page_size = 25
    pages = max(1, (len(picks) + page_size - 1) // page_size)
    covered = []
    for page in range(pages):
        first = page * page_size
        chunk = picks[first:first + page_size]
        rows = max(1, (len(chunk) + columns - 1) // columns)
        sheet = Image.new("RGB", (columns * cell_width, 65 + rows * cell_height), "#111820")
        draw = ImageDraw.Draw(sheet)
        draw.text((12, 10), f"{summary['camera']} | Vehicle tracks | {page + 1} of {pages}",
                  fill="white", font_size=24)
        draw.text((12, 43), Path(summary["source"]).stem, fill="#b7c6d6", font_size=15)
        if not chunk:
            draw.text((12, 90), "No tracks passed the crop filters.", fill="white", font_size=18)
        for index, track in enumerate(chunk):
            x, y = index % columns * cell_width, 65 + index // columns * cell_height
            row = crops_by_path[track["best_crop"]]
            with Image.open(run / row["path"]) as image:
                thumb = ImageOps.contain(image, (cell_width - 18, 139), Image.Resampling.LANCZOS)
                sheet.paste(thumb, (x + (cell_width - thumb.width) // 2, y + (139 - thumb.height) // 2))
            label = f"{track['track_class']}  #{track['track_id']}  |  {float(row['elapsed_s']):.1f}s"
            draw.text((x + 9, y + 146), label, fill="white", font_size=17)
            covered.append(track["track_id"])
        sheet.save(run / "Overview" / f"Overview{page + 1:02d}.png", compress_level=3)
    if len(covered) != len(set(covered)) or set(covered) != {row["track_id"] for row in tracks}:
        raise ValueError("Overview pages do not cover each exported track once")
    return pages


if __name__ == "__main__":
    main()
