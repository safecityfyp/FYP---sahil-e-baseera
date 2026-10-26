import unittest

import numpy as np

from navspeed.camera import Camera
from navspeed.speed import measure_all, rts_smooth, tag
from navspeed.tracks import mark_usable
from tests.test_calibration import synthetic_tracks


class SpeedTest(unittest.TestCase):
    def test_smoother_recovers_constant_speed(self):
        t = np.arange(0, 3, 0.08)
        z = 5 + 10 * t + np.random.default_rng(0).normal(0, 0.2, len(t))
        _, v, _ = rts_smooth(t, z, np.full(len(t), 0.2), 2.0)
        self.assertLess(abs(np.median(v) - 10), 0.3)

    def test_measure_all_with_true_camera(self):
        cam = Camera(1920, 1080, f=1400, pitch=np.radians(22), roll=0.0, h=7.0)
        tracks = synthetic_tracks(cam, noise_px=1.0)
        mark_usable(tracks, 1920, 1080)
        cal = dict(x=[cam.f / 1920, cam.pitch, cam.roll, cam.h], camera=cam.to_dict(), samples=[])
        rows = [r for r in measure_all(cal, tracks, 1920, 1080) if r.get("measurable")]
        self.assertGreater(len(rows), 10)
        errs = [r["speed_kmh"] / (tracks[r["track"]].truth["speed"] * 3.6) - 1 for r in rows]
        self.assertLess(abs(np.median(errs)), 0.03)

    def test_tags(self):
        self.assertEqual(tag(36, 3), "Over 30")
        self.assertEqual(tag(32, 3), "Possibly over 30")
        self.assertEqual(tag(27, 3), "")


if __name__ == "__main__":
    unittest.main()
