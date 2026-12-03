"""Run the scoped S51 native-frame navspeed calibration into app-owned data."""
import os
import sys
from datetime import datetime
from types import SimpleNamespace

from common import *

CASE = OUT/'cases/S51_calibration'
CAMERA = 'C4-D03'
STEM = 'D03_20261009164552'


def main():
    sys.path.insert(0,str(S/'navspeed'))
    import extract
    import calib2
    CASE.mkdir(parents=True, exist_ok=True)
    (CASE/'runtime/Ultralytics').mkdir(parents=True, exist_ok=True)
    os.environ['YOLO_CONFIG_DIR']=str(CASE/'runtime')
    os.environ['MPLCONFIGDIR']=str(CASE/'runtime/matplotlib')
    gpu=extract.select_gpu(1)
    sys.path.insert(0,str(extract.TRACK_PACKAGE))
    from ultralytics import YOLO
    clip=clip_inventory()[CAMERA,STEM]
    cap={'camera':CAMERA,'source':Path(clip['source']),'file_start':clip['start'],
         'image':CAP/'C4-D3_(17-05-15).jpg','match':'proposed Cultus control',
         'capture_time':datetime(2026,10,9,17,5,15)}
    if not (CASE/'tracks.npz').exists():
        model=YOLO(str(extract.WEIGHTS))
        args=SimpleNamespace(half_window=240,stride=1,imgsz=1280,batch=8)
        extract.run_camera(cap,model,args,CASE,lambda x:print(x,flush=True))
    meta=read(CASE/'meta.json')
    assert meta['status']=='ok',meta
    if not (CASE/'camera.json').exists():
        calib2.calibrate(CASE,lambda x:print(x,flush=True))
    print('S51 calibration ready', gpu, flush=True)


if __name__=='__main__':
    main()
