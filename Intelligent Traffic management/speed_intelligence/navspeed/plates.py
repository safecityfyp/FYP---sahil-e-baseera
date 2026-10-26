"""Plate reading on the best vehicle views of each track.

Carried over from the ANPR-Claude pipeline: two-stage plate detection on vehicle
crops (open-image-models YOLOv9, MIT), deskew + enhancement, fast-plate-ocr (MIT)
with RGB input and per-character confidences, Pakistani format normalisation and
character-level multi-frame voting.
"""
import math
import re
from collections import defaultdict

import cv2
import numpy as np

D2L = {"0": "O", "1": "I", "2": "Z", "4": "A", "5": "S", "6": "G", "8": "B", "7": "T", "3": "B"}
L2D = {"O": "0", "D": "0", "Q": "0", "U": "0", "I": "1", "L": "1", "J": "1", "T": "7",
       "Z": "2", "S": "5", "B": "8", "G": "6", "A": "4"}


def pk_normalize(text):
    """Pakistani plates: 1-4 letter series then 1-6 digits. Returns (text, substitutions, valid)."""
    t = re.sub(r"[^A-Z0-9]", "", (text or "").upper())
    if not 3 <= len(t) <= 10:
        return t, 99, False
    best = (t, 99, False)
    for k in range(1, 5):
        if not 1 <= len(t) - k <= 6:
            continue
        cost, out, ok = 0, [], True
        for i, c in enumerate(t):
            want_letter = i < k
            if c.isalpha() == want_letter and (c.isalpha() or c.isdigit()):
                out.append(c)
            elif want_letter and c in D2L:
                out.append(D2L[c]); cost += 1
            elif not want_letter and c in L2D:
                out.append(L2D[c]); cost += 1
            else:
                ok = False
                break
        if ok and cost < best[1]:
            best = ("".join(out), cost, cost <= 2)
    return best


def fuse_reads(reads):
    """reads: (text, char_probs, weight). Character-level weighted voting over the
    dominant length. Returns (text, confidence, support)."""
    if not reads:
        return None, 0.0, 0
    by_len, by_text = defaultdict(float), defaultdict(float)
    for t, p, w in reads:
        m = float(np.mean(p)) if len(p) else 0.0
        by_len[len(t)] += w * m
        by_text[t] += w * m
    L = max(by_len, key=by_len.get)
    pos = [defaultdict(float) for _ in range(L)]
    for t, p, w in reads:
        if len(t) == L:
            for i, c in enumerate(t):
                pos[i][c] += w * float(p[i])
    chars, margins = [], []
    for d in pos:
        c = max(d, key=d.get)
        tot = sum(d.values())
        chars.append(c)
        margins.append(d[c] / tot if tot > 0 else 0)
    cons = "".join(chars)
    total = sum(by_text.values())
    conf = float(np.mean(margins)) * min(1.0, by_len[L] / max(total, 1e-6) + 0.25)
    conf *= float(np.mean([np.mean(p) for t, p, _ in reads if len(t) == L]))
    best = max(by_text, key=by_text.get)
    if by_text[best] / total > 0.6 and len(best) == L:
        cons = best
    support = sum(1 for t, _, _ in reads if t == cons)
    return cons, float(min(conf, 1.0)), support


def sharpness(img):
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    return float(cv2.Laplacian(g, cv2.CV_64F).var())


def deskew(plate):
    h, w = plate.shape[:2]
    if h < 8 or w < 16:
        return plate
    g = cv2.resize(cv2.cvtColor(plate, cv2.COLOR_BGR2GRAY), (w * 3, h * 3), interpolation=cv2.INTER_CUBIC)
    lines = cv2.HoughLinesP(cv2.Canny(g, 50, 150), 1, np.pi / 180, threshold=max(20, w), minLineLength=w, maxLineGap=6)
    if lines is None:
        return plate
    angs = [math.degrees(math.atan2(y2 - y1, x2 - x1)) for x1, y1, x2, y2 in np.asarray(lines).reshape(-1, 4)]
    angs = [a for a in angs if abs(a) < 35]
    if not angs or abs(np.median(angs)) < 2:
        return plate
    M = cv2.getRotationMatrix2D((w / 2, h / 2), float(np.median(angs)), 1.0)
    return cv2.warpAffine(plate, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def enhance(plate, target_h=64):
    h, w = plate.shape[:2]
    s = max(1.0, target_h / max(h, 1))
    up = cv2.resize(plate, (int(w * s), int(h * s)), interpolation=cv2.INTER_CUBIC) if s > 1 else plate
    lab = cv2.cvtColor(up, cv2.COLOR_BGR2LAB)
    lab[:, :, 0] = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4)).apply(lab[:, :, 0])
    up = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)
    return cv2.addWeighted(up, 1.5, cv2.GaussianBlur(up, (0, 0), 1.2), -0.5, 0)


def two_row_to_one(plate):
    """Bike plates are two rows: stitch them side by side for a single-line OCR."""
    h, w = plate.shape[:2]
    if h < 14 or w / h >= 2.4:
        return None
    o = max(1, h // 12)
    top, bot = plate[: h // 2 + o], plate[h // 2 - o:]
    hh = min(top.shape[0], bot.shape[0])
    return np.hstack([cv2.resize(top, (w, hh)), cv2.resize(bot, (w, hh))])


class PlateReader:
    def __init__(self, device="cpu", det_conf=0.2, min_plate_h=9):
        import onnxruntime as ort
        from fast_plate_ocr import LicensePlateRecognizer
        from open_image_models.detection.factory import create_detector
        prov = [p for p in ("CUDAExecutionProvider", "CPUExecutionProvider") if p in ort.get_available_providers()]
        self.det = create_detector("yolo-v9-s-608-license-plate-end2end", conf_thresh=det_conf, providers=prov)
        self.ocr = LicensePlateRecognizer("cct-s-v2-global-model", device="cuda" if "CUDAExecutionProvider" in prov else "cpu")
        self.min_plate_h = min_plate_h

    def read_track(self, crops):
        """crops: list of BGR vehicle crops of one track. Returns dict with fused plate."""
        reads, best = [], None
        for vc in crops:
            dets = self.det.predict(vc)
            if not dets:
                continue
            vh = vc.shape[0]
            d = max(dets, key=lambda d: d.confidence * (0.8 + 0.4 * ((d.bounding_box.y1 + d.bounding_box.y2) / 2) / vh))
            b = d.bounding_box
            ph = b.y2 - b.y1
            if ph < self.min_plate_h:
                continue
            pw = b.x2 - b.x1
            x1, x2 = int(max(0, b.x1 - 0.10 * pw)), int(min(vc.shape[1], b.x2 + 0.10 * pw))
            y1, y2 = int(max(0, b.y1 - 0.18 * ph)), int(min(vc.shape[0], b.y2 + 0.18 * ph))
            plate = vc[y1:y2, x1:x2]
            if plate.shape[0] < 6 or plate.shape[1] < 12:
                continue
            sh = sharpness(plate)
            q = float(d.confidence) * min(1.0, ph / 40.0) * min(1.0, 0.35 + sh / 400.0)
            if best is None or q > best[0]:
                best = (q, plate.copy(), int(ph))
            rect = deskew(plate)
            variants = [plate, enhance(rect)]
            two = two_row_to_one(enhance(rect))
            if two is not None:
                variants.append(two)
            preds = self.ocr.run([cv2.cvtColor(v, cv2.COLOR_BGR2RGB) for v in variants], return_confidence=True)
            for p in preds:
                raw = p.plate or ""
                probs = np.asarray(p.char_probs, dtype=np.float32)[: len(raw)]
                norm, cost, valid = pk_normalize(raw)
                w = q * (1.0 if valid else 0.35) * (0.85 ** max(0, cost if cost < 99 else 3))
                if valid and len(norm) == len(probs):
                    reads.append((norm, probs, w))
        text, conf, support = fuse_reads(reads)
        return dict(plate=text, plate_conf=round(conf, 3), plate_support=support, plate_reads=len(reads),
                    plate_px=best[2] if best else 0), (best[1] if best else None)


def edit_distance(a, b):
    a, b = a or "", b or ""
    dp = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        prev, dp[0] = dp[0], i
        for j, cb in enumerate(b, 1):
            prev, dp[j] = dp[j], min(dp[j] + 1, dp[j - 1] + 1, prev + (ca != cb))
    return dp[-1]
