"""Telemetry: what each part of the app costs right now, and what each model has done in the live session.

A background thread samples every 2 s and keeps 10 minutes:
  - CPU and memory per process (psutil), grouped into the app's components by command line;
  - each GPU's load, video decoder and encoder, memory, temperature and power (nvidia-smi);
  - GPU compute and decoder use per process (nvidia-smi pmon), only while someone has the screen open,
    because pmon itself takes about a second of CPU.
Per-model figures come from counters the live worker and the live session keep (detector batches and time,
tracker time, speed requests and reply latency, plate reads, Re-ID embeddings).
"""
import os
import subprocess
import threading
import time
from collections import deque

import psutil

INTERVAL = 2.0
KEEP = 300                      # samples: 10 minutes
NO_WINDOW = 0x08000000          # CREATE_NO_WINDOW for nvidia-smi on Windows

COMPONENTS = [
    ("detect", "Detection and tracking", "YOLO26m detector and TrackTrack tracker, one GPU process for all cameras"),
    ("decode", "Camera feed decoding", "ffmpeg per camera, NVDEC hardware decoder"),
    ("speed", "Speed estimation", "navspeed helper processes, CPU"),
    ("anpr", "Plate reading", "ANPR plate detector and OCR, GPU 0 (onnxruntime-gpu), 2 readers"),
    ("reid", "Re-ID embeddings", "Occurra SigLIP2 helper, GPU"),
    ("video", "Video for the browser", "ffmpeg cutting 20 s clips for the wall and evidence player"),
    ("server", "App server", "API, events, live session bookkeeping"),
]
LABEL = {k: (a, b) for k, a, b in COMPONENTS}


def classify(name, cmd, me):
    name = (name or "").lower()
    if name.startswith("ffmpeg"):
        return "decode" if "rawvideo" in cmd else "video"
    if not name.startswith("python"):
        return None
    if "live_worker" in cmd:
        return "detect"
    if "live_speed" in cmd:
        return "speed"
    if "live_embed" in cmd:
        return "reid"
    if "anpr" in cmd and "worker.py" in cmd:
        return "anpr"
    if me:
        return "server"
    return None


class Sampler:
    def __init__(self):
        self.lock = threading.Lock()
        self.procs = {}             # pid -> (component, psutil.Process)
        self.skip = set()           # pids that are not ours
        self.hist = deque(maxlen=KEEP)
        self.gpu_proc = {}          # pid -> {sm, dec, enc}
        self.gpu_proc_at = 0.0
        self.viewed = 0.0
        self.me = os.getpid()
        self.ncpu = psutil.cpu_count() or 1
        psutil.cpu_percent(None)

    def scan(self):
        for p in psutil.process_iter(["pid", "name"]):
            pid = p.info["pid"]
            if pid in self.procs or pid in self.skip:
                continue
            n = (p.info["name"] or "").lower()
            if not (n.startswith("python") or n.startswith("ffmpeg")):
                self.skip.add(pid)
                continue
            try:
                cmd = " ".join(p.cmdline())
            except (psutil.Error, OSError):
                self.skip.add(pid)
                continue
            comp = classify(n, cmd, pid == self.me)
            if comp is None:
                self.skip.add(pid)
                continue
            try:
                p.cpu_percent(None)
                p.parent_pid = p.ppid()
            except psutil.Error:
                continue
            self.procs[pid] = (comp, p)
        if len(self.skip) > 20000:
            self.skip.clear()

    def gpus(self):
        try:
            out = subprocess.run(["nvidia-smi", "--query-gpu=index,name,utilization.gpu,utilization.decoder,utilization.encoder,"
                                  "memory.used,memory.total,temperature.gpu,power.draw", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=5, creationflags=NO_WINDOW).stdout
        except Exception:
            return []
        g = []
        for line in out.strip().splitlines():
            f = [x.strip() for x in line.split(",")]
            num = lambda x: float(x) if x.replace(".", "", 1).isdigit() else None  # noqa: E731
            g.append({"index": int(f[0]), "name": f[1], "util": num(f[2]), "dec": num(f[3]), "enc": num(f[4]),
                      "mem_mb": num(f[5]), "mem_total_mb": num(f[6]), "temp_c": num(f[7]), "power_w": num(f[8])})
        return g

    def pmon(self):
        try:
            out = subprocess.run(["nvidia-smi", "pmon", "-c", "1", "-s", "u"], capture_output=True, text=True, timeout=8,
                                 creationflags=NO_WINDOW).stdout
        except Exception:
            return
        res = {}
        for line in out.splitlines():
            if line.startswith("#"):
                continue
            f = line.split()
            if len(f) < 7 or not f[1].isdigit():
                continue
            v = lambda x: float(x) if x not in ("-",) and x.replace(".", "", 1).isdigit() else 0.0  # noqa: E731
            pid = int(f[1])
            r = res.setdefault(pid, {"gpu": int(f[0]), "sm": 0.0, "dec": 0.0, "enc": 0.0})
            r["sm"] += v(f[3]); r["enc"] += v(f[5]); r["dec"] += v(f[6])
        self.gpu_proc, self.gpu_proc_at = res, time.time()

    def sample(self):
        self.scan()
        comps = {k: {"cpu": 0.0, "rss_mb": 0.0, "procs": 0, "sm": 0.0, "dec": 0.0, "enc": 0.0, "gpu": None} for k, _, _ in COMPONENTS}
        # a venv python.exe on Windows is a small launcher that starts the real interpreter as its child:
        # count the child only (the launcher's CPU and memory are still added, they are tiny)
        launchers = {p.parent_pid for _, (comp, p) in self.procs.items()
                     if p.parent_pid in self.procs and self.procs[p.parent_pid][0] == comp}
        for pid, (comp, p) in list(self.procs.items()):
            try:
                with p.oneshot():
                    c = p.cpu_percent(None)
                    m = p.memory_info().rss / 2 ** 20
            except psutil.Error:
                self.procs.pop(pid, None)
                continue
            x = comps[comp]
            x["cpu"] += c; x["rss_mb"] += m; x["procs"] += pid not in launchers
            g = self.gpu_proc.get(pid) if time.time() - self.gpu_proc_at < 10 else None
            if g:
                x["sm"] += g["sm"]; x["dec"] += g["dec"]; x["enc"] += g["enc"]; x["gpu"] = g["gpu"]
        vm = psutil.virtual_memory()
        s = {"t": time.time(), "cpu_total": psutil.cpu_percent(None), "mem_used_mb": (vm.total - vm.available) / 2 ** 20,
             "mem_total_mb": vm.total / 2 ** 20, "gpus": self.gpus(), "comps": comps, "gpu_proc": time.time() - self.gpu_proc_at < 10}
        with self.lock:
            self.hist.append(s)

    def run(self):
        last_pmon = 0.0
        while True:
            t = time.time()
            try:
                if t - self.viewed < 60 and t - last_pmon >= 4:
                    last_pmon = t
                    threading.Thread(target=self.pmon, daemon=True).start()
                self.sample()
            except Exception:
                pass
            time.sleep(max(0.2, INTERVAL - (time.time() - t)))


S: Sampler | None = None


def start():
    global S
    if S is None:
        S = Sampler()
        threading.Thread(target=S.run, daemon=True).start()


def models(L):
    """Per-model figures for the live session (cumulative since it started)."""
    if not L:
        return []
    st = L.stats or {}
    m = st.get("models") or {}
    ms = L.mstats
    run = max(1.0, (time.time() - L.started_ts) - (L.ready_after or 0))
    cams = L.specs
    use = lambda key, val=True: [L.specs[c]["camera"] for c in cams if L.specs[c]["models"].get(key) == val]  # noqa: E731
    plates_on = use("plates", "on")
    plates_alerts = use("plates", "alerts")
    det_b, det_f = m.get("det_batches", 0), m.get("det_frames", 0)
    out = [
        {"key": "detect", "model": "YOLO26m", "role": "Vehicle detector", "runs_on": "GPU 1, FP16, 960 px, batches of up to 16 frames",
         "cameras": list(cams), "calls": det_b, "items": det_f, "items_label": "frames",
         "per_item_ms": round(1000 * m["det_s"] / det_f, 1) if det_f else None,
         "per_call_ms": round(1000 * m["det_s"] / det_b, 1) if det_b else None,
         "rate": st.get("fps"), "rate_label": "frames/s now", "busy": st.get("gpu_busy"),
         "note": f"{det_f / det_b:.1f} frames per batch on average" if det_b else None},
        {"key": "track", "component": "detect", "model": "TrackTrack", "role": "Multi-object tracker", "runs_on": "CPU, inside the GPU worker process",
         "cameras": list(cams), "calls": m.get("track_frames", 0), "items": m.get("track_frames", 0), "items_label": "frames",
         "per_item_ms": round(1000 * m["track_s"] / m["track_frames"], 2) if m.get("track_frames") else None,
         "rate": st.get("fps"), "rate_label": "frames/s now", "note": "Codex's tuned preset for YOLO26m"},
        {"key": "speed", "model": "navspeed", "role": "Speed from calibrated camera geometry", "runs_on": "CPU helper processes",
         "cameras": use("speed"), "calls": m.get("speed_sent", 0), "items": m.get("speed_tracks", 0), "items_label": "vehicle-seconds",
         "per_call_ms": round(1000 * m["speed_wait_s"] / m["speed_replies"], 1) if m.get("speed_replies") else None,
         "rate": round(m.get("speed_sent", 0) / run, 2), "rate_label": "requests/s",
         "skipped": m.get("speed_skipped", 0),
         "note": "Reply time includes waiting in the helper's queue; a second is skipped when its helper is 3 requests behind"},
        {"key": "anpr", "model": "Plate ensemble + fast-plate-ocr", "role": "Number plate reading (anpr_core v2)",
         "runs_on": "GPU 0 (onnxruntime-gpu), 2 readers", "cameras": plates_on, "cameras_alerts_only": plates_alerts,
         "calls": ms["anpr_reads"], "items": ms["anpr_frames"], "items_label": "frames read",
         "per_call_ms": round(1000 * ms["anpr_s"] / ms["anpr_reads"]) if ms["anpr_reads"] else None,
         "rate": round(ms["anpr_reads"] / run * 60, 1), "rate_label": "vehicles/min",
         "found": ms["anpr_plates"], "skipped": ms["anpr_skipped"], "queued": L.anpr_pending, "ondemand": ms["anpr_ondemand"],
         "note": (f"Fast reads use {ms['anpr_frames'] / ms['anpr_reads']:.1f} of {ms['anpr_frames_all'] / ms['anpr_reads']:.1f} saved frames per vehicle"
                  if ms["anpr_reads"] else None)},
        {"key": "helmet", "component": "detect", "model": "Helmet detector (YOLOv8, with / without helmet)", "role": "Rider helmet check on motorcycles",
         "runs_on": "GPU 1, inside the GPU worker, 640 px, on each motorcycle's rider region", "cameras": use("helmet"),
         "calls": m.get("helmet_checks", 0), "items": m.get("helmet_checks", 0), "items_label": "rider checks",
         "per_item_ms": round(1000 * m["helmet_s"] / m["helmet_checks"], 1) if m.get("helmet_checks") else None,
         "rate": round(m.get("helmet_checks", 0) / run * 60, 1), "rate_label": "checks/min",
         "note": ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in (getattr(L, "helmet_counts", None) or {}).items()) or "No motorcycle checked yet"},
        {"key": "reid", "model": "Occurra (SigLIP2 NaFlex, 512-d)", "role": "Re-ID appearance embedding", "runs_on": "GPU, ONNX helper process",
         "cameras": use("reid"), "calls": ms["embed_n"], "items": ms["embed_crops"], "items_label": "crops",
         "per_call_ms": round(1000 * ms["embed_s"] / ms["embed_n"]) if ms["embed_n"] else None,
         "rate": round(ms["embed_n"] / run * 60, 1), "rate_label": "vehicles/min", "index": len(L.vecs),
         "note": "Ranked with the road graph when searched"},
    ]
    return out


def snapshot(L=None):
    start()
    S.viewed = time.time()
    with S.lock:
        hist = list(S.hist)
    if not hist:
        return {"ready": False}
    last = hist[-1]
    comps = []
    for k, label, what in COMPONENTS:
        x = last["comps"][k]
        comps.append({"key": k, "label": label, "what": what, **{a: round(b, 1) if isinstance(b, float) else b for a, b in x.items()},
                      "cpu_hist": [round(h["comps"][k]["cpu"], 1) for h in hist],
                      "sm_hist": [round(h["comps"][k]["sm"], 1) for h in hist]})
    return {"ready": True, "t": last["t"], "interval_s": INTERVAL, "ncpu": S.ncpu, "cpu_total": last["cpu_total"],
            "cpu_hist": [h["cpu_total"] for h in hist], "mem_used_mb": round(last["mem_used_mb"]), "mem_total_mb": round(last["mem_total_mb"]),
            "gpus": last["gpus"], "gpu_hist": [[g["util"] for g in h["gpus"]] for h in hist],
            "dec_hist": [[g["dec"] for g in h["gpus"]] for h in hist], "gpu_per_process": last["gpu_proc"],
            "components": comps, "models": models(L),
            "session": {"id": L.id, "state": L.state, "cameras": len(L.cameras)} if L else None}
