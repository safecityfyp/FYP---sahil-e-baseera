"""Align three archived reference frames to their source PTS."""
from datetime import datetime, timedelta
import json
from pathlib import Path, PureWindowsPath
import re
import sys

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0, str(PROJECT / "Handoff" / "A1_A4_Cross_Camera_Review"))
from prepare import CAPTURES, FOOTAGE, capture_alignment, canonical, read_csv

HYPOTHESES = {"B2-CH2": 3, "B3-CH4": 0, "C1-D02": 0}


def align_references(hypotheses):
    results = []
    for row in read_csv(CAPTURES / "Capture Index.csv"):
        camera = canonical(row["Camera"])
        if camera not in hypotheses:
            continue
        filename = PureWindowsPath(row["Source video"]).name
        source = FOOTAGE / camera.split("-")[0] / filename
        start = datetime.strptime(re.search(r"\d{14}", filename)[0], "%Y%m%d%H%M%S")
        overlay = datetime.fromisoformat(f"{start.date()}T{row['Footage time']}")
        guess = (overlay + timedelta(hours=hypotheses[camera]) - start).total_seconds()
        photo = CAPTURES / row["Image"]
        _, elapsed, global_error, _ = capture_alignment(source, photo, guess, (0.5, 0.5))
        offset = (overlay - (start + timedelta(seconds=elapsed))).total_seconds()
        result = {
            "camera": camera,
            "source": str(source),
            "capture": str(photo),
            "overlay": overlay.isoformat(),
            "aligned_elapsed_s": round(elapsed, 3),
            "overlay_minus_filename_plus_pts_s": round(offset, 3),
            "mean_absolute_gray_error": round(global_error, 3),
            "status": "frame_aligned" if global_error < 8 and abs(elapsed - guess) < 40 else "unresolved",
        }
        results.append(result)
        print(result, flush=True)
    if {row["camera"] for row in results} != hypotheses.keys():
        raise ValueError("Missing reference captures for the requested cameras")
    return results


def main():
    results = align_references(HYPOTHESES)
    (HERE / "Reference_Clocks.json").write_text(
        json.dumps({"basis": "Single reference frame per clip. Overlay alignment alone cannot synchronize physical times.", "checks": results}, indent=2) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
