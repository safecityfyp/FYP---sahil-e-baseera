"""Index the exported crops of previously reviewed A1–A4 query tracks."""
import csv
import argparse
from hashlib import file_digest
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
SOURCE = PROJECT / "Handoff" / "A1_A4_Independent_Graph" / "Frozen_Masked_Manifest.json"
TILE = (168, 145)
# Each tuple contains the reviewed primary angle, a similar-angle frame, and a different angle.
TRIPLETS = {
    "IG1-Q01": ("rear_side", 121129, "rear_only", 121174),
    "IG1-Q02": ("front_side", 123526, "front_only", 123451),
    "IG1-Q03": ("rear_side", 1621, "rear_only", 1701),
    "IG1-Q04": ("front_side", 6034, "front_only", 5984),
    "IG1-Q05": ("rear_side", 35343, "rear_only", 35443),
    "IG1-Q06": ("front_side", 43243, "front_only", 43198),
    "IG2-Q05": ("side_only", 26448, "rear_side", 26492),
    "IG3-Q01": ("rear_side", 16590, "rear_only", 16615),
    "IG3-Q03": ("rear_side", 36425, "rear_only", 36460),
    "IG3-Q06": ("side_only", 60045, "front_side", 59840),
    "IG4-Q05": ("rear_only", 75245, "rear_side", 75370),
}


def digest(path):
    with path.open("rb") as file:
        return file_digest(file, "sha256").hexdigest()


def selected_tracks(plan):
    rows = []
    for query in plan["queries"]:
        key = query["id"]
        record = plan["inputs"][key]
        source = Path(record["source"])
        clip = source.parents[3]
        track = record["view"]["track"]
        with (clip / "Data" / "crops.csv").open(newline="", encoding="utf-8-sig") as file:
            candidates = [
                {"frame": int(c["frame_index"]), "path": str(clip / c["path"])}
                for c in csv.DictReader(file) if int(c["track_id"]) == track
            ]
        assert 1 <= len(candidates) <= 8
        rows.append({
            "id": key, "camera": record["view"]["camera"], "status": query["status"],
            "primary": record["view"]["images"][0]["frame"], "crops": candidates,
        })
    return rows


def track_previews(rows):
    for start in range(0, len(rows), 6):
        tracks = rows[start:start + 6]
        width, height = TILE
        sheet = Image.new("RGB", (8 * width, len(tracks) * height), "#dce6ec")
        draw = ImageDraw.Draw(sheet)
        for row, track in enumerate(tracks):
            for column, crop in enumerate(track["crops"]):
                x, y = column * width, row * height
                with Image.open(crop["path"]) as source:
                    preview = ImageOps.contain(source.convert("RGB"), (width - 8, height - 26))
                    origin = [x + 4, y + 20]
                    sheet.paste(preview, tuple(origin))
                    crop["size"] = list(source.size)
                    crop["preview"] = [*origin, preview.width, preview.height]
                primary = "*" if track["primary"] == crop["frame"] else ""
                draw.text((x + 4, y + 3), f"{track['id']} {crop['frame']}{primary}", fill="#162a34")
        sheet.save(HERE / f"Track_Preview_{start // 6 + 1}.jpg", quality=91)


def mask_previews(rows):
    keys = []
    for track in rows:
        if track["id"] not in TRIPLETS:
            continue
        primary_view, same, different_view, different = TRIPLETS[track["id"]]
        grouped = {row["frame"]: row for row in track["crops"]}
        for role, frame, view in (("same", same, primary_view), ("different", different, different_view)):
            keys.append((f"{track['id']}-{role}", grouped[frame], view))
    layout = {}
    width, height, columns = 246, 209, 4
    for start in range(0, len(keys), 12):
        group = keys[start:start + 12]
        sheet = Image.new("RGB", (columns * width, ((len(group) + columns - 1) // columns) * height), "#dce6ec")
        draw = ImageDraw.Draw(sheet)
        name = f"Mask_Preview_{start // 12 + 1}.jpg"
        for i, (key, crop, view) in enumerate(group):
            x, y = (i % columns) * width + 4, (i // columns) * height + 19
            with Image.open(crop["path"]) as source:
                photo = ImageOps.contain(source.convert("RGB"), (width - 8, height - 22))
                sheet.paste(photo, (x, y))
                layout[key] = {**crop, "view": view, "sheet": name, "preview": [x, y, photo.width, photo.height],
                               "size": list(source.size), "sha256": digest(Path(crop["path"]))}
            draw.text((x, y - 16), f"{key} {crop['frame']}", fill="#162a34")
        sheet.save(HERE / name, quality=94)
    (HERE / "Alternate_Crops.json").write_text(json.dumps(layout, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mask-previews", action="store_true")
    args = parser.parse_args()
    plan = json.loads(SOURCE.read_text(encoding="utf-8"))
    rows = selected_tracks(plan)
    if args.mask_previews:
        mask_previews(rows)
        return
    track_previews(rows)
    (HERE / "Query_Tracks.json").write_text(
        json.dumps({"input_sha256": digest(SOURCE), "queries": rows}, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
