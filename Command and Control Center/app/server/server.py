"""Safe City Anchorage app server (local, single operator).

Serves the web app (app/web) and a JSON API over the real project data:
  data/v1 (Codex prep), the Occurra Re-ID index, navspeed speed results (app/data/speed),
  on-demand H.264 chunks from the original recordings, and operator reviews (SQLite).

Run with the SafeCity venv python:  python server.py [port]
Binds to 127.0.0.1 only. Never imports torch (PyAV decoding hangs with torch loaded on this PC).
"""
import json
import mimetypes
import re
import sqlite3
import sys
import threading
import time
import traceback
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

import cv2
import numpy as np
import polars as pl

sys.path.insert(0, str(Path(__file__).resolve().parent))
import anpr_bridge  # noqa: E402
import live  # noqa: E402
import media  # noqa: E402
import reid_graph  # noqa: E402
import telemetry  # noqa: E402

APP = Path(r"D:\Oc16CCTV\SafeCity-App")
V1 = APP / "data" / "v1"
WEB = APP / "app" / "web"
SPEED = APP / "app" / "data" / "speed"
DB = APP / "app" / "data" / "app.sqlite"
SETTINGS = APP / "app" / "data" / "settings.json"
REID = Path(r"D:\Oc16CCTV\SafeCity-Vehicle-ReID")
INDEX = REID / "Experiments" / "Occurra_All_NVR_20261202"
NAVSPEED_CONFIGS = Path(r"D:\Oc16CCTV\SpeedEstimation\configs")
ALLOWED_FILE_ROOTS = [REID, V1, Path(r"D:\Oc16CCTV\Car Captured"), APP / "app" / "data"]
CLASS = {1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}
DEFAULT_SETTINGS = {"speed_limit_kmh": 45, "fine_above_kmh": 50, "min_seconds_over": 2, "min_box_h_px": 40, "max_dist_m": 60}

mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/javascript", ".mjs")
mimetypes.add_type("application/geo+json", ".geojson")


def norm_cam(c):
    return re.sub(r"-(D|CH)0*(\d+)$", lambda m: f"-{m.group(1)}{m.group(2)}", c.strip().upper())


def pad_cam(c):
    """C4-D3 -> C4-D03 (dense/canonical naming for D channels)."""
    return re.sub(r"-D(\d)$", r"-D0\1", c.strip().upper())


def pkt(ts):
    """The Re-ID index stores PKT wall-clock time as if it were UTC epoch seconds."""
    return datetime.fromtimestamp(ts, tz=timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")


def jload(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- data
class Data:
    def __init__(self):
        self.lock = threading.Lock()
        self.cameras = jload(V1 / "cameras.json")
        self.cam = {c["camera"]: c for c in self.cameras}
        self.cam_by_short = {norm_cam(c["camera"]): c for c in self.cameras}
        self.graph = jload(V1 / "graph.json")
        self.sites = {n["site_id"]: n for n in self.graph["nodes"]}
        clocks = jload(V1 / "clocks.json")
        self.clip_clock = {(c["camera"], c["clip_stem"]): c for c in clocks.get("clips", [])}
        self.identities = jload(V1 / "identities.json")
        self.dense = {(p.parent.name, p.stem): p for p in (V1 / "tracks_dense").glob("*/*.parquet")}
        self.clip = {}
        for c in self.cameras:
            for k in c.get("clips", []):
                self.clip[(c["camera"], k["clip_stem"])] = k
        self._index = None
        self._emb = None

    # clocks ---------------------------------------------------------
    def clip_start(self, camera, clip):
        """Wall-clock datetime of elapsed 0 and the basis used."""
        k = self.clip[(camera, clip)]
        start = datetime.fromisoformat(k["filename_start"])
        cc = self.clip_clock.get((camera, clip))
        if cc and cc.get("selected_evidence") and cc.get("overlay_minus_filename_s") is not None:
            return start + timedelta(seconds=cc["overlay_minus_filename_s"]), "nvr_overlay", bool(cc.get("overlay_verified"))
        return start, "file_clock", False

    # Re-ID index ----------------------------------------------------
    def index(self):
        with self.lock:
            if self._index is None:
                t = pl.read_parquet(INDEX / "tracks.parquet")
                scope = jload(V1 / "index_scope.json")
                excluded = set(scope.get("excluded_rows", []))
                t = t.with_columns(pl.col("embedding_row").is_in(list(excluded)).not_().alias("in_scope"))
                emb = np.load(INDEX / "embeddings.npy").astype(np.float32)
                emb /= np.linalg.norm(emb, axis=1, keepdims=True) + 1e-12
                self._index, self._emb = t, emb
                self._row = {(r["camera"], r["clip_stem"], r["track_id"]): r["embedding_row"] for r in
                             t.select("camera", "clip_stem", "track_id", "embedding_row").to_dicts()}
            return self._index, self._emb

    def index_row(self, camera, clip, track):
        self.index()
        return self._row.get((pad_cam(camera), clip, int(track))) or self._row.get((camera, clip, int(track)))


D = None
_dense_cache: dict = {}
_dense_order: list = []


def dense(camera, clip):
    key = (camera, clip)
    if key in _dense_cache:
        return _dense_cache[key]
    p = D.dense.get(key)
    if not p:
        return None
    df = pl.read_parquet(p, columns=["frame_index", "elapsed_s", "width", "height", "track_id", "class_id", "confidence", "x1", "y1", "x2", "y2"])
    _dense_cache[key] = df
    _dense_order.append(key)
    if len(_dense_order) > 10:
        _dense_cache.pop(_dense_order.pop(0), None)
    return df


_speed_cache: dict = {}


def speed_file(camera, clip):
    """Per-clip navspeed results; a clip whose file appears later (batch still running) is picked up."""
    p = SPEED / camera / f"{clip}.json"
    if not p.exists():
        return None
    key = (camera, clip, p.stat().st_mtime_ns)
    d = _speed_cache.get(key)
    if d is None:
        d = jload(p)
        d["by_track"] = {t["track_id"]: t for t in d["tracks"]}
        _speed_cache[key] = d
    return d


def settings():
    s = dict(DEFAULT_SETTINGS)
    if SETTINGS.exists():
        s.update(jload(SETTINGS))
    return s


def db():
    con = sqlite3.connect(DB)
    con.execute("""create table if not exists reviews(
        case_id text primary key, decision text, plate_text text, notes text, reviewer text, decided_at text)""")
    return con


def calibration_of(camera):
    c = D.cam.get(camera, {})
    cal = (c.get("calibration") or {})
    status = cal.get("status")
    path = cal.get("path")
    p = NAVSPEED_CONFIGS / f"{norm_cam(camera)}.json"
    extra = APP / "app" / "data" / "calib" / camera / "camera.json"
    if (not path or status == "unverified") and p.exists():
        j = jload(p)
        status, path = j.get("calibration_status"), str(p)
    elif (not path or status == "unverified") and extra.exists():
        status, path = jload(extra).get("status"), str(extra)
    unchecked = bool(path) and Path(path).is_relative_to(APP / "app" / "data" / "calib")   # made by calibrate_missing.py, not GPS-checked
    if unchecked and status and status.startswith("ok"):
        status = "ok_not_gps_checked"
    return {"status": status or "unverified", "path": path, "trusted": bool(status and status.startswith("ok") and not unchecked)}


def file_url(path):
    return f"/api/file?path={quote(str(path))}"


def track_crops(camera, clip, track, limit=8):
    """Crop image paths for a track: index selections first, else the canonical export folder."""
    out = []
    t, _ = D.index()
    r = t.filter((pl.col("camera") == pad_cam(camera)) & (pl.col("clip_stem") == clip) & (pl.col("track_id") == int(track)))
    if r.height:
        for c in r["selected_crops"][0]:
            out.append(str(REID / c["path"]))
    k = D.clip.get((camera, clip))
    if k and len(out) < limit:
        base = Path(k["canonical_output"]) / "Crops"
        if base.exists():
            for d in base.glob(f"*/*_track_{int(track):05d}"):
                out += [str(p) for p in sorted(d.glob("*.jpg"))[: limit - len(out)]]
    return out[:limit]


# ---------------------------------------------------------------- API
def api_bootstrap(q):
    s = settings()
    clocks = {"basis": "Camera time: NVR overlay where aligned, otherwise file clock. Not yet verified against GPS."}
    return {"settings": s, "clock": clocks, "counts": D.graph["counts"], "identities": len(D.identities["groups"]),
            "dense_clips": len(D.dense), "anpr": anpr_bridge.status(), "day": "2026-10-09"}


def api_cameras(q):
    out = []
    for c in D.cameras:
        if c["scope"] != "in_scope":
            continue
        clips = []
        for k in c.get("clips", []):
            start, basis, verified = D.clip_start(c["camera"], k["clip_stem"])
            clips.append({"clip": k["clip_stem"], "start": start.isoformat(timespec="milliseconds"), "basis": basis, "overlay_verified": verified,
                          "duration_s": k.get("last_elapsed_s") or k.get("duration_header_s"), "codec": k.get("codec"), "container": k.get("container"),
                          "width": k.get("width"), "height": k.get("height"), "dense": (c["camera"], k["clip_stem"]) in D.dense,
                          "speed": (SPEED / c["camera"] / f"{k['clip_stem']}.json").exists()})
        kp = c.get("kml_position") or {}
        out.append({"camera": c["camera"], "short": norm_cam(c["camera"]), "nvr": c["nvr"], "site_id": c["site_id"],
                    "site_name": D.sites.get(c["site_id"], {}).get("name"), "anpr": c.get("anpr"), "tier": c.get("corridor_tier"),
                    "mapping_confidence": c.get("survey_mapping_confidence"), "kml_id": kp.get("survey_camera_id"),
                    "lon": kp.get("lon"), "lat": kp.get("lat"), "heading": kp.get("heading_deg"),
                    "calibration": calibration_of(c["camera"]), "clips": sorted(clips, key=lambda x: x["start"])})
    return {"cameras": sorted(out, key=lambda x: x["camera"])}


def live_session(q):
    """Requests from the app in Live mode carry live=1 and are answered from the live session."""
    return (live.current or False) if q.get("live") in ("1", 1, True, "true") else None


def api_boxes(q):
    if (L := live_session(q)) is not None:
        return L.boxes(q) if L else live.NO_SESSION
    cam, clip = q["camera"], q["clip"]
    t0, t1 = float(q.get("t0", 0)), float(q.get("t1", 0))
    df = dense(cam, clip)
    if df is None:
        return {"frames": [], "dense": False}
    w = df.filter((pl.col("elapsed_s") >= t0) & (pl.col("elapsed_s") <= t1))
    frames = {}
    for r in w.iter_rows():
        fi, el, W, H, tid, cls, conf, x1, y1, x2, y2 = r
        f = frames.setdefault(round(el, 3), [])
        if tid is not None:
            f.append([int(tid), int(cls), round(float(conf), 2), round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)])
    return {"dense": True, "width": int(df["width"][0]), "height": int(df["height"][0]),
            "frames": [[k, v] for k, v in sorted(frames.items())]}


def api_track(q):
    if (L := live_session(q)) is not None:
        return L.track(q) if L else live.NO_SESSION
    cam, clip, tid = q["camera"], q["clip"], int(q["track"])
    df = dense(cam, clip)
    out = {"camera": cam, "clip": clip, "track_id": tid, "short": norm_cam(cam), "site_id": D.cam.get(cam, {}).get("site_id")}
    start, basis, verified = D.clip_start(cam, clip)
    out.update(clip_start=start.isoformat(timespec="milliseconds"), clock_basis=basis, overlay_verified=verified)
    if df is not None:
        r = df.filter(pl.col("track_id") == tid).sort("elapsed_s")
        if r.height:
            out.update(first_s=float(r["elapsed_s"][0]), last_s=float(r["elapsed_s"][-1]),
                       cls=CLASS.get(int(r["class_id"].mode()[0]), "vehicle"), width=int(r["width"][0]), height=int(r["height"][0]),
                       boxes=[[round(a, 3), round(b, 1), round(c, 1), round(d, 1), round(e, 1)] for a, b, c, d, e in
                              r.select("elapsed_s", "x1", "y1", "x2", "y2").iter_rows()])
    sp = speed_file(cam, clip)
    if sp and tid in sp["by_track"]:
        t = sp["by_track"][tid]
        out["speed"] = {"seconds": t["seconds"], "v_max": t["v_max"], "v_peak2": t["v_peak2"], "v_median": t["v_median"],
                        "calibration": sp["calibration"], "estimator": sp["estimator"]}
    out["calibration"] = calibration_of(cam)
    v14 = V1 / "cases" / "V-014.json"
    if v14.exists():
        c = jload(v14)
        if list(c["track_key"]) == [cam, clip, tid] and c.get("gps_trace"):
            # GPS ground truth for this pass, placed on the clip's (overlay-aligned) elapsed axis
            out["gps"] = [[round((datetime.fromisoformat(g["time_pkt"]) - start).total_seconds(), 3), g["speed_kmh"]] for g in c["gps_trace"]]
    out["crops"] = [file_url(p) for p in track_crops(cam, clip, tid)]
    out["plate"] = anpr_bridge.cached(cam, clip, tid)
    hf = helmet_file(cam, clip)
    hv = next((dict(t) for t in (hf or {}).get("tracks", []) if t["track_id"] == tid), None)
    if hv:
        if (hv.get("evidence") or {}).get("jpg"):
            hv["evidence"] = {**hv["evidence"], "url": file_url(hv["evidence"]["jpg"])}
        out["helmet"] = hv
    return out


def api_identities(q):
    t, _ = D.index()
    groups = []
    for g in D.identities["groups"]:
        cams = sorted({m[0] for m in g["members"]})
        groups.append({"id": g["identity_id"], "name": g["name"], "status": g["status"], "members": len(g["members"]),
                       "cameras": cams, "published": g.get("published_cohort", False)})
    groups.sort(key=lambda g: (-len(g["cameras"]), g["id"]))
    return {"groups": groups}


def api_montage(q):
    ident = re.sub(r"[^A-Za-z0-9_-]", "", q["id"])
    p = V1 / "montage" / f"{ident}.json"
    if not p.exists():
        return {"error": "no montage"}, 404
    m = jload(p)
    for s in m.get("segments", []):
        crops = track_crops(s["camera"], s["clip_stem"], s["track_id"], limit=1)
        s["crop"] = file_url(crops[0]) if crops else None
        s["short"] = norm_cam(s["camera"])
        st, basis, ver = D.clip_start(s["camera"], s["clip_stem"]) if (s["camera"], s["clip_stem"]) in D.clip else (None, None, False)
        s["clip_start"] = st.isoformat(timespec="milliseconds") if st else None
    g = next((g for g in D.identities["groups"] if g["identity_id"] == ident), None)
    m["identity"] = {"id": ident, "name": g["name"] if g else ident, "status": g["status"] if g else None}
    return m


ROAD: reid_graph.RoadGraph | None = None


def site_of(cam):
    c = D.cam.get(cam) or D.cam.get(pad_cam(cam)) or D.cam_by_short.get(norm_cam(cam)) or {}
    return c.get("site_id")


_demo_reid: dict = {}


def demo_reid():
    """Per index row, cached: camera time (file clock corrected to the NVR overlay where aligned), site, first crop."""
    with D.lock:
        if _demo_reid:
            return _demo_reid
    t, emb = D.index()
    cams, clips = t["camera"].to_list(), t["clip_stem"].to_list()
    off = {}
    for c, k in set(zip(cams, clips)):
        try:
            st, _, _ = D.clip_start(c, k)
            off[(c, k)] = (st - datetime.fromisoformat(D.clip[(c, k)]["filename_start"])).total_seconds()
        except KeyError:
            off[(c, k)] = 0.0
    T = t["time_seconds"].to_numpy() % 86400 + np.array([off[(c, k)] for c, k in zip(cams, clips)])
    crops = [(c[0]["path"] if c else None) for c in t["selected_crops"].to_list()]
    sites = {c: site_of(c) for c in set(cams)}
    _demo_reid.update(T=T, cams=cams, clips=clips, tids=t["track_id"].to_list(), crops=crops, site=sites,
                      rows=t["embedding_row"].to_numpy(), scope=t["in_scope"].to_numpy())
    return _demo_reid


def demo_candidates(cam, clip, tid, cap=6000, with_vectors=False, extra=(), near_s=1800):
    """The query sighting and the in-scope tracks that look most like it, as sightings for reid_graph.
    with_vectors: also their embeddings, the pool widened to every track within near_s of the query and to the
    `extra` keys (confirmed bridges), since a bridge can find a car the query itself scores low."""
    t, emb = D.index()
    row = D.index_row(cam, clip, tid)
    if row is None:
        return (None, None, None, None) if with_vectors else (None, None)
    R = demo_reid()
    sims = emb[R["rows"]] @ emb[row]
    qi = int(np.where(R["rows"] == row)[0][0])
    ok = np.where(R["scope"] & (sims > 0.45))[0]
    if len(ok) > cap:
        ok = ok[np.argpartition(-sims[ok], cap)[:cap]]
    if with_vectors:
        near = np.where(R["scope"] & (np.abs(R["T"] - R["T"][qi]) <= near_s))[0]
        ext = [i for i in (np.where(R["rows"] == D.index_row(*k.split("|")[:2], int(k.split("|")[2])))[0] for k in extra
                           if D.index_row(*k.split("|")[:2], int(k.split("|")[2])) is not None) for i in i]
        ok = np.unique(np.concatenate([ok, near, np.array(ext, dtype=int)]))

    def sighting(i, cos):
        c, crop = R["cams"][i], R["crops"][i]
        return {"camera": c, "short": norm_cam(c), "site": R["site"][c], "clip": R["clips"][i], "track_id": R["tids"][i],
                "t0": float(R["T"][i]), "t1": float(R["T"][i]), "cos": round(float(cos), 3), "crop": file_url(REID / crop) if crop else None}
    q = sighting(qi, 1.0)
    ok = [int(i) for i in ok if i != qi]
    cands = [sighting(i, sims[i]) for i in ok]
    if with_vectors:
        return q, cands, emb[R["rows"][ok]], emb[row]
    return q, cands


# ---------------------------------------------------------------- viewpoint-bridging query expansion (reid_graph)
BRIDGE_AUTO = {"live": 0, "demo": 0}     # automatic hops by default: off. They lift the right match at cameras the car passed,
                                         # but promote look-alikes at cameras it never visited (Codex review: 8 of 29 right).
                                         # Operator-confirmed bridges always apply.


def confirmed_bridges(scope, qk, depth=reid_graph.CONFIRMED_DEPTH):
    """Keys the operator marked "same vehicle, use as bridge" from the query, and from those bridges, up to depth."""
    out, frontier = [], [qk]
    for _ in range(depth):
        nxt = []
        for k in frontier:
            for other, d in link_decisions(scope, k).items():
                if d == "bridge" and other != qk and other not in out:
                    out.append(other)
                    nxt.append(other)
        frontier = nxt
    return out


def bridged(q, qs, cands, V, qv, live_mode):
    """Apply bridging to a candidate list: confirmed bridges always, automatic hops per the request or the default."""
    scope = reid_scope(q)
    qk = reid_graph.key(qs)
    conf = confirmed_bridges(scope, qk)
    idx = {reid_graph.key(c): n for n, c in enumerate(cands)}
    hops = q.get("bridge")
    hops = BRIDGE_AUTO["live" if live_mode else "demo"] if hops in (None, "") else max(0, min(2, int(hops)))
    reid_graph.bridge_expand(ROAD, qs, qv, cands, V, auto_hops=hops, confirmed=[idx[k] for k in conf if k in idx])
    return {"auto_hops": hops, "confirmed": conf, "threshold": reid_graph.BRIDGE_THR}


def api_search_track(q):
    """Re-ID search: appearance similarity weighed by the road graph (reid_graph), best matches per camera."""
    if (L := live_session(q)) is not None:
        return L.search(q) if L else live.NO_SESSION
    cam, clip, tid = q["camera"], q["clip"], int(q["track"])
    k = int(q.get("k", 3))
    window = float(q.get("window_min", 0)) * 60
    qk = f"{cam}|{clip}|{tid}"
    qs, cands, V, qv = demo_candidates(cam, clip, tid, with_vectors=True, extra=confirmed_bridges(reid_scope(q), qk))
    if qs is None:
        return {"error": "This track is not in the Re-ID index (too few usable crops)."}, 404
    br = bridged(q, qs, cands, V, qv, False)
    if window:
        cands = [c for c in cands if abs(c["t0"] - qs["t0"]) <= window or c.get("via")]
    scored = reid_graph.score(ROAD, qs, cands, per_camera=k)
    groups = {}
    for c in sorted(scored, key=lambda c: -c["adj"]):
        groups.setdefault(c["camera"], []).append({"camera": c["camera"], "short": c["short"], "clip": c["clip"], "track_id": c["track_id"],
                                                   "cos": c.get("cos_direct", c["cos"]), "adj": c["adj"], "time": hms_iso(c["t0"]), "crop": c["crop"],
                                                   "dt_s": round(c["t0"] - qs["t0"], 1), "via": c.get("via")})
    ranked = sorted(groups.items(), key=lambda kv: -kv[1][0]["adj"])
    qc = track_crops(cam, clip, tid, limit=1)
    return {"query": {"camera": cam, "short": norm_cam(cam), "clip": clip, "track_id": tid, "crop": file_url(qc[0]) if qc else qs["crop"],
                      "time": hms_iso(qs["t0"])},
            "model": "Occurra (frozen SigLIP2 NaFlex, 512-d)", "time_basis": "camera time", "road_graph": True, "bridging": br,
            "cameras": [{"camera": c, "short": norm_cam(c), "site_id": site_of(c), "results": v} for c, v in ranked[:16]]}


def hms_iso(s_of_day):
    return (datetime(2026, 10, 9) + timedelta(seconds=float(s_of_day))).isoformat(timespec="seconds")


# ---------------------------------------------------------------- a violation's plate, found by Re-ID on other cameras
# How likely a Re-ID match is the same vehicle, by its road-adjusted score: the share of best matches at that score
# that were right (measured 4 Dec, docs/TECHNICAL_NOTES.md section 6).
#  demo: 218 verified camera-to-camera steps of the 9 Oct identities, whole-day index (70-78% right from 0.70 up);
#  live: the test car on 10 cameras of a live run, 90 checks (88-100% right from 0.65 up; one car, so capped at 90%).
REID_CAL = {"demo": [(0.90, 0.78), (0.70, 0.72), (0.65, 0.6), (0.0, 0.5)],
            "live": [(0.80, 0.9), (0.70, 0.85), (0.65, 0.75), (0.0, 0.5)]}


def reid_likelihood(adj, live_mode=False):
    return next(p for lo, p in REID_CAL["live" if live_mode else "demo"] if adj >= lo)


def api_case_plates(q):
    """For a violation vehicle: its own plate read, and the same car's sightings on other cameras with a plate read
    (or plate cameras where one can be read), ranked by how likely it is the same car times how sure the read is.
    The operator confirms the car and the plate before a fine; nothing here is final."""
    cam, clip, tid = q["camera"], q["clip"], int(q["track"])
    L = live_session(q)
    if L is False:
        return live.NO_SESSION
    scope = reid_scope(q)
    qk = f"{cam}|{clip}|{tid}"
    dec = link_decisions(scope, qk)
    if L:
        qs, cands, _, V, qv = L.candidates(cam, tid, with_vectors=True)
        own = (L.tracks.get((cam, tid)) or {}).get("plate")

        def plate_of(c):
            t = L.tracks.get((c["camera"], c["track_id"])) or {}
            return t.get("plate"), t.get("plate_status")
        plate_cam = lambda c: live.plate_camera(D, c)  # noqa: E731
    else:
        qs, cands, V, qv = demo_candidates(cam, clip, tid, with_vectors=True, extra=confirmed_bridges(scope, qk))
        own = anpr_bridge.cached(cam, clip, tid)

        def plate_of(c):
            r = anpr_bridge.cached(c["camera"], c["clip"], c["track_id"])
            return r, (r or {}).get("status")
        plate_cam = lambda c: c == "A4-CH2" or "High" in str((D.cam.get(c) or {}).get("anpr") or "")  # noqa: E731
    pfmt = lambda r: {"plate": r.get("plate_text"), "best_guess": r.get("best_guess"), "plate_conf": r.get("confidence"), "plate_status": r.get("status"),  # noqa: E731
                      "plate_crop": file_url(r["best_plate_png"]) if r.get("best_plate_png") else None, "n_reads": r.get("n_reads")} if r else {}
    out = {"query": {"camera": cam, "clip": clip, "track_id": tid}, "own": pfmt(own), "candidates": [], "queued": 0}
    if qs is None:
        out["reid_error"] = "This vehicle is not in the Re-ID index, so its plate cannot be looked for on other cameras."
        return out
    bridged(q, qs, cands, V, qv, bool(L))
    cands = [c for c in cands if (abs(c["t0"] - qs["t0"]) <= 900 or c.get("via")) and dec.get(reid_graph.key(c)) != "different"]
    for c in cands:
        if dec.get(reid_graph.key(c)) in reid_graph.SAME:
            c["cos"] = max(c["cos"], 0.99)
    rows, unread = [], []
    for c in sorted(reid_graph.score(ROAD, qs, cands, per_camera=3), key=lambda c: -c["adj"]):
        d = dec.get(reid_graph.key(c))
        if c["adj"] < 0.55 and d not in reid_graph.SAME:
            continue
        r, status = plate_of(c)
        if not r and not plate_cam(c["camera"]):
            continue
        lik = 1.0 if d in reid_graph.SAME else reid_likelihood(c["adj"], bool(L))
        row = {"camera": c["camera"], "short": norm_cam(c["camera"]), "site": c["site"], "clip": c["clip"], "track_id": c["track_id"],
               "time": hms_iso(c["t0"]), "dt_s": round(c["t0"] - qs["t0"], 1), "adj": c["adj"], "crop": c["crop"], "decision": d,
               "likelihood": lik, "read": bool(r), "read_status": status, "via": c.get("via"), **pfmt(r)}
        row["combined"] = round(lik * (row.get("plate_conf") or 0), 3) if row.get("plate") else None
        rows.append(row)
        if not r:
            unread.append(c)
    if L:                                          # read the plates of the likeliest unread sightings now
        out["queued"] = sum(L.queue_plate(c["camera"], c["track_id"]) for c in unread[:4])
    agree = {}
    for r in rows:
        if r.get("plate"):
            agree.setdefault(r["plate"], []).append(r["short"])
    for r in rows:
        r["agree"] = agree.get(r.get("plate"), []) if r.get("plate") else []
    rows.sort(key=lambda r: (-(r["combined"] or 0), -r["adj"]))
    out["candidates"] = rows[:10]
    out["note"] = ("Re-ID likelihood is the share of best matches at this score that were right on the 9 Oct verified steps. "
                   "Combined is that times the plate read's confidence. Confirm both the vehicle and the plate before a fine.")
    return out


# ---------------------------------------------------------------- vehicles seen on the most cameras
DEMO_RANK_HIGH = 0.0                          # CSLS; on the test car 74% of the cameras it counts are on its route (4 Dec)
RANKED = APP / "app" / "data" / "reid_ranked_demo.json"
_rank_job = {"thread": None}


def _rank_demo():
    t, emb = D.index()
    R = demo_reid()
    idx = np.where(R["scope"])[0]
    sights = [{"camera": R["cams"][i], "site": R["site"][R["cams"][i]], "t0": float(R["T"][i]), "t1": float(R["T"][i])} for i in idx]
    rows = reid_graph.rank_vehicles(ROAD, sights, emb[R["rows"][idx]], DEMO_RANK_HIGH)
    out = []
    for n, conf, k, best in rows:
        i = int(idx[k])
        crop = R["crops"][i]
        out.append({"camera": R["cams"][i], "short": norm_cam(R["cams"][i]), "clip": R["clips"][i], "track_id": R["tids"][i], "cls": "car",
                    "time": hms_iso(R["T"][i]), "crop": file_url(REID / crop) if crop else None, "n_cams": n, "conf": round(conf, 3),
                    "likelihood": reid_likelihood(conf), "cams": [{"short": norm_cam(c), "adj": round(a, 3)} for c, a in sorted(best.items(), key=lambda kv: -kv[1])]})
    RANKED.write_text(json.dumps({"status": "ready", "high": DEMO_RANK_HIGH, "vehicles": out, "computed_at": datetime.now().isoformat(timespec="seconds")}))


def api_reid_ranked(q):
    """Vehicles seen on the most cameras with a high-confidence Re-ID match, then by confidence."""
    if (L := live_session(q)) is not None:
        return L.ranked() if L else live.NO_SESSION
    if RANKED.exists():
        return jload(RANKED)
    if not (_rank_job["thread"] and _rank_job["thread"].is_alive()):
        _rank_job["thread"] = threading.Thread(target=_rank_demo, daemon=True)
        _rank_job["thread"].start()
    return {"status": "computing", "vehicles": [], "high": DEMO_RANK_HIGH}


# ---------------------------------------------------------------- operator verdicts on Re-ID matches
def links_db():
    con = db()
    con.execute("""create table if not exists reid_links(scope text, a text, b text, decision text, decided_at text,
        primary key(scope, a, b))""")
    return con


def reid_scope(q):
    L = live_session(q)
    return f"live:{L.id}" if L else "demo"


def link_decisions(scope, k):
    """Verdicts on matches of sighting k (either direction): other key -> "same" | "bridge" | "different"."""
    with links_db() as con:
        rows = con.execute("select a, b, decision from reid_links where scope=? and (a=? or b=?)", (scope, k, k)).fetchall()
    return {(b if a == k else a): d for a, b, d in rows}


def api_reid_confirm(q, body):
    """POST {query: {camera, clip, track}, match: {...}, decision: same | different | clear, live}."""
    qa, mb = body.get("query") or {}, body.get("match") or {}
    a, b = (f"{x['camera']}|{x['clip']}|{int(x['track'])}" for x in (qa, mb))
    a, b = sorted((a, b))
    d = body.get("decision")
    if d not in ("same", "bridge", "different", "clear"):
        return {"error": "decision must be same, bridge, different or clear"}, 400
    scope = reid_scope(body)
    with links_db() as con:
        if d == "clear":
            con.execute("delete from reid_links where scope=? and a=? and b=?", (scope, a, b))
        else:
            con.execute("insert or replace into reid_links values(?,?,?,?,?)", (scope, a, b, d, datetime.now().isoformat(timespec="seconds")))
    return {"ok": True, "decision": d}


def api_reid_links(q):
    k = f"{q['camera']}|{q['clip']}|{int(q['track'])}"
    return {"key": k, "decisions": link_decisions(reid_scope(q), k)}


def api_reid_trail(q):
    """Where this vehicle went: the best road-possible chain of Re-ID sightings through it, for the map.
    The operator's verdicts are applied; confirmed=1 gives the trail of confirmed sightings only."""
    if (L := live_session(q)) is not None:
        if not L:
            return live.NO_SESSION
        return L.trail(q, link_decisions(reid_scope(q), f"{q['camera']}|{q['clip']}|{int(q['track'])}"))
    qk = f"{q['camera']}|{q['clip']}|{int(q['track'])}"
    qs, cands, V, qv = demo_candidates(q["camera"], q["clip"], int(q["track"]), with_vectors=True, extra=confirmed_bridges("demo", qk))
    if qs is None:
        return {"error": "This track is not in the Re-ID index (too few usable crops)."}, 404
    br = bridged(q, qs, cands, V, qv, False)
    qc = track_crops(q["camera"], q["clip"], int(q["track"]), limit=1)
    if qc:
        qs["crop"] = file_url(qc[0])
    tune = {k: float(q[k]) for k in ("floor", "margin") if q.get(k)}       # for evaluation scripts
    out = reid_graph.build(ROAD, qs, cands, decisions=link_decisions("demo", reid_graph.key(qs)), confirmed_only=q.get("confirmed") == "1", **tune)
    for s in out["stops"]:
        s["time"] = hms_iso(s["t0"])
    out.update(live=False, indexed=int(demo_reid()["scope"].sum()), time_basis="camera time", bridging=br,
               model="Occurra (frozen SigLIP2 NaFlex, 512-d), 9 Oct index")
    return out


def violation_cases():
    s = settings()
    fine, limit, need = s["fine_above_kmh"], s["speed_limit_kmh"], s["min_seconds_over"]
    with db() as con:
        reviews = {r[0]: {"decision": r[1], "plate_text": r[2], "notes": r[3], "decided_at": r[5]} for r in con.execute("select * from reviews")}
    cases = []
    for f in SPEED.glob("*/*.json"):
        sp = speed_file(f.parent.name, f.stem)
        cam, clip = sp["camera"], sp["clip_stem"]
        try:
            start, basis, verified = D.clip_start(cam, clip)
        except KeyError:
            continue
        cal = calibration_of(cam)
        for t in sp["tracks"]:
            good = [x for x in t["seconds"] if x[2] >= 3 and x[3] < 0.5 and len(x) >= 6
                    and x[4] >= s["min_box_h_px"] and x[5] <= s["max_dist_m"]]   # far-field gate
            over = [x for x in good if x[1] > fine]
            if len(over) < need:
                continue
            cid = f"{norm_cam(cam)}:{clip}:{t['track_id']}"
            when = start + timedelta(seconds=t["first_s"])
            cases.append({"case_id": cid, "camera": cam, "short": norm_cam(cam), "clip": clip, "track_id": t["track_id"], "cls": t["cls"],
                          "site_id": D.cam.get(cam, {}).get("site_id"), "time": when.isoformat(timespec="seconds"), "clock_basis": basis,
                          "first_s": t["first_s"], "last_s": t["last_s"], "v_peak2": t["v_peak2"], "v_max": t["v_max"],
                          "seconds_over": len(over), "calibration": cal["status"], "calibration_trusted": cal["trusted"],
                          "review": reviews.get(cid)})
    # the Codex-prepared S51 case is listed even though its video speed is under the threshold
    v14 = V1 / "cases" / "V-014.json"
    if v14.exists():
        c = jload(v14)
        cam, clip, tid = c["track_key"]
        start, basis, verified = D.clip_start(cam, clip)
        sp = speed_file(cam, clip)
        t = sp["by_track"].get(tid) if sp else None
        cases.append({"case_id": "V-014", "camera": cam, "short": norm_cam(cam), "clip": clip, "track_id": tid, "cls": "car",
                      "site_id": c.get("site_id"), "time": (start + timedelta(seconds=c["track_start_pts_s"])).isoformat(timespec="seconds"),
                      "clock_basis": basis, "first_s": c["track_start_pts_s"], "last_s": c["track_end_pts_s"],
                      "v_peak2": t["v_peak2"] if t else None, "v_max": t["v_max"] if t else None, "seconds_over": 0,
                      "calibration": c.get("calibration_status"), "calibration_trusted": False, "review": reviews.get("V-014"),
                      "gps_max_kmh": max(g["speed_kmh"] for g in c.get("gps_trace", [])) if c.get("gps_trace") else None,
                      "pinned": True, "note": "GPS reference case: the car was driven at 50.5–53.5 km/h past this camera."})
    cases += helmet_cases(reviews)
    cases.sort(key=lambda x: (not x.get("pinned"), x.get("kind") == "helmet", -(x["v_peak2"] or x.get("helmet_conf") or 0)))   # helmet: surest first
    return cases


HELMET = APP / "app" / "data" / "helmet"


def helmet_file(cam, clip):
    p = HELMET / cam / f"{clip}.json"
    return jload(p) if p.exists() else None


def helmet_cases(reviews):
    """Motorcycle riders without a helmet, from app/prep/helmet_batch.py over the dense-tracked recordings."""
    out = []
    for f in HELMET.glob("*/*.json"):
        d = jload(f)
        cam, clip = d["camera"], d["clip"]
        try:
            start, basis, _ = D.clip_start(cam, clip)
        except KeyError:
            continue
        for t in d["tracks"]:
            if t["state"] != "no_helmet":
                continue
            cid = f"H:{norm_cam(cam)}:{clip}:{t['track_id']}"
            ev = t.get("evidence") or {}
            out.append({"case_id": cid, "kind": "helmet", "camera": cam, "short": norm_cam(cam), "clip": clip, "track_id": t["track_id"], "cls": "motorcycle",
                        "site_id": D.cam.get(cam, {}).get("site_id"), "time": (start + timedelta(seconds=t["first_s"])).isoformat(timespec="seconds"),
                        "clock_basis": basis, "first_s": t["first_s"], "last_s": t["last_s"], "v_peak2": None, "v_max": None, "seconds_over": 0,
                        "helmet_conf": t["conf"], "frames_without": t["frames_without"], "checked": t["checked"],
                        "calibration": "not needed", "calibration_trusted": True, "review": reviews.get(cid),
                        "crop": file_url(ev["jpg"]) if ev.get("jpg") else None})
    return out


def api_violations(q):
    if (L := live_session(q)) is not None and not L:
        return live.NO_SESSION
    cases = L.cases() if L else violation_cases()
    s = settings()
    return {"settings": s, "rule": f"Candidate when at least {s['min_seconds_over']} well-fitted seconds are above {s['fine_above_kmh']} km/h. Fines need a trusted calibration and a confirmed plate.",
            "cases": cases, "counts": {"total": len(cases), "trusted_calibration": sum(c["calibration_trusted"] for c in cases),
                                       "reviewed": sum(1 for c in cases if c["review"])}}


def api_review(q, body):
    cid = body.get("case_id")
    decision = body.get("decision")
    if decision not in ("issue", "reject", "needs_evidence"):
        return {"error": "decision must be issue, reject or needs_evidence"}, 400
    L = live_session(body)
    case = next((c for c in (L.cases() if L else violation_cases()) if c["case_id"] == cid), None)
    if not case:
        return {"error": "unknown case"}, 404
    plate = re.sub(r"[^A-Z0-9]", "", (body.get("plate_text") or "").upper())
    src = body.get("plate_source") or None             # {camera, clip, track, plate_crop, crop}: where the plate was read
    other_cam = bool(src) and (src.get("camera"), src.get("clip"), int(src.get("track") or -1)) != (case["camera"], case["clip"], int(case["track_id"]))
    if decision == "issue":
        blockers = fine_blockers(case, plate, bool(body.get("plate_verified")), other_cam, bool(body.get("reid_confirmed")))
        if case.get("kind") == "helmet" and not body.get("helmet_confirmed"):
            blockers.append("Confirm on the footage that the rider has no helmet.")
        if blockers:
            return {"error": "Cannot issue a fine yet", "blockers": blockers}, 409
    now = datetime.now().isoformat(timespec="seconds")
    with db() as con:
        con.execute("insert or replace into reviews values(?,?,?,?,?,?)", (cid, decision, plate, body.get("notes", ""), "operator", now))
        if decision == "issue":
            con.execute("""create table if not exists challans(case_id text primary key, scope text, plate_text text, plate_source text,
                reid_confirmed int, plate_verified int, vehicle_crop text, plate_crop text, case_json text, issued_at text)""")
            con.execute("insert or replace into challans values(?,?,?,?,?,?,?,?,?,?)",
                        (cid, reid_scope(body), plate, json.dumps(src), int(bool(body.get("reid_confirmed"))), int(bool(body.get("plate_verified"))),
                         body.get("vehicle_crop") or case.get("crop"), (src or {}).get("plate_crop"), json.dumps(case, default=str), now))
    if other_cam and body.get("reid_confirmed"):     # the operator's "same vehicle" also goes into the Re-ID verdicts
        api_reid_confirm(q, {"query": {"camera": case["camera"], "clip": case["clip"], "track": case["track_id"]},
                             "match": {"camera": src["camera"], "clip": src["clip"], "track": src["track"]}, "decision": "same", "live": body.get("live")})
    return {"ok": True, "case_id": cid, "decision": decision, "challan": f"/api/challan?case_id={quote(cid)}" if decision == "issue" else None}


def fine_blockers(case, plate, plate_verified=False, other_cam=False, reid_confirmed=False):
    b = []
    if not case["calibration_trusted"]:
        b.append(f"Speed calibration for {case['short']} is {case['calibration'] or 'missing'}, not GPS-checked: its speed cannot support a fine.")
    if not plate:
        b.append("No number plate.")
    elif not plate_verified:
        b.append("Confirm that you checked the plate text against the plate image.")
    if other_cam and not reid_confirmed:
        b.append("The plate comes from another camera: confirm that it is the same vehicle.")
    return b


def challan_html(cid):
    with db() as con:
        try:
            r = con.execute("select * from challans where case_id=?", (cid,)).fetchone()
        except sqlite3.OperationalError:
            r = None
    if not r:
        return None
    _, scope, plate, src, reid_ok, plate_ok, vcrop, pcrop, case_json, issued = r
    c, src = json.loads(case_json), json.loads(src) if src else None
    e = lambda x: str(x if x is not None else "").replace("&", "&amp;").replace("<", "&lt;")  # noqa: E731
    s = settings()
    site = D.sites.get(c.get("site_id") or "", {}).get("name") or ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>e-Challan {e(cid)}</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;color:#111;background:#fff;margin:0}} .page{{max-width:820px;margin:28px auto;padding:28px 32px;border:1px solid #ccc}}
h1{{font-size:22px;margin:0 0 2px}} .k{{color:#555;font-size:13px}} table{{border-collapse:collapse;width:100%;margin:16px 0}} td{{padding:6px 8px;border-bottom:1px solid #e3e3e3;vertical-align:top}} td:first-child{{color:#555;width:38%}}
.ph{{display:grid;grid-template-columns:1.4fr 1fr;gap:14px;margin-top:10px}} figure{{margin:0}} figure img{{width:100%;border:1px solid #ccc;background:#000;max-height:300px;object-fit:contain}} figcaption{{font-size:12.5px;color:#555;margin-top:4px}}
.plate{{font:800 26px/1 ui-monospace,monospace;letter-spacing:.06em;border:2px solid #111;padding:6px 12px;display:inline-block}} .foot{{margin-top:18px;font-size:12.5px;color:#555}} @media print{{button{{display:none}} .page{{border:0;margin:0}}}}</style></head>
<body><div class="page"><button onclick="print()" style="float:right">Print</button><h1>e-Challan: {'riding without a helmet' if c.get('kind') == 'helmet' else 'over-speeding'}</h1><div class="k">Safe City Anchorage, Naval Anchorage, Islamabad. Reference {e(cid)}</div>
<p><span class="plate">{e(plate)}</span></p>
<table>{f"<tr><td>Offence</td><td>Riding a motorcycle without a helmet: a bare head in {e(c.get('frames_without'))} of {e(c.get('checked'))} checked frames (helmet model {e(round((c.get('helmet_conf') or 0) * 100))}% sure), confirmed on the footage by the operator</td></tr>" if c.get('kind') == 'helmet' else f"<tr><td>Offence</td><td>Over the {s['fine_above_kmh']:g} km/h threshold for {e(c.get('seconds_over'))} measured seconds (limit {s['speed_limit_kmh']:g} km/h)</td></tr><tr><td>Measured speed</td><td>{e(round(c.get('v_peak2') or c.get('v_max') or 0, 1))} km/h (second-highest second), highest {e(round(c.get('v_max') or 0, 1))} km/h</td></tr>"}
<tr><td>Where</td><td>Camera {e(c.get('short'))}, site {e(c.get('site_id'))} {e(site)}</td></tr>
<tr><td>When</td><td>{e((c.get('time') or '').replace('T', ' '))} camera time ({e(c.get('clock_basis'))})</td></tr>
<tr><td>Vehicle</td><td>{e(c.get('cls') or 'vehicle')}, track {e(c.get('track_id'))} in recording {e(c.get('clip'))}</td></tr>
{'' if c.get('kind') == 'helmet' else f"<tr><td>Speed calibration</td><td>{e(c.get('calibration'))}</td></tr>"}
<tr><td>Number plate</td><td>{'Read on camera ' + e(src.get('short') or src.get('camera')) + ' at ' + e((src.get('time') or '')[11:19]) + ', linked to this vehicle by Re-ID' + (' and confirmed by the operator' if reid_ok else '') if src and src.get('camera') != c.get('camera') else 'Read on the same camera'}; plate text checked against the image by the operator: {'yes' if plate_ok else 'no'}</td></tr>
<tr><td>Issued</td><td>{e(issued.replace('T', ' '))} by operator</td></tr></table>
<div class="ph"><figure>{f'<img src="{e(vcrop)}" alt="Vehicle at the violation">' if vcrop else '<p>No vehicle photo</p>'}<figcaption>The vehicle at the violation, camera {e(c.get('short'))}</figcaption></figure>
<figure>{f'<img src="{e(pcrop)}" alt="Number plate">' if pcrop else '<p>No plate photo</p>'}<figcaption>Number plate{(' from camera ' + e(src.get('short') or src.get('camera'))) if src else ''}</figcaption></figure></div>
<p class="foot">Evidence: the original recordings and the analysis are kept with this reference. Speeds are from the camera's calibration; camera clocks are not yet verified against GPS.</p></div></body></html>"""


def api_stats(q):
    if (L := live_session(q)) is not None:
        return L.stats_live() if L else live.NO_SESSION
    agg = V1 / "aggregates"
    t5 = pl.read_parquet(agg / "tracks_5min.parquet")
    gates = pl.read_parquet(agg / "gate_rates.parquet").to_dicts()
    cov = pl.read_parquet(agg / "coverage_half_hour.parquet").drop("clip_stems").to_dicts()
    by_bin = (t5.filter(pl.col("on_operator_graph")).group_by("bin_start_local", "class").agg(pl.col("track_count").sum())
              .sort("bin_start_local").to_dicts())
    by_cam = (t5.filter(pl.col("on_operator_graph")).group_by("camera").agg(pl.col("track_count").sum(), pl.col("covered_seconds").sum())
              .sort("track_count", descending=True).to_dicts())
    notes = jload(agg / "notes.json") if (agg / "notes.json").exists() else {}
    sp = []
    for f in SPEED.glob("*/*.json"):
        d = speed_file(f.parent.name, f.stem)
        for t in d["tracks"]:
            if t["v_peak2"] is not None:
                sp.append((norm_cam(d["camera"]), t["cls"], t["v_peak2"], d["calibration"]["status"]))
    return {"tracks_by_bin": by_bin, "tracks_by_camera": by_cam, "gates": gates, "coverage": cov, "notes": notes,
            "speeds": sp, "clock_basis": "file clock (uncorrected filename + PTS)"}


# ---------------------------------------------------------------- traffic history: any range, and export
_arch: dict = {}


def archive():
    """The batch traffic archive (tracks per 5 minutes per camera and class, footage per half hour), loaded once."""
    if not _arch:
        agg = V1 / "aggregates"
        t5 = pl.read_parquet(agg / "tracks_5min.parquet").filter(pl.col("on_operator_graph"))
        t5 = t5.with_columns(pl.col("bin_start_local").str.to_datetime("%Y-%m-%dT%H:%M:%S").alias("t"))
        cov = pl.read_parquet(agg / "coverage_half_hour.parquet").drop("clip_stems").filter(pl.col("on_operator_graph"))
        cov = cov.with_columns(pl.col("bin_start_local").str.to_datetime("%Y-%m-%dT%H:%M:%S").alias("t"))
        _arch.update(t5=t5, cov=cov, first=t5["t"].min(), last=t5["t"].max() + timedelta(minutes=5))
    return _arch


def parse_range(q):
    t_from = datetime.fromisoformat(q.get("from") or "2026-10-09T00:00:00")
    t_to = datetime.fromisoformat(q.get("to") or (t_from + timedelta(days=1)).isoformat())
    if t_to <= t_from:
        raise ValueError("The end of the range must be after its start.")
    if t_to - t_from > timedelta(days=93):
        raise ValueError("Pick a range of at most three months.")
    span = (t_to - t_from).total_seconds()
    bin_s = int(q.get("bin") or (300 if span <= 6 * 3600 else 900 if span <= 36 * 3600 else 3600 if span <= 8 * 86400 else 86400))
    return t_from, t_to, bin_s


def api_stats_range(q):
    """Archive traffic between two times, binned to suit the range; bins without any footage are marked, not zero."""
    try:
        t_from, t_to, bin_s = parse_range(q)
    except ValueError as e:
        return {"error": str(e)}, 400
    A = archive()
    t5 = A["t5"].filter((pl.col("t") >= t_from) & (pl.col("t") < t_to))
    cov = A["cov"].filter((pl.col("t") >= t_from - timedelta(minutes=30)) & (pl.col("t") < t_to))
    nb = int(np.ceil((t_to - t_from).total_seconds() / bin_s))
    bins = [{"t": (t_from + timedelta(seconds=i * bin_s)).isoformat(), "car": 0, "motorcycle": 0, "bus": 0, "truck": 0, "covered_s": 0.0}
            for i in range(nb)]
    for t, cls, n in t5.select("t", "class", "track_count").iter_rows():
        i = int((t - t_from).total_seconds() // bin_s)
        if 0 <= i < nb:
            bins[i][cls] = bins[i].get(cls, 0) + n
    for t, s in cov.select("t", "covered_seconds").iter_rows():        # spread each half hour's footage over the bins it overlaps
        a, b = t, t + timedelta(minutes=30)
        for i in range(max(0, int((a - t_from).total_seconds() // bin_s)), min(nb, int(np.ceil((b - t_from).total_seconds() / bin_s)))):
            b0 = t_from + timedelta(seconds=i * bin_s)
            ov = (min(b, b0 + timedelta(seconds=bin_s)) - max(a, b0)).total_seconds()
            if ov > 0:
                bins[i]["covered_s"] += s * ov / 1800
    by_cam = (t5.group_by("camera").agg(pl.col("track_count").sum()).sort("track_count", descending=True).to_dicts())
    cov_cam = {r["camera"]: r["covered_seconds"] for r in cov.filter(pl.col("t") >= t_from).group_by("camera").agg(pl.col("covered_seconds").sum()).to_dicts()}
    days = {}
    for b in bins:
        d = days.setdefault(b["t"][:10], {"day": b["t"][:10], "tracks": 0, "covered_h": 0.0})
        d["tracks"] += b["car"] + b["motorcycle"] + b["bus"] + b["truck"]
        d["covered_h"] += b["covered_s"] / 3600
    return {"from": t_from.isoformat(), "to": t_to.isoformat(), "bin_s": bin_s, "bins": bins,
            "by_camera": [{"camera": r["camera"], "short": norm_cam(r["camera"]), "site_id": site_of(r["camera"]), "tracks": r["track_count"],
                           "covered_h": round(cov_cam.get(r["camera"], 0) / 3600, 2)} for r in by_cam],
            "days": list(days.values()), "total": int(t5["track_count"].sum() or 0), "camera_hours": round(sum(cov_cam.values()) / 3600, 1),
            "archive": {"first": A["first"].isoformat(), "last": A["last"].isoformat()},
            "clock_basis": "file clock (uncorrected filename + PTS)"}


def api_stats_export(q):
    """CSV download: archive counts per bin, camera and class for a range, or one row per vehicle of the live session."""
    import csv
    import io
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    if q.get("what") == "live_vehicles":
        L = live.current
        if not L:
            return None
        w.writerow(["session", "camera", "site", "class", "first_seen", "last_seen", "moving", "peak_kmh_2nd", "alert_level",
                    "plate", "plate_status", "track_id", "recording"])
        for (cam, tid), t in sorted(L.tracks.items(), key=lambda kv: kv[1]["s"] + kv[1]["first"]):
            p = t.get("plate") or {}
            w.writerow([L.id, cam, site_of(cam), t["cls"], live.iso(t["s"] + t["first"]), live.iso(t["s"] + t["last"]), t["moved"],
                        live.peak2(t["secs"]), t["level"], p.get("plate_text") or "", t.get("plate_status") or "", tid, t["clip"]])
        return buf.getvalue(), f"safecity_live_{L.id}_vehicles.csv"
    t_from, t_to, bin_s = parse_range(q)
    bin_s = int(q.get("bin") or bin_s)
    t5 = archive()["t5"].filter((pl.col("t") >= t_from) & (pl.col("t") < t_to))
    t5 = t5.with_columns(((pl.col("t") - pl.lit(t_from)).dt.total_seconds() // bin_s).cast(pl.Int64).alias("i"))
    g = t5.group_by("i", "camera", "class").agg(pl.col("track_count").sum()).sort("i", "camera", "class")
    w.writerow(["bin_start", "bin_end", "camera", "site", "class", "tracks", "clock_basis"])
    for i, cam, cls, n in g.iter_rows():
        a = t_from + timedelta(seconds=int(i) * bin_s)
        w.writerow([a.isoformat(), (a + timedelta(seconds=bin_s)).isoformat(), cam, site_of(cam), cls, n, "file clock"])
    return buf.getvalue(), f"safecity_traffic_{t_from:%Y%m%d-%H%M}_{t_to:%Y%m%d-%H%M}.csv"


def api_status(q):
    if (L := live_session(q)) is not None:
        return {"live": live.status(), "anpr": anpr_bridge.status()}
    def j(p):
        try:
            return jload(p)
        except Exception:
            return None
    dense_p = j(V1 / "dense_progress.json") or {}
    proxies = j(V1 / "proxies.json") or {}
    sp_files = list(SPEED.glob("*/*.json"))
    return {"dense": {k: dense_p.get(k) for k in ("status", "completed_count", "planned_count", "aggregate_sampled_fps")},
            "proxies": {"planned": proxies.get("planned"), "completed": len(proxies.get("completed", [])), "failures": proxies.get("failures", [])},
            "speed": {"clips_done": len(sp_files), "clips_with_dense": len(D.dense)},
            "anpr": anpr_bridge.status(), "chunks_cached": len(list(media.CACHE.glob("*.mp4"))) if media.CACHE.exists() else 0,
            "batch": j(V1 / "batch_state.json")}


def api_settings_post(q, body):
    s = settings()
    for k in DEFAULT_SETTINGS:
        if k in body:
            v = int(body[k]) if k == "min_seconds_over" else float(body[k])
            if not (0 < v < 2000):
                return {"error": f"{k} out of range"}, 400
            s[k] = v
    if s["fine_above_kmh"] < s["speed_limit_kmh"]:
        return {"error": "The fine threshold must be at or above the limit."}, 400
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(s, indent=1))
    return s


def api_anpr(q, body):
    if (L := live_session(body)) is not None:
        return L.plate_now(body["camera"], int(body["track"])) if L else live.NO_SESSION
    cam, clip, tid = body["camera"], body["clip"], int(body["track"])
    k = D.clip.get((cam, clip))
    if not k:
        return {"error": "unknown clip"}, 404
    df = dense(cam, clip)
    r = df.filter(pl.col("track_id") == tid).sort("elapsed_s")
    boxes = [list(x) for x in r.select("elapsed_s", "x1", "y1", "x2", "y2").iter_rows()]
    res, code = anpr_bridge.run(cam, clip, tid, Path(k["source"]), boxes)
    return res, code


# ---------------------------------------------------------------- plates and watchlist
WATCHLIST = APP / "app" / "data" / "watchlist.json"


def _edit_le1(a, b):
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) <= 1
    if len(a) > len(b):
        a, b = b, a
    return any(b[:i] + b[i + 1:] == a for i in range(len(b)))


def plate_reads():
    out = []
    for f in anpr_bridge.CACHE.glob("*/*/*.json"):
        try:
            d = json.loads(f.read_text())
        except Exception:
            continue
        cam, clip, tid = f.parent.parent.name, f.parent.name, int(f.stem)
        try:
            start, basis, _ = D.clip_start(cam, clip)
            when = (start + timedelta(seconds=d.get("best_plate_t") or 0)).isoformat(timespec="seconds")
        except KeyError:
            when, basis = None, None
        out.append({"camera": cam, "short": norm_cam(cam), "clip": clip, "track_id": tid, "plate": d.get("plate_text"),
                    "best_guess": d.get("best_guess"), "confidence": d.get("confidence"), "status": d.get("status"),
                    "n_reads": d.get("n_reads"), "time": when, "clock_basis": basis,
                    "crop": file_url(d["best_plate_png"]) if d.get("best_plate_png") else None})
    return out


def api_plates(q):
    term = re.sub(r"[^A-Z0-9]", "", (q.get("q") or "").upper())
    L = live_session(q)
    if L is not None and not L:
        return live.NO_SESSION
    reads = L.plate_reads() if L else plate_reads()
    hits = [r for r in reads if r["plate"] and (not term or term in r["plate"] or _edit_le1(term, r["plate"]))]
    hits.sort(key=lambda r: (-(r["confidence"] or 0)))
    return {"query": term, "tracks_read": len(reads), "with_plate": sum(1 for r in reads if r["plate"]),
            "confirmed": sum(1 for r in reads if r["status"] == "confirmed"), "results": hits[:200]}


def _watch():
    return json.loads(WATCHLIST.read_text()) if WATCHLIST.exists() else []


def api_watchlist(q):
    L = live_session(q)
    reads = [r for r in (L.plate_reads() if L else ([] if L is not None else plate_reads())) if r["plate"]]
    items = []
    for w in _watch():
        m = [r for r in reads if _edit_le1(w["plate"], r["plate"])]
        items.append({**w, "hits": sorted(m, key=lambda r: r["time"] or "")})
    return {"items": items, "note": "A hit is a plate read within one character of the listed plate; confirm it on the footage."}


def api_watchlist_post(q, body):
    plate = re.sub(r"[^A-Z0-9]", "", (body.get("plate") or "").upper())
    if not 3 <= len(plate) <= 10:
        return {"error": "A plate has 3 to 10 letters and digits."}, 400
    items = [w for w in _watch() if w["plate"] != plate]
    if not body.get("remove"):
        items.append({"plate": plate, "note": (body.get("note") or "")[:120], "added": datetime.now().isoformat(timespec="seconds")})
    WATCHLIST.write_text(json.dumps(items, indent=1))
    return api_watchlist({"live": body.get("live")})


ROUTES_GET = {"/api/bootstrap": api_bootstrap, "/api/cameras": api_cameras, "/api/boxes": api_boxes, "/api/track": api_track,
              "/api/identities": api_identities, "/api/montage": api_montage, "/api/search/track": api_search_track,
              "/api/violations": api_violations, "/api/stats": api_stats, "/api/status": api_status,
              "/api/settings": lambda q: settings(), "/api/plates": api_plates, "/api/watchlist": api_watchlist,
              "/api/live/status": lambda q: live.status(), "/api/live/poll": live.poll,
              "/api/live/recent": lambda q: {"vehicles": live.current.recent() if live.current else []},
              "/api/reid/trail": api_reid_trail, "/api/reid/links": api_reid_links, "/api/case/plates": api_case_plates, "/api/reid/ranked": api_reid_ranked, "/api/telemetry": lambda q: telemetry.snapshot(live.current),
              "/api/stats/range": api_stats_range,
              "/api/live/models": lambda q: live.current.models_view() if live.current else live.NO_SESSION}
ROUTES_POST = {"/api/watchlist": api_watchlist_post, "/api/review": api_review, "/api/settings": api_settings_post, "/api/anpr": api_anpr,
               "/api/live/start": lambda q, b: live.start(D, b, settings()), "/api/live/stop": lambda q, b: live.stop(),
               "/api/live/models": lambda q, b: live.set_models(b), "/api/reid/confirm": api_reid_confirm}


class Handler(BaseHTTPRequestHandler):
    server_version = "SafeCityAnchorage/1"

    def log_message(self, fmt, *args):
        if "/api/" in (args[0] if args else ""):
            sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % args))

    def send_json(self, obj, code=200):
        body = json.dumps(obj, separators=(",", ":"), default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path: Path, ctype=None, cache="no-store"):
        size = path.stat().st_size
        ctype = ctype or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        if rng and (m := re.match(r"bytes=(\d*)-(\d*)", rng)):
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
            else:
                start = size - int(m.group(2))
            end = min(end, size - 1)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                buf = f.read(min(1 << 20, left))
                if not buf:
                    break
                try:
                    self.wfile.write(buf)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    return
                left -= len(buf)

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path in ROUTES_GET:
                res = ROUTES_GET[u.path](q)
                code = 200
                if isinstance(res, tuple):
                    res, code = res
                return self.send_json(res, code)
            if u.path == "/api/challan":
                html = challan_html(q.get("case_id", ""))
                if html is None:
                    return self.send_json({"error": "No e-Challan has been issued for this case."}, 404)
                b = html.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                return self.wfile.write(b)
            if u.path == "/api/stats/export":
                try:
                    res = api_stats_export(q)
                except ValueError as e:
                    return self.send_json({"error": str(e)}, 400)
                if res is None:
                    return self.send_json(live.NO_SESSION[0], 409)
                body, name = res[0].encode("utf-8-sig"), res[1]
                self.send_response(200)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition", f'attachment; filename="{name}"')
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                return self.wfile.write(body)
            if u.path == "/api/video":
                k = D.clip.get((q["camera"], q["clip"]))
                if not k:
                    return self.send_json({"error": "unknown clip"}, 404)
                out = media.chunk(Path(k["source"]), float(q.get("t0", 0)), min(float(q.get("dur", 20)), 120.0))
                return self.send_file(out, "video/mp4", cache="private, max-age=86400")
            if u.path == "/api/frame.jpg":
                k = D.clip.get((q["camera"], q["clip"]))
                img = media.frame_at(Path(k["source"]), float(q["t"]), int(q.get("w", 1280)))
                ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 88])
                body = buf.tobytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                return self.wfile.write(body)
            if u.path == "/api/file":
                p = Path(q["path"]).resolve()
                if not any(p.is_relative_to(r.resolve()) for r in ALLOWED_FILE_ROOTS) or p.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
                    return self.send_json({"error": "not allowed"}, 403)
                if not p.exists():
                    return self.send_json({"error": "missing"}, 404)
                return self.send_file(p, cache="private, max-age=3600")
            # static web app
            rel = u.path.lstrip("/") or "index.html"
            p = (WEB / rel).resolve()
            if not p.is_relative_to(WEB.resolve()) or not p.is_file():
                p = WEB / "index.html"
            return self.send_file(p)
        except KeyError as e:
            return self.send_json({"error": f"missing parameter {e}"}, 400)
        except Exception as e:  # report, never crash the server
            traceback.print_exc()
            return self.send_json({"error": str(e)}, 500)

    def do_POST(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}") if n else {}
            if u.path in ROUTES_POST:
                res = ROUTES_POST[u.path](q, body)
                code = 200
                if isinstance(res, tuple):
                    res, code = res
                return self.send_json(res, code)
            return self.send_json({"error": "not found"}, 404)
        except Exception as e:
            traceback.print_exc()
            return self.send_json({"error": str(e)}, 500)


def reviews_by_id():
    with db() as con:
        return {r[0]: {"decision": r[1], "plate_text": r[2], "notes": r[3], "decided_at": r[5]} for r in con.execute("select * from reviews")}


def main():
    global D, ROAD
    port =int(sys.argv[1]) if len(sys.argv) > 1 else 8770
    t = time.time()
    D = Data()
    ROAD = reid_graph.RoadGraph(V1 / "graph.json", WEB / "data" / "map" / "streets.geojson")
    live.init(norm_cam=norm_cam, calibration_of=calibration_of, file_url=file_url, settings=settings, reviews=reviews_by_id,
              watchlist=_watch, edit_le1=_edit_le1, road=ROAD, site_of=site_of, reid_likelihood=reid_likelihood, bridged=bridged)
    telemetry.start()
    threading.Thread(target=anpr_bridge.status, daemon=True).start()   # the plate-model check takes ~5 s on the GPU: do it before the first page asks
    print(f"data loaded in {time.time() - t:.1f}s", flush=True)
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    print(f"Safe City Anchorage at http://127.0.0.1:{port}/", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
