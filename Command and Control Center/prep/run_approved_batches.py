"""Background runner for the user-approved dense replay and proxy batches."""
import subprocess
import sys
import time
from common import *

STATE=OUT/'batch_state.json'


def main():
    started=time.time()
    try:
        for state,script in (('dense_replay','dense.py'),('proxies','proxies.py')):
            save(STATE,{'stage':state,'status':'running','started_unix_s':started,
                        'progress_file':'dense_progress.json' if state=='dense_replay' else 'proxies.json'})
            print('Starting',state,flush=True)
            subprocess.run([sys.executable,'-u',str(PREP/script),'--approved-all'],check=True)
        save(STATE,{'stage':'done','status':'complete','started_unix_s':started,'ended_unix_s':time.time()})
    except Exception as exc:
        old=read(STATE)
        save(STATE,{**old,'status':'failed','error':str(exc),'ended_unix_s':time.time()})
        raise


if __name__=='__main__':
    main()
