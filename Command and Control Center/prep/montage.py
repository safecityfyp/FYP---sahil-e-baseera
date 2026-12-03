"""Publish playlist metadata for reviewed identities, preserving time uncertainty."""
from datetime import timedelta
import re

import numpy as np
import polars as pl
from common import *


def main():
    clocks=read(OUT/'clocks.json')
    identities=read(OUT/'identities.json')
    graph=read(OUT/'graph.json')
    inv=clip_inventory()
    camera_rows={x['camera']:x for x in read(OUT/'cameras.json')}
    clipclock={(x['camera'],x['clip_stem']):x for x in clocks['clips']}
    channelclock={x['camera']:x for x in clocks['channels']}
    lookup_table=pl.read_parquet(ALL/'tracks.parquet',columns=['camera','clip_stem','track_id','embedding_row'])
    indexed={(r[0],r[1],r[2]):r[3] for r in lookup_table.iter_rows()}
    vec=np.load(ALL/'embeddings.npy',mmap_mode='r')
    matrix={r['']:r for r in rows(M/'site_distance_matrix.csv')}
    direct={tuple(sorted((e['from'],e['to']))):e for e in graph['edges']}
    deps=[OUT/'identities.json',OUT/'clocks.json',OUT/'graph.json',OUT/'cameras.json',BATCH,
          ALL/'tracks.parquet',ALL/'embeddings.npy',M/'site_distance_matrix.csv']
    produced=[]
    track_cache={}
    for group in identities['groups']:
        if group['status']!='verified':
            continue
        ident=group['identity_id']
        if not re.fullmatch(r'[\w-]+',ident):
            raise ValueError(ident)
        seed=key(group['seed'])
        segments=[]
        held=[]
        for member in group['members']:
            k=key(member)
            if k[0] in EXCLUDED:
                held.append({'track_key':k,'reason':EXCLUDED_REASON})
                continue
            c=inv.get(k[:2])
            if not c:
                held.append({'track_key':k,'reason':'canonical clip unavailable'})
                continue
            trackfile=Path(c['canonical_output'])/'Data/tracks.csv'
            if trackfile not in track_cache:
                track_cache[trackfile]={int(r['track_id']):r for r in rows(trackfile)}
                deps.extend([trackfile,c['summary_path']])
            track=track_cache[trackfile].get(k[2])
            if not track:
                held.append({'track_key':k,'reason':'canonical track unavailable'})
                continue
            first,last=float(track['first_s']),float(track['last_s'])
            first_dt=c['start']+timedelta(seconds=first)
            end_dt=c['start']+timedelta(seconds=last)
            aligned=clipclock[k[:2]]
            gps=channelclock[k[0]]
            verified=aligned['overlay_verified'] and gps['verified']
            correction=aligned['overlay_minus_filename_s'] if aligned['overlay_verified'] else 0
            if verified:
                correction+=gps['gps_minus_overlay_s']
            order_dt=first_dt+timedelta(seconds=correction)
            order_end=end_dt+timedelta(seconds=correction)
            proxy=OUT/'proxies'/f'{k[0]}__{k[1]}.mp4'
            item={'camera':k[0],'clip_stem':k[1],'track_id':k[2],
                  'in':max(0,first-1),'out':min(c['meta']['last_decoded_elapsed_s'],last+1),
                  'first_s':first,'last_s':last,'filename_plus_pts':first_dt.isoformat(),
                  'ordering_time':order_dt.isoformat(),'ordering_end':order_end.isoformat(),
                  'clock_basis':'verified_gps_clock' if verified else
                     'aligned_overlay' if aligned['overlay_verified'] else 'uncorrected_filename_plus_pts',
                  'clock_verified':verified,
                  'occura_cosine':float(vec[indexed[seed]]@vec[indexed[k]]) if seed in indexed and k in indexed else None,
                  'evidence_level':'reviewed_identity_track','site_id':camera_rows[k[0]]['site_id'],
                  'source':c['source'],'planned_proxy_relative':proxy.relative_to(OUT).as_posix()}
            segments.append(item)
        segments.sort(key=lambda r:(r['ordering_time'],r['camera'],r['clip_stem'],r['track_id']))
        transitions=[]
        for a,b in zip(segments,segments[1:]):
            same=a['site_id'] and a['site_id']==b['site_id']
            pair=tuple(sorted((a['site_id'],b['site_id']))) if a['site_id'] and b['site_id'] else None
            distance=None
            dist_basis='unverified'
            if same:
                distance,dist_basis=0.0,'same mapped site'
            elif pair and pair in direct and direct[pair]['distance_m'] is not None:
                edge=direct[pair]
                distance,dist_basis=edge['distance_m'],edge['distance_basis']
            elif pair and matrix.get(a['site_id'],{}).get(b['site_id']):
                distance,dist_basis=float(matrix[a['site_id']][b['site_id']]),'survey shortest road distance'
            verified=a['clock_verified'] and b['clock_verified']
            t=(datetime.fromisoformat(b['ordering_time'])-datetime.fromisoformat(a['ordering_end'])).total_seconds() if verified else None
            transitions.append({'from_track':[a[k] for k in ('camera','clip_stem','track_id')],
                                'to_track':[b[k] for k in ('camera','clip_stem','track_id')],
                                'delta_s':t,'delta_basis':'next first observation minus previous last observation' if verified else None,
                                'clock_verified':verified,'survey_distance_m':distance,'distance_basis':dist_basis,
                                'implied_avg_speed_kmh':3.6*distance/t if distance is not None and t is not None and t>0 else None})
        path=f'montage/{ident}.json'
        save(OUT/path,{'identity_id':ident,'name':group['name'],'seed':seed,'segments':segments,
                       'transitions':transitions,'held_or_excluded':held})
        produced.append(path)
    provenance(produced,['reviewed clips, source windows, cosine, and transition evidence']*len(produced),deps,__file__)
    print('montage playlists',len(produced))


if __name__=='__main__':
    main()
