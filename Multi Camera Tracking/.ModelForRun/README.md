# SafeCity A1 vehicle crop pipeline

The project output root is D:\Oc16CCTV\SafeCity-Vehicle-ReID. The model weights, scripts, local Python environment, and package cache are in .ModelForRun. The pre-existing YOLO11m weights and environment were reused. The detector runs locally on physical GPU 1, the display-disabled RTX 5070 Ti at PCI 03:00.0.

## A1 recording exports

The folder name matches the original MP4 stem. Each verified output contains:

- Crops with full-resolution JPEGs grouped by predicted class and clip-local track ID.
- Data with VehicleTracks.xlsx, crops.csv, tracks.csv, summary.json and run.log. The workbook has Summary, Crops and Tracks tabs. Track rows include filter results, including tracks that exported zero crops.
- Overview with numbered PNG pages, up to 25 tracks per page. Each exported track contributes its highest-ranked crop exactly once. Car tracks come first, followed by buses, trucks and motorcycles.

A1\BatchStatus.csv tracks clip coverage and per-class crop counts. The earlier trial and its 16 reviewed examples are archived under the first Channel 1 recording in Data\PreviousExport. Crop coordinates use exclusive right and bottom bounds. Recording time is the filename start plus the relative frame presentation timestamp. The first Channel 1 recording's camera overlay read one to two seconds behind that estimate at checked points. Track IDs can split or switch and are local to each clip.

The batch samples 5 frames per second at a 960-pixel inference size to balance coverage and runtime across 18 recordings. Each track retains up to eight crops. Motorcycle crops require a matched person detection at 0.35 confidence and include the union of the motorcycle and rider bounds. The rider association uses image geometry and can confuse a nearby person with a rider. Trucks require crop confidence of at least 0.80, at least three qualifying observations, and at least 85% of the track's weighted class vote. Overlapping car predictions suppress truck candidates. This favors precision and can omit distant or obscured trucks. The A1 truck overview representatives also received a visual check. Where a truck track was rejected, Data\truck_review.csv records the excluded crop paths and reasons.

## Run or resume A1

Use the local Python executable and the bundled Node executable for Excel export.

```powershell
Set-Location -LiteralPath 'D:\Oc16CCTV\SafeCity-Vehicle-ReID\.ModelForRun'
$node = 'C:\Program Files\WindowsApps\OpenAI.CodexPrimaryRuntime.v26-1118-904-0_26.1118.904.0_x64__3k8sg7r9htsxt\dependencies\node\bin\node.exe'
.\.venv\Scripts\python.exe .\run_a1.py --node $node --gpu 1 --workers 3
```

Completed recordings are reused on resume. Use --only followed by exact video stems for a targeted run. Use --workers 1 for sequential processing. The Excel exporter uses the installed Codex spreadsheet library through the runtime\node_modules junction. If a Codex runtime update changes that path, point the junction and the Node argument at the new bundled dependency location.



## CH3–CH10 handoff pilot

The handoff scripts reuse the existing car crops and original MP4s. Run them from the tools folder. The VLM server binds to the local PC during scoring and exits before rendering.

```powershell
$dest = '..\Handoff\CH3-CH10_Repeat'
.\.venv\Scripts\python.exe .\handoff_pilot.py --device Vulkan2 --output $dest
.\.venv\Scripts\python.exe .\handoff_replay.py $dest
```

Vulkan2 mapped to PCI bus 03:00.0 on this PC when checked. Use the bundled llama-server executable with --list-devices and compare adapter PCI buses using vulkaninfo if the device order changes. The pilot uses Qwen3-VL-2B-Instruct Q8_0 with the matching Q8_0 vision encoder. The published weights are pinned to revision 52d6c8ffea26cc873ac5ad116f8631268d7eb503. The crop extractor and handoff pilot use the existing project Python environment.

handoff_cases.json records the visually reviewed crossings, two constructed negative probes and the wrong-direction case. The shortlist uses connector-zone position, movement from the saved crop boxes, and approximate edge timing. It retains candidates whose direction is unclear from a single crop. The local VLM compares up to two views per track and links a vehicle only when exactly one candidate receives a same verdict. The case list and the short evaluation report support a repeatable pilot.

## Full-view search

Use handoff_full_view.py to search all recorded car tracks from the input exports without connector zones. See the results and query examples in Handoff\A1_Full_View\README.md at the project root.
