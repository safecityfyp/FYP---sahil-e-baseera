"""Build the bridge-search review sheet: every match that viewpoint bridging changed, for a person (and Codex) to judge.

Sections
  A  Live, automatic bridges (1 hop, >= BRIDGE_THR) on a recorded live session over the test car's route
  B  Demo, automatic bridges (1 hop) on the whole-day index, for verified vehicles: shows why they are off there
  C  Demo, operator-confirmed bridges: a verified vehicle's other verified sightings stand in for what an operator
     would confirm with "Same + bridge"
A row is a camera where the best match changed because of a bridge: query photo, bridge photo, found photo, the
scores, and a known answer where ground truth exists (the test car's verified route; the verified identities).

Writes docs/review/bridge_<date>/rows.json, img/ and (with --sheet) index.html. Run with the SafeCity venv python:
  bridge_review.py --live <session dir> [--sheet]
"""
import argparse
import copy
import json
import random
import shutil
import sys
from datetime import date
from pathlib import Path

import numpy as np

APP = Path(r"D:\Oc16CCTV\SafeCity-App")
sys.path.insert(0, str(APP / "app" / "server"))
import reid_graph as RG  # noqa: E402

OUT = APP / "docs" / "review" / f"bridge_{date.today():%Y%m%d}"
IMG = OUT / "img"
rows = []


def img(src, name):
    IMG.mkdir(parents=True, exist_ok=True)
    dst = IMG / name
    if src and Path(src).exists() and not dst.exists():
        shutil.copyfile(src, dst)
    return f"img/{name}" if dst.exists() else None


def winners(G, q, cands):
    return {c["camera"]: c for c in RG.score(G, q, cands, per_camera=1)}


def compare(section, G, q, qv, cands, V, photo, truth=None, auto_hops=0, confirmed=()):
    """Rows for cameras whose best match changed when bridging was applied."""
    before = winners(G, q, copy.deepcopy(cands))
    after_c = copy.deepcopy(cands)
    RG.bridge_expand(G, q, qv, after_c, V, auto_hops=auto_hops, confirmed=list(confirmed))
    after = winners(G, q, after_c)
    for cam, a in after.items():
        if not a.get("via") or a["adj"] < RG.FLOOR - 0.07:
            continue
        b0 = before.get(cam)
        if b0 and RG.key(b0) == RG.key(a):
            continue                                             # same winner, bridge only raised its score
        bi = next(i for i, c in enumerate(cands) if c["camera"] == a["via"]["camera"] and c["track_id"] == a["via"]["track_id"])
        ai = next(i for i, c in enumerate(cands) if RG.key(c) == RG.key(a))
        n = len(rows)
        rows.append({
            "id": n, "section": section, "query": {"cam": q["short"], "time": q["t0"], "img": img(photo(q, None), f"{n}_q.jpg")},
            "bridge": {"cam": cands[bi]["short"], "time": cands[bi]["t0"], "img": img(photo(cands[bi], bi), f"{n}_b.jpg"),
                       "score": round(float(V[bi] @ qv), 3), "kind": a["via"]["kind"]},
            "found": {"cam": a["short"], "time": a["t0"], "img": img(photo(a, ai), f"{n}_f.jpg"), "score_via": round(float(a["adj"]), 3),
                      "direct": round(float(V[ai] @ qv), 3)},
            "replaced": {"cam": b0["short"], "img": img(photo(b0, next(i for i, c in enumerate(cands) if RG.key(c) == RG.key(b0))), f"{n}_r.jpg"),
                         "score": round(float(b0["adj"]), 3)} if b0 else None,
            "known": None if truth is None else ("right" if RG.key(a) in truth else "wrong" if cam in {k.split("|")[0] for k in truth} else None),
        })


def live_section(session):
    tracks = [json.loads(l) for l in open(session / "events.jsonl") if '"ev":"track"' in l]
    tracks = [t for t in tracks if t.get("crops")]
    cams = {c["camera"]: c for c in json.loads((APP / "data" / "v1" / "cameras.json").read_text(encoding="utf-8"))}
    import subprocess, base64
    proc = subprocess.Popen([sys.executable, "-u", str(APP / "app" / "live" / "live_embed.py")], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, bufsize=1)

    def read():
        while True:
            line = proc.stdout.readline()
            if line.startswith("@E "):
                return json.loads(line[3:])
    read()
    vecs = []
    for t in tracks:
        proc.stdin.write(json.dumps({"key": "x", "crops": [str(Path(t["dir"]) / n) for n in t["crops"]]}) + "\n")
        proc.stdin.flush()
        vecs.append(np.frombuffer(base64.b64decode(read()["vec"]), np.float32))
    proc.kill()
    V = np.stack(vecs)
    V /= np.linalg.norm(V, axis=1, keepdims=True)
    S = [{"camera": t["cam"], "short": t["cam"].replace("-D0", "-D").replace("-CH0", "-CH"), "site": cams.get(t["cam"], {}).get("site_id"),
          "clip": t["clip"], "track_id": t["track"], "t0": t["s"] + t["first"], "t1": t["s"] + t["last"], "dir": t["dir"], "cos": 0.0} for t in tracks]
    G = RG.RoadGraph(APP / "data" / "v1" / "graph.json", APP / "app" / "web" / "data" / "map" / "streets.geojson")
    # the test car: its verified tracks matched to live tracks by box overlap
    truth = test_car(tracks)
    random.seed(11)
    others = random.sample([i for i, t in enumerate(tracks) if t["moved"] and t["cls"] == "car" and i not in truth], 30)
    for qi in list(truth) + others:
        idx = [i for i in range(len(S)) if i != qi]
        cands = [dict(S[i], cos=round(float(V[i] @ V[qi]), 3)) for i in idx]
        tk = {RG.key(S[i]) for i in truth} if qi in truth else None
        compare("A", G, S[qi], V[qi], cands, V[idx], lambda s, i: str(Path(s["dir"]) / "crop_0.jpg"), tk, auto_hops=1)
    print("section A rows:", sum(r["section"] == "A" for r in rows))


def test_car(tracks):
    import polars as pl
    m = json.loads((APP / "data" / "v1" / "montage" / "M00.json").read_text(encoding="utf-8"))

    def iou(p, q):
        ix, iy = max(0, min(p[2], q[2]) - max(p[0], q[0])), max(0, min(p[3], q[3]) - max(p[1], q[1]))
        u = (p[2] - p[0]) * (p[3] - p[1]) + (q[2] - q[0]) * (q[3] - q[1]) - ix * iy
        return ix * iy / u if u > 0 else 0
    found = set()
    for seg in m["segments"]:
        f = APP / "data" / "v1" / "tracks_dense" / seg["camera"] / f"{seg['clip_stem']}.parquet"
        if not f.exists():
            continue
        d = pl.read_parquet(f).filter(pl.col("track_id") == seg["track_id"]).sort("elapsed_s")
        rb = [list(r) for r in d.select("elapsed_s", "x1", "y1", "x2", "y2").iter_rows()]
        if not rb:
            continue
        rt = np.array([b[0] for b in rb])
        best = (0, None)
        for i, t in enumerate(tracks):
            if t["cam"] != seg["camera"] or t["clip"] != seg["clip_stem"]:
                continue
            tb = json.loads((Path(t["dir"]) / "track.json").read_text())["boxes"]
            sc = []
            for b in tb:
                j = int(np.argmin(np.abs(rt - b[0])))
                if abs(rt[j] - b[0]) <= 0.11:
                    sc.append(iou(rb[j][1:], b[1:]))
            v = float(np.mean(sc)) * min(1, len(sc) / 5) if sc else 0
            if v > best[0]:
                best = (v, i)
        if best[0] >= 0.5:
            found.add(best[1])
    return found


def demo_sections():
    import server as S
    S.D = S.Data()
    S.ROAD = RG.RoadGraph(S.V1 / "graph.json", S.WEB / "data" / "map" / "streets.geojson")
    R = S.demo_reid()
    groups = [g["members"] for g in S.D.identities["groups"]]
    random.seed(5)
    picks = random.sample([(gi, tuple(m)) for gi, ms in enumerate(groups) for m in ms if S.D.index_row(*m) is not None], 40)

    def photo(s, i):
        rows_ = np.where((np.array(R["cams"]) == s["camera"]) & (np.array(R["clips"]) == s["clip"]) & (np.array(R["tids"]) == s["track_id"]))[0]
        c = R["crops"][rows_[0]] if len(rows_) else None
        return str(S.REID / c) if c else None
    for gi, (cam, clip, tid) in picks:
        truth = {f"{m[0]}|{m[1]}|{m[2]}" for m in groups[gi]}
        others = [f"{m[0]}|{m[1]}|{m[2]}" for m in groups[gi] if tuple(m) != (cam, clip, tid)]
        q, cands, V, qv = S.demo_candidates(cam, clip, tid, with_vectors=True, extra=others)
        if q is None:
            continue
        compare("B", S.ROAD, q, qv, cands, V, photo, truth, auto_hops=1)
        idx = {RG.key(c): n for n, c in enumerate(cands)}
        conf = [idx[k] for k in others if k in idx]
        if conf:
            compare("C", S.ROAD, q, qv, cands, V, photo, truth, confirmed=conf)
    print("section B rows:", sum(r["section"] == "B" for r in rows), " section C rows:", sum(r["section"] == "C" for r in rows))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", type=Path, required=True)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    live_section(a.live)
    demo_sections()
    (OUT / "rows.json").write_text(json.dumps(rows, indent=1))
    print("wrote", OUT / "rows.json", len(rows), "rows")


if __name__ == "__main__":
    main()
