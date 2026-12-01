# B1–B4 and C1–C4 extraction

1 December 2026

The rollout covers 163 recordings across all eight B and C recorders. The source inventory is about 138.53 camera-hours, with six initial image sizes from 704×576 to 2560×1440. Source fingerprints are pinned before extraction. [Source inventory](source_inventory.json) · [Coverage preflight](../../Handoff/BC_Footage_Preflight/Coverage_Preflight.json).

Inference reuses YOLO26m at 5 sampled fps and 960-square FP16, with batch 12 and the locked tuned TrackTrack settings. Crop pixels retain the decoded resolution. A resolution switch starts a fresh tracking state and is logged with its PTS. Filename timestamps and raw PTS are retained, including B2 clips whose camera clock still needs alignment.

The six 30-second checks cover all initial source resolutions and both RTX 5070 Ti cards. The full batch starts after the checks pass. Each worker handles one recording, with four decoder threads and decode-ahead. The starting target is three workers per GPU. The scheduler interleaves recorders and starts their longest clips first. GPU 0 drives the desktop. Worker targets can change for later jobs without interrupting active recordings.

Initial throughput probes measured about 252 sampled frames/s at six workers, 254 at eight, 270 at ten, and 249–256 at twelve. The estimates use active clip progress and are sensitive to differing clip contents and startup timing. The target returned to five workers per GPU after the twelve-worker trial. Active clips stay assigned until they finish.

The user narrowed the active rollout to B1–B4 and capped it at three total workers due to workstation noise. The new coordinator handles 89 B recordings with two workers on GPU 0 and one on GPU 1. It adopted three running B clips without resetting their track state, reverified three completed B exports and preserved the interrupted staging folders. The pre-handoff status is in `bc_before_b_only.json`.

The B-only run finished with 89 verified recordings, 108,763 crops and 28,247 exported tracks. A final audit confirmed all 89 output folders and 1,003,345 sampled frames. Eight B1 clips logged resolution changes. [Verified totals](Final_B_Totals.json).

The C-only run covers 74 C1–C4 recordings and uses two workers on each GPU. The runner keeps C logs and status separate from the completed B batch. Seven earlier C staging folders hold partial attempts. The runner verifies any completed stage before reuse. [C preflight](preflight_c_status.json) · [C status](status_c.json) · [C batch log](batch_c_only.log).

The C-only run finished in about 1 hour 53 minutes. All 74 recordings passed the final audit with zero failures. The exports contain 73,859 crops, 27,419 tracks and 1,489,133 sampled frames. Each GPU completed 37 clips. [Verified C totals](Final_C_Totals.json).

Only verified full exports are published to `Exports/YOLO26m_TrackTrack/<recorder>/<recording>`. Verification covers source fingerprint, decoded time span, the pinned model and tracker, crop and track manifests, and a sample of JPEGs before promotion. Each failure is logged and retried once. A resumed run verifies existing outputs and can recover fully verified staged clips. Per-clip power reflects the whole board during its measurement interval.

[Live status](status.json) · [Preflight checks](preflight_status.json) · [Active B-only log](batch_b_only.log).
