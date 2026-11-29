"""Verify the locked SafeCity preset on A2-A4 and export clips without overwriting legacy runs."""

import argparse
import msvcrt
import os
import subprocess
import sys
import time
from collections import Counter, deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
A1_RUN = HERE.parent/'A1_Full_Paired_20261129'/'run.py'
OUTPUT = PROJECT/'Exports'/'YOLO26m_TrackTrack'
NVRS = ('A2','A3','A4')
CONFIG = 'yolo26m_tracktrack_tuned'
YOLO_SHA256 = '401cea9ab23ad19246ff7744859816bc599f350e93c9dd30367b6f0a0745d0b7'
PROBES = {
    ('A2','D02_20261009151556'),
    ('A3','NVR_ch1_main_20261009160000_20261009170000'),
    ('A3','NVR_ch2_main_20261009160000_20261009170000'),
    ('A4','NVR_ch1_main_20261009170000_20261009180000'),
    ('A4','NVR_ch2_main_20261009170000_20261009180000'),
}
LIMIT = 90
MAX_WORKERS = 6

sys.path.insert(0,str(A1_RUN.parent))
from run import FPS, BATCH, SIZE, load, save, verify
from run_crops import inventory


def source_list():
    import av

    rows=[]
    for nvr,camera,source,_ in inventory():
        if nvr not in NVRS:
            continue
        with av.open(str(source)) as container:
            stream=container.streams.video[0]
            duration=float(stream.duration * stream.time_base)
            rows.append(dict(nvr=nvr,camera=camera,source=str(source),stem=source.stem,
                source_bytes=source.stat().st_size,source_mtime_ns=source.stat().st_mtime_ns,
                stream_seconds=duration,header_resolution=f'{stream.width}x{stream.height}',
                nominal_fps=float(stream.average_rate) if stream.average_rate is not None else None,
                codec=stream.codec_context.name))
    rows.sort(key=lambda r:(r['nvr'],int(r['camera'].rsplit('-',1)[1].lstrip('CHD')),r['stem']))
    if any(not any(r['nvr']==nvr for r in rows) for nvr in NVRS):
        raise RuntimeError('Missing source recordings for an A-group NVR')
    return rows


def verify_clip(path,job,limit):
    source=Path(job['source'])
    if source.stat().st_size!=job['source_bytes'] or source.stat().st_mtime_ns!=job['source_mtime_ns']:
        raise RuntimeError(f'Source changed since inventory: {source}')
    # GPU board telemetry overlaps between clip workers. Check it in the timed probes,
    # while full crop publication depends on source coverage and clip artefacts.
    summary=verify(path,source,CONFIG,limit,require_power=limit is not None)
    tuned=load(HERE.parent/'A1_TrackTrack_Final_20261129'/'configs.json')['selected']['yolo26m']['config']
    expected=(job['camera'],YOLO_SHA256,'8.4.0','8.4.63',FPS,BATCH,SIZE,True,False)
    observed=(summary['camera'],summary['weights_sha256'],summary['detector_version'],summary['tracker']['version'],
              summary['fps'],summary['batch'],summary['imgsz'],summary['half'],summary['rect'])
    if observed!=expected or any(summary['tracker']['settings'].get(k)!=v for k,v in tuned.items()):
        raise RuntimeError(f'Wrong rollout preset or camera label for {source}')
    if summary['estimated_recording_start'] is None:
        raise RuntimeError(f'Missing filename recording time for {source}')
    return {k:summary[k] for k in ('sampled_frames','crops','exported_tracks','wall_s','resolution_changes')}


def process_clip(job, destination, phase, limit):
    stem,nvr=job['stem'],job['nvr']
    final=destination/nvr/stem
    if final.exists():
        result=verify_clip(final,job,limit)
    else:
        stage=HERE/'Staging'/f'{phase}_{nvr}_{stem}_{time.time_ns()}'
        stage.parent.mkdir(exist_ok=True)
        command=[sys.executable,'-u',str(A1_RUN),'clip',CONFIG,job['source'],str(stage),'--camera',job['camera']]
        if limit is not None:
            command.extend(('--limit',str(limit)))
        subprocess.run(command,check=True)
        result=verify_clip(stage,job,limit)
        final.parent.mkdir(parents=True,exist_ok=True)
        stage.rename(final)
    return dict(nvr=nvr,camera=job['camera'],output=str(final),**result)


def queue_by_nvr(jobs):
    """Interleave NVRs so that pending clips from each can make progress."""
    queues=[deque(r for r in jobs if r['nvr']==nvr) for nvr in NVRS]
    while any(queues):
        for queue in queues:
            if queue:
                yield queue.popleft()


def worker_target(phase, default):
    control=HERE/'full_worker_target.json'
    if phase!='full' or not control.exists():
        return default
    value=load(control)['workers']
    if type(value) is not int or not 1<=value<=MAX_WORKERS:
        return default
    return value


def run(phase, workers):
    jobs=source_list()
    if phase=='preflight':
        save(HERE/'source_inventory.json',jobs)
        jobs=[r for r in jobs if (r['nvr'],r['stem']) in PROBES]
        if len(jobs)!=len(PROBES) or any(r['stream_seconds']<LIMIT for r in jobs):
            raise RuntimeError('Preflight source inventory changed')
    else:
        if load(HERE/'preflight_passed.json')['status']!='passed':
            raise RuntimeError('Verified preflight approval is missing')
        if jobs!=load(HERE/'source_inventory.json'):
            raise RuntimeError('A2–A4 source inventory changed after preflight')
        if phase=='parallel_check':
            tested={('A2','D02_20261009151556'),('A3','NVR_ch1_main_20261009160000_20261009170000')}
            jobs=[r for r in jobs if (r['nvr'],r['stem']) in tested]
            if len(jobs)!=2:
                raise RuntimeError('Parallel check sources are missing')
    limit=None if phase=='full' else LIMIT
    destination={'preflight':HERE/'Preflight','parallel_check':HERE/'Parallel_check','full':OUTPUT}[phase]
    status_path=HERE/f'{phase}_status.json'
    with (HERE/'rollout.lock').open('a+b') as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        counts=Counter(r['nvr'] for r in jobs)
        status=dict(state='running',pid=os.getpid(),workers=workers,total=dict(counts),active=None,
                    active_clips=[],completed={},failed={})
        if phase=='full':
            remaining=[]
            for job in jobs:
                key=f'{job["nvr"]}/{job["stem"]}'
                if not (destination/key).exists():
                    remaining.append(job)
                    continue
                try:
                    status['completed'][key]=process_clip(job,destination,phase,limit)
                except (OSError,ValueError,KeyError,RuntimeError) as error:
                    status['failed'][key]=str(error)
            pending=iter(queue_by_nvr(remaining))
        else:
            pending=iter(jobs)
        active={}
        with ThreadPoolExecutor(max_workers=MAX_WORKERS if phase=='full' else workers) as pool:
            last_status=None
            while True:
                workers=worker_target(phase,workers)
                status['workers']=workers
                while len(active)<workers and (job:=next(pending,None)) is not None:
                    key=f'{job["nvr"]}/{job["stem"]}'
                    print(f'Start {job["camera"]} | {job["stem"]} | {job["header_resolution"]}',flush=True)
                    active[pool.submit(process_clip,job,destination,phase,limit)]=job,key
                status['active_clips']=[{k:job[k] for k in ('nvr','camera','source','header_resolution')}
                                        for job,_ in active.values()]
                status['active']=status['active_clips'][0] if active else None
                snapshot=(workers,tuple(key for _,key in active.values()),len(status['completed']),len(status['failed']))
                if snapshot!=last_status:
                    save(status_path,status)
                    last_status=snapshot
                if not active:
                    break
                finished,_=wait(active,timeout=2,return_when=FIRST_COMPLETED)
                for task in finished:
                    _,key=active.pop(task)
                    try:
                        result=task.result()
                        status['completed'][key]=result
                        print(f'Verified {key} | {result["sampled_frames"]} sampled frames | {result["crops"]} crops',flush=True)
                    except (OSError,subprocess.CalledProcessError,ValueError,KeyError,RuntimeError) as error:
                        status['failed'][key]=str(error)
                        print(f'Failed {key} | {error}',flush=True)
        status.update(state='incomplete' if status['failed'] else 'complete',active=None,active_clips=[])
        save(status_path,status)
        return int(bool(status['failed']))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase',choices=('preflight','parallel_check','full'))
    parser.add_argument('--workers',type=int,choices=range(1,MAX_WORKERS+1),default=1)
    args=parser.parse_args()
    sys.exit(run(args.phase,args.workers))
