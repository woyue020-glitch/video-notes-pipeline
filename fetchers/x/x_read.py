#!/usr/bin/env python3
"""Print one X post as JSON for run.py (uses fetchers/x/scripts/xkit.py)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))


def main():
    import xkit
    if len(sys.argv) < 2:
        print("usage: x_read.py <tweet_id> [handle]", file=sys.stderr)
        return 2
    tid = sys.argv[1]
    handle = sys.argv[2] if len(sys.argv) > 2 else None
    s, _channel, errs = xkit._read_one(tid, handle)
    if s is None:
        print(json.dumps({"error": (errs[-1] if errs else "read failed")}, ensure_ascii=False))
        return 0
    a = s.get("author") or {}
    out = {
        "id": str(s.get("id") or tid),
        "text": s.get("text") or "",
        "author": {"name": a.get("name") or "", "screen_name": a.get("screen_name") or ""},
        "created_timestamp": s.get("created_timestamp"),
        "created_at": s.get("created_at") or "",
        "media": [{"kind": k, "url": u} for k, u in xkit._status_media(s)],
    }
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
