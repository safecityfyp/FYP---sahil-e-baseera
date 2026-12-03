"""Live inference worker: Codex's detector + tracker and navspeed's speed estimator, on several cameras at once.

The recordings stand in for live cameras. Each camera's frames are released at the moment they would
arrive from a real camera (session clock), at 5 fps, the rate the tracker was tuned for. One GPU process
detects on whatever has arrived, so with more cameras than the GPU can keep up with, the delay between
"arrived" and "analysed" grows, and that delay is reported every second.

  detector  YOLO26m (D:/Oc16CCTV/SafeCity-Vehicle-ReID/.ModelForRun/models/yolo26m.pt), 960 px, FP16, conf 0.10
  tracker   TrackTrack, Codex's tuned preset (A1_TrackTrack_Final_20261129 configs.json, yolo26m)
  speed     navspeed speed.track_positions + per_second with each camera's calibration, same far-field gate
            as the batch (box >= min_box_h_px at 1080p, distance <= max_dist_m, n >= 3, resid < 0.5)
  decode    ffmpeg with NVDEC (no PyAV in this process: PyAV hangs with torch loaded on this PC)

Input: a JSON config path. Output: one JSON event per line on stdout, prefixed "@L ".
Run with the SafeCity venv python. Stops when stdin closes (the server ends the session).
"""
import json
import math
import os
import queue
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path
from types import SimpleNamespace

CFG = json.loads(Path(sys.argv[1]).read_text())
# first sign of life, before the heavy imports (PyTorch and CUDA take most of the start-up time)
sys.stdout.write("@L " + json.dumps({"ev": "stage", "key": "import", "text": "Starting PyTorch and CUDA"}) + "\n")
sys.stdout.flush()
os.environ["CUDA_VISIBLE_DEVICES"] = str(CFG.get("gpu", 1))
os.environ["YOLO_VERBOSE"] = "False"
os.environ.setdefault("YOLO_CONFIG_DIR", str(Path(CFG["out_dir"]) / "_yolo"))

MODEL_ROOT = Path(r"D:\Oc16CCTV\SafeCity-Vehicle-ReID\.ModelForRun")
TRACK_PACKAGE = MODEL_ROOT / "runtime" / "tracktrack_ultralytics_8_4_63"
TUNED = Path(r"D:\Oc16CCTV\SafeCity-Vehicle-ReID\Experiments\A1_TrackTrack_Final_20261129\configs.json")
NAVSPEED = Path(r"D:\Oc16CCTV\SpeedEstimation\navspeed")
FFMPEG = r"C:\Users\User\AppData\Local\Packages\Claude_pzs8sxrjxfjjc\LocalCache\Roaming\OmniVoice\media_tools\shims\ffmpeg.exe"
FPS, SIZE, MAX_BATCH = 5, 960, 16
REID_EVERY, REID_CROPS = 0.6, 0   # spread Re-ID crops: off. Measured 4 Dec: the 6 crops near the largest box rank the
                                  # test car first 97% of the time, spread crops 96% with lower scores; not worth the CPU
VEHICLES = [2, 3, 5, 7]
OUT = Path(CFG["out_dir"])
OUT.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(TRACK_PACKAGE))
import cv2  # noqa: E402
import numpy as np  # noqa: E402
import torch  # noqa: E402
import torch.nn.functional as F  # noqa: E402
import warnings  # noqa: E402
warnings.filterwarnings("ignore", message="The given NumPy array is not writable")
from ultralytics import YOLO  # noqa: E402
from ultralytics.engine.results import Boxes  # noqa: E402
from ultralytics.trackers.track_tracker import TRACKTRACK  # noqa: E402
from ultralytics.utils import YAML  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
import helmet as HM  # noqa: E402

_out_lock = threading.Lock()
PROF = {"speed": 0.0, "track": 0.0}
# cumulative per-model counters for the telemetry screen: detector batches and time, tracker time,
# speed-helper requests, replies, skips and reply latency
HELMET_Q = []          # (feed, tid, el, roi, crop) waiting for the helmet model, filled by Feed.track
MSTATS = {"det_batches": 0, "det_frames": 0, "det_s": 0.0, "track_frames": 0, "track_s": 0.0, "helmet_checks": 0, "helmet_s": 0.0,
          "speed_sent": 0, "speed_skipped": 0, "speed_replies": 0, "speed_wait_s": 0.0, "speed_tracks": 0}
CLASSES = {2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}
HELPER = Path(__file__).resolve().parent / "live_speed.py"
GO = threading.Event()


def start_helpers(n, feeds_ref):
    """Speed helper processes; each reply is routed to its camera's Feed."""
    helpers = []
    for _ in range(n):
        p = subprocess.Popen([sys.executable, "-u", str(HELPER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        p.lock = threading.Lock()
        p.busy = 0
        p.outbox = queue.Queue()
        p.sent = deque()

        def writer(p=p):            # pipe writes block while the helper is busy; never let that stall detection
            while True:
                line = p.outbox.get()
                p.stdin.write(line)
                p.stdin.flush()
        threading.Thread(target=writer, daemon=True).start()

        def pump(p=p):
            for line in p.stdout:
                rep = json.loads(line)
                p.busy -= 1
                if p.sent:
                    MSTATS["speed_wait_s"] += time.time() - p.sent.popleft()
                MSTATS["speed_replies"] += 1
                feeds_ref[rep["cam"]].apply_speeds(rep)
        threading.Thread(target=pump, daemon=True).start()
        helpers.append(p)
    return helpers


def send_speed(p, req):
    if p.busy > 3:          # helper behind: skip this second rather than queue stale work
        MSTATS["speed_skipped"] += 1
        return
    with p.lock:
        p.busy += 1
        p.sent.append(time.time())
    MSTATS["speed_sent"] += 1
    MSTATS["speed_tracks"] += len(req["tracks"])
    p.outbox.put(json.dumps(req, separators=(",", ":")) + "\n")


def emit(ev):
    line = "@L " + json.dumps(ev, separators=(",", ":"))
    with _out_lock:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()


def new_tracker():
    settings = YAML.load(TRACK_PACKAGE / "ultralytics" / "cfg" / "trackers" / "tracktrack.yaml") | \
        json.loads(TUNED.read_text())["selected"]["yolo26m"]["config"]
    t = TRACKTRACK(SimpleNamespace(**settings))
    t.reset()
    return t


class Feed:
    """One camera: an ffmpeg reader thread that releases frames at their real arrival time."""

    def __init__(self, spec, t0_wall, T0, rate, idx, helper):
        self.cam = spec["camera"]
        self.segments = spec["segments"]          # [{clip, source, s (clip start, s of day), e0, e1, width, height}]
        self.T0, self.t0_wall, self.rate = T0, t0_wall, rate
        self.q = deque()
        self.done = False
        self.error = None
        self.proc = None
        self.tracker = new_tracker()
        self.seg_i = -1
        self.hist = {}       # tid -> list of rows (frame, el, x1, y1, x2, y2, tid, conf, cls)
        self.speed = {}      # tid -> latest gated km/h
        self.seen = {}       # tid -> last el
        self.alerted = {}    # tid -> level
        self.crops = {}      # tid -> list of (el, h, jpeg bytes) within 3 s of the largest box
        self.best = {}       # tid -> (h, jpeg, el)
        self.reid = {}       # tid -> [(el, h, jpeg)]: one crop per REID_EVERY s across the whole track, for Re-ID
        self.hchecks = {}    # tid -> [head detections per checked frame] (motorcycles, helmet model)
        self.hlast = {}      # tid -> el of the last helmet check
        self.heads = {}      # tid -> (el, [global head boxes]) for drawing
        self.hbest = {}      # tid -> (strongest head conf, roi crop jpeg, roi, local heads) evidence
        # per-camera model choices from the setup page: speed on/off, plates on (every close moving vehicle
        # and speed alerts) / alerts (speed alerts only) / off; Re-ID is applied by the server
        self.models = spec.get("models") or {}
        self.plate_mode = self.models.get("plates") or ("on" if spec.get("plates") else "alerts")
        self.last_n = 0
        self.cal_full = spec.get("calibration")
        self.cal = self.cal_full if self.models.get("speed", True) else None
        self.idx = idx
        self.helper = helper
        self.secs = {}       # tid -> {second: gated km/h}
        self.seg_for_speed = None
        self.last_speed_el = -1.0
        self.processed = 0
        self.lag = 0.0
        self.frontier_T = None
        self.ready = threading.Event()   # first frame decoded; the session clock starts when every feed is ready
        threading.Thread(target=self.read, daemon=True).start()

    def helmet_result(self, tid, el, roi, crop, dets):
        """Heads found on one check of motorcycle tid (crop pixels -> frame pixels)."""
        g = [[round(d[0] + roi[0], 1), round(d[1] + roi[1], 1), round(d[2] + roi[0], 1), round(d[3] + roi[1], 1), d[4], round(d[5], 3)] for d in dets]
        self.hchecks.setdefault(tid, []).append(dets)
        self.heads[tid] = (el, g)
        strong = max((d[5] for d in dets), default=0.0)
        if strong > self.hbest.get(tid, (0.0,))[0]:
            ok, jpg = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 90])
            if ok:
                self.hbest[tid] = (strong, jpg.tobytes(), roi, [[round(x, 1) for x in d[:4]] + [d[4], round(d[5], 3)] for d in dets])

    def set_models(self, m):
        """Change this camera's models while the session runs (from the operator's Models window)."""
        self.models = {**self.models, **m}
        self.plate_mode = self.models.get("plates") or self.plate_mode
        self.cal = self.cal_full if self.models.get("speed", True) else None

    def arrival(self, T):
        return self.t0_wall + (T - self.T0) / self.rate

    def read(self):
        try:
            if self.segments[0]["s"] + self.segments[0]["e0"] - self.T0 >= 5:
                self.ready.set()             # this camera's footage starts later in the window
            for i, seg in enumerate(self.segments):
                W, H = int(seg["width"]), int(seg["height"])
                size = W * H * 3
                pre = min(3.0, seg["e0"])
                cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-hwaccel", "cuda",
                       "-ss", f"{seg['e0'] - pre:.3f}", "-i", seg["source"], "-ss", f"{pre:.3f}", "-t", f"{seg['e1'] - seg['e0']:.3f}",
                       "-an", "-sn", "-dn", "-vf", f"fps={FPS},scale={W}:{H}", "-pix_fmt", "bgr24", "-f", "rawvideo", "-"]
                # wait until this segment's first frame is due
                T_first = seg["s"] + seg["e0"]
                while not (i == 0 and not self.ready.is_set()) and time.time() < self.arrival(T_first) - 2.0:
                    time.sleep(0.2)
                self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=size * 2)
                n = 0
                while True:
                    buf = self.proc.stdout.read(size)
                    if len(buf) < size:
                        break
                    if not self.ready.is_set():
                        self.ready.set()
                        GO.wait()
                    el = seg["e0"] + n / FPS
                    T = seg["s"] + el
                    due = self.arrival(T)
                    wait = due - time.time()
                    if wait > 0:
                        time.sleep(wait)
                    img = np.frombuffer(buf, np.uint8).reshape(H, W, 3)
                    self.q.append((i, n, el, T, due, img))
                    n += 1
                    while len(self.q) > 600:     # safety: never hold more than 2 minutes of frames
                        time.sleep(0.05)
                self.proc.wait()
        except Exception as e:  # report, keep the session alive
            self.error = str(e)
        self.ready.set()
        self.done = True

    # ------------------------------------------------------------------ per-frame
    def track(self, item, det):
        seg_i, n, el, T, due, img = item
        seg = self.segments[seg_i]
        if seg_i != self.seg_i:
            if self.seg_i != -1:
                self.tracker.reset()
            self.seg_i = seg_i
        H, W = img.shape[:2]
        rows = det[np.isin(det[:, 5], VEHICLES)] if len(det) else det
        out = self.tracker.update(Boxes(np.asarray(rows, dtype=np.float32).reshape(-1, 6), (H, W))).tolist()
        boxes = []
        for x1, y1, x2, y2, tid, conf, cls, _ in out:
            tid = int(tid) + 100000 * seg_i
            self.hist.setdefault(tid, []).append((n, el, x1, y1, x2, y2, tid, conf, cls))
            self.seen[tid] = el
            h = y2 - y1
            if h * 1080 / H >= 60:      # keep vehicle crops large enough for a plate read
                px, py = 0.06 * (x2 - x1), 0.06 * h
                c = img[int(max(0, y1 - py)):int(min(H, y2 + py)), int(max(0, x1 - px)):int(min(W, x2 + px))]
                b = self.best.get(tid)
                if b is None or h >= b[0] or el <= b[2] + 3.0:   # only frames near the largest box are kept
                    ok, jpg = cv2.imencode(".jpg", c, [cv2.IMWRITE_JPEG_QUALITY, 92])
                    if ok:
                        jpg = jpg.tobytes()
                        lst = self.crops.setdefault(tid, [])
                        lst.append((el, h, jpg))
                        if b is None or h >= b[0]:
                            self.best[tid] = (h, jpg, el)
                            b = self.best[tid]
                        while lst and lst[0][0] < b[2] - 3.0:
                            lst.pop(0)
            if REID_CROPS and h * 1080 / H >= 60:      # Re-ID crops: spread across the track (different poses), not only near the largest box
                rl = self.reid.setdefault(tid, [])
                if not rl or el - rl[-1][0] >= REID_EVERY:
                    px, py = 0.06 * (x2 - x1), 0.06 * h
                    c = img[int(max(0, y1 - py)):int(min(H, y2 + py)), int(max(0, x1 - px)):int(min(W, x2 + px))]
                    ok, jpg = cv2.imencode(".jpg", c, [cv2.IMWRITE_JPEG_QUALITY, 90])
                    if ok:
                        rl.append((el, h, jpg.tobytes()))
                        if len(rl) > 40:          # long stays (parked cars): thin to every other crop
                            del rl[::2]
            if (int(cls) == 3 and self.models.get("helmet", True) and h * 1080 / H >= HM.MIN_BOX_H
                    and el - self.hlast.get(tid, -9) >= HM.SAMPLE_S and len(self.hchecks.get(tid, [])) < HM.MAX_CHECKS):
                self.hlast[tid] = el
                roi = HM.rider_roi((x1, y1, x2, y2), W, H)
                if roi[2] - roi[0] >= 16 and roi[3] - roi[1] >= 16:
                    HELMET_Q.append((self, tid, el, roi, np.ascontiguousarray(img[roi[1]:roi[3], roi[0]:roi[2]]), (x1, y1, x2, y2)))
            boxes.append([tid, int(cls), round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1), self.speed.get(tid)])
        self.processed += 1
        self.last_n = len(boxes)
        self.lag = max(0.0, time.time() - due)
        self.frontier_T = T
        heads = [hd for t, (hel, hs) in self.heads.items() if el - hel <= 0.8 for hd in hs]
        emit({"ev": "frame", "cam": self.cam, "clip": seg["clip"], "el": round(el, 3), "T": round(T, 3), "w": W, "h": H,
              "lag": round(self.lag, 2), "boxes": boxes, **({"heads": heads} if heads else {})})
        if el - self.last_speed_el >= 1.0:
            self.last_speed_el = el
            t = time.perf_counter()
            self.update_speeds(el, seg, H)
            PROF["speed"] += time.perf_counter() - t
        self.expire(el)

    # ------------------------------------------------------------------ speed, alerts
    def update_speeds(self, el, seg, H_img):
        """Send the moving tracks' recent rows to a speed helper; the reply lands in apply_speeds."""
        if not self.cal or self.helper is None:
            return
        tracks = {}
        for tid, rows in self.hist.items():
            if self.seen.get(tid, -9) < el - 0.5 or len(rows) < 6:
                continue
            r = rows[-30:]                                   # last 6 s
            if r[-1][1] - r[0][1] < 1.2:
                continue
            # parked or queued vehicles: box centre moved less than a fifth of its width in the window
            cx0, cx1 = (r[0][2] + r[0][4]) / 2, (r[-1][2] + r[-1][4]) / 2
            cy0, cy1 = (r[0][3] + r[0][5]) / 2, (r[-1][3] + r[-1][5]) / 2
            if math.hypot(cx1 - cx0, cy1 - cy0) < 0.2 * (r[-1][4] - r[-1][2]):
                continue
            tracks[tid] = r
        if tracks:
            self.seg_for_speed = seg
            send_speed(self.helper, {"cam": self.idx, "el": el, "params": self.cal["params"], "W": seg["width"], "H": seg["height"],
                                     "gate": CFG["settings"], "tracks": tracks})

    def apply_speeds(self, reply):
        st = CFG["settings"]
        seg = self.seg_for_speed
        for tid, good in reply["speeds"].items():
            tid = int(tid)
            secs = self.secs.setdefault(tid, {})
            for s, v in good:
                secs[s] = v
            self.speed[tid] = good[-1][1]
            vals = list(secs.values())
            over = sum(v > st["speed_limit_kmh"] for v in vals)
            fine = sum(v > st["fine_above_kmh"] for v in vals)
            level = 2 if fine >= st["min_seconds_over"] else 1 if over >= st["min_seconds_over"] else 0
            if level > self.alerted.get(tid, 0):
                self.alerted[tid] = level
                img = self.save_crop(tid, seg)
                h = self.hist.get(tid)
                cls = int(h[-1][8]) if h else 2
                emit({"ev": "alert", "cam": self.cam, "clip": seg["clip"], "track": tid, "level": level,
                      "kmh": round(max(vals), 1), "seconds_over": int(fine if level == 2 else over), "el": round(reply["el"], 2),
                      "T": round(seg["s"] + reply["el"], 2), "crop": img, "cls": CLASSES.get(cls, "vehicle"),
                      "speeds": sorted(secs.items())})

    def save_crop(self, tid, seg):
        b = self.best.get(tid)
        if not b:
            return None
        p = OUT / self.cam / f"{tid}.jpg"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b[1])
        return str(p)

    def expire(self, el, force=False):
        """Tracks unseen for 4 s (or all, at the end): summarise, save evidence, drop from memory."""
        for tid in [t for t, last in list(self.seen.items()) if force or last < el - 4.0]:
            try:
                self.finish(tid)
            except Exception as e:  # never lose the session over one track
                emit({"ev": "warn", "cam": self.cam, "track": tid, "error": str(e)})
            for m in (self.hist, self.speed, self.seen, self.crops, self.best, self.secs, self.reid, self.hchecks, self.hlast, self.heads, self.hbest):
                m.pop(tid, None)

    def finish(self, tid):
        rows = self.hist.get(tid) or []
        if len(rows) < 5:                    # under a second: tracker noise
            return
        seg = self.segments[tid // 100000]
        a = np.array([r[1:6] for r in rows], dtype=np.float64)
        H = float(seg["height"])
        hmax = float(((a[:, 4] - a[:, 2]) * 1080.0 / H).max())
        cls = CLASSES.get(int(np.bincount(np.array([int(r[8]) for r in rows])).argmax()), "vehicle")
        cx, cy = (a[:, 1] + a[:, 3]) / 2, (a[:, 2] + a[:, 4]) / 2
        moved = bool(math.hypot(cx[-1] - cx[0], cy[-1] - cy[0]) > 0.5 * float((a[:, 3] - a[:, 1]).mean()))
        secs = sorted(self.secs.get(tid, {}).items())
        level = self.alerted.get(tid, 0)
        d = OUT / self.cam / str(tid)
        d.mkdir(parents=True, exist_ok=True)
        crops = self.crops.get(tid, [])
        top = sorted(crops, key=lambda c: -c[1])[:6]
        names = []
        for k, (cel, h, jpg) in enumerate(top):
            (d / f"crop_{k}.jpg").write_bytes(jpg)
            names.append(f"crop_{k}.jpg")
        rl = self.reid.get(tid, [])
        if len(rl) > REID_CROPS:                 # evenly spaced in time, the larger half of the crops preferred
            big = sorted(rl, key=lambda c: -c[1])[:max(REID_CROPS, len(rl) // 2)]
            big.sort(key=lambda c: c[0])
            rl = [big[round(i * (len(big) - 1) / (REID_CROPS - 1))] for i in range(REID_CROPS)]
        rnames = []
        for k, (cel, h, jpg) in enumerate(rl):
            (d / f"reid_{k}.jpg").write_bytes(jpg)
            rnames.append(f"reid_{k}.jpg")
        helmet = None
        if tid in self.hchecks:
            helmet = HM.verdict(self.hchecks[tid])
            b = self.hbest.get(tid)
            if b:
                (d / "helmet.jpg").write_bytes(b[1])
                helmet["evidence"] = {"roi": list(b[2]), "heads": b[3], "jpg": str(d / "helmet.jpg")}
        bare = bool(helmet and helmet["state"] == "no_helmet")
        anpr = bool(crops) and self.plate_mode != "off" and (level > 0 or bare or (self.plate_mode == "on" and moved and hmax >= 160))
        if anpr:
            ad = d / "anpr"
            ad.mkdir(exist_ok=True)
            man = []
            for k, (cel, h, jpg) in enumerate(crops):
                (ad / f"{k:05d}.jpg").write_bytes(jpg)
                man.append({"file": f"{k:05d}.jpg", "t": round(cel, 3), "ox": 0, "oy": 0})
            (ad / "manifest.json").write_text(json.dumps({"camera": self.cam, "clip": seg["clip"], "track": tid, "frames": man}))
        if level:
            self.save_crop(tid, seg)
        (d / "track.json").write_text(json.dumps({"boxes": [[round(r[1], 3), round(r[2], 1), round(r[3], 1), round(r[4], 1), round(r[5], 1)] for r in rows],
                                                  "w": seg["width"], "h": seg["height"]}, separators=(",", ":")))
        emit({"ev": "track", "cam": self.cam, "clip": seg["clip"], "s": seg["s"], "track": tid, "cls": cls,
              "first": round(rows[0][1], 3), "last": round(rows[-1][1], 3), "n": len(rows), "hmax": round(hmax, 1), "moved": moved,
              "secs": [[int(k), v] for k, v in secs], "level": level, "dir": str(d), "crops": names, "reid_crops": rnames, "anpr": anpr,
              "helmet": helmet})


BUCKETS = (2, 4, 8, 16)
CANVAS = (544, 960)


def canvas_for(cameras):
    hs, ws = [], []
    for c in cameras:
        for g in c["segments"]:
            s = SIZE / max(g["width"], g["height"])
            hs.append(round(g["height"] * s)); ws.append(round(g["width"] * s))
    return math.ceil(max(hs) / 32) * 32, math.ceil(max(ws) / 32) * 32


def to_tensor(imgs):
    """Resize on the GPU (the CPU is busy with other batches): long side to 960, top-left on a grey canvas
    whose sides are multiples of 32, RGB, FP16, 0-1. Returns the batch and each frame's scale."""
    parts, scales = [], []
    for img in imgs:
        H, W = img.shape[:2]
        s = SIZE / max(H, W)
        t = torch.from_numpy(img).to("cuda", non_blocking=True).permute(2, 0, 1)[[2, 1, 0]].unsqueeze(0).half().div_(255)
        parts.append(F.interpolate(t, size=(round(H * s), round(W * s)), mode="bilinear", align_corners=False))
        scales.append(s)
    # fixed canvas and batch-size buckets: a new tensor shape makes CUDA load and pick kernels again,
    # which stalls detection for seconds; every shape a session uses is warmed before the clock starts
    hc, wc = CANVAS
    n = next(b for b in BUCKETS if b >= len(parts))
    out = torch.full((n, 3, hc, wc), 114 / 255, dtype=torch.half, device="cuda")
    for i, p in enumerate(parts):
        out[i, :, :p.shape[2], :p.shape[3]] = p[0]
    return out, scales


def main():
    gpu = torch.cuda.get_device_properties(0)
    gpu_info = {"gpu": gpu.name, "sms": gpu.multi_processor_count, "vram_mb": int(gpu.total_memory / 2 ** 20)}
    emit({"ev": "stage", "key": "load", "text": "Loading YOLO26m onto the GPU", **gpu_info})
    model = YOLO(str(MODEL_ROOT / "models" / "yolo26m.pt"))
    blank = np.zeros((1080, 1920, 3), np.uint8)
    global CANVAS
    CANVAS = canvas_for(CFG["cameras"])
    steps = [n for n in BUCKETS for _ in range(2)]
    for k, n in enumerate(steps):           # warm every shape this session will use
        emit({"ev": "stage", "key": "warm", "i": k, "n": len(steps), "batch": n, "text": f"Warming up the GPU (batch of {n} frames)",
              "mem_mb": int(torch.cuda.memory_reserved(0) / 2 ** 20), **gpu_info})
        model.predict(to_tensor([blank] * n)[0], device=0, half=True, imgsz=SIZE, conf=0.10, classes=VEHICLES, verbose=False)
        torch.cuda.synchronize()
    hmodel = HM.load(0)                    # helmet model (motorcycle riders), on the same GPU
    for n in (1, 4):
        HM.detect(hmodel, [np.zeros((320, 240, 3), np.uint8)] * n, device=0)
    emit({"ev": "stage", "key": "warm", "i": len(steps), "n": len(steps), "text": "GPU warmed up", "mem_mb": int(torch.cuda.memory_reserved(0) / 2 ** 20), **gpu_info})
    rate = float(CFG.get("rate", 1.0))
    T0 = float(CFG["T0"])
    feeds = []
    helpers = start_helpers(max(1, min(6, math.ceil(len(CFG["cameras"]) / 2))), feeds)
    for i, c in enumerate(CFG["cameras"]):
        feeds.append(Feed(c, None, T0, rate, i, helpers[i % len(helpers)]))
    t_wait = time.time()
    last = -1
    while not all(f.ready.is_set() for f in feeds) and time.time() - t_wait < 45:
        n = sum(f.ready.is_set() for f in feeds)
        if n != last:
            emit({"ev": "stage", "key": "connect", "i": n, "n": len(feeds), "ready": [f.cam for f in feeds if f.ready.is_set()],
                  "text": f"Connecting to cameras ({n} of {len(feeds)} ready)"})
            last = n
        time.sleep(0.05)
    t0_wall = time.time() + 0.3
    for f in feeds:
        f.t0_wall = t0_wall
    GO.set()
    emit({"ev": "started", "cameras": [f.cam for f in feeds], "T0": T0, "rate": rate, "t0_wall": t0_wall,
          "gpu": torch.cuda.get_device_name(0)})

    # control lines from the server on stdin (model changes); stop when the server closes it
    stop = threading.Event()

    def control():
        for line in sys.stdin:
            try:
                c = json.loads(line)
            except ValueError:
                continue
            if c.get("cmd") == "models":
                f = next((f for f in feeds if f.cam == c.get("cam")), None)
                if f:
                    f.set_models(c.get("models") or {})
                    emit({"ev": "models", "cam": f.cam, "models": f.models})
        stop.set()
    threading.Thread(target=control, daemon=True).start()

    done_frames, gpu_s, last_stat = 0, 0.0, time.time()
    win = deque()
    while not stop.is_set():
        batch = []
        # oldest arrived frames first, round-robin across cameras so no camera starves; frames of one
        # camera stay in order because the tracker sees them in batch order
        while len(batch) < MAX_BATCH:
            ready = [f for f in feeds if f.q]
            if not ready:
                break
            for f in sorted(ready, key=lambda f: f.q[0][4]):
                if len(batch) < MAX_BATCH and f.q:
                    batch.append((f, f.q.popleft()))
        if not batch:
            if all(f.done and not f.q for f in feeds):
                break
            time.sleep(0.01)
        else:
            t = time.perf_counter()
            tensor, scales = to_tensor([it[5] for _, it in batch])
            res = model.predict(tensor, device=0, half=True, imgsz=SIZE, conf=0.10, classes=VEHICLES, verbose=False)
            dt = time.perf_counter() - t
            gpu_s += dt
            MSTATS["det_batches"] += 1
            MSTATS["det_frames"] += len(batch)
            MSTATS["det_s"] += dt
            t = time.perf_counter()
            for (f, it), r, sc in zip(batch, res, scales):
                d = r.boxes.data.float().cpu().numpy()
                d[:, :4] /= sc                     # canvas pixels -> native frame pixels
                f.track(it, d)
            dt = time.perf_counter() - t
            PROF["track"] += dt
            MSTATS["track_s"] += dt
            MSTATS["track_frames"] += len(batch)
            if HELMET_Q:                       # riders of the motorcycles seen in this batch
                q, HELMET_Q[:] = HELMET_Q[:32], HELMET_Q[32:]
                t = time.perf_counter()
                for (f, tid, hel, roi, crop, box), dets in zip(q, HM.detect(hmodel, [x[4] for x in q], device=0)):
                    f.helmet_result(tid, hel, roi, crop, HM.on_rider(dets, roi, box))
                dt = time.perf_counter() - t
                gpu_s += dt
                MSTATS["helmet_checks"] += len(q)
                MSTATS["helmet_s"] += dt
            done_frames += len(batch)
            win.extend([time.time()] * len(batch))
        now = time.time()
        if now - last_stat >= 1.0:
            while win and win[0] < now - 5:
                win.popleft()
            emit({"ev": "stats", "wall": round(now, 2), "T": round(T0 + (now - t0_wall) * rate, 2),
                  "fps": round(len(win) / 5.0, 1), "demand_fps": FPS * rate * sum(not (f.done and not f.q) for f in feeds),
                  "gpu_busy": round(min(1.0, gpu_s / (now - last_stat)), 2), "prof": {k: round(v, 2) for k, v in PROF.items()}, "processed": done_frames,
                  "models": {k: round(v, 3) if isinstance(v, float) else v for k, v in MSTATS.items()},
                  "gpu_mem_mb": int(torch.cuda.memory_reserved(0) / 2 ** 20),
                  "cams": {f.cam: {"n": f.last_n, "lag": round(f.lag if f.q or not f.done else 0, 2), "queued": len(f.q), "done": f.done and not f.q,
                                   "T": f.frontier_T, "error": f.error} for f in feeds}})
            gpu_s, last_stat = 0.0, now
            PROF.update(speed=0.0, track=0.0)
    for f in feeds:
        if f.proc and f.proc.poll() is None:
            f.proc.kill()
        f.expire(math.inf, force=True)      # summarise every vehicle still in view
    for h in helpers:
        h.kill()
    emit({"ev": "ended", "processed": done_frames})


if __name__ == "__main__":
    main()
