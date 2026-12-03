# One GPU worker for the per-NVR Kaggle notebook. Several of these run in parallel (CUDA_VISIBLE_DEVICES is set by
# the launcher); they pull cameras from a shared queue using atomic claim files, run v2 then v1 on the same
# 2-minute clip, and write rows/<camera>.json after each camera.
#   python nvr_worker.py <worker_id> <nvr> <window_s> <manifest.json>
import os, sys, glob, json, time, shutil, subprocess, traceback
os.environ.setdefault('OMP_NUM_THREADS', '1')
import cv2, numpy as np, pandas as pd, torch
torch.set_num_threads(1); cv2.setNumThreads(2)
sys.path.insert(0, '/kaggle/working')
import onnxruntime as ort
try:
    ort.preload_dlls()
except Exception as e:
    print('preload_dlls:', e)
import anpr_core as V2, anpr_core_v1 as V1
from fast_plate_ocr import LicensePlateRecognizer

wid, NVR, WINDOW_S, mpath = int(sys.argv[1]), sys.argv[2], int(sys.argv[3]), sys.argv[4]
MANIFEST = json.load(open(mpath))
MAX_FRAMES = WINDOW_S * 25 + 5            # guards against NVR exports whose container timing is wrong
OUT = f'/kaggle/working/results/{NVR}'; CLIPS = f'/kaggle/working/clips{wid}'
for d in (OUT, CLIPS, '/kaggle/working/claims', '/kaggle/working/rows'):
    os.makedirs(d, exist_ok=True)
FILES = {os.path.basename(p): p for p in glob.glob('/kaggle/input/**/*.mp4', recursive=True)}
EXTRA = sorted(glob.glob('/kaggle/input/**/*.pt', recursive=True))
PIPES = {'v2': V2, 'v1': V1}
for M in PIPES.values():
    M.CFG.update(frame_stride=1, vehicle_imgsz=1280, plate_models=['oim:yolo-v9-s-608-license-plate-end2end'] + EXTRA)
DEVICE = 'cuda' if torch.cuda.is_available() else 'cpu'
plate_det = V2.PlateDetectorEnsemble(V2.CFG['plate_models'], V2.CFG['plate_conf'], DEVICE)
try:
    ocr = LicensePlateRecognizer(V2.CFG['ocr_model'], device='cuda' if 'CUDAExecutionProvider' in ort.get_available_providers() else 'cpu')
except Exception as e:
    print('OCR GPU failed, CPU:', e); ocr = LicensePlateRecognizer(V2.CFG['ocr_model'], device='cpu')
print(f'[w{wid}] ready on {DEVICE} {os.environ.get("CUDA_VISIBLE_DEVICES")} | ocr {ocr.model.get_providers()}', flush=True)


def cut_clip(src, off, dst):
    cmd = ['ffmpeg', '-v', 'error', '-y', '-ss', str(off), '-i', src, '-t', str(WINDOW_S), '-map', '0:v:0', '-an']
    subprocess.run(cmd + ['-c', 'copy', '-avoid_negative_ts', 'make_zero', dst])
    n = V2.probe_video(dst)[1] if os.path.exists(dst) else 0
    if n < WINDOW_S * 5 or n > WINDOW_S * 25 * 1.3:      # broken or wrongly-timed stream copy: re-encode at 25 fps
        subprocess.run(cmd + ['-r', '25', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '16', dst])
        n = V2.probe_video(dst)[1]
    return n


def contact_sheet(d):
    cards = sorted(glob.glob(os.path.join(d, 'plates', '*.jpg')))[:40]
    if not cards:
        return
    ims = [cv2.resize(cv2.imread(c), (320, 400)) for c in cards]
    while len(ims) % 8:
        ims.append(np.zeros_like(ims[0]))
    cv2.imwrite(os.path.join(d, 'contact_sheet.jpg'), np.vstack([np.hstack(ims[i:i + 8]) for i in range(0, len(ims), 8)]))


for m in MANIFEST:
    cam = m['camera']
    try:
        os.close(os.open(f'/kaggle/working/claims/{cam}', os.O_CREAT | os.O_EXCL))
    except FileExistsError:
        continue
    t0 = time.time(); row = dict(m, worker=wid)
    print(f'[w{wid}] ===== {cam} {m["file"]} @ {m["offset_s"]}s ({m["why"]})', flush=True)
    try:
        clip = os.path.join(CLIPS, f'{cam}.mp4')
        row['clip_frames'] = cut_clip(FILES[m['file']], m['offset_s'], clip)
        for ver, M in PIPES.items():
            d = os.path.join(OUT, cam, ver)
            ev, s = M.process_video(clip, d, plate_det, ocr, device=DEVICE, max_frames=MAX_FRAMES, log_every=1000)
            for e in ev:
                e['camera'] = cam
            pd.DataFrame(ev).to_csv(os.path.join(d, 'events.csv'), index=False)
            contact_sheet(d)
            for k in ('width', 'height', 'frames', 'proc_fps', 'vehicle_tracks', 'tracks_with_plate_read', 'plate_events', 'ocr_reads', 'seconds'):
                row[f'{ver}_{k}'] = s[k]
            print(f'[w{wid}] {cam} {ver}: {s["plate_events"]} plates, {s["proc_fps"]} fps', flush=True)
        row['status'] = 'ok'
    except Exception as e:
        traceback.print_exc(); row['status'] = f'error: {e}'
    finally:
        if os.path.exists(os.path.join(CLIPS, f'{cam}.mp4')):
            os.remove(os.path.join(CLIPS, f'{cam}.mp4'))
    row['wall_s'] = round(time.time() - t0)
    json.dump(row, open(f'/kaggle/working/rows/{cam}.json', 'w'))
print(f'[w{wid}] done', flush=True)
