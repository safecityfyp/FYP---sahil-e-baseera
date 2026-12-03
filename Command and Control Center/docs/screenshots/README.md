# Safe City Anchorage: usage screenshots

Captured 2026-12-03 06:54 at 1920×1080 from the running app by `app/tools/capture_screens.mjs` (headless Edge). Real 9 Oct 2026 data throughout.

## Map

**01-map-overview-satellite.png**  
Whole society, west on top as on the master plan. Satellite imagery with everything outside the 13 surveyed blocks dimmed; double roads and main roads highlighted; 97 cameras with fields of view; replay clock at the start of the 9 Oct reference drive.

![Whole society, west on top as on the master plan. Satellite imagery with everything outside the 13 surveyed blocks dimmed; double roads and main roads highlighted; 97 cameras with fields of view; replay clock at the start of the 9 Oct reference drive.](01-map-overview-satellite.png)

**02-map-overview-streets.png**  
Same view on the Streets basemap: block plates with their letters, OSM streets dimmed, main and double roads in road-paint white.

![Same view on the Streets basemap: block plates with their letters, OSM streets dimmed, main and double roads in road-paint white.](02-map-overview-streets.png)

**03-map-streets-blocks-detail.png**  
Streets basemap closer in: block letters D, E and G painted on the plan, camera sites S40 to S45 with their names, and the fields of view at each junction.

![Streets basemap closer in: block letters D, E and G painted on the plan, camera sites S40 to S45 with their names, and the fields of view at each junction.](03-map-streets-blocks-detail.png)

**04-map-double-road-closeup.png**  
Close-up near the Main Gate: each carriageway of a double road is drawn at true width as a light wash over the real asphalt, with dashed lane lines.

![Close-up near the Main Gate: each carriageway of a double road is drawn at true width as a light wash over the real asphalt, with dashed lane lines.](04-map-double-road-closeup.png)

**05-map-camera-inspector.png**  
Clicking a camera (here the one on recorder channel C3-D1): its field of view brightens and the panel shows recorder, direction, camera type, footage and the reference-drive pass, with a button to watch it on the video wall.

![Clicking a camera (here the one on recorder channel C3-D1): its field of view brightens and the panel shows recorder, direction, camera type, footage and the reference-drive pass, with a button to watch it on the video wall.](05-map-camera-inspector.png)

**06-map-s51-pass.png**  
Jump to the fastest camera pass of the drive: S51 at 53.5 km/h. The site panel lists its camera and the pass; the replay car is on the boulevard and the speed readout turns red above the limit.

![Jump to the fastest camera pass of the drive: S51 at 53.5 km/h. The site panel lists its camera and the pass; the replay car is on the boulevard and the speed readout turns red above the limit.](06-map-s51-pass.png)

**07-map-top-speed-gap.png**  
Jump to the drive’s top speed: 65.2 km/h at 17:15:56, between S03 and S22, where no camera’s field of view reaches. The map marks it as a coverage gap.

![Jump to the drive’s top speed: 65.2 km/h at 17:15:56, between S03 and S22, where no camera’s field of view reaches. The map marks it as a coverage gap.](07-map-top-speed-gap.png)

**08-map-replay-follow.png**  
Replay at 16× with "Follow car": the map tracks the GPS car, passing sites light up green, and the speed strip under the clock shows the whole drive against the 45 and 50 km/h lines.

![Replay at 16× with "Follow car": the map tracks the GPS car, passing sites light up green, and the speed strip under the clock shows the whole drive against the 45 and 50 km/h lines.](08-map-replay-follow.png)

**09-map-reid-graph-layer.png**  
Optional layer: the survey’s camera-to-camera links (dashed blue), the road graph Re-ID uses between sites.

![Optional layer: the survey’s camera-to-camera links (dashed blue), the road graph Re-ID uses between sites.](09-map-reid-graph-layer.png)

**10-map-layers-toggled.png**  
Layer switches double as the legend: here fields of view and site names are switched off, leaving roads, cameras and blocks.

![Layer switches double as the legend: here fields of view and site names are switched off, leaving roads, cameras and blocks.](10-map-layers-toggled.png)

## Video wall

**11-wall-default.png**  
The demo wall: Main Gate (A4-CH2), S51 boulevard (C4-D3), S02 roundabout (A2-D6) and S50 (A2-D8), all on the global replay clock. Burned-in camera clocks agree with the tile clocks; boxes are the dense vehicle tracks.

![The demo wall: Main Gate (A4-CH2), S51 boulevard (C4-D3), S02 roundabout (A2-D6) and S50 (A2-D8), all on the global replay clock. Burned-in camera clocks agree with the tile clocks; boxes are the dense vehicle tracks.](11-wall-default.png)

**12-wall-s51-cultus.png**  
17:05:13: the grey Cultus (track 714) passing S51 on the C4-D3 tile, the moment of the GPS speed case.

![17:05:13: the grey Cultus (track 714) passing S51 on the C4-D3 tile, the moment of the GPS speed case.](12-wall-s51-cultus.png)

**13-wall-playing.png**  
Playing at 4×: each tile cuts 20 s chunks from the original recording on demand and preloads the next; the strip shows each tile’s recording coverage.

![Playing at 4×: each tile cuts 20 s chunks from the original recording on demand and preloads the next; the strip shows each tile’s recording coverage.](13-wall-playing.png)

**14-wall-click-to-evidence.png**  
Clicking a vehicle box on the wall opens its evidence: the target boxed with its speed for that second, the speed bars against 45/50, crops and plate panel.

![Clicking a vehicle box on the wall opens its evidence: the target boxed with its speed for that second, the speed bars against 45/50, crops and plate panel.](14-wall-click-to-evidence.png)

**15-wall-preset-main-gate.png**  
Preset "Main Gate S01": every recorded camera at the gate, 3 × 3.

![Preset "Main Gate S01": every recorded camera at the gate, 3 × 3.](15-wall-preset-main-gate.png)

**16-wall-preset-all-gates.png**  
Preset "All five gates": one counting camera per society entrance. Tiles without footage at this time are hatched and say so.

![Preset "All five gates": one counting camera per society entrance. Tiles without footage at this time are hatched and say so.](16-wall-preset-all-gates.png)

**17-wall-preset-boulevard.png**  
Preset "S51 and the boulevard": consecutive cameras along the main boulevard, useful for following one car.

![Preset "S51 and the boulevard": consecutive cameras along the main boulevard, useful for following one car.](17-wall-preset-boulevard.png)

**18-wall-camera-picker.png**  
Camera list filtered to sites S0x. It marks which cameras have a recording at the current time; click a tile, then a camera, to swap it in.

![Camera list filtered to sites S0x. It marks which cameras have a recording at the current time; click a tile, then a camera, to swap it in.](18-wall-camera-picker.png)

## Violations

**19-violations-queue.png**  
The review queue: 389 speed candidates from navspeed on the dense tracks, plus the pinned S51 GPS case. Each row shows camera time and basis, vehicle, spot speed, calibration and status.

![The review queue: 389 speed candidates from navspeed on the dense tracks, plus the pinned S51 GPS case. Each row shows camera time and basis, vehicle, spot speed, calibration and status.](19-violations-queue.png)

**20-violations-trusted-only.png**  
Filter: fine-grade calibration only (323 cases), the ones where an e-Challan can be issued once a plate is confirmed.

![Filter: fine-grade calibration only (323 cases), the ones where an e-Challan can be issued once a plate is confirmed.](20-violations-trusted-only.png)

**21-violations-camera-filter.png**  
Filtered to camera C3-D1, which the GPS drive validated to within 2.4 km/h.

![Filtered to camera C3-D1, which the GPS drive validated to within 2.4 km/h.](21-violations-camera-filter.png)

**22-violations-v014-annotated.png**  
Case V-014 (S51): the grey Cultus boxed at 44 km/h at the second the burned-in clock reads 17:05:15. The timeline shows video speed bars and the GPS line at 50–53 km/h; the panel explains the gap: a low-confidence calibration.

![Case V-014 (S51): the grey Cultus boxed at 44 km/h at the second the burned-in clock reads 17:05:15. The timeline shows video speed bars and the GPS line at 50–53 km/h; the panel explains the gap: a low-confidence calibration.](22-violations-v014-annotated.png)

**23-violations-v014-original.png**  
The same frame in "Original" view: the untouched recording, for verifying the evidence without overlays.

![The same frame in "Original" view: the untouched recording, for verifying the evidence without overlays.](23-violations-v014-original.png)

**24-violations-v014-review.png**  
The review panel: plate field, note, and "Issue e-Challan" locked with the reason (calibration not fine-grade). The reviewer can still ask for more evidence or reject.

![The review panel: plate field, note, and "Issue e-Challan" locked with the reason (calibration not fine-grade). The reviewer can still ask for more evidence or reject.](24-violations-v014-review.png)

**25-violations-v014-anpr.png**  
ANPR result for track 714: the plate was found on 111 frames but at 59 px and blurred the reads disagree, so the system reports no reliable read and shows the sharpest crop instead of guessing.

![ANPR result for track 714: the plate was found on 111 frames but at 59 px and blurred the reads disagree, so the system reports no reliable read and shows the sharpest crop instead of guessing.](25-violations-v014-anpr.png)

**26-violations-trusted-case.png**  
A case on a trusted calibration: spot speed per second above the 50 km/h line, calibration tag green. Issuing still needs a confirmed plate. Caution: this car is tiny at the far end of the road, where small box errors become large speed errors; far-field cases like this need a size or distance gate before they count (see next steps).

![A case on a trusted calibration: spot speed per second above the 50 km/h line, calibration tag green. Issuing still needs a confirmed plate. Caution: this car is tiny at the far end of the road, where small box errors become large speed errors; far-field cases like this need a size or distance gate before they count (see next steps).](26-violations-trusted-case.png)

**27-violations-motorcycles.png**  
Filtered to motorcycles.

![Filtered to motorcycles.](27-violations-motorcycles.png)

## Vehicle search

**28-search-start.png**  
Vehicle search: verified identities on the left (60 groups, the grey Cultus on 48 cameras first); search by any track on the right.

![Vehicle search: verified identities on the left (60 groups, the grey Cultus on 48 cameras first); search by any track on the right.](28-search-start.png)

**29-search-track-results.png**  
Searching from the Cultus at S51 (17:05:15) within 15 minutes: the best match on each camera with crop, cosine and time offset. Top hits are a grey Cultus on C3-D1, A3-CH4 and A4-CH8.

![Searching from the Cultus at S51 (17:05:15) within 15 minutes: the best match on each camera with crop, cosine and time offset. Top hits are a grey Cultus on C3-D1, A3-CH4 and A4-CH8.](29-search-track-results.png)

**30-search-track-results-more.png**  
Further down the ranked cameras. A high cosine is a lead, not an identity: each card opens the footage to confirm.

![Further down the ranked cameras. A high cosine is a lead, not an identity: each card opens the footage to confirm.](30-search-track-results-more.png)

**31-search-any-time.png**  
The same search with no time window.

![The same search with no time window.](31-search-any-time.png)

**32-search-result-evidence.png**  
Opening a search result plays that track on its own camera, boxed, to confirm the match by eye.

![Opening a search result plays that track on its own camera, boxed, to confirm the match by eye.](32-search-result-evidence.png)

**33-search-montage-cultus.png**  
Montage of the verified grey Cultus: 47 sightings on 47 cameras in time order, each from 1 s before to 1 s after the track, with the filmstrip of crops below.

![Montage of the verified grey Cultus: 47 sightings on 47 cameras in time order, each from 1 s before to 1 s after the track, with the filmstrip of crops below.](33-search-montage-cultus.png)

**34-search-montage-later-sighting.png**  
Jumping to a later sighting in the filmstrip: camera, time basis and Re-ID cosine for that segment.

![Jumping to a later sighting in the filmstrip: camera, time basis and Re-ID cosine for that segment.](34-search-montage-later-sighting.png)

**35-search-montage-alto.png**  
Montage of the verified white Suzuki Alto.

![Montage of the verified white Suzuki Alto.](35-search-montage-alto.png)

## Statistics

**36-stats-overview.png**  
Statistics: 124,229 vehicle tracks, 74 cameras, 663 camera-hours; tracks per five minutes by vehicle class, peaking around 17:00.

![Statistics: 124,229 vehicle tracks, 74 cameras, 663 camera-hours; tracks per five minutes by vehicle class, peaking around 17:00.](36-stats-overview.png)

**37-stats-tooltip.png**  
Hovering a bar shows that five minutes broken down by class.

![Hovering a bar shows that five minutes broken down by class.](37-stats-tooltip.png)

**38-stats-gates.png**  
Gate traffic: tracks per covered hour at each gate’s counting camera, by class. Labelled as upper bounds because track splits can double-count.

![Gate traffic: tracks per covered hour at each gate’s counting camera, by class. Labelled as upper bounds because track splits can double-count.](38-stats-gates.png)

**39-stats-speeds.png**  
Spot speeds by camera: every tracked vehicle as a dot, the camera median as a tick, red dots over the 50 km/h fine threshold, calibration confidence beside each camera.

![Spot speeds by camera: every tracked vehicle as a dot, the camera median as a tick, red dots over the 50 km/h fine threshold, calibration confidence beside each camera.](39-stats-speeds.png)

**40-stats-coverage.png**  
Footage coverage per camera per half hour; brighter is more complete.

![Footage coverage per camera per half hour; brighter is more complete.](40-stats-coverage.png)

**41-stats-table-view.png**  
Every chart has a table view for exact values and accessibility.

![Every chart has a table view for exact values and accessibility.](41-stats-table-view.png)

## Sources and settings

**42-sources-status.png**  
Pipeline state: dense tracking 59/59, speed estimates 51/59 (8 recordings have no calibration), video cut on demand, ANPR ready. Below, the speed rule the desk applies.

![Pipeline state: dense tracking 59/59, speed estimates 51/59 (8 recordings have no calibration), video cut on demand, ANPR ready. Below, the speed rule the desk applies.](42-sources-status.png)

**43-sources-cameras.png**  
Per-camera readiness: site, recordings and dense tracking, footage span and codec, clock alignment, speed calibration and plate-reading quality.

![Per-camera readiness: site, recordings and dense tracking, footage span and codec, clock alignment, speed calibration and plate-reading quality.](43-sources-cameras.png)

**44-sources-cameras-more.png**  
More cameras: the clock column shows which recordings have an overlay-aligned clock and which only have the file clock.

![More cameras: the clock column shows which recordings have an overlay-aligned clock and which only have the file clock.](44-sources-cameras-more.png)
