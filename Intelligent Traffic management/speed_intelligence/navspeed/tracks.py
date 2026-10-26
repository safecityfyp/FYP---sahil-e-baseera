"""Load extraction outputs into per-track arrays and mark usable observations."""
import csv
import json
import os
from collections import defaultdict

import numpy as np

from .config import BODY_PRIORS, SPEED


class Track:
    def __init__(self, tid):
        self.tid = tid
        self.frames, self.t, self.boxes, self.conf, self.cls = [], [], [], [], []
        self.attrs = {}

    def finish(self):
        order = np.argsort(self.frames)
        self.frames = np.asarray(self.frames)[order]
        self.t = np.asarray(self.t, float)[order]
        self.boxes = np.asarray(self.boxes, float)[order]
        self.conf = np.asarray(self.conf, float)[order]
        cls = np.asarray(self.cls)[order]
        vals, counts = np.unique(cls, return_counts=True)
        self.label = str(vals[counts.argmax()])
        self.usable = np.ones(len(self.t), bool)
        return self

    @property
    def body(self):
        b = self.attrs.get("body")
        if self.label in ("motorcycle", "bicycle"):
            return self.label
        if b in ("motorcycle", "bicycle") or not b:
            return {"car": "sedan", "bus": "bus", "truck": "truck"}.get(self.label, "sedan")
        return b

    def dims(self):
        L, W, H, _ = BODY_PRIORS[self.body]
        return L, W, H


def load(out_dir):
    with open(os.path.join(out_dir, "meta.json")) as f:
        meta = json.load(f)
    tracks = {}
    with open(os.path.join(out_dir, "detections.csv")) as f:
        for r in csv.DictReader(f):
            tid = int(r["track"])
            tr = tracks.setdefault(tid, Track(tid))
            tr.frames.append(int(r["frame"]))
            tr.t.append(float(r["t"]))
            tr.boxes.append([float(r[k]) for k in ("x1", "y1", "x2", "y2")])
            tr.conf.append(float(r["conf"]))
            tr.cls.append(r["cls"])
    attr_path = os.path.join(out_dir, "tracks_enriched.csv")
    if os.path.exists(attr_path):
        with open(attr_path) as f:
            for r in csv.DictReader(f):
                if int(r["track"]) in tracks:
                    tracks[int(r["track"])].attrs = r
    tracks = {k: v.finish() for k, v in tracks.items() if len(v.t) >= 3}
    mark_usable(tracks, meta["width"], meta["height"])
    return meta, tracks


def mark_usable(tracks, W, H, cfg=SPEED):
    """Drop observations clipped by the frame edge or overlapped by another vehicle.
    A box cut by an edge or another vehicle does not show the vehicle's true extent."""
    m = cfg["edge_margin"]
    by_frame = defaultdict(list)
    for tr in tracks.values():
        b = tr.boxes
        clipped = (b[:, 0] < m * W) | (b[:, 1] < m * H) | (b[:, 2] > (1 - m) * W) | (b[:, 3] > (1 - m) * H)
        tr.usable &= ~clipped
        for i, fr in enumerate(tr.frames):
            by_frame[fr].append((tr, i))
    for items in by_frame.values():
        if len(items) < 2:
            continue
        boxes = np.array([tr.boxes[i] for tr, i in items])
        x1 = np.maximum(boxes[:, None, 0], boxes[None, :, 0])
        y1 = np.maximum(boxes[:, None, 1], boxes[None, :, 1])
        x2 = np.minimum(boxes[:, None, 2], boxes[None, :, 2])
        y2 = np.minimum(boxes[:, None, 3], boxes[None, :, 3])
        inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
        area = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
        np.fill_diagonal(inter, 0)
        # a rider's box sits inside the motorcycle's; ignore overlaps between a bike and a tiny box
        frac = (inter / area[:, None]).max(1)
        for (tr, i), fr_ in zip(items, frac):
            if fr_ > cfg["occlusion_iou"]:
                tr.usable[i] = False
