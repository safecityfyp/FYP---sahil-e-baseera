# Making unreadable plates readable: research and plan

21 Oct 2026. This is research only; no pipeline code has been changed.

## TL;DR

1. **Generic super-resolution (Real-ESRGAN etc.) is not the fix.** It makes plates look sharp but invents characters. A 2026 production test on gate-camera crops under 100 px got 0% exact match with and without Real-ESRGAN, and SR produced "confidently wrong" text ([WINK](https://www.wink.co/documentation/Neural-Super-Resolution-Pre-Filter-LPR-2026)).
2. **What wins on real low-res plates is "multi-frame + OCR trained on low-res data".** In the ICPR 2026 Low-Resolution LPR competition (269 teams, real LR plates, 5 frames per vehicle), the top 5 used very different architectures. Some used super-resolution and some didn't, but **every one exploited the multiple frames per vehicle** and trained on degraded low-res images. The winner reached 82.1% exact-match ([Laroca et al., arXiv 2604.22506](https://arxiv.org/pdf/2604.22506)).
3. **Your biggest asset is free: every vehicle track already contains its own HR/LR pairs.** The frames where a car is close give a readable label. The same car's far frames are the low-res training images. This is exactly how the ICPR 2026 dataset itself was built, so you can make a Pakistani low-res training set with almost no manual labelling.
4. **Super-resolution only pays off when it's plate-specific and OCR-guided**, trained on your own pairs, for example LCDNet (UFPR-SR-Plates), or the ICPR winner's joint SR+OCR teacher-student. Treat it as phase 3, not phase 1.

## 1. Why your crops fail

| Cause | Where it shows in your runs | Fix family |
|---|---|---|
| Too few pixels per character (plates 15 to 30 px tall at distance) | QS Chowk: 297 tracks, 1 plate. Reads like LWU577 / ISL44 / HGR2455 for one car | Read only at the closest frames, multi-frame fusion, and better cameras at choke points |
| OCR never trained on Pakistani plates | `cct-s-v2-global` region list has no Pakistan. Plates with the "ICT-ISLAMABAD" / "PUNJAB" strip, green Punjab tag and two-row bike plates confuse it (I111, H143 on bikes) | Fine-tune on PK data (real + synthetic) |
| Motion blur (slow shutter at dusk) | Low Laplacian sharpness on moving cars at A4-CH6 | Frame selection, alignment + fusion, camera shutter ≤ 1/500 s |
| HEVC compression at low bitrate | Blocky characters on far plates | Raise gate camera bitrate, and train OCR with compression artefacts |
| Oblique views (corner cameras) | Skewed plates on A4-CH6 and Japan exit | 4-corner plate keypoints + perspective warp (instead of today's rotation-only deskew) |
| Similar-character confusions (B/8, D/0, H/M, W/T) | BHT842 should be BHW842; LD879 vs LO979 for the same car | Logit-level fusion + layout-constrained decoding |
| String-level voting throws information away | Today we vote on decoded strings and per-character top-1 only | Sum full per-position probability vectors across frames before decoding |

## 2. What the state of the art does (2025 to 2026)

**ICPR 2026 Low-Resolution LPR competition, top 5** ([paper](https://arxiv.org/pdf/2604.22506)):

| Rank | Score | Key ideas |
|---|---|---|
| 1st, Korea Univ. | 82.13% | **Joint SR + OCR teacher-student**: the teacher sees HR, the student sees LR, with EMA. SR backbones HATFIR / MambaIRv2, OCR GP-LPR. **Sums logits over the 5 frames before decoding**, 3-model logit ensemble, masking augmentation |
| 2nd, Vietnam | 81.73% | **No SR.** STN alignment, SE-ResNet + Transformer + CTC, and a **learned per-frame quality attention** that fuses the 5 frames. HR images synthetically degraded (blur, noise, JPEG, downscale) to double the data. **Format-constrained decoding** |
| 3rd, Fudan (OpenOCR) | 80.17% | **No SR.** SVTRv2-AR scene-text recognizer pretrained on Union14M, 4 models × 5 frames, **character-level voting weighted by confidence** |
| 4th, Handong | 80.10% | MF-LPR² multi-frame restoration (each frame restored separately), DINOv2/v3 + ConvNeXtV2 features, test-time augmentation, position-wise ensemble |
| 5th, Vietnam | 79.83% | ViT per frame + **temporal transformer**, layout head, **quality-weighted fusion (sharpness/noise) + constrained beam decoding**, synthetic LR from HR |

The organisers' conclusion: no single architecture dominates. The consistent winners are **multi-frame use** and **respecting the plate layout**, and calibrated confidence matters for human review.

**ICIP 2026 XLPSR (plates 12 to 20 px, French)** ([arXiv 2607.08896](https://arxiv.org/pdf/2607.08896)). Rank the frames by Laplacian sharpness, **ECC affine-align and average them into one fused crop**, then HAT ×4 SR on 6 views, then PARSeq + CLIP4STR. The vote is **per-position soft-max weighted (2:1)**, and the system **abstains when confidence < 0.33**. They also trained on **200 K synthetic plates** degraded with a BSRGAN-style pipeline.
- In that extreme 12 to 20 px regime, SR was the largest single gain: 7.27 → 9.27 wECR.
- Adding a third recogniser with a different decoder family (CTC) made results worse.
- Hard format constraints during voting also hurt slightly. They used a soft correction instead.
- Speed was 1.7 s per vehicle on an RTX 3090, so it's for offline/forensic use, not live.

**Super-resolution benchmarks.** On UFPR-SR-Plates (10 K tracks), recognition went from 1.7% on LR to 31.1% with LCDNet SR, and **44.7% when fusing OCR from 5 SR frames**. LCDNet is a GAN with an **OCR discriminator and layout-aware loss**; generic Real-ESRGAN and SR3 scored lower ([arXiv 2505.06393](https://arxiv.org/abs/2505.06393), [code/data](https://github.com/valfride/UFPR-SR-Plates/)). Text-SR work (TSRN on TextZoom) finds that sharper images often give only marginal OCR gains, and that Real-ESRGAN fails on severely degraded characters ([arXiv 2303.14726](https://arxiv.org/pdf/2303.14726)). Diffusion restoration with character guidance (CharDiff-LP, [arXiv 2510.17330](https://arxiv.org/pdf/2510.17330)) is promising but far too slow for 118 live cameras.

**Synthetic data.** A January 2026 benchmark of 16 OCR models on 12 datasets found that "massive" synthetic data substantially boosts both in-dataset and cross-dataset accuracy, comparing template, character-permutation and GAN generation ([arXiv 2601.07671](https://arxiv.org/html/2601.07671v1)). DashCop (2025) used templates + character masks + noise/blur for two-wheeler plates ([arXiv 2503.00428](https://arxiv.org/pdf/2503.00428)).

## 3. Recommended plan for your system

Ordered by accuracy gain per unit of effort. Real-time cost is per vehicle, not per frame.

### Phase 1: no training, about 1 to 2 days of code (big, cheap wins)

1. **Logit-level multi-frame fusion.** Read the raw `(slots × 37)` probability matrix from the fast-plate-ocr ONNX output instead of the decoded string. Sum log-probs over the best K frames, weighted by quality (plate height × sharpness × detector confidence), then decode once. This is what the 1st and 5th place teams do. Cost: free.
2. **Layout-constrained decoding.** Run a small beam search over the fused matrix with Pakistani grammars (`L{2,3}-D{2,4}`, `L{3}-YY-D{1,4}`, bike `L{3}/D{3,4}`, govt `G?-…`), and pick the best-scoring valid string. Use it as a soft prior, not a hard filter: XLPSR found hard filters slightly harmful. This replaces today's post-hoc O→0 substitutions.
3. **Align and fuse the best frames (ECC affine) into one extra "fused" crop per vehicle.** It averages noise and compression blocks without hallucinating, and gets OCR'd as one more view. Cost: about 5 ms CPU per vehicle.
4. **Best-frame gating + abstention.** OCR only the top 5 to 8 sharpest and largest crops per vehicle. Below a calibrated probability, output `?` for that character and mark it `review` instead of guessing. Report the "confidence gap" as a metric, as ICPR did.
5. **Text-band crop for PK plates.** Use horizontal projection profiles to cut off the "ICT-ISLAMABAD" / "PUNJAB" strip and the green Punjab tag before OCR, so the model sees only the registration line(s).
6. **4-corner rectification.** Add plate keypoints (YOLO-pose with 4 points, fine-tuned on about 500 labelled plates) and use a proper perspective warp for corner cameras.

### Phase 2: fine-tuning with almost free labels (the biggest accuracy jump)

7. **Auto-labelled PK dataset from your own tracks.**
   - For each vehicle, take the closest 3 to 5 frames where the fused read is confident. That's the label.
   - Attach it to all of that track's far, blurry crops. Those are the LR training images.
   - A human only checks one label per vehicle. A few hours of guard footage per camera yields thousands of LR/HR pairs, including bikes.
8. **Synthetic Pakistani plates (50 K to 200 K).**
   - Render templates for ICT, Punjab, Sindh, KP, Balochistan, GB/AJK, govt and two-row bike plates, with the real fonts, header strips and colours.
   - Apply a **BSRGAN / Real-ESRGAN second-order degradation pipeline** (random blur, noise, downscale, JPEG/HEVC-like compression, motion blur, perspective, glare), weighted towards the "very hard" end as in XLPSR.
   - Albumentations can do most of this. This degradation recipe is the part of Real-ESRGAN that actually helps, as training data rather than as an inference step.
9. **Fine-tune two recognisers and ensemble them 2:1.**
   - (a) `fast-plate-ocr` CCT-S. It's already in the pipeline, has a training CLI, and is under 1 ms per plate.
   - (b) **PARSeq-S**, or SVTRv2 from OpenOCR, used by the 3rd place team, pretrained on Union14M and fine-tuned on 7 + 8.
   - Keep both in the same decoder family, or vote at the per-position probability level.
   - Train with masking augmentation, focal loss / label smoothing and EMA, as the ICPR and XLPSR winners did.
   - Cost: about 2 to 5 ms per plate on a T4.
10. **Multi-frame recogniser (optional).** A small temporal transformer or quality-attention fusion over 5 aligned crops, as the 2nd and 5th place teams did. This replaces hand-written voting with a learned fusion.

### Phase 3: plate-specific super-resolution (only for the far/forensic cases)

11. **Train an OCR-guided LP-SR model on your own LR/HR pairs from step 7.** Options:
    - LCDNet / LPSRGAN-style, with an OCR discriminator and layout loss.
    - The ICPR winner's **joint SR + OCR teacher-student**, the most effective option.
    - Lightweight backbones (SwinFIR / HATFIR-small, MambaIRv2-light) at 32×96 → about 5 to 15 ms per plate.
    - Run it only on vehicles whose best plate is under about 25 px tall, and always OCR both the SR view and the original, so the SR can't override a clean read.
12. **Offline re-check of `review` events** with a heavy stack (HAT ×4 + PARSeq + CLIP4STR, or a VLM such as Qwen2.5-VL) at 1 to 3 s per vehicle. That's fine for forensic search and for guard review, but not for 118 live streams.

### What I would not do

- Generic Real-ESRGAN / GFPGAN on every crop. It costs GPU and makes errors look confident.
- Diffusion restoration in the live path. It's too slow, and hallucination is the risk to manage.
- Adding many unrelated OCR models to a vote. Diversity beats size, and mismatched decoders add noise (XLPSR).

## 4. Camera-side fixes (cheapest of all at the gates)

- Plate width ≥ 100 to 130 px at the read point, with zoom set for that lane
- Shutter ≤ 1/500 s at the gates, and IR at night
- Higher bitrate on the gate streams (H.265 at about 4 to 6 Mbps at 1440p) to reduce block artefacts
- Mount at 3 to 5 m with < 30° vertical angle. Overview cameras like QS Chowk should not be counted as ANPR cameras.

## 5. How to measure it

- **Hand-label one test set** of 200 to 300 vehicles across the 3 gate videos, including about 50 bikes.
- **Track-level exact match** (ICPR "Recognition Rate"): the share of labelled vehicles whose final plate string is exactly right.
- **Character error rate.**
- **Confidence gap:** mean confidence on correct reads minus mean confidence on wrong reads.
- **Review rate:** the share of events flagged for a human.
- **Rule for every change:** compare it against this test set. Ship it only if exact match goes up without the review rate rising sharply.
