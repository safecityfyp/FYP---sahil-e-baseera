"""Write the app data handoff and representative schema examples."""
from pathlib import Path
import json
import polars as pl
from common import *

Q=chr(96)


def describe(name,obj,limit=700):
    def fmt(x):
        if isinstance(x,dict):
            return 'object'
        if isinstance(x,list):
            return 'array'
        return {str:'string',int:'int',float:'float',bool:'bool',type(None):'null'}[type(x)]
    schema=', '.join(f'{k}:{fmt(x)}' for k,x in obj.items())
    def abbreviate(x):
        if isinstance(x,dict):
            return {k:abbreviate(v) for k,v in x.items()}
        if isinstance(x,list) and len(x)>2:
            return [abbreviate(x[0]),'…']
        return x
    example=json.dumps({k:abbreviate(v) for k,v in obj.items()},ensure_ascii=False,separators=(',',':'))
    if len(example)>limit:
        example=example[:limit]+'…'
    return f'- **{name}** fields {Q}{schema}{Q}. Observed example excerpt {Q}{example}{Q}.'


def main():
    graph=read(OUT/'graph.json')
    p=read(OUT/'demo_clip_plan.json')
    c=read(OUT/'clocks.json')
    i=read(OUT/'identities.json')
    speed=read(OUT/'cases/V-014.json')
    catalogs=[
        ('graph.json nodes[]',graph['nodes'][0]),('graph.json edges[]',graph['edges'][0]),
        ('graph.json root',{k:v for k,v in graph.items() if k not in ('nodes','edges')}),
        ('cameras.json[]',next(x for x in read(OUT/'cameras.json') if x['camera']=='C4-D03')),
        ('cameras.json[].clips[]',next(x for x in read(OUT/'cameras.json') if x['camera']=='C4-D03')['clips'][1]),
        ('index_scope.json',read(OUT/'index_scope.json')),
        ('clocks.json clips[]',next(x for x in c['clips'] if x['camera']=='C4-D03' and x['overlay_verified'])),
        ('clocks.json channels[]',next(x for x in c['channels'] if x['camera']=='C4-D03')),
        ('clocks.json channels[].gps_anchors[]',next(x for x in c['channels'] if x['camera']=='C4-D03')['gps_anchors'][0]),
        ('identities.json groups[]',next(x for x in i['groups'] if x['identity_id']=='M00')),
        ('identities.json groups[].evidence_refs[]',next(x for x in i['groups'] if x['identity_id']=='M00')['evidence_refs'][0]),
        ('identities.json judgments[]',i['judgments'][0]),
        ('cultus_proposals.json[]',read(OUT/'cultus_proposals.json')[-1]),
        ('cultus_proposals.json[].candidates[]',read(OUT/'cultus_proposals.json')[-1]['candidates'][0]),
        ('demo_clip_plan.json clips[]',p['clips'][0]),
        ('cases/V-014.json',speed),
        ('cases/V-014.json gps_trace[]',speed['gps_trace'][15]),
        ('cases/V-014.json frames[]',speed['frames'][0]),
        ('cases/V-014.json plate_crops[]',speed['plate_crops'][0]),
        ('cases/S51_calibration/meta.json',read(OUT/'cases/S51_calibration/meta.json')),
        ('cases/S51_calibration/camera.json',read(OUT/'cases/S51_calibration/camera.json')),
        ('speed_validation.json rows[]',read(OUT/'speed_validation.json')['rows'][0]),
        ('montage/<identity>.json segments[]',read(OUT/'montage/M00.json')['segments'][0]),
        ('montage/<identity>.json transitions[]',read(OUT/'montage/M00.json')['transitions'][0]),
        ('batch_state.json live status',read(OUT/'batch_state.json')),
    ]
    lines=[
        '# Safe City Anchorage P0 data v1','',
        'All source paths are local workspace paths. JSON time strings are PKT wall-clock values without a zone suffix. Elapsed seconds always refer to first decoded PTS.',
        '',
        '## Counts and status','',
        '- Map has 37 active sites, 40 edges, 76 mapped channels, five gates. S00 and its two channels are historical only. New v2 sites S50/S51 and corrected assignments are recorded with source differences. 36 distances differ from the v2 values after using survey data. An edge whose exact bypass geometry is unverified is marked as such.',
        '- The Occurra index is reused at source. Scope excludes 6,437 S00 embedding rows and retains 48,822. The index tracks and embedding matrix keep their original row numbering.',
        f'- The published benchmark still has 26 groups, 10 with at least three in-scope cameras. The app has 60 verified identity groups and {i["summary"]["pending_cultus_groups"]} pending Cultus proposals. The operator approved {i["summary"].get("approved_cultus_links",0)} selected links. Playlists cover the verified groups, with proxy availability tracked separately.',
        f'- Clocks contain 247 clip slots, {sum(row["overlay_verified"] for row in c["clips"])} independently aligned overlays and {sum(row["verified"] for row in c["channels"])} GPS-to-overlay channel offsets meeting the verification rule. Coarse sheet offsets and navspeed best shifts are retained as evidence and are not applied as GPS corrections. The C4-D03 source frame is at 1163.458 s, within 0.458 s of the burned-in whole second; GPS closest approach is about 1.79 s after that overlay.',
        '- S51 estimate is provisional. The speed distribution across the track is diagnostic; a low-traffic geometric prior and clamped height make metric uncertainty unverified. Native reference boxes match canonical 714 (matching-frame mean IoU about 0.989). V-014 plate text is blank. navspeed has 36 report-eligible, GPS-scored cameras out of 50 with a capture. Two additional rows contain diagnostic MAE.',
        '- Gate rates count canonical clip-local tracks once on a single chosen channel per gate. True unique gate passages across track splits and clip overlaps remain unverified. Five-minute coverage uses interval unions. Counts with separate clock bases are given separate bin rows.',
        f'- Demo plan: {p["clip_count"]} full sources, {p["duration_s"]/3600:.2f} camera-hours, nominal proxy size about {p["estimated_proxy_bytes_at_3mbps"]/1e9:.1f} GB at 3 Mbps before container overhead. Four wall feeds require 11 overlapping source clips. Use demo_clip_plan.json as the authoritative ordered input set; sort using the proxy priority rules.',
        '- The background supervisor runs dense replay then proxies, stopping if a stage returns an error. Live state is in batch_state.json, dense_progress.json and proxies.json. Live logs are approved_batches.log, approved_batches.err.log and per-clip .log files. In-progress logs and temp files are not product data.',
        '',
        '## Review and verification','',
        '- Open Cultus_Link_Review.html locally and export the completed CSV. The template fields are proposal_id, camera, clip_stem, proposed_track_id, selected_track_id, verdict, notes. Blank verdict means unreviewed. Accepted verdict strings are same, different and unsure. No ingestion or promotion occurs in the sheet.',
        '- Run SafeCity-App/prep/verify.py with the SafeCity venv. Default verification hashes all registered sources. Use --fast while the batch is active to skip hashing individual sources larger than 128 MiB. It still verifies product artifact hashes and exact track/key/count rules.',
        '- provenance.json holds the paths, full SHA-256 and size/mtime of dependencies, and each registered artifact hash, schema description and producing script. Its root is version:int, sources:object, artifacts:object. A source entry has sha256:string, size:int, mtime_ns:int. An artifact entry has sha256:string, script:string, source_files:array[string], schema:string. Live files receive final hashes when their batch stage completes.',
        '',
        '## Schemas and observed examples','',
        '- Schema examples below are abbreviated. Full rows and exact field values are available in the named files. Identity keys are arrays [camera:string,clip_stem:string,track_id:int]. Fields dependent on missing geometry, camera clocks, tracks or embeddings can be null.',
    ]
    for name in ('aliases.csv','Cultus_Link_Review.csv'):
        lines.append(describe(name,rows(OUT/name)[0]))
    for name,d in catalogs:
        lines.append(describe(name,d))
    for name in ('aggregates/tracks_5min.parquet','aggregates/gate_rates.parquet','aggregates/coverage_half_hour.parquet',
                 'tracks_dense/C4-D03/D03_20261009164552.parquet'):
        table=pl.scan_parquet(OUT/name)
        lines.append(f'- **{name}** Parquet type contract {Q}{table.collect_schema()}{Q}. Example {Q}{table.head(1).collect().to_dicts()[0]}{Q}.')
    d=read(OUT/'dense_progress.json')
    sample=d['clips'][0]
    lines.append(describe('tracks_dense/<camera>/<clip>.report.json',sample))
    mapping=read(Path(sample['id_map']))
    lines.append(describe('tracks_dense/<camera>/<clip>.id_map.json tracks[]',
                          next(x for x in mapping['tracks'] if x['canonical_track_id']==714)))
    lines.extend([
         '- Dense Parquet has detector-native xyxy on tracker assignments. Empty samples contain a unique frame/PTS/dimensions and null track_id plus null observation fields.',
         '- S51_calibration/tracks.npz has tracks float64[N,9] (frame,t,x1,y1,x2,y2,id,conf,cls), dets float64[N,8] (same without id), columns Unicode[9]. Plate evidence is PNG native pixel crops with path, exact PTS, ROI and hash in the case JSON.',
         '- Proxy MP4s are H.264, 1280×720, yuv420p, source cadence, 90 kHz timescale. proxies.json records clip key, source/proxy paths and SHA-256, per-frame PTS check level, frame counts, QA comparisons and encoder input arguments. Completion examples pending when this README snapshot was created.',
    ])
    if (OUT/'proxies.json').exists():
        proxy_state=read(OUT/'proxies.json')
        proxy_records=proxy_state['completed']
        if proxy_records:
            lines[-1]=lines[-1].replace(' Completion examples pending when this README snapshot was created.','')
            lines.append(describe('proxies.json completed[]',proxy_records[0]))
        if proxy_state['failures']:
            lines.append(f'- Proxy batch stopped. {len(proxy_records)} of {proxy_state["planned"]} proxies passed. Inspect proxies.json and proxy_failure_diagnostic.json for the rejected clip.')
    readme=OUT/'README.md'
    readme.write_text('\n'.join(lines)+'\n',encoding='utf-8')
    files=[OUT/f for f in ['graph.json','index_scope.json','cameras.json','identities.json','clocks.json',
                   'demo_clip_plan.json','cultus_proposals.json','cases/V-014.json','speed_validation.json',
                   'aggregates/tracks_5min.parquet','aggregates/gate_rates.parquet','aggregates/coverage_half_hour.parquet',
                   'montage/M00.json']]
    provenance(['README.md'],['human-readable schemas, examples and workflow'],[PREP/'verify.py',*files],__file__)


if __name__=='__main__':
    main()
