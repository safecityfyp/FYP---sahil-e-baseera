# SafeCity full-view vehicle search

A1 test over 18 recorded clips from nine camera channels. The index includes 9,841 car tracks and 16,541 crop views. Six listed JPEGs were absent and were skipped. The detector exports already cover the full camera frames at their configured sampling rate.

The search uses DINOv2 ViT-S/14 appearance embeddings built from up to two crop views per track. It compares candidates on other cameras from 10 seconds before the source track's last saved observation to 600 seconds after it. There are no road zones or camera-pair restrictions in this search. Qwen3-VL reviews a small subset of candidate crop pairs. Its verdict is evidence for review and does not automatically assign a cross-camera identity.

## Results

- A single global appearance ranking placed the named reference track in the top 20 for 4 of 13 reviewed short crossings.
- Reviewing three candidates in each of the short, medium and long time bands surfaced the named reference for 6 of the 13 crossings. The VLM accepted a reference candidate in all six. Both search strategies used the same evidence set. Its size and selection make these feasibility checks.
- For the CH10 Cultus query, the VLM also accepted two independently known later sightings in the wider search: CH1 track 11758 and the second CH3 sighting, track 8822. The nominated early CH3 reference ranked fifth in its time band and was outside the three reviewed candidates.
- The longer-gap checks use the same Cultus on the same drive. They test re-sighting after a gap and can include intervening cameras.

| Later sighting | Approximate saved-crop gap | Global appearance rank | Rank within destination camera | Rank within time band |
| --- | ---: | ---: | ---: | ---: |
| CH6 → CH4 | 270 s | 187 | 1 | 162 |
| CH6 → CH10 | About 5½ min | 324 | 10 | 282 |
| CH4 → CH3 | 61 s | 10 | 2 | 3 |

The per-camera search identified the correct CH4 crop as that camera's top candidate. The VLM rejected the real match across rear and side views. This is a concrete reason to keep model verdicts reviewable and test a vehicle-specific embedding before relying on automatic links across a large network. Some crops retain visible plates, and the VLM prompt asks it to ignore plate text.

## Run a query

From the project's .ModelForRun folder, search from a known car track using its camera, recording stem and track ID.

```powershell
$dest = '..\Handoff\Cultus_Full_View_Repeat'
.\.venv\Scripts\python.exe .\handoff_full_view.py --query A1-CH6 NVR_ch6_main_20261009170002_20261009180000 8783 --output $dest --window 600 --time-bands --top-k 8 --vlm-k 3
```

Use --exports with additional NVR export folders that follow the A1 layout. Use --per-camera-k 1 to add each candidate camera's best track. With time bands enabled, VLM review stays within the per-band budget. Adjust --window for the expected duration and keep source clocks checked when combining NVRs.

results.json has the wide-window baseline. TimeBands, LongerGapChecks and Cultus_Network_Query hold the other result sets and evidence images. The CH3–CH10 side-by-side videos are in the neighboring CH3-CH10_Pilot folder.
