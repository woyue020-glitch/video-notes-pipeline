# 抖音 (Douyin)

Fetch a Douyin video's audio straight to MP3 via a real Chromium (CDP).
Only the MP3 is written; no video file is ever saved.

## Usage

```bash
npm install
node douyin_fetch.js <videoUrl> <outMp3> [--headed]
```

`<videoUrl>` is a `v.douyin.com` short link or a
`douyin.com/video/<id>` URL. Add `--headed` to run Chromium with a visible
window (useful for debugging a verification wall).

Env: `DOUYIN_CDP_PROFILE` (Chrome profile dir),
`DOUYIN_CDP_PORT` (default 9224), `CHROME_BIN` (chromium binary,
default `chromium`), `DISPLAY` (headed mode).

## How it works

- A real Chromium loads the video page. The "Log in to Douyin" modal is
  **hidden, never removed** — removing its node makes the app's router
  bounce back to the homepage.
- The Network domain is deliberately **not** enabled: its event flood
  starves evaluate/screenshot responses. The direct play URL is found via
  performance resource entries instead.
- The page has several `<video>` elements; the first is a silent loading
  placeholder (`uuu_265.mp4`). The fetcher picks the real player video
  (one with a real duration, else a blob src) and prefers the **audio**
  track (`media-audio-mp4a`) over the video-only track.
- The play URL is streamed straight into ffmpeg (`-vn -c:a libmp3lame`).

## Notes

- yt-dlp does **not** work for Douyin (it needs fresh cookies and is still
  rejected). Never log in to Douyin for this.
- Publish dates are read from the page metadata, never decoded from the
  aweme ID.
- Fetches run one at a time (a single CDP port/profile per fetcher).
- If the script reports "一直没拿到视频直链", check the screenshot it
  saved (`/tmp/douyin-page.png`) — it is usually a verification wall.
