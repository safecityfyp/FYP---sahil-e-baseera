"""Assemble a provisional S51 speed case, retaining native-frame and GPS evidence."""
from datetime import timedelta
import math
import sys

import numpy as np
from common import *
from clocks import gps_points, offset_xy

from cultus_review import frame_at

RUN=OUT/'cases/S51_calibration'
CASE=OUT/'cases/V-014'
K=('C4-D03','D03_20261009164552',714)


def iou(a,b):
    overlap=np.maximum(0,np.minimum(a[2:],b[2:])-np.maximum(a[:2],b[:2])).prod()
    return float(overlap/max(1,np.prod(a[2:]-a[:2])+np.prod(b[2:]-b[:2])-overlap))


def main():
    sys.path.insert(0,str(S/'navspeed'))
    from geometry import Camera
    from speed import track_positions
    from calib2 import height_from_widths, moving_tracks

    inv=clip_inventory()[K[:2]]
    src=Path(inv['source'])
    crops=Path(inv['canonical_output'])/'Data/crops.csv'
    cr=[x for x in rows(crops) if int(x['track_id'])==K[2]]
    config=read(RUN/'camera.json')
    native=read(RUN/'meta.json')
    tracks=np.load(RUN/'tracks.npz')['tracks']
    times=np.array([float(r['elapsed_s']) for r in cr])
    boxes=[np.array([float(r[k]) for k in ('x1','y1','x2','y2')]) for r in cr]
    near=tracks[(tracks[:,1]>=times.min()-.1)&(tracks[:,1]<=times.max()+.1)]
    options=[]
    for id_ in sorted(set(near[:,6].astype(int))):
        tr=near[near[:,6]==id_]
        scores=[]
        for t,box in zip(times,boxes,strict=True):
            ix=np.argmin(abs(tr[:,1]-t))
            if abs(tr[ix,1]-t)<=.051:
                scores.append(iou(tr[ix,2:6],box))
        if len(scores)>=3:
            options.append((float(np.mean(scores)),len(scores),id_))
    scores,n,id_=max(options)
    if scores<.65:
        raise ValueError(f'Cannot associate native-fps track to canonical 714: {options}')
    track=tracks[tracks[:,6]==id_]
    tr=track[np.argsort(track[:,1])]
    params={k:v for k,v in config['params'].items() if k!='hfov_deg'}
    cam=Camera(**params)
    estimate=track_positions(cam,tr,native['width'],native['height'])
    if estimate is None:
        raise ValueError('No projected S51 track')
    velocities=np.linalg.norm(estimate['vel'],axis=1)*3.6
    medium=float(np.median(velocities))
    base=Camera(**{**params,'h':1.0})
    groups=moving_tracks(tracks,native['width'],native['height'])
    _,n_width,relative=height_from_widths(base,groups,return_all=True)
    # Scale uncertainty comes from an unstable calibration, so show the actual alternative
    # unclamped fit as a diagnostic, never as a calibrated confidence interval.
    unclamped=config.get('raw_h')
    diagnostic=None
    if unclamped and unclamped!=cam.h:
        other=track_positions(Camera(**{**params,'h':unclamped}),tr,native['width'],native['height'])
        if other:
            diagnostic=float(np.median(np.linalg.norm(other['vel'],axis=1)*3.6))
    c4=next(r for r in read(OUT/'cameras.json') if r['camera']=='C4-D03')
    pin=c4['kml_position']
    trace=[]
    for t,lat,lon,kmh,cum in gps_points():
        if datetime(2026,10,9,17,5,0)<=t<=datetime(2026,10,9,17,5,35):
            trace.append({'time_pkt':t.isoformat(timespec='milliseconds'),'lat':lat,'lon':lon,'speed_kmh':kmh,
                          'distance_to_camera_m':math.hypot(*offset_xy(lat,lon,pin['lat'],pin['lon']))})
    clock=read(OUT/'clocks.json')
    clip_clock=next(r for r in clock['clips'] if (r['camera'],r['clip_stem'])==K[:2])
    channel_clock=next(r for r in clock['channels'] if r['camera']==K[0])
    CASE.mkdir(parents=True,exist_ok=True)
    # Hand-checked native plate regions located on exported crop references. Save pixels from original footage.
    plate_rows=[]
    crops_out=[]
    for index,rect in ((29087,(1150,563,1206,609)),(29107,(1802,782,1854,853))):
        r=next(r for r in cr if int(r['frame_index'])==index)
        pts,img=frame_at(src,float(r['elapsed_s']))
        if abs(pts-float(r['elapsed_s']))>.001:
            raise ValueError('Plate frame alignment exceeded 1 ms')
        path=CASE/f'plate_{index:07d}.png'
        img.crop(rect).save(path)
        crops_out.append(path.relative_to(OUT).as_posix())
        plate_rows.append({'path':str(path),'sha256':digest(path),'original_frame':index,'pts_s':pts,
                           'bbox_native_xyxy':list(rect),'plate_text':''})
    id_path=OUT/'identities.json'
    m00=next(x for x in read(id_path)['groups'] if x['identity_id']=='M00')
    record={'case_id':'V-014','site_id':'S51','site_camera':pin,'track_key':K,'status':'provisional',
            'identity_verified':K in set(map(key,m00['members'])),
            'source_mp4':str(src),'source_sha256':digest(src),'calibration_file':str(RUN/'camera.json'),
            'calibration_sha256':digest(RUN/'camera.json'),'calibration_status':config['status'],
            'source_native_fps':native['fps'],'native_tracker_id':id_,'native_track_match_mean_iou':scores,
            'canonical_same_frame_anchor_count':n,'native_window_frame_count':native['frames'],
            'track_start_pts_s':float(tr[0,1]),'track_end_pts_s':float(tr[-1,1]),
            'track_frame_basis':'original native PTS; navspeed array frame is local decode window index',
            'frames':[{'window_frame':int(f),'elapsed_s':float(t),'speed_kmh':float(v)}
                      for f,t,v in zip(estimate['frame'],estimate['t'],velocities,strict=True)],
            'video_speed':{'median_kmh':medium,'p10_kmh':float(np.quantile(velocities,.1)),
                           'p90_kmh':float(np.quantile(velocities,.9)),'unclamped_height_median_kmh':diagnostic,
                           'uncertainty_kmh':None,
                           'uncertainty_note':'No validated metric uncertainty. Geometry used a low-traffic prior and height was clamped; within-track spread and unclamped result are diagnostics.'},
            'gps_trace':trace,'clip_clock':clip_clock,'channel_clock':channel_clock,
            'rule':{'limit_kmh':45,'fine_strictly_above_kmh':50,'rule_source':'user-supplied case rule'},
            'violation_verified':False,'plate_text':'','plate_crops':plate_rows}
    save(OUT/'cases/V-014.json',record)
    sp=S/'results/summary.json'
    raw=read(sp)
    table=[{**r,'camera':normalize(r['camera']),'source_camera_alias':r['camera'],
            'scope':EXCLUDED_REASON if normalize(r['camera']) in EXCLUDED else 'retained'} for r in raw]
    save(OUT/'speed_validation.json',{'source':str(sp),'rows':table,
        'scored_count':sum(bool(r.get('reference_ok') and r.get('mae_fixed') is not None) for r in raw),
        'rows_with_mae_including_out_of_reference':sum(r.get('mae_fixed') is not None for r in raw),
        'description':'Original navspeed video vs GPS table; fixed MAE from sheet offsets, aligned MAE after best shift.'})
    modules=[S/'navspeed'/f for f in ['extract.py','geometry.py','speed.py','calib.py','calib2.py']]
    deps=[src,crops,GPS,OUT/'clocks.json',OUT/'cameras.json',id_path,PREP/'clocks.py',PREP/'cultus_review.py',
          P/'.ModelForRun/models/yolo26m.pt', PREP/'speed_pilot.py',CAP/'C4-D3_(17-05-15).jpg',
          P/'Experiments/A1_TrackTrack_Final_20261129/configs.json',*modules]
    cal=[f'cases/S51_calibration/{n}' for n in ['camera.json','meta.json','tracks.npz']]
    provenance(cal,['navspeed calibration report','native-frame metadata','native tracks/detections NPZ'],deps,PREP/'speed_pilot.py')
    provenance(['cases/V-014.json',*crops_out],['provisional violation case JSON','PNG native plate crop','PNG native plate crop'],
               [*deps,*[OUT/n for n in cal]],__file__)
    provenance(['speed_validation.json'],['source navspeed rows with scope and canonical camera'],
               [sp,S/'results/SPEED_REPORT.md'],__file__)
    print('native ID',id_,'mean IoU',scores,'sample FPS',native['fps'],
          'median km/h',medium,'unclamped',diagnostic, 'GPS rows',len(trace))


if __name__=='__main__':
    main()
