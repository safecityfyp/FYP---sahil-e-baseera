"""Has the camera moved? Compare a video's background frame with the camera's reference frame.

A stored calibration is reused only while the static scene lines up with the reference.
ORB features on the static background, a RANSAC homography, and the median shift of the
image corners under it; a shift above the limit means the camera was bumped, zoomed or
repointed, and the camera is recalibrated from the new video.
"""
import cv2
import numpy as np


def view_shift(reference, current, max_side=1280):
    def prep(img):
        s = max_side / max(img.shape[:2])
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
        return cv2.resize(g, None, fx=s, fy=s) if s < 1 else g, min(1.0, s)

    a, sa = prep(reference)
    b, sb = prep(current)
    orb = cv2.ORB_create(4000)
    ka, da = orb.detectAndCompute(a, None)
    kb, db = orb.detectAndCompute(b, None)
    if da is None or db is None or len(ka) < 50 or len(kb) < 50:
        return dict(ok=False, reason="too few features")
    matches = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True).match(da, db)
    if len(matches) < 30:
        return dict(ok=False, reason="too few matches")
    pa = np.float32([ka[m.queryIdx].pt for m in matches]) / sa
    pb = np.float32([kb[m.trainIdx].pt for m in matches]) / sb
    Hm, inl = cv2.findHomography(pa, pb, cv2.RANSAC, 4.0)
    if Hm is None:
        return dict(ok=False, reason="no consistent motion")
    h, w = reference.shape[:2]
    corners = np.float32([[0, 0], [w, 0], [w, h], [0, h]])[:, None]
    moved = cv2.perspectiveTransform(corners, Hm)[:, 0] - corners[:, 0]
    shift = float(np.median(np.linalg.norm(moved, axis=1)))
    return dict(ok=True, shift_px=shift, shift_frac=shift / np.hypot(w, h), inliers=int(inl.sum()), matches=len(matches))


def needs_recalibration(reference, current, limit_frac=0.004):
    r = view_shift(reference, current)
    return (not r["ok"]) or r["shift_frac"] > limit_frac, r
