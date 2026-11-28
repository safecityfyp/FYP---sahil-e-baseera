"""Fixed-window detector and tracker comparison using existing crop-export logic."""

import argparse
import json
import math
import sys
import time
from collections import Counter
from pathlib import Path
from statistics import median
from types import SimpleNamespace

from extract_vehicles import (ROOT, VEHICLES, export_tracks, match_riders,
                              record_observations, select_gpu, timestamp_from_name, write_csv)


PILOT = ROOT.parent / 'Handoff' / 'Crop_Tracker_Pilot'
FOOTAGE = ROOT.parent.parent / 'Footages'
PACKAGE = ROOT / 'runtime' / 'pilot_ultralytics_8_4_0'
FPS = 5
SIZE = 960
BATCH = 12
WINDOWS = (
    ('a1_ch3_bus', 'A1-CH3', 'A1/NVR_ch3_main_20261009170001_20261009180000.mp4', 1990),
    ('a1_ch6_overlap', 'A1-CH6', 'A1/NVR_ch6_main_20261009163000_20261009170002.mp4', 590),
    ('a2_d02_bikes', 'A2-D02', 'A2/D02_20261009151556.mp4', 180),
)
LENGTH = 60
DETECTORS = ('yolo11m', 'yolo26m')


def sampled_frames(path, start):
    import av

    with av.open(str(path)) as container:
        stream = container.streams.video[0]
        stream.thread_type = 'AUTO'
        clock = stream.time_base
        first = next(container.decode(stream))
        if first.pts is None:
            raise RuntimeError(f'Missing initial PTS for {path}')
        if stream.average_rate is None:
            raise RuntimeError(f'Missing source frame rate for {path}')
        source_fps = float(stream.average_rate)
        origin = first.pts
        container.seek(int(origin + max(0, start - 8) / clock), stream=stream, backward=True)
        frames = []
        next_sample = start
        for frame in container.decode(stream):
            if frame.pts is None:
                continue
            elapsed = float((frame.pts - origin) * clock)
            if elapsed >= start + LENGTH:
                break
            if elapsed + 1e-6 < next_sample:
                continue
            next_sample = (math.floor((elapsed + 1e-6) * FPS) + 1) / FPS
            frames.append((round(elapsed * source_fps), elapsed, frame.to_ndarray(format='bgr24')))
        if (not frames or frames[0][1] > start + .25 or frames[-1][1] < start + LENGTH - .4
                or not 295 <= len(frames) <= 301):
            raise RuntimeError(f'Unexpected coverage for {path}, +{start}s: {len(frames)} samples')
    return frames


def run_detector(model, frames):
    import torch

    batches, predictions = [], []
    for offset in range(0, len(frames), BATCH):
        images = [f[2] for f in frames[offset:offset+BATCH]]
        torch.cuda.synchronize()
        started = time.perf_counter()
        results = model.predict(images, device=0, half=True, imgsz=SIZE, conf=0.10,
                                classes=[0, *VEHICLES], verbose=False, rect=False)
        predictions.extend(result.boxes.data.cpu().numpy().tolist() for result in results)
        torch.cuda.synchronize()
        batches.append((time.perf_counter()-started)*1000/len(images))
    assert len(predictions) == len(frames)
    return predictions, {'median_ms_per_frame_after_first_batch': round(median(batches[1:]), 2)}


def crop_gate(row, shape):
    height, width = shape[:2]
    x1, y1, x2, y2 = (int(row[k]) for k in ('x1', 'y1', 'x2', 'y2'))
    large, small = sorted((x2-x1, y2-y1), reverse=True)
    size_limit = (100, 51) if row['track_class'] == 'motorcycle' else (135, 82)
    return large >= size_limit[0] and small >= size_limit[1] and min(x1, y1, width-x2, height-y2) >= 7


def run_tracker(camera, source, frames, predictions, name, buffer, output):
    import cv2
    import numpy as np
    from ultralytics.engine.results import Boxes
    from ultralytics.trackers.bot_sort import BOTSORT
    from ultralytics.trackers.byte_tracker import BYTETracker

    args = SimpleNamespace(track_high_thresh=.25, track_low_thresh=.10, new_track_thresh=.25,
        track_buffer=buffer, match_thresh=.8, fuse_score=True, proximity_thresh=.5, appearance_thresh=.8,
        with_reid=False, gmc_method='none', model='auto', camera=camera, output=output, max_crops=8)
    tracker = (BYTETracker if name == 'bytetrack' else BOTSORT)(args, frame_rate=FPS)
    output.mkdir(parents=True, exist_ok=True)
    (output/'Data').mkdir(exist_ok=True)
    tracks, observations = {}, []
    start_time = timestamp_from_name(source)
    for (index, elapsed, frame), raw in zip(frames, predictions, strict=True):
        boxes = Boxes(np.array(raw, dtype=np.float32).reshape(-1, 6), frame.shape[:2])
        people = boxes[boxes.cls == 0]
        vehicles = boxes[boxes.cls != 0]
        riders = match_riders(vehicles, people)
        car_boxes = vehicles.xyxy[(vehicles.cls == 2) & (vehicles.conf >= .32)]
        tracked = tracker.update(vehicles, frame)
        record_observations(cv2, frame, tracks, tracked, vehicles.xyxy, riders, car_boxes, args, index,
                            elapsed, start_time)
        for _, _, _, _, identifier, confidence, category, detection_index in tracked:
            x1, y1, x2, y2 = (float(v) for v in vehicles.xyxy[int(detection_index)])
            observations.append(dict(frame=index, elapsed_s=round(elapsed, 6), track=int(identifier),
                vehicle_class=VEHICLES[int(category)], confidence=round(float(confidence), 5),
                x1=x1, y1=y1, x2=x2, y2=y2))
    crops, track_rows = export_tracks(args, tracks)
    write_csv(output/'Data'/'observations.csv',
        'frame elapsed_s track vehicle_class confidence x1 y1 x2 y2'.split(), observations)
    gate = [r for r in crops if crop_gate(r, frames[0][2].shape)]
    gate_tracks = {(r['track_id'], r['track_class']) for r in gate}
    summary = dict(tracker=name, configured_buffer=buffer, max_lost_updates=tracker.max_time_lost,
        exported_tracks=dict(Counter(r['track_class'] for r in track_rows if r['crop_count'])),
        singleton_exports=dict(Counter(r['track_class'] for r in track_rows if r['crop_count']==1)),
        tracks_with_size_and_edge_screen=dict(Counter(label for _, label in gate_tracks)),
        crop_count=len(crops))
    (output/'Data'/'pilot_summary.json').write_text(json.dumps(summary,indent=2)+'\n', encoding='utf-8')


def save_timeline(frames, output, baseline_time):
    import cv2

    output.mkdir(parents=True, exist_ok=True)
    for i, (_, elapsed, frame) in enumerate(frames):
        if i % (FPS*3) != 0:
            continue
        ok = cv2.imwrite(str(output / f't_{elapsed-baseline_time:05.1f}.jpg'), frame)
        if not ok:
            raise RuntimeError('Could not write source reference frame')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--tracker-detector', choices=DETECTORS)
    mode.add_argument('--prepare-frames', action='store_true')
    args = parser.parse_args()
    import numpy as np

    if args.prepare_frames:
        for name, _, relative, begin in WINDOWS:
            data = PILOT / name
            data.mkdir(parents=True, exist_ok=True)
            frames = sampled_frames(FOOTAGE / relative, begin)
            pixels = np.lib.format.open_memmap(data/'frames.npy', mode='w+', dtype=np.uint8,
                                                shape=(len(frames), *frames[0][2].shape))
            for i, (_, _, frame) in enumerate(frames):
                pixels[i] = frame
            pixels.flush()
            del pixels
            save_timeline(frames, data/'Source', begin)
            (data/'frames.json').write_text(json.dumps([(i, t) for i,t,_ in frames]), encoding='utf-8')
            print(f'{name}: cached {len(frames)} lossless frames', flush=True)
            del frames
        return
    if not (PACKAGE/'ultralytics').is_dir():
        raise RuntimeError('Missing the isolated Ultralytics 8.4.0 pilot package')
    sys.path.insert(0, str(PACKAGE))
    if args.tracker_detector is None:
        select_gpu(1)
        from ultralytics import YOLO, __version__ as version
        from benchmark_vric import sha256

        assert version == '8.4.0'
        models = {name: YOLO(str(ROOT/'models'/f'{name}.pt')) for name in DETECTORS}
        paths = {name: ROOT/'models'/f'{name}.pt' for name in DETECTORS}
        PILOT.mkdir(parents=True, exist_ok=True)
        settings = dict(fps=FPS,imgsz=SIZE,batch=BATCH,ultralytics=version,seconds_per_window=LENGTH,
                        models={name: dict(path=str(path), sha256=sha256(path)) for name,path in paths.items()},
                        windows=WINDOWS, decode_preroll_s=8, rect=False)
        (PILOT/'settings.json').write_text(json.dumps(settings,indent=2)+'\n',encoding='utf-8')
        print(f'Loaded {", ".join(models)}', flush=True)
    for name, camera, relative, begin in WINDOWS:
        source = FOOTAGE / relative
        data = PILOT / name
        indexes = json.loads((data/'frames.json').read_text(encoding='utf-8'))
        pixels = np.load(data/'frames.npy', mmap_mode='r')
        frames = [(index, elapsed, pixels[i]) for i, (index, elapsed) in enumerate(indexes)]
        timeline = [t for _,t,_ in frames]
        if args.tracker_detector is None:
            for detector, model in models.items():
                dest = data/detector
                dest.mkdir(parents=True, exist_ok=True)
                print(f'Running {detector} on {name}', flush=True)
                predictions, timing = run_detector(model, frames)
                (dest/'detections.json').write_text(json.dumps(dict(timeline=timeline, predictions=predictions,
                                                                  timing=timing)),encoding='utf-8')
                run_tracker(camera, source, frames, predictions, 'bytetrack', 30, dest/'bytetrack30')
                print(f'{name}: {detector}, {len(frames)} frames, {timing}', flush=True)
        else:
            dest=data/args.tracker_detector
            saved=json.loads((dest/'detections.json').read_text(encoding='utf-8'))
            assert saved['timeline']==timeline
            for algorithm in ('bytetrack','botsort'):
                run_tracker(camera,source,frames,saved['predictions'],algorithm,90,dest/f'{algorithm}90')
                print(f'{name}: {algorithm}90, {len(frames)} frames, cached {args.tracker_detector}', flush=True)


if __name__=='__main__':
    main()
