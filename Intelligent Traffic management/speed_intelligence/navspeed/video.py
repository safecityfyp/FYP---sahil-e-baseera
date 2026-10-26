"""Video probing, frame iteration and on-screen clock (OSD) reading."""
import datetime as dt
import json
import re
import shutil
import subprocess

import cv2
import numpy as np


def probe(path):
    """Return fps, frame count, width, height. ffprobe first: some NVR exports
    report a wrong container frame rate (100 fps for a 25 fps stream)."""
    cap = cv2.VideoCapture(path)
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    n, fps = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)), cap.get(cv2.CAP_PROP_FPS) or 25.0
    cap.release()
    if shutil.which("ffprobe"):
        try:
            out = subprocess.run(
                ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                 "stream=nb_frames,r_frame_rate:format=duration", "-of", "json", path],
                capture_output=True, text=True, timeout=60).stdout
            j = json.loads(out)
            nb = int(j["streams"][0].get("nb_frames", 0) or 0)
            dur = float(j["format"].get("duration", 0) or 0)
            if nb > 0 and dur > 0:
                n, fps = nb, nb / dur
        except Exception:
            pass
    if not 1 <= fps <= 60:
        fps = 25.0
    return float(fps), n, w, h


def is_decoder_garbage(frame):
    """HEVC clips cut between keyframes decode as flat grey until the first keyframe."""
    small = cv2.resize(frame, (64, 36))
    return float(small.std()) < 6.0


# OCR sometimes drops separators or digits of the date ("50902026172940" for
# "09-10-2026 17:29:40"), but the year and time are reliable. Match on digits only.
TIME_RE = re.compile(r"(20\d{2})([0-2]\d)([0-5]\d)([0-5]\d)")
DATE_RE = re.compile(r"([0-3]\d)([01]\d)(20\d{2})[0-2]\d[0-5]\d[0-5]\d")


class OSDReader:
    """Reads the NVR timestamp burned into the top band of the frame.
    read() returns (seconds of day, date or None)."""

    def __init__(self):
        from rapidocr_onnxruntime import RapidOCR
        self.ocr = RapidOCR()

    # The text detector misses small clocks in a full-width band; half-width crops work.
    REGIONS = ((0.5, 1.0), (0.25, 0.75), (0.0, 0.5))

    def read(self, frame):
        """frame: a full frame or its top band (as stored by extract)."""
        h, w = frame.shape[:2]
        band_h = h if h <= 0.25 * w else max(48, int(h * 0.13))
        # try the region that worked last time first: one OCR call per frame in the usual case
        regions = sorted(self.REGIONS, key=lambda r: r != getattr(self, "_last", None))
        for x0, x1 in regions:
            res, _ = self.ocr(frame[:band_h, int(w * x0):int(w * x1)])
            digits = re.sub(r"\D", "", " ".join(r[1] for r in (res or [])))
            m = TIME_RE.search(digits)
            if not m or int(m.group(2)) > 23:
                continue
            date = None
            d = DATE_RE.search(digits)
            if d:
                try:
                    date = dt.date(int(d.group(3)), int(d.group(2)), int(d.group(1)))
                except ValueError:
                    date = None
            self._last = (x0, x1)
            return int(m.group(2)) * 3600 + int(m.group(3)) * 60 + int(m.group(4)), date
        return None

    def read_boundary(self, frames):
        """frames: (t, top band) for the first seconds. Reads a few frames, then bisects to the
        frame where the displayed second changes. Returns (t, read) samples for osd_offset."""
        cache = {}

        def at(i):
            if i not in cache:
                cache[i] = self.read(frames[i][1])
            return cache[i]

        n = len(frames)
        probes = [i for i in range(0, n, 12)]
        reads = [(i, at(i)) for i in probes]
        good = [(i, r) for i, r in reads if r]
        for (i0, r0), (i1, r1) in zip(good, good[1:]):
            if r1[0] == r0[0] + 1:
                lo, hi = i0, i1
                while hi - lo > 1:
                    mid = (lo + hi) // 2
                    rm = at(mid)
                    if rm is None:
                        break
                    if rm[0] == r0[0]:
                        lo = mid
                    else:
                        hi = mid
                break
        return [(frames[i][0], cache[i]) for i in sorted(cache)]


def osd_offset(samples, default_date=None):
    """samples: (video_time_s, OSDReader.read result) on consecutive frames.
    The OSD shows whole seconds, so the frame where the second changes pins the
    clock to within one frame. Returns (datetime at video time 0, accuracy_s)."""
    pts = [(t, r[0]) for t, r in samples if r]
    if not pts:
        return None, None
    dates = [r[1] for _, r in samples if r and r[1]]
    # The date OCR is the weakest field ("08" for "09"); a known recording date wins.
    date = default_date or (max(set(dates), key=dates.count) if dates else None)
    offs = np.array([s - t for t, s in pts])
    med = float(np.median(offs))
    good = [(t, s) for (t, s), o in zip(pts, offs) if abs(o - med) <= 1.5]
    starts = [s1 - t1 for (t0, s0), (t1, s1) in zip(good, good[1:]) if s1 == s0 + 1 and t1 - t0 < 0.05]
    if starts:
        off, acc = float(np.median(starts)), 0.05
    else:
        off, acc = med + 0.5, 0.5
    if date is None:
        return None, None
    return dt.datetime.combine(date, dt.time()) + dt.timedelta(seconds=off), acc
