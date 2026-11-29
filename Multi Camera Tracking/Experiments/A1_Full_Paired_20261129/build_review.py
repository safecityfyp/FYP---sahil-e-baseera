"""Build a blind A1 review from the union of the two verified crop exports."""

import csv
import json
import os
import random
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote

import av
from PIL import Image, ImageDraw

from run import CONFIGS, FOOTAGE, HERE, load, save
from preflight_review import overlap

REVIEW=HERE/'Review'
RNG=random.Random(602771)


def read_exports(source):
    data=[]
    for config in CONFIGS:
        base=HERE/'runs'/config/source
        with (base/'Data'/'crops.csv').open(newline='',encoding='utf-8-sig') as f:
            rows=list(csv.DictReader(f))
        for row in rows:
            row.update(box=tuple(int(row[k]) for k in ('x1','y1','x2','y2')),sec=float(row['elapsed_s']),
                       jpg=base/row['path'])
        groups=defaultdict(list)
        buckets=defaultdict(list)
        for row in rows:
            groups[row['track_id']].append(row)
            buckets[int(row['sec'])].append(row)
        data.append((groups,buckets))
    return data


def candidates(anchor, data):
    groups,buckets=data
    score={}
    for second in range(int(anchor['sec'])-2,int(anchor['sec'])+3):
        for row in buckets[second]:
            delta=abs(row['sec']-anchor['sec'])
            if delta>1.5 or row['track_class']!=anchor['track_class']:
                continue
            iou=overlap(anchor['box'],row['box'])
            if iou>=.40:
                previous=score.get(row['track_id'],(-1,None))
                value=iou-.20*delta
                if value>previous[0]:
                    score[row['track_id']]=value,row
    ranked=sorted(score.values(),key=lambda x:-x[0])[:3]
    return [(row,groups[row['track_id']]) for _,row in ranked]


def source_frame(source, seconds):
    with av.open(str(source)) as container:
        stream=container.streams.video[0]
        stream.thread_type='AUTO'
        stream.thread_count=6
        origin=next(container.decode(stream)).pts
        clock=stream.time_base
        container.seek(int(origin+max(0,seconds-8)/clock),stream=stream,backward=True)
        for frame in container.decode(stream):
            if frame.pts is None:
                continue
            elapsed=float((frame.pts-origin)*clock)
            if abs(elapsed-seconds)<.00001:
                return frame.to_image()
            if elapsed>seconds+.04:
                break
    raise ValueError(f'Could not recover source frame at {seconds}s')


def uri(path):
    return quote(Path(os.path.relpath(path, REVIEW)).as_posix(),safe='/')


def main():
    REVIEW.mkdir(exist_ok=True)
    (REVIEW/'Frames').mkdir(exist_ok=True)
    status=load(HERE/'runs'/'status.json')
    assert status['state']=='complete'
    by_source={name:read_exports(name) for name in status['completed'][CONFIGS[0]]}
    previous=load(HERE.parent/'A1_Detector_Tracker_20261129'/'design.json')['windows']
    excluded=defaultdict(list)
    for w in previous:
        excluded[Path(w['source']).stem].append((w['start']-8,w['start']+w['duration']+8))
    pool=[]
    for source,data in by_source.items():
        for side,(groups,_) in enumerate(data):
            for rows in groups.values():
                good=[r for r in rows if r['sec']>=95 and all(not a<=r['sec']<=b for a,b in excluded[source])
                      and min(r['box'][2]-r['box'][0],r['box'][3]-r['box'][1])>=48]
                if good:
                    anchor=RNG.choice(good)
                    pool.append((source,side,anchor))
    RNG.shuffle(pool)
    picked=[]
    used=set()
    cameras=set()

    def pick(item):
        source,side,r=item
        if any(source==s and abs(r['sec']-p['sec'])<25 for s,_,p in picked):
            return False
        key=source,side,r['track_id']
        if key in used:
            return False
        used.add(key)
        picked.append(item)
        cameras.add(r['camera'])
        return True

    for category,limit in (('bus',4),('truck',4),('motorcycle',8)):
        count=0
        for item in pool:
            if item[2]['track_class']==category and pick(item):
                count+=1
                if count==limit:
                    break
    for item in pool:
        if item[2]['camera'] not in cameras:
            pick(item)
    for item in pool:
        if item[2]['track_class']=='car' and len(picked)<28:
            pick(item)
    RNG.shuffle(picked)
    manifest,key=[],[]
    for source,origin,anchor in picked:
        identifier=f'A1-{len(manifest)+1:02d}'
        try:
            image=source_frame(FOOTAGE/f'{source}.mp4',anchor['sec'])
        except (ValueError,av.FFmpegError) as error:
            print(f'Skip {source} at {anchor["sec"]}: {error}',flush=True)
            continue
        scale=min(1,1080/image.width)
        image=image.resize((round(image.width*scale),round(image.height*scale)))
        ImageDraw.Draw(image).rectangle(tuple(round(x*scale) for x in anchor['box']),outline='#ffbd42',width=4)
        path=REVIEW/'Frames'/f'{identifier}.jpg'
        image.save(path,quality=92)
        ordering=[0,1]
        RNG.shuffle(ordering)
        sides=[]
        for side in ordering:
            options=candidates(anchor,by_source[source][side])
            view=[]
            for nearest,group in options:
                alternate=max(group,key=lambda r:float(r['quality_score']))
                displayed=[nearest] if alternate is nearest else [nearest,alternate]
                view.append([dict(src=uri(r['jpg']),time=r['sec']) for r in displayed])
            sides.append(view)
        manifest.append(dict(id=identifier,camera=anchor['camera'],category=anchor['track_class'],time=anchor['sec'],
                             frame=uri(path),source=uri(FOOTAGE/f'{source}.mp4'),sides=sides))
        key.append(dict(id=identifier,source=source,frame=int(anchor['frame_index']),seconds=anchor['sec'],
                        anchor_source=CONFIGS[origin],A=CONFIGS[ordering[0]],B=CONFIGS[ordering[1]]))
        print(f'{identifier} {anchor["camera"]} {anchor["track_class"]}',flush=True)
    if len(manifest)<20:
        raise RuntimeError('Not enough review samples')
    template=(HERE/'review_template.html').read_text(encoding='utf-8')
    (REVIEW/'A1_Blind_Track_Review.html').write_text(template.replace('/*__DATA__*/',json.dumps(manifest)),encoding='utf-8')
    save(REVIEW/'private_pipeline_key.json',key)
    print(f'{len(manifest)} examples, {len({r["camera"] for r in manifest})} cameras',flush=True)


if __name__=='__main__':
    main()
