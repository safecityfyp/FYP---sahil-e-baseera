# Vehicle Re-Identification (ReID)

Multi-camera vehicle re-identification and re-tracking for the Naval Anchorage CCTV network
(12 NVRs: A1–A4, B1–B4, C1–C4; footage from 9 Oct 2026, about 16:30–18:00).

The pipeline detects and tracks vehicles inside each camera (YOLO11 + BoT-SORT), turns each
tracklet into an embedding (CLIP-ReID, FastReID, DINOv2, SigLIP2), and matches tracklets
across cameras by cosine similarity, without using sighting timestamps for the match.
See `docs/REID_PROJECT_REPORT.md` for the full write-up, results and lessons learned.

Commits in this folder are dated to when each piece of work was actually done (Asia/Karachi time).

## Layout

| Path | What it is |
|---|---|
| `cultus_sightings.csv` | Ground-truth sighting times of the test Cultus on each camera |
| `notebooks/kaggle_step1_tracklets.ipynb` | First Kaggle notebook: cut sighting windows and build tracklets |
| `notebooks/drive_to_kaggle_colab.ipynb`, `notebooks/colab_cells.txt` | Colab helper to copy NVR footage from Google Drive to private Kaggle datasets (token is read from Colab Secrets, never hard-coded) |
| `kaggle_jobs/kaggle_ingest/` | Kaggle job that cuts 2-minute windows around each sighting |
| `kaggle_jobs/kaggle_track/track.py` | Detection + tracking + embedding on the clips |
| `mtmc/associate.py` | Blind cross-camera association on the 2-minute windows |
| `mtmc/full_associate.py` | Builds identity montage sheets from full-footage extraction output |
| `standalone/mtmc_standalone.py` | Single-file `extract` / `associate` / `all` pipeline for a local dual-GPU machine (used for C1–C2) |
| `kaggle/naval_full_extract.{py,ipynb}` | Full-footage extraction run per NVR on Kaggle (attach `naval-oct9-<nvr>` + `naval-reid-weights`) |
| `results/candidates/` | A1 Cultus candidate crops from the first GPU run |
| `results/ranking/` | Zero-shot SigLIP2 ranking per camera, plus review montages |
| `results/blind_reid/` | Blind re-ID montages with the vehicle ReID ensemble (Rank-1 on 41 of 43 cameras) |
| `results/bikes/` | Motorcycle tracklet sheets and bike query results |
| `results/other_vehicles/` | Independent queries (Mehran, white Corolla, white Civic) |
| `results/full_footage/<nvr>/` | First montage sheet from the full-footage blind search of each NVR; `c1c2/` also has the identities CSV, run log and performance summary |
| `docs/REID_PROJECT_REPORT.md` | Project report |

## Not committed

These are kept outside git because they are bulky or redundant:

- `full_*.zip` archives and the remaining full-footage contact sheets (about 1,000 PNGs across all NVRs, over 700 MB). Only the first sheet of each NVR is committed as a sample.
- `drive_list.txt`, a raw listing of the Google Drive folder (file IDs only).
- `mtmc/__pycache__/` and a duplicate copy of `full_associate.py`.
- Raw footage, Kaggle datasets and model weights (private Kaggle datasets `muhammmadammar/naval-oct9-*` and `naval-reid-weights`).

No API tokens or credentials are stored in this folder.
