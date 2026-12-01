"""Rank the full car index and publish a review of cross-camera sightings."""

from collections import defaultdict
import json
from pathlib import Path
from urllib.parse import unquote

import numpy as np

from build_index import HANDOFF, INITIAL, CATALOG, MODELS, OUTPUT, key, load, sha256
from prepare import canonical, read_csv, GRAPH

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / "A1_A4_Frozen_ReID_20261130" / "rankings.json"
RRF_CONSTANT = 60
REVIEW_CAMERAS = 7
ALTERNATE_RANK_LIMIT = 500


def global_ranks(values, allowed):
    chosen = np.flatnonzero(allowed)
    sort = chosen[np.argsort(-values[chosen], kind="stable")]
    ranks = np.full(len(values), len(values)+1, dtype=np.int64)
    ranks[sort] = np.arange(1,len(sort)+1)
    return ranks


def load_features(catalog):
    configs = {}
    matrices = {}
    original = load(PRIOR)["configurations"]
    gallery_n = len(catalog["gallery"])
    anchor_n = sum(len(c["anchors"]) for c in catalog["seeds"])
    digest = sha256(CATALOG)
    for model in MODELS:
        meta = load(HERE / f"{model}.json")
        path = HERE / f"{model}.npy"
        if meta["catalog_sha256"] != digest or meta["embedding_sha256"] != sha256(path):
            raise ValueError(f"{model} does not match the fixed track index")
        if meta["weights_sha256"] != original[model]["weights_sha256"]:
            raise ValueError(f"{model} differs from the previous field run")
        features = np.load(path, mmap_mode="r")
        if features.shape != (gallery_n+anchor_n,meta["feature_dimensions"]):
            raise ValueError(f"Wrong array shape for {model}")
        matrices[model] = features
        configs[model] = meta
    return matrices, configs


def within_camera_control(case, scores, gallery_by_key, cam_idx):
    """Check exact verified reference-track ranks among tracks on each reference camera."""
    anchor_cameras = {a["camera"] for a in case["anchors"]}
    results = []
    for v in case["control"]:
        camera = v["camera"]
        if camera in anchor_cameras:
            continue
        target = gallery_by_key.get(key(v))
        check = {"camera":camera,"track":v["track"],"indexed":target is not None}
        if target is not None:
            idx = cam_idx[camera]
            for model,s in scores.items():
                ranked = idx[np.argsort(-s[idx],kind="stable")]
                check[model] = int(np.flatnonzero(ranked==target)[0])+1
            check["track_candidates_on_camera"] = len(idx)
        results.append(check)
    indexed = [row for row in results if row["indexed"]]
    return {"cameras_in_reference":len(results), "cameras_with_target_track_indexed":len(indexed),
            "counts_by_model": {m: {f"top_{k}":sum(r[m]<=k for r in indexed) for k in (1,5,10,20)}
                                for m in MODELS}, "camera_ranks":results}


def clear_view(view, crosswalk):
    output = dict(view)
    place = crosswalk.get(view["camera"],{})
    output["site"] = place.get("site_id") or "Site not mapped"
    output["site_confidence"] = place.get("confidence")
    if view["camera"] == "A2-D04":
        output["site"] += " / Exit gate"
    paths = [output["source"], *(p["path"] for p in output["images"])]
    if not all((OUTPUT / unquote(p)).resolve().is_file() for p in paths):
        raise ValueError(f"Missing preview or recording for {key(view)}")
    return output


def make_cases(catalog, feature_matrices):
    gallery = catalog["gallery"]
    n = len(gallery)
    cam_rows = defaultdict(list)
    for i, v in enumerate(gallery):
        cam_rows[v["camera"]].append(i)
    cam_idx = {cam:np.asarray(indices,dtype=np.int64) for cam,indices in cam_rows.items()}
    indexed = {key(v):i for i,v in enumerate(gallery)}
    crosswalk = {canonical(r["nvr_channel"]):r for r in read_csv(GRAPH/"nvr_channel_map.csv")}
    seed_track_keys = {key(v) for case in catalog["seeds"] for v in case["anchors"]}
    controls = {key(a) for a in catalog["seeds"][0]["control"]}
    cases = []
    offset = n
    control_metrics = None

    for case in catalog["seeds"]:
        start, end = offset, offset+len(case["anchors"])
        offset=end
        ingredients = {}
        best_view = {}
        for model,z in feature_matrices.items():
            s=z[:n] @ z[start:end].T
            if s.shape != (n,end-start) or not np.isfinite(s).all():
                raise ValueError("Gallery scores are incomplete")
            ingredients[model]=s.max(axis=1)
            best_view[model]=s.argmax(axis=1)
        anchor_cameras={a["camera"] for a in case["anchors"]}
        excluded_tracks = seed_track_keys if case["id"]=="M00" else seed_track_keys|controls
        allowed = np.asarray([v["camera"] not in anchor_cameras and key(v) not in excluded_tracks for v in gallery])
        if case["id"]=="M00":
            control_metrics=within_camera_control(case,ingredients,indexed,cam_idx)
        ranks={m:global_ranks(s,allowed) for m,s in ingredients.items()}
        fusion=sum(1.0/(RRF_CONSTANT+rank) for rank in ranks.values())
        camera_options=[]
        for indices in cam_idx.values():
            candidates=indices[allowed[indices]]
            if not len(candidates):
                continue
            core=int(candidates[np.argmax(fusion[candidates])])
            leaders={m:int(candidates[np.argmax(ingredients[m][candidates])]) for m in MODELS}
            camera_options.append((core,leaders,candidates))
        camera_options.sort(key=lambda hit:(-fusion[hit[0]],gallery[hit[0]]["camera"]))
        max_cameras=max(1,REVIEW_CAMERAS-len(anchor_cameras))
        shown = camera_options[:max_cameras]
        picks=[]
        for core, leaders, local in shown:
            chosen=[core]
            alternative=sorted(set(leaders.values())-{core},key=lambda i:(min(r[i] for r in ranks.values()),i))
            if alternative and min(r[alternative[0]] for r in ranks.values())<=ALTERNATE_RANK_LIMIT:
                chosen.append(alternative[0])
            local_ranks={}
            for m,s in ingredients.items():
                local_order=local[np.argsort(-s[local],kind="stable")]
                local_ranks[m]={int(j):p for p,j in enumerate(local_order,1) if j in chosen}
            for idx in chosen:
                v=gallery[idx]
                picks.append({
                    "sighting":clear_view(v,crosswalk),"index_row":idx,
                    "models":{m:{"cosine":float(ingredients[m][idx]),
                                 "rank_across_search":int(ranks[m][idx]),
                                 "rank_within_camera":local_ranks[m][idx],
                                 "best_anchor_camera":case["anchors"][best_view[m][idx]]["camera"]} for m in MODELS},
                    "review_status":"needs_review","rrf_score":float(fusion[idx]),
                })
        picks.sort(key=lambda e:(e["sighting"]["camera"],e["sighting"]["images"][0]["stamp"],e["sighting"]["track"]))
        for i,v in enumerate(picks,1):
            v["id"]=f"{case['id']}-{i:02d}"
        anchors=[clear_view(v,crosswalk) for v in case["anchors"]]
        cases.append({"id":case["id"],"vehicle_class":"car","name":case["name"],"basis":case["basis"],
                      "query":anchors[0],"anchors":anchors,"gallery":picks,
                      "new_candidate_cameras":len(shown)})
    assert offset==n+sum(len(c["anchors"]) for c in catalog["seeds"])
    return cases, control_metrics


def build_review(cases):
    existing = HANDOFF / "A1_A4_ReID_Gallery_Pilot"
    style=(INITIAL/"review_template.html").read_text(encoding="utf-8").split("<style>",1)[1].split("</style>",1)[0]
    template=(existing/"gallery_template.html").read_text(encoding="utf-8")
    header=(
        "<header><h1>A1–A4 multi-camera vehicle review</h1>"
        "<p>Use the verified reference crops for each vehicle. For every proposed camera sighting, choose "
        "<strong>Same vehicle</strong>, <strong>Different vehicle</strong>, or <strong>Uncertain</strong>. "
        "Use source video when the crops show only a matching model or color.</p>"
        "<p>The gallery covers the full indexed A1–A4 time span. Camera clocks are approximate. "
        "A2 D04 is an exit gate. If a track changes vehicles, use <strong>Mixed track</strong>. "
        "The grey Cultus is the known reference-drive vehicle.</p></header>"
    )
    start,end=template.index("<header>"),template.index("</header>")+len("</header>")
    template=template[:start]+header+template[end:]
    replacements = [
        ("A1–A4 Re-ID pilot gallery review","A1–A4 multi-camera vehicle review"),
        ("safecity-a1-a4-gallery-pilot-v1","safecity-a1-a4-multi-camera-discovery-v1"),
        ("SafeCity_A1_A4_ReID_Gallery_Review.csv","SafeCity_A1_A4_Multi_Camera_Review.csv"),
        ("Too blurry or small</option>","Too blurry or small</option><option value=\"mixed_track\">Mixed track</option>"),
        ("The candidate list will be checked before any scoring. Image links open native crops.","Candidate order is by camera. Links open original crops or video."),
        ("DOLLAR{c.id} · DOLLAR{c.vehicle_class}","DOLLAR{c.id} · DOLLAR{c.name}"),
        ("DOLLAR{view(c.query,'Query')}","DOLLAR{c.anchors.map(v=>view(v,'Verified reference')).join('<hr>')}"),
        ("Gallery '+(i+1)","Candidate '+id"),
        ("DOLLAR{clock(im.elapsed)} into clip","DOLLAR{im.stamp.slice(11,19)} · DOLLAR{clock(im.elapsed)} into clip"),
        ("<article><h2>DOLLAR{c.id}", '<article id="DOLLAR{c.id}"><h2>DOLLAR{c.id}'),
        ('<div id="cases"></div>', '<nav id="vehicleNav" aria-label="Jump to vehicle" style="display:flex;flex-wrap:wrap;gap:10px;margin-top:12px"></nav><div id="cases"></div>'),
        ("const targets=cases.flatMap", "document.getElementById('vehicleNav').innerHTML=cases.map(c=>\x60<a href=\"#DOLLAR{c.id}\">DOLLAR{c.id} DOLLAR{c.name}</a>\x60).join('');\nconst targets=cases.flatMap"),
    ]
    for old,new in replacements:
        old,new=(s.replace("DOLLAR{","$"+"{") for s in (old,new))
        if old not in template:
            raise ValueError("Review template mismatch: "+old)
        template=template.replace(old,new)
    public=[{**{k:c[k] for k in ("id","name","vehicle_class","query","anchors")},
             "gallery":[{k:g[k] for k in ("id","sighting","review_status")} for g in c["gallery"]]} for c in cases]
    text=template.replace("/*__STYLE__*/",style).replace("/*__DATA__*/",json.dumps(public).replace("</","<\\/"))
    (OUTPUT/"A1_A4_Multi_Camera_Review.html").write_text(text,encoding="utf-8")


def main():
    catalog=load(CATALOG)
    matrices, configs = load_features(catalog)
    cases, control = make_cases(catalog,matrices)
    OUTPUT.mkdir(parents=True,exist_ok=True)
    build_review(cases)
    manifest = {
        "status":"awaiting_human_identity_review",
        "scope":"Full-index appearance-led discovery. Uses original crops and supplies candidates for review.",
        "search":"All eligible A1-A4 moving car tracks at all recorded times. Max cosine to known anchor views and reciprocal-rank fusion across CLIP-ReID and Occurra. New camera slots selected by their best fused hypothesis.",
        "no_clock_or_graph_gating":True,
        "camera_context":{"A2-D04":{"role":"exit gate","source":"User's field knowledge"}},
        "track_index_sha256":sha256(CATALOG),
        "indexed_car_tracks":len(catalog["gallery"]),
        "index_track_counts_by_nvr":catalog["track_counts"],
        "empty_channels":catalog["gallery_empty_cameras"],
        "encoder_runs":configs,
        "reference_drive_retrieval":control,
        "cases":cases,
    }
    (OUTPUT/"Review_manifest.json").write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8")
    for c in cases:
        print(c["id"],len(c["anchors"]),"anchors",c["new_candidate_cameras"],"new cameras",len(c["gallery"]),"candidates")
    print("Verified reference drive camera ranks:",control["cameras_with_target_track_indexed"],
          "/",control["cameras_in_reference"],control["counts_by_model"])


if __name__=="__main__":
    main()
