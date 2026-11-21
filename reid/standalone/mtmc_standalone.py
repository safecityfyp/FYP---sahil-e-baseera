#!/usr/bin/env python3
"""
Blind multi-camera vehicle + bike re-ID over full CCTV footage, all NVRs pooled, topology-aware.
Models: CLIP-ReID ViT-B/16 (VeRi) + FastReID SBS-R50-IBN (VeRi). No sighting timestamps are used for *matching
appearance*; time/topology only act as physical feasibility gates (a vehicle can't be in two places / teleport).

Usage:
  python mtmc_standalone.py extract   --root /data/footage --weights ./weights --out ./run --gpus 0,1
  python mtmc_standalone.py associate --out ./run --edges graph_A_survey_edges.csv [--chmap chmap.csv]
  python mtmc_standalone.py all ...   (extract then associate)
Resumable: extract skips files already in <out>/meta. Layout expected: <root>/<NVR e.g. A1>/**/<file>.mp4
Weights dir = contents of Kaggle dataset naval-reid-weights (clipreid_veri_vit.pth, clipreid_vit.py,
  veri_sbs_R50-ibn.pth, fastreid_code.tgz).
pip install: torch torchvision ultralytics opencv-python pillow numpy networkx yacs termcolor tabulate; ffmpeg+ffprobe on PATH.
(RTX 5070 Ti = Blackwell: needs a PyTorch build with CUDA 12.8+.)
"""
import argparse, csv, datetime as dt, glob, importlib.util, json, os, re, subprocess, sys, tarfile, time
from pathlib import Path
import numpy as np

CLS = [0, 2, 3, 5, 7]  # person, car, motorcycle, bus, truck
FPS, MINW, MAXC = 5, 36, 8
VIDEO_EXT = ('.mp4', '.mkv', '.avi', '.mov', '.ts', '.mpg', '.dav', '.h265', '.hevc')

# ---------------------------------------------------------------- file naming
def parse_file(root, p, offsets):
    rel = Path(p).relative_to(root); parts = rel.parts
    nvr = next((x.upper() for x in parts[:-1] if re.fullmatch(r'[A-Ca-c][1-4]', x)), None) or (parts[0].upper() if len(parts) > 1 else 'NVR')
    name = Path(p).stem
    m = re.search(r'(?:^|_)(?:ch|d)_?0*(\d+)(?=_)', name, re.I); ts = re.search(r'(\d{14})', name)
    if not m or not ts: return None
    cam = f'{nvr}-D{int(m.group(1)):02d}'
    t = dt.datetime.strptime(ts.group(1), '%Y%m%d%H%M%S') + dt.timedelta(seconds=offsets.get(nvr, 0.0))
    return dict(path=str(p), file=str(rel), nvr=nvr, camera=cam, start=t.strftime('%Y%m%d%H%M%S'), t0=t)

def scan(root, offsets):
    out = []
    for p in Path(root).rglob('*'):
        if p.suffix.lower() in VIDEO_EXT and p.is_file():
            r = parse_file(root, p, offsets)
            if r: out.append(r)
            else: print('skip (unparsed name):', p)
    out.sort(key=lambda r: (r['camera'], r['start'])); return out

def open_source(path):
    """Return a path ffmpeg can read. Hikvision 'IMKH' exports: strip the proprietary header up to the real container."""
    with open(path, 'rb') as f: head = f.read(1 << 20)
    if head[:4] != b'IMKH': return path, None
    i = head.find(b'ftyp')
    if i >= 4:
        tmp = f'/tmp/_imkh_{os.getpid()}.mp4'
        with open(path, 'rb') as f, open(tmp, 'wb') as g:
            f.seek(i - 4)
            while chunk := f.read(1 << 24): g.write(chunk)
        return tmp, tmp
    return path, None

def frames(path, fps=FPS):
    src, tmp = open_source(path)
    try:
        pr = json.loads(subprocess.run(['ffprobe', '-v', 'quiet', '-select_streams', 'v:0', '-show_entries', 'stream=width,height', '-of', 'json', src], capture_output=True, text=True).stdout)
        w, h = pr['streams'][0]['width'], pr['streams'][0]['height']
        sc = min(1.0, 1280 / w); w2, h2 = int(w * sc) // 2 * 2, int(h * sc) // 2 * 2
        p = subprocess.Popen(['ffmpeg', '-v', 'quiet', '-i', src, '-vf', f'fps={fps},scale={w2}:{h2}', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-'], stdout=subprocess.PIPE, bufsize=10 ** 8)
        i = 0
        while True:
            b = p.stdout.read(w2 * h2 * 3)
            if len(b) < w2 * h2 * 3: break
            yield i / fps, np.frombuffer(b, np.uint8).reshape(h2, w2, 3); i += 1
        p.stdout.close(); p.wait()
    finally:
        if tmp and os.path.exists(tmp): os.remove(tmp)

# ---------------------------------------------------------------- extract worker (one per GPU)
def worker(gpu, q, args, done):
    import cv2, torch
    from PIL import Image
    torch.cuda.set_device(gpu); dev = f'cuda:{gpu}'
    W = Path(args.weights); out = Path(args.out); (out / 'thumbs').mkdir(parents=True, exist_ok=True); (out / 'meta').mkdir(exist_ok=True)

    def tens(ims, mean, std, s255=False):
        X = torch.stack([torch.tensor(np.asarray(im.resize((256, 256), Image.BICUBIC))).permute(2, 0, 1).float() for im in ims])
        if not s255: X = X / 255.
        return ((X - torch.tensor(mean).view(1, 3, 1, 1)) / torch.tensor(std).view(1, 3, 1, 1)).to(dev)
    spec = importlib.util.spec_from_file_location('clipreid_vit', str(W / 'clipreid_vit.py')); cv = importlib.util.module_from_spec(spec); spec.loader.exec_module(cv)
    sd = torch.load(W / 'clipreid_veri_vit.pth', map_location='cpu')
    ve = cv.VisionTransformer(16, 16, 16, 16, 768, 12, 12, 512); ve.load_state_dict({k[14:]: v.float() for k, v in sd.items() if k.startswith('image_encoder.')})
    bn = torch.nn.BatchNorm1d(768); bp = torch.nn.BatchNorm1d(512)
    bn.load_state_dict({k[11:]: v for k, v in sd.items() if k.startswith('bottleneck.')}); bp.load_state_dict({k[16:]: v for k, v in sd.items() if k.startswith('bottleneck_proj.')})
    ve, bn, bp = ve.to(dev).eval(), bn.to(dev).eval(), bp.to(dev).eval()
    frdir = out / '_fastreid'
    if not frdir.exists(): tarfile.open(W / 'fastreid_code.tgz').extractall(frdir)
    sys.path.insert(0, str(frdir))
    from fastreid.config import get_cfg
    from fastreid.modeling.meta_arch import build_model
    from fastreid.utils.checkpoint import Checkpointer
    cfg = get_cfg(); cfg.merge_from_file(str(frdir / 'configs/VeRi/sbs_R50-ibn.yml')); cfg.MODEL.BACKBONE.PRETRAIN = False; cfg.MODEL.DEVICE = dev
    fr = build_model(cfg); Checkpointer(fr).load(str(W / 'veri_sbs_R50-ibn.pth')); fr.eval()

    def embed(ims, qs):
        w = torch.tensor(qs, dtype=torch.float32, device=dev); w = w / w.sum()
        with torch.no_grad():
            X = tens(ims, [.5] * 3, [.5] * 3); o = []
            for x in (X, torch.flip(X, [3])):
                _, b, c = ve(x); o.append(torch.cat([bn(b[:, 0]), bp(c[:, 0])], 1))
            a = (o[0] + o[1]) / 2
            Y = tens(ims, [0] * 3, [1] * 3, True); f = (fr(Y) + fr(torch.flip(Y, [3]))) / 2
            pool = lambda F: torch.nn.functional.normalize((torch.nn.functional.normalize(F.float(), dim=-1) * w[:, None]).sum(0), dim=0).cpu().numpy()
            return pool(a), pool(f)
    from ultralytics import YOLO
    det = YOLO(args.det)

    while True:
        try: r = q.get(timeout=3)
        except Exception: return
        base = f"{r['camera']}_{r['start']}"
        t_start = time.time(); det.predictor = None; tracks = {}; nfr = 0
        try:
            for t, f_ in frames(r['path']):
                nfr += 1; H, Wd = f_.shape[:2]
                res = det.track(f_, persist=True, tracker='botsort.yaml', classes=CLS, imgsz=args.imgsz, conf=0.3, verbose=False, device=gpu, half=True)[0]
                if res.boxes.id is None: continue
                xy = res.boxes.xyxy.cpu().numpy(); ids = res.boxes.id.int().cpu().numpy(); cf = res.boxes.conf.cpu().numpy(); ks = res.boxes.cls.int().cpu().numpy()
                P = [b for b, k in zip(xy, ks) if k == 0]
                for b, tid, c, k in zip(xy, ids, cf, ks):
                    if k == 0: continue
                    b = list(b)
                    if k == 3:  # bike -> union with rider(s)
                        w, h = b[2] - b[0], b[3] - b[1]
                        for p in P:
                            cx, cy = (p[0] + p[2]) / 2, (p[1] + p[3]) / 2
                            if b[0] - .3 * w <= cx <= b[2] + .3 * w and b[1] - 1.3 * h <= cy <= b[3]:
                                b = [min(b[0], p[0]), min(b[1], p[1]), max(b[2], p[2]), max(b[3], p[3])]
                    x1, y1, x2, y2 = [max(0, int(v)) for v in b]
                    if x2 - x1 < 8 or y2 - y1 < 8: continue
                    d = tracks.setdefault(int(tid), {'b': [], 'best': [], 'cls': []})
                    d['b'].append((t, x1, y1, x2, y2, float(c))); d['cls'].append(int(k))
                    if x2 - x1 >= MINW:
                        edge = x1 < 4 or y1 < 4 or x2 > Wd - 4 or y2 > H - 4
                        d['best'].append(((x2 - x1) * (y2 - y1) * float(c) * (0.3 if edge else 1.0), len(d['b']), f_[y1:y2, x1:x2].copy()))
                        if len(d['best']) > 3 * MAXC: d['best'] = sorted(d['best'], key=lambda z: -z[0])[:2 * MAXC]
            meta, E1, E2 = [], [], []
            for tid, d in tracks.items():
                if len(d['b']) < 4 or not d['best']: continue
                b = np.array(d['b']); cx = (b[:, 1] + b[:, 3]) / 2; cy = (b[:, 2] + b[:, 4]) / 2; wm = (b[:, 3] - b[:, 1]).mean()
                move = float(np.hypot(cx.max() - cx.min(), cy.max() - cy.min())); static = move < 0.6 * wm
                kc = max(set(d['cls']), key=d['cls'].count)
                best = sorted(d['best'], key=lambda z: -z[0])[:2 * MAXC]; best = sorted(best, key=lambda z: z[1])[::max(1, len(best) // MAXC)][:MAXC]
                key = f"{base}_{tid}"
                tt = lambda s: (r['t0'] + dt.timedelta(seconds=float(s))).isoformat(timespec='seconds')
                m = dict(id=key, camera=r['camera'], nvr=r['nvr'], file=r['file'], cls=kc, n=len(d['b']), move_px=round(move, 1), static=bool(static), t_start=tt(b[0, 0]), t_end=tt(b[-1, 0]), thumb=f'thumbs/{key}.jpg')
                im = Image.fromarray(cv2.cvtColor(best[len(best) // 2][2], cv2.COLOR_BGR2RGB)); im.thumbnail((200, 128)); im.save(out / m['thumb'], quality=75)
                if not static:
                    e1, e2 = embed([Image.fromarray(cv2.cvtColor(z[2], cv2.COLOR_BGR2RGB)) for z in best], [z[0] for z in best]); E1.append(e1); E2.append(e2); m['emb'] = len(E1) - 1
                else: m['emb'] = -1
                meta.append(m)
            if E1: np.savez_compressed(out / 'meta' / f'{base}.npz', clip=np.stack(E1).astype(np.float16), fast=np.stack(E2).astype(np.float16))
            json.dump(meta, open(out / 'meta' / f'{base}.json', 'w'))  # written last = completion marker
            print(f"[gpu{gpu}] {base} {len(meta)} tracklets ({sum(1 for m in meta if not m['static'])} moving) {nfr}fr {time.time() - t_start:.0f}s", flush=True)
        except Exception as e:
            import traceback; traceback.print_exc(); print('FAILED', r['file'], repr(e), flush=True)

def extract(args):
    import torch.multiprocessing as mp
    offsets = {k: float(v) for k, v in (x.split('=') for x in args.offsets.split(',') if x)}
    files = scan(args.root, offsets); out = Path(args.out); (out / 'meta').mkdir(parents=True, exist_ok=True)
    todo = [r for r in files if not (out / 'meta' / f"{r['camera']}_{r['start']}.json").exists()]
    for r in todo: r['t0'] = r['t0']
    print(f'{len(files)} files, {len(todo)} to do', flush=True)
    ctx = mp.get_context('spawn'); q = ctx.Queue()
    for r in todo: q.put(r)
    gpus = [int(g) for g in args.gpus.split(',')]
    ps = [ctx.Process(target=worker, args=(g, q, args, None)) for g in gpus for _ in range(args.per_gpu)]
    for p in ps: p.start()
    for p in ps: p.join()

# ---------------------------------------------------------------- topology
def load_topology(edge_files, chmap_file):
    """returns (camera -> graph node mapper, all-pairs travel time dict). Edge csv: source_camera,target_camera,distance_m,time_s"""
    if not edge_files: return None
    import networkx as nx
    G = nx.Graph()
    for ef in edge_files:
        for r in csv.DictReader(open(ef)):
            try: t = float(r.get('time_s') or 0) or float(r['distance_m']) / 8.0   # fallback ~29 km/h
            except Exception: continue
            a, b = r['source_camera'], r['target_camera']
            if not G.has_edge(a, b) or G[a][b]['t'] > t: G.add_edge(a, b, t=t)
    cm = {}
    if chmap_file:  # csv: camera (A1-D07), graph_camera (graph node id)
        for r in csv.DictReader(open(chmap_file)): cm[r['camera'].strip()] = r['graph_camera'].strip()
    T = dict(nx.all_pairs_dijkstra_path_length(G, weight='t'))
    print(f'topology: {G.number_of_nodes()} nodes, {G.number_of_edges()} edges, mapped cams: {len(cm)}', flush=True)
    return cm, T

def travel_matrix(cams, topo, default=np.nan):
    n = len(cams); M = np.full((n, n), default, dtype=np.float32)
    if not topo: return M
    cm, T = topo
    for i, a in enumerate(cams):
        ga = cm.get(a, a)
        for j, b in enumerate(cams):
            gb = cm.get(b, b)
            if ga == gb and a != b: M[i, j] = 0.0   # same site
            elif ga in T and gb in T[ga]: M[i, j] = T[ga][gb]
    return M

# ---------------------------------------------------------------- associate
def load(out):
    meta, C, Fa = [], [], []
    for jf in sorted(glob.glob(str(Path(out) / 'meta' / '*.json'))):
        m = json.load(open(jf)); npz = jf[:-5] + '.npz'
        if not os.path.exists(npz): continue
        z = np.load(npz)
        for x in m:
            if x['emb'] < 0: continue
            c = z['clip'][x['emb']].astype(np.float32); f = z['fast'][x['emb']].astype(np.float32)
            C.append(c / np.linalg.norm(c)); Fa.append(f / np.linalg.norm(f)); meta.append(x)
    F = np.concatenate([np.stack(C), 0.7 * np.stack(Fa)], 1); F /= np.linalg.norm(F, axis=1, keepdims=True)
    return meta, F.astype(np.float32)

def associate(args):
    import torch
    out = Path(args.out); meta, F = load(out); N = len(meta); print(f'{N} moving tracklets', flush=True)
    iso = lambda s: dt.datetime.fromisoformat(s).timestamp()
    ts = np.array([iso(m['t_start']) for m in meta]); te = np.array([iso(m['t_end']) for m in meta])
    cams = sorted({m['camera'] for m in meta}); ci = {c: i for i, c in enumerate(cams)}; cid = np.array([ci[m['camera']] for m in meta])
    bike = np.array([m['cls'] == 3 for m in meta])
    topo = load_topology(args.edges.split(',') if args.edges else [], args.chmap); TT = travel_matrix(cams, topo)
    has_topo = not np.all(np.isnan(TT)); dev = 'cuda' if torch.cuda.is_available() else 'cpu'
    Ft = torch.tensor(F, device=dev); tst = torch.tensor(ts, device=dev); tet = torch.tensor(te, device=dev); cit = torch.tensor(cid, device=dev)
    TTt = torch.tensor(np.nan_to_num(TT, nan=-1.0), device=dev); bt = torch.tensor(bike, device=dev)
    K = args.k; cand = {}
    for s in range(0, N, 2048):
        e = min(N, s + 2048); S = Ft[s:e] @ Ft.T
        # ordering: j after i  -> gap = ts[j] - te[i]; or before -> gap = ts[i] - te[j]
        g1 = tst[None, :] - tet[s:e, None]; g2 = tst[s:e, None] - tet[None, :]; gap = torch.maximum(g1, g2)      # >=0 means no overlap
        tt = TTt[cit[s:e, None], cit[None, :]]                                                                    # -1 = unknown
        ok = (cit[s:e, None] != cit[None, :]) & (bt[s:e, None] == bt[None, :]) & (gap >= -args.slack) & (gap <= args.max_gap)
        if has_topo:
            known = tt >= 0
            ok &= ~(known & (gap < 0.5 * tt - args.slack))            # physically impossible: too fast for the road distance
            ok &= ~(known & (gap > args.max_gap_known))                # path known but absurd dwell time
            S = S + torch.where(known, -args.topo_pen * torch.clamp(tt / 600.0, max=1.0) + args.topo_bonus * (tt <= 120).float(), torch.zeros_like(S))
        thr = torch.where(bt[s:e, None], torch.tensor(args.bike_thr, device=dev), torch.tensor(args.thr, device=dev))
        S = torch.where(ok & (S >= thr), S, torch.full_like(S, -9))
        v, ix = S.topk(min(K, N), dim=1)
        for a in range(e - s):
            cand[s + a] = {int(j): float(x) for x, j in zip(v[a].cpu(), ix[a].cpu()) if x > -9}
        print(f'knn {e}/{N}', end='\r', flush=True)
    edges = sorted(((min(i, j), max(i, j), max(w, cand[j].get(i, -9))) for i in cand for j, w in cand[i].items() if i in cand.get(j, {})), key=lambda x: -x[2])
    edges = sorted({(a, b): w for a, b, w in edges}.items(), key=lambda x: -x[1])   # mutual neighbours
    par = list(range(N)); mem = {i: [i] for i in range(N)}
    def find(x):
        while par[x] != x: par[x] = par[par[x]]; x = par[x]
        return x
    for (a, b), w in edges:
        ra, rb = find(a), find(b)
        if ra == rb or len(mem[ra]) + len(mem[rb]) > args.max_members: continue
        if any(cid[i] == cid[j] and ts[i] <= te[j] and ts[j] <= te[i] for i in mem[ra] for j in mem[rb]): continue
        par[rb] = ra; mem[ra] += mem.pop(rb)
    ids = []
    for r, mm in mem.items():
        if len({cid[i] for i in mm}) < 2: continue
        sims = [F[i] @ F[j] for i in mm for j in mm if i < j]; mm = sorted(mm, key=lambda i: ts[i])
        ids.append(dict(members=mm, n_cams=len({cid[i] for i in mm}), n_nvr=len({meta[i]['nvr'] for i in mm}), conf=float(np.mean(sims)), bike=bool(bike[mm[0]])))
    ids.sort(key=lambda d: (-d['n_nvr'], -d['conf'], -d['n_cams']))
    with open(out / 'identities.csv', 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['identity', 'type', 'conf', 'n_cams', 'n_nvr', 'camera', 'nvr', 't_start', 't_end', 'file', 'tracklet'])
        for k, d in enumerate(ids, 1):
            for i in d['members']: m = meta[i]; w.writerow([k, 'bike' if d['bike'] else 'vehicle', round(d['conf'], 3), d['n_cams'], d['n_nvr'], m['camera'], m['nvr'], m['t_start'], m['t_end'], m['file'], m['id']])
    print(f'{len(ids)} cross-camera identities ({sum(d["n_nvr"] > 1 for d in ids)} span >1 NVR) -> identities.csv', flush=True)
    sheets(out, meta, ids, args.per_sheet)

def sheets(out, meta, ids, per=5, cols=8):
    from PIL import Image, ImageDraw
    sd = out / 'sheets'; sd.mkdir(exist_ok=True); TW, TH = 200, 128 + 16
    for si in range(0, len(ids), per):
        rows = ids[si:si + per]; H = sum(24 + TH * ((len(d['members']) + cols - 1) // cols) for d in rows)
        im = Image.new('RGB', (TW * cols, H), 'white'); dr = ImageDraw.Draw(im); y = 0
        for k, d in enumerate(rows, si + 1):
            dr.rectangle([0, y, im.width, y + 22], fill=(30, 30, 30))
            dr.text((4, y + 5), f"ID {k}  {'BIKE' if d['bike'] else 'VEHICLE'}  {d['n_cams']} cams  {d['n_nvr']} NVR  conf {d['conf']:.2f}", fill='white'); y += 24
            for n, i in enumerate(d['members']):
                m = meta[i]; x = (n % cols) * TW; yy = y + (n // cols) * TH
                try: t = Image.open(out / m['thumb']).convert('RGB'); im.paste(t, (x, yy))
                except Exception: pass
                dr.text((x + 2, yy + 130), f"{m['camera']} {m['t_start'][5:10]} {m['t_start'][11:]}", fill='black')
            y += TH * ((len(d['members']) + cols - 1) // cols)
        im.save(sd / f'sheet_{si // per + 1:04d}.jpg', quality=88)
    print(f'{(len(ids) + per - 1) // per} sheets -> {sd}')

if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('cmd', choices=['extract', 'associate', 'all'])
    ap.add_argument('--root'); ap.add_argument('--weights'); ap.add_argument('--out', required=True)
    ap.add_argument('--gpus', default='0,1'); ap.add_argument('--per-gpu', type=int, default=2, dest='per_gpu')
    ap.add_argument('--det', default='yolo11s.pt'); ap.add_argument('--imgsz', type=int, default=960)
    ap.add_argument('--offsets', default='', help='per-NVR clock offset seconds added to file time, e.g. A1=-3.5,B2=0')
    ap.add_argument('--edges', default='', help='comma list of edge CSVs (source_camera,target_camera,distance_m,time_s)')
    ap.add_argument('--chmap', default='', help='CSV camera,graph_camera mapping our ids (A1-D07) to graph camera ids')
    ap.add_argument('--thr', type=float, default=0.55); ap.add_argument('--bike-thr', type=float, default=0.62, dest='bike_thr')
    ap.add_argument('--k', type=int, default=10); ap.add_argument('--slack', type=float, default=30.0)
    ap.add_argument('--max-gap', type=float, default=6 * 3600, dest='max_gap'); ap.add_argument('--max-gap-known', type=float, default=3600, dest='max_gap_known')
    ap.add_argument('--topo-pen', type=float, default=0.04, dest='topo_pen'); ap.add_argument('--topo-bonus', type=float, default=0.03, dest='topo_bonus')
    ap.add_argument('--max-members', type=int, default=40, dest='max_members'); ap.add_argument('--per-sheet', type=int, default=5, dest='per_sheet')
    a = ap.parse_args()
    if a.cmd in ('extract', 'all'): extract(a)
    if a.cmd in ('associate', 'all'): associate(a)
