"""Render the CH3/CH10 pilot replay and report from scored handoffs."""
import argparse
import json
import math
from fractions import Fraction
from pathlib import Path

import av
import cv2
import numpy as np

from handoff_pilot import NEAR_SECONDS, read_clip

SIZE = (640, 360)
FPS = 12
REPLAYS = ("alto", "white_black_roof", "cultus")


def sampled_frames(clip, start, count):
    with av.open(str(clip.source)) as video:
        stream = video.streams.video[0]
        video.seek(int(start / stream.time_base), stream=stream)
        frames = iter(video.decode(stream))
        frame = next(frames)
        for index in range(count):
            elapsed = start + index / FPS
            while frame.time < elapsed - .00001:
                frame = next(frames)
            yield frame.reformat(width=SIZE[0], height=SIZE[1], format="bgr24").to_ndarray(), frame.time


def draw_track(image, clip, track, elapsed, shared, color):
    if track is None:
        return
    closest = min(clip.tracks[track], key=lambda crop: abs(crop.elapsed - elapsed))
    if abs(closest.elapsed - elapsed) > .36:
        return
    left, top, right, bottom = closest.box
    x1, x2 = round(left * SIZE[0] / clip.width), round(right * SIZE[0] / clip.width)
    y1, y2 = round(top * SIZE[1] / clip.height), round(bottom * SIZE[1] / clip.height)
    cv2.rectangle(image, (x1, y1), (x2, y2), color, 2)
    cv2.putText(image, f"{shared} / track {track}", (max(8, x1), max(18, y1 - 5)),
                cv2.FONT_HERSHEY_SIMPLEX, .49, color, 2, cv2.LINE_AA)


def draw_zone(image, channel):
    left = int(SIZE[0] * .66) if channel == 3 else 2
    right = SIZE[0] - 3 if channel == 3 else int(SIZE[0] * .67)
    top = int(SIZE[1] * (.53 if channel == 3 else .62))
    shade = image.copy()
    cv2.rectangle(shade, (left, top), (right, SIZE[1] - 4), (27, 146, 202), -1)
    cv2.addWeighted(shade, .15, image, .85, 0, image)
    cv2.rectangle(image, (left, top), (right, SIZE[1] - 4), (68, 194, 235), 1)
    cv2.putText(image, "Connector zone", (left + 5, top + 15), cv2.FONT_HERSHEY_SIMPLEX,
                .42, (68, 194, 235), 1, cv2.LINE_AA)


def replay(path, case, clips, index):
    source = clips[case["source"], case["session"]]
    target = clips[case["target"], case["session"]]
    a = source.tracks[case["track"]]
    match = case["appearance_pick"]
    target_id = match if match is not None else case["expected"][0]
    b = target.tracks[target_id]
    is_link = match is not None
    common_start = min(a[-1].elapsed + source.offset, b[0].elapsed + target.offset) - 5
    duration = max(11, b[0].elapsed + target.offset - common_start + 5)
    count = math.ceil(duration * FPS)
    source_frames = sampled_frames(source, common_start - source.offset, count)
    target_frames = sampled_frames(target, common_start - target.offset, count)
    badge = "VLM linked" if is_link else "VLM abstained | reference tracks shown"
    shared = f"PILOT-{index:02}" if is_link else "Reference"
    color = (96, 235, 125) if is_link else (90, 210, 255)
    with av.open(str(path), "w") as video:
        encoder = video.add_stream("libx264", rate=FPS)
        encoder.width, encoder.height = SIZE[0] * 2, SIZE[1] + 90
        encoder.pix_fmt = "yuv420p"
        encoder.options = {"preset": "fast", "crf": "20"}
        for (left, t1), (right, t2) in zip(source_frames, target_frames, strict=True):
            draw_zone(left, source.channel)
            draw_zone(right, target.channel)
            draw_track(left, source, case["track"], t1, shared, color)
            draw_track(right, target, target_id, t2, shared, color)
            canvas = np.full((SIZE[1] + 90, SIZE[0] * 2, 3), (29, 25, 19), dtype=np.uint8)
            canvas[48:48+SIZE[1], :SIZE[0]] = left
            canvas[48:48+SIZE[1], SIZE[0]:] = right
            font = cv2.FONT_HERSHEY_SIMPLEX
            cv2.putText(canvas, f"CH{source.channel} | source", (16, 32), font, .68, (255, 255, 255), 2)
            cv2.putText(canvas, f"CH{target.channel} | candidate", (656, 32), font, .68, (255, 255, 255), 2)
            cv2.putText(canvas, badge, (16, 433), font, .55, color, 1, cv2.LINE_AA)
            cv2.putText(canvas, "Approximate alignment | boxes from saved crop observations",
                        (590, 433), font, .44, (220, 220, 220), 1, cv2.LINE_AA)
            frame = av.VideoFrame.from_ndarray(canvas, format="bgr24")
            for packet in encoder.encode(frame):
                video.mux(packet)
        for packet in encoder.encode():
            video.mux(packet)
    with av.open(str(path)) as check:
        if check.streams.video[0].frames != count:
            raise RuntimeError(f"Incomplete replay: {path}")


def report(output, cases):
    positives = [case for case in cases if case["expected"]]
    probes = [case for case in cases if "probe_candidates" in case]
    timing = sum(case["timing_pick"] in case["expected"] for case in positives)
    visual = sum(case["appearance_pick"] in case["expected"] for case in positives)
    visual_abstain = sum(case["appearance_pick"] is None for case in positives)
    probe_abstain = sum(case["appearance_pick"] is None for case in probes)
    natural_negatives = [case for case in cases if not case["expected"] and "probe_candidates" not in case]
    gate_abstentions = sum(not case["candidates"] for case in natural_negatives)
    latencies = [row["wall_s"] for case in cases for row in case["candidates"]]
    lines = [
        "# SafeCity CH3–CH10 handoff pilot", "",
        "Local model: Qwen3-VL-2B-Instruct, Q8_0, through llama.cpp. The shortlisting baseline uses "
        "normalized connector zones, the track's movement when available, and an edge-to-edge window "
        f"of {NEAR_SECONDS[0]} to {NEAR_SECONDS[1]} seconds.", "",
        f"- Timing picks on selected known positives: **{timing}/{len(positives)}**.",
        f"- Correct unique VLM links: **{visual}/{len(positives)}**, with **{visual_abstain}** abstentions.",
        f"- Abstentions on constructed mismatched-vehicle probes: **{probe_abstain}/{len(probes)}**.",
        f"- Wrong-direction cases excluded by the zone gate: **{gate_abstentions}/{len(natural_negatives)}**.",
        f"- Mean local VLM request time across {len(latencies)} comparisons: **{sum(latencies) / len(latencies):.2f} s**.",
        "", "The positives were chosen from visible, reviewable crossings. The mismatched-vehicle "
        "probes were constructed for this pilot outside the timing shortlist. These counts describe "
        "the pilot cases. Edge gaps use the last and first saved crops, approximate camera-overlay "
        "alignment, and one-second overlay resolution. The prompts ask the model to ignore plate text.",
        "", "| Case | Track queried | Expected CH/track | Timing pick | VLM pick |",
        "| --- | --- | --- | ---: | ---: |",
    ]
    for case in cases:
        target = ", ".join(str(item) for item in case["expected"])
        lines.append(f'| {case["name"]} | CH{case["source"]} #{case["track"]} | '
                     f'{f"CH{case['target']} #{target}" if target else "No match"} | '
                     f'{case["timing_pick"] or "-"} | {case["appearance_pick"] or "Abstained"} |')
    lines.extend(["", "The Evidence folder contains the comparison images. results.json contains "
                  "candidate gaps, model verdicts and reasons. The replay boxes come from sampled crop observations.", ""])
    (output / "README.md").write_text("\n".join(lines), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = json.loads((args.output / "results.json").read_text(encoding="utf-8"))
    clips = {(ch, part): read_clip(ch, part) for ch in (3, 10) for part in ("early", "late")}
    for index, name in enumerate(REPLAYS, 1):
        case = next(item for item in result if item["name"] == name)
        replay(args.output / f"{index:02}_{name}.mp4", case, clips, index)
    report(args.output, result)


if __name__ == "__main__":
    main()
