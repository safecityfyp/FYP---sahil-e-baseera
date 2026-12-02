# Full-NVR Occurra Re-ID reality test

All 125 recordings from A1–A4, C2 and C3 were indexed, then searched on 9 October 2026 from 16:00 inclusive through 18:00 exclusive. The ±15-minute gallery is a subset of the two-hour gallery. The query camera is excluded within ±30 seconds in both. All other eligible tracks remain searchable, including same-camera tracks at other times. Times use the median saved-crop filename-plus-PTS estimate and are approximate. The search uses raw cosine, no graph bonus or clock correction. Equal scores use the sorted track key order.

**36,478 indexed car tracks, 66,753 encoded JPEGs, 10 query cars.**

## Crop and track selection

| Measure | Count |
| --- | ---: |
| Recorded car track rows | 62,585 |
| Dropped with no available crop | 8,324 |
| Dropped with one available crop | 17,783 |
| Indexed using top two size-qualified crops | 30,275 |
| Indexed using one size-qualified crop | 1,202 |
| Indexed using largest-crop fallback | 5,001 |
| Manifest-listed JPEGs physically missing | 18 |
| Verified target tracks rejected by the two-crop rule | 1 |

The two-crop minimum uses available original JPEGs. Qualified crops are at least 80×50 native pixels. Within that set, the ranking uses Laplacian variance × √(width × height). When only one qualifies, the model uses that crop. When none qualifies, it uses the largest available crop. The code L2-normalizes the individual Occurra vectors, averages them and L2-normalizes the result.

## Verified retrieval

| Query | Verified target tracks | Full gallery | Full best rank | ±15 min gallery | ±15 min best rank |
| --- | ---: | ---: | ---: | ---: | ---: |
| M00 · Grey Suzuki Cultus | 15 | 33,438 | 1 | 10,194 | 1 |
| M01 · White Suzuki Alto | 5 | 33,446 | 579 | 9,029 | 176 |
| M02 · White pickup with roof rack | 2 | 33,446 | 1 | 8,065 | 1 |
| M03 · White Toyota sedan | 3 | 33,442 | 8 | 7,731 | 5 |
| M04 · Silver hatchback | 5 | 33,444 | 4 | 7,548 | 1 |
| M05 · White Suzuki hatchback | 1 | 33,439 | 71 | 10,062 | 17 |
| M06 · White sedan at A4 and A3 | 1 | 33,433 | 338 | 9,953 | 97 |
| MR3-Q01 · Main-road car 01 | 2 | 33,443 | 1 | 10,236 | 1 |
| MR3-Q02 · Main-road car 02 | 1 | 33,442 | 279 | 10,167 | 77 |
| MR3-Q03 · Main-road car 03 | 3 | 33,444 | 10 | 9,167 | 9 |

**Full two hours.** A verified match ranked first on 3/10 queries and appeared in the top five on 4/10. The top five contained 7/38 verified target tracks.

**±15 minutes.** A verified match ranked first on 4/10 queries and appeared in the top five on 5/10. The top five contained 7/38 verified target tracks.

## Acceptance thresholds

Recall uses every verified target track in this cohort, including tracks removed by the two-crop minimum or time filters. Eligible-only recall is also reported. An unreviewed above-threshold hit may be another sighting or a wrong car. Verified false positives give the lower bound and counting all unreviewed hits as wrong gives the upper bound. Counts are query–candidate track occurrences. Several tracks can describe one vehicle passage.

| Gallery | Cutoff | Known-track recall | Eligible-only recall | Total hits | Verified false positives | Unreviewed | Possible false positives |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Full two hours | 0.70 | 34/38 (89.5%) | 34/36 (94.4%) | 10,664 | 27 | 10,603 | 27–10,630 |
| Full two hours | 0.75 | 30/38 (78.9%) | 30/36 (83.3%) | 5,849 | 22 | 5,797 | 22–5,819 |
| Full two hours | 0.80 | 27/38 (71.1%) | 27/36 (75.0%) | 2,797 | 19 | 2,751 | 19–2,770 |
| Full two hours | 0.85 | 19/38 (50.0%) | 19/36 (52.8%) | 1,179 | 16 | 1,144 | 16–1,160 |
| ±15 minutes | 0.70 | 28/38 (73.7%) | 28/29 (96.6%) | 3,078 | 12 | 3,038 | 12–3,050 |
| ±15 minutes | 0.75 | 25/38 (65.8%) | 25/29 (86.2%) | 1,705 | 8 | 1,672 | 8–1,680 |
| ±15 minutes | 0.80 | 23/38 (60.5%) | 23/29 (79.3%) | 839 | 7 | 809 | 7–816 |
| ±15 minutes | 0.85 | 16/38 (42.1%) | 16/29 (55.2%) | 358 | 6 | 336 | 6–342 |

## Every verified target track

| Query | Camera / source clip / track ID | Cosine | Two-hour position | ±15 min position |
| --- | --- | ---: | --- | --- |
| M00 | A1-CH1 / NVR_ch1_main_20261009170000_20261009180000 / 1743 | 0.916126 | #4 global · #1/401 on camera | #3 global · #1/230 on camera |
| M00 | A1-CH10 / NVR_ch10_main_20261009170003_20261009180000 / 743 | 0.792427 | #78 global · #2/207 on camera | #40 global · #1/119 on camera |
| M00 | A1-CH3 / NVR_ch3_main_20261009170001_20261009180000 / 2465 | 0.843122 | #28 global · #2/502 on camera | #15 global · #2/218 on camera |
| M00 | A1-CH4 / NVR_ch4_main_20261009170001_20261009180000 / 118 | 0.814479 | #55 global · #2/9 on camera | #29 global · #2/4 on camera |
| M00 | A2-D02 / D02_20261009164137 / 4228 | 0.503114 | #2,282 global · #37/625 on camera | #674 global · #7/156 on camera |
| M00 | A2-D04 / D04_20261009172105 / 468 | 0.801142 | #70 global · #1/525 on camera | #35 global · #1/111 on camera |
| M00 | A2-D07 / D07_20261009162820 / 4253 | — (1 available, 1 listed) | Fewer than two available crops | Fewer than two available crops |
| M00 | A3-CH1 / NVR_ch1_main_20261009170000_20261009180000 / 1640 | 0.862026 | #16 global · #1/420 on camera | #8 global · #1/136 on camera |
| M00 | A3-CH13 / NVR_ch13_main_20261009160003_20261009170006 / 12121 | 0.842074 | #30 global · #4/3,237 on camera | Outside ±15 min |
| M00 | A3-CH2 / NVR_ch2_main_20261009170000_20261009180000 / 2441 | 0.811548 | #57 global · #3/1,057 on camera | #30 global · #3/264 on camera |
| M00 | A3-CH3 / NVR_ch3_main_20261009170001_20261009180001 / 1726 | 0.922581 | #2 global · #1/1,014 on camera | #2 global · #1/251 on camera |
| M00 | A3-CH5 / NVR_ch5_main_20261009170002_20261009180002 / 1922 | 0.833730 | #35 global · #2/357 on camera | #20 global · #2/117 on camera |
| M00 | A3-CH7 / NVR_ch7_main_20261009170003_20261009180003 / 1196 | 0.932503 | #1 global · #1/173 on camera | #1 global · #1/75 on camera |
| M00 | A3-CH8 / NVR_ch8_main_20261009160002_20261009170003 / 23804 | 0.763295 | #128 global · #5/2,743 on camera | Outside ±15 min |
| M00 | A4-CH6 / NVR_ch6_main_20261009163000_20261009170002 / 3381 | 0.853115 | #21 global · #1/1,087 on camera | Outside ±15 min |
| M01 | A2-D07 / D07_20261009162820 / 1625 | 0.700082 | #1,411 global · #16/527 on camera | #410 global · #3/145 on camera |
| M01 | A3-CH1 / NVR_ch1_main_20261009160000_20261009170000 / 1706 | 0.723383 | #1,036 global · #24/420 on camera | #300 global · #8/99 on camera |
| M01 | A3-CH13 / NVR_ch13_main_20261009160003_20261009170006 / 814 | 0.685496 | #1,720 global · #235/3,237 on camera | Outside ±15 min |
| M01 | A3-CH13 / NVR_ch13_main_20261009160003_20261009170006 / 7384 | 0.714557 | #1,156 global · #154/3,237 on camera | Outside ±15 min |
| M01 | A4-CH10 / NVR_ch10_main_20261009163000_20261009170004 / 5907 | 0.757203 | #579 global · #10/1,817 on camera | #176 global · #4/595 on camera |
| M02 | A2-D08 / D08_20261009160023 / 2512 | 0.901568 | #2 global · #1/1,674 on camera | Outside ±15 min |
| M02 | A3-CH1 / NVR_ch1_main_20261009160000_20261009170000 / 1662 | 0.978232 | #1 global · #1/420 on camera | #1 global · #1/69 on camera |
| M03 | A2-D04 / D04_20261009163531 / 441 | 0.737710 | #495 global · #2/525 on camera | #124 global · #1/113 on camera |
| M03 | A3-CH3 / NVR_ch3_main_20261009160001_20261009170001 / 4412 | 0.887585 | #67 global · #7/1,014 on camera | #28 global · #5/244 on camera |
| M03 | A4-CH8 / NVR_ch8_main_20261009163000_20261009170003 / 1449 | 0.932918 | #8 global · #1/823 on camera | #5 global · #1/210 on camera |
| M04 | A2-D02 / D02_20261009151556 / 1408 | 0.939043 | Outside 16:00–18:00 | Outside 16:00–18:00 |
| M04 | A2-D02 / D02_20261009164137 / 895 | 0.935846 | #4 global · #1/625 on camera | #1 global · #1/116 on camera |
| M04 | A3-CH1 / NVR_ch1_main_20261009160000_20261009170000 / 1344 | 0.877307 | #24 global · #1/420 on camera | #13 global · #1/76 on camera |
| M04 | A3-CH1 / NVR_ch1_main_20261009160000_20261009170000 / 1815 | 0.810320 | #66 global · #3/420 on camera | #31 global · #2/76 on camera |
| M04 | A3-CH1 / NVR_ch1_main_20261009170000_20261009180000 / 664 | 0.874230 | #26 global · #2/420 on camera | Outside ±15 min |
| M05 | A3-CH3 / NVR_ch3_main_20261009170001_20261009180001 / 3866 | 0.869776 | #71 global · #6/1,014 on camera | #17 global · #1/229 on camera |
| M06 | A3-CH3 / NVR_ch3_main_20261009170001_20261009180001 / 1089 | 0.810905 | #338 global · #25/1,014 on camera | #97 global · #4/317 on camera |
| MR3-Q01 | C2-D04 / D04_20261009165354 / 797 | 0.874582 | #51 global · #4/308 on camera | #16 global · #1/93 on camera |
| MR3-Q01 | C3-D02 / D02_20261009164911 / 1951 | 0.926979 | #1 global · #1/535 on camera | #1 global · #1/126 on camera |
| MR3-Q02 | C2-D04 / D04_20261009165354 / 1621 | 0.864327 | #279 global · #17/308 on camera | #77 global · #5/88 on camera |
| MR3-Q03 | C2-D04 / D04_20261009174127 / 262 | 0.910188 | #14 global · #2/308 on camera | #11 global · #2/95 on camera |
| MR3-Q03 | C3-D02 / D02_20261009164911 / 5929 | 0.915063 | #10 global · #1/535 on camera | #9 global · #1/165 on camera |
| MR3-Q03 | C3-D02 / D02_20261009164911 / 5990 | 0.908657 | #18 global · #3/535 on camera | #14 global · #3/165 on camera |

## Outputs

- [Visual contact sheet](Contact_Sheet.html) with both top-five lists and per-query cutoffs.
- [Track index](tracks.parquet) and [pooled embeddings](embeddings.npy). Join the Parquet embedding_row column to the NumPy row number. Crop paths are relative to the project root.
- [Index manifest](Index_Manifest.json), [crop selection audit](Selection_Audit.json) and [exact search results](Results.json).
