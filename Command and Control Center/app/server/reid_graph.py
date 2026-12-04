"""Graph-aware Re-ID: Occurra appearance similarity, weighed by the survey road graph, chained into a trail.

Appearance alone is weak across a whole day: one camera holds hundreds of tracks, and the best impostor often
scores as high as the true match. The road graph adds what a car can physically do:
  - hard rule: a car cannot reach camera B from camera A faster than V_MAX over the road distance between
    their sites (camera clocks may disagree by CLOCK_TOL);
  - soft rule: the longer the gap beyond a normal drive (road distance at V_TYPICAL, plus a minute), the less
    likely the match: LAMBDA per 10 extra minutes is taken off the similarity. Cars do stop, so this is a
    penalty, not a cut-off.
Measured on the 218 consecutive camera-to-camera steps of the verified 9 Oct identities, the right match comes
first at its camera 45% of the time on appearance alone, and 70% with the road graph (LAMBDA 0.2).

A trail is the best time-ordered chain of sightings through the query vehicle that forms one trip: every step is
possible on the road graph and no longer than a normal drive plus JOURNEY_GAP, every stop scores its adjusted
similarity above FLOOR, and no other vehicle at that camera around that time looks nearly as alike (MARGIN).
Measured on the test car's 38 indexed sightings (M00), counting a stop right when it is the car at that camera
within 20 s: 63% of trail stops are right and half of its route within 10 minutes is found; appearance alone in
the same window gets 50% right. Every stop is a lead to confirm on the footage.
Used by demo mode (the 9 Oct index) and live mode (the session's own index) in the same way.
"""
import heapq
import json
import math
from pathlib import Path

import numpy as np

V_MAX = 100 / 3.6      # m/s: faster than anyone drives between two cameras inside the society
V_TYPICAL = 25 / 3.6   # m/s: a normal drive between cameras, junctions included
CLOCK_TOL = 5          # s two camera clocks may disagree by (overlay-aligned clocks: 90% within 4 s)
LAMBDA = 0.2           # similarity taken off per 10 minutes beyond a normal drive
FLOOR = 0.72           # adjusted similarity a trail stop must beat (tuned on the test car's route)
SAME_SITE_GRACE = 20   # s: two cameras at one site normally see a passing car within this of each other
SAME_SITE_LAMBDA = 0.1 # similarity taken off per minute beyond that, up to SAME_SITE_CAP (then LAMBDA's rule applies)
SAME_SITE_CAP = 0.15
JOURNEY_GAP = 300    # s beyond a normal drive allowed between two consecutive trail stops
MARGIN = 0.03         # trail stops: no other vehicle at that camera within AMBIGUOUS_S may score this close
AMBIGUOUS_S = 120
MAX_STOPS = 14


class RoadGraph:
    """Shortest road distances between survey sites, from graph.json edges and the map's street links."""

    def __init__(self, graph_json: Path, streets_geojson: Path | None = None):
        g = json.loads(Path(graph_json).read_text(encoding="utf-8"))
        self.sites = {n["site_id"]: n for n in g["nodes"]}
        adj: dict[str, dict[str, float]] = {}

        def link(a, b, d):
            if not a or not b or a == b or d is None:
                return
            adj.setdefault(a, {})[b] = min(d, adj.get(a, {}).get(b, math.inf))
            adj.setdefault(b, {})[a] = min(d, adj.get(b, {}).get(a, math.inf))
        for e in g["edges"]:
            link(e["from"], e["to"], e.get("distance_m"))
        if streets_geojson and Path(streets_geojson).exists():
            for f in json.loads(Path(streets_geojson).read_text(encoding="utf-8"))["features"]:
                p = f["properties"]
                link(p.get("from"), p.get("to"), p.get("length_m"))
        self.adj = adj
        self.dist = {s: self._dijkstra(s) for s in adj}
        self.n_links = sum(len(v) for v in adj.values()) // 2

    def _dijkstra(self, src):
        d = {src: 0.0}
        h = [(0.0, src)]
        while h:
            du, u = heapq.heappop(h)
            if du > d.get(u, math.inf):
                continue
            for v, w in self.adj.get(u, {}).items():
                if du + w < d.get(v, math.inf):
                    d[v] = du + w
                    heapq.heappush(h, (d[v], v))
        return d

    def distance(self, a, b):
        if not a or not b:
            return None
        if a == b:
            return 0.0
        return self.dist.get(a, {}).get(b)

    @staticmethod
    def gap(x, y):
        """Seconds from x to y: from leaving x's view to entering y's (from first sightings at one site)."""
        return y["t0"] - (x["t0"] if x["site"] and x["site"] == y["site"] else x["t1"])

    def possible(self, x, y, journey=False):
        """Hard rule: could the car be at y after x? Each sighting has camera, site, t0 (first seen), t1 (last seen).
        journey: also no longer than a normal drive plus JOURNEY_GAP, so a trail is one trip, not a day of look-alikes."""
        dt = self.gap(x, y)
        if x["camera"] == y["camera"]:
            return 60 <= y["t0"] - x["t1"] <= (JOURNEY_GAP if journey else math.inf)   # the same camera twice: a separate pass
        d = self.distance(x["site"], y["site"])
        if d is None:                              # a camera off the road graph: order in time only
            return -CLOCK_TOL <= dt <= (JOURNEY_GAP + 120 if journey else math.inf)
        return d / V_MAX - CLOCK_TOL <= dt <= (d / V_TYPICAL + JOURNEY_GAP if journey else math.inf)

    def penalty(self, x, y):
        """Soft rule: similarity taken off for a gap longer than a normal drive between the two sites."""
        d = self.distance(x["site"], y["site"])
        if d is None:
            return 0.0
        gap = abs(self.gap(x, y))
        p = LAMBDA * max(0.0, gap - d / V_TYPICAL - 60) / 600
        if d == 0 and SAME_SITE_LAMBDA:          # two cameras at one site see a passing car within seconds of each other
            p = max(p, min(SAME_SITE_CAP, SAME_SITE_LAMBDA * max(0.0, gap - SAME_SITE_GRACE) / 60))
        return p


def score(graph: RoadGraph, q, cands, per_camera=2, margin=0.0):
    """Candidates possible on the road graph relative to the query, with road-adjusted similarity, best few per camera.
    With a margin, a candidate is dropped when another vehicle seen at the same camera within AMBIGUOUS_S of it
    scores within the margin of it: the camera cannot tell the two apart."""
    keep = {}
    for c in cands:
        if c["camera"] == q["camera"] and abs(c["t0"] - q["t0"]) < 60:
            continue
        a, b = (c, q) if c["t0"] < q["t0"] else (q, c)
        if not graph.possible(a, b):
            continue
        c["adj"] = round(c["cos"] - graph.penalty(a, b), 3)
        keep.setdefault(c["camera"], []).append(c)
    out = []
    for lst in keep.values():
        lst.sort(key=lambda c: -c["adj"])
        if margin:
            lst = [c for c in lst[:per_camera * 3]
                   if c.get("confirmed") or not any(o is not c and abs(o["t0"] - c["t0"]) <= AMBIGUOUS_S and o["cos"] > c["cos"] - margin for o in lst)]
        out += lst[:per_camera]
    return out


def chain(graph: RoadGraph, q, cands, floor=FLOOR):
    """Best time-ordered chain through q: every step possible on the road graph, each step scored against the
    stop before it (adjusted similarity minus the floor), so weak or far-fetched steps drop out."""
    nodes = sorted([q] + [c for c in cands if c.get("adj", c["cos"]) > floor], key=lambda c: c["t0"])
    qi = next(i for i, n in enumerate(nodes) if n is q)
    n = len(nodes)

    def w(i, j):                                   # gain of stepping from nodes[i] to nodes[j] (i earlier)
        a, b = nodes[i], nodes[j]
        other = b if a is q else a if b is q else b
        return other["cos"] - graph.penalty(a, b) - floor
    end, prev = [0.0] * n, [None] * n              # best chain ending at i (any start)
    for j in range(n):
        for i in range(j):
            if graph.possible(nodes[i], nodes[j], journey=True):
                g = end[i] + w(i, j)
                if g > end[j]:
                    end[j], prev[j] = g, i
    start, nxt = [0.0] * n, [None] * n             # best chain starting at i
    for i in range(n - 1, -1, -1):
        for j in range(i + 1, n):
            if graph.possible(nodes[i], nodes[j], journey=True):
                g = start[j] + w(i, j)
                if g > start[i]:
                    start[i], nxt[i] = g, j
    out, i = [], prev[qi]
    while i is not None and len(out) < MAX_STOPS // 2:
        out.append(nodes[i])
        i = prev[i]
    out.reverse()
    out.append(q)
    i = nxt[qi]
    while i is not None and len(out) < MAX_STOPS:
        out.append(nodes[i])
        i = nxt[i]
    for a, b in zip(out, out[1:]):                 # each stop's similarity as seen from its neighbour in the chain
        o = b if a is q else a if b is q else b
        o.setdefault("step_adj", round(o["cos"] - graph.penalty(a, b), 3))
    return out


def legs(graph: RoadGraph, stops):
    """Distance, time and implied average speed between consecutive stops."""
    out = []
    for a, b in zip(stops, stops[1:]):
        d = graph.distance(a["site"], b["site"])
        dt = graph.gap(a, b)
        out.append({"from": a["camera"], "to": b["camera"], "from_site": a["site"], "to_site": b["site"],
                    "distance_m": round(d, 1) if d is not None else None, "dt_s": round(dt, 1),
                    "kmh": round(d / dt * 3.6, 1) if d and dt > 5 else None})
    return out


def rank_vehicles(graph: RoadGraph, sights, V, high, window=900, top=300, block=256, margin=None, k_hub=10):
    """Vehicles seen on the most cameras with a clear high-confidence match.

    Score of a pair: CSLS, 2*cos - r(x) - r(y), where r is a sighting's mean similarity to its k_hub nearest other-camera
    sightings in the window. Crops that look like everything ("hubs") have a high r and lose their inflated matches.
    A camera counts when the best road-possible pair there (road penalty applied) scores >= `high` and beats every
    other vehicle at that camera by `margin`. Sorted by the number of such cameras, then by their mean cosine.
    sights: list of dicts (camera, site, t0, t1); V: their L2-normalised embeddings."""
    margin = MARGIN if margin is None else margin
    n = len(sights)
    if not n:
        return []
    order = np.argsort([s["t0"] for s in sights], kind="stable")
    T = np.array([sights[i]["t0"] for i in order])
    Vs = V[order]
    cams = np.array([sights[i]["camera"] for i in order])
    win = []
    for b0 in range(0, n, block):
        b1 = min(n, b0 + block)
        lo, hi = int(np.searchsorted(T, T[b0] - window)), int(np.searchsorted(T, T[b1 - 1] + window, "right"))
        win.append((b0, b1, lo, hi))
    r = np.zeros(n, np.float32)                   # hubness: mean of the k nearest other-camera similarities in the window
    for b0, b1, lo, hi in win:
        S = Vs[b0:b1] @ Vs[lo:hi].T
        S[cams[b0:b1, None] == cams[None, lo:hi]] = -1
        S[np.abs(T[b0:b1, None] - T[None, lo:hi]) > window] = -1
        k = min(k_hub, S.shape[1])
        r[b0:b1] = np.mean(np.partition(S, -k, axis=1)[:, -k:], axis=1)
    out = []
    for b0, b1, lo, hi in win:
        S = Vs[b0:b1] @ Vs[lo:hi].T
        C = 2 * S - r[b0:b1, None] - r[None, lo:hi]
        for rr in range(b1 - b0):
            i = b0 + rr
            q = sights[order[i]]
            top2 = {}                                     # camera -> [best, second, cos of best]
            for jj in np.nonzero(C[rr] >= high - margin)[0]:
                j = lo + int(jj)
                if cams[j] == cams[i] or abs(T[j] - T[i]) > window:
                    continue
                x = sights[order[j]]
                a, b = (x, q) if x["t0"] < q["t0"] else (q, x)
                if not graph.possible(a, b):
                    continue
                v = float(C[rr, jj]) - graph.penalty(a, b)
                t2 = top2.setdefault(cams[j], [-9.0, -9.0, 0.0])
                if v > t2[0]:
                    t2[1], t2[0], t2[2] = t2[0], v, float(S[rr, jj])
                elif v > t2[1]:
                    t2[1] = v
            best = {c: t[2] for c, t in top2.items() if t[0] >= high and t[0] - t[1] >= margin}
            if best:
                out.append((len(best), float(np.mean(list(best.values()))), int(order[i]), best))
    out.sort(key=lambda x: (-x[0], -x[1]))
    return out[:top]


# ---------------------------------------------------------------- viewpoint-bridging query expansion
# The Re-ID model scores the same car low between opposite views (front only vs rear only) but high between
# overlapping ones (rear vs rear+side, rear+side vs front+side). A sighting that matches the query very strongly, or
# that the operator confirmed, is used as a second query (a "bridge"); what it finds joins the query's results.
# Measured 4 Dec (docs/TECHNICAL_NOTES.md):
#   live, test car on 10 cameras, 90 checks: right match first 96.7% -> 98.9% with 1 automatic hop at >= 0.90,
#     nothing made wrong; 100% with operator-confirmed bridges; a 2nd automatic hop added nothing; 0.95 never fired.
#   demo whole-day index, 204 verified steps: automatic bridging hurt (75.5% -> 72.5% at 0.90, look-alikes);
#     confirmed bridges helped (77.9%; hard front/rear steps 44% -> 53%), with 4 steps made wrong.
#   review sheet (docs/review/bridge_20261204), Codex judging every live result an automatic bridge changed:
#     the found car was the query's in 8 of 29 (15 no, 6 unsure); the bridge itself in 15 of 29. Automatic bridges
#     help at cameras the car really passed but put look-alikes into the results at cameras it never visited.
#   your answers on the sheet (5 Dec): automatic bridges in Demo found the right car in 25 of 37, confirmed 19 of 37,
#     live automatic 7 of 27; a live bridge you judged wrong never led to the right car (0 of 14).
#   a second gate on automatic bridges (the found car's own score through the bridge >= 0.88): live test car stays at
#     98.9%; demo verified steps made wrong 8 -> 4 (72.5% -> 74.0%, still below 75.5% direct); on your answers demo
#     automatic 25/37 -> 9/12 right. The same gate on confirmed bridges lost the hard front/rear steps (53% -> 47%), so
#     it is not applied to them.
# So: automatic hops off by default (an option, 1-2 hops, gated); operator-confirmed bridges chained up to 3 deep.
SAME = ("same", "bridge")                # verdicts meaning "this is the vehicle"; "bridge" also searches from it
BRIDGE_THR = 0.90                        # road-adjusted score for an automatic bridge
BRIDGE_MAX = 5                           # automatic bridges per hop
HOP_COST = 0.02                          # taken off a match found through an automatic bridge, per hop
AUTO_VIA_MIN = 0.88                      # a car found through an automatic bridge must score this through it
DUP_BONUS = 0.02                         # a car found by the query and by a confirmed bridge (both >= DUP_MIN)
DUP_MIN = 0.60
CONFIRMED_DEPTH = 3                      # confirmed bridges of confirmed bridges, up to this deep


def _adj_from(graph, src, cands, sims):
    """Road-adjusted scores of every candidate against sighting src (-9 where the drive is impossible)."""
    out = np.full(len(cands), -9.0)
    for n, c in enumerate(cands):
        if c is src:
            continue
        a, b = (c, src) if c["t0"] < src["t0"] else (src, c)
        if graph.possible(a, b):
            out[n] = float(sims[n]) - graph.penalty(a, b)
    return out


def bridge_expand(graph, q, qv, cands, V, auto_hops=0, confirmed=(), thr=BRIDGE_THR):
    """Viewpoint-bridging query expansion. cands: sightings with V their embeddings (rows aligned), qv the query's.
    confirmed: indices into cands of operator-confirmed bridges. Raises each candidate's score to the best of: the
    query's own (direct), a confirmed bridge's (with DUP_BONUS when the query also found it), and an automatic
    bridge's (the weaker link of the chain, minus HOP_COST per hop, counted only at AUTO_VIA_MIN or more). Sets c["via"] for matches a bridge improved."""
    if not cands:
        return cands
    direct = _adj_from(graph, q, cands, V @ qv)
    best = direct.copy()
    via = [None] * len(cands)
    for b in confirmed:
        rb = _adj_from(graph, cands[b], cands, V @ V[b])
        cand = np.maximum(direct, rb) + np.where((direct >= DUP_MIN) & (rb >= DUP_MIN), DUP_BONUS, 0.0)
        for k in np.nonzero(cand > best + 1e-9)[0]:
            if k != b:
                best[k] = cand[k]
                via[k] = {"camera": cands[b]["camera"], "short": cands[b].get("short"), "track_id": cands[b]["track_id"], "kind": "confirmed",
                          "both": bool(direct[k] >= DUP_MIN and rb[k] >= DUP_MIN)}
    frontier, seen = [(None, 1.0)], set(confirmed)
    for hop in range(auto_hops):
        nxt = []
        for src, strength in frontier:
            row = direct if src is None else _adj_from(graph, cands[src], cands, V @ V[src])
            src_cam = q["camera"] if src is None else cands[src]["camera"]
            picks = [int(k) for k in np.argsort(-row)[:BRIDGE_MAX * 4] if row[k] >= thr and int(k) not in seen and cands[k]["camera"] != src_cam][:BRIDGE_MAX]
            for b in picks:
                seen.add(b)
                sb = min(strength, row[b])
                rb = _adj_from(graph, cands[b], cands, V @ V[b])
                cand = np.minimum(sb, rb) - HOP_COST * (hop + 1)
                cand = np.where(cand >= AUTO_VIA_MIN, cand, -9.0)
                for k in np.nonzero(cand > best + 1e-9)[0]:
                    if k != b:
                        best[k] = cand[k]
                        via[k] = {"camera": cands[b]["camera"], "short": cands[b].get("short"), "track_id": cands[b]["track_id"], "kind": "auto", "hop": hop + 1}
                nxt.append((b, sb))
        frontier = nxt
    for k, c in enumerate(cands):
        if via[k]:
            a, b = (c, q) if c["t0"] < q["t0"] else (q, c)
            c["cos_direct"] = c["cos"]
            c["cos"] = round(float(best[k]) + graph.penalty(a, b), 3)    # so that the usual road adjustment gives best[k]
            c["via"] = via[k]
    return cands


def key(s):
    return f"{s['camera']}|{s['clip']}|{s['track_id']}"


def build(graph: RoadGraph, q, cands, floor=None, margin=None, decisions=None, confirmed_only=False):
    """The trail through query q: its stops in time order with the legs between them.
    decisions: an operator's verdicts for this vehicle, key -> "same" | "different". A sighting judged different
    never joins the trail; one judged the same always does (scored as a near-certain match).
    confirmed_only: the trail of the operator-confirmed sightings alone."""
    floor = FLOOR if floor is None else floor
    margin = MARGIN if margin is None else margin
    decisions = decisions or {}
    cands = [c for c in cands if decisions.get(key(c)) != "different"]
    for c in cands:
        if decisions.get(key(c)) in SAME:
            c["confirmed"] = True
            c["cos_model"] = c["cos"]
            c["cos"] = max(c["cos"], 0.99)
    if confirmed_only:
        stops = sorted([q] + [c for c in cands if c.get("confirmed")], key=lambda c: c["t0"])
    else:
        stops = chain(graph, q, score(graph, q, cands, per_camera=2, margin=margin), floor=floor)
    for s in stops:
        s["is_query"] = s is q
        s["score"] = None if s is q else s.get("cos_model", s.get("step_adj", s.get("adj", s["cos"])))
        s.pop("_i", None)
        s["decision"] = decisions.get(key(s))
    return {"stops": stops, "legs": legs(graph, stops), "rules": describe(), "confirmed_only": confirmed_only}


def describe():
    return {"v_max_kmh": round(V_MAX * 3.6), "v_typical_kmh": round(V_TYPICAL * 3.6), "clock_tol_s": CLOCK_TOL,
            "lambda_per_10min": LAMBDA, "floor": FLOOR, "margin": MARGIN, "journey_gap_s": JOURNEY_GAP, "bridge_thr": BRIDGE_THR,
            "measured": "On the test car's verified route, 63% of trail stops are right (50% on appearance alone), "
                        "and half of its route within 10 minutes is found. Ranking the right match first at its camera: "
                        "45% on appearance alone, 70% with the road graph (218 verified steps)."}
