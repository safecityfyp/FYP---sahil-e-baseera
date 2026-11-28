"""Compare one common TrackTrack preset and detector-specific tuning on cached A1 boxes."""

import itertools
import os
import sys
from collections import defaultdict
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace

for key in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS'):
    os.environ[key] = '1'

import numpy as np

HERE = Path(__file__).resolve().parent
PARENT_EXPERIMENT = HERE.parent/'A1_Detector_Tracker_20261129'
sys.path.insert(0,str(PARENT_EXPERIMENT))
from run import load, pilot, save
from score import matching, read_references, write_csv

PACKAGE = pilot.ROOT/'runtime'/'tracktrack_ultralytics_8_4_63'
VERSION = '8.4.63'
TUNE = {'A1-CH1','A1-CH2','A1-CH10'}
SHARED = dict(track_high_thresh=.25,track_low_thresh=.10,new_track_thresh=.25,
              track_buffer=15,match_thresh=.70,min_track_len=3,with_reid=False,gmc_method='none',model='auto')


def stratum(window):
    if window['stratum'] != 'sample':
        return 'truck challenge'
    return 'tune' if window['camera'] in TUNE else 'evaluation'


def candidates():
    for number,(thresholds,buffer,match,confirm) in enumerate(itertools.product(
            ((.20,.20),(.25,.25),(.35,.40)), (5,15), (.70,.80), (2,3)),1):
        high,new = thresholds
        yield f'P{number:02d}',dict(SHARED,track_high_thresh=high,new_track_thresh=new,
                                   track_buffer=buffer,match_thresh=match,min_track_len=confirm)


def prepare_inputs(window, detector, shape, ref, boxes_class):
    folder=PARENT_EXPERIMENT/'work'/window['id']
    detections=load(folder/detector/'detections.json')
    timestamps=detections['timeline']
    frames=load(folder/'frames.json')
    if timestamps != [row[1] for row in frames] or len(detections['predictions'])!=len(frames):
        raise RuntimeError(f'Detection cache is inconsistent for {window["id"]} {detector}')
    available=[]
    for rows in detections['predictions']:
        raw=np.asarray(rows,dtype=np.float32).reshape(-1,6)
        available.append(boxes_class(raw[raw[:,5]!=0], shape))
    points=defaultdict(list)
    for point in ref:
        time=window['start']+point[0]
        frame=min(range(len(timestamps)),key=lambda i:abs(timestamps[i]-time))
        if abs(timestamps[frame]-time) > .11:
            raise RuntimeError(f'No source checkpoint for {window["id"]} at {time}')
        points[frame].append(point)
    return dict(window=window, shape=shape, boxes=available, points=points)


def evaluate(inputs, config, tracker_class, baseline_yaml, retain):
    started=perf_counter()
    tracker=tracker_class(SimpleNamespace(**(baseline_yaml | config)))
    tracker.reset()
    if tracker.max_time_lost != config['track_buffer']:
        raise RuntimeError('Unexpected frame-buffer units')
    window=inputs['window']
    height,width=inputs['shape']
    uses, paths=defaultdict(set),defaultdict(list)
    tracks=[]
    for index,boxes in enumerate(inputs['boxes']):
        output=tracker.update(boxes)
        if retain:
            tracks.append(output.tolist())
        if index not in inputs['points']:
            continue
        by_box=[]
        for _,_,_,_,identifier,confidence,category,di in output:
            di=int(di)
            if not 0<=di<len(boxes):
                raise RuntimeError('Unexpected recovered box in post-NMS comparison')
            by_box.append((*boxes.xyxy[di],float(confidence),pilot.VEHICLES[int(category)],int(identifier)))
        refs=inputs['points'][index]
        associations=matching(refs,by_box,width,height)
        for point,box in zip(refs,associations,strict=True):
            _,name,category,note,_,_=point
            identifier=box[6] if box is not None else None
            if identifier is not None:
                uses[identifier].add(name)
            paths[name].append((identifier,category,note))
    scores=[]
    for name,items in paths.items():
        ids=sorted({i for i,_,_ in items if i is not None})
        count=sum(i is not None for i,_,_ in items)
        joined=any(len(uses[i])>1 for i in ids)
        scores.append(dict(window=window['id'],camera=window['camera'],stratum=stratum(window),reference=name,
                        class_label=items[0][1],notice=items[0][2],anchors=len(items),tracked_hits=count,ids=len(ids),
                        complete=int(count==len(items) and len(ids)==1 and not joined), split=int(len(ids)>1),
                        observed_join=int(joined),found=int(count>0),track_ids=' '.join(map(str,ids))))
    return scores,tracks,(perf_counter()-started)*1000/len(inputs['boxes'])


def simplify(scores):
    return {k:sum(r[k] for r in scores) for k in ('observed_join','complete','split','tracked_hits','found','anchors')}


def main():
    os.environ.setdefault('YOLO_CONFIG_DIR',str(pilot.ROOT/'runtime'/'ultralytics'))
    sys.path.insert(0,str(PACKAGE))
    from ultralytics import __version__
    from ultralytics.engine.results import Boxes
    from ultralytics.trackers.track_tracker import TRACKTRACK
    from ultralytics.utils import YAML

    if __version__ != VERSION:
        raise RuntimeError(f'Expected Ultralytics {VERSION}, got {__version__}')
    base=YAML.load(PACKAGE/'ultralytics'/'cfg'/'trackers'/'tracktrack.yaml')
    windows=load(PARENT_EXPERIMENT/'design.json')['windows']
    shapes=load(PARENT_EXPERIMENT/'source_shapes.json')
    references=read_references()
    all_scores,tuning,times,selected=[],[],[],{}
    for detector in pilot.DETECTORS:
        tune_inputs=[prepare_inputs(w,detector,shapes[w['id']],references[w['id']],Boxes)
                     for w in windows if stratum(w)=='tune']
        outcomes=[]
        for name,preset in candidates():
            measures=simplify([s for i in tune_inputs for s in evaluate(i,preset,TRACKTRACK,base,False)[0]])
            outcomes.append((name,preset,measures))
            tuning.append(dict(detector=detector,preset=name,**measures,**preset))
        # Maximize complete nonjoined trajectories. Prefer fewer joins, then splits, then more tracked points.
        # Resolve exact ties by staying closer to the common preset and finally by grid order.
        name,preset,metrics=max(outcomes,key=lambda x:(x[2]['complete'],-x[2]['observed_join'],-x[2]['split'],
                 x[2]['tracked_hits'],-sum(x[1][k]!=SHARED[k] for k in SHARED)))
        selected[detector]=dict(preset=name,config=preset,tuning_metrics=metrics)
        print(f'{detector} tuned selection {name}: {metrics}',flush=True)
    save(HERE/'configs.json',dict(ultralytics=VERSION,tune_cameras=sorted(TUNE),shared=SHARED,
                                  selected=selected,library_yaml=base,grid=dict(candidates()),
                                  inputs='cached post-NMS vehicle boxes',lost_recovery='cached boxes only'))
    write_csv(HERE/'tuning.csv',tuning)
    for window in windows:
        for detector in pilot.DETECTORS:
            data=prepare_inputs(window,detector,shapes[window['id']],references[window['id']],Boxes)
            for variant,preset in (('shared',SHARED),('tuned',selected[detector]['config'])):
                rows,traces,timing=evaluate(data,preset,TRACKTRACK,base,True)
                all_scores.extend(dict(detector=detector,variant=variant,**r) for r in rows)
                times.append(dict(window=window['id'],detector=detector,variant=variant,stratum=stratum(window),
                                  tracker_replay_ms_per_sample=round(timing,4)))
                save(HERE/'work'/window['id']/detector/f'{variant}_tracks.json',traces)
        print(f'Replayed {window["id"]} ({stratum(window)})',flush=True)
    write_csv(HERE/'trajectories.csv',all_scores)
    write_csv(HERE/'timing.csv',times)


if __name__ == '__main__':
    main()
