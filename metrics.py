"""Collect daily performance metrics for every auto-posted IG Reel and Threads post.

Writes metrics/latest.json and metrics/history/<YYYY-MM-DD>.json (Asia/Taipei date).
Each metric request is tried on its own, so a missing permission only blanks that metric.
"""
import datetime as dt
import json
import os
from pathlib import Path

import requests

ROOT = Path(__file__).parent
IG_TOKEN = os.environ.get("IG_TOKEN", "").strip()
TH_TOKEN = os.environ.get("THREADS_TOKEN", "").strip()
IG_USER_ID = os.environ.get("IG_USER_ID", "17841439051247427")
IG = "https://graph.instagram.com/v23.0" if IG_TOKEN.startswith("IG") else "https://graph.facebook.com/v23.0"
TH = "https://graph.threads.net/v1.0"
NOTES = []


def get(url, **params):
    try:
        r = requests.get(url, params=params, timeout=60)
        d = r.json()
        if r.status_code >= 400 or "error" in d:
            NOTES.append(f"{url.split('/')[-1] or url}: {d.get('error', {}).get('message', r.status_code)}")
            return None
        return d
    except Exception as e:  # noqa: BLE001
        NOTES.append(f"{url}: {e}")
        return None


def insights(url, metrics, token):
    out = {}
    d = get(url, metric=",".join(metrics), access_token=token)
    if d is None:  # retry one by one so one unsupported metric doesn't hide the rest
        for m in metrics:
            d1 = get(url, metric=m, access_token=token)
            if d1:
                for row in d1.get("data", []):
                    out[row["name"]] = _val(row)
        return out
    for row in d.get("data", []):
        out[row["name"]] = _val(row)
    return out


def _val(row):
    if "total_value" in row:
        return row["total_value"].get("value")
    vals = row.get("values") or [{}]
    return vals[-1].get("value")


def _followers(rep):
    a = rep.get("account", {})
    return (a.get("threads", {}).get("followers_count") or 0), (a.get("ig", {}).get("followers_count") or 0)


def growth(report, hist_dir, now):
    """Follower trend vs growth.json targets, plus 12:30 vs 20:00 slot comparison."""
    cfg = json.loads((ROOT / "growth.json").read_text())
    series = {}
    for f in sorted(hist_dir.glob("*.json")):
        try:
            series[f.stem] = _followers(json.loads(f.read_text()))
        except ValueError:
            pass
    today = now.date().isoformat()
    series[today] = _followers(report)
    days = sorted(series)
    tot = {d: sum(series[d]) for d in days}

    def delta(n):
        past = [d for d in days if d <= (now.date() - dt.timedelta(days=n)).isoformat()]
        return tot[today] - tot[past[-1]] if past else None

    nxt = next((t for t in cfg["targets"] if t["date"] >= today), cfg["targets"][-1])
    left = max((dt.date.fromisoformat(nxt["date"]) - now.date()).days, 1)
    slots = {}
    for r in report["posts"]:
        v = (r.get("threads") or {}).get("views")
        if v is not None and r["date"] < today:
            slots.setdefault(r.get("time", "20:00"), []).append(v)
    return {
        "threads_followers": series[today][0], "ig_followers": series[today][1], "total": tot[today],
        "delta_1d": delta(1), "delta_7d": delta(7),
        "next_target": nxt, "need_per_day": round(max(nxt["followers"] - tot[today], 0) / left, 1),
        "series_14d": [{"date": d, "threads": series[d][0], "ig": series[d][1]} for d in days[-14:]],
        "slot_avg_threads_views": {k: {"posts": len(v), "avg": round(sum(v) / len(v), 1)} for k, v in slots.items()},
        "repost_enabled": cfg["repost"]["enabled"],
    }


def main():
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
    sched = {e["date"] + (f"#{e['slot']}" if e.get("slot") else ""): e for e in json.loads((ROOT / "schedule.json").read_text())}
    posted = json.loads((ROOT / "posted.json").read_text()) if (ROOT / "posted.json").exists() else {}
    report = {"collected_at": now.isoformat(timespec="minutes"), "account": {}, "posts": [], "notes": NOTES}

    if IG_TOKEN:
        a = get(f"{IG}/{IG_USER_ID}", fields="followers_count,follows_count,media_count", access_token=IG_TOKEN) or {}
        report["account"]["ig"] = {k: a.get(k) for k in ("followers_count", "follows_count", "media_count")}
        acct = get(f"{IG}/{IG_USER_ID}/insights", metric="reach,views,profile_views,website_clicks,accounts_engaged,total_interactions",
                   period="day", metric_type="total_value", access_token=IG_TOKEN)
        if acct:
            for row in acct.get("data", []):
                report["account"]["ig"]["day_" + row["name"]] = _val(row)
    if TH_TOKEN:
        me = get(f"{TH}/me", fields="id,username", access_token=TH_TOKEN) or {}
        if me.get("id"):
            report["account"]["threads"] = insights(
                f"{TH}/{me['id']}/threads_insights", ["followers_count", "views", "likes", "replies", "reposts", "quotes"], TH_TOKEN)

    for date, ids in sorted(posted.items()):
        e = sched.get(date, {})
        row = {"date": date, "media": e.get("media"), "hook": (e.get("text") or "").split("\n")[0],
               "time": e.get("time", "20:00"), "topic": e.get("topic")}
        if IG_TOKEN and ids.get("ig"):
            base = get(f"{IG}/{ids['ig']}", fields="like_count,comments_count,permalink", access_token=IG_TOKEN) or {}
            ig = {"likes": base.get("like_count"), "comments": base.get("comments_count"), "url": base.get("permalink")}
            ig.update(insights(f"{IG}/{ids['ig']}/insights",
                               ["views", "reach", "saved", "shares", "total_interactions", "ig_reels_avg_watch_time"], IG_TOKEN))
            row["ig"] = ig
        if TH_TOKEN and ids.get("threads"):
            th = insights(f"{TH}/{ids['threads']}/insights", ["views", "likes", "replies", "reposts", "quotes", "shares"], TH_TOKEN)
            p = get(f"{TH}/{ids['threads']}", fields="permalink", access_token=TH_TOKEN) or {}
            th["url"] = p.get("permalink")
            if date >= (now.date() - dt.timedelta(days=7)).isoformat():  # comments from other people, for reply drafts
                rp = get(f"{TH}/{ids['threads']}/replies", fields="id,text,username,timestamp,permalink", access_token=TH_TOKEN) or {}
                th["comments"] = [c for c in rp.get("data", []) if c.get("username") != me.get("username")]
            row["threads"] = th
        report["posts"].append(row)

    out = ROOT / "metrics"
    report["growth"] = growth(report, out / "history", now)
    (out / "history").mkdir(parents=True, exist_ok=True)
    txt = json.dumps(report, ensure_ascii=False, indent=1)
    (out / "latest.json").write_text(txt)
    (out / "history" / f"{now.date().isoformat()}.json").write_text(txt)
    print(txt[:3000])


if __name__ == "__main__":
    main()
