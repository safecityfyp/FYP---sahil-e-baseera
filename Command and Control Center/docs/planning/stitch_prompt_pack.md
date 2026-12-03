# Safe City Anchorage — Google Stitch UI Prompt Pack & DESIGN.md Contract

**Purpose:** Audited visual specification prompts for **Google Stitch** covering the master `DESIGN.md` token contract, all 6 Command & Control (C2) tabs, and the 2 shared evidence modules. Project codename *Sahil-e-Baseera* is reserved strictly for subtle footer or login/about copy—never in title bars or headings.

**Target Viewport & Mode:** Every prompt targets a **`1920×1080` control-room display (Google Stitch Web mode)** and specifies explicit **empty, loading, and error states** (`no results`, `original file missing`, `no clip at this time`).

**Workflow Note:** Treat Stitch as the **visual spec and `DESIGN.md` token contract** (colors, typography, spacing, hierarchy, evidence-level badges). Interactive `MapLibre GL JS v6 + deck.gl v9.4` layers, `requestVideoFrameCallback` canvas overlays, and the shared global replay clock are implemented in custom React/TypeScript code consuming Stitch's `DESIGN.md`.

**Locked Ground-Truth Numbers (Do Not Invent Alternatives):**

* **Society Graph (`graph.json`):** 37 active inside-society fixed-road sites · 40 edges · 76 mapped road channels (`S00 Rehmat Gate` excluded as outside society; kept only as an `Excluded: Outside Society` metadata tag for `A3-CH13/14`).

* **5 Inside-Society Gates (All With Footage):** `S01 Main Gate` (5 channels), `S14 Iqbal/Batli Gate`, `S35 Japan Road`, `S44 Bhatta Gate` (`B4-D8` active with 2 clips; `X1-D1` missing), `S47 Liaqat Gate`.

* **High-ANPR Coverage:** 7 High-ANPR channels across 5 sites (`S01, S02, S35, S42, S50`).

* **Default Re-ID Index (Excluding S00):** Frozen Occurra SigLIP2 NaFlex — **`48,822` car tracks with ≥2 crops** (`55,259` total minus `6,437` on excluded `A3-CH13/14`).

* **Reviewed Ground-Truth Groups:** **`26` groups · `10` on 3+ cameras**.

* **Replay Window (`2026-10-09`):** Raw coverage `13:33–20:38 PKT` (excluding B2's \~3 h offset); default dense window **`16:30–18:00 PKT`** (`107–132 clips / half-hour`).

* **Universal Speed Policy (P0):** **Limit `45 km/h` · fine above `50 km/h`** (per-road limits deferred to a P1 zone table).

* **Demo Scenarios (Data-Bound Counts):** `Grey Cultus · N cameras` *(render `15` in mock-ups; will grow to `~44–49` once 33 additional Capture Index screenshots are linked)* · `White Alto · 4 cameras` · `S51 Speeding Case (C4-D3 · Track 714 · GPS peak 53.5 km/h)` · `Main Blvd MR3-Q01 · 3 cameras`.

## Prompt 0 — Master Design System & `DESIGN.md` Token Contract

*(Run this first in Google Stitch Web mode at `1920×1080` to establish the global visual language and export `DESIGN.md`.)*

> Design a high-trust, dark-mode **Command & Control (C2) Web Application** named **Safe City Anchorage** (for Naval Anchorage Islamabad) for urban traffic surveillance, vehicle Re-ID, and human-verified traffic enforcement, targeting a **`1920×1080` control-room display (Web mode)**. Export a complete `DESIGN.md` token contract. Keep the project codename *"Sahil-e-Baseera"* out of all title bars and headings—show it only as subtle muted micro-text in the app footer or About modal.
>
> **Aesthetic, Contrast & Typography:**
>
> * Precision operational aesthetic: `#0B1120` canvas, `#111827` secondary panels, `#1E293B` elevated surfaces, `1px solid #334155` crisp hairlines, `#F8FAFC` primary text. **Strict WCAG contrast rule:** use `#94A3B8` for all muted/secondary text (≥4.5:1 contrast), and restrict `#64748B` strictly to **fills, diagonal hatches, and borders** (never text). No neon glow or gimmicky sci-fi chrome.
>
> * Typography: `Space Grotesk` or `Inter` for UI headings/body; `JetBrains Mono` / `IBM Plex Mono` (`tabular-nums`) for all ISO timestamps (`2026-10-09 17:05:17.400 PKT`), camera IDs, track IDs, cosine scores, speeds (`km/h`), and SHA-256 hashes.
>
> * Persistent App Shell (`1920×1080`):
>
>   * **Compact Left Navigation Rail (6 tabs):** `1. Tactical Map`, `2. Video Wall`, `3. Violation Desk`, `4. Re-ID Search`, `5. Analytics`, `6. Ingestion & Settings`.
>
>   * **Persistent Top Command Bar (56px):** Headline **`Safe City Anchorage`** + `REPLAY · 2026-10-09` pill, **Shared Global Replay Clock** (`2026-10-09 17:05:17 PKT` with explicit time-basis toggle/badge **`Raw NVR time`** / **`Corrected`**, Play/Pause, `0.5× / 1× / 2×`), **Demo Scenarios Dropdown** (`Cultus · 15 cams` \[data-bound `N`\], `White Alto · 4 cams`, `S51 Speed Case · C4-D3`, `MR3-Q01 · 3 cams`), and active index badge (`Occurra · 48,822 car tracks with ≥2 crops`).
>
> **Mandatory 4-Tier Evidence-Level Visual System (Define Exact Tokens in `DESIGN.md`):**
> Every map trail, bounding box, plate chip, clock badge, and verification card across all screens must strictly distinguish four evidence states:
>
> 1. **`VERIFIED` (Human-confirmed / GPS-calibrated):** Emerald `#10B981`, solid border/line, checkmark icon.
>
> 2. **`CANDIDATE` (Model-proposed / Unverified ANPR):** Amber `#F59E0B`, dashed `1.5px` border, warning dot, explicit `"Possible / Unverified"` label. Never fine-eligible.
>
> 3. **`INFERRED` (5 fps interpolated box / Estimated road traffic / Inferred path):** Sky `#38BDF8`, dotted/dashed stroke, explicit `"Interpolated"` or `"Estimated"` micro-badge.
>
> 4. **`NO DATA / CLOCK NOT VERIFIED / OFFLINE`:** Slate `#64748B` for fills, diagonal hatch (`///`), and borders paired with `#94A3B8` label text and a lock icon where P2P speed or fine approval is blocked. Always label unverified clocks **`"Clock not verified"`** (never `"Unverified clock"`, so it does not clash with amber `"Possible / Unverified"`).
>
> **Global State Components (Define in `DESIGN.md`):**
> Include reusable visual patterns for **Loading** (subtle dark skeleton shimmer), **Empty** (`no results` / `requires ANPR reads`), and **Error / Missing Media** (`no clip at this time`, `original file missing`) cards with crisp iconography and `#94A3B8` guidance copy.

## Prompt 1 — Tab 1: Society Tactical Map (`MapLibre GL JS v6 + deck.gl v9.4`)

> Using the `DESIGN.md` tokens, design **Tab 1: Society Tactical Map** for a **`1920×1080` control-room display (Web mode)** as a full-bleed dark tactical map workspace with clean floating overlays.
>
> **Main Canvas (`MapLibre GL JS v6 + deck.gl v9.4` area):**
>
> * Dark muted street map of **Naval Anchorage Islamabad** displaying the **37 active inside-society fixed-road sites**, **40 road edges**, and **5 inside-society gates** (`S01 Main Gate`, `S14 Iqbal/Batli Gate`, `S35 Japan Road`, `S44 Bhatta Gate`, `S47 Liaqat Gate`). Show `S00 Rehmat Gate` outside the perimeter dimmed with an `Excluded: Outside Society` tag.
>
> * **Camera Count Nodes:** Circular site markers showing current active track count; cameras with no footage at the current replay timestamp display a **diagonal hatch (`///`)** `#64748B` fill with `#94A3B8` text.
>
> * **Verified Vehicle Trails (`TripsLayer`):** Render crisp, solid emerald lines (`#10B981`, no glow) strictly for human-verified identities (data-bound label: `Grey Cultus · 15 cameras`), with dashed sky-blue segments (`#38BDF8`) where path segments are inferred between cameras.
>
> * **Estimated Traffic & Heatmap Overlays:** Show an optional road-edge color gradient (labeled `"Traffic · Estimated from end-camera track counts"`) and a smooth `HeatmapLayer` gradient for confirmed/flagged violation hotspots.
>
> **Floating Left Layer Panel (260px, collapsible):**
>
> * Toggle switches with mini legends: `Camera Track Counts`, `Verified Trails (26 groups · 10 on 3+ cams)`, `Traffic Congestion (Estimated)`, `Violation Heatmap`, `High-ANPR Sites (5 sites · 7 cams: S01, S02, S35, S42, S50)`, and `Camera Health / Coverage`.
>
> **Floating Right Inspector Drawer (340px, opens on site or vehicle click):**
>
> * Shows selected site (`S51 Main Blvd — Jamay Masjid [C4-D3]`), active track count vs. camera baseline, clock status badge (`Clock Verified` emerald / `Clock not verified` slate), and recent vehicle cards (e.g., `Track 714 · 2026-10-09 17:05:15 PKT (NVR time)`) with `Open Evidence Player` and `Trace in Re-ID` buttons.
>
> **Bottom Data-Driven Time Scrubber Bar (Full Width):**
>
> * Spans `13:33–20:38 PKT` (excluding B2's clock offset) with a highlighted default dense window **`16:30–18:00 PKT`** and an explicit time-basis badge (`Raw NVR time` / `Corrected`).
>
> * Directly beneath the scrubber track, render a thin **Clip Coverage Density Strip** (spark-bar histogram showing `107–132 clips / half-hour` in the dense window vs. sparse edges) so operators always see where footage actually exists.
>
> **Empty, Loading & Error States:**
> Show subtle inset state patterns for: tile/layer loading skeleton, `"No results"` when filters exclude all vehicles, and `"No clip at this time"` inside the right inspector when a hatched camera is clicked outside its covered clips.

## Prompt 2 — Tab 2: Synced Multi-Camera Video Wall

> Using `DESIGN.md`, design **Tab 2: Synced Multi-Camera Video Wall** for a **`1920×1080` control-room display (Web mode)** displaying synchronized 720p H.264 proxy playback locked to the global replay clock (`Raw NVR time` / `Corrected`).
>
> **Top Toolbar:**
>
> * Quick layout preset buttons: `1×1`, `2×2` *(active P0 default)*, `3×3`, `1+5`, plus a muted `Edit Layout (P1)` toggle button.
>
> * Global overlay toggles: `Bounding Boxes`, `Track IDs`, `Speed (km/h)` *(rendered only on calibrated cameras; uncalibrated cameras display an `"Uncalibrated"` badge)*. Include an indicator chip reading `Boxes: 5 fps Interpolated`.
>
> **2×2 Synchronized Video Grid:**
>
> * Four 16:9 dark video tiles: `S01 Main Gate [A4-CH2]`, `S02 New Circular [A2-D6 · High ANPR]`, `S50 Anchorage Mall [A2-D8 · High ANPR]`, and `S51 Jamay Masjid [C4-D3]`.
>
> * Each tile header displays: Site + NVR channel, ISO timestamp with time basis (`2026-10-09 17:05:15 PKT · NVR time`), `Clock Verified` (emerald) or `Clock not verified` (slate `#64748B` border/hatch, `#94A3B8` text), and `Calibrated` vs. `Uncalibrated` badge.
>
> * Inside each video frame, show crisp canvas bounding boxes (`Interpolated` dotted sky-blue style on normal frames), Track ID tag, and a subtle hover action bar on any clicked vehicle: `Trace on Map`, `Open Evidence Player`, `Launch Montage`.
>
> **Empty, Loading & Error Tile States:**
> Show concrete tile examples for: (1) **Loading** (buffered spinner + dark skeleton header), (2) **No Footage at Timestamp** (clean `#64748B` diagonal hatched placeholder with `#94A3B8` text `"No clip at 2026-10-09 17:12:04 PKT (NVR time)"`), and (3) **Error** (`"Original file missing"` amber/red alert banner with retry/inspect link).

## Prompt 3 — Tab 3: Violation Verification & e-Challan Desk

> Using `DESIGN.md`, design **Tab 3: Violation Verification & e-Challan Desk** for a **`1920×1080` control-room display (Web mode)**, built around human-in-the-loop accountability, real GPS-validated ground truth, and Re-ID backtracking.
>
> **3-Column Split Layout:**
>
> * **Left Column (300px) — Pending Queue:** Filter pills (`All`, `Spot Speed`, `P2P Speed`, `No-ANPR Visual Cases`). Highlight the active real case: **`CASE #V-014 · S51 Jamay Masjid [C4-D3] · Track 714 · 2026-10-09 17:05:15 PKT (NVR time)`** with sub-label **`Limit 45 · fine above 50 km/h`**.
>
> * **Center Column (Fluid) — Evidence & Re-ID Backtrack Workspace:**
>
>   * Top embedded **Evidence Player** preview showing the `C4-D3` front-view violation frame (`D03_20261009164552`, `17:05:12–17:05:17 NVR time`; GPS pass `17:05:17 GPS time`, `50.5–53.5 km/h` within `45 m` either side of camera during `17:05:14–17:05:19 GPS time`).
>
>   * **Dual Speed Readout Chip (Never Conflate Video vs. GPS):** Display **`Video estimate: <value> km/h · GPS ground truth: 53.5 km/h peak`** *(note GPS trace `40→54→30 km/h` over `24 s`, above `50 km/h` for `~6 s` (`17:05:14–17:05:19 GPS time`))* plus `Expand Full Evidence Player` button.
>
>   * **Plate Verification Box:** Front-view plate crop read directly from `C4-D3` (plus optional cross-camera confirmation from `S02` / `S50`) + editable plate text field + clear status pill (`Possible Plate` amber vs. `Verified Plate` emerald vs. `No ANPR Pass — Visual Case Only` slate).
>
>   * **Re-ID Backtrack / Forward-Track Strip (Re-ID Showcase):** Horizontal chronological cards linking `Track 714` across neighboring cameras (e.g., backtracking toward `S02`). Model-proposed links display an amber **`CANDIDATE — Possible / Unverified`** badge until the operator clicks `Confirm Same Vehicle`.
>
> * **Right Column (360px) — 3-Gate Approval, Outcomes & Audit Log:**
>
>   * **Universal Policy Header:** `Limit 45 km/h · Fine above 50 km/h` *(per-road zones in P1)*.
>
>   * **Mandatory 3-Gate Approval Checklist (Blocks `Approve & Issue e-Challan` until all 3 are green):**
>
>     1. `Re-ID Links Human-Verified` (emerald/amber)
>
>     2. `License Plate Verified` (emerald/amber/no-data)
>
>     3. `Spot-Speed Calibration Verified` *(for spot speed)* **OR** `Clock Verified` *(for P2P speed)*
>
>   * **Four Action Outcomes:**
>
>     * Primary Emerald: **`Approve & Issue e-Challan`** (disabled with clear lock tooltip if any gate is unverified; opens printable **Safe City Anchorage e-Challan** preview).
>
>     * Secondary Sky/Amber: **`Over limit, within tolerance — warning, no fine`** (for confirmed `45–50 km/h` passes).
>
>     * Secondary Amber: **`Save Visual Case / Flag Watchlist`** (for violators with no verified plate).
>
>     * Ghost Red: **`Reject (False Positive)`** with reason dropdown.
>
>   * **Immutable Audit Log Card (bottom right):** Monospace log showing `Reviewer`, ISO `Timestamp` (`2026-10-09 17:05:17.400 PKT`), `Time Basis` (`NVR time` / `GPS time`), `Model ID & Version (occurra_siglip2_naflex_v1)`, `Threshold (Development threshold · uncalibrated)`, and `Source File SHA-256`.
>
> **Empty, Loading & Error States:**
> Include clean states for: empty queue (`"No results — no pending cases match filters"`), loading evidence skeleton, and error banner (`"Original file missing — snapshot and e-Challan issuance blocked"`).

## Prompt 4 — Tab 4: Re-ID Search, Montage & Watchlist

> Using `DESIGN.md`, design **Tab 4: Vehicle Re-ID Search & Watchlist** for a **`1920×1080` control-room display (Web mode)**.
>
> **Top Search & Filter Bar:**
>
> * Dual query input: drag-and-drop **Vehicle Crop Upload** (showing selected query thumbnail) OR **License Plate Text Search** explicitly badged **`Requires ANPR reads`** *(disabled/empty state until teammate ANPR index is connected)*.
>
> * Filter controls:
>
>   * **Model Selector:** `Occurra SigLIP2 · 48,822 car tracks with ≥2 crops (12 NVRs, excl. S00)` active default; `CLIP-ReID · A1–A4 only [P1]` & `Cat B [Training]` shown as secondary options.
>
>   * **Time Window:** `±15 min` / `Dense 16:30–18:00 PKT` / `Full Day`.
>
>   * **Soft Road-Graph Prior** toggle (never hard-prunes high-speed vehicles).
>
>   * **Score Cutoff Slider:** Labeled **`Development threshold · uncalibrated`** *(no invented `0.75` default; subtle info tooltip noting protocol-specific cutoffs exist only for raw 1-crop / masked benchmarks)*.
>
> **Main Results Split (65% Left / 35% Right):**
>
> * **Left — Per-Camera Ranked Results:** Grouped by destination camera (`A3-CH7 · #1 / 75`, `A3-CH3 · #1 / 251`, `A1-CH1 · #1 / 230`), showing Top-3 cards per camera with thumbnail, cosine score (`0.933`), ISO timestamp with time basis (`2026-10-09 17:05:15 PKT · NVR time`), `Verified Same` / `Possible / Unverified` badge, and quick `Mark Same / Diff` buttons.
>
> * **Right — Route Preview & Montage Launch:** Compact dark mini-map showing linked cameras (data-bound count: `Cultus · 15 cameras`), chronological sighting list, primary **`Open Tracklet Montage`** button, and a collapsible **`Active Watchlist (P1)`** drawer at the bottom.
>
> **Empty, Loading & Error States:**
> Show explicit panels for: (1) **Plate Search Empty State** (`"Requires ANPR reads — no plate index loaded yet"`), (2) **Search Loading** (skeleton result cards), (3) **No Results** (`"No matching tracks above current development threshold"`), and (4) **Error** (`"Index or source clip unavailable"`).

## Prompt 5 — Tab 5: Society Analytics & Model Benchmarks

> Using `DESIGN.md`, design **Tab 5: Society Analytics & Model Benchmarks** for a **`1920×1080` control-room display (Web mode)**, keeping the P0 core clean and statistically honest (3 operational charts + 1 GPS speed validation card + 1 academic model benchmark card).
>
> **Top KPI Row (4 Compact Metric Blocks):**
>
> * `Indexed Car Tracks (≥2 crops, excl. S00): 48,822` · `Active Fixed-Road Sites: 37 / 5 Gates` · `Dense Footage Window: 16:30–18:00 PKT` · `Reviewed Ground-Truth Groups: 26 (10 on 3+ cams)`.
>
> **3 Operational Charts (P0 Core):**
>
> 1. **Normalized Traffic Volume Over Time:** Multi-line chart spanning the data-driven window (default **`16:30–18:00 PKT`**, with `B2` clock-corrected or excluded so its raw `20:00–21:00` timestamps never create a fake evening spike), **normalized by the number of cameras with footage in each time bin**, split by Car / Motorcycle / Bus / Truck (counting tracks, not raw crops).
>
> 2. **5-Gate Traffic Load (Coverage-Normalized):** Horizontal bar chart across all 5 inside-society gates (`S01 Main Gate`, `S14 Iqbal/Batli Gate`, `S35 Japan Road`, `S44 Bhatta Gate [B4-D8]`, `S47 Liaqat Gate`) displaying **vehicles per covered hour, counted once per gate (not per channel)**, with explicit **footage coverage** shown beside each bar (e.g., noting `S01` has 5 channels, `S44` uses `B4-D8` with 2 clips while `X1-D1` is missing, and `S00` is excluded outside society).
>
> 3. **Violation Hotspots:** Ranked bar chart of top sites by **confirmed / flagged violation events** (kept strictly separate from the test car's GPS drive).
>
> **Separate Card — Speed Validation (GPS Ground Truth):**
>
> * Dedicated compact card comparing **Video Speed Estimate** vs. **GPS Ground Truth** for the 9 Oct Cultus reference drive crossings (`S51 [C4-D3]: Uncalibrated · pending / GPS 53.5 km/h peak`, `S07 49.3`, `S04 46.3`, `S26 46.2`, `S02 41.8`, `S25 41.2 km/h`), with module summary strip: **`36 of 50 Cultus cameras scored · per-second MAE 7.8 km/h (sheet clock offsets) to 4.0 km/h (best per-camera clock shift, optimistic)`**, clearly labeled **`Reference Test Drive — Ground-Truth Validation (Not Violations)`**.
>
> **Academic Model Evaluation Card (Explicit Denominators & Global + Per-Camera Splits):**
>
> * Compact table displaying measured accuracy—never just latency:
>
>   * **`Occurra SigLIP2 NaFlex`:**
>
>     * Known destination camera (`A1–A4 + C2–C3`, `±15 min`): **`15/29` Rank-1 · `27/29` Top-5**
>
>     * Global (`A1–A4 + C2–C3`, `±15 min`): **`4/10` Rank-1 · `5/10` Top-5** · All-NVR (12-NVR) Top-10: **`6/26` unrestricted · `10/26` within `±15 min`**
>
>     * Masked Shared Gallery: **`7/7` Rank-1** · Cultus Known Cameras: **`8/12` Rank-1 / `12/12` Top-5** · Hard Gallery: **`5/6` Rank-1** (`1` wrong accept, `1/6` no-match accept)
>
>   * **`CLIP-ReID ViT-B/16`:**
>
>     * Full-NVR: **`Not run`**
>
>     * Masked Shared Gallery: **`5/7` Rank-1** · Cultus Known Cameras: **`7/12` Rank-1 / `10/12` Top-5** · Hard Gallery: **`6/6` Rank-1** (`0` wrong accepts, `0/6` no-match accepts)
>
> **Empty, Loading & Error States:**
> Include chart skeleton loaders, an empty state for Violation Hotspots (`"No confirmed violations in selected window"`), and a subtle error state if a Parquet aggregation file is missing.

## Prompt 6 — Tab 6: Ingestion, Clock & Calibration Status, and Settings

> Using `DESIGN.md`, design **Tab 6: Ingestion, Clock & Calibration, and Settings** for a **`1920×1080` control-room display (Web mode)** in a clean 2-column operational configuration layout.
>
> **Left Column — Sources, Clocks & Calibration Table:**
>
> * **Media & Proxy Configuration:** Local `.mp4` / 720p H.264 proxy folder paths (preserving original VFR frame timestamps) and a disabled/badged `go2rtc / MediaMTX WebRTC (FYP-2)` section.
>
> * **Per-Camera Status Table:** Columns for `Camera`, `Site` (using exact `graph.json` names, e.g., `S35 Japan Road`, `S51 Jamay Masjid`), `Footage Status` (`Indexed` / `No Data` / `Excluded: Outside Society` / `Excluded PTZ`), `Clock Basis` (`Filename→Overlay OCR` + `Overlay→True GPS Datum` + **`Clock Verified`** emerald or **`Clock not verified`** slate `#64748B` hatch / `#94A3B8` text), and `Spot-Speed Calibration` (`Calibrated` / `Uncalibrated`). Highlight `B2-CH2` (`−10,800.56 s` offset) and `Clock not verified` rows where P2P speed is automatically locked.
>
> **Right Column — Live System & Map Settings:**
>
> * **Map & Heatmap Controls:** Heatmap radius slider, intensity slider, opacity slider, and selectable color ramp swatches (`Thermal`, `Plasma`, `Viridis`, `Navy-Amber-Crimson`).
>
> * **Estimated Traffic Layer Thresholds:** Baseline multiplier cutoffs for Green / Amber / Red edges.
>
> * **Enforcement & Model Thresholds:**
>
>   * **Universal Speed Policy (P0):** **`Limit 45 km/h · Fine above 50 km/h`** (two numeric inputs + badge `45–50 km/h: Warning, no fine`). Show a collapsed/muted **`Per-Road Zone Limits (P1)`** table below (Main Boulevard vs. side roads).
>
>   * **Re-ID Matching Cutoff:** Labeled **`Development threshold · uncalibrated`** for the two-crop all-NVR index, with a small reference footnote citing documented protocol-specific cutoffs (`Raw 1-crop: Occurra 0.6210, CLIP-ReID 0.6958 · Masked: Occurra 0.8849`).
>
>   * **ANPR Confidence:** Badged `Requires ANPR module`.
>
> **Empty, Loading & Error States:**
> Show states for table loading skeleton, `"No cameras match filter"`, and `"Original file missing"` path-validation error badge beside broken media folders.

## Prompt 7 — Shared Module A: In-App Evidence Player (Modal / Slide-Over)

> Using `DESIGN.md`, design the **Shared In-App Evidence Player** for a **`1920×1080` control-room display (Web mode)** that opens from Tabs 1, 3, or 4.
>
> **Layout:**
>
> * Large 16:9 video viewport with crisp overlay controls in the top bar: `Annotated / Raw` segmented toggle, frame-rate provenance pill (`5 fps Interpolated` vs. `Native FPS Violation Clip`), exact ISO timestamp with explicit time basis (**`2026-10-09 17:05:15.400 PKT · NVR time`** + paired **`17:05:17 PKT · GPS time`** when available), and calibration badge (`Calibrated` vs. `Uncalibrated`).
>
> * **Dual Speed Readout Badge (Never Imply Video Measured GPS):** Display **`Video estimate: <value> km/h · GPS ground truth: 53.5 km/h peak`** on validated reference clips, or `Uncalibrated` on uncalibrated cameras—never display `"53.5 km/h · Native FPS"`.
>
> * **Transport & Frame Controls:** Play/Pause, **Frame-Step Backward (`←`) / Forward (`→`)**, playback speed (`0.25×`, `0.5×`, `1×`), **`Capture Original-File Snapshot`** button (explicit tooltip: `"Extracts full-res frame from source MP4, not 720p proxy"`), and muted `Measure Tool (P1)` button.
>
> * **Bottom Telemetry Strip:** Mini **Speed Trace Sparkline** synchronized to the playhead (distinguishing video estimate vs. GPS ground-truth curve) + **Per-Segment Human Verdict Bar** (`Verified Same` emerald, `Different` red, `Uncertain` amber, plus quick reviewer note input).
>
> **Empty, Loading & Error States:**
> Show clean overlay states for: video buffering/loading, `"No clip at this time"` (slate `#64748B` hatch with `#94A3B8` text), and `"Original file missing"` (disables `Capture Original-File Snapshot` with a clear error message).

## Prompt 8 — Shared Module B: Query-Conditioned Multi-Camera Tracklet Montage

> Using `DESIGN.md`, design the **Multi-Camera Tracklet Montage** view for a **`1920×1080` control-room display (Web mode)** (triggered from any car click or Re-ID query).
>
> **Layout:**
>
> * **Header:** Data-bound subject title (`Grey Suzuki Cultus · 15 Verified Sightings · 15 Cameras` — rendered from live `N`), mode badge (`Instant Parquet Playlist [P0]`), and secondary button `Export Rendered MP4 (Background Job · P1)`.
>
> * **Main Stage:** Chronological video player showing each sighting with `1 s` lead/trail margins: **crisp emerald bounding box on target vehicle** (no glow), faint low-opacity `#64748B` boxes on surrounding distractors, and a clean top-left monospace HUD (`Camera · ISO Timestamp + Time Basis · Track ID · Cosine Score`).
>
> * **Inter-Camera Transition Card (Displayed Between Clips & in Timeline Below):** Sleek dark card showing `From Camera → To Camera`, **`Δt` (elapsed seconds)**, **Conservative Datum Distance (m)**, **Implied Average Speed (km/h)**, and an explicit **`Clock Verified`** (emerald) or **`Clock not verified — Speed Estimate Only`** (slate `#64748B` hatch/border, `#94A3B8` text) pill.
>
> * **Bottom Chronological Filmstrip:** Clickable segment thumbnails alternating with mini transition pills so the operator can jump straight to any camera sighting in the vehicle's journey.
>
> **Empty, Loading & Error States:**
> Include states for: playlist loading skeleton, `"No results — no verified or candidate sightings to assemble"`, and per-segment `"No clip at this time"` / `"Original file missing"` fallback card in the filmstrip so one missing file never breaks playback of the remaining segments.