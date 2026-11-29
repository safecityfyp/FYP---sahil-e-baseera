"""Build a human review of reference-drive, graph-led and remapped A1 pairs."""

import bisect
import json
import math
import os
import random
from collections import Counter
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from PIL import Image, ImageDraw, ImageOps

from prepare import A1, OTHER, GRAPH, FOOTAGE, REVIEW, canonical, crop_rows, lookup, read_csv, save

RANDOM = random.Random(281)
DRIVE = [('A2-D04','A2-D02'),('A1-CH6','A2-D04'),('A3-CH5','A3-CH1'),('A3-CH2','A3-CH3'),
         ('A4-CH6','A3-CH8'),('A3-CH13','A4-CH6'),('A1-CH10','A1-CH3'),('A3-CH1','A1-CH4'),
         ('A3-CH7','A2-D07')]
SEARCH = [('A1-CH6','A2-D04','car'),('A2-D07','A1-CH3','car'),('A1-CH3','A3-CH1','car'),
          ('A3-CH5','A1-CH10','car'),('A4-CH02','A3-CH3','car'),('A3-CH2','A4-CH10','car'),
          ('A2-D02','A2-D04','motorcycle'),('A4-CH02','A4-CH8','car')]
SEARCH = [(a.replace('-CH0','-CH'),b.replace('-CH0','-CH'),kind) for a,b,kind in SEARCH]
VISUAL_EXCLUSIONS = {('A2-D04','D04_20261009172105',503)}


def load(name):
    return json.loads((REVIEW/name).read_text(encoding='utf-8'))


def rel(path):
    return quote(Path(os.path.relpath(path,REVIEW)).as_posix(),safe='/')


@lru_cache(None)
def source(camera,clip):
    root=FOOTAGE/camera.split('-')[0]
    file=next(p for p in root.glob('*.mp4') if p.stem==clip)
    return str(file)


def photo(row):
    return dict(path=rel(row['jpg']),frame=row['frame'],elapsed=row['elapsed'],stamp=row['timestamp'])


def sighting(crops, evidence=None):
    r=crops[0]
    return dict(camera=r['camera'],clip=r['clip'],track=r['id'],kind=r['cls'],elapsed=r['elapsed'],
                source=rel(source(r['camera'],r['clip'])),images=[photo(p) for p in crops],evidence=evidence)


def road_note(edge):
    if edge is None:
        return 'Reference-drive link. The two views may be separated by other camera sites.'
    distance=float(edge['road_distance_m'])
    if not distance:
        return f'Same mapped site {edge["from_site"]}. Cameras can face different lanes.'
    return f'{edge["from_site"]} to {edge["to_site"]} · {distance:.0f} m by road · typical travel estimate {float(edge["t_typical_s"]):.0f} s.'


def control_sighting(r):
    photo_path=REVIEW/'Evidence'/f'{r["camera"]}.jpg'
    photo_path.parent.mkdir(exist_ok=True)
    im=ImageOps.contain(Image.open(r['capture']).convert('RGB'),(840,480))
    x,y=im.width*r['target'][0],im.height*r['target'][1]
    ImageDraw.Draw(im).ellipse((x-10,y-10,x+10,y+10),outline='#ffbf3b',width=3)
    im.save(photo_path,quality=94)
    evidence=dict(src=rel(photo_path),original=rel(r['capture']),overlay=r['overlay_time'],
                  confidence=r['capture_confidence'],aligned_elapsed=r['aligned_elapsed'])
    return sighting(r['options'][0]['crops'],evidence)


def read_transitions():
    return {(canonical(r['from_channel']),canonical(r['to_channel'])):r for r in read_csv(GRAPH/'nvr_transitions.csv')}


@lru_cache(None)
def media(crop_path):
    import numpy as np

    with Image.open(crop_path) as im:
        image=im.convert('RGB').resize((22,22))
        rgb=np.asarray(image,dtype=np.float32)[6:17,5:17].reshape(-1,3)
    return np.median(rgb,axis=0), float(np.median(np.max(rgb,axis=1)-np.min(rgb,axis=1)))


def visual_distance(a,b):
    u,asat=media(a['crop']['jpg'])
    v,bsat=media(b['crop']['jpg'])
    gray_cost=abs(float(u.mean()-v.mean()))/85
    tint_cost=sum(abs(float(i-j)) for i,j in zip(u-u.mean(),v-v.mean(),strict=True))/85
    return gray_cost+tint_cost+abs(asat-bsat)/140+abs(a['aspect']-b['aspect'])*.15


@lru_cache(None)
def moving_tracks(camera,kind,avoid_times):
    nvr=camera.split('-')[0]
    root=A1 if nvr=='A1' else OTHER/nvr
    channels={p.stem for p in (FOOTAGE/nvr).glob('*.mp4')
              if p.stem.startswith('NVR_'+camera.split('-')[1].lower()+'_') or p.stem.startswith(camera.split('-')[1]+'_')}
    tracks=[]
    for clip in sorted(channels):
        folder=root/clip
        if not (folder/'Data'/'crops.csv').is_file():
            continue
        metadata=json.loads((folder/'Data'/'summary.json').read_text(encoding='utf-8'))
        height,width=metadata['video']['shape'][1:3]
        for rows in lookup(crop_rows(folder)).values():
            if rows[0]['cls']!=kind or len(rows)<2 or rows[-1]['elapsed']-rows[0]['elapsed']>70:
                continue
            centers=[((r['box'][0]+r['box'][2])/2,(r['box'][1]+r['box'][3])/2) for r in rows]
            motion=max(max(p[i] for p in centers)-min(p[i] for p in centers) for i in (0,1))
            if motion<55:
                continue
            min_large,min_small=(120,64) if kind=='car' else (85,44)
            valid=[]
            for row in rows:
                h,w=height,width
                for change in metadata.get('resolution_changes',[]):
                    if row['elapsed']>=change['elapsed_s']:
                        h,w=change['height'],change['width']
                x1,y1,x2,y2=row['box']
                small,large=sorted((x2-x1,y2-y1))
                if small>=min_small and large>=min_large and min(x1,y1,w-x2,h-y2)>=5:
                    valid.append(row)
            if not valid:
                continue
            ranked=sorted(valid,key=lambda r:-r['quality'])
            best=ranked[0]
            clock=datetime.fromisoformat(best['timestamp']).timestamp()
            if any(abs(clock-value)<48 for value in avoid_times):
                continue
            alt=next((r for r in ranked[1:] if abs(r['elapsed']-best['elapsed'])>=.6),None)
            x1,y1,x2,y2=best['box']
            tracks.append(dict(crop=best,time=clock,aspect=math.log((x2-x1)/(y2-y1)),views=[best]+([alt] if alt else [])))
    return sorted(tracks,key=lambda r:r['time'])


def graph_case(origin,destination,kind,transitions,controls,used):
    evidence=transitions[origin,destination]
    assert evidence['from_confidence'] in ('high','medium') and evidence['to_confidence'] in ('high','medium')
    typical=float(evidence['t_typical_s'])
    minimum=float(evidence['t_min_s'])
    maximum=float(evidence['t_soft_max_s'])
    a=moving_tracks(origin,kind,controls.get(origin,()))
    b=moving_tracks(destination,kind,controls.get(destination,()))
    time_points=[r['time'] for r in b]
    eligible=list(a)
    RANDOM.shuffle(eligible)
    proposals=[]
    for query in eligible[:145]:
        if track_key(query) in used:
            continue
        start=bisect.bisect_left(time_points,query['time']+minimum-25)
        stop=bisect.bisect_right(time_points,query['time']+min(max(maximum,12)+33,240))
        options=[]
        for r in b[start:stop]:
            if track_key(r) in used:
                continue
            gap=r['time']-query['time']
            value=visual_distance(query,r)+min(abs(gap-typical)/max(15,typical),3)*.16
            options.append((value,r))
        options.sort(key=lambda pair:pair[0])
        if len(options)>=2:
            choice=options[0][0]+.07*options[1][0]-.02*min(query['crop']['quality']/150,3)
            proposals.append((choice,query,options))
    if not proposals:
        raise RuntimeError(f'No reviewable graph sample for {origin} to {destination}')
    _,q,options=min(proposals,key=lambda r:r[0])
    chosen=[]
    for _,r in options:
        if all(abs(r['time']-other['time'])>1.0 for other in chosen):
            chosen.append(r)
        if len(chosen)==3:
            break
    RANDOM.shuffle(chosen)
    used.update(track_key(r) for r in [q,*chosen])
    return dict(kind='Graph lead',note=road_note(evidence),query=sighting(q['views']),
                candidates=[sighting(r['views']) for r in chosen if track_key(r) not in VISUAL_EXCLUSIONS],graph=evidence)


def track_key(entry):
    crop=entry['crop']
    return crop['camera'],crop['clip'],crop['id']


def remap_cases(remapped,limit=3):
    candidates=[]
    for r in remapped:
        a,b=(r[k] for k in ('query','candidate'))
        if (r['status']!='review needed' or len(a['options'])!=1 or len(b['options'])!=1
                or a['old']['camera']==b['old']['camera']):
            continue
        if a['status']==b['status']=='weak alignment':
            continue
        p,q=(s['options'][0]['new_crop'] for s in (a,b))
        if p['cls']!='car' or q['cls']!='car':
            continue
        both=sum(v['options'][0]['best_iou'] for v in (a,b))
        candidates.append((both,r,p,q))
    selected=[]
    used=set()
    for _,r,p,q in sorted(candidates,key=lambda x:-x[0]):
        keys={(v['camera'],v['clip'],v['id']) for v in (p,q)}
        if keys & used:
            continue
        used|=keys
        selected.append(dict(kind='Earlier A1 match · remap check',
                            note='An earlier review linked these sightings. Check the two crops from the new export before carrying the label forward.',
                            query=sighting([p]),candidates=[sighting([q])],previous_case=r['case_id']))
        if len(selected)==limit:
            return selected
    return selected


def main():
    refs={r['camera']:r for r in load('Cultus_alignment.json')}
    links=read_transitions()
    site={canonical(r['nvr_channel']):r for r in read_csv(GRAPH/'nvr_channel_map.csv')}
    anchored={k:control_sighting(v) for k,v in refs.items()}
    times={k:(datetime.fromisoformat(v['images'][0]['stamp']).timestamp(),) for k,v in anchored.items()}
    cases=[]
    for a,b in DRIVE:
        cases.append(dict(kind='Grey Cultus reference drive',note=road_note(links.get((a,b))),
                          query=anchored[a],candidates=[anchored[b]],control_identity='grey_cultus'))
    used=set()
    for a,b,category in SEARCH:
        cases.append(graph_case(a,b,category,links,times,used))
    cases+=remap_cases(load('A1_remapped_references.json')['references'])
    for i,case in enumerate(cases,1):
        case['id']=f'AB-{i:02d}'
        for s in (case['query'],*case['candidates']):
            survey=site[s['camera']]
            s['site']=survey['site_id'] or 'Unmapped'
            s['site_confidence']=survey['confidence']
    save('Review_manifest.json',dict(cases=cases,known_drive=list(anchored.values()),
         sources=dict(graph=str(GRAPH/'nvr_transitions.csv'),crosswalk=str(GRAPH/'nvr_channel_map.csv'),
                      captures=str(FOOTAGE.parent/'Car Captured'/'Capture Index.csv'))))
    html=(REVIEW/'review_template.html').read_text(encoding='utf-8')
    (REVIEW/'A1_A4_Cross_Camera_Review.html').write_text(html.replace('/*__DATA__*/',json.dumps(cases)),encoding='utf-8')
    print('Cases and candidates:',Counter(case['kind'] for case in cases),sum(len(case['candidates']) for case in cases),flush=True)


if __name__=='__main__':
    main()
