# Cross-site challenge and held-out test rule

1 December 2026

Occurra alone ranked the verified vehicle first for 8 of 8 cross-site matches. The graph prior reduced that to 7 of 8. At a cutoff that rejected all known wrong results in the two multi-camera calibration batches, each method accepted 3 of the 8 challenge matches. Occurra alone is the selected method for the held-out evaluation.

| Challenge result | Occurra | Occurra with graph |
| --- | ---: | ---: |
| Correct first result | 8/8 | 7/8 |
| Correct result in top three | 8/8 | 8/8 |
| Mean average precision | 100% | 91.67% |
| Correct accepts at the frozen cutoff | 3/8 | 3/8 |
| No-match false accepts at the frozen cutoff | 0/6 | 0/6 |
| Wrong first-result accepts on match-present queries | 0/8 | 0/8 |

The 56 new review rows contained 54 usable different-vehicle tracks and two mixed tracks at A3 CH8. Earlier confirmed links supplied eight positives. All six previously no-match queries still had no match in their expanded, retained galleries. The comparison used 14 queries, 90 candidates, 50 existing masked inputs and 54 new crop inputs. Of the new crops, 49 received masks over visible or suspected plates or CCTV text. [Archived review](../../Handoff/A1_A4_Cross_Site_Challenge/SafeCity_A1_A4_Cross_Site_Challenge_Review.csv) · [Verified labels](../../Handoff/A1_A4_Cross_Site_Challenge/Reviewed_identity_links.json) · [Frozen inputs](../../Handoff/A1_A4_Cross_Site_Challenge/Frozen_Masked_Manifest.json).

## Frozen evaluation rule

For each method, the rule uses the first 0.0001 increment above the highest incorrect first-result score across the challenge and the earlier 24-query multi-camera batch. Incorrect includes both a top result for a no-match query and a wrong first result when the true match is present. The selected rule uses **Occurra cosine ≥ 0.8849**. The fixed graph comparator uses its existing 0.035 maximum bonus and a combined-score cutoff of 0.9007. Both methods accepted six of the 11 correct matches in the earlier multi-camera batch and rejected all 13 no-match queries there. These are calibration counts. The batches share some identities. [Frozen rule and calibration counts](Held_Out_Test_Rule.json) · [Per-query scores and curves](Results.json).

The strongest incorrect first result in the calibration batches was CS02-05. The reviewer identified it as the same model and color with a different plate. Its Occurra score was 0.88488 and the graph raised it to 0.90063. For CS07, two lookalikes with better timing moved above the verified same vehicle. The confirmed sighting, about ten minutes earlier by raw timestamps, dropped from first to third. This is the cross-site failure obscured by a top-three-only metric.

The earlier **single-destination** set serves as a stress check outside the cutoff calculation. At cosine 0.8849, Occurra accepted 3 of 7 verified matches and falsely accepted 2 of 38 reviewed no-match queries. That result and the low challenge acceptance support using this cutoff as a fixed comparator for the held-out test. A deployment decision needs performance on new identities under the intended gallery size and lighting conditions.

Use the frozen rule unchanged on a separately reviewed held-out set, with wider galleries and more cross-site positives and lookalike negatives. Record false accepts, missed correct matches and the time to results on recorded streams. [Sampling protocol](Protocol.md) · [Reproduction script](calibrate_challenge.py).
