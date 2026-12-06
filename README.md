# tsaitsaizi-autopost

每天 20:03（台灣時間）自動把 `schedule.json` 當天那篇發到 Threads（@tsaitsaizi.tw），同步分享到 IG 限時動態，並在留言區補一句導購。設定 `IG_TOKEN` 後也會發 IG Reels。

- 改排程或文案：編輯 `schedule.json`（date / media / text / tags）
- 加新影片：放進 `media/`，在 `schedule.json` 加一筆
- 手動補發或測試：Actions → daily-post → Run workflow（可填 force_date、dry_run=1）
- 發過的紀錄：`posted.json`（同一天不會重複發）
- Secrets：`THREADS_TOKEN`（必填）、`IG_TOKEN`（選填，發 Reels 用）；長期權杖每次執行會自動續期
