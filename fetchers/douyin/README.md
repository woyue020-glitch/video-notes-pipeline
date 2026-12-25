# 抖音 (Douyin)

一个脚本下载抖音视频（MP4），不用点页面。

## 用法

```bash
cd /data/home/vnp-push/video-notes-pipeline/fetchers/douyin
node douyin_video_fetch.js <链接或 aweme_id> [输出.mp4 或 输出目录] [--mp3]
```

第二个参数可省略，或者给一个目录 —— 会自动命名为
`作者｜标题｜aweme_id.mp4`，并在同目录写一个同名 `.json`（`aweme_id / author / title / link`）。

输入支持三种：

- 短链：`https://v.douyin.com/xxxx/`
- 视频页：`https://www.douyin.com/video/<id>`
- 纯 aweme_id（15–25 位数字）

示例：

```bash
node douyin_video_fetch.js "https://v.douyin.com/ifikdcHTy2o/" out.mp4
node douyin_video_fetch.js 7704663450961923322 out.mp4 --mp3
```

输出无水印 MP4；加 `--mp3` 会再导出一份同名 MP3。

首次使用先装依赖：`npm install`

## 抓取方式

两条路径，先快后慢：

1. **detail API 直连（优先）**：`GET https://www.douyin.com/aweme/v1/web/aweme/detail/?aweme_id=<id>&aid=6383`，
   带请求头 `Origin: https://open.douyin.com` —— 不需要 a_bogus / msToken / ttwid 等签名就能拿到完整
   `aweme_detail`（含 `video.play_addr`）。短链先跟随 302 解析出 aweme_id（`iesdouyin.com/share/video/<id>`）。
2. **headless Chromium 兜底**：用已登录 profile（`DOUYIN_CDP_PROFILE`）打开页面，抓页面自己发的
   `/aweme/v1/web/aweme/detail/` 响应 —— 这个接口在 Argus 风控后面，同一个请求也会随机 200 ↔ 403。

失败提示：`aweme_detail: null` + `filter_detail`（`status_self_see` 仅自己可见 / `core_dep` 不存在）会报
「作品不可见: …」，重试没用；否则才可能是风控或网络问题。
