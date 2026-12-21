#!/bin/bash
# youtube_fetch.sh — download a YouTube video's audio as MP3.
#
# Uses the yt-dlp SABR fork + bgutil PO-token provider (see README.md).
# The yt-dlp binary is taken from $YTDLP (default: yt-dlp from PATH) — it
# MUST be the coletdjnz feat/youtube/sabr fork; stock yt-dlp is blocked by
# YouTube's bot-check wall and cannot fetch SABR-only streams.
#
# Usage:
#   ./youtube_fetch.sh <youtubeUrl> <outMp3>
# Env:
#   YTDLP  path to the yt-dlp fork binary (default: yt-dlp)
set -euo pipefail
YTDLP="${YTDLP:-yt-dlp}"
URL="${1:?usage: youtube_fetch.sh <youtubeUrl> <outMp3>}"
OUT="${2:?usage: youtube_fetch.sh <youtubeUrl> <outMp3>}"
"$YTDLP" \
  -f 'ba[protocol=sabr]/ba[ext=m4a]/ba/b[ext=mp4]/18' \
  -x --audio-format mp3 \
  --extractor-args 'youtube:formats=duplicate;player_client=web;webpage_client=web' \
  --cookies-from-browser chromium \
  --js-runtimes node \
  --ignore-config \
  -o "$OUT" \
  "$URL"
