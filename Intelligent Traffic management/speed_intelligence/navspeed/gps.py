"""GPS ground truth: the 9 Oct 2026 drive (1 Hz, Doppler speed) logged by BasicAirData GPS Logger."""
import datetime as dt
import math
import re

import numpy as np

PKT = dt.timedelta(hours=5)


def load_gpx(path):
    """Returns times (datetime, PKT), lat, lon, speed (m/s)."""
    txt = open(path, encoding="utf-8").read()
    pts = re.findall(r'<trkpt lat="([\d.\-]+)" lon="([\d.\-]+)">.*?<time>([^<]+)</time>(?:<speed>([\d.]+)</speed>)?', txt, re.S)
    t = [dt.datetime.strptime(p[2].replace("Z", ""), "%Y-%m-%dT%H:%M:%S") + PKT for p in pts]
    lat = np.array([float(p[0]) for p in pts])
    lon = np.array([float(p[1]) for p in pts])
    v = np.array([float(p[3]) if p[3] else np.nan for p in pts])
    return dict(t=t, lat=lat, lon=lon, v=v)


def load_waypoints(path):
    txt = open(path, encoding="utf-8").read()
    wps = re.findall(r'<wpt lat="([\d.\-]+)" lon="([\d.\-]+)">.*?<time>([^<]+)</time><name>([^<]+)</name>', txt, re.S)
    return [dict(name=n, lat=float(a), lon=float(b),
                 t=dt.datetime.strptime(tt.replace("Z", ""), "%Y-%m-%dT%H:%M:%S") + PKT) for a, b, tt, n in wps]


def metres(lat0, lon0, lat, lon):
    k = 111320.0
    return np.stack([(np.asarray(lon) - lon0) * k * math.cos(math.radians(lat0)), (np.asarray(lat) - lat0) * k], -1)


class GroundTruth:
    def __init__(self, gpx_path):
        self.g = load_gpx(gpx_path)
        self.t0 = self.g["t"][0]
        self.ts = np.array([(t - self.t0).total_seconds() for t in self.g["t"]])

    def seconds(self, when):
        return (when - self.t0).total_seconds()

    def speed_between(self, start, end, shift_s=0.0):
        """Mean GPS Doppler speed (m/s) over [start, end] (PKT datetimes), linear interpolation at 10 Hz."""
        a, b = self.seconds(start) + shift_s, self.seconds(end) + shift_s
        grid = np.arange(a, b + 1e-9, 0.1)
        if len(grid) < 2:
            grid = np.array([a, b])
        return float(np.interp(grid, self.ts, self.g["v"]).mean())

    def series(self, start, end, pad=3.0):
        a, b = self.seconds(start) - pad, self.seconds(end) + pad
        m = (self.ts >= a) & (self.ts <= b)
        return [(self.g["t"][i], float(self.g["v"][i]) * 3.6) for i in np.flatnonzero(m)]
