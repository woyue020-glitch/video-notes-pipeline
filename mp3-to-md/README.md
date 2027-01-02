# mp3-to-md — the shared transcription stage

This is the one stage every platform shares, and it is source-agnostic:
any MP3 (or any ffmpeg-decodable file — MP4, MKV, …) goes in, a transcript
comes out. The per-platform fetchers in `../fetchers/` only produce MP3s;
this stage never changes by source.

## Setup

```bash
pip install -r requirements.txt
# Download a CTranslate2 Whisper model (NOT in this repo — it is ~500 MB):
#   e.g. faster-whisper's "small" model, as a local directory containing
#   model.bin, config.json and tokenizer.json.
```

ffmpeg must be installed (`--ffmpeg` or `ffmpeg` on PATH).

## Usage

```bash
python3 transcribe_chunks.py \
  --input <audio-or-video-file> \
  --model <local-model-dir> \
  --output-dir <empty-dir> \
  --language zh \
  --chunk-seconds 60
```

- `--language zh` — use Chinese mode even for Cantonese audio.
  `--language yue` is broken in faster-whisper small (zero segments).
- `--output-dir` must be **empty** (a stray file inside it fails the run);
  keep logs outside it.
- The run is resumable: each 60 s chunk is checkpointed atomically, and a
  `complete.json` receipt is written at the end. Re-running with the same
  output dir reuses finished chunks.
- Output: `transcript.txt` (`[start - end] text` lines), one
  `chunk-<start>.json` receipt per chunk, and `complete.json`.

## Cleaning with an API (`clean_api.py`)

Transcript → cleaned Markdown through any OpenAI-compatible chat API
(MiniMax by default). The instructions live in template files, not in the
code — choose one with `--template`, or drop your own `.md` into `prompts/`.

```bash
cp config.ini.example config.ini        # fill in api_key (config.ini is git-ignored)
python3 clean_api.py out/transcript.txt                 # default: prompts/faithful.md
python3 clean_api.py out/transcript.txt --template digest --out-dir notes/
python3 clean_api.py --list-templates
```

`config.ini` 的段名 `[api]` 或 `[minimax]` 都可以（`[minimax]` 与 1mp3tomd 的
config.ini 格式相同，直接复制即可）。

Templates in `prompts/`:

| name | 用途 |
| --- | --- |
| `faithful`（默认） | 尽量保留原文，只做最小校对，保留时间戳（`## mm:ss–mm:ss`） |
| `digest` | 可选：顶部 精彩看点 / 核心干货 / 时间轴 + 分段正文 |

`--template` 也可以传一个 `.md` 路径（自定义模板）。

### Extra headers (OpenCode Go 等)

有的服务要额外请求头 —— 例如 OpenCode Go 需要 `x-opencode-session`：

```ini
[api]
base_url = https://opencode.ai/zen/go/v1
model = deepseek-v4.1-flash
api_key = oc_sk_...
extra_headers = {"x-opencode-session": "..."}
```

`extra_headers` 写 JSON；也可以写单行 `x_opencode_session = ...`，或用
`--header "x-opencode-session: ..."`、环境变量 `CLEAN_OPENCODE_SESSION` /
`CLEAN_API_HEADERS`（JSON）。
请求默认带浏览器 User-Agent（部分端点会按 UA 拒绝 Python 默认 UA）。

环境变量优先于 `config.ini`：`CLEAN_API_KEY` / `OPENAI_API_KEY` / `MINIMAX_API_KEY`、
`CLEAN_API_BASE` / `OPENAI_BASE_URL`、`CLEAN_API_MODEL` / `OPENAI_MODEL`。
输出：`<stem>_cleaned.md`，默认写在输入文件旁边（或 `--out-dir`）。

### Fallback providers (`[fallback]`, `[fallback2]`, …, optional)

主模型调用失败时改用它重试：抛 `OSError`（HTTP 4xx/5xx、连接错误、读超时）或回复为空时触发；
主模型在本进程失败过一次后，后续调用（多 chunk、summary、mindmap）直接用兜底，不再每个 chunk 先等主模型。
兜底可以配多个段：`[fallback]`、`[fallback2]`、`[fallback3]` … 按顺序尝试（如第一个账号 429 额度用完 → 下一个），
成功的那个本进程后续优先使用。

```ini
[fallback]
api_key = <cloudflare api token>
base_url = https://api.cloudflare.com/client/v4/accounts/<account_id>/ai/v1
model = @cf/google/gemma-4-26b-a4b-it
stream = no
max_tokens = 8192
extra = {"chat_template_kwargs": {"enable_thinking": false}}

[fallback2]      # 可选：第二个账号，[fallback] 失败时再用
api_key = <another cloudflare api token>
base_url = https://api.cloudflare.com/client/v4/accounts/<account_id>/ai/v1
...
```

- `extra`（JSON）会 merge 进请求 body（如思考模型关 thinking 的 `chat_template_kwargs`）
- 默认 `stream = no`、`max_tokens = 8192`，`temperature` 继承主模型
- 没有 `[fallback]` 段时行为与以前一样（不兜底）
- 场景：MiniMax 返回 `422 input new_sensitive (1026)` 时自动改用 Cloudflare Workers AI（gemma）出稿

## Notes

- Transcription is single-threaded by design (`cpu_threads=1`,
  sequential chunk stitching). Parallelise at the episode/file level
  (multiple processes), never inside one transcription.
- The script decodes its input with ffmpeg
  (`-i <source> -vn -ac 1 -ar 16000 -f s16le pipe:1`), so it accepts any
  ffmpeg-supported file — the MP3 step can be skipped for video sources
  (kanpp.tv episodes are transcribed straight from MP4).
- Cleaning the transcript into a Markdown note (fix homophones, add
  punctuation, preserve content and timestamps, `## mm:ss–mm:ss` sections)
  is done with `clean_api.py` (above), or by hand — see `../docs/`.
