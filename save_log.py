"""Commit posted.json + metrics/ and push, without failing on concurrent commits.

daily-metrics and daily-post both write metrics/latest.json and metrics/history/<date>.json.
A long-napping daily-post run used to hit a rebase conflict on those files, so the run failed
and, worse, a fresh posted.json entry could be lost (the next run would then post again).

Here we keep our files in memory, reset to the newest origin/main, and re-apply them:
  - posted.json: union of both sides, per-date keys merged (ours wins on the same key)
  - metrics/*.json: keep whichever snapshot has the later "collected_at"
then commit and push, retrying if someone pushed in between.
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent
MSG = sys.argv[1] if len(sys.argv) > 1 else "log"


def git(*args, check=True):
    return subprocess.run(["git", *args], cwd=ROOT, check=check, capture_output=True, text=True)


def load(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def main():
    ours_posted = load(ROOT / "posted.json") or {}
    ours_metrics = {p.relative_to(ROOT): p.read_text() for p in (ROOT / "metrics").rglob("*.json")}

    for attempt in range(1, 6):
        git("fetch", "-q", "origin", "main")
        git("reset", "-q", "--hard", "origin/main")

        posted = load(ROOT / "posted.json") or {}
        for date, ids in ours_posted.items():
            posted[date] = {**posted.get(date, {}), **ids}
        (ROOT / "posted.json").write_text(json.dumps(posted, ensure_ascii=False, indent=2))

        for rel, txt in ours_metrics.items():
            dest = ROOT / rel
            theirs = load(dest)
            mine = json.loads(txt)
            if theirs and str(theirs.get("collected_at", "")) > str(mine.get("collected_at", "")):
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(txt)

        git("add", "posted.json", "metrics")
        if git("diff", "--cached", "--quiet", check=False).returncode == 0:
            print("Nothing to save")
            return
        git("commit", "-q", "-m", MSG)
        if git("push", "-q", "origin", "HEAD:main", check=False).returncode == 0:
            print(f"Saved ({MSG}) on attempt {attempt}")
            return
        print(f"Push rejected on attempt {attempt}, retrying")
    sys.exit("Could not push the log after 5 attempts")


if __name__ == "__main__":
    main()
