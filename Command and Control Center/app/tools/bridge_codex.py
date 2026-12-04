"""Ask Codex (codex exec, read-only sandbox, images attached) for a second opinion on each bridge review row.
Writes docs/review/bridge_<date>/codex.json: row id -> {bridge_same, found_same, why}. Resumable.
Run: bridge_codex.py <review dir> [--workers 3]
"""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CODEX = shutil.which("codex") or shutil.which("codex.exe") or str(Path.home() / "AppData/Local/Programs/OpenAI/Codex/bin/codex.exe")
PROMPT = ("You are checking vehicle re-identification from CCTV crops. Image 1 is the QUERY vehicle. Image 2 is a BRIDGE sighting "
          "the system linked to it. Image 3 is a FOUND vehicle the system linked through the bridge. Judge only from what is visible "
          "(make, model, body shape, colour, wheels, roof items, damage, stickers, plate if readable); different viewpoints of the same "
          "car are expected. Reply with one line of JSON only: "
          '{"bridge_same": "yes|no|unsure", "found_same": "yes|no|unsure", "why": "<= 20 words"}')


def ask(d, r):
    imgs = [r["query"]["img"], r["bridge"]["img"], r["found"]["img"]]
    if not all(imgs):
        return r["id"], {"error": "missing image"}
    out = Path(tempfile.mkdtemp()) / "a.txt"
    cmd = [CODEX, "exec", "-s", "read-only", "--skip-git-repo-check"]
    for i in imgs:
        cmd += ["-i", str(d / i)]
    cmd += ["-o", str(out), PROMPT]            # -i takes several files: an option must end the list before the prompt
    try:
        p = subprocess.run(cmd, cwd=d, capture_output=True, stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", timeout=240)
        if not out.exists():
            return r["id"], {"error": (p.stderr or p.stdout)[-300:]}
        txt = out.read_text(encoding="utf-8").strip()
        return r["id"], json.loads(txt[txt.index("{"):txt.rindex("}") + 1])
    except Exception as e:  # keep going; the row stays without a Codex opinion
        return r["id"], {"error": str(e)[:200]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir", type=Path)
    ap.add_argument("--workers", type=int, default=3)
    a = ap.parse_args()
    rows = json.loads((a.dir / "sheet_rows.json").read_text())
    f = a.dir / "codex.json"
    done = json.loads(f.read_text()) if f.exists() else {}
    todo = [r for r in rows if str(r["id"]) not in done or "error" in done[str(r["id"])]]
    print(len(todo), "rows to ask", flush=True)
    with ThreadPoolExecutor(a.workers) as ex:
        for n, (rid, ans) in enumerate(ex.map(lambda r: ask(a.dir, r), todo), 1):
            done[str(rid)] = ans
            f.write_text(json.dumps(done, indent=1))
            if n % 10 == 0:
                print(n, "done", flush=True)
    print("finished", sum("error" not in v for v in done.values()), "answers", flush=True)


if __name__ == "__main__":
    main()
