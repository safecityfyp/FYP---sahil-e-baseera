"""Reconcile the submitted shared-gallery review with fixed tracks and image evidence."""

from collections import Counter, defaultdict
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path

PROJECT=Path(__file__).resolve().parents[2]
BASE=PROJECT/"Handoff"/"A1_A4_Independent_Gallery"
COLUMN_NAMES="record_type cohort entry_id camera clip track decision matched_gallery_ids notes".split()
HELD={
    ("T1-Q10","T1-G07"): "Reviewer identified unresolved same-model lookalikes. Query plate is partly obscured.",
    ("T1-Q10","T1-G13"): "Reviewer identified unresolved same-model lookalikes. Query plate is partly obscured.",
    ("T1-Q15","T1-G21"): "Side-view candidate lacks a readable confirming plate; kept as a lead.",
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(payload):
    return hashlib.sha256(payload).hexdigest()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv",type=Path)
    args=parser.parse_args()
    raw=args.csv.read_bytes()
    manifest_data=(BASE/"Review_manifest.json").read_bytes()
    manifest=json.loads(manifest_data)
    records={}
    for c in manifest["cohorts"]:
        for typ, grp in (("query","queries"),("gallery_crop","gallery")):
            for entry in c[grp]:
                records[entry["id"]]=(c["id"],typ,entry)

    reader=csv.DictReader(io.StringIO(raw.decode("utf-8-sig"),newline=""))
    require(reader.fieldnames==COLUMN_NAMES,"Unexpected columns in the exported review")
    rows={}
    for row in reader:
        name=row["entry_id"]
        require(None not in row and None not in row.values(),f"Malformed row {name}")
        require(name in records and name not in rows,f"Unknown or repeated ID {name}")
        cohort, typ, item=records[name]
        require((row["cohort"],row["record_type"],row["camera"],row["clip"],int(row["track"]))==
                (cohort,typ,item["camera"],item["clip"],item["track"]),f"Track or cohort mismatch {name}")
        rows[name]=row
    require(set(rows)==set(records),"Review export does not cover the fixed manifest")

    gallery_flags={}
    for name,r in rows.items():
        if r["record_type"]!="gallery_crop":
            continue
        require(r["decision"] in {"","partial","blurry","mixed_track","duplicate","uncertain"},f"Invalid crop flag {name}")
        require(not r["matched_gallery_ids"],f"Unexpected gallery decision {name}")
        if r["decision"]:
            gallery_flags[name]=r["decision"]
    queries=[]
    positive=[]
    held=[]
    if not all(q in rows and g in rows for q,g in HELD):
        raise ValueError("Reconciliation references absent IDs")
    for name,r in rows.items():
        if r["record_type"]!="query":
            continue
        decision=r["decision"]
        require(decision in {"match","no_match","uncertain","exclude_query"},f"Incomplete or invalid query {name}")
        candidates=r["matched_gallery_ids"].split("|") if r["matched_gallery_ids"] else []
        require(len(set(candidates))==len(candidates),f"Repeated gallery ID for {name}")
        for g in candidates:
            require(g in records and records[g][:2]==(r["cohort"],"gallery_crop"),
                    f"Invalid comparison {name} / {g}")
            require(g not in gallery_flags,f"Marked positive to a held gallery track {g}")
        require((decision!="match" or candidates) and (decision!="no_match" or not candidates),
                f"Decision disagrees with selected comparisons {name}")
        selected=[]
        todo=[]
        for g in candidates:
            row={"query_id":name,"gallery_id":g,"query":records[name][2],"candidate":records[g][2]}
            if (name,g) in HELD:
                row["reason"]=HELD[name,g]
                held.append(row)
                todo.append(g)
            elif decision=="match":
                positive.append(row)
                selected.append(g)
        status=decision
        if todo:
            status="match_with_held_candidate" if selected else "unresolved"
        queries.append({"query_id":name,"cohort":r["cohort"],"status":status,"submitted_decision":decision,
                        "submitted_matches":candidates,"accepted_matches":selected,"held_matches":todo,"notes":r["notes"]})

    for (q,g), _ in HELD.items():
        require(any(row["query_id"]==q and row["gallery_id"]==g for row in held),
                f"Expected held pair is absent {q}/{g}")
    archive=BASE/"SafeCity_A1_A4_Independent_Gallery_Review.csv"
    if archive.exists():
        require(archive.read_bytes()==raw,"The archived review differs from this submission")
    else:
        archive.write_bytes(raw)
    by_cohort=defaultdict(Counter)
    for row in queries:
        by_cohort[row["cohort"]][row["status"]]+=1
    result={
        "review_csv":archive.name,"source_sha256":sha(raw),"review_manifest_sha256":sha(manifest_data),
        "scope":"Identity judgments within the fixed, reviewed shared galleries",
        "camera_context":{"A2-D04":{"role":"exit gate","source":"User's field knowledge","use":"Directional context for future graph trials. No appearance gating."}},
        "counts":Counter(row["status"] for row in queries),
        "gallery_flags":gallery_flags,
        "by_cohort":by_cohort,"queries":queries,
        "accepted_positive_links":positive,"held_pairs":held,
        "notes":{
            "T1-Q03": "Both selected sightings share the visible plate on the original crops and belong to one identity.",
            "T1-Q15": "The readable original view agrees with T1-G05. The partial side view T1-G21 stays unmerged.",
            "no_match": "A no-match decision refers to the retained gallery within that query's cohort."
        }
    }
    target=BASE/"Reviewed_identity_links.json"
    target.write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    print("Query outcomes:",dict(result["counts"]))
    print("Retained gallery tracks:",69-len(gallery_flags))
    print("Accepted links:",len(positive),"held:",len(held))
    print(dict(by_cohort))


if __name__=="__main__":
    main()
