"""Select a small development gallery for human identity and crop-quality review."""

import json
import math
import os
import random
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, unquote

HERE=Path(__file__).resolve().parent
INITIAL=HERE.parent/'A1_A4_Cross_Camera_Review'
ROUND2=HERE.parent/'A1_A4_Cross_Camera_Review_Round2'
sys.path.insert(0,str(INITIAL))
from render_review import moving_tracks, sighting, track_key, visual_distance

PILOT=('AB-12-A','AB-16-C','AB-18-A','AB-19-A','AC-02-A','AC-03-A','AC-04-A','AC-05-B',
       'AC-06-A','AC-12-A','AC-16-A','AC-20-A')
RNG=random.Random(74812)


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def key(v):
    return v['camera'],v['clip'],int(v['track'] if 'track' in v else v['id'])


def relink(view,folder):
    from copy import deepcopy

    data=deepcopy(view)
    def convert(uri):
        return quote(Path(os.path.relpath(folder/unquote(uri),HERE)).as_posix(),safe='/')
    data['source']=convert(data['source'])
    for item in data['images']:
        item['path']=convert(item['path'])
    return data


def photo_stats(view,folder):
    from PIL import Image

    first=view['images'][0]
    path=(folder/unquote(first['path'])).resolve()
    with Image.open(path) as crop:
        width,height=crop.size
    return dict(crop=dict(jpg=str(path)),aspect=math.log(width/height),
                time=datetime.fromisoformat(first['stamp']).timestamp())


def read_round(folder):
    manifest=load(folder/'Review_manifest.json')['cases']
    ledger=load(folder/'Reviewed_identity_links.json')['judgments']
    views={f'{c["id"]}-{chr(65+i)}':(c['query'],v) for c in manifest for i,v in enumerate(c['candidates'])}
    for pair in ledger:
        source,target=views[pair['pair_id']]
        if (key(source),key(target))!=(key(pair['query']),key(pair['candidate'])):
            raise RuntimeError(f'Ledger and original crops differ for {pair["pair_id"]}')
    return ledger,views


def choose_gallery():
    all_views={}
    review_rows={}
    label_positives={}
    known_differences=defaultdict(list)
    all_labeled=set()
    for folder in (INITIAL,ROUND2):
        ledger,views=read_round(folder)
        for row in ledger:
            name=row['pair_id']
            q,p=views[name]
            all_views[name]=(folder,q,p)
            review_rows[name]=row
            all_labeled.update((key(q),key(p)))
            if row['status']=='accepted_negative':
                known_differences[key(q)].append(name)
            if row['status']=='accepted_positive':
                label_positives[name]=(key(q),key(p))
    controls=load(INITIAL/'Review_manifest.json')['known_drive']
    avoid=defaultdict(list)
    for view in controls:
        all_labeled.add(key(view))
        avoid[view['camera']].append(datetime.fromisoformat(view['images'][0]['stamp']).timestamp())
    remaps=load(INITIAL/'A1_remapped_references.json')['references']
    for ref in remaps:
        for side in ('query','candidate'):
            all_labeled.update(key(p['new_crop']) for p in ref[side]['options'])
    selected=set()
    cases=[]
    for index,pair in enumerate(PILOT,1):
        folder,q,p=all_views[pair]
        if pair not in label_positives or q['kind']!=p['kind'] or q['camera']==p['camera']:
            raise RuntimeError(f'Invalid positive for pilot: {pair}')
        if review_rows[pair]['role']=='cultus_control':
            raise RuntimeError('Cultus may not enter the gallery pilot')
        match=relink(p,folder)
        entries=[dict(sighting=match,review_status='verified_same',source_label=pair)]
        for neg in known_differences[key(q)]:
            base,_,candidate=all_views[neg]
            if candidate['camera']==p['camera']:
                entries.append(dict(sighting=relink(candidate,base),review_status='verified_different',source_label=neg))
        anchor=photo_stats(p,folder)
        pool=moving_tracks(p['camera'],p['kind'],tuple(avoid[p['camera']]))
        options=[]
        nearest_by_time=sorted(pool,key=lambda t:abs(t['time']-anchor['time']))
        for r in nearest_by_time[:170]:
            ident=track_key(r)
            delay=abs(r['time']-anchor['time'])
            if ident in all_labeled or ident in selected or delay<22 or delay>1600:
                continue
            point=visual_distance(anchor,r)+.04*min(delay/600,2)-.035*min(r['crop']['quality']/200,2)
            options.append((point,r))
        options.sort(key=lambda option:option[0])
        chosen=[]
        for _,r in options:
            if all(abs(r['time']-x['time'])>18 for x in chosen):
                chosen.append(r)
            if len(chosen)==2:
                break
        if len(chosen)<2:
            raise RuntimeError(f'Two fresh candidates unavailable for pilot {pair}')
        for r in chosen:
            new=relink(sighting(r['views']),INITIAL)
            new['site']=p['site']
            new['site_confidence']=p.get('site_confidence','recorded in graph crosswalk')
            entries.append(dict(sighting=new,review_status='needs_review',source_label=None))
            selected.add(track_key(r))
        RNG.shuffle(entries)
        cases.append(dict(id=f'G{index:02d}',source_label=pair,vehicle_class=q['kind'],query=relink(q,folder),gallery=entries))
    return cases


def render(cases):
    for case in cases:
        for index,entry in enumerate(case['gallery'],1):
            entry['id']=f'{case["id"]}-{index:02d}'
    manifest=dict(stage='human_review_pending',scope='development candidate gallery; not a frozen benchmark',
                  excluded=['known grey Cultus','AC-18-A limited roof and windshield view'],cases=cases)
    (HERE/'Gallery_manifest.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
    shell=(INITIAL/'review_template.html').read_text(encoding='utf-8')
    style=shell.split('<style>',1)[1].split('</style>',1)[0]
    template=(HERE/'gallery_template.html').read_text(encoding='utf-8')
    (HERE/'A1_A4_ReID_Gallery_Review.html').write_text(template.replace('/*__STYLE__*/',style).replace('/*__DATA__*/',json.dumps(cases)),encoding='utf-8')
    print('Queries:',Counter(c['vehicle_class'] for c in cases))
    print('Gallery:',Counter(entry['review_status'] for c in cases for entry in c['gallery']))


if __name__=='__main__':
    render(choose_gallery())
