# Multi Camera Tracking

Vehicle detection, local tracking and query-based cross-camera vehicle retrieval for Naval Anchorage.
The module contains the extraction tools, frozen encoder adapters, index builders, review tools,
evaluation scripts and historical experiment reports.

## Layout

- `.ModelForRun/` contains the original extraction utilities and encoder adapters.
- `Experiments/` contains versioned detector/tracker, retrieval, graph and evaluation workflows.
- `Handoff/` contains review builders and demonstration instructions.
- `Results/` contains detector/tracker comparison reports.
- `checkpoint.md` and `SafeCity_Complete_History.md` preserve the recorded project history.

## Running locally

Use Python 3.12 and the package inventory in `.ModelForRun/requirements-installed.txt`.
The historical locked detector requires Ultralytics 8.4.0 and the separate TrackTrack runtime 8.4.63.
Supply those runtimes, model weights, authorized footage, canonical export manifests and reviewed
identity data locally. The scripts retain their historical Windows paths and sibling module imports.
Adapt project/model paths to your workstation before execution.

```powershell
python Experiments/A1_Full_Paired_20261129/run.py --help
python Experiments/Occurra_Full_NVR_20261202/index_tracks.py --help
```

Extraction writes native crops and sparse metadata. The Occurra index builder pools selected crop
embeddings into track vectors. Search ranks candidate sightings, and human review records identity
decisions. Graph priors use road connectivity and clock evidence. The scripts are research workflows
with local data dependencies. Their historical reports describe the original evaluation scope.

## Data kept outside Git

Footage, vehicle and plate images, montage media, model weights, embeddings, binary indices,
generated manifests and private review datasets are supplied separately. Environments, downloaded
runtimes, caches and logs are excluded. Keep every added file below 5 MB and check new text for
credentials and private network addresses before publication.

## Import history

The historical commits import complete surviving file snapshots. Their author and committer dates
use the latest source-file modification time within each commit, in UTC. Intermediate versions were
not reconstructed. This README and the ignore rules were added at repository import time.
