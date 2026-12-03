"""Generate traffic aggregates from canonical track rows, with explicit clock bases."""
from collections import defaultdict
from datetime import timedelta
from pathlib import Path

import polars as pl
from common import *

CLASSES=('car','motorcycle','bus','truck')
GATES={
    'S01':('A4-CH2','Inside gate lane view; fixed user wall feed. Uses one channel per gate.'),
    'S14':('C4-D04','Only in-scope mapped channel at Batli entrance.'),
    'S35':('A2-D04','User-identified exit gate lane; one channel avoids cross-view double counting.'),
    'S44':('B4-D08','In-scope mapped Bhatta Gate channel with local recordings; X1-D01 lacks scoped exports.'),
    'S47':('B4-D07','Only in-scope mapped channel at Liaqat Gate.'),
}
EPOCH=datetime(2026,10,9)


def union_seconds(intervals):
    merged=[]
    for a,b in sorted(intervals):
        if merged and a<=merged[-1][1]:
            merged[-1][1]=max(merged[-1][1],b)
        else:
            merged.append([a,b])
    return sum(b-a for a,b in merged)


def split(a,b,width):
    x=int(a//width)*width
    while x<b:
        v=max(a,x),min(b,x+width)
        if v[0]<v[1]:
            yield x,v
        x+=width


def stamp(t):
    return (EPOCH+timedelta(seconds=t)).isoformat(timespec='seconds')


def main():
    inv=clip_inventory()
    clocks=read(OUT/'clocks.json')
    cm={(c['camera'],c['clip_stem']):c for c in clocks['clips']}
    ch={c['camera']:c for c in clocks['channels']}
    scope={x['camera'] for x in read(OUT/'cameras.json') if x['scope']=='in_scope'}
    five=defaultdict(list)
    cnt=defaultdict(int)
    strip=defaultdict(list)
    gates=defaultdict(list)
    gatecount=defaultdict(lambda:defaultdict(int))
    omit=[]
    deps=[OUT/'clocks.json',OUT/'cameras.json',BATCH,OUT/'graph.json']
    for k,v in sorted(inv.items()):
        cam,stem=k
        if cam in EXCLUDED:
            continue
        overlay=cm[k]
        gps=ch[cam]
        basis='uncorrected_filename_plus_pts'
        correction=0
        if overlay['overlay_verified']:
            correction=overlay['overlay_minus_filename_s']
            basis='aligned_overlay'
            if gps['verified']:
                correction+=gps['gps_minus_overlay_s']
                basis='verified_gps_clock'
        elif cam.startswith('B2-'):
            omit.append({'camera':cam,'clip_stem':stem,'reason':'B2 clip offset unverified'})
            continue
        a=(v['start']-EPOCH).total_seconds()+correction
        b=a+v['meta']['last_decoded_elapsed_s']
        deps.append(v['summary_path'])
        for bin_,interval in split(a,b,300):
            five[cam,bin_,basis].append(interval)
        for bin_,interval in split(a,b,1800):
            strip[cam,bin_,basis].append((stem,interval))
        gate=next((g for g,(c,_) in GATES.items() if c==cam),None)
        if gate:
            gates[gate].append((a,b))
        file=Path(v['canonical_output'])/'Data/tracks.csv'
        deps.append(file)
        for track in rows(file):
            cls=track['track_class']
            if cls not in CLASSES:
                continue
            t=a+float(track['first_s'])
            cnt[cam,int(t//300)*300,basis,cls]+=1
            if gate:
                gatecount[gate][cls]+=1
    dir_=OUT/'aggregates'
    dir_.mkdir(exist_ok=True)
    frows=[{'camera':cam,'bin_start_local':stamp(t),'clock_basis':basis,'class':cls,
            'track_count':cnt[cam,t,basis,cls],'covered_seconds':union_seconds(spans),
            'on_operator_graph':cam in scope} for (cam,t,basis),spans in sorted(five.items()) for cls in CLASSES]
    strows=[{'camera':cam,'bin_start_local':stamp(t),'clock_basis':basis,
             'clip_stems':sorted({k for k,_ in clips}),'covered_seconds':union_seconds([a for _,a in clips]),
             'on_operator_graph':cam in scope} for (cam,t,basis),clips in sorted(strip.items())]
    gr=[]
    for sid,(cam,why) in GATES.items():
        seconds=union_seconds(gates[sid])
        count=sum(gatecount[sid].values())
        gr.append({'site_id':sid,'counting_camera':cam,'reason':why,'track_count':count,
                   'car_count':gatecount[sid]['car'],'motorcycle_count':gatecount[sid]['motorcycle'],
                   'bus_count':gatecount[sid]['bus'],'truck_count':gatecount[sid]['truck'],
                   'covered_seconds':seconds,'tracks_per_covered_hour':count*3600/seconds if seconds else None,
                   'unique_vehicle_passages_verified':False})
    files=['tracks_5min.parquet','coverage_half_hour.parquet','gate_rates.parquet']
    for file,data in zip(files,[frows,strows,gr],strict=True):
        pl.DataFrame(data,infer_schema_length=None).write_parquet(dir_/file)
    meta='aggregates/notes.json'
    save(OUT/meta,{'excluded_b2_clips':omit,'track_count_rule':'count each canonical clip-local track once in first_s bin; zero-crop tracks included',
        'gate_rule':'one chosen recording channel per gate, no cross-camera stacking; variants or repeats in one channel need separate passage review',
        'clock_rule':'GPS correction only when verified; else independently aligned overlay or raw filename+PTS. B2 excluded if unaligned.'})
    provenance(['aggregates/'+f for f in files]+[meta],[str(pl.DataFrame(a).schema) for a in [frows,strows,gr]]
               +['clock exclusions and aggregation rules'],deps,__file__)
    print('analytics',len(frows),len(strows),len(gr),'B2 excluded',len(omit))


if __name__=='__main__':
    main()
