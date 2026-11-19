import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from run_a1 import check_workbook

ROOT = Path(__file__).resolve().parent


def read_rows(path):
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        return reader.fieldnames, list(reader)


def replace_rows(path, fields, rows):
    path.unlink()
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def review_clip(run, decisions, node):
    runtime = ROOT / "runtime" / "truck_review_backups"
    runtime.mkdir(exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="review_", dir=runtime))
    staged = work / "export"
    shutil.copytree(run, staged, copy_function=os.link)
    data = staged / "Data"
    crop_fields, crops = read_rows(data / "crops.csv")
    track_fields, tracks = read_rows(data / "tracks.csv")
    by_id = {row["track_id"]: row for row in tracks}
    if any(identifier not in by_id or by_id[identifier]["track_class"] != "truck" for identifier in decisions):
        raise ValueError(f"Unknown truck track in {run.name}")

    removed = []
    kept = []
    for row in crops:
        if row["track_id"] in decisions:
            crop = staged / row["path"]
            crop.unlink()
            removed.append({"track_id": row["track_id"], "path": row["path"],
                            "reason": decisions[row["track_id"]]})
        else:
            kept.append(row)
    for identifier in decisions:
        track = by_id[identifier]
        track.update(crop_count="0", best_crop="", export_status="manual_truck_rejection")

    replace_rows(data / "crops.csv", crop_fields, kept)
    replace_rows(data / "tracks.csv", track_fields, tracks)
    review_path = data / "truck_review.csv"
    previous = read_rows(review_path)[1] if review_path.exists() else []
    review_path.unlink(missing_ok=True)
    with review_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["track_id", "path", "reason"])
        writer.writeheader()
        writer.writerows([*previous, *removed])

    summary_path = data / "summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    exported = [row for row in tracks if row["best_crop"]]
    summary.update(crops=len(kept), exported_tracks=len(exported),
                   crops_by_class=dict(Counter(row["track_class"] for row in kept)),
                   exported_tracks_by_class=dict(Counter(row["track_class"] for row in exported)),
                   reviewed_truck_rejections=len({row["track_id"] for row in [*previous, *removed]}))
    summary_path.unlink()
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    for page in (staged / "Overview").glob("Overview*.png"):
        page.unlink()
    workbook = data / "VehicleTracks.xlsx"
    workbook.unlink()
    subprocess.run([sys.executable, str(ROOT / "review_run.py"), str(staged)], check=True)
    subprocess.run([str(node), str(ROOT / "runtime" / "write_workbook.mjs"), str(data)], check=True)
    check_workbook(workbook)
    (data / "VehicleTracks.xlsx.inspect.ndjson").unlink(missing_ok=True)
    backup = work / run.name
    run.rename(backup)
    try:
        staged.rename(run)
    except OSError:
        backup.rename(run)
        raise
    print(f"{run.name}: excluded {len(removed)} crops across {len(decisions)} visually rejected truck tracks",
          flush=True)


def main():
    parser = argparse.ArgumentParser(description="Apply visual truck review decisions to verified A1 clips.")
    parser.add_argument("decisions", type=Path, help="JSON mapping clip names to track IDs and reasons")
    parser.add_argument("--node", type=Path, required=True)
    args = parser.parse_args()
    clips = ROOT.parent / "A1"
    decisions = json.loads(args.decisions.read_text(encoding="utf-8-sig"))
    for name, tracks in decisions.items():
        if Path(name).name != name or name in {".", ".."}:
            parser.error(f"Invalid clip folder name {name}")
        review_clip(clips / name, tracks, args.node)


if __name__ == "__main__":
    main()
