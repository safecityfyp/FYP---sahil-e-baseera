# Polls Kaggle kernel runs, pushes queued ones when a GPU slot frees, prints status changes.
import os, sys, time
from kaggle.api.kaggle_api_extended import KaggleApi

RUNS_DIR = os.environ.get('RUNS_DIR') or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'kaggle', 'runs')
USER = 'muhammmadammar'
running = sys.argv[1].split(',')
queued = sys.argv[2].split(',') if len(sys.argv) > 2 and sys.argv[2] else []
a = KaggleApi(); a.authenticate()
last = {}
while running or queued:
    for s in list(running):
        try:
            st = str(a.kernels_status(f'{USER}/{s}').status).split('.')[-1].lower()
        except Exception as e:
            st = f'poll-error {e}'
        if last.get(s) != st:
            print(f'{s}: {st}', flush=True); last[s] = st
        if not st.startswith('poll-error') and any(k in st for k in ('complete', 'error', 'cancel')):
            running.remove(s)
    while queued and len(running) < 2:
        s = queued[0]
        try:
            r = a.kernels_push(os.path.join(RUNS_DIR, s))
        except Exception as e:   # network blip: retry next cycle
            print(f'{s}: push network error {e}', flush=True); break
        err = getattr(r, 'error', None)
        if err:
            if 'Maximum batch GPU' in err:
                break
            print(f'{s}: push failed {err}', flush=True); queued.pop(0); continue
        print(f'{s}: pushed v{getattr(r, "version_number", "?")}', flush=True)
        queued.pop(0); running.append(s)
    time.sleep(60)
print('ALL RUNS FINISHED', flush=True)
