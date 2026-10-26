"""Score the verified reference-car passes against GPS.

python score_reference.py --runs <extract dirs> --results results --gpx "<gpx>"
"""
import argparse
import csv
import json
import os

from navspeed.evaluate import score_pass
from navspeed.gps import GroundTruth


def as_row(r):
    out = dict(r)
    out["measurable"] = r.get("measurable") == "True"
    for k in ("speed_kmh", "error_kmh", "zone_t0", "zone_t1", "peak_1s_kmh"):
        if r.get(k) not in (None, ""):
            out[k] = float(r[k])
    out["track"] = int(r["track"])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", nargs="+", required=True)
    ap.add_argument("--results", required=True)
    ap.add_argument("--gpx", required=True)
    a = ap.parse_args()
    gt = GroundTruth(a.gpx)
    refs = json.load(open(os.path.join(a.results, "reference_tracks.json")))
    table = []
    for run in a.runs:
        name = os.path.basename(run.rstrip("/\\"))
        if name not in refs:
            continue
        meta = json.load(open(os.path.join(run, "meta.json")))
        sp = os.path.join(a.results, name, "speeds.csv")
        if not os.path.exists(sp):
            continue
        rows = {int(r["track"]): as_row(r) for r in csv.DictReader(open(sp))}
        for tid in refs[name]:
            r = rows.get(tid)
            if r is None:
                table.append(dict(video=name, track=tid, status="no speed (track not measurable)"))
                continue
            if not r["measurable"]:
                table.append(dict(video=name, track=tid, status=f"refused: {r['distance_m']} m in {r['duration_s']} s"))
                continue
            s = score_pass(r, meta, gt)
            table.append(dict(video=name, status="scored", tag=r.get("tag", ""), plate=r.get("plate"), **s))
    json.dump(table, open(os.path.join(a.results, "reference_scores.json"), "w"), indent=1)
    for t in table:
        print(json.dumps({k: v for k, v in t.items() if k != "gps_series"}))
    return table


if __name__ == "__main__":
    main()
