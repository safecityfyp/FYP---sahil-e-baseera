"""Build the map layers for the Safe City Anchorage map prototype.

Inputs (read-only):
  --kml      naval_anchorage_cameras_V5.kml (cameras, view cones, blocks, site names, street links)
  --cameras  data/v1/cameras.json from the Codex data prep (feeds, clips, calibration, ANPR rating)
  --graph    data/v1/graph.json (37 in-scope sites, 40 edges, corridor tiers)
  --gps      GPS Track.xlsx (9 Oct 2026 reference drive, 1 Hz, with speed)
  --out      output folder for GeoJSON / JSON

S00 (Rehmat Gate / Zero Point) is out of scope and is left out of every layer.
Run with:  python -I build_map_data.py --kml ... --cameras ... --graph ... --gps ... --out ...
"""
import argparse, json, math, re, zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta

KML = "{http://www.opengis.net/kml/2.2}"
EXCLUDED_SITES = {"S00"}


def norm_channel(c):
    """A2-D06 -> A2-D6, A1-ch01 -> A1-CH1."""
    return re.sub(r"-(D|CH)0*(\d+)$", lambda m: f"-{m.group(1)}{m.group(2)}", c.strip().upper())


def coords(el):
    txt = el.find(f".//{KML}coordinates").text.split()
    return [[round(float(p.split(",")[0]), 7), round(float(p.split(",")[1]), 7)] for p in txt]


def hav(lon1, lat1, lon2, lat2):
    R = 6371000.0
    a, b, c, d = map(math.radians, [lat1, lon1, lat2, lon2])
    h = math.sin((c - a) / 2) ** 2 + math.cos(a) * math.cos(c) * math.sin((d - b) / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


def centroid(ring):
    a = cx = cy = 0.0
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        f = x1 * y2 - x2 * y1
        a += f; cx += (x1 + x2) * f; cy += (y1 + y2) * f
    if abs(a) < 1e-14:
        return [sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring)]
    return [round(cx / (3 * a), 7), round(cy / (3 * a), 7)]


def read_xlsx_first_sheet(path):
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    rid = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    z = zipfile.ZipFile(path)
    ss = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
            ss.append("".join(t.text or "" for t in si.iter("{%s}t" % ns["m"])))
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
    sheet = wb.find("m:sheets", ns)[0]
    target = rels[sheet.get(rid)].lstrip("/")
    target = target if target.startswith("xl/") else "xl/" + target
    rows = []
    for row in ET.fromstring(z.read(target)).iter("{%s}row" % ns["m"]):
        vals = {}
        for c in row.findall("m:c", ns):
            ref = re.match(r"[A-Z]+", c.get("r")).group(0)
            ci = 0
            for ch in ref:
                ci = ci * 26 + ord(ch) - 64
            v = c.find("m:v", ns)
            if v is None:
                continue
            vals[ci - 1] = ss[int(v.text)] if c.get("t") == "s" else (float(v.text) if re.match(r"^-?[\d.]+(E-?\d+)?$", v.text) else v.text)
        if vals:
            rows.append([vals.get(i) for i in range(max(vals) + 1)])
    return rows


def parse_description(html):
    out = {}
    for part in re.split(r"<br\s*/?>", html or ""):
        if ":" in part:
            k, v = part.split(":", 1)
            out[k.strip()] = v.strip()
        elif part.strip():
            out.setdefault("place", part.strip())
    return out


MAIN_CLASSES = {"trunk", "primary", "secondary", "tertiary", "tertiary_link", "primary_link", "secondary_link"}


def classify_roads(osm_path, block_rings):
    """Real road geometry from an OpenStreetMap extract (Overpass `out geom`).

    double: a one-way carriageway with an opposite-direction partner 4-45 m away (OSM maps dual
            carriageways as two one-way ways), roundabouts excluded
    main:   tertiary or higher, or a lettered society road ("Road A" ... "Road S")
    Only the parts within 35 m of a surveyed block are kept, so roads are clipped at the society edge.
    """
    lat0 = 33.58
    kx, ky = 111320 * math.cos(math.radians(lat0)), 110540

    def xy(lon, lat):
        return (lon * kx, lat * ky)

    def seg_d(p, a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        L = dx * dx + dy * dy
        t = 0 if L == 0 else max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L))
        return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)

    def inside(p, ring):
        c = False
        for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
            if (y1 > p[1]) != (y2 > p[1]) and p[0] < (x2 - x1) * (p[1] - y1) / (y2 - y1) + x1:
                c = not c
        return c

    brings = [[xy(*q) for q in r] for r in block_rings]

    def near_society(p, limit=60.0):
        if any(inside(p, r) for r in brings):
            return True
        return any(seg_d(p, r[i], r[i + 1]) <= limit for r in brings for i in range(len(r) - 1))

    ways = []
    for e in json.load(open(osm_path, encoding="utf-8"))["elements"]:
        if e.get("type") != "way" or "geometry" not in e:
            continue
        tags = e.get("tags", {})
        ll = [(g["lon"], g["lat"]) for g in e["geometry"]]
        if tags.get("oneway") == "-1":
            ll = ll[::-1]
        ways.append({"id": e["id"], "tags": tags, "ll": ll, "p": [xy(*q) for q in ll]})

    oneway = [w for w in ways if w["tags"].get("oneway") in ("yes", "-1", "true", "1") and w["tags"].get("junction") != "roundabout"
              and w["tags"].get("highway") not in ("footway", "path", "pedestrian", "service")]

    def bearing(a, b):
        return math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) % 360

    def paired_fraction(w):
        hits = n = 0
        for i in range(len(w["p"]) - 1):
            a, b = w["p"][i], w["p"][i + 1]
            if math.dist(a, b) < 3:
                continue
            m = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            th = bearing(a, b)
            n += 1
            for o in oneway:
                if o is w:
                    continue
                for j in range(len(o["p"]) - 1):
                    c, d = o["p"][j], o["p"][j + 1]
                    dist = seg_d(m, c, d)
                    if 4 <= dist <= 45:
                        diff = abs((bearing(c, d) - th + 180) % 360 - 180)
                        if diff >= 135:
                            hits += 1
                            break
                else:
                    continue
                break
        return hits / n if n else 0

    lettered = re.compile(r"^Road [A-Z]{1,2}$")
    out = []
    for w in ways:
        hw = w["tags"].get("highway")
        name = w["tags"].get("name:en") or w["tags"].get("name")
        kind = None
        if w in oneway and paired_fraction(w) >= 0.5:
            kind = "double"
        elif hw in MAIN_CLASSES or (name and lettered.match(name)):
            kind = "main"
        if not kind:
            continue
        # clip to the society: keep runs of segments whose midpoints are near a block
        run = []
        for i in range(len(w["p"]) - 1):
            a, b = w["p"][i], w["p"][i + 1]
            if near_society(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)):
                if not run:
                    run = [w["ll"][i]]
                run.append(w["ll"][i + 1])
            else:
                if len(run) >= 2:
                    out.append((w, kind, name, run))
                run = []
        if len(run) >= 2:
            out.append((w, kind, name, run))

    out += fill_gaps(ways, out, xy, near_society)

    feats = []
    km = {"double": 0.0, "main": 0.0}
    for w, kind, name, run in out:
        kind, _, gap = kind.partition(":")
        L = sum(hav(*run[i], *run[i + 1]) for i in range(len(run) - 1))
        km[kind] += L / 1000
        feats.append({"type": "Feature", "properties": {"kind": kind, "gap_fill": bool(gap), "name": name, "highway": w["tags"].get("highway"),
                                                        "osm_id": w["id"], "length_m": round(L)},
                      "geometry": {"type": "LineString", "coordinates": [[round(x, 7), round(y, 7)] for x, y in run]}})
    # a double road has two carriageways: report road length, not carriageway length
    return feats, {"double_road_km": round(km["double"] / 2, 2), "double_carriageway_km": round(km["double"], 2),
                   "main_road_km": round(km["main"], 2)}


def fill_gaps(ways, out, xy, near_society, max_len=350.0, max_turn=35.0, max_wind=1.25, min_gap=15.0):
    """Join broken pieces of the same road along real OSM streets.

    From every end of a highlighted run, walk the OSM street graph forward (no footpaths, never
    through another highlighted road) up to `max_len` metres. A link is kept only when it reaches
    another highlighted run that lies on the same line: the target is straight ahead (within
    `max_turn` degrees), the target road runs parallel to this one, the path is nearly straight
    (<= `max_wind` x the straight distance) and the gap is real (>= `min_gap` m). Winding park
    paths and side streets fail these tests.
    """
    import heapq
    skip = {"footway", "path", "pedestrian", "steps", "cycleway", "track", "service"}
    adj = {}
    for w in ways:
        if w["tags"].get("highway") in skip:
            continue
        for a2, b2 in zip(w["ll"], w["ll"][1:]):
            d = math.dist(xy(*a2), xy(*b2))
            adj.setdefault(a2, []).append((b2, d))
            adj.setdefault(b2, []).append((a2, d))
    owner = {}
    for i, (_, _, _, run) in enumerate(out):
        for k, pt in enumerate(run):
            owner.setdefault(pt, []).append((i, k))

    def ang(a2, b2):
        p1, p2 = xy(*a2), xy(*b2)
        return math.degrees(math.atan2(p2[1] - p1[1], p2[0] - p1[0]))

    def diff(x, y):
        return abs((x - y + 180) % 360 - 180)

    links, seen = [], set()
    stat = dict(ends=0, hits=0, kept=0)
    for i, (w0, kind, name, run) in enumerate(out):
        for end, prev in ((run[-1], run[-2]), (run[0], run[1])):
            if end not in adj:
                continue
            stat["ends"] += 1
            hd = ang(prev, end)
            e = xy(*end)
            dist, back, heap, hit = {end: 0.0}, {}, [(0.0, end)], None
            while heap:
                d, u = heapq.heappop(heap)
                if d > dist.get(u, 1e18) or d > max_len:
                    continue
                others = [(j, k) for j, k in owner.get(u, []) if j != i]
                if u != end and others:
                    h = xy(*u)
                    st = math.dist(e, h)
                    if st >= min_gap and diff(ang(end, u), hd) <= max_turn and d <= max_wind * st:
                        j, k = others[0]
                        r = out[j][3]
                        nb = r[k + 1] if k + 1 < len(r) else r[k - 1]
                        rd = ang(u, nb)
                        if diff(rd, hd) <= max_turn or diff(rd, hd) >= 180 - max_turn:
                            hit = u
                            break
                    continue          # never walk through another highlighted road
                if u != end and owner.get(u):
                    continue          # own run again: not a gap
                for v, dd in adj.get(u, []):
                    nd = d + dd
                    if nd < dist.get(v, 1e18) and diff(ang(end, v), hd) <= 60:
                        dist[v], back[v] = nd, u
                        heapq.heappush(heap, (nd, v))
            if not hit:
                continue
            stat["hits"] += 1
            path = [hit]
            while path[-1] != end:
                path.append(back[path[-1]])
            path.reverse()
            if not all(near_society(xy(*q), 150.0) for q in path):
                continue
            key = frozenset((end, hit))
            if key in seen:
                continue
            seen.add(key)
            stat["kept"] += 1
            links.append((w0, kind + ":gap", name, path))
    print(f"gap filler: {len(links)} links added {stat}", flush=True)
    return links


def main():
    ap = argparse.ArgumentParser()
    for k in ("kml", "cameras", "graph", "gps", "out"):
        ap.add_argument("--" + k, required=True)
    ap.add_argument("--osm", help="OpenStreetMap roads extract (Overpass JSON with geometry)")
    a = ap.parse_args()

    root = ET.parse(a.kml).getroot()
    folders = {f.find(f"{KML}name").text: f.findall(f"{KML}Placemark") for f in root.iter(f"{KML}Folder")}

    graph = json.load(open(a.graph, encoding="utf-8"))
    nodes = {n["site_id"]: n for n in graph["nodes"]}
    cams_v1 = json.load(open(a.cameras, encoding="utf-8"))
    feed = {norm_channel(c["camera"]): c for c in cams_v1}

    # ---------- sites ----------
    sites = {}
    for p in folders["Site names"]:
        name = p.find(f"{KML}name").text.strip()
        sid, _, label = name.partition(" ")
        if sid in EXCLUDED_SITES:
            continue
        lon, lat = coords(p)[0]
        n = nodes.get(sid)
        sites[sid] = {
            "id": sid, "name": label, "lon": lon, "lat": lat,
            "in_graph": n is not None,
            "tier": n["corridor_tier"] if n else None,
            "is_gate": bool(n and n.get("is_gate")),
            "site_type": n.get("site_type") if n else None,
            "channels": n.get("channels", []) if n else [],
            "cameras": [],
        }

    # ---------- cameras ----------
    type_map = {"cam_fixed": "fixed", "cam_wifi_180": "wifi180", "cam_ptz": "ptz"}
    cameras = []
    for p in folders["Cameras"]:
        name = p.find(f"{KML}name").text.strip()
        m = re.match(r"^(S\d+)-([A-Z]\d+)\s*\[(.*)\]\s*$", name)
        if not m:
            raise SystemExit(f"Unparsed camera name: {name}")
        sid, cid, inner = m.groups()
        if sid in EXCLUDED_SITES:
            continue
        d = parse_description((p.find(f"{KML}description").text or ""))
        su = p.find(f"{KML}styleUrl")
        style = (su.text or "").lstrip("#") if su is not None else ""
        if not style:  # no shared style: infer from the description's Type line
            ty = d.get("Type", "").lower()
            style = "cam_ptz" if "ptz" in ty else "cam_wifi_180" if "180" in ty else "cam_fixed"
        lon, lat = coords(p)[0]
        heading = re.match(r"(\d+)", d.get("Heading", ""))
        mapping, channels, note = "none", [], None
        if inner.lower().startswith("site nvrs:"):
            mapping = "site"
            channels = [norm_channel(x) for x in inner.split(":", 1)[1].split(",") if x.strip()]
        else:
            cm = re.match(r"^([A-C]\d-(?:CH|D)\d+)\s*(?:\((.*)\))?", inner.strip(), re.I)
            if cm:
                mapping = "camera"
                channels = [norm_channel(cm.group(1))]
                note = (cm.group(2) or "").replace("[clipped]", "").strip() or None
            else:
                note = inner.strip()  # NO NVR, PRIVATE PUMP, ...
        # footage across the channels this camera could be
        clips, calib, anpr = [], set(), set()
        for ch in channels:
            f = feed.get(ch)
            if not f:
                continue
            calib.add(f["calibration"]["status"]); anpr.add(f.get("anpr"))
            for c in f.get("clips", []):
                clips.append({"channel": ch, "start": c.get("filename_start"),
                              "end": c.get("end_filename_plus_last_pts"), "codec": c.get("codec")})
        clips.sort(key=lambda c: (c["start"] or ""))
        cam = {
            "id": f"{sid}-{cid}", "site": sid, "lon": lon, "lat": lat,
            "mapping": mapping, "channels": channels, "note": note,
            "type": type_map.get(style, style),
            "heading": int(heading.group(1)) if heading else None,
            "looks_toward": None if d.get("Looks toward") in (None, "-") else d.get("Looks toward"),
            "confidence": d.get("Confidence"), "status": (d.get("Status") or "").strip(),
            "clips": clips,
            "calibration": sorted(calib), "anpr": sorted(x for x in anpr if x),
        }
        cameras.append(cam)
        if sid in sites:
            sites[sid]["cameras"].append(cam["id"])

    cones = {}
    for p in folders["View cones (assumed radius)"]:
        cid = p.find(f"{KML}name").text.replace(" view", "").strip()
        if cid.split("-")[0] in EXCLUDED_SITES:
            continue
        cones[cid] = coords(p)

    # ---------- blocks ----------
    blocks = []
    for p in folders["Blocks"]:
        name = p.find(f"{KML}name").text.strip()
        m = re.match(r"Block\s+([A-Z])(?:\s*-\s*(.*))?$", name)
        ring = coords(p)
        blocks.append({"name": name, "letter": m.group(1) if m else name, "sub": (m.group(2) if m else None),
                       "ring": ring, "label": centroid(ring[:-1] if ring[0] == ring[-1] else ring)})

    # ---------- street links (Variant B, drawn along real streets) ----------
    rank = {"main_boulevard_spine": 1, "main_perimeter_ring": 2, "secondary_branch": 3}
    edge_set = {frozenset((e["from"], e["to"])) for e in graph["edges"]}
    links = []
    for p in folders["Variant B links (along real streets)"]:
        name = p.find(f"{KML}name").text.strip()
        ends = [x.strip() for x in name.split(" - ")]
        if any(e in EXCLUDED_SITES for e in ends):
            continue
        tiers = [rank.get(nodes[e]["corridor_tier"], 4) if e in nodes else 4 for e in ends]
        t = max(tiers)
        line = coords(p)
        length = sum(hav(*line[i], *line[i + 1]) for i in range(len(line) - 1))
        links.append({"name": name, "from": ends[0], "to": ends[-1],
                      "tier": {1: "boulevard", 2: "ring", 3: "branch"}.get(t, "street"),
                      "in_graph": frozenset(ends) in edge_set, "length_m": round(length), "line": line})

    # ---------- GPS reference drive ----------
    base = datetime(1899, 12, 30)
    rows = read_xlsx_first_sheet(a.gps)
    pts = []
    for r in rows[1:]:
        if len(r) < 5 or not isinstance(r[1], float):
            continue
        t = base + timedelta(days=r[1])
        pts.append((t, float(r[3]), float(r[2]), float(r[4]), float(r[5]) if len(r) > 5 and isinstance(r[5], float) else None))
    t0 = pts[0][0]
    drive_pts = [[round((t - t0).total_seconds()), round(lon, 7), round(lat, 7), round(v, 1), round(cum or 0, 1)]
                 for t, lon, lat, v, cum in pts]
    passes = []
    for sid, s in sites.items():
        if not s["in_graph"]:
            continue
        d = [hav(p[1], p[2], s["lon"], s["lat"]) for p in drive_pts]
        last = -999
        for i in range(1, len(d) - 1):
            if d[i] <= d[i - 1] and d[i] <= d[i + 1] and d[i] < 40 and i - last > 60:
                passes.append({"site": sid, "t": drive_pts[i][0], "speed": drive_pts[i][3], "dist_m": round(d[i])})
                last = i
    passes.sort(key=lambda x: x["t"])
    peak = max(drive_pts, key=lambda p: p[3])

    # KML's own GPS track, for a consistency check only
    kml_track = coords(folders["GPS drive 14 Oct"][0]) if "GPS drive 14 Oct" in folders else []
    match = None
    if kml_track:
        sample = kml_track[:: max(1, len(kml_track) // 200)]
        ds = [min(hav(x, y, p[1], p[2]) for p in drive_pts[::2]) for x, y in sample]
        match = {"kml_points": len(kml_track), "median_dist_to_xlsx_m": round(sorted(ds)[len(ds) // 2], 1),
                 "p95_dist_to_xlsx_m": round(sorted(ds)[int(len(ds) * 0.95)], 1)}

    # ---------- write ----------
    def fc(features):
        return {"type": "FeatureCollection", "features": features}

    cam_feats, cone_feats = [], []
    for i, c in enumerate(cameras):
        props = {k: v for k, v in c.items() if k not in ("lon", "lat", "clips")}
        props["n_clips"] = len(c["clips"])
        props["channels"] = ", ".join(c["channels"])
        props["calibration"] = ", ".join(c["calibration"])
        props["anpr"] = ", ".join(c["anpr"])
        props["has_footage"] = len(c["clips"]) > 0
        cam_feats.append({"type": "Feature", "id": i, "properties": props,
                          "geometry": {"type": "Point", "coordinates": [c["lon"], c["lat"]]}})
        if c["id"] in cones:
            cone_feats.append({"type": "Feature", "id": i, "properties": {"id": c["id"], "mapping": c["mapping"], "has_footage": props["has_footage"]},
                               "geometry": {"type": "Polygon", "coordinates": [cones[c["id"]]]}})
    site_feats = [{"type": "Feature", "id": i, "properties": {k: v for k, v in s.items() if k not in ("lon", "lat", "cameras", "channels")} | {"n_cameras": len(s["cameras"])},
                   "geometry": {"type": "Point", "coordinates": [s["lon"], s["lat"]]}} for i, s in enumerate(sites.values())]
    block_feats = [{"type": "Feature", "properties": {"name": b["name"], "letter": b["letter"], "sub": b["sub"],
                                                     "lx": b["label"][0], "ly": b["label"][1]},
                    "geometry": {"type": "Polygon", "coordinates": [b["ring"]]}} for b in blocks]
    link_feats = [{"type": "Feature", "properties": {k: v for k, v in l.items() if k != "line"},
                   "geometry": {"type": "LineString", "coordinates": l["line"]}} for l in links]

    road_counts = None
    if a.osm:
        road_feats, road_counts = classify_roads(a.osm, [b["ring"] for b in blocks])
        json.dump({"type": "FeatureCollection", "features": road_feats},
                  open(f"{a.out.rstrip('/' + chr(92))}/roads.geojson", "w", encoding="utf-8"), ensure_ascii=False)

    out = a.out.rstrip("/\\")
    json.dump(fc(cam_feats), open(f"{out}/cameras.geojson", "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(fc(cone_feats), open(f"{out}/cones.geojson", "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(fc(site_feats), open(f"{out}/sites.geojson", "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(fc(block_feats), open(f"{out}/blocks.geojson", "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(fc(link_feats), open(f"{out}/streets.geojson", "w", encoding="utf-8"), ensure_ascii=False)
    json.dump({c["id"]: c["clips"] for c in cameras}, open(f"{out}/camera_clips.json", "w", encoding="utf-8"), ensure_ascii=False)
    json.dump({"date": t0.strftime("%Y-%m-%d"), "start": t0.strftime("%H:%M:%S"), "tz": "PKT",
               "columns": ["t_s", "lon", "lat", "speed_kmh", "cum_m"], "points": drive_pts, "passes": passes,
               "peak": {"t": peak[0], "speed": peak[3], "lon": peak[1], "lat": peak[2]}},
              open(f"{out}/drive.json", "w", encoding="utf-8"))
    xs = [p[0] for b in blocks for p in b["ring"]] + [c["lon"] for c in cameras]
    ys = [p[1] for b in blocks for p in b["ring"]] + [c["lat"] for c in cameras]
    meta = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "bounds": [min(xs), min(ys), max(xs), max(ys)],
        "counts": {
            "cameras": len(cameras),
            "cameras_by_mapping": {k: sum(1 for c in cameras if c["mapping"] == k) for k in ("camera", "site", "none")},
            "cameras_with_footage": sum(1 for c in cameras if c["clips"]),
            "cones": len(cone_feats), "sites": len(sites), "sites_in_graph": sum(1 for s in sites.values() if s["in_graph"]),
            "blocks": len(blocks), "street_links": len(links),
            "street_links_by_tier": {k: sum(1 for l in links if l["tier"] == k) for k in ("boulevard", "ring", "branch", "street")},
            "drive_points": len(drive_pts), "drive_passes": len(passes),
        },
        "roads": road_counts,
        "speed_rule": {"limit_kmh": 45, "fine_above_kmh": 50},
        "kml_track_vs_xlsx": match,
        "excluded_sites": sorted(EXCLUDED_SITES),
    }
    json.dump(meta, open(f"{out}/meta.json", "w", encoding="utf-8"), indent=1)
    print(json.dumps(meta, indent=1))


if __name__ == "__main__":
    main()
