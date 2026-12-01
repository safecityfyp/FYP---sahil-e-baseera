"""Check local Qwen attributes against existing, human-reviewed car references."""
import hashlib
import json
from pathlib import Path
import re
import statistics
import subprocess
import time
from urllib.parse import unquote
import urllib.request

from run import HANDOFF, OUTPUT, image_payload, pick_port, read_json, server_command, wait_server

SOURCE = HANDOFF / "A1_A4_Multi_Camera_Discovery"
PROMPT = (
    "Identify the main passenger vehicle in this CCTV crop from Pakistan. Give the "
    "manufacturer, model name, and exterior body paint color. Use unknown for a "
    "field when there is insufficient visual evidence. Ignore plate text, camera "
    "overlays, and the surroundings. Do not guess the year or trim."
)
EXPECTED = {
    "M00": (2, {"make": "suzuki", "model": "cultus", "color": "grey"}),
    "M01": (3, {"make": "suzuki", "model": "alto", "color": "white"}),
    "M03": (1, {"make": "toyota", "color": "white"}),
    "M05": (1, {"make": "suzuki", "color": "white"}),
}


def ask(url, path):
    fields = ("make", "model", "color")
    payload = {
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": PROMPT},
            {"type": "image_url", "image_url": {"url": image_payload([path])}},
        ]}],
        "temperature": 0,
        "max_tokens": 100,
        "response_format": {"type": "json_schema", "schema": {
            "type": "object",
            "properties": {field: {"type": "string"} for field in fields},
            "required": list(fields),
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
    observed = json.loads(body["choices"][0]["message"]["content"])
    return observed, round(time.perf_counter() - started, 3)


def matches(field, observed, expected):
    words = re.findall(r"[a-z0-9]+", observed.lower())
    if field == "color":
        return observed.strip().lower().replace("gray", "grey") == expected
    return expected in words


def main():
    cases = read_json(SOURCE / "Review_manifest.json")["cases"]
    port = pick_port()
    url = f"http://127.0.0.1:{port}"
    command = server_command(port, "Vulkan2", 1024)
    command[command.index("--mmproj-device") + 1] = "none"
    command.extend(["--no-mmproj-offload", "--no-warmup"])
    results = []
    log_path = OUTPUT / "attributes_server.log"
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            command, cwd=Path(command[0]).parent, stdout=log, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            wait_server(process, url, log_path)
            for case in cases:
                if case["id"] not in EXPECTED:
                    continue
                count, expected = EXPECTED[case["id"]]
                for anchor in case["anchors"][:count]:
                    path = (SOURCE / unquote(anchor["images"][0]["path"])).resolve(strict=True)
                    observed, seconds = ask(url, path)
                    checks = {
                        field: matches(field, observed[field], label)
                        for field, label in expected.items()
                    }
                    results.append({
                        "case": case["id"],
                        "camera": anchor["camera"],
                        "path": str(path),
                        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                        "expected": expected,
                        "observed": observed,
                        "checks": checks,
                        "seconds": seconds,
                    })
                    print(case["id"], anchor["camera"], observed, checks, seconds, flush=True)
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
    result = {
        "model": "Qwen3-VL-2B-Instruct Q8_0",
        "setup": "llama.cpp b12613, Vulkan2 language, CPU vision, 1024 minimum image tokens",
        "prompt": PROMPT,
        "reference_manifest": str(SOURCE / "Review_manifest.json"),
        "unique_vehicles": len(EXPECTED),
        "median_request_seconds": statistics.median(row["seconds"] for row in results),
        "scores": {
            field: {
                "correct": sum(row["checks"].get(field, False) for row in results),
                "scored": sum(field in row["checks"] for row in results),
            }
            for field in ("make", "model", "color")
        },
        "results": results,
    }
    (OUTPUT / "Vehicle_Attributes.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
