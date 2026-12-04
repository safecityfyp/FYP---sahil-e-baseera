# Command and Control Center (Safe City Anchorage)

Operator app for the Naval Anchorage society CCTV network: society map, video wall, violations with
human-verified plates and e-Challan, vehicle search with graph-aware Re-ID and bridge search, statistics
and telemetry. Demo mode replays the 9 Oct recordings; Live mode processes selected cameras online.

- `app/` server (Python, stdlib HTTP), live worker, ANPR, web front-end
- `prep/` the offline pipeline that built the demo data
- `design/` design tokens and the map prototype
- `docs/` work summary, technical notes, code guide, presentation guide

Start-up commands and a file-by-file guide are in `docs/CODE_GUIDE.md`. Recordings, model weights,
caches and review images are not in git (see `.gitignore`).
