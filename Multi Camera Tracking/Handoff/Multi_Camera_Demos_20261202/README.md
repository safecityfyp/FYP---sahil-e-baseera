# Eight reviewed multi-camera vehicle videos

Each MP4 includes every positive sighting in the reviewed identity ledger, plus its A1 query track. Sections follow the ledger's `(camera, clip_stem, track_id)` keys in recording-time order. Each section starts one second before the track's `first_s` and ends at least one second after its `last_s`, rounded to the next 0.1-second output frame. Videos are 1280×720 at 10 fps from the original 9 October 2026 CCTV recordings. The yellow box follows the reviewed vehicle; faint grey boxes show other YOLO26m vehicle detections.

The current render has **no full-width background header or footer**. Small floating labels show the vehicle, camera, sighting count, estimated recording time, track ID, Re-ID cosine when available, in-view status and section timer. The target label is a small tag near its box. The timestamp is marked *estimated* because it is derived from the filename and frame presentation time; a clock burned into the CCTV may differ.

| Video | Reviewed sightings | Unique cameras | Duration |
| --- | ---: | ---: | ---: |
| `M00_Grey_Suzuki_Cultus_16_reviewed_sightings.mp4` | 16 | 16 | 351.1 s |
| `M01_White_Suzuki_Alto_6_reviewed_sightings.mp4` | 6 | 5 | 74.0 s |
| `M03_White_Toyota_sedan_4_reviewed_sightings.mp4` | 4 | 4 | 40.1 s |
| `M04_Silver_hatchback_6_reviewed_sightings.mp4` | 6 | 3 | 42.3 s |
| `MR3-Q03_Main-road_car_03_4_reviewed_sightings.mp4` | 4 | 3 | 38.9 s |
| `M02_White_pickup_with_roof_rack_3_reviewed_sightings.mp4` | 3 | 3 | 56.1 s |
| `MR1-Q03_Verified_car_MR1-Q03_3_reviewed_sightings.mp4` | 3 | 3 | 33.0 s |
| `MR3-Q01_Main-road_car_01_3_reviewed_sightings.mp4` | 3 | 3 | 25.8 s |

The last five are the highest-camera-count **other** groups in the all-NVR run's reviewed `Cohort.json`, ranked by distinct cameras and then reviewed sighting count. Each has three distinct cameras; no other currently reviewed car reaches seven cameras. The full-NVR Occurra top hits remain candidates until their identities are reviewed. The silver hatchback has six separately reviewed sightings on three cameras, and main-road car 03 has four sightings on three cameras.

These are examples from previously reviewed identity links, not new automatic trajectory predictions. The score shown on each non-seed section is the cosine similarity between its frozen Occurra track vector and that vehicle's A1 seed vector. It is fixed for the section and **not a calibrated probability or frame-level confidence**. The A1 seed is labelled as the manual reference. The Cultus A2-D07 sighting has only one saved crop and therefore has no two-crop Occurra score; the video says so. One Cultus A3-CH13 track stays in view for about 168 seconds and is preserved in full. The Alto has two separate reviewed visits to A3-CH13.

A bright box is shown where a fresh YOLO26m car detection overlaps the position interpolated from the reviewed track's saved crop boxes. Other detections have no cross-camera identity assignment. Brief missed boxes, occlusion and near-edge clipping are possible.

Camera times in the floating label use the source filename start plus frame presentation time. No camera clock correction was applied. `All_Reviewed_Manifest.json` gives the exact source MP4, camera, clip stem, track ID, start/end observation seconds, rendered window and Re-ID score for all 45 sections. Every video was decoded and checked against its expected frame count and one-second margins. The render script is in `Experiments/Multi_Camera_Demo_20261202/render.py`. The earlier three-camera drafts and full-width-header render are archived in that experiment folder under `Superseded_3_Camera` and `Superseded_Full_Header`.
