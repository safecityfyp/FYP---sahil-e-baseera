# Downloads finished per-NVR Kaggle runs into kaggle_outputs/nvr/<NVR>/ and builds the v1-vs-v2 comparison.
#   python tools/collect_nvr_results.py            # download any finished NVR not yet downloaded, then compare
#   python tools/collect_nvr_results.py --compare  # only rebuild the comparison from what is on disk
import os, sys, glob, subprocess
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'kaggle_outputs', 'nvr')
USER = 'muhammmadammar'
NVRS = ['a1', 'a2', 'a3', 'a4', 'b1', 'b2', 'b3', 'b4', 'c1', 'c2', 'c3', 'c4']


def status(slug):
    r = subprocess.run([sys.executable, '-m', 'kaggle', 'kernels', 'status', f'{USER}/{slug}'],
                       capture_output=True, text=True)
    return r.stdout.strip().split('"')[-2].lower() if '"' in r.stdout else r.stdout + r.stderr


def download(n):
    d = os.path.join(OUT, n.upper())
    if os.path.exists(os.path.join(d, 'comparison.csv')):
        return 'have'
    st = status(f'anpr-nvr-{n}')
    if 'complete' not in st:
        return st
    os.makedirs(d, exist_ok=True)
    for _ in range(4):
        subprocess.run([sys.executable, '-m', 'kaggle', 'kernels', 'output', f'{USER}/anpr-nvr-{n}', '-p', d, '-o', '-q'])
        empty = [p for p in glob.glob(os.path.join(d, 'results', '**', '*.mp4'), recursive=True) if os.path.getsize(p) == 0]
        if os.path.exists(os.path.join(d, 'comparison.csv')) and not empty:
            return 'downloaded'
    return 'downloaded (some files empty)'


def compare():
    cmp = []
    for n in NVRS:
        p = os.path.join(OUT, n.upper(), 'comparison.csv')
        if os.path.exists(p):
            df = pd.read_csv(p).fillna(''); df.insert(0, 'nvr', n.upper()); cmp.append(df)
    if not cmp:
        print('nothing downloaded yet'); return
    df = pd.concat(cmp, ignore_index=True)
    df.to_csv(os.path.join(OUT, 'comparison_all_cameras.csv'), index=False)
    ok = df[df.status == 'ok']
    num = lambda c: pd.to_numeric(ok[c], errors='coerce')
    tot = dict(cameras=len(df), ok=len(ok),
               v1_events=int(num('v1_plate_events').sum()), v2_events=int(num('v2_plate_events').sum()),
               v2_confirmed=int(num('v2_confirmed').sum()),
               v1_bikes=int(num('v1_bikes').sum()), v2_bikes=int(num('v2_bikes').sum()),
               same_plate_both=int(sum(len(str(s).split()) for s in ok.both)),
               v1_only=int(sum(len(str(s).split()) for s in ok.v1_only)),
               v2_only=int(sum(len(str(s).split()) for s in ok.v2_only)),
               v1_fps=round(num('v1_proc_fps').mean(), 2), v2_fps=round(num('v2_proc_fps').mean(), 2),
               cams_with_any_v2_plate=int((num('v2_plate_events') > 0).sum()))
    by = ok.assign(v1=num('v1_plate_events'), v2=num('v2_plate_events'), v2c=num('v2_confirmed')) \
        .groupby('nvr').agg(cameras=('camera', 'size'), v1_events=('v1', 'sum'), v2_events=('v2', 'sum'),
                            v2_confirmed=('v2c', 'sum'))
    by.to_csv(os.path.join(OUT, 'comparison_by_nvr.csv'))
    pd.Series(tot).to_csv(os.path.join(OUT, 'comparison_totals.csv'), header=['value'])
    print(by.to_string()); print(pd.Series(tot).to_string())


if __name__ == '__main__':
    if '--compare' not in sys.argv:
        for n in NVRS:
            print(n.upper(), download(n), flush=True)
    compare()
