# ANPR System: Naval Anchorage Islamabad (Sahil e Baseera FYP) — LLM Context Pack

> Paste this whole document into an LLM as context. It describes the goal, the current pipeline (v2), every feature, models, files, data, Kaggle setup, results, weaknesses and next steps. Last updated 2 Dec 2026. No credentials are included anywhere in this document.

---

## 1. Goal and deployment context

- **Client/site:** Naval Anchorage housing society, Islamabad, Pakistan. Part of an "AI Safe City" final-year project (FYP), feature: ANPR / LPR (automatic number plate recognition).
- **Camera network:** **118 ordinary commercial IP cameras** (not dedicated ANPR cameras), recorded via NVR.
- **Why it is hard:**
  - Mixed **mounting heights** (some very high), **oblique/corner angles**, some straight-on.
  - Mixed **resolutions** (1080p to 1440p seen so far), HEVC/H.264 at modest bitrate (compression blocks).
  - Plates are **tiny**: about 20 to 40 px wide mid-frame on gate cameras, 15 to 30 px on road overview cameras.
  - Dirty / non-clean plates, motion blur, night/dusk.
  - **All vehicle types** must be read, including **motorcycles** (Pakistani bike plates are two-row), cars, buses, trucks, tractors.
- **Plates:** Pakistani formats (ICT Islamabad, Punjab, Sindh, KP, Balochistan, GB, AJK, government). Typical pattern is 1 to 4 letters followed by 1 to 6 digits, optionally a 2-digit year (e.g. `LEC6279`, `LEC186279`, `ABC123`, `RIL1234`, `GA1234`). Plates often carry an "ICT-ISLAMABAD" / "PUNJAB" header strip or a green Punjab tag above the registration.
- **Targets:** robust, accurate, SOTA-informed, yet **computationally feasible across all 118 cameras** (real-time or near real-time).

## 2. Architecture (v2, current)

Core idea: **vehicle-first, track-based, multi-frame fusion.** Plates are too small for single-frame OCR, so the system detects and tracks the vehicle (large, stable), finds the plate inside a zoomed vehicle crop, OCRs every frame the vehicle is visible, and fuses all reads into **one plate event per vehicle**.

```
video frame (1080p–1440p, 25 fps)
   │
   ▼
YOLO26s vehicle detector @1280 px (COCO: car, motorcycle, bus, truck), conf 0.20
   + ByteTrack (persistent vehicle IDs; custom yaml, track_buffer 60)
   + optional per-camera ROI polygon (vehicle bottom-centre must be inside)
   │  for each vehicle ≥ 36 px short side and not yet "confirmed"
   ▼
vehicle crop (6% pad) ─► plate detector ENSEMBLE (batched over crops), conf 0.20
      • open-image-models YOLOv9-s-608 end2end (ONNX, CUDA EP)
      • + any .pt in /kaggle/input (plate_detector_yolo11n.pt from the user's Kaggle dataset)
      • boxes merged with NMS (IoU 0.4); one plate/vehicle chosen by conf × lower-position prior
   │  skip plates < 9 px tall
   ▼
padded plate crop (10% x, 18% y) ─► quality score q = det_conf × min(1, h/40) × min(1, 0.35 + sharpness/400)
   │
   ├─ variant "raw"  : crop as-is
   ├─ variant "enh"  : deskew (Hough-line rotation) → upscale to 64 px h (cubic) → CLAHE on L → unsharp mask
   └─ variant "2row" : enhanced crop split into top/bottom halves stitched side by side (for two-row bike plates)
   │  (all converted BGR→RGB)
   ▼
fast-plate-ocr  cct-s-v2-global-model (ONNX, batched, returns per-character probabilities)
   │  pad slots dropped
   ▼
Pakistani format normaliser pk_normalize(): finds letter/digit split (1–4 letters + 1–6 digits)
   with fewest OCR-confusion swaps (0↔O, 1↔I, 8↔B, 5↔S, 2↔Z, 6↔G …); valid if ≤ 2 swaps
   │  read weight w = q × (1 if valid else 0.35) × 0.85^swaps
   ▼
per-vehicle multi-frame fusion fuse_reads(): ROVER-style weighted character voting over the
   dominant length + string-level voting; keeps top 40 reads; track "confirmed" after
   12 reads with fused conf ≥ 0.92 (OCR stops → saves GPU)
   │
   ▼
build_events(): emit if fused conf ≥ 0.55 (≥ 0.40 for motorcycles); merge tracks whose plates
   are within 1 edit and ≤ 12 s apart (fixes ID switches); re-fuse; status = "confirmed" if
   ≥ 3 reads and best plate ≥ 24 px tall, else "review"
   │
   ▼
outputs: events.csv (one row per vehicle), reads.csv (every OCR read), plate cards, annotated.mp4, summary.json
```

### Why vehicle-first and not plate-only
Measured on T4: vehicle detector ≈ 26–40 ms/frame, plate detector ≈ 55–82 ms/frame. Plate-only on a full 1440p frame would downscale a 40 px plate to ≈ 10 px (missed), or need SAHI tiling (10–12 tiles/frame, more compute). It would also lose stable vehicle IDs, vehicle type and the vehicle image. Literature agrees (vehicle-then-plate raised plate mAP ≈ 68 → 91 in hard conditions). Plate-only ROI mode is sensible only for dedicated gate cameras with 100+ px plates (not implemented yet).

## 3. Feature list

| # | Feature | Where |
|---|---|---|
| 1 | Correct fps/frame count via ffprobe (NVR exports can report 100 fps for 25 fps streams) | `probe_video` |
| 2 | Vehicle detection YOLO26s @1280, classes car/motorcycle/bus/truck | `process_video` |
| 3 | ByteTrack vehicle tracking with custom thresholds | `_tracker_yaml` |
| 4 | Per-camera profiles (any CFG override) + normalised ROI polygon | `CAMERA_PROFILES`, `roi` |
| 5 | Plate detection on vehicle crops (implicit 3–10× zoom) | `PlateDetectorEnsemble` |
| 6 | Multi-model plate detector ensemble (ONNX open-image-models + Ultralytics .pt) with NMS merge | `PlateDetectorEnsemble.__call__` |
| 7 | Size gates (min vehicle 36 px, min plate 9 px) | `CFG` |
| 8 | Plate quality scoring (detector conf × height × Laplacian sharpness) | `sharpness`, `q` |
| 9 | Deskew of in-plane rotation for oblique cameras | `deskew` |
| 10 | Enhancement: cubic upscale to 64 px, CLAHE, unsharp mask | `enhance` |
| 11 | Two-row (bike) plate → single-line stitching | `two_row_to_one` |
| 12 | Batched GPU OCR with per-character probabilities, RGB input, pad slots dropped (fixes old-notebook confidence inflation) | OCR loop |
| 13 | Pakistani plate format normalisation with positional confusion fixing | `pk_normalize` |
| 14 | Weighted per-character multi-frame fusion per vehicle | `fuse_reads` |
| 15 | Early stop of OCR once a track is confirmed (compute saving) | `VehicleTrack.confirmed` |
| 16 | Separate emit thresholds for bikes vs other vehicles | `emit_min_conf_bike` |
| 17 | Duplicate-track merge by plate text (≤1 edit) and time window (12 s) | `build_events` |
| 18 | `confirmed` / `review` status for human-in-the-loop | `build_events` |
| 19 | Plate cards (vehicle + plate + text + conf) and per-video contact sheet | `plate_card`, notebook cell 8 |
| 20 | Annotated video (1280 wide, H.264 via ffmpeg) with vehicle/plate boxes and live fused text | `draw` |
| 21 | Full audit log of every OCR read (training-data source) | `reads.csv` |
| 22 | Timing stats per stage (vehicle / plate / OCR ms) in logs | `stats` |
| 23 | GPU fix: onnxruntime-gpu 1.26.0 (CUDA 12 build) + `ort.preload_dlls()` so ONNX models run on the T4, not CPU | notebook cells 1–2 |

## 4. Models and weights

| Role | Model | Source / file | Notes |
|---|---|---|---|
| Vehicle detector | **YOLO26s** (`yolo26s.pt`, COCO) | auto-downloaded by Ultralytics | NMS-free, small-object losses; imgsz 1280 |
| Tracker | **ByteTrack** | Ultralytics built-in | high 0.25, low 0.1, new 0.3, buffer 60, match 0.8 |
| Plate detector A | **open-image-models `yolo-v9-s-608-license-plate-end2end`** | pip `open-image-models==0.6.0` (ONNX, MIT) | global plates |
| Plate detector B | **`plate_detector_yolo11n.pt`** (user's own YOLO11n) | Kaggle dataset `muhammmadammar/anpr-video-detector-model` | auto-added via `/kaggle/input/**/*.pt` |
| Plate detector (available, not yet used in runs) | **`license-plate-finetune-v1x.pt`** — Ultralytics **YOLO11x** fine-tune, 1 class `License_Plate`, 300 epochs, imgsz 640, batch 16, Ultralytics 8.3.123, trained in Colab on a Roboflow "License-Plate-Recognition-11" dataset | project file (≈109 MB) | heavier/more accurate candidate; drop into a Kaggle dataset to add to the ensemble |
| OCR | **fast-plate-ocr `cct-s-v2-global-model`** | pip `fast-plate-ocr==1.1.0` (ONNX) | < 1–5 ms/plate; **not trained on Pakistani plates** |

Install line used: `ultralytics>=8.4`, `fast-plate-ocr==1.1.0`, `open-image-models==0.6.0`, `lap`, then replace `onnxruntime` with `onnxruntime-gpu==1.26.0`.

### Key thresholds (CFG in `anpr_core.py`)
`vehicle_imgsz=1280`, `vehicle_conf=0.20`, `min_vehicle_px=36`, `plate_conf=0.20`, `plate_crop_pad=(0.10,0.18)`, `min_plate_h=9`, `max_reads_per_track=40`, `confirm_reads=12`, `confirm_conf=0.92`, `frame_stride=1`, `emit_min_conf=0.55`, `emit_min_conf_bike=0.40`, `merge_window_s=12.0`, `draw_width=1280`, `save_video=True`.

## 5. Code, notebook and artifacts

### User's folder `C:\Users\saad121\OneDrive\Desktop\ANPR-Claude`
```
anpr-enhanced.ipynb                 OLD notebook (v0: YOLO11n plate detector + fast-plate-ocr + IoU plate tracker)
src/anpr_core.py                    ★ single source of truth for the pipeline (v2 + status column)
tools/build_notebook.py             generates kaggle/anpr-naval-anchorage.ipynb from src/anpr_core.py (and per-video notebooks)
tools/kaggle_runner.py              polls Kaggle kernels, pushes queued ones when a GPU slot frees (max 2 concurrent)
kaggle/anpr-naval-anchorage.ipynb   ★ the Kaggle notebook (core embedded via %%writefile)
kaggle/runs/<name>/                 one notebook + kernel-metadata.json per video:
     anpr-v2-a4-ch8-exit-inside, anpr-v2-japan-exit, anpr-v2-a4-ch6, anpr-v2-qs-chowk
kaggle_outputs/anpr-v2-*/           v1 run outputs (first two videos)
kaggle_outputs/v2/anpr-v2-*/        v2 run outputs (all four videos)
docs/ANPR_research_and_architecture.md
docs/OCR_unreadable_plates_research.md
docs/ANPR_LLM_Context.md            this document
```

### Notebook cells (`anpr-naval-anchorage.ipynb`)
0 intro · 1 install · 2 environment, GPU/ORT check, find videos (`/kaggle/input/**/*.mp4`, optional `VIDEO_NAMES` filter) and extra `.pt` plate models · 3–4 `%%writefile anpr_core.py` · 5 CFG overrides + `CAMERA_PROFILES` · 6 load plate ensemble + OCR (GPU, CPU fallback) and print providers · 7 run every video → `all_events.csv`, `run_summary.csv` · 8 results tables · 9 contact sheets · 10 zip small outputs (`anpr_results_small.zip`, excludes mp4).

### Output files per video (`/kaggle/working/results/<video_stem>/`)
| File | Content |
|---|---|
| `events.csv` | one row per vehicle: `video, plate, confidence, vehicle, first_s, last_s, track_ids, n_reads, support, plate_px_h, image, status` |
| `reads.csv` | every OCR read: `frame, time_s, track_id, vehicle, variant(raw/enh/2row), raw, normalized, valid, mean_char_prob, plate_h_px, sharpness, det_conf, weight` |
| `plates/<video>_<PLATE>_T<track>.jpg` | plate card: vehicle crop + best plate crop + text + conf |
| `contact_sheet.jpg` | grid of up to 40 plate cards |
| `annotated.mp4` | annotated review video (note: some v2 downloads came back 0 bytes; v1 copies are ≈ 28–31 MB) |
| `summary.json` | width, height, fps, frames, processed, seconds, proc_fps, vehicle_tracks, tracks_with_plate_read, plate_events, ocr_reads |
| `bytetrack_anpr.yaml` | tracker config used |
Root: `all_events.csv`, `run_summary.csv`, `anpr_results_small.zip`.

Note: the `status` column was added to `anpr_core.py` after the v2 runs, so the saved v2 `events.csv` files do not have it yet; the current notebook does.

### Project shared files
`ANPR_research_and_architecture.md`, `OCR_unreadable_plates_research.md`, `license-plate-finetune-v1x.pt`, `anpr_results.zip` (results of the **old** notebook from 13 Oct: `output_annotated.mp4`, `plate_log.csv`, `plate_raw_reads.csv`, `plate_summary.csv`, 150+ tiny `cropped_plates/ID<track>_<text>.jpg`; shows the old problems, e.g. AHD613 split across tracks 4/5/6, numeric-only junk like `0417`, `1430`), contact sheets, two extra videos, and `anpr-context-pack/` (this doc + notebook + core).

## 6. Data and videos

| Video | Camera / view | Resolution, codec | Length | Status |
|---|---|---|---|---|
| `A4-CH8-3MIN.mp4` | A4-CH8 "Exit inside" gate | 2560×1440 HEVC 25 fps | 3 min (4,501 fr) | processed v1 + v2 |
| `A2D2_JapanExit3Min.mp4` | A2D2 "Japan exit" gate | 2560×1440 HEVC 25 fps | 3 min (4,649 fr) | processed v1 + v2 |
| `A4CH6_3MIN.mp4` | A4-CH6 (oblique, close cars) | 1920×1080 25 fps | 3 min (4,536 fr) | processed v1 + v2 |
| `A2-D7 10Min QSChowk.mp4` | A2-D7 road overview "S chowk → Q chowk", high pole | 2304×1296 25 fps (container wrongly says 100 fps) | 10 min (14,964 fr) | processed v1 + v2 |
| `A2D4_Japan_10Min.mp4` (project files) | A2D4 Japan, gate area | 2560×1440 HEVC 25 fps | 10.3 min (15,429 fr) | **not processed yet** |
| `video.mp4` (project files) | unknown camera (used by old notebook) | 1920×1080 H.264 25 fps | 2.2 min (3,369 fr) | old notebook only |

Kaggle datasets: `muhammmadammar/naval-anchorage-anpr-videos` (private, the 4 videos), `muhammmadammar/anpr-video-detector-model` (YOLO11n plate detector).
**No labelled ground truth exists yet**, so accuracy is judged visually per plate card.

## 7. Kaggle setup

- Account: `muhammmadammar`. Kernels are private, GPU **NvidiaTeslaT4**, internet enabled, run as **Save Version** so outputs persist (see kaggle.com/code/muhammmadammar).
- `kernel-metadata.json` per run: `id muhammmadammar/anpr-v2-<name>`, `kernel_type notebook`, `enable_gpu true`, `enable_internet true`, `machine_shape NvidiaTeslaT4`, `dataset_sources [naval-anchorage-anpr-videos, anpr-video-detector-model]`.
- Push: `kaggle kernels push -p kaggle/runs/<name>`; queue several with `python tools/kaggle_runner.py <running,csv> <queued,csv>` (Kaggle allows **2 concurrent GPU sessions**).
- Auth: Kaggle CLI reads the token from `KAGGLE_API_TOKEN` or `~/.kaggle/access_token` on the user's PC. **Never put the token in notebooks, docs or chat.** (A token was previously pasted in chat and should be revoked/regenerated.)
- GPU gotcha: Kaggle's latest `onnxruntime-gpu` needs CUDA 13, so ONNX silently fell back to CPU (≈ 2 fps). Fixed by pinning `onnxruntime-gpu==1.26.0` and calling `ort.preload_dlls()`; the notebook prints providers to verify `CUDAExecutionProvider`.

## 8. Results

### Speed (Kaggle T4, every frame analysed)
| Version | 3-min video time | Throughput | Per frame |
|---|---|---|---|
| v1 (plate detector on CPU by mistake) | 41–51 min | 1.5–1.8 fps | vehicle ≈ 40 ms, plate ≈ 440 ms, OCR ≈ 50 ms |
| **v2** | **9–10 min** | **6.7–8.1 fps** | vehicle ≈ 26–40 ms, plate ≈ 55–82 ms, OCR ≈ 2–5 ms |

### v2 per video
| Camera | Frames | proc fps | Vehicle tracks | Tracks with valid read | OCR reads | Plate events |
|---|---|---|---|---|---|---|
| A4-CH8 Exit inside | 4,501 | 8.09 | 401 | 158 | 14,128 | **14** |
| A2D2 Japan exit | 4,649 | 7.42 | 187 | 47 | 8,078 | **12** |
| A4-CH6 | 4,536 | 8.01 | 394 | 59 | 8,092 | **13** |
| A2-D7 QS Chowk | 14,964 | 6.66 | 297 | 84 | 51,997 | **1** |

v1 events: Exit inside 19, Japan exit 11 (v2 removed duplicates/junk such as BBK511, BDK562 = same car as BBK582, B33, LCH517; plates reported by both versions had identical text).

### v2 events (plate, fused conf, vehicle, n_reads, plate px height)
- **A4-CH6:** ABA788 0.95 truck (65 reads, 116 px) ✓ · AAW246 0.92 ✓ · ABV373 0.93 ✓ · AMJ351 0.92 ✓ · BSW789 0.93 ✓ · DB291 0.84 ✓ · BHT842 0.84 (should be **BHW842**, one char wrong) · TV970 0.66 · LD879 0.70 and LO979 0.74 (same car, two events) · S277 0.70 (1 read, 17 px, guess) · PEH7444 0.73 (1 read, 21 px, guess) · I111 0.42 motorcycle (5 reads, 21 px, guess).
- **A4-CH8 Exit inside:** AEF508 0.92 ✓ · AYC878 0.93 bus · BBK582 0.78 (6 tracks merged) ✓ · CBJ2414 0.86 (4 tracks) · BEH894 0.73 · BTX769 0.69 · DBE478 0.65 · LEB531 0.70 · BBL163 0.69 · BGY169 0.63 · BSK592 0.66 · VZ73 0.66 · CZJ2404 0.67 · B11 0.58 (1 read, junk).
- **A2D2 Japan exit:** CAV7666 0.94 ✓ · BSY285 0.93 ✓ · WS335 0.84 · DLC332 0.74 ✓ · EEU808 0.73 · BJE681 0.69 · PC007 0.69 · LBT915 0.58 · BHU114 0.58 · LEA2740 0.58 · DAQ011 0.56 (read off a tanker, wrong) · **CEC2575 0.43 motorcycle** (first bike read).
- **A2-D7 QS Chowk:** only TBV445 0.65 (car parked whole video). Plates detected but reads disagree frame-to-frame (e.g. LWU577 / ISL44 / HGR2455 for one car), so fusion correctly abstains. This camera is an overview; not an ANPR camera.

Local CPU smoke test (30 s gate clip) earlier gave AEF508, BBK582, LEB531 correctly fused.

### Real-time feasibility
- One T4 ≈ one 1440p camera at ≈ 8 fps, latency ≈ 120 ms/frame; a plate result appears 1–2 s after the vehicle becomes readable (or when it leaves).
- 8–10 analysed fps per camera is enough (vehicles visible 2–10 s → 15+ reads).
- For 118 cameras (estimate, not benchmarked): NVDEC hardware decode, 8–10 fps per camera, motion gating of idle cameras, TensorRT FP16 for both detectors, batching across cameras → about **2–3 RTX 4090 / L40-class GPUs**. Peak ≈ 1,200 frames/s, ≈ 400–500 with motion gating.

## 9. Known weaknesses

1. **OCR not trained on Pakistani plates** (biggest accuracy limiter): header strips (ICT-ISLAMABAD, PUNJAB), green tags, PK fonts and two-row bike plates confuse it.
2. **Bikes are the weak spot:** bike plates are detected (18 bike tracks with reads at Japan exit and A4-CH6) but only 2 bike events emitted (CEC2575, I111), both low confidence.
3. **Tiny plates (< 24 px)** produce single-read guesses (S277, PEH7444, B11); `status=review` now flags these.
4. **Similar-character confusions** (B/8, D/0, H/M, W/T): BHT842 vs BHW842, LD879 vs LO979.
5. **Fusion is on decoded strings/top-1 chars**, not full per-position probability vectors; normalisation is post-hoc swapping, not layout-constrained decoding.
6. **Deskew is rotation-only**; no 4-corner perspective rectification for corner cameras.
7. `two_row_to_one` triggers on almost every crop (aspect < 2.4 after padding), so ≈ ⅓ of OCR calls are a 2-row variant even for one-row car plates (extra compute, extra noise reads).
8. Only 35–52 % of reads pass the format check on gate cameras.
9. High-pole overview cameras (QS Chowk) cannot do ANPR in software.
10. **No ground-truth labels → no measured accuracy %.**
11. Duplicate events can still occur when a car's two reads differ by > 1 edit.
12. `license-plate-finetune-v1x.pt` (YOLO11x) not yet evaluated in the ensemble; vehicle detector runs at 1280 (could be 960).
13. Some v2 `annotated.mp4` downloads are 0 bytes (download issue); the two new videos are not processed.

## 10. Next steps (prioritised)

**Measurement first**
- Hand-label 200–300 vehicles (≈ 50 bikes) from the gate videos; report track-level exact match, character error rate, confidence gap (correct vs wrong) and review rate. Accept changes only if exact match rises without review rate exploding.

**Phase 1 — no training (1–2 days)**
1. Logit-level fusion: take fast-plate-ocr's raw (slots × 37) probability matrix, sum log-probs over the best K frames weighted by quality, decode once.
2. Layout-constrained beam decoding with PK grammars (`L{2,3}D{2,4}`, `L{3}YYD{1,4}`, bike `L{3}/D{3,4}`, govt) as a soft prior.
3. ECC-align and average the sharpest crops into one extra "fused" view.
4. Best-frame gating (top 5–8 crops) and per-character abstention (`?`) below calibrated probability.
5. Cut the header strip / green tag via horizontal projection before OCR.
6. 4-corner plate keypoints (YOLO-pose, ≈ 500 labels) + perspective warp.
7. Only apply the 2-row variant when the plate is truly square-ish (bike class or aspect < ≈1.6).
8. Try `license-plate-finetune-v1x.pt` in the ensemble; vehicle imgsz 960; frame stride 2–3; motion gating; plate-only ROI mode for dedicated gate cameras.

**Phase 2 — fine-tuning (largest gain)**
9. Auto-label from tracks: the closest confident frames give the label for the same track's far/blurry crops (free LR/HR pairs; human checks one label per vehicle). `reads.csv` + plate cards are the starting point.
10. 50K–200K synthetic Pakistani plates (all provinces, govt, two-row bikes) with BSRGAN/Real-ESRGAN-style degradation (blur, noise, downscale, HEVC/JPEG, motion, perspective, glare).
11. Fine-tune fast-plate-ocr CCT-S (training CLI) + PARSeq-S or SVTRv2 and ensemble 2:1 at probability level; masking aug, label smoothing, EMA.
12. Fine-tune the plate detector on 1,000–2,000 frames from the 118 cameras including bikes.

**Phase 3 — plate-specific SR / offline**
13. OCR-guided plate SR (LCDNet-style or ICPR-2026-winner joint SR+OCR) only for plates < 25 px; always also OCR the original.
14. Offline re-check of `review` events with heavy models (HAT×4 + PARSeq/CLIP4STR, or a VLM like Qwen2.5-VL).
- **Avoid:** generic Real-ESRGAN on every crop (hallucinates confident wrong characters), diffusion in the live path, piling up unrelated OCR models.

**Deployment**
15. TensorRT FP16 benchmark on an RTX 4090/L40; NVDEC decode (DeepStream or PyNvVideoCodec); store events + crops + short clips, not full annotated video; cross-camera entry/exit linking and watch-lists.
16. **Camera-side:** plate width ≥ 100–130 px at the read point, mount 3–5 m with < 30° vertical angle, shutter ≤ 1/500 s, IR at night, 4–6 Mbps H.265 at gates. Do not count overview cameras as ANPR cameras.
17. Process `A2D4_Japan_10Min.mp4` and `video.mp4`; regenerate a new Kaggle token.

## 11. Key references
- ICPR 2026 Low-Resolution LPR competition (top 5: multi-frame + LR-trained OCR; winner 82.1%) — arXiv 2604.22506
- ICIP 2026 XLPSR (12–20 px plates: ECC align + HAT SR + PARSeq/CLIP4STR, abstain < 0.33) — arXiv 2607.08896
- UFPR-SR-Plates / LCDNet (1.7% LR → 44.7% with 5-frame SR fusion) — arXiv 2505.06393
- MF-LPR² multi-frame restoration — arXiv 2508.14797
- YOLO26 — arXiv 2509.25164 · Layout-independent ALPR (Laroca et al.) — arXiv 1909.01754
- Synthetic data for plate OCR (16 models, 12 datasets) — arXiv 2601.07671 · DashCop two-wheeler plates — arXiv 2503.00428
- fast-plate-ocr — github.com/ankandrew/fast-plate-ocr · open-image-models (YOLOv9 plate detectors)
