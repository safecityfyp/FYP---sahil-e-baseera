# A3-CH4 cross-camera Re-ID search — 3 December 2026

## Request and method

The supplied screenshot shows a maroon Toyota Passo in A3-CH4 at the burned-in time 17:45:24 on 9 October 2026. Its locked YOLO26m/TrackTrack source is `NVR_ch4_main_20261009170001_20261009180001`, track 2914. The best indexed crop is estimated at 17:45:26. The approximately two-second discrepancy is a reminder that filename-plus-video-PTS time and burned-in camera time differ.

Four A3-CH4 car tracks were queried against the existing frozen Occurra ONNX all-NVR index. Each index vector averages two L2-normalized crops, then is L2-normalized. Search uses exact cosine similarity. All other A3-CH4 tracks were excluded. Each query searched 54,870 other-camera car tracks from the 12 extracted A/B/C NVRs; ±60-second galleries held 918–1,017 tracks, and ±5-minute galleries held 4,516–4,915. No new detector, tracker, model inference, extraction or long benchmark was run.

## Leading visual links

| A3-CH4 query | Cross-camera lead | Time difference | Cosine | Rank in ±60 s | Global rank | Visual reading |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| Maroon Toyota Passo, track 2914, 17:45:26 | A3-CH6 track 11784 | +6.7 s | 0.921 | 1 | 1 | Strong same-vehicle candidate: body, color, wheels and side trim agree. |
| Silver Honda City, track 2144, 17:35:55 | A3-CH1 track 1821 | −10.6 s | 0.903 | 3 | 46 | Strong same-vehicle candidate: shape, green plate, windshield items and occupants agree. |
| White Kia Sportage, track 605, 17:11:01 | A2-D06 track 576 | +13.2 s | 0.957 | 1 | 7 | Strong same-vehicle candidate: front, wheels and blue plate agree. A3-CH6 track 2739 at +6.3 s, cosine 0.917, is another likely sighting. |
| White compact 4x4, track 2936, 17:46:47 | A3-CH6 track 12099 | +7.2 s | 0.947 | 1 | 1 | Strong same-vehicle candidate: body kit, roof rails and occupant are consistent. |

These are analyst visual assessments of the displayed crops, not user-verified ground truth. The CSV has blank verdict fields for manual review.

The Passo has additional plausible earlier sightings: C2-D08 track 1694 at −148.7 s (cosine 0.851, rank 2 within ±5 min), C2-D06 track 1893 at −115.8 s (0.783, rank 3), and C3-D01 track 5841 at −147.2 s (0.742, rank 4). The views look compatible with the same Passo, but plate detail and camera clock offsets require review before treating these as a trajectory.

## Camera-link evidence

Across the 179 indexed A3-CH4 car tracks in this one-hour clip, 73 have an A3-CH6 candidate at +3 to +15 seconds with cosine ≥0.85. Twenty have an A2-D06 candidate at +5 to +25 seconds at that threshold. Only one has an A3-CH1 candidate at −20 to −5 seconds at that threshold: the silver City above. These are **unreviewed candidate counts**, not counts of true vehicle transitions. Repeated clear examples make A3-CH4 → A3-CH6 a strong empirical link for this recording. The A3-CH1 → A3-CH4 hypothesis has one compelling example so far and needs more manual checks.

The survey map does not place A3-CH4 (`CP IP Cam`) at a known physical site. It labels A3-CH6 (`IPC`) as a roundabout with low location confidence, and maps A3-CH1 (`R S 1`) to S36 with high confidence. Do not convert the observed time gaps directly into road travel times or fixed graph edges until channel locations and clock offsets are checked.

## Retrieval caution and review files

Cosine is not calibrated Re-ID confidence. For the Passo, a red hatchback in A3-CH3 at +9.9 seconds scores 0.672 but is visibly a different make/model. Conversely, global ranks 3–4 for the Passo are maroon lookalikes from about 26–39 minutes earlier. Time gating and human review are therefore valuable.

- `Key_Links.png`: the four leading pairs at full review size.
- `A3_CH4_ReID_Review.html`: self-contained query/candidate visual sheet with ±60-second top ten, ±5-minute leads and global top five for each query.
- `A3_CH4_ReID_Review.csv`: 70 unique candidate rows with source track keys, estimated times, score/ranks, crop paths and blank verdict fields.
- `search.py`: reproduces index search, ranks and HTML/CSV generation using the existing index.
