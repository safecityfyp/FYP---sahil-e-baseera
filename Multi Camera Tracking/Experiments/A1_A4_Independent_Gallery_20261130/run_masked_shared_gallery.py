"""Score frozen encoders and reciprocal rank fusion on the fixed, masked shared galleries."""

from collections import Counter
import gc
import json
import math
from pathlib import Path
from statistics import mean
import sys
from types import SimpleNamespace

import numpy as np

HERE=Path(__file__).resolve().parent
PROJECT=HERE.parents[1]
sys.path.insert(0, str(PROJECT/".ModelForRun"))
from benchmark_a1_pairs import embeddings
from benchmark_vric import sha256
from extract_vehicles import select_gpu

BASE=PROJECT/"Handoff"/"A1_A4_Independent_Gallery"
MANIFEST=BASE/"Frozen_Shared_Gallery_Manifest.json"
MODELS=("clip-reid","siglip2-vehicle","dinov3-small")
FUSION="clip-occurra-rrf"
K=60
BATCH=16
# Two queries were discovery seeds and a third is a plate-corroborated repeat of a seed vehicle.
EXPOSED_QUERY_IDS={"T1-Q03","T2-Q15","T3-Q09"}


def load_cohort():
    frozen=json.loads(MANIFEST.read_text(encoding="utf-8"))
    if sha256(BASE/"Reviewed_identity_links.json")!=frozen["ledger_sha256"]:
        raise ValueError("The prepared gallery and label ledger disagree")
    flat=[]
    for label,asset in frozen["inputs"].items():
        path=(BASE/asset["png"]).resolve(strict=True)
        if sha256(path)!=asset["png_sha256"]:
            raise ValueError(f"Masked crop changed for {label}")
        flat.append((label, SimpleNamespace(path=path,quality=1)))
    queries=[q for c in frozen["cohorts"] for q in c["queries"]]
    positives=sum(len(q["matches"]) for q in queries)
    if (len(flat),len(queries),sum(q["no_match"] for q in queries),positives)!=(112,45,38,8):
        raise ValueError("Expected exactly the frozen verified sample")
    if not all(bool(q["matches"])!=q["no_match"] and set(q["matches"])<=set(c["gallery"])
               for c in frozen["cohorts"] for q in c["queries"]):
        raise ValueError("A query contains unresolved or invalid labels")
    return frozen,flat


def ordered(scores):
    return sorted(scores,key=lambda x:(-scores[x],x))


def rank_scores(scores):
    return {g:rank for rank,g in enumerate(ordered(scores),1)}


def evaluate_queries(cohorts, vectors):
    result={mode:[] for mode in (*MODELS,FUSION)}
    for c in cohorts:
        for q in c["queries"]:
            label=q["id"]
            per_model={m:{g:float(v[label] @ v[g]) for g in c["gallery"]} for m,v in vectors.items()}
            if not all(math.isfinite(score) for scores in per_model.values() for score in scores.values()):
                raise ValueError(f"Nonfinite cosine for {label}")
            clip,occurra=(rank_scores(per_model[m]) for m in MODELS[:2])
            per_model[FUSION]={g:1/(K+clip[g])+1/(K+occurra[g]) for g in c["gallery"]}
            for name,scores in per_model.items():
                rankings=ordered(scores)
                matches=set(q["matches"])
                positive_ranks=[idx for idx,g in enumerate(rankings,1) if g in matches]
                ap=mean(i/rank for i,rank in enumerate(positive_ranks,1)) if positive_ranks else None
                row={
                    "query":label,"cohort":c["id"],"known_no_match":q["no_match"],
                    "positive_ranks":positive_ranks,"average_precision":ap,
                    "top_score":scores[rankings[0]],
                    "ranking":[{"id":g,"rank":i,"score":scores[g],"decision":"same" if g in matches else "different"}
                               for i,g in enumerate(rankings,1)],
                }
                result[name].append(row)
    return result


def operating_curve(rows):
    present=[row for row in rows if not row["known_no_match"]]
    absent=[row for row in rows if row["known_no_match"]]
    if not (present and absent):
        return None
    highs=[r["top_score"] for r in present]
    lows=[r["top_score"] for r in absent]
    auc=mean((a>b)+.5*(a==b) for a in highs for b in lows)
    correct=[r["top_score"] for r in present if r["positive_ranks"][0]==1]
    curve=[{"threshold":None,"correct_rank1_accepts":0,"no_match_false_accepts":0}]
    for threshold in sorted(set(highs+lows),reverse=True):
        curve.append({"threshold":threshold,
                      "correct_rank1_accepts":sum(score>=threshold for score in correct),
                      "no_match_false_accepts":sum(score>=threshold for score in lows)})
    # These best observed points summarize this sample. They do not select a deployment threshold.
    budgeted={str(limit):max(x["correct_rank1_accepts"] for x in curve if x["no_match_false_accepts"]<=limit)
              for limit in (0,1,3)}
    return {"top_score_match_presence_auc":auc,
            "best_observed_rank1_accepts_at_false_accept_budgets":budgeted,"threshold_curve":curve}


def summary(rows):
    present=[row for row in rows if not row["known_no_match"]]
    return {"queries":len(rows),"match_queries":len(present),"no_match_queries":len(rows)-len(present),
            "rank_1_hits":sum(row["positive_ranks"][0]==1 for row in present),
            "rank_5_hits":sum(row["positive_ranks"][0]<=5 for row in present),
            "mAP":mean(r["average_precision"] for r in present) if present else None,
            "open_set":operating_curve(rows)}


def main():
    frozen,flat=load_cohort()
    gpu=select_gpu(1)
    import torch
    import onnxruntime as ort

    vectors, config = {},{}
    print(f"{len(flat)} masked inputs, 45 queries and 67 gallery tracks on GPU {gpu['index']}",flush=True)
    for name in MODELS:
        vectors[name],config[name]=embeddings(name,flat,BATCH)
        if len(vectors[name])!=len(flat):
            raise ValueError(f"Missing model embeddings for {name}")
        print(f"Encoded {name} in {config[name]['embedding_seconds']:.2f}s",flush=True)
        gc.collect()
        torch.cuda.empty_cache()
    results=evaluate_queries(frozen["cohorts"],vectors)
    print("Checked totals:",Counter((r["cohort"],r["known_no_match"]) for r in results[MODELS[0]]),flush=True)
    metrics={}
    for name,rows in results.items():
        main=summary(rows)
        per_cohort={c["id"]:summary([r for r in rows if r["cohort"]==c["id"]]) for c in frozen["cohorts"]}
        reduced=summary([r for r in rows if r["query"] not in EXPOSED_QUERY_IDS])
        metrics[name]={"overall":main,"by_cohort":per_cohort,"after_excluding_known_discovery_overlap":reduced}
        print(f"{name}: rank-1 {main['rank_1_hits']}/{main['match_queries']}; rank-5 {main['rank_5_hits']}; "
              f"mAP {main['mAP']:.2%}; match presence AUC {main['open_set']['top_score_match_presence_auc']:.3f}",flush=True)
    output={
        "scope":"Independently selected shared galleries with fixed identities and masked visible or suspected plates",
        "manifest":str(MANIFEST),"manifest_sha256":sha256(MANIFEST),
        "input_count":len(flat),"candidate_comparisons_per_model":sum(len(c["gallery"])*len(c["queries"]) for c in frozen["cohorts"]),
        "gpu":gpu,"torch":torch.__version__,"onnxruntime":ort.__version__,"batch_size":BATCH,
        "score":"Cosine similarity for encoders. 1/(60+CLIP rank)+1/(60+Occurra rank) for fusion. Stable ties by candidate ID.",
        "supplementary_overlap_exclusions":{
            "ids":sorted(EXPOSED_QUERY_IDS),"basis":"T1-Q03 and T3-Q09 were subsequent discovery seed views. T2-Q15 is the same silver hatch as T1-Q03."
        },
        "encoders":config,"metrics":metrics,"rankings":results,
    }
    target=HERE/"Masked_Shared_Gallery_Results.json"
    target.with_suffix(".tmp").write_text(json.dumps(output,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    target.with_suffix(".tmp").replace(target)


if __name__=="__main__":
    main()
