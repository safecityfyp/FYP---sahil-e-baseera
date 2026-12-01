"""Publish a local manual check of Qwen's suggested viewpoints."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUTPUT = HERE.parents[1] / "Handoff" / "Viewpoint_Review"

COARSE = {
    "front": "Front", "rear": "Rear", "side": "Side", "uncertain": "Uncertain",
}
DETAILED = {
    "front_only": "Front only",
    "front_left": "Front + vehicle left side",
    "front_right": "Front + vehicle right side",
    "front_oblique_unknown_side": "Front + side, left or right unclear",
    "left_side": "Vehicle left side only",
    "right_side": "Vehicle right side only",
    "side_unknown": "Side only, left or right unclear",
    "rear_only": "Rear only",
    "rear_left": "Rear + vehicle left side",
    "rear_right": "Rear + vehicle right side",
    "rear_oblique_unknown_side": "Rear + side, left or right unclear",
    "uncertain": "Uncertain",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--detailed", action="store_true")
    detailed = parser.parse_args().detailed
    source = HERE / ("Detailed_Viewpoint_Results.json" if detailed else "Viewpoint_Suggestions.json")
    data = source.read_bytes()
    suggestions = json.loads(data)
    template = (HERE / "review_template.html").read_text(encoding="utf-8")
    html = template.replace("/*__CASES__*/", json.dumps(suggestions["cases"]).replace("</", "<\\/"))
    html = html.replace("__REVIEW_VERSION__", sha256(data).hexdigest()[:16])
    options = DETAILED if detailed else COARSE
    html = html.replace("/*__OPTIONS__*/", json.dumps(options))
    name = "SafeCity_Viewpoint_Review"
    if detailed:
        html = html.replace("SafeCity viewpoint review", "SafeCity detailed viewpoint review")
        html = html.replace(
            "Use Front or Rear when that end is prominent, Side for a broadside view, and Uncertain when you cannot tell.",
            "Use Front or Rear only when that end is nearly straight-on. If both an end and a "
            "substantial flank are visible, choose the matching end and side. Left and right "
            "refer to the car as seen by someone sitting in it facing forward.",
        )
        html = html.replace(
            "Qwen suggestions appear under each crop.",
            "Use the unclear options when one part of the angle is ambiguous. "
            "You can show Qwen's guesses after making your own choices.",
        )
        html = html.replace('id="suggestions" checked', 'id="suggestions"')
        html = html.replace('id="cases"></div>', 'id="cases" class="hide-suggestions"></div>')
        html = html.replace(name + ".csv", "SafeCity_Detailed_Viewpoint_Review.csv")
        name = "SafeCity_Detailed_Viewpoint_Review"
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / (name + ".html")).write_text(html, encoding="utf-8")
    print(f"Published {suggestions['crop_count']} crop labels for manual review")


if __name__ == "__main__":
    main()
