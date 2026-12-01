"""Small, local-only check of crop and track triage on reviewed A footage."""
import base64
import hashlib
import io
import json
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageOps

OUTPUT = Path(__file__).resolve().parent
PROJECT = OUTPUT.parents[1]
HANDOFF = PROJECT / "Handoff"
INDEPENDENT = HANDOFF / "A1_A4_Independent_Graph"
CHALLENGE = HANDOFF / "A1_A4_Cross_Site_Challenge"
sys.path.insert(0, str(PROJECT / ".ModelForRun"))
from handoff_pilot import pick_port, server_command, wait_server


CROP_PROMPT = (
    "Inspect the main vehicle in this CCTV crop. Report its viewpoint as front, rear, "
    "side, or uncertain. For an oblique view use front or rear if that end is clearly "
    "visible, and side if the image is primarily broadside. Label quality usable if "
    "most of the vehicle is visible and clear enough to compare its body, partial if "
    "much of the vehicle is missing or obscured, blurry if detail is too soft, or "
    "uncertain if you cannot tell. Give one short visual reason. Ignore plate text."
)
TRACK_PROMPT = (
    "The left and right images are frames from one automatic CCTV track. Report mixed "
    "if they clearly show different vehicles, consistent if their appearance agrees, "
    "or uncertain if the images are insufficient. Compare visible body type, shape and "
    "color and allow for a change in angle. Give one short visual reason. Ignore plate text."
)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def crop_path(record):
    return Path(urllib.request.url2pathname(urlsplit(record["path"]).path))


def reviewed_cases():
    for case, view in [
        ("IG4-Q03", "rear"),
        ("IG4-Q03-G03", "front"),
        ("IG1-Q03", "rear"),
        ("IG1-Q03-G04", "front"),
        ("IG2-Q05", "side"),
    ]:
        yield case, [INDEPENDENT / "Masked_Crops" / f"{case}.png"], {
            "view": view, "quality": "usable"
        }
    independent = read_json(INDEPENDENT / "Review_manifest.json")
    partial = next(
        candidate
        for cohort in independent["cohorts"]
        for query in cohort["queries"]
        for candidate in query["gallery"]
        if candidate["id"] == "IG1-Q01-G05"
    )
    yield partial["id"], [crop_path(partial["images"][0])], {"quality": "partial"}
    challenge = read_json(CHALLENGE / "Review_manifest.json")
    gallery = next(case["gallery"] for case in challenge["cases"] if case["id"] == "CS08")
    for candidate in gallery:
        if candidate["id"] in {"CS08-04", "CS08-05"}:
            images = candidate["sighting"]["images"]
            yield candidate["id"], [crop_path(image) for image in images], {"track": "mixed"}


def image_payload(paths):
    with Image.open(paths[0]) as image:
        result = image.convert("RGB")
    if len(paths) == 2:
        with Image.open(paths[1]) as image:
            right = image.convert("RGB")
        sheet = Image.new("RGB", (640, 240), "#20232a")
        for x, frame in [(0, result), (320, right)]:
            tile = ImageOps.contain(frame, (310, 230))
            sheet.paste(tile, (x + (320 - tile.width) // 2, (240 - tile.height) // 2))
        result = sheet
    buffer = io.BytesIO()
    result.save(buffer, format="JPEG", quality=92)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def ask(url, paths):
    if len(paths) == 2:
        prompt = TRACK_PROMPT
        fields = {"track": ["mixed", "consistent", "uncertain"]}
    else:
        prompt = CROP_PROMPT
        fields = {
            "view": ["front", "rear", "side", "uncertain"],
            "quality": ["usable", "partial", "blurry", "uncertain"],
        }
    properties = {name: {"type": "string", "enum": choices} for name, choices in fields.items()}
    properties["reason"] = {"type": "string"}
    payload = {
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": image_payload(paths)}},
        ]}],
        "temperature": 0,
        "max_tokens": 100,
        "response_format": {"type": "json_schema", "schema": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        }},
    }
    request = urllib.request.Request(
        url + "/v1/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    started = time.perf_counter()
    with urllib.request.urlopen(request, timeout=25) as response:
        body = json.load(response)
    reply = body["choices"][0]["message"]["content"]
    return json.loads(reply), round(time.perf_counter() - started, 3)


def main():
    cases = list(reviewed_cases())
    for _, paths, _ in cases:
        for path in paths:
            if not path.is_file():
                raise FileNotFoundError(path)
    port = pick_port()
    device = "Vulkan2"
    url = f"http://127.0.0.1:{port}"
    image_min_tokens = 1024
    command = server_command(port, device, image_min_tokens)
    command[command.index("--mmproj-device") + 1] = "none"
    command.extend(["--no-mmproj-offload", "--no-warmup"])
    results = []
    log_path = OUTPUT / "server.log"
    with log_path.open("wb") as log:
        started = time.perf_counter()
        process = subprocess.Popen(
            command, cwd=Path(command[0]).parent, stdout=log, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            wait_server(process, url, log_path)
            startup = round(time.perf_counter() - started, 3)
            for case, paths, expected in cases:
                observed, seconds = ask(url, paths)
                checks = {field: observed.get(field) == value for field, value in expected.items()}
                results.append({
                    "case": case,
                    "inputs": [
                        {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                        for path in paths
                    ],
                    "expected": expected,
                    "observed": observed,
                    "checks": checks,
                    "seconds": seconds,
                })
                print(case, observed, checks, seconds, flush=True)
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
    report = {
        "model": "Qwen3-VL-2B-Instruct Q8_0",
        "device": device,
        "vision_device": "CPU",
        "image_min_tokens": image_min_tokens,
        "llama_cpp_build": "b12613",
        "startup_seconds": startup,
        "median_request_seconds": statistics.median(result["seconds"] for result in results),
        "results": results,
    }
    (OUTPUT / "Results.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
