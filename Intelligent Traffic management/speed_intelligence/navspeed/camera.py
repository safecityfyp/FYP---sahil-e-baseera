"""Pinhole camera over a ground plane, with one-parameter division lens distortion.

World frame: X right, Y forward along the camera's ground heading, Z up; the
ground is Z = 0 and the camera sits at (0, 0, h). Camera frame: x right, y down,
z forward. Parameters: focal length f (px), pitch (down tilt, rad), roll (rad),
height h (m), distortion k (division model on radius normalised by the half-diagonal).
"""
from dataclasses import asdict, dataclass

import numpy as np


@dataclass
class Camera:
    width: int
    height: int
    f: float
    pitch: float
    roll: float
    h: float
    k: float = 0.0

    @property
    def c(self):
        return np.array([self.width / 2.0, self.height / 2.0])

    @property
    def r0(self):
        return 0.5 * np.hypot(self.width, self.height)

    def R(self):
        """World-to-camera rotation."""
        R0 = np.array([[1.0, 0, 0], [0, 0, -1.0], [0, 1.0, 0]])
        ct, st = np.cos(self.pitch), np.sin(self.pitch)
        Rx = np.array([[1.0, 0, 0], [0, ct, -st], [0, st, ct]])
        cr, sr = np.cos(self.roll), np.sin(self.roll)
        Rz = np.array([[cr, -sr, 0], [sr, cr, 0], [0, 0, 1.0]])
        return Rz @ Rx @ R0

    # --- lens -----------------------------------------------------------
    def undistort(self, uv):
        """Distorted pixels -> ideal pinhole pixels (division model)."""
        uv = np.asarray(uv, dtype=float)
        if self.k == 0:
            return uv
        d = (uv - self.c) / self.r0
        r2 = (d ** 2).sum(-1, keepdims=True)
        return self.c + self.r0 * d / (1 + self.k * r2)

    def distort(self, uv):
        """Ideal pixels -> distorted pixels (inverse of undistort, solved per point)."""
        uv = np.asarray(uv, dtype=float)
        if self.k == 0:
            return uv
        u = (uv - self.c) / self.r0
        ru = np.linalg.norm(u, axis=-1, keepdims=True)
        # ru = rd / (1 + k rd^2)  ->  k ru rd^2 - rd + ru = 0
        with np.errstate(invalid="ignore", divide="ignore"):
            disc = np.clip(1 - 4 * self.k * ru ** 2, 0, None)
            rd = np.where(np.abs(self.k * ru) < 1e-12, ru, (1 - np.sqrt(disc)) / (2 * self.k * ru))
            scale = np.where(ru > 0, rd / ru, 1.0)
        return self.c + self.r0 * u * scale

    # --- geometry -------------------------------------------------------
    def project(self, Xw, distort=True):
        """Xw (..., 3) world points -> (..., 2) pixels, and depth."""
        Xc = (np.asarray(Xw) - np.array([0, 0, self.h])) @ self.R().T
        z = Xc[..., 2]
        uv = self.f * Xc[..., :2] / np.maximum(z[..., None], 1e-6) + self.c
        return (self.distort(uv) if distort else uv), z

    def ground(self, uv, undistort=True):
        """Pixels -> ground points (X, Y). NaN above the horizon."""
        uv = self.undistort(uv) if undistort else np.asarray(uv, dtype=float)
        d = np.concatenate([(uv - self.c) / self.f, np.ones(uv.shape[:-1] + (1,))], -1)
        dw = d @ self.R()  # camera ray in world: R^T d
        with np.errstate(invalid="ignore", divide="ignore"):
            t = np.where(dw[..., 2] < -1e-9, -self.h / dw[..., 2], np.nan)
        return np.stack([t * dw[..., 0], t * dw[..., 1]], -1)

    def ground_sensitivity(self, uv):
        """Metres of ground displacement per pixel at uv (largest of the two image axes)."""
        uv = np.asarray(uv, dtype=float)
        g0 = self.ground(uv)
        gx = self.ground(uv + np.array([1.0, 0]))
        gy = self.ground(uv + np.array([0, 1.0]))
        return np.maximum(np.linalg.norm(gx - g0, axis=-1), np.linalg.norm(gy - g0, axis=-1))

    def horizon_v(self):
        """Image row of the horizon at the image centre column (approximate, ignores roll)."""
        return self.c[1] - self.f * np.tan(self.pitch)

    def to_dict(self):
        return {k: float(v) if isinstance(v, (float, np.floating)) else v for k, v in asdict(self).items()}

    @classmethod
    def from_vector(cls, width, height, x, k=0.0):
        f, pitch, roll, h = x
        return cls(width, height, float(f), float(pitch), float(roll), float(h), float(k))


def box_corners(x, y, heading, L, W, H):
    """8 corners (N, 8, 3) of oriented boxes standing on the ground, centred at (x, y)."""
    x, y, heading = np.broadcast_arrays(np.asarray(x, float), np.asarray(y, float), np.asarray(heading, float))
    L, W, H = (np.broadcast_to(np.asarray(v, float), x.shape) for v in (L, W, H))
    c, s = np.cos(heading), np.sin(heading)
    sx = np.array([1, 1, -1, -1, 1, 1, -1, -1]) * 0.5
    sy = np.array([1, -1, -1, 1, 1, -1, -1, 1]) * 0.5
    sz = np.array([0, 0, 0, 0, 1, 1, 1, 1])
    lx = sx[None] * L[..., None]
    wy = sy[None] * W[..., None]
    X = x[..., None] + c[..., None] * lx - s[..., None] * wy
    Y = y[..., None] + s[..., None] * lx + c[..., None] * wy
    Z = sz[None] * H[..., None]
    return np.stack([X, Y, Z], -1)
