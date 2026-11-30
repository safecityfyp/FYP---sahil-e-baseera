# Cross-site lookalike challenge

1 December 2026

The earlier independent test had 11 verified match queries, with eight matches between cameras at the same site. The challenge reuses eight verified matches across distinct mapped sites and six queries that had no match in their previous galleries. Every query has candidates at three or more mapped sites. Each gallery contains two previously reviewed different vehicles and four new candidates. Eight galleries also contain the previously verified match. The challenge requires 56 new judgments and reuses 36 existing candidate judgments and 50 existing mask files.

The new candidates come from two additional cameras at different sites. On each camera, choose one from near and one from farther away in raw recording time. The default absolute time bands are 0–150 seconds and 150–540 seconds. Two near bands extend to 270 seconds where no fresh crop met the default criteria. Among up to 16 size-eligible samples per camera and time band, the existing coarse crop-color and aspect comparison chooses a candidate. This intentionally increases visual similarity. It uses no learned Re-ID embeddings and no graph travel window.

Use previously reviewed tracks as visual references. Mark a new candidate as the same vehicle, different, or uncertain, and flag mixed or unusable tracks. A query that previously had no match may gain one in this expanded gallery. The expanded gallery has verified no-match status only once the retained candidates are all resolved as different. Accepted same-vehicle pairs receive reusable identity links for later evaluation.

## How this leads to a stopping point

1. Reconcile the new labels, keep ambiguous or mixed tracks out of primary scoring, and group repeat passages. Reuse approved masks for the prior images and mask the newly retained crops. This challenge is development and calibration data because its query identities and most of its true matches were already scored.
2. Compare Occurra and Occurra with graph scoring using the same candidate galleries and fixed graph weight. Report both correct-match retrieval and false accepts. Use calibration data to propose a cutoff and decide whether the graph earns a place in the first replay. A no-match or ambiguous result stays available to the operator.
3. Freeze the operating rule and evaluate once on a separate gallery with identities reserved from calibration and training. Include more cross-site matches, same-model lookalikes and verified no-match examples. The goal is an unbiased measurement with counts and uncertainty suitable for the paper. Record ranking metrics and false accepts at the frozen cutoff.
4. Replay the chosen setup on recorded streams and measure end-to-end latency and throughput for an authorized pilot. Close routine review once the held-out evaluation is complete. Continue manual work for targeted errors and for new data needed by a separate local fine-tuning experiment.

[Targeted review](../../Handoff/A1_A4_Cross_Site_Challenge/SafeCity_A1_A4_Cross_Site_Challenge_Review.html) · [Frozen review manifest](../../Handoff/A1_A4_Cross_Site_Challenge/Review_manifest.json) · [Selection script](build_cross_site_review.py).
