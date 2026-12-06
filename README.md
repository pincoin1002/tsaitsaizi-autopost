# tsaitsaizi-autopost

每天 20:03（台灣時間）自動把 `schedule.json` 當天那篇發到 IG Reels（@tsaitsaizi.tw）和 Threads，並在留言區補一句導購。

- 改排程或文案：編輯 `schedule.json`（date / media / text / tags）
- 加新影片：放進 `media/`，在 `schedule.json` 加一筆
- 手動補發或測試：Actions → daily-post → Run workflow（可填 force_date、dry_run=1）
- 發過的紀錄：`posted.json`（同一天不會重複發）
- Secrets：`IG_TOKEN`、`THREADS_TOKEN`（長期權杖，每次執行會自動續期）
