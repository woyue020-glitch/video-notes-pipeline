#!/bin/bash
# Start (or restart) the bili-mp3 server on port 8083.
cd "$(dirname "$0")"
pkill -f "bili_server.py" 2>/dev/null
sleep 1
nohup python3 bili_server.py > server.log 2>&1 &
echo "bili-mp3 server started, pid $!"
