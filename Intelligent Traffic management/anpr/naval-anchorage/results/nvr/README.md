# NVR run: v1 vs v2 ANPR on 2-minute windows (9 Oct 2026)

95 cameras, 12 NVRs. Window: 16:35:00-16:37:00 where the recording covers it, else first long file +60 s (see camera_manifest in each NVR folder).

Layout: `<NVR>/results/<NVR>/<camera>/{v1,v2}/` with `annotated.mp4`, `contact_sheet.jpg` (only if plates were found), `events.csv`, `reads.csv`, `plates/`, `summary.json`.

Tables: `comparison_all_cameras.csv` (one row per camera), `comparison_by_nvr.csv`, `comparison_totals.csv`.
