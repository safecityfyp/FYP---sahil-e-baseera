"""Carry the multi-camera review into an identity ledger with explicit evidence grades."""

import argparse
from collections import Counter
import csv
from hashlib import sha256
import io
import json
from pathlib import Path

PROJECT=Path(__file__).resolve().parents[2]
BASE=PROJECT/"Handoff"/"A1_A4_Multi_Camera_Discovery"
FIELDS=("gallery_id query_id query_camera query_clip query_track candidate_camera candidate_clip "
        "candidate_track decision crop_quality notes").split()

VERIFIED={
    "M00-04": "Exact track key in the prior Cultus calibration ledger.",
    "M00-05": "Exact track key in the prior Cultus calibration ledger.",
    "M01-04": "Original crop corroborates the plate, rear-window decal layout and trim.",
    "M01-06": "Reviewer-confirmed match with consistent visible rear plate and distinctive rear-window decals and trim.",
    "M03-07": "Original crop corroborates the plate and small pink marker beside the grille plate.",
    "M04-01": "A second original view shows the same plate and rear-window markings.",
    "M04-02": "Original views show the same plate and rear-window markings.",
}
REJECTED={
    "M00-06": "Original image shows a different readable plate from the Cultus reference.",
    "M03-03": "Original crop shows the same other plate as M03-05, different from the anchor.",
    "M03-05": "Original image shows a different readable plate from the query.",
    "M06-02": "Review reports a different plate number.",
    "M06-03": "Review reports a different plate number.",
    "M06-07": "Review reports a different plate and differing trim/emblem.",
    "M06-08": "Review reports a different plate number.",
}


def need(condition,message):
    if not condition:
        raise ValueError(message)


def key(view):
    return view["camera"],view["clip"],int(view["track"])


def outcome(row):
    label=row["gallery_id"]
    if row["crop_quality"]!="usable":
        return "held_crop_quality", "Exclude from identity scoring pending a usable single-vehicle track."
    if label in VERIFIED:
        need(row["decision"]=="same",f"Reviewed match changed for {label}")
        return "verified_same", VERIFIED[label]
    if label in REJECTED:
        return "different_vehicle", REJECTED[label]
    if row["decision"]=="different":
        return "different_vehicle", "Reviewer reported a different vehicle."
    return "unresolved_lookalike", "Visual similarity or reviewer indication lacks verified physical-identity evidence."


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review",type=Path)
    args=parser.parse_args()
    blob=args.review.read_bytes()
    manifest_data=(BASE/"Review_manifest.json").read_bytes()
    manifest=json.loads(manifest_data)
    expected={g["id"]:(c,g) for c in manifest["cases"] for g in c["gallery"]}
    reader=csv.DictReader(io.StringIO(blob.decode("utf-8-sig"),newline=""))
    need(reader.fieldnames==FIELDS,"Unexpected CSV schema")
    seen=set()
    judgments=[]
    for row in reader:
        label=row["gallery_id"]
        need(None not in row and None not in row.values(),f"Malformed CSV row {label}")
        need(label in expected and label not in seen,f"Unknown or duplicate gallery ID {label}")
        seen.add(label)
        case,g=expected[label]
        query,candidate=case["query"],g["sighting"]
        need(row["query_id"]==case["id"],f"Invalid query ID {label}")
        for prefix, view in (("query",query),("candidate",candidate)):
            supplied=(row[prefix+"_camera"],row[prefix+"_clip"],int(row[prefix+"_track"]))
            need(supplied==key(view),f"Track mismatch {label} {prefix}")
        need(row["decision"] in {"same","different","uncertain"},f"Bad identity decision {label}")
        need(row["crop_quality"] in {"usable","partial","blurry","uncertain","mixed_track"},f"Bad quality {label}")
        status,basis=outcome(row)
        judgments.append({"gallery_id":label,"query_id":case["id"],"submitted_decision":row["decision"],
                          "submitted_quality":row["crop_quality"],"submitted_notes":row["notes"],
                          "status":status,"basis":basis,"candidate":candidate,"query":query})
    need(seen==set(expected),"The attached CSV is incomplete")

    by_vehicle={}
    key_to_vehicle={}
    for case in manifest["cases"]:
        label=case["id"]
        anchors={key(a) for a in case["anchors"]}
        rows=[r for r in judgments if r["query_id"]==label]
        confirmed=[r for r in rows if r["status"]=="verified_same"]
        added={key(r["candidate"]) for r in confirmed}
        for k in anchors|added:
            need(k not in key_to_vehicle,f"Two independent seed groups would claim the same track {k}")
            key_to_vehicle[k]=label
        by_vehicle[label]={"vehicle":case["name"],
                           "review_status_counts":Counter(r["status"] for r in rows),
                           "reference_cameras":sorted({a[0] for a in anchors}),
                           "camera_coverage_from_case":sorted({a[0] for a in anchors|added}),
                           "confirmed_gallery_ids":[r["gallery_id"] for r in confirmed],
                           "note":"The Cultus has more pre-established reference sightings. This count is the reviewed search subset." if label=="M00" else ""}
    archive=BASE/"SafeCity_A1_A4_Multi_Camera_Review.csv"
    if archive.exists():
        need(archive.read_bytes()==blob,"A different source has already been archived")
    else:
        archive.write_bytes(blob)
    result={"scope":"Multi-camera discovery labels. Unresolved lookalikes stay outside identity scoring.",
            "source_csv":archive.name,"source_sha256":sha256(blob).hexdigest(),
            "review_manifest_sha256":sha256(manifest_data).hexdigest(),
            "submitted_counts":Counter(r["submitted_decision"] for r in judgments),
            "status_counts":Counter(r["status"] for r in judgments),
            "vehicles":by_vehicle,"judgments":judgments}
    (BASE/"Reviewed_identity_links.json").write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    print(dict(result["status_counts"]))
    for label, row in by_vehicle.items():
        print(label,len(row["camera_coverage_from_case"]),row["camera_coverage_from_case"])


if __name__=="__main__":
    main()
