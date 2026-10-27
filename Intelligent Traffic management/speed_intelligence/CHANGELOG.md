# Changelog

Versions follow `navspeed.__version__`. Each annotated video's header and the Kaggle output `manifest.json` record the version and git commit that produced it.

## 0.2.0 (27 Oct 2026)

- Annotated output videos: speed with error bar, Over 30 / Possibly over 30 tags, plate, reference-car label, header with camera, NVR clock and running counts, legend, notice when a camera fails the calibration gate.
- Kaggle render kernel (`--mode render`) for all five test videos, writing `manifest.json`.
- Calibration quality gate: parameters at a search limit, roll above 12 degrees, unstable height or fewer than 10 moving cars make a camera tracking-only.
- Vertical structure (poles, walls) constrains tilt and roll during calibration.
- Speed gating: vehicles entering or leaving the view, suddenly shrunk boxes (trees, bushes), boxes the 3D model cannot explain, and one-off tracker jumps are not used.
- Plates are shown only at confidence 0.5 or higher.
- Second-by-second comparison with the GPS Track sheet (`per_second_truth.py`).

## 0.1.0 (26 Oct 2026)

- First clean-slate pipeline: RF-DETR + ByteTrack extraction, NVR clock reading, CLIP body type, plate reading from ANPR-Claude, box-fit calibration with bootstrap, RTS speed with error bars, 30 km/h tags, GPS scoring, Kaggle extraction and analysis kernels.
