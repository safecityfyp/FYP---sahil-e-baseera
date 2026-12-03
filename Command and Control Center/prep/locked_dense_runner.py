"""Run the two verified A1 pipelines in separate, resumable passes on one GPU."""

import argparse
import csv
import hashlib
import json
import math
import os
import re
import struct
import subprocess
import sys
import threading
import time
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

HERE = Path('D:\\Oc16CCTV\\SafeCity-Vehicle-ReID\\Experiments\\A1_Full_Paired_20261129')
PROJECT = HERE.parents[1]
MODEL_ROOT = PROJECT/'.ModelForRun'
FOOTAGE = PROJECT.parent/'Footages'/'A1'
BASE_PACKAGE = MODEL_ROOT/'runtime'/'pilot_ultralytics_8_4_0'
TRACK_PACKAGE = MODEL_ROOT/'runtime'/'tracktrack_ultralytics_8_4_63'
FPS, BATCH, SIZE = 5,12,960
GPU_INDEX = 1
CONFIGS = ('yolo11m_botsort90','yolo26m_tracktrack_tuned')
CHECKS = ('NVR_ch2_main_20261009170000_20261009180000',
          'NVR_ch3_main_20261009170001_20261009180000')
CHECK_SECONDS = 90
POWER_FIELDS = ('timestamp','uuid','power.draw.average','power.draw.instant','temperature.gpu','utilization.gpu','memory.used')
PACKET = '@SAFE '
sys.path.insert(0,str(MODEL_ROOT))
from extract_vehicles import VEHICLES, export_tracks, match_riders, record_observations, select_gpu, timestamp_from_name


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    stage=path.with_suffix('.tmp')
    stage.write_text(json.dumps(value,indent=2)+'\n',encoding='utf-8')
    stage.replace(path)


def packet(value):
    print(PACKET+json.dumps(value,separators=(',',':')),flush=True)


def read_packet(child):
    while line:=child.stdout.readline():
        if line.startswith(PACKET):
            return json.loads(line[len(PACKET):])
        print(line.rstrip(),flush=True)
    raise RuntimeError(f'Worker exited without expected packet: {child.args}; exit={child.poll()}')


def send(child,value):
    child.stdin.write(json.dumps(value,separators=(',',':'))+'\n')
    child.stdin.flush()


@contextmanager
def worker(*args):
    proc=subprocess.Popen([sys.executable,'-u',str(HERE/'run.py'),*map(str,args)],stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE,text=True,encoding='utf-8',bufsize=1)
    try:
        yield proc
    finally:
        for f in (proc.stdin,proc.stdout):
            f.close()
        if proc.poll() is None:
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def decoder(source, limit, threads=8):
    from multiprocessing.shared_memory import SharedMemory
    import av
    import numpy as np

    with av.open(str(source)) as container:
        stream=container.streams.video[0]
        stream.thread_type='AUTO'
        stream.thread_count=threads
        duration=float(stream.duration*stream.time_base) if stream.duration is not None else None
        shape=(BATCH,stream.height,stream.width,3)
        rate=float(stream.average_rate) if stream.average_rate is not None else None
        packet(dict(shape=shape,stream_duration_s=duration,nominal_fps=rate,
                    declared_frames=stream.frames,codec=stream.codec_context.name,pyav=av.__version__))
        shared=SharedMemory(name=json.loads(sys.stdin.readline())['memory'])
        pixels=np.ndarray(shape,dtype=np.uint8,buffer=shared.buf)
        marks,origin,elapsed,next_sample,decoded=[],None,None,0.0,0
        try:
            for index,frame in enumerate(container.decode(stream)):
                if frame.pts is None:
                    raise RuntimeError(f'Missing source PTS at frame {index}')
                if origin is None:
                    origin=frame.pts
                current=float((frame.pts-origin)*stream.time_base)
                if limit is not None and current>=limit:
                    break
                elapsed=current
                decoded=index+1
                if current+1e-6<next_sample:
                    continue
                native_shape=(BATCH,frame.height,frame.width,3)
                if native_shape!=shape:
                    if marks:
                        packet(dict(marks=marks))
                        if not sys.stdin.readline():
                            return
                        marks.clear()
                    packet(dict(new_shape=native_shape,elapsed_s=current))
                    response=sys.stdin.readline()
                    if not response:
                        return
                    next_shared=SharedMemory(name=json.loads(response)['memory'])
                    del pixels
                    shared.close()
                    shared=next_shared
                    shape=native_shape
                    pixels=np.ndarray(shape,dtype=np.uint8,buffer=shared.buf)
                pixels[len(marks)]=frame.to_ndarray(format='bgr24')
                marks.append([index,current])
                next_sample=(math.floor((current+1e-6)*FPS)+1)/FPS
                if len(marks)==BATCH:
                    packet(dict(marks=marks))
                    if not sys.stdin.readline():
                        return
                    marks.clear()
            if marks:
                packet(dict(marks=marks))
                if not sys.stdin.readline():
                    return
            packet(dict(decoded_frames=decoded,last_decoded_elapsed_s=elapsed))
        finally:
            del pixels
            shared.close()


def tracker_worker(config):
    os.environ['CUDA_VISIBLE_DEVICES']=''
    for variable in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS'):
        os.environ[variable]='1'
    tracktrack=config==CONFIGS[1]
    package=TRACK_PACKAGE if tracktrack else BASE_PACKAGE
    sys.path.insert(0,str(package))
    import numpy as np
    from ultralytics import __version__
    from ultralytics.engine.results import Boxes

    if tracktrack:
        from ultralytics.trackers.track_tracker import TRACKTRACK
        from ultralytics.utils import YAML
        base=YAML.load(package/'ultralytics'/'cfg'/'trackers'/'tracktrack.yaml')
        tuned=load(HERE.parent/'A1_TrackTrack_Final_20261129'/'configs.json')['selected']['yolo26m']['config']
        settings=base | tuned
        tracker=TRACKTRACK(SimpleNamespace(**settings))
        tracker.reset()
    else:
        from ultralytics.trackers.bot_sort import BOTSORT
        settings=dict(track_high_thresh=.25,track_low_thresh=.10,new_track_thresh=.25,
                      track_buffer=90,match_thresh=.8,fuse_score=True,proximity_thresh=.5,appearance_thresh=.8,
                      with_reid=False,gmc_method='none',model='auto')
        tracker=BOTSORT(SimpleNamespace(**settings),frame_rate=FPS)
    if tracker.max_time_lost!=15 or __version__!=('8.4.63' if tracktrack else '8.4.0'):
        raise RuntimeError('Unexpected tracker runtime or buffer units')
    packet(dict(version=__version__,settings=settings,lost_updates=tracker.max_time_lost))
    prior_shape=None
    id_offset=0
    highest_id=0
    for line in sys.stdin:
        request=json.loads(line)
        if prior_shape is not None and prior_shape!=request['shape']:
            tracker.reset()
            id_offset=highest_id
        prior_shape=request['shape']
        traces=[]
        for rows in request['vehicles']:
            detections=Boxes(np.asarray(rows,dtype=np.float32).reshape(-1,6),request['shape'])
            tracked=tracker.update(detections).tolist()
            for row in tracked:
                row[4]+=id_offset
                highest_id=max(highest_id,int(row[4]))
            traces.append(tracked)
        packet(traces)


class Power:
    def __init__(self,uuid,destination):
        self.uuid=uuid
        self.destination=destination
        self.samples=[]
        self.ready=threading.Event()

    def read(self):
        with self.destination.open('w',encoding='utf-8',newline='') as file:
            csv_writer=csv.writer(file)
            csv_writer.writerow(('monotonic_s',*POWER_FIELDS))
            for line in self.proc.stdout:
                row=next(csv.reader([line],skipinitialspace=True))
                if len(row)!=len(POWER_FIELDS) or row[1]!=self.uuid:
                    continue
                try:
                    average=float(row[2])
                except ValueError:
                    continue
                now=time.perf_counter()
                csv_writer.writerow((f'{now:.6f}',*row))
                file.flush()
                self.samples.append((now,average))
                self.ready.set()

    def __enter__(self):
        self.proc=subprocess.Popen(['nvidia-smi','-i',self.uuid,'--query-gpu='+','.join(POWER_FIELDS),
                                    '--format=csv,noheader,nounits','-lms','500'],stdout=subprocess.PIPE,
                                   text=True,encoding='utf-8')
        self.thread=threading.Thread(target=self.read,daemon=True)
        self.thread.start()
        if not self.ready.wait(10):
            self.__exit__(None,None,None)
            raise RuntimeError('No valid GPU power telemetry')
        return self

    def __exit__(self,*_):
        self.proc.terminate()
        self.proc.wait(timeout=10)
        self.thread.join(timeout=10)
        self.proc.stdout.close()

    def energy(self,start,end,frames):
        samples=[(t,p) for t,p in self.samples if start<=t<=end]
        if len(samples)<2:
            return dict(samples=len(samples),coverage=0,estimated_board_j=None,estimated_board_j_per_1000_frames=None)
        interval=samples[-1][0]-samples[0][0]
        energy=sum((b-a)*(p+q)/2 for (a,p),(b,q) in zip(samples,samples[1:]))
        wall=end-start
        # Extend the end samples to cover the bounded gaps at the start and end.
        energy+=(samples[0][0]-start)*samples[0][1]+(end-samples[-1][0])*samples[-1][1]
        return dict(samples=len(samples),coverage=round(interval/wall,4),estimated_board_j=round(energy,2),
                    estimated_board_j_per_1000_frames=round(1000*energy/frames,2),
                    mean_board_w=round(energy/wall,2),max_sample_gap_s=round(max(b-a for (a,_),(b,_) in zip(samples,samples[1:])),3))


def array_boxes(rows):
    return SimpleNamespace(xyxy=rows[:,:4],conf=rows[:,4],cls=rows[:,5])


def clip(config, source, output, limit, camera=None, *, gpu_index=GPU_INDEX, allow_display_gpu=False,
         decoder_threads=8):
    from multiprocessing.shared_memory import SharedMemory

    pause=output.parent.parent/'pause_after_active.flag'
    if pause.is_file():
        print(f'Paused before starting | {source.name} | waiting for rollout handoff',flush=True)
        while pause.is_file():
            time.sleep(.4)
    prefetch=(output.parent.parent/'decode_prefetch.flag').is_file()
    gpu=select_gpu(gpu_index)
    if gpu['display_active']!='Disabled' and not allow_display_gpu:
        raise RuntimeError('Selected GPU currently drives the display')
    sys.path.insert(0,str(BASE_PACKAGE))
    import cv2
    import numpy as np
    import torch
    from ultralytics import YOLO, __version__

    if __version__!='8.4.0' or torch.cuda.device_count()!=1:
        raise RuntimeError('Could not isolate the pinned detector runtime and GPU')
    weight=MODEL_ROOT/'models'/f'{config.split("_")[0]}.pt'
    model=YOLO(str(weight))
    (output/'Data').mkdir(parents=True)
    if camera is None:
        camera=f'A1-CH{int(re.search(r"ch(\d+)_",source.name).group(1))}'
    args=SimpleNamespace(camera=camera,output=output,max_crops=8)
    from dense_sink import DenseSink
    dense = DenseSink(output/'Data')
    tracks={}
    frames=0
    timeline=hashlib.sha256()
    resolution_changes=[]
    detections_by_class=Counter()
    start_time=timestamp_from_name(source)
    decode_command=['decode',source,'--threads',decoder_threads]
    if limit is not None:
        decode_command.extend(('--limit',limit))
    with worker('tracker',config) as tracer, worker(*decode_command) as reader:
        tracking=read_packet(tracer)
        video=read_packet(reader)
        shape=video['shape']
        shared=SharedMemory(create=True,size=math.prod(shape))
        pixels=np.ndarray(shape,dtype=np.uint8,buffer=shared.buf)
        try:
            # Warm up the detector before starting the clip's energy interval.
            blank=np.zeros(shape[1:],dtype=np.uint8)
            model.predict([blank]*BATCH,device=0,half=True,imgsz=SIZE,conf=.10,classes=[0,*VEHICLES],
                          verbose=False,rect=False)
            torch.cuda.synchronize()
            with Power(gpu['uuid'],output/'Data'/'power.csv') as meter:
                start=time.perf_counter()
                send(reader,dict(memory=shared.name))
                next_progress=0
                while True:
                    package=read_packet(reader)
                    if 'new_shape' in package:
                        shape=package['new_shape']
                        replacement=SharedMemory(create=True,size=math.prod(shape))
                        del pixels
                        shared.close()
                        shared.unlink()
                        shared=replacement
                        pixels=np.ndarray(shape,dtype=np.uint8,buffer=shared.buf)
                        send(reader,dict(memory=shared.name))
                        resolution_changes.append(dict(elapsed_s=package['elapsed_s'],height=shape[1],width=shape[2]))
                        print(f'{camera} | {source.stem} | resolution changed to {shape[2]}x{shape[1]} at {package["elapsed_s"]:.2f}s',flush=True)
                        continue
                    marks=package.get('marks')
                    if marks is None:
                        break
                    batch=[pixels[i].copy() for i in range(len(marks))]
                    if prefetch:
                        send(reader,True)
                    predictions=model.predict(batch,device=0,half=True,imgsz=SIZE,conf=.10,classes=[0,*VEHICLES],
                                              verbose=False,rect=False)
                    raw=[result.boxes.data.cpu().numpy() for result in predictions]
                    vehicle_boxes=[result[result[:,5]!=0] for result in raw]
                    send(tracer,dict(shape=shape[1:3],vehicles=[rows.tolist() for rows in vehicle_boxes]))
                    observed=read_packet(tracer)
                    for mark, pixel, result, boxes, assigned in zip(marks,batch,raw,vehicle_boxes,observed,strict=True):
                        index,elapsed=mark
                        timeline.update(struct.pack('<Qd',index,elapsed))
                        dense.record(index,elapsed,shape,assigned,boxes)
                        vehicles=array_boxes(boxes)
                        people=array_boxes(result[result[:,5]==0])
                        detections_by_class.update(VEHICLES[int(v)] for v in vehicles.cls)
                        riders=match_riders(vehicles,people)
                        cars=vehicles.xyxy[(vehicles.cls==2)&(vehicles.conf>=.32)]
                        record_observations(cv2,pixel,tracks,assigned,vehicles.xyxy,riders,cars,args,index,elapsed,start_time)
                        frames+=1
                    if not prefetch:
                        send(reader,True)
                    if elapsed>=next_progress:
                        print(f'{camera} | {source.stem} | footage {elapsed:.1f}s | {frames} sampled | wall {time.perf_counter()-start:.1f}s',flush=True)
                        next_progress=elapsed+30
                dense.finish()
                crops,index=export_tracks(args,tracks)
                end=time.perf_counter()
                if not frames:
                    raise RuntimeError('No analyzed frames')
                power=meter.energy(start,end,frames)
        finally:
            del pixels
            shared.close()
            shared.unlink()
    with weight.open('rb') as handle:
        model_sha256=hashlib.file_digest(handle,'sha256').hexdigest()
    summary=dict(status='complete',config=config,camera=camera,source=str(source),source_bytes=source.stat().st_size,
                 source_mtime_ns=source.stat().st_mtime_ns,scope='preflight' if limit else 'full clip',limit_s=limit,
                 estimated_recording_start=start_time.isoformat() if start_time else None,
                 timestamp_basis='Frame presentation time relative to first frame plus filename start time',
                 detector_version=__version__,weights_sha256=model_sha256,tracker=tracking,video=video,gpu=gpu,
                 fps=FPS,batch=BATCH,imgsz=SIZE,half=True,rect=False,sampled_frames=frames,timeline_sha256=timeline.hexdigest(),
                 crops=len(crops),exported_tracks=sum(r['crop_count']>0 for r in index),detections_by_class=detections_by_class,
                 last_decoded_elapsed_s=package['last_decoded_elapsed_s'],decoded_frames=package['decoded_frames'],
                 resolution_changes=resolution_changes,wall_s=round(end-start,3),
                 measurement_start_monotonic_s=start,measurement_end_monotonic_s=end,
                 decoder_prefetch=prefetch,decoder_threads=decoder_threads,
                 power=power,power_scope='GPU board, including any concurrent jobs on this GPU')
    save(output/'Data'/'summary.json',summary)
    print(f'Exported {len(crops)} crops across {frames} sampled frames',flush=True)


def verify(directory, source, config, limit, require_power=True):
    data=directory/'Data'
    summary=load(data/'summary.json')
    with (data/'crops.csv').open(newline='',encoding='utf-8-sig') as f:
        crops=list(csv.DictReader(f))
    with (data/'tracks.csv').open(newline='',encoding='utf-8-sig') as f:
        tracks=list(csv.DictReader(f))
    if (summary['source']!=str(source) or summary['source_bytes']!=source.stat().st_size
            or summary['source_mtime_ns']!=source.stat().st_mtime_ns or summary['config']!=config or summary['limit_s']!=limit
            or summary['status']!='complete' or summary['sampled_frames']<=0):
        raise RuntimeError(f'Invalid run metadata for {directory}')
    expected=limit if limit is not None else summary['video']['stream_duration_s']
    if expected is None or not expected-.75<=summary['last_decoded_elapsed_s']<=expected+.75:
        raise RuntimeError(f'Incomplete video coverage for {directory}')
    if (len(crops)!=summary['crops'] or len({r['path'] for r in crops})!=len(crops)
            or sum(int(r['crop_count']) for r in tracks)!=len(crops)
            or any(not (directory/r['path']).is_file() or (directory/r['path']).stat().st_size==0 for r in crops)):
        raise RuntimeError(f'Invalid crop manifest for {directory}')
    with (data/'power.csv').open(newline='',encoding='utf-8') as f:
        meter=list(csv.DictReader(f))
    if require_power and (summary['power']['coverage']<.80 or summary['power'].get('max_sample_gap_s',math.inf)>2
            or len(meter)<summary['power']['samples'] or (summary['power']['estimated_board_j'] or 0)<=0):
        raise RuntimeError(f'Insufficient logged GPU power coverage for {directory}: {summary["power"]}')
    return summary


def run_batch(preflight):
    import msvcrt

    phase='preflight' if preflight else 'runs'
    sources=sorted((p for p in FOOTAGE.glob('*.mp4') if not preflight or p.stem in CHECKS),
                   key=lambda p:(int(re.search(r'ch(\d+)_',p.name).group(1)),p.name))
    if len(sources)!=(2 if preflight else 18):
        raise RuntimeError('The number of A1 source recordings changed')
    root=HERE/phase
    root.mkdir(exist_ok=True)
    progress=root/'status.json'
    if not preflight and not (HERE/'preflight'/'passed.json').is_file():
        raise RuntimeError('Preflight verification marker missing')
    limit=CHECK_SECONDS if preflight else None
    with (root/'run.lock').open('a+b') as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        completed={c:{} for c in CONFIGS}
        active=None
        try:
            for config in CONFIGS:
                folder=root/config
                for source in sources:
                    destination=folder/source.stem
                    active=dict(config=config,source=source.name)
                    save(progress,dict(state='running',pid=os.getpid(),active=active,completed=completed))
                    if not destination.exists():
                        stage=root/'staging'/f'{config}_{source.stem}_{time.time_ns()}'
                        stage.parent.mkdir(exist_ok=True)
                        folder.mkdir(exist_ok=True)
                        command=[sys.executable,'-u',str(HERE/'run.py'),'clip',config,str(source),str(stage)]
                        if limit is not None:
                            command.extend(('--limit',str(limit)))
                        print(f'Start {config} | {source.name}',flush=True)
                        subprocess.run(command,check=True)
                        summary=verify(stage,source,config,limit)
                        if config==CONFIGS[1] and summary['timeline_sha256']!=completed[CONFIGS[0]][source.stem]['timeline_sha256']:
                            raise RuntimeError(f'Sampled frame mismatch for {source.name}')
                        stage.rename(destination)
                    else:
                        summary=verify(destination,source,config,limit)
                    if config==CONFIGS[1] and summary['timeline_sha256']!=completed[CONFIGS[0]][source.stem]['timeline_sha256']:
                        raise RuntimeError(f'Sampled frame mismatch for {source.name}')
                    completed[config][source.stem]={key:summary[key] for key in
                         ('sampled_frames','timeline_sha256','crops','exported_tracks','wall_s','power')}
                    print(f'Verified {config} | {source.name} | {summary["crops"]} crops',flush=True)
            save(progress,dict(state='complete',pid=os.getpid(),active=None,completed=completed))
        except BaseException as error:
            save(progress,dict(state='failed',pid=os.getpid(),active=active,completed=completed,error=repr(error)))
            raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='mode',required=True)
    sub.add_parser('preflight')
    sub.add_parser('full')
    decode=sub.add_parser('decode')
    decode.add_argument('source',type=Path)
    decode.add_argument('--limit',type=int)
    decode.add_argument('--threads',type=int,choices=range(1,17),default=8)
    track=sub.add_parser('tracker')
    track.add_argument('config',choices=CONFIGS)
    extract=sub.add_parser('clip')
    extract.add_argument('config',choices=CONFIGS)
    extract.add_argument('source',type=Path)
    extract.add_argument('output',type=Path)
    extract.add_argument('--limit',type=int)
    extract.add_argument('--camera')
    extract.add_argument('--gpu',type=int,default=GPU_INDEX)
    extract.add_argument('--allow-display-gpu',action='store_true')
    extract.add_argument('--decoder-threads',type=int,choices=range(1,17),default=8)
    args=parser.parse_args()
    if args.mode=='decode':
        decoder(args.source,args.limit,args.threads)
    elif args.mode=='tracker':
        tracker_worker(args.config)
    elif args.mode=='clip':
        clip(args.config,args.source,args.output,args.limit,args.camera,gpu_index=args.gpu,
             allow_display_gpu=args.allow_display_gpu,decoder_threads=args.decoder_threads)
    else:
        run_batch(args.mode=='preflight')


if __name__=='__main__':
    main()
