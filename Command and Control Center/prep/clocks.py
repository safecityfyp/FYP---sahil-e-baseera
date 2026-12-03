"""Track two independent clock corrections and their evidence."""
import importlib.util
import math
from datetime import timedelta
from common import *

REF = P/'Experiments/ABC_Manual_Review_20261201/Reference_Clocks.json'
CHECK = P/'Experiments/Hard_Query_Gallery_20261201/Clock_Checks.json'
ALIGN = P/'Handoff/A1_A4_Cross_Camera_Review/Cultus_alignment.json'
SPEED = S/'results/summary.json'


def gps_points():
    source = S/'tools/xlsx_read.py'
    spec=importlib.util.spec_from_file_location('read_gps_xlsx',source)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    h,*values = module.read(str(GPS))['Sheet1']
    assert h[:6]==['#','Time (PKT)','Latitude','Longitude','Speed (km/h)','Cumulative distance (m)']
    out=[]
    for _,t,lat,lon,speed,dist in values:
        date=datetime(1899,12,30)+timedelta(seconds=round(float(t)*86400,3))
        out.append((date,float(lat),float(lon),float(speed),float(dist)))
    return out


def offset_xy(lat,lon,lat0,lon0):
    return (math.radians(lon-lon0)*6371008.8*math.cos(math.radians(lat0)),
            math.radians(lat-lat0)*6371008.8)


def closest_gps(gps,pin,when,window=60):
    best=None
    lat0,lon0=pin['lat'],pin['lon']
    near=[row for row in gps if abs((row[0]-when).total_seconds())<=window]
    for a,b in zip(near,near[1:]):
        span=(b[0]-a[0]).total_seconds()
        if not 0<span<=1.5:
            continue
        x,y=offset_xy(a[1],a[2],lat0,lon0)
        u,v=offset_xy(b[1],b[2],lat0,lon0)
        dx,dy=u-x,v-y
        norm=dx*dx+dy*dy
        f=max(0,min(1,-(x*dx+y*dy)/norm)) if norm else 0
        distance=math.hypot(x+f*dx,y+f*dy)
        candidate=(distance,a[0]+timedelta(seconds=f*span),a[3]+f*(b[3]-a[3]),span)
        if best is None or candidate<best:
            best=candidate
    if best is None:
        return None
    distance,t,speed,span=best
    return {'gps_closest_time':t.isoformat(timespec='milliseconds'),'position_mismatch_m':distance,
            'gps_speed_kmh':speed,'position_uncertainty_s':distance/(speed/3.6) if speed>0 else None,
            'gps_interval_s':span,'search_window_s':window,
            'gps_minus_overlay_s':(t-when).total_seconds()}


def main():
    inv=clip_inventory()
    cameras={x['camera']:x for x in read(OUT/'cameras.json')}
    path_sources=[BATCH,REF,CHECK,ALIGN,GPS,PACK,SPEED,DEMO,S/'tools/xlsx_read.py',
                  OUT/'cameras.json',CAP/'Capture Index.csv']
    overlay={k:[] for k in inv}
    def add(cam,source,pts,raw_clock,where,method,independent=True):
        k=(normalize(cam),Path(source).stem)
        if k not in inv:
            return
        base=inv[k]['start']
        if len(raw_clock)==8:
            raw_clock=f'{base.date()}T{raw_clock}'
        t=datetime.fromisoformat(raw_clock)
        overlay[k].append({'source':str(where),'method':method,'overlay':t.isoformat(),
                    'elapsed_s':pts,'overlay_minus_filename_s':round((t-base).total_seconds()-pts,6),
                    'observed_overlay':independent,'overlay_reading_resolution_s':1 if independent else None})
    links={normalize(x['Camera']):x for x in rows(CAP/'Capture Index.csv')}
    for f in (REF,CHECK):
        for row in read(f)['checks']:
            add(row['camera'],row['source'],row['aligned_elapsed_s'],row['overlay'],f,'reviewed screenshot alignment')
    for r in read(ALIGN):
        add(r['camera'],r['source'],r['aligned_elapsed'],r['overlay_time'],ALIGN,'reviewed Cultus screenshot alignment')
    for f in sorted(META_ROOT.glob('*/meta.json')):
        r=read(f)
        if r.get('status')!='ok':
            continue
        path_sources.append(f)
        cap=links.get(normalize(r['camera']),{})
        add(r['camera'],r['source'],r['capture_pts'],r['capture_osd'],f,'navspeed screenshot alignment',
            cap.get('Time basis')=='Visible camera clock')
    c4=inv['C4-D03','D03_20261009164552']
    add('C4-D03',c4['source'],1163.458,'17:05:15',PACK,'C4-D03 original screenshot alignment')
    clip_clocks=[]
    index={}
    for k,c in sorted(inv.items()):
        estimates=overlay[k]
        valid=[x for x in estimates if x['observed_overlay']]
        picked=valid[0] if valid else None
        spread=max((abs(x['overlay_minus_filename_s']-picked['overlay_minus_filename_s']) for x in valid),default=0)
        offset=picked['overlay_minus_filename_s'] if picked else None
        record={'camera':k[0],'clip_stem':k[1],'filename_start':c['start'].isoformat(),
                 'overlay_minus_filename_s':offset,'offset_evidence':estimates,'selected_evidence':picked,
                 'overlay_verified':bool(picked and spread<=1.0),
                 'estimated_clock_conflict_s':spread if picked else None}
        clip_clocks.append(record)
        index[k]=record
    gps=gps_points()
    speed={normalize(x['camera']):x for x in read(SPEED)}
    channels={cam:{'camera':cam,'gps_minus_overlay_s':None,'verified':False,'gps_anchors':[],
                   'navspeed_best_shift':None} for cam in cameras}
    speed_meta={normalize(read(f)['camera']):f for f in META_ROOT.glob('*/meta.json')
                if read(f).get('status')=='ok'}
    case_meta=OUT/'cases/S51_calibration/meta.json'
    if case_meta.exists() and read(case_meta).get('status')=='ok':
        speed_meta['C4-D03']=case_meta
    for cam,r in speed.items():
        if cam in channels and r.get('align_shift_s') is not None:
            channels[cam]['navspeed_best_shift']={'source':str(SPEED),'sheet_gps_minus_overlay_s':r.get('offset_s'),
                'best_shift_from_sheet_s':r['align_shift_s'],'mae_fixed':r['mae_fixed'],'mae_aligned':r['mae_aligned']}
    # Closest usable camera observation is derived from a calibrated projection where available.
    # With no calibrated camera point, keep the record and its failure reason explicit.
    import sys
    sys.path.insert(0,str(S/'navspeed'))
    from geometry import Camera
    from calib import undistort_boxes
    import numpy as np
    path_sources.extend([S/'navspeed/geometry.py',S/'navspeed/calib.py'])
    def box_iou(a,b):
        intersect=np.maximum(0,np.minimum(a[2:],b[2:])-np.maximum(a[:2],b[:2])).prod()
        return float(intersect/max(1,np.prod(a[2:]-a[:2])+np.prod(b[2:]-b[:2])-intersect))

    id_path=OUT/'identities.json'
    members={key(k) for k in next(g for g in read(id_path)['groups'] if g['identity_id']=='M00')['members']}
    path_sources.append(id_path)
    track_rows={}
    for cam,stem,id_ in sorted(members):
        clip=inv[cam,stem]
        manifest=Path(clip['canonical_output'])/'Data/tracks.csv'
        if manifest not in track_rows:
            track_rows[manifest]={int(t['track_id']):t for t in rows(manifest)}
            path_sources.append(manifest)
        track_row=track_rows[manifest][id_]
        first,last=float(track_row['first_s']),float(track_row['last_s'])
        clock=index[cam,stem]
        model=cameras[cam]['calibration']
        pin=cameras[cam]['kml_position']
        status='unverified'
        closest=None
        if model['path'] and pin:
            config=read(Path(model['path']))
            actual=config.get('camera_model') or config.get('params')
            path_sources.append(model['path'])
            cropfile=Path(clip['canonical_output'])/'Data/crops.csv'
            path_sources.append(cropfile)
            cr=[r for r in rows(cropfile) if int(r['track_id'])==id_]
            if actual and cr:
                camera=Camera(**{k:v for k,v in actual.items() if k!='hfov_deg'})
                bounds=np.array([[float(r[k]) for k in ('x1','y1','x2','y2')] for r in cr])
                pts=np.asarray([float(x['elapsed_s']) for x in cr])
                frames=np.asarray([int(x['frame_index']) for x in cr])
                origin='minimum projected distance among retained crops'
                match_iou=None
                native_file=speed_meta.get(cam)
                if native_file and Path(read(native_file)['source']).stem==stem:
                    base=native_file.parent
                    npz=base/'tracks.npz'
                    payload=np.load(npz)['tracks']
                    path_sources.extend([native_file,npz])
                    candidates=payload[(payload[:,1]>=first-.1)&(payload[:,1]<=last+.1)&(payload[:,8]==2)]
                    tracks=[]
                    for tid in sorted(set(candidates[:,6])):
                        track=candidates[candidates[:,6]==tid]
                        scores=[]
                        for t,box in zip(pts,bounds,strict=True):
                            near=int(np.argmin(abs(track[:,1]-t)))
                            if abs(track[near,1]-t)<=.09:
                                scores.append(box_iou(track[near,2:6],box))
                        if len(scores)>=2 and min(scores)>=.5:
                            tracks.append((float(np.mean(scores)),len(scores),tid))
                    tracks.sort(reverse=True)
                    if tracks and tracks[0][0]>=.75 and (len(tracks)==1 or tracks[0][0]-tracks[1][0]>=.08):
                        match_iou,_,tid=tracks[0]
                        track=candidates[candidates[:,6]==tid]
                        bounds=track[:,2:6]
                        pts=track[:,1]
                        frames=track[:,0].astype(int)
                        origin='minimum projected ground distance in matched navspeed track'
                b=undistort_boxes(camera,bounds)
                xy=camera.ground(np.stack([(b[:,0]+b[:,2])/2,b[:,3]],axis=1))
                distance=np.linalg.norm(xy,axis=1)
                m=np.isfinite(distance)&(bounds[:,0]>1)&(bounds[:,2]<camera.width-1)&(bounds[:,3]<camera.height-1)
                if m.any():
                    j=int(np.argmin(np.where(m,distance,np.inf)))
                    confirmed=bool(match_iou is not None and 0<j<len(pts)-1 and m[j-1] and m[j+1])
                    closest={'elapsed_s':float(pts[j]),'frame_index':int(frames[j]),
                             'frame_basis':'navspeed window frame' if match_iou is not None else 'source decoded frame',
                             'ground_distance_m':float(distance[j]),'method':origin,
                             'matched_track_mean_iou':match_iou,'interior_minimum':confirmed}
        anchor={'track':[cam,stem,id_],'position':pin,'closest_video_observation':closest,
                'gps':None,'verified':False,'status':status}
        if closest and clock['overlay_verified']:
            t=clip['start']+timedelta(seconds=closest['elapsed_s']+clock['overlay_minus_filename_s'])
            anchor['overlay_at_closest_frame']=t.isoformat(timespec='milliseconds')
            anchor['gps']=closest_gps(gps,pin,t)
            trial=anchor['gps'] or {}
            uncertainty=trial.get('position_uncertainty_s')
            calibrated=model['status']=='ok'
            # Integer overlay adds 0.5 s of readout uncertainty to the distance estimate.
            total_uncertainty=uncertainty+.5 if uncertainty is not None else None
            anchor['estimated_total_uncertainty_s']=total_uncertainty
            anchor['verified']=bool(closest['interior_minimum'] and calibrated and
                                    total_uncertainty is not None and total_uncertainty<=1.5 and cam not in EXCLUDED)
            anchor['status']='verified' if anchor['verified'] else 'unverified: closest frame or uncertainty criterion not met'
        elif not pin:
            anchor['status']='unverified: exact KML camera point is ambiguous or absent'
        elif not closest:
            anchor['status']='unverified: calibrated untruncated closest-point box unavailable'
        else:
            anchor['status']='unverified: no independently aligned clip overlay'
        channels[cam]['gps_anchors'].append(anchor)
        if anchor['verified']:
            channels[cam]['gps_minus_overlay_s']=anchor['gps']['gps_minus_overlay_s']
            channels[cam]['verified']=True
    cam='C4-D03'
    pin=cameras[cam]['kml_position']
    dt=datetime(2026,10,9,17,5,15)
    gps_probe=closest_gps(gps,pin,dt,35) if pin else None
    c4_confirmed=(cam,'D03_20261009164552',714) in members
    channels[cam]['gps_anchors'].append({'track':[cam,'D03_20261009164552',714],
        'position':pin,'closest_video_observation':None,'gps':gps_probe,
        'overlay_reference':dt.isoformat(),'verified':False,
        'identity_verified':c4_confirmed,
        'status':'unverified timing: GPS compared to screenshot overlay; closest video frame not independently calibrated'})
    save(OUT/'clocks.json',{'clips':clip_clocks,'channels':list(channels.values()),
                           'gps_verification_rule':'independent closest-approach anchor with <=1.5s uncertainty',
                           'time_basis':'Asia/Karachi naive ISO timestamp, positive offsets are added'})
    provenance(['clocks.json'],['clip overlay anchors and channel GPS alignment evidence'],path_sources,__file__)
    print(len(clip_clocks),'clips',sum(x['overlay_verified'] for x in clip_clocks),'overlay anchors',gps_probe)


if __name__=='__main__':
    main()
