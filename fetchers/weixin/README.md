# 视频号 (WeChat Channels)

There is **no code fetcher** for WeChat Channels in this repo, because
direct fetching does not work. This page documents the method that does.

## Working route: a parser website

1. Open https://www.xiaolvfang.com/shipinhao
2. Paste the video link (`https://weixin.qq.com/sph/...`)
3. Click 解析 (parse), then 下載 (download) — you get an MP4 (720p).
4. Convert to MP3 and continue with `../mp3-to-md/`.

No login, no payment, no cookie is asked for.

## Why there is no code

- The share link opens a finder-preview page that is only a QR gate
  ("可扫码前往微信观看此内容") — there is no `<video>` element, and the
  feed API returns 401.
- The parser site `sph.miuistore.com` identifies the video but its download
  silently resets at ~98% with no link and no error.
- The public parse API behind that ecosystem
  (`ltaoo/wx_channels_download`) now returns 401 for anonymous requests.
- Another parser (ToolPro) only unlocks direct links with a Tencent
  Yuanbao cookie — a login credential, not pursued.

## Fallback: realtime recording

If no parser works, play the video inside WeChat (desktop or phone) and
record the system audio in realtime (PulseAudio monitor → MP3). That is
the only remaining route, and it needs an explicit go-ahead before it is
started — it ties up the machine for the video's full duration. Never log
in to anyone's WeChat for this.
