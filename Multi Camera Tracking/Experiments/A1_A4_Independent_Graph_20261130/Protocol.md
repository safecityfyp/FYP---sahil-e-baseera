# Independent multi-camera graph evaluation

30 November 2026

This review establishes which physical vehicles appear in fixed galleries spanning multiple cameras. It supports a paired comparison of plate-masked Occurra scores with and without the graph and travel-time prior.

| Query group | Query camera | Candidate cameras |
| --- | --- | --- |
| Japan Gate | A2 D04 | A2 D02, A1 CH6, A3 CH5 |
| A Chowk | A3 CH2 | A3 CH3, A4 CH2, A3 CH13 |
| Graveyard | A1 CH3 | A1 CH6, A1 CH1, A3 CH1 |
| Main entrance | A4 CH2 | A4 CH8, A4 CH10, A3 CH8 |

Each group has six queries across three fixed time bins. Each query has nine candidate tracks. For each destination camera, two candidates come from the closest available raw timestamps within five minutes, and one is sampled reproducibly from a wider two-to-nine-minute interval. Source crop dimensions and earlier track use determine eligibility. The selector uses no Re-ID similarity scores or graph-based travel windows. Time sampling favors nearby footage, and close candidates are more likely to come from cameras with usable recording overlap. The sample estimates behavior on these defined galleries.

The review uses the original crops and recording offsets so identity can be checked visually. Reviewers mark every match, flag mixed tracks and unusable crops, and mark no match after reviewing the retained gallery. Use Uncertain when a plausible lookalike cannot be resolved. The selection rules exclude previously shown and previously scored key tracks and nearby Cultus reference sightings. The same physical vehicle can receive new IDs, so audit repeat passages across review rounds before using groups as an identity-disjoint test.

## After the review

1. Reconcile the CSV to the frozen manifest. Check doubtful positives against source footage, flag tracker identity switches and group confirmed fragments and repeat sightings. Record no-match judgments against the retained gallery for each query.
2. Mask visible or suspected plates and CCTV text and freeze the selected crops. Hold unresolved queries out of the primary metrics. Keep query views, candidate sets and ordering tie-breaker fixed across the two methods.
3. Compare Occurra against the existing graph prior with its fixed maximum bonus of 0.035. Report rank-1 and top-3 on match-present queries, false accepts on verified no-match queries, and accepted wrong identities on match-present queries. Use a separate calibration sample before choosing a deployment cutoff. Report any threshold sweep on this review batch as descriptive.

[Blind review](../../Handoff/A1_A4_Independent_Graph/SafeCity_A1_A4_Independent_Graph_Review.html) · [Frozen manifest](../../Handoff/A1_A4_Independent_Graph/Review_manifest.json) · [Selection script](build_independent_graph_review.py).
