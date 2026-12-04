"""Live mode: online processing of chosen camera feeds, and the live side of every API.

One session at a time. The GPU worker (app/live/live_worker.py) is a separate process because it imports
torch, which this server must not. The worker streams events; this module keeps:
  - the boxes of every analysed frame per camera (for the wall and the evidence player),
  - a summary of every vehicle once it leaves the view (class, times, gated speeds, crops, box track),
  - speed alerts, plate reads (ANPR runtime, CPU queue) and Re-ID vectors (Occurra helper, GPU),
and answers /api/boxes, /api/track, /api/violations, /api/stats, /api/plates, /api/watchlist, /api/search/track
and /api/status in live mode (the server routes requests carrying live=1 here) in the same shapes as demo mode.
The browser long-polls /api/live/poll?since=<seq>.
"""
import base64
import json
import queue
import re
import subprocess
import sys
import threading
import time
from collections import Counter, deque
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

import anpr_bridge
import reid_graph

APP = Path(r"D:\Oc16CCTV\SafeCity-App")
WORKER = APP / "app" / "live" / "live_worker.py"
EMBED = APP / "app" / "live" / "live_embed.py"
RUNS = APP / "app" / "data" / "live"
CAPACITY = APP / "app" / "data" / "live_capacity.json"
LAST_SETUP = APP / "app" / "data" / "live_last_setup.json"   # the last session's setup, to start it again after a restart
NAVSPEED_CONFIGS = Path(r"D:\Oc16CCTV\SpeedEstimation\configs")
EXTRA_CALIB = {"C4-D03": APP / "data" / "v1" / "cases" / "S51_calibration" / "camera.json"}
FPS = 5
DEFAULT_CAPACITY = {"fps_per_gpu": 60.0, "basis": "estimate before the first measured session"}
PLATE_GATES = {"A4-CH2"}                     # main gate, plus every "High ANPR" camera
ANPR_WORKERS = 2
ROUTINE_BACKLOG = 30
RANK_HIGH = 0.0                              # hub-corrected (CSLS) score for "a clear match at that camera": the test car ranks 1st of 551, 80% of its cameras right (4 Dec)
LINK_MIN = 0.80                              # live links flashed on the map: every live check at 0.80 and up was right (4 Dec)
LIVE_FLOOR = 0.65                            # trail floor for the live index: 77% of stops right, 80% of the test car's sightings found
                                             # (4 Dec, 10 cameras; the demo index's 0.72 finds only 72%)                         # routine gate reads beyond this wait are skipped; speed alerts always queue
H = {}                                       # from server.py: norm_cam, calibration_of, file_url, settings, reviews, watchlist, edit_le1, road, site_of


def init(**hooks):
    H.update(hooks)


def short(cam):
    return re.sub(r"-(D|CH)0*(\d+)$", lambda m: f"-{m.group(1)}{m.group(2)}", cam)


def sod(dt: datetime):
    return dt.hour * 3600 + dt.minute * 60 + dt.second + dt.microsecond / 1e6


def iso(s_of_day):
    return (datetime(2026, 10, 9) + timedelta(seconds=s_of_day)).isoformat(timespec="seconds")


def load_calibration(cam):
    """Same order as the speed batch: Codex S51 calibration, app calibrations, navspeed configs."""
    p = EXTRA_CALIB.get(cam)
    if not (p and p.exists()):
        p = APP / "app" / "data" / "calib" / cam / "camera.json"
    if p.exists():
        c = json.loads(p.read_text())
        st = c["status"]
        if p.is_relative_to(APP / "app" / "data" / "calib") and st.startswith("ok"):
            st = "ok_not_gps_checked"
        return {"params": c["params"], "status": st}
    p = NAVSPEED_CONFIGS / f"{short(cam)}.json"
    if not p.exists():
        return None
    c = json.loads(p.read_text())
    return {"params": c["camera_model"], "status": c.get("calibration_status")}


def plate_camera(D, cam):
    """Cameras that see plates well enough to read every passing vehicle: the main gate and the survey's "High ANPR" sites."""
    return cam in PLATE_GATES or "High" in str(D.cam[cam].get("anpr") or "")


def capacity():
    if CAPACITY.exists():
        return json.loads(CAPACITY.read_text())
    return dict(DEFAULT_CAPACITY)


def peak2(secs):
    v = sorted((x[1] for x in secs), reverse=True)
    return v[1] if len(v) >= 2 else None


class PlateReader:
    """app/anpr/worker.py --serve: plate detector and OCR stay loaded between vehicles."""

    def __init__(self):
        self.proc = None

    def read(self, d, out, tid, fast=True):
        if self.proc is None or self.proc.poll() is not None:
            self.proc = subprocess.Popen([str(anpr_bridge.VENV_PY), "-u", str(anpr_bridge.WORKER), "--serve"], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
            self._answer()
        self.proc.stdin.write(json.dumps({"dir": str(d), "out": str(out), "track": tid, "fast": fast}) + "\n")
        self.proc.stdin.flush()
        return self._answer()

    def _answer(self):
        while True:
            line = self.proc.stdout.readline()
            if not line:
                self.proc = None
                raise RuntimeError("ANPR worker exited")
            if line.startswith("@A "):
                return json.loads(line[3:])

    def close(self):
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
        self.proc = None


class Session:
    def __init__(self, D, cams, T0, dur, rate, settings, models=None):
        self.D = D
        self.id = time.strftime("%Y%m%d_%H%M%S")
        self.dir = RUNS / self.id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.T0, self.dur, self.rate = T0, dur, rate
        self.started_at = datetime.now().isoformat(timespec="seconds")
        self.started_ts = time.time()
        self.stages = {}                     # start-up progress by key (import, load, warm, connect), for the warm-up screen
        self.ready_after = None
        self.lock = threading.Condition()
        self.data_lock = threading.Lock()
        self.seq = 0
        self.events = deque(maxlen=6000)     # (seq, event) for polling
        self.alerts = {}                     # "cam|tid" -> alert
        self.tracks = {}                     # (cam, tid) -> vehicle summary
        self.frames = {}                     # cam -> deque of (clip, el, boxes)
        self.vecs, self.vec_keys = [], []
        self.watch_hits = []
        self.stats = None
        self.stage = "Starting the analysis worker"
        self.state = "starting"
        self.error = None
        self.saturated = []                  # analysed fps in seconds when analysis was behind: what the PC sustains
        self.anpr_q = queue.PriorityQueue()   # (priority, order, cam, tid): speed alerts before routine gate reads
        self.anpr_order = 0
        self.anpr_pending = 0
        self.anpr_done = 0
        self.links = 0                       # strong Re-ID links announced to the map
        self.helmet = {}                     # "cam|tid" -> no-helmet case (motorcycle rider without a helmet)
        self.helmet_counts = Counter()       # verdicts: no_helmet, helmet, unclear, no_head
        # per-model counters for the telemetry screen (the worker reports detector, tracker and speed itself)
        self.mstats = {"anpr_reads": 0, "anpr_s": 0.0, "anpr_frames": 0, "anpr_frames_all": 0, "anpr_plates": 0, "anpr_skipped": 0,
                       "anpr_ondemand": 0, "embed_n": 0, "embed_s": 0.0, "embed_crops": 0}
        specs, skipped = [], []
        for cam in cams:
            segs = []
            for k in D.cam[cam].get("clips", []):
                start, basis, _ = D.clip_start(cam, k["clip_stem"])
                s = sod(start)
                length = k.get("last_elapsed_s") or k.get("duration_header_s") or 0
                e0, e1 = max(0.0, T0 - s), min(length, T0 + dur - s)
                if e1 - e0 >= 2:
                    segs.append({"clip": k["clip_stem"], "source": k["source"], "s": s, "e0": round(e0, 3), "e1": round(e1, 3),
                                 "width": k["width"], "height": k["height"], "basis": basis})
            if segs:
                plates = plate_camera(D, cam)
                cal = load_calibration(cam)
                m = (models or {}).get(cam) or {}
                mod = {"speed": bool(cal) and m.get("speed", True) is not False,
                       "plates": m.get("plates") if m.get("plates") in ("on", "alerts", "off") else ("on" if plates else "alerts"),
                       "reid": m.get("reid", True) is not False, "helmet": m.get("helmet", True) is not False}
                specs.append({"camera": cam, "segments": sorted(segs, key=lambda g: g["s"] + g["e0"]), "calibration": cal,
                              "plates": plates, "models": mod})
            else:
                skipped.append(cam)
        self.specs = {s["camera"]: s for s in specs}
        self.cameras = [s["camera"] for s in specs]
        self.skipped = skipped
        self.calibration = {s["camera"]: (s["calibration"] or {}).get("status") for s in specs}
        for c in self.cameras:
            self.frames[c] = deque(maxlen=int(FPS * (dur + 60)))
        cfg = {"gpu": 1, "T0": T0, "rate": rate, "settings": settings, "out_dir": str(self.dir), "cameras": specs}
        (self.dir / "config.json").write_text(json.dumps(cfg, indent=1))
        self.proc = subprocess.Popen([sys.executable, "-u", str(WORKER), str(self.dir / "config.json")], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=open(self.dir / "worker.log", "w"), text=True, bufsize=1)
        threading.Thread(target=self.pump, daemon=True).start()
        for _ in range(ANPR_WORKERS):
            threading.Thread(target=self.anpr_loop, daemon=True).start()
        self.embed_q = queue.Queue()
        threading.Thread(target=self.embed_loop, daemon=True).start()

    # ------------------------------------------------------------------ events
    def push(self, ev):
        with self.lock:
            self.seq += 1
            self.events.append((self.seq, ev))
            self.lock.notify_all()

    def seg(self, cam, clip):
        return next((g for g in self.specs[cam]["segments"] if g["clip"] == clip), None)

    def pump(self):
        log = open(self.dir / "events.jsonl", "w")
        for line in self.proc.stdout:
            if not line.startswith("@L "):
                continue
            ev = json.loads(line[3:])
            k = ev["ev"]
            if k != "frame":
                log.write(line[3:])
                log.flush()
            if k == "frame":
                self.frames[ev["cam"]].append((ev["clip"], ev["el"], ev["boxes"], ev["w"], ev["h"]))
            elif k == "stage":
                self.stage = ev["text"]
                ev["t"] = round(time.time() - self.started_ts, 1)
                self.stages[ev.get("key", "other")] = ev
            elif k == "started":
                self.state = "running"
                self.stage = None
                self.ready_after = round(time.time() - self.started_ts, 1)
                ev["ready_after"] = self.ready_after
            elif k == "stats":
                self.stats = ev
                lags = [c["lag"] for c in ev["cams"].values() if not c["done"]]
                if lags and max(lags) > 3 and ev["fps"] < ev["demand_fps"] and ev["fps"] > 0:
                    self.saturated.append(ev["fps"])
            elif k == "alert":
                ev = self.on_alert(ev)
            elif k == "track":
                ev = self.on_track(ev)
            elif k == "ended":
                self.state = "ended"
            if ev is not None:
                self.push(ev)
        self.proc.wait()
        if self.state != "ended":
            self.state = "stopped" if self.state == "stopping" else "failed"
            if self.state == "failed":
                self.error = (self.dir / "worker.log").read_text(errors="replace")[-1500:]
        self.save_capacity()
        self.push({"ev": "state", "state": self.state, "error": self.error})

    def on_alert(self, ev):
        key = f"{ev['cam']}|{ev['track']}"
        with self.data_lock:
            a = self.alerts.setdefault(key, {})
            a.update(ev)
            a["id"] = key
            a["crop_url"] = H["file_url"](ev["crop"]) if ev.get("crop") else a.get("crop_url")
            a["calibration"] = self.calibration.get(ev["cam"])
        return {"ev": "alert", **a}

    def on_track(self, ev):
        cam, tid = ev["cam"], ev["track"]
        ev["crop_urls"] = [H["file_url"](str(Path(ev["dir"]) / n)) for n in ev["crops"]]
        with self.data_lock:
            self.tracks[(cam, tid)] = ev
        a = self.alerts.get(f"{cam}|{tid}")
        if a:
            a["finished"] = True
            a["secs"] = ev["secs"]
            # the alert fired on provisional speeds while the vehicle was in view; once it has left, the same rule as
            # the Violations tab decides whether it is a violation, so map and wall counts match the case list
            s = H["settings"]()
            a["violation"] = sum(1 for x in ev["secs"] if x[1] > s["fine_above_kmh"]) >= s["min_seconds_over"]
            self.push({"ev": "alert", **a})
        hv = ev.get("helmet")
        bare = bool(hv and hv["state"] == "no_helmet")
        if hv:
            self.helmet_counts[hv["state"]] += 1
        if bare:
            ev_ = hv.get("evidence") or {}
            hc = {"cam": cam, "track": tid, "clip": ev["clip"], "T": ev["s"] + ev["first"], "conf": hv["conf"],
                  "frames_without": hv["frames_without"], "checked": hv["checked"], "with_head": hv["with_head"],
                  "crop": H["file_url"](ev_["jpg"]) if ev_.get("jpg") else (ev["crop_urls"][0] if ev["crop_urls"] else None),
                  "heads": ev_.get("heads"), "id": f"{cam}|{tid}"}
            with self.data_lock:
                self.helmet[hc["id"]] = hc
            self.push({"ev": "helmet", **hc})
        if ev["anpr"] and anpr_bridge.status()["available"]:
            if ev["level"] or bare or self.anpr_q.qsize() < ROUTINE_BACKLOG:
                ev["plate_status"] = "queued"
                if a:
                    a["plate_status"] = "queued"
                self.anpr_pending += 1
                self.anpr_order += 1
                self.anpr_q.put((0 if ev["level"] or bare else 1, self.anpr_order, cam, tid))
            else:
                ev["plate_status"] = "skipped: plate reader busy"
                self.mstats["anpr_skipped"] += 1
        if ev["crops"] and self.specs[cam]["models"]["reid"]:
            self.embed_q.put((cam, tid))
        return {"ev": "track", "cam": cam, "track": tid, "cls": ev["cls"], "T": ev["s"] + ev["first"], "moved": ev["moved"],
                "level": ev["level"], "crop": ev["crop_urls"][0] if ev["crop_urls"] else None}

    # ------------------------------------------------------------------ plates (CPU) and Re-ID (GPU helper)
    def anpr_loop(self):
        """One persistent ANPR worker per thread: the models load once, not once per vehicle."""
        reader = PlateReader()
        while True:
            _, _, cam, tid = self.anpr_q.get()
            t = self.tracks.get((cam, tid))
            try:
                self.read_plate(cam, tid, t, reader)
            except Exception as e:  # keep the queue alive
                t["plate_status"] = f"failed: {e}"
            self.anpr_pending -= 1
            self.anpr_done += 1
            if self.state in ("ended", "stopped", "failed") and self.anpr_q.empty():
                reader.close()

    def read_plate(self, cam, tid, t, reader=None):
        d = Path(t["dir"]) / "anpr"
        if not (d / "manifest.json").exists():          # on request for a vehicle without plate crops: use its best crops
            d.mkdir(exist_ok=True)
            man = [{"file": f"../{n}", "t": 0, "ox": 0, "oy": 0} for n in t["crops"]]
            (d / "manifest.json").write_text(json.dumps({"camera": cam, "clip": t["clip"], "track": tid, "frames": man}))
        a = self.alerts.get(f"{cam}|{tid}")
        t["plate_status"] = "reading"
        if a:
            a["plate_status"] = "reading"
            self.push({"ev": "alert", **a})
        out = Path(t["dir"]) / "anpr_out"
        out.mkdir(exist_ok=True)
        t0 = time.time()
        if reader is not None:                           # live queue: fast read, largest crops first
            reader.read(d, out, tid)
        else:                                            # on request from the evidence view: every frame
            subprocess.run([str(anpr_bridge.VENV_PY), str(anpr_bridge.WORKER), "--dir", str(d), "--out", str(out), "--track", str(tid)],
                           capture_output=True, text=True, timeout=900)
            self.mstats["anpr_ondemand"] += 1
        res = json.loads((out / f"{tid}.json").read_text())
        m = self.mstats
        m["anpr_reads"] += 1
        m["anpr_s"] += time.time() - t0
        m["anpr_frames"] += res.get("frames_used") or res.get("n_frames") or 0
        m["anpr_frames_all"] += res.get("n_frames") or 0
        m["anpr_plates"] += bool(res.get("plate_text"))
        t["plate"] = res
        t["plate_status"] = res.get("status")
        if a:
            a["plate"] = res.get("plate_text")
            a["plate_status"] = res.get("status")
            self.push({"ev": "alert", **a})
        p = res.get("plate_text")
        if p:
            for w in H["watchlist"]():
                if H["edit_le1"](w["plate"], p):
                    hit = {"ev": "watch", "plate": p, "listed": w["plate"], "note": w.get("note"), "cam": cam, "track": tid,
                           "T": t["s"] + t["first"], "crop": t["crop_urls"][0] if t["crop_urls"] else None}
                    self.watch_hits.append(hit)
                    self.push(hit)
            self.push({"ev": "plate", "cam": cam, "track": tid, "plate": p})
        return res

    def embed_loop(self):
        proc = None
        while True:
            cam, tid = self.embed_q.get()
            t = self.tracks.get((cam, tid))
            try:
                if proc is None or proc.poll() is not None:
                    proc = subprocess.Popen([sys.executable, "-u", str(EMBED)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=subprocess.DEVNULL, text=True, bufsize=1)
                    self._embed_read(proc)                     # ready line
                t0 = time.time()
                proc.stdin.write(json.dumps({"key": f"{cam}|{tid}", "crops": [str(Path(t["dir"]) / n) for n in t["crops"]]}) + "\n")
                proc.stdin.flush()
                r = self._embed_read(proc)
                self.mstats["embed_n"] += 1
                self.mstats["embed_s"] += time.time() - t0
                self.mstats["embed_crops"] += len(t["crops"])
                if "vec" in r:
                    v = np.frombuffer(base64.b64decode(r["vec"]), np.float32)
                    self.link(cam, tid, v)
                    with self.data_lock:
                        self.vecs.append(v)
                        self.vec_keys.append((cam, tid))
            except Exception:
                proc = None
            if self.state in ("ended", "stopped", "failed") and self.embed_q.empty() and proc:
                proc.kill()
                proc = None

    def link(self, cam, tid, v):
        """A strong Re-ID match of a newly indexed vehicle to an earlier sighting at another camera: announced so the
        map can flash the road between them. Same rules as trails (road graph, ambiguity margin), score >= LINK_MIN."""
        with self.data_lock:
            keys = list(self.vec_keys)
            V = np.stack(self.vecs) if self.vecs else None
        if V is None:
            return
        q = self.sighting(cam, tid)
        sims = V @ v
        cands = [self.sighting(c, t, sims[i]) for i, (c, t) in enumerate(keys)
                 if c != cam and 0 < q["t0"] - (self.tracks[(c, t)]["s"] + self.tracks[(c, t)]["first"]) <= 900]
        scored = reid_graph.score(H["road"], q, cands, per_camera=1, margin=reid_graph.MARGIN)
        if not scored:
            return
        b = max(scored, key=lambda c: c["adj"])
        if b["adj"] >= LINK_MIN:
            self.links += 1
            self.push({"ev": "link", "score": b["adj"], "from": {k: b[k] for k in ("camera", "site", "track_id", "t0")},
                       "to": {k: q[k] for k in ("camera", "site", "track_id", "t0")}})

    @staticmethod
    def _embed_read(proc):
        while True:
            line = proc.stdout.readline()
            if not line:
                raise RuntimeError("embedding helper exited")
            if line.startswith("@E "):
                return json.loads(line[3:])

    # ------------------------------------------------------------------ lifecycle
    def save_capacity(self):
        """Remember what this GPU sustained when it was saturated, for the next session's load estimate."""
        if len(self.saturated) < 20:          # needs at least 20 s of running flat out
            return
        v = sorted(self.saturated)[len(self.saturated) // 2]
        CAPACITY.write_text(json.dumps({"fps_per_gpu": round(v, 1), "basis": f"measured {time.strftime('%d %b %H:%M')} with {len(self.cameras)} cameras",
                                        "measured_at": time.strftime("%Y-%m-%d %H:%M")}))

    def stop(self):
        self.state = "stopping"
        try:
            self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=20)          # the worker summarises the vehicles still in view before it exits
        except subprocess.TimeoutExpired:
            self.proc.kill()

    def set_models(self, cam, m):
        """Operator change of one camera's models during the session. Re-ID is applied here, speed and plates
        by the worker (told over its stdin)."""
        if cam not in self.specs:
            return {"error": "This camera is not in the live session."}, 404
        cur = self.specs[cam]["models"]
        new = {"speed": bool(m.get("speed", cur["speed"])) and bool(self.specs[cam]["calibration"]),
               "plates": m.get("plates") if m.get("plates") in ("on", "alerts", "off") else cur["plates"],
               "reid": bool(m.get("reid", cur["reid"])), "helmet": bool(m.get("helmet", cur.get("helmet", True)))}
        self.specs[cam]["models"] = new
        try:
            self.proc.stdin.write(json.dumps({"cmd": "models", "cam": cam, "models": new}) + "\n")
            self.proc.stdin.flush()
        except (OSError, ValueError):
            pass                                  # session over: the change still shows, nothing runs
        self.push({"ev": "models", "cam": cam, "models": new})
        return {"camera": cam, "models": new}, 200

    def models_view(self):
        """Per camera: its models and its traffic so far, so the operator can see what a change would cost."""
        run_min = max(1 / 60, ((self.stats or {}).get("T", self.T0) - self.T0) / 60)
        by = {c: {"vehicles": 0, "moving": 0, "big": 0, "alerts": 0} for c in self.cameras}
        for t in list(self.tracks.values()):
            x = by.get(t["cam"])
            if x:
                x["vehicles"] += 1
                x["moving"] += bool(t["moved"])
                x["big"] += bool(t["moved"] and t.get("hmax", 0) >= 160)
        for a in list(self.alerts.values()):
            if a["cam"] in by:
                by[a["cam"]]["alerts"] += 1
        m = self.mstats
        return {"minutes": round(run_min, 2), "state": self.state,
                "costs": {"anpr_s_per_vehicle": round(m["anpr_s"] / m["anpr_reads"], 2) if m["anpr_reads"] else 0.5,
                          "anpr_threads": 4, "embed_ms": round(1000 * m["embed_s"] / m["embed_n"]) if m["embed_n"] else 50},
                "cameras": [{"camera": c, "short": short(c), "calibration": self.calibration[c], "plates_camera": self.specs[c]["plates"],
                             "models": self.specs[c]["models"], **{k: v for k, v in by[c].items()},
                             "per_min": {k: round(v / run_min, 2) for k, v in by[c].items()}} for c in self.cameras]}

    def summary(self):
        cams = [{"camera": c, "short": short(c), "calibration": self.calibration[c], "plates": self.specs[c]["plates"], "models": self.specs[c]["models"],
                 "segments": [{k: g[k] for k in ("clip", "s", "e0", "e1", "width", "height", "basis")} for g in self.specs[c]["segments"]]}
                for c in self.cameras]
        return {"id": self.id, "state": self.state, "stage": self.stage, "error": self.error, "cameras": self.cameras, "camera_info": cams,
                "skipped": self.skipped, "T0": self.T0, "dur": self.dur, "rate": self.rate, "calibration": self.calibration,
                "stats": self.stats, "alerts": list(self.alerts.values()), "watch_hits": self.watch_hits, "seq": self.seq,
                "started_at": self.started_at, "elapsed": round(time.time() - self.started_ts, 1), "stages": self.stages,
                "ready_after": self.ready_after, "vehicles": len(self.tracks), "plates_read": self.anpr_done,
                "plates_queued": self.anpr_pending, "reid_indexed": len(self.vecs), "reid_links": self.links, "helmet": dict(self.helmet_counts), "mstats": self.mstats}

    def poll(self, since, wait=1.0):
        with self.lock:
            if self.seq <= since:
                self.lock.wait(timeout=wait)
            evs = [e for s, e in self.events if s > since]
            return {"seq": self.seq, "events": evs, "state": self.state}

    # ------------------------------------------------------------------ the live side of the APIs
    def boxes(self, q):
        cam, clip = q["camera"], q["clip"]
        t0, t1 = float(q.get("t0", 0)), float(q.get("t1", 1e9))
        out, W, Hh = [], None, None
        for c, el, bx, w, h in list(self.frames.get(cam, [])):
            if c == clip and t0 <= el <= t1:
                out.append([el, [[b[0], b[1], 1.0, b[2], b[3], b[4], b[5]] for b in bx]])
                W, Hh = w, h
        g = self.seg(cam, clip) if cam in self.specs else None
        return {"dense": True, "live": True, "width": W or (g or {}).get("width"), "height": Hh or (g or {}).get("height"), "frames": out}

    def track(self, q):
        cam, clip, tid = q["camera"], q["clip"], int(q["track"])
        g = self.seg(cam, clip) if cam in self.specs else None
        if g is None:
            return {"error": "This camera is not part of the live session."}, 404
        start = datetime(2026, 10, 9) + timedelta(seconds=g["s"])
        out = {"camera": cam, "clip": clip, "track_id": tid, "short": short(cam), "site_id": self.D.cam.get(cam, {}).get("site_id"),
               "clip_start": start.isoformat(timespec="milliseconds"), "clock_basis": g["basis"], "overlay_verified": False,
               "width": g["width"], "height": g["height"], "live": True}
        t = self.tracks.get((cam, tid))
        if t:
            tj = json.loads((Path(t["dir"]) / "track.json").read_text())
            boxes = tj["boxes"]
            out.update(cls=t["cls"], crops=t["crop_urls"], plate=t.get("plate"), plate_status=t.get("plate_status"))
            if t.get("helmet"):
                hv = dict(t["helmet"])
                if (hv.get("evidence") or {}).get("jpg"):
                    hv["evidence"] = {**hv["evidence"], "url": H["file_url"](hv["evidence"]["jpg"])}
                out["helmet"] = hv
            secs = t["secs"]
        else:                                                # still in view: what has been analysed so far
            boxes = [[el, *b[2:6]] for c, el, bx, w, h in list(self.frames.get(cam, [])) if c == clip for b in bx if b[0] == tid]
            a = self.alerts.get(f"{cam}|{tid}")
            secs = (a or {}).get("speeds") or []
            out.update(cls=(a or {}).get("cls", "vehicle"), crops=[], plate=None, in_view=True)
        if boxes:
            out.update(first_s=boxes[0][0], last_s=boxes[-1][0], boxes=boxes)
        if secs:
            v = [x[1] for x in secs]
            out["speed"] = {"seconds": [[int(s), float(x)] for s, x in secs], "v_max": max(v), "v_peak2": peak2(secs),
                            "v_median": float(np.median(v)), "calibration": {"status": self.calibration.get(cam)},
                            "estimator": "navspeed, live (gated seconds)"}
        out["calibration"] = H["calibration_of"](cam)
        return out

    def queue_plate(self, cam, tid):
        """Read this vehicle's plate soon (ahead of routine reads): it may carry the plate of a violation seen elsewhere."""
        t = self.tracks.get((cam, tid))
        if not t or not t["crops"] or t.get("plate") or t.get("plate_status") in ("queued", "reading"):
            return False
        t["plate_status"] = "queued"
        self.anpr_pending += 1
        self.anpr_order += 1
        self.anpr_q.put((0, self.anpr_order, cam, tid))
        return True

    def plate_now(self, cam, tid):
        t = self.tracks.get((cam, tid))
        if not t:
            return {"error": "The vehicle is still in view; its plate is read when it leaves the frame."}, 409
        if not t["crops"]:
            return {"error": "The vehicle is never large enough in frame for a plate read."}, 422
        return self.read_plate(cam, tid, t), 200

    def cases(self):
        """Violation candidates, same rule and shape as demo mode: enough gated seconds above the fine threshold."""
        s = H["settings"]()
        reviews = H["reviews"]()
        out = []
        for key, a in list(self.alerts.items()):
            secs = a.get("secs") or a.get("speeds") or []
            over = [x for x in secs if x[1] > s["fine_above_kmh"]]
            if len(over) < s["min_seconds_over"]:
                continue
            cam, tid = a["cam"], a["track"]
            cal = H["calibration_of"](cam)
            g = self.seg(cam, a["clip"])
            t = self.tracks.get((cam, tid))
            cid = f"L{self.id}:{short(cam)}:{tid}"
            out.append({"case_id": cid, "camera": cam, "short": short(cam), "clip": a["clip"], "track_id": tid, "cls": a.get("cls"),
                        "site_id": self.D.cam.get(cam, {}).get("site_id"), "time": iso(a["T"]), "clock_basis": g["basis"],
                        "first_s": t["first"] if t else None, "last_s": t["last"] if t else None,
                        "v_peak2": peak2(secs), "v_max": max(x[1] for x in secs), "seconds_over": len(over),
                        "calibration": cal["status"], "calibration_trusted": cal["trusted"], "review": reviews.get(cid),
                        "plate": a.get("plate"), "crop": a.get("crop_url"), "live": True, "in_view": not t})
        for hid, hc in list(self.helmet.items()):          # motorcycle riders without a helmet
            cam, tid = hc["cam"], hc["track"]
            t = self.tracks.get((cam, tid)) or {}
            g = self.seg(cam, hc["clip"])
            cid = f"L{self.id}:H:{short(cam)}:{tid}"
            out.append({"case_id": cid, "kind": "helmet", "camera": cam, "short": short(cam), "clip": hc["clip"], "track_id": tid, "cls": "motorcycle",
                        "site_id": self.D.cam.get(cam, {}).get("site_id"), "time": iso(hc["T"]), "clock_basis": g["basis"] if g else None,
                        "first_s": t.get("first"), "last_s": t.get("last"), "v_peak2": None, "v_max": None, "seconds_over": 0,
                        "helmet_conf": hc["conf"], "frames_without": hc["frames_without"], "checked": hc["checked"],
                        "calibration": "not needed", "calibration_trusted": True, "review": reviews.get(cid),
                        "plate": (t.get("plate") or {}).get("plate_text"), "crop": hc["crop"], "live": True, "in_view": False})
        out.sort(key=lambda c: c["time"], reverse=True)
        return out

    def stats_live(self):
        s = H["settings"]()
        tr = list(self.tracks.values())
        by_min = Counter((int((t["s"] + t["first"]) // 60) * 60, t["cls"]) for t in tr)
        by_cam = Counter(t["cam"] for t in tr)
        moving = Counter(t["cam"] for t in tr if t["moved"])
        speeds = [[short(t["cam"]), t["cls"], peak2(t["secs"]), self.calibration.get(t["cam"])] for t in tr if peak2(t["secs"]) is not None]
        return {"live": True, "session": self.id, "T0": self.T0, "dur": self.dur,
                "by_minute": [{"t": k[0], "class": k[1], "n": n} for k, n in sorted(by_min.items())],
                "by_camera": [{"camera": c, "short": short(c), "n": by_cam[c], "moving": moving[c]} for c in self.cameras],
                "speeds": speeds, "vehicles": len(tr), "moving": sum(moving.values()), "alerts": len(self.alerts),
                "over_fine": sum(1 for x in speeds if x[2] > s["fine_above_kmh"]), "plates": sum(1 for t in tr if (t.get("plate") or {}).get("plate_text"))}

    def plate_reads(self):
        out = []
        for (cam, tid), t in list(self.tracks.items()):
            p = t.get("plate")
            if not p:
                continue
            out.append({"camera": cam, "short": short(cam), "clip": t["clip"], "track_id": tid, "plate": p.get("plate_text"),
                        "best_guess": p.get("best_guess"), "confidence": p.get("confidence"), "status": p.get("status"),
                        "n_reads": p.get("n_reads"), "time": iso(t["s"] + t["first"]), "clock_basis": self.seg(cam, t["clip"])["basis"],
                        "crop": H["file_url"](p["best_plate_png"]) if p.get("best_plate_png") else (t["crop_urls"][0] if t["crop_urls"] else None)})
        return out

    def recent(self, n=60):
        tr = sorted((t for t in self.tracks.values() if t["crops"] and t["moved"]), key=lambda t: t["s"] + t["first"], reverse=True)[:n]
        return [{"camera": t["cam"], "short": short(t["cam"]), "clip": t["clip"], "track_id": t["track"], "cls": t["cls"],
                 "time": iso(t["s"] + t["first"]), "crop": t["crop_urls"][0], "indexed": (t["cam"], t["track"]) in set(self.vec_keys)} for t in tr]

    def sighting(self, cam, tid, cos=None):
        t = self.tracks[(cam, tid)]
        return {"camera": cam, "short": short(cam), "site": H["site_of"](cam), "clip": t["clip"], "track_id": tid, "cls": t["cls"],
                "t0": t["s"] + t["first"], "t1": t["s"] + t["last"], "cos": 1.0 if cos is None else round(float(cos), 3),
                "crop": t["crop_urls"][0] if t["crop_urls"] else None}

    def candidates(self, cam, tid, with_vectors=False):
        """The query sighting and every other indexed vehicle with its appearance similarity to it
        (with_vectors: also their embeddings and the query's, for viewpoint bridging)."""
        with self.data_lock:
            keys = list(self.vec_keys)
            V = np.stack(self.vecs) if self.vecs else None
        if V is None or (cam, tid) not in keys:
            return (None, None, 0, None, None) if with_vectors else (None, None, 0)
        qi = keys.index((cam, tid))
        sims = V @ V[qi]
        q = self.sighting(cam, tid)
        idx = [i for i in range(len(keys)) if i != qi]
        cands = [self.sighting(*keys[i], sims[i]) for i in idx]
        if with_vectors:
            return q, cands, len(keys), V[idx], V[qi]
        return q, cands, len(keys)

    def search(self, q):
        """Re-ID search in the live index: appearance similarity weighed by the road graph (reid_graph)."""
        cam, clip, tid = q["camera"], q["clip"], int(q["track"])
        k = int(q.get("k", 3))
        window = float(q.get("window_min", 0)) * 60
        qs, cands, n, V, qv = self.candidates(cam, tid, with_vectors=True)
        if qs is None:
            return {"error": "This vehicle is not in the live Re-ID index yet. Vehicles are indexed a few seconds after they leave the view."}, 404
        br = H["bridged"](q, qs, cands, V, qv, True)
        if window:
            cands = [c for c in cands if abs(c["t0"] - qs["t0"]) <= window or c.get("via")]
        scored = reid_graph.score(H["road"], qs, [c for c in cands if c["camera"] != cam], per_camera=k)
        groups = {}
        for c in sorted(scored, key=lambda c: -c["adj"]):
            groups.setdefault(c["camera"], []).append({"camera": c["camera"], "short": c["short"], "clip": c["clip"], "track_id": c["track_id"],
                                                       "cos": c.get("cos_direct", c["cos"]), "adj": c["adj"], "time": iso(c["t0"]), "crop": c["crop"],
                                                       "dt_s": round(c["t0"] - qs["t0"], 1), "via": c.get("via")})
        ranked = sorted(groups.items(), key=lambda kv: -kv[1][0]["adj"])
        return {"query": {"camera": cam, "short": short(cam), "clip": clip, "track_id": tid, "crop": qs["crop"], "time": iso(qs["t0"])},
                "model": f"Occurra (frozen SigLIP2 NaFlex, 512-d), live index of {n} vehicles", "time_basis": "camera time", "road_graph": True, "bridging": br,
                "cameras": [{"camera": c, "short": short(c), "site_id": H["site_of"](c), "results": v} for c, v in ranked[:16]]}

    def ranked(self):
        """Vehicles of this session seen on the most cameras with a high-confidence Re-ID match (cached per index size)."""
        with self.data_lock:
            keys = list(self.vec_keys)
            V = np.stack(self.vecs) if self.vecs else None
        if V is None:
            return {"status": "ready", "vehicles": [], "high": RANK_HIGH}
        if getattr(self, "_ranked", (None,))[0] == len(keys):
            return self._ranked[1]
        sights = [self.sighting(c, t) for c, t in keys]
        rows = reid_graph.rank_vehicles(H["road"], sights, V, RANK_HIGH)
        out = {"status": "ready", "high": RANK_HIGH, "vehicles": [
            {**{k: sights[i][k] for k in ("camera", "short", "clip", "track_id", "cls", "crop")}, "time": iso(sights[i]["t0"]),
             "n_cams": n, "conf": round(conf, 3), "likelihood": H["reid_likelihood"](conf, True),
             "cams": [{"short": short(c), "adj": round(a, 3)} for c, a in sorted(best.items(), key=lambda kv: -kv[1])]}
            for n, conf, i, best in rows]}
        self._ranked = (len(keys), out)
        return out

    def trail(self, q, decisions=None):
        cam, tid = q["camera"], int(q["track"])
        qs, cands, n, V, qv = self.candidates(cam, tid, with_vectors=True)
        if qs is None:
            return {"error": "This vehicle is not in the live Re-ID index yet. Vehicles are indexed a few seconds after they leave the view."}, 404
        br = H["bridged"](q, qs, cands, V, qv, True)
        out = reid_graph.build(H["road"], qs, cands, decisions=decisions, confirmed_only=q.get("confirmed") == "1", floor=LIVE_FLOOR)
        for s in out["stops"]:
            s["time"] = iso(s["t0"])
        out["rules"]["floor"] = LIVE_FLOOR
        out["rules"]["measured"] = ("Live, measured on the test car over 10 cameras: the right sighting ranks first at its camera 97% of the time, "
                                    "and 77% of trail stops are right while 80% of its sightings are found.")
        out.update(live=True, indexed=n, time_basis="camera time", bridging=br,
                   model=f"Occurra (frozen SigLIP2 NaFlex, 512-d), live index of {n} vehicles")
        return out


current: Session | None = None
_guard = threading.Lock()


def start(D, body, settings):
    global current
    cams = [c for c in body.get("cameras", []) if c in D.cam][:24]
    if not cams:
        return {"error": "Pick at least one camera."}, 400
    T0 = float(body["T0"])
    dur = min(float(body.get("dur", 1800)), 3600)
    rate = min(max(float(body.get("rate", 1.0)), 0.25), 8.0)
    with _guard:
        if current and current.state in ("starting", "running"):
            current.stop()
        current = Session(D, cams, T0, dur, rate, settings, body.get("models"))
    LAST_SETUP.write_text(json.dumps({"cameras": current.cameras, "T0": T0, "dur": dur, "rate": rate,
                                      "models": {c: current.specs[c]["models"] for c in current.cameras},
                                      "saved_at": datetime.now().isoformat(timespec="seconds")}, indent=1))
    if not current.cameras:
        return {"error": "None of these cameras has a recording in that window.", **current.summary()}, 400
    return current.summary(), 200


def stop():
    if current and current.state in ("starting", "running"):
        threading.Thread(target=current.stop, daemon=True).start()
        current.state = "stopping"
    return status()


def set_models(body):
    if not current:
        return NO_SESSION
    return current.set_models(body.get("camera"), body.get("models") or {})


def status():
    last = json.loads(LAST_SETUP.read_text()) if LAST_SETUP.exists() else None
    return {"session": current.summary() if current else None, "capacity": capacity(), "fps_per_camera": FPS, "last_setup": last}


def poll(q):
    if not current:
        return {"seq": 0, "events": [], "state": "none"}
    if q.get("session") and q["session"] != current.id:
        return {"seq": 0, "events": [], "state": "replaced", "session": current.id}
    return current.poll(int(q.get("since", 0)))


NO_SESSION = ({"error": "No live session. Start one from the Live mode screen."}, 409)


def need():
    return current
