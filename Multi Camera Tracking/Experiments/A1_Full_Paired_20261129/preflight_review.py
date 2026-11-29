"""Make a blind, same-frame crop contact sheet to verify the review workflow."""

import csv
import random
from collections import defaultdict

from PIL import Image, ImageDraw, ImageFont, ImageOps

from run import CHECKS, CONFIGS, HERE, load, save


def rows(folder):
    with (folder/'Data'/'crops.csv').open(newline='',encoding='utf-8-sig') as handle:
        values=list(csv.DictReader(handle))
    return [dict(path=folder/r['path'], cls=r['track_class'], frame=int(r['frame_index']),
                 track=r['track_id'],box=tuple(int(r[k]) for k in ('x1','y1','x2','y2')))
            for r in values]


def overlap(a,b):
    ax1,ay1,ax2,ay2=a
    bx1,by1,bx2,by2=b
    shared=max(0,min(ax2,bx2)-max(ax1,bx1))*max(0,min(ay2,by2)-max(ay1,by1))
    union=(ax2-ax1)*(ay2-ay1)+(bx2-bx1)*(by2-by1)-shared
    return shared/union if union else 0


def main():
    rng=random.Random(29741)
    folder=HERE/'preflight'
    status=load(folder/'status.json')
    if status['state']!='complete':
        raise RuntimeError('Both preflight exports must finish first')
    chosen=[]
    for source,pair_limit in zip(CHECKS,(4,2),strict=True):
        first,second=(rows(folder/config/source) for config in CONFIGS)
        by_frame=defaultdict(list)
        for row in second:
            by_frame[row['frame'],row['cls']].append(row)
        candidates=[]
        for a in first:
            for b in by_frame[a['frame'],a['cls']]:
                score=overlap(a['box'],b['box'])
                if score>=.65:
                    candidates.append((a,b))
        rng.shuffle(candidates)
        used=({},{})
        group=[]
        for a,b in candidates:
            if a['track'] in used[0] or b['track'] in used[1]:
                continue
            used[0][a['track']]=used[1][b['track']]=True
            group.append((source,a,b))
            if len(group)==pair_limit:
                break
        if len(group)<pair_limit:
            raise RuntimeError(f'Insufficient same-frame pairs for {source}')
        chosen.extend(group)
    rng.shuffle(chosen)
    image=Image.new('RGB',(1000,1170),'#15212c')
    draw=ImageDraw.Draw(image)
    font_path='C:/Windows/Fonts/segoeui.ttf'
    title=ImageFont.truetype(font_path,25)
    label=ImageFont.truetype(font_path,17)
    draw.text((32,17),'A1 preflight crop review',font=title,fill='white')
    key=[]
    for i,(source,a,b) in enumerate(chosen):
        pos_x,pos_y=(i%2)*500,57+(i//2)*369
        order=[(CONFIGS[0],a),(CONFIGS[1],b)]
        rng.shuffle(order)
        draw.text((pos_x+22,pos_y+7),f'Pair {i+1}  ·  {a["cls"]}  ·  source frame {a["frame"]}',font=label,fill='white')
        for j,(detector,row) in enumerate(order):
            x=pos_x+21+j*241
            draw.text((x,pos_y+40),'A' if j==0 else 'B',font=label,fill='#b6c9d8')
            with Image.open(row['path']) as thumb:
                panel=ImageOps.contain(thumb,(218,275))
                image.paste(panel,(x+(218-panel.width)//2,pos_y+63+(275-panel.height)//2))
            key.append(dict(pair=i+1,position='A' if j==0 else 'B',config=detector,source=source,
                            frame=row['frame'],path=str(row['path'])))
    image.save(folder/'blind_crop_review.jpg',quality=94)
    save(folder/'blind_crop_key.json',key)


if __name__ == '__main__':
    main()
