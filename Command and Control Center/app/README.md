# Safe City Anchorage: operator app

Local, single-operator app over the real 9 Oct 2026 data. Design system: `../design/DESIGN.md`.

## Run

```powershell
& "D:\Oc16CCTV\SafeCity-Vehicle-ReID\.ModelForRun\.venv\Scripts\python.exe" "D:\Oc16CCTV\SafeCity-App\app\server\server.py" 8770
```

Open http://127.0.0.1:8770. The server binds to 127.0.0.1 only and reads all project data read-only.

## Tabs

| Tab | What it does | Data |
|---|---|---|
| Map | Satellite or streets basemap, KML cameras and fields of view, OSM main and double roads, GPS replay car | `web/data/map` (built by `design/map/tools/build_map_data.py`) |
| Video wall | 2×2 or 3×3 tiles on the global replay clock, tracked-vehicle boxes, click a box for evidence | original footage cut on demand, `data/v1/tracks_dense` |
| Violations | Speed candidates and the S51 reference case; review with fine gating | `app/data/speed`, `data/v1/cases`, `app/data/app.sqlite` |
| Vehicle search | Track query ranked per camera (Occurra cosine); verified identities as montages | Occurra index, `data/v1/identities.json`, `data/v1/montage` |
| Statistics | Tracks per 5 min, gate traffic, spot speeds, coverage | `data/v1/aggregates`, `app/data/speed` |
| Sources and settings | Ingestion state, per-camera readiness, the speed rule | `data/v1`, `app/data/settings.json` |

Shared: the evidence player (annotated or original footage, frame step, per-second speed vs 45/50, GPS line where known, crops, plate, decision) and the montage player.

## How it is built

- `server/server.py`: stdlib HTTP server and JSON API, no extra packages. Never imports torch.
- `server/media.py`: H.264 chunks cut from the original HEVC / Hikvision MPEG-PS recordings with ffmpeg (NVENC, libx264 fallback), 3 s pre-roll so seeks land on decodable frames; frame accuracy checked against PyAV to within one frame. Cached in `cache/chunks`.
- `prep/speed_batch.py`: navspeed's own estimator (`speed.track_positions` + `per_second`) on every dense track, with each camera's calibration from `D:\Oc16CCTV\SpeedEstimation\configs` (C4-D03 uses `data/v1/cases/S51_calibration`). About 10–140 s per recording.
- `server/anpr_bridge.py` + `anpr/worker.py`: the team's `anpr_core.py` unchanged (plate ensemble, fast-plate-ocr, `pk_normalize`, `fuse_reads`) on every frame of one track, in its own venv. Needs `anpr/setup_anpr.ps1` (downloads, so it waits for approval).
- `web/`: plain ES modules, no build step. MapLibre GL 6.20 vendored.

## Rules the app enforces

- A case opens when at least 2 well-fitted seconds exceed the fine threshold (default 45 km/h limit, fines above 50).
- "Issue e-Challan" is refused unless the camera's calibration is trusted (`ok…`) and a plate is confirmed by the reviewer.
- Camera times show their basis (NVR overlay where aligned, else file clock); none is verified against GPS yet.

## Known gaps

- ANPR runtime not installed yet; plate search and the watchlist depend on it.
- Search by uploaded image needs the Occurra encoder wired in.
- Full-length proxies failed Codex's strict frame check (last frame flagged discard by the MP4 edit list); the app does not need them.
