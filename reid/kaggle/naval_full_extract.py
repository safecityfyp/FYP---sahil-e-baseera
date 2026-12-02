import subprocess, sys
subprocess.run([sys.executable,'-m','pip','install','-q','ultralytics','transformers>=4.49','yacs','termcolor','tabulate'],check=False)
import os, csv, json, glob, time, datetime as dt, numpy as np, cv2, torch, tarfile, importlib.util, shutil, zipfile
from pathlib import Path
from PIL import Image
W = Path('/kaggle/working'); (W/'thumbs').mkdir(exist_ok=True); (W/'out').mkdir(exist_ok=True)
DEV = 0 if torch.cuda.is_available() else 'cpu'; dev = 'cuda' if DEV == 0 else 'cpu'
FPS = 5; MINW = 36; MAXC = 8; T0 = time.time(); LIMIT = 11.0*3600
cat = []
for c in glob.glob('/kaggle/input/**/catalogue.csv', recursive=True):
    for r in csv.DictReader(open(c)):
        r['path'] = str(Path(c).parent/r['file']); cat.append(r)
cat = [r for r in cat if r['start'] and float(r['duration_s'] or 0) > 0 and os.path.exists(r['path'])]
cat.sort(key=lambda r: (r['camera'], r['start']))
print(len(cat), 'files', sum(float(r['duration_s']) for r in cat)/3600, 'hours', flush=True)

# ---------------- embedding models ----------------
WD = Path(glob.glob('/kaggle/input/**/clipreid_veri_vit.pth', recursive=True)[0]).parent
def tens(ims, size, mean, std, scale255=False):
    X = torch.stack([torch.tensor(np.asarray(im.resize(size, Image.BICUBIC))).permute(2,0,1).float() for im in ims])
    if not scale255: X = X / 255.
    m = torch.tensor(mean).view(1,3,1,1); s_ = torch.tensor(std).view(1,3,1,1)
    return ((X - m) / s_).to(dev)
spec = importlib.util.spec_from_file_location('clipreid_vit', str(WD/'clipreid_vit.py')); cv = importlib.util.module_from_spec(spec); spec.loader.exec_module(cv)
sd = torch.load(WD/'clipreid_veri_vit.pth', map_location='cpu')
ve = cv.VisionTransformer(16,16,16,16,768,12,12,512); ve.load_state_dict({k[14:]:v.float() for k,v in sd.items() if k.startswith('image_encoder.')})
bn = torch.nn.BatchNorm1d(768); bp = torch.nn.BatchNorm1d(512)
bn.load_state_dict({k[11:]:v for k,v in sd.items() if k.startswith('bottleneck.')}); bp.load_state_dict({k[16:]:v for k,v in sd.items() if k.startswith('bottleneck_proj.')})
ve, bn, bp = ve.to(dev).eval(), bn.to(dev).eval(), bp.to(dev).eval()
tarfile.open(WD/'fastreid_code.tgz').extractall('/kaggle/temp_fr'); sys.path.insert(0, '/kaggle/temp_fr')
from fastreid.config import get_cfg
from fastreid.modeling.meta_arch import build_model
from fastreid.utils.checkpoint import Checkpointer
cfg = get_cfg(); cfg.merge_from_file('/kaggle/temp_fr/configs/VeRi/sbs_R50-ibn.yml'); cfg.MODEL.BACKBONE.PRETRAIN = False; cfg.MODEL.DEVICE = dev
fr = build_model(cfg); Checkpointer(fr).load(str(WD/'veri_sbs_R50-ibn.pth')); fr.eval()
def embed(ims, q):
    """ims: list of PIL crops of one tracklet -> (clipreid 1280, fastreid 2048) quality-weighted, flip-averaged, L2-normalised"""
    w = torch.tensor(q, dtype=torch.float32, device=dev); w = w / w.sum()
    with torch.no_grad():
        X = tens(ims, (256,256), [0.5]*3, [0.5]*3); outs = []
        for x in (X, torch.flip(X, [3])):
            _, b, c = ve(x); outs.append(torch.cat([bn(b[:,0]), bp(c[:,0])], 1))
        a = (outs[0] + outs[1]) / 2
        Y = tens(ims, (256,256), [0,0,0], [1,1,1], scale255=True)
        f = (fr(Y) + fr(torch.flip(Y, [3]))) / 2
        pool = lambda F: torch.nn.functional.normalize((torch.nn.functional.normalize(F.float(), dim=-1) * w[:, None]).sum(0), dim=0).cpu().numpy()
        return pool(a), pool(f)

# ---------------- detection / tracking ----------------
from ultralytics import YOLO
det = YOLO('yolo11s.pt')
CLS = [0, 2, 3, 5, 7]   # person, car, motorcycle, bus, truck
def frames(path, fps=FPS):
    pr = json.loads(subprocess.run(['ffprobe','-v','quiet','-select_streams','v:0','-show_entries','stream=width,height','-of','json',str(path)],capture_output=True,text=True).stdout)
    w, h = pr['streams'][0]['width'], pr['streams'][0]['height']
    sc = min(1.0, 1280/w); w2, h2 = int(w*sc)//2*2, int(h*sc)//2*2
    p = subprocess.Popen(['ffmpeg','-v','quiet','-i',str(path),'-vf',f'fps={fps},scale={w2}:{h2}','-f','rawvideo','-pix_fmt','bgr24','-'], stdout=subprocess.PIPE, bufsize=10**8)
    i = 0
    while True:
        b = p.stdout.read(w2*h2*3)
        if len(b) < w2*h2*3: break
        yield i/fps, np.frombuffer(b, np.uint8).reshape(h2, w2, 3); i += 1
    p.stdout.close(); p.wait()
def union_riders(boxes, cls):
    """attach persons sitting on a motorcycle: union box = bike + rider(s)"""
    out = []
    P = [b for b, k in zip(boxes, cls) if k == 0]
    for b, k in zip(boxes, cls):
        if k == 0: continue
        b = list(b)
        if k == 3:
            w, h = b[2]-b[0], b[3]-b[1]
            for p in P:
                cx, cy = (p[0]+p[2])/2, (p[1]+p[3])/2
                if b[0]-0.3*w <= cx <= b[2]+0.3*w and b[1]-1.3*h <= cy <= b[3]:
                    b = [min(b[0],p[0]), min(b[1],p[1]), max(b[2],p[2]), max(b[3],p[3])]
        out.append(b)
    return out

def process(r, fidx):
    cam = r['camera']; t_file = dt.datetime.strptime(r['start'], '%Y%m%d%H%M%S')
    det.predictor = None   # reset tracker state per file
    tracks = {}
    t_start = time.time(); nfr = 0
    for t, fr_ in frames(r['path']):
        nfr += 1; H, Wd = fr_.shape[:2]
        res = det.track(fr_, persist=True, tracker='botsort.yaml', classes=CLS, imgsz=960, conf=0.3, verbose=False, device=DEV, half=True)[0]
        if res.boxes.id is None: continue
        xy = res.boxes.xyxy.cpu().numpy(); ids = res.boxes.id.int().cpu().numpy(); cf = res.boxes.conf.cpu().numpy(); ks = res.boxes.cls.int().cpu().numpy()
        P = [b for b, k in zip(xy, ks) if k == 0]
        for b, tid, c, k in zip(xy, ids, cf, ks):
            if k == 0: continue
            b = list(b)
            if k == 3:
                w, h = b[2]-b[0], b[3]-b[1]
                for p in P:
                    cx, cy = (p[0]+p[2])/2, (p[1]+p[3])/2
                    if b[0]-0.3*w <= cx <= b[2]+0.3*w and b[1]-1.3*h <= cy <= b[3]:
                        b = [min(b[0],p[0]), min(b[1],p[1]), max(b[2],p[2]), max(b[3],p[3])]
            x1, y1, x2, y2 = [max(0, int(v)) for v in b]
            if x2-x1 < 8 or y2-y1 < 8: continue
            d = tracks.setdefault(int(tid), {'b': [], 'best': [], 'cls': []})
            d['b'].append((t, x1, y1, x2, y2, float(c))); d['cls'].append(int(k))
            if x2-x1 >= MINW:
                edge = x1 < 4 or y1 < 4 or x2 > Wd-4 or y2 > H-4
                q = (x2-x1)*(y2-y1)*float(c)*(0.3 if edge else 1.0)
                d['best'].append((q, len(d['b']), fr_[y1:y2, x1:x2].copy()))
                if len(d['best']) > 3*MAXC: d['best'] = sorted(d['best'], key=lambda z: -z[0])[:2*MAXC]
    meta, E1, E2 = [], [], []
    for tid, d in tracks.items():
        if len(d['b']) < 4 or not d['best']: continue
        b = np.array(d['b']); cx = (b[:,1]+b[:,3])/2; cy = (b[:,2]+b[:,4])/2; wmean = (b[:,3]-b[:,1]).mean()
        move = float(np.hypot(cx.max()-cx.min(), cy.max()-cy.min()))
        static = move < 0.6*wmean
        kcls = max(set(d['cls']), key=d['cls'].count)
        best = sorted(d['best'], key=lambda z: -z[0])[:2*MAXC]; best = sorted(best, key=lambda z: z[1])[::max(1, len(best)//MAXC)][:MAXC]
        key = f"{cam}_{r['start']}_{tid}"
        m = dict(id=key, camera=cam, nvr=cam.split('-')[0], file=r['file'], cls=kcls, n=len(d['b']), move_px=round(move,1), static=bool(static),
                 t_start=(t_file+dt.timedelta(seconds=float(b[0,0]))).isoformat(timespec='seconds'), t_end=(t_file+dt.timedelta(seconds=float(b[-1,0]))).isoformat(timespec='seconds'),
                 box0=[float(v) for v in b[0,1:5]], box1=[float(v) for v in b[-1,1:5]])
        # thumbs: best crop, height 128
        im = Image.fromarray(cv2.cvtColor(best[len(best)//2][2], cv2.COLOR_BGR2RGB)); im.thumbnail((200,128)); m['thumb'] = f'thumbs/{key}.jpg'; im.save(W/m['thumb'], quality=75)
        if not static:
            ims = [Image.fromarray(cv2.cvtColor(z[2], cv2.COLOR_BGR2RGB)) for z in best]
            e1, e2 = embed(ims, [z[0] for z in best]); E1.append(e1); E2.append(e2); m['emb'] = len(E1)-1
        else: m['emb'] = -1
        meta.append(m)
    base = f"{cam}_{r['start']}"
    json.dump(meta, open(W/'out'/f'{base}.json','w'))
    if E1: np.savez_compressed(W/'out'/f'{base}.npz', clip=np.stack(E1).astype(np.float16), fast=np.stack(E2).astype(np.float16))
    print(f"{fidx}/{len(cat)} {cam} {r['start']} {len(meta)} tracklets ({sum(1 for m in meta if not m['static'])} moving) frames={nfr} {time.time()-t_start:.0f}s elapsed={(time.time()-T0)/60:.0f}min", flush=True)

for i, r in enumerate(cat, 1):
    if time.time()-T0 > LIMIT: print('time limit, stopping', flush=True); break
    try: process(r, i)
    except Exception as e:
        import traceback; traceback.print_exc(); print('FAILED', r['file'], repr(e), flush=True)

with zipfile.ZipFile(W/'meta.zip','w',zipfile.ZIP_DEFLATED) as z:
    for f in (W/'out').glob('*'): z.write(f, f.name)
with zipfile.ZipFile(W/'thumbs.zip','w',zipfile.ZIP_STORED) as z:
    for f in (W/'thumbs').glob('*.jpg'): z.write(f, 'thumbs/'+f.name)
shutil.rmtree(W/'thumbs', ignore_errors=True); shutil.rmtree(W/'out', ignore_errors=True)
print('DONE', flush=True)
