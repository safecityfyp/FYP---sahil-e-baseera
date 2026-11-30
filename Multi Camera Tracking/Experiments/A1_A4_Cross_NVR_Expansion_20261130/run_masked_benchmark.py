"""Compare CLIP-ReID and Occurra on the reviewed, masked expansion shortlists."""

import gc
import json
import sys
from pathlib import Path
from time import perf_counter

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
PILOT = HERE.parent / "A1_A4_Frozen_ReID_20261130"
sys.path.insert(0, str(PILOT))
from run_pilot import PRIMARY, encode_model, score_cases, select_gpu, sha256, summarize

DATA = PROJECT / "Handoff" / "A1_A4_Cross_NVR_Expansion"
MANIFEST = DATA / "Appearance_Development_Manifest.json"
MODELS = ("clip-reid", "siglip2-vehicle")
BATCH = 8


def load_inputs():
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    ledger_path = DATA / "Reviewed_identity_links.json"
    if sha256(ledger_path) != manifest["judgment_ledger_sha256"]:
        raise ValueError("Appearance manifest and reviewed labels disagree")
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    reviewed = {row["gallery_id"]: row["status"] for row in ledger["judgments"]}
    cases = []
    inputs = {}

    def add(label, data):
        asset = (DATA / data["path"]).resolve(strict=True)
        input_key = (PRIMARY, label)
        if input_key in inputs or sha256(asset) != data["sha256"]:
            raise ValueError(f"Duplicate or modified crop {label}")
        inputs[input_key] = asset

    for case in manifest["cases"]:
        query = case["id"]
        add(query, case["query"])
        gallery = {}
        for candidate in case["gallery"]:
            label = candidate["id"]
            status = {"same": "accepted_positive", "different": "accepted_negative"}[candidate["decision"]]
            if reviewed[label] != status:
                raise ValueError(f"Label mismatch for {label}")
            if candidate["input"]["camera"].split("-")[0] == case["query"]["camera"].split("-")[0]:
                raise ValueError(f"Expected cross-NVR comparison for {label}")
            gallery[label] = candidate["decision"]
            add(label, candidate["input"])
        if not (list(gallery.values()).count("same") == 1 and "different" in gallery.values()):
            raise ValueError(f"Unexpected positive or negative count for {query}")
        cases.append((query, "car", gallery))
    if len(cases) != 6 or len(inputs) != 32:
        raise ValueError("Expected the frozen six cases and 32 images")
    return cases, inputs


def main():
    started = perf_counter()
    cases, inputs = load_inputs()
    gpu = select_gpu(1)
    import onnxruntime as ort
    import torch

    previous = json.loads((PILOT / "rankings.json").read_text(encoding="utf-8"))["configurations"]
    print(f"{len(cases)} queries, {len(inputs)} verified masked inputs, GPU {gpu['index']}", flush=True)
    runs = {}
    for model in MODELS:
        vectors, config = encode_model(model, inputs, BATCH, torch)
        if config["weights_sha256"] != previous[model]["weights_sha256"]:
            raise ValueError(f"{model} checkpoint differs from the previous pilot")

        def cosine(variant, query, candidate):
            return float(vectors[(variant, query)] @ vectors[(variant, candidate)])

        rows = score_cases(cases, cosine, PRIMARY)
        metrics = summarize(rows)
        runs[model] = {"configuration": config, "metrics": metrics, "queries": rows}
        print(f"{model}: {metrics['rank_1_hits']}/{metrics['queries']} rank-1, "
              f"{metrics['mAP']:.2%} mAP, "
              f"{config['cold_batch_seconds_including_decode']:.2f}s encoding", flush=True)
        gc.collect()
        torch.cuda.empty_cache()

    output = {
        "scope": "Six match-bearing cross-NVR car shortlists selected with both models plus timing and sampling",
        "manifest": str(MANIFEST),
        "manifest_sha256": sha256(MANIFEST),
        "one_native_masked_crop_per_track": True,
        "batch_size": BATCH,
        "gpu": gpu,
        "torch": torch.__version__,
        "onnxruntime": ort.__version__,
        "ranking": "Cosine similarity of normalized embeddings. Candidate ID breaks score ties.",
        "wall_seconds": perf_counter() - started,
        "evaluations": runs,
    }
    candidate_output = HERE / "Masked_View_Benchmark.tmp"
    candidate_output.write_text(json.dumps(output, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    candidate_output.replace(HERE / "Masked_View_Benchmark.json")


if __name__ == "__main__":
    main()
