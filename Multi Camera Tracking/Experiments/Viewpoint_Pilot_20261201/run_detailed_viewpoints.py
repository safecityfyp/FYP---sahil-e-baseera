"""Validate the coarse review and test a more detailed local viewpoint label."""
import argparse
import base64
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
from statistics import median
import subprocess
import urllib.request
from time import perf_counter

from PIL import Image, ImageOps

from run_viewpoint_pilot import HERE, PROJECT, digest, file_uri, pick_port, server_command, wait_server, write

REVIEW = PROJECT / "Handoff" / "Viewpoint_Review"
COARSE = HERE / "Viewpoint_Suggestions.json"
FIELDS = (
    "case_id", "entry_id", "role", "camera", "clip", "track", "frame",
    "suggested_view", "reviewed_view",
)
FINE = {
    "front_only": "front", "front_left": "front", "front_right": "front",
    "front_oblique_unknown_side": "front",
    "left_side": "side", "right_side": "side", "side_unknown": "side",
    "rear_only": "rear", "rear_left": "rear", "rear_right": "rear",
    "rear_oblique_unknown_side": "rear", "uncertain": "uncertain",
}
SWAP = {
    "front_left": "front_right", "front_right": "front_left",
    "rear_left": "rear_right", "rear_right": "rear_left",
    "left_side": "right_side", "right_side": "left_side",
}
PROMPT = (
    "Classify the viewpoint of the main car. Left and right mean the CAR'S own sides, as seen "
    "by someone seated in it facing forward. They do not mean left and right of the image. "
    "Use front_only or rear_only when that end faces the camera almost straight-on "
    "and there is little visible flank. Use front_left, front_right, rear_left or rear_right "
    "when both that end and a substantial flank are visible. Use left_side or right_side "
    "for a broadside view where the flank dominates and the end is barely visible. "
    "For a clear oblique end with ambiguous handedness, use front_oblique_unknown_side or "
    "rear_oblique_unknown_side. For a broadside car with ambiguous handedness use side_unknown. "
    "Use uncertain if the visible car shape is insufficient. Ignore plate text and backgrounds."
)


def records(data):
    return [
        (group["query"], track, photo)
        for group in data["cases"] for track in group["tracks"] for photo in track["images"]
    ]


def key(track, photo):
    return track["entry"], photo["frame"]


def validate(submission, review, *, allowed_views=None, archive_name="SafeCity_Viewpoint_Review.csv"):
    data = submission.read_bytes()
    table = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    if tuple(table.fieldnames or ()) != FIELDS:
        raise ValueError("CSV headers differ from the published review")
    expected = {}
    allowed_views = set(FINE.values()) if allowed_views is None else allowed_views
    for case, track, photo in records(review):
        expected[key(track, photo)] = (
            case, track["entry"], track["role"], track["camera"], track["clip"],
            str(track["track"]), str(photo["frame"]), photo["suggested_view"],
        )
    reviewed = {}
    for row in table:
        identifier = row["entry_id"], int(row["frame"])
        if identifier not in expected or identifier in reviewed or None in row:
            raise ValueError(f"Unknown or repeated crop {identifier}")
        if tuple(row[field] for field in FIELDS[:-1]) != expected[identifier]:
            raise ValueError(f"Submitted metadata changed for {identifier}")
        if row["reviewed_view"] not in allowed_views:
            raise ValueError(f"Missing or invalid reviewed view for {identifier}")
        reviewed[identifier] = row["reviewed_view"]
    if reviewed.keys() != expected.keys():
        raise ValueError("Missing crops in the returned review")
    archive = REVIEW / archive_name
    if archive.exists() and archive.read_bytes() != data:
        raise ValueError("A different viewpoint submission is already archived")
    if not archive.exists():
        archive.write_bytes(data)
    return reviewed, sha256(data).hexdigest()


def ask_view(url, path, *, mirrored=False):
    buffer = io.BytesIO()
    with Image.open(path) as source:
        image = source.convert("RGB")
        if mirrored:
            image = ImageOps.mirror(image)
        image.save(buffer, format="JPEG", quality=92)
    image_data = "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
    payload = {
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": PROMPT},
            {"type": "image_url", "image_url": {"url": image_data}},
        ]}],
        "temperature": 0,
        "max_tokens": 55,
        "response_format": {"type": "json_schema", "schema": {
            "type": "object",
            "properties": {"view": {"type": "string", "enum": list(FINE)}},
            "required": ["view"],
            "additionalProperties": False,
        }},
    }
    request = urllib.request.Request(
        url + "/v1/chat/completions", data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    started = perf_counter()
    with urllib.request.urlopen(request, timeout=25) as response:
        body = json.load(response)
    result = json.loads(body["choices"][0]["message"]["content"])["view"]
    if result not in FINE:
        raise ValueError("Unexpected detailed viewpoint value")
    return result, round(perf_counter() - started, 3)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("submission", type=Path)
    args = parser.parse_args()
    coarse = json.loads(COARSE.read_text(encoding="utf-8"))
    verified, csv_hash = validate(args.submission, coarse)
    print(f"Validated and archived all {len(verified)} coarse labels", flush=True)
    coarse_correct = sum(verified[key(t, p)] == p["suggested_view"] for _, t, p in records(coarse))
    port = pick_port()
    url = f"http://127.0.0.1:{port}"
    command = server_command(port, "Vulkan2", 1024)
    command[command.index("--mmproj-device") + 1] = "none"
    command.extend(["--no-mmproj-offload", "--no-warmup"])
    cases = []
    mirrors = []
    durations = []
    log = HERE / "detailed_viewpoint_server.log"
    with log.open("wb") as output:
        server = subprocess.Popen(
            command, cwd=Path(command[0]).parent, stdout=output, stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            wait_server(server, url, log)
            for group in coarse["cases"]:
                tracks = []
                for track in group["tracks"]:
                    photos = []
                    for image in track["images"]:
                        path = file_uri(image["path"])
                        if digest(path) != image["crop_sha256"]:
                            raise ValueError(f"Crop changed since coarse review: {path}")
                        fine, seconds = ask_view(url, path)
                        photos.append({**image, "reviewed_coarse": verified[key(track, image)],
                                       "original_coarse_suggestion": image["suggested_view"],
                                       "suggested_view": fine})
                        durations.append(seconds)
                    tracks.append({**track, "images": photos})
                cases.append({**group, "tracks": tracks})
                print(group["query"], [[p["suggested_view"] for p in t["images"]] for t in tracks], flush=True)

            # Take the first six images with a definite flank, at most two per case.
            # A reflection should preserve the visible end and swap left and right.
            for group in cases:
                candidates = [(t, p) for t in group["tracks"] for p in t["images"] if p["suggested_view"] in SWAP]
                for t, p in candidates[:min(2, 6 - len(mirrors))]:
                    reflected, _ = ask_view(url, file_uri(p["path"]), mirrored=True)
                    original = p["suggested_view"]
                    mirrors.append({
                        "entry": t["entry"], "frame": p["frame"], "original": original,
                        "expected_under_flip": SWAP[original], "observed_under_flip": reflected,
                        "consistent": reflected == SWAP[original],
                    })
                if len(mirrors) == 6:
                    break
        finally:
            if server.poll() is None:
                server.terminate()
                server.wait(timeout=10)
    fine_correct = sum(FINE[p["suggested_view"]] == p["reviewed_coarse"] for _, _, p in records({"cases": cases}))
    result = {
        "model": coarse["model"],
        "coarse_review_sha256": csv_hash,
        "original_coarse_agreement": coarse_correct,
        "collapsed_fine_agreement": fine_correct,
        "scope": "Coarse labels are human-reviewed. Fine labels await review. Mirror tests measure consistency only.",
        "prompt": PROMPT, "crop_count": len(verified),
        "median_seconds_per_crop": median(durations),
        "mirror_checks": mirrors, "cases": cases,
    }
    write(HERE / "Detailed_Viewpoint_Results.json", result)
    print(f"Coarse agreement {coarse_correct}/{len(verified)}, collapsed fine {fine_correct}/{len(verified)}, "
          f"mirror consistency {sum(r['consistent'] for r in mirrors)}/{len(mirrors)}")


if __name__ == "__main__":
    main()
