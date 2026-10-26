"""Speed from tracks: fitted ground positions, a constant-acceleration RTS smoother,
measurement-zone and occlusion gating, calibration-propagated error bars and
the 30 km/h monitoring tag."""
import numpy as np

from .calibrate import track_positions
from .camera import Camera
from .config import SPEED


def rts_smooth(t, z, sigma_z, accel_sigma):
    """Constant-acceleration Kalman filter + Rauch-Tung-Striebel smoother on one axis.
    Returns smoothed position, velocity and velocity variance at each sample."""
    n = len(t)
    x = np.array([z[0], 0.0, 0.0])
    P = np.diag([sigma_z[0] ** 2, 15.0 ** 2, 5.0 ** 2])
    xs, Ps, xp_all, Pp_all, F_all = [], [], [], [], []
    H = np.array([[1.0, 0, 0]])
    skipped = 0
    for i in range(n):
        dt = t[i] - t[i - 1] if i else 0.0
        F = np.array([[1, dt, 0.5 * dt * dt], [0, 1, dt], [0, 0, 1]])
        G = np.array([[dt ** 3 / 6], [dt ** 2 / 2], [dt]])
        Q = (G @ G.T) * accel_sigma ** 2 / max(dt, 1e-3) if dt else np.zeros((3, 3))
        xp, Pp = F @ x, F @ P @ F.T + Q
        S = (H @ Pp @ H.T)[0, 0] + sigma_z[i] ** 2
        innov = z[i] - xp[0]
        if i > 2 and abs(innov) > 4.0 * np.sqrt(S) and skipped < 2:
            x, P = xp, Pp  # a one-off jump (bad box): coast over it; a lasting change is followed
            skipped += 1
        else:
            skipped = 0
            K = (Pp @ H.T)[:, 0] / S
            x = xp + K * innov
            P = (np.eye(3) - np.outer(K, H[0])) @ Pp
        xs.append(x); Ps.append(P); xp_all.append(xp); Pp_all.append(Pp); F_all.append(F)
    for i in range(n - 2, -1, -1):
        C = Ps[i] @ F_all[i + 1].T @ np.linalg.inv(Pp_all[i + 1])
        xs[i] = xs[i] + C @ (xs[i + 1] - xp_all[i + 1])
        Ps[i] = Ps[i] + C @ (Ps[i + 1] - Pp_all[i + 1]) @ C.T
    xs, Ps = np.array(xs), np.array(Ps)
    return xs[:, 0], xs[:, 1], Ps[:, 1, 1]


def shape_consistent(t, boxes, window=0.6, shrink=0.88):
    """False where a box is suddenly smaller than its neighbours in time: a tree, sign or
    bush is covering part of the vehicle, so the box no longer shows where it stands."""
    w = boxes[:, 2] - boxes[:, 0]
    h = boxes[:, 3] - boxes[:, 1]
    ok = np.ones(len(t), bool)
    for i in range(len(t)):
        m = np.abs(t - t[i]) <= window
        if m.sum() >= 3:
            ok[i] = (w[i] >= shrink * np.median(w[m])) and (h[i] >= shrink * np.median(h[m]))
    return ok


def track_speed(cam, tr, cfg=SPEED):
    """Speed of one track under one camera. Returns dict or None when the pass is not measurable."""
    b = tr.boxes
    # vehicles entering or leaving the view are only partly visible for a moment
    settled = (tr.t >= tr.t[0] + cfg["edge_time_s"]) & (tr.t <= tr.t[-1] - cfg["edge_time_s"])
    idx = np.flatnonzero(tr.usable & (tr.conf >= 0.3) & settled & shape_consistent(tr.t, b))
    if len(idx) < 5:
        return None
    bc = np.stack([(b[idx, 0] + b[idx, 2]) / 2, b[idx, 3]], -1)
    sens = cam.ground_sensitivity(bc)
    in_zone = np.isfinite(sens) & (sens <= cfg["max_ground_px_metres"])
    idx, sens = idx[in_zone], sens[in_zone]
    if len(idx) < 5:
        return None
    xy, hd, res = track_positions(cam, tr, idx)
    # a box the 3D vehicle model cannot explain is a bad detection or a hidden part of the vehicle
    rmax = np.nanmax(np.abs(res), 1)
    fit_ok = np.isfinite(xy).all(1) & (rmax < max(cfg["max_fit_residual"], 2.0 * np.nanmedian(rmax)))
    idx, xy, sens = idx[fit_ok], xy[fit_ok], sens[fit_ok]
    if len(idx) < 5:
        return None
    t = tr.t[idx]
    dur = t[-1] - t[0]
    # detector box jitter of about 2 px, expressed on the ground, plus a floor for box-fit error
    sz = 2.0 * sens + 0.10
    px, vx, pvx = rts_smooth(t, xy[:, 0], sz, cfg["accel_sigma"])
    py, vy, pvy = rts_smooth(t, xy[:, 1], sz, cfg["accel_sigma"])
    v = np.hypot(vx, vy)
    path = np.hypot(np.diff(px), np.diff(py)).sum()
    if dur < cfg["min_track_duration_s"] or path < cfg["min_track_distance_m"]:
        return dict(measurable=False, distance_m=float(path), duration_s=float(dur))
    mean = path / dur
    # measurement part of the error: end-point position uncertainty over the duration
    sig_meas = np.sqrt(sz[0] ** 2 + sz[-1] ** 2) / dur * 0.5
    win = max(1, int(round(1.0 / np.median(np.diff(t)))))
    peak = max(np.mean(v[i:i + win]) for i in range(max(1, len(v) - win + 1)))
    return dict(measurable=True, speed_ms=float(mean), peak_1s_ms=float(peak), distance_m=float(path),
                duration_s=float(dur), t0=float(t[0]), t1=float(t[-1]), n=len(idx), sigma_meas_ms=float(sig_meas),
                times=t, v=v, xy=np.stack([px, py], 1))


def measure_all(cal, tracks, W, H, n_samples=12, cfg=SPEED, min_plate_conf=0.5):
    """Speed for every track, with calibration uncertainty from the bootstrap samples.
    A camera whose calibration fails the quality gate gives tracks but no speeds."""
    from .calibrate import quality
    gate = quality(cal)
    cam = Camera.from_vector(W, H, [cal["x"][0] * W, *cal["x"][1:]], cal["camera"].get("k", 0.0))
    samples = [Camera.from_vector(W, H, [s[0] * W, *s[1:]], cal["camera"].get("k", 0.0))
               for s in cal.get("samples", [])[:n_samples]]
    out = []
    for tr in tracks.values():
        r = track_speed(cam, tr, cfg)
        if r is None:
            continue
        pc = float(tr.attrs.get("plate_conf") or 0)
        row = dict(track=tr.tid, cls=tr.label, body=tr.body, colour=tr.attrs.get("colour"),
                   plate=(tr.attrs.get("plate") or None) if pc >= min_plate_conf else None,
                   plate_raw=tr.attrs.get("plate") or None, plate_conf=pc,
                   t0=float(tr.t[0]), t1=float(tr.t[-1]), measurable=r["measurable"] and gate["passed"],
                   distance_m=round(r["distance_m"], 2), duration_s=round(r["duration_s"], 2))
        if r["measurable"] and gate["passed"]:
            alt = []
            for c in samples:
                rs = track_speed(c, tr, cfg)
                if rs and rs.get("measurable"):
                    alt.append(rs["speed_ms"])
            sig_cal = float(np.std(alt)) if len(alt) >= 3 else 0.05 * r["speed_ms"]
            sigma = np.hypot(sig_cal, r["sigma_meas_ms"])
            kmh = r["speed_ms"] * 3.6
            err = 2 * sigma * 3.6  # about 95%
            row.update(speed_kmh=round(kmh, 1), error_kmh=round(err, 1), peak_1s_kmh=round(r["peak_1s_ms"] * 3.6, 1),
                       sigma_cal_kmh=round(sig_cal * 3.6, 2), sigma_meas_kmh=round(r["sigma_meas_ms"] * 3.6, 2),
                       zone_t0=round(r["t0"], 2), zone_t1=round(r["t1"], 2), n_obs=r["n"], tag=tag(kmh, err, cfg))
        out.append(row)
    return out


def tag(kmh, err, cfg=SPEED):
    lim = cfg["tag_limit_kmh"]
    if kmh - err > lim:
        return "Over 30" if lim == 30 else f"Over {lim:g}"
    if kmh > lim:
        return "Possibly over 30" if lim == 30 else f"Possibly over {lim:g}"
    return ""
