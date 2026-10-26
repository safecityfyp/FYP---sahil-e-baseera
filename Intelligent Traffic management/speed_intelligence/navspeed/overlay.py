"""Calibration check image: a metric ground grid and track footprints drawn on the background."""
import cv2
import numpy as np

from .camera import box_corners


def grid_overlay(img, cam, step=2.0, extent=40.0, tracks=None):
    out = img.copy()
    xs = np.arange(-extent, extent + 1e-6, step)
    ys = np.arange(1.0, 2 * extent, step)
    for x in xs:
        pts = np.stack([np.full_like(ys, x), ys, np.zeros_like(ys)], 1)
        uv, z = cam.project(pts)
        uv = uv[z > 0.5]
        cv2.polylines(out, [uv.astype(np.int32)], False, (0, 255, 255) if abs(x) < 1e-6 else (0, 200, 0), 1)
    for y in ys:
        pts = np.stack([xs, np.full_like(xs, y), np.zeros_like(xs)], 1)
        uv, z = cam.project(pts)
        uv = uv[z > 0.5]
        col = (0, 0, 255) if int(round(y)) % 10 == 0 else (0, 200, 0)
        cv2.polylines(out, [uv.astype(np.int32)], False, col, 2 if col == (0, 0, 255) else 1)
        if len(uv) and int(round(y)) % 10 == 0:
            cv2.putText(out, f"{y:.0f} m", tuple(int(v) for v in uv[len(uv) // 2]), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 255), 2)
    for xy, heading, dims, colour in tracks or []:
        for (x, y), h in zip(xy[::4], heading[::4]):
            if not np.isfinite([x, y, h]).all():
                continue
            c = box_corners(np.array([x]), np.array([y]), np.array([h]), dims[0], dims[1], dims[2])[0]
            uv, z = cam.project(c)
            if (z <= 0).any():
                continue
            uv = uv.astype(np.int32)
            cv2.polylines(out, [uv[:4]], True, colour, 2)
            cv2.polylines(out, [uv[4:]], True, colour, 1)
    return out
