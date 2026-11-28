# A1 vehicle detector and tracker comparison

29 November 2026 · SafeCity vehicle Re-ID · Naval Anchorage

**Recommended configuration for the next versioned A1 export:** YOLO11m with BoT-SORT and buffer 90. It led the reviewed sample on complete single-ID trajectories and tied for the most reviewed trajectories with a crop passing the size and edge screen. YOLO26m had slightly higher detection coverage. The differences are small relative to the uncertainty in this sample.

## Study design

Both detectors processed identical frames from 18 randomly sampled 90-second windows across all nine A1 cameras. Two separate truck windows added 100 seconds of footage. The main sample contained 8,100 evaluated frames and the truck windows contained 500, excluding a five-second tracker warmup per window. Predictions were replayed through the same three tracker settings for each detector. Both detectors ran at 5 fps with 960-pixel square input and FP16 on one RTX 5070 Ti. BoT-SORT used motion association with appearance matching and camera-motion compensation disabled.

The source review covered 47 trajectories at 145 visible checkpoints in the main sample, with vehicle references on seven cameras. Two other cameras were processed and contributed sampled footage without selected vehicle trajectories. The reviewed set contains 25 car, 18 motorcycle, one bus and three truck trajectories. The separate truck challenge added three trajectories and ten checkpoints. Source-only annotations were checked for visibility before final scoring. A complete trajectory has a single ID at every reviewed point with no observed reuse for another reviewed vehicle.

## Main results

| Detector | Correct-class checkpoints | Warm median time per sampled frame | Correct boxes in blind spot check |
|---|---:|---:|---:|
| YOLO11m | 131/145 (90.3%) | 8.03 ms | 26/26 decidable, 6 unclear |
| YOLO26m | 133/145 (91.7%) | 7.94 ms | 29/30 decidable, 2 unclear |

The correct-class coverage difference was +1.38 percentage points for YOLO26m. The paired camera bootstrap interval was −4.30 to +7.43 points. Timing uses the 13 main windows whose decoded frames were loaded into RAM before timing. It includes detector preprocessing and output transfer. The blind spot check sampled 64 raw boxes at confidence 0.25 or above. The only clear class error was a passenger minivan predicted as a truck. The sampled boxes include repeated views of some vehicles.

| Detector | Tracker | Complete trajectories | Trajectories with a crop passing size and edge screen | Single-crop IDs in all main windows |
|---|---|---:|---:|---:|
| YOLO11m | ByteTrack 30 | 30/47 | 29/47 | 139 |
| YOLO11m | ByteTrack 90 | 30/47 | 29/47 | 122 |
| YOLO11m | **BoT-SORT 90** | **31/47** | **29/47** | **103** |
| YOLO26m | ByteTrack 30 | 28/47 | 26/47 | 140 |
| YOLO26m | ByteTrack 90 | 28/47 | 26/47 | 128 |
| YOLO26m | BoT-SORT 90 | 28/47 | 28/47 | 120 |

With YOLO11m, BoT-SORT preserved one additional van trajectory as it left the CH6 frame. With ByteTrack, the longer buffer cut single-crop exports with each detector and left the sparse continuity score unchanged. The YOLO11m versus YOLO26m continuity difference with BoT-SORT was +6.38 percentage points, with a paired camera interval of −4.00 to +15.09. Fewer single-crop IDs can reduce review workload, but full-window ID counts cannot establish how many physical vehicles were captured. The size and edge screen measures crop geometry.

Both detectors gave the correct class at all ten challenge checkpoints and all six configurations preserved the three challenge trajectories. YOLO26m with ByteTrack did not export an eligible crop on one of the reviewed truck IDs. The truck sample is small and separate from the main comparison.

## Decision for A1

Use YOLO11m with BoT-SORT 90 for a versioned A1 re-export, then check a sample of the new crop sets before expanding to A2–A4. Prioritize stable single-camera track IDs and crop availability when creating the Re-ID gallery. Keep YOLO26m as the detector alternative, particularly for coverage and large-vehicle follow-up. These sparse checkpoints can miss switches between reviewed moments. The study uses footage from one day and provides neither full-frame detection precision and recall nor an exhaustive tracking metric.

[Board figure](A1_Detector_Tracker.png) · [Reproducible protocol](../Experiments/A1_Detector_Tracker_20261129/Protocol.md) · [Recorded results](../Experiments/A1_Detector_Tracker_20261129/results.json)
