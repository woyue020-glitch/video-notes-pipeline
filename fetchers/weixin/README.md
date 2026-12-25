# 视频号 (WeChat Channels)

`weixin_resolve.py` — 分享链接 → 文案/作者/视频直链（标准库，无依赖）。

原理（同 ythx-101/sph-download 的思路）：
1. 公开预览接口 `channels.weixin.qq.com/finder-preview/api/feed/get_feed_info`（`{"baseReq":{"generalToken":""},"shortUri":"<短码>"}`）
   可匿名拿到文案、作者、发布时间、互动数、封面；
2. 带**自己的元宝登录态**请求 `yuanbao.tencent.com/api/weixin/get_parse_result`
   （`{"type":"video_channel_url","url":"https://weixin.qq.com/sph/<短码>","scene":1}`）拿临时 `token` + `eid`，
   再用它调同一个 feed 接口即可拿到 `h264VideoInfo.videoUrl`（`finder.video.qq.com` 直链，有时效）。

## 元宝 cookie

登录 https://yuanbao.tencent.com 后，从浏览器开发者工具复制完整的 Cookie 请求头（需含 `hy_user`、`hy_token`），存到：

```
~/.config/sph-download/yuanbao.cookie     # 默认位置（chmod 600）
```

或用环境变量 `SPH_COOKIE_FILE` / `WEIXIN_COOKIE_FILE` 指定路径，或 `SPH_YUANBAO_COOKIE` 直接给值。
登录态过期时脚本会报「元宝 cookie 已失效…」——重新登录元宝再更新这个文件即可。

## 用法

```bash
python3 fetchers/weixin/weixin_resolve.py "https://weixin.qq.com/sph/XXXXXXXXXX"
python3 fetchers/weixin/weixin_resolve.py "https://weixin.qq.com/sph/XXXXXXXXXX" --meta-only   # 不需要 cookie
```

输出一行 JSON：`id`: 短码，`share_url`，`description`（文案），`author`，`create_time`，`create_time_iso`，
`cover_url`，`notice`（不可见时的提示），`video_url`（需要 cookie；没有 cookie 时返回 `needs_cookie: true`）。

在 `run.py` 里：`weixin.qq.com/sph/...` 链接 → `fetch_weixin()` → 下载 mp4 → `audio.mp3` → 转写/清洗/to_note；
图文动态（没有 video_url）→ 用文案走 text-only 分支。
