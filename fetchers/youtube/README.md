# YouTube

Download a YouTube video's audio as MP3. Only the MP3 is written; no video
file is saved.

## How it works

Stock yt-dlp is blocked by YouTube's bot-check wall, and many videos now
only serve audio over the SABR protocol. The working route is:

- the **coletdjnz/yt-dlp-dev `feat/youtube/sabr` fork** (master has no SABR
  support), plus
- **bgutil-ytdlp-pot-provider** (the PO-token provider), plus
- your own logged-in YouTube session in Chromium
  (`--cookies-from-browser chromium`).

## Setup

```bash
python3 -m venv yt-pot-venv
source yt-pot-venv/bin/activate
pip install "git+https://github.com/coletdjnz/yt-dlp-dev.git@feat/youtube/sabr"
pip install bgutil-ytdlp-pot-provider
```

Node.js must be installed too (`--js-runtimes node` — the PO-token provider
needs a JS runtime).

## Usage

```bash
./youtube_fetch.sh <youtubeUrl> <outMp3>
# or, with the fork's yt-dlp on PATH:
yt-dlp -f 'ba[protocol=sabr]' -x --audio-format mp3 \
  --extractor-args 'youtube:formats=duplicate;player_client=web;webpage_client=web' \
  --cookies-from-browser chromium --js-runtimes node --ignore-config \
  -o out.mp3 <youtubeUrl>
```

Set `YTDLP` to the fork binary if it is not the `yt-dlp` on your PATH, e.g.
`YTDLP=/path/to/yt-pot-venv/bin/yt-dlp ./youtube_fetch.sh <url> out.mp3`.

## Notes

- **You must be logged in to YouTube in your own Chromium** (the profile
  `--cookies-from-browser chromium` reads). Never ask anyone else to log in
  for you, and never commit a browser profile — `chrome-profile/` is
  gitignored for exactly this reason.
- The CDP fetcher (`yt_fetch.js`, port 9226) is superseded by this route and
  is intentionally not in this repo.
- `yt-geturl.js` is a diagnostic helper: it opens a watch page in Chromium
  and dumps the page's streaming info (SABR URLs, itag formats) to JSON.
  It is not the download path.
  ```
  node yt-geturl.js <watchUrl> [outJson]
  ```
  Env: `YT_CDP_PROFILE` (Chrome profile dir), `YT_CDP_PORT` (default 9226),
  `CHROME_BIN` (chromium binary). Run `npm install` first
  (`chrome-remote-interface`).
- Realtime in-browser capture is not part of this repo; discuss it before
  starting one.
