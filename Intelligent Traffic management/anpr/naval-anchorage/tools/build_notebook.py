# Builds kaggle/anpr-naval-anchorage.ipynb from src/anpr_core.py.
import json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
core = open(os.path.join(ROOT, 'src', 'anpr_core.py'), encoding='utf-8').read()


def md(s):
    return dict(cell_type='markdown', metadata={}, source=s.strip('\n'))


def code(s):
    return dict(cell_type='code', metadata={}, execution_count=None, outputs=[], source=s.strip('\n'))


cells = [
    md('''
# ANPR v2: Naval Anchorage Islamabad

Vehicle-first plate recognition for mixed commercial IP cameras (high mounts, oblique angles, small plates, bikes).

**Pipeline:** YOLO26s vehicle detection + ByteTrack → plate detector ensemble on vehicle crops → deskew + enhancement →
fast-plate-ocr CCT-S v2 (RGB, batched) → Pakistani plate-format check → per-vehicle multi-frame character fusion → one event per vehicle.

**Inputs:** every `.mp4` under `/kaggle/input`. Optional: any `.pt` plate detector you attach is added to the ensemble.

**Outputs** (in `/kaggle/working/results/<video>/`): `annotated.mp4`, `events.csv`, `reads.csv`, `plates/*.jpg`, `summary.json`,
plus `all_events.csv` and `run_summary.csv` across videos.
'''),
    code('''
# 1. Install
%pip install -q -U "ultralytics>=8.4" "fast-plate-ocr==1.1.0" "open-image-models==0.6.0" lap
%pip uninstall -q -y onnxruntime
%pip install -q "onnxruntime-gpu==1.26.0"   # last PyPI build for CUDA 12.x (Kaggle torch is cu12x)
'''),
    code('''
# 2. Environment + inputs
import os, glob, platform, torch
print('Python', platform.python_version(), '| torch', torch.__version__, '| CUDA', torch.cuda.is_available())
if torch.cuda.is_available():
    print('GPU', torch.cuda.get_device_name(0))
import onnxruntime as ort
try:
    ort.preload_dlls()   # use the CUDA/cuDNN libraries shipped with torch
except Exception as e:
    print('preload_dlls:', e)
print('ORT providers', ort.get_available_providers())
DEVICE = 'cuda' if torch.cuda.is_available() else 'cpu'

VIDEO_NAMES = __VIDEO_NAMES__   # empty = every .mp4 attached
VIDEOS = sorted(p for p in glob.glob('/kaggle/input/**/*.mp4', recursive=True)
                if not VIDEO_NAMES or os.path.basename(p) in VIDEO_NAMES)
EXTRA_PLATE_MODELS = sorted(glob.glob('/kaggle/input/**/*.pt', recursive=True))
OUT_ROOT = '/kaggle/working/results'
os.makedirs(OUT_ROOT, exist_ok=True)
print('Videos:', *VIDEOS, sep='\\n  ')
print('Extra plate models:', EXTRA_PLATE_MODELS)
'''),
    md('### 3. ANPR core (same code as `src/anpr_core.py`)'),
    code('%%writefile /kaggle/working/anpr_core.py\n' + core),
    code('''
# 4. Configuration + per-camera profiles
import sys, importlib
sys.path.insert(0, '/kaggle/working')
import anpr_core as A
importlib.reload(A)

A.CFG.update(
    frame_stride=1,          # analyse every frame (25 fps); 2 halves the cost
    vehicle_imgsz=1280,
    plate_models=['oim:yolo-v9-s-608-license-plate-end2end'] + EXTRA_PLATE_MODELS,
)
# Optional per-camera overrides, keyed by video file stem. ROI = polygon in
# normalised (x, y) coords; vehicles whose bottom-centre falls outside are ignored.
CAMERA_PROFILES = {
    # 'A2-D7 10Min QSChowk': dict(roi=[(0.0, 0.35), (1.0, 0.35), (1.0, 1.0), (0.0, 1.0)]),
}
print(A.CFG)
'''),
    code('''
# 5. Load models
from fast_plate_ocr import LicensePlateRecognizer
plate_det = A.PlateDetectorEnsemble(A.CFG['plate_models'], A.CFG['plate_conf'], DEVICE)
try:
    ocr = LicensePlateRecognizer(A.CFG['ocr_model'], device='cuda' if 'CUDAExecutionProvider' in ort.get_available_providers() else 'cpu')
except Exception as e:
    print('OCR on GPU failed, using CPU:', e)
    ocr = LicensePlateRecognizer(A.CFG['ocr_model'], device='cpu')
print('Plate detectors:', [k for k, _ in plate_det.models])
print('OCR session providers  :', ocr.model.get_providers())
for k, m in plate_det.models:
    if k == 'oim':
        sess = next((v for v in vars(m).values() if hasattr(v, 'get_providers')), None)
        print('Plate ONNX providers  :', sess.get_providers() if sess else '?')
'''),
    code('''
# 6. Run every video
import pandas as pd
all_events, summaries = [], []
for v in VIDEOS:
    stem = os.path.splitext(os.path.basename(v))[0]
    print(f'=== {stem}')
    ev, s = A.process_video(v, os.path.join(OUT_ROOT, stem), plate_det, ocr, device=DEVICE,
                            camera_profile=CAMERA_PROFILES.get(stem), log_every=500)
    pd.DataFrame(ev).to_csv(os.path.join(OUT_ROOT, stem, 'events.csv'), index=False)
    all_events += ev; summaries.append(s)
    print(s)
ev_df = pd.DataFrame(all_events); sm_df = pd.DataFrame(summaries)
ev_df.to_csv('/kaggle/working/all_events.csv', index=False)
sm_df.to_csv('/kaggle/working/run_summary.csv', index=False)
sm_df
'''),
    code('''
# 7. Results
pd.set_option('display.max_rows', 300)
if len(ev_df):
    display(ev_df.sort_values(['video', 'first_s'])[['video', 'first_s', 'vehicle', 'plate', 'confidence', 'n_reads', 'plate_px_h', 'track_ids']])
    print(ev_df.groupby('video').agg(events=('plate', 'size'), mean_conf=('confidence', 'mean')))
'''),
    code('''
# 8. Contact sheet of plate cards per video
import cv2, numpy as np
from IPython.display import Image as IPImage, display
for v in VIDEOS:
    stem = os.path.splitext(os.path.basename(v))[0]
    cards = sorted(glob.glob(os.path.join(OUT_ROOT, stem, 'plates', '*.jpg')))[:40]
    if not cards:
        continue
    ims = [cv2.resize(cv2.imread(c), (320, 400)) for c in cards]
    while len(ims) % 8:
        ims.append(np.zeros_like(ims[0]))
    sheet = np.vstack([np.hstack(ims[i:i + 8]) for i in range(0, len(ims), 8)])
    p = os.path.join(OUT_ROOT, stem, 'contact_sheet.jpg'); cv2.imwrite(p, sheet)
    print(stem); display(IPImage(p, width=1400))
'''),
    code('''
# 9. Bundle small outputs (CSVs, plate cards) for one-click download
!cd /kaggle/working && zip -q -r anpr_results_small.zip all_events.csv run_summary.csv results -x "*.mp4"
!ls -la /kaggle/working
'''),
]

USER = 'muhammmadammar'
VIDEO_DATASET = f'{USER}/naval-anchorage-anpr-videos'
MODEL_DATASET = f'{USER}/anpr-video-detector-model'
# One Kaggle kernel per video so they run in parallel; '' = all videos in one notebook.
RUNS = {
    'anpr-v2-qs-chowk': ['A2-D7 10Min QSChowk.mp4'],
    'anpr-v2-japan-exit': ['A2D2_JapanExit3Min.mp4'],
    'anpr-v2-a4-ch8-exit-inside': ['A4-CH8-3MIN.mp4'],
    'anpr-v2-a4-ch6': ['A4CH6_3MIN.mp4'],
}


def write_nb(path, video_names):
    import copy
    cs = copy.deepcopy(cells)
    for c in cs:
        c['source'] = c['source'].replace('__VIDEO_NAMES__', repr(video_names)).splitlines(keepends=True)
    nb = dict(cells=cs, metadata=dict(
        kernelspec=dict(display_name='Python 3', language='python', name='python3'),
        language_info=dict(name='python')), nbformat=4, nbformat_minor=5)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(nb, open(path, 'w', encoding='utf-8'), indent=1)
    print('wrote', path)


write_nb(os.path.join(ROOT, 'kaggle', 'anpr-naval-anchorage.ipynb'), [])
for slug, names in RUNS.items():
    d = os.path.join(ROOT, 'kaggle', 'runs', slug)
    write_nb(os.path.join(d, f'{slug}.ipynb'), names)
    meta = dict(id=f'{USER}/{slug}', title=slug, code_file=f'{slug}.ipynb', language='python',
                kernel_type='notebook', is_private=True, enable_gpu=True, enable_internet=True,
                machine_shape='NvidiaTeslaT4', dataset_sources=[VIDEO_DATASET, MODEL_DATASET],
                competition_sources=[], kernel_sources=[])
    json.dump(meta, open(os.path.join(d, 'kernel-metadata.json'), 'w'), indent=1)
