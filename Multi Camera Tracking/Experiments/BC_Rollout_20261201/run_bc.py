"""Resumable B1–B4 and C1–C4 extraction with the locked detector and tracker."""

import argparse
from collections import Counter, deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import csv
import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import msvcrt
import os
from pathlib import Path
import subprocess
import struct
import sys
import time

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
A1 = HERE.parent / "A1_Full_Paired_20261129"
OUTPUT = PROJECT / "Exports" / "YOLO26m_TrackTrack"
PREFLIGHT = PROJECT / "Handoff" / "BC_Footage_Preflight" / "Coverage_Preflight.json"
ORDER = ("B4", "C2", "B1", "C1", "B3", "C3", "C4", "B2")
PREVIEW_SECONDS = 30
GPUS = (0, 1)
MAX_PER_GPU = 6
DECODER_THREADS = 4
STATE = HERE / "status.json"
CONTROL = HERE / "worker_target.json"

sys.path.insert(0, str(HERE.parent / "A2_A4_Rollout_20261129"))
from rollout import CONFIG, FPS, inventory, load, save, verify_clip


def status_file(group, phase="full"):
    if group == "C":
        return HERE / ("status_c.json" if phase == "full" else "preflight_c_status.json")
    return STATE if phase == "full" else HERE / "preflight_status.json"


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def job_key(job):
    return job["nvr"] + "/" + job["stem"]


def source_jobs():
    audited = {Path(row["source"]).resolve(): row for row in load(PREFLIGHT)["clips"]}
    jobs = []
    for nvr, camera, path, _ in inventory():
        if nvr not in ORDER:
            continue
        source = path.resolve(strict=True)
        data = audited.pop(source)
        if data["camera"] != camera:
            raise ValueError(f"Camera differs from audited inventory for {path}")
        stat = source.stat()
        w, h = data["header_size"]
        jobs.append({
            "nvr": nvr, "camera": camera, "source": str(source), "stem": source.stem,
            "source_bytes": stat.st_size, "source_mtime_ns": stat.st_mtime_ns,
            "stream_seconds": data["header_duration_s"], "header_resolution": f"{w}x{h}",
        })
    if audited or len(jobs) != 163 or {j["nvr"] for j in jobs} != set(ORDER):
        raise RuntimeError("The B/C sources differ from the audited preflight inventory")
    path = HERE / "source_inventory.json"
    if path.exists() and load(path) != jobs:
        raise RuntimeError("The B/C source fingerprint changed after the rollout began")
    save(path, jobs)
    return jobs


def verify_output(path, job, limit, gpu=None):
    from PIL import Image

    # All crop/track rows, source metadata, and full clip coverage use the A rollout verifier.
    # Board telemetry is shared across concurrent workers and is kept as diagnostic data.
    result = verify_clip(path, job, None) if limit is None else verify_preview(path, job, limit)
    summary = load(path / "Data" / "summary.json")
    actual_gpu = int(summary["gpu"]["index"])
    if actual_gpu not in GPUS or gpu is not None and actual_gpu != gpu:
        raise ValueError(f"Unexpected physical GPU for {job_key(job)}")
    with (path / "Data" / "crops.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    selected = rows if limit else [rows[i] for i in sorted({0, len(rows)//2, len(rows)-1})] if rows else []
    for row in selected:
        w = int(row["crop_x2"]) - int(row["crop_x1"])
        h = int(row["crop_y2"]) - int(row["crop_y1"])
        with Image.open(path / row["path"]) as image:
            if image.size != (w, h) or row["camera"] != job["camera"]:
                raise ValueError(f"Crop dimensions or camera differ from the manifest: {row['path']}")
            image.verify()
    return {
        **result, "nvr": job["nvr"], "camera": job["camera"], "output": str(path),
        "gpu": actual_gpu, "decoded_frames": summary["decoded_frames"],
        "decoded_elapsed_s": summary["last_decoded_elapsed_s"],
        "header_resolution": job["header_resolution"],
    }


def verify_preview(path, job, limit):
    import av
    from run import verify

    summary = verify(path, Path(job["source"]), CONFIG, limit, require_power=False)
    if (summary["camera"] != job["camera"]
            or summary["detector_version"] != "8.4.0" or summary["tracker"]["version"] != "8.4.63"):
        raise ValueError(f"Invalid preflight result for {job_key(job)}")
    # Some recordings start with a real PTS gap. Check the input timeline rather than a fixed frame count.
    next_sample, samples, decoded = 0.0, 0, 0
    timeline = sha256()
    with av.open(job["source"]) as container:
        stream = container.streams.video[0]
        origin = None
        for number, frame in enumerate(container.decode(stream)):
            if origin is None:
                origin = frame.pts
            elapsed = float((frame.pts-origin)*stream.time_base)
            if elapsed >= limit:
                break
            decoded = number + 1
            if elapsed + 1e-6 >= next_sample:
                timeline.update(struct.pack("<Qd", number, elapsed))
                next_sample = (math.floor((elapsed+1e-6)*FPS)+1)/FPS
                samples += 1
    if (samples, decoded, timeline.hexdigest()) != (
        summary["sampled_frames"], summary["decoded_frames"], summary["timeline_sha256"],
    ):
        raise ValueError(f"Preflight PTS sample timeline disagrees for {job_key(job)}")
    return {k: summary[k] for k in ("sampled_frames", "crops", "exported_tracks", "wall_s", "resolution_changes")}


def stage_pattern(job, phase):
    return f"{phase}_{job['nvr']}_{job['stem']}_"


def clip_worker(job, gpu, phase, stage, log):
    limit = PREVIEW_SECONDS if phase == "preflight" else None
    out = HERE / "Preflight" if limit else OUTPUT
    final = out / job_key(job)
    if final.exists():
        return verify_output(final, job, limit)
    candidates = (HERE / "Staging").glob(stage_pattern(job, phase) + "*")
    for previous in sorted(candidates, reverse=True):
        if not (previous / "Data" / "summary.json").is_file():
            continue
        try:
            verified = verify_output(previous, job, limit)
        except (ValueError, OSError, RuntimeError, KeyError):
            continue
        final.parent.mkdir(parents=True, exist_ok=True)
        previous.rename(final)
        return {**verified, "output": str(final), "recovered": True}
    log.parent.mkdir(parents=True, exist_ok=True)
    cli = [sys.executable, "-u", str(A1 / "run.py"), "clip", CONFIG, job["source"], str(stage),
           "--camera", job["camera"], "--gpu", str(gpu), "--decoder-threads", str(DECODER_THREADS)]
    if gpu == 0:
        cli.append("--allow-display-gpu")
    if limit:
        cli += ["--limit", str(limit)]
    env = os.environ.copy()
    for setting in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        env[setting] = "1"
    with log.open("a", encoding="utf-8") as output:
        print(f"{utc()} | {phase} | GPU {gpu} | {stage}", file=output, flush=True)
        subprocess.run(cli, stdout=output, stderr=subprocess.STDOUT, env=env, check=True)
    verified = verify_output(stage, job, limit, gpu)
    final.parent.mkdir(parents=True, exist_ok=True)
    stage.rename(final)
    return {**verified, "output": str(final)}


def adopt_worker(job, gpu, stage, pid):
    if stage.parent.resolve() != (HERE / "Staging").resolve():
        raise ValueError("A retained clip has a staging path outside this rollout")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x00100000, False, pid)
    if handle:
        try:
            if kernel.WaitForSingleObject(handle, 0xFFFFFFFF) != 0:
                raise OSError(ctypes.get_last_error(), f"Could not wait for retained clip {pid}")
        finally:
            kernel.CloseHandle(handle)
    verified = verify_output(stage, job, None, gpu)
    final = OUTPUT / job_key(job)
    final.parent.mkdir(parents=True, exist_ok=True)
    stage.rename(final)
    return {**verified, "output": str(final), "retained_during_handoff": True}


def interleave(jobs):
    queues = [deque(sorted((j for j in jobs if j["nvr"] == nvr), key=lambda j: -j["stream_seconds"]))
              for nvr in ORDER]
    while any(queues):
        for q in queues:
            if q:
                yield q.popleft()


def targets(default):
    if not CONTROL.is_file():
        return default
    try:
        row = load(CONTROL)
        result = {gpu: row[str(gpu)] for gpu in GPUS}
        if all(type(x) is int and 1 <= x <= MAX_PER_GPU for x in result.values()) and sum(result.values()) >= 3:
            return result
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return default


def dispatch(jobs, phase, default, base, *, retained=(), fixed_size=False):
    by_key = {job_key(job): job for job in jobs}
    continued = {job_key(item["job"]) for item in retained}
    if not continued <= by_key.keys() or len(continued) != len(retained):
        raise ValueError("The retained workers do not belong to this batch")
    pending = deque((job, 0, None) for job in jobs if job_key(job) not in continued)
    active = {}
    attempts = []
    failed = {}
    complete = {}
    status_path = status_file(base["group"], phase)
    save(status_path, {**base, "phase": phase, "state": "starting", "completed": {},
                       "active_clips": [], "failed": {}, "pending": len(jobs)})
    with ThreadPoolExecutor(max_workers=MAX_PER_GPU * len(GPUS)) as pool:
        for row in retained:
            job = by_key[job_key(row["job"])]
            gpu = row["job"]["gpu"]
            item = {**row["job"], "pid": row["pid"], "retained_during_handoff": True}
            task = pool.submit(adopt_worker, job, gpu, Path(row["stage"]), row["pid"])
            active[task] = (job, item)
            print(f"Retained {job_key(job)} | GPU {gpu} | PID {row['pid']}", flush=True)
        if phase == "full":
            existing = [item for item in pending if (OUTPUT / job_key(item[0])).is_dir()]
            for item in existing:
                job, _, _ = item
                pending.remove(item)
                try:
                    complete[job_key(job)] = result = verify_output(OUTPUT / job_key(job), job, None)
                    print(f"Already verified {job_key(job)} | {result['crops']} crops", flush=True)
                except (OSError, ValueError, RuntimeError, KeyError) as e:
                    failed[job_key(job)] = {"error": str(e), "at": utc()}
        while pending or active:
            demand = targets(default) if phase == "full" and not fixed_size else default
            load_by_gpu = Counter(item["gpu"] for _, item in active.values())
            while pending:
                available = [gpu for gpu in GPUS if load_by_gpu[gpu] < demand[gpu]]
                if not available:
                    break
                job, attempt, past_gpu = pending.popleft()
                gpu = min(available, key=lambda x: (x == past_gpu, load_by_gpu[x], x))
                stage = HERE / "Staging" / f"{stage_pattern(job, phase)}{time.time_ns()}"
                log = HERE / "Logs" / phase / job["nvr"] / (job["stem"] + ".log")
                item = {**job, "gpu": gpu, "attempt": attempt + 1, "started": utc(), "log": str(log)}
                active[pool.submit(clip_worker, job, gpu, phase, stage, log)] = (job, item)
                load_by_gpu[gpu] += 1
                print(f"Start {phase} GPU {gpu} | {job_key(job)} | {job['header_resolution']}", flush=True)
            save(status_path, {**base, "phase": phase, "state": "running", "updated": utc(),
                               "workers_per_gpu": demand, "completed": complete, "failed": failed,
                               "pending": len(pending), "active_clips": [v for _, v in active.values()],
                               "failed_attempts": attempts})
            if not active:
                break
            finished, _ = wait(active, timeout=6, return_when=FIRST_COMPLETED)
            for task in finished:
                job, item = active.pop(task)
                key = job_key(job)
                try:
                    complete[key] = result = task.result()
                    print(f"Verified {key} | GPU {result['gpu']} | {result['crops']} crops", flush=True)
                except (OSError, ValueError, RuntimeError, KeyError, subprocess.CalledProcessError) as e:
                    record = {"id": key, "gpu": item["gpu"], "attempt": item["attempt"],
                              "error": str(e), "log": item["log"], "at": utc()}
                    attempts.append(record)
                    print(f"Failed {key} | {e}", flush=True)
                    if phase == "full" and item["attempt"] == 1:
                        pending.append((job, 1, item["gpu"]))
                    else:
                        failed[key] = record
    state = "complete" if not failed and len(complete) == len(jobs) else "incomplete"
    result = {**base, "phase": phase, "state": state, "updated": utc(), "completed": complete,
              "failed": failed, "failed_attempts": attempts, "pending": 0, "active_clips": []}
    save(status_path, result)
    return result


def run(default, group, handed_off):
    with (HERE / "rollout.lock").open("a+b") as lock:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        base = {"pid": os.getpid(), "started": utc(), "group": group}
        jobs = [job for job in source_jobs() if group == "BC" or job["nvr"].startswith(group)]
        base["recordings"] = len(jobs)
        base.update(total=dict(Counter(j["nvr"] for j in jobs)), nominal_camera_hours=round(
            sum(j["stream_seconds"] for j in jobs) / 3600, 2))
        (HERE / "decode_prefetch.flag").touch()
        if group == "B" and (HERE / "preflight_status.json").is_file():
            preflight = load(HERE / "preflight_status.json")
        else:
            probes = {}
            ordered = sorted(jobs, key=lambda x: (x["nvr"] not in {"B1", "B3", "B4", "C1"}, -x["stream_seconds"]))
            for job in ordered:
                if job["stream_seconds"] > PREVIEW_SECONDS + 2:
                    probes.setdefault(job["header_resolution"], job)
            preflight = dispatch(list(probes.values()), "preflight", default, base)
        if preflight["state"] != "complete" or {v["gpu"] for v in preflight["completed"].values()} != set(GPUS):
            save(status_file(group), {**base, "state": "preflight_failed", "updated": utc(),
                                      "preflight": str(status_file(group, "preflight"))})
            return 1
        retained = json.loads(handed_off.read_text(encoding="utf-8-sig")) if handed_off else []
        result = dispatch(list(interleave(jobs)), "full", default, base, retained=retained, fixed_size=group != "BC")
        return int(result["state"] != "complete")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gpu0-workers", type=int, default=3, choices=range(1, MAX_PER_GPU + 1))
    parser.add_argument("--gpu1-workers", type=int, default=3, choices=range(1, MAX_PER_GPU + 1))
    parser.add_argument("--group", choices=("B", "C", "BC"), default="BC")
    parser.add_argument("--handoff", type=Path)
    args = parser.parse_args()
    sys.exit(run({0: args.gpu0_workers, 1: args.gpu1_workers}, args.group, args.handoff))
