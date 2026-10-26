"""Vertical structure in the background frame (poles, walls, gate posts, door frames).

World-vertical lines meet at the vertical vanishing point, which is fixed by focal
length, tilt and roll. Their image directions therefore constrain exactly the
parameters that vehicle boxes constrain weakly, and they are present in every view.
"""
import cv2
import numpy as np


def vertical_segments(img, min_len_frac=0.035, max_tilt_deg=30.0, max_n=400):
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    segs = cv2.createLineSegmentDetector().detect(g)[0]
    if segs is None:
        return np.zeros((0, 4))
    segs = segs.reshape(-1, 4)
    d = segs[:, 2:] - segs[:, :2]
    L = np.linalg.norm(d, axis=1)
    tilt = np.degrees(np.arctan2(np.abs(d[:, 0]), np.abs(d[:, 1])))
    keep = (L >= min_len_frac * g.shape[0]) & (tilt <= max_tilt_deg)
    segs, L = segs[keep], L[keep]
    order = np.argsort(-L)[:max_n]
    return segs[order]


def vertical_residuals(cam, segs):
    """Sine of the angle between each segment and the direction to the camera's vertical vanishing point."""
    if len(segs) == 0:
        return np.zeros(0)
    K = np.array([[cam.f, 0, cam.c[0]], [0, cam.f, cam.c[1]], [0, 0, 1.0]])
    vp = K @ cam.R() @ np.array([0, 0, 1.0])
    a = cam.undistort(segs[:, :2])
    b = cam.undistort(segs[:, 2:])
    mid = (a + b) / 2
    s = b - a
    d = vp[:2][None, :] - mid * vp[2]
    cross = s[:, 0] * d[:, 1] - s[:, 1] * d[:, 0]
    return cross / (np.linalg.norm(s, axis=1) * np.linalg.norm(d, axis=1) + 1e-9)
