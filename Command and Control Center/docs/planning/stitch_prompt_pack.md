# SafeCity ("Sahil-e-Baseera") — Google Stitch UI Prompt Pack & DESIGN.md Contract

**Purpose:** Ready-to-audit visual specification prompts for **Google Stitch** covering the master `DESIGN.md` token contract, all 6 Command & Control (C2) tabs, and the 2 shared evidence modules.  
**Workflow Note:** Treat Stitch as the **visual spec and `DESIGN.md` token contract** (colors, typography, spacing, hierarchy, evidence-level badges). Interactive `MapLibre GL JS v6 + deck.gl v9.4` layers, `requestVideoFrameCallback` canvas overlays, and the shared global replay clock are implemented in custom React/TypeScript code consuming Stitch's `DESIGN.md`.

**Locked Ground-Truth Numbers (Do Not Invent Alternatives):**
- **Society Graph:** 37 active inside-society fixed-road sites · 40 edges · 76 mapped road channels (`S00 Rehmat Gate` excluded as outside society; kept only as an `Excluded: Outside Society` metadata tag for `A3-CH13/14`).
- **5 Inside-Society Gates (All With Footage):** `S01 Main Gate`, `S14 Iqbal/Batli Gate`, `S35 Japan Gate`, `S44 Bhatta Gate` (`B4-D8` active; `X1-D1` missing), `S47 Liaqat Gate`.
- **High-ANPR Coverage:** 7 High-ANPR channels across 5 sites (`S01, S02, S35, S42, S50`).
- **Default Re-ID Index:** Frozen Occurra SigLIP2 NaFlex (`55,259` tracks across all 12 NVRs).
- **Replay Window (9 Oct 2026):** Raw coverage `13:33–20:38 PKT` (excluding B2's ~3 h offset); default dense window **`16:30–18:00 PKT`** (`107–132 clips / half-hour`).
- **Demo Scenarios:** `Grey Cultus (15 sightings · 15 cameras)` · `White Alto (4 sightings · 4 cameras)` · `GPS Speed Case: S51 (53.5 km/h)` · `Main Blvd MR3-Q01 (3 cameras)`.

---

## Prompt 0 — Master Design System & `DESIGN.md` Token Contract
*(Run this first in Google Stitch to establish the global visual language and export `DESIGN.md`.)*

> Design a high-trust, dark-mode **SafeCity Command & Control (C2) Web Application** named **Sahil-e-Baseera — Naval Anchorage Islamabad** for urban traffic surveillance, vehicle Re-ID, and human-verified traffic enforcement. Export a complete `DESIGN.md` token contract.
>
> **Aesthetic & Layout Shell:**
> - Precision operational aesthetic (clean dark slate `#0B1120` canvas, `#111827` secondary panels, `#1E293B` elevated surfaces, `1px solid #334155` crisp hairlines, `#F8FAFC` primary text, `#94A3B8` muted labels). No neon cyberpunk glow or gimmicky sci-fi chrome.
> - Typography: `Space Grotesk` or `Inter` for UI headings/body; `JetBrains Mono` / `IBM Plex Mono` (`tabular-nums`) for all timestamps, camera IDs, track IDs, cosine scores, speeds (km/h), and SHA-256 hashes.
> - Persistent App Shell:
>   - **Compact Left Navigation Rail (6 tabs):** `1. Tactical Map`, `2. Video Wall`, `3. Violation Desk`, `4. Re-ID Search`, `5. Analytics`, `6. Ingestion & Settings`.
>   - **Persistent Top Command Bar (56px):** App title + `REPLAY MODE (09 Oct 2026)` pill, **Shared Global Replay Clock** (`17:12:04 PKT` with Play/Pause, `0.5×/1×/2×` speed), **Demo Scenarios Dropdown** (`Cultus · 15 cams`, `White Alto · 4 cams`, `S51 Speeding · 53.5 km/h`, `MR3-Q01 · 3 cams`), and active model badge (`Occurra · 55,259 tracks`).
>
> **Mandatory 4-Tier Evidence-Level Visual System (Define Exact Tokens in `DESIGN.md`):**
> Every map trail, bounding box, plate chip, clock badge, and verification card across all screens must strictly distinguish four evidence states:
> 1. **`VERIFIED` (Human-confirmed / GPS-calibrated):** Emerald `#10B981`, solid border/line, checkmark icon. Eligible for fine approval only when Link + Plate + Clock/Calibration are all Verified.
> 2. **`CANDIDATE` (Model-proposed / Unverified ANPR):** Amber `#F59E0B`, dashed `1.5px` border, warning dot, explicit `"Possible / Unverified"` label. Never fine-eligible.
> 3. **`INFERRED` (5 fps interpolated box / Estimated road traffic / Inferred path):** Sky `#38BDF8`, dotted/dashed stroke, explicit `"Interpolated"` or `"Estimated"` micro-badge.
> 4. **`NO DATA / UNVERIFIED CLOCK / OFFLINE`:** Slate `#64748B`, diagonal hatch fill (`///`), lock icon where P2P speed or fine approval is blocked.

---

## Prompt 1 — Tab 1: Society Tactical Map (`MapLibre GL JS v6 + deck.gl v9.4`)

> Using the `DESIGN.md` tokens, design **Tab 1: Society Tactical Map** as a full-bleed dark tactical map workspace with clean floating overlays.
>
> **Main Canvas (MapLibre GL JS v6 + deck.gl v9.4 area):**
> - Dark muted street map of **Naval Anchorage Islamabad** displaying the **37 active inside-society fixed-road sites**, **40 road edges**, and **5 inside-society gates** (`S01 Main`, `S14 Iqbal/Batli`, `S35 Japan`, `S44 Bhatta`, `S47 Liaqat`). Show `S00 Rehmat Gate` outside the perimeter dimmed with an `Excluded: Outside Society` tag.
> - **Camera Count Nodes:** Circular site markers showing current active track count; cameras with no footage at the current replay timestamp display a **diagonal hatch (`///`)** no-data style.
> - **Verified Vehicle Trails (`TripsLayer`):** Render glowing solid emerald trails (`#10B981`) strictly for human-verified identities (e.g., `Grey Cultus · 15/15 cams`), with dashed sky-blue segments (`#38BDF8`) where path segments are inferred between cameras.
> - **Estimated Traffic & Heatmap Overlays:** Show an optional road-edge color gradient (labeled `"Traffic · Estimated from end-camera track counts"`) and a smooth `HeatmapLayer` gradient for violation hotspots.
>
> **Floating Left Layer Panel (260px, collapsible):**
> - Toggle switches with mini legends: `Camera Track Counts`, `Verified Trails (26 groups · 8 on 3+ cams)`, `Traffic Congestion (Estimated)`, `Violation Heatmap`, `High-ANPR Sites (5 sites · 7 cams: S01, S02, S35, S42, S50)`, and `Camera Health / Coverage`.
>
> **Floating Right Inspector Drawer (340px, opens on site or vehicle click):**
> - Shows selected site (`S51 Main Blvd — Jamay Masjid [C4-D3]`), live track count vs. camera baseline, clock status badge (`Verified` / `Unverified`), and recent vehicle cards with `Open Evidence Player` and `Trace in Re-ID` buttons.
>
> **Bottom Data-Driven Time Scrubber Bar (Full Width):**
> - Spans `13:33–20:38 PKT` (excluding B2) with a highlighted default dense window **`16:30–18:00 PKT`**.
> - Directly beneath the scrubber track, render a thin **Clip Coverage Density Strip** (spark-bar histogram showing `107–132 clips / half-hour` in the dense window vs. sparse edges) so operators always see where footage actually exists.

---

## Prompt 2 — Tab 2: Synced Multi-Camera Video Wall

> Using `DESIGN.md`, design **Tab 2: Synced Multi-Camera Video Wall** for synchronized 720p H.264 proxy playback synced to the global replay clock.
>
> **Top Toolbar:**
> - Quick layout preset buttons: `1×1`, `2×2` *(active P0 default)*, `3×3`, `1+5`, plus a muted `Edit Layout (P1)` toggle button.
> - Global overlay toggles: `Bounding Boxes`, `Track IDs`, `Speed (km/h)`, `Helmet Status`, and an indicator chip reading `Boxes: 5 fps Interpolated`.
>
> **2×2 Synchronized Video Grid:**
> - Four 16:9 dark video tiles (e.g., `S01 Main Gate [A4-CH2]`, `S02 New Circular [A2-D6 · High ANPR]`, `S50 Anchorage Mall [A2-D8 · High ANPR]`, `S51 Jamay Masjid [C4-D3]`).
> - Each tile header displays: Site + NVR channel, `Clock: Verified` (emerald) or `Clock: Unverified` (slate hatch), and `Calibrated` badge for spot-speed cameras.
> - Inside each video frame, show crisp canvas bounding boxes (`Interpolated` dotted style on normal frames), Track ID tag, and a subtle hover action bar on any clicked vehicle: `Trace on Map`, `Open Evidence Player`, `Launch Montage`.
> - Show one secondary tile state example for an **Offline / No Footage at Timestamp** camera (clean diagonal hatched placeholder with `"No clip at 17:12:04 PKT"`).

---

## Prompt 3 — Tab 3: Violation Verification & e-Challan Desk

> Using `DESIGN.md`, design **Tab 3: Violation Verification & e-Challan Desk**, built around human-in-the-loop accountability and Re-ID backtracking.
>
> **3-Column Split Layout:**
> - **Left Column (300px) — Pending Queue:** Filter pills (`All`, `Spot Speed`, `P2P Speed`, `No Helmet`, `No-ANPR Visual Cases`). Highlight one active real GPS-validated speeding case: **`CASE #V-014 · S51 Jamay Masjid · 53.5 km/h (Limit 40 km/h) · 17:05:15 PKT`**.
> - **Center Column (Fluid) — Evidence & Re-ID Backtrack Workspace:**
>   - Top embedded **Evidence Player** preview showing the violation frame, speed badge (`53.5 km/h · Native FPS`), and `Expand Full Evidence Player` button.
>   - Below it, the **Re-ID Backtrack / Forward-Track Strip**: horizontal chronological cards linking the violator across neighboring cameras toward a High-ANPR site (`S02` / `S50`). Model-proposed links clearly display an amber **`CANDIDATE — Possible Plate (Unverified)`** badge until the operator clicks `Confirm Same Vehicle`.
>   - **Plate Verification Box:** Zoomed ANPR crop + editable plate text field + clear status pill (`Possible Plate` vs. `Verified Plate` vs. `No ANPR Pass — Visual Case Only`).
> - **Right Column (340px) — 3-Gate Approval & Audit Log:**
>   - **Mandatory Approval Checklist (Blocks `Approve & Issue e-Challan` until all 3 are green):**
>     1. `Re-ID Links Human-Verified` (emerald/amber)
>     2. `License Plate Verified` (emerald/amber/no-data)
>     3. `Spot-Speed Calibration Verified` *(or `Clock Verified` for P2P speed)*
>   - **Three Action Buttons:**
>     - Primary Emerald: `Approve & Issue e-Challan` (disabled with clear lock tooltip if any gate is unverified; opens printable Naval Anchorage e-Challan preview).
>     - Secondary Amber: `Save Visual Case / Flag Watchlist` (for violators who never passed an ANPR camera).
>     - Ghost Red: `Reject (False Positive)` with reason dropdown.
>   - **Immutable Audit Log Card (bottom right):** Monospace log showing `Reviewer`, `Timestamp`, `Model ID & Version (occurra_siglip2_naflex_v1)`, `Threshold (0.75)`, and `Source File SHA-256`.

---

## Prompt 4 — Tab 4: Re-ID Search, Montage & Watchlist

> Using `DESIGN.md`, design **Tab 4: Vehicle Re-ID Search & Watchlist**.
>
> **Top Search & Filter Bar:**
> - Dual query input: drag-and-drop **Vehicle Crop Upload** (showing selected query thumbnail) OR **License Plate Text Search** (`e.g., LEA-4821`).
> - Filter controls: **Model Selector** (`Occurra SigLIP2 · 55,259 tracks · 12 NVRs` active default; `CLIP-ReID · A1–A4 only [P1]` & `Cat B [Training]` shown as secondary options), **Time Window** (`±15 min` / `Dense 16:30–18:00` / `Full Day`), **Soft Road-Graph Prior** toggle, and **Min Cosine** slider (`0.75`).
>
> **Main Results Split (65% Left / 35% Right):**
> - **Left — Per-Camera Ranked Results:** Grouped by destination camera (`A3-CH7 · #1 / 75`, `A3-CH3 · #1 / 251`, `A1-CH1 · #1 / 230`), showing Top-3 cards per camera with thumbnail, cosine score (`0.933`), timestamp, `Verified Same` / `Candidate` badge, and quick `Mark Same / Diff` buttons.
> - **Right — Route Preview & Montage Launch:** Compact dark mini-map showing linked cameras, chronological sighting list, primary **`Open Tracklet Montage`** button, and a collapsible **`Active Watchlist (P1)`** drawer at the bottom.

---

## Prompt 5 — Tab 5: Society Analytics & Model Benchmarks

> Using `DESIGN.md`, design **Tab 5: Society Analytics & Model Benchmarks** keeping the P0 core clean and scannable (3 primary operational charts + 1 honest academic benchmark card).
>
> **Top KPI Row (4 Compact Metric Blocks):**
> - `Indexed Car Tracks: 55,259 (12 NVRs)` · `Active Fixed-Road Sites: 37 / 5 Gates` · `Dense Footage Window: 16:30–18:00 PKT` · `Reviewed Ground-Truth Groups: 26 (8 on 3+ cams)`.
>
> **3 Operational Charts (P0 Core):**
> 1. **Traffic Volume Over Time:** Multi-line chart comparing Main Boulevard Spine vs. Perimeter Ring across `16:00–18:00`, split by Car / Motorcycle / Bus / Truck (counting tracks, not raw crops).
> 2. **5-Gate Traffic Load:** Horizontal bar comparison across all 5 inside-society gates (`S01 Main`, `S14 Iqbal/Batli`, `S35 Japan`, `S44 Bhatta [B4-D8]`, `S47 Liaqat`) with subtle footnote noting `X1-D1` missing at `S44` and `S00` excluded outside society.
> 3. **Violation & Speed Hotspots:** Ranked bar chart of top sites by confirmed/flagged events (highlighting GPS-validated speeds at `S51 53.5`, `S07 49.3`, `S04 46.3 km/h`).
>
> **Academic Model Evaluation Card (Explicit Denominators Required):**
> - Compact table displaying measured accuracy—never just latency:
>   - `Occurra SigLIP2 NaFlex`: Masked Shared Gallery `7/7` Rank-1 · Cultus Known Cameras `8/12` Rank-1 / `12/12` Top-5 · Hard Gallery `5/6` Rank-1 (`1` wrong accept, `1/6` no-match accept) · Full-NVR ±15m Per-Camera `15/29` Rank-1 / `27/29` Top-5.
>   - `CLIP-ReID ViT-B/16`: Masked Shared Gallery `5/7` Rank-1 · Cultus Known Cameras `7/12` Rank-1 / `10/12` Top-5 · Hard Gallery `6/6` Rank-1 (`0` wrong accepts, `0/6` no-match accepts).

---

## Prompt 6 — Tab 6: Ingestion, Clock & Calibration Status, and Settings

> Using `DESIGN.md`, design **Tab 6: Ingestion, Clock & Calibration, and Settings** in a clean 2-column operational configuration layout.
>
> **Left Column — Sources, Clocks & Calibration Table:**
> - **Media & Proxy Configuration:** Local `.mp4` / 720p H.264 proxy folder paths (preserving original VFR frame timestamps) and future `go2rtc / MediaMTX WebRTC (FYP-2)` section disabled/badged.
> - **Per-Camera Status Table:** Columns for `Camera`, `Site`, `Footage Status` (`Indexed` / `No Data` / `Excluded PTZ`), `Clock Basis` (`Filename→Overlay OCR` + `Overlay→True GPS Datum` + `Verified / Unverified` pill), and `Spot-Speed Calibration` (`Calibrated` / `Uncalibrated`). Highlight `B2-CH2` (`−10,800.56 s` offset) and unverified clocks where P2P speed is automatically locked.
>
> **Right Column — Live System & Map Settings:**
> - **Map & Heatmap Controls:** Heatmap radius slider, intensity slider, opacity slider, and selectable color ramp swatches (`Thermal`, `Plasma`, `Viridis`, `Navy-Amber-Crimson`).
> - **Estimated Traffic Layer Thresholds:** Baseline multiplier cutoffs for Green / Amber / Red edges.
> - **Enforcement & Model Thresholds:** Speed limit per zone (`Main Blvd: 40–50 km/h`, `Commercial: 30 km/h`), per-model Re-ID cosine cutoff (`Occurra: 0.75`, `CLIP-ReID: 0.70`), and ANPR minimum confidence.

---

## Prompt 7 — Shared Module A: In-App Evidence Player (Modal / Slide-Over)

> Using `DESIGN.md`, design the **Shared In-App Evidence Player** that opens from Tabs 1, 3, or 4.
>
> **Layout:**
> - Large 16:9 video viewport with crisp overlay controls in the top bar: `Annotated / Raw` segmented toggle, frame-rate provenance pill (`5 fps Interpolated` vs. `Native FPS Violation Clip`), and exact timestamp (`09-10-2026 17:05:15.400 PKT`).
> - **Transport & Frame Controls:** Play/Pause, **Frame-Step Backward (`←`) / Forward (`→`)**, playback speed (`0.25×`, `0.5×`, `1×`), **`Capture Original-File Snapshot`** button (explicit tooltip: `"Extracts full-res frame from source MP4, not 720p proxy"`), and muted `Measure Tool (P1)` button.
> - **Bottom Telemetry Strip:** Mini **Speed Trace Sparkline** synchronized to the playhead + **Per-Segment Human Verdict Bar** (`Verified Same` emerald, `Different` red, `Uncertain` amber, plus quick reviewer note input).

---

## Prompt 8 — Shared Module B: Query-Conditioned Multi-Camera Tracklet Montage

> Using `DESIGN.md`, design the **Multi-Camera Tracklet Montage** view (triggered from any car click or Re-ID query).
>
> **Layout:**
> - **Header:** Subject title (`Grey Suzuki Cultus · 15 Verified Sightings · 15 Cameras`), mode badge (`Instant Parquet Playlist [P0]`), and secondary button `Export Rendered MP4 (Background Job · P1)`.
> - **Main Stage:** Chronological video player showing each sighting with `1 s` lead/trail margins: **bright emerald bounding box on target vehicle**, faint low-opacity slate boxes on surrounding distractors, and a clean top-left monospace HUD (`Camera · Time · Track ID · Cosine Score`).
> - **Inter-Camera Transition Card (Displayed Between Clips & in Timeline Below):** Sleek dark card showing `From Camera → To Camera`, **`Δt` (elapsed seconds)**, **Conservative Datum Distance (m)**, **Implied Average Speed (km/h)**, and an explicit **`Clock Verified` (emerald)** or **`Clock Unverified — Speed Estimate Only` (slate hatch)** pill.
> - **Bottom Chronological Filmstrip:** Clickable segment thumbnails alternating with mini transition pills so the operator can jump straight to any camera sighting in the vehicle's journey.
