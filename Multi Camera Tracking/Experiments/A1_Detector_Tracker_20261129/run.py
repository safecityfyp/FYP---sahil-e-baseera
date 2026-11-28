"""Replay a paired A1 experiment, keeping decode and CUDA in separate processes."""

import argparse
import csv
import json
import math
import random
import re
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0, str(PROJECT / '.ModelForRun'))
import pilot_crop_tracker as pilot
from benchmark_vric import sha256

LENGTH = 90
WARMUP = 5
SEED = 742691
TRACKERS = (('bytetrack', 30), ('bytetrack', 90), ('botsort', 90))


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
    temp.replace(path)


def correct_duration():
    import av

    path = HERE/'design.json'
    original = load(path)
    for window in original['windows']:
        with av.open(window['source']) as container:
            stream = container.streams.video[0]
            duration = float(stream.duration*stream.time_base)
        window['video_stream_duration'] = duration
        if window['start']+window['duration']+20 > duration:
            if window['stratum'] != 'sample' or (HERE/'work'/window['id']/'frames.json').exists():
                raise RuntimeError(f'Unexpected late window {window["id"]}')
            window['original_start'] = window['start']
            window['start'] = random.Random(f'{SEED}:{window["id"]}').randrange(25, int(duration)-window['duration']-20)
    save(path, original)


def plan():
    import av

    rng = random.Random(SEED)
    footage = pilot.FOOTAGE / 'A1'
    clips = sorted(footage.glob('*.mp4'))
    manifest = []
    for source in clips:
        camera = int(re.search(r'ch(\d+)_', source.name).group(1))
        with av.open(str(source)) as container:
            duration = container.duration / av.time_base
        beginning = rng.randrange(25, int(duration) - LENGTH - 20)
        if 'ch3_main_20261009170001' in source.name:
            while beginning < 2055 and beginning + LENGTH > 1985:
                beginning = rng.randrange(25, int(duration) - LENGTH - 20)
        if 'ch6_main_20261009163000' in source.name:
            while beginning < 655 and beginning + LENGTH > 585:
                beginning = rng.randrange(25, int(duration) - LENGTH - 20)
        manifest.append(dict(id=f'A1_CH{camera:02d}_{len(manifest)+1:02d}', camera=f'A1-CH{camera}',
                             source=str(source), start=beginning, duration=LENGTH, stratum='sample'))

    # Add a separate truck-enriched challenge. Legacy tracks only locate source footage.
    # The reference vehicle class and identity are checked against the original footage.
    truck_leads = []
    for source in clips:
        csv_path = PROJECT/'A1'/source.stem/'Data'/'crops.csv'
        with csv_path.open(newline='', encoding='utf-8-sig') as handle:
            for row in csv.DictReader(handle):
                if row['track_class'] != 'truck' or float(row['elapsed_s']) < 32:
                    continue
                x1, y1, x2, y2 = (int(row[k]) for k in ('x1','y1','x2','y2'))
                truck_leads.append((min(x2-x1, y2-y1), source, float(row['elapsed_s'])))
    chosen_cameras = set()
    for _, source, elapsed in sorted(truck_leads, reverse=True):
        camera = int(re.search(r'ch(\d+)_', source.name).group(1))
        start = int(elapsed)-26
        if camera in chosen_cameras:
            continue
        with av.open(str(source)) as container:
            stream = container.streams.video[0]
            if start + 50 >= float(stream.duration*stream.time_base):
                continue
        if any(r['source'] == str(source) and r['start'] < start + 50
               and r['start'] + r['duration'] > start for r in manifest):
            continue
        manifest.append(dict(id=f'A1_CH{camera:02d}_truck', camera=f'A1-CH{camera}', source=str(source),
                             start=start, duration=50, stratum='truck challenge', lead_elapsed=elapsed))
        chosen_cameras.add(camera)
        if len(chosen_cameras) == 2:
            break
    save(HERE/'design.json', dict(seed=SEED, fps=pilot.FPS, imgsz=pilot.SIZE, batch=pilot.BATCH,
         tracker_warmup_s=WARMUP, weights={name:sha256(pilot.ROOT/'models'/f'{name}.pt') for name in pilot.DETECTORS},
         trackers=TRACKERS, windows=manifest))
    correct_duration()


def prepare(window):
    import av
    import cv2

    folder = HERE/'work'/window['id']
    if (folder/'frames.json').is_file() and (folder/'frames.npy').is_file():
        return
    folder.mkdir(parents=True, exist_ok=True)
    cv2.setNumThreads(2)
    with av.open(window['source']) as container:
        stream = container.streams.video[0]
        stream.thread_type = 'AUTO'
        stream.thread_count = 8
        clock = stream.time_base
        source_fps = float(stream.average_rate)
        origin = next(container.decode(stream)).pts
        first = window['start'] - WARMUP
        last = window['start'] + window['duration']
        container.seek(int(origin + max(0, first-10)/clock), stream=stream, backward=True)
        next_time = first
        frame_limit = (window['duration'] + WARMUP) * pilot.FPS
        timeline = []
        pixels = None
        for frame in container.decode(stream):
            if frame.pts is None:
                continue
            elapsed = float((frame.pts-origin)*clock)
            if elapsed >= last or len(timeline) == frame_limit:
                break
            if elapsed + 1e-6 < next_time:
                continue
            next_time = (math.floor((elapsed+1e-6)*pilot.FPS)+1)/pilot.FPS
            image = frame.to_ndarray(format='bgr24')
            if pixels is None:
                pixels = np.lib.format.open_memmap(folder/'frames.npy', mode='w+', dtype=np.uint8,
                                                       shape=(frame_limit,*image.shape))
            pixels[len(timeline)] = image
            timeline.append([round(elapsed*source_fps), elapsed])
        if (len(timeline) < frame_limit-5 or not timeline or timeline[0][1] > first+.3
                or timeline[-1][1] < last-.5):
            raise RuntimeError(f'Incomplete decoding for {window["id"]}: {len(timeline)} frames')
        pixels.flush()
        overview = folder/'overview'
        overview.mkdir(exist_ok=True)
        for delta in range(5, window['duration'], 4):
            pos = min(range(len(timeline)), key=lambda i: abs(timeline[i][1]-window['start']-delta))
            if not cv2.imwrite(str(overview/f'{delta:02d}.jpg'), cv2.resize(pixels[pos], (480,270))):
                raise RuntimeError('Could not save overview')
        save(folder/'frames.json', timeline)


def read_frames(window, in_memory=False):
    folder = HERE/'work'/window['id']
    pixels = np.load(folder/'frames.npy', mmap_mode=None if in_memory else 'r')
    return [(index, elapsed, pixels[i]) for i,(index,elapsed) in enumerate(load(folder/'frames.json'))]


def calculate(window, models, frames):
    folder = HERE/'work'/window['id']
    for name, model in models.items():
        path = folder/name/'detections.json'
        if not path.is_file():
            print(f'predict {window["id"]} {name}', flush=True)
            predictions, timing = pilot.run_detector(model, frames)
            save(path, dict(timeline=[t for _,t,_ in frames], predictions=predictions, timing=timing))


def track(window, frames):
    folder = HERE/'work'/window['id']
    for name in pilot.DETECTORS:
        cached = load(folder/name/'detections.json')
        if cached['timeline'] != [t for _,t,_ in frames]:
            raise RuntimeError(f'Detection timeline mismatch for {name}')
        for tracker, buffer in TRACKERS:
            final = folder/name/f'{tracker}{buffer}'
            if (final/'Data'/'pilot_summary.json').is_file():
                continue
            staging = final.with_name(f'{final.name}.stage-{time.time_ns()}')
            pilot.run_tracker(window['camera'], Path(window['source']), frames, cached['predictions'],
                              tracker, buffer, staging)
            staging.rename(final)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('step', choices=('plan','correct-duration','prepare','detect','track','compare'))
    parser.add_argument('--first', type=int, help='Limit this stage to the first N planned windows')
    args = parser.parse_args()
    if args.step == 'plan':
        plan()
        return
    if args.step == 'correct-duration':
        correct_duration()
        return
    windows = load(HERE/'design.json')['windows'][:args.first]
    if args.step in ('detect', 'track', 'compare'):
        sys.path.insert(0, str(pilot.PACKAGE))
    if args.step in ('detect','compare'):
        print('Isolating GPU 1', flush=True)
        pilot.select_gpu(1)
        from ultralytics import YOLO, __version__

        if __version__ != '8.4.0':
            raise RuntimeError(f'Unexpected Ultralytics release: {__version__}')
        models = {name:YOLO(str(pilot.ROOT/'models'/f'{name}.pt')) for name in pilot.DETECTORS}
        print('Detector weights loaded', flush=True)
    for window in windows:
        start = time.perf_counter()
        if args.step == 'prepare':
            prepare(window)
        else:
            frames = read_frames(window, in_memory=True)
            if args.step in ('detect','compare'):
                # Reverse detector order on alternate windows to reduce systematic timing bias.
                ordered = models if windows.index(window) % 2 == 0 else dict(reversed(list(models.items())))
                calculate(window, ordered, frames)
            if args.step in ('track','compare'):
                track(window, frames)
            del frames
        print(f'{args.step} {window["id"]} in {time.perf_counter()-start:.1f}s', flush=True)


if __name__ == '__main__':
    main()
