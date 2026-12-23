"""Delete-and-repost for under-performing Threads posts. OFF by default (growth.json -> repost.enabled).

Rules: only when followers >= min_followers; only a post 18-30 h old whose views are below
below_median_ratio x the median of the last 14 posts; at most weekly_cap per 7 days; never twice for one date;
the repost opens with the question line instead of the old hook. Instagram is never touched.
Needs the threads_delete permission on THREADS_TOKEN.
"""
import datetime as dt
import json
import statistics
from pathlib import Path

import post

ROOT = Path(__file__).parent
TZ = dt.timezone(dt.timedelta(hours=8))


def main():
    cfg = json.loads((ROOT / "growth.json").read_text())["repost"]
    if not cfg["enabled"]:
        print("repost: disabled")
        return
    m = json.loads((ROOT / "metrics" / "latest.json").read_text())
    if (m.get("growth", {}).get("threads_followers") or 0) < cfg["min_followers"]:
        print("repost: below follower threshold")
        return
    log_path = ROOT / "posted.json"
    log = json.loads(log_path.read_text())
    now = dt.datetime.now(TZ)
    week = [d for d, v in log.items() if v.get("reposted_at", "") >= (now - dt.timedelta(days=7)).isoformat()]
    if len(week) >= cfg["weekly_cap"]:
        print("repost: weekly cap reached")
        return
    rows = [r for r in m["posts"] if (r.get("threads") or {}).get("views") is not None]
    if len(rows) < 8:
        return
    med = statistics.median(r["threads"]["views"] for r in rows[-14:])
    sched = {e["date"]: e for e in json.loads((ROOT / "schedule.json").read_text()) if not e.get("slot")}  # extra-slot posts are never reposted
    for r in rows[-3:]:
        e, done = sched.get(r["date"]), log.get(r["date"], {})
        if not e or done.get("reposted_at") or not done.get("threads"):
            continue
        hh, mm = map(int, e.get("time", "20:00").split(":"))
        age = (now - dt.datetime.combine(dt.date.fromisoformat(r["date"]), dt.time(hh, mm), TZ)).total_seconds() / 3600
        if not cfg["min_age_h"] <= age <= cfg["max_age_h"] or r["threads"]["views"] >= med * cfg["below_median_ratio"]:
            continue
        if r["threads"].get("comments"):
            print("repost: skip", r["date"], "(has comments)")
            continue
        lines = [x for x in e["text"].split("\n") if x.strip()]
        new = dict(e, text="\n\n".join([lines[-1]] + lines[:-1]))  # question first
        post.call("DELETE", f"{post.TH}/{done['threads']}", params={"access_token": post.TH_TOKEN})
        done["threads_old"], done["threads"] = done["threads"], post.post_threads(new, post.MEDIA_BASE + e["media"])
        done["reposted_at"] = now.isoformat(timespec="minutes")
        log[r["date"]] = done
        log_path.write_text(json.dumps(log, ensure_ascii=False, indent=2))
        print("reposted", r["date"])
        return
    print("repost: nothing to do")


if __name__ == "__main__":
    main()
