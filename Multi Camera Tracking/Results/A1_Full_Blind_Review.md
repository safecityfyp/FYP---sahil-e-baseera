# Full A1 blind crop review

29 November 2026 · SafeCity vehicle Re-ID

The 28-case review covered all nine A1 cameras. The submitted CSV contained all 56 pipeline judgments. Case IDs, cameras, categories and source times matched the frozen review sheet. Candidate crops came from both exports by position and time, with pipeline order randomized per case.

| Review result | YOLO11m + BoT-SORT 90 | YOLO26m + tuned TrackTrack |
|---|---:|---:|
| Cases with candidates displayed | 26/28 | 15/28 |
| Marked one ID | 24/28 | 15/28 |
| Marked split across IDs | 1/28 | 0/28 |
| Marked wrong vehicle or join in the track field | 0/28 | 0/28 |
| Marked usable crop | 3/28 | 5/28 |
| Marked poor or partial crop | 6/28 | 3/28 |
| Marked no matching crop | 19/28 | 20/28 |

Two cases had a usable crop from each pipeline. The YOLO26m-only cases were a bus, a motorcycle and a car. The YOLO11m-only case was a truck. Twenty-two cases had neither side marked usable. The review includes parked vehicles, the CH8 PTZ view and overlapping vehicles. The one reported split was described as multiple parked cars, leaving the physical identity of the crop candidates unresolved.

The two review questions measure different things. Sixteen YOLO11m sides and seven YOLO26m sides marked one ID also reported no matching crop. Consequently, one-ID judgments alone cannot be interpreted as correct identity continuity for the target. Candidate retrieval can miss valid crops, and selection from the union of the exports cannot reveal vehicles missed by both pipelines. The usability tally is a paired audit of the displayed samples. It cannot establish full-footage recall, continuity or a definitive pipeline winner.

After inspecting the exported photos, the user selected **YOLO26m + tuned TrackTrack** for A2–A4. Its completed A1 run yielded 31,207 crops versus 43,957 for YOLO11m + BoT-SORT 90 on identical frames. The source-checked follow-up tied on complete trajectories and observed fewer splits with tuned YOLO26m. The decision combines this evidence with the user's assessment of the exported crops. [Locked preset and rollout plan](../checkpoint.md)

[Archived review CSV](../Experiments/A1_Full_Paired_20261129/Review/SafeCity_A1_Full_Blind_Review.csv) · [Review sheet](../Experiments/A1_Full_Paired_20261129/Review/A1_Blind_Track_Review.html)
