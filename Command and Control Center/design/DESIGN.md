# Safe City Anchorage: design system (v4, "asphalt and road paint")

Replaces the token section of Stitch pack v3 (Prompt 0). The working reference is the map prototype in
`design/map/` (run `python -I design/map/tools/serve.py design/map 8765`, open http://127.0.0.1:8765).

## Why v3 looked generated

| v3 choice | Why it reads as AI-made | v4 replacement |
|---|---|---|
| `#0B1120 / #111827 / #1E293B / #334155` canvas and panels | Tailwind's default slate/gray ramp, used verbatim by most generated dashboards | Warm asphalt greys picked for this product (below) |
| `#10B981 / #F59E0B / #38BDF8` tiers | Tailwind 500 hues, unchanged | Same meanings, retuned hues with checked contrast |
| Space Grotesk or Inter + JetBrains Mono everywhere | The two most common generated-UI pairings; mono used as decoration | One family, Overpass, tabular figures |
| Monospace HUD labels, ALL-CAPS micro labels, `A · B · C` meta strings | Template chrome that appears whatever the subject | Sentence case, label/value pairs, no middle-dot strings |
| Floating cards over the map, boxes inside boxes | SaaS card kit | Docked panels separated by hairlines; the map is never covered by cards |
| Invented map ("Sector A–E", "CAM-NA-01", 64.2 km/h) | Plausible-looking fiction | Real geometry and real numbers only; missing data shown as missing |

## Direction

The product watches roads, so the interface borrows from roads: asphalt ground, road-paint white for what
matters, sign plates for identifiers. Colour carries meaning only (evidence tier, speed); everything else is
neutral. The map is the hero and is drawn from the real place.

## Colour

| Token | Hex | Use |
|---|---|---|
| `--ink` | `#111214` | Frame: sidebar, inspector, replay deck, label halos |
| `--ground` | `#131416` | Map outside the society (streets basemap) |
| `--plate` | `#1D2023` | Block plates, raised surfaces |
| `--plate-2` | `#25292D` | Controls, current nav item |
| `--kerb` | `#32373C` | Hairlines and control borders |
| `--paint` | `#EDE8DC` | Primary text, main roads, selection, primary button fill |
| `--concrete` | `#A3A8AB` | Secondary text (7.0:1 on ink) |
| `--muted` | `#8E9497` | Tertiary text (6.1:1 on ink). Smallest text never goes below this |
| `--dust` | `#6E7478` | Non-text only: hollow markers, hatch lines, disabled outlines |

### Evidence tiers (meaning unchanged from v3, hues retuned)

| Tier | Hex | Stroke | Rule |
|---|---|---|---|
| VERIFIED (human-confirmed or GPS ground truth) | `#3FBF86` | solid | Verified identity trails; the replay car's ring when under the limit |
| CANDIDATE (model proposal, unverified ANPR) | `#E6A23C` | dashed 1.5 px | Only for model proposals. Never for warnings or missing data |
| INFERRED (interpolated box, estimated path or traffic) | `#63AEE6` | dotted | Always paired with the word "Estimated" or "Interpolated" |
| NO DATA / CLOCK NOT VERIFIED | hatch of `#6E7478`, text `#A3A8AB` | hatched fill | "Not calibrated yet", "Direction not surveyed", "Clock not verified" use this, with the hatched marker |

### Speed (universal rule for now: 45 km/h limit, fines only above 50)

| Class | Hex | Car ring and speed strip | Text |
|---|---|---|---|
| At or under 45 | `#3FBF86` | green | "At or under 45 limit" |
| Over 45, up to 50 | `#F28B82` | coral | "Over 45 limit" |
| Over 50 | `#E5484D` (4.7:1 on ink) | red | "Over 50, fine threshold" |

The speed strip also shows speed by bar height against the 45 and 50 lines, so speeding is readable without colour vision.

## Type

One family: **Overpass** (Google Fonts, 400–800), a descendant of the US highway-sign lettering. All numbers use
`font-variant-numeric: tabular-nums`; no monospace face anywhere.

| Role | Size / weight |
|---|---|
| Wordmark | 21 / 800, tracking −0.015em |
| Big readouts (clock, speed) | 26 / 700 |
| Sign plate (camera channel, site ID) | 26 / 800 in a 2 px paint border, radius 5 |
| Panel title | 17 / 700 |
| Body, facts | 13.5–14 / 400 |
| Section heading | 13 / 700 in `--concrete`, sentence case |
| Small print | 12 / 400 in `--muted`, never smaller than 11.5 |

Map labels use Noto Sans (served with the vector tiles): site ID bold, site name regular, dark halo 1.6 px.
Block letters on the map are Overpass 800, sized with zoom, 9 % paint on streets and 42 % on satellite.

## Layout (1920×1080 control room; works down to 1366×768)

```
┌──────────┬──────────────────────────────────────────────┬────────────┐
│ wordmark │                                              │ inspector  │
│ nav (6)  │                  map, full bleed             │ (368 px,   │
│          │                                              │ opens on   │
│ map      │                                              │ selection) │
│ layers + │                                              │            │
│ legend   ├──────────────────────────────────────────────┴────────────┤
│ sources  │ replay deck: play, clock, speed, rate, jumps / speed strip │
└──────────┴────────────────────────────────────────────────────────────┘
```

- Sidebar 272 px: wordmark, six sections, then the current tab's controls. Layer switches double as the legend,
  with real counts.
- Inspector docks; it does not float over the map. It opens on selection and closes with Esc.
- The replay deck is global (one clock for every tab). Its speed strip is the scrubber.
- Radii: 3 px controls, 5 px sign plates, 50 % only for the play button and map markers. No shadows, no glass,
  no gradients except data (speed strip, drive line).

## Map (Tab 1) specification

- Basemap default **Satellite** (Esri World Imagery, saturation −0.45, brightness max 0.6) with a mask that dims
  everything outside the 13 surveyed blocks to 62 % ink. **Streets** alternative: OpenFreeMap vector tiles
  restyled in the palette above, with block plates in `--plate`.
- Main roads are the real road surfaces from OpenStreetMap, not our route and not the survey's site-to-site links.
  Double roads (one-way carriageway pairs 4–45 m apart, 13.1 km of road) are drawn as two carriageways; other
  main roads (tertiary or a lettered "Road A–S", 3.1 km) as one. Widths are true to scale when zoomed in
  (7 m per carriageway, 8 m single), with a floor so they read across the whole society. Up close they become
  a translucent paint wash with dashed lane lines, so the real asphalt shows through. Clipped 35 m outside the
  blocks. Minor streets are left to the basemap.
- The survey's camera-to-camera links (the Re-ID road graph) are an optional dashed layer, off by default.
- Cameras at their surveyed GPS points (97 in scope; S00 excluded). Fill shows how well the feed is known:
  paint = linked to a recorder channel (32), concrete = site recorder known but not the channel (42),
  hollow = no recorder (23). Fields of view from the KML cones; no-recorder cones are hatched.
- The GPS reference drive is never drawn as a path. During replay only the car's position shows, its ring
  coloured by speed class. The drive's top speed (65.2 km/h, 17:15:56, between S03 and S22) is marked because no
  camera's view covers it.
- Selection: camera → its cone brightens, ring on the marker; site → its cameras ringed. Hover shows a short
  tooltip. Click empty map to clear.

## Copy rules

- Sentence case everywhere. No ALL CAPS, no tracked eyebrows, no `A · B · C` strings, no arrows on buttons.
- Name things as an operator would: "Recorder known, channel not", "Not calibrated yet", "Replay pass".
- Say what is missing and what would fix it: "Direction not surveyed, so no field of view is drawn".
- Times always state their basis: "GPS time", "file clock", "NVR overlay".
- Every number on screen comes from a file. Example and sample values are never shown as real.

## Motion

Only two things move: the replay (play, pause, scrub) and responses to a click (inspector opening, map easing to
a selection). Under `prefers-reduced-motion`, map moves are instant and nothing auto-plays. The replay always has
a visible pause control.

## Known data gaps shown by the map

- S02-N1 (A3-CH4), S50-C1 (A2-D8) and S51-C1 (C4-D3) have no heading in the KML, so they have no cone.
- The KML folder "GPS drive 14 Oct" is the 9 Oct drive (median 5.9 m from GPS Track.xlsx); rename it.
- OpenStreetMap's "Naval Anchorage" polygon covers only blocks J–M, so the society outline comes from the survey.
- 42 cameras are mapped only to their site's recorders; the inspector says which channels are possible.

## Licences to settle before any public release

Esri World Imagery is used here for the prototype. A public deployment needs an Esri account or other imagery
(for example the society's own drone orthophoto). Streets: OpenStreetMap contributors, OpenFreeMap, OpenMapTiles.
