# 红果 (Hongguo)

The Hongguo fetcher lives in its **own repository** and is intentionally
**not** copied into this one:

- **Repo:** https://github.com/woyue020-glitch/hongguo (public, GPL-3.0;
  adapted from `327044572/hongguo-downloader`)
- **Docs:** `RESEARCH.md` and `docs/2026-12-01-播放修复-SDK签名.md` in that
  repo explain the solved playback chain (anonymous device registration →
  `sdi/get_token` → v5 signing → `player/v1`).

## What it does

One episode = one MP3 = one note. The fetcher resolves a series' episode
list, signs each episode's playback request, decrypts the stream in memory
(CENC-AES-CTR) and writes only the MP3 — no `.mp4` is ever saved. The
series this was built for is `7708746364141718552`《根本没有这种副本》
(166 episodes, completed).

## Why it is separate

The Hongguo code is a fork of a GPL-3.0 project, so it must stay
GPL-3.0. Keeping it in its own repo lets this repo stay MIT. It also has
its own compliance rules — never commit device identities (`device.json`),
signed media URLs, play models, or SDK material files (APK, `.so`,
`.encoded` config) — which are easier to enforce in a dedicated repo.

The view-inflation toolset in that repo (Frida/ADB) is unrelated to
fetching; ignore it entirely.
