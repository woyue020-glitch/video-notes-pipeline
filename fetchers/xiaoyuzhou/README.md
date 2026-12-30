# 小宇宙 (xiaoyuzhoufm.com)

`xiaoyuzhou_fetch.py` — 抓小宇宙播客单集：纯 HTTP（**不用浏览器 / 不用 cookie / 不用 Moltskin 内核**）。

## 用法

```bash
python3 fetchers/xiaoyuzhou/xiaoyuzhou_fetch.py "https://www.xiaoyuzhoufm.com/episode/<eid>" [--download out.m4a]
```

输出一行 JSON：`eid / title / podcast / author / pubDate / duration / description / audio_url / size / mime / payType / url`。

## 原理

- 单集页是 Next.js SSR：`<script id="__NEXT_DATA__">` 里 `props.pageProps.episode` 有标题、`pubDate`、`duration`、
  `description`、`enclosure.url`（`media.xyzcdn.net/.../xxx.m4a`）、`podcast {title, author}` 等
- 音频 CDN 链接公开可下（`audio/mp4` m4a），`--download` 直接流式下载
- 付费/私密单集（`payType != FREE` 或 `isPrivateMedia`）会报错，不下载
- `run.py` 的 `fetch_xiaoyuzhou()`：下载 m4a → ffmpeg 转 `audio.mp3`（16k 单声道）→ 正常转写 / 清洗 / 笔记流程；
  `author` 用播客名（`podcast.title`），`date` 用 `pubDate` 转 UTC+8

注意：页面里没有可匿名访问的文字稿（transcript API 要鉴权），所以仍然走 whisper 转写（长播客会比较慢）。
