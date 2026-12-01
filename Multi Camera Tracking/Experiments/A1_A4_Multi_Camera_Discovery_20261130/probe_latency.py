"""Time the existing encoders on a short, warmed, single-crop probe."""

from collections import defaultdict
import json
from multiprocessing import get_context
from pathlib import Path
from time import perf_counter_ns
import traceback
from urllib.parse import unquote

import numpy as np
from PIL import Image

from build_index import CATALOG, OUTPUT, model_for, select_gpu, sha256

HERE = Path(__file__).resolve().parent
CLIP, OCCURRA = "clip-reid", "siglip2-vehicle"
TRIALS = 20
WARMUP = 6


def read_crops():
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    sources = defaultdict(list)
    for row in catalog["gallery"]:
        sources[row["camera"].split("-")[0]].append(row)
    sampled = []
    for name in sorted(sources):
        rows = sources[name]
        sampled.extend(rows[(2*i+1)*len(rows)//(2*(TRIALS//4))] for i in range(TRIALS//4))
    assert len(sampled)==TRIALS
    return [(row["camera"], (OUTPUT/unquote(row["images"][0]["path"])).resolve(strict=True)) for row in sampled]


def worker(link, name, gpu, paths):
    try:
        info=select_gpu(gpu)
        import torch
        torch.set_num_threads(1)
        with torch.inference_mode():
            encode, weights, desc = model_for(name)
            crops=[]
            for path in paths:
                with Image.open(path) as photo:
                    crops.append(photo.convert("RGB"))
            for i in range(WARMUP):
                encode([crops[i]])
            torch.cuda.synchronize()
            link.send({"device":info,"model":name,"weights_sha256":sha256(weights),"configuration":desc})
            while (i:=link.recv()) is not None:
                start=perf_counter_ns()
                result=encode([crops[i]])
                if isinstance(result,torch.Tensor):
                    result=result.float().cpu().numpy()
                torch.cuda.synchronize()
                ms=(perf_counter_ns()-start)/1e6
                if result.ndim!=2 or result.shape[0]!=1 or not np.isfinite(result).all():
                    raise ValueError("Invalid embedding")
                link.send(ms)
    except Exception:
        link.send({"error":traceback.format_exc()})
    finally:
        link.close()


def receive(link, timeout=45):
    if not link.poll(timeout):
        raise TimeoutError("Encoder did not answer the bounded timing probe")
    value=link.recv()
    if isinstance(value,dict) and "error" in value:
        raise RuntimeError(value["error"])
    return value


def pair(links,index,parallel):
    start=perf_counter_ns()
    if parallel:
        for link in links:
            link.send(index)
        for link in links:
            receive(link,5)
    else:
        for link in links:
            link.send(index)
            receive(link,5)
    return (perf_counter_ns()-start)/1e6


def summary(ms):
    return {"p50_ms":float(np.percentile(ms,50)),"p95_ms":float(np.percentile(ms,95)),
            "mean_ms":float(np.mean(ms)), "n":len(ms)}


def main():
    paths=read_crops()
    ctx=get_context("spawn")
    procs={}
    tests={}
    try:
        for name,gpu in ((CLIP,1),(OCCURRA,1),(CLIP,0)):
            parent,child=ctx.Pipe()
            process=ctx.Process(target=worker,args=(child,name,gpu,[p for _,p in paths]))
            process.start()
            child.close()
            procs[name,gpu]=(process,parent)
        configs={f"{k[0]}_gpu{k[1]}":receive(v[1]) for k,v in procs.items()}
        expected={m:json.loads((HERE/f"{m}.json").read_text())["weights_sha256"] for m in (CLIP,OCCURRA)}
        assert all(v["weights_sha256"]==expected[v["model"]] for v in configs.values())
        print("Encoders loaded. Measuring 20 warmed single-crop trials per mode.", flush=True)
        modes={
            "clip_gpu1":([procs[CLIP,1][1]],False),
            "occurra_gpu1":([procs[OCCURRA,1][1]],False),
            "both_serial_gpu1":([procs[CLIP,1][1],procs[OCCURRA,1][1]],False),
            "both_parallel_gpu0_gpu1":([procs[CLIP,0][1],procs[OCCURRA,1][1]],True),
        }
        measured={name:[] for name in modes}
        items=list(modes.items())
        for i in range(TRIALS):
            ordered=items[i%len(items):]+items[:i%len(items)]
            for name,(links,parallel) in ordered:
                measured[name].append(pair(links,i,parallel))
        tests={name:{**summary(ms),"samples_ms":ms} for name,ms in measured.items()}
        out={
            "scope": "Batch-one warm encoder round trip on 20 predecoded A1-A4 crops per mode",
            "includes": "Preprocessing, CUDA inference, embedding copy to CPU, local worker dispatch",
            "excludes": "Loading weights, camera/video decode, detector, tracker, ranking, graph and network transport",
            "setup":configs, "per_mode":tests,"sample_paths":[str(p) for _,p in paths],
            "catalog_sha256":sha256(CATALOG),
        }
        (HERE/"Single_Crop_Latency.json").write_text(json.dumps(out,indent=2)+"\n",encoding="utf-8")
        for name,m in tests.items():
            print(f"{name}: p50 {m['p50_ms']:.2f} ms, p95 {m['p95_ms']:.2f} ms, n={m['n']}")
    finally:
        for p,link in procs.values():
            if p.is_alive():
                try:
                    link.send(None)
                except OSError:
                    pass
            p.join(timeout=4)
            if p.is_alive():
                p.terminate()
                p.join()
            link.close()


if __name__=="__main__":
    main()
