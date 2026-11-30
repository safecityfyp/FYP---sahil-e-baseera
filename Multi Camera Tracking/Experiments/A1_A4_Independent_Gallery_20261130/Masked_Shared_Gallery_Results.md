# SafeCity masked shared-gallery Re-ID

30 November 2026

Occurra led the appearance comparison with 7 of 7 correct first ranks. Its score ranked several different cars above true matches from other queries. At the cutoff that retained the most correct first ranks while rejecting all 38 reviewed no-match queries, Occurra accepted 3 of the 7 correct matches.

| Method | Rank-1 | Rank-5 | mAP | Match-presence AUROC | Correct first ranks accepted at 0/38 no-match accepts |
| --- | ---: | ---: | ---: | ---: | ---: |
| Occurra | 7/7 | 7/7 | 100.00% | 0.895 | 3/7 |
| CLIP-ReID | 5/7 | 7/7 | 82.14% | 0.876 | 2/7 |
| CLIP-ReID + Occurra rank fusion | 6/7 | 7/7 | 92.86% | 0.615 | 0/7 |
| Frozen DINOv3 ViT-S/16 | 3/7 | 3/7 | 41.51% | 0.831 | 1/7 |

Rank-1 and rank-5 count queries with a verified match within the first one or five results. Mean average precision also accounts for queries with more than one verified gallery match. Match-presence AUROC uses each query's highest score and all 45 resolved queries. The cutoff of each method was selected retrospectively on this sample for the last column. The full results also distinguish accepted wrong identities on match-present queries from false accepts on no-match queries. Use an independent calibration set before selecting an operational cutoff.

## Data and methods

| Query camera | Gallery camera | Resolved queries | With matches | No match in gallery | Gallery tracks |
| --- | --- | ---: | ---: | ---: | ---: |
| A1 CH3 | A3 CH1 | 13 | 5 | 8 | 21 |
| A2 D04 | A3 CH5 | 16 | 0 | 16 | 22 |
| A4 CH2 | A3 CH3 | 16 | 2 | 14 | 24 |
| Total | | 45 | 7 | 38 | 67 |

The 7 match-bearing queries had 8 verified links. The run held T1-Q10 for an unresolved lookalike, T1-Q14 for crop quality and T1-Q15 for an unresolved alternate. Two flagged gallery tracks were excluded. The frozen manifest records those decisions and the source, mask coordinates and hash for each image. One native crop per track gave 112 shared inputs. Visible or suspected plates were masked in 81 images and CCTV text was masked in 3. All methods ranked the same 1,009 candidate pairs. [Frozen manifest](../../Handoff/A1_A4_Independent_Gallery/Frozen_Shared_Gallery_Manifest.json) · [Reviewed labels](../../Handoff/A1_A4_Independent_Gallery/Reviewed_identity_links.json).

The vehicle-specific checkpoints were CLIP-ReID ViT trained on VeRi and the Occurra SigLIP2 NaFlex vehicle encoder. The Category B reference was the general pretrained DINOv3 ViT-S/16 with its weights frozen and no local identity head. Each encoder ran separately and scored normalized embeddings with cosine similarity. Fusion ranked candidates by the equally weighted sum of `1/(60 + rank)` from each vehicle encoder. When the two encoders agree on their first choice, the fused top score saturates, including for several verified no-matches. Local fine-tuning was outside this run. [Runner](run_masked_shared_gallery.py) · [Checkpoint hashes, rankings and threshold sweep](Masked_Shared_Gallery_Results.json).

The gallery was built without the tested model rankings, but some identities were used in subsequent discovery. Excluding two prior discovery seeds and one corroborated repeat removes two match queries and one no-match query. Rank-1 on the five remaining match queries was 5/5 for Occurra, 4/5 for fusion, 3/5 for CLIP-ReID and 1/5 for frozen DINOv3. This sensitivity check covers the identified overlap. A larger identity-disjoint test is still needed for the paper.

## Lookalikes and travel-time check

Occurra scored the strongest reviewed lookalike at 0.8945 cosine (T3-Q15 against T3-G06). It scored the correct first result for T3-Q11 at about 0.571. The original review established the different identities, and the model saw the plate-masked crops. [Masked T3-Q15 crop](../../Handoff/A1_A4_Independent_Gallery/Masked_Shared_Gallery/T3-Q15.png) · [Masked T3-G06 crop](../../Handoff/A1_A4_Independent_Gallery/Masked_Shared_Gallery/T3-G06.png).

Four of the eight verified links fell outside the graph's minimum-to-soft-maximum travel window when checked against absolute gaps from the raw filename-plus-video timestamps. Those gaps include a repeat sighting about 13 minutes later and can also reflect camera clock offsets. This is a raw-time diagnostic. Every query in this run had a single destination camera, which gives a camera-topology term the same value for every candidate in that query. Compare graph-assisted and appearance-only ranking on a gallery with several destination cameras after checking camera clocks and passage direction. The verified five-camera Alto and mapped Cultus provide starting references. Use A2 D04 as an exit-direction cue once the direction of each relevant passage has been confirmed.
