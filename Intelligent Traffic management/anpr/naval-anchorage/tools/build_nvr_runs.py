# Builds one Kaggle notebook per NVR (kaggle/nvr_runs/anpr-nvr-<nvr>/) that runs BOTH the v1 and v2
# ANPR pipelines on the same 2-minute window of every camera in that NVR's dataset.
#
#   python tools/build_nvr_runs.py            # all 12 NVRs, 2-minute windows
#   python tools/build_nvr_runs.py --smoke    # one tiny smoke-test notebook (1 camera, 20 s)
#
# Window rule (same for every camera): wall-clock 16:35:00-16:37:00 on 9 Oct 2026 when a file covers it,
# otherwise the first file that is at least 4 min long, starting 60 s in (skips start-of-file glitches).
import csv, json, os, sys, copy
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USER = 'muhammmadammar'
MODEL_DATASET = f'{USER}/anpr-video-detector-model'
NVRS = ['a1', 'a2', 'a3', 'a4', 'b1', 'b2', 'b3', 'b4', 'c1', 'c2', 'c3', 'c4']
WINDOW_S = 120
WORKERS_PER_GPU = 2
TARGET = datetime(2026, 10, 9, 16, 35, 0)


def pick_window(rows):
    rows = sorted(rows, key=lambda r: r['start'])
    for r in rows:
        st = datetime.strptime(r['start'], '%Y%m%d%H%M%S')
        off = (TARGET - st).total_seconds()
        if 0 <= off and off + WINDOW_S <= float(r['duration_s']):
            return r, off, 'clock 16:35'
    for r in rows:
        if float(r['duration_s']) >= 240:
            return r, 60.0, 'first file +60s'
    r = max(rows, key=lambda r: float(r['duration_s']))
    return r, 0.0, 'longest file'


def manifest(nvr):
    cams = {}
    for r in csv.DictReader(open(os.path.join(ROOT, 'kaggle', 'nvr_catalogues', f'{nvr}.csv'), encoding='utf-8')):
        if r['file'].lower().endswith('.mp4'):
            cams.setdefault(r['camera'], []).append(r)
    out = []
    for cam in sorted(cams, key=lambda c: (len(c), c)):
        r, off, why = pick_window(cams[cam])
        st = datetime.strptime(r['start'], '%Y%m%d%H%M%S')
        out.append(dict(camera=cam, file=r['file'], offset_s=round(off, 1), why=why,
                        clock=datetime.fromtimestamp(st.timestamp() + off).strftime('%H:%M:%S'),
                        res=f"{r['width']}x{r['height']}", codec=r['codec']))
    return out


def md(s):
    return dict(cell_type='markdown', metadata={}, source=s.strip('\n'))


def code(s):
    return dict(cell_type='code', metadata={}, execution_count=None, outputs=[], source=s.strip('\n'))


core_v2 = open(os.path.join(ROOT, 'src', 'anpr_core.py'), encoding='utf-8').read()
core_v1 = open(os.path.join(ROOT, 'src', 'anpr_core_v1.py'), encoding='utf-8').read()
WORKER = open(os.path.join(ROOT, 'tools', 'nvr_worker.py'), encoding='utf-8').read()

CELLS = [
    md('''
# ANPR v1 vs v2 on NVR __NVR__ (Naval Anchorage, 9 Oct 2026)

Runs the **v1** and **v2** pipelines on the same 2-minute window of every camera in this NVR.
Outputs: `/kaggle/working/results/<NVR>/<camera>/{v1,v2}/` with `annotated.mp4`, `contact_sheet.jpg`, `events.csv`,
`reads.csv`, `plates/`, `summary.json`; plus `camera_manifest.csv`, `comparison.csv` and `all_events_{v1,v2}.csv`.
'''),
    code('''
%pip install -q -U "ultralytics>=8.4" "fast-plate-ocr==1.1.0" "open-image-models==0.6.0" lap
%pip uninstall -q -y onnxruntime
%pip install -q "onnxruntime-gpu==1.26.0"
'''),
    code('''
import os, sys, glob, json, platform, subprocess, shutil, time, traceback, torch
print('Python', platform.python_version(), '| torch', torch.__version__, '| CUDA', torch.cuda.is_available())
import onnxruntime as ort
try:
    ort.preload_dlls()
except Exception as e:
    print('preload_dlls:', e)
print('ORT providers', ort.get_available_providers())
DEVICE = 'cuda' if torch.cuda.is_available() else 'cpu'
NVR = '__NVR__'
WINDOW_S = __WINDOW_S__
MANIFEST = __MANIFEST__
FILES = {os.path.basename(p): p for p in glob.glob('/kaggle/input/**/*.mp4', recursive=True)}
EXTRA_PLATE_MODELS = sorted(glob.glob('/kaggle/input/**/*.pt', recursive=True))
OUT = f'/kaggle/working/results/{NVR}'; CLIPS = '/kaggle/working/clips'
os.makedirs(OUT, exist_ok=True); os.makedirs(CLIPS, exist_ok=True)
print(len(FILES), 'videos found; plate models', EXTRA_PLATE_MODELS)
missing = [m['file'] for m in MANIFEST if m['file'] not in FILES]
print('missing:', missing)
'''),
    code('%%writefile /kaggle/working/anpr_core.py\n' + core_v2),
    code('%%writefile /kaggle/working/anpr_core_v1.py\n' + core_v1),
    code('%%writefile /kaggle/working/nvr_worker.py\n' + WORKER),
    code('''
# Launch GPU workers: every visible GPU gets WORKERS_PER_GPU processes pulling cameras from a shared queue.
import json, subprocess, time, glob, os
n_gpu = max(1, torch.cuda.device_count())
WORKERS_PER_GPU = __WPG__
# biggest frames first so the long cameras start early and the queue stays balanced
order = sorted(MANIFEST, key=lambda m: -int(m['res'].split('x')[0]) * int(m['res'].split('x')[1]))
json.dump(order, open('/kaggle/working/manifest.json', 'w'))
os.makedirs('/kaggle/working/logs', exist_ok=True)
procs = []
for w in range(n_gpu * WORKERS_PER_GPU):
    env = dict(os.environ, CUDA_VISIBLE_DEVICES=str(w % n_gpu), OMP_NUM_THREADS='1')
    lf = open(f'/kaggle/working/logs/worker{w}.log', 'w')
    procs.append((subprocess.Popen([sys.executable, '-u', '/kaggle/working/nvr_worker.py', str(w), NVR, str(WINDOW_S),
                                    '/kaggle/working/manifest.json'], env=env, stdout=lf, stderr=subprocess.STDOUT), lf))
    time.sleep(20)   # stagger model loading
print(f'{len(procs)} workers on {n_gpu} GPU(s)')
seen = {}
while any(p.poll() is None for p, _ in procs):
    time.sleep(120)
    for w in range(len(procs)):
        for line in open(f'/kaggle/working/logs/worker{w}.log', errors='ignore').read().splitlines():
            if ('plates,' in line or '=====' in line or 'Error' in line) and (w, line) not in seen:
                seen[(w, line)] = 1; print(line, flush=True)
    print(f'-- {len(glob.glob("/kaggle/working/rows/*.json"))}/{len(MANIFEST)} cameras done', flush=True)
for _, lf in procs:
    lf.close()
'''),
    code('''
# Assemble comparison tables
import pandas as pd
rows = [json.load(open(f)) for f in sorted(glob.glob('/kaggle/working/rows/*.json'))]
ev = {'v1': [], 'v2': []}
for r in rows:
    for ver in ev:
        p = f'{OUT}/{r["camera"]}/{ver}/events.csv'
        if r.get('status') == 'ok' and os.path.exists(p) and os.path.getsize(p) > 5:
            ev[ver] += pd.read_csv(p).to_dict('records')
for r in rows:
    if r.get('status') != 'ok':
        continue
    e1 = [e for e in ev['v1'] if e['camera'] == r['camera']]; e2 = [e for e in ev['v2'] if e['camera'] == r['camera']]
    p1, p2 = {e['plate'] for e in e1}, {e['plate'] for e in e2}
    r.update(both=' '.join(sorted(p1 & p2)), v1_only=' '.join(sorted(p1 - p2)), v2_only=' '.join(sorted(p2 - p1)),
             v2_confirmed=sum(1 for e in e2 if e.get('status') == 'confirmed'),
             v1_bikes=sum(1 for e in e1 if e['vehicle'] == 'motorcycle'), v2_bikes=sum(1 for e in e2 if e['vehicle'] == 'motorcycle'))
cmp_df = pd.DataFrame(rows); cmp_df.to_csv('/kaggle/working/comparison.csv', index=False)
pd.DataFrame(MANIFEST).to_csv('/kaggle/working/camera_manifest.csv', index=False)
for ver in ev:
    pd.DataFrame(ev[ver]).to_csv(f'/kaggle/working/all_events_{ver}.csv', index=False)
cmp_df[['camera', 'res', 'clock', 'worker', 'wall_s', 'v1_plate_events', 'v2_plate_events', 'v2_confirmed', 'v1_proc_fps', 'v2_proc_fps', 'status']]
'''),
    code('''
shutil.rmtree('/kaggle/working/claims', ignore_errors=True)
for d in glob.glob('/kaggle/working/clips*'):
    shutil.rmtree(d, ignore_errors=True)
!cd /kaggle/working && rm -f yolo26s.pt && zip -q -r anpr_results_small.zip comparison.csv camera_manifest.csv all_events_v1.csv all_events_v2.csv results -x "*.mp4"
!du -sh /kaggle/working/results; ls -la /kaggle/working
'''),
]


def write(slug, nvr, man, window_s, datasets):
    d = os.path.join(ROOT, 'kaggle', 'nvr_runs', slug)
    os.makedirs(d, exist_ok=True)
    cs = copy.deepcopy(CELLS)
    for c in cs:
        c['source'] = (c['source'].replace('__NVR__', nvr.upper()).replace('__WINDOW_S__', str(window_s))
                       .replace('__MANIFEST__', json.dumps(man, indent=1)).replace('__WPG__', str(WORKERS_PER_GPU))).splitlines(keepends=True)
    nb = dict(cells=cs, metadata=dict(kernelspec=dict(display_name='Python 3', language='python', name='python3'),
                                      language_info=dict(name='python')), nbformat=4, nbformat_minor=5)
    json.dump(nb, open(os.path.join(d, f'{slug}.ipynb'), 'w', encoding='utf-8'), indent=1)
    meta = dict(id=f'{USER}/{slug}', title=slug, code_file=f'{slug}.ipynb', language='python',
                kernel_type='notebook', is_private=True, enable_gpu=True, enable_internet=True,
                machine_shape='NvidiaTeslaT4', dataset_sources=datasets + [MODEL_DATASET],
                competition_sources=[], kernel_sources=[])
    json.dump(meta, open(os.path.join(d, 'kernel-metadata.json'), 'w'), indent=1)
    print(f'{slug}: {len(man)} cameras')


if __name__ == '__main__':
    if '--fix' in sys.argv:
        nvr, cams = sys.argv[sys.argv.index('--fix') + 1].split(':'); keep = cams.split(',')
        write(f'anpr-nvr-{nvr}fix', nvr, [x for x in manifest(nvr) if x['camera'] in keep], WINDOW_S, [f'{USER}/naval-oct9-{nvr}'])
        sys.exit()
    if '--smoke' in sys.argv:
        m = [x for x in manifest('a4') if x['camera'] == 'A4-CH8']
        write('anpr-nvr-smoke', 'a4', m, 20, [f'{USER}/naval-oct9-a4'])
    else:
        allm = []
        for n in NVRS:
            m = manifest(n); allm += [dict(nvr=n.upper(), **x) for x in m]
            write(f'anpr-nvr-{n}', n, m, WINDOW_S, [f'{USER}/naval-oct9-{n}'])
        with open(os.path.join(ROOT, 'kaggle', 'nvr_runs', 'camera_manifest_all.csv'), 'w', newline='') as f:
            w = csv.DictWriter(f, fieldnames=list(allm[0])); w.writeheader(); w.writerows(allm)
        print(len(allm), 'cameras total')
