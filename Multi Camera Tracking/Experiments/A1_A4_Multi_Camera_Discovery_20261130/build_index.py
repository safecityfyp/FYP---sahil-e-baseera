"""Index the moving-car tracks available across the complete locked A1-A4 export."""

import argparse
from collections import Counter
from pathlib import Path
import json
import sys
from time import perf_counter
from urllib.parse import unquote

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
HANDOFF = PROJECT / "Handoff"
INITIAL = HANDOFF / "A1_A4_Cross_Camera_Review"
OUTPUT = HANDOFF / "A1_A4_Multi_Camera_Discovery"
sys.path[:0] = [str(INITIAL),str(HANDOFF / "A1_A4_ReID_Gallery_Pilot"),
                str(HERE.parent/"A1_A4_Frozen_ReID_20261130")]
from build_review import key, load, relink
from render_review import moving_tracks, sighting
from run_pilot import model_for, select_gpu, sha256

CATALOG = HERE / "Track_Index.json"
MODELS = ("clip-reid","siglip2-vehicle")


def seed_groups():
    exp = HANDOFF / "A1_A4_Cross_NVR_Expansion"
    previous = load(exp / "Reviewed_identity_links.json")
    labels = {row["query_id"]: row for row in previous["judgments"] if row["status"]=="accepted_positive"}
    extra = previous["corroborated_cross_case_links"][0]
    independent = HANDOFF / "A1_A4_Independent_Gallery"
    external = load(independent/"Review_manifest.json")
    independent_views = {node["id"]:node for c in external["cohorts"] for name in ("queries","gallery") for node in c[name]}

    def old(case):
        row=labels[case]
        return [relink(row[side],exp) for side in ("query","candidate")]

    def verified(a,b):
        return [relink(independent_views[i],independent) for i in (a,b)]

    control=load(INITIAL / "Review_manifest.json")["known_drive"]
    return [
        {"id":"M00","name":"Grey Suzuki Cultus","basis":"Reference drive",
         "anchors":[relink(v,INITIAL) for v in control if v["camera"] in ("A1-CH6","A2-D04")],
         "control":[relink(v,INITIAL) for v in control]},
        {"id":"M01","name":"White Suzuki Alto","basis":"XN04, XN-X01",
         "anchors":old("XN04")+[relink(extra["b"],exp)]},
        {"id":"M02","name":"White pickup with roof rack","basis":"XN07",
         "anchors":old("XN07")},
        {"id":"M03","name":"White Toyota sedan","basis":"XN01",
         "anchors":old("XN01")},
        {"id":"M04","name":"Silver hatchback","basis":"T1-Q03 / T1-G07, source-corroborated",
         "anchors":verified("T1-Q03","T1-G07")},
        {"id":"M05","name":"White Suzuki hatchback","basis":"T3-Q09 / T3-G11, source-corroborated",
         "anchors":verified("T3-Q09","T3-G11")},
        {"id":"M06","name":"White sedan at A4 and A3","basis":"XN23",
         "anchors":old("XN23")},
    ]


def plan():
    # relink() always emits paths relative to the supplied destination, which shares depth with the existing reviews.
    good = HERE.parent / "A1_Full_Paired_20261129" / "runs"
    a1 = load(good/"status.json")["completed"]["yolo26m_tracktrack_tuned"]
    other = load(HERE.parent/"A2_A4_Rollout_20261129"/"full_status.json")["completed"]
    s = good/"yolo26m_tracktrack_tuned"
    cameras = {load(s/clip/"Data"/"summary.json")["camera"] for clip in a1}
    cameras.update(item["camera"] for item in other.values())
    accepted_clips = set(a1) | {Path(v["output"]).name for v in other.values()}
    gallery = []
    excluded_empty = []
    missing = []
    for camera in sorted(cameras):
        before = len(gallery)
        for row in moving_tracks(camera, "car", ()):
            if row["crop"]["clip"] not in accepted_clips:
                continue
            if not Path(row["crop"]["jpg"]).is_file():
                missing.append(key({"camera":camera,"clip":row["crop"]["clip"],"track":row["crop"]["id"]}))
                continue
            images = [v for v in row["views"] if Path(v["jpg"]).is_file()]
            gallery.append(relink(sighting(images),OUTPUT))
        if len(gallery)==before:
            excluded_empty.append(camera)
    assert len({key(r) for r in gallery})==len(gallery)
    groups=seed_groups()
    catalog={
        "scope":"Original representative crops from every eligible moving car track across the 84 completed clips",
        "cameras_total":sorted(cameras),
        "gallery_empty_cameras":excluded_empty,
        "missing_source_crops":missing,
        "track_counts":Counter(v["camera"].split("-")[0] for v in gallery),
        "gallery":gallery,
        "seeds":groups,
    }
    CATALOG.write_text(json.dumps(catalog,separators=(",",":")),encoding="utf-8")
    print(len(gallery),"gallery tracks,",len(cameras)-len(excluded_empty),"eligible cameras,",len(groups),"query vehicles")
    print(catalog["track_counts"],"missing primary crops:",len(missing))


def encode(args):
    started=perf_counter()
    gpu=select_gpu(args.gpu)
    import torch
    import onnxruntime as ort
    catalog=load(CATALOG)
    input_views=catalog["gallery"]+[a for c in catalog["seeds"] for a in c["anchors"]]
    gallery_count=len(catalog["gallery"])
    count=len(input_views)
    paths=[(OUTPUT/unquote(v["images"][0]["path"])).resolve(strict=True) for v in input_views]
    fn, weights, desc=model_for(args.model)
    batches=[]
    print(f"Started {args.model} on GPU {args.gpu}; {count} input crops",flush=True)
    with torch.inference_mode():
        for start in range(0,count,args.batch):
            rgb=[]
            for path in paths[start:start+args.batch]:
                with Image.open(path) as source:
                    rgb.append(source.convert("RGB"))
            result=fn(rgb)
            if isinstance(result,torch.Tensor):
                result=result.float().cpu().numpy()
            if result.ndim!=2 or len(result)!=len(rgb) or not np.isfinite(result).all():
                raise ValueError(f"Invalid output in {args.model} batch {start}")
            norms=np.linalg.norm(result,axis=1,keepdims=True)
            if np.any(norms<=0):
                raise ValueError(f"Zero-norm embedding in {args.model} batch {start}")
            batches.append(result/norms)
            done=min(count,start+args.batch)
            if done%2048 < args.batch or done==count:
                print(f"{args.model} {done}/{count} ({perf_counter()-started:.1f}s)",flush=True)
    vectors=np.concatenate(batches)
    result=HERE/f"{args.model}.npy"
    with result.with_suffix(".tmp").open("wb") as stream:
        np.save(stream,vectors)
    result.with_suffix(".tmp").replace(result)
    meta={"model":args.model,"weights_sha256":sha256(weights),"weights_path":str(weights),
          "catalog_sha256":sha256(CATALOG),"embedding_sha256":sha256(result),
          "gallery_count":gallery_count,"anchor_count":count-gallery_count,"feature_dimensions":vectors.shape[1],
          "configuration":desc,"device":gpu,"batch":args.batch,"pytorch":torch.__version__,
          "onnxruntime":ort.__version__,"wall_s":round(perf_counter()-started,2)}
    result.with_suffix(".json").write_text(json.dumps(meta,indent=2)+"\n",encoding="utf-8")
    print(meta,flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model",choices=MODELS)
    parser.add_argument("--gpu",type=int,default=1)
    parser.add_argument("--batch",type=int,default=32)
    args=parser.parse_args()
    if args.model:
        encode(args)
    else:
        plan()
