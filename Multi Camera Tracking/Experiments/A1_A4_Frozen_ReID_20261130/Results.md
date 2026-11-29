# A1–A4 frozen Re-ID development pilot

30 November 2026 · Naval Anchorage

Each of the 12 queries had its own reviewed shortlist on a different camera, with 2–5 candidates per query and 13 positive and 26 negative observations in total. All models received the same single native-resolution source crop per track with visible or suspected plates masked. Each model applied its existing preprocessing. Ranking used cosine similarity of normalized embeddings. Camera and timing information helped construct the shortlists. Neither was passed to the encoder or ranker. The run used GPU 1 (RTX 5070 Ti) and the installed checkpoints. [Frozen gallery](../../Handoff/A1_A4_ReID_Gallery_Pilot/Frozen_Pilot_Manifest.json) · [Scores, configurations and hashes](rankings.json)

| Configuration | Rank-1 overall | mAP overall | Rank-1 cars | Rank-1 bikes | Rank-1 motorcycle box |
| --- | ---: | ---: | ---: | ---: | ---: |
| CLIP-ReID ViT-B/16 | 11/12 | 94.44% | 9/9 | 2/3 | 2/3 |
| CLIP-ReID + FastReID | 10/12 | 90.28% | 9/9 | 1/3 | 2/3 |
| FastReID SBS R50-IBN | 10/12 | 88.89% | 8/9 | 2/3 | 1/3 |
| Occurra SigLIP2 NaFlex 512d | 9/12 | 86.11% | 9/9 | 0/3 | 0/3 |
| DINOv2 ViT-S/14 | 6/12 | 72.22% | 6/9 | 0/3 | 2/3 |
| Uniform random order, expected | 35.00% | 61.10% | 35.56% | 33.33% | 33.33% |

Rank-1 counts queries whose top candidate was a verified match. Average precision uses the ranks of all verified matches within each shortlist. mAP averages that across queries. G09 provided two positive gallery sightings, and CLIP-ReID, FastReID, the ensemble and Occurra ranked them first and second. Rank-5 would be 100% by construction. All 240 candidate rankings across the five configurations and two crop variants were checked against the frozen manifest. With nine car queries, these results support retaining CLIP-ReID and Occurra for a larger car trial, with the ensemble as a comparator.

## Inspect the errors

| Query | Observation | Crop links |
| --- | --- | --- |
| G07 motorcycle | CLIP-ReID ranked the confirmed match third on the rider-inclusive crops and second on the detection-box crops. FastReID moved from first to third. | [Query](../../Handoff/A1_A4_ReID_Gallery_Pilot/Appearance_Pilot/Masked/G07.png) · [Verified match](../../Handoff/A1_A4_ReID_Gallery_Pilot/Appearance_Pilot/Masked/G07-01.png) · [CLIP-ReID top distractor](../../Handoff/A1_A4_ReID_Gallery_Pilot/Appearance_Pilot/Masked/G07-02.png) |
| G02 motorcycle | The ensemble moved the verified match from CLIP-ReID's first place to second. The score gap between its top distractor and the match was about 0.005. | [Query](../../Handoff/A1_A4_ReID_Gallery_Pilot/Appearance_Pilot/Masked/G02.png) · [Verified match](../../Handoff/A1_A4_ReID_Gallery_Pilot/Appearance_Pilot/Masked/G02-01.png) · [Ensemble top distractor](../../Handoff/A1_A4_ReID_Gallery_Pilot/Appearance_Pilot/Masked/G02-03.png) |
| G06 car | FastReID placed two different white vehicles ahead of the verified match. CLIP-ReID and Occurra put the match first. | [Query](../../Handoff/A1_A4_ReID_Gallery_Pilot/Appearance_Pilot/Masked/G06.png) · [Verified match](../../Handoff/A1_A4_ReID_Gallery_Pilot/Appearance_Pilot/Masked/G06-02.png) · [FastReID top distractor](../../Handoff/A1_A4_ReID_Gallery_Pilot/Appearance_Pilot/Masked/G06-03.png) |

The earlier ensemble used a 1.0 multiplier on the normalized CLIP-ReID embedding and 0.7 on the normalized FastReID embedding before concatenation and renormalization. That yields 67.1% CLIP-ReID and 32.9% FastReID in cosine score space. The original coefficients stayed fixed. The motorcycle detection-box crops can still contain rider pixels. Three queries are too few to select a motorcycle crop policy.

A broader held-out benchmark should include larger galleries, verified no-match queries, and more identities per vehicle class. The per-query shortlists in this pilot establish a development comparison. Deployment accuracy, false accepts and resource use remain unmeasured. Cold extraction times in the raw results are diagnostic.

## Reproduce

Run from the project root with the existing Windows Python environment.

    & '.\.ModelForRun\.venv\Scripts\python.exe' '.\Experiments\A1_A4_Frozen_ReID_20261130\run_pilot.py' --gpu 1 --batch 8
