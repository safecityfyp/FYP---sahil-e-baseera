# SafeCity query-angle comparison

Occurra and CLIP-ReID each scored the same 11 previously reviewed A1–A4 queries, including six with a match and five with no match in the defined galleries. Each run used 128 crops and 95 query-candidate pairs. Each candidate kept one fixed crop. The query used its first crop alone or the normalized mean of the first crop and one alternate. The second crop came from the same angle category or a different one. Existing manual labels were reused for six frames. Remaining selections were checked from the source crops. Crop size and quality vary across frames.

All configurations ranked the right vehicle first for 6/6 match queries. For each configuration, a retrospective cutoff existed that accepted all six correct matches and rejected all five no-match queries. These cutoffs describe this batch.

## Original CCTV crops

| Model | One crop | Two similar angles | Two different angles |
| --- | ---: | ---: | ---: |
| Occurra | 0.4191 | 0.4317 | 0.3877 |
| CLIP-ReID | 0.3929 | 0.4180 | 0.3969 |

The table shows the mean gap between the score of the true match and that of the closest wrong car on each positive query. Using a second crop from a similar angle gave the largest mean gap for both models. Different-angle averaging beat similar-angle averaging for none of Occurra's six matches and two of CLIP-ReID's six. Occurra's and CLIP-ReID's embedding passes took 1.16 and 1.46 seconds respectively on GPU 1, after model setup.

## Plate-masked comparison

| Model | One crop | Two similar angles | Two different angles |
| --- | ---: | ---: | ---: |
| Occurra | 0.4370 | 0.4435 | 0.4025 |
| CLIP-ReID | 0.3676 | 0.3872 | 0.3633 |

The plate-masked run used identical frames, with existing masks for primary crops and 22 checked alternate crops. The two model passes took 1.44 and 2.34 seconds after model setup. Masking tests the case where plate information is hidden. The original-crop results represent input as exported.

This development subset uses tracks that contain a suitable query triplet. It leaves out some hard examples, including the known main-entrance front-to-rear hatchback. It evaluates averaging two query views with a fixed single-view gallery. Approaches that retain multiple separate candidate views require a separate comparison. Use original crops by default for subsequent field-representative tests. Retain the checked masked comparison for research on appearance with plate text hidden.

[Original rankings](Original_Crop_Results.json) · [Masked rankings](Results.json)
