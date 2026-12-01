"""Check archived reference timestamps for the new cross-recorder galleries."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "ABC_Manual_Review_20261201"))
from check_reference_clocks import align_references


if __name__ == "__main__":
    checks = align_references({"B3-CH3": 0, "C2-D05": 0, "C3-D02": 0})
    output = {"basis": "Clip-specific filename plus PTS to clock overlay alignment", "checks": checks}
    (HERE / "Clock_Checks.json").write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
