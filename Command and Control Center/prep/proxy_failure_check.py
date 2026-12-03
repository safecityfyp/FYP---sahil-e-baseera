"""Read the source and rejected C4-D03 proxy to locate verification divergence."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter
import argparse
import av
from common import OUT, clip_inventory, save, provenance
from common import read
from proxies import pts_frames


def ticks(path):
    data = []
    for time_s, _ in pts_frames(path):
        data.append(round(time_s * 90000))
    return data


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tail-only', action='store_true')
    tail_only = parser.parse_args().tail_only
    clip = clip_inventory()['C4-D03', 'D03_20261009164552']
    src = Path(clip['source'])
    proxy = OUT / 'proxies/C4-D03__D03_20261009164552.part.mp4'
    file = 'proxy_failure_diagnostic.json'
    if tail_only:
        result = read(OUT/file)
    else:
        start = perf_counter()
        with ThreadPoolExecutor(max_workers=2) as pool:
            original, encoded = pool.map(ticks, (src, proxy))
        mismatch = next(((i, a, b) for i, (a, b) in enumerate(zip(original, encoded)) if a != b), None)
        missing = sorted((Counter(original) - Counter(encoded)).elements())
        extra = sorted((Counter(encoded) - Counter(original)).elements())
        result = {
            'source': str(src), 'rejected_proxy': str(proxy), 'ticks_per_second': 90000,
            'decoded_source_frames': len(original), 'decoded_proxy_frames': len(encoded),
            'canonical_decoded_frames': clip['meta']['decoded_frames'],
            'first_index_pts_mismatch': mismatch,
            'max_paired_pts_difference_s': max((abs(a-b) for a,b in zip(original,encoded)), default=0)/90000,
            'missing_ticks_count': len(missing), 'extra_ticks_count': len(extra),
            'first_missing_ticks': missing[:12], 'first_extra_ticks': extra[:12],
            'source_last_pts_tick': original[-1], 'proxy_last_pts_tick': encoded[-1],
            'elapsed_wall_s': perf_counter()-start,
        }
    result['last_packet_by_mp4_edit_list_setting'] = {}
    for label, options in (('default',{}), ('ignore_editlist',{'ignore_editlist':'1'})):
        with av.open(str(proxy), options=options) as container:
            stream = container.streams.video[0]
            container.seek(result['source_last_pts_tick']-270000,stream=stream)
            tail = None
            for packet in container.demux(stream):
                frames = packet.decode()
                if packet.pts is not None:
                    tail = {'pts_tick':packet.pts,'duration_tick':packet.duration,
                            'marked_discard':packet.is_discard,'decoded_frames':len(frames)}
            result['last_packet_by_mp4_edit_list_setting'][label] = tail
    save(OUT / file, result)
    provenance([file], ['counts and PTS difference from read-only replay of failed validation'],
               [src, proxy, clip['summary_path'], Path(__file__).parent / 'proxies.py'], __file__)
    print(result, flush=True)


if __name__ == '__main__':
    main()
