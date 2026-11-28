"""Compare frozen TrackTrack presets with the previous baseline on identical windows."""

from collections import defaultdict
from statistics import median

from replay import HERE, PARENT_EXPERIMENT, load, save, stratum
from score import read_csv, write_csv
from summarize import paired_camera_delta

METRICS=('anchors','tracked_hits','found','observed_join','complete','split','exported','screened')


def table(rows):
    metrics={k:sum(int(r[k]) for r in rows) for k in METRICS}
    return dict(trajectories=len(rows),cameras=len({r['camera'] for r in rows}),**metrics)


def plot(evaluation, path):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt

    configs=['yolo11m/botsort90','yolo11m/shared','yolo11m/tuned','yolo26m/botsort90','yolo26m/shared','yolo26m/tuned']
    names=['YOLO11m + BoT-SORT 90','YOLO11m + TrackTrack shared','YOLO11m + TrackTrack tuned',
           'YOLO26m + BoT-SORT 90','YOLO26m + TrackTrack shared','YOLO26m + TrackTrack tuned']
    colors=['#374c66','#386c94','#386c94','#374c66','#087d6e','#087d6e']
    fig,(left,right)=plt.subplots(1,2,figsize=(12,5),sharey=True,layout=None)
    fig.subplots_adjust(left=.27,right=.96,bottom=.19,top=.73,wspace=.24)
    y=list(range(len(configs)))
    for ax,metric,title in [(left,'complete','Complete single-ID trajectories'),
                            (right,'screened','Trajectories with a screened crop')]:
        total=evaluation[configs[0]]['trajectories']
        values=[evaluation[c][metric] for c in configs]
        ax.barh(y,values,color=colors,height=.5)
        for j,v in enumerate(values):
            ax.text(v+.4,j,f'{v}/{total}',va='center',color='#233548')
        ax.set_xlim(0,total+2)
        ax.set_xticks(range(0,total+1,5))
        ax.set_title(title,loc='left',pad=11,color='#182839',fontweight='bold')
        ax.set_axisbelow(True)
        ax.grid(axis='x',color='#dfe6ee')
        ax.tick_params(axis='both',length=0)
        for side in ('top','right','left'):
            ax.spines[side].set_visible(False)
    left.set_yticks(y,names)
    left.invert_yaxis()
    right.tick_params(labelleft=False)
    fig.text(.055,.905,'TrackTrack follow-up on A1 CCTV',fontsize=23,fontweight='bold',color='#1b3047')
    fig.text(.055,.83,'Evaluation cameras excluded from tracker tuning. Both detectors reused their saved boxes.',
             fontsize=11,color='#395369')
    fig.text(.055,.085,'Completeness uses source-reviewed checkpoints. The crop screen measures size and distance from frame edges.',
             fontsize=9,color='#395369')
    fig.savefig(path,dpi=250,facecolor='white')
    plt.close(fig)


def main():
    windows={w['id']:w for w in load(PARENT_EXPERIMENT/'design.json')['windows']}
    crops={(r['window'],r['detector'],r['variant']):r for r in load(HERE/'crop_checks.json')}
    data=defaultdict(lambda:defaultdict(list))
    details=[]
    for base in read_csv(PARENT_EXPERIMENT/'vehicle_scores.csv'):
        if base['tracker']=='botsort90':
            group=stratum(windows[base['window']])
            data[group][base['detector']+'/botsort90'].append(base)
    for row in read_csv(HERE/'trajectories.csv'):
        key=(row['window'],row['detector'],row['variant'])
        row['exported']=row['screened']='0'
        if key in crops:
            ids=set(row['track_ids'].split())
            row['exported']=str(int(bool(ids.intersection(crops[key]['exported_ids']))))
            row['screened']=str(int(bool(ids.intersection(crops[key]['screened_ids']))))
            details.append(row)
        data[row['stratum']][row['detector']+'/'+row['variant']].append(row)
    eval_set=data['evaluation']
    primary=eval_set['yolo11m/botsort90']
    anchor_ids={(r['window'],r['reference'],r['anchors']) for r in primary}
    for values in eval_set.values():
        assert {(r['window'],r['reference'],r['anchors']) for r in values}==anchor_ids
    aggregates={k:{a:table(v) for a,v in group.items()} for k,group in data.items() if k!='tune'}
    timing=defaultdict(list)
    for row in read_csv(HERE/'timing.csv'):
        if row['stratum']=='evaluation':
            timing[row['detector']+'/'+row['variant']].append(float(row['tracker_replay_ms_per_sample']))
    aggregates['median_cpu_replay_ms_per_sample']={k:round(median(v),3) for k,v in timing.items()}
    aggregates['complete_versus_yolo11m_botsort90']={k:paired_camera_delta(v,primary,'complete',None)
                                                    for k,v in eval_set.items() if k!='yolo11m/botsort90'}
    aggregates['verified_new_crop_files']=sum(r['verified_crop_files'] for r in crops.values())
    aggregates['verified_crop_manifests']=len(crops)
    write_csv(HERE/'trajectory_crop_metrics.csv',details)
    save(HERE/'results.json',aggregates)
    plot(aggregates['evaluation'],HERE/'A1_TrackTrack.png')


if __name__=='__main__':
    main()
