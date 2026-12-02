# Local rebuild run, 2 Dec 2026

Results of the 50-camera Cultus validation run of navspeed, rebuilt and run on the
GPU workstation (DESKTOP-FYPAS88, `D:\Oc16CCTV\SpeedEstimation`) with YOLO26m + TrackTrack.

- `SPEED_REPORT.md`: method, per-camera calibration and per-second error against the 1 Hz GPS track.
- `per_second.csv`: estimated vs GPS speed for every scored second (sheet clock offset and aligned).
- `cultus_contact_sheet.jpg`: the Cultus pick in each camera, used to check identity.
- `A1-CH6_frame_preview.jpg`: one frame of the annotated 2-minute clips (per-second speed, 30 km/h flag).

Headline: 36 of 50 cameras scored; median per-camera error 2.5 km/h with each camera
clock aligned, 6.6 km/h with the Master Camera List offsets as given.

Not included here: the rebuilt pipeline code, the 50 per-camera config files and the
50 annotated videos (3.6 GB). They are on the workstation and not on this laptop.
