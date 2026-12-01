# B站 (Bilibili)

A tiny web service: paste a Bilibili link, get an MP3. Only the MP3 is
written; no video file is saved.

## Run it

```bash
npm install          # chrome-remote-interface (used by bili_fetch.js)
python3 bili_server.py
# open http://127.0.0.1:8083/
```

Or use the scripts:

```bash
./start.sh           # (re)start the server in the background, logs to server.log
./watchdog.sh        # restart it if it stops answering (for cron/systemd)
```

Env: `BILI_PORT` (default 8083), `BILI_MAX_AGE_DAYS` (converted files are
deleted after this many days; default 7).

## How it works

- `bili_server.py` — stdlib-only HTTP server (no Flask). Routes:
  `GET /` (the page), `POST /api/convert` (`{"url": "..."}`),
  `GET /api/status/<id>` (poll while working), `GET /api/list` (recent
  MP3s), `GET /files/<name>.mp3` (download).
- `bili_audio.py` — `convert(url, outdir)`: resolves the BV/av id, fetches
  the video info + best audio stream URL from Bilibili's API, downloads it
  through a real Chromium, converts to MP3 with ffmpeg.
  - Bilibili's API needs an anonymous `buvid3` cookie or it rejects
    datacenter IPs (HTTP 412). One is fetched from the public
    `finger/spi` endpoint and cached in `~/.cache/bili-mp3/buvid3.txt`.
    It is an anonymous device identifier, not an account login.
  - Bilibili's CDN rejects plain HTTP clients (403/567) but serves the
    real browser, so the audio stream is downloaded in Range chunks inside
    Chromium (`bili_fetch.js`), exactly like the player does.
- `bili_fetch.js` — CDP driver that reads `window.__playinfo__`, picks the
  highest-bandwidth audio stream, and downloads it in chunks in a fresh
  `about:blank` tab. Env: `BILI_CDP_PROFILE` (Chrome profile dir),
  `BILI_CDP_PORT` (default 9223), `CHROME_BIN`, `DISPLAY` (headed mode).

## Notes

- Converted files are kept for `BILI_MAX_AGE_DAYS` (default 7) and then
  deleted by `cleanup()` on the next conversion.
- One browser conversion at a time (a lock guards the CDP port/profile).
- If the server stops answering, `watchdog.sh` restarts it.
