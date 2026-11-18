"""Blind cross-camera association of vehicle tracklets using re-ID embeddings.

Inputs (bundle from the naval-oct9-mtmc Kaggle job):
  tracklets.json, emb_<model>.npy  (one L2-normalised vector per tracklet, same order)
  labels.json (optional): {"query": tracklet_id, "positives": {camera: tracklet_id or null}}

No sighting time is used for matching: every moving vehicle in each 2-minute window is a candidate.
Outputs: retrieval metrics per model (Rank-1/5, mAP), global identities from constrained clustering.
"""
import json, sys, argparse, numpy as np, datetime as dt
from collections import defaultdict

def load(bdir, models):
    T = json.load(open(f'{bdir}/tracklets.json'))
    E = {}
    for m in models:
        try: E[m] = np.load(f'{bdir}/emb_{m}.npy')
        except FileNotFoundError: pass
    return T, E

def ctr(b): return ((b[0]+b[2])/2, (b[1]+b[3])/2)
def moving(t, px=40, nmin=5):
    a, b = ctr(t['box0']), ctr(t['box1'])
    return t['cls'] in (2, 5, 7) and t['n'] >= nmin and np.hypot(a[0]-b[0], a[1]-b[1]) > px

def ts(s): return dt.datetime.fromisoformat(s)

def ensemble(E, w):
    parts = [w[m] * E[m] / np.linalg.norm(E[m], axis=1, keepdims=True) for m in w if m in E]
    F = np.concatenate(parts, 1); return F / np.linalg.norm(F, axis=1, keepdims=True)

def k_reciprocal(F, k1=20, k2=6, lam=0.3):
    """Zhong et al. 2017 re-ranking on a gallery-to-gallery basis (small N, dense)."""
    N = len(F); D = 2 - 2 * F @ F.T; D = np.maximum(D, 0); D = D / D.max(1, keepdims=True)
    V = np.zeros((N, N)); R = np.argsort(D, 1)
    for i in range(N):
        fwd = R[i, :k1+1]; bwd = R[fwd, :k1+1]; rec = fwd[np.where(bwd == i)[0]]
        exp = rec
        for c in rec:
            fc = R[c, :int(round(k1/2))+1]; bc = R[fc, :int(round(k1/2))+1]; rc = fc[np.where(bc == c)[0]]
            if len(np.intersect1d(rc, rec)) > 2/3*len(rc): exp = np.append(exp, rc)
        exp = np.unique(exp); wgt = np.exp(-D[i, exp]); V[i, exp] = wgt / wgt.sum()
    if k2 > 1: V = np.stack([V[R[i, :k2]].mean(0) for i in range(N)])
    J = np.zeros((N, N))
    for i in range(N):
        mn = np.minimum(V[i][None, :], V).sum(1); J[i] = 1 - mn / (2 - mn)
    return (1 - lam) * J + lam * D

def retrieval(T, F, idx, query, positives, rerank=False):
    """For each camera with a labelled positive: rank all moving tracklets of that camera window by similarity to the query."""
    pos = {T[i]['tracklet']: i for i in idx}
    qi = pos[query]; sub = np.array(idx)
    D = k_reciprocal(F[sub]) if rerank else 1 - F[sub] @ F[sub].T
    qrow = D[list(sub).index(qi)]
    out = {}
    for cam, tid in positives.items():
        if tid is None or tid not in pos: continue
        cand = [j for j, i in enumerate(sub) if T[i]['camera'] == cam]
        order = sorted(cand, key=lambda j: qrow[j])
        rank = [T[sub[j]]['tracklet'] for j in order].index(tid) + 1
        out[cam] = (rank, len(cand))
    return out

def cluster(T, F, idx, thr=0.45, rerank=True):
    """Average-linkage agglomerative clustering with cannot-link constraints:
       two tracklets of the same camera window that overlap in time cannot be one vehicle."""
    sub = list(idx); N = len(sub)
    D = k_reciprocal(F[sub]) if rerank else 1 - F[sub] @ F[sub].T
    st = [ts(T[i]['start']) for i in sub]; en = [ts(T[i]['end']) for i in sub]; cam = [T[i]['camera'] for i in sub]
    CL = np.zeros((N, N), bool)
    for a in range(N):
        for b in range(N):
            if a != b and cam[a] == cam[b] and st[a] <= en[b] and st[b] <= en[a]: CL[a, b] = True
    groups = {a: [a] for a in range(N)}
    while True:
        best = None; keys = list(groups)
        for x in range(len(keys)):
            for y in range(x+1, len(keys)):
                A, B = groups[keys[x]], groups[keys[y]]
                if CL[np.ix_(A, B)].any(): continue
                d = D[np.ix_(A, B)].mean()
                if d < thr and (best is None or d < best[0]): best = (d, keys[x], keys[y])
        if best is None: break
        _, x, y = best; groups[x] += groups.pop(y)
    gid = {}
    for g, (k, mem) in enumerate(sorted(groups.items(), key=lambda kv: -len(kv[1]))):
        for a in mem: gid[T[sub[a]]['tracklet']] = g
    return gid

if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('bundle'); ap.add_argument('--labels'); ap.add_argument('--thr', type=float, default=0.45)
    a = ap.parse_args()
    models = ['clipreid', 'fastreid', 'dinov2', 'siglip2']
    T, E = load(a.bundle, models)
    idx = [i for i, t in enumerate(T) if moving(t)]
    print(len(T), 'tracklets,', len(idx), 'moving vehicles in', len({T[i]['camera'] for i in idx}), 'cameras')
    combos = {m: {m: 1.0} for m in E}
    if 'clipreid' in E and 'fastreid' in E: combos['clipreid+fastreid'] = {'clipreid': 1.0, 'fastreid': 0.7}
    if a.labels:
        L = json.load(open(a.labels))
        for name, w in combos.items():
            F = ensemble(E, w)
            for rr in (False, True):
                r = retrieval(T, F, idx, L['query'], L['positives'], rerank=rr)
                ranks = np.array([v[0] for v in r.values()])
                print(f"{name:20s} rerank={rr!s:5s} cams={len(ranks):2d} R1={np.mean(ranks==1):.2f} R5={np.mean(ranks<=5):.2f} mAP={np.mean(1/ranks):.2f}")
    F = ensemble(E, combos.get('clipreid+fastreid', next(iter(combos.values()))))
    gid = cluster(T, F, idx, thr=a.thr)
    json.dump(gid, open(f'{a.bundle}/global_ids.json', 'w'))
    by = defaultdict(list)
    for k, g in gid.items(): by[g].append(k)
    multi = [v for v in by.values() if len({x.split('_')[0] for x in v}) > 1]
    print(len(by), 'identities;', len(multi), 'seen on 2+ cameras; largest:', sorted(len(v) for v in multi)[-5:])
