"""Stream original frames once and apply the established crop exporter to all TrackTrack variants."""

import time
from pathlib import Path
from types import SimpleNamespace

import av
import cv2
import numpy as np

from replay import HERE, PARENT_EXPERIMENT, load, pilot, save, stratum
from score import read_csv


def source_frames(window, marks):
    with av.open(window['source']) as container:
        stream=container.streams.video[0]
        stream.thread_type='AUTO'
        stream.thread_count=8
        clock=stream.time_base
        first=next(container.decode(stream)).pts
        container.seek(int(first+max(0,window['start']-15)/clock),stream=stream,backward=True)
        selected=0
        for frame in container.decode(stream):
            if frame.pts is None:
                continue
            elapsed=float((frame.pts-first)*clock)
            index,time_mark=marks[selected]
            if elapsed < time_mark-1e-6:
                continue
            if abs(elapsed-time_mark)>1e-6:
                raise RuntimeError(f'Frame timestamps changed in {window["source"]}: {elapsed} vs {time_mark}')
            yield index,elapsed,frame.to_ndarray(format='bgr24')
            selected+=1
            if selected==len(marks):
                return
    raise RuntimeError(f'Missing frames in {window["source"]}')


def boxes(array):
    return SimpleNamespace(xyxy=array[:,:4],conf=array[:,4],cls=array[:,5])


def main():
    cv2.setNumThreads(2)
    windows=load(PARENT_EXPERIMENT/'design.json')['windows']
    shapes=load(PARENT_EXPERIMENT/'source_shapes.json')
    results=[]
    for window in windows:
        if stratum(window)=='tune':
            continue
        started=time.perf_counter()
        name=window['id']
        root=HERE/'work'/name
        manifest=root/'crop_checks.json'
        if manifest.exists():
            results.extend(load(manifest))
            continue
        cache=PARENT_EXPERIMENT/'work'/name
        marks=load(cache/'frames.json')
        predictions={detector:load(cache/detector/'detections.json')['predictions'] for detector in pilot.DETECTORS}
        configs={}
        for detector in pilot.DETECTORS:
            for variant in ('shared','tuned'):
                output=root/detector/variant
                staging=output.with_name(f'{variant}.stage-{time.time_ns()}')
                (staging/'Data').mkdir(parents=True)
                args=SimpleNamespace(camera=window['camera'],output=staging,max_crops=8)
                configs[detector,variant]=(args,output,{},load(root/detector/f'{variant}_tracks.json'))
        resolved_time=pilot.timestamp_from_name(Path(window['source']))
        for j,(index,elapsed,pixels) in enumerate(source_frames(window,marks)):
            for detector,predict in predictions.items():
                raw=np.asarray(predict[j],dtype=np.float32).reshape(-1,6)
                vehicles=boxes(raw[raw[:,5]!=0])
                people=boxes(raw[raw[:,5]==0])
                riders=pilot.match_riders(vehicles,people)
                car_boxes=vehicles.xyxy[(vehicles.cls==2)&(vehicles.conf>=.32)]
                for variant in ('shared','tuned'):
                    args,_,tracks,trace=configs[detector,variant]
                    pilot.record_observations(cv2,pixels,tracks,trace[j],vehicles.xyxy,riders,car_boxes,args,index,
                                              elapsed,resolved_time)
        expected={round(t,6) for _,t in marks}
        current=[]
        for (detector,variant),(args,output,tracks,_) in configs.items():
            crops,index=pilot.export_tracks(args,tracks)
            if (sum(r['crop_count'] for r in index)!=len(crops) or len({r['path'] for r in crops})!=len(crops)
                    or not all(r['elapsed_s'] in expected and (args.output/r['path']).stat().st_size>0 for r in crops)):
                raise RuntimeError(f'Crop manifest verification failed for {name} {detector} {variant}')
            shape=shapes[name]
            evaluated=[r for r in crops if r['elapsed_s']>=window['start']]
            screened={str(r['track_id']) for r in evaluated if pilot.crop_gate(r,shape)}
            row=dict(window=name,detector=detector,variant=variant,stratum=stratum(window),
                     evaluated_crops=len(evaluated),verified_crop_files=len(crops),
                     exported_ids=sorted({str(r['track_id']) for r in evaluated}),screened_ids=sorted(screened))
            current.append(row)
            args.output.rename(output)
        save(manifest,current)
        results.extend(current)
        print(f'Crop export {name} in {time.perf_counter()-started:.1f}s',flush=True)
    save(HERE/'crop_checks.json',results)


if __name__=='__main__':
    main()
