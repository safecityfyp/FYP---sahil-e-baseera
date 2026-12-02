# Full-NVR Occurra Re-ID reality test

Indexed 247 recordings from all 12 NVRs. All recorded times is an unrestricted gallery. The fixed two-hour comparison uses 9 October 2026, 16:00 inclusive to 18:00 exclusive. The ±15-minute gallery intersects that interval with each query's ±15-minute window. Every mode excludes the query camera within ±30 seconds and keeps it eligible at other times. Search is exact cosine on the same frozen Occurra vectors, with track-key ordering for ties. Times use the median saved-crop filename-plus-PTS estimate. No graph or camera-clock correction was applied. B2's raw timestamps have a later clock band, so its tracks enter the unrestricted gallery and can fall outside the timed galleries.

**55,259 indexed car tracks, 100,817 encoded JPEGs, 26 query cars.**

## Crop and track selection

| Measure | Count |
| --- | ---: |
| Recorded car track rows | 98,943 |
| Dropped with no available crop | 16,448 |
| Dropped with one available crop | 27,236 |
| Indexed using top two size-qualified crops | 45,558 |
| Indexed using one size-qualified crop | 1,794 |
| Indexed using largest-crop fallback | 7,907 |
| Manifest-listed JPEGs physically missing | 18 |
| Verified target tracks rejected by the two-crop rule | 1 |

The two-crop minimum uses available original JPEGs. Qualified crops are at least 80×50 native pixels. Within that set, the ranking uses Laplacian variance × √(width × height). When only one qualifies, the model uses that crop. When none qualifies, it uses the largest available crop. The code L2-normalizes the individual Occurra vectors, averages them and L2-normalizes the result.

## Verified retrieval

One query was chosen per connected group of previously verified same-car links. The groups share no track keys. Separate groups could include an unlinked repeat visit.

| Query | Verified target tracks | All recorded times gallery | All recorded times best rank | Full two hours gallery | Full two hours best rank | ±15 minutes gallery | ±15 minutes best rank |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| M00 · Grey Suzuki Cultus | 15 | 55,249 | 1 | 45,236 | 1 | 13,737 | 1 |
| M01 · White Suzuki Alto | 5 | 55,257 | 905 | 45,244 | 790 | 12,445 | 243 |
| M02 · White pickup with roof rack | 2 | 55,257 | 1 | 45,244 | 1 | 10,999 | 1 |
| M03 · White Toyota sedan | 3 | 55,253 | 13 | 45,240 | 13 | 10,594 | 6 |
| M04 · Silver hatchback | 5 | 55,255 | 4 | 45,242 | 4 | 10,379 | 1 |
| M05 · White Suzuki hatchback | 1 | 55,250 | 95 | 45,237 | 90 | 13,530 | 21 |
| M06 · White sedan at A4 and A3 | 1 | 55,244 | 473 | 45,231 | 424 | 13,552 | 118 |
| MR3-Q01 · Main-road car 01 | 2 | 55,254 | 2 | 45,241 | 1 | 13,891 | 1 |
| MR3-Q02 · Main-road car 02 | 1 | 55,253 | 514 | 45,240 | 409 | 13,698 | 110 |
| MR3-Q03 · Main-road car 03 | 3 | 55,255 | 12 | 45,242 | 10 | 12,315 | 9 |
| MR1-Q01 · Verified car MR1-Q01 | 1 | 55,249 | 165 | 45,236 | 154 | 13,321 | 66 |
| MR1-Q02 · Verified car MR1-Q02 | 1 | 55,253 | 44 | 45,240 | 40 | 13,896 | 10 |
| MR1-Q03 · Verified car MR1-Q03 | 2 | 55,253 | 61 | 45,240 | 51 | 13,707 | 16 |
| MR4-Q01 · Verified car MR4-Q01 | 2 | 55,252 | 1 | 45,239 | 1 | 13,529 | 1 |
| MR4-Q02 · Verified car MR4-Q02 | 2 | 55,257 | 34 | 45,244 | 31 | 13,861 | 8 |
| MR4-Q03 · Verified car MR4-Q03 | 1 | 55,246 | 258 | 45,233 | 215 | 13,354 | 58 |
| AC2-Q03 · Verified car AC2-Q03 | 1 | 55,247 | 11332 | 45,234 | 9248 | 10,961 | 2164 |
| HQ1-Q01 · Verified car HQ1-Q01 | 1 | 55,250 | 1 | 45,237 | 1 | 12,572 | 1 |
| HQ1-Q02 · Verified car HQ1-Q02 | 1 | 55,251 | 1720 | 45,238 | 1534 | 13,980 | 511 |
| HQ1-Q03 · Verified car HQ1-Q03 | 1 | 55,249 | 1379 | 45,236 | 1237 | 13,703 | 272 |
| HQ2-Q01 · Verified car HQ2-Q01 | 2 | 55,248 | 216 | 45,235 | 191 | 10,408 | 41 |
| HQ2-Q03 · Verified car HQ2-Q03 | 1 | 55,253 | 131 | 45,240 | 109 | 11,459 | 37 |
| HQ4-Q01 · Verified car HQ4-Q01 | 3 | 55,256 | 385 | 45,243 | 328 | 14,068 | 90 |
| IG1-Q03 · Verified car IG1-Q03 | 1 | 55,255 | 28 | 45,242 | 27 | 13,920 | 11 |
| IG1-Q04 · Verified car IG1-Q04 | 1 | 55,257 | 113 | 45,244 | 92 | 13,807 | 24 |
| IG1-Q05 · Verified car IG1-Q05 | 1 | 55,251 | 507 | 45,238 | 416 | 13,288 | 152 |

**All recorded times.** A verified match ranked first on 4/26 queries and appeared in the top 10 on 6/26. The top 10 contained 10/60 verified target tracks.

**Full two hours.** A verified match ranked first on 5/26 queries and appeared in the top 10 on 7/26. The top 10 contained 10/60 verified target tracks.

**±15 minutes.** A verified match ranked first on 6/26 queries and appeared in the top 10 on 10/26. The top 10 contained 12/60 verified target tracks.

## Recorder coverage

| Recorder | Indexed tracks | All recorded times | Full two hours | ±15 minutes |
| --- | ---: | ---: | ---: | ---: |
| A1 | 3,780 | 3,768–3,780 | 3,768–3,780 | 791–1,522 |
| A2 | 4,794 | 4,784–4,794 | 3,908–3,918 | 823–1,144 |
| A3 | 16,120 | 16,109–16,120 | 15,631–15,642 | 3,343–4,467 |
| A4 | 5,683 | 5,668–5,683 | 5,660–5,675 | 1,400–2,152 |
| B1 | 2,051 | 2,051–2,051 | 2,049–2,049 | 524–762 |
| B2 | 1,675 | 1,675–1,675 | 0–0 | 0–0 |
| B3 | 1,571 | 1,558–1,571 | 1,557–1,570 | 385–588 |
| B4 | 8,983 | 8,983–8,983 | 4,339–4,339 | 965–1,183 |
| C1 | 3,120 | 3,110–3,120 | 2,808–2,818 | 524–919 |
| C2 | 3,236 | 3,230–3,236 | 2,428–2,434 | 591–749 |
| C3 | 2,865 | 2,865–2,865 | 1,999–1,999 | 423–666 |
| C4 | 1,381 | 1,381–1,381 | 1,022–1,022 | 247–327 |

## Acceptance thresholds

Recall uses every verified target track in this cohort, including tracks removed by the two-crop minimum or time filters. Eligible-only recall is also reported. An unreviewed above-threshold hit may be another sighting or a wrong car. Verified false positives give the lower bound and counting all unreviewed hits as wrong gives the upper bound. Counts are query–candidate track occurrences. Several tracks can describe one vehicle passage.

| Gallery | Cutoff | Known-track recall | Eligible-only recall | Total hits | Verified false positives | Unreviewed | Possible false positives |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| All recorded times | 0.70 | 52/60 (86.7%) | 52/59 (88.1%) | 31,586 | 35 | 31,499 | 35–31,534 |
| All recorded times | 0.75 | 46/60 (76.7%) | 46/59 (78.0%) | 19,358 | 29 | 19,283 | 29–19,312 |
| All recorded times | 0.80 | 40/60 (66.7%) | 40/59 (67.8%) | 10,817 | 24 | 10,753 | 24–10,777 |
| All recorded times | 0.85 | 27/60 (45.0%) | 27/59 (45.8%) | 4,986 | 21 | 4,938 | 21–4,959 |
| Full two hours | 0.70 | 51/60 (85.0%) | 51/58 (87.9%) | 26,768 | 35 | 26,682 | 35–26,717 |
| Full two hours | 0.75 | 45/60 (75.0%) | 45/58 (77.6%) | 16,453 | 29 | 16,379 | 29–16,408 |
| Full two hours | 0.80 | 39/60 (65.0%) | 39/58 (67.2%) | 9,166 | 24 | 9,103 | 24–9,127 |
| Full two hours | 0.85 | 26/60 (43.3%) | 26/58 (44.8%) | 4,265 | 21 | 4,218 | 21–4,239 |
| ±15 minutes | 0.70 | 45/60 (75.0%) | 45/51 (88.2%) | 7,769 | 20 | 7,704 | 20–7,724 |
| ±15 minutes | 0.75 | 40/60 (66.7%) | 40/51 (78.4%) | 4,791 | 15 | 4,736 | 15–4,751 |
| ±15 minutes | 0.80 | 35/60 (58.3%) | 35/51 (68.6%) | 2,643 | 12 | 2,596 | 12–2,608 |
| ±15 minutes | 0.85 | 23/60 (38.3%) | 23/51 (45.1%) | 1,175 | 11 | 1,141 | 11–1,152 |

## Every verified target track

| Query | Camera / source clip / track ID | Cosine | All recorded times | Full two hours | ±15 minutes |
| --- | --- | ---: | --- | --- | --- |
| M00 | A1-CH1 / NVR_ch1_main_20261009170000_20261009180000 / 1743 | 0.916126 | #5 global · #1/401 on camera | #5 global · #1/401 on camera | #4 global · #1/230 on camera |
| M00 | A1-CH10 / NVR_ch10_main_20261009170003_20261009180000 / 743 | 0.792427 | #127 global · #2/207 on camera | #103 global · #2/207 on camera | #53 global · #1/119 on camera |
| M00 | A1-CH3 / NVR_ch3_main_20261009170001_20261009180000 / 2465 | 0.843122 | #41 global · #2/502 on camera | #36 global · #2/502 on camera | #20 global · #2/218 on camera |
| M00 | A1-CH4 / NVR_ch4_main_20261009170001_20261009180000 / 118 | 0.814479 | #89 global · #2/9 on camera | #71 global · #2/9 on camera | #39 global · #2/4 on camera |
| M00 | A2-D02 / D02_20261009164137 / 4228 | 0.503114 | #3,463 global · #51/874 on camera | #2,958 global · #37/625 on camera | #869 global · #7/156 on camera |
| M00 | A2-D04 / D04_20261009172105 / 468 | 0.801142 | #114 global · #3/714 on camera | #92 global · #1/525 on camera | #46 global · #1/111 on camera |
| M00 | A2-D07 / D07_20261009162820 / 4253 | — (1 available, 1 listed) | Fewer than two available crops | Fewer than two available crops | Fewer than two available crops |
| M00 | A3-CH1 / NVR_ch1_main_20261009170000_20261009180000 / 1640 | 0.862026 | #26 global · #1/420 on camera | #21 global · #1/420 on camera | #11 global · #1/136 on camera |
| M00 | A3-CH13 / NVR_ch13_main_20261009160003_20261009170006 / 12121 | 0.842074 | #43 global · #4/3,239 on camera | #38 global · #4/3,237 on camera | Outside ±15 min |
| M00 | A3-CH2 / NVR_ch2_main_20261009170000_20261009180000 / 2441 | 0.811548 | #92 global · #3/1,057 on camera | #74 global · #3/1,057 on camera | #40 global · #3/264 on camera |
| M00 | A3-CH3 / NVR_ch3_main_20261009170001_20261009180001 / 1726 | 0.922581 | #2 global · #1/1,014 on camera | #2 global · #1/1,014 on camera | #2 global · #1/251 on camera |
| M00 | A3-CH5 / NVR_ch5_main_20261009170002_20261009180002 / 1922 | 0.833730 | #54 global · #2/357 on camera | #46 global · #2/357 on camera | #27 global · #2/117 on camera |
| M00 | A3-CH7 / NVR_ch7_main_20261009170003_20261009180003 / 1196 | 0.932503 | #1 global · #1/173 on camera | #1 global · #1/173 on camera | #1 global · #1/75 on camera |
| M00 | A3-CH8 / NVR_ch8_main_20261009160002_20261009170003 / 23804 | 0.763295 | #200 global · #5/2,745 on camera | #169 global · #5/2,743 on camera | Outside ±15 min |
| M00 | A4-CH6 / NVR_ch6_main_20261009163000_20261009170002 / 3381 | 0.853115 | #33 global · #1/1,087 on camera | #28 global · #1/1,087 on camera | Outside ±15 min |
| M01 | A2-D07 / D07_20261009162820 / 1625 | 0.700082 | #2,209 global · #17/651 on camera | #1,905 global · #16/527 on camera | #559 global · #3/145 on camera |
| M01 | A3-CH1 / NVR_ch1_main_20261009160000_20261009170000 / 1706 | 0.723383 | #1,633 global · #24/420 on camera | #1,412 global · #24/420 on camera | #414 global · #8/99 on camera |
| M01 | A3-CH13 / NVR_ch13_main_20261009160003_20261009170006 / 814 | 0.685496 | #2,644 global · #235/3,239 on camera | #2,273 global · #235/3,237 on camera | Outside ±15 min |
| M01 | A3-CH13 / NVR_ch13_main_20261009160003_20261009170006 / 7384 | 0.714557 | #1,821 global · #154/3,239 on camera | #1,568 global · #154/3,237 on camera | Outside ±15 min |
| M01 | A4-CH10 / NVR_ch10_main_20261009163000_20261009170004 / 5907 | 0.757203 | #905 global · #10/1,818 on camera | #790 global · #10/1,817 on camera | #243 global · #4/595 on camera |
| M02 | A2-D08 / D08_20261009160023 / 2512 | 0.901568 | #4 global · #1/1,811 on camera | #2 global · #1/1,674 on camera | Outside ±15 min |
| M02 | A3-CH1 / NVR_ch1_main_20261009160000_20261009170000 / 1662 | 0.978232 | #1 global · #1/420 on camera | #1 global · #1/420 on camera | #1 global · #1/69 on camera |
| M03 | A2-D04 / D04_20261009163531 / 441 | 0.737710 | #689 global · #2/714 on camera | #619 global · #2/525 on camera | #148 global · #1/113 on camera |
| M03 | A3-CH3 / NVR_ch3_main_20261009160001_20261009170001 / 4412 | 0.887585 | #84 global · #7/1,014 on camera | #80 global · #7/1,014 on camera | #31 global · #5/244 on camera |
| M03 | A4-CH8 / NVR_ch8_main_20261009163000_20261009170003 / 1449 | 0.932918 | #13 global · #1/823 on camera | #13 global · #1/823 on camera | #6 global · #1/210 on camera |
| M04 | A2-D02 / D02_20261009151556 / 1408 | 0.939043 | #4 global · #1/874 on camera | Outside 16:00–18:00 | Outside 16:00–18:00 |
| M04 | A2-D02 / D02_20261009164137 / 895 | 0.935846 | #5 global · #2/874 on camera | #4 global · #1/625 on camera | #1 global · #1/116 on camera |
| M04 | A3-CH1 / NVR_ch1_main_20261009160000_20261009170000 / 1344 | 0.877307 | #30 global · #1/420 on camera | #27 global · #1/420 on camera | #16 global · #1/76 on camera |
| M04 | A3-CH1 / NVR_ch1_main_20261009160000_20261009170000 / 1815 | 0.810320 | #86 global · #3/420 on camera | #73 global · #3/420 on camera | #36 global · #2/76 on camera |
| M04 | A3-CH1 / NVR_ch1_main_20261009170000_20261009180000 / 664 | 0.874230 | #32 global · #2/420 on camera | #29 global · #2/420 on camera | Outside ±15 min |
| M05 | A3-CH3 / NVR_ch3_main_20261009170001_20261009180001 / 3866 | 0.869776 | #95 global · #6/1,014 on camera | #90 global · #6/1,014 on camera | #21 global · #1/229 on camera |
| M06 | A3-CH3 / NVR_ch3_main_20261009170001_20261009180001 / 1089 | 0.810905 | #473 global · #25/1,014 on camera | #424 global · #25/1,014 on camera | #118 global · #4/317 on camera |
| MR3-Q01 | C2-D04 / D04_20261009165354 / 797 | 0.874582 | #71 global · #4/437 on camera | #63 global · #4/308 on camera | #19 global · #1/93 on camera |
| MR3-Q01 | C3-D02 / D02_20261009164911 / 1951 | 0.926979 | #2 global · #2/694 on camera | #1 global · #1/535 on camera | #1 global · #1/126 on camera |
| MR3-Q02 | C2-D04 / D04_20261009165354 / 1621 | 0.864327 | #514 global · #17/437 on camera | #409 global · #17/308 on camera | #110 global · #5/88 on camera |
| MR3-Q03 | C2-D04 / D04_20261009174127 / 262 | 0.910188 | #20 global · #2/437 on camera | #17 global · #2/308 on camera | #13 global · #2/95 on camera |
| MR3-Q03 | C3-D02 / D02_20261009164911 / 5929 | 0.915063 | #12 global · #3/694 on camera | #10 global · #1/535 on camera | #9 global · #1/165 on camera |
| MR3-Q03 | C3-D02 / D02_20261009164911 / 5990 | 0.908657 | #25 global · #6/694 on camera | #21 global · #3/535 on camera | #16 global · #3/165 on camera |
| MR1-Q01 | C1-D02 / D02_20261009164856 / 1037 | 0.832850 | #165 global · #1/373 on camera | #154 global · #1/353 on camera | #66 global · #1/99 on camera |
| MR1-Q02 | A3-CH6 / NVR_ch6_main_20261009170002_20261009180002 / 6362 | 0.939239 | #44 global · #8/2,637 on camera | #40 global · #6/2,229 on camera | #10 global · #4/564 on camera |
| MR1-Q03 | A3-CH6 / NVR_ch6_main_20261009170002_20261009180002 / 9450 | 0.788967 | #84 global · #4/2,637 on camera | #74 global · #4/2,229 on camera | #24 global · #1/601 on camera |
| MR1-Q03 | C1-D02 / D02_20261009164856 / 3353 | 0.807389 | #61 global · #2/373 on camera | #51 global · #2/353 on camera | #16 global · #1/113 on camera |
| MR4-Q01 | A1-CH2 / NVR_ch2_main_20261009170000_20261009180000 / 1470 | 0.637391 | #628 global · #9/597 on camera | #554 global · #9/597 on camera | #162 global · #4/219 on camera |
| MR4-Q01 | A1-CH6 / NVR_ch6_main_20261009170002_20261009180000 / 1334 | 0.892286 | #1 global · #1/805 on camera | #1 global · #1/805 on camera | #1 global · #1/329 on camera |
| MR4-Q02 | A1-CH2 / NVR_ch2_main_20261009170000_20261009180000 / 3818 | 0.801544 | #161 global · #4/597 on camera | #144 global · #4/597 on camera | #54 global · #1/198 on camera |
| MR4-Q02 | A1-CH6 / NVR_ch6_main_20261009170002_20261009180000 / 3624 | 0.855519 | #34 global · #2/805 on camera | #31 global · #2/805 on camera | #8 global · #1/301 on camera |
| MR4-Q03 | A1-CH2 / NVR_ch2_main_20261009170000_20261009180000 / 5806 | 0.742724 | #258 global · #4/597 on camera | #215 global · #4/597 on camera | #58 global · #1/219 on camera |
| AC2-Q03 | B3-CH3 / NVR_ch3_main_20261009170002_20261009180000 / 8672 | 0.437081 | #11,332 global · #144/752 on camera | #9,248 global · #144/752 on camera | #2,164 global · #42/205 on camera |
| HQ1-Q01 | A2-D02 / D02_20261009164137 / 1396 | 0.912847 | #1 global · #1/874 on camera | #1 global · #1/625 on camera | #1 global · #1/145 on camera |
| HQ1-Q02 | A2-D02 / D02_20261009164137 / 3224 | 0.597347 | #1,720 global · #16/874 on camera | #1,534 global · #15/625 on camera | #511 global · #1/146 on camera |
| HQ1-Q03 | A2-D02 / D02_20261009173244 / 259 | 0.787843 | #1,379 global · #53/874 on camera | #1,237 global · #37/625 on camera | #272 global · #8/152 on camera |
| HQ2-Q01 | A3-CH3 / NVR_ch3_main_20261009160001_20261009170001 / 4089 | 0.829582 | #331 global · #20/1,014 on camera | #292 global · #20/1,014 on camera | #66 global · #11/246 on camera |
| HQ2-Q01 | A3-CH3 / NVR_ch3_main_20261009160001_20261009170001 / 4098 | 0.851084 | #216 global · #10/1,014 on camera | #191 global · #10/1,014 on camera | #41 global · #5/246 on camera |
| HQ2-Q03 | A3-CH3 / NVR_ch3_main_20261009170001_20261009180001 / 4479 | 0.684400 | #131 global · #1/1,014 on camera | #109 global · #1/1,014 on camera | #37 global · #1/216 on camera |
| HQ4-Q01 | C3-D02 / D02_20261009164911 / 2173 | 0.736985 | #3,490 global · #58/694 on camera | #2,951 global · #46/535 on camera | #922 global · #18/135 on camera |
| HQ4-Q01 | C3-D02 / D02_20261009164911 / 2328 | 0.900579 | #385 global · #22/694 on camera | #328 global · #18/535 on camera | #90 global · #6/135 on camera |
| HQ4-Q01 | C3-D02 / D02_20261009164911 / 2478 | 0.792287 | #2,271 global · #44/694 on camera | #1,912 global · #37/535 on camera | #578 global · #13/135 on camera |
| IG1-Q03 | A2-D02 / D02_20261009164137 / 3447 | 0.902663 | #28 global · #1/874 on camera | #27 global · #1/625 on camera | #11 global · #1/151 on camera |
| IG1-Q04 | A2-D02 / D02_20261009164137 / 3711 | 0.848996 | #113 global · #5/874 on camera | #92 global · #3/625 on camera | #24 global · #1/147 on camera |
| IG1-Q05 | A2-D02 / D02_20261009173244 / 806 | 0.611748 | #507 global · #31/874 on camera | #416 global · #23/625 on camera | #152 global · #18/159 on camera |

## Outputs

- [Visual contact sheet](Contact_Sheet.html) with top-10 lists and per-query cutoffs.
- [Track index](tracks.parquet) and [pooled embeddings](embeddings.npy). Join the Parquet embedding_row column to the NumPy row number. Crop paths are relative to the project root.
- [Index manifest](Index_Manifest.json), [crop selection audit](Selection_Audit.json) and [exact search results](Results.json).
