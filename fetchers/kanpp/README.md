# kanpp.tv

Download one episode from kanpp.tv as MP4 (the MP4 is then transcribed
directly — no MP3 step needed).

## Usage

```bash
python3 kanpp_fetch.py --series-id 80612 --episode 2 [--line ruyi] [--out-dir ./out]
python3 kanpp_fetch.py --url https://www.kanpp.tv/tv/还看今朝-1990 --episode 2
python3 kanpp_fetch.py --series-id 80612 --list     # list lines/episodes, download nothing
```

`--series-id` is the numeric series id (find it in the series page source,
look for `/api/lines/<id>`). `--url` tries to extract it from the page for
you. `--line` is `ruyi` (default), `feifan`, or `zy1080`.

## How it works

- `GET https://www.kanpp.tv/api/lines/<series-id>` returns all lines and
  episodes with direct m3u8 URLs — but **only with browser-like headers**
  (`Accept: application/json`, `Sec-Fetch-Site: same-origin`, `Referer`).
  A bare curl returns an empty `{"lines": []}`.
- Lines: **ruyi （如意）** — direct m3u8, works (default). **feifan （非凡）**
  — via the `/api/play` proxy. **zy1080** — direct m3u8, geo-blocked (403)
  from many IPs.
- The m3u8 is downloaded with ffmpeg HLS stream copy (`-c copy`), which is
  fast (~90x realtime for a 1080p episode).

## Notes

- yt-dlp does **not** work on the series page (it is JS-driven).
- Transcribe the MP4 directly with `transcribe_chunks.py` (it decodes
  video with ffmpeg) — do not convert to MP3 first.
- Transcribe with `--language zh`. `--language yue` is broken in
  faster-whisper small (it returns zero segments).
- The ruyi stream inserts gambling ads (~11 s each) that **replace** episode
  audio. Drop them when cleaning the transcript; a few seconds of adjacent
  dialogue can be lost with them and is unrecoverable.
