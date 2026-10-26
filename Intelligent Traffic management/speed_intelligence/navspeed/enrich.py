"""Per-track attributes and plate reads from the crops saved by extract.run."""
import csv
import json
import os
from collections import defaultdict

import cv2


def run(out_dir, attributes=None, plates=None):
    crops = defaultdict(list)
    with open(os.path.join(out_dir, "crops.csv")) as f:
        for r in csv.DictReader(f):
            crops[int(r["track"])].append(r)
    os.makedirs(os.path.join(out_dir, "plates"), exist_ok=True)
    rows = []
    for tid, items in sorted(crops.items()):
        imgs = [cv2.imread(os.path.join(out_dir, "crops", r["file"])) for r in items]
        imgs = [i for i in imgs if i is not None]
        if not imgs:
            continue
        row = dict(track=tid, n_crops=len(imgs))
        if attributes is not None:
            a = attributes(imgs)
            a["body_probs"] = json.dumps(a["body_probs"])
            row.update(a)
        if plates is not None:
            p, best = plates.read_track(imgs)
            row.update(p)
            if best is not None and p["plate"]:
                cv2.imwrite(os.path.join(out_dir, "plates", f"{tid}_{p['plate']}.jpg"), best)
        rows.append(row)
    if rows:
        keys = sorted({k for r in rows for k in r}, key=lambda k: (k != "track", k))
        with open(os.path.join(out_dir, "tracks_enriched.csv"), "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=keys)
            w.writeheader()
            w.writerows(rows)
    return rows
