#!/bin/bash
# Restart the bili-mp3 server if it is not answering.
curl -sf --max-time 5 http://127.0.0.1:${BILI_PORT:-8083}/ >/dev/null 2>&1 || "$(dirname "$0")/start.sh"
