"""Run the local CH3/CH10 handoff pilot using existing SafeCity tracks."""
import argparse
import base64
import csv
import io
import json
import socket
import subprocess
import time
import urllib.error
import urllib.request
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

ROOT = Path(__file__).resolve().parent
FOOTAGE = ROOT.parent.parent / "Footages" / "A1"
A1 = ROOT.parent / "A1"
MODEL = ROOT / "models" / "Qwen3-VL-2B"
RUNTIME = ROOT / "runtime" / "llama-b12613"
# Seconds on an approximate 16:30 camera-overlay timeline. Local checks in the
# replay windows support these offsets to roughly one displayed second.
OFFSETS = {(3, "early"): 0, (10, "early"): 0, (3, "late"): 1805, (10, "late"): 1807}
NEAR_SECONDS = (-3, 8)
PROMPT = """Compare the two groups of CCTV vehicle crops. Top row is vehicle A, bottom row
is vehicle B. Each row shows one track, with up to two views of that vehicle.
Are A and B the same physical vehicle? Compare the body shape, roof or roof rails,
windows, trim, paint and wheels that actually appear. Ignore scene background,
camera overlays and plate text. A cropped or occluded view can be inconclusive.
Similar color alone is weak evidence. Return only one JSON object with fields
"verdict" (exactly one of "same", "different", "uncertain") and "reason" (one short
sentence about visible evidence). Use "uncertain" when the shared details are weak."""


@dataclass(frozen=True)
class Crop:
    path: Path
    elapsed: float
    box: tuple[int, int, int, int]
    quality: float


@dataclass
class Clip:
    channel: int
    session: str
    source: Path
    tracks: dict
    width: int
    height: int

    @property
    def offset(self):
        return OFFSETS[self.channel, self.session]


def read_clip(channel, session):
    hour = "163000" if session == "early" else "1700"
    video, = FOOTAGE.glob(f"NVR_ch{channel}_main_20261009{hour}*.mp4")
    export = A1 / video.stem
    summary = json.loads((export / "Data" / "summary.json").read_text(encoding="utf-8"))
    tracks = defaultdict(list)
    with (export / "Data" / "crops.csv").open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            if row["track_class"] == "car":
                box = tuple(int(row[key]) for key in ("x1", "y1", "x2", "y2"))
                crop = Crop(export / row["path"], float(row["elapsed_s"]), box, float(row["quality_score"]))
                tracks[int(row["track_id"])].append(crop)
    for group in tracks.values():
        group.sort(key=lambda crop: crop.elapsed)
    return Clip(channel, session, video, tracks, summary["video"]["width"], summary["video"]["height"])


def normalized_position(clip, crop):
    left, _, right, bottom = crop.box
    return (left + right) / (2 * clip.width), bottom / clip.height


def near_connector(clip, crop):
    x, y = normalized_position(clip, crop)
    return (x >= .66 and y >= .53) if clip.channel == 3 else (x <= .67 and y >= .62)


def motion(clip, crops):
    first, _ = normalized_position(clip, crops[0])
    last, _ = normalized_position(clip, crops[-1])
    return last - first


def candidates(origin, target, identifier):
    query = origin.tracks[identifier]
    exit_time = query[-1].elapsed + origin.offset
    outbound = 1 if origin.channel == 3 else -1
    if not near_connector(origin, query[-1]) or motion(origin, query) * outbound < .07:
        return []
    results = []
    for other_id, other in target.tracks.items():
        delay = other[0].elapsed + target.offset - exit_time
        if not NEAR_SECONDS[0] <= delay <= NEAR_SECONDS[1] or not near_connector(target, other[0]):
            continue
        inbound = 1 if target.channel == 10 else -1
        if len(other) > 1 and motion(target, other) * inbound < -.07:
            continue
        results.append({"track": other_id, "edge_gap_s": round(delay, 2),
                        "direction_observed": len(other) > 1 and abs(motion(target, other)) >= .05})
    return sorted(results, key=lambda row: (abs(row["edge_gap_s"]), row["track"]))


def representative_crops(crops):
    ranked = sorted(crops, key=lambda crop: crop.quality, reverse=True)
    first = ranked[0]
    other = max(ranked, key=lambda crop: (abs(crop.elapsed - first.elapsed) >= .40, crop.quality))
    return [first] if other is first else [first, other]


def pair_sheet(a, b):
    image = Image.new("RGB", (640, 548), "#20232a")
    draw = ImageDraw.Draw(image)
    for y, group, label in [(0, a, "A  |  Query"), (274, b, "B  |  Candidate")]:
        draw.text((12, y + 7), label, fill="white", font_size=20)
        for index, crop in enumerate(representative_crops(group)):
            with Image.open(crop.path) as photo:
                tile = ImageOps.contain(photo.convert("RGB"), (304, 226), Image.Resampling.LANCZOS)
            x = index * 320 + (320 - tile.width) // 2
            image.paste(tile, (x, y + 34 + (226 - tile.height) // 2))
    return image


def ask_vlm(url, sheet):
    buffer = io.BytesIO()
    sheet.save(buffer, format="JPEG", quality=92)
    data = base64.b64encode(buffer.getvalue()).decode("ascii")
    payload = {"messages": [{"role": "user", "content": [
        {"type": "text", "text": PROMPT},
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + data}},
    ]}], "temperature": 0, "max_tokens": 150,
        "response_format": {"type": "json_schema", "schema": {
            "type": "object", "required": ["verdict", "reason"], "additionalProperties": False,
            "properties": {"verdict": {"type": "string", "enum": ["same", "different", "uncertain"]},
                           "reason": {"type": "string"}},
        }}}
    started = time.monotonic()
    request = urllib.request.Request(url + "/v1/chat/completions", data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=150) as response:
        body = json.load(response)
    content = body["choices"][0]["message"]["content"]
    try:
        result = json.loads(content)
    except (TypeError, json.JSONDecodeError):
        result = {"verdict": "uncertain", "reason": "Unparseable model output", "raw": content}
    if result.get("verdict") not in {"same", "different", "uncertain"}:
        result = {"verdict": "uncertain", "reason": "Unexpected model verdict", "raw": result}
    result["wall_s"] = round(time.monotonic() - started, 2)
    return result


def server_command(port, device, image_min_tokens):
    server, = RUNTIME.rglob("llama-server.exe")
    language, = MODEL.glob("Qwen3VL-2B-Instruct-Q8_0.gguf")
    vision, = MODEL.glob("mmproj-Qwen3VL-2B-Instruct-Q8_0.gguf")
    command = [str(server), "--model", str(language), "--mmproj", str(vision),
            "--host", "127.0.0.1", "--port", str(port), "--device", device,
            "--mmproj-device", device, "--n-gpu-layers", "99", "--ctx-size", "4096",
            "--parallel", "1", "--no-ui"]
    if image_min_tokens is not None:
        command.extend(["--image-min-tokens", str(image_min_tokens)])
    return command


def pick_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_server(process, url, log):
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"VLM startup failed. See {log}")
        try:
            with urllib.request.urlopen(url + "/health", timeout=2) as response:
                if json.load(response).get("status") == "ok":
                    return
        except (OSError, urllib.error.URLError):
            time.sleep(.5)
    raise RuntimeError(f"VLM did not become ready. See {log}")


def compare_cases(cases, clips, url, output):
    results = []
    comparison_dir = output / "Evidence"
    comparison_dir.mkdir()
    for case in cases:
        origin = clips[case["source"], case["session"]]
        target = clips[13 - origin.channel, case["session"]]
        source_track = case["track"]
        shortlist = candidates(origin, target, source_track)
        if "probe_candidates" in case:
            shortlist = [{"track": item} for item in case["probe_candidates"]]
        print(f'{case["name"]}: {len(shortlist)} candidate(s)', flush=True)
        for candidate in shortlist:
            number = candidate["track"]
            sheet = pair_sheet(origin.tracks[source_track], target.tracks[number])
            sheet_path = comparison_dir / f'{case["name"]}__CH{target.channel}_{number}.jpg'
            sheet.save(sheet_path, quality=93)
            candidate.update(ask_vlm(url, sheet), evidence=sheet_path.relative_to(output).as_posix())
        accepted = [item["track"] for item in shortlist if item["verdict"] == "same"]
        selection = accepted[0] if len(accepted) == 1 else None
        results.append({**case, "target": target.channel, "candidates": shortlist,
                        "timing_pick": shortlist[0]["track"] if shortlist and "probe_candidates" not in case else None,
                        "appearance_pick": selection,
                        "decision": "linked" if selection is not None else "abstained"})
        (output / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--device", default="Vulkan2")
    parser.add_argument("--cases", type=Path, default=ROOT / "handoff_cases.json")
    parser.add_argument("--image-min-tokens", type=int)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    cases = json.loads(args.cases.read_text(encoding="utf-8-sig"))
    if args.smoke:
        cases = cases[:1]
    clips = {(ch, part): read_clip(ch, part) for ch in (3, 10) for part in ("early", "late")}
    args.output.mkdir(parents=True)
    port = pick_port()
    url = f"http://127.0.0.1:{port}"
    log = args.output / "vlm.log"
    with log.open("w", encoding="utf-8") as handle:
        server = subprocess.Popen(server_command(port, args.device, args.image_min_tokens), stdout=handle,
                                  stderr=subprocess.STDOUT)
        try:
            wait_server(server, url, log)
            print(f"Local VLM ready on {args.device}", flush=True)
            compare_cases(cases, clips, url, args.output)
        finally:
            server.terminate()
            server.wait(timeout=20)


if __name__ == "__main__":
    main()
