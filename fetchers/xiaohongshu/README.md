# 小红书 (Xiaohongshu / rednote)

Fetch a Xiaohongshu note video's audio straight to MP3 via a real Chromium
(CDP). Only the MP3 is written; no video file is ever saved.

## Usage

```bash
npm install
node xhs_fetch.js <noteUrl> <outMp3> [--headed]
node xhs_meta.js <noteUrl>     # metadata only (author, publish time, description)
```

`<noteUrl>` is an `xhslink.cn` short link or a rednote item URL.

Env: `XHS_CDP_PROFILE` (Chrome profile dir),
`XHS_CDP_PORT` (default 9225), `CHROME_BIN` (chromium binary,
default `chromium`), `DISPLAY` (headed mode).

## How it works

- `xhs_fetch.js` — a real Chromium loads the note page. The `<video>` src
  is a `blob:` URL (MSE streaming), which ffmpeg cannot use, so the real
  progressive MP4 is taken from performance resource entries (rednotecdn
  `stream/…_258.mp4`), falling back to any MP4/m3u8 and then to the URLs in
  `__INITIAL_STATE__`.
- `xhs_meta.js` — reads the note's metadata (title, description, author,
  publish time) from the page's `__INITIAL_STATE__`.

## Notes

- **Always use the full redirect URL including `xsec_token`.** An
  `xhslink.cn` short link redirects to
  `rednote.com/login?redirectPath=.../discovery/item/<24-hex noteId>`; the
  bare rednote item URL hits Xiaohongshu's 安全限制 wall (codes
  300031/300011).
- The login modal does **not** block playback — do not hide or remove it.
- The Network domain is deliberately **not** enabled (same reason as the
  Douyin fetcher: its event flood starves evaluate responses).
- If the script reports "一直没拿到视频直链", check the screenshot it
  saved (`/tmp/xhs-page.png`).
