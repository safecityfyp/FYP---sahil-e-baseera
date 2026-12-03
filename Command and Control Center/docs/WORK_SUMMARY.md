# Safe City Anchorage: what was built, how, and what comes next

*Written 3 Dec 2026. Covers the work done with Claude in this session. The app runs at http://127.0.0.1:8770 and on the tailnet at https://<machine>.<tailnet>.ts.net/.*

## 1. Summary

Safe City Anchorage is an operator app for the Naval Anchorage camera network, built around vehicle Re-ID. It replays the 9 Oct 2026 recordings and has six tabs:

- **Map**
- **Video wall**
- **Violations**
- **Vehicle search**
- **Statistics**
- **Sources and settings**

Two shared players sit on top of these: an evidence player and a multi-camera montage player.

Everything shown comes from real project data. Where data is missing, the app says so instead of filling the gap. It works end to end as a replay system. It is not yet ready to issue real fines (see section 6).

## 2. Timeline of the work

1. **Blueprint review.** Critiqued Gemini's 6-tab plan. Corrected these points:
   - travel windows that hard-cap speed;
   - clock offsets with no stated basis;
   - S00 scope: Zero Point is outside the society, so it was excluded.

   Added two modules: the query-conditioned tracklet montage and the evidence player.
2. **Stitch prompt audit.** Audited Gemini's Stitch prompt pack through v1–v3 and ran Prompts 1–8 in Google Stitch. The result looked generic ("AI slop") and used an invented map. So the visual design and the map moved into code.
3. **Real map prototype.** Built from these sources:
   - the survey KML v5 (97 cameras, 94 view cones, 13 blocks, 50 sites);
   - Codex's `data/v1`;
   - the GPS drive;
   - OpenStreetMap roads.

   Then made these changes:
   - satellite basemap by default;
   - the drive path removed from the map;
   - the real main roads and double roads highlighted;
   - west put on top, to match the society master plan;
   - gaps in the road network filled.
4. **Design system v4** ("asphalt and road paint"), documented in `design/DESIGN.md`.
5. **Full app.** Built all six tabs, the backend server and the integrations:
   - video cut on demand from the original recordings;
   - navspeed speed estimates;
   - Re-ID search;
   - ANPR;
   - review with fine gating.
6. **ANPR install.** Installed the ANPR runtime with your approval and tested it on real footage.
7. **Screenshots.** Captured 44 captioned usage screenshots (`docs/screenshots`) with a rerunnable script.
8. **Tailscale.** Exposed the app on Tailscale on port 443, proxied to 8770, replacing Haq Assist's port 8000.

## 3. How it is built

| Part | How | Where |
|---|---|---|
| Server | Python standard-library HTTP server with a JSON API. Runs in the SafeCity venv, so no new packages. Binds to 127.0.0.1 only. Never imports torch, because PyAV hangs alongside it on this PC. | `app/server/server.py` |
| Video | Originals are HEVC and Hikvision MPEG-PS, which browsers can't play. ffmpeg cuts H.264 chunks on demand, using NVENC with a libx264 fallback, and caches them. A 3 s pre-roll is needed because MPEG-PS seeks land between keyframes and decode grey. Checked against PyAV: frame-accurate to within one frame (40 ms). An 8 s chunk takes about 0.5 s. | `app/server/media.py` |
| Vehicle boxes | Codex's dense per-frame tracks: 59 recordings, 5 fps sampling, IDs equal to the canonical IDs. Drawn per video frame with `requestVideoFrameCallback`. | `data/v1/tracks_dense` |
| Speed | navspeed's own estimator (class-sized 3D box on the ground plane, Kalman/RTS smoothing, distance per second), unchanged. It uses each camera's own calibration from `SpeedEstimation/configs`; C4-D03 uses Codex's S51 calibration. 51 of 59 recordings were done; 8 have no calibration. | `app/prep/speed_batch.py` → `app/data/speed` |
| Re-ID search | Occurra index: 48,822 in-scope tracks, 512-d, cosine similarity. Ranked per camera, with an optional time window. Answers in about 0.3 s. | server `/api/search/track` |
| Montage | Codex's verified identities (60 groups) and montage playlists. Each sighting plays from 1 s before to 1 s after the track, in time order. | `data/v1/montage` |
| ANPR | The team's `anpr_core.py`, unchanged: plate detector ensemble, fast-plate-ocr, the Pakistani format normaliser and multi-frame fusion. It runs per track in a separate venv. The server decodes every frame and crops the vehicle; the worker reads the plate. CPU only, about 6 s per track. | `app/server/anpr_bridge.py`, `app/anpr/worker.py`, `app/.venv-anpr` |
| Reviews | SQLite. Decisions are: issue, reject, or needs more evidence. | `app/data/app.sqlite` |
| Map data | Built from the KML, `data/v1`, the GPS xlsx and the OSM extract. The roads are classified and the gaps filled there. | `design/map/tools/build_map_data.py` |
| Front end | Plain ES modules with no build step; MapLibre GL 6.20 is vendored. | `app/web` |

## 4. Design decisions and why

- **The map is drawn in code, not in Stitch.** Stitch can only draw a picture of a map. Real GPS camera positions, roads and replay need MapLibre and real data.
- **No invented data.** Missing data is shown as missing: hatched tiles and "not surveyed" or "not calibrated" labels. The three cameras that have no heading in the KML get no fake view cone.
- **Visual direction: "asphalt and road paint".** The previous look was Tailwind's default slate palette with Inter and JetBrains Mono, all-caps labels and floating cards. It was replaced with:
  - warm greys, with road-paint white for what matters;
  - one typeface, Overpass, which descends from highway-sign lettering;
  - colour used only for meaning (evidence tier and speed class);
  - docked panels, and wording in sentence case.
- **Colour has a fixed meaning.** Evidence tiers are green for verified, amber for a model candidate, blue for inferred, and hatched grey for no data. Speed classes are under 45, over 45, and over 50 km/h. Vehicle-class colours were validated for colour-blind separation on the dark background.
- **Map choices.**
  - Satellite by default, with the area outside the 13 surveyed blocks dimmed, so the society reads as the real place.
  - West on top, as on the master plan, so the long northern arm fits a wide monitor.
  - Roads come from OSM geometry at true width: 14.2 km of double road (each carriageway drawn) and 5.0 km of other main roads.
  - Gaps are joined only along real streets, on the same line, by a nearly straight path.
  - Our GPS drive is never drawn as a path; only the replay car is shown.
- **One replay clock** drives the map and the wall. Each recording shows its time basis: NVR overlay where aligned, otherwise the file clock. Nothing claims to be GPS-verified.
- **Video on demand** instead of 79 GB of full proxies. Codex's proxy batch failed, 0 of 59, only because its checker rejects the MP4's discarded last frame. The app doesn't need those proxies.
- **Fines are gated by rules, not left to the reviewer.** A case opens when at least 2 well-fitted seconds are over 50 km/h. "Issue e-Challan" is refused unless both are true:
  - the camera's calibration is trusted;
  - a reviewer has confirmed the plate.

  The rule (45/50 km/h, seconds over) is editable in Sources and settings.
- **ANPR is kept in its own environment.** Its libraries bring their own onnxruntime, which could break the SafeCity venv's GPU build.
- **Honest outputs.** On the S51 Cultus, ANPR returns "no reliable read" rather than a guessed plate. The S51 case shows video speed (31–44 km/h) next to GPS (50.5–53.5 km/h) and explains that the calibration is low-confidence.

## 5. Facts found along the way

- **The drive's top speed is uncovered.** It was 65.2 km/h at 17:15:56, between S03 and S22, outside every camera's view. Only an average speed between two cameras could catch it.
- **A4-CH2's file clock is about 100 s ahead** of its own burned-in clock.
- **The KML folder "GPS drive 14 Oct" is actually the 9 Oct drive.** Its track sits a median 5.9 m from GPS Track.xlsx.
- **OpenStreetMap's "Naval Anchorage" area covers only blocks J–M.** The society outline therefore comes from the survey blocks.
- **Three cameras have no heading in the KML:** S02-N1, S50-C1 and S51-C1 (C4-D3).
- **C3-D1 and C3-D2 match GPS closely.** Clock-aligned, they are within 2.4 and 1.1 km/h. They produce most of the speed cases.
- **Far, tiny vehicles give unreliable speeds.** For example, C3-D1 track 127 reads 85 km/h with the car a few pixels tall.

## 6. Status: what works and what does not yet

**Works:**
- every tab, on real data, with no console errors;
- video in sync across the wall;
- evidence with frame stepping and the annotated or original view;
- per-camera Re-ID search, and montages;
- the speed queue (389 cases, 323 on trusted calibrations);
- per-track ANPR;
- fine gating, statistics, and settings;
- access over Tailscale.

**Not yet:**
- Speed cases include far-field false positives.
- No plate has been confirmed yet.
- Camera clocks are not verified against GPS.
- 3 wall cameras (A4-CH2, A2-D6, A2-D8) have no speed calibration.
- Search by uploaded image is not built.
- Plate search and the watchlist are not built.
- Only 59 of 247 recordings are processed.
- It is a replay only: no live streams, no logins, no e-Challan export.

## 7. Progress on next steps (updated 3 Dec 2026, later)

- **Step 1 done:** far-field gate. A second counts only if the vehicle box is at least 40 px (1080p scale) and within 60 m. C3-D1 cases fell from 133 to 79. The speed batch was rerun.
- **Step 2 running:** ANPR batch (`app/prep/anpr_batch.py`) over 2,969 readable tracks on A4-CH2, A4-CH6, A2-D6, A3-CH4, A2-D2, A2-D4, A2-D7 and A2-D8.
  - Each read uses the 6 s around the vehicle's closest point; parked vehicles (over 30 s in view) are skipped.
  - Early reads include ABB493 (checked by eye), BXR354, BXZ956 and ADK809.
  - Plate search and the watchlist are live in Vehicle search.
- **Step 3 done:** A4-CH2, A2-D6 and A2-D8 calibrated with navspeed's `calib2` on the dense tracks (`app/prep/calibrate_missing.py`), and their speeds computed. They are not yet checked against GPS.

- **New: Live mode (your suggestion).** The app opens on a start screen: **Demo** (the stored 9 Oct analysis) or **Live** (process chosen cameras online).
  - In Live mode, the recordings play as camera feeds at real-time pace. The GPU detects, tracks and measures speed as frames arrive.
  - Every vehicle is summarised when it leaves the view; its plate is read where useful, and it is added to a live Re-ID index.
  - All six tabs follow the live session:
    - live counts and alert rings on the map;
    - live tiles on the wall;
    - live cases in Violations;
    - recent vehicles, Re-ID and plates in Vehicle search;
    - live statistics;
    - the pipeline state in Sources.
  - A load meter at setup compares cameras × 5 fps with what the PC sustains (measured about 63 fps). Six speed cameras run with under 1 s delay.
  - Tested on 17:02 with six cameras:
    - the Cultus at C3-D2, picked from recent vehicles, matched its C3-D1 sighting first (cosine 0.705);
    - a 51 km/h case opened on A2-D6 with full evidence;
    - 200 vehicles were counted in the first minutes.

- **Focus moved to Live mode (your decision).**
  - **ANPR batch paused** at 1,900 of 2,969 tracks (747 plates read and kept; it resumes where it stopped if rerun).
  - **Warm-up screen** for entering Live mode: a GPU panel with one cell per streaming multiprocessor, a VRAM bar, a lane for each camera, and the four real start-up steps with timings. It fades into the wall when live.
  - **Plate reading made about 4× cheaper:** persistent workers, and onnxruntime limited to 4 non-spinning threads.
  - **Capacity:** with the CPU free, 16 cameras keep up (110 fps measured), and start-up takes about 10 s instead of 80.

### 4 Dec 2026

- **Graph-aware Re-ID.** Search and trails weigh appearance by the survey road graph (`reid_graph.py`). The right match ranks first 70 % of the time instead of 45 % (218 verified steps).
- **Vehicle trails on the map,** in Demo and Live mode, from any vehicle's evidence or search. On the test car's route 63 % of stops are right (50 % on appearance alone).
- **Live map violations.** A red badge on each camera counts its violations, and the ring turns red for 15 s on an alert.
- **Per-camera models** on the setup page (speed, plates, Re-ID), with **Best for plates** tags.
- **Fast live plate reads.** 1.0 core-second per vehicle instead of 2.5, the same plate on 113 of 120.
- **Telemetry tab.** Per-component CPU, memory and GPU use, and per-model statistics.
- **Statistics.** Day, week and custom ranges with CSV export, plus a CSV of the live session's vehicles.

### 4 Dec 2026, later

- **Header bar:** tabs, Demo/Live switch, live status and Stop, Models and Settings buttons. The left panel remains only on Map and Violations.
- **Video wall:** camera tabs, plus an alerts panel inside the wall with separate Violations, Speed alerts and Watchlist tabs that explain the difference.
- **Models window:** change speed, plates and Re-ID per camera during a session, and see each model's share of CPU and GPU.
- **Plates via Re-ID:** a violation's plate can come from the same car on another camera. Issuing needs the operator to check the plate and, for another camera, that it is the same car. e-Challans carry the vehicle and plate photos.
- **Vehicle search:** toolbar layout, "Same vehicle" and "Not this one" verdicts, and a trail of the confirmed sightings along the roads.
- **Map:** heat maps, streets by default, reset and compass controls, block colours, decluttered rings, green Re-ID link flashes, and no replay car.
- **Live Re-ID tuned:** the right sighting ranks first 97 % of the time; the trail floor is 0.65.
- **Fixes:** "Run the last setup again" (remembered across restarts) shows the warm-up screen, and finished sessions no longer show "waiting" tiles.

- **Later on 4 Dec:**
  - section tabs are back in the side bar, with a Settings option for the top bar;
  - trails and link flashes follow the drawn roads;
  - the plate check is three guided steps;
  - Vehicle search opens on the vehicles seen on the most cameras (hub-corrected; the test car ranks 1st in the live run).

- **Helmet detection (4 Dec):**
  - the team's YOLOv8 helmet model checks every tracked motorcycle's rider, in demo (batch over the 59 recordings) and live (inside the GPU worker);
  - no-helmet riders become cases with the same plate and decision steps, plus a footage confirmation;
  - helmet is a per-camera model choice.
- **Plate reading on the GPU (4 Dec):** onnxruntime-gpu was installed with your approval. It gives the same plates as before, about 2× faster and with a third of the CPU.

## 7b. Original next-step list

1. **Drop far-away and tiny vehicles from the speed cases.** Add a minimum box size and maximum distance per counted second, then rerun the speed batch (about 15 min).
2. **ANPR batch on the plate-capable and gate cameras:** A4-CH6, A2-D6, A3-CH4, A2-D2, A2-D4, A2-D7, A2-D8. Store the reads, then add plate search and the watchlist.
3. **Calibrate A4-CH2, A2-D6 and A2-D8** with navspeed, so the main gate and wall cameras get speeds.
4. **Check camera clocks against the GPS drive**, per channel. This fixes offsets like A4-CH2's, and enables average speed between cameras for stretches no camera covers.
5. **Search by uploaded image** with the Occurra encoder.
6. **Process the remaining 188 recordings** (dense tracking, then speed).
7. **Optional: Codex's proxy check.** Ask Codex to decode with `ignore_editlist`, so full proxies pass.
8. **Later:**
   - live RTSP;
   - operator logins and an audit log;
   - e-Challan PDF export;
   - per-road speed limits.

## 8. How to run

- **Start the server:**
  ```powershell
  Start-Process "D:\Oc16CCTV\SafeCity-Vehicle-ReID\.ModelForRun\.venv\Scripts\python.exe" -ArgumentList '"D:\Oc16CCTV\SafeCity-App\app\server\server.py"','8770' -WindowStyle Hidden
  ```
- **Tailscale:** `tailscale serve --bg 8770`. To switch back to Haq Assist: `tailscale serve reset`, then `tailscale serve --bg 8000`.
- **Rebuild speeds:** `python app\prep\speed_batch.py --force` (SafeCity venv).
- **Rebuild map data:** `python -I design\map\tools\build_map_data.py --kml … --cameras … --graph … --gps … --osm … --out app\web\data\map`
- **Retake the screenshots:** `node app\tools\capture_screens.mjs docs\screenshots`

**Key files:**
- `app/README.md`
- `design/DESIGN.md`
- `docs/screenshots/README.md`
