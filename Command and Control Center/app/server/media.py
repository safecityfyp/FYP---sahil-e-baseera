"""Video access for the app: short H.264 chunks cut from the original recordings, and single frames.

Original footage is HEVC and/or Hikvision MPEG-PS that browsers cannot play. A chunk is cut with
ffmpeg input seeking (accurate: decode from the previous keyframe, discard to t0), scaled to 720p,
encoded H.264, and cached. Its time zero is source elapsed `t0`, where elapsed is measured from the
first decoded PTS, the same basis as the Codex dense tracks. A full validated proxy, when one exists,
is preferred by the caller.
"""
import hashlib
import subprocess
import threading
from fractions import Fraction
from pathlib import Path

import av
import cv2
import numpy as np

FFMPEG = Path(r"C:\Users\User\AppData\Local\Packages\Claude_pzs8sxrjxfjjc\LocalCache\Roaming\OmniVoice\media_tools\shims\ffmpeg.exe")
CACHE = Path(r"D:\Oc16CCTV\SafeCity-App\app\cache\chunks")
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock(key):
    with _locks_guard:
        return _locks.setdefault(key, threading.Lock())


def chunk(source: Path, t0: float, dur: float, height: int = 720) -> Path:
    """Return a cached H.264 MP4 covering source elapsed [t0, t0+dur)."""
    t0 = max(0.0, round(t0, 3))
    dur = round(dur, 3)
    key = hashlib.sha1(f"{source}|{t0}|{dur}|{height}|v3".encode()).hexdigest()[:20]
    out = CACHE / f"{key}.mp4"
    if out.exists():
        return out
    with _lock(key):
        if out.exists():
            return out
        CACHE.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".part.mp4")
        # coarse input seek lands between keyframes in these MPEG-PS files (HEVC decodes grey until the
        # next keyframe), so seek 3 s early and discard the pre-roll with an exact output seek
        pre = min(3.0, t0)
        base = [str(FFMPEG), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                "-ss", f"{t0 - pre:.3f}", "-i", str(source), "-ss", f"{pre:.3f}", "-t", f"{dur:.3f}", "-an", "-sn", "-dn",
                "-vf", f"scale=-2:{height}:flags=bicubic,format=yuv420p", "-fps_mode", "passthrough"]
        tail = ["-g", "25", "-movflags", "+faststart", "-f", "mp4", str(tmp)]
        try:
            subprocess.run(base + ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "25"] + tail, check=True, timeout=300,
                           capture_output=True)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            subprocess.run(base + ["-c:v", "libx264", "-preset", "veryfast", "-crf", "24"] + tail, check=True, timeout=600,
                           capture_output=True)
        tmp.replace(out)
        return out


def frame_at(source: Path, t: float, max_width: int | None = None) -> np.ndarray:
    """Decode the frame shown at source elapsed t (first frame whose elapsed >= t - half a frame)."""
    with av.open(str(source)) as c:
        s = c.streams.video[0]
        s.thread_type = "AUTO"
        first = None
        # first decoded PTS defines elapsed 0
        for f in c.decode(s):
            first = f.pts
            break
        tb = s.time_base or Fraction(1, 90000)
        target = first + int(t / tb)
        c.seek(max(target - int(2 / tb), first), stream=s, backward=True, any_frame=False)
        best = None
        for f in c.decode(s):
            if f.pts is None:
                continue
            if f.pts * tb + 0.02 >= target * tb:
                best = f
                break
            best = f
        img = best.to_ndarray(format="bgr24")
    if max_width and img.shape[1] > max_width:
        h = int(img.shape[0] * max_width / img.shape[1])
        img = cv2.resize(img, (max_width, h), interpolation=cv2.INTER_AREA)
    return img


def first_frame(path: Path) -> np.ndarray:
    with av.open(str(path)) as c:
        for f in c.decode(c.streams.video[0]):
            return f.to_ndarray(format="bgr24")


def iter_frames(source: Path, t0: float, t1: float):
    """Yield (elapsed_s, bgr ndarray) for every decoded frame with t0 <= elapsed <= t1."""
    with av.open(str(source)) as c:
        s = c.streams.video[0]
        s.thread_type = "AUTO"
        tb = s.time_base or Fraction(1, 90000)
        first = None
        for f in c.decode(s):
            first = f.pts
            break
        c.seek(first + int(max(0.0, t0 - 2.0) / tb), stream=s, backward=True, any_frame=False)
        for f in c.decode(s):
            if f.pts is None:
                continue
            el = float((f.pts - first) * tb)
            if el < t0 - 0.02:
                continue
            if el > t1 + 0.02:
                break
            yield el, f.to_ndarray(format="bgr24")
