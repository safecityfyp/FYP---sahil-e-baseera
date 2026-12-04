# Safe City Anchorage: code guide

How to start and stop the app, where everything is stored, and what each file and its main functions do.
See TECHNICAL_NOTES.md for the methods and their measurements, and PRESENTATION_GUIDE.md for the demo script.

---

## 1. Start and stop

Everything runs from one Python server on port 8770. It uses the SafeCity virtual environment (PyTorch, Polars, OpenCV), and the GPU work runs in separate processes the server starts itself.

**Start (keeps the PowerShell window open; Ctrl+C stops it):**

```powershell
& "D:\Oc16CCTV\SafeCity-Vehicle-ReID\.ModelForRun\.venv\Scripts\python.exe" "D:\Oc16CCTV\SafeCity-App\app\server\server.py" 8770
```

**Start in the background (no window; logs go to `app\data\server.out.log` and `server.err.log`):**

```powershell
Start-Process "D:\Oc16CCTV\SafeCity-Vehicle-ReID\.ModelForRun\.venv\Scripts\python.exe" -ArgumentList '"D:\Oc16CCTV\SafeCity-App\app\server\server.py"','8770' -WindowStyle Hidden -RedirectStandardOutput "D:\Oc16CCTV\SafeCity-App\app\data\server.out.log" -RedirectStandardError "D:\Oc16CCTV\SafeCity-App\app\data\server.err.log"
```

**Open:** http://127.0.0.1:8770/. The start screen asks for Demo or Live. You can also go straight to:
- http://127.0.0.1:8770/?mode=demo#map
- http://127.0.0.1:8770/?mode=live

**From other devices on your tailnet:** https://<machine>.<tailnet>.ts.net/. `tailscale serve` still forwards to port 8770, so this works again as soon as the server runs.

**Stop a background server, and any live-session workers:**

```powershell
Get-NetTCPConnection -LocalPort 8770 -State Listen | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }
```

```powershell
Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match 'live_worker|live_speed|live_embed|anpr\\worker' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
```

A live session ends by itself at the end of its window, and the Stop button in the header stops it early. When the server stops, the session's results stay on disk (section 3).

**Batch jobs (demo data; already run, only needed again after changes):**

| Job | Command | Time |
|---|---|---|
| Speeds for every dense-tracked recording | `& <SafeCity python> app\prep\speed_batch.py [--force]` | about 30 min |
| Plate reads on gate and "High ANPR" cameras | `& <SafeCity python> app\prep\anpr_batch.py` | resumable, hours |
| Helmet check of every motorcycle | `& <SafeCity python> app\prep\helmet_batch.py --shard 0/3` (and `1/3`, `2/3` in parallel) | about 14 min |
| Automatic calibration of uncalibrated cameras | `& <SafeCity python> app\prep\calibrate_missing.py CAM ...` | minutes |
| Screenshots for the docs | `node app\tools\capture_screens.mjs` | minutes |
| Bridge-search review sheet | `& <SafeCity python> app\tools\bridge_review.py --live <session folder>`, then `bridge_codex.py <review folder>` (Codex opinions), then `bridge_sheet.py <review folder>` | about 15 min |

`<SafeCity python>` is `D:\Oc16CCTV\SafeCity-Vehicle-ReID\.ModelForRun\.venv\Scripts\python.exe`.

**Python environments**

| Environment | Used by | Holds |
|---|---|---|
| `D:\Oc16CCTV\SafeCity-Vehicle-ReID\.ModelForRun\.venv` | server, live worker, speed and Re-ID helpers, batches | PyTorch (CUDA), Ultralytics, Polars, OpenCV, psutil |
| `D:\Oc16CCTV\SafeCity-App\app\.venv-anpr` | plate reading only | onnxruntime-gpu 1.32 with CUDA 13 and cuDNN 9 from pip, fast-plate-ocr, open-image-models |

---

## 2. Folder layout

```
D:\Oc16CCTV\SafeCity-App\
├─ app\
│  ├─ server\      the web server and everything it answers (Python)
│  ├─ live\        live-mode processes started by the server (GPU worker, helpers)
│  ├─ anpr\        the plate-reading worker (runs in .venv-anpr)
│  ├─ prep\        batch jobs that produce the demo data
│  ├─ web\         the browser app (HTML, CSS, JavaScript modules, map data)
│  ├─ tools\       screenshot script
│  ├─ data\        everything the app writes (section 3)
│  ├─ cache\       disposable caches (video clips cut for the browser, temporary plate crops)
│  └─ .venv-anpr\  plate-reading Python environment
├─ data\v1\        the prepared 9 Oct dataset from the Codex prep (read-only for the app)
├─ design\         DESIGN.md (visual system) and the map-building tools
└─ docs\           these documents and the screenshots
```

**Read-only sources outside the app**

| Path | What |
|---|---|
| `D:\Oc16CCTV\SafeCity-Vehicle-ReID\.ModelForRun\models\yolo26m.pt` | vehicle detector |
| `...\.ModelForRun\runtime\tracktrack_ultralytics_8_4_63` | Ultralytics with the TrackTrack tracker |
| `...\Experiments\A1_TrackTrack_Final_20261129\configs.json` | the tuned tracker settings |
| `...\.ModelForRun\models\frontier\vehicle_reid_siglip2_naflex_512d.onnx` | Occurra Re-ID model |
| `...\Experiments\Occurra_All_NVR_20261202\` | demo Re-ID index (`tracks.parquet`, `embeddings.npy`, crops) |
| `D:\Oc16CCTV\SpeedEstimation\navspeed`, `\configs` | speed estimator and its per-camera calibrations |
| `D:\Oc16CCTV\ANPR\anpr_core.py` | plate pipeline (unchanged; wrapped by `app\anpr\worker.py`) |
| `D:\Oc16CCTV\HelmetDetection\model\best.pt` | helmet model (with_helmet / without_helmet) |
| The original recordings | listed per clip in `data\v1\cameras.json` (`source`); never modified |

**`data\v1\` (the prepared dataset)**

| File | What |
|---|---|
| `cameras.json` | every camera: recorder channel, site, survey position, calibration, and its recordings (path, size, length) |
| `graph.json` | road graph: 37 sites, 40 links with distances (used by Re-ID) |
| `clocks.json` | per-recording clock alignment to the NVR's burned-in clock |
| `tracks_dense\<camera>\<clip>.parquet` | every tracked box at 5 fps for the 59 demo recordings |
| `identities.json`, `montage\M00.json`... | the 60 human-verified vehicles and their sighting montages (M00 is the test Cultus) |
| `aggregates\` | traffic counts per 5 minutes, gate rates, footage coverage |
| `cases\` | prepared cases (V-014 at S51, the C4-D3 calibration) |

---

## 3. Where results, photos and decisions are saved (`app\data\`)

| Path | What is in it |
|---|---|
| `app.sqlite` | operator decisions. `reviews`: one row per case (issue / reject / needs evidence, plate, note, time). `reid_links`: "Same vehicle" / "Not this one" verdicts (scope `demo` or `live:<session>`). `challans`: every issued e-Challan with its plate source, checks and photo paths. |
| `settings.json` | the speed rule (limit, fine threshold, seconds over); saved from Settings |
| `watchlist.json` | watched plates |
| `speed\<camera>\<clip>.json` | demo speeds: per track, per-second speeds and summary (speed_batch) |
| `anpr\<camera>\<clip>\<track>.json` | demo plate reads; beside it `<track>_plate.png` (plate crop) and `<track>_card.jpg` |
| `helmet\<camera>\<clip>.json` | demo helmet verdict per motorcycle; photos in `helmet\<camera>\<clip>\<track>.jpg` (the rider region) |
| `calib\<camera>\camera.json` | automatic calibrations (not GPS-checked) |
| `live\<session id>\` | one folder per live session, named by its start time (below) |
| `live_last_setup.json` | the last live setup, for "Run the last setup again" |
| `live_capacity.json` | frames per second this PC sustains, from the last saturated session |
| `reid_ranked_demo.json` | cached "Seen on most cameras" ranking for the demo; delete it to recompute |
| `*.log` | server and batch logs |

**Inside a live session folder `app\data\live\<YYYYMMDD_HHMMSS>\`**

```
config.json          cameras, window, playback rate, models per camera
events.jsonl         every event the worker sent except per-frame boxes (stages, stats, alerts, vehicles, models)
worker.log           the GPU worker's error output
<camera>\
  <track>.jpg        best photo of a vehicle that raised a speed alert
  <track>\
    track.json       its boxes over time
    crop_0..5.jpg    the 6 largest photos (used for Re-ID and the wall's vehicle cards)
    helmet.jpg       motorcycles: rider region of the clearest helmet check
    anpr\            frames for plate reading + manifest.json (vehicles that get a plate read)
    anpr_out\        plate result <track>.json, plate crop <track>_plate.png, <track>_card.jpg
```

**`app\cache\` (safe to delete when the server is stopped)**

- **`chunks\`:** 20 s H.264 clips cut from the recordings for the browser. They are made again on demand.
- **`anpr_*\`:** temporary frames from plate reads an operator requested.

---

## 4. Server (`app\server\`)

### `server.py`: the web server and the demo side of every API
A standard-library `ThreadingHTTPServer`. It serves `app\web\` and the JSON API. For any request carrying `live=1` it hands over to `live.py`, which returns the same answer shapes from the live session.

| Function | Purpose |
|---|---|
| `Data` | loads `cameras.json`, `graph.json`, clocks, identities and the dense-track list once. `clip_start()` gives a recording's start in camera time; `index()` loads the demo Re-ID index lazily. |
| `dense()`, `speed_file()`, `track_crops()` | cached reads of dense tracks, speed results and a track's photos |
| `calibration_of()` | a camera's calibration status and whether it is trusted (GPS-checked) |
| `api_cameras`, `api_boxes`, `api_track` | camera list; boxes in a time range; one vehicle's boxes, speed, plate, helmet verdict and photos |
| `api_identities`, `api_montage` | verified vehicles and their montages |
| `demo_reid`, `demo_candidates`, `api_search_track` | demo Re-ID: camera-time arrays, then candidates for one vehicle ranked by appearance and the road graph |
| `api_reid_trail`, `api_reid_confirm`, `api_reid_links`, `link_decisions` | trails, and the operator's same / bridge / different verdicts |
| `confirmed_bridges`, `bridged`, `BRIDGE_AUTO` | collect the operator's bridges (3 deep) and apply bridging to any candidate list; automatic hops by mode or request (`bridge=`) |
| `api_reid_ranked`, `_rank_demo` | "Seen on most cameras" ranking (computed once, cached) |
| `api_case_plates`, `reid_likelihood` | a violation's plate: its own read and the same car on other cameras, with likelihoods |
| `violation_cases`, `helmet_cases`, `api_violations` | speed cases from `speed\`, no-helmet cases from `helmet\`, plus the V-014 reference case |
| `api_review`, `fine_blockers`, `challan_html` | record a decision; the rules that block a fine; the printable e-Challan (`/api/challan?case_id=`) |
| `api_stats`, `archive`, `api_stats_range`, `api_stats_export` | demo statistics, any date range, CSV export |
| `api_plates`, `api_watchlist`, `api_watchlist_post`, `api_anpr` | plate search, watchlist, a plate read on request |
| `api_settings_post`, `api_status`, `api_bootstrap` | the speed rule, pipeline status, start-up data for the browser |
| `Handler` | routes GET and POST (`ROUTES_GET`, `ROUTES_POST`), serves files with byte ranges (`send_file`), cut video (`/api/video`), frames, CSV and the e-Challan |
| `main()` | loads the data and the road graph, connects `live.py` and `telemetry.py`, starts serving |

### `live.py`: live sessions
One session at a time. It starts `app\live\live_worker.py`, reads its events, and keeps everything the tabs ask for.

| Part | Purpose |
|---|---|
| `start()`, `stop()`, `status()`, `poll()`, `set_models()` | API entry points; `start()` also saves the last setup |
| `Session.__init__` | works out each camera's recordings in the window and its models, writes `config.json`, starts the worker, the plate-reader threads and the Re-ID thread |
| `Session.pump` | reads every worker event: frames, stages, stats, alerts, finished vehicles |
| `on_alert`, `on_track` | speed alerts (with the final violation rule once the car leaves); finished vehicles: queue the plate read and Re-ID, open no-helmet cases |
| `anpr_loop`, `read_plate`, `PlateReader`, `queue_plate` | plate reading: two resident readers, alerts and no-helmet riders first, watchlist matches |
| `embed_loop`, `link` | Re-ID embedding of each vehicle, and the green "link" events for the map |
| `boxes`, `track`, `cases`, `stats_live`, `plate_reads`, `recent` | the live answers to the tabs' APIs |
| `sighting`, `candidates`, `search`, `trail`, `ranked` | live Re-ID: search, trails, "Seen on most cameras" |
| `set_models`, `models_view` | change a camera's models during the session (sent to the worker); traffic per camera for the Models window |
| `summary`, `save_capacity` | session overview; what this PC sustained |

### `reid_graph.py`: Re-ID weighed by the road graph

| Part | Purpose |
|---|---|
| `RoadGraph` | shortest road distances between sites. `possible()`: could the car drive it in that time? `penalty()`: score taken off for a long gap. |
| `score` | candidates that are possible, with road-adjusted scores, best few per camera, ambiguous ones dropped |
| `chain`, `legs`, `build` | the trail: best one-trip chain through the vehicle, respecting operator verdicts; distances, times and speeds of each leg |
| `rank_vehicles` | vehicles with a clear match on the most cameras (hub-corrected) |
| `bridge_expand`, `SAME`, `BRIDGE_THR`, `AUTO_VIA_MIN` | viewpoint-bridging query expansion: automatic bridges (≥ 0.90; what they find counts at ≥ 0.88) and operator-confirmed ones ("bridge" verdicts) raise matches the query alone scores low |

### `telemetry.py`: what each part costs
A background sampler (every 2 s, keeps 10 minutes).
- **`Sampler`:** finds the app's processes (`classify`), measures CPU and memory with psutil, reads the GPUs with nvidia-smi, and per-process GPU use with `pmon`.
- **`models()`:** per-model figures for the live session.
- **`snapshot()`:** the `/api/telemetry` answer.

### `media.py`: video for the browser
- **`chunk()`:** cuts a 20 s H.264 clip from an original recording with ffmpeg (cached in `app\cache\chunks`).
- **`frame_at()`, `iter_frames()`:** single frames and frame ranges.

### `anpr_bridge.py`: plate reading for the demo
- **`status()`:** is the plate environment installed?
- **`cached()`:** read a stored result.
- **`run()`:** cut a vehicle's frames and run `app\anpr\worker.py` on them.

---

## 5. Live processes (`app\live\`)

### `live_worker.py`: the GPU worker (one per session)
Plays the recordings as if they were cameras: each frame is released at the time a real camera would deliver it. It runs:
- YOLO26m detection on GPU 1;
- TrackTrack tracking;
- speed estimation through helper processes;
- the helmet model on motorcycles.

It sends one JSON event per line to the server (prefix `@L `).

| Part | Purpose |
|---|---|
| `Feed` | one camera: an ffmpeg reader thread (NVDEC), the tracker, and per-vehicle memory (boxes, photos, speeds, helmet checks) |
| `Feed.track` | per frame: tracker update, keep photos, queue helmet checks, send the frame's boxes |
| `update_speeds`, `apply_speeds` | ask a speed helper for each moving vehicle's speed; raise alerts |
| `helmet_result` | store a helmet check's heads and the best evidence photo |
| `expire`, `finish` | when a vehicle leaves: save `track.json`, photos, plate frames and helmet photo, and send its summary |
| `set_models` | apply the operator's model change |
| `to_tensor`, `canvas_for`, `BUCKETS` | resize on the GPU onto a fixed canvas, and the batch sizes warmed at start |
| `main` | load and warm the models (with start-up stages for the warm-up screen), connect the feeds, run the detection loop, report stats every second |

### Helpers and shared code

| File | Purpose |
|---|---|
| `live_speed.py` | speed helper process: navspeed `track_positions` and `per_second` for each request, with the far-field gate |
| `live_embed.py` | Re-ID helper: Occurra embedding of a vehicle's photos (ONNX, GPU), averaged and normalised |
| `helmet.py` | shared by the worker and the helmet batch. `load`, `rider_roi` (rider region), `detect` (heads, with NMS), `on_rider` (heads over the motorcycle only), `verdict` (no_helmet / helmet / unclear / no_head). |

---

## 6. Plate reading (`app\anpr\worker.py`)
Wraps `anpr_core` without changing it, and runs in `.venv-anpr` on GPU 0.
- **`load_models`:** preloads the CUDA libraries; `limit_onnxruntime` gives every model session 4 threads with no spin-waiting.
- **`read_track`:** reads one vehicle's plate.
  - *Full* reads every frame.
  - *Fast* (live) reads the largest photos first and stops early when there is no plate or it is already sure.
  - It saves the result JSON, the plate crop and a card.
- **`--serve`:** stays loaded and takes one job per line (live mode).

---

## 7. Batch jobs (`app\prep\`)

| File | Purpose |
|---|---|
| `speed_batch.py` | `load_calibration`, then `run_clip`: navspeed over each recording's dense tracks to `app\data\speed` |
| `anpr_batch.py` | `jobs` (vehicles large enough on plate cameras), then `run` each through `anpr_bridge` |
| `helmet_batch.py` | `plan` (check times per usable motorcycle), `windows`/`frames` (decode only around them), `run_clip` (helmet model, verdicts, photos) |
| `calibrate_missing.py` | navspeed's automatic calibration for cameras that had none (saved as not GPS-checked) |

---

## 8. Browser app (`app\web\`)

`index.html` holds the page shell: the header bar, the side bar, the stage, the inspector, the replay deck and the evidence dialog. `css\app.css` is the whole visual system (see `design\DESIGN.md`). `vendor\` is MapLibre GL. `data\map\` holds the map layers built from the survey KML and OpenStreetMap:
- `roads.geojson`: the drawn roads, also used to route trails;
- `streets.geojson`: survey camera-to-camera links;
- `sites.geojson`, `cameras.geojson`, `cones.geojson`, `blocks.geojson`;
- `drive.json`: the GPS test drive;
- `meta.json`.

### Shared modules (`js\`)

| File | Purpose |
|---|---|
| `main.js` | app shell: tab routing (`show`, `go`), the replay clock (`store`, `play`, `pause`), the replay strip, the inspector panel, the header (Demo/Live switch, status, Stop, Models and Settings buttons), side-bar or top-bar tabs (`placeNav`), the Violations badge, start-up |
| `api.js` | `get`/`post` with caching; adds `live=1` in Live mode; `videoUrl`, `frameUrl` |
| `live.js` | the live session in the browser: one poller (`poll`, `handle`), the camera-time clock, `stopLive`, `rerunLast`, `setupOf`, the test car's camera times (`cultusTimes`) |
| `mode.js` | the start screen (Demo or Live) and the live setup page: window, cameras with tags, models per camera, load meter, start |
| `warmup.js` | the GPU warm-up screen driven by the worker's start-up stages |
| `livewall.js` | `LiveTile`: one live camera on the wall: video held just behind analysis, vehicle and head boxes, delay, violation count, click for evidence |
| `player.js` | the evidence window. Video with boxes and the speed timeline (`loadSegment`, `draw`, `timeline`); vehicle facts, speed, helmet check (`helmetBlock`), plates. For a case, the three steps (`step1` find the plate, `step2` check it, `step3` decide) and `peek` (another camera's footage). Montages (`openMontage`). |
| `models.js` | the Models window: usage bars per model and per-camera switches |
| `settings.js` | the Settings window: speed rule, layout (tabs in side or top bar), map preferences, what the labels mean |
| `popup.js` | the generic popup window |
| `prefs.js` | display preferences saved in the browser (tabs position, basemap, heat map, link flash, block colours) |
| `util.js` | formatting (`hms`, `timeOf`, `esc`), `calibTag` with explanations, tooltips, `speedClass` |

### Tabs (`js\tabs\`)

| File | Purpose |
|---|---|
| `map.js` | the map. `buildStyle` (layers), `sidebar` (layer controls), heat maps (`updateHeat`), camera and site details (`selectCamera`, `selectSite`), view controls (`viewControl`: reset and compass). Live: camera rings with counts and violation badges (`addLive`, `declutter`), green link flashes (`flashLink`). Trails: road routing (`roadNet`, `snap`, `roadRoute`), drawing (`showTrail`) and the stop list with verdicts (`trailPanel`). |
| `wall.js` | the video wall. Demo: `Tile` (replays footage on the global clock), presets and the camera list. Live: camera tabs (`renderTabs`), tiles, the alerts panel (`renderAlerts`: violations, speed alerts, watchlist), violation counts. |
| `violations.js` | the case list with filters (offence, status, calibration, vehicle, camera); opens a case in the evidence window |
| `search.js` | Vehicle search: toolbar (by vehicle, by plate, watchlist), the start list ("Seen on most cameras", recent or verified), results with "Same vehicle" / "Not this one" and trails |
| `stats.js` | statistics: traffic history for a day, week or custom range with CSV export (`rangeSection`, `renderRange`), gates, spot speeds, coverage; live per-minute and per-camera charts |
| `sources.js` | pipeline status and per-camera readiness; in Live mode the running pipeline's figures |
| `telemetry.js` | CPU, memory and GPU per component, and per-model statistics, refreshed every 2 s |

---

## 9. How a live vehicle flows through the code

1. **Start.** `mode.js` posts the setup, and `live.start()` creates a `Session`, which starts `live_worker.py`.
2. **Each frame.** `Feed.read` releases it on time. `main` detects a batch on GPU 1, `Feed.track` tracks it, and the frame's boxes (and head boxes) go to the browser through `live.js`, which draws them on the wall (`LiveTile`).
3. **Every second.** `update_speeds` sends moving vehicles to `live_speed.py`. Over the limit, an alert event goes to the wall, the map and Violations.
4. **The vehicle leaves.** `finish` saves its folder. `on_track` reads its plate (`PlateReader` on GPU 0), embeds it for Re-ID (`live_embed.py`), and may flash a link on the map. It opens a case if it broke the rule or had no helmet.
5. **The operator.** Opens the case (`player.js`), finds and checks the plate, decides. `api_review` stores the decision in `app.sqlite` and, when issued, the e-Challan.
