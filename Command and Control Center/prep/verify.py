"""Validate the P0 package. Use --fast to skip byte hashing large source footage."""
import argparse
import csv
import json
import re
from pathlib import Path

import polars as pl
from common import *


def check(package, fast):
    report=[]
    def req(ok, message):
        if not ok:
            raise AssertionError(message)
        report.append(message)
    graph=read(OUT/'graph.json')
    cameras=read(OUT/'cameras.json')
    scope=read(OUT/'index_scope.json')
    identities=read(OUT/'identities.json')
    clocks=read(OUT/'clocks.json')
    plan=read(OUT/'demo_clip_plan.json')
    req(graph['counts']=={'sites':37,'edges':40,'channels':76,'gates':5},'Graph counts 37/40/76/5')
    req(graph['excluded']['reason']==EXCLUDED_REASON and set(graph['excluded']['channels'])==EXCLUDED,
        'S00 history retained and excluded from active graph')
    ids={x['site_id'] for x in graph['nodes']}
    req(len(ids)==37 and all(e['from'] in ids and e['to'] in ids for e in graph['edges']),'Graph edge endpoints exist')
    req(all(e['distance_m'] is None or abs(e['travel_window']['min_s']-e['distance_m']/41.67)<1e-9
            for e in graph['edges']),'Min travel priors match survey distance / 41.67')
    req(sum(x['scope']=='in_scope' for x in cameras)==76,'Canonical active camera count')
    tab=pl.read_parquet(ALL/'tracks.parquet',columns=['camera','embedding_row'])
    exact=sorted(tab.filter(pl.col('camera').is_in(sorted(EXCLUDED)))['embedding_row'].to_list())
    req(exact==scope['excluded_rows'] and tab.height-len(exact)==48822,'Exact 48,822-row Occurra mask')
    r=identities['summary']
    req((r['cohort_groups'],r['cohort_groups_on_3plus_in_scope_cameras'],r['reviewed_ledgers'])==(26,10,11),
        '26 Cohort groups, 10 with 3+ in-scope cameras, 11 reviewed source ledgers')
    proposals=read(OUT/'cultus_proposals.json')
    templ=rows(OUT/'Cultus_Link_Review.csv')
    text=(OUT/'Cultus_Link_Review.html').read_text(encoding='utf-8')
    req(len(proposals)==34 and len(templ)==34 and text.count('data-row=')==34 and
        all(not x['verdict'] for x in templ) and all(x['status']=='candidate' for x in proposals),
        '34 source proposals and blank review template preserved')
    req(len(clocks['clips'])==247,'Clock inventory covers all 247 recordings')
    for row in clocks['channels']:
        if row['verified']:
            assert any(a['verified'] and a['estimated_total_uncertainty_s']<=1.5 for a in row['gps_anchors'])
    names={r['camera'] for r in cameras}
    req(all(normalize(r['camera'])==r['camera'] and r['camera'] in names for r in rows(OUT/'aliases.csv')),
        'Alias rows point to normalized known cameras')
    approval_path=OUT/'reviews/Cultus_Link_Review_approved.json'
    c4=('C4-D03','D03_20261009164552',714)
    cultus=next(g for g in identities['groups'] if g['identity_id']=='M00' and g['status']=='verified')
    if approval_path.exists():
        approval=read(approval_path)
        baseline=next(g for g in read(OUT/'reviews/identities_before_cultus_review.json')['groups'] if g['identity_id']=='M00')
        approved=set(map(tuple,approval['approved_links']))
        req(len(approved)==32 and c4 in approved and set(map(tuple,cultus['members']))==set(map(tuple,baseline['members']))|approved,
            'Cultus membership contains exactly the baseline and 32 approved selected keys')
        req(r['pending_cultus_groups']==0 and r['approved_cultus_links']==32,'Reviewed rows are no longer in the pending queue')
        montage=read(OUT/'montage/M00.json')
        expected={k for k in map(tuple,cultus['members']) if k[0] not in EXCLUDED}
        req({key(s) for s in montage['segments']}==expected,'Cultus playlist has every in-scope approved sighting')
    else:
        req(all(c4!=tuple(k) for g in identities['groups'] if g['status']=='verified' for k in g['members']),
            'C4-D03 has no approved Cultus identity link')
    case=read(OUT/'cases/V-014.json')
    req(case['track_key']==['C4-D03','D03_20261009164552',714] and case['source_native_fps']==25 and
        case['status']=='provisional' and case['identity_verified']==approval_path.exists() and
        case['plate_text']=='' and not case['violation_verified'] and
        abs(case['clip_clock']['overlay_minus_filename_s']+.458)<.001 and
        abs(case['channel_clock']['gps_anchors'][-1]['gps']['gps_minus_overlay_s'])<=2.0,
        'C4-D03 source anchors, native-fps case, empty plate and GPS timing within 2 s')
    req(all(Path(x['path']).is_file() and digest(Path(x['path']))==x['sha256'] for x in case['plate_crops']),
        'S51 original-frame crops verified by hash')
    req(len(plan['clips'])==59 and len({(x['camera'],x['clip_stem']) for x in plan['clips']})==59 and
        not any(x['camera'] in EXCLUDED for x in plan['clips']), 'Unique 59-clip scoped demo plan')
    req(len(list((OUT/'montage').glob('*.json')))==r['consolidated_verified_groups'],'One playlist per verified group')
    req(pl.read_parquet(OUT/'aggregates/gate_rates.parquet').height==5,'Five gate counting-channel rows')
    for r in proposals:
        assert Path(r['source']).is_file() and Path(r['image']).is_file()
        for x in r['candidates']:
            if x['best_crop']:
                assert Path(x['best_crop']).is_file(),x['best_crop']
    req(True,'Proposal source, image and best crop paths exist')
    ds=OUT/'dense_progress.json'
    if ds.exists():
        history=read(ds)
        from dense_sink import SCHEMA
        dense_keys={(r['camera'],r['clip_stem']) for r in history['clips']}
        plan_keys={(r['camera'],r['clip_stem']) for r in plan['clips']}
        req(len(dense_keys)==len(history['clips'])==history['completed_count'] and dense_keys<=plan_keys,
            'Dense reports are unique and within the approved plan')
        if history['status']=='complete':
            req(dense_keys==plan_keys and history['sampled_frames_completed']==plan['dense_sampled_frames'],
                'Dense replay covers every planned clip and sample')
        for row in history['clips']:
            dataset=pl.scan_parquet(row['dense'])
            assert dict(dataset.collect_schema())==SCHEMA
            assert dataset.select(pl.col('frame_index').n_unique()).collect().item()==row['sampled_frames']
        map_=read(OUT/'tracks_dense/C4-D03/D03_20261009164552.id_map.json')['tracks']
        req(any(t['canonical_track_id']==t['new_track_id']==714 and
                t['method']=='exact_id_span_crop_frames_boxes' for t in map_),'Dense track 714 reproduced exactly')
    proxy_file=OUT/'proxies.json'
    if proxy_file.exists():
        px=read(proxy_file)
        for x in px['completed']:
            assert Path(x['proxy']).is_file() and x['max_pts_delta_s']<.001 and len(x['comparison_frames'])==3
        if px['pending']==0:
            req(len({x['source_type'] for x in px['completed'] if x['pts_check']=='all_frames'})==4,
                'All four source codec/container types fully checked')
    checked=0
    for name,metadata in package['sources'].items():
        file=Path(name)
        assert file.is_file(),name
        if fast and file.stat().st_size>128*1024*1024:
            continue
        assert digest(file)==metadata['sha256'],name
        checked+=1
    for name,metadata in package['artifacts'].items():
        assert all(s in package['sources'] for s in metadata['source_files']),name
        path=OUT/name
        assert path.is_file() and digest(path)==metadata['sha256'],name
        assert metadata['schema'] and Path(metadata['script']).is_file(),name
    req(True,f'{len(package["artifacts"])} artifact hashes, {checked} source hashes checked')
    return report


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--fast',action='store_true',help='Skip byte hashing individual sources >128 MiB during processing')
    options=parser.parse_args()
    for line in check(read(OUT/'provenance.json'),options.fast):
        print('PASS',line)


if __name__=='__main__':
    main()
