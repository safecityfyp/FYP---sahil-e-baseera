"""Shared settings. Values here are defaults; per-camera overrides live in the camera registry."""

# COCO ids as returned by RF-DETR (91-category numbering).
COCO_VEHICLES = {2: "bicycle", 3: "car", 4: "motorcycle", 6: "bus", 8: "truck"}

EXTRACT = dict(
    detector="medium",          # RF-DETR size
    det_threshold=0.25,
    stride=2,                   # detect every 2nd frame (12.5 Hz at 25 fps)
    batch=8,
    track_activation=0.30,
    lost_buffer_s=4.0,
    match_threshold=0.80,
    crops_per_track=12,         # largest views kept for plates and attributes
    crop_max_side=960,
    min_crop_side=24,
    osd_probe_s=3.0,            # OCR the on-screen clock every frame for this long
    background_samples=40,
)

# Body-type dimension priors (metres): length, width, height, and 1-sigma of length.
# Pakistani fleet: small hatchbacks dominate (Alto 3.40, Mehran 3.30, Cultus 3.60, Wagon R 3.60),
# sedans 4.4-4.7 (City, Corolla, Civic), SUVs/crossovers 4.3-4.9, pickups 5.2-5.3 (Hilux, Revo).
BODY_PRIORS = {
    "small hatchback": (3.55, 1.58, 1.52, 0.18),
    "sedan": (4.50, 1.73, 1.47, 0.20),
    "suv": (4.55, 1.82, 1.70, 0.25),
    "pickup truck": (5.25, 1.82, 1.80, 0.25),
    "van": (3.90, 1.65, 1.90, 0.45),
    "bus": (9.0, 2.4, 3.0, 2.0),
    "truck": (7.0, 2.3, 2.8, 2.0),
    "motorcycle": (1.95, 0.75, 1.55, 0.15),   # height includes the rider
    "bicycle": (1.75, 0.6, 1.6, 0.10),
}

# Reference car used in the 9 Oct 2026 GPS drive (Suzuki Cultus 2017+, plate LEA-2940).
REFERENCE_CAR = dict(plate="LEA2940", length=3.600, width=1.600, height=1.540, wheelbase=2.425)

SPEED = dict(
    min_track_distance_m=8.0,
    min_track_duration_s=0.8,
    max_ground_px_metres=0.25,   # measurement zone: one pixel of error must move the ground point less than this
    edge_margin=0.02,            # drop boxes touching the frame edge
    occlusion_iou=0.10,          # drop boxes overlapping another vehicle this much
    edge_time_s=0.3,             # ignore the first and last moments of a track (vehicle half in view)
    max_fit_residual=0.12,       # box-model mismatch (fraction of box height) above which a box is not used
    accel_sigma=2.5,             # m/s^2, process noise of the constant-acceleration smoother
    tag_limit_kmh=30.0,
)

# Display names for the test videos (camera id and name from the SafeCity master camera list).
CAMERA_NAMES = {
    "A2-D7_10Min_QSChowk": "A2-D7 S Chowk to Q Chowk",
    "A2D2_JapanExit3Min": "A2-D2 Japan exit",
    "A2D4_Japan_10Min": "A2-D4 Japan gate entry",
    "A4-CH8-3MIN": "A4-CH8 Main gate exit inside",
    "A4CH6_3MIN": "A4-CH6 Main gate approach",
}
