"""Summarize the sparse A1 audit and render the presentation figure."""

import argparse
from collections import Counter, defaultdict
from statistics import median

import numpy as np

from run import HERE, load, save
from score import read_csv

MEASURES = ('anchors','raw_hits','raw_class_hits','tracked_hits','found','split',
            'observed_join','complete','exported','screened')


def summarize(rows):
    total = {key:sum(int(r[key]) for r in rows) for key in MEASURES}
    return {**total, 'trajectories':len(rows), 'classes':dict(Counter(r['class_label'] for r in rows))}


def paired_camera_delta(left, right, numerator, denominator):
    cameras = sorted({r['camera'] for r in left})
    counts = []
    for sample in (left,right):
        camera_counts = []
        for camera in cameras:
            values = [r for r in sample if r['camera']==camera]
            n = sum(int(r[numerator]) for r in values)
            d = sum(int(r[denominator]) for r in values) if denominator else len(values)
            camera_counts.append((n,d))
        counts.append(np.array(camera_counts))
    a,b = counts
    rng = np.random.default_rng(9201)
    draw = rng.integers(0,len(cameras),size=(10000,len(cameras)))
    first,second = a[draw].sum(axis=1),b[draw].sum(axis=1)
    deltas = 100*(first[:,0]/first[:,1]-second[:,0]/second[:,1])
    point = 100*(a[:,0].sum()/a[:,1].sum()-b[:,0].sum()/b[:,1].sum())
    return dict(delta=round(float(point),2), interval_95=np.quantile(deltas,[.025,.975]).round(2).tolist(),
                camera_clusters=len(cameras))


def plot(summary, path):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt

    plt.rcParams.update({'font.family':'DejaVu Sans','font.size':11,'axes.spines.top':False,
                         'axes.spines.right':False,'axes.spines.left':False,'axes.labelcolor':'#283547'})
    fig, (left,right) = plt.subplots(1,2,figsize=(13,6.3), gridspec_kw={'width_ratios':[1,1.46]})
    fig.subplots_adjust(left=.155,right=.945,wspace=.76,top=.71,bottom=.20)
    palette = {'yolo11m':'#517c9e','yolo26m':'#127b70'}
    datasets=summary['sample']
    detectors=['yolo11m','yolo26m']
    left.set_title('Detector coverage and class',loc='left',pad=15,fontweight='bold',fontsize=14)
    right.set_title('Complete single-ID trajectories',loc='left',pad=15,fontweight='bold',fontsize=14)
    for i,detector in enumerate(detectors):
        counts=datasets[f'{detector}/bytetrack30']
        hits, total=counts['raw_class_hits'],counts['anchors']
        percentage=100*hits/total
        left.barh(i,percentage,color=palette[detector],height=.46)
        left.text(percentage+1.7,i,f'{hits}/{total}',va='center',fontsize=11)
    left.set_yticks(range(2),['YOLO11m','YOLO26m'])
    left.set_ylim(1.6,-.6)
    left.set_xlabel('Source checkpoints with correct-class box (%)')
    labels=[]
    for i, (config, counts) in enumerate(datasets.items()):
        detector,tracker=config.split('/')
        label = {'bytetrack30':'ByteTrack 30','bytetrack90':'ByteTrack 90','botsort90':'BoT-SORT 90'}[tracker]
        labels.append(f'{detector.upper()[:-1]}m / {label}')
        hits,total=counts['complete'],counts['trajectories']
        percentage=100*hits/total
        right.barh(i,percentage,color=palette[detector],height=.57)
        right.text(percentage+1.7,i,f'{hits}/{total}',va='center',fontsize=11)
    right.set_yticks(range(len(labels)),labels)
    right.set_ylim(len(labels)-.4,-.6)
    right.set_xlabel('Reviewed trajectories with one ID at every checkpoint (%)')
    for axis in (left,right):
        axis.set_xlim(0,113)
        axis.set_xticks([0,25,50,75,100])
        axis.tick_params(axis='y',length=0,pad=8)
        axis.set_axisbelow(True)
        axis.grid(axis='x',color='#e1e7ee',linewidth=.8)
    fig.text(.07,.932,'Vehicle detection and tracking on A1 CCTV',fontsize=23,fontweight='bold',color='#152538')
    fig.text(.07,.865,'Paired replay of 27 minutes from nine cameras at Naval Anchorage',fontsize=13,color='#364960')
    fig.text(.07,.088,'Source-reviewed checkpoints cover selected vehicles and moments. Two targeted truck windows are reported separately.',
             fontsize=10,color='#364960')
    fig.text(.07,.052,'A complete trajectory uses one track ID at every reviewed moment, with no observed reuse for a second vehicle.',
             fontsize=10,color='#364960')
    fig.savefig(path,dpi=260,facecolor='white')
    plt.close(fig)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plot',action='store_true')
    args=parser.parse_args()
    groups=defaultdict(lambda:defaultdict(list))
    for row in read_csv(HERE/'vehicle_scores.csv'):
        groups[row['stratum']][f'{row["detector"]}/{row["tracker"]}'].append(row)
    results={name:{cfg:summarize(rows) for cfg,rows in configs.items()} for name,configs in groups.items()}
    observed=groups['sample']
    results['paired_camera_differences']={
        'YOLO26m minus YOLO11m correct-class points':paired_camera_delta(
            observed['yolo26m/bytetrack30'],observed['yolo11m/bytetrack30'],'raw_class_hits','anchors'),
        'YOLO11m BoT-SORT minus YOLO26m BoT-SORT complete':paired_camera_delta(
            observed['yolo11m/botsort90'],observed['yolo26m/botsort90'],'complete',None),
    }
    for detector in ('yolo11m','yolo26m'):
        for tracker in ('bytetrack90','botsort90'):
            results['paired_camera_differences'][f'{detector} {tracker} minus bytetrack30 complete'] = paired_camera_delta(
                observed[f'{detector}/{tracker}'],observed[f'{detector}/bytetrack30'],'complete',None)
    totals=defaultdict(Counter)
    for row in read_csv(HERE/'window_exports.csv'):
        if row['stratum']=='sample':
            counts=totals[f'{row["detector"]}/{row["tracker"]}']
            counts.update({key:int(row[key]) for key in ('crops','exported_ids','single_crop_ids','screened_ids')})
    results['export_totals']=totals
    timing=defaultdict(list)
    ram_timing_windows={w['id'] for w in load(HERE/'design.json')['windows'][5:] if w['stratum']=='sample'}
    for row in read_csv(HERE/'detector_time.csv'):
        if row['window'] in ram_timing_windows:
            timing[row['detector']].append(float(row['milliseconds']))
    results['warm_median_ms_per_frame']={k:median(v) for k,v in timing.items()}
    results['timing_windows']=len(ram_timing_windows)
    box_review=HERE/'reference'/'box_review'
    if (box_review/'labels.json').is_file():
        labels=load(box_review/'labels.json')
        counts=defaultdict(Counter)
        for row in load(box_review/'key.json'):
            key=str(row['id'])
            counts[row['detector']][labels[key]]+=1
        results['blinded_box_review']=counts
    save(HERE/'results.json',results)
    if args.plot:
        plot(results,HERE/'A1_Detector_Tracker.png')


if __name__ == '__main__':
    main()
