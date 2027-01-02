# video-notes-pipeline

Fetch video audio or public post media from twelve platforms, transcribe it,
and turn it into a Markdown note. The video fetchers produce an MP3 (or, for
kanpp.tv, an MP4); X is read-only public post/comments/thread/timeline/
search/media access. The transcription stage is shared and source-agnostic.
The cleaned Markdown notes are published on a separate reading site — this
repo is only the fetching + transcription pipeline.

**User guide (Chinese):** [`docs/支持的视频平台与使用方法.md`](docs/支持的视频平台与使用方法.md)
covers all twelve platforms — how to use each one, what works, and what
doesn't. Start there if you just want to use the tools. This README is the
developer view: repo layout, setup, and how the pieces fit together.

## The twelve platforms

| Platform | Has code? | How it works |
| --- | --- | --- |
| B站 (Bilibili) | Yes — `fetchers/bilibili/` | Web service: paste a link, get an MP3 |
| 抖音 (Douyin) | Yes — `fetchers/douyin/` | Detail API direct (`Origin: open.douyin.com`, 免签名) → fallback headless Chromium → MP4 (optional MP3) |
| 小红书 (Xiaohongshu) | Yes — `fetchers/xiaohongshu/` | 先纯 HTTP 快路径 `xhs_http.py`（移动 UA → `__INITIAL_STATE__` → `video.media.stream.h264[0].masterUrl` → MP4 → MP3，不用浏览器）；失败才回退 CDP 浏览器（`xhs_meta.js` + `xhs_fetch.js`） |
| YouTube | Wrapper — `fetchers/youtube/` | yt-dlp SABR fork + PO-token provider |
| 红果 (Hongguo) | Yes — `fetchers/hongguo/` | SDK playback chain (pure-JS v5) → decrypt → MP3 |
| kanpp.tv | Yes — `fetchers/kanpp/` | Site API → m3u8 → ffmpeg HLS → MP4 |
| 视频号 (WeChat Channels) | Yes — `fetchers/weixin/` | 元宝代解析（需要元宝 cookie hy_user/hy_token）→ 预览 feed 接口 → 视频直链；图文用文案 |
| X | Yes — `fetchers/x/` | Patched muse-xkit: public post/comments/thread/timeline/search/media, no login |
| 知乎 (Zhihu) | Yes — `fetchers/zhihu/` | Headless Chromium → page `js-initialData` (需要知乎 cookie)；文章/回答/想法→文案，zvideo→视频 |
| 微信公众号 | Yes — `fetchers/wechat_mp/` | SSR 页面解析（`#js_content` / `msg_title` / `nickname` / `ct`），无需 cookie；数据中心 IP 可能遇到「环境异常」验证页 |
| Threads | Yes — `fetchers/threads/` | 无头 Chromium（未登录可看正文 + 首批回复）→ text-only；高赞回复 → `## 高赞评论对比`；帖子图片（原帖 + 作者补充）下载到站点 `public/images/threads-<code>-N.jpg`，正文用 `![原帖图片 N](/images/…)` 引用（srcset 高分辨率，不识图） |
| 小宇宙 (Xiaoyuzhou) | Yes — `fetchers/xiaoyuzhou/` | SSR 页面 `__NEXT_DATA__` 解析 → CDN m4a（media.xyzcdn.net）→ ffmpeg audio.mp3；不需要浏览器/cookie |

## Repo layout

```
video-notes-pipeline/
  README.md                     # this file
  LICENSE                       # GPL-3.0
  .gitignore
  run.py                        # one-shot: link -> download -> transcribe -> clean -> note -> publish
  fetchers/
    bilibili/                   # web service (bili_server.py + bili_fetch.js + index.html)
    douyin/                     # douyin_video_fetch.js (detail API direct → fallback headless Chromium → MP4)
    xiaohongshu/                # xhs_fetch.js + xhs_meta.js (CDP, port 9225)
    youtube/                    # youtube_fetch.sh (yt-dlp SABR fork) + yt-geturl.js helper
    kanpp/                      # kanpp_fetch.py (API → m3u8 → MP4)
    hongguo/                    # hongguo_fetch.js (SDK playback chain, pure-JS v5) + NOTICE
    weixin/                     # weixin_resolve.py (元宝代解析 → preview feed API → 视频直链; needs Yuanbao cookie)
    x/                          # patched muse-xkit (public, read-only, no login)
    zhihu/                      # zhihu_fetch.js (headless Chromium → js-initialData; 知乎 cookie)
    wechat_mp/                  # wechat_mp_fetch.py (mp.weixin.qq.com SSR 文章页 → JSON; no cookie)
    threads/                    # threads_fetch.js (headless Chromium → 帖子正文 + 高赞回复)
    xiaoyuzhou/                 # xiaoyuzhou_fetch.py (xiaoyuzhoufm.com episode SSR → JSON + m4a; no browser/cookie)
  mp3-to-md/
    transcribe_chunks.py        # shared transcription (faster-whisper, resumable)
    clean_api.py                # transcript → cleaned Markdown via an OpenAI-compatible API
    prompts/                    # prompt templates: faithful.md (default), digest.md (optional)
    config.ini.example          # copy to config.ini (git-ignored) for the API key
    requirements.txt
    README.md
  md-to-note/
    to_note.py                  # mp3-to-md output + metadata -> website-format note (API)
    prompts/note.md             # website note format template
    prompts/note_text.md        # text-only posts (X, 视频号 图文) — sections without timestamps
    prompts/summary.md          # 三段论摘要 (frontmatter summary:)
    prompts/mindmap.md          # 论证结构导图 outline (frontmatter mindmap:)
    README.md
  notes/
    <platform>/<标题>.md        # website-format notes (output of md-to-note)
  docs/
    支持的视频平台与使用方法.md  # user guide for all twelve platforms (Chinese)
```

## Pipeline

```
video link
  → fetcher (per platform) → audio (MP3; video containers are discarded)
  → transcribe_chunks.py --language zh → transcript.txt
  → clean_api.py --template <faithful|digest|...> → 原文 Markdown
  → to_note.py --platform ... --title ... --author ... --source ... → notes/<platform>/<标题>.md
     (header: title / author / source / date / duration / description + optional summary / mindmap,
      body: ## mm:ss–mm:ss sections)
  → text-only posts (X, 视频号 图文, 知乎 文章/回答/想法, 微信公众号, Threads) skip download/transcribe/clean and
     go straight to to_note.py with --template note_text (sections without timestamps)
  → reading site (separate project)
```

## Quickstart

Prerequisites: Node.js, Python 3, ffmpeg, Chromium (or Google Chrome).
Each fetcher's README has its own setup.

```bash
# Douyin
cd fetchers/douyin && npm install
node douyin_video_fetch.js <videoUrl|awemeId> <outMp4> [--mp3]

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

# Hongguo (no login; anonymous device registration)
cd fetchers/hongguo && npm install
node hongguo_fetch.js 7708746364141718552 --ep 1 --out ./hongguo-7708746364141718552-ep1

# X (public, read-only; see fetchers/x/README.md)
python3 fetchers/x/scripts/xkit.py read <x-post-url>

# WeChat Channels (needs your Yuanbao cookie — see fetchers/weixin/README.md)
python3 fetchers/weixin/weixin_resolve.py "https://weixin.qq.com/sph/<id>"

# Zhihu (headless Chromium js-initialData; needs your Zhihu cookie — see fetchers/zhihu/README.md)
cd fetchers/zhihu && node zhihu_fetch.js "https://zhuanlan.zhihu.com/p/<id>"

# WeChat Official Account article (SSR page parse, no cookie — see fetchers/wechat_mp/README.md)
python3 fetchers/wechat_mp/wechat_mp_fetch.py "https://mp.weixin.qq.com/s/<id>"

# Threads (logged-out headless Chromium — post text + top-liked replies; see fetchers/threads/README.md)
cd fetchers/threads && node threads_fetch.js "https://www.threads.com/@user/post/<code>"

# 小宇宙 (xiaoyuzhoufm.com podcast episode — SSR __NEXT_DATA__, no browser; see fetchers/xiaoyuzhou/README.md)
python3 fetchers/xiaoyuzhou/xiaoyuzhou_fetch.py "https://www.xiaoyuzhoufm.com/episode/<eid>" --download out.m4a

# Transcribe (any MP3/MP4)
cd mp3-to-md && pip install -r requirements.txt
python3 transcribe_chunks.py --input out.mp3 --model <model-dir> \
  --output-dir out --language zh --chunk-seconds 60

# Clean into Markdown via an API (see mp3-to-md/README.md)
cp mp3-to-md/config.ini.example mp3-to-md/config.ini   # fill in api_key
python3 mp3-to-md/clean_api.py out/transcript.txt --template faithful

# One-shot: link -> download -> transcribe -> clean -> note -> publish
python3 run.py <url>          # any supported link (see "One-shot: run.py")
```

## One-shot: run.py

```bash
python3 run.py <url>              # Douyin / Xiaohongshu / Bilibili / YouTube / X / 视频号 / 知乎 / 公众号 / Threads / 小宇宙 / kanpp / Hongguo link
python3 run.py <url> --no-publish # stop before pushing to the site repo
python3 run.py <url> --ep 2       # episode number for kanpp / Hongguo (default 1)
python3 run.py '<url>#ep=2'       # same, via the #ep=N fragment (what the web page sends)
python3 run.py --text-file note.txt   # 纯文本直通：跳过下载/转写/清洗 → to_note(note_text) → 发布（platform=服务器文件；按文本 sha1 去重）
```

kanpp.tv / Hongguo are multi-step: search the series on the site → paste the
series link → the page's 「选剧集」 button lists episodes (`/api/episodes` on
the local server) → pick the episode → submit (the page appends `#ep=N`).

Links may be wrapped in share text — paste the whole text; the web page and
the server extract the URL with a regex.

Manual runs: if you redirect `run.py` output to a log, capture stderr too
(`python3 run.py <url> > /tmp/x.log 2>&1`) — fetcher errors (`ERROR: …`,
timeouts) are on stderr (`run.py` now also echoes a failed child's stderr to
stdout, so a stdout-only redirect still shows it). Better: queue the link
through the VPS service (`submit.sh`), whose job log merges both streams and
is saved to `jobs.jsonl`.

Does the whole chain: fetch -> transcribe -> clean_api.py (faithful) ->
to_note.py -> copies the note into the site repo
(`/data/home/shipin-biji-repo/src/content/notes/`) and pushes (auto-deploy).

Before/after every run, `run.py` calls `clean_orphan_chromes()`: it kills
leftover chromium processes of this pipeline (profile paths
`xiaohongshu-mp3 / threads-mp3 / zhihu-mp3 / douyin-mp3 / bili-mp3`, parent gone
i.e. `ppid == 1`, older than 10 minutes). A fetcher normally kills its chromium
in `finally`, but if the node process was killed first (timeout / SIGKILL) the
browser would stay for days and hold RAM.

Before and right after the download step, `run.py` also calls
`kill_profile_chromes(platform)`: orphaned chromium still holding that
platform's profile dir is killed (root browser with `ppid == 1`, plus its
tree), because chromium's singleton lock would make a fresh launch attach to
the stale browser (old page state / broken CDP). A chromium whose parent is
alive (a running fetcher) is left alone, so back-to-back runs cannot kill each
other's browser. Xiaohongshu's download (`xhs_fetch.js`) also retries once on
failure.

Expected on the sandbox: `/data/home/models/whisper-small`,
`/data/home/whisper-venv`, `mp3-to-md/config.ini` (API key) and the site repo.
Links are processed one at a time (fetchers use fixed CDP ports).

Audio only: the Douyin fetcher's MP4 is converted to `audio.mp3` and the MP4 is
deleted; the rest of the pipeline only needs the audio. Xiaohongshu uses a
stable per-note dir (`/data/home/pipeline-jobs/xiaohongshu/<note_id>/`) and
reuses an existing `audio.mp3` — if it is there, the download is skipped.

May fail on:

- Xiaohongshu: `fetch_xhs()` first tries the pure-HTTP fast path (`xhs_http.py`: mobile UA → page
  `__INITIAL_STATE__` → `video.media.stream.h264[0].masterUrl` → MP4; no browser) with retries; only if
  that fails or the note is not a video does it fall back to the CDP browser path. The browser path
  can hit a verification wall ("一直没拿到视频直链"); retry, or reuse an already-downloaded `audio.mp3`.
  When `xhs_meta.js` keeps landing on the login/empty page (3 tries) the run stops with
  「xhs_meta kept landing on the login/empty page (3 tries) — retry later」. On a failed download the
  screenshot is kept in the note's work dir as `<work>/xhs-page.png`. `xhs_fetch.js` is retried once.
  `xsec_token` and `xsec_source` must be kept paired as given (pc_share token + pc_share).
- Douyin: tries the detail API directly first (`Origin: https://open.douyin.com`, no signature);
  falls back to headless Chromium + the logged-in profile in the sandbox. `filter_detail`
  (status_self_see / core_dep) means the video is not visible to the anonymous API.
- Sandbox suspended: wake/resume it first (the local web helper does this).
- 视频号: needs your own Yuanbao cookie (hy_user + hy_token) in ~/.config/sph-download/yuanbao.cookie —
  when it expires the job fails with 「元宝 cookie 已失效」; re-login and update the file.
- 知乎: plain HTTP from the sandbox IP is blocked (HTTP 403 / code 40362), so it is fetched with
  headless Chromium + your Zhihu cookie (~/.config/zhihu.cookie); a login wall gives 「no js-initialData」.
- 小宇宙: 付费/私密单集（`payType != FREE` / `isPrivateMedia`）会报错，不下载；长播客（1 小时+）whisper 转写较慢。
- Threads: logged-out Chromium shows the post + only a first batch of replies (more need login);
  a blank page is retried, otherwise it errors 「no post/replies rendered」.
  Share links (`threads.com/share/<code>`) work too — the page JS-redirects to
  `/@user/post/<code>` and the post code is taken from the landed URL.
  Replies are de-duplicated and replies by the post author are tagged
  「（作者本人）」; `to_note --comments` writes `## 高赞评论对比` at the end of the
  note (after summary/mindmap, which only see the post text): quotes the
  comment text verbatim, groups by the actual theme (not forced 支持/反对) and
  marks 作者本人 replies as the author's own add-ons, not reader opinions.

## Text pass-through（页面「粘贴文本」）

The pipeline page has a second mode「粘贴文本」: paste raw text → it skips download/transcribe/clean and goes
straight to `to_note --platform mixed --template note_text` (小标题 + summary + mindmap) → publish.
Frontmatter: `platform: 服务器文件`, `source: 服务器文件` (or a provided source URL). Dedupe by sha1 of the text (whitespace stripped):
`/data/home/pipeline-jobs/text/<hash>/` — a `PUBLISHED` marker there makes a repeated submit reply
「already published」 (`--force` overrides). API: `POST /api/run {"text": "..."}` → job with `kind: text`
(the VPS writes the text to a temp file, `instabox cp`s it to the sandbox and runs `run.py --text-file`).

Optional metadata (for the queue path that only carries the text, put a `meta.json` in the work dir;
CLI flags win): `--text-author` / `--text-title` / `--text-source` / `--text-duration`.
`meta.json` fields: `title` / `author` / `source` / `duration`. A non-empty `title` (flag or sidecar) is
forced onto the generated note (`_force_note_title` → frontmatter title + filename), because `note_text`
sometimes rewrites it. Batch submitter: local `vnp-batch-text.py <dir|files...> --author 名字 [--limit N] [--dry-run]`
(parses .md frontmatter, strips `## Raw Transcript` / `[HH:MM:SS]` prefixes, writes the sidecars, submits;
skips already-published (`PUBLISHED`) or queued texts).

## VPS service notes (video-notes-web.py)

The web page talks to a small Python service on the VPS (`/opt/video-notes-web`),
which queues links and runs `run.py` in the sandbox one at a time:

- **submit via the API, not `run.py` directly**: `/opt/video-notes-web/submit.sh [--force] <url> [url2 ...]`
  queues links (`POST /api/run`), `/opt/video-notes-web/status.sh` shows box state + recent jobs.
  Direct `instabox exec … run.py` bypasses the queue: no `jobs.jsonl` record and it can clash
  with a queued job on the fixed CDP ports/profiles;
- every finished job (ok or failed) is appended to `/opt/video-notes-web/jobs.jsonl`
  with url / status / step / exitCode / error / the full log — so failures can be
  inspected after restarts (override with `VNP_JOBS_LOG`);
- after 10 minutes with no queued/running job the service suspends the sandbox
  on purpose (user pause: no cooldown, resets the consecutive max-run counter) —
  `VNP_IDLE_SUSPEND_MIN` changes the delay;
- sandbox cooldown times are shown in UTC+8 (北京时间).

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

### clean_api.py (API cleaning)

`mp3-to-md/config.ini` (git-ignored; copy from `config.ini.example`) holds
the chat API credentials. An `[api]` or `[minimax]` section both work
(`api_key` / `base_url` / `model` / `stream` / `temperature` / `max_tokens`).
Env vars take priority: `CLEAN_API_KEY` / `OPENAI_API_KEY` / `MINIMAX_API_KEY`,
`CLEAN_API_BASE` / `OPENAI_BASE_URL`, `CLEAN_API_MODEL` / `OPENAI_MODEL`.
Extra request headers: `extra_headers` (JSON) or `x_opencode_session` in
config, `--header "NAME: VALUE"` on the command line, or `CLEAN_API_HEADERS` /
`CLEAN_OPENCODE_SESSION` env (OpenCode Go uses
`base_url = https://opencode.ai/zen/go/v1` plus `x-opencode-session`).
Requests carry a browser User-Agent by default.
可选 `[fallback]`（可再加 `[fallback2]`、`[fallback3]` … 按顺序兜底）段（兜底 provider）：
主模型抛 `OSError`（HTTP 4xx/5xx、连接错误、读超时）或返回空回复时改用它重试
（多 chunk 时主模型失败过一次后本进程后续直接用兜底；兜底失败/空回复换下一个，成功的那个后续优先）；
`extra`（JSON）merge 进请求 body。例：MiniMax `422 input new_sensitive` → Cloudflare Workers AI
`base_url = https://api.cloudflare.com/client/v4/accounts/<account_id>/ai/v1` + `model = @cf/google/gemma-4-26b-a4b-it`
+ `extra = {"chat_template_kwargs": {"enable_thinking": false}}`（详见 `mp3-to-md/README.md`）。

## Decoupling

- Fetchers are independent modules. They share no code with each other;
  each declares its own dependencies; video fetchers output MP3/MP4,
  while X and WeChat Channels (视频号) output public post data/media through their own JSON resolvers. The one shared dependency, `chrome-remote-interface`, is declared
  per fetcher — nothing imports it from another fetcher's `node_modules`.
- `mp3-to-md/transcribe_chunks.py` is the single shared stage and takes
  any ffmpeg-decodable file; it never knows which platform the audio came
  from.
- `mp3-to-md/clean_api.py` is optional and template-driven: the instructions
  live in `mp3-to-md/prompts/*.md`, selected with `--template` (default
  `faithful` — keep the wording and timestamps; `digest` is optional). It is
  not tied to any provider or model.
- The reading site is a separate project (Astro + Cloudflare Pages). The
  only coupling is the Markdown files it ingests.

## Hongguo is included (GPL-3.0)

The Hongguo fetcher code lives in this repo at `fetchers/hongguo/` — it is
the modified pipeline from `woyue020-glitch/hongguo` (branch
`research/device-registration-2026-11-30`, commit `cd4c7a1`), a fork of
[327044572/hongguo-downloader](https://github.com/327044572/hongguo-downloader).
Because that code is GPL-3.0, **this whole repo is GPL-3.0** (see
`LICENSE` and `fetchers/hongguo/NOTICE`).

The pipeline runs on pure JavaScript — no native SDK files are needed to
run it (the `libmetasec_ml.so` + `sdk-app-config.encoded` materials were
only used during research to reverse-engineer the v5 signing; see
`fetchers/hongguo/README.md` for the full explanation). Do not commit
device identities, signed media URLs, play models, or SDK material files
into this repo.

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

GNU General Public License v3.0. See `LICENSE`. This repo is GPL-3.0
because it includes the Hongguo fetcher code, which is a fork of the
GPL-3.0 project 327044572/hongguo-downloader (see
`fetchers/hongguo/NOTICE` for the upstream attribution and modification
statement).
