# 小红书 (Xiaohongshu)

下载一条笔记的视频音频为 MP3。

## 用法

```bash
cd /data/home/vnp-push/video-notes-pipeline/fetchers/xiaohongshu
npm install
node xhs_fetch.js <noteUrl> <outMp3>          # 浏览器路径（CDP）
node xhs_meta.js <noteUrl>                     # 只要元数据（作者、发布时间、简介）
python3 xhs_http.py <noteUrl> [--download out.mp4]   # 纯 HTTP 快路径（不用浏览器）
```

`<noteUrl>` 可以是 `xhslink.cn` / `xhslink.com` 短链或小红书笔记链接（`/discovery/item/<id>?xsec_token=…&xsec_source=…`）。
注意：`xsec_token` 和 `xsec_source` 必须**原样成对**保留（app_share 配 app_share、pc_share 配 pc_share），改写/删掉会被带到 `/404/sec_…` 或空白页。

### 纯 HTTP 快路径 `xhs_http.py`（`run.py` 优先走它）
- 用 **iPhone Safari UA** 抓页面（桌面 UA 会落到登录页）→ 解析 HTML 里 `window.__INITIAL_STATE__` 的 `noteData.data.noteData`：
  `title / desc / type / time / noteId / user.nickname`、
  `video.media.stream.{h264,h265,av1,h266}[0].masterUrl`（`sns-video-*.xhscdn.com` / `rednotecdn.com` 的 MP4 直链，公开 CDN、无需 Referer/cookie）、
  `video.consumer.originVideoKey`（原画 key → `https://sns-video-bd.xhscdn.com/<key>`）、`imageList`
- `--download out.mp4` 直接下载视频；`run.py` 的 `fetch_xhs()` 先试它（含重试），拿到 `audio.mp3` 就跳过浏览器；失败 / 非视频（图文 `type=normal`）才回退 `xhs_meta.js` + `xhs_fetch.js` 浏览器路径
- 输出 JSON：`{noteId, title, desc, type, nickname, timeMs, video_url, video_size, duration_ms, origin_key, images, href}`

### 浏览器路径（回退）
- `xhs_fetch.js` 的 evaluate 也会读 `window.__INITIAL_STATE__` 的 `masterUrl` / `originVideoKey`；另外轮询 `performance` 资源里的 mp4；未登录弹的登录框会尝试点掉（`.close-circle` 等）；偶发渲染进程卡死（evaluate 超时）→ 连续 3 次超时重新导航该页

环境变量：`XHS_CDP_PROFILE`、`XHS_CDP_PORT`（默认 9225）、`CHROME_BIN`。
