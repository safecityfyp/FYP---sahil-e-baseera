# TrackTrack follow-up on A1 CCTV

29 November 2026 · SafeCity vehicle Re-ID · Naval Anchorage

**Keep YOLO11m + BoT-SORT 90 for the first versioned A1 export.** Tuned YOLO26m + TrackTrack matched the baseline on complete trajectories. The baseline yielded a crop that passed the size and edge screen for two more reviewed vehicles.

Both detectors reused their original A1 detections. TrackTrack was replayed with shared and detector-tuned settings in Ultralytics 8.4.63. The tuning search used the six windows on CH1, CH2 and CH10 and tested 24 presets per detector. Evaluation used the remaining 12 sampled windows, with 26 reviewed trajectories at 78 checkpoints across four of those cameras. The windows and sparse source annotations come from the previous study. The crop comparisons use newly decoded original pixels and the same crop writer as the baseline.

| Detector and tracker | Complete single-ID trajectories | Trajectories split across IDs | Trajectories with screened crops |
|---|---:|---:|---:|
| **YOLO11m + BoT-SORT 90** | **19/26** | 2 | **17/26** |
| YOLO11m + TrackTrack, shared | 18/26 | 0 | 14/26 |
| YOLO11m + TrackTrack, tuned | 18/26 | 2 | 15/26 |
| YOLO26m + BoT-SORT 90 | 17/26 | 2 | 15/26 |
| YOLO26m + TrackTrack, shared | 18/26 | 0 | 14/26 |
| YOLO26m + TrackTrack, tuned | **19/26** | 0 | 15/26 |

Tuned YOLO26m + TrackTrack completed the same 19 trajectories as the YOLO11m baseline. It gained one complete trajectory over the shared TrackTrack preset, a white car partially obscured by a van on CH5. Across all six configurations, the reviewed points had zero observed joins between different vehicles. Each configuration completed all three trajectories and produced screened crops for all three in the separate truck challenge. The follow-up verified 56 new manifests and 5,226 crop files.

| TrackTrack preset | High / new-track confidence | Match threshold | Confirmation length |
|---|---|---:|---:|
| Shared | 0.25 / 0.25 | 0.70 | 3 updates |
| Tuned for YOLO11m | 0.35 / 0.40 | 0.80 | 2 updates |
| Tuned for YOLO26m | 0.25 / 0.25 | 0.80 | 2 updates |

All TrackTrack presets use a low-confidence cutoff of 0.10 and a 15-update lost-track buffer at 5 fps. The experiment disables appearance matching and camera-motion compensation. The saved detection boxes do not include raw model proposals for TrackTrack’s additional recovery path. Sparse review may miss errors between checkpoints, and the crop screen measures size and frame-edge distance.

[Board figure](A1_TrackTrack.png) · [Experiment protocol](../Experiments/A1_TrackTrack_Final_20261129/Protocol.md) · [Exact settings](../Experiments/A1_TrackTrack_Final_20261129/configs.json) · [Recorded results](../Experiments/A1_TrackTrack_Final_20261129/results.json)
