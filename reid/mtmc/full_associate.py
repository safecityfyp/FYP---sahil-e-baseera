"""Blind multi-camera association over FULL-footage tracklets (output of full.py on Kaggle).

  python full_associate.py <dir with meta/ (json+npz) and thumbs/> --out sheets [--thr 0.55] [--bike-thr 0.62]

Steps: load moving tracklets -> ensemble embedding (CLIP-ReID + 0.7*FastReID, L2-normalised)
-> cross-camera kNN edges (mutual top-k, sim >= thr, time-compatible) -> union-find with cannot-link
(two tracklets of one camera that overlap in time cannot be the same vehicle)
-> keep identities on >= 2 cameras, rank by confidence -> montage sheets (camera, time, id under each tile).
"""
import json, glob, os, sys, argparse, datetime as dt, numpy as np
from collections import defaultdict
from PIL import Image, ImageDraw

def load(d):
    meta, F = [], []
    for jf in sorted(glob.glob(f'{d}/meta/*.json')):
        m = json.load(open(jf)); z = f'{jf[:-5]}.npz'
        if not os.path.exists(z): continue
        Z = np.load(z); c = Z['clip'].astype(np.float32); f = Z['fast'].astype(np.float32)
        for t in m:
            if t['emb'] < 0: continue
            e = np.concatenate([c[t['emb']] / np.linalg.norm(c[t['emb']]), 0.7 * f[t['emb']] / np.linalg.norm(f[t['emb']])])
            F.append(e / np.linalg.norm(e)); meta.append(t)
    return meta, np.stack(F)

def ts(s): return dt.datetime.fromisoformat(s)

def associate(meta, F, thr=0.55, bike_thr=0.62, k=10):
    N = len(meta); cam = np.array([m['camera'] for m in meta]); cls = np.array([m['cls'] for m in meta])
    st = np.array([ts(m['t_start']).timestamp() for m in meta]); en = np.array([ts(m['t_end']).timestamp() for m in meta])
    isbike = cls == 3; tht = np.where(isbike, bike_thr, thr)
    # kNN restricted to the same vehicle family (bike vs non-bike), different camera
    nn = []
    for fam in (True, False):
        idx = np.where(isbike == fam)[0]
        for a in range(0, len(idx), 2048):
            blk = idx[a:a+2048]; S = F[blk] @ F[idx].T
            S[cam[blk][:, None] == cam[idx][None, :]] = -1       # cross-camera only
            top = np.argpartition(-S, min(k, S.shape[1]-1), axis=1)[:, :k]
            for r, row in enumerate(top):
                for c in row:
                    if S[r, c] >= tht[blk[r]]: nn.append((float(S[r, c]), int(blk[r]), int(idx[c])))
    nn.sort(reverse=True)
    parent = list(range(N)); members = {i: [i] for i in range(N)}
    def find(x):
        while parent[x] != x: parent[x] = parent[parent[x]]; x = parent[x]
        return x
    def conflict(A, B):
        for i in A:
            for j in B:
                if cam[i] == cam[j] and st[i] <= en[j] and st[j] <= en[i]: return True
        return False
    mutual = {}
    for s, i, j in nn: mutual[(i, j)] = s
    for s, i, j in nn:
        if (j, i) not in mutual: continue                                   # mutual neighbours only
        a, b = find(i), find(j)
        if a == b or len(members[a]) + len(members[b]) > 40 or conflict(members[a], members[b]): continue
        parent[b] = a; members[a] += members.pop(b)
    out = []
    for r, mem in members.items():
        cams = {cam[i] for i in mem}
        if len(cams) < 2: continue
        C = F[mem].mean(0); C /= np.linalg.norm(C); sims = F[mem] @ C
        out.append(dict(members=sorted(mem, key=lambda i: st[i]), n_cams=len(cams), conf=float(np.min(sims)), mean=float(sims.mean()), cls=int(np.bincount(cls[mem]).argmax())))
    out.sort(key=lambda o: (-o['conf'], -o['n_cams']))
    return out

def sheets(meta, ids, d, out, per=5, cols=8):
    os.makedirs(out, exist_ok=True); n = 0
    for s in range(0, len(ids), per):
        ch = ids[s:s+per]; S = Image.new('RGB', (cols*200, len(ch)*160), 'white'); dr = ImageDraw.Draw(S)
        for r, o in enumerate(ch):
            dr.text((2, r*160+2), f"ID {s+r+1}  cams={o['n_cams']} conf={o['conf']:.2f} {'BIKE' if o['cls']==3 else 'VEHICLE'}", fill='red')
            for c, i in enumerate(o['members'][:cols]):
                t = meta[i]; p = f'{d}/{t["thumb"]}'
                if os.path.exists(p):
                    im = Image.open(p); im.thumbnail((196, 128)); S.paste(im, (c*200, r*160+14))
                dr.text((c*200+2, r*160+144), f"{t['camera']} {t['t_start'][11:19]}", fill='black')
        S.save(f'{out}/sheet_{n+1:04d}.png'); n += 1
    return n

if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('dir'); ap.add_argument('--out', default='sheets'); ap.add_argument('--thr', type=float, default=0.55)
    ap.add_argument('--bike-thr', type=float, default=0.62); ap.add_argument('--max-sheets', type=int, default=40)
    a = ap.parse_args()
    meta, F = load(a.dir); print(len(meta), 'moving tracklets')
    ids = associate(meta, F, a.thr, a.bike_thr)
    print(len(ids), 'identities on >= 2 cameras;', sum(o['cls'] == 3 for o in ids), 'bikes')
    json.dump([dict(ids=[meta[i]['id'] for i in o['members']], cams=o['n_cams'], conf=o['conf'], cls=o['cls']) for o in ids], open(f'{a.out}.json', 'w'))
    print(sheets(meta, ids[:a.max_sheets*5], a.dir, a.out), 'sheets')
