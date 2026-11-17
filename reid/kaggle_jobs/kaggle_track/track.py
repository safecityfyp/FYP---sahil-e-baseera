import subprocess, sys
subprocess.run([sys.executable,'-m','pip','install','-q','ultralytics','transformers>=4.49'],check=False)
import os, csv, json, glob, datetime as dt, numpy as np, cv2, torch
from pathlib import Path
IN = Path(glob.glob('/kaggle/input/*/cultus_windows.csv')[0]).parent
W = Path('/kaggle/working'); (W/'crops').mkdir(exist_ok=True)
DEV = 0 if torch.cuda.is_available() else 'cpu'
FPS = 10; VEH = [2, 3, 5, 7]; MINW = 40; PRE = 60
rows = [r for r in csv.DictReader(open(IN/'cultus_windows.csv')) if r['status'] == 'ok']
print(len(rows), 'clips', 'device', DEV, flush=True)

def frames(path, fps=FPS):
    pr = json.loads(subprocess.run(['ffprobe','-v','quiet','-select_streams','v:0','-show_entries','stream=width,height','-of','json',str(path)],capture_output=True,text=True).stdout)
    w, h = pr['streams'][0]['width'], pr['streams'][0]['height']
    p = subprocess.Popen(['ffmpeg','-v','quiet','-i',str(path),'-vf',f'fps={fps}','-f','rawvideo','-pix_fmt','bgr24','-'], stdout=subprocess.PIPE)
    i = 0
    while True:
        b = p.stdout.read(w*h*3)
        if len(b) < w*h*3: break
        yield i/fps, np.frombuffer(b, np.uint8).reshape(h, w, 3); i += 1
    p.wait()

from ultralytics import YOLO
ALL = []
for r in rows:
    cam, sight = r['camera'], r['sighting']
    path = IN/'clips'/f"{cam}_{sight.replace(':','')}.mp4"
    t_sight = dt.datetime.strptime('20261009'+sight.replace(':',''), '%Y%m%d%H%M%S')
    clip_start = t_sight - dt.timedelta(seconds=min(PRE, float(r['offset_s'])))   # file-name time base
    det = YOLO('yolo11m.pt')   # fresh model = fresh tracker per clip
    tracks = {}
    for t, fr in frames(path):
        res = det.track(fr, persist=True, tracker='botsort.yaml', classes=VEH, imgsz=1280, conf=0.3, verbose=False, device=DEV)[0]
        if res.boxes.id is None: continue
        for (x1,y1,x2,y2), tid, c, k in zip(res.boxes.xyxy.cpu().numpy(), res.boxes.id.int().cpu().numpy(), res.boxes.conf.cpu().numpy(), res.boxes.cls.int().cpu().numpy()):
            d = tracks.setdefault(int(tid), {'b': [], 'best': []})
            ts = clip_start + dt.timedelta(seconds=t)
            d['b'].append((ts.isoformat(timespec='milliseconds'), float(x1),float(y1),float(x2),float(y2), float(c), int(k)))
            if x2-x1 >= MINW:
                d['best'].append(((x2-x1)*(y2-y1)*c, fr[int(y1):int(y2), int(x1):int(x2)].copy()))
                d['best'] = sorted(d['best'], key=lambda z: -z[0])[:5]
    n = 0
    for tid, d in tracks.items():
        if len(d['b']) < 3 or not d['best']: continue
        key = f"{cam}_{sight.replace(':','')}_{tid}"; crops = []
        for j, (_, im) in enumerate(d['best']):
            fn = f'crops/{key}_{j}.jpg'; cv2.imwrite(str(W/fn), im); crops.append(fn)
        ks = [x[6] for x in d['b']]
        ALL.append({'tracklet': key, 'camera': cam, 'sighting': sight, 'start': d['b'][0][0], 'end': d['b'][-1][0], 'n': len(d['b']),
                    'cls': max(set(ks), key=ks.count), 'box0': d['b'][0][1:5], 'box1': d['b'][-1][1:5], 'crops': crops}); n += 1
    print(cam, sight, n, 'tracklets', flush=True)
json.dump(ALL, open(W/'tracklets.json','w'))

from transformers import AutoModel, AutoProcessor
from PIL import Image
name = 'google/siglip2-base-patch16-224'
m = AutoModel.from_pretrained(name).to('cuda' if DEV == 0 else 'cpu').eval(); pr = AutoProcessor.from_pretrained(name)
E = []
with torch.no_grad():
    for tr in ALL:
        x = pr(images=[Image.open(W/c).convert('RGB') for c in tr['crops']], return_tensors='pt').to(m.device)
        f = torch.nn.functional.normalize(m.get_image_features(**x), dim=-1).mean(0)
        E.append(torch.nn.functional.normalize(f, dim=0).cpu().numpy())
np.save(W/'embeddings_siglip2.npy', np.stack(E))

# Labelling sheet: tracklets within +-10 s of each sighting (cars only)
html = ['<html><body style="font-family:sans-serif">']
for cam in sorted({t['camera'] for t in ALL}):
    ts = [t for t in ALL if t['camera'] == cam and t['cls'] in (2, 5, 7)]
    s = dt.datetime.strptime('2026-10-09 '+ts[0]['sighting'] if ts else '2026-10-09 00:00:00', '%Y-%m-%d %H:%M:%S')
    near = [t for t in ts if dt.datetime.fromisoformat(t['start'])-dt.timedelta(seconds=10) <= s <= dt.datetime.fromisoformat(t['end'])+dt.timedelta(seconds=10)]
    html.append(f'<h3>{cam} at {ts[0]["sighting"] if ts else "?"}: {len(near)} candidates</h3><div style="display:flex;flex-wrap:wrap;gap:8px">')
    html += [f'<figure><img src="{t["crops"][0]}" height="110"><figcaption>{t["tracklet"].split("_")[-1]} {t["start"][11:19]}</figcaption></figure>' for t in near]
    html.append('</div>')
open(W/'cultus_candidates.html','w').write('\n'.join(html+['</body></html>']))
print('DONE', len(ALL), 'tracklets', flush=True)
