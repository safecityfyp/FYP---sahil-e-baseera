# Naval Anchorage speed estimation: Cultus validation report

Generated 2026-12-02 by navspeed (local rebuild, D:\Oc16CCTV\SpeedEstimation).

## Summary

- Cameras with a Cultus sighting: 50. Cameras scored against GPS: 36 (excluded: no reliable GPS reference within 20 m of the site, or the Cultus not identifiable in view; see table).
- Per-second mean absolute error against the 1 Hz GPS track, averaged over cameras: **7.8 km/h** using the sheet clock offsets as given, **4.0 km/h** after aligning each camera clock (best shift within ±12 s).
- Median camera error: 6.6 km/h (sheet offsets), 2.5 km/h (aligned). Cameras within 3 km/h (aligned): 21/36; within 5 km/h: 25/36.
- Calibration is fully automatic from normal traffic in each camera's own footage; no clicks, no GPS. The 'aligned' figure picks the best clock shift per camera, so it is an optimistic bound; the 'sheet offsets' figure is the pessimistic one, and the truth for the speed estimator lies between.
- Speeds are reported per second of camera time (they change every second; there is no frozen per-track value). Vehicles above 30 km/h are flagged OVERSPEED in the videos.

## Method

1. **Detection and tracking.** YOLO26m (the locked SafeCity weights) at 1280 px with tuned TrackTrack (Ultralytics 8.4.63 runtime), every second frame (12.5 fps) for ±4 min around each sighting. Calibration uses the same 8-minute window (no full-hour pass), and speeds/videos cover the 2 minutes around the sighting.
2. **Capture alignment.** Each Cultus PNG is matched to its exact video frame (normalised thumbnail difference), which ties the visible OSD clock to the video timestamps.
3. **Automatic calibration** (pinhole camera over a flat road, focal length, tilt, roll, radial distortion, height):
   - Geometry: minimise (a) the within-track spread of ground speed (cars keep roughly steady speed across one view, while a wrong tilt or focal length makes them speed up or slow down with depth) plus (b) the spread of the camera height implied by every car's footprint (under the right geometry every car implies the same height wherever it is in the image), with a weak prior for typical CCTV lenses. Coarse grid, then Nelder-Mead.
   - Scale: camera height = median over thousands of car detections of the generic car footprint (4.0 × 1.7 m, seen across the viewing ray) divided by the box bottom-edge ground width.
   - Cameras with fewer than 15 moving cars in the window keep a typical-CCTV prior geometry and take only the scale from the cars that passed (flagged low_traffic_prior).
4. **Speed.** Each detection is explained by a class-sized 3D box on the road (grid search plus robust Gauss-Newton, edges cut by the frame border ignored), giving a metric ground position that does not slide when a vehicle is truncated or partly hidden by trees. Positions are smoothed with a constant-velocity Kalman/RTS smoother whose noise follows the local pixel-to-metre Jacobian, with outlier gating for occlusion jumps. Speed per OSD second is the distance travelled within that second.
5. **Ground truth.** GPS speed (1 Hz) averaged over the same second, at camera time + the 'NVR clock offset (s)' from the Master Camera List. Because those offsets are rough (closest-approach estimates), the aligned column searches ±12 s for the best clock shift; speeds themselves are never rescaled.

## Per-camera results

| Camera | Match | Res | Calibration | hfov ° | tilt ° | height m | Track | Seconds | Est. km/h | GPS km/h | MAE sheet | MAE aligned | Shift s | Scored |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A1-CH1 | Strong visual match | 2560×1440 | low_traffic_prior | 80 | 30 | 11.5 | 374 | 9 | 9.7 | 16.4 | 7.0 | 5.0 | -5 | yes |
| A1-CH2 | Possible distant match | 1280×720 | ok | 68 | 17 | 3.3 | None |  |  |  |  |  |  | Cultus not detected: only a possible distant match at the far edge |
| A1-CH3 | Strong visual match | 2560×1440 | ok | 100 | 31 | 5.9 | 200 | 6 | 14.3 | 13.8 | 2.6 | 2.6 | 0 | yes |
| A1-CH4 | Strong visual match | 1920×1080 | low_traffic_prior | 80 | 30 | 4.5 | 12 | 8 | 17.5 | 27.4 | 13.7 | 4.0 | 4 | yes |
| A1-CH5 | Probable match | 2560×1440 | ok | 72 | 17 | 6.7 | 196 | 14 | 6.5 | 9.1 | 3.1 | 1.4 | -2 | yes |
| A1-CH6 | Strong visual match | 1920×1080 | ok | 80 | 9 | 5.3 | 304 | 9 | 18.7 | 12.0 | 6.7 | 0.5 | 4 | yes |
| A1-CH10 | Strong visual match | 2304×1296 | low_traffic_prior | 80 | 30 | 13.5 | 63 | 22 | 11.6 | 19.8 | 10.7 | 8.5 | 3 | yes |
| A2-D2 | Strong visual match | 2560×1440 | ok | 78 | 25 | 3.0 | 292 | 11 | 10.7 | 8.7 | 2.3 | 2.1 | -2 | yes |
| A2-D4 | Confirmed reference match | 2560×1440 | ok | 102 | 47 | 4.5 | 136 | 10 | 7.9 | 10.5 | 4.2 | 1.4 | 4 | yes |
| A2-D7 | Strong visual match | 2304×1296 | ok | 90 | 18 | 5.5 | 243 | 8 | 24.2 | 33.7 | 9.5 | 5.9 | -6 | yes |
| A3-CH1 | Strong visual match | 2560×1440 | ok | 69 | 26 | 7.0 | 134 | 4 | 29.0 | 19.3 | 9.7 | 2.7 | 2 | yes |
| A3-CH2 | Strong visual match | 2304×1296 | ok | 84 | 18 | 6.1 | 360 | 14 | 17.2 | 28.1 | 10.9 | 10.4 | 1 | yes |
| A3-CH3 | Strong visual match | 2560×1440 | ok | 73 | 11 | 4.7 | 265 | 7 | 27.3 | 40.3 | 13.0 | 6.9 | -2 | yes |
| A3-CH5 | Strong visual match | 2560×1440 | ok | 59 | 13 | 5.5 | 122 | 2 | 25.3 | 14.8 | 10.6 | 1.7 | 2 | yes |
| A3-CH7 | Strong visual match | 2560×1440 | low_traffic_prior+scale_clamped | 80 | 30 | 15.0 | 178 | 21 | 3.9 | 13.3 | 9.7 | 8.8 | -2 | yes |
| A3-CH8 | Strong visual match | 2560×1440 | ok | 84 | 29 | 5.6 | 825 | 13 | 15.2 | 24.2 | 10.2 | 5.0 | -9 | yes |
| A3-CH13 | Strong visual match | 2560×1440 | ok | 66 | 17 | 2.9 | 305 | 123 | 0.9 | 0.2 | 1.0 | 0.7 | 12 | no GPS ref |
| A3-CH14 | Probable match | 2560×1440 | ok | 67 | 23 | 5.0 | None |  |  |  |  |  |  | GPS shows the Cultus parked at the gate; the moving car picked by appearance is another vehicle |
| A4-CH6 | Strong visual match | 1920×1080 | ok+scale_clamped | 65 | 11 | 2.5 | 433 | 19 | 15.6 | 11.7 | 14.4 | 10.7 | -12 | yes |
| B1-CH5 | Probable match | 2560×1440 | low_traffic_prior+scale_clamped | 80 | 30 | 15.0 | 23 | 6 | 6.8 | 27.8 | 21.0 | 16.6 | -5 | yes |
| B1-CH6 | Strong visual match | 2560×1440 | ok | 74 | 9 | 7.0 | 102 | 10 | 15.5 | 18.8 | 6.5 | 3.7 | -2 | yes |
| B1-CH7 | Strong visual match | 2560×1440 | low_traffic_prior | 80 | 30 | 6.0 | 5 | 65 | 0.6 | 1.9 | 1.4 | 0.2 | 6 | yes |
| B1-CH8 | Strong visual match | 2560×1440 | low_traffic_prior | 80 | 30 | 10.4 | 28 | 3 | 18.8 | 25.3 | 6.5 | 1.6 | -11 | yes |
| B1-CH9 | Strong visual match | 1920×1080 | low_traffic_prior | 80 | 30 | 3.5 | 51 |  |  |  |  |  |  | no GPS ref |
| B2-CH2 | Strong visual match | 1920×1080 | low_traffic_prior | 80 | 30 | 6.8 | 5 | 8 | 16.1 | 18.1 | 3.5 | 3.2 | 2 | yes |
| B2-CH5 | Strong visual match | 1920×1080 | ok | 70 | 17 | 4.0 | None |  |  |  |  |  |  | Cultus track not found in view |
| B2-CH7 | Strong visual match | 1920×1080 | ok | 37 | 17 | 5.1 | 132 | 2 | 47.6 | 30.3 | 17.3 | 9.4 | 12 | yes |
| B3-CH2 | Strong visual match | 2560×1440 | low_traffic_prior | 80 | 30 | 10.2 | 51 | 15 | 12.9 | 14.7 | 8.2 | 5.2 | 8 | yes |
| B3-CH3 | Strong visual match | 2560×1440 | ok | 76 | 18 | 5.4 | 322 | 12 | 8.0 | 6.4 | 1.8 | 1.6 | 2 | yes |
| B3-CH4 | Strong visual match | 2560×1440 | low_traffic_prior+scale_clamped | 80 | 30 | 15.0 | 61 | 25 | 10.5 | 17.0 | 8.0 | 7.7 | 2 | yes |
| B3-CH6 | Strong visual match | 2560×1440 | low_traffic_prior+scale_clamped | 80 | 30 | 15.0 | 79 | 16 | 11.4 | 11.0 | 6.5 | 2.4 | 12 | yes |
| B4-D6 | Strong visual match | 1280×720 | ok | 70 | 19 | 6.8 | 257 | 17 | 4.1 | 15.2 | 15.7 | 1.6 | -12 | yes |
| B4-D7 | Confirmed plate match | 2304×1296 | low_traffic_prior | 80 | 30 | 5.0 | 80 | 27 | 3.9 | 2.1 | 4.3 | 2.4 | -8 | yes |
| B4-D8 | Probable match | 1280×960 | ok | 81 | 25 | 8.3 | 396 | 10 | 7.9 | 22.4 | 14.9 | 1.3 | 12 | yes |
| C1-D2 | Strong visual match | 1920×1080 | ok | 81 | 23 | 5.5 | 269 | 3 | 45.1 | 44.5 | 2.2 | 0.6 | -2 | yes |
| C1-D6 | Strong visual match | 1920×1080 | ok | 84 | 12 | 6.0 | 187 | 3 | 38.7 | 32.2 | 6.5 | 0.9 | -3 | yes |
| C1-D7 | Strong visual match | 1920×1080 | low_traffic_prior+scale_clamped | 80 | 30 | 15.0 | None |  |  |  |  |  |  | Cultus track not found in view |
| C1-D8 | Probable match | 2560×1440 | ok | 108 | 37 | 3.0 | None |  |  |  |  |  |  | Cultus partly behind a tree; track too short to measure |
| C2-D2 | Strong visual match | 1920×1080 | ok | 60 | 24 | 6.1 | 364 | 3 | 31.8 | 31.9 | 1.2 | 1.2 | 0 | yes |
| C2-D4 | Strong visual match | 1920×1080 | ok | 59 | 16 | 4.4 | 69 | 7 | 19.7 | 20.9 | 2.5 | 1.9 | 1 | yes |
| C2-D5 | Strong visual match | 1920×1080 | ok | 84 | 20 | 3.7 | 63 | 7 | 17.6 | 20.4 | 2.8 | 2.8 | 0 | yes |
| C2-D6 | Strong visual match | 1920×1080 | ok | 66 | 18 | 4.6 | 189 | 2 | 13.9 | 19.8 | 5.9 | 1.1 | -5 | no GPS ref |
| C3-D1 | Strong visual match | 1920×1080 | ok | 67 | 17 | 5.2 | 230 | 5 | 43.0 | 37.0 | 6.1 | 2.4 | -4 | yes |
| C3-D2 | Strong visual match | 1920×1080 | ok | 65 | 13 | 5.4 | 193 | 6 | 44.2 | 38.2 | 6.1 | 1.1 | -10 | yes |
| C3-D6 | Strong visual match | 1920×1080 | ok | 83 | 9 | 5.4 | 64 |  |  |  |  |  |  | no GPS ref |
| C3-D7 | Strong visual match | 1920×1080 | ok | 85 | 8 | 5.5 | 168 |  |  |  |  |  |  | no GPS ref |
| C3-D8 | Strong visual match | 1920×1080 | ok | 76 | 1 | 5.5 | 111 |  |  |  |  |  |  | no GPS ref |
| C4-D1 | Strong visual match | 1920×1080 | low_traffic_prior | 80 | 30 | 11.1 | 71 |  |  |  |  |  |  | no GPS ref |
| C4-D4 | Strong visual match | 1920×1080 | ok | 86 | 22 | 3.8 | 230 |  |  |  |  |  |  | no GPS ref |
| C4-D8 | Strong visual match | 1920×1080 | low_traffic_prior+scale_failed_default_6m | 80 | 30 | 6.0 | 62 |  |  |  |  |  |  | no GPS ref |

Per-second values: `results/per_second.csv`. Cultus crops chosen at each capture: `results/cultus_contact_sheet.jpg`. Annotated 2-minute videos: `results/videos/<camera>_annotated.mp4`. Camera configs: `configs/<camera>.json`.

## Known limits

- The GPS is a phone track at 1 Hz with its own lag and ±1–2 km/h noise, and the camera clock offsets are approximate, so a few km/h of the error is in the reference itself.
- The car is in view for only 5–12 s per camera, often while turning at a junction; partial views at frame edges or behind trees are the weakest seconds.
- Generic car dimensions set the scale. A fleet that is mostly small hatchbacks (Alto/Mehran) would bias speeds slightly high; the per-camera median over thousands of cars limits this.
- A1-CH2 is a 'possible distant match' at the far edge of the view; its chosen track should not be trusted (check the contact sheet).