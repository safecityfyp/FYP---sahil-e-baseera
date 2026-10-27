"""Build a self-contained Kaggle notebook that embeds the navspeed package and runs
extraction + enrichment on the dataset videos.

python kaggle/build_kernel.py --slug navspeed-extract --out kaggle/runs/navspeed-extract
python -m kaggle kernels push -p kaggle/runs/navspeed-extract
"""
import argparse
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(HERE, "..", "navspeed")

RUN_CELL = r'''
import os, sys, json, glob, datetime as dt, shutil, time, traceback


class Tee:
    def __init__(self, *s): self.s = s
    def write(self, x):
        for f in self.s: f.write(x); f.flush()
    def flush(self):
        for f in self.s: f.flush()


sys.stdout = Tee(sys.__stdout__, open("/kaggle/working/run.log", "a"))
print(os.listdir("/kaggle/input"), flush=True)
for root, dirs, files in os.walk("/kaggle/input"):
    print(root, files[:10], flush=True)
sys.path.insert(0, "/kaggle/working/src")
from navspeed import extract, enrich
from navspeed.attributes import Attributes
from navspeed.plates import PlateReader

VIDEOS = sorted(glob.glob("/kaggle/input/**/*.mp4", recursive=True))
ONLY = __ONLY__
if ONLY:
    VIDEOS = [v for v in VIDEOS if any(o in os.path.basename(v) for o in ONLY)]
print(VIDEOS)
OUT = "/kaggle/working/out"
for v in VIDEOS:
    stem = os.path.splitext(os.path.basename(v))[0].replace(" ", "_")
    od = os.path.join(OUT, stem)
    t = time.time()
    meta = extract.run(v, od, default_date=dt.date(2026, 10, 9), max_seconds=__MAXS__)
    print(stem, {k: meta[k] for k in ("frames", "osd_start", "osd_accuracy_s", "seconds")}, flush=True)

attrs = Attributes(device="cuda")
plates = PlateReader()
for od in sorted(glob.glob(OUT + "/*")):
    t = time.time()
    rows = enrich.run(od, attrs, plates)
    print(os.path.basename(od), len(rows), "tracks enriched", round(time.time() - t), "s", flush=True)

shutil.make_archive("/kaggle/working/navspeed_extract", "zip", OUT)
shutil.rmtree(OUT)   # one archive downloads much faster than thousands of crops
shutil.rmtree("/kaggle/working/src", ignore_errors=True)
print("done")
'''


ANALYSIS_CELL = r'''
import os, sys, glob, zipfile, subprocess, shutil
sys.path.insert(0, "/kaggle/working/src")
z = glob.glob("/kaggle/input/**/navspeed_extract.zip", recursive=True)[0]
gpx = glob.glob("/kaggle/input/**/GPS Logger log file 01.gpx", recursive=True)[0]
os.makedirs("/kaggle/working/runs", exist_ok=True)
zipfile.ZipFile(z).extractall("/kaggle/working/runs")
runs = sorted(glob.glob("/kaggle/working/runs/*"))
open("/kaggle/working/src/run_analysis.py", "w").write(RUN_ANALYSIS)
r = subprocess.run([sys.executable, "/kaggle/working/src/run_analysis.py", "--runs", *runs, "--gpx", gpx,
                    "--out", "/kaggle/working/results", "--boot", "__BOOT__"], cwd="/kaggle/working/src",
                   capture_output=True, text=True)
print(r.stdout[-20000:]); print(r.stderr[-5000:])
# keep small evidence: plate crops and the reference-car crops only
for run in runs:
    name = os.path.basename(run)
    if os.path.isdir(os.path.join(run, "plates")):
        shutil.copytree(os.path.join(run, "plates"), f"/kaggle/working/results/{name}/plates", dirs_exist_ok=True)
shutil.rmtree("/kaggle/working/runs")
shutil.rmtree("/kaggle/working/src", ignore_errors=True)
print("done")
'''


RENDER_CELL = r'''
import os, sys, glob, json, zipfile, datetime as dt, platform, time
sys.path.insert(0, "/kaggle/working/src")
import navspeed
from navspeed.render import render
from navspeed.config import CAMERA_NAMES
from navspeed.calibrate import quality
z = glob.glob("/kaggle/input/**/navspeed_extract.zip", recursive=True)[0]
RUNS = "/kaggle/tmp_runs"
zipfile.ZipFile(z).extractall(RUNS)
RES = "/kaggle/working/src/results"
os.makedirs(RES, exist_ok=True)
for path, text in RESULTS.items():
    os.makedirs(os.path.dirname(os.path.join(RES, path)), exist_ok=True)
    open(os.path.join(RES, path), "w").write(text)
refs = json.load(open(os.path.join(RES, "reference_tracks.json")))
OUT = "/kaggle/working/annotated"
os.makedirs(OUT, exist_ok=True)
videos = {os.path.splitext(os.path.basename(v))[0].replace(" ", "_"): v for v in glob.glob("/kaggle/input/**/*.mp4", recursive=True)}
manifest = dict(navspeed_version=navspeed.__version__, git_commit=GIT_COMMIT, built=dt.datetime.utcnow().isoformat() + "Z",
                python=platform.python_version(), videos={})
for name in sorted(videos):
    run = os.path.join(RUNS, name)
    if not os.path.isdir(run):
        continue
    meta = json.load(open(os.path.join(run, "meta.json")))
    cal_path = os.path.join(RES, name, "calibration.json")
    notice = ""
    if os.path.exists(cal_path):
        q = quality(json.load(open(cal_path)))
        if not q["passed"]:
            notice = "Calibration failed the quality gate (" + "; ".join(q["reasons"]) + "): tracking only, no speeds"
    t = time.time()
    out = render(videos[name], run, os.path.join(RES, name, "speeds.csv"), os.path.join(OUT, name + "_annotated.mp4"),
                 camera=CAMERA_NAMES.get(name, name), osd_start=meta["osd_start"], highlight=refs.get(name, []),
                 notice=notice)
    manifest["videos"][name] = dict(output=os.path.basename(out), osd_start=meta["osd_start"], detector=meta["detector"],
                                    seconds=round(time.time() - t), notice=notice or None)
    print(name, manifest["videos"][name], flush=True)
json.dump(manifest, open(os.path.join(OUT, "manifest.json"), "w"), indent=1)
import shutil
shutil.copytree(RES, "/kaggle/working/results", dirs_exist_ok=True)
shutil.rmtree("/kaggle/working/src", ignore_errors=True)
print("done")
'''


def cell(src, kind="code"):
    c = {"cell_type": kind, "metadata": {}, "source": src}
    if kind == "code":
        c.update(outputs=[], execution_count=None)
    return c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slug", default="navspeed-extract")
    ap.add_argument("--user", default="muhammmadammar")
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", nargs="*", default=[])
    ap.add_argument("--max-seconds", type=float, default=None)
    ap.add_argument("--mode", choices=["extract", "analysis", "render"], default="extract")
    ap.add_argument("--boot", type=int, default=12)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    cells = [cell("# navspeed extraction\nDetection, tracking, best views, NVR clock; then body type, colour and plate reads.", "markdown"),
             cell("!pip install -q rfdetr==1.11.2 supervision==0.30.0 open-image-models==0.6.0 fast-plate-ocr==1.1.0 "
                  "rapidocr-onnxruntime==1.2.3 open_clip_torch==3.3.0 onnxruntime-gpu 2>&1 | tail -2")]
    files = {}
    for name in sorted(os.listdir(PKG)):
        if name.endswith(".py"):
            with open(os.path.join(PKG, name), encoding="utf-8") as f:
                files[name] = f.read()
    cells.append(cell("import os, json\nos.makedirs('/kaggle/working/src/navspeed', exist_ok=True)\nFILES = json.loads(" +
                      repr(json.dumps(files)) + ")\nfor n, s in FILES.items():\n    open('/kaggle/working/src/navspeed/' + n, 'w').write(s)\nprint(sorted(FILES))"))
    if a.mode == "extract":
        cells.append(cell(RUN_CELL.replace("__ONLY__", repr(a.only)).replace("__MAXS__", repr(a.max_seconds))))
    elif a.mode == "render":
        import subprocess
        res_dir = os.path.join(HERE, "..", "results")
        results = {}
        for root, _, names in os.walk(res_dir):
            for n in names:
                if n.endswith((".csv", ".json")):
                    rel = os.path.relpath(os.path.join(root, n), res_dir).replace(os.sep, "/")
                    with open(os.path.join(root, n), encoding="utf-8") as f:
                        results[rel] = f.read()
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=HERE).stdout.strip()
        cells.append(cell("import json\nRESULTS = json.loads(" + repr(json.dumps(results)) + ")\nGIT_COMMIT = " + repr(commit) + "\n" + RENDER_CELL))
    else:
        with open(os.path.join(HERE, "..", "run_analysis.py"), encoding="utf-8") as f:
            ra = f.read()
        cells.append(cell("RUN_ANALYSIS = " + repr(ra) + "\n" + ANALYSIS_CELL.replace("__BOOT__", str(a.boot))))
    nb = {"cells": cells, "metadata": {"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"}},
          "nbformat": 4, "nbformat_minor": 5}
    with open(os.path.join(a.out, a.slug + ".ipynb"), "w", encoding="utf-8") as f:
        json.dump(nb, f)
    meta = {"id": f"{a.user}/{a.slug}", "title": a.slug, "code_file": a.slug + ".ipynb", "language": "python",
            "kernel_type": "notebook", "is_private": True, "enable_gpu": True, "enable_internet": True,
            "machine_shape": "NvidiaTeslaT4", "dataset_sources": [f"{a.user}/naval-anchorage-speed-data"],
            "competition_sources": [], "kernel_sources": []}
    if a.mode in ("analysis", "render"):
        meta.update(enable_gpu=False, kernel_sources=[f"{a.user}/navspeed-extract"])
        meta.pop("machine_shape")
    with open(os.path.join(a.out, "kernel-metadata.json"), "w") as f:
        json.dump(meta, f, indent=1)
    print("written", a.out)


if __name__ == "__main__":
    main()
