"""Bounded Parquet sink with one null observation on empty sampled frames."""
from pathlib import Path
import polars as pl

SCHEMA={'frame_index':pl.UInt64,'elapsed_s':pl.Float64,'width':pl.UInt32,'height':pl.UInt32,
        'track_id':pl.Int64,'class_id':pl.UInt8,'confidence':pl.Float32,'x1':pl.Float32,
        'y1':pl.Float32,'x2':pl.Float32,'y2':pl.Float32,'detection_index':pl.Int32}


class DenseSink:
    def __init__(self,folder):
        self.folder=Path(folder)
        self.buffer=[]
        self.parts=[]

    def record(self,frame,elapsed,shape,assigned,detections):
        sample=(frame,elapsed,shape[2],shape[1])
        if not assigned:
            self.buffer.append(sample+(None,)*8)
        for row in assigned:
            _,_,_,_,track,confidence,category,detection=row
            box=detections[int(detection)]
            self.buffer.append(sample+(int(track),int(category),confidence,*map(float,box[:4]),int(detection)))
        if len(self.buffer)>=50000:
            self.flush()

    def flush(self):
        if self.buffer:
            target=self.folder/f'dense-{len(self.parts):06d}.parquet'
            pl.DataFrame(self.buffer,schema=SCHEMA,orient='row').write_parquet(target)
            self.parts.append(target)
            self.buffer.clear()

    def finish(self):
        self.flush()
        pl.scan_parquet(self.parts).sink_parquet(self.folder/'dense.parquet',compression='zstd',maintain_order=True)
