# A1–A4 graph-assisted vehicle search

30 November 2026

The recorded-footage prototype takes a known car track, searches other cameras for similar appearances and increases the scores of sightings whose locations and timestamps fit the road graph. It reuses the 21,961-track Occurra index from 32 cameras. Each comparison uses exactly the same query view and set of eligible tracks.

| Verified sightings recovered | Occurra | Occurra with graph |
| --- | ---: | ---: |
| First result across cameras | 3 | 3 |
| Top 5 across cameras | 5 | 6 |
| Top 10 across cameras | 9 | 11 |
| Top 25 across cameras | 13 | 14 |
| Top 50 across cameras | 16 | 16 |
| Top 5 on the correct camera | 21 | 21 |

Seven fixed queries had 28 previously verified sightings on other cameras. The index contained 26 of those sightings. For the six vehicles other than the Cultus, top-10 recovery went from 6 to 8 of 13 and top-5 recovery stayed at 4 of 13. The Cultus sighting at A2 D02 moved from global rank 8 to 5. For the white Alto, the verified A3 CH13 sighting moved from 11 to 7. One verified later sighting of the silver hatchback fell from 6 to 9. The top Cultus result remained a verified different vehicle both ways.

The table uses labels available before the blind review. The replay uses existing unmasked embeddings and known development identities. The Cultus helped estimate clip timestamp corrections. [Original rankings and per-hit scores](Replay_Results.json).

## Blind review and updated five-result comparison

All 22 submitted decisions matched their original query and candidate track IDs. The review confirmed four additional sightings and 15 different vehicles. Three tracks switch vehicles in the displayed crops, including M05-GS04, whose note describes a switch despite the usable-crop selection. The additional white Alto track is another time at A3 CH13, which was already verified for that vehicle. The pickup at A2 D08 and white Toyota sedan at A3 CH3 extend their verified camera coverage. The silver hatchback adds another track at its already verified A3 CH1 camera. [Archived CSV](../../Handoff/A1_A4_Graph_Search_Review/SafeCity_A1_A4_Graph_Search_Review.csv) · [Reconciled labels](../../Handoff/A1_A4_Graph_Search_Review/Reviewed_identity_links.json).

| Judgment across 35 result slots per method | Occurra | Occurra with graph |
| --- | ---: | ---: |
| Verified matching track | 8 | 10 |
| Verified different vehicle | 16 | 15 |
| Unresolved from previous reviews | 9 | 9 |
| Mixed track | 2 | 1 |

The graph added two verified matches at the same review budget. First results stayed at three verified matches, two verified different vehicles and two unresolved. Counts refer to track results, so a vehicle can contribute several sightings. The unresolved results prevent a complete precision estimate, and the seven replay queries all have known matches elsewhere in the index. [Reviewed rankings](Reviewed_Top_Five.json).

## Plate-masked replay

The fixed shortlist contains the labeled union of both top-five lists and all 26 previously verified targets in the index. After deduplication within each query, this gives 48 candidates across seven queries, with 30 verified positive links and 18 verified different-vehicle links. Mixed tracks and unresolved hits were omitted. Both methods used the same one-crop-per-track input and the same 0.035 maximum graph bonus. Across the seven query crops and 48 candidate crops, 53 images received masks for visible or suspected plates or CCTV text. Both variants used the same frozen Occurra checkpoint.

| Input and ranking | Correct first result | Match in top 3 | mAP |
| --- | ---: | ---: | ---: |
| Raw crops, Occurra | 3/7 | 5/7 | 64.06% |
| Raw crops, Occurra with graph | 3/7 | 5/7 | 64.48% |
| Masked crops, Occurra | 4/7 | 5/7 | 65.99% |
| Masked crops, Occurra with graph | 4/7 | 6/7 | 66.70% |

With masks in place, the graph moved the white Alto's first verified match from fourth to second. The first correct match for the white sedan M06 stayed sixth. These results describe re-ranking a reviewed shortlist selected by the original searches. An independently selected multi-camera gallery with verified no-match queries is needed to measure false accepts and select thresholds. [Frozen crops and mask provenance](Masked_Replay_Manifest.json) · [Masked replay results](Masked_Replay_Results.json).

## Search logic

- Start with Occurra cosine similarity. Use the mapped same-site or direct road transition where available. Otherwise use shortest road distance between the mapped sites and reduce its contribution. Unmapped destinations continue to rank by appearance alone.
- Add a bonus of up to 0.035 cosine units based on travel-time fit, mapping confidence and clock alignment. The bonus fades beyond the estimated travel window, so longer gaps and repeat sightings stay eligible. The value is a prototype setting to evaluate on a separate calibration set.
- Use 16 clip-specific corrections obtained by matching the Cultus reference screenshots to footage timestamps. These align filename-plus-frame estimates to the camera display time and carry residual inter-camera uncertainty. The prototype uses 12 seconds of time slack when both clips have an alignment, and 45 seconds with less weight elsewhere. These are heuristic margins. The 14 October GPS survey supplies road and site evidence. Corrections for the 9 October clips come from matched CCTV screenshots.
- Search both time directions by default. An optional before or after preference reduces the bonus for opposite-direction time gaps. A2 D04 is marked as an exit gate in the review. Its camera facing and a given vehicle's actual motion require separate evidence before applying an exit-direction preference automatically.

Each hit includes the camera, site, source recording, crop, timestamp gap, expected travel window, appearance score and graph bonus. This prototype retrieves sightings. It has no live RTSP input, route prediction or learned match threshold.

## Run from the SafeCity project folder

```powershell
& '.\.ModelForRun\.venv\Scripts\python.exe' '.\Experiments\A1_A4_Graph_Search_20261130\search.py' --track A1-CH3 NVR_ch3_main_20261009163000_20261009170001 1059 --top 10
& '.\.ModelForRun\.venv\Scripts\python.exe' '.\Experiments\A1_A4_Graph_Search_20261130\ablation.py'
& '.\.ModelForRun\.venv\Scripts\python.exe' '.\Experiments\A1_A4_Graph_Search_20261130\masked_replay.py' score
```

Use `--weight 0` for appearance-only order or `--direction before` or `--direction after` to test a time preference. The first two commands verify and reuse the saved embeddings. The final command re-encodes the 55 frozen crops in both variants. [Search implementation](search.py) · [Replay and review generator](ablation.py) · [Masked replay runner](masked_replay.py).
