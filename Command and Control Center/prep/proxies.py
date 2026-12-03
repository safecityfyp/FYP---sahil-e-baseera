"""Encode selected clips with passthrough PTS and check each decoded frame."""
import argparse
import itertools
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

import av
import numpy as np
from PIL import Image, ImageOps
from common import *

LOCAL_FFMPEG=Path(r'C:\Users\User\AppData\Local\Packages\Claude_pzs8sxrjxfjjc\LocalCache\Roaming\OmniVoice\media_tools\shims\ffmpeg.exe')


def faststart(path):
    with Path(path).open('rb') as file:
        while header:=file.read(8):
            size,kind=struct.unpack('>I4s',header)
            header_size=8
            if kind==b'moov':
                return True
            if kind==b'mdat' or size==0:
                return False
            if size==1:
                size=struct.unpack('>Q',file.read(8))[0]
                header_size=16
            if size<header_size:
                return False
            file.seek(size-header_size,1)
    return False


def pts_frames(path):
    with av.open(str(path)) as cont:
        s=cont.streams.video[0]
        s.thread_type='SLICE'
        s.codec_context.thread_count=2
        origin=None
        for frame in cont.decode(s):
            if frame.pts is None:
                raise ValueError(f'Missing decoded PTS in {path}')
            if origin is None:
                origin=frame.pts
            yield float((frame.pts-origin)*frame.time_base),frame


def verify_frames(src,dst,last_s,qa):
    maximum=0
    frames=0
    mark_i=0
    marks=(0,last_s/2,max(last_s-1,last_s/2))
    comparisons=[]
    sheet=Image.new('RGB',(800,225*3))
    for a,b in itertools.zip_longest(pts_frames(src),pts_frames(dst)):
        if a is None or b is None:
            raise ValueError('Decoded frame counts differ')
        maximum=max(maximum,abs(a[0]-b[0]))
        if mark_i<3 and a[0]>=marks[mark_i]:
            src_img=ImageOps.pad(a[1].to_image(),(400,225),color=(0,0,0))
            proxy_img=b[1].to_image().resize((400,225))
            diff=np.asarray(src_img,dtype=np.float32)-np.asarray(proxy_img,dtype=np.float32)
            mae=float(np.abs(diff).mean())
            comparisons.append({'frame_index':frames,'elapsed_s':a[0],'rgb_mae':mae})
            sheet.paste(src_img,(0,mark_i*225))
            sheet.paste(proxy_img,(400,mark_i*225))
            mark_i+=1
        frames+=1
    if maximum>=0.001 or len(comparisons)!=3:
        raise ValueError(f'PTS check failed, max {maximum}s, comparisons {len(comparisons)}')
    sheet.save(qa,quality=87)
    return frames,maximum,comparisons


def range_frames(path, start, stop):
    with av.open(str(path)) as container:
        stream=container.streams.video[0]
        stream.thread_type='SLICE'
        stream.codec_context.thread_count=2
        first=next(container.decode(stream))
        origin=first.pts
        for padding in (3,15,90,240):
            if start>0.001:
                container.seek(origin+int(max(0,start-padding)/stream.time_base),stream=stream)
            data=[]
            closest=None
            middle=(start+stop)/2
            reached=False
            decoded=container.decode(stream)
            for frame in itertools.chain((first,),decoded) if start<=.001 else decoded:
                if frame.pts is None:
                    raise ValueError(f'Missing frame PTS in {path}')
                pts=float((frame.pts-origin)*frame.time_base)
                if pts<start:
                    reached=True
                if pts>=stop:
                    break
                if pts>=start:
                    data.append(pts)
                    if closest is None or abs(pts-middle)<abs(closest[0]-middle):
                        closest=(pts,frame)
            if reached or start<=0.001:
                return data,closest
        raise ValueError(f'Seek did not establish the start of {path} window {start}..{stop}')


def verify_windows(src,dst,last_s,windows,expected_frames,qa):
    """Read the output frame count and check decoded PTS at the requested windows."""
    with av.open(str(dst)) as container:
        stream=container.streams.video[0]
        frames=stream.frames
        first=next(container.decode(stream))
        if first.pts is None or abs(float(first.pts*first.time_base))>=0.001:
            raise ValueError(f'Proxy first decoded PTS not zero: {first.pts}')
    if frames!=expected_frames:
        raise ValueError(f'Frame count {frames} != canonical full-decode count {expected_frames}')
    start=max(0,last_s-60)
    mid=max(0,last_s/2-30)
    slices=[(0,min(60,last_s+.01),'start'),(mid,min(mid+60,last_s+.01),'middle'),
            (start,last_s+.01,'end'),*windows]
    measurements=[]
    comparisons=[]
    sheet=Image.new('RGB',(800,225*3))
    for slot,(left,right,label) in enumerate(slices):
        # A sub-ms tie at the boundary should not include a frame in only one list.
        lo=left-.002 if left>0 else 0
        hi=right+.002
        source,source_image=range_frames(src,lo,hi)
        proxy,proxy_image=range_frames(dst,lo,hi)
        if len(source)!=len(proxy):
            raise ValueError(f'{label} frame count {len(source)} != {len(proxy)}')
        diff=max((abs(a-b) for a,b in zip(source,proxy,strict=True)),default=0.)
        if diff>=.001:
            raise ValueError(f'{label}: max PTS delta {diff}s')
        measurements.append({'label':label,'start_s':left,'end_s':right,'checked_frames':len(source),'max_pts_delta_s':diff})
        if slot<3:
            if not source:
                raise ValueError(f'{label}: no decoded frames available for visual comparison')
            a,b=source_image,proxy_image
            src_img=ImageOps.pad(a[1].to_image(),(400,225),color=(0,0,0))
            dst_img=b[1].to_image().resize((400,225))
            mae=float(np.abs(np.asarray(src_img,dtype=np.float32)-np.asarray(dst_img,dtype=np.float32)).mean())
            comparisons.append({'elapsed_s':a[0],'rgb_mae':mae})
            sheet.paste(src_img,(0,slot*225)); sheet.paste(dst_img,(400,slot*225))
    sheet.save(qa,quality=87)
    return frames,max(x['max_pts_delta_s'] for x in measurements),comparisons,measurements


def run(item, ffmpeg, encoder, timeout, full_check, sighting_windows, canonical):
    name=f'{item["camera"]}__{item["clip_stem"]}.mp4'
    output=OUT/'proxies'/name
    output.parent.mkdir(parents=True,exist_ok=True)
    temp=output.with_suffix('.part.mp4')
    preview=output.with_name(output.stem+'_qa.jpg')
    src=Path(item['source'])
    t0=time.perf_counter()
    video_filter="setpts=PTS-STARTPTS,scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1"
    command=[str(ffmpeg),'-hide_banner','-loglevel','error','-nostdin','-y','-copyts','-i',str(src),
             '-map','0:v:0','-an','-vf',video_filter,'-fps_mode','passthrough',
             '-c:v',encoder,'-pix_fmt','yuv420p','-color_range','tv','-enc_time_base','1:90000',
             '-video_track_timescale','90000','-bf','0','-force_key_frames','expr:gte(t,n_forced*1)',
             '-b:v','3M','-movflags','+faststart',str(temp)]
    if encoder=='h264_nvenc':
        command[-1:-1]=['-gpu','0','-preset','p4']
    else:
        command[-1:-1]=['-preset','veryfast','-threads','4']
    subprocess.run(command,check=True,timeout=timeout)
    encode_s=time.perf_counter()-t0
    print('encoded',name,'in',round(encode_s,1),'s; checking',('all PTS' if full_check else 'sample windows'),flush=True)
    last=canonical['last_decoded_elapsed_s']
    if full_check:
        frame_count,error,comparisons=verify_frames(src,temp,last,preview)
        windows=[]
    else:
        frame_count,error,comparisons,windows=verify_windows(src,temp,last,sighting_windows,canonical['decoded_frames'],preview)
    if frame_count!=canonical['decoded_frames']:
        raise ValueError('Frame count differs from canonical full-decode manifest')
    if not faststart(temp):
        raise ValueError('Expected MP4 moov atom before mdat')
    with av.open(str(temp)) as container:
        stream=container.streams.video[0]
        first=next(container.decode(stream))
        if first.pts is None or abs(float(first.pts*first.time_base))>=.001:
            raise ValueError('Output start PTS is not zero')
        if (first.width,first.height,first.format.name)!=(1280,720,'yuv420p'):
            raise ValueError('Incompatible output profile')
    temp.replace(output)
    return {'camera':item['camera'],'clip_stem':item['clip_stem'],'source':str(src),'proxy':str(output),
            'source_sha256':digest(src),'proxy_sha256':digest(output),'codec':'h264','encoder':encoder,
            'width':1280,'height':720,'pixel_format':'yuv420p','decoded_frame_count':frame_count,'max_pts_delta_s':error,
            'source_time_zero':'first decoded PTS','encode_s':encode_s,'wall_s':time.perf_counter()-t0,
            'pts_check':'all_frames' if full_check else 'three_60s_windows_and_sightings',
            'comparison_frames':comparisons,'qa_image':str(preview),'input_args':command[1:-1],
            'checked_windows':windows,'ffmpeg':str(ffmpeg)}


def priority(item):
    k=(item['camera'],item['clip_stem'])
    reason=item['reasons']
    if k==('C4-D03','D03_20261009164552'):
        return 0,k
    if any('2x2 wall' in x for x in reason):
        return 1,k
    if 'historical reviewed Cultus' in reason:
        return 2,k
    return 3,k


def source_type(clip):
    with Path(clip['source']).open('rb') as source:
        container='mpeg_ps_imkh' if source.read(4)==b'IMKH' else 'mp4'
    return f'{container}:{clip["meta"]["video"]["codec"]}'


def sightings():
    from collections import defaultdict
    windows=defaultdict(list)
    for record in read(DEMO)[0]['segments']:
        windows[key(record)[:2]].append((max(0,record['first_s']-1),record['last_s']+1,'reviewed Cultus'))
    for record in read(OUT/'cultus_proposals.json'):
        k=record['camera'],record['clip_stem']
        t=record['source_frame_pts']
        a,b=t-3,t+3
        matched=next((k for k in record['candidates'] if k['track_id']==record['proposed_track_id']),None)
        if matched:
            a,b=min(a,matched['first_s']-1),max(b,matched['last_s']+1)
        windows[k].append((max(0,a),b,'proposed Cultus'))
    return windows


def main():
    cli=argparse.ArgumentParser()
    choose=cli.add_mutually_exclusive_group()
    choose.add_argument('--c4-pilot',action='store_true')
    choose.add_argument('--approved-all',action='store_true')
    cli.add_argument('--timeout',type=int,default=1200)
    opts=cli.parse_args()
    plan=read(OUT/'demo_clip_plan.json')
    result_path=OUT/'proxies.json'
    state=read(result_path) if result_path.exists() else {'planned':plan['clip_count'],'completed':[],
           'failures':[],'expected_profile':'1280x720 H.264 yuv420p source PTS, 1 s keyframes, faststart'}
    if opts.c4_pilot or opts.approved_all:
        ffmpeg=shutil.which('ffmpeg') or LOCAL_FFMPEG
        if not Path(ffmpeg).exists():
            raise FileNotFoundError(ffmpeg)
        completed={(r['camera'],r['clip_stem']) for r in state['completed']}
        types={r['source_type'] for r in state['completed'] if r['pts_check']=='all_frames'}
        inventory=clip_inventory()
        windows=sightings()
        for item in sorted(plan['clips'],key=priority):
            k=item['camera'],item['clip_stem']
            if k in completed or (opts.c4_pilot and k!=('C4-D03','D03_20261009164552')):
                continue
            typ=source_type(inventory[k])
            try:
                r=run(item,ffmpeg,'h264_nvenc',opts.timeout,typ not in types,windows[k],inventory[k]['meta'])
            except (subprocess.CalledProcessError,ValueError,subprocess.TimeoutExpired) as exc:
                state['failures'].append({'camera':k[0],'clip_stem':k[1],'error':str(exc)})
                state['pending']=state['planned']-len(state['completed'])
                save(result_path,state)
                raise
            r['source_type']=typ
            types.add(typ)
            state['completed'].append(r)
            state['pending']=state['planned']-len(state['completed'])
            save(result_path,state)
            print('PROXY',len(state['completed']),'/',state['planned'],k,r['pts_check'],r['max_pts_delta_s'],flush=True)
    state['pending']=state['planned']-len(state['completed'])
    save(result_path,state)
    sources=[OUT/'demo_clip_plan.json',OUT/'cultus_proposals.json',DEMO,BATCH]
    for r in state['completed']:
        sources.extend([r['source'],r['ffmpeg']])
    outputs=['proxies.json']
    for r in state['completed']:
        outputs.extend([Path(r['proxy']).relative_to(OUT).as_posix(),Path(r['qa_image']).relative_to(OUT).as_posix()])
    provenance(outputs,['proxy records and PTS QA']+['H.264 MP4' if f.endswith('.mp4') else 'JPEG source/proxy comparison'
                               for f in outputs[1:]],sources,__file__)
    print('proxies',len(state['completed']),state['pending'])
    if opts.approved_all and state['pending']==0:
        subprocess.run([sys.executable,'-u',str(PREP/'write_readme.py')],check=True)
        subprocess.run([sys.executable,'-u',str(PREP/'verify.py'),'--fast'],check=True)


if __name__=='__main__':
    main()
