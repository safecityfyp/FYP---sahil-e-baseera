import argparse
import csv
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent


def check_workbook(path):
    namespace = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with ZipFile(path) as archive:
        if archive.testzip() is not None:
            raise ValueError(f"Invalid workbook {path}")
        workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
        sheets = workbook.find(f"{namespace}sheets")
        if [sheet.attrib["name"] for sheet in sheets] != ["Summary", "Crops", "Tracks"]:
            raise ValueError(f"Incorrect workbook tabs in {path}")


def run_clip(args, source, camera, target):
    staging = ROOT / "runtime" / "a1_staging"
    staging.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=f"{camera}_", dir=staging))
    output = work / "export"
    log = work / "run.log"
    with log.open("w", encoding="utf-8") as handle:
        subprocess.run([
            sys.executable, str(ROOT / "extract_vehicles.py"), "--source", str(source),
            "--camera", camera, "--output", str(output), "--gpu", str(args.gpu),
            "--sample-fps", str(args.sample_fps), "--imgsz", str(args.imgsz),
        ], stdout=handle, stderr=subprocess.STDOUT, check=True)
        subprocess.run([sys.executable, str(ROOT / "review_run.py"), str(output)],
                       stdout=handle, stderr=subprocess.STDOUT, check=True)
        subprocess.run([str(args.node), str(ROOT / "runtime" / "write_workbook.mjs"),
                        str(output / "Data")], stdout=handle, stderr=subprocess.STDOUT, check=True)
    data = output / "Data"
    check_workbook(data / "VehicleTracks.xlsx")
    (data / "VehicleTracks.xlsx.inspect.ndjson").unlink(missing_ok=True)
    log.rename(data / "run.log")
    output.rename(target)
    work.rmdir()


def write_index(destination, sources, failures):
    rows = []
    for source, camera in sources:
        summary_path = destination / source.stem / "Data" / "summary.json"
        row = {"video": source.stem, "camera": camera, "status": failures.get(source.stem, "pending")}
        if summary_path.is_file():
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
            row.update(status="complete", crops=summary["crops"], tracks=summary["exported_tracks"],
                       frames_analyzed=summary["sampled_frames"], duration_s=summary["video"]["stream_duration_s"])
            counts = summary["crops_by_class"]
            row.update({name: counts.get(name, 0) for name in ("car", "motorcycle", "truck", "bus")})
        rows.append(row)
    fields = ["video", "camera", "status", "duration_s", "frames_analyzed", "crops", "tracks",
              "car", "motorcycle", "truck", "bus"]
    pending_index = destination / f".BatchStatus-{os.getpid()}.tmp"
    with pending_index.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    pending_index.replace(destination / "BatchStatus.csv")
    return Counter(row["status"] for row in rows)


def main():
    parser = argparse.ArgumentParser(description="Extract every A1 MP4 to a separate clip folder.")
    parser.add_argument("--input", type=Path, default=Path(r"D:\Oc16CCTV\Footages\A1"))
    parser.add_argument("--output", type=Path, default=ROOT.parent / "A1")
    parser.add_argument("--node", type=Path, required=True, help="Node executable for Excel export")
    parser.add_argument("--gpu", type=int, default=1)
    parser.add_argument("--sample-fps", type=float, default=5)
    parser.add_argument("--imgsz", type=int, default=960)
    parser.add_argument("--only", nargs="+", help="Optional exact stems to process")

    parser.add_argument("--workers", type=int, default=3, choices=(1, 2, 3))
    args = parser.parse_args()
    args.input = args.input.resolve(strict=True)
    args.output = args.output.resolve()
    args.node = args.node.resolve(strict=True)
    args.output.mkdir(parents=True, exist_ok=True)
    sources = []
    for source in args.input.glob("*.mp4"):
        match = re.match(r"NVR_ch(\d+)_", source.name, re.IGNORECASE)
        if not match:
            parser.error(f"Could not identify camera for {source.name}")
        sources.append((source, f"A1-CH{int(match[1])}"))
    sources.sort(key=lambda item: (int(item[1].removeprefix("A1-CH")), item[0].name))
    if not sources:
        parser.error("No MP4 recordings found")
    if args.only and not set(args.only) <= {source.stem for source, _ in sources}:
        parser.error("--only includes an unknown source stem")

    failures = {}
    write_index(args.output, sources, failures)
    jobs = []
    for index, (source, camera) in enumerate(sources, 1):
        if args.only and source.stem not in args.only:
            continue
        target = args.output / source.stem
        prefix = f"[{index}/{len(sources)}]"
        if target.exists():
            if (target / "Data" / "VehicleTracks.xlsx").is_file() and (target / "Data" / "summary.json").is_file():
                print(f"{prefix} Already complete: {source.stem}", flush=True)
            else:
                failures[source.stem] = "failed"
                print(f"{prefix} Folder exists with incomplete output: {target}", flush=True)
        else:
            jobs.append((prefix, source, camera, target))

    def process(job):
        prefix, source, camera, target = job
        print(f"{prefix} Processing {source.stem}", flush=True)
        run_clip(args, source, camera, target)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        tasks = {pool.submit(process, job): job for job in jobs}
        for future in as_completed(tasks):
            prefix, source, _, _ = tasks[future]
            try:
                future.result()
            except (OSError, ValueError, subprocess.CalledProcessError) as error:
                failures[source.stem] = "failed"
                print(f"{prefix} Failed: {error}", flush=True)
            else:
                print(f"{prefix} Verified and published {source.stem}", flush=True)
            write_index(args.output, sources, failures)
    status = write_index(args.output, sources, failures)
    print(f"Batch status: {dict(status)}", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
