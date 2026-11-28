"""Evaluate paired outputs at source-reviewed vehicle centers and validate exported files."""

import csv
import json
from collections import Counter, defaultdict

import numpy as np
from scipy.optimize import linear_sum_assignment

from run import HERE, TRACKERS, load, pilot, save

CATEGORIES = {name: category for category, name in pilot.VEHICLES.items()}


def read_csv(path):
    with path.open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


def write_csv(path, rows):
    with path.open('w', encoding='utf-8', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def read_references():
    result = defaultdict(list)
    for line in (HERE/'reference'/'trajectories.txt').read_text(encoding='utf-8').splitlines():
        if not line.strip() or line.startswith('#'):
            continue
        window, identifier, category, note, *points = line.split()
        if category not in CATEGORIES or len(points) < 3:
            raise ValueError(f'Bad reference row: {line}')
        for value in points:
            second, x, y = map(float, value.split(','))
            if not (0 < x < 100 and 0 < y < 100):
                raise ValueError(f'Invalid vehicle center: {value}')
            result[window].append((second, identifier, category, note, x/100,y/100))
    return result


def matching(points, boxes, width, height):
    if not points or not boxes:
        return [None]*len(points)
    costs = np.full((len(points),len(boxes)),1000.0)
    for i, (_, _, _, _, fraction_x, fraction_y) in enumerate(points):
        x,y = fraction_x*width, fraction_y*height
        for j, (x1,y1,x2,y2,conf,label,identifier) in enumerate(boxes):
            if x1 <= x <= x2 and y1 <= y <= y2 and x2>x1 and y2>y1:
                displacement = abs((x-(x1+x2)/2)/(x2-x1))+abs((y-(y1+y2)/2)/(y2-y1))
                costs[i,j] = displacement + .2*(1-conf)
    rows, cols = linear_sum_assignment(costs)
    matched = [None]*len(points)
    for i,j in zip(rows,cols):
        if costs[i,j] < 1000:
            matched[i]=boxes[j]
    return matched


def main():
    data = HERE/'work'
    reference = read_references()
    windows = load(HERE/'design.json')['windows']
    shapes_path = HERE/'source_shapes.json'
    shapes = load(shapes_path) if shapes_path.exists() else {}
    report, annotated, identities, timings = [], [], [], []
    for window in windows:
        name = window['id']
        folder = data/name
        if name not in shapes:
            pixels = np.load(folder/'frames.npy',mmap_mode='r')
            shapes[name] = list(pixels.shape[1:3])
            del pixels
        height,width = shapes[name]
        episodes = defaultdict(list)
        frames = load(folder/'frames.json')
        for point in reference[name]:
            relative = point[0]
            i = min(range(len(frames)),key=lambda j:abs(frames[j][1]-window['start']-relative))
            if abs(frames[i][1]-window['start']-relative) > .11:
                raise ValueError(f'No source sample near {name} +{relative}s')
            episodes[i].append(point)
        metadata = dict(window=name, camera=window['camera'], stratum=window['stratum'])
        for detector in pilot.DETECTORS:
            cache = load(folder/detector/'detections.json')
            times = [elapsed for _,elapsed in frames]
            assert times == cache['timeline'] and len(times) == len(cache['predictions'])
            timings.append(dict(**metadata, detector=detector, frames=len(times),
                                milliseconds=cache['timing']['median_ms_per_frame_after_first_batch']))
            for algo, buffer in TRACKERS:
                tracker=f'{algo}{buffer}'
                config=dict(**metadata, detector=detector, tracker=tracker)
                dest=folder/detector/tracker
                by_time=defaultdict(list)
                observations=read_csv(dest/'Data'/'observations.csv')
                for row in observations:
                    elapsed=float(row['elapsed_s'])
                    box=tuple(float(row[k]) for k in ('x1','y1','x2','y2','confidence'))
                    by_time[elapsed].append((*box,row['vehicle_class'],row['track']))
                crops=read_csv(dest/'Data'/'crops.csv')
                tracks=read_csv(dest/'Data'/'tracks.csv')
                assert sum(int(r['crop_count']) for r in tracks) == len(crops)
                assert len(crops) == len({r['path'] for r in crops})
                assert all((dest/r['path']).stat().st_size>0 for r in crops)
                times_index={round(t,6) for t in times}
                assert all(float(r['elapsed_s']) in times_index for r in observations+crops)
                crops=[r for r in crops if float(r['elapsed_s']) >= window['start']]
                counts=Counter(r['track_id'] for r in crops)
                screened={r['track_id'] for r in crops if pilot.crop_gate(r,(height,width))}
                report.append(dict(**config, crops=len(crops), exported_ids=len(counts),
                                   single_crop_ids=sum(n==1 for n in counts.values()), screened_ids=len(screened)))
                links=defaultdict(list)
                uses=defaultdict(set)
                for index,points in sorted(episodes.items()):
                    elapsed=times[index]
                    predicted=[(*box[:5],pilot.VEHICLES[int(box[5])],None) for box in cache['predictions'][index]
                               if int(box[5]) in pilot.VEHICLES and box[4]>=.25]
                    raw=matching(points,predicted,width,height)
                    tracked=matching(points,by_time[round(elapsed,6)],width,height)
                    for point,det,assoc in zip(points,raw,tracked,strict=True):
                        second, vehicle, category, note, x,y=point
                        row=dict(**config, elapsed_s=elapsed, reference=vehicle, class_label=category,
                                 note=note, x_fraction=x, y_fraction=y,
                                 detection_class=det[5] if det else '', track_id=assoc[6] if assoc else '',
                                 tracked_class=assoc[5] if assoc else '')
                        annotated.append(row)
                        links[vehicle].append(row)
                        if assoc:
                            uses[assoc[6]].add(vehicle)
                for vehicle,points in links.items():
                    ids={r['track_id'] for r in points if r['track_id']}
                    seen=sum(bool(r['track_id']) for r in points)
                    joined=any(len(uses[k])>1 for k in ids)
                    identities.append(dict(**config, reference=vehicle, class_label=points[0]['class_label'],
                        note=points[0]['note'], anchors=len(points), raw_hits=sum(bool(r['detection_class']) for r in points),
                        raw_class_hits=sum(r['detection_class']==r['class_label'] for r in points),
                        tracked_hits=seen, ids=len(ids), found=int(seen>0), split=int(len(ids)>1),
                        observed_join=int(joined), complete=int(seen==len(points) and len(ids)==1 and not joined),
                        exported=int(bool(counts.keys() & ids)), screened=int(bool(screened & ids))))
    for name,rows in (('window_exports',report),('reference_points',annotated),('vehicle_scores',identities),('detector_time',timings)):
        write_csv(HERE/f'{name}.csv',rows)
    save(HERE/'verification.json',dict(manifests=len(report), windows=len(windows),
                                      vehicles=len(identities)//6, annotated_points=len(annotated)//6))
    save(shapes_path, shapes)


if __name__=='__main__':
    main()
