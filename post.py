"""Daily auto-poster for @tsaitsaizi.tw (Instagram Reels + Threads).

Flow per run:
  1. Pick today's entries (Asia/Taipei) from schedule.json; post the earliest one not yet in posted.json
     (an entry with "slot" is an extra post that day, logged as "date#slot"; entries with {{placeholders}} are skipped;
     when several ready entries share a slot that day, the first one listed is used).
  2. Instagram: resumable upload of the local mp4 -> wait FINISHED -> publish -> first comment (CTA).
  3. Threads: video_url from this public repo -> wait -> publish -> reply (CTA).
     Without IG_TOKEN, the Threads post is also cross-shared to the linked IG account as a Story.
  4. Refresh both long-lived tokens (keeps them alive; 60-day expiry).
Env: THREADS_TOKEN (required), IG_TOKEN (optional, enables IG Reels); FORCE_DATE=YYYY-MM-DD, DRY_RUN=1, ONLY=ig|threads (optional).
"""
import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).parent
IG_USER_ID = os.environ.get("IG_USER_ID", "17841439051247427")  # @tsaitsaizi.tw
TH = "https://graph.threads.net/v1.0"
TOPIC = "#買菜好方便"
MEDIA_BASE = os.environ.get("MEDIA_BASE", "https://raw.githubusercontent.com/pincoin1002/tsaitsaizi-autopost/main/media/")
CTA = "這套貼圖是我做的，LINE 貼圖小舖搜尋「買菜好方便」，4 套連結都在主頁 🛒"


def entry_key(e):
    """posted.json key: the date for the day's main post, "date#slot" for an extra post that day (e.g. slot "cny")."""
    return e["date"] + (f"#{e['slot']}" if e.get("slot") else "")


def ready(e):
    """An entry whose text or comment still holds a {{placeholder}} (e.g. a store link not filled in yet) is skipped."""
    return "{{" not in e.get("text", "") + e.get("cta", "")

IG_TOKEN = os.environ.get("IG_TOKEN", "").strip()
# Instagram-Login tokens (IGAA...) use graph.instagram.com; Facebook/system-user tokens use graph.facebook.com
IG = "https://graph.instagram.com/v23.0" if IG_TOKEN.startswith("IG") else "https://graph.facebook.com/v23.0"
TH_TOKEN = os.environ.get("THREADS_TOKEN", "")
DRY = os.environ.get("DRY_RUN") == "1"
ONLY = os.environ.get("ONLY", "")


def call(method, url, **kw):
    r = requests.request(method, url, timeout=120, **kw)
    try:
        data = r.json()
    except ValueError:
        data = {"raw": r.text}
    if r.status_code >= 400 or "error" in data:
        raise RuntimeError(f"{method} {url.split('?')[0]} -> {r.status_code} {data}")
    return data


def wait(get_status, ok, bad, label, tries=40, gap=15):
    for _ in range(tries):
        st = get_status()
        if st in ok:
            return
        if st in bad:
            raise RuntimeError(f"{label} processing failed: {st}")
        time.sleep(gap)
    raise RuntimeError(f"{label} processing timed out")


def post_instagram(entry):
    path = ROOT / "media" / entry["media"]
    topic = "#" + entry.get("topic", "LINE貼圖")
    tags = " ".join([topic] + [x for x in entry["tags"].split() if x != topic])
    caption = f"{entry['text']}\n\n{tags}"
    uid = IG_USER_ID
    c = call("POST", f"{IG}/{uid}/media", data={
        "media_type": "REELS", "upload_type": "resumable", "caption": caption,
        "share_to_feed": "true", "access_token": IG_TOKEN})
    cid = c["id"]
    size = path.stat().st_size
    with open(path, "rb") as f:
        call("POST", c.get("uri") or f"https://rupload.facebook.com/ig-api-upload/v23.0/{cid}",
             headers={"Authorization": f"OAuth {IG_TOKEN}", "offset": "0", "file_size": str(size)},
             data=f)
    wait(lambda: call("GET", f"{IG}/{cid}", params={"fields": "status_code", "access_token": IG_TOKEN})["status_code"],
         {"FINISHED"}, {"ERROR", "EXPIRED"}, "IG")
    mid = call("POST", f"{IG}/{uid}/media_publish", data={"creation_id": cid, "access_token": IG_TOKEN})["id"]
    try:
        call("POST", f"{IG}/{mid}/comments", data={"message": entry.get("cta", CTA), "access_token": IG_TOKEN})
    except RuntimeError as e:
        print("IG comment skipped:", e)
    try:
        info = call("GET", f"{IG}/{mid}", params={"fields": "media_url,permalink", "access_token": IG_TOKEN})
    except RuntimeError as e:
        print("IG link lookup skipped:", e)
        info = {}
    print("IG posted:", info.get("permalink") or mid)
    return mid, info.get("media_url")


def post_threads(entry, video_url):
    text = entry["text"]
    base = {"media_type": "VIDEO", "video_url": video_url, "text": text,
            "topic_tag": entry.get("topic", "LINE貼圖"), "access_token": TH_TOKEN}
    attempts = [
        dict(base, is_made_with_ai="true", crossreshare_to_ig="true") if not IG_TOKEN else dict(base, is_made_with_ai="true"),
        dict(base, is_made_with_ai="true"),
        base,
    ]
    c = None
    for i, payload in enumerate(attempts):
        try:
            c = call("POST", f"{TH}/me/threads", data=payload)
            extras = sorted(set(payload) - set(base))
            print("Threads container created with extras:", extras or "none")
            break
        except RuntimeError as e:
            if "'code': 10" not in str(e) or i == len(attempts) - 1:
                raise
            print("Retrying without optional params:", e)
    cid = c["id"]
    def th_status():
        d = call("GET", f"{TH}/{cid}", params={"fields": "status,error_message", "access_token": TH_TOKEN})
        if d.get("status") in ("ERROR", "EXPIRED"):
            print("Threads processing error:", d.get("error_message"))
        return d.get("status")
    wait(th_status, {"FINISHED"}, {"ERROR", "EXPIRED"}, "Threads")
    pid = call("POST", f"{TH}/me/threads_publish", data={"creation_id": cid, "access_token": TH_TOKEN})["id"]
    try:
        time.sleep(5)
        r = call("POST", f"{TH}/me/threads", data={
            "media_type": "TEXT", "text": entry.get("cta", CTA), "reply_to_id": pid, "access_token": TH_TOKEN})
        time.sleep(5)
        call("POST", f"{TH}/me/threads_publish", data={"creation_id": r["id"], "access_token": TH_TOKEN})
    except RuntimeError as e:
        print("Threads reply skipped:", e)
    try:
        link = call("GET", f"{TH}/{pid}", params={"fields": "permalink", "access_token": TH_TOKEN}).get("permalink")
    except RuntimeError as e:
        print("Threads link lookup skipped:", e)
        link = pid
    print("Threads posted:", link)
    return pid


def refresh_tokens():
    for name, url, grant, tok in (
        ("IG", "https://graph.instagram.com/refresh_access_token", "ig_refresh_token", IG_TOKEN if IG_TOKEN.startswith("IG") else ""),
        ("Threads", "https://graph.threads.net/refresh_access_token", "th_refresh_token", TH_TOKEN),
    ):
        if not tok:
            continue
        try:
            d = call("GET", url, params={"grant_type": grant, "access_token": tok})
            days = int(d.get("expires_in", 0)) // 86400
            same = d.get("access_token") == tok
            print(f"{name} token refreshed, valid ~{days} days{'' if same else ' (NEW TOKEN STRING: update secret)'}")
        except RuntimeError as e:
            print(f"{name} token refresh failed:", e)


def find_existing(today, entry, only=None):
    """Guard against double posting when posted.json was not saved: look for a post made today
    (Asia/Taipei) whose text starts like today's entry. Returns {"ig": id, "threads": id} for hits."""
    tz = dt.timezone(dt.timedelta(hours=8))
    head = entry["text"].split("\n")[0].strip()[:30]
    found = {}

    def is_today(ts):
        try:
            return dt.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S%z").astimezone(tz).date().isoformat() == today
        except (TypeError, ValueError):
            return False

    checks = []
    if IG_TOKEN:
        checks.append(("ig", f"{IG}/{IG_USER_ID}/media", IG_TOKEN, "caption"))
    if TH_TOKEN:
        checks.append(("threads", f"{TH}/me/threads", TH_TOKEN, "text"))
    for key, url, tok, field in checks:
        if only and key != only:
            continue
        try:
            data = call("GET", url, params={"fields": f"id,{field},timestamp", "limit": 10, "access_token": tok})
        except RuntimeError as e:
            print(f"{key} duplicate check skipped:", e)
            continue
        for m in data.get("data", []):
            if is_today(m.get("timestamp")) and head and (m.get(field) or "").strip().startswith(head):
                found[key] = m["id"]
                print(f"{key}: today's post already exists ({m['id']}), not posting again")
                break
    return found


def with_retries(key, fn, today, entry, tries=3, gap=180):
    """Meta's APIs fail transiently (500 'unknown error', upload ProcessingFailedError, container ERROR).
    Retry a few minutes apart inside this run; before each retry, make sure the post didn't go out after all."""
    for i in range(1, tries + 1):
        if i > 1:
            hit = find_existing(today, entry, only=key).get(key)
            if hit:
                return hit, None
        try:
            return fn()
        except RuntimeError as e:
            print(f"{key} attempt {i}/{tries} failed: {e}")
            if i == tries:
                raise
            time.sleep(gap)


WINDOW = 5.2 * 3600  # a run this close to the post time waits for it itself


def nap(seconds):
    s = max(0, min(seconds, 5 * 3600))
    if s and not DRY:
        print(f"Napping {int(s)} s before handing over to the next run")
        time.sleep(s)


def main():
    today = os.environ.get("FORCE_DATE") or dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date().isoformat()
    sched = json.loads((ROOT / "schedule.json").read_text())
    log_path = ROOT / "posted.json"
    log = json.loads(log_path.read_text()) if log_path.exists() else {}
    todays, seen = [], set()
    for e in sched:  # per slot, the first ready entry listed for today wins (e.g. a CNY post before its stand-in)
        if e["date"] == today and ready(e) and entry_key(e) not in seen:
            seen.add(entry_key(e))
            todays.append(e)
    todays.sort(key=lambda e: e.get("time", "20:00"))
    if not todays:
        print(f"No post scheduled for {today}")
        refresh_tokens()
        if os.environ.get("CHAIN") == "1":
            nap(3600)
        return

    def is_done(e):
        d = log.get(entry_key(e), {})
        return ("ig" in d or not IG_TOKEN) and ("threads" in d or not TH_TOKEN)

    # Up to one post per slot each day: take the earliest one that hasn't gone out yet.
    entry = next((e for e in todays if not is_done(e)), todays[-1])
    key = entry_key(entry)
    done = log.get(key, {})
    print(f"{today}: {entry['media']}")
    tz = dt.timezone(dt.timedelta(hours=8))
    hh, mm = map(int, entry.get("time", "20:00").split(":"))
    target = dt.datetime.combine(dt.date.fromisoformat(today), dt.time(hh, mm), tz)
    scheduled = (os.environ.get("GITHUB_EVENT_NAME") == "schedule" or os.environ.get("CHAIN") == "1") and not os.environ.get("FORCE_DATE")
    if scheduled:
        # GitHub cron fires about once a day at a random hour, so every run ends by starting a successor (see workflow).
        # A run that is too early naps (max 5 h) and lets its successor do the timed wait.
        if ("ig" in done or not IG_TOKEN) and ("threads" in done or not TH_TOKEN):
            print("Already posted today")
            nxt = min((e for e in sched if e["date"] > today and ready(e)), key=lambda e: (e["date"], e.get("time", "20:00")), default=None)
            if nxt:
                h2, m2 = map(int, nxt.get("time", "20:00").split(":"))
                t2 = dt.datetime.combine(dt.date.fromisoformat(nxt["date"]), dt.time(h2, m2), tz)
                nap((t2 - dt.datetime.now(tz)).total_seconds() - WINDOW)
            return
        wait = (target - dt.datetime.now(tz)).total_seconds()
        if wait > WINDOW:
            print(f"Too early (post time {entry.get('time', '20:00')})")
            nap(wait - WINDOW)
            return
        if wait > 0:
            print(f"Waiting {int(wait)} s until {target:%H:%M}")
            time.sleep(wait)
            subprocess.run(["git", "pull", "--rebase", "-q"], cwd=ROOT)
            log = json.loads(log_path.read_text()) if log_path.exists() else {}
            done = log.get(key, {})
    if DRY:
        print(json.dumps(entry, ensure_ascii=False, indent=2))
        return
    if not ("ig" in done and "threads" in done):
        existing = {k: v for k, v in find_existing(today, entry).items() if k not in done}
        if existing:
            done.update(existing)
            log[key] = done
            log_path.write_text(json.dumps(log, ensure_ascii=False, indent=2))
    # Each platform is tried on its own, so an Instagram outage no longer holds back Threads (and vice versa).
    failed = []
    if IG_TOKEN and ONLY != "threads" and "ig" not in done:
        try:
            mid, url = with_retries("ig", lambda: post_instagram(entry), today, entry)
            done["ig"] = mid
            if url:
                done["ig_media_url"] = url
            log[key] = done
            log_path.write_text(json.dumps(log, ensure_ascii=False, indent=2))
        except RuntimeError as e:
            failed.append(f"IG: {e}")
    if TH_TOKEN and ONLY != "ig" and "threads" not in done:
        try:
            pid, _ = with_retries("threads", lambda: (post_threads(entry, MEDIA_BASE + entry["media"]), None), today, entry)
            done["threads"] = pid
            log[key] = done
            log_path.write_text(json.dumps(log, ensure_ascii=False, indent=2))
        except RuntimeError as e:
            failed.append(f"Threads: {e}")
    refresh_tokens()
    if failed:
        sys.exit("Posting failed after retries:\n" + "\n".join(failed))


if __name__ == "__main__":
    main()
