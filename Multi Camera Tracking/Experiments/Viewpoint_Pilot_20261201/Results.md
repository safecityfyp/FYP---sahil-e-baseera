# SafeCity viewpoint pilot

The 24 earlier reviewed A1–A4 queries include 11 with a known match and 13 with no match in their defined galleries. The comparison uses 208 retained candidate tracks and 454 original crops from 232 tracks. A second crop is available for 222 tracks. The checkpoint and gallery are fixed across rules. Graph timing is absent from this run.

| Occurra scoring rule | Rank-1 on match queries | Highest score on a no-match query | Correct accepts at zero observed errors |
| --- | ---: | ---: | ---: |
| First crop | 11/11 | 0.7436 | 10/11 |
| Maximum cosine across up to two crops per track | 11/11 | 0.7915 | 9/11 |
| Cosine between normalized averages of up to two embeddings | 11/11 | 0.7394 | 10/11 |

The acceptance column selects a cutoff for each rule retrospectively on this development gallery. It counts only cutoffs with zero wrong top-result accepts and zero accepts on no-match queries. Original crops can show plates. The frozen plate-masked cutoffs were set on different data and were not applied.

The verified main-entrance hatchback match IG4-Q03 ↔ IG4-Q03-G03 scored 0.7150 with one crop, 0.7150 with maximum cosine and 0.7306 with average embeddings. Its score fell below the highest no-match score for all three rules. The verified IG3-Q03 ↔ IG3-Q03-G08 match rose from 0.8590 to 0.9358 with average embeddings.

Local Qwen suggested angles on 20 crops covering five verified pairs. The reviewer agreed with all 20 broad suggestions. Seven of the ten tracks had the same broad angle on both crops. The follow-up should choose genuinely different angles within a track when available, mask plates on every test crop, and evaluate on separate physical vehicle identities.

[Viewpoint review](../../Handoff/Viewpoint_Review/SafeCity_Viewpoint_Review.html) · [Ranking data](Results.json) · [Qwen suggestions](Viewpoint_Suggestions.json)

## Detailed viewing angles

The same local Qwen3-VL-2B classified all 20 crops using straight-on, broadside and end-plus-flank labels. Left and right refer to the vehicle with the observer seated facing forward. When the detailed answers were collapsed back into the three broad categories, 17 of 20 agreed with the reviewer. Three previously reviewed side crops were called front plus left side. Near-boundary crops need a consistent human rule about how much of each end is visible.

In six horizontal mirror checks on rear and side crops, three predictions preserved the end and swapped the visible flank. Two repeated the same flank label and one changed to rear only. This measures geometric consistency for a small subset. The detailed review hid Qwen suggestions by default.

The returned human review agreed with 5 of 20 exact detailed predictions and 13 of 20 after merging vehicle left and right. The broad agreement remains 17 of 20. The recode uses front only, front plus side, side only, rear plus side, rear only and uncertain. It preserves a different angle between the two crops in six of ten tracks, compared with three when using broad labels. These counts rescore existing predictions. No new simplified prompt was run. [Reviewed viewpoints](../../Handoff/Viewpoint_Review/Reviewed_viewpoints.json)

[Detailed review](../../Handoff/Viewpoint_Review/SafeCity_Detailed_Viewpoint_Review.html) · [Detailed local results](Detailed_Viewpoint_Results.json)
