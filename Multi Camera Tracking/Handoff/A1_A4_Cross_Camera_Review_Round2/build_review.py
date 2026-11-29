"""Create a same-site, source-linked follow-up for distinct vehicle identities."""

import bisect
import copy
import json
import os
import random
import sys
from collections import Counter, defaultdict
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote, unquote

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent/'A1_A4_Cross_Camera_Review'
sys.path.insert(0,str(PREVIOUS))
from prepare import A1, GRAPH, canonical, crop_rows, lookup, read_csv
from render_review import moving_tracks, sighting, track_key, visual_distance

RNG = random.Random(30481)
# Time deltas come from reviewed crop pairs where available. The windows allow variation in
# travel within a site, PTS and view timing. They are candidate search hints only.
ROUTES = (
    ('A2-D02','A2-D04','car',1.2,11,3),
    ('A2-D02','A2-D04','motorcycle',-4.6,9,2),
    ('A3-CH2','A3-CH3','car',-1.0,8,3),
    ('A3-CH5','A3-CH1','car',-12.2,10,3),
    ('A1-CH3','A1-CH10','car',1.6,8,3),
    ('A4-CH2','A4-CH8','car',0.0,12,2),
)
# Visually near-identical to another A Chowk sample. Reserve both appearances from this pass
# until we can determine whether they are separate sightings of one vehicle.
POSSIBLE_REPEAT = {('A3-CH2','NVR_ch2_main_20261009160000_20261009170000',4189),
                   ('A3-CH3','NVR_ch3_main_20261009160001_20261009170001',3023)}


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def relocate(uri):
    return quote(Path(os.path.relpath(PREVIOUS/unquote(uri),HERE)).as_posix(),safe='/')


def render_view(view,crosswalk):
    v=copy.deepcopy(view)
    v['source']=relocate(v['source'])
    for image in v['images']:
        image['path']=relocate(image['path'])
    if v['evidence']:
        for key in ('src','original'):
            v['evidence'][key]=relocate(v['evidence'][key])
    mapping=crosswalk[v['camera']]
    v.update(site=mapping['site_id'],site_confidence=mapping['confidence'])
    return v


def key_for(v):
    return v['camera'],v['clip'],v['track']


@lru_cache(None)
def a1_tracks(clip):
    return lookup(crop_rows(A1/clip))


def remap_views(original):
    rows=[r for r in a1_tracks(original['clip'])[original['id']]
          if abs(r['elapsed']-original['elapsed'])<=10 and r['frame']!=original['frame']]
    alternate=max(rows,key=lambda r:r['quality'],default=None)
    return [original]+([alternate] if alternate else [])


def selected_pairs(route,controls,used,times):
    origin,destination,category,center,window,count=route
    queries=moving_tracks(origin,category,controls.get(origin,()))
    candidates=moving_tracks(destination,category,controls.get(destination,()))
    stamps=[x['time'] for x in candidates]
    choices=list(queries)
    RNG.shuffle(choices)
    rankings=[]
    for query in choices[:190]:
        if track_key(query) in used:
            continue
        lo=bisect.bisect_left(stamps,query['time']+center-window)
        hi=bisect.bisect_right(stamps,query['time']+center+window)
        options=[]
        for candidate in candidates[lo:hi]:
            if track_key(candidate) in used:
                continue
            gap=candidate['time']-query['time']
            appearance=visual_distance(query,candidate)
            cost=appearance+.58*abs(gap-center)/window
            options.append((cost,appearance,candidate,gap))
        options.sort(key=lambda q:q[0])
        if options:
            first=options[0][0]
            margin=min(1.0,options[1][0]-first) if len(options)>1 else .25
            ranking=first-.14*margin-.03*min(query['crop']['quality']/180,2)
            rankings.append((ranking,query,options))
    rankings.sort(key=lambda v:v[0])
    cases=[]

    def reusable(item):
        camera=item['crop']['camera']
        return track_key(item) not in used and all(abs(item['time']-t)>18 for t in times[camera])

    for _,query,options in rankings:
        if not reusable(query):
            continue
        options=[v for v in options if reusable(v[2])]
        if not options:
            continue
        first=options[0]
        picked=[first]
        for other in options[1:]:
            if other[1]<=first[1]+.48 and abs(other[3]-first[3])>=1.8:
                picked.append(other)
                break
        RNG.shuffle(picked)
        selected=[x[2] for x in picked]
        for item in [query,*selected]:
            used.add(track_key(item))
            times[item['crop']['camera']].append(item['time'])
        cases.append(dict(kind=f'Same-site {category} review',
                          note=f'The mapped cameras share a site. The search used a {center-window:+.1f} to {center+window:+.1f} s filename-based window. Use vehicle details for the decision.',
                          query=sighting(query['views']),candidates=[sighting(x['views']) for x in selected],
                          route=dict(origin=origin,destination=destination,center_s=center,window_s=window)))
        if len(cases)==count:
            break
    return cases


def remap_rechecks(old,history,used,limit=3):
    already={j['previous_case'] for j in history['judgments'] if j['previous_case']}
    proposals=[]
    for edge in old['references']:
        if edge['case_id'] in already or edge['status']!='review needed':
            continue
        a,b=(edge[s] for s in ('query','candidate'))
        if len(a['options'])!=1 or len(b['options'])!=1 or a['old']['camera']==b['old']['camera']:
            continue
        p,q=(x['options'][0]['new_crop'] for x in (a,b))
        widths=[sorted((x['box'][2]-x['box'][0],x['box'][3]-x['box'][1])) for x in (p,q)]
        if p['cls']!='car' or q['cls']!='car' or min(v[0] for v in widths)<55:
            continue
        confidence=sum(x['options'][0]['best_iou'] for x in (a,b))
        proposals.append((confidence,edge,p,q))
    cases=[]
    for _,edge,p,q in sorted(proposals,key=lambda x:-x[0]):
        keys={(x['camera'],x['clip'],x['id']) for x in (p,q)}
        if keys & used:
            continue
        used.update(keys)
        cases.append(dict(kind='Earlier A1 match · remap check',note='Check the new YOLO26m crops before carrying the earlier A1 label forward.',
                          previous_case=edge['case_id'],query=sighting(remap_views(p)),candidates=[sighting(remap_views(q))]))
        if len(cases)==limit:
            break
    return cases


def make():
    prior=load(PREVIOUS/'Review_manifest.json')
    past=load(PREVIOUS/'Reviewed_identity_links.json')
    old=load(PREVIOUS/'A1_remapped_references.json')
    crosswalk={canonical(r['nvr_channel']):r for r in read_csv(GRAPH/'nvr_channel_map.csv')}
    controls={v['camera']:(datetime.fromisoformat(v['images'][0]['stamp']).timestamp(),) for v in prior['known_drive']}
    used={key_for(v) for c in prior['cases'] for v in (c['query'],*c['candidates'])}
    used.update(key_for(v) for v in prior['known_drive'])
    used.update(POSSIBLE_REPEAT)
    # Skip previously labeled vehicles wherever an old pair already has a proven locked-export remap.
    for edge in old['references']:
        if edge['status']=='mapped':
            used.update((r['camera'],r['clip'],r['id']) for r in (edge[s]['options'][0]['new_crop'] for s in ('query','candidate')))
    active=defaultdict(list)
    cases=[]
    for route in ROUTES:
        a,b,*_=route
        assert crosswalk[a]['site_id'] and crosswalk[a]['site_id']==crosswalk[b]['site_id']
        cases.extend(selected_pairs(route,controls,used,active))
        print(f'{a} to {b}, {route[2]} — {len(cases)} cases so far',flush=True)
    cases+=remap_rechecks(old,past,used)
    case13=next(r for r in prior['cases'] if r['id']=='AB-13')
    case14=next(r for r in prior['cases'] if r['id']=='AB-14')
    cases.append(dict(kind='Reviewer-suggested hatchback lead',note='Compare the two candidates you flagged. Their filename-based crop times are about 32 minutes apart. A shared make or wheel style alone is weak evidence.',
                      previous_pairs=['AB-14-C','AB-13-A'],query=case14['candidates'][2],candidates=[case13['candidates'][0]]))
    assert 12<=len(cases)<=20
    for number,case in enumerate(cases,1):
        case['id']=f'AC-{number:02d}'
        case['query']=render_view(case['query'],crosswalk)
        case['candidates']=[render_view(v,crosswalk) for v in case['candidates']]
    return cases


def render(cases):
    (HERE/'Review_manifest.json').write_text(json.dumps(dict(cases=cases,calibration_only='grey Cultus',
        parent_manifest=str(PREVIOUS/'Review_manifest.json')),indent=2)+'\n',encoding='utf-8')
    page=(PREVIOUS/'review_template.html').read_text(encoding='utf-8')
    page=page.replace('A1–A4 cross-camera vehicle review','A1–A4 cross-camera review · Round 2')
    page=page.replace('The grey Cultus cards check one known reference vehicle. Graph-led and remap cards require independent judgment. Travel estimates are approximate and camera clocks have not been synchronized.','Most cases compare two views of the same mapped site. The earlier Cultus drive only informs the time windows. Check the vehicle itself, then use Uncertain if the comparison is ambiguous.')
    page=page.replace('safecity-a1-a4-cross-camera-v1','safecity-a1-a4-cross-camera-v2')
    page=page.replace('SafeCity_A1_A4_Cross_Camera_Review.csv','SafeCity_A1_A4_Cross_Camera_Review_Round2.csv')
    (HERE/'A1_A4_Cross_Camera_Review_Round2.html').write_text(page.replace('/*__DATA__*/',json.dumps(cases)),encoding='utf-8')
    print(Counter(c['kind'] for c in cases),sum(len(c['candidates']) for c in cases),'comparisons',flush=True)


if __name__=='__main__':
    render(make())
