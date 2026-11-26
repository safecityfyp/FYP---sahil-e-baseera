# Naval Anchorage CCTV Re-ID: Project Report

Covers the whole thread: what was done, what went wrong, the setup, the end result, and why the workflow ended up as it did. No credentials are included. Where something is an estimate or was not verified, it says so.

---

## 1. Summary

**Goal.** Re-identify vehicles and bikes across the Naval Anchorage CCTV network: 12 NVRs (A1–A4, B1–B4, C1–C4), 105 channels, footage of 9 Oct 2026. The matching had to use appearance embeddings only, with no sighting timestamps. A person then checks the result on montage sheets that show the camera and time of every sighting.

**What exists now.**
- Every NVR has been processed on its full footage, not 2-minute windows: A1–A4, B1–B4, C3, C4 on Kaggle, and C1–C2 on the team's own dual-GPU machine.
- Montage sheets, one row per vehicle or bike, each thumbnail labelled with camera and time.
- A standalone script, `mtmc_standalone.py`, that does the whole pipeline on a local GPU server.
- A combined all-NVR search for 10 of the 12 NVRs (A1–A4, B1–B4, C3, C4).

**What is not done or not verified.**
- C1–C2 are not merged into the combined set (different pipeline and file format).
- Cross-NVR matches use appearance only. The camera-graph gating is written into the standalone script but has never been run with a real graph, because the graph CSVs were never supplied.
- Most of the full-footage sheets were not reviewed by a person or by me. Only the A1 first sheet was looked at, and its first five rows looked right. Precision on the full-footage sets is therefore unmeasured.

---

## 2. What was done, in order

1. **Early work: matching a known car with known times.** The first versions looked for one target car (a Cultus) across cameras using known sighting times to pick candidate clips. The user's labels on pinned images ("this is correct", "this is wrong") were used to judge the results. This was candidate generation, not end-to-end re-ID.
2. **Footage ingestion.** The footage sits on Google Drive (about 321 videos, around 1 GB each, roughly 200 GB). Drive's download quota blocked reading it directly, so it was copied to Kaggle through a Colab notebook (section 3).
3. **Blind, embedding-only re-ID on 2-minute windows.** The user asked for the 2-minute clips to be kept but for the timing information to be removed, so that matching is by embeddings. I researched models, built a pipeline (detect, track, embed, associate), and tested several embedding models.
4. **Model comparison and a reality check.** CLIP-ReID and FastReID, both trained on VeRi-776, came out best for cars. I then explained honestly what the earlier code did and what latency to expect on the user's RTX 5070 Ti.
5. **Bikes.** The user asked what happens for bikes. I added a bike-with-rider crop and tested it. The models were never trained on bikes. CLIP-ReID transferred reasonably, but look-alike bikes cause false matches.
6. **Independent tests.** On the user's request I ran queries on other cars (white Corolla and Civic sedans, plus three automatically picked cars). These are awaiting the user's labels.
7. **Full-footage pipeline.** The user asked for the entire footage of all NVRs to be processed, with every vehicle and bike matched across all cameras. I wrote the Kaggle script (`full.py`) and an association and montage script (`full_associate.py`), ran A1 as a pilot, then ran the other NVRs.
8. **Standalone script.** For the user's dual RTX 5070 Ti server I wrote `mtmc_standalone.py`: tracking, embedding on both GPUs, topology-aware association, and sheets, in one file.
9. **Scale-out.** Kaggle allows only 2 GPU sessions at once, so runs were queued. The user added a second Kaggle account to run C3 and C4, and ran C1–C2 locally with the standalone script.
10. **Delivery.** Per-NVR sheet zips, plus combined sets, were delivered as the runs finished.

---

## 3. Challenges and how each was resolved

| Challenge | What happened | Resolution |
|---|---|---|
| **Google Drive download quota** | Reading the shared Drive files directly failed with "quota exceeded" on most videos. Only 90 of 321 videos could be catalogued. | Stopped cataloguing so the quota wasn't burned further. Wrote a Colab notebook, run once under the footage owner's Google account, that mounts Drive and uploads each NVR as a private Kaggle dataset (`naval-oct9-a1` … `c4`). That route isn't subject to the public-link quota. |
| **Colab Drive mount** | The mount failed at first and the folder name didn't match what the notebook expected (for example `a3` lower-case). | Revised the notebook so the user could set the source folder name, and printed the folder list so mismatches are visible. After the user's fixes the mount worked. |
| **Network blocks in my own environment** | The proxy blocked Hugging Face and the PyTorch download site, and `gdown` failed. | Used PyPI for PyTorch, GitHub for code, and a direct Drive "usercontent" URL (curl) for the CLIP-ReID weights. |
| **Hikvision file format** | Exports start with a private `IMKH` header and can't be seeked. | The Colab step converts them to normal MP4 without re-encoding. The standalone script also strips the header if it meets one. |
| **B2 clock problem** | B2 clips are timed 20:00–21:00, while the target car passed B2 at about 17:15–17:38. | Flagged to the user as a probable clock error or wrong export window. Never resolved. The standalone script has a per-NVR clock offset option (`--offsets`), but no offset for B2 was supplied. A1's on-screen time was found to be about 3–4 seconds ahead of its file name time. |
| **Missing channels** | A3 has only channels 1–7 on Drive. Some sightings listed A3-CH8, CH13 and CH14, which had no footage. | Reported to the user. Those cameras simply have no footage in the data. |
| **Hedge-blocked cameras** | The master list rates some cameras (for example A2-D7) as high-quality for plate reading, but the moving lane is behind a hedge. | Treated such cameras as time-and-direction confirmers, not appearance anchors, in the camera-role design. |
| **Parked cars and duplicates** | Parked vehicles produce tracklets that match everything. | Tracklets with almost no movement (less than 0.6 × box width) are skipped for embedding. A same-camera, overlapping-time pair can never be merged. |
| **Model choice** | A general-purpose model (SigLIP2) gave scores around 0.9 for everything, so it ranked poorly. | Replaced it with vehicle-specific models (CLIP-ReID plus FastReID). |
| **Re-ranking** | k-reciprocal re-ranking made results worse on small galleries. | Dropped it. |
| **Bikes** | The models never saw bikes in training. Many cheap red 70 cc bikes look the same. | Used bike plus rider as one crop and a stricter bike threshold. Fine-tuning and travel-time gating would be needed for reliability. |
| **Kaggle output downloads** | Downloading many files was rate-limited (HTTP 429). | Packed outputs into two zips per run (`meta.zip`, `thumbs.zip`) and downloaded one file at a time with retries. |
| **Kaggle GPU session limit** | Only 2 GPU kernels per account at once, so the other NVRs queued. A cancelled run (A4) kept a slot occupied for hours. | Queued pushes as slots freed up. The user added a second account, which ran C3 and C4. A stuck queued C4 run was deleted and re-pushed. |
| **Kaggle runtime** | A1 took about 3 hours on a T4 for 13.5 hours of footage (about 4.6× real time). The sessions cap at about 11–12 hours. | Added a time-limit guard in `full.py`. Larger NVRs (C1, C2) were run locally instead. |
| **Local machine limits** | The user's machine for C1–C2 had too little free disk for my remote workspace, so I couldn't run commands there. | Read the results by staging individual files instead. |
| **Secrets in chat** | API tokens were pasted into chat. | Told the user to revoke them and to put tokens into the environment settings instead. This report contains none. |

---

## 4. Setup and configuration

### 4.1 Models
- **CLIP-ReID, ViT-B/16, VeRi-776 weights.** Image encoder plus bottleneck layers. Output is 768 + 512 = 1280 dimensions. Input 256×256, mean and std 0.5, flip-averaged.
- **FastReID SBS R50-IBN, VeRi-776 weights.** 2048 dimensions. Input 256×256, 0–255 pixel range, flip-averaged.
- **Combined embedding.** Concatenation of the CLIP-ReID vector and 0.7 × the FastReID vector (each L2-normalised first), then L2-normalised again. 3328 dimensions. Similarity is cosine.
- **Detector and tracker.** YOLO11 (small model in the full runs) with BoT-SORT. Classes: person, car, motorcycle, bus, truck.
- **Weights dataset.** Private Kaggle dataset `naval-reid-weights` with the CLIP-ReID VeRi checkpoint, the FastReID VeRi checkpoint, a standalone `clipreid_vit.py` (copy of the CLIP-ReID vision transformer, to avoid its extra dependencies), and a tarball of the FastReID code.

### 4.2 Per-vehicle processing
1. Decode with ffmpeg at 5 fps, scaled to at most 1280 px wide.
2. Detect and track. The tracker is reset for each file.
3. A tracklet needs at least 4 detections.
4. **Bikes:** a motorcycle box is merged with any person box whose centre is within the bike box (±0.3 × width horizontally, from 1.3 × height above to the bottom), so the crop is bike plus rider.
5. Pick up to 8 crops per tracklet. Quality score = box area × detector confidence, × 0.3 if the box touches the frame edge, spread over time. Crops narrower than 36 px are ignored.
6. Embed each crop, then average the embeddings with quality weights and normalise.
7. Mark the tracklet **static** (no embedding) if it moved less than 0.6 × its mean box width.
8. Save a thumbnail (at most 200×128 JPEG) plus metadata: camera, NVR, file, class, start and end time, boxes.

### 4.3 Association (blind, across cameras)
- Within the same vehicle family only (bikes with bikes, everything else together).
- Cross-camera only. Top-10 neighbours per tracklet; an edge needs mutual neighbours.
- **Thresholds:** cosine ≥ 0.55 for vehicles, ≥ 0.62 for bikes.
- Edges are merged strongest first with union-find. A merge is blocked if a group would exceed 40 members, or if two members are on the same camera at overlapping times.
- Only groups seen on at least two cameras are kept. Sorted by confidence (mean pairwise similarity).
- **Sheets:** 5 identities per sheet, up to 8 thumbnails per row, each labelled `camera HH:MM:SS`.

### 4.4 Topology-aware gating (standalone script only)
- Inputs: edge CSVs from the camera graph (`source_camera, target_camera, distance_m, time_s`) and an optional `chmap.csv` mapping our camera IDs (such as `A1-D07`) to graph camera IDs.
- Uses NetworkX shortest-path travel time between cameras.
- A match is dropped if the time gap is shorter than half the path travel time (too fast), if the gap exceeds the maximum for known paths (default 1 hour), or if it is outside the clock slack (default 30 s).
- Soft score: a small bonus for cameras within 2 minutes of each other on the graph, and a small penalty that grows with distance.
- **Status:** coded, never run on real graph data. The graph files weren't provided, and my camera-to-site name mapping from the visualisation script was never verified.

### 4.5 Camera roles (design from the master list)
- Gates: anchors with plates and close views.
- Road cameras: rank candidates.
- Blocked or weak cameras (for example behind a hedge): confirm time and direction only.
- The master list has 105 channels (the proposal text said 118). I never read the 256 KB master list text in full.

### 4.6 Infrastructure
- **Colab:** one notebook mounts Drive, converts Hikvision files, uploads each NVR as a private Kaggle dataset, and writes `catalogue.csv` (file, camera, start, source format, size, codec, resolution, fps, duration).
- **Kaggle datasets:** `naval-oct9-a1` … `naval-oct9-c4`, plus the weights dataset.
- **Kaggle kernels:** `naval-oct9-full-<nvr>`, GPU on, internet on.
- **File name patterns handled:** A1 `NVR_chN_main_YYYYMMDDHHMMSS_YYYYMMDDHHMMSS.mp4`; A2, B4 and C-series `D0N_YYYYMMDDHHMMSS.mp4`; B2 `ChN_YYYYMMDDHHMMSS.mp4`.
- **Two Kaggle accounts** were used so that two NVRs (C3, C4) could run in parallel with the first account's queue.

### 4.7 Scripts and where they are
| File | Purpose |
|---|---|
| `/mnt/project-files/reid/mtmc/full_associate.py` | Association and sheets from Kaggle `meta` output |
| `/mnt/project-files/reid/standalone/mtmc_standalone.py` | Complete standalone pipeline for a local multi-GPU server |
| Kaggle `full.py` (kept in the working area) | Per-NVR extraction on Kaggle |
| `/mnt/project-files/reid/drive_to_kaggle_colab.ipynb` | Drive to Kaggle copy |

Standalone usage:
```
python mtmc_standalone.py all --root /data/footage --weights ./weights --out ./run \
  --gpus 0,1 --edges graph_A_survey_edges.csv --chmap chmap.csv --offsets A1=-3.5
```
The standalone script is resumable (finished files are skipped), runs one or more workers per GPU, and needs a PyTorch build with CUDA 12.8 or newer for the RTX 5070 Ti.

---

## 5. End result

### 5.1 Earlier windowed test (labelled by the user)
- On cars, over 43 cameras: **rank-1 about 95%, rank-5 100%**. The labels came from the user's reviews and were described at the time as flattering. They are not a clean benchmark.
- CLIP-ReID was the best single model on both cars and bikes. The CLIP-ReID plus FastReID ensemble was the best for cars.
- Bike queries were weaker: false matches among look-alike bikes. The user marked several top results as wrong.
- k-reciprocal re-ranking hurt.

### 5.2 Full-footage runs (identities seen on two or more cameras)
| Set | Sheets | Identities | Bikes |
|---|---|---|---|
| A1 | 39 | 191 | 52 |
| A2 | 75 | 374 | 174 |
| A3 | 52 | 258 | 43 |
| A4 | 73 | 365 | 34 |
| B1 | 16 | 76 | 9 |
| B2 | 25 | 125 | 38 |
| B3 | 16 | 78 | 40 |
| B4 | 122 | 610 | 89 |
| C3 | 35 | 174 | 9 |
| C4 | 13 | 62 | 11 |
| **Combined (A1–A4, B1–B4, C3, C4)** | **519** | **2,593** | **595** |
| C1–C2 (standalone script, local run) | 61 | 303 (260 span both NVRs) | not counted |

- **A1 speed:** 13.5 hours of footage in about 3 hours on a Kaggle T4 (about 4.6× real time).
- **C1–C2 run:** 5.9 hours on the user's machine, 6,940 moving tracklets, exit code 0. GPU use was low; tracking was the bottleneck.

### 5.3 Outputs
In `/mnt/project-files/reid/`: `full_a1.zip` … `full_b4.zip`, `full_c3.zip`, `full_c4.zip`, `full_all.zip` (combined, about 280 MB), `full_c1c2.zip`, and the matching unzipped folders. `full_combined.zip` is an older set and is superseded by `full_all.zip`.

### 5.4 Caveats (read before trusting the numbers)
- **Precision of the full-footage sets is unknown.** Identity counts are not a measure of correctness. Only the first A1 sheet was looked at.
- **Cross-NVR matches are appearance-only** and need checking, especially for look-alike cars and bikes.
- **Camera-graph gating has not been tested.**
- **The B2 clock issue is unresolved.** Any time-based gating involving B2 would be wrong until that's fixed.
- **C1–C2 are not merged** into the combined set.
- **Missing cameras:** A3 channels 8, 13, 14 have no footage.
- The earlier 43-camera accuracy used labels that were flattering, so it should not be quoted as a general figure.

---

## 6. How the result was reached, and why the workflow looks like this

### 6.1 Path
1. **Start narrow.** Find one known car across cameras using times. This produced a rough pipeline and gave the user's labels.
2. **User pushed for real re-ID.** Remove the timestamps, rely on embeddings. That meant tracklets per camera, one embedding per tracklet, and a cross-camera association step.
3. **Evaluate models on the user's labelled results.** General-purpose embedding models (including SigLIP2 and DINOv2) were weaker than vehicle-trained models, so the final choice was CLIP-ReID plus FastReID.
4. **Honest reality check.** The user asked directly whether true re-ID had been done. I separated "ranking candidates picked by known times" from "blind re-ID" and corrected the earlier claims.
5. **Extend to bikes, then to other cars.** Tests showed bikes transfer only partly, and other car types need more data.
6. **Scale to full footage.** Pilot on A1 to measure speed and output quality, then run the rest, and finally a standalone script for the user's own servers once Kaggle's limits became the bottleneck.

### 6.2 Why this workflow (research basis)
- **Vehicle re-ID models beat general models** on this task. CLIP-ReID (a CLIP-based re-ID method) and FastReID are strong public baselines, and both have VeRi-776 checkpoints. VeRi-776 is a vehicle re-ID benchmark with cameras on real roads. I did not verify these claims against the original papers in this thread; they rest on published benchmark reports I know from training and on the user's own labelled tests here.
- **Per-tracklet pooling**, not single-frame matching, gives more stable identity vectors. Quality weighting favours large, clear, unclipped views.
- **Combining two models** (a transformer-based and a convolutional one) was chosen because the two make different mistakes. The 0.7 weight on FastReID was chosen by hand and has not been tuned.
- **Cannot-link constraints** (same camera, overlapping time) are standard in multi-camera tracking and cost nothing.
- **Time and camera-graph gating** is the standard way to remove look-alike false matches in multi-camera tracking. This was the user's suggestion, and it fits the physical layout.
- **Kaggle plus Colab** were used because this thread's own machine has no GPU and the footage is on Drive. The standalone script exists because the user has a dual RTX 5070 Ti server with the footage locally, so Kaggle's quotas and queue stop mattering.
- **Why not re-ranking:** it was tried and it hurt on small galleries.

### 6.3 Why the C1–C2 run differs
C1–C2 were the largest NVRs and were run on the user's own hardware with the standalone script rather than queued on Kaggle. That is why they use a different code path and output format.

---

## 7. Suggested next steps
1. Spot-check sheets and send corrections, so precision can finally be measured per model and per threshold.
2. Supply `cameras_metadata.csv`, `sites.csv`, the two edge CSVs and a channel-to-camera map, so graph gating can be tested.
3. Resolve B2's clock offset.
4. Convert C1–C2 output into the Kaggle format and rebuild the combined set with all 12 NVRs.
5. If bikes and white sedans stay weak, fine-tune CLIP-ReID on the user's labelled pairs.
6. Rotate any API tokens that were pasted into chat.
