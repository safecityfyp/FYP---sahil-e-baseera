from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
import csv
import re
import xml.etree.ElementTree as ET

import polars as pl
from common import *

NS = {'k': 'http://www.opengis.net/kml/2.2'}
WALL = {'A4-CH2', 'A2-D06', 'A2-D08', 'C4-D03'}


def kml_inventory():
    tree = ET.parse(KML)
    points, cones, edges = {}, {}, {}
    for pm in tree.findall('.//k:Placemark', NS):
        name = pm.findtext('k:name', '', NS)
        notes = pm.findtext('k:description', '', NS)
        coords = pm.findtext('k:Point/k:coordinates', None, NS)
        sid = re.match(r'^(S\d{2,3}-(?:C|N)\d+)\b', name)
        if coords and sid:
            lon, lat, *_ = map(float, coords.split(','))
            heading = re.search(r'Heading:\s*([\d.]+)', notes)
            points[sid[1]] = {'kml_name': name, 'lon': lon, 'lat': lat,
                'heading_deg': float(heading[1]) if heading else None, 'description': notes}
        poly = pm.findtext('.//k:Polygon//k:coordinates', None, NS)
        if poly and sid:
            cones[sid[1]] = [list(map(float, x.split(',')[:2])) for x in poly.split()]
        line = pm.findtext('.//k:LineString/k:coordinates', None, NS)
        edge = re.match(r'^(S\d{2,3})\s*[-–—]\s*(S\d{2,3})$', name)
        length = re.search(r'\(([\d.]+)\s*m\)', notes)
        if line and edge and length:
            edges[tuple(sorted(edge.groups()))] = float(length[1])
    return points, cones, edges


def make_demo_plan(inv):
    reasons = defaultdict(set)
    ex = []
    for segment in read(DEMO)[0]['segments']:
        reasons[key(segment)[:2]].add('historical reviewed Cultus')
    for cap in capture_rows(inv):
        reasons[cap['camera'], cap['clip_stem']].add('pending Cultus review')
    start, stop = datetime(2026, 10, 9, 16, 30), datetime(2026, 10, 9, 18)
    for k, clip in inv.items():
        if k[0] in WALL and clip['start'] < stop and clip['start'] + timedelta(seconds=clip['duration']) > start:
            reasons[k].add('2x2 wall, intersects filename+PTS window')
    for k, why in sorted(reasons.items()):
        item = inv[k]
        if k[0] in EXCLUDED:
            ex.append({'camera': k[0], 'clip_stem': k[1], 'reason': EXCLUDED_REASON})
    plan = []
    for k, why in sorted(reasons.items()):
        if k[0] in EXCLUDED:
            continue
        item = inv[k]
        plan.append({'camera': k[0], 'clip_stem': k[1], 'source': item['source'],
                     'reasons': sorted(why), 'duration_s': item['duration'],
                     'source_bytes': item['meta']['source_bytes'],
                     'sampled_frames': item['meta']['sampled_frames'],
                     'canonical_wall_s': item['meta']['wall_s'],
                     'proxy_estimated_bytes_at_3mbps': round(item['duration'] * 375000)})
    return {'clips': plan, 'excluded_history': ex, 'clip_count': len(plan),
            'duration_s': sum(p['duration_s'] for p in plan),
            'estimated_proxy_bytes_at_3mbps': sum(p['proxy_estimated_bytes_at_3mbps'] for p in plan),
            'source_bytes': sum(p['source_bytes'] for p in plan),
            'dense_sampled_frames': sum(p['sampled_frames'] for p in plan),
            'dense_estimated_seconds_at_220fps': sum(p['sampled_frames'] for p in plan)/220,
            'canonical_worker_seconds': sum(p['canonical_wall_s'] for p in plan)}


def main():
    inv = clip_inventory()
    g = read(V2)
    cross = rows(M / 'nvr_channel_map.csv')
    xmap = {normalize(x['nvr_channel']): x for x in cross}
    points, cones, kml_edges = kml_inventory()
    kml_aliases = defaultdict(list)
    for id_, k in points.items():
        for alias in re.findall(r'\b[A-Z]\d+-(?:CH|D)\d+\b', k['kml_name']):
            kml_aliases[normalize(alias)].append((alias, id_, k['kml_name']))
    topo = rows(M / 'topology_edges.csv')
    road = {tuple(sorted((e['a'], e['b']))): float(e['distance_m'])
            for e in topo if e['kind'] == 'road_link'}
    matrix = {row['']: row for row in rows(M / 'site_distance_matrix.csv')}
    original_nodes = g['nodes']
    nodes = []
    active = {}
    for sid, item in original_nodes.items():
        if sid == 'S00':
            continue
        cams = [normalize(c['channel']) for c in item['road_channels']]
        nodes.append({**{k:v for k,v in item.items() if k!='road_channels'}, 'channels': cams})
        for c in item['road_channels']:
            cam = normalize(c['channel'])
            assert cam not in active, cam
            active[cam] = (sid, item, c)
    edges = []
    for e in g['edges']:
        a,b = e['from'],e['to']
        if 'S00' in (a,b):
            continue
        pair = tuple(sorted((a,b)))
        via = re.search(r'_bypass_(s\d+)',e['edge_type'])
        via = via[1].upper() if via else None
        if pair in road:
            distance, basis = road[pair], 'survey direct road link'
        elif pair in kml_edges:
            distance, basis = kml_edges[pair], 'KML named surveyed link distance'
        elif via and all(tuple(sorted(x)) in road for x in ((a,via),(via,b))):
            distance = sum(road[tuple(sorted(x))] for x in ((a,via),(via,b)))
            basis = 'survey road legs via '+via
        elif a in matrix and matrix[a].get(b):
            distance, basis = float(matrix[a][b]), 'survey shortest-road matrix; exact bypass unverified'
        else:
            distance, basis = None, 'unverified'
        edges.append({'from':a,'to':b,'edge_type':e['edge_type'],'distance_m':distance,
                      'distance_basis':basis,'v2_distance_m':e['distance_m'],
                      'travel_window': {'min_s':distance/41.67 if distance is not None else None,
                                        'typical_s':e['travel_window']['typical_s'],
                                        'max_s':e['travel_window']['max_s'],'soft':True}})
    all_cams = sorted(set(active) | set(xmap) | {k[0] for k in inv} | EXCLUDED)
    cameras, aliases = [], set()
    for cam in all_cams:
        scope = EXCLUDED_REASON if cam in EXCLUDED else 'in_scope' if cam in active else 'unmapped_or_off_operator_graph'
        sid, node, v = active.get(cam, (None, {}, {}))
        record = xmap.get(cam, {})
        choices = []
        for name in (v.get('survey_camera_id') or record.get('survey_camera') or '').split('|'):
            if name in points:
                choices.append(name)
        explicit = [(raw, id_, label) for raw,id_,label in kml_aliases[cam] if 'site NVRs:' not in label]
        if explicit:
            choices = list(dict.fromkeys(id_ for _,id_,_ in explicit))
        position = None
        if len(choices)==1:
            ident = choices[0]
            position = {'survey_camera_id':ident, **points[ident], 'view_cone_lonlat':cones.get(ident)}
        for value, src, kind in (
            (cam, 'canonical exports', 'canonical'), (record.get('nvr_channel'), str(M/'nvr_channel_map.csv'), 'channel_id'),
            (record.get('name_on_camera'), str(M/'nvr_channel_map.csv'), 'camera_label'),
            (v.get('channel'), str(V2), 'channel_id'), (v.get('name'), str(V2), 'camera_label')):
            if value:
                aliases.add((cam,value,kind,src))
        for raw, ident, label in kml_aliases[cam]:
            aliases.add((cam,raw,'channel_id',str(KML)))
            aliases.add((cam,label,'kml_label',str(KML)))
        cfgs = [c for c in (S/'configs').glob('*.json') if normalize(c.stem)==cam]
        conf = read(cfgs[0]) if len(cfgs)==1 else {}
        calibration={'status':conf.get('calibration_status','unverified'),'path':str(cfgs[0]) if len(cfgs)==1 else None}
        app_calibration=OUT/'cases/S51_calibration/camera.json'
        if cam=='C4-D03' and app_calibration.exists():
            calibration={'status':read(app_calibration)['status'],'path':str(app_calibration)}
        clips = []
        for k,c in inv.items():
            if k[0]!=cam:
                continue
            meta = c['meta']
            dims = meta['video']['shape']
            # Container class was audited for each recorder in the context pack.
            container = 'mpeg_ps_imkh' if cam.split('-')[0] in {'A2','B4','C1','C2','C3','C4'} else 'mp4'
            clips.append({'clip_stem':k[1], 'source':c['source'],'canonical_output':c['canonical_output'],
                          'filename_start':c['start'].isoformat(),
                          'end_filename_plus_last_pts':(c['start']+timedelta(seconds=meta['last_decoded_elapsed_s'])).isoformat(),
                          'duration_header_s':c['duration'],'last_elapsed_s':meta['last_decoded_elapsed_s'],
                          'codec':meta['video']['codec'],'container':container,'width':dims[2],'height':dims[1],
                          'nominal_fps':meta['video']['nominal_fps'],'shape_changes':meta['resolution_changes']})
        cameras.append({'camera':cam,'nvr':cam.split('-')[0],'site_id':sid or record.get('site_id') or None,
                        'scope':scope,'survey_mapping_confidence':v.get('confidence') or record.get('confidence'),
                        'anpr':v.get('anpr') or record.get('anpr'),'corridor_tier':node.get('corridor_tier'),
                        'kml_position':position,'kml_candidate_ids':choices,
                        'calibration':calibration,
                        'clips':sorted(clips,key=lambda a:a['filename_start'])})
    alias_inputs = [CAP/'Capture Index.csv', S/'data/nvr_mapping.csv']
    for path, field in ((alias_inputs[0],'Camera'),(alias_inputs[1],'NVR Channel')):
        for r in rows(path):
            raw = r.get(field)
            if raw:
                aliases.add((normalize(raw),raw,'channel_id',str(path)))
    output_graph = {'nodes':nodes,'edges':edges,'excluded':{'sites':[original_nodes['S00']],
                    'edges':[e for e in g['edges'] if 'S00' in (e['from'],e['to'])],
                    'channels':sorted(EXCLUDED),'reason':EXCLUDED_REASON},
                    'counts':{'sites':len(nodes),'edges':len(edges),'channels':len(active),
                              'gates':sum(n['is_gate'] for n in nodes)},'map_conflicts':[
                       {'camera':cam,'survey_site':xmap.get(cam,{}).get('site_id') or None,'v2_site':site,
                        'reason':'operator v2 assignment; survey crosswalk differs'}
                       for cam,(site,_,_) in sorted(active.items()) if (xmap.get(cam,{}).get('site_id') or None)!=site]}
    save(OUT/'graph.json',output_graph)
    save(OUT/'cameras.json',cameras)
    with (OUT/'aliases.csv').open('w',newline='',encoding='utf-8') as stream:
        w = csv.writer(stream)
        w.writerow(['camera','alias','kind','source'])
        w.writerows(sorted(aliases))
    table = pl.read_parquet(ALL/'tracks.parquet',columns=['embedding_row','camera'])
    out = table.filter(pl.col('camera').is_in(sorted(EXCLUDED)))
    save(OUT/'index_scope.json',{'index':str(ALL/'tracks.parquet'),'embedding_file':str(ALL/'embeddings.npy'),
         'total_rows':table.height,'excluded_rows':sorted(out['embedding_row'].to_list()),
         'excluded_by_camera':dict(out.group_by('camera').len().iter_rows()),'excluded_reason':EXCLUDED_REASON,
         'in_scope_rows':table.height-out.height})
    plan = make_demo_plan(inv)
    save(OUT/'demo_clip_plan.json',plan)
    map_sources = [V2,KML,M/'nvr_channel_map.csv',M/'topology_edges.csv',M/'site_distance_matrix.csv']
    provenance(['graph.json'], ['nodes/edges/excluded/counts/map_conflicts'], map_sources, __file__)
    provenance(['aliases.csv'], ['camera:s,alias:s,kind:s,source:s'],[*map_sources,*alias_inputs,BATCH],__file__)
    provenance(['cameras.json'], ['camera metadata, site, KML, calibration, clips by filename+PTS'],
               [*map_sources,BATCH,PACK,*[c['summary_path'] for c in inv.values()],*(S/'configs').glob('*.json'),
                *[r['calibration']['path'] for r in cameras if r['calibration']['path']]],__file__)
    provenance(['index_scope.json'], ['embedding-row exclusion mask'],[ALL/'tracks.parquet',ALL/'Index_Manifest.json'],__file__)
    provenance(['demo_clip_plan.json'], ['clip keys, flags, duration, estimated size and frames'],
               [BATCH,DEMO,PACK,CAP/'Capture Index.csv',*[c['summary_path'] for c in inv.values()],
                *[z['clock_source'] for z in capture_rows(inv)]],__file__)
    print(output_graph['counts'], 'index', table.height-out.height,
          {k:v for k,v in plan.items() if k not in ('clips','excluded_history')},flush=True)


if __name__=='__main__':
    main()
