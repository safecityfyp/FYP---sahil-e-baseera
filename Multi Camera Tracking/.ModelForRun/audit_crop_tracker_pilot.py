"""Check manually selected vehicle centers in the pilot source frames."""

import csv
import json
from collections import defaultdict

from pilot_crop_tracker import DETECTORS, PILOT, WINDOWS


# Points selected in the 581x327 source previews. Bike points are on the bike.
ANCHORS = {
    'a1_ch3_bus': {
        'blue bus': ('bus', [(15, 37, 263), (18, 90, 202), (21, 101, 171),
                            (24, 90, 165), (27, 89, 169), (30, 93, 168),
                            (33, 92, 167), (36, 76, 167)]),
    },
    'a1_ch6_overlap': {
        'black sedan': ('car', [(9, 343, 151), (12, 430, 230)]),
        'silver hatchback at curb': ('car', [(12, 496, 177), (18, 496, 175), (24, 496, 175),
                                             (30, 496, 175)]),
        'bronze crossover': ('car', [(24, 379, 199), (27, 146, 270), (30, 240, 155)]),
        'white sedan in right lane': ('car', [(27, 349, 148), (30, 386, 193)]),
    },
    'a2_d02_bikes': {
        'red bike with white helmet': ('motorcycle', [(3, 266, 105), (6, 278, 108), (9, 271, 117),
                                                       (12, 277, 133), (15, 276, 132), (18, 513, 245)]),
        'bike with white-shirt rider': ('motorcycle', [(3, 341, 110), (6, 343, 112), (9, 345, 115),
                                                        (12, 345, 132), (15, 369, 149)]),
    },
}

CLASS_ID = {'car': 2, 'motorcycle': 3, 'bus': 5, 'truck': 7}
TRACKERS = ('bytetrack30', 'bytetrack90', 'botsort90')


def containing_box(boxes, x, y):
    inside = [box for box in boxes if box[0] <= x <= box[2] and box[1] <= y <= box[3]]
    return max(inside, key=lambda box: box[4], default=None)


def main():
    import cv2

    audit = []
    for window, _, _, start in WINDOWS:
        folder = PILOT/window
        height, width = cv2.imread(str(folder/'Source'/'t_000.0.jpg')).shape[:2]
        for detector in DETECTORS:
            data = folder/detector
            saved = json.loads((data/'detections.json').read_text(encoding='utf-8'))
            for tracker in TRACKERS:
                observations = defaultdict(list)
                with (data/tracker/'Data'/'observations.csv').open(newline='', encoding='utf-8') as f:
                    for r in csv.DictReader(f):
                        box = [float(r[k]) for k in ('x1', 'y1', 'x2', 'y2', 'confidence')]
                        observations[float(r['elapsed_s'])].append((*box, r['vehicle_class'], r['track']))
                for label, (category, points) in ANCHORS[window].items():
                    allowed = ('bus', 'truck') if category == 'bus' else (category,)
                    for delta, px, py in points:
                        x, y = px * width / 581, py * height / 327
                        frame = min(range(len(saved['timeline'])), key=lambda i: abs(saved['timeline'][i]-start-delta))
                        elapsed = saved['timeline'][frame]
                        raw = containing_box((b for b in saved['predictions'][frame]
                                              if int(b[5]) in [CLASS_ID[name] for name in allowed]), x, y)
                        tracked = containing_box((b for b in observations[round(elapsed, 6)]
                                                  if b[5] in allowed), x, y)
                        audit.append(dict(window=window, label=label, detector=detector, tracker=tracker,
                                          elapsed_s=elapsed, x=round(x), y=round(y),
                                          detection_class=next((n for n, idx in CLASS_ID.items()
                                                                if raw and idx==int(raw[5])), ''),
                                          detection_confidence=round(raw[4], 3) if raw else '',
                                          track=tracked[6] if tracked else '',
                                          tracked_class=tracked[5] if tracked else ''))
    with (PILOT/'anchor_checks.csv').open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=list(audit[0]))
        writer.writeheader()
        writer.writerows(audit)


if __name__ == '__main__':
    main()
