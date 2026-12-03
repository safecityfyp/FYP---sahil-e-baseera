"""Paths and artifact provenance for Safe City Anchorage P0."""
import csv
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
OUT = APP / 'data/v1'
P = Path(r'D:\Oc16CCTV\SafeCity-Vehicle-ReID')
S = Path(r'D:\Oc16CCTV\SpeedEstimation')
M = Path(r'D:\FYP - Resource\Mapping\graph_output')
SURVEY = M.parents[1]
CAP = Path(r'D:\Oc16CCTV\Car Captured')
DL = Path(r'C:\Users\User\Downloads')
V2 = DL / 'safecity_main_road_graph_v2.json'
KML = DL / 'naval_anchorage_cameras_V5.kml'
GPS = SURVEY / 'GPS Track.xlsx'
SHEET = SURVEY / 'NVR-Survey Mapping.xlsx'
BATCH = P / 'CropBatchStatus.csv'
ALL = P / 'Experiments/Occurra_All_NVR_20261202'
COHORT = ALL / 'Cohort.json'
DEMO = P / 'Handoff/Multi_Camera_Demos_20261202/All_Reviewed_Manifest.json'
THREAD = Path(r'D:\Codex Folder\01a21974-4475-7df0-8a2f-08846fe9e38a')
PACK = THREAD / 'SafeCity_App_Context_Pack.md'
EXCLUDED = {'A3-CH13', 'A3-CH14'}
EXCLUDED_REASON = 'excluded: outside society'
META_ROOT = S / 'runs'
PREP = APP / 'prep'


def normalize(camera):
    return re.sub(r'-(D|CH)(\d+)$', lambda m: f'-D{int(m[2]):02d}' if m[1]=='D'
                  else f'-CH{int(m[2])}', camera.strip().upper())


def key(value):
    if isinstance(value, dict):
        value = (value['camera'], value.get('clip', value.get('clip_stem')), value.get('track', value.get('track_id')))
    return (normalize(value[0]), value[1], int(value[2]))


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def rows(path):
    path = Path(path)
    try:
        text = path.read_text(encoding='utf-8-sig')
    except UnicodeDecodeError:
        text = path.read_text(encoding='cp1252')
    import io
    return list(csv.DictReader(io.StringIO(text, newline='')))


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def save(path, value):
    path = Path(path)
    assert path.resolve().is_relative_to(OUT.resolve()), path
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_suffix(path.suffix + '.tmp')
    staged.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False, default=str)+'\n', encoding='utf-8')
    staged.replace(path)


def provenance(outputs, schemas, sources, script):
    path = OUT / 'provenance.json'
    manifest = read(path) if path.exists() else {'version': 1, 'sources': {}, 'artifacts': {}}
    inputs = sorted({str(Path(p).resolve()) for p in [*sources, script, PREP / 'common.py']})
    for name in inputs:
        file = Path(name)
        st = file.stat()
        old = manifest['sources'].get(name)
        if not old or old['size'] != st.st_size or old['mtime_ns'] != st.st_mtime_ns:
            manifest['sources'][name] = {
                'sha256': digest(file), 'size': st.st_size, 'mtime_ns': st.st_mtime_ns
            }
    for output, schema in zip(outputs, schemas, strict=True):
        file = (OUT / output).resolve()
        assert file.is_relative_to(OUT.resolve())
        manifest['artifacts'][output] = {
            'sha256': digest(file), 'script': str(Path(script).resolve()),
            'source_files': inputs, 'schema': schema,
        }
    save(path, manifest)


def clip_inventory():
    inventory = {}
    for row in rows(BATCH):
        camera, stem = normalize(row['camera']), Path(row['source']).stem
        folder = Path(row['output'])
        summary_path = folder / 'Data/summary.json'
        summary = read(summary_path)
        filename_stamp = re.search(r'(\d{14})', stem)[1]
        inventory[camera, stem] = {
            'camera': camera, 'clip_stem': stem, 'source': row['source'], 'canonical_output': str(folder),
            'summary_path': str(summary_path),
            'start': datetime.strptime(filename_stamp, '%Y%m%d%H%M%S'),
            'duration': float(row['seconds']), 'meta': summary
        }
    return inventory


def capture_rows(inv):
    historic = {s['camera'] for s in read(DEMO)[0]['segments']}
    captures = []
    for row in rows(CAP / 'Capture Index.csv'):
        alias = row['Camera']
        cam = normalize(alias)
        if cam in historic or cam in EXCLUDED:
            continue
        start = Path(row['Source video']).stem
        matches = [k for k in inv if k[0] == cam and (k[1] == start or k[1].startswith(start+'('))]
        if len(matches) != 1:
            raise ValueError((cam, start, matches))
        meta_path = META_ROOT / alias / 'meta.json'
        meta = read(meta_path)
        assert Path(inv[matches[0]]['source']).resolve() == Path(meta['source']).resolve()
        captures.append({
            'camera': cam, 'clip_stem': matches[0][1], 'overlay_clock': row['Footage time'],
            'image': str(CAP / row['Image']), 'pts_s': meta['capture_pts'], 'time_basis': row['Time basis'],
            'clock_source': str(meta_path), 'raw_camera': alias,
        })
    captures.append({
        'camera': 'C4-D03', 'clip_stem': 'D03_20261009164552', 'overlay_clock': '17:05:15',
        'image': str(CAP / 'C4-D3_(17-05-15).jpg'), 'pts_s': 1163.458,
        'time_basis': 'Visible camera clock, aligned image', 'clock_source': str(PACK), 'raw_camera': 'C4-D3',
    })
    return captures
