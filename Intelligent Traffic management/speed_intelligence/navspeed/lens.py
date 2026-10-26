"""Lens distortion from straight structures (plumb-line method) on the background frame.

Long edges of kerbs, poles, lane lines and buildings are straight in the world. The
division-model coefficient k that makes most of them straight is the lens estimate.
Curved structures (canopies, roundabouts) are handled by scoring only the straightest
half of the edge chains.
"""
import cv2
import numpy as np

from .camera import Camera


def edge_chains(img, min_frac=0.12):
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    g = cv2.GaussianBlur(g, (5, 5), 1.2)
    e = cv2.Canny(g, 60, 160)
    contours, _ = cv2.findContours(e, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    diag = np.hypot(*img.shape[:2])
    chains = []
    for c in contours:
        p = c[:, 0, :].astype(float)
        # Canny contours run out and back along the edge; keep one direction
        p = p[: max(2, len(p) // 2)]
        span = np.linalg.norm(p[-1] - p[0])
        if span >= min_frac * diag:
            chains.append(p[:: max(1, len(p) // 60)])
    return chains


def straightness(points):
    """RMS distance (px) of points from their best-fit line."""
    c = points - points.mean(0)
    s = np.linalg.svd(c, compute_uv=False)
    return s[-1] / np.sqrt(len(points))


def estimate_k(img, ks=np.linspace(-0.45, 0.25, 36), keep=0.5):
    h, w = img.shape[:2]
    chains = edge_chains(img)
    if len(chains) < 6:
        return 0.0, dict(chains=len(chains), reason="too few long edges")
    scores = []
    for k in ks:
        cam = Camera(w, h, 1000, 0.3, 0, 5, float(k))
        r = np.array([straightness(cam.undistort(p)) for p in chains])
        r = np.sort(r)[: max(3, int(len(r) * keep))]
        scores.append(r.mean())
    scores = np.array(scores)
    i = int(scores.argmin())
    # refine with a parabola through the best and its neighbours
    k = ks[i]
    if 0 < i < len(ks) - 1:
        a, b, c = scores[i - 1], scores[i], scores[i + 1]
        den = a - 2 * b + c
        if den > 0:
            k = ks[i] + 0.5 * (a - c) / den * (ks[1] - ks[0])
    gain = float(scores[np.argmin(np.abs(ks))] / max(scores[i], 1e-6))
    # only accept a correction that clearly straightens the scene
    if gain < 1.15:
        return 0.0, dict(chains=len(chains), gain=gain, reason="no clear improvement")
    return float(k), dict(chains=len(chains), gain=gain, best_rms_px=float(scores[i]))
