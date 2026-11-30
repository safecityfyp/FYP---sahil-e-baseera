# A1–A4 masked cross-NVR Re-ID comparison

30 November 2026 · Naval Anchorage

Six car queries, six verified matches and 20 reviewed different-vehicle candidates. Each query had two to five candidates in a single destination camera on another NVR. Both frozen checkpoints used their existing transforms on the same 32 native crops prepared with plate masks where needed. Timing helped nominate candidates. Ranking used cosine similarity of normalized embeddings. The run used the existing weight files on GPU 1 (RTX 5070 Ti). [Prepared inputs](../../Handoff/A1_A4_Cross_NVR_Expansion/Appearance_Development_Manifest.json) · [Per-candidate scores, settings and hashes](Masked_View_Benchmark.json)

| Model | Correct first | Correct within top two | mAP |
| --- | ---: | ---: | ---: |
| Occurra SigLIP2 NaFlex 512d | 6/6 | 6/6 | 100.00% |
| CLIP-ReID ViT-B/16 | 4/6 | 6/6 | 83.33% |
| Random order, expected | 25.83% | 51.67% | 51.63% |

Each query had one verified match, so mAP here equals mean reciprocal rank. All 52 candidate rankings across both models were independently checked against the prepared manifest and aggregate metrics were recomputed.

## Where the rankings differed

| Query | CLIP-ReID | Occurra | Crops |
| --- | --- | --- | --- |
| XN21 | True match second. A different dark sedan placed first. | True match first. | [Dusk query](../../Handoff/A1_A4_Cross_NVR_Expansion/Appearance_Development/XN21.png) · [Verified match](../../Handoff/A1_A4_Cross_NVR_Expansion/Appearance_Development/XN21-02.png) · [CLIP distractor](../../Handoff/A1_A4_Cross_NVR_Expansion/Appearance_Development/XN21-01.png) |
| XN23 | True match second. A different white sedan placed first. | True match first. | [Rear query](../../Handoff/A1_A4_Cross_NVR_Expansion/Appearance_Development/XN23.png) · [Verified front match](../../Handoff/A1_A4_Cross_NVR_Expansion/Appearance_Development/XN23-05.png) · [CLIP distractor](../../Handoff/A1_A4_Cross_NVR_Expansion/Appearance_Development/XN23-02.png) |

Occurra nominated all six verified matches from the original crops. CLIP-ReID also nominated four of those matches. The masked comparison shows what happened on these selected cases. The six shortlists cannot estimate general Re-ID accuracy or false accepts. All six contain a match and are drawn from only three NVR pairings. Keep both models for a separately selected held-out comparison with a larger shared gallery and documented no-match queries. No model training or threshold tuning was performed.

## Reproduce

From the project directory, run the experiment runner with the pinned SafeCity environment.

    & '.\.ModelForRun\.venv\Scripts\python.exe' '.\Experiments\A1_A4_Cross_NVR_Expansion_20261130\run_masked_benchmark.py'
