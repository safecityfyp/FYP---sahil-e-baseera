import unittest

import numpy as np

from navspeed.calibrate import calibrate, project_boxes, track_positions
from navspeed.camera import Camera
from navspeed.config import BODY_PRIORS
from navspeed.tracks import Track


def synthetic_tracks(cam, n=30, seed=1, noise_px=1.5, fps=12.5):
    rng = np.random.default_rng(seed)
    bodies = ["small hatchback", "sedan", "suv"]
    tracks = {}
    for k in range(n):
        body = bodies[k % 3]
        L, W, H, sl = BODY_PRIORS[body]
        L = L + rng.normal(0, sl * 0.5)
        lane_x = rng.choice([-3.5, 0.0, 3.5]) + rng.normal(0, 0.3)
        heading = np.pi / 2 + rng.normal(0, 0.05) + (np.pi if rng.random() < 0.5 else 0)
        v = rng.uniform(6, 14)
        y0 = rng.uniform(8, 20)
        t = np.arange(0, 3.0, 1 / fps)
        y = y0 + t * v * np.sin(heading) + (25 if np.sin(heading) < 0 else 0)
        x = lane_x + t * v * np.cos(heading)
        dims = np.tile([L, W, H], (len(t), 1))
        boxes = project_boxes(cam, np.stack([x, y], 1), np.full(len(t), heading), dims)
        boxes += rng.normal(0, noise_px, boxes.shape)
        ok = np.isfinite(boxes).all(1) & (boxes[:, 0] > 0) & (boxes[:, 2] < cam.width) & (boxes[:, 3] < cam.height)
        if ok.sum() < 6:
            continue
        tr = Track(k)
        tr.frames, tr.t, tr.boxes = list(range(k * 1000, k * 1000 + ok.sum())), list(t[ok]), list(boxes[ok])
        tr.conf, tr.cls = [0.9] * ok.sum(), ["car"] * ok.sum()
        tr.attrs = {"body": body}
        tr.truth = dict(speed=v, x=x[ok], y=y[ok])
        tracks[k] = tr.finish()
    return tracks


class CalibrationTest(unittest.TestCase):
    def test_recovers_height_and_speed(self):
        true = Camera(1920, 1080, f=1400, pitch=np.radians(22), roll=np.radians(1.5), h=7.0)
        tracks = synthetic_tracks(true)
        cal = calibrate(tracks, 1920, 1080, n_boot=3, log=lambda *a: None)
        x = cal["x"]
        self.assertAlmostEqual(x[3], 7.0, delta=0.9)
        cam = Camera(1920, 1080, x[0] * 1920, x[1], x[2], x[3])
        errs = []
        for tr in tracks.values():
            xy, _, _ = track_positions(cam, tr)
            d = np.linalg.norm(np.diff(xy, axis=0), axis=1).sum()
            errs.append(d / (tr.t[-1] - tr.t[0]) / tr.truth["speed"] - 1)
        self.assertLess(abs(np.median(errs)), 0.08)


if __name__ == "__main__":
    unittest.main()
