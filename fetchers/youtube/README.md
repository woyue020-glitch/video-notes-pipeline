# YouTube

下载 YouTube 视频音频为 MP3。

## 用法

```bash
./youtube_fetch.sh <youtubeUrl> <outMp3>
```

首次使用（在 `fetchers/youtube` 目录）：

```bash
python3 -m venv yt-pot-venv && source yt-pot-venv/bin/activate
pip install "git+https://github.com/coletdjnz/yt-dlp-dev.git@feat/youtube/sabr"
pip install bgutil-ytdlp-pot-provider
```

需要 Node.js，并在 Chromium 里登录 YouTube。
`YTDLP` 环境变量可指定 yt-dlp 路径。
