# ANPR for Naval Anchorage: research and architecture

Prepared 21 Oct 2026 for the 118-camera network. This covers what the current notebook does wrong, what the state of the art looks like, the pipeline I've built, and how it scales to all cameras.

## 1. What I found in your footage and old notebook

**Footage (4 sample videos):** HEVC, 1920x1080 to 2560x1440 at 25 fps. On the gate cameras (A4-CH8 "Exit inside", A2D2 "Japan exit") a car plate is roughly **25 to 40 px wide** in the middle of the frame and maybe 60 to 80 px at closest approach. On the road camera (A2-D7 "S chowk to Q chowk") the plates are 15 to 30 px, so most of them can't be read at all from a single frame. Bikes, tractors and pedestrians share the lanes.

This is the core problem. **Below about 15 px of plate character height, no OCR model reads reliably.** Every serious ANPR result in the literature comes from either more pixels on the plate or from combining many frames of the same vehicle.

**Bugs in the old notebook (`anpr-enhanced.ipynb`):**

| Issue | Effect |
|---|---|
| BGR crops fed to fast-plate-ocr, whose model expects **RGB** | Colour channels swapped on every read, which lowers accuracy |
| Confidence = mean over all 10 output slots, including padding slots that are always ~1.0 | A 5-char read with weak characters still scored about 0.8, so junk passed the 0.40 threshold |
| Tracking plates directly with an IoU tracker | Tiny plate boxes jump between frames, so one car became 3 to 6 track IDs (for example LEC6279 appeared as tracks 123, 124 and 125) |
| "Best text" = highest summed confidence per exact string | No character-level fusion, so BYT722, BYT782 and YVT722 compete instead of combining |
| No plate-format check | Reads like `2804`, `5543`, `TX498` were reported as plates |
| Container FPS taken from OpenCV | QSChowk reports 100 fps for a 25 fps stream, which breaks timestamps and output video speed |

## 2. State of the art (2025 to 2026), and what's practical here

**Detection**
- Two-stage **vehicle then plate** detection is the standard for small plates: detect the vehicle on the full frame, then run the plate detector on the vehicle crop at the detector's full input resolution. Effectively it zooms in 3 to 10 times on every vehicle without tiling the whole frame (Laroca et al., layout-independent ALPR, arXiv 1909.01754; layout-independent VLM ALPR, arXiv 2510.10533).
- **YOLO26** (Ultralytics, Jan 2026) adds small-object losses (ProgLoss, STAL) and NMS-free inference, so it's the vehicle detector I chose ([arXiv 2509.25164](https://arxiv.org/pdf/2509.25164)).
- **open-image-models YOLOv9-s-608** plate detector (MIT, ONNX, trained on global plates) is the strongest free plate detector; your own YOLO11n plate model can be added to the ensemble.

**Recognition (OCR)**
- **fast-plate-ocr CCT-S v2** ([GitHub](https://github.com/ankandrew/fast-plate-ocr)): global plate model, under 1 ms per plate. It was not trained on Pakistani plates (no "Pakistan" in its region list), so a fine-tune on your own crops is the biggest single accuracy win available. The library includes a training CLI.
- Vision-language models (Florence-2, Qwen-VL) read hard plates better but are 100 to 1000 times slower. They suit offline re-checks of low-confidence events, not 118 live streams.

**Low resolution and super-resolution**
- Generic super-resolution (Real-ESRGAN etc.) mostly invents plausible-looking characters and doesn't raise OCR accuracy reliably.
- What works is **multi-frame fusion**. On UFPR-SR-Plates (10,000 tracks), recognition on single low-res images was 1.7%, and rose to 44.7% when OCR outputs from 5 super-resolved frames were fused by majority vote ([arXiv 2505.06393](https://arxiv.org/abs/2505.06393v1)). MF-LPR² (CVIU 2025) reached 86.4% with optical-flow multi-frame restoration ([arXiv 2508.14797](https://arxiv.org/html/2508.14797v1)).

**Oblique angles**
- Recognition degrades sharply past about 45° azimuth ([arXiv 2604.23814](https://arxiv.org/pdf/2604.23814)). Up to about 30°, in-plane deskew plus OCR models trained with perspective augmentation are enough. Beyond that, camera placement has to change.

## 3. The pipeline I built

```
frame ─► YOLO26s vehicle detector (1280px) ─► ByteTrack vehicle IDs
              │ for each vehicle ≥36px, not yet confirmed
              ▼
         vehicle crop ─► plate detector ensemble (YOLOv9-s-608 [+ your YOLO11n]) ─► best plate
              │
              ▼
         padded plate crop ─► deskew ─► upscale + CLAHE + unsharp
              │  (raw and enhanced variants, RGB)
              ▼
         fast-plate-ocr CCT-S v2 (batched) ─► per-character probabilities
              │
              ▼
         Pakistani format check (1-4 letters + 1-6 digits, O/0, I/1, B/8, S/5 fixes by position)
              │
              ▼
         per-vehicle multi-frame fusion: character-level weighted voting
         (weight = detector conf × plate height × sharpness × char probs)
              │
              ▼
         one event per vehicle: plate, confidence, vehicle type, time, best crop
         + merge of duplicate tracks with the same plate within 12 s
```

Why this addresses your camera problems:
- **High mounting and small plates:** the plate detector sees an upscaled vehicle crop, not a downscaled 1440p frame. Fusion uses the 10 to 40 frames a vehicle is visible, and weights the closest, sharpest frames highest.
- **Oblique and corner cameras:** deskew corrects rotation, and per-camera ROI polygons drop far-away or side-lane vehicles that can never be read.
- **Bikes:** vehicle class `motorcycle` is tracked, and two-line bike plates go through the same OCR. The global model has seen some two-row plates, but Pakistani bike plates are where the fine-tune in section 5 matters most.
- **One car = one record:** IDs come from the vehicle, which is large and stable, not the plate.

**Outputs per video:** `annotated.mp4`, `events.csv` (one row per vehicle), `reads.csv` (every OCR read, for auditing and for building a training set), `plates/` (vehicle + plate card per event), `summary.json`.

## 4. Scaling to 118 cameras

| Item | Recommendation |
|---|---|
| Decode | NVDEC hardware decode (DeepStream, or FFmpeg/PyNvVideoCodec). CPU decode of 118 HEVC 1440p streams isn't feasible. |
| Rate | Analyse 8 to 12 fps per camera, not 25. Fusion still gets 10+ reads per vehicle. |
| Motion gating | Skip the vehicle detector on cameras with no motion; most of 118 cameras are idle most of the time. |
| Inference | TensorRT FP16 export of YOLO26s and the plate detector, batched across cameras. |
| Hardware estimate (mine, to confirm with a benchmark on your GPU) | YOLO26s at 1280 should do roughly 250 to 400 frames/s on one RTX 4090/L40-class GPU with TensorRT FP16. 118 cams × 10 fps ≈ 1,200 frames/s peak, about 400 to 500 with motion gating, so **2 to 3 GPUs** (or one GPU per ~40 to 50 cameras). Plate detection and OCR run only on vehicles and add about 20 to 30%. |
| Storage | Store events, plate crops and short clips per event, not annotated video. |
| Cross-camera | Plate text + timestamps let you link entry and exit gates, and flag "entered, never exited" or watch-list hits. |

## 5. What will move accuracy the most, in order

1. **Fine-tune OCR on Pakistani plates.** Use `reads.csv` and the plate crops from these runs to auto-label 3,000 to 5,000 crops, correct them by hand, and fine-tune CCT-S. Expect the biggest jump, especially for ICT, Punjab and Sindh fonts, and for the "ISLAMABAD/PUNJAB" header text the global model doesn't know.
2. **Fine-tune the plate detector** on 1,000 to 2,000 frames from your own cameras, bikes included.
3. **Camera adjustments at the gates.** For ANPR cameras: plate width of at least 100 to 130 px at the read point, mounting at 3 to 5 m, vertical angle under 30°, shutter at 1/500 s or faster, and IR at night. Dedicated ANPR cameras at each gate lane will outperform any software fix on overview cameras.
4. **Offline VLM re-check** of low-confidence events (optional).

Without ground truth labels I can't give an accuracy %, so the Kaggle runs report read-rate per vehicle track. If you can label 100 to 200 vehicles from one video, I'll compute true plate accuracy.
