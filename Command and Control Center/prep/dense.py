"""Replay the locked tracker on app demo clips and reconcile canonical track keys."""
import argparse
import concurrent.futures
import csv
from collections import defaultdict
import os
import subprocess
import sys
import tempfile
import time

import numpy as np
import polars as pl
from scipy.optimize import linear_sum_assignment
from common import *

LOCKED = P/'Experiments/A1_Full_Paired_20261129/run.py'
COPY = PREP/'locked_dense_runner.py'
CFG = P/'Experiments/A1_TrackTrack_Final_20261129/configs.json'
WEIGHTS = P/'.ModelForRun/models/yolo26m.pt'
PILOT = ('C4-D03','D03_20261009164552')
DENSE_SCHEMA = {
    'frame_index': pl.UInt64,'elapsed_s':pl.Float64,'width':pl.UInt32,'height':pl.UInt32,
    'track_id':pl.Int64,'class_id':pl.UInt8,'confidence':pl.Float32,'x1':pl.Float32,
    'y1':pl.Float32,'x2':pl.Float32,'y2':pl.Float32,'detection_index':pl.Int32,
}
COORDS = ['x1','y1','x2','y2']


def generate_runner():
    source=LOCKED.read_text(encoding='utf-8-sig')
    line="HERE = Path(__file__).resolve().parent"
    assert source.count(line)==1
    source=source.replace(line,f"HERE = Path({str(LOCKED.parent)!r})")
    line="                        timeline.update(struct.pack('<Qd',index,elapsed))"
    assert source.count(line)==1
    source=source.replace(line,line+"\n                        dense.record(index,elapsed,shape,assigned,boxes)")
    insertion="    tracks={}"
    assert source.count(insertion)==1
    source=source.replace(insertion,"    from dense_sink import DenseSink\n    dense = DenseSink(output/'Data')\n"+insertion)
    insertion="                crops,index=export_tracks(args,tracks)"
    assert source.count(insertion)==1
    source=source.replace(insertion,"                dense.finish()\n"+insertion)
    if not COPY.exists() or COPY.read_text(encoding='utf-8')!=source:
        COPY.write_text(source,encoding='utf-8')


def coord(row):
    return np.asarray([float(row[k]) for k in COORDS])


def iou(a,b):
    wh=np.maximum(0,np.minimum(a[2:],b[2:])-np.maximum(a[:2],b[:2]))
    intersect=wh.prod()
    return float(intersect/max(1.0,np.prod(a[2:]-a[:2])+np.prod(b[2:]-b[:2])-intersect))


def map_ids(old_tr,new_tr,old_cr,new_cr):
    def track_dict(rows_):
        return {int(r['track_id']):r for r in rows_}
    original,new=track_dict(old_tr),track_dict(new_tr)
    def frames(rows_):
        d=defaultdict(dict)
        for r in rows_:
            d[int(r['track_id'])][int(r['frame_index'])]=coord(r)
        return d
    a_frames,b_frames=frames(old_cr),frames(new_cr)
    mapping=[]
    exact=lambda a,b: (original[a]['track_class']==new[b]['track_class'] and
                       original[a]['first_s']==new[b]['first_s'] and
                       original[a]['last_s']==new[b]['last_s'] and
                       a_frames[a].keys()==b_frames[b].keys() and
                       all(np.array_equal(a_frames[a][f],b_frames[b][f]) for f in a_frames[a]))
    for id_ in sorted(original.keys()&new.keys()):
        if exact(id_,id_):
            mapping.append({'new_track_id':id_,'canonical_track_id':id_,'method':'exact_id_span_crop_frames_boxes','score':1.0})
    used={x['new_track_id'] for x in mapping}
    remaining_old=sorted(k for k in original.keys()-used if a_frames[k])
    remaining_new=sorted(k for k in new.keys()-used if b_frames[k])
    old_by_frame=defaultdict(list)
    for k in remaining_old:
        for frame,box in a_frames[k].items():
            old_by_frame[frame].append((k,box))
    sparse=defaultdict(list)
    for k in remaining_new:
        for frame,box in b_frames[k].items():
            for j,target in old_by_frame[frame]:
                if new[k]['track_class']==original[j]['track_class']:
                    score=iou(box,target)
                    if score>=.5:
                        sparse[j,k].append(score)
    if sparse:
        l=sorted({a for a,b in sparse})
        r=sorted({b for a,b in sparse})
        lm,rm={a:i for i,a in enumerate(l)},{b:i for i,b in enumerate(r)}
        scores=np.zeros((len(l),len(r)),np.float32)
        for (a,b), vals in sparse.items():
            overlap=len(vals)/max(len(a_frames[a]),len(b_frames[b]))
            scores[lm[a],rm[b]]=float(np.mean(vals))*(.5+.5*overlap)
        ia,ib=linear_sum_assignment(scores,maximize=True)
        for i,j in zip(ia,ib,strict=True):
            if scores[i,j]>=.65:
                mapping.append({'new_track_id':r[j],'canonical_track_id':l[i],
                                'method':'one_to_one_shared_crop_frames_iou','score':float(scores[i,j])})
    matched={x['new_track_id'] for x in mapping}
    mapping.extend({'new_track_id':x,'canonical_track_id':None,'method':'unresolved','score':None}
                   for x in sorted(new.keys()-matched))
    summary={'canonical_tracks':len(original),'replay_tracks':len(new),
             'canonical_exported_tracks':sum(int(r['crop_count'])>0 for r in original.values()),
             'exact':len(used),'mapped':len(matched),'unmatched_replay':len(new)-len(matched),
             'missing_canonical':len(original)-len(matched)}
    return sorted(mapping,key=lambda a:a['new_track_id']),summary


def one(clip,gpu):
    cam,stem=clip['camera'],clip['clip_stem']
    folder=OUT/'tracks_dense'/cam
    folder.mkdir(parents=True,exist_ok=True)
    data=folder/(stem+'.parquet')
    idfile=folder/(stem+'.id_map.json')
    report=folder/(stem+'.report.json')
    if data.exists() and report.exists() and idfile.exists():
        return read(report)
    log=folder/(stem+'.log')
    source=Path(clip['source'])
    canonical=Path(clip['canonical_output'])/'Data'
    runroot=OUT/'dense_work'
    runroot.mkdir(exist_ok=True)
    (runroot/'decode_prefetch.flag').touch()
    runtime=runroot/'runtime'
    (runtime/'Ultralytics').mkdir(parents=True,exist_ok=True)
    env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','YOLO_CONFIG_DIR':str(runtime),
         'MPLCONFIGDIR':str(runtime/'matplotlib')}
    t0=time.perf_counter()
    with tempfile.TemporaryDirectory(prefix=cam+'-',dir=runroot) as work:
        stage=Path(work)/'clip'
        with log.open('w',encoding='utf-8') as stream:
            subprocess.run([sys.executable,'-u',str(COPY),'clip','yolo26m_tracktrack_tuned',str(source),
                            str(stage),'--camera',cam,'--gpu',str(gpu),'--decoder-threads','4',
                            *(['--allow-display-gpu'] if gpu==0 else [])],env=env,stdout=stream,
                            stderr=subprocess.STDOUT,check=True)
        d=stage/'Data'
        old=read(canonical/'summary.json')
        new=read(d/'summary.json')
        if old['timeline_sha256']!=new['timeline_sha256']:
            raise ValueError(f'{cam}/{stem} decoded sample timeline changed')
        mapping,stats=map_ids(rows(canonical/'tracks.csv'),rows(d/'tracks.csv'),
                              rows(canonical/'crops.csv'),rows(d/'crops.csv'))
        if (cam,stem)==PILOT:
            critical=next((r for r in mapping if r['new_track_id']==714),None)
            if not critical or critical['method']!='exact_id_span_crop_frames_boxes' or critical['canonical_track_id']!=714:
                raise ValueError(f'C4-D03 exact 714 validation failed: {critical}')
        samples=pl.scan_parquet(d/'dense.parquet').select(pl.col('frame_index').n_unique()).collect().item()
        if samples!=old['sampled_frames']:
            raise ValueError(f'Lost sample rows: {samples}')
        elapsed=time.perf_counter()-t0
        result={'camera':cam,'clip_stem':stem,'gpu':gpu,'sampled_frames':samples,
                'timeline_sha256':old['timeline_sha256'],'processing_wall_s':elapsed,
                'tracker_wall_s':new['wall_s'],'worker_sampled_fps':samples/elapsed,
                'dense':str(data),'id_map':str(idfile),'source':str(source),
                'canonical_tracks':str(canonical/'tracks.csv'),'canonical_crops':str(canonical/'crops.csv'),
                'canonical_summary':str(canonical/'summary.json'),'box_basis':'native detector xyxy attached to tracker assignments',
                'stats':stats,'log':str(log)}
        (d/'dense.parquet').replace(data)
        save(idfile,{'camera':cam,'clip_stem':stem,'tracks':mapping})
        save(report,result)
    print(cam,stem,'GPU',gpu,'fps',round(result['worker_sampled_fps'],1),
          'exact/mapped/total',stats['exact'],stats['mapped'],stats['replay_tracks'],flush=True)
    return result


def priority(p):
    k=p['camera'],p['clip_stem']
    reasons=p['reasons']
    return (0 if k==PILOT else 1 if any('2x2 wall' in r for r in reasons) else
            2 if 'historical reviewed Cultus' in reasons else 3,k)


def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('--approved-all',action='store_true')
    cli.add_argument('--workers-per-gpu',type=int,default=2,choices=(1,2))
    opts=cli.parse_args()
    generate_runner()
    plan_file=OUT/'demo_clip_plan.json'
    plan=read(plan_file)
    inventory=clip_inventory()
    items=sorted(plan['clips'],key=priority)
    started=time.perf_counter()
    previous_path=OUT/'dense_progress.json'
    previous=read(previous_path) if previous_path.exists() else {}
    details=[one(inventory[PILOT],1)]
    remaining=[]
    for item in items[1:]:
        cam,stem=item['camera'],item['clip_stem']
        folder=OUT/'tracks_dense'/cam
        paths=[folder/(stem+ext) for ext in ('.parquet','.id_map.json','.report.json')]
        if all(p.is_file() for p in paths):
            details.append(read(paths[2]))
        else:
            remaining.append(item)
    total=plan['dense_sampled_frames']
    initial=sum(x['sampled_frames'] for x in details)
    def progress():
        wall=time.perf_counter()-started
        fresh=sum(x['sampled_frames'] for x in details)-initial
        current_rate=fresh/max(wall-first_wall,0.001) if fresh else None
        rate=previous.get('aggregate_sampled_fps') if initial>total/2 else current_rate
        if rate is None:
            rate=current_rate
        detail={'status':'complete' if len(details)==len(items) else 'running',
                'completed_count':len(details),'planned_count':len(items),
                'sampled_frames_completed':fresh+initial,'sampled_frames_total':total,
                'aggregate_sampled_fps':rate,'eta_remaining_s':(total-fresh-initial)/rate if rate else None,
                'projected_247_s_at_current_rate':sum(x['meta']['sampled_frames'] for x in inventory.values())/rate if rate else None,
                'clips':details}
        save(OUT/'dense_progress.json',detail)
        return detail
    first_wall=time.perf_counter()-started
    progress()
    if opts.approved_all:
        gpus=[i for i in (0,1) for _ in range(opts.workers_per_gpu)]
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(gpus)) as pool:
            todo=iter(remaining)
            pending={pool.submit(one,inventory[i['camera'],i['clip_stem']],gpu):gpu
                     for gpu,i in zip(gpus,todo)}
            while pending:
                finished,_=concurrent.futures.wait(pending,return_when=concurrent.futures.FIRST_COMPLETED)
                for future in finished:
                    gpu=pending.pop(future)
                    details.append(future.result())
                    snapshot=progress()
                    if len(details)==5:
                        print('FIRST FIVE:',{k:v for k,v in snapshot.items() if k!='clips'},flush=True)
                    item=next(todo,None)
                    if item:
                        pending[pool.submit(one,inventory[item['camera'],item['clip_stem']],gpu)]=gpu
        if { (r['camera'],r['clip_stem']) for r in details } != { (r['camera'],r['clip_stem']) for r in items }:
            raise RuntimeError('Dense replay did not cover every planned clip')
        if sum(r['sampled_frames'] for r in details)!=total:
            raise RuntimeError('Dense replay sampled-frame count differs from plan')
    outputs=['dense_progress.json']
    schemas=['batch progress; clip summary; speed estimates']
    sources=[plan_file,LOCKED,COPY,CFG,WEIGHTS,PREP/'dense_sink.py',BATCH]
    for r in details:
        d=Path(r['dense'])
        for f,s in ((d,'dense Parquet observations'),(Path(r['id_map']),'new-to-canonical ID map'),
                    (d.with_suffix('.report.json'),'clip replay and verification report'),(Path(r['log']),'clip processing transcript')):
            outputs.append(f.relative_to(OUT).as_posix());schemas.append(s)
        sources.extend(r[k] for k in ('source','canonical_tracks','canonical_crops','canonical_summary'))
    provenance(outputs,schemas,sources,__file__)


if __name__=='__main__':
    main()
