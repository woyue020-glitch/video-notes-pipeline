# Threads

`threads_fetch.js` — 抓 Threads 帖子：正文 + 高赞回复（作者 / 赞数 / 文本），无头 Chromium 未登录即可。

## 用法

```bash
node fetchers/threads/threads_fetch.js "https://www.threads.com/@user/post/<code>"
```

输出一行 JSON：`{code, handle, text, age, likes, replies:[{author, likes, text}]}`（replies 按赞数降序）。

## 抓取方式

- 无头 Chromium 打开帖子页（`threads.com` 未登录能看正文 + 首批回复；更多回复提示 “Log in to see more replies”，需要登录 cookie，暂不支持）
- 用页面 DOM：对每条 `a[href*="/post/"]` 爬到所在卡片（含 `Translate` 的 innerText）解析 —— 作者（时间上一行）、正文、`Translate` 后第一个数字 = 赞数
- 页面偶发白屏（about:blank）时自动重新 `Page.navigate` 重试

`run.py` 的 `fetch_threads()`：写 `out/transcript_cleaned.md`（帖子正文）→ text-only 分支（`note_text` 模板）→ to_note；
回复写到 `out/comments.json`，to_note 用 `--comments` 在正文末尾生成 `## 高赞评论对比`（LLM 归纳立场分组 + 对比；在 summary/mindmap 之后生成，不影响它们）。

Env：`THREADS_CDP_PORT`（默认 9250）、`THREADS_CDP_PROFILE`（默认 `/data/home/threads-mp3/chrome-profile`）、`CHROME_BIN`。
