# Safe City Anchorage: technical notes

Companion to `WORK_SUMMARY.md`. Paths are relative to `D:\Oc16CCTV\SafeCity-App` unless absolute.

## 1. Runtime topology

```
browser ──HTTPS (tailnet)──> tailscale serve :443 ──> 127.0.0.1:8770
                                                      server.py (stdlib ThreadingHTTPServer, SafeCity venv, py3.12)
                                                        ├─ /api/* JSON ─ polars / numpy over data/v1, Occurra index, app/data
                                                        ├─ /api/video  ─ media.chunk() ─ ffmpeg 7.1 (h264_nvenc → libx264)
                                                        ├─ /api/frame.jpg ─ PyAV decode
                                                        ├─ /api/anpr   ─ anpr_bridge ─ subprocess app/.venv-anpr/python worker.py
                                                        ├─ /api/live/* ─ live.py ─ subprocess app/live/live_worker.py (torch, GPU 1)
                                                        │                              └─ live_speed.py helpers (navspeed, CPU)
                                                        └─ static app/web (ES modules, vendored MapLibre 6.20)
```

- **Threading:** one thread per request (`daemon_threads`). Chunk cutting is serialised per cache key with `threading.Lock`.
- **Library constraint:** torch is never imported in the server process, because PyAV decode deadlocks when torch is loaded, a known local issue documented by navspeed.

## 2. API (all GET unless noted)

| Route | Returns | Backing |
|---|---|---|
| `/api/bootstrap` | settings, counts, ANPR status | graph.json, settings.json |
| `/api/cameras` | 76 in-scope cameras: clips (start in camera-time basis, duration, codec, dense/speed flags), KML position, calibration | cameras.json, clocks.json, SpeedEstimation/configs |
| `/api/boxes?camera&clip&t0&t1` | `[[elapsed, [[tid, cls, conf, x1, y1, x2, y2]…]]…]`, native px | tracks_dense parquet (LRU of 10 clips) |
| `/api/track?camera&clip&track` | boxes, per-second speed, calibration, crops, cached plate, GPS trace (V-014 only) | dense + app/data/speed + index |
| `/api/video?camera&clip&t0&dur` | H.264 MP4 with Range support, dur ≤ 120 s | media.chunk, cache/chunks |
| `/api/search/track?camera&clip&track&k&window_min` | top-k per camera by cosine | embeddings.npy (55,259×512, L2-normalised in RAM), S00 rows masked |
| `/api/identities`, `/api/montage?id` | 60 verified groups; ordered segments with crops | identities.json, montage/*.json |
| `/api/violations` | candidate cases + V-014, joined to reviews | app/data/speed, sqlite |
| POST `/api/review` | 409 with blockers if `issue` fails the gate | sqlite `reviews` |
| POST `/api/anpr` | fused plate event | anpr worker |
| POST `/api/live/start` `{cameras, T0, dur, rate}`, POST `/api/live/stop` | session summary | live.py |
| `/api/live/status`, `/api/live/poll?since&session` | session + measured capacity; events since a sequence number (long-poll, 1 s) | live.py in-memory ring of 4,000 events |
| `/api/stats`, `/api/status`, GET/POST `/api/settings` | aggregates, pipeline state, rule | aggregates/*.parquet |

`/api/file?path=` serves images only (jpg, png, webp), under an allow-list of roots, after a path-resolution check.

## 3. Time bases

- **Elapsed:** seconds from the first decoded PTS, the same basis as the dense tracks and the chunk t0.
- **Camera time:** `filename_start + overlay_minus_filename_s` when `clocks.json` has selected overlay evidence (`nvr_overlay`), otherwise `filename_start` (`file_clock`).
- **Re-ID index:** `time_seconds` stores PKT wall time encoded as if it were UTC. It is decoded with `fromtimestamp(ts, tz=utc)`.
- **GPS → camera:** no verified channel offsets exist. The V-014 GPS trace is placed on the overlay-aligned elapsed axis, and the HUD labels the basis.

## 4. Video chunks

Command:

```
ffmpeg -ss (t0-pre) -i SRC -ss pre -t dur -an -vf scale=-2:720,format=yuv420p -fps_mode passthrough -c:v h264_nvenc -preset p4 -cq 25 -g 25 -movflags +faststart
```

with `pre = min(3, t0)`.

- **Why the pre-roll:** the coarse input seek lands between keyframes in the Hikvision MPEG-PS files (keyframes every 0.8 s; 2 s in the MP4 files). The HEVC decoder then emits grey frames until the next keyframe. The exact output seek discards those.
- **Validation:** mean absolute pixel error was compared at dt ∈ {−0.08 … +0.08} s; the minimum falls at dt = 0, i.e. within ±1 frame.
- **Cost:** about 0.5 s for 8 s of video.
- **Cache key:** `sha1(source|t0|dur|height|v3)`.
- **Video wall:** 20 s chunks. The next chunk is pre-warmed with a 1-byte Range GET. A tile resyncs when the drift is over 0.6 s while playing, or over 0.05 s while paused.

## 5. Speed pipeline

- **Script:** `app/prep/speed_batch.py`. It imports `geometry.Camera` and `speed.track_positions` and `speed.per_second` from `D:\Oc16CCTV\SpeedEstimation\navspeed`, unchanged.
- **Input rows:** `[frame, t, x1, y1, x2, y2, id, conf, cls]` from the dense parquet. Boxes are rescaled to the calibration resolution (`sx = calib_w / dense_w`).
- **Track filter:** a track needs at least 6 rows and at least 1.2 s.
- **Per-second output:** `[sec, km/h, n, resid]`, plus (from this version) `box_h_px` and `dist_m`.
- **Track summary:** `v_peak2` is the second-highest well-fitted second, where well-fitted means `n ≥ 3` and `resid < 0.5`.
- **Calibrations:** `configs/<cam>.json camera_model`; C4-D03 uses `data/v1/cases/S51_calibration/camera.json`.
- **Cost:** 1–140 s per recording, about 15 min for all 59.

**Candidate rule** (server, `violation_cases`), all of:
- at least `min_seconds_over` (default 2) well-fitted seconds with speed above `fine_above_kmh` (50);
- each counted second also passes the far-field gate (§10).

**Fine gate** (`fine_blockers`):
- the calibration status starts with `ok`;
- the plate text is non-empty.

## 6. Re-ID search and trails (graph-aware, `app/server/reid_graph.py`)

- **Matrix:** `emb @ emb[row]` over the full 55,259 × 512 float32 matrix (about 110 MB). Demo times are the file clock moved onto the NVR overlay where a clip is aligned; live times are camera time.
- **Model:** frozen Occurra (SigLIP2 NaFlex). Across a whole day appearance alone is weak: the best impostor at a camera usually scores 0.74 or more, about what a true match scores.
- **Road graph:** shortest road distances between survey sites, from `graph.json` edges and the map's street links (Dijkstra).
  - Hard rule: a match is dropped if the car would have had to drive faster than 100 km/h between the two sites (5 s clock tolerance).
  - Soft rule: 0.2 is taken off the similarity per 10 minutes beyond a normal drive (road distance at 25 km/h, plus a minute). Cars stop, so this is a penalty, not a cut-off.
  - Measured on the 218 consecutive camera-to-camera steps of the verified identities: the right match ranks first at its camera 45 % of the time on appearance alone and 70 % with the road graph.
- **Search (`/api/search/track`):** the best k per camera by the road-adjusted score (`adj`); cosine is kept for display.
- **Trail (`/api/reid/trail`):** the best time-ordered chain of sightings through the chosen vehicle that is one trip.
  - Every step is possible on the graph and no more than 5 minutes beyond a normal drive.
  - Every stop scores above 0.72 adjusted.
  - No other vehicle at that camera within 2 minutes looks within 0.03 of it.
  - Dynamic programming over the gated candidates, at most 14 stops.
  - Tuned on the test car's 38 indexed sightings, a stop counting as right when it is the car at that camera within 20 s: 63 % of stops are right and half of the route within 10 minutes is found. Appearance alone in the same window gets 50 % right. Every stop is a lead to confirm on the footage.
- **Map:** the trail is drawn along the street links between sites, brightening toward the last sighting. Legs with no road link are dashed. Each leg shows the road distance, the time and the implied speed; a leg faster than the rule allows is flagged as a likely clock disagreement. In Live mode the trail refreshes as vehicles are indexed.

### Live Re-ID tuning (4 Dec)

- **Recorded run:** 17 cameras on the test car's route, 17:00–17:10.
- **Ground truth:** the car's verified tracks (montage M00) matched to the live tracks by box overlap on the same frames. Found on 10 cameras, giving 90 directed checks.
- **Crops compared:** the 6 near the largest box (current), 8 spread across the track, and both.

| Crops | Right sighting first at its camera | True / best-impostor score (median) |
|---|---|---|
| Near the largest box (current) | 97 % | 0.84 / 0.60 |
| Spread across the track | 96 % | 0.82 / 0.62 |
| Both | 97 % | 0.85 / 0.62 |

- **Crops kept:** near the largest box. Saving spread crops is off (`REID_CROPS = 0`), since it adds JPEG encoding for no gain.
- **Live trail floor:** 0.65 (`LIVE_FLOOR`). 77 % of stops are right and 80 % of the car's sightings are found; 0.72, the demo index's floor, finds 72 %. The live index scores higher than the whole-day demo index because a 30-minute session has far fewer look-alikes.
- **Live link flashes:** a newly indexed vehicle whose best earlier match at another camera scores 0.80 or more is announced as a `link` event (every live check at 0.80 and up was right).
- **Match likelihood shown to operators** (`REID_CAL` in server.py):
  - live: about 90 % from 0.80, 85 % from 0.70, 75 % from 0.65. Measured 88–100 %, capped because it rests on one car;
  - demo: 78 % from 0.90, 72 % from 0.70. Measured on the 218 verified steps.

### Viewpoint-bridging query expansion ("bridge search", 4 Dec)

**Problem.** The Re-ID model (Occurra, SigLIP2) scores the same car low between opposite views (front only vs rear only), but high between overlapping ones (rear vs rear+side, rear+side vs front+side).

**Technique.** A sighting that matches the query very strongly becomes a second query, a *bridge*, and what it finds joins the query's results. In the literature this is query expansion (Chum et al.'s average query expansion and its multi-hop and diffusion variants). Here the expansion is gated by the road graph, aimed at viewpoint gaps, and made human-in-the-loop.

**Bridges** (`reid_graph.bridge_expand`):
- **Automatic:** a road-possible sighting scoring ≥ 0.90 with the query, up to 5 per hop. A car found through one scores the weaker link of the chain, minus 0.02 per hop, and counts only if that is ≥ 0.88 (`AUTO_VIA_MIN`, added 5 Dec after your review).
- **Confirmed:** the operator marks a result **Same + bridge**. It counts as certain; a car found by both the query and a confirmed bridge (both ≥ 0.60) gets a +0.02 bonus, the "duplicates merged" rule. Confirmed bridges of confirmed bridges are followed up to 3 deep (`confirmed_bridges`).
- **Labels:** results a bridge found carry `via` (which bridge, automatic or yours) and show "via …" in Search, trails and the plate steps.

**Cost.** The bridge's embedding already exists, so a hop is only another similarity lookup: 1.4 ms over the 55,259-track index, 6 ms for 10 bridges. Bridged search takes about 0.3 s including the road rules. The limit is accuracy (drift through look-alikes), not compute.

**Measured** (scripts `eval_bridge*.py`; review sheet below):

| Index | No bridging | Auto 1 hop ≥ 0.90 | Auto 2 hops | Confirmed bridges |
|---|---|---|---|---|
| Live: test car, 10 cameras, 90 checks | 96.7 % | 98.9 % (0 broken) | 98.9 % | 100 % |
| Demo: whole day, 204 verified steps | 75.5 % | 72.5 % (8 broken) | 73.0 % | 77.9 % (hard steps 44 → 53 %, 4 broken) |

At ≥ 0.95, automatic bridges almost never fired (live 96.7 %, demo 75.0 %).

**Review (Codex, 109 rows; on 21 rows with a known answer it agreed 18 times):**
- Among live results that an automatic bridge changed, the found car was the query's in 8 of 29 (15 no, 6 unsure), and the bridge itself in 15 of 29.
- So automatic bridges improve the match at cameras the car really passed, but promote look-alikes at cameras it never visited.

**Your review (5 Dec, `docs/review/bridge_20261204/answers.csv`):**
- **Found car right:** Demo automatic 25 of 37, Demo confirmed 19 of 37, Live automatic 7 of 27 (Codex 8 of 29).
- **The bridge decides it:** in Live, when you judged the bridge wrong, the found car was never right (0 of 14); with a right bridge, 6 of 12.
- **Ground truth:** you called five "known wrong" rows the same car. In three, the found sighting is the same camera 25 min to 2 h from the verified pass, likely the car's other trip, which the verified identities do not list.
- **A high cutoff:** keeping a bridged match only when it scores ≥ 0.88 through the bridge:

| Check | Without the cutoff | With 0.88 |
|---|---|---|
| Live test car, 90 checks | 98.9 % | 98.9 % |
| Demo verified steps, automatic | 72.5 % (8 broken) | 74.0 % (4 broken) |
| Your Demo automatic rows | 25 of 37 right | 9 of 12 right |
| Your Live automatic rows | 7 of 27 right | 4 of 13 right |
| Demo verified steps, confirmed | 77.9 %, hard 53 % | 76.5 %, hard 44 % |

So the cutoff applies to automatic bridges only; on confirmed bridges it would throw away the front/rear matches they exist for. In Live no cutoff on the bridge score helped: ≥ 0.94 bridges were right only 1 time in 10.

**Defaults:** automatic hops off in both modes (Settings or Search can turn on 1 or 2); operator-confirmed bridges always apply.

**Review sheet:** `docs/review/bridge_20261204/index.html`. Every camera where a bridge changed the best match, built by `app/tools/bridge_review.py`, with a second opinion per row from Codex (`bridge_codex.py`, read-only, images attached) and your answers exported as CSV (`bridge_sheet.py` writes the page).

### Vehicles seen on the most cameras (Vehicle search default list, `/api/reid/ranked`)

- **What is counted:** for each vehicle, the other cameras where its best road-possible match within 15 minutes is a clear match.
- **Score used:** CSLS, `2·cos − r(x) − r(y)`, where `r` is a sighting's mean similarity to its 10 nearest other-camera sightings.
- **Rules:** the camera counts when the score after the road penalty is ≥ 0 and beats the next vehicle at that camera by 0.03.
- **Why the correction:** without it, a few "hub" crops that look like everything matched 45–51 cameras each.
- **Measured:**
  - live run: the test car ranks 1st of 551, and 80 % of the cameras counted for it are on its route;
  - demo: 74 % on its route.
- **Order:** vehicles sort by camera count, then by mean cosine. The demo ranking takes about 10 s and is cached in `app/data/reid_ranked_demo.json`; delete that file to recompute it.
- **Results:** they default to "Best match first", with "In time order" as the alternative.

### Routes on the map

Trails and live link flashes follow the roads drawn on the map (`roads.geojson`):
- points along each road line are joined;
- a road end within 15 m of another road is joined to it;
- cameras snap onto the nearest road (within 150 m);
- the route is the shortest path (Dijkstra).

A leg whose road route is more than 4× the straight distance plus 400 m, or not connected, is drawn as a dashed straight line instead.

### The violation's plate, step by step

The evidence view for a case has three steps:
1. **Find the plate.** Either this camera's read, or one Re-ID suggestion at a time, with the violation car and the suggested car side by side. The operator answers "Yes, same car" or "No, next suggestion"; both are stored as Re-ID verdicts.
2. **Check the plate.** The plate image is large and the text is editable. The operator confirms with "The plate text matches the image".
3. **Decide.**

The operator can also type the plate, or decide without one.

### Operator verdicts and plates via Re-ID

- **Re-ID verdicts:** "Same vehicle" and "Not this one" on any search result or trail stop are stored in `reid_links` (scope `demo` or `live:<session>`). Trails always include confirmed sightings and never rejected ones; `confirmed=1` draws only the confirmed ones, along the roads.
- **Plates via Re-ID (`/api/case/plates`):** for a violation, its own plate read, plus the same car on other cameras within 15 minutes, gated by the road graph.
  - Only sightings with a read, or on plate cameras, are offered.
  - Each shows a Re-ID likelihood, the plate confidence and their product.
  - In Live mode the 4 likeliest unread sightings are read at once, ahead of routine reads.
- **Issuing an e-Challan** (`/api/review`) requires all of:
  - a GPS-checked calibration;
  - a plate;
  - the operator's tick that the plate text matches the plate image;
  - if the plate came from another camera, the operator's tick that it is the same vehicle. This tick is also stored as a Re-ID verdict.
- **e-Challan record:** kept in `challans` with the vehicle photo and the plate photo. `/api/challan?case_id=` renders a printable page.

## 6b. Helmet check (motorcycle riders)

- **Model:** `D:/Oc16CCTV/HelmetDetection/model/best.pt`.
  - A YOLOv8 detector fine-tuned for two classes, `with_helmet` and `without_helmet`, at 640 px. It was saved by Ultralytics 8.4.191 and loads in the tracker's 8.4.63 runtime.
  - It is stage 2 of the team's notebook. Stage 1 here is our own YOLO26m detection and TrackTrack tracking (class 3 = motorcycle), so every check belongs to a tracked motorcycle.
- **Shared code:** `app/live/helmet.py` (`rider_roi`, `detect`, `on_rider`, `verdict`). For each motorcycle:
  - **Rider region:** the box enlarged as in the notebook (30 % each side, 120 % up, 10 % down).
  - **Heads:** found at confidence 0.30, with class-agnostic NMS at 0.45. Only heads over the motorcycle count (centre within its width ± 15 %, above its middle), so pedestrians beside it don't.
  - **Checks:** one every 0.6 s, up to 8, while the box is at least 80 px tall at 1080p.
  - **Verdict:** `no_helmet` when a bare head (≥ 0.5) is seen in ≥ 2 checks and in at least half the checks with a head. `helmet` when helmets are seen in ≥ 2 checks and never a bare head. Otherwise `unclear`, or `no_head` if no head was found.
  - **Pillion riders:** a bare-headed pillion counts.
- **Demo:** `app/prep/helmet_batch.py` (`--shard k/n` for parallel processes).
  - It takes the 3,524 usable motorcycle tracks of the 59 dense-tracked recordings and decodes only ≤ 15 s windows around the check times (NVDEC, 3 s pre-roll).
  - It writes `app/data/helmet/<camera>/<clip>.json` and the evidence photo `<clip>/<track>.jpg`.
- **Live:** the GPU worker queues each motorcycle's rider region during tracking and runs the helmet model after each detection batch.
  - Head boxes go into frame events (`heads`), and the wall draws them green or red.
  - The verdict and evidence photo go into the track event, and a no-helmet rider's plate is read first.
  - Helmet can be turned on or off per camera.
- **Cases:** `kind: "helmet"`, listed alongside speed cases in Violations.
  - No speed calibration is needed.
  - Issuing needs the plate steps, plus the operator's "I checked the footage: the rider has no helmet".
  - The e-Challan reads "Riding without a helmet".
- **Accuracy:** not measured on our cameras; there is no labelled helmet data for them. A visual check of the first busy camera's verdicts (A1-CH1) found correct bare-head boxes; one pedestrian box led to the rider-only rule above. Treat every case as a lead for a person to confirm.

## 7. ANPR integration

**GPU (4 Dec):** `onnxruntime-gpu` 1.32.0 with the pip CUDA 13 and cuDNN 9 libraries replaced the CPU build in `app/.venv-anpr`.
- `worker.py` preloads the libraries and runs readers on GPU 0 (`CUDA_VISIBLE_DEVICES=0`), the GPU that only decodes video.
- On 60 live vehicles it gave the same plate as the CPU on all 60.
- Time per vehicle: 0.42 s for a full read and 0.20 s for a fast read, using 0.66 and 0.33 CPU core-seconds (fast reads took 1.0 on the CPU).
- Without a GPU it falls back to the CPU.


**Live reads are fast reads** (`worker.py --serve`, `fast: true`):
- the largest crops are read first, 4 at a time, at most 8 per vehicle;
- a read stops after the first round when nothing readable came back, or as soon as the fused read is confident (≥ 0.85 with 3 reads).

Measured on 120 vehicles from a live session against full reads of every saved frame (about 16 per vehicle):
- **CPU:** 1.0 core-second per vehicle instead of 2.5;
- **Frames:** 6.2 per vehicle instead of 16;
- **Results:** the same plate on 113 of 120. Full reads found 2 plates that fast reads missed, and fast reads found 4 that full reads missed.

Reads an operator asks for from the evidence view still read every frame.

**Batch and on-request reads:**

- **Server side:**
  - decodes every native frame in `[first_s, last_s]` with PyAV;
  - linearly interpolates the 5 fps dense box;
  - crops with 6% padding and skips vehicles under 36 px;
  - writes PNG crops and a manifest to a temporary folder.
- **Worker side** (`.venv-anpr`):
  - `fast-plate-ocr 1.1.0`, `open-image-models 0.6.0`, CPU `onnxruntime 1.32`;
  - `PlateDetectorEnsemble`, then the raw/enhanced/two-row variants, then `LicensePlateRecognizer.run`, `pk_normalize` and `fuse_reads`.

  These calls mirror `anpr_core.process_video`.
- **Thresholds:** emit at conf ≥ 0.55. Status is `confirmed` when there are at least 3 reads and the plate is at least 24 px tall, otherwise `review`.
- **Output:** `app/data/anpr/<cam>/<clip>/<tid>.json`, plus `_plate.png` and `_card.jpg`.
- **Install note:** the first model download was 0 bytes (upstream fetch) and had to be deleted and re-fetched.

## 8. Map data build

Script: `design/map/tools/build_map_data.py`, run with stdlib Python only.

- **Layers:**
  - KML folders become cameras (bracketed names parsed into channel, site recorder or no recorder), cones, blocks (with centroid labels), sites and links;
  - `cameras.json` is joined in for clips and calibration;
  - GPS xlsx is read with a zipfile/XML reader into `drive.json`, with passes within 40 m and the speed peak.
- **Roads** (`classify_roads` over the OSM Overpass extract):
  - double: a one-way way with an opposite-bearing one-way partner 4–45 m away for at least 50% of its segments;
  - main: tertiary or higher, or a name matching `^Road [A-Z]{1,2}$`;
  - clipping: kept only within 60 m of a block.
- **`fill_gaps`:** a Dijkstra walk over the non-footpath OSM graph from every run end, up to 350 m, never passing through another highlighted run. A link is accepted when all of these hold:
  - the target is within 35° straight ahead;
  - the target run is parallel to this one;
  - the path is at most 1.25 × the straight distance;
  - the gap is at least 15 m;
  - every point is within 150 m of the blocks.

  Result: 39 links.
- **Rendering:**
  - true-width lines via `interpolate exponential 2` on zoom (7 m per carriageway, 8 m single road, with a floor at low zoom);
  - a mask polygon (outer bbox with the 13 block holes, winding-corrected);
  - bearing 270 (west up).

## 9. Front end

- **Structure:** `main.js` is the router, global clock store, deck and inspector. The tabs are lazy-loaded modules with `mount/show/hide/onTime/drawStrip/stripMarks/open`.
- **Evidence player:** `player.js`. Overlays draw on a canvas from `requestVideoFrameCallback(mediaTime)`. The target box is interpolated between samples; other boxes come from the sample within 120 ms.
- **Races fixed:**
  - a stale-segment guard: `S.seg` identity is checked after every `await`;
  - the asynchronous dialog `close` event no longer tears down a newly opened session.
- **Charts:** hand-written SVG. The class palette (#338ced, #e24d8b, #9887ef, #00a888) passed the dataviz validator (adjacent-pair CVD and normal-vision checks on #111214). Charts have tooltips and a table view.

## 10. Far-field gate (next step 1, implemented after the first report)

- **Problem:** spot speed from a few-pixel box far down the road is dominated by ground-projection error. The example is C3-D1 track 127 reading 85 km/h.
- **Data change:** each counted second now carries its median box height (scaled to 1080 p) and the median ground distance from the camera.
- **Rule:** a second counts toward a case only if both hold:
  - `box_h_px ≥ 40` at the 1080 p scale;
  - `dist_m ≤ 60`.

  Both thresholds live in settings (`min_box_h_px`, `max_dist_m`).

## 11. Live mode

**Modes.** `/` shows the start screen (`js/mode.js`): Demo or Live, plus the live setup page. The chosen mode is in the URL (`?mode=demo` or `?mode=live`).
- In Live mode `api.js` adds `live=1` to every data request (`/api/boxes`, `/api/track`, `/api/violations`, `/api/stats`, `/api/plates`, `/api/watchlist`, `/api/search/track`, `/api/status`, and POSTs to `/api/review`, `/api/anpr`, `/api/watchlist`) and turns caching off.
- `server.py` routes those requests to `live.current`, which answers in the same JSON shapes as Demo. Tabs and the evidence player therefore need only small mode branches.
- `js/live.js` is the single poller: it keeps the session, drives the app clock from the worker's camera time (extrapolated from the last stats, timed on receipt, so a remote client's clock doesn't matter) and hands events to subscribers.
- The deck hides play, rate and scrub in Live mode. The side bar label shows the mode, the state or startup stage, the worst delay, Stop and Switch.

Recordings stand in for live cameras. `app/live/live_worker.py` is one process per session, on GPU 1 (GPU 0 drives the display).

**Feeds.** One ffmpeg reader per camera:
- `-hwaccel cuda`, with the same 3 s pre-roll seek as the chunks, `fps=5`, raw BGR24 at native resolution over a pipe;
- a reader thread holds each frame until its arrival time, `t0_wall + (T - T0) / rate`, so frames arrive as from a real camera;
- every reader decodes its first frame before the session clock starts (`GO` event), so startup doesn't create a backlog;
- a window that crosses two recordings plays them in sequence, and the tracker is reset at the join.

**Detection.**
- YOLO26m (`.ModelForRun/models/yolo26m.pt`), FP16, conf 0.10, vehicle classes only.
- Loaded from Codex's `tracktrack_ultralytics_8_4_63` runtime package.
- Frames are resized on the GPU, not by ultralytics on the CPU: upload uint8, `F.interpolate` to a long side of 960, top-left on a 114-grey canvas.
- The canvas size is fixed per session, and batches are padded to 2, 4, 8 or 16. Each shape is warmed twice before the clock starts. Unwarmed shapes stalled detection for about 7 s each time a new batch size appeared.
- Batches take the oldest frames round-robin across cameras, so one camera's frames stay in order.

**Tracking.** One TrackTrack per camera, with Codex's tuned yolo26m preset (`A1_TrackTrack_Final_20261129/configs.json`), the same as the dense batch.

**Speed.**
- Once per analysed second per camera, the moving tracks' last 6 s of boxes go to a `live_speed.py` helper process, one helper per 2 cameras with up to 6, fed through a queue and writer thread.
- Parked vehicles are skipped: the box centre must have moved at least 0.2 box widths in the window.
- The helper runs navspeed's `track_positions` and `per_second` with the batch's far-field gate, and returns only completed seconds.
- The worker accumulates the gated seconds per track. An alert fires when `min_seconds_over` seconds are over the limit (level 1) or over the fine threshold (level 2).

**Plates.**
- For alerted tracks, the worker keeps JPEG crops (boxes at least 60 px at 1080p scale, the last 40 frames) and the largest crop.
- When the track has been unseen for 4 s, it writes the crops and a manifest. The server then runs the unchanged ANPR worker on them and pushes the plate into the alert.

**Delay and capacity.**
- *Delay* is the wall time from a frame's arrival to its analysis.
- `stats` events report, every second, analysed fps, demand (cameras × 5 × rate), GPU busy fraction, and each camera's delay and queue.
- `live_capacity.json` stores the median analysed fps over seconds when analysis was behind (at least 20 s). The setup card uses it to predict load before a session.
- Measured on 3 Dec, with the ANPR batch running on the CPU:
  - 6 cameras held 30 of 30 fps at about 50 % GPU, with delay under 1 s;
  - 16 cameras managed about 63 of 80 fps, with the delay growing about 12 s a minute, as predicted.
- The limit is CPU-side (tracking, crop encoding, Python), not the GPU.

**Browser.** Each tile plays the cut H.264 chunk held 0.8 s behind the newest analysed frame, pausing if analysis falls behind, and draws that frame's boxes on it.
- Speed labels use the speed-class colours.
- The Cultus countdown uses the verified M00 sighting time on that camera.

**Every vehicle.** When a track has been unseen for 4 s, or when the session ends, the worker:
- writes `<cam>/<tid>/track.json` (box track) and up to 6 largest crops (`crop_k.jpg`);
- for a speed alert, or a moving vehicle at least 160 px tall on a plate camera (High ANPR cameras plus A4-CH2), also writes the crops within 3 s of its largest box with a manifest (`anpr/`);
- emits a `track` event with class, times, gated speed seconds and alert level.

The server (`live.py`) keeps the summaries and:
- queues plate reads on 2 CPU threads, alerts first, with routine gate reads capped at a backlog of 30;
- checks each plate against the watchlist (a `watch` event);
- sends crops to `app/live/live_embed.py`, the Occurra SigLIP2 ONNX model on GPU 1 with the index's pooling, which builds the live Re-ID index for `/api/search/track`.

Session output is in `app/data/live/<id>/`: `config.json`, `events.jsonl` (everything except frame events), alert crops, plate crops and `worker.log`.

### Warm-up screen

`js/warmup.js` covers the app while a session starts, driven by the worker's real `stage` events:
- `import`: a line written before torch is imported;
- `load`: GPU name, streaming multiprocessor count and VRAM from `torch.cuda.get_device_properties`;
- `warm`: one event per warm-up batch, with the batch size and reserved memory;
- `connect`: the cameras whose first frame has decoded.

The GPU panel has one cell per streaming multiprocessor (70 on the RTX 5070 Ti):
- cells shimmer during `import`, fill during `load` and `warm`, and flash in proportion to each warm-up batch size;
- a VRAM bar follows reserved memory;
- each camera's chip lights and its lane dashes flow once its feed is decoding.

The screen fades into the wall on `started`. Reduced motion turns the animations off. Measured start-up with the CPU free: about 10 s (import 2 s, load 3 s, warm 6 s, connect under 1 s).

### Where the compute goes (measured 3 Dec, six cameras, ANPR batch paused)

| Part | CPU | GPU |
|---|---|---|
| Plate reading (ANPR, CPU) | about 1.6 cores in bursts | none (CPU onnxruntime) |
| Detection and tracking (`live_worker`) | 0.7 core | GPU 1: about 13 % SM |
| Decoding the camera feeds (ffmpeg, NVDEC) | 0.7 core | GPU 0: about 35 % of the video decoder |
| Speed (navspeed helpers) | 0.15 core | none |
| Re-ID embeddings (Occurra) | 0.02 core | GPU 1: about 3 % SM |
| App server | 0.04 core | none |

**What fixed the hotspots:**
- Plate reads used to start a new process per vehicle, and onnxruntime gave every model session a spinning thread per core (32). That cost about 10–15 core-seconds per vehicle.
- `app/anpr/worker.py --serve` now keeps the models loaded, and its `limit_onnxruntime()` gives every session 4 threads with spinning off. It wraps `InferenceSession` in the worker, so `anpr_core` is unchanged.
- Result: 1.5–4.5 core-seconds per vehicle, the same reads, about 1 s wall time.

**Capacity with the batch paused:**
- 16 cameras (80 fps) keep up with under 1 s delay;
- catching up after bursts reached 109–122 fps;
- `live_capacity.json` is set to 110 fps, about 22 cameras;
- a session allows up to 24 cameras.

### Per-camera models

The setup page sets, per camera:
- **Speed:** on or off. Only calibrated cameras can turn it on.
- **Plates:** one of three settings.
  - *Every vehicle*: every moving vehicle whose box reaches 160 px at 1080p, plus speed alerts.
  - *Speed alerts only*.
  - *Off*.
- **Re-ID:** on or off.

Detection and tracking always run, because they feed everything else. "Every vehicle" is the default on the cameras tagged **Best for plates**: the main gate's A4-CH2 and every camera the survey rates "High ANPR". The other cameras default to speed alerts only. The worker skips speed requests and plate manifests that are off; the server skips Re-ID embeddings that are off.

### Changing models during a session

- **Models window:** opened from the header or the wall. It posts to `/api/live/models`.
- **Where changes apply:** the server applies Re-ID itself. Speed and plates go to the worker as a JSON line on its stdin (`{"cmd": "models"}`); the worker answers with a `models` event.
- **Usage bars:** each model's own CPU, GPU compute, GPU memory or decoder share in green, everything else in white, and free capacity in dark. Figures come from telemetry and the worker's `gpu_mem_mb`.
- **Cost column:** about 1 CPU core-second per plate read, times the vehicles the camera would read, from its traffic so far.

### Map (4 Dec)

- **Default view:** streets basemap, a preference saved in the browser.
- **Heat maps:** traffic (live: vehicles per camera; demo: tracks per hour of footage) and speeding (live: alerts, violations counted three times; demo: cases).
- **Removed:** the replay car and the top-speed marker. The deck keeps the drive's camera passes.
- **Controls:** a reset-view button, and a compass that switches between the plan (west up) and north up.
- **Blocks:** an optional light colour per block, off by default.
- **Decluttering:** rings and trail stops less than 26 px apart spread around their centre.
- **Link flashes:** each `link` event flashes the road path between the two cameras in green for 1.5 s. It can be turned off in Settings.

### Violation counts on the map and wall

- **Badges:** each live camera's map ring has a red badge, and each wall tile a red count, for its violations this session.
- **While the vehicle is in view:** an alert counts as soon as it fires on provisional speeds.
- **When the vehicle leaves:** the server applies the Violations tab's rule (`min_seconds_over` gated seconds over the fine threshold) to the final speeds and pushes the result as `violation`. Some alerts drop out here, so the badges always end up matching the case list.

### Telemetry (`/api/telemetry`, Telemetry tab)

`app/server/telemetry.py` samples every 2 s and keeps 10 minutes.
- **CPU and memory:** per process with psutil, grouped by command line into components: detection and tracking, feed decoding, speed, plate reading, Re-ID, browser video and the server. Venv launcher stubs are not counted as processes.
- **GPU:** each GPU's load, decoder, encoder, memory, temperature and power from `nvidia-smi --query-gpu`. GPU compute and decoder use per process come from `nvidia-smi pmon`, which only runs while someone has had the screen open in the last minute.
- **Per-model figures:**
  - the worker's cumulative counters: detector batches, frames and time; tracker time; speed requests, replies, skips and reply latency;
  - the session's counters: plate reads, time, frames used, plates found, skips and on-request reads; Re-ID embeddings, time and crops.

### Traffic history and export

- **`/api/stats/range?from&to`:** archive counts (`tracks_5min`, on the road graph) between any two times.
  - Bins are 5 min up to 6 h, 15 min up to 36 h, 1 h up to 8 days, and 1 day beyond.
  - Footage per bin is spread from `coverage_half_hour`. Bins without footage are marked so the chart hatches them instead of drawing zero.
- **`/api/stats/export`:** CSV, one row per bin, camera and class (`bin_start, bin_end, camera, site, class, tracks, clock_basis`).
- **`/api/stats/export?what=live_vehicles`:** one row per vehicle of the live session (camera, site, class, first and last seen, moving, peak speed, alert level, plate, plate status).
- The archive holds one day, 9 Oct 13:30–20:35, so week views are mostly hatched.

## 12. Known limitations

- Camera clocks are unverified against GPS; A4-CH2's file clock is about 100 s ahead.
- 3 wall cameras have no calibration.
- 188 of 247 recordings are not yet dense-tracked.
- There is no auth, and the server is single-user. It is exposed on the tailnet only.
- ANPR runs on GPU 0 (since 4 Dec).
- Helmet verdicts are not validated against labelled data for these cameras.
- Re-ID trails are leads: about 6 in 10 stops are right on the test car's route.
