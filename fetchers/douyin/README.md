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
