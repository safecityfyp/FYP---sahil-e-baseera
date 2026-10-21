# ANPR core: vehicle-first detection, plate detection on vehicle crops,
# rectification + enhancement, OCR, and multi-frame fusion per vehicle track.
import os, re, csv, json, time, math, shutil, subprocess
from collections import defaultdict
import cv2
import numpy as np

# ----------------------------------------------------------------------------
# Configuration
# ----------------------------------------------------------------------------
CFG = dict(
    vehicle_model='yolo26s.pt',          # COCO detector; car/motorcycle/bus/truck
    vehicle_imgsz=1280,
    vehicle_conf=0.20,
    vehicle_classes=[2, 3, 5, 7],        # car, motorcycle, bus, truck
    min_vehicle_px=36,                   # skip vehicles smaller than this (short side)
    plate_models=['oim:yolo-v9-s-608-license-plate-end2end'],  # + optional local .pt paths
    plate_conf=0.20,
    plate_crop_pad=(0.10, 0.18),         # x, y padding around plate box
    min_plate_h=9,                       # px in source frame; below this OCR is noise
    ocr_model='cct-s-v2-global-model',
    max_reads_per_track=40,
    confirm_reads=12,                    # stop OCR once a track is confirmed this many times
    confirm_conf=0.92,
    frame_stride=1,
    emit_min_conf=0.55,
    emit_min_conf_bike=0.40,             # two-row bike plates fuse less cleanly
    merge_window_s=12.0,                 # merge same plate across tracks within this window
    draw_width=1280,                     # annotated video width
    save_video=True,
)

VEHICLE_NAMES = {1: 'bicycle', 2: 'car', 3: 'motorcycle', 5: 'bus', 7: 'truck'}


# ----------------------------------------------------------------------------
# Video helpers
# ----------------------------------------------------------------------------
def probe_video(path):
    """Return (fps, n_frames, w, h). Uses ffprobe because some NVR exports
    report a wrong container fps (e.g. 100 fps for a 25 fps stream)."""
    cap = cv2.VideoCapture(path)
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)); h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)); fps = cap.get(cv2.CAP_PROP_FPS) or 25
    cap.release()
    if shutil.which('ffprobe'):
        try:
            out = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                                  'stream=nb_frames:format=duration', '-of', 'json', path],
                                 capture_output=True, text=True, timeout=60).stdout
            j = json.loads(out)
            nb = int(j['streams'][0].get('nb_frames', 0) or 0)
            dur = float(j['format'].get('duration', 0) or 0)
            if nb > 0 and dur > 0:
                n, fps = nb, nb / dur
        except Exception:
            pass
    if fps > 60 or fps < 1:
        fps = 25.0
    return float(fps), n, w, h


# ----------------------------------------------------------------------------
# Plate image processing
# ----------------------------------------------------------------------------
def crop_pad(frame, box, pad_x, pad_y):
    H, W = frame.shape[:2]
    x1, y1, x2, y2 = box
    bw, bh = x2 - x1, y2 - y1
    x1 = int(max(0, x1 - bw * pad_x)); x2 = int(min(W, x2 + bw * pad_x))
    y1 = int(max(0, y1 - bh * pad_y)); y2 = int(min(H, y2 + bh * pad_y))
    return frame[y1:y2, x1:x2], (x1, y1, x2, y2)


def sharpness(img):
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    return float(cv2.Laplacian(g, cv2.CV_64F).var())


def deskew(plate):
    """Correct in-plane rotation from oblique/corner cameras using the dominant
    near-horizontal edge direction (plate borders and character baselines)."""
    h, w = plate.shape[:2]
    if h < 8 or w < 16:
        return plate
    g = cv2.cvtColor(plate, cv2.COLOR_BGR2GRAY)
    g = cv2.resize(g, (w * 3, h * 3), interpolation=cv2.INTER_CUBIC)
    edges = cv2.Canny(g, 50, 150)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=max(20, w), minLineLength=w * 3 // 3, maxLineGap=6)
    if lines is None:
        return plate
    angs = []
    for x1, y1, x2, y2 in np.asarray(lines).reshape(-1, 4):
        a = math.degrees(math.atan2(y2 - y1, x2 - x1))
        if abs(a) < 35:
            angs.append(a)
    if not angs:
        return plate
    a = float(np.median(angs))
    if abs(a) < 2:
        return plate
    M = cv2.getRotationMatrix2D((w / 2, h / 2), a, 1.0)
    return cv2.warpAffine(plate, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def enhance(plate, target_h=64):
    """Upscale small plates, local contrast (CLAHE on L channel), mild unsharp mask."""
    h, w = plate.shape[:2]
    s = max(1.0, target_h / max(h, 1))
    up = cv2.resize(plate, (int(w * s), int(h * s)), interpolation=cv2.INTER_CUBIC) if s > 1 else plate
    lab = cv2.cvtColor(up, cv2.COLOR_BGR2LAB)
    lab[:, :, 0] = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4)).apply(lab[:, :, 0])
    up = cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)
    blur = cv2.GaussianBlur(up, (0, 0), 1.2)
    return cv2.addWeighted(up, 1.5, blur, -0.5, 0)


def two_row_to_one(plate):
    """Pakistani bike plates (and some square car plates) are two rows. Stitch the
    top and bottom halves side by side so a single-line OCR reads them in order."""
    h, w = plate.shape[:2]
    if h < 14 or w / h >= 2.4:
        return None
    o = max(1, h // 12)
    top, bot = plate[:h // 2 + o], plate[h // 2 - o:]
    hh = min(top.shape[0], bot.shape[0])
    return np.hstack([cv2.resize(top, (w, hh)), cv2.resize(bot, (w, hh))])


# ----------------------------------------------------------------------------
# Pakistani plate format handling
# ----------------------------------------------------------------------------
# Pakistani plates (ICT, Punjab, Sindh, KP, Balochistan, GB, AJK, govt, bikes)
# are a 1-4 letter series followed by digits (optionally a 2-digit year), e.g.
# LEC6279, LEC186279, ABC123, RIL1234, GA1234. We search the letter/digit split
# that needs the fewest OCR-confusion substitutions.
D2L = {'0': 'O', '1': 'I', '2': 'Z', '4': 'A', '5': 'S', '6': 'G', '8': 'B', '7': 'T', '3': 'B'}
L2D = {'O': '0', 'D': '0', 'Q': '0', 'U': '0', 'I': '1', 'L': '1', 'J': '1', 'T': '7',
       'Z': '2', 'S': '5', 'B': '8', 'G': '6', 'A': '4'}


def pk_normalize(text):
    """Return (normalized_text, n_substitutions, valid)."""
    t = re.sub(r'[^A-Z0-9]', '', (text or '').upper())
    if not 3 <= len(t) <= 10:
        return t, 99, False
    best = (t, 99, False)
    for k in range(1, 5):
        if len(t) - k < 1 or len(t) - k > 6:
            continue
        pre, suf = t[:k], t[k:]
        cost, ok, p2, s2 = 0, True, [], []
        for c in pre:
            if c.isalpha():
                p2.append(c)
            elif c in D2L:
                p2.append(D2L[c]); cost += 1
            else:
                ok = False; break
        if not ok:
            continue
        for c in suf:
            if c.isdigit():
                s2.append(c)
            elif c in L2D:
                s2.append(L2D[c]); cost += 1
            else:
                ok = False; break
        if not ok:
            continue
        if cost < best[1]:
            best = (''.join(p2) + ''.join(s2), cost, cost <= 2)
    return best


# ----------------------------------------------------------------------------
# Multi-frame fusion
# ----------------------------------------------------------------------------
def fuse_reads(reads):
    """reads: list of (text, char_probs, weight). Character-level weighted
    voting (ROVER-style) over the dominant length, plus string-level voting.
    Returns (text, confidence, support)."""
    if not reads:
        return None, 0.0, 0
    by_len = defaultdict(float)
    by_text = defaultdict(float)
    for t, p, w in reads:
        m = float(np.mean(p)) if len(p) else 0.0
        by_len[len(t)] += w * m
        by_text[t] += w * m
    L = max(by_len, key=by_len.get)
    pos = [defaultdict(float) for _ in range(L)]
    for t, p, w in reads:
        if len(t) != L:
            continue
        for i, c in enumerate(t):
            pos[i][c] += w * float(p[i])
    chars, margins = [], []
    for d in pos:
        c = max(d, key=d.get); tot = sum(d.values())
        chars.append(c); margins.append(d[c] / tot if tot > 0 else 0)
    cons = ''.join(chars)
    total = sum(by_text.values())
    # agreement of the consensus with the evidence, times average read quality
    support = sum(1 for t, _, _ in reads if t == cons)
    conf = float(np.mean(margins)) * min(1.0, by_len[L] / max(total, 1e-6) + 0.25)
    conf *= float(np.mean([np.mean(p) for t, p, _ in reads if len(t) == L]))
    best_str = max(by_text, key=by_text.get)
    if by_text[best_str] / total > 0.6 and best_str != cons and len(best_str) == L:
        cons = best_str
    return cons, float(min(conf, 1.0)), support


# ----------------------------------------------------------------------------
# Models
# ----------------------------------------------------------------------------
def ort_providers():
    try:
        import onnxruntime as ort
        av = ort.get_available_providers()
        return [p for p in ('CUDAExecutionProvider', 'CPUExecutionProvider') if p in av]
    except Exception:
        return ['CPUExecutionProvider']


class PlateDetectorEnsemble:
    """Runs one or more plate detectors on a batch of vehicle crops and merges
    their boxes with NMS. Sources: 'oim:<open-image-models name>' or a local
    Ultralytics .pt/.onnx path (e.g. your fine-tuned Pakistani plate model)."""

    def __init__(self, specs, conf, device):
        self.models = []
        for s in specs:
            if s.startswith('oim:'):
                from open_image_models.detection.factory import create_detector
                m = create_detector(s[4:], conf_thresh=conf, providers=ort_providers())
                self.models.append(('oim', m))
            elif os.path.isfile(s):
                from ultralytics import YOLO
                self.models.append(('yolo', YOLO(s)))
        self.conf, self.device = conf, device
        if not self.models:
            raise RuntimeError('No plate detector loaded')

    def __call__(self, crops):
        out = [[] for _ in crops]
        if not crops:
            return out
        for kind, m in self.models:
            if kind == 'oim':
                for i, c in enumerate(crops):
                    for d in m.predict(c):
                        b = d.bounding_box
                        out[i].append([b.x1, b.y1, b.x2, b.y2, float(d.confidence)])
            else:
                res = m(crops, conf=self.conf, imgsz=640, device=self.device, verbose=False)
                for i, r in enumerate(res):
                    for b, c in zip(r.boxes.xyxy.cpu().numpy(), r.boxes.conf.cpu().numpy()):
                        out[i].append([*map(float, b), float(c)])
        merged = []
        for dets in out:
            if not dets:
                merged.append([]); continue
            a = np.array(dets, dtype=np.float32)
            keep = cv2.dnn.NMSBoxes([[x1, y1, x2 - x1, y2 - y1] for x1, y1, x2, y2, _ in a],
                                    a[:, 4].tolist(), self.conf, 0.4)
            keep = np.array(keep).reshape(-1)
            merged.append(a[keep].tolist())
        return merged


# ----------------------------------------------------------------------------
# Track state
# ----------------------------------------------------------------------------
class VehicleTrack:
    def __init__(self, tid, cls, frame_idx):
        self.tid, self.cls = tid, cls
        self.first, self.last = frame_idx, frame_idx
        self.reads = []             # (text, probs, weight)
        self.best_q, self.best_plate, self.best_vehicle = -1, None, None
        self.text, self.conf, self.support = None, 0.0, 0
        self.plate_box = None
        self.cls_votes = defaultdict(int)

    def add_read(self, text, probs, weight):
        self.reads.append((text, probs, weight))
        if len(self.reads) > CFG['max_reads_per_track']:
            self.reads.sort(key=lambda r: r[2] * float(np.mean(r[1])), reverse=True)
            self.reads = self.reads[:CFG['max_reads_per_track']]
        self.text, self.conf, self.support = fuse_reads(self.reads)

    @property
    def confirmed(self):
        return len(self.reads) >= CFG['confirm_reads'] and self.conf >= CFG['confirm_conf']


# ----------------------------------------------------------------------------
# Main per-video pipeline
# ----------------------------------------------------------------------------
def _tracker_yaml(path):
    with open(path, 'w') as f:
        f.write('tracker_type: bytetrack\ntrack_high_thresh: 0.25\ntrack_low_thresh: 0.1\n'
                'new_track_thresh: 0.3\ntrack_buffer: 60\nmatch_thresh: 0.8\nfuse_score: True\n')
    return path


def process_video(video_path, out_dir, plate_det, ocr, device='cuda', camera_profile=None,
                  max_frames=None, log_every=500):
    from ultralytics import YOLO
    prof = dict(CFG, **(camera_profile or {}))
    os.makedirs(out_dir, exist_ok=True)
    plates_dir = os.path.join(out_dir, 'plates'); os.makedirs(plates_dir, exist_ok=True)
    fps, n_frames, W, H = probe_video(video_path)
    stride = max(1, int(prof['frame_stride']))
    veh_model = YOLO(prof['vehicle_model'])
    tracker_cfg = _tracker_yaml(os.path.join(out_dir, 'bytetrack_anpr.yaml'))
    roi = None
    if prof.get('roi'):
        roi = (np.array(prof['roi'], dtype=np.float32) * [W, H]).astype(np.int32)

    scale = prof['draw_width'] / W
    DW, DH = prof['draw_width'], int(round(H * scale / 2) * 2)
    tmp_video = os.path.join(out_dir, '_annotated_raw.mp4')
    writer = cv2.VideoWriter(tmp_video, cv2.VideoWriter_fourcc(*'mp4v'), fps / stride, (DW, DH)) \
        if prof['save_video'] else None

    reads_f = open(os.path.join(out_dir, 'reads.csv'), 'w', newline='', encoding='utf-8')
    rw = csv.writer(reads_f)
    rw.writerow(['frame', 'time_s', 'track_id', 'vehicle', 'variant', 'raw', 'normalized', 'valid',
                 'mean_char_prob', 'plate_h_px', 'sharpness', 'det_conf', 'weight'])

    tracks = {}
    cap = cv2.VideoCapture(video_path)
    fi, t0, n_proc = -1, time.time(), 0
    stats = defaultdict(float)
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        fi += 1
        if max_frames and fi >= max_frames:
            break
        if fi % stride:
            continue
        n_proc += 1
        ts = fi / fps

        t = time.time()
        r = veh_model.track(frame, persist=True, tracker=tracker_cfg, imgsz=prof['vehicle_imgsz'],
                            conf=prof['vehicle_conf'], classes=prof['vehicle_classes'],
                            device=device, verbose=False)[0]
        stats['t_vehicle'] += time.time() - t
        vis = []
        if r.boxes is not None and r.boxes.id is not None:
            for b, tid, c, cf in zip(r.boxes.xyxy.cpu().numpy(), r.boxes.id.cpu().numpy().astype(int),
                                     r.boxes.cls.cpu().numpy().astype(int), r.boxes.conf.cpu().numpy()):
                x1, y1, x2, y2 = b
                if roi is not None and cv2.pointPolygonTest(roi, ((x1 + x2) / 2, y2), False) < 0:
                    continue
                tr = tracks.get(tid)
                if tr is None:
                    tr = tracks[tid] = VehicleTrack(tid, int(c), fi)
                tr.last = fi; tr.cls_votes[int(c)] += 1
                vis.append((tr, (x1, y1, x2, y2)))

        # plate detection on vehicle crops (only vehicles big enough and not yet confirmed)
        todo, crops, offs = [], [], []
        for tr, (x1, y1, x2, y2) in vis:
            tr.plate_box = None
            if min(x2 - x1, y2 - y1) < prof['min_vehicle_px'] or tr.confirmed:
                continue
            vc, (ox, oy, _, _) = crop_pad(frame, (x1, y1, x2, y2), 0.06, 0.06)
            if vc.size == 0:
                continue
            todo.append(tr); crops.append(vc); offs.append((ox, oy))
        t = time.time()
        pdets = plate_det(crops)
        stats['t_plate'] += time.time() - t

        ocr_imgs, ocr_meta = [], []
        for tr, vc, (ox, oy), dets in zip(todo, crops, offs, pdets):
            if not dets:
                continue
            vh = vc.shape[0]
            # one plate per vehicle: highest conf, slight preference for the lower part of the vehicle
            d = max(dets, key=lambda d: d[4] * (0.8 + 0.4 * ((d[1] + d[3]) / 2) / max(vh, 1)))
            px1, py1, px2, py2, pc = d
            fb = (px1 + ox, py1 + oy, px2 + ox, py2 + oy)
            tr.plate_box = fb
            if (py2 - py1) < prof['min_plate_h']:
                continue
            pimg, _ = crop_pad(frame, fb, *prof['plate_crop_pad'])
            if pimg.size == 0 or pimg.shape[0] < 6 or pimg.shape[1] < 12:
                continue
            sh = sharpness(pimg)
            ph = py2 - py1
            q = pc * min(1.0, ph / 40.0) * min(1.0, 0.35 + sh / 400.0)
            if q > tr.best_q:
                tr.best_q = q; tr.best_plate = pimg.copy()
                tr.best_vehicle = vc.copy()
            rect = deskew(pimg)
            variants = [('raw', pimg), ('enh', enhance(rect))]
            two = two_row_to_one(enhance(rect))
            if two is not None:
                variants.append(('2row', two))
            for name, im in variants:
                ocr_imgs.append(cv2.cvtColor(im, cv2.COLOR_BGR2RGB))
                ocr_meta.append((tr, name, ph, sh, pc, q))

        t = time.time()
        preds = ocr.run(ocr_imgs, return_confidence=True) if ocr_imgs else []
        stats['t_ocr'] += time.time() - t
        for (tr, name, ph, sh, pc, q), p in zip(ocr_meta, preds):
            raw = p.plate or ''
            probs = np.asarray(p.char_probs, dtype=np.float32)[:len(raw)]   # drop pad slots
            norm, cost, valid = pk_normalize(raw)
            m = float(probs.mean()) if len(probs) else 0.0
            w = q * (1.0 if valid else 0.35) * (0.85 ** max(0, cost if cost < 99 else 3))
            rw.writerow([fi, f'{ts:.2f}', tr.tid, VEHICLE_NAMES.get(tr.cls, tr.cls), name, raw, norm,
                         int(valid), f'{m:.3f}', f'{ph:.0f}', f'{sh:.0f}', f'{pc:.2f}', f'{w:.3f}'])
            if valid and len(norm) == len(probs):
                tr.add_read(norm, probs, w)
            stats['ocr_reads'] += 1

        if writer is not None:
            writer.write(draw(frame, vis, (DW, DH), scale, roi, fi, ts))
        if log_every and n_proc % log_every == 0:
            el = time.time() - t0
            print(f'  [{fi}/{n_frames}] {n_proc / el:.1f} fps | tracks {len(tracks)} | '
                  f'veh {stats["t_vehicle"]/n_proc*1e3:.0f}ms plate {stats["t_plate"]/n_proc*1e3:.0f}ms '
                  f'ocr {stats["t_ocr"]/n_proc*1e3:.0f}ms')
    cap.release(); reads_f.close()
    if writer is not None:
        writer.release()
        final = os.path.join(out_dir, 'annotated.mp4')
        if shutil.which('ffmpeg'):
            rc = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', tmp_video, '-c:v', 'libx264', '-preset',
                                 'veryfast', '-crf', '26', '-pix_fmt', 'yuv420p', final]).returncode
            if rc == 0:
                os.remove(tmp_video)
            else:
                os.replace(tmp_video, final)
        else:
            os.replace(tmp_video, final)

    events = build_events(tracks, fps, prof, plates_dir, os.path.basename(video_path))
    el = time.time() - t0
    summary = dict(video=os.path.basename(video_path), width=W, height=H, fps=round(fps, 2),
                   frames=fi + 1, processed=n_proc, seconds=round(el, 1), proc_fps=round(n_proc / max(el, 1e-6), 2),
                   vehicle_tracks=len(tracks),
                   tracks_with_plate_read=sum(1 for t in tracks.values() if t.reads),
                   plate_events=len(events), ocr_reads=int(stats['ocr_reads']))
    with open(os.path.join(out_dir, 'summary.json'), 'w') as f:
        json.dump(summary, f, indent=2)
    return events, summary


def draw(frame, vis, size, scale, roi, fi, ts):
    img = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
    if roi is not None:
        cv2.polylines(img, [(roi * scale).astype(np.int32)], True, (255, 200, 0), 1)
    for tr, (x1, y1, x2, y2) in vis:
        has = tr.text is not None and tr.conf >= (CFG['emit_min_conf_bike'] if tr.cls == 3 else CFG['emit_min_conf'])
        col = (0, 220, 0) if has else (0, 165, 255)
        p1 = (int(x1 * scale), int(y1 * scale)); p2 = (int(x2 * scale), int(y2 * scale))
        cv2.rectangle(img, p1, p2, col, 2)
        if tr.plate_box is not None:
            a, b, c, d = [int(v * scale) for v in tr.plate_box]
            cv2.rectangle(img, (a, b), (c, d), (255, 0, 255), 1)
        label = f'#{tr.tid} {VEHICLE_NAMES.get(tr.cls, "")}'
        if tr.text:
            label += f' {tr.text} {tr.conf:.2f}' + ('' if has else '?')
        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        cv2.rectangle(img, (p1[0], p1[1] - th - 6), (p1[0] + tw + 4, p1[1]), col, -1)
        cv2.putText(img, label, (p1[0] + 2, p1[1] - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1, cv2.LINE_AA)
    cv2.putText(img, f'frame {fi}  t={ts:.1f}s', (10, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
    return img


def _edit1(a, b):
    if a == b:
        return True
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) <= 1
    return False


def build_events(tracks, fps, prof, plates_dir, video_name):
    cands = []
    for tr in tracks.values():
        cls = max(tr.cls_votes, key=tr.cls_votes.get) if tr.cls_votes else tr.cls
        thr = prof['emit_min_conf_bike'] if cls == 3 else prof['emit_min_conf']
        if not tr.text or tr.conf < thr:
            continue
        cands.append(tr)
    cands.sort(key=lambda t: t.first)
    # merge tracks that are the same vehicle (ID switch / re-entry) by plate text + time window
    groups = []
    for tr in cands:
        for g in groups:
            ref = max(g, key=lambda t: t.conf)
            if _edit1(ref.text, tr.text) and (tr.first - max(t.last for t in g)) / fps <= prof['merge_window_s']:
                g.append(tr); break
        else:
            groups.append([tr])
    events = []
    for g in groups:
        reads = [r for t in g for r in t.reads]
        text, conf, support = fuse_reads(reads)
        best = max(g, key=lambda t: t.best_q)
        cls = max(best.cls_votes, key=best.cls_votes.get) if best.cls_votes else best.cls
        fn = ''
        if best.best_plate is not None:
            fn = f'{video_name.rsplit(".", 1)[0]}_{text}_T{best.tid}.jpg'
            cv2.imwrite(os.path.join(plates_dir, fn), plate_card(best.best_plate, best.best_vehicle, text, conf))
        events.append(dict(video=video_name, plate=text, confidence=round(conf, 3),
                           vehicle=VEHICLE_NAMES.get(cls, str(cls)),
                           first_s=round(min(t.first for t in g) / fps, 2), last_s=round(max(t.last for t in g) / fps, 2),
                           track_ids='|'.join(str(t.tid) for t in g), n_reads=len(reads), support=support,
                           plate_px_h=best.best_plate.shape[0] if best.best_plate is not None else 0, image=fn,
                           # few reads or a tiny plate = likely a guess; route to a human instead of auto-accepting
                           status='confirmed' if len(reads) >= 3 and best.best_plate is not None
                           and best.best_plate.shape[0] >= 24 else 'review'))
    return events


def plate_card(plate, vehicle, text, conf):
    ph = 120
    p = cv2.resize(plate, (max(1, int(plate.shape[1] * ph / plate.shape[0])), ph), interpolation=cv2.INTER_CUBIC)
    if vehicle is not None:
        v = cv2.resize(vehicle, (max(1, int(vehicle.shape[1] * 240 / vehicle.shape[0])), 240))
    else:
        v = np.zeros((240, 240, 3), np.uint8)
    w = max(p.shape[1], v.shape[1], 320)
    card = np.full((240 + ph + 40, w, 3), 30, np.uint8)
    card[:240, :v.shape[1]] = v
    card[240:240 + ph, :p.shape[1]] = p
    cv2.putText(card, f'{text}  {conf:.2f}', (6, 240 + ph + 30), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 255, 0), 2)
    return card
