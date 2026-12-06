# ANPR for Naval Anchorage (Sahil-e-Baseera)

Vehicle-first, track-based number plate recognition for the 118 ordinary IP
cameras at Naval Anchorage, Islamabad. Handles high mounts, oblique corner
views, mixed resolutions, dirty plates and two-row motorcycle plates by
tracking each vehicle and fusing OCR reads from every frame into one event.

## Layout

| Path | What it is |
|---|---|
| `src/anpr_core.py` | Current pipeline (v2) |
| `src/anpr_core_v1.py` | Frozen first pipeline, kept for comparison |
| `kaggle/anpr-naval-anchorage.ipynb` | Kaggle notebook built from the core |
| `kaggle/runs/` | Per-camera Kaggle kernels from 21 Oct 2026 |
| `kaggle/nvr_runs/` | One kernel per NVR for the v1-vs-v2 run on all 95 cameras |
| `kaggle/nvr_catalogues/` | File catalogues of the 12 NVR exports (9 Oct 2026) |
| `tools/` | Notebook/kernel builders, Kaggle queue runner, GPU worker, result collector |
| `docs/` | Research and architecture, OCR research, LLM context pack |
| `results/` | Summaries, events and comparison tables (no videos) |
| `showcase/` | Example contact sheets |

## Pipeline in one line

YOLO26s vehicles + ByteTrack, then plate detector ensemble on vehicle crops,
then enhancement (deskew, upscale, CLAHE), then fast-plate-ocr on raw,
enhanced and two-row variants, then Pakistani format normalisation, then
weighted multi-frame fusion into one plate event per vehicle.
See `docs/ANPR_LLM_Context.md` for the full description.

## Results (95 cameras, 2-minute window each)

| | v1 | v2 |
|---|---|---|
| Plate events | 166 | 197 (149 confirmed) |
| Motorcycle plates | 11 | 33 |
| Speed (fps, T4) | 7.26 | 6.75 |

Full tables: `results/nvr/comparison_all_cameras.csv`.

## Running on Kaggle

Kaggle auth comes from `KAGGLE_API_TOKEN` or `~/.kaggle/` on your machine.
Never put tokens in notebooks or this repo.

    python tools/build_nvr_runs.py
    RUNS_DIR=kaggle/nvr_runs python tools/kaggle_runner.py <running> <queued,...>
    python tools/collect_nvr_results.py
