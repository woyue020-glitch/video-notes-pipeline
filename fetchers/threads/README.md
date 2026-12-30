# Threads

`threads_fetch.js` — 抓 Threads 帖子：正文 + 高赞回复（作者 / 赞数 / 文本），无头 Chromium 未登录即可。

## 用法

```bash
node fetchers/threads/threads_fetch.js "https://www.threads.com/@user/post/<code>"
node fetchers/threads/threads_fetch.js "https://www.threads.com/share/<code>"   # 分享链接（JS 跳到 /@user/post/<code>）
```

输出一行 JSON：`{code, handle, text, age, likes, images:[url…], replies:[{author, likes, text, is_author, images:[…]}]}`（replies 按赞数去重、降序）。

- 图片：卡片里的 `img`（排除 alt 含 `profile picture` 的头像）→ 优先取 `srcset` 第一项（`dst-jpg_e35_tt6`，无尺寸上限、比 `src` 的 `s320x320` 大约 10 倍）；`run.py` 把它下载到 `work/images/threads-<code>-N.jpg`（原帖图片 + 作者补充回复的图片，按 URL 去重），写 `out/images.json`，在笔记正文（`## 高赞评论对比` 之前）插入 `![原帖图片 N](/images/threads-<code>-N.jpg)`，发布时复制到站点 `public/images/`。不做识图/OCR。

- 分享链接（`threads.com/share/<code>`）没有 `@user/post/<code>`：脚本从跳转后的 `location.href` 取 post code（老帖日期是绝对日期 `08/28/25` 这种，也认）
- 回复去重：同一条评论可能以多张卡片出现，按「作者+正文」去重
- 作者本人的回复：卡片正文前会多 `· / Author / handle / 21h` 几行 → 剥掉并打 `is_author: true`（`to_note` 会标「（作者本人）」）

## 抓取方式

- 无头 Chromium 打开帖子页（`threads.com` 未登录能看正文 + 首批回复；更多回复提示 “Log in to see more replies”，需要登录 cookie，暂不支持）
- 用页面 DOM：对每条 `a[href*="/post/"]` 爬到所在卡片（含 `Translate` 的 innerText）解析 —— 作者（时间上一行）、正文、`Translate` 后第一个数字 = 赞数
- 页面偶发白屏（about:blank）时自动重新 `Page.navigate` 重试

`run.py` 的 `fetch_threads()`：写 `out/transcript_cleaned.md`（帖子正文）→ text-only 分支（`note_text` 模板）→ to_note；
回复写到 `out/comments.json`（`{text, author, replies}`），to_note 用 `--comments` 在正文末尾生成 `## 高赞评论对比`（在 summary/mindmap 之后生成，不影响它们）；
提示词 `md-to-note/prompts/comments.md`：**保留评论原文**（照抄，>120 字截断）、**按实际主题/角度分组**（不硬套 支持/反对/补充）、作者本人回复归「作者补充」不算读者观点。

Env：`THREADS_CDP_PORT`（默认 9250）、`THREADS_CDP_PROFILE`（默认 `/data/home/threads-mp3/chrome-profile`）、`CHROME_BIN`。
