# Speed intelligence (navspeed)

Automatic, self-calibrating vehicle speed measurement for the Naval Anchorage CCTV network, with a 30 km/h monitoring tag and plate reading. This replaces the earlier `automatic speed estimation` runtime, which is kept only as a reference.

## Pipeline

| Stage | Where | Module | What it does |
| --- | --- | --- | --- |
| Extract | GPU (Kaggle T4 or the control-room server) | `extract.py` | RF-DETR detection every 2nd frame, ByteTrack, the 12 largest unclipped views per vehicle, a median background frame, and the NVR on-screen clock read to one frame |
| Enrich | GPU | `enrich.py`, `attributes.py`, `plates.py` | Body type and colour (CLIP zero-shot), plate detection + OCR with Pakistani format rules and multi-frame character voting |
| Calibrate | CPU, once per camera | `calibrate.py`, `lines.py`, `camera.py` | Focal length, tilt, roll and height from moving vehicles as 3D boxes of known body-type size, plus vertical structure (poles, walls) for tilt and roll; track bootstrap for uncertainty |
| View check | CPU, every video | `viewcheck.py` | Reuses the stored calibration unless the background has shifted (camera bumped or repointed) |
| Speed | CPU | `speed.py` | Box-fit ground positions, occlusion and shape gating, measurement zone, constant-acceleration RTS smoother with jump rejection, pass speed with a 95% error bar, 30 km/h tags |
| Evaluate | CPU | `evaluate.py`, `gps.py`, `score_reference.py`, `per_second_truth.py` | Finds the reference Cultus, scores passes and every second against the GPS Track sheet |
| Evidence | CPU | `render.py`, `overlay.py` | Annotated clips, metric ground-grid check images |

## Run

```powershell
# GPU stage on Kaggle (dataset: naval-anchorage-speed-data)
python kaggle/build_kernel.py --slug navspeed-extract --out kaggle/runs/navspeed-extract
python -m kaggle kernels push -p kaggle/runs/navspeed-extract

# CPU stages on the extracted folders
python run_analysis.py --runs <extract>/A2-D7_10Min_QSChowk ... --gpx "GPS Logger log file 01.gpx" --out results
python score_reference.py --runs <extract dirs> --results results --gpx "GPS Logger log file 01.gpx"
python per_second_truth.py --runs <extract dirs> --xlsx "SafeCity - Master Camera List.xlsx" --stills "<Car On Each Camera>" --out results
python -m unittest discover -s tests -t .
```

## Practices built in

- Time comes from the NVR clock burned into the picture, read at the frame where the second changes, never from container timestamps (decoders disagree on lead-in frames).
- A speed is published only for a measurable pass (enough distance and time inside the camera's measurement zone) and always with an error bar; the tag uses the error bar ("Over 30" only when the whole bar is above 30).
- Boxes cut by the frame edge, overlapped by another vehicle, suddenly shrunk (trees, bushes) or not explained by the 3D vehicle model are not used.
- The reference car's GPS passes are never used to calibrate; they only score.
- Every output records which camera model and settings produced it.
- Permissive-licence components (RF-DETR, supervision, open-image-models, fast-plate-ocr, open_clip, RapidOCR).

## Known limits (26 Oct 2026)

- Lens distortion is not yet corrected (`lens.py` finds too few long edges on these frames).
- Body type comes from zero-shot CLIP; a classifier trained on local models will tighten the size prior.
- Ground truth is a 1 Hz phone GPS whose clock is not synchronised with the NVRs; slow gate passes and hard braking make it weak. See `results/`.
