"""Draw source-only sheets to establish sparse references before viewing model outputs."""

import argparse
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from run import HERE, load

WIDTH = 480
HEIGHT = 270
FONT = ImageFont.truetype('consola.ttf', 15)


def sheet(frames, output, title, columns, grid=False):
    margin = 30
    panel = WIDTH + margin
    row_height = HEIGHT + 34
    image = Image.new('RGB', (panel*columns, 28+row_height*((len(frames)+columns-1)//columns)), '#151c26')
    draw = ImageDraw.Draw(image)
    draw.text((8,5), title, font=FONT, fill='white')
    for i, (elapsed, source) in enumerate(frames):
        x = (i%columns)*panel+margin
        y = 28+(i//columns)*row_height
        image.paste(source.resize((WIDTH,HEIGHT)), (x,y))
        draw.text((x,y+HEIGHT+5), f'+{elapsed:g}s', font=FONT, fill='white')
        if grid:
            for u in range(0, 100, 10):
                col = x+round(u*WIDTH/100)
                for v in range(10, 100, 10):
                    row = y+round(v*HEIGHT/100)
                    draw.line((col-3,row,col+3,row), fill='#eeeeee')
                    draw.line((col,row-3,col,row+3), fill='#eeeeee')
                draw.text((col+2,y+4),str(u),font=FONT,fill='#ffffff',stroke_width=2,stroke_fill='#191102')
            for v in range(10,100,10):
                draw.text((x-25,y+round(v*HEIGHT/100)-8),str(v),font=FONT,fill='white')
    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output, quality=94)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('window', nargs='*')
    parser.add_argument('--at', type=float, nargs='+')
    args = parser.parse_args()
    for window in load(HERE/'design.json')['windows']:
        name = window['id']
        if args.window and name not in args.window:
            continue
        data = HERE/'work'/name
        timeline_path = data/'frames.json'
        if not timeline_path.is_file():
            continue
        if args.at:
            timeline = load(timeline_path)
            pixels = np.load(data/'frames.npy', mmap_mode='r')
            frames = []
            for t in args.at:
                i = min(range(len(timeline)),key=lambda j:abs(timeline[j][1]-window['start']-t))
                image = Image.fromarray(np.ascontiguousarray(pixels[i][:,:,::-1]))
                frames.append((t,image))
            frame_tag = '_'.join(f'{t:g}' for t in args.at)
            sheet(frames, HERE/'reference'/f'{name}_{frame_tag}.jpg', name, min(3,len(frames)), grid=True)
        else:
            overview = HERE/'reference'/'overview'/f'{name}_overview.jpg'
            if not overview.exists():
                samples = (9, 17, 25, 33, 41, 53, 65, 77) if window['stratum'] == 'sample' else (17,21,25,29,33,37)
                files = [data/'overview'/f'{t:02d}.jpg' for t in samples]
                frames = [(int(p.stem),Image.open(p)) for p in files]
                sheet(frames, overview, name, 4)


if __name__ == '__main__':
    main()
