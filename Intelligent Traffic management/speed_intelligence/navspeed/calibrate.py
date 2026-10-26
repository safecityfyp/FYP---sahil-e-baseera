"""Automatic camera calibration from ordinary traffic.

Every moving vehicle is a 3D box of roughly known size (from its body type)
standing on the road and pointing where it drives. For a candidate camera
(focal length, tilt, roll, height) each detection is explained by the best box
position; what cannot be explained (box width and height mismatch across many
vehicles at different distances and headings) scores the camera. This is the
dimension-prior reprojection approach (Revaud and Humenberger, ICCV 2021;
Sochor et al., 3D-model alignment, CVIU 2017) with robust fitting and a
track-level bootstrap for uncertainty.
"""
import json

import numpy as np
from scipy.optimize import least_squares

from .camera import Camera, box_corners
from .lines import vertical_residuals

CAR_BODIES = ("small hatchback", "sedan", "suv", "pickup truck", "van")


# ---------------------------------------------------------------------------
# Box fitting shared with the speed stage
# ---------------------------------------------------------------------------
def project_boxes(cam, xy, heading, dims):
    corners = box_corners(xy[:, 0], xy[:, 1], heading, dims[:, 0], dims[:, 1], dims[:, 2])
    uv, z = cam.project(corners)
    bad = (z <= 0.1).any(-1)
    bb = np.stack([uv[..., 0].min(-1), uv[..., 1].min(-1), uv[..., 0].max(-1), uv[..., 1].max(-1)], -1)
    bb[bad] = np.nan
    return bb


def fit_positions(cam, boxes, heading, dims, xy0=None, iters=8):
    """Gauss-Newton on (x, y) per observation so the projected box matches the detection.
    Returns xy (N,2) and normalised residuals (N,4)."""
    n = len(boxes)
    scale = np.maximum(boxes[:, 3] - boxes[:, 1], 4.0)[:, None]
    if xy0 is None:
        bc = np.stack([(boxes[:, 0] + boxes[:, 2]) / 2, boxes[:, 3]], -1)
        xy0 = cam.ground(bc)
        # the box bottom is the nearest corner; the box centre lies about half a length further
        rng = np.linalg.norm(xy0, axis=1, keepdims=True)
        xy0 = xy0 * (1 + 0.5 * dims[:, :1] / np.maximum(rng, 1.0))
    xy = np.where(np.isfinite(xy0), xy0, np.array([0.0, 30.0]))
    eps = 0.05
    for _ in range(iters):
        r0 = (project_boxes(cam, xy, heading, dims) - boxes) / scale
        rx = (project_boxes(cam, xy + [eps, 0], heading, dims) - boxes) / scale
        ry = (project_boxes(cam, xy + [0, eps], heading, dims) - boxes) / scale
        J = np.stack([(rx - r0) / eps, (ry - r0) / eps], -1)  # N,4,2
        ok = np.isfinite(r0).all(1) & np.isfinite(J).all((1, 2))
        JtJ = np.einsum("nki,nkj->nij", J[ok], J[ok]) + 1e-6 * np.eye(2)
        Jtr = np.einsum("nki,nk->ni", J[ok], r0[ok])
        step = np.linalg.solve(JtJ, Jtr[..., None])[..., 0]
        rng = np.linalg.norm(xy[ok], axis=1, keepdims=True)
        step = np.clip(step, -0.3 * rng - 2, 0.3 * rng + 2)
        xy[ok] -= step
        xy[~ok] = np.nan
    res = (project_boxes(cam, xy, heading, dims) - boxes) / scale
    return xy, res


def motion_heading(t, xy, window=0.8, min_move=0.6, group=None):
    """Heading of motion at each sample from a local linear fit; NaN where the vehicle barely moves.
    group: optional track id per sample so several tracks are handled in one call."""
    t = np.asarray(t, float)
    fin = np.isfinite(xy).all(1)
    tt = t[None, :] - t[:, None]
    w = (np.abs(tt) <= window) & fin[None, :]
    if group is not None:
        w &= group[None, :] == group[:, None]
    w = w.astype(float)
    n = w.sum(1)
    X = np.where(fin, xy[:, 0], 0.0)
    Y = np.where(fin, xy[:, 1], 0.0)
    with np.errstate(invalid="ignore", divide="ignore"):
        mt = (w * tt).sum(1) / n
        dt_ = tt - mt[:, None]
        var = (w * dt_ ** 2).sum(1)
        vx = (w * dt_ * X[None, :]).sum(1) / var
        vy = (w * dt_ * Y[None, :]).sum(1) / var
        span = np.where(w > 0, tt, np.nan)
        span = np.nanmax(span, 1) - np.nanmin(span, 1)
    hd = np.arctan2(vy, vx)
    ok = (n >= 3) & np.isfinite(hd) & (np.hypot(vx, vy) * span >= min_move)
    return np.where(ok, hd, np.nan)


def track_positions(cam, tr, idx=None, passes=2):
    """Fitted box centres for a track's observations, with heading from its own motion."""
    idx = np.arange(len(tr.t)) if idx is None else idx
    boxes = tr.boxes[idx]
    dims = np.tile(np.array(tr.dims(), float), (len(idx), 1))
    bc = np.stack([(boxes[:, 0] + boxes[:, 2]) / 2, boxes[:, 3]], -1)
    xy = cam.ground(bc)
    heading = motion_heading(tr.t[idx], xy)
    res = np.full((len(idx), 4), np.nan)
    for _ in range(passes):
        hd = heading.copy()
        good = np.isfinite(hd)
        if not good.any():
            return xy, heading, res
        # fill headings of slow samples from the nearest moving sample
        hd[~good] = np.interp(np.flatnonzero(~good), np.flatnonzero(good), np.unwrap(hd[good]))
        xy, res = fit_positions(cam, boxes, hd, dims)
        heading = motion_heading(tr.t[idx], xy)
    return xy, heading, res


# ---------------------------------------------------------------------------
# Calibration
# ---------------------------------------------------------------------------
def select_observations(tracks, W, H, per_track=16, min_h=24, min_conf=0.5):
    sel = []
    for tr in tracks.values():
        if tr.label not in ("car", "truck", "bus") or tr.body not in CAR_BODIES:
            continue
        b = tr.boxes
        ok = tr.usable & (tr.conf >= min_conf) & ((b[:, 3] - b[:, 1]) >= min_h)
        idx = np.flatnonzero(ok)
        if len(idx) < 4:
            continue
        # needs image motion: bottom centre must travel at least one box height
        bc = np.stack([(b[idx, 0] + b[idx, 2]) / 2, b[idx, 3]], -1)
        if np.linalg.norm(bc[-1] - bc[0]) < np.median(b[idx, 3] - b[idx, 1]):
            continue
        if len(idx) > per_track:
            idx = idx[np.linspace(0, len(idx) - 1, per_track).round().astype(int)]
        sel.append((tr, idx))
    return sel


class Problem:
    """All selected observations stacked so one camera evaluation is a few array operations."""

    def __init__(self, sel, W, H, k=0.0, verticals=None, w_vertical=1.0):
        self.sel, self.W, self.H, self.k = sel, W, H, k
        self.verticals = np.zeros((0, 4)) if verticals is None else verticals
        self.w_vertical = w_vertical
        self.boxes = np.concatenate([tr.boxes[idx] for tr, idx in sel])
        self.t = np.concatenate([tr.t[idx] for tr, idx in sel])
        self.group = np.concatenate([np.full(len(idx), j) for j, (_, idx) in enumerate(sel)])
        self.dims = np.concatenate([np.tile(np.array(tr.dims(), float), (len(idx), 1)) for tr, idx in sel])

    def cam(self, x):
        return Camera(self.W, self.H, x[0] * self.W, x[1], x[2], x[3], self.k)

    def positions(self, cam, passes=2):
        b = self.boxes
        xy = cam.ground(np.stack([(b[:, 0] + b[:, 2]) / 2, b[:, 3]], -1))
        hd = motion_heading(self.t, xy, group=self.group)
        res = np.full((len(b), 4), np.nan)
        for _ in range(passes):
            fill = hd.copy()
            for g in np.unique(self.group):
                m = self.group == g
                good = np.isfinite(hd[m])
                if good.any() and not good.all():
                    sub = fill[m]
                    sub[~good] = np.interp(np.flatnonzero(~good), np.flatnonzero(good), np.unwrap(hd[m][good]))
                    fill[m] = sub
            fill = np.where(np.isfinite(fill), fill, np.pi / 2)
            xy, res = fit_positions(cam, b, fill, self.dims)
            hd = motion_heading(self.t, xy, group=self.group)
        return xy, hd, res

    def residuals(self, x, subset=None):
        _, hd, res = self.positions(self.cam(x))
        res = np.where(np.isfinite(res), res, 2.0)  # unexplained boxes cost a fixed penalty
        res[~np.isfinite(hd)] *= 0.5
        if subset is not None:
            res = res[np.isin(self.group, list(subset))]
        vert = self.w_vertical * vertical_residuals(self.cam(x), self.verticals)
        return np.concatenate([res.ravel(), vert])


BOUNDS = ([0.3, 0.02, -0.25, 2.0], [3.0, 1.45, 0.25, 30.0])


def solve(problem, x0, subset=None, max_nfev=60):
    r = least_squares(lambda x: problem.residuals(x, subset), x0, bounds=BOUNDS, loss="soft_l1",
                      f_scale=0.08, x_scale=[0.2, 0.1, 0.05, 2.0], diff_step=1e-3, max_nfev=max_nfev)
    return r


def calibrate(tracks, W, H, k=0.0, n_boot=20, seed=0, log=print, verticals=None):
    sel = select_observations(tracks, W, H)
    log(f"calibration: {len(sel)} car tracks, {sum(len(i) for _, i in sel)} observations")
    if len(sel) < 5:
        return None
    prob = Problem(sel, W, H, k, verticals)
    log(f"vertical structure: {len(prob.verticals)} segments")
    # coarse multi-start over focal length, tilt and height, using a third of the tracks for speed
    rng = np.random.default_rng(seed)
    sub = set(rng.choice(len(sel), size=min(len(sel), 40), replace=False).tolist())
    starts = [[fw, np.radians(p), 0.0, h] for fw in (0.6, 0.9, 1.4) for p in (8, 18, 32, 50) for h in (4.0, 7.0, 11.0)]
    scored = []
    for x0 in starts:
        r = solve(prob, np.array(x0), sub, max_nfev=15)
        scored.append((r.cost, r.x))
    scored.sort(key=lambda s: s[0])
    best = None
    for _, x0 in scored[:3]:
        r = solve(prob, x0, None, max_nfev=80)
        if best is None or r.cost < best.cost:
            best = r
    x = best.x
    res = prob.residuals(x)
    log(f"best camera f={x[0] * W:.0f}px pitch={np.degrees(x[1]):.1f} roll={np.degrees(x[2]):.1f} h={x[3]:.2f}m "
        f"median |res|={np.median(np.abs(res)):.3f}")
    # track-level bootstrap for parameter uncertainty
    samples = []
    for b in range(n_boot):
        pick = rng.choice(len(sel), size=len(sel), replace=True)
        vb = prob.verticals[rng.choice(len(prob.verticals), size=len(prob.verticals), replace=True)] if len(prob.verticals) else None
        boot = Problem([sel[i] for i in pick], W, H, k, vb)
        rb = solve(boot, x, None, max_nfev=25)
        samples.append(rb.x.tolist())
    samples = np.array(samples)
    cam = prob.cam(x)
    vres = vertical_residuals(cam, prob.verticals)
    return dict(camera=cam.to_dict(), x=x.tolist(), cost=float(best.cost), n_tracks=len(sel),
                n_verticals=len(prob.verticals),
                vertical_median_deg=float(np.degrees(np.arcsin(np.clip(np.median(np.abs(vres)), 0, 1)))) if len(vres) else None,
                n_obs=int(sum(len(i) for _, i in sel)), median_abs_residual=float(np.median(np.abs(res))),
                samples=samples.tolist(),
                spread=dict(f_px=float(samples[:, 0].std() * W), pitch_deg=float(np.degrees(samples[:, 1].std())),
                            roll_deg=float(np.degrees(samples[:, 2].std())), h_m=float(samples[:, 3].std()),
                            h_rel=float(samples[:, 3].std() / x[3])))


def quality(cal):
    """Quality gate: a calibration that hit a search bound, needs an implausible roll, or is
    unstable under resampling is not trusted for speed (the camera stays tracking-only)."""
    x, lo, hi = np.array(cal["x"]), np.array(BOUNDS[0]), np.array(BOUNDS[1])
    reasons = []
    names = ("focal length", "tilt", "roll", "height")
    for i in range(4):
        if x[i] - lo[i] < 0.003 * (hi[i] - lo[i]) or hi[i] - x[i] < 0.003 * (hi[i] - lo[i]):
            reasons.append(f"{names[i]} at search limit")
    if abs(np.degrees(x[2])) > 12:
        reasons.append("roll above 12 degrees")
    if cal.get("spread", {}).get("h_rel", 0) > 0.10:
        reasons.append("height unstable under resampling (>10%)")
    if cal.get("n_tracks", 10) < 10:
        reasons.append("fewer than 10 moving cars")
    return dict(passed=not reasons, reasons=reasons)


def save(cal, path):
    with open(path, "w") as f:
        json.dump(cal, f, indent=1)
