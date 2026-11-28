"""Render a blind sample of raw vehicle detections for precision spot checks."""

import random

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from run import HERE, load, pilot, save

FONT = ImageFont.truetype('consola.ttf', 15)


def main():
    rng = random.Random(43730)
    boxes = []
    designs = {w['id']:w for w in load(HERE/'design.json')['windows'] if w['stratum']=='sample'}
    for name, window in designs.items():
        for detector in pilot.DETECTORS:
            cache = load(HERE/'work'/name/detector/'detections.json')
            picks = []
            for index, (elapsed, predictions) in enumerate(zip(cache['timeline'],cache['predictions'],strict=True)):
                if elapsed >= window['start']:
                    picks.extend((index,box) for box in predictions if int(box[5]) in pilot.VEHICLES and box[4]>=.25)
            for index, box in rng.sample(picks, min(2,len(picks))):
                boxes.append(dict(window=name,index=index,box=box,detector=detector, label=pilot.VEHICLES[int(box[5])]))
    rng.shuffle(boxes)
    folder = HERE/'reference'/'box_review'
    folder.mkdir(parents=True,exist_ok=True)
    for page in range(0,len(boxes),12):
        sheet=Image.new('RGB',(4*264, 3*169),'#19232d')
        draw=ImageDraw.Draw(sheet)
        for pos,row in enumerate(boxes[page:page+12]):
            i=page+pos+1
            row['id']=i
            image = np.load(HERE/'work'/row['window']/'frames.npy',mmap_mode='r')[row['index']]
            left,top,right,bottom=map(round,row['box'][:4])
            pad=max(8,round(min(right-left,bottom-top)*.65))
            x1,y1=max(0,left-pad),max(0,top-pad)
            x2,y2=min(image.shape[1],right+pad),min(image.shape[0],bottom+pad)
            pic=Image.fromarray(np.ascontiguousarray(image[y1:y2,x1:x2,::-1]))
            crop=ImageOps.contain(pic,(250,132))
            sx,sy=crop.width/pic.width,crop.height/pic.height
            outline=[(left-x1)*sx,(top-y1)*sy,min(crop.width-1,(right-x1)*sx),min(crop.height-1,(bottom-y1)*sy)]
            ImageDraw.Draw(crop).rectangle(outline,outline='#ffa139',width=2)
            px,py=(pos%4)*264,(pos//4)*169
            sheet.paste(crop,(px+(264-crop.width)//2,py+26+(132-crop.height)//2))
            draw.text((px+9,py+6),f'{i:02d}  {row["label"]}',fill='white',font=FONT)
        sheet.save(folder/f'boxes_{page//12+1:02d}.jpg',quality=94)
    save(folder/'key.json',boxes)


if __name__ == '__main__':
    main()
