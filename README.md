# video-notes-pipeline

Fetch a video's audio from seven Chinese platforms, transcribe it, and turn
it into a Markdown note. Each platform fetcher only produces an MP3 (or, for
kanpp.tv, an MP4); the transcription stage is shared and source-agnostic.
The cleaned Markdown notes are published on a separate reading site — this
repo is only the fetching + transcription pipeline.

**User guide (Chinese):** [`docs/支持的视频平台与使用方法.md`](docs/支持的视频平台与使用方法.md)
covers all seven platforms — how to use each one, what works, and what
doesn't. Start there if you just want to use the tools. This README is the
developer view: repo layout, setup, and how the pieces fit together.

## The seven platforms

| Platform | Has code? | How it works |
| --- | --- | --- |
| B站 (Bilibili) | Yes — `fetchers/bilibili/` | Web service: paste a link, get an MP3 |
| 抖音 (Douyin) | Yes — `fetchers/douyin/` | CDP (real Chromium) → audio stream → MP3 |
| 小红书 (Xiaohongshu) | Yes — `fetchers/xiaohongshu/` | CDP (real Chromium) → video stream → MP3 |
| YouTube | Wrapper — `fetchers/youtube/` | yt-dlp SABR fork + PO-token provider |
| 红果 (Hongguo) | Link only — `fetchers/hongguo/` | Separate GPL-3.0 repo (see below) |
| kanpp.tv | Yes — `fetchers/kanpp/` | Site API → m3u8 → ffmpeg HLS → MP4 |
| 视频号 (WeChat Channels) | Method only — `fetchers/weixin/` | Parser website (no code; direct fetch is impossible) |

## Repo layout

```
video-notes-pipeline/
  README.md                     # this file
  LICENSE                       # MIT
  .gitignore
  fetchers/
    bilibili/                   # web service (bili_server.py + bili_fetch.js + index.html)
    douyin/                     # douyin_fetch.js (CDP, port 9224)
    xiaohongshu/                # xhs_fetch.js + xhs_meta.js (CDP, port 9225)
    youtube/                    # youtube_fetch.sh (yt-dlp SABR fork) + yt-geturl.js helper
    kanpp/                      # kanpp_fetch.py (API → m3u8 → MP4)
    hongguo/                    # README only — links to the separate Hongguo repo
    weixin/                     # README only — the parser-website method
  mp3-to-md/
    transcribe_chunks.py        # shared transcription (faster-whisper, resumable)
    requirements.txt
    README.md
  docs/
    支持的视频平台与使用方法.md  # user guide for all seven platforms (Chinese)
```

## Pipeline

```
video link
  → fetcher (per platform) → MP3 (or MP4 for kanpp.tv)
  → transcribe_chunks.py --language zh → transcript.txt
  → clean (fix homophones, punctuate, drop filler) → Markdown note
     (header: title / author / source / date / duration / description,
      body: ## mm:ss–mm:ss sections)
  → reading site (separate project)
```

## Quickstart

Prerequisites: Node.js, Python 3, ffmpeg, Chromium (or Google Chrome).
Each fetcher's README has its own setup.

```bash
# Douyin
cd fetchers/douyin && npm install
node douyin_fetch.js <videoUrl> <outMp3>

# Xiaohongshu
cd fetchers/xiaohongshu && npm install
node xhs_fetch.js <noteUrl> <outMp3>

# Bilibili (web service)
cd fetchers/bilibili && npm install && python3 bili_server.py
# open http://127.0.0.1:8083/

# YouTube (needs the SABR fork — see fetchers/youtube/README.md)
cd fetchers/youtube && ./youtube_fetch.sh <youtubeUrl> <outMp3>

# kanpp.tv
cd fetchers/kanpp && python3 kanpp_fetch.py --series-id 80612 --episode 2

# Transcribe (any MP3/MP4)
cd mp3-to-md && pip install -r requirements.txt
python3 transcribe_chunks.py --input out.mp3 --model <model-dir> \
  --output-dir out --language zh --chunk-seconds 60
```

## Configuration

Every fetcher reads its Chrome profile dir and CDP port from environment
variables, with the original setup's values as defaults. Override them to
run on your own machine:

| Fetcher | Profile env var | Port env var (default) |
| --- | --- | --- |
| Bilibili | `BILI_CDP_PROFILE` | `BILI_CDP_PORT` (9223) |
| Douyin | `DOUYIN_CDP_PROFILE` | `DOUYIN_CDP_PORT` (9224) |
| Xiaohongshu | `XHS_CDP_PROFILE` | `XHS_CDP_PORT` (9225) |
| YouTube helper | `YT_CDP_PROFILE` | `YT_CDP_PORT` (9226) |

Also: `CHROME_BIN` (chromium binary, default `chromium`), `DISPLAY`
(headed mode), `BILI_PORT` (Bilibili web service, default 8083),
`BILI_MAX_AGE_DAYS` (converted files kept, default 7),
`--ffmpeg` (transcribe_chunks.py, default `ffmpeg` from PATH).

The Chrome profiles are **not** in this repo — they hold browser login
sessions. Each fetcher creates its profile dir on first run if it does
not exist. YouTube needs your own logged-in YouTube session in Chromium;
never commit a profile.

## Decoupling

- Fetchers are independent modules. They share no code with each other;
  each declares its own dependencies (`package.json`) and only outputs
  MP3s. The one shared dependency, `chrome-remote-interface`, is declared
  per fetcher — nothing imports it from another fetcher's `node_modules`.
- `mp3-to-md/transcribe_chunks.py` is the single shared stage and takes
  any ffmpeg-decodable file; it never knows which platform the audio came
  from.
- The reading site is a separate project (Astro + Cloudflare Pages). The
  only coupling is the Markdown files it ingests.

## Hongguo is separate

The Hongguo fetcher is a fork of a GPL-3.0 project, so it lives in its own
repository — https://github.com/woyue020-glitch/hongguo — and is linked
from `fetchers/hongguo/README.md`, not copied here. That keeps this repo
MIT. Do not copy Hongguo code, device identities, signed media URLs, or
SDK material files into this repo.

## Rules

- Never log in to anyone's account for them (WeChat, Douyin, YouTube,
  Bilibili, …). Tools that need a logged-in session use the user's own
  browser profile.
- Never commit credentials: no `cookies.txt`, no `chrome-profile/`, no
  `device.json`, no SDK binaries, no API keys. See `.gitignore`.
- After download + transcription, delete the audio/video from the server;
  keep the Markdown + logs, and one local MP3 backup.
- The Bilibili `buvid3` cookie is an anonymous device identifier fetched
  from Bilibili's public `finger/spi` endpoint, not an account login.

## License

MIT. See `LICENSE`. (Hongguo is GPL-3.0 and lives in its own repo.)
