"""Remap existing labels and locate documented Cultus screenshots in the locked exports."""

import argparse
import bisect
import csv
import json
import re
from collections import defaultdict
from datetime import datetime
from functools import lru_cache
from pathlib import Path, PureWindowsPath

REVIEW = Path(__file__).resolve().parent
PROJECT = REVIEW.parents[1]
FOOTAGE = PROJECT.parent/'Footages'
CAPTURES = PROJECT.parent/'Car Captured'
GRAPH = Path(r'D:\FYP - Resource\Mapping\graph_output')
A1 = PROJECT/'Experiments'/'A1_Full_Paired_20261129'/'runs'/'yolo26m_tracktrack_tuned'
OTHER = PROJECT/'Exports'/'YOLO26m_TrackTrack'
TARGETS = {'A1-CH1':(.84,.82),'A1-CH10':(.46,.49),'A1-CH3':(.36,.44),'A1-CH4':(.70,.21),
           'A1-CH6':(.32,.70),'A2-D02':(.40,.16),'A2-D04':(.38,.36),'A2-D07':(.33,.79),
           'A3-CH1':(.28,.48),'A3-CH2':(.79,.59),'A3-CH3':(.12,.78),'A3-CH5':(.40,.72),
           'A3-CH7':(.31,.69),'A3-CH8':(.49,.34),'A3-CH13':(.47,.31),'A4-CH6':(.74,.36)}


def read_csv(path):
    with path.open(encoding='utf-8-sig',newline='') as stream:
        return list(csv.DictReader(stream))


def save(name,data):
    (REVIEW/name).write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')


def canonical(camera):
    return re.sub(r'-D(\d+)$',lambda m:f'-D{int(m[1]):02d}',camera)


def iou(a,b):
    u=max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
    return u/((a[2]-a[0])*(a[3]-a[1])+(b[2]-b[0])*(b[3]-b[1])-u)


def crop_rows(folder):
    rows=[]
    for row in read_csv(folder/'Data'/'crops.csv'):
        rows.append(dict(camera=canonical(row['camera']),clip=folder.name,id=int(row['track_id']),
                         cls=row['track_class'],frame=int(row['frame_index']),elapsed=float(row['elapsed_s']),
                         timestamp=row['estimated_recording_time'],quality=float(row['quality_score']),
                         box=[int(row[k]) for k in ('x1','y1','x2','y2')],jpg=str(folder/row['path'])))
    return rows


def lookup(rows):
    by_id=defaultdict(list)
    for r in rows:
        by_id[r['id']].append(r)
    return by_id


@lru_cache(None)
def remap_indexes(clip):
    old=lookup(crop_rows(PROJECT/'A1'/clip))
    new=sorted(crop_rows(A1/clip),key=lambda r:r['elapsed'])
    return old,new,[r['elapsed'] for r in new]


def remap_endpoint(endpoint):
    clip=endpoint['clip']
    old,new,times=remap_indexes(clip)
    existing=old.get(endpoint['track_id'],[])
    if not existing:
        return dict(old=endpoint,status='old reference has no crop rows',options=[])
    stamp=endpoint.get('preview_recording_time_estimate')
    matches=defaultdict(list)
    for a in existing:
        lo=bisect.bisect_left(times,a['elapsed']-.24)
        hi=bisect.bisect_right(times,a['elapsed']+.24)
        for b in new[lo:hi]:
            if a['cls']!=b['cls']:
                continue
            overlap=iou(a['box'],b['box'])
            if overlap>=.55:
                matches[b['id']].append((a,b,overlap))
    options=[]
    for identifier,evidence in matches.items():
        exact=[(a,b,s) for a,b,s in evidence if a['frame']==b['frame'] and s>=.70]
        preview=[x for x in exact if x[0]['timestamp']==stamp and x[2]>=.85]
        best=max(evidence,key=lambda x:(x[0]['timestamp']==stamp,x[0]['frame']==x[1]['frame'],x[2]))
        options.append(dict(id=identifier,exact_frames=len({a['frame'] for a,_,_ in exact}),
                            preview_exact=bool(preview),best_iou=round(best[2],4),
                            old_frame=best[0]['frame'],new_crop=best[1]))
    options.sort(key=lambda r:(-r['preview_exact'],-r['exact_frames'],-r['best_iou'],r['id']))
    if len(options)==1 and (options[0]['exact_frames']>=2 or options[0]['preview_exact']):
        state='mapped'
    elif options:
        state='ambiguous' if len(options)>1 else 'weak alignment'
    else:
        state='no matching exported crop'
    return dict(old=endpoint,status=state,options=options[:4])


def remap():
    source=PROJECT/'Handoff'/'A1_Phase1_Cross_Camera_References.json'
    original=json.loads(source.read_text(encoding='utf-8'))['references']
    results=[]
    for r in original:
        q,c=(remap_endpoint(r[side]) for side in ('query','candidate'))
        state='mapped' if q['status']==c['status']=='mapped' else 'review needed'
        results.append(dict(case_id=r['case_id'],round=r['round'],decision=r['decision'],
                            original_status=r['review_status'],status=state,query=q,candidate=c))
    # Do not carry forward two conflicting decisions that collapse onto the same new pair.
    identities=defaultdict(list)
    for r in results:
        if r['status']=='mapped':
            pair=tuple(sorted((r[side]['options'][0]['new_crop']['camera'],r[side]['old']['clip'],
                               r[side]['options'][0]['id']) for side in ('query','candidate')))
            identities[pair].append(r)
    for entries in identities.values():
        if len({r['decision'] for r in entries})>1:
            for r in entries:
                r['status']='conflicting old decisions on remapped pair'
    save('A1_remapped_references.json',dict(source=str(source),rules='Two exact body-box frame matches at IoU >= .70 or one exact reviewed preview at IoU >= .85. Any second plausible track stays unconfirmed.',references=results))
    from collections import Counter
    print('Remap:',Counter((r['status'],r['original_status'],r['decision']) for r in results),flush=True)


def capture_alignment(source,image,guess,point):
    import av
    import numpy as np
    from PIL import Image

    width,height=192,108
    reference=np.asarray(Image.open(image).convert('L').resize((width,height)),dtype=np.int16)
    x,y=round(point[0]*width),round(point[1]*height)
    patch=(slice(max(0,y-10),y+11),slice(max(0,x-13),x+14))
    roi=(slice(6,-7),slice(3,-3))
    with av.open(str(source)) as h:
        stream=h.streams.video[0]
        stream.thread_type='AUTO'
        stream.thread_count=6
        clock=stream.time_base
        origin=next(h.decode(stream)).pts
        duration=float(stream.duration*clock)
        guess=min(duration-.05,max(0,guess))
        start=max(0,guess-42)
        h.seek(int(origin+max(0,start-7)/clock),stream=stream,backward=True)
        next_sample=start
        best=None
        for frame in h.decode(stream):
            if frame.pts is None:
                continue
            elapsed=float((frame.pts-origin)*clock)
            if elapsed>guess+42:
                break
            if elapsed+1e-6<next_sample:
                continue
            next_sample=elapsed+.14
            thumb=frame.reformat(width=width,height=height,format='gray').to_ndarray()
            error=np.abs(thumb-reference)
            global_error=float(error[roi].mean())
            local_error=float(error[patch].mean())
            metric=.45*global_error+.55*local_error
            if best is None or metric<best[0]:
                best=metric,elapsed,global_error,local_error
    if best is None:
        raise RuntimeError(f'No decoded frames near {guess}: {source}')
    return best


def captures():
    results=[]
    for c in read_csv(CAPTURES/'Capture Index.csv'):
        camera=canonical(c['Camera'])
        if camera not in TARGETS:
            continue
        file=PureWindowsPath(c['Source video']).name
        nvr=camera.split('-')[0]
        source=FOOTAGE/nvr/file
        root=A1 if nvr=='A1' else OTHER/nvr
        clip=root/source.stem
        meta=json.loads((clip/'Data'/'summary.json').read_text())
        height,width=meta['video']['shape'][1:3]
        start=datetime.strptime(re.search(r'\d{14}',file)[0],'%Y%m%d%H%M%S')
        overlay=datetime.fromisoformat(start.date().isoformat()+'T'+c['Footage time'])
        expected=(overlay-start).total_seconds()
        point=TARGETS[camera]
        image=CAPTURES/c['Image']
        score,elapsed,full_error,local_error=capture_alignment(source,image,expected,point)
        for change in meta.get('resolution_changes',[]):
            if elapsed>=change['elapsed_s']:
                height,width=change['height'],change['width']
        x,y=point[0]*width,point[1]*height
        by_id=lookup(crop_rows(clip))
        suggested=[]
        for identifier,rows in by_id.items():
            if rows[0]['cls']!='car':
                continue
            nearby=[]
            for row in rows:
                dt=abs(row['elapsed']-elapsed)
                if dt>7:
                    continue
                x1,y1,x2,y2=row['box']
                dx=(x-(x1+x2)/2)/max(x2-x1,1)
                dy=(y-(y1+y2)/2)/max(y2-y1,1)
                distance=(dx*dx+dy*dy)**.5
                if distance<1.5:
                    nearby.append((distance+.20*dt,row))
            if nearby:
                rank,best=min(nearby,key=lambda r:r[0])
                suggestion=sorted([r for r in rows if abs(r['elapsed']-elapsed)<=14],key=lambda r:-r['quality'])
                crop=[best]+[r for r in suggestion if r['frame']!=best['frame']][:1]
                suggested.append(dict(id=identifier,rank=round(rank,4),crops=crop))
        suggested.sort(key=lambda r:r['rank'])
        found=dict(camera=camera,source=str(source),capture=str(image),capture_confidence=c['Car match'],
                   overlay_time=c['Footage time'],gps_waypoint=c['GPS waypoint'],location=c['Waypoint name'],
                   aligned_elapsed=round(elapsed,6),overlay_minus_filename_estimate_s=round(expected-elapsed,3),
                   image_alignment_score=round(score,3),global_image_error=round(full_error,3),
                   target_image_error=round(local_error,3),target=point,options=suggested[:3])
        print(camera,found['aligned_elapsed'],found['image_alignment_score'],[(r['id'],r['rank']) for r in suggested[:3]],flush=True)
        results.append(found)
    save('Cultus_alignment.json',results)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('step',choices=('remap','cultus'))
    {'remap':remap,'cultus':captures}[parser.parse_args().step]()
