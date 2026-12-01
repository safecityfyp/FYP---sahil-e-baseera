# SafeCity hard-case frozen Re-ID comparison

The submitted review has 90 rows. Six query cars have a confirmed match and six have no match within the displayed galleries. Nine clean links and 72 candidate pairs remain after excluding four blurry crops, one partial crop and one mixed track. The mixed track's first-frame match remains in the review ledger. All 90 track keys were checked against 1,359 prior keys. A visual screen used 21 prior positive anchors. The closest old white-hatchback lookalike checked, MR3-Q02, differs from HQ4-Q01 in mirror color. A complete identity audit against the future training set remains open.

## One crop per track

| Frozen model | Rank-1 | mAP | Correct accepts | Wrong identity accepts | Accepts on six no-match queries | Cutoff |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Occurra | 5/6 | 93.98% | 5/6 | 1 | 1 | 0.6210 |
| CLIP-ReID | 6/6 | 96.76% | 5/6 | 0 | 0 | 0.6958 |

Both models used original crops and identical galleries. The cutoffs came from eleven earlier original-crop development galleries. For each model and view rule, the cutoff was the first 0.0001 increment above the highest wrong top score on those development galleries.

Occurra ranked the reviewed different vehicle HQ4-Q01-G04 above all three confirmed sightings for HQ4-Q01. Its score was 0.9549. Occurra also accepted HQ3-Q02-G04 on a no-match query at 0.7085. CLIP-ReID retrieved HQ1-Q03-G01 first but declined it at 0.6656.

## View aggregation

Eight queries had one visually checked similar-angle and one different-angle alternate. The fixed gallery used one crop per candidate. Three query cars had a match and five had no match. We compared one query crop, averaged similar angles, averaged different angles, and separate different-angle embeddings using the higher cosine.

All four rules ranked all three true matches first and accepted them for both encoders. Occurra accepted the same no-match lookalike under every rule. CLIP-ReID rejected all five no-match cases under every rule. This small subset leaves the effect of extra views on hard failures unresolved.

[Frozen inputs and identity scope](Frozen_Reviewed_Gallery.json) · [Scores and cutoffs](Frozen_Model_Results.json) · [Reviewed labels](../../Handoff/Hard_Query_Gallery/Reviewed_identity_links.json)
