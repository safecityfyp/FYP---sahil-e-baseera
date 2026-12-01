"""Verify the completed B or C rollout and summarize its published outputs."""

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone

from run_bc import HERE, OUTPUT, job_key, load, save, status_file, verify_output

FIELDS = ("sampled_frames", "decoded_frames", "crops", "exported_tracks")
EXPECTED_COUNTS = {"B": 89, "C": 74}


def main(group):
    expected = {job_key(job): job for job in load(HERE / "source_inventory.json") if job["nvr"].startswith(group)}
    status = load(status_file(group))
    if (status["state"] != "complete" or status["group"] != group or len(expected) != EXPECTED_COUNTS[group]
            or status["failed"] or status["active_clips"] or status["pending"]
            or status["completed"].keys() != expected.keys()):
        raise RuntimeError(f"{group} batch has unfinished or unverified clips")
    by_nvr = defaultdict(Counter)
    gpu = Counter()
    changes = []
    for key, job in expected.items():
        result = verify_output(OUTPUT / key, job, None)
        reported = status["completed"][key]
        if any(result[field] != reported[field] for field in (*FIELDS, "output", "gpu")):
            raise RuntimeError(f"Published output differs from completed status: {key}")
        details = by_nvr[job["nvr"]]
        details["recordings"] += 1
        details["decode_duration_s"] += result["decoded_elapsed_s"]
        for field in FIELDS:
            details[field] += result[field]
        gpu[result["gpu"]] += 1
        if result["resolution_changes"]:
            changes.append({"id": key, "switches": result["resolution_changes"]})
    totals = sum(by_nvr.values(), Counter())
    output = {
        "state": "verified_complete", "verified_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "output": str(OUTPUT), "totals": totals, "by_recorder": dict(sorted(by_nvr.items())),
        "recordings_by_gpu": gpu, "resolution_changes": changes,
        "batch_started": status["started"], "batch_finished": status["updated"],
    }
    save(HERE / f"Final_{group}_Totals.json", output)
    print(f"Verified {totals['recordings']} recordings, {totals['exported_tracks']:,} tracks, "
          f"{totals['crops']:,} crops and {totals['sampled_frames']:,} sampled frames.")
    for recorder, values in sorted(by_nvr.items()):
        print(recorder, dict(values))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group", choices=EXPECTED_COUNTS, required=True)
    main(parser.parse_args().group)
