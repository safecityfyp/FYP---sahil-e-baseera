# Safe City Anchorage: presentation guide

For the FYP demo. Open the app full screen at 1920×1080, either at http://127.0.0.1:8770 or on the tailnet at https://<machine>.<tailnet>.ts.net/. The demo takes about 12 minutes; a two-minute version is at the end.

## Before you present

- **Server running:** check that `/api/status` loads.
- **Warm the video cache:** open the S51 case and the Cultus montage once beforehand, so the footage is already cut. First cuts take about 0.5 s per chunk.
- **Settings:** the speed rule should read 45 limit and fine above 50, with the vehicle at least 40 px tall and within 60 m.
- **Live mode:**
  - A live session starts in about 10 s (the warm-up screen shows each step).
  - The Cultus reaches C3-D1 3.5 min into the default 17:00 window. To show it sooner, set the start to 17:02.
  - Keep batch jobs off while presenting: they compete for the CPU. The ANPR batch is paused.
  - A running session can be joined from the start screen, from any device on the tailnet.
- **Screenshots as backup:** `docs/screenshots/` has a captioned image of every step below, in case the network or the machine fails.

## The story in one sentence

One replay of a real afternoon in Naval Anchorage (9 Oct 2026, 16:30 to 18:00). It shows how the system finds a vehicle across about 100 cameras with Re-ID, measures its speed from video, reads its plate on demand, and still leaves the final decision to a human.

Tabs 1–6 below are described in **Demo** mode; Live mode follows them.

## Tab 1: Map (about 2 min)

**What it does.** Shows the real society:
- satellite imagery, with everything outside the 13 surveyed blocks dimmed;
- west on top, as on the master plan;
- 97 cameras at their surveyed GPS positions, each with its field of view;
- the real road surfaces from OpenStreetMap: 14.2 km of double road and 5.0 km of other main roads;
- the replay car from our 9 Oct GPS drive.

**Click through**
1. Point out the block letters, the highlighted double roads, and the camera dots. White means the camera is linked to a recorder channel, grey means only the site's recorder is known, and hollow means no recorder.
2. Click a camera. The panel shows its channel (for example C3-D1), direction, type, footage, and when the GPS car passed it. Mention the "Watch on the video wall" button.
3. Click **S51 camera pass**. The car reached 53.5 km/h there, which is our ground-truth speed case.
4. Click **Top speed**. The car hit 65.2 km/h where no camera can see it, so this is a real coverage gap the system found.
5. Press play at 16× with **Follow car** on, and point to the speed strip at the bottom.

**Say:** "Nothing on this map is drawn by hand. Cameras come from our survey KML, roads from OpenStreetMap, and the car from our GPS logger."

## Tab 2: Video wall (about 2 min)

**What it does.** A 2×2 or 3×3 grid of real recordings, all driven by one replay clock. Boxes show the tracked vehicles. Footage is cut on demand from the original NVR files: HEVC and Hikvision MPEG-PS, which browsers can't play directly.

**Click through**
1. The demo wall opens on Main Gate, S51, S02 and S50. Compare the clock burned into each frame with the clock on each tile.
2. Scrub to 17:05:13. The grey Cultus passes S51 on the C4-D3 tile.
3. Click the Cultus box. Its evidence opens.
4. Show the presets **Main Gate S01** and **All five gates**.

**Say:** "We never converted 79 GB of video. The server cuts frame-accurate 20-second pieces as you watch."

## Tab 3: Violations (about 3 min, the core)

**What it does.** A review queue of speed candidates. Speed comes from our navspeed estimator, using each camera's own automatic calibration on every tracked vehicle. A case opens only when at least two well-fitted seconds are over 50 km/h, with the vehicle close enough to measure: box at least 40 px tall and within 60 m.

**Click through**
1. Show the queue, and the filter **Fine-grade calibration only**.
2. Open the pinned case **V-014 (S51)**. Point out:
   - the boxed car at 17:05:15;
   - the speed bars for each second;
   - the GPS line at 50–53 km/h.

   Video says 39–44 km/h because this camera's calibration is low-confidence, and the app says so instead of hiding it.
3. Toggle **Original** and step frame by frame with `,` and `.`.
4. Scroll to **Number plate**. ANPR found the plate but it's 59 px tall and blurred, so it reports *no reliable read* rather than guessing.
5. Show that **Issue e-Challan** is locked and lists the reason.

**Plates from another camera.** Speed cameras rarely see plates. Open a case: the Number plate panel lists the same car on other cameras.
- Each entry shows how likely it is the same car, the plate read confidence, and both together.
- Pick one with **Use this plate** and open its **Footage** to compare the two cars.
- Tick that the plate text matches its image, and, for another camera, that it is the same car. **Issue e-Challan** unlocks, and the e-Challan carries the car's photo and the plate photo.

**No helmet.** Choose **No helmet** under Offence: every motorcycle's rider was checked by the team's helmet model. Open a case:
- the rider photo shows the bare head boxed in red;
- tick **I checked the footage: the rider has no helmet**, then the same plate steps.

In Live mode, head boxes appear on the wall in green (helmet) or red (none).

**Say:** "Three gates protect a citizen. The speed must be measured on a trusted calibration, the plate must be confirmed by a person, and the person makes the final decision."

## Tab 4: Vehicle search (about 2 min)

**What it does.**
- **Track search:** finds one vehicle across all cameras with Re-ID (the Occurra model, 48,822 tracks indexed), ranked per camera.
- **Verified identities:** plays the 60 human-verified identities as montages.
- **Plate search:** finds vehicles by number plate.

**Click through**
1. Click **Search other cameras**, using the S51 Cultus by default. The best matches are the same grey Cultus on C3-D1 two minutes earlier, A3-CH4, and A4-CH8 at the main gate.
2. Open a result card to confirm it on the footage.
3. Click **Show its trail on the map**. The map draws where the car went: numbered sightings in time order, joined along the roads, with the distance, time and speed of every leg.
4. Click **Grey Suzuki Cultus**: 47 sightings on 47 cameras, played in time order, each with 1 s before and after.

Any vehicle has the same button in its evidence view: click a vehicle anywhere, then **Show its trail on the map**.

**Say:** "Re-ID uses the road graph, not just appearance. A match the car could not have driven to in the time is thrown out, and a match long after a normal drive scores lower. That lifts the right match to first place from 45 % to 70 % of the time. On the test car's route about 6 in 10 trail stops are right, so a high score is a lead, not proof: every stop opens on the original footage in one click."

## Tab 5: Statistics (about 1 min)

**What it does.** Shows:
- traffic history for a **Day**, a **Week** or a **Custom** range, by class, with **Export CSV**; periods with no recordings are hatched, not shown as zero;
- 124,229 vehicle tracks on 9 October;
- traffic per gate;
- every vehicle's spot speed, grouped by camera;
- footage coverage.

**Say:** "Counts are tracks per camera, so one car seen by three cameras counts three times. Counting unique vehicles needs Re-ID linking, which is the next step."

## Tab 6: Sources and settings (about 1 min)

**What it does.** Shows the state of the pipeline, the speed rule, and each camera's readiness:
- dense tracking: 59 of 59 recordings;
- speed estimates;
- browser video;
- ANPR.

**Say:** "Everything is honest about its evidence. Every camera shows whether its clock is aligned and whether its speed calibration is trusted."

## Tab 7: Telemetry (about 1 min)

**What it does.** Shows what each part costs right now, sampled every 2 s, with 10-minute lines:
- CPU, memory, GPU compute and video decoder for each component: detection and tracking, feed decoding, speed, plate reading, Re-ID, browser video and the server;
- both GPUs' load, decoder, memory, temperature and power;
- in Live mode, each model's work: calls, time per call or frame, rate, plates found, and the queue.

**Say:** "Plate reading was our most expensive part. Reading the largest crops first and stopping early cut it from 2.5 to 1.0 CPU core-seconds per vehicle with the same plates, and this screen shows it live."

## Live mode (about 4 min, the strongest demo)

**What it is.** The app has two modes, chosen on the start screen:
- **Demo** replays 9 October with the analysis already done (everything in Tabs 1–6).
- **Live** processes the cameras you pick as their frames arrive. Nothing is precomputed.

In Live mode every tab follows the live session:

| Tab | In Live mode |
|---|---|
| Map | Each live camera shows how many vehicles are in view now. Its ring turns red for 15 s after a speed alert, and a red badge counts its violations, going up as they happen. Any vehicle's trail can be drawn and keeps updating. The test car still moves on camera time. |
| Video wall | The live cameras, with boxes, speeds, each camera's delay and the Cultus countdown. Click a camera in the list to enlarge it. The side panel lists speed alerts and watchlist sightings. |
| Violations | Live cases appear as they happen, with crop and plate. Evidence and review work the same as in Demo. |
| Vehicle search | Recent vehicles, embedded with the Occurra Re-ID model as they leave the view. Pick one to find it on the other live cameras. Plate search and the watchlist use the live plate reads. |
| Statistics | Vehicles per minute by class, vehicles per camera, and live spot speeds, updated every 10 s. **Export session vehicles** downloads one row per vehicle. |
| Sources and settings | The live pipeline: frames analysed against frames arriving, GPU load, capacity, plate queue, Re-ID index size, and each camera's delay. |

**Pipeline.** Detection (YOLO26m) and tracking (TrackTrack) use the same models and settings as the batch pipeline.
- Speed is measured every second on calibrated cameras.
- When a vehicle leaves the view it is summarised and its crops are saved.
- Its plate is read on the gate and plate cameras, and for every speed alert.
- It is added to the Re-ID index.

The recordings stand in for camera streams and are released at the moment a real camera would deliver each frame.

**Click through**
1. Open the app. The start screen asks **Demo or Live**. Click **Set up live**.
2. Show the setup page:
   - the window (17:00, 30 min);
   - the camera presets, and the tags: **Best for plates** (main gate and "High ANPR" cameras), **Speed**, and the Cultus's time at each camera;
   - the models table: speed, plates (every vehicle, speed alerts only, or off) and Re-ID, per camera;
   - the load meter, "6 cameras × 5 frames/s = 30 of about 110".

   Click **Start live analysis**.
3. The **warm-up screen** appears. Point out:
   - the GPU panel, one cell per streaming multiprocessor of the RTX 5070 Ti, lighting up as the detector loads and each batch size is warmed up;
   - the video memory bar;
   - each camera's lane lighting up as its feed connects.

   After about 10 s it fades into the video wall in Live mode, and the side bar label reads "Live, 6 cameras" with the delay. Point out the boxes, speeds, delays and the Cultus countdown.
4. Switch to **Map**: the live counts, a red ring when an alert fires, and the violation badge counting up.
5. Switch to **Violations** when a case appears, and open it.
6. Switch to **Vehicle search** after the Cultus has passed C3-D1 and C3-D2. Pick it in Recent vehicles, and the other camera's sighting comes up first. Click **Show its trail on the map**.
7. Show **Statistics** and **Sources** filling in, then **Telemetry** for what each model costs.

**Load warning.** In setup, pick **Whole Cultus route** at 2×. The meter turns red and says how fast the delay will grow.

**Say:** "Every tab runs on the same pipeline whether the data is stored or live. Going to real cameras means replacing the file reader with an RTSP reader; nothing downstream changes. When we ask for more cameras than the PC can handle, it tells us how far behind it is instead of silently dropping frames."

## Likely questions

| Question | Answer |
|---|---|
| How accurate is the speed? | navspeed was scored against our GPS drive on 36 cameras: mean error 4.0 km/h once clocks are aligned, and 21 of 36 cameras were within 3 km/h. C3-D1 and C3-D2 were within 2.4 and 1.1 km/h. |
| Why don't video and GPS agree at S51? | C4-D3's calibration came from few vehicles and its scale was clamped. The app marks it low-confidence and refuses to fine on it. |
| How does Re-ID work? | A frozen SigLIP2-based embedding (512-d) for each track, compared by cosine similarity, then weighed by the road graph: a match faster than 100 km/h by road is dropped, and one long after a normal drive scores lower. That lifts the right match to first place from 45 % to 70 % (218 verified steps). 60 identities were verified by humans. |
| Is every model run on every camera? | No. Detection and tracking run on all of them; speed, plates and Re-ID are chosen per camera on the setup page. Plates are read for every vehicle only on the cameras that see plates well, and for speed alerts elsewhere. |
| Why didn't the plate read? | These are ordinary CCTV cameras: plates are 15–60 px tall, at an angle and blurred. The pipeline reads every frame and combines the reads, then refuses to answer when the reads disagree. |
| Can it run live? | Yes: Live mode runs detection, tracking, speed, alerts, plates and Re-ID on frames as they arrive, at real-time pace, and every tab follows it. One GPU keeps up with 16 cameras at 5 fps each (measured), about 22 in theory. Switching the input from files to RTSP streams is the remaining step. |
| Is it secure? | It runs locally and is reachable only on our private tailnet. Logins are a planned step. |

## Two-minute version

Start screen → Live with the six speed cameras (started beforehand) → wall with live speeds → a live case in Violations → find the Cultus across cameras in Vehicle search → switch to Demo for V-014 (GPS line, locked e-Challan).
