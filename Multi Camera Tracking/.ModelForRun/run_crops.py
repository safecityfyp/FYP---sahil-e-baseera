import argparse
import csv
import json
import msvcrt
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path


TOOLS = Path(__file__).resolve().parent
PROJECT = TOOLS.parent
FOOTAGE = PROJECT.parent / "Footages"
NVR = re.compile(r"[ABC][1-4]", re.IGNORECASE)
CHANNEL = re.compile(r"(?:NVR_)?(CH|D)(\d+)_", re.IGNORECASE)


def inventory():
    clips = []
    for source in sorted(FOOTAGE.glob("*/*.mp4")):
        group = source.parent.name.upper()
        if not NVR.fullmatch(group):
            continue
        channel = CHANNEL.match(source.stem)
        if channel is None:
            raise ValueError(f"Unknown camera in {source}")
        prefix, number = channel[1].upper(), int(channel[2])
        camera = f"{group}-D{number:02d}" if prefix == "D" else f"{group}-CH{number}"
        clips.append((group, camera, source, PROJECT / group / source.stem))
    return clips


def read_complete(source, target):
    data = target / "Data"
    summary_path = data / "summary.json"
    if not all((data / name).is_file() for name in ("summary.json", "crops.csv", "tracks.csv")):
        return None
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    if (summary["status"] == "complete" and summary["scope"] == "full clip"
            and Path(summary["source"]) == source and summary["source_bytes"] == source.stat().st_size):
        return summary
    return None


def update_index(clips, state):
    pending = PROJECT / ".CropBatchStatus.tmp"
    fields = ("nvr", "camera", "source", "output", "status", "crops", "tracks", "seconds", "detail")
    with pending.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(fields)
        for group, camera, source, target in clips:
            summary = read_complete(source, target)
            if summary:
                writer.writerow((group, camera, source, target, "complete", summary["crops"],
                                 summary["exported_tracks"], summary["video"]["stream_duration_s"], ""))
            else:
                status, detail = state.get(source, ("pending", ""))
                writer.writerow((group, camera, source, target, status, "", "", "", detail))
    pending.replace(PROJECT / "CropBatchStatus.csv")


def run_clip(camera, source, target, gpu):
    staging = TOOLS / "runtime" / "crop_staging"
    staging.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=f"{camera}_", dir=staging))
    output, log = work / "export", work / "run.log"
    try:
        with log.open("w", encoding="utf-8") as handle:
            subprocess.run([
                sys.executable, str(TOOLS / "extract_vehicles.py"), "--source", str(source),
                "--camera", camera, "--output", str(output), "--gpu", str(gpu),
            ], stdout=handle, stderr=subprocess.STDOUT, check=True)
            subprocess.run([
                sys.executable, str(TOOLS / "review_run.py"), str(output), "--verify-only",
            ], stdout=handle, stderr=subprocess.STDOUT, check=True)
        target.parent.mkdir(exist_ok=True)
        log.rename(output / "Data" / "run.log")
        output.rename(target)
    except (OSError, subprocess.CalledProcessError) as error:
        raise RuntimeError(f"{error}; staged files and log: {work}") from error
    work.rmdir()


def run_batch(args):
    clips = inventory()
    jobs, state = [], {}
    for group, camera, source, target in clips:
        if (args.nvr and group not in args.nvr) or (args.only and source.stem not in args.only):
            continue
        if read_complete(source, target):
            continue
        if target.exists():
            state[source] = ("failed", "Existing incomplete output requires review")
        else:
            jobs.append((group, camera, source, target))
    if args.only and set(args.only) - {source.stem for group, _, source, _ in clips
                                      if not args.nvr or group in args.nvr}:
        raise ValueError("--only includes an unknown clip stem")
    update_index(clips, state)

    def process(clip, gpu):
        _, camera, source, target = clip
        print(f"Processing {camera} {source.stem} on GPU {gpu}", flush=True)
        run_clip(camera, source, target, gpu)

    # One queue per GPU. A slow job on one card cannot exceed the other card's worker budget.
    pools = {gpu: ThreadPoolExecutor(max_workers=args.workers) for gpu in args.gpu}
    try:
        futures = {}
        for index, clip in enumerate(jobs):
            gpu = args.gpu[index % len(args.gpu)]
            futures[pools[gpu].submit(process, clip, gpu)] = clip
        for future in as_completed(futures):
            _, camera, source, _ = futures[future]
            try:
                future.result()
            except RuntimeError as error:
                state[source] = ("failed", str(error))
                print(f"Failed: {camera} {source.stem}: {error}", flush=True)
            else:
                print(f"Verified: {camera} {source.stem}", flush=True)
            update_index(clips, state)
    finally:
        for pool in pools.values():
            pool.shutdown(cancel_futures=True)
    complete = sum(read_complete(source, target) is not None for _, _, source, target in clips)
    print(f"Inventory: {complete}/{len(clips)} complete, {len(state)} failed in this run", flush=True)
    return bool(state)


def main():
    parser = argparse.ArgumentParser(description="Resume full CCTV clip exports with verified crops and CSV metadata.")
    parser.add_argument("--nvr", nargs="+", type=str.upper, choices=[f"{bank}{num}" for bank in "ABC" for num in range(1, 5)])
    parser.add_argument("--only", nargs="+", help="Exact clip stems")
    parser.add_argument("--gpu", nargs="+", type=int, default=[1], help="Physical GPU indices")
    parser.add_argument("--workers", type=int, default=2, choices=(1, 2, 3), help="Parallel clips per GPU")
    args = parser.parse_args()
    if len(set(args.gpu)) != len(args.gpu):
        parser.error("GPU indices must be unique")
    with (TOOLS / "runtime" / "crop_batch.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            parser.error("Another CCTV crop batch is active")
        return run_batch(args)


if __name__ == "__main__":
    sys.exit(main())
