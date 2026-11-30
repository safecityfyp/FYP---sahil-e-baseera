# Independent multi-camera graph benchmark

1 December 2026

Occurra ranked the verified vehicle first for all 11 queries with a match. The graph changed the ordering below first place for five queries. It changed neither the first result nor the observed acceptance trade-off.

| Measure | Occurra | Occurra with graph |
| --- | ---: | ---: |
| Rank-1 on match-present queries | 11/11 | 11/11 |
| Rank-3 on match-present queries | 11/11 | 11/11 |
| Mean average precision | 100% | 100% |
| Match-presence AUROC using each query's top score | 0.993 | 0.993 |
| Correct accepts at zero observed no-match false accepts | 10/11 | 10/11 |
| No-match false accepts when all correct matches were accepted | 1/13 | 1/13 |

The operating points are retrospective. For each method, a cutoff selected on this sample could reject all 13 reviewed no-match queries while accepting 10 of 11 real matches. At the first cutoff that accepted all 11, one reviewed no-match query was accepted. All 11 match-present first results were correct, so neither method had a wrong-identity accept on those queries. A no-match label applies to the retained gallery for that query.

## Labels and inputs

All 240 CSV rows matched the frozen sheet. The 24 queries comprised 11 match-present and 13 no-match cases. Seven submitted crop flags removed five mixed tracks and two partial tracks. Source video showed that both A3 CH3 tracks selected for IG2-Q05 were one blue hatchback passing behind a tree. The benchmark kept the earlier track and counted that passage once. This left 208 candidates and 232 input images. [Original review CSV](../../Handoff/A1_A4_Independent_Graph/SafeCity_A1_A4_Independent_Graph_Review.csv) · [Verified labels](../../Handoff/A1_A4_Independent_Graph/Reviewed_identity_links.json).

Both methods used the same native crop per track. After visual inspection, 206 crops received masks over visible or suspected plates or CCTV text. Occurra used the same frozen SigLIP2 vehicle checkpoint as the prior tests. The graph used its existing 0.035 maximum bonus, approximate clip-level time alignments and both time directions. The frozen manifest records the raw and masked crop hashes and coordinates. [Frozen input manifest](../../Handoff/A1_A4_Independent_Graph/Frozen_Masked_Manifest.json) · [Scoring code](benchmark_independent_graph.py) · [Per-query ranks and threshold sweep](Results.json).

## Why accepting every first result would fail

The strongest no-match result was a white sedan at the main entrance. Occurra scored it 0.758. A verified front-to-rear match of a white hatchback at the same entrance scored 0.709. The graph changed these scores to 0.758 and 0.713, leaving the lookalike ahead at an acceptance cutoff. [Lookalike query](../../Handoff/A1_A4_Independent_Graph/Masked_Crops/IG4-Q01.png) · [Lookalike result](../../Handoff/A1_A4_Independent_Graph/Masked_Crops/IG4-Q01-G03.png) · [True-match query](../../Handoff/A1_A4_Independent_Graph/Masked_Crops/IG4-Q03.png) · [True-match result](../../Handoff/A1_A4_Independent_Graph/Masked_Crops/IG4-Q03-G03.png).

Eight of 11 verified links were between views at the same mapped site. Two used a direct road link and one used shortest road distance. Each query had only nine candidate tracks before quality exclusions. The selection avoided model scores and graph travel windows, and prior track-key exclusions leave possible physical identity overlap. This result supports the Occurra baseline on these galleries. A larger set with more distinct-site matches and hard no-match lookalikes is needed to estimate the operational effect of the graph. Set any deployment cutoff on separate calibration data. [Sampling and evaluation protocol](Protocol.md).
