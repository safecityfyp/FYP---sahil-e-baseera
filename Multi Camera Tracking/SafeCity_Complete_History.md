# SafeCity vehicle re-identification
## Complete project history through 2 December 2026

**Project.** Naval Anchorage CCTV vehicle re-identification for a university research project and a future live CCTV deployment.

**Status at this cutoff.** The locked extraction pipeline has processed and verified **247 recordings from all 12 A, B and C recorders**, producing **425,198 original JPEG crops**, **115,299 exported clip-local tracks** and **3,795,442 sampled frames**. Physical-identity review has produced verified examples across cameras and NVRs. The project has compared frozen encoders, tested a road-graph prior and trained a first local Cat B head. The latest hard gallery favored CLIP-ReID. A final identity-disjoint model comparison, end-to-end replay and a live CCTV pilot remain pending.

| Period | Project milestone |
| --- | --- |
| Early A1 work, documented 22–27 November | Legacy crop export, grey Cultus reference, CH3–CH10 connector and full-view retrieval. |
| 29 November | External and early local frozen benchmarks informed the shortlist. A1 detector and tracker trials led to the paired full runs and the locked crop recipe. |
| 30 November | Finished A2–A4 extraction, collected cross-NVR labels and ran frozen retrieval, multi-camera discovery and initial graph tests. Produced the supervisor snapshot. |
| 1 December | Completed B and C extraction, tested the graph on independent and cross-site galleries, reviewed main-road identities, compared viewpoints and hard galleries, and trained the first Cat B head. |
| 2 December | Built the six-recorder Occurra index, then extended it to all 12 NVRs and ran top-10 retrieval for 26 reviewed car groups. |

## 1. How the project started

The original question was whether a vehicle seen in one CCTV camera could be found again in another, including when the next camera sees its opposite end. The long-term deployment would let an operator search by example and use road topology and passage times to find likely sightings. Predicting where a car will go next is a later task that needs direction, clock alignment and observations of route choices.

A friend's report supplied an earlier pipeline design. It detected vehicles with YOLO11, associated detections within a camera and compared normalized CLIP-ReID and FastReID embeddings. Combining those embeddings with multipliers 1.0 and 0.7 yields about **67% CLIP-ReID and 33% FastReID** in cosine score space. That combination compares learned visual features. Color, make, model, trim and plates can influence those features implicitly. There was no separate measured color or make-model vote in the reproduced ensemble. The friend supplied methodological context. SafeCity collected its own results and labels.

The first project plan was to compare an existing DINOv2 index with a trained vehicle model such as TransReID, gather locally verified identities, adapt the strongest models and add graph-assisted search. TransReID remained a proposal. The subsequent 2024-onward model screening emphasized cross-view retrieval, reproducible weights, local transfer and practical compute. The team agreed to benchmark ready-to-use checkpoints first, then compare locally adapted specialists and backbones trained with local labels. Crop quality and tracker continuity became their own experiment when the first independent review yielded many tiny, partial or unusable images.

The main workstation was Windows with a Ryzen 9 9950X, 64 GB RAM and two RTX 5070 Ti GPUs with 16 GB each. Local experiments used the existing Python 3.12, PyTorch 2.8 and CUDA 12.8 environment. The tested Occurra ONNX model used ONNX Runtime GPU 1.22.0 for that CUDA setup. The later vision-language checks used local llama.cpp. GPU utilization varied with decoding, inference and JPEG writing, which motivated measured concurrency checks. Scheduling and worker counts followed the requested run scope and noise limits.

## 2. Footage, map and the controlled reference car

The source batch covers A1–A4, B1–B4 and C1–C4. The recorded date used for analysis is **9 October 2026**, supported by visible overlays, A1 filenames and the footage GPS workbook. The drive was also recalled as **16 October**, an unresolved provenance discrepancy. The **14 October** GPX belongs to a separate mapping survey, and the block-map filenames are dated **28 October**. Three control-room recordings were outside the 247-clip vehicle extraction inventory. PyAV opened all 247 source files, including 104 with an IMKH header.

The controlled **grey Suzuki Cultus** was driven through the society and documented with roughly 50 reference screenshots and a capture index. The sightings make it possible to inspect the same physical car across different views and relate passages to surveyed roads. One nearly straight reference route runs about **626 m** from Takhti Post through J and K toward Phase 2. The Cultus provided a calibration and illustration case throughout the project.

The map inventory contains **49 surveyed sites, 98 camera markers and 13 blocks**. The channel crosswalk has **105 entries**, of which **85** have site mappings. Camera labels were standardized before joining records, with aliases such as D2 and D02 reconciled. The road graph supplies network distance, site adjacency and alternate connections. The hybrid graph preserves main-road links and groups interior streets into block nodes. Survey-facing estimates and entrance or exit labels are useful context and require passage-level verification before imposing direction rules.

Time was initially estimated from the recording filename plus decoded presentation timestamp, or PTS. Visible overlays were checked on selected clips to separate clock offsets from actual travel. B2-CH2 required a correction of approximately **−10,800.56 seconds** on the inspected clip. Other inspected offsets were smaller, including **+1.84 s** on a B3-CH3 clip, **−0.313 s** on C2-D05 and **−0.435 s** on C3-D02. These are clip-level checks. In particular, B2 filenames clustered around 20:00–21:00 and needed their own alignment check before comparing with A cameras.

## 3. First A1 extraction and search prototypes

The legacy A1 pass processed **18 recordings across nine cameras**, about **13 h 27 min** of recorded footage. It used YOLO11m and ByteTrack at 5 sampled frames per second, a 960-pixel input and up to eight JPEGs per exported track. Motorcycle crops included matched riders. Truck screening used class consistency and a stricter confidence floor, followed by visual removal of **44** misclassified truck tracks.

| Legacy A1 output | Count |
| --- | ---: |
| Car crops | 40,626 |
| Motorcycle crops | 6,835 |
| Bus crops | 464 |
| Truck crops | 595 |
| **All crops** | **48,520** |
| Exported clip-local tracks | 12,539 |
| Workbooks / overview pages | 18 / 512 |

**CH3–CH10 connector pilot.** On 13 selected short crossings, the connector and timing baseline found an expected reference for **13/13**. Local Qwen found **11/13** at default detail and **12/13** with a 1,024-token image minimum. It abstained on both constructed mismatch examples. The zone condition excluded a wrong-direction case. Later manual reviews revised individual initial links, so these are the pilot's historical counts on its original candidate set. The shortlist and some visible plates helped make this a feasibility exercise.

**Full A1 view search.** The DINOv2 index used **9,841 car tracks** and **16,541 crop views**. Six missing JPEGs listed in historical manifests were skipped. A global search found the expected sighting in the top 20 for **4/13** selected short crossings. Reviewing the best candidates within time bands found **6/13**. A grey Cultus CH6→CH4 sighting at roughly 270 seconds was **187th globally and first within CH4**. The CH6→CH10 sighting was **324th globally and tenth in CH10**. The CH4→CH3 sighting was **tenth globally and second in CH3**. Qwen accepted some other known Cultus views and also rejected a genuine opposite-view pair. These prototypes established how much the search space, image quality and camera view can change practical retrieval.

**First multi-recorder attempt.** The legacy recipe was briefly carried forward while the theoretical screening was still in progress. The early long job was stopped after the user clarified the scope. Later audit verified **12 completed exports outside A1** from that recipe, including ten A2 clips, one A4 and one B2. Three interrupted clips remained staged. The versioned YOLO26 rollout below supplies the locked replacement outputs.

## 4. Model selection and external frozen tests

Cat A means a ready-to-run checkpoint already specialized for vehicle identity, such as CLIP-ReID, FastReID or Occurra. Cat B includes general pretrained backbones that need a vehicle-identity training stage and architectures for which a reproducible trained vehicle checkpoint is unavailable. A Cat B backbone can still serve as a frozen baseline. The local DINOv3 head starts from general pretrained features. Its Pakistani supervision comes from the SafeCity pilot labels.

The screening drew on author code, published papers and available model weights. The first measured round carried over CLIP-ReID and DINOv2, added Occurra and tested two frozen DINOv3 ConvNeXt-B transforms. A locally available CLIP-ReID ViT-B/16 checkpoint had been trained on VeRi. Occurra uses a SigLIP2 NaFlex base with 512-dimensional vehicle embeddings. Its base uses WebLI and its vehicle-model card lists VeRi-776, VERI-Wild and private evaluations. The exact vehicle training set was not documented in the project. The frozen DINOv3 checkpoints used Meta's LVD-1689M pretraining. VeRi-776 supplies a source-domain benchmark. Naval Anchorage coverage and transfer needed local measurement.

| Candidate | Decision and rationale at this stage |
| --- | --- |
| CLIP-ReID ViT-B/16 | Reproducible trained reference, retained after external and local checks. |
| FastReID SBS R50-IBN and CLIP/FastReID ensemble | Retained as comparators. The fixed ensemble gave only a small gain over CLIP in the first pair test and ranked behind CLIP in the small retrieval trial. |
| Occurra SigLIP2 NaFlex | Reproducible vehicle challenger with native-aspect handling and fast ONNX inference. Retained for full local comparisons. |
| DINOv2 ViT-S/14 | Existing baseline and early candidate discovery tool. |
| DINOv3 ConvNeXt-B and ViT-S/16 | Frozen references. ConvNeXt-B trailed trained specialists in external transfer. ViT-S/16 was compact enough for the first local Cat B head. |
| DINOv3 ConvNeXt-MBR | Promising specialist. The exact author-listed trained weight was unavailable when checked. |
| PBR-ReID on DINOv3 ViT-B/16 | Models confusable identities. Public code was available, and the matching trained vehicle checkpoint was unverified. |
| View-asymmetry VehicleMAE, VehicleMAE-V2 and CVNet candidates | Investigated for cross-view cues or stronger matching. Deferred from measured comparisons while exact vehicle-retrieval weights, inputs and compute requirements were unresolved. |
| MobileCLIP2 S0/S2 | Held as a compact second Cat B backbone for an equivalent local head test. |
| DINOv3 ViT-7B, general SigLIP2, video encoders and VLM embedding or reranker models | Deferred on compute, protocol or task-specific evidence grounds. Generative Qwen was evaluated separately for crop review. |

The external tests used cosine similarity and the same eligible query and gallery sets for each model. VRIC contained **2,811 queries and 2,811 gallery images**. Although the pairs carry distinct camera labels, each pair came from the same original UA-DETRAC video. SimVeRi v1.2 core supplied **825 queries and 4,738 gallery images** from different simulated cameras. Review of the archive and metadata verified all 5,563 released SimVeRi test images. The ten runs used appearance only, and all queries had an eligible positive. Each result below is **mAP / rank-1 / rank-5 / rank-20**, in percent.

| Frozen configuration | VRIC | SimVeRi core |
| --- | --- | --- |
| CLIP-ReID ViT-B/16 | 25.28 / 17.29 / 33.12 / 49.91 | 27.63 / 44.61 / 64.73 / 86.18 |
| Occurra SigLIP2 NaFlex | 12.48 / 7.33 / 16.76 / 30.13 | 31.69 / 42.30 / 69.33 / 90.30 |
| DINOv2 ViT-S/14, padded | 11.17 / 6.30 / 14.66 / 27.39 | 5.60 / 8.36 / 27.88 / 54.79 |
| DINOv3 ConvNeXt-B, standard timm transform | 7.75 / 4.52 / 10.07 / 18.07 | 10.64 / 12.73 / 34.67 / 65.94 |
| DINOv3 ConvNeXt-B, padded full crop | 8.36 / 4.91 / 10.85 / 18.61 | 10.87 / 11.76 / 36.00 / 68.12 |

CLIP-ReID led VRIC and had the strongest SimVeRi first rank. Occurra led SimVeRi mAP and top-20 retrieval. Both advanced.

## 5. A1 manual reviews and first local model scores

The reviewer compared source and candidate crop cards, selected same, different or uncertain and noted plate, trim, quality or mixed-ID evidence. Cross-camera references kept both camera names, clip stems, track IDs and estimated preview times. Later rereview could supersede a label while preserving its history. A1 CH5's strong color cast and the difficulty of distinguishing motorcycles by their own parts were documented. A rider's clothing is evidence about the rider in that passage and provides a weak long-term motorcycle identifier.

| Review round | Judgments | Same | Different |
| --- | ---: | ---: | ---: |
| 1 | 37 | 21 | 16 |
| 2 | 27 | 10 | 17 |
| 3 | 34 | 12 | 22 |

After repeat decisions and provisional flags, the 98 judgments covered **91 unique pairs**, yielding **41 supported links, 41 different pairs and nine provisional negatives**. The supported links formed 32 provisional groups, 25 car and seven motorcycle. CH3–CH10 contributed 23 links and CH3–CH1 contributed 11. Round 3 used DINOv2 to nominate car candidates.

The **first A1 pair benchmark** scored 82 reconciled pairs with 211 crop views across 109 tracks. It included 34 same and 37 different car pairs, seven same and four different motorcycle pairs. Normalized crop embeddings were pooled per track with quality weights, then compared by cosine. Percentages below describe that fixed pair set.

| Frozen configuration | Overall ROC-AUC | Overall AP | Car ROC-AUC | Bike ROC-AUC |
| --- | ---: | ---: | ---: | ---: |
| Occurra | 89.89% | 90.77% | 90.30% | 92.86% |
| CLIP-ReID + FastReID | 88.46% | 86.66% | 88.47% | 96.43% |
| CLIP-ReID | 88.10% | 86.43% | 87.76% | 92.86% |
| FastReID | 81.50% | 81.13% | 80.05% | 100.00% |
| DINOv2 ViT-S/14 | 67.52% | 61.83% | 67.57% | 92.86% |
| DINOv3 ViT-S/16 | 61.45% | 61.92% | 60.65% | 64.29% |

**First independent query/gallery review.** Ten queries, each with six candidates, were selected using time, geometry and seeded sampling. The returned CSV had 59 Different judgments and one Same for G03-F, while the follow-up said the whole set differed. Thirty of 81 car previews had a native box smaller than 80 pixels wide or 50 pixels high. One visibly partial wheel-and-door crop carried **0.919 detector confidence**. The quality issue and conflicting entry left this cohort unscored. The quality-screened follow-up found 12 same and three different, including ten car and two motorcycle matches. The legacy reference ledger reached **53 links across 44 provisional identities**, 35 car and nine motorcycle.

The findings changed the order of work. The team checked source boxes, edge truncation, visibility, track fragmentation and stored crop selection before collecting more Re-ID labels. A detection score measures confidence in a class and location. It can remain high on an overlapping or partial vehicle and needs separate checks for Re-ID usefulness.

## 6. Detector, tracker and full A1 selection

**Three-window controlled pilot, 29 November.** The same 300 decoded frames per window went to both detectors at 5 fps. The windows covered the blue bus in A1 CH3, mixed and overlapping traffic in A1 CH6, and motorcycles in A2 D02. Detections were cached for tracker replay. In this Ultralytics configuration, ByteTrack buffers 30 and 90 corresponded to roughly one and three seconds of lost updates at 5 fps. BoT-SORT used buffer 90 with appearance and global motion compensation disabled.

| Detector and tracker | Exported tracks | Single-crop IDs | Tracks passing size and edge screen |
| --- | ---: | ---: | ---: |
| YOLO11m + ByteTrack 30 | 121 | 33 | 47 |
| YOLO11m + ByteTrack 90 | 113 | 30 | 47 |
| YOLO11m + BoT-SORT 90 | 104 | 24 | 43 |
| YOLO26m + ByteTrack 30 | 109 | 37 | 41 |
| YOLO26m + ByteTrack 90 | 103 | 33 | 41 |
| YOLO26m + BoT-SORT 90 | 97 | 22 | 41 |

The pilot verified **18 configuration-window manifests and 2,697 JPEGs**. Both detectors covered all 22 car and bike check points. YOLO26m covered eight of eight accepted bus-class points versus seven for YOLO11m. With ByteTrack 30, the blue bus generated six YOLO11m IDs and two YOLO26m IDs. BoT-SORT kept one main ID at all checked points with YOLO26m and still exported an entry fragment. ByteTrack retained more consistent IDs on the checked motorcycles. Warm detection timing across the windows was 8.46–10.12 ms/frame for YOLO11m and 7.69–8.00 for YOLO26m. YOLO26m + ByteTrack 90 became the provisional choice for the next check.

**Larger A1 experiment, 29 November.** Twenty windows covered 27 minutes across all nine A1 cameras and another 100 seconds of truck footage. There were 120 manifests and 14,649 crop JPEGs. Source review covered 47 trajectories and 145 visible checkpoints. YOLO11m reached **131/145** correct-class checkpoints and **8.03 ms/frame** timing, and YOLO26m reached **133/145** and **7.94 ms/frame**. The paired detector interval spanned zero.

| Detector and tracker | Complete trajectories | Size- and edge-screened crop on trajectory | Single-crop IDs |
| --- | ---: | ---: | ---: |
| YOLO11m + ByteTrack 30 | 30/47 | 29/47 | 139 |
| YOLO11m + ByteTrack 90 | 30/47 | 29/47 | 122 |
| YOLO11m + BoT-SORT 90 | 31/47 | 29/47 | 103 |
| YOLO26m + ByteTrack 30 | 28/47 | 26/47 | 140 |
| YOLO26m + ByteTrack 90 | 28/47 | 26/47 | 128 |
| YOLO26m + BoT-SORT 90 | 28/47 | 28/47 | 120 |

**TrackTrack follow-up.** A common TrackTrack preset and detector-specific settings were tested. The sweep used 24 presets per detector on CH1, CH2 and CH10, then evaluated 26 trajectories outside those tuning cameras. The work tested whether newer association helped with the actual A1 detections.

| Detector and tracker | Complete | Observed splits | Trajectories with screened crop |
| --- | ---: | ---: | ---: |
| YOLO11m + BoT-SORT 90 | 19/26 | 2 | 17/26 |
| YOLO11m + TrackTrack shared | 18/26 | 0 | 14/26 |
| YOLO11m + TrackTrack tuned | 18/26 | 2 | 15/26 |
| YOLO26m + BoT-SORT 90 | 17/26 | 2 | 15/26 |
| YOLO26m + TrackTrack shared | 18/26 | 0 | 14/26 |
| YOLO26m + TrackTrack tuned | 19/26 | 0 | 15/26 |

The tuned YOLO26m pair matched the leading YOLO11m pair on the same 19 complete trajectories, with two fewer observed splits and two fewer trajectories with a screened crop. The first comparison's lead changed with training-free association settings. Tracker age alone did not explain the result.

**Full A1 paired run.** Preflight on CH2 and CH3 confirmed identical sample timelines and valid image and power outputs. Both final pairs processed all 18 recordings and the same **242,203 sampled frames** on the same GPU. Both reset tracking at the mid-clip CH6 resolution change.

| Full A1 pipeline | JPEG crops | Exported track IDs | Measured processing | Estimated GPU board energy |
| --- | ---: | ---: | ---: | ---: |
| YOLO11m + BoT-SORT 90 | 43,957 | 10,251 | 56.51 min | 128.696 Wh |
| YOLO26m + tuned TrackTrack | 31,207 | 7,447 | 55.89 min | 128.568 Wh |

The randomized blind review contained 28 cases across all nine cameras and 56 pipeline judgments. YOLO11m had 26 cases with displayed candidates, 24 marked one ID, one marked split and three marked usable. YOLO26m had 15 cases with displayed candidates, 15 marked one ID, zero splits and five marked usable. Usable cases comprised two common cases, three YOLO26m-only cases and one YOLO11m-only case. Twenty-two cases had neither side marked usable. The one-ID and matching-crop fields sometimes disagreed. The union-based sample also misses vehicles absent from both exports, so the blind counts cannot estimate full-footage recall.

After personally comparing the crop folders, the user locked **YOLO26m + tuned TrackTrack**. The choice reflected visual crop usefulness, the controlled continuity tie and lower observed split count, and a smaller review set. The 12,750-crop difference represents **29.0% fewer saved crops**. Cars accounted for **11,665** of that difference. Estimated GPU board energy was practically equal. There was no verified count of distinct physical vehicles behind the export-count difference.

## 7. Locked extraction, all-recorder rollout and crop storage

The locked recipe sampled at **5 fps**, ran **YOLO26m** in FP16 at a **960×960** inference size with batch **12**, and used a **0.10** detector score floor. Tuned TrackTrack used a high and new-track threshold of **0.25**, low threshold **0.10**, matching threshold **0.80**, lost buffer **15** and two updates for confirmation. Appearance matching and camera-motion compensation were disabled in this extractor. The crop exporter required **0.30** confidence and at least **36×28** native pixels, clipped padded coordinates at source boundaries and wrote quality-95 JPEGs. It selected stronger views across the track timeline and retained up to eight. Eligible motorcycle and rider boxes were unioned for the crop and rider bounds were preserved. Inference resizing and export are separate steps. The JPEG uses the original decoded pixels and native crop coordinates.

**A2–A4, 29–30 November.** Five short preflight windows across four resolutions covered 2,250 sampled frames and 374 JPEGs. One close gate view on A4 CH1 had no vehicle crops and CH2 yielded 123. In the same 900-frame check, two workers cut processing from **14.705 s** to **9.975 s**, excluding startup, and produced identical track and crop manifests. Workers processed independent clip files and later scaled up to six on the rollout GPU. Board-wide utilization peaked at about 99% in the observed telemetry. Recovered the staged A3 CH9 export after checking source coverage, pinned settings and all 889 JPEGs. The CH9 board power log has a 2.559-second gap. All 66 A2–A4 clips were delivered.

**B and C, 1 December.** Preflight read all 163 headers, covering 64 channels and 138.53 nominal camera-hours. Short pilots checked native dimensions, source decoding, output integrity and a B4 D07 timestamp gap. The full rollout used both GPUs and handled source camera resolutions from **704×576 to 2560×1440**. At a resolution switch it restarted tracker state while preserving distinct track identifiers and native coordinates. Eight B1 clips had in-clip resolution changes. To reduce machine noise, the C queue was paused and B ran with three workers, two on GPU 0 and one on GPU 1. B finished with 89 verified clips, followed by the user-requested shutdown. C resumed separately with two workers per GPU, completing 37 clips on each GPU, 74 overall, in about 1 h 53 min. The final B and C audits recorded zero failed clips.

| Recorder | Recordings | Sampled frames | Original JPEGs | Exported track IDs |
| --- | ---: | ---: | ---: | ---: |
| A1 | 18 | 242,203 | 31,207 | 7,447 |
| A2 | 20 | 355,253 | 42,975 | 12,447 |
| A3 | 30 | 530,243 | 124,142 | 30,636 |
| A4 | 16 | 175,265 | 44,252 | 9,103 |
| **A subtotal** | **84** | **1,302,964** | **242,576** | **59,633** |
| B1 | 26 | 320,790 | 13,369 | 3,721 |
| B2 | 37 | 113,142 | 11,780 | 3,697 |
| B3 | 16 | 216,016 | 14,570 | 3,988 |
| B4 | 10 | 353,397 | 69,044 | 16,841 |
| **B subtotal** | **89** | **1,003,345** | **108,763** | **28,247** |
| C1 | 20 | 373,983 | 19,576 | 8,392 |
| C2 | 23 | 450,738 | 23,007 | 8,570 |
| C3 | 18 | 419,472 | 20,473 | 6,773 |
| C4 | 13 | 244,940 | 10,803 | 3,684 |
| **C subtotal** | **74** | **1,489,133** | **73,859** | **27,419** |
| **Total** | **247** | **3,795,442** | **425,198** | **115,299** |

**Canonical crop roots.** The selected A1 full run is under **D:\Oc16CCTV\SafeCity-Vehicle-ReID\Experiments\A1_Full_Paired_20261129\runs\yolo26m_tracktrack_tuned**, with original clip stems immediately beneath it. A2–A4, B1–B4 and C1–C4 are under **D:\Oc16CCTV\SafeCity-Vehicle-ReID\Exports\YOLO26m_TrackTrack**, followed by recorder and then clip stem.

~~~text
<clip stem>\
  Crops\
    <car|motorcycle|bus|truck>\
      <camera>_track_<five digits>\
        frame_<seven digits>.jpg
  Data\
    crops.csv
    tracks.csv
    summary.json
    power.csv
~~~

For example, within the published root, **C2\D01_20261009151253\Crops\car\C2-D01_track_00002\frame_0000080.jpg** is an original crop. Manifests preserve source clip, camera, track ID, decoded frame index, elapsed PTS, filename-derived time, native detector and crop coordinates, confidence, class, quality and rider bounds where present. Clip summaries and run records preserve source and configuration fingerprints and counts. The batch audit reconciled the clip inventory, settings, manifest rows and saved files. Use **(camera, clip stem, track ID)** when joining exported tracks and add frame for an individual crop. A track can represent part of one passage or contain a vehicle switch. Multiple tracks may belong to the same car. The visually grouped PNGs, contact sheets, plate-masked derivatives and old YOLO11 crops are separate from these original JPEGs.

## 8. Ground truth and A1–A4 frozen retrieval

The project distinguished a **pair check** from a **query/gallery search**. A pair check estimates whether match scores separate verified same and different pairs. A query/gallery run sorts candidates against one query, then measures rank-1 and average precision across all verified positives for each positive query. A threshold allows the system to abstain. A no-match query means no verified match in its defined, reviewed gallery. It measures false acceptance in that scope. A make or model group, such as all white Altos, contains multiple possible physical identities. Reviewers used plates when visible, body and trim details, passage context and source video to verify one physical vehicle, and held ambiguous or mixed tracks out of scoring.

| Review or run | What was done and verified |
| --- | --- |
| First A1–A4 cross-camera review | 20 cases and 35 pairs. Verified 14 matches, including nine Cultus controls, three legacy A1 remaps and two graph leads. Recorded 19 differences and two rider-only provisional negatives. The two graph leads included an A1 CH3–A3 CH1 car and an opposite-end A2 D02–D04 motorcycle. |
| Cross-camera Round 2 | 20 cases and 25 pairs. Verified 14 matches and 11 differences. Matches included eight same-site cars, two same-site motorcycles, three legacy remaps and an A3 CH3–A1 CH10 hatchback. A total of 19 of 53 earlier A1 links carried forward at this point. A low-quality link was held from scoring. |
| Small masked development gallery | 24 submitted decisions, one same and 23 different. The retained benchmark had 12 queries, 13 positive and 26 negative candidate links, with 51 native crops and 12 alternative bike crops. 42 crops had visible or suspected plates masked and two had CCTV text masked. The Cultus, partial and mixed examples were held out. |
| Cross-NVR expansion using both specialists | 24 queries, including 20 cars and four motorcycles, with five candidates each. Each model encoded 525 representative crops before candidate selection. Reconciled 120 rows into six matches, 100 different and 14 held. A separate crop check linked an Alto across A1, A2 and A3. In two A2 sequences foliage contributed to track switches. |
| Matched cross-NVR mask replay | Six positive queries, 32 native crops, 24 with suspected or visible plates masked. Occurra had 6/6 first and 100.00% mAP. CLIP-ReID had 4/6 first and 83.33% mAP. Both found all six in the top two. The misses were a dusk case and a rear–front white sedan. Occurra helped nominate all six positives in discovery, so this was development evidence. |

The small masked development gallery gave the following frozen results. Each query had two to five candidates.

| Frozen configuration | Rank-1 overall | mAP overall | Cars rank-1 | Rider-inclusive motorcycle rank-1 | Motorcycle-box rank-1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| CLIP-ReID | 11/12 | 94.44% | 9/9 | 2/3 | 2/3 |
| CLIP-ReID + FastReID | 10/12 | 90.28% | 9/9 | 1/3 | 2/3 |
| FastReID | 10/12 | 88.89% | 8/9 | 2/3 | 1/3 |
| Occurra | 9/12 | 86.11% | 9/9 | 0/3 | 0/3 |
| DINOv2 | 6/12 | 72.22% | 6/9 | 0/3 | 2/3 |
| Random-order expectation | 35.00% | 61.10% | 35.56% | 33.33% | 33.33% |

**Independently selected shared galleries.** The review used 48 car queries across three corridors and 69 initially selected gallery tracks. Candidate selection used time, graph links and crop metadata. Appearance encoders did not nominate candidates. Manual review produced eight match-bearing queries, 38 gallery no-match queries, one excluded query and one unresolved query. Two gallery tracks were duplicates. All 16 A2 D04 queries had no verified match in their sampled A3 CH5 gallery. The user identified A2 D04 as an exit gate, which helped explain why a particular corridor could yield few matches. The fixed scored subset held 45 queries, 67 gallery tracks, eight verified links across seven match-bearing queries and 38 no-match queries. It used 112 checked crops, 81 with masks.

| Frozen configuration | Rank-1 on seven positive queries |
| --- | ---: |
| Occurra | 7/7 |
| Equal CLIP-ReID / Occurra rank fusion | 6/7 |
| CLIP-ReID | 5/7 |
| Frozen DINOv3 ViT-S/16 | 3/7 |

In this masked set, Occurra accepted three of seven correct first ranks at a retrospective cutoff that rejected all 38 reviewed no-match queries. Removing two discovery seeds and one confirmed repeat left Occurra at 5/5 first rank. Four of eight verified raw timestamp gaps were outside the initial graph window. That favored testing a soft bonus with the same candidates available to both ranking variants.

## 9. Full-index discovery and supervisor demonstration

Full-index search embedded one representative original crop each for **21,961 eligible moving-car tracks on 32 A cameras**. It used **15 reference views** for six test vehicles plus the Cultus. Each model took the best cosine against that vehicle's reference views, and the two ranks were combined by equal reciprocal rank fusion with **k=60**. Both models ran separately and concurrently, one on each GPU. They finished indexing in about **5 min 36 s**. The full-index appearance pass searched the indexed time span without a graph or time filter. It was designed to discover further physical sightings beyond a small preselected gallery.

The unmasked Cultus check found 12 of 14 other known sightings in the index. On their known destination cameras, Occurra found **8/12 first and 12/12 in the top five**, while CLIP-ReID found **7/12 first and 10/12 in the top five**. The fused global review returned two of the exact known reference hits among its five new camera slots. This illustrates the difference between searching a known camera and picking sightings across all cameras.

The reviewer reconciled 54 candidates into **seven verified same** (two previously established Cultus views), **nine different**, **35 unresolved lookalikes** and **three mixed**. Disagreement between notes and dropdown choices was held when the notes raised different plates or trim. The verified white Alto group eventually covered **five cameras across A1–A4**.

| Warm encoder probe on 20 predecoded crops per mode | Median | p95 |
| --- | ---: | ---: |
| CLIP-ReID | 11.35 ms | 13.27 ms |
| Occurra | 5.06 ms | 5.97 ms |
| Sequential use of both on GPU 1 | 16.21 ms | 19.13 ms |
| Both in parallel on GPUs 0 and 1 | 12.18 ms | 14.19 ms |

These timings include dispatch, preprocessing, inference and embedding transfer. Decode, detection, tracking, graph lookup and end-to-end display latency were outside the probe.

The one-time **ProgressReport 2026-11-30** supervisor package contained a nine-page PDF, 11 figure PNGs, statistics and identity folders. The **Matching Vehicles** collection had **261 crop PNGs in 67 visual folders**. Its categories were 35 current review groups (32 cars and three bikes), one controlled Cultus reference and 31 historical A1 groups still pending full remapping. Those folders were a browsable snapshot for visual inspection. At the earlier report cutoff, the A-only ledger had 22 current car groups, eight crossing NVRs. Crop and group counts refer to their own publication cutoffs.

## 10. Road graph, camera coverage and graph-assisted search

The recorded-footage graph prototype first computed vehicle appearance similarity. It added up to **0.035 cosine units** for plausible time and road distance, scaled by mapping and clock confidence. It used mapped same-site and direct transitions where available, and a weaker shortest-road-distance fit for indirect routes. Unmapped cameras stayed eligible on appearance. The soft time window used heuristics around 60, 30 and 10 km/h for fast, typical and slow travel, with slack. It faded outside the window so repeat sightings and longer gaps could still rank. Sixteen Cultus references supplied clip-specific alignment checks. Typical slack was 12 seconds when both clip clocks had been checked and 45 seconds with lower graph weight elsewhere.

By default the graph can look for sightings before or after the known observation. An optional signed time preference supports forward or backward search. The code records road plausibility and elapsed time. Per-passage travel direction, vehicle turning, camera clock drift and branch probabilities were not learned. The output reports candidate camera, site, source recording, crop, estimated gap, travel window and both score components. This work produced a query-based recorded search, with route prediction and live streams left for later.

**A1–A4 reasoning and coverage.** A-only extraction contained 84 recordings, 39 recorded channels and 32 channels with indexed moving-car tracks. Thirty-four channels mapped to **16 sites**. The direct road graph had **23 recorded-overlap links with indexed tracks at both endpoints in the overlap**. Existing non-Cultus review evidence verified a car at both ends on six of those direct links and on six additional site pairs. The Bridal Room site had footage but no usable direct A-only link in this analysis. With B included, nominal coverage grew to **27 mapped sites and 80 direct links**, including Bridal Room links toward Old Allied Bank, C Chowk and Noor Masjid. With B and C, the preflight found **39 sites and 96 direct links with nominal recording overlap**. Overlap is a coverage lead. Usable visibility and aligned times need to be confirmed on each corridor.

| Graph experiment | Verification and outcome |
| --- | --- |
| A1–A4 original-crop replay | Seven fixed queries had 28 prior reference sightings on other cameras, with 26 present in the moving-car index. Appearance versus appearance plus graph found 3 vs 3 at rank 1, 5 vs 6 in the top five, 9 vs 11 in the top ten, 13 vs 14 in the top 25, and 16 vs 16 in the top 50. Both recovered 21 in the top five on the correct camera. |
| Blind follow-up and masked replay | The 22 new reviews yielded four matches, 15 differences and three mixed tracks. The top-five lists contained eight vs ten verified matches and 16 vs 15 verified differences across 35 slots per method. Nine slots per method were unresolved. The 55-crop masked replay found 4/7 first with both methods, 5/7 vs 6/7 in the top three and 65.99% vs 66.70% mAP. |
| Independent multi-camera graph review | 24 queries and 216 initial gallery slots. Time and crop quality selected candidate tracks without an appearance or travel-window score. Reconciliation removed five mixed tracks, two partial tracks and one verified duplicate passage, leaving 208 candidate tracks and 232 scored images. 206 images received plate or CCTV text masks. |
| Independent graph outcome | Both variants ranked 11/11 positives first and achieved 100% mAP. Both accepted 10/11 at a retrospective cutoff rejecting all 13 no-match queries. A cutoff that accepted all positives falsely accepted 1/13 no-match outcomes. Eight of the 11 positives were same-site views. |
| Targeted cross-site lookalikes | 14 queries, comprising eight cross-site positives and six no-match outcomes, with 104 crop inputs and 90 candidates. Review added 54 usable different vehicles and held two mixed tracks. Appearance ranked 8/8 first and graph 7/8. Both found 8/8 in the top three. mAP was 100% versus 91.67%. The graph demoted a genuine later re-sighting behind two closer-time lookalikes. |

For the masked cross-site calibration, the historical registered scores were **Occurra cosine ≥0.8849** and **Occurra plus graph ≥0.9007** with the 0.035 bonus. Both accepted three of eight cross-site true matches, zero of six no-match queries and zero wrong identities at those cutoffs. Both accepted six of 11 in the earlier multi-camera calibration batch with zero of 13 no-match false accepts. The same Occurra cutoff yielded two false accepts on the earlier single-destination cohort of 38 no-match queries. These settings belonged to specific masked calibration protocols. Later raw-crop tests used different cutoffs fitted on their own earlier raw-crop data.

This series established a testable graph-assisted search pipeline. The prior improved shortlist recovery in the exploratory replay, left the independent top result unchanged, and hurt one targeted distinct-site first rank. Time-window coverage and graph bonuses should be scored on the same independent identities and candidate pool as the visual baseline.

## 11. A–C identity collection and main-road review

The first wider manual sheet drew **12 queries, 72 candidates and 154 crops** across reviewed links from A to B1, B3, B4 and C1. Candidate selection used fixed time bands and coarse crop color and aspect, with no appearance or VLM scores. All 84 review rows were reconciled. The sheet produced one verified match and 11 nominal no-match queries. After quality checks, one match query and nine no-match queries remained usable, with **51 usable candidate pairs**. The inspection flagged nine partial and six mixed candidates. The verified case **AC2-Q03 → AC2-Q03-G03** linked A1 CH6 and B3 CH3 at an estimated **19.8 seconds**. Several wider corridors contained few useful moving-car views.

The next round concentrated on plausible through routes using the surveyed graph and OpenStreetMap road geometry. The four groups covered New Circular–Takhti Post, the straight Takhti Post–J–K–Phase 2 stretch, Phase 2 Circular–Glorious–63 Kanal and Commercial 2. Broad two-way travel windows and Occurra nominated candidates from **551 original crops** in about **22 seconds**. The sheet had **12 queries, 68 candidates and 149 previews**. All 12 galleries had overlapping recording time, at least 181 seconds by the nominal clocks.

Manual review verified **15 clean track links across nine query cars**, including **ten cross-NVR links**. Five cars had sightings on three cameras. Three mixed C2-D02 pairs were held from track-level scoring, preserving six exact frame associations for later inspection. **MR3-Q01** links C2-D04, C2-D05 and C3-D02 at approximately 17:11:40, 17:12:02 and 17:12:36. It provides a three-camera identity history spanning about **56 seconds**. The main-road set grows the local development labels. Its graph and model nominations limit what it can show about independent search accuracy.

## 12. Local vision-language triage, vehicle attributes and view aggregation

**Local VLM triage.** The installed **Qwen3-VL-2B-Instruct Q8_0** with its vision projector ran via llama.cpp b12613 on the workstation. With the vision projector on CPU and language inference on GPU 1, requests took a median **3.46 seconds** after startup. In eight review cases it got **5/5 reference viewpoints** correct, missed the known partial crop and missed both mixed tracks. On seven views of four reviewed local vehicles it got **7/7 makes**, **6/7 colors** and **1/5 exact models** where a model reference was known. It called the Cultus an S-Cross and an S-Crosser in different views. Make and color can help sort a review queue. Exact model, generation, quality flags and physical identity remain manually verified. Larger VLM options were discussed. No larger VLM was run in this phase.

**First view-pooling experiment.** Occurra scored 24 earlier graph-review queries and 208 candidate pairs on **454 original crops**, with up to two crops per track. All methods had **11/11 first ranks**. The front-to-rear hatchback score rose from 0.7150 to 0.7306 with averaging and still fell below the highest no-match score.

| Occurra view rule | Highest no-match score | Correct accepts at zero observed errors |
| --- | ---: | ---: |
| First crop | 0.7436 | 10/11 |
| Maximum cosine over available pairs | 0.7915 | 9/11 |
| Cosine of averaged, renormalized embeddings | 0.7394 | 10/11 |

**Manual viewpoint labeling.** On 20 selected crops, the user agreed with all 20 initial coarse front, side or rear labels. A finer Qwen pass distinguished straight-on, broadside, and visible end plus flank and tried vehicle-relative left and right. The detailed predictions agreed with the human review on **5/20 exact labels**, **13/20 with left and right merged** and **17/20 at broad granularity**. In six mirrored checks, three predictions swapped side correctly while preserving the visible end. The selected human label set became **front only, front plus side, side only, rear plus side, rear only**, with uncertain available. It distinguished the two sampled views in six of ten tracks versus three with coarse labels. Existing predictions were recoded, and the simplified exercise used no new inference.

**Controlled angle comparison.** On 11 compatible queries, including six match cases and five reviewed no-match cases, the gallery stayed single-crop and fixed. The three query configurations were one crop, two similar-angle crops averaged, and two different-angle crops averaged. Each crop protocol used 128 checked images. Both models achieved six of six first ranks in raw and masked conditions. Retrospective cutoffs accepted all six with zero observed errors in each variant. Mean true-match minus best wrong-car similarity was as follows.

| Crops and model | One crop | Two similar angles | Two different angles |
| --- | ---: | ---: | ---: |
| Raw, Occurra | 0.4191 | 0.4317 | 0.3877 |
| Raw, CLIP-ReID | 0.3929 | 0.4180 | 0.3969 |
| Masked, Occurra | 0.4370 | 0.4435 | 0.4025 |
| Masked, CLIP-ReID | 0.3676 | 0.3872 | 0.3633 |

Similar-angle averaging widened the average margin on this batch. The hardest front-to-rear hatchback lacked crops for the controlled triplet and was excluded. The user chose original crops for routine testing. Masked copies were preserved for a controlled paper comparison of visible plate cues. Neither raw protocol added an explicit plate OCR feature.

## 13. Hard original-crop gallery and latest frozen baseline

The next gallery used **12 novel query tracks**, **78 candidate tracks** and **179 crop previews** across Japan Gate, A Chowk, Commercial 2 and the C2–C3 Main Boulevard. Candidates were selected with broad time, color and shape criteria before any Re-ID scores. The builder excluded 1,359 previously reviewed or scored track keys and nearby reference-control windows. The review validated all 90 rows. Quality reconciliation retained **six match queries, six no-match queries, nine clean links and 72 candidate pairs**. One mixed track was held, with original first-frame evidence preserved. Twenty-one historical anchors were visually checked for possible identity overlap. A complete training-to-test physical-identity audit remains pending.

| Frozen model | Rank-1 | mAP | Correct accepts | Wrong identity accepts | Accepts on six no-match queries | Earlier raw-data cutoff |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| CLIP-ReID | 6/6 | 96.76% | 5/6 | 0 | 0 | 0.6958 |
| Occurra | 5/6 | 93.98% | 5/6 | 1 | 1 | 0.6210 |

Occurra ranked one wrong white hatchback above three verified positives for its query, assigning the wrong car a 0.95486 score. It also accepted one no-match lookalike at 0.70847. CLIP-ReID ranked the correct vehicle first on that match query and abstained on a different true match at 0.66557. On eight compatible queries, three match and five no-match, the tested extra-view rules left both models' acceptance decisions unchanged. CLIP-ReID led this hard batch. Both frozen checkpoints remain in the line-up, given Occurra's earlier retrieval results and lower per-crop cost.

## 14. First Cat B local training run

The first trainable local model used **frozen DINOv3 ViT-S/16** with a **24,576-parameter rank-32 residual projection** on the 384-dimensional embedding. The head applies a small nonlinear residual update and renormalizes the output. It used **128 original crops from 106 tracks across 11 earlier fit queries**, which supplied **336 cross-camera triplets**. Each triplet linked a query with a verified same-vehicle view and a reviewed different-vehicle candidate. A consistency term was applied during fitting. Across 24 training steps the objective fell from **1.37485 to 0.23511**.

Development validation comprised **73 crops from 73 tracks in 11 galleries**, nine positive and two no-match. Both variants used the same inputs. The serialized head was reloaded and reproduced embeddings.

| DINOv3 configuration | Rank-1 on nine development positives | Development mAP | Highest top score on two no-match queries |
| --- | ---: | ---: | ---: |
| Frozen ViT-S/16 | 5/9 | 64.26% | 0.8764 |
| Frozen ViT-S/16 plus local projection | 5/9 | 66.48% | 0.8511 |

The pilot demonstrates that local verified triplets can train a reproducible head. The mAP increased **2.22 percentage points**, while first-rank accuracy stayed the same. Two no-match examples give only a small diagnostic. The Cat B fit and validation checked exact track keys and crop hashes against the 90 reserved hard-gallery tracks. The reserved tracks were kept out of Cat B encoding, training and scoring. Different tracks may represent the same physical vehicle, so the full identity audit is still required. Cat A weights were kept frozen through this cutoff. MobileCLIP2, end-to-end backbone adaptation and training-only vehicle architectures remain pending comparisons.

## 15. Workflow established and publication boundary

The project now follows a repeatable record-to-result workflow.

1. Inventory source NVRs, resolve camera aliases and check decoded time and native dimensions. Use PyAV PTS and preserve clip fingerprints and recording provenance.
2. Replay detection and within-camera tracking at fixed settings. Export original native pixels with crop and track metadata and verify each clip before publishing the completed directory.
3. Use time, graph geometry, crop quality and optionally appearance for **discovery**. Build separate independent candidate pools for **evaluation** and preserve how every pool was selected.
4. Review candidate sightings manually. Carry positives to physical-identity groups with camera, clip, track and frame evidence. Separate lookalikes, crop errors, split IDs and mixed tracks. Keep the Cultus as a controlled reference.
5. Freeze identical inputs for all competing models. Normalize embeddings, rank by cosine and document the pooling or fusion rule. Record rank, mAP, correct acceptance, wrong-identity acceptance and gallery no-match false accepts at separately calibrated thresholds.
6. Audit identity boundaries before training. Keep source images and matched derivatives distinguishable. Track model and input fingerprints, tested configurations and measured runtime. Run graph or multi-view ablations with the same candidates.

The project has a verified source-to-crop corpus, local manual labels, several multi-camera identity histories and measured comparisons through one local training pilot. The paper can describe the controlled detector and tracker tests, the cross-domain and local frozen benchmarks, the graph ablations, viewpoint and crop effects, and the initial local head. Each score needs its sample size, gallery protocol and selection method. None of the current trials establishes public-road production performance or a general threshold. In particular, physical-identity counts cannot be inferred from the 115,299 exported tracks, and the few motorcycle examples and limited heavy-vehicle identity labels do not support class-wide Re-ID claims.

Remaining work at this cutoff is to reconcile physical identities across training, calibration and test, preserve the hard gallery, compare a compact second Cat B backbone, and compare adapted Cat A models with their frozen versions. CLIP-ReID has local trainable PyTorch weights. Occurra's published PyTorch bundle needs output parity verified against the ONNX configuration used for the benchmarks. A reproducible trained specialist or training-only architecture can be added if its exact implementation and protocol are available. Then compare all branches on the same fixed gallery and measure detector-to-query latency and throughput in recorded-stream replay. The staged deployment plan ends with a live CCTV shadow pilot and evaluated graph-assisted search. Route prediction, expanded bike and heavy-vehicle identity evaluation and a trained make/model/year classifier remain separate research tasks.

## 16. Full-NVR Occurra reality test

This test moved from curated shortlists to exhaustive cosine search. It indexed all **125 recordings** from A1–A4, C2 and C3. Of **62,585** car track rows, **26,107** had fewer than two accessible JPEGs and were dropped. This included 8,324 with zero and 17,783 with one. One verified Cultus sighting, A2-D07 track 4253 in D07_20261009162820, was excluded because it had one crop. Eighteen manifest-listed JPEGs were absent from one A1-CH1 recording, affecting 16 track keys and causing two additional drops. These are physical availability findings from the index pass.

Remaining crops were screened at 80×50 native pixels and ranked by Laplacian variance times the square root of crop area. The encoder used the top two qualifying crops, the one qualifying crop if there was only one, or the largest crop if none qualified. The frozen Occurra ONNX model embedded **66,753** original crops on both GPUs. Per-crop unit vectors were averaged and renormalized into **36,478** 512-dimensional track vectors. The encoded workers completed in about 5 minutes 15 seconds after model load. The reusable index joins each Parquet row to the corresponding NumPy vector by embedding row and uses (camera, clip stem, track ID) as the identity of an observation.

Ten reviewed cars included the grey Cultus, the five-camera white Alto and three C2–C3 main-road cases. The fixed 9 October window ran from 16:00 to 18:00 by median saved-crop filename-plus-PTS time. Both modes excluded the query camera within ±30 seconds. The smaller gallery used the same window intersected with ±15 minutes around the query. The exhaustive search used appearance only. Of **38 verified target tracks**, 36 were eligible in the two-hour window and 29 in the narrower window.

| Result | Two hours | ±15 minutes |
| --- | ---: | ---: |
| Gallery tracks per query | 33,433–33,446 | 7,548–10,236 |
| Queries with a verified first result | 3/10 | 4/10 |
| Queries with a verified top-five result | 4/10 | 5/10 |
| Verified target tracks in top five | 7/38 | 7/38 |
| Best known grey Cultus rank | 1 | 1 |
| Best known white Alto rank | 579 | 176 |
| Best known MR3-Q01 rank | 1 | 1 |

| Cutoff | Two-hour known targets / verified wrong / unreviewed | ±15-minute known targets / verified wrong / unreviewed |
| --- | ---: | ---: |
| 0.70 | 34 / 27 / 10,603 | 28 / 12 / 3,038 |
| 0.75 | 30 / 22 / 5,797 | 25 / 8 / 1,672 |
| 0.80 | 27 / 19 / 2,751 | 23 / 7 / 809 |
| 0.85 | 19 / 16 / 1,144 | 16 / 6 / 336 |

The white Alto's best verified match had cosine 0.757203 and ranked tenth on its destination camera across two hours and fourth with the time filter. Cultus and the lead MR3-Q01 main-road sighting ranked first in both versions. The time filter reduced review volume and improved first or best ranks for several cars, while excluding seven verified targets otherwise eligible. Unreviewed hits can include additional sightings. Verified wrong tracks therefore give a lower bound on false positives. The experiment retained exact global and per-camera ranks, both sets of top-five crop cards and the scope of each threshold count.

## 17. All-12-NVR Occurra top-10 extension

The extension reused 36,478 track vectors from the first run and encoded the remaining B1–B4, C1 and C4 recordings using the same frozen model, crop rule and pooling. The two GPUs encoded the 34,064 added crops in about 2 minutes 27 seconds after model load. The combined index covers all 247 recordings and has **55,259 track vectors from 100,817 crops**. Of 98,943 car track rows, 43,684 had fewer than two available crops. The 18 missing JPEGs were still confined to the same A1-CH1 recording.

The cohort used 26 linked identities with 60 verified target tracks. It retained the original ten and added previously reviewed main-road, A–C, hard-case and independent graph cases. Components shared no track keys, and selection used review evidence and crop availability before ranking. A possible repeat car across separate components would require another identity link. One verified Cultus target was excluded by the crop minimum, as in the first run.

All recorded times uses every indexed NVR. The fixed two-hour and ±15-minute galleries preserve the first experiment's timestamp and same-camera rules. The raw B2 clock band placed all 1,675 B2 tracks outside both timed galleries. The unrestricted search included them, without applying a recorder-wide time correction.

| Result | All recorded times | Fixed two hours | ±15 minutes |
| --- | ---: | ---: | ---: |
| Gallery tracks per query | 55,244–55,257 | 45,231–45,244 | 10,379–14,068 |
| Eligible verified targets | 59/60 | 58/60 | 51/60 |
| Queries with a verified first result | 4/26 | 5/26 | 6/26 |
| Queries with a verified top-10 result | 6/26 | 7/26 | 10/26 |
| Verified target tracks in top 10 | 10/60 | 10/60 | 12/60 |
| Best verified Cultus rank | 1 | 1 | 1 |
| Best verified white Alto rank | 905 | 790 | 243 |
| Best verified MR3-Q01 rank | 2 | 1 | 1 |

| Cutoff | Unrestricted verified matches / verified wrong / unreviewed | Two-hour verified matches / verified wrong / unreviewed | ±15-minute verified matches / verified wrong / unreviewed |
| --- | ---: | ---: | ---: |
| 0.70 | 52 / 35 / 31,499 | 51 / 35 / 26,682 | 45 / 20 / 7,704 |
| 0.75 | 46 / 29 / 19,283 | 45 / 29 / 16,379 | 40 / 15 / 4,736 |
| 0.80 | 40 / 24 / 10,753 | 39 / 24 / 9,103 | 35 / 12 / 2,596 |
| 0.85 | 27 / 21 / 4,938 | 26 / 21 / 4,218 | 23 / 11 / 1,141 |

The ±15-minute window improved top-10 retrieval for three more query cars than the fixed two hours, while ruling out seven otherwise eligible targets. The wider corpus shows why verified false positives are a lower bound. Thousands of accepted candidates still have no identity judgment. The contact sheet displays the 10 highest-scoring hits in each of three galleries for each query, alongside exact global and destination-camera ranks for every eligible verified target.

## 18. Folder map

The project root is **D:\Oc16CCTV\SafeCity-Vehicle-ReID**. The original footage is under **D:\Oc16CCTV\Footages**. The survey graph and map are under **D:\FYP - Resource\Mapping\graph_output**. The controlled Cultus screenshots and capture index are under **D:\Oc16CCTV\Car Captured**. Section 7 gives the two canonical crop roots and the clip tree.

| Project folder | Contents |
| --- | --- |
| **Experiments** | Versioned experiment scripts, run manifests, score outputs, review inputs and comparison artifacts. Also holds the selected A1 export at the exact path in Section 7. |
| **Exports\YOLO26m_TrackTrack** | Verified original JPEGs and per-clip metadata for the other 11 recorders. |
| **Handoff** | Browser review sheets, archived manual labels, identity ledgers and early experiment artifacts. Early connector, full-view, crop/tracker and A1 pair pilots are here. |
| **Results** | Selected detector/tracker tables and board-ready figures. |
| **ProgressReport 2026-11-30\Matching Vehicles** | Supervisor snapshot with image folders for comparison across cameras. The parent folder has the report and figures. |
| **.ModelForRun** | Reusable model environments, benchmark scripts, external benchmark artifacts and model files. External frozen test run JSONs are under **runtime\frontier**. |
| **A1**, **A2**, **A4**, **B2** | Historical extractor exports retained with their provenance. |

The run folders under **Experiments** correspond to the following stages.

| Stage | Experiment folder names |
| --- | --- |
| Detector and tracker selection | A1_Detector_Tracker_20261129, A1_TrackTrack_Final_20261129, A1_Full_Paired_20261129 |
| Verified extractor rollout and coverage | A2_A4_Rollout_20261129, BC_Rollout_20261201, A1_A4_Coverage_20261201 |
| Frozen local Re-ID and multi-camera discovery | A1_A4_Frozen_ReID_20261130, A1_A4_Cross_NVR_Expansion_20261130, A1_A4_Independent_Gallery_20261130, A1_A4_Multi_Camera_Discovery_20261130 |
| Graph experiments | A1_A4_Graph_Search_20261130, A1_A4_Independent_Graph_20261130, A1_A4_Cross_Site_Challenge_20261201 |
| Wider identity review | ABC_Manual_Review_20261201, Main_Road_Review_20261201 |
| Local VLM and angle checks | Local_VLM_Triage_20261201, Viewpoint_Pilot_20261201, Angle_Diversity_20261201 |
| Hard frozen comparison and Cat B | Hard_Query_Gallery_20261201, Cat_B_DINOv3_20261201 |
| Full-NVR Occurra reality test | Occurra_Full_NVR_20261202 |
| All-12-NVR Occurra top-10 extension | Occurra_All_NVR_20261202 |

## 19. Annotated multi-camera video examples, 2 December 2026

Selected three manually reviewed same-vehicle groups from the full-NVR identity cohort and rendered their original CCTV into one MP4 per vehicle. The first draft used three chronological, 30-second camera sections per car. The user then requested every reviewed camera and a window matched to each track's actual visibility. The final videos include every reviewed positive sighting and the A1 query track, ordered by filename-derived recording time. Each section starts one second before the exported track's first observation and ends at least one second after its last, rounded to the next output frame. The 1280×720 videos run at 10 fps. The bright box marks the reviewed target when a fresh YOLO26m car detection overlaps the location interpolated from that track's exported crop boxes. Other YOLO vehicle detections have faint boxes. The per-section Re-ID number is the cosine similarity of its frozen Occurra track vector to the group's A1 query vector; it is not a calibrated match probability. The seed has no cosine label, and a one-crop Cultus sighting has no two-crop Occurra score. No new identity inference or graph association was performed for these demos.

The final grey Cultus video has 16 reviewed sightings on 16 cameras and lasts 351.1 seconds, including an approximately 168-second A3-CH13 sighting. The white Alto video has six sightings on five cameras and lasts 74.0 seconds, including two separate A3-CH13 visits. The white Toyota sedan video has four sightings on four cameras and lasts 40.1 seconds. All 26 sections have exact camera, clip stem, track ID, source MP4, window, and cosine score or unavailable-score reason in the render manifest. Camera times use each source filename plus frame presentation time, without clock correction. All final MP4s decoded to their expected 3,511, 740 and 401 frames, respectively; every window met the one-second margins and representative source-aligned boxes were visually checked across all 26 sections. The final videos and source manifest are in `Handoff\Multi_Camera_Demos_20261202`. The renderer, visual QA and archived three-camera drafts are in `Experiments\Multi_Camera_Demo_20261202`.

The user then requested the top five **other** reviewed cars by cross-camera coverage. In the 26-group all-NVR reviewed cohort, no remaining car has seven verified cameras; the maximum is three. Ranked by distinct cameras and then reviewed sightings, the five selected groups were M04 silver hatchback (six sightings on three cameras), MR3-Q03 main-road car 03 (four on three), M02 white pickup with roof rack (three on three), MR1-Q03 (three on three), and MR3-Q01 main-road car 01 (three on three). Rendered all their reviewed sightings with the same track-length, bright-target/faint-other overlay. Durations were 42.3, 38.9, 56.1, 33.0 and 25.8 seconds; every MP4 decoded to its expected 423, 389, 561, 330 and 258 frames, respectively. The 19 new sections passed the one-second-margin check and a representative target-frame visual review. The render manifest now holds 45 sections across eight videos. The broader Occurra search index can propose additional links, but its unreviewed hits were not labelled as the same physical car in these videos.

At the user's request, all eight videos were re-rendered with small floating, rounded labels instead of full-width header and footer panels. The labels show vehicle, camera, sighting count, estimated recording time, track ID, Occurra cosine or an unavailable-score reason, in-view status, and section time. The label says the time is estimated because a burned-in CCTV clock can differ from filename-plus-PTS time. The target and other-vehicle boxes, all 45 source windows, per-section scores and target-box counts matched the previous manifest exactly. All eight replacements decoded to the same expected frame counts and durations, and representative frames were visually inspected. The previous full-width render is archived in the experiment folder.
