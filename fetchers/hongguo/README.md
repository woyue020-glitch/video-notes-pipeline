# 红果 (Hongguo) — fetcher code included

This directory now contains the Hongguo fetcher code itself (not just a
link). It is the modified pipeline from
`woyue020-glitch/hongguo` (branch
`research/device-registration-2026-11-30`, commit `cd4c7a1`), a fork of
[327044572/hongguo-downloader](https://github.com/327044572/hongguo-downloader).
Because this code is GPL-3.0, the whole `video-notes-pipeline` repo is
GPL-3.0. See `NOTICE` (upstream attribution + modification statement) and
the repo root `LICENSE`.

## What it does

`hongguo_fetch.js` fetches one or more episodes of a Hongguo drama series
and writes an MP3 per episode — no `.mp4` file ever touches disk.

```
series id / share URL
  → resolveSeriesId
  → fetchEpisodeList (v5-signed video_detail/v1, with download retry)
  → fetchPlayUrlSingle per episode
  → download encrypted bytes
  → decryptMp4Buffer in memory (CENC-AES-CTR, spade_a) if encrypted
  → pipe to ffmpeg stdin (-vn) → ep<N>.mp3 + meta.json + fetch.log
```

Play-URL resolution tries three sources in order:

1. **preload route (first choice)** — `reading.snssdk.com` preload/v1,
   pure-JS v5 signing (`playback-v5.js`). Available since 2026-12-01.
2. **App interface** — registered anonymous device identity
   (`playback-device.js`) → `multi_video_model/v1`. If the device identity
   is rejected (empty response), it renews the identity once and retries.
3. **Web fallback** — the official site's player page embeds a plaintext
   MP4 link (no decryption needed).

The 166-episode run of 《根本没有这种副本》 (series
`7708746364141718552`) completed 166/166 with this pipeline. The correct
series is `7708746364141718552` — do not use `7708968231813270552` (a
different, 134-episode listing). The hero's name is 林夜 (official
synopsis), not 林烨 (an ASR homophone).

## Usage

```bash
cd fetchers/hongguo && npm install
node hongguo_fetch.js <series_id|share_url> --ep <n|a-b|all> --out <dir>
```

Examples:

```bash
node hongguo_fetch.js 7708746364141718552 --ep 1 --out ./hongguo-7708746364141718552-ep1
node hongguo_fetch.js 7708746364141718552 --ep 1-10 --out ./hongguo-7708746364141718552
node hongguo_fetch.js 7708746364141718552 --ep all --out ./hongguo-7708746364141718552
```

Prerequisites: Node.js, `ffmpeg` + `ffprobe` on PATH. No login, no
cookies, no user account — device registration is anonymous. If an MP3
already exists in `--out`, that episode is skipped.

## Files

| File | Role |
| --- | --- |
| `hongguo_fetch.js` | Entry point: episode selection, download → decrypt → MP3 |
| `hongguo.js` | Protocol core: series/episode resolution, play-URL chain, decrypt |
| `episode-list.js` | v5-signed episode list (`video_detail/v1`) + retry |
| `playback-v5.js` | Pure-JS v5 signing (SM3-based; ported constants, no SDK) |
| `preload-playback.js` | Preload route (pure-JS v5, first choice) |
| `playback-device.js` | Anonymous device registration (pure HTTP, no SDK) |
| `download.js` | Byte download with retry + re-resolve |
| `logger.js` | Logging |
| `sm3.js` | SM3 hash (used by v5 signing) |
| `NOTICE` | Upstream attribution + modification statement (GPL-3.0 §5a) |
| `package.json` | Dependencies (`axios` only) |

Left out deliberately (research/probe artifacts, not part of the
pipeline): `patch-detail-device.py` (a one-off research patch script),
`probe-bodysign.js`, `probe-videotab.js`, `test-play.js`,
`android-capture/`, and the upstream desktop app (Electron/React).

## Do the SDK materials matter? (No — not for running this)

**The pipeline in this directory runs on pure JavaScript and does NOT
need the native SDK files.** Verified by reading the code and by the
166-episode run, which used this exact JS pipeline:

- The preload route and the v5-signed episode list are pure JS
  (`playback-v5.js` header: "Public wire constants, no captured sessions,
  SDK, VM or PolyForm implementation"). The signing algorithm was
  reverse-engineered, not executed through the SDK.
- `playback-device.js` registers an anonymous device over plain HTTP
  (axios) — no native code.
- The only external processes the fetcher spawns are `ffmpeg` and
  `ffprobe`. There is no `.so` load, no unidbg, no emulator anywhere in
  these files. (The word "native" in a few comments refers to the
  upstream project's `src/native/` *JavaScript* source directory, not to
  a native binary.)

So where do `libmetasec_ml.so` and `sdk-app-config.encoded` come in?
They were used **only during research** (2026-11-30–12-01): a unidbg
harness ran the ARM64 `libmetasec_ml.so` under emulation to compute the
v5 digest, which unlocked the detail endpoint and revealed how the
signing works. That work is documented in the Hongguo repo's fix doc
(`docs/2026-12-01-播放修复-SDK签名.md`). Once the signing was understood
and reimplemented in pure JS, the `.so` stopped being needed at runtime.

**If you ever need the SDK materials** (for example to re-derive the
signing after a server-side change), extract them from the Hongguo APK
yourself: `lib/arm64-v8a/libmetasec_ml.so` and the 304-byte
`sdk-app-config.encoded`, and place them in a local `sdk/` directory
next to these files. That directory is gitignored — **never commit SDK
material files** (or device identities, signed media URLs, or play
models) to any repo.

## Compliance

- This code is GPL-3.0 (fork of 327044572/hongguo-downloader). If you
  redistribute it, keep the `LICENSE` and `NOTICE` files and state your
  modifications (GPL-3.0 §5a).
- Never commit `device.json`, signed media URLs, play models, SDK
  material files (`.so`, `.encoded`, `.apk`), cookies, or browser
  profiles. See the repo root `.gitignore`.
- The repo's view-inflation toolset (Frida/ADB) from the upstream project
  is intentionally not included here and must never be used.
