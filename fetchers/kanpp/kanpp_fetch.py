#!/usr/bin/env python3
"""kanpp_fetch.py — download one episode from kanpp.tv as MP4.

kanpp.tv serves its series through its own API; yt-dlp does not work on the
series page (it is JS-driven). The API returns direct m3u8 URLs, but ONLY
with browser-like headers — a bare curl returns an empty {"lines": []}.

Usage:
  python3 kanpp_fetch.py --series-id 80612 --episode 2 [--line ruyi] [--out-dir ./out]
  python3 kanpp_fetch.py --url https://www.kanpp.tv/tv/还看今朝-1990 --episode 2
  python3 kanpp_fetch.py --series-id 80612 --list

Lines (as of 2026-12-01, for series 80612 — the site adds/removes lines
over time; use --list to see the current set):
  ruyi    （如意） — direct m3u8 on cdn.ryplay11.com. WORKS. Default.
  feifan  （非凡） — served via the /api/play proxy (a playlist URL, not a
          direct .m3u8; ffmpeg still plays it).
  zy1080  — direct m3u8 on yzzy.play-cdn11.com, geo-blocked (403) from many IPs.
  liangzi （量子）, juliang （巨量）, baofeng （暴风） — also present; untested.

The downloaded MP4 can be transcribed directly — transcribe_chunks.py
decodes video with ffmpeg, so no MP3 step is needed:
  python3 ../mp3-to-md/transcribe_chunks.py --input out.mp4 --model <model> \
      --output-dir out-dir --language zh --chunk-seconds 60

Caveats:
  * The ruyi stream inserts gambling ads (~11 s each) that REPLACE episode
    audio. They must be dropped when cleaning the transcript; a few seconds
    of adjacent dialogue can be lost with them and is unrecoverable.
  * Transcribe with --language zh. --language yue is broken in
    faster-whisper small (it returns zero segments).
"""
import argparse
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request

API = "https://www.kanpp.tv/api/lines/{series_id}"
REFERER = "https://www.kanpp.tv/"
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

# Aliases for the three lines.
LINE_ALIASES = {
    "ruyi": ("ruyi", "如意"),
    "feifan": ("feifan", "非凡"),
    "zy1080": ("zy1080", "zy", "1080"),
}


def headers(referer=REFERER):
    return {
        "User-Agent": UA,
        "Accept": "application/json",
        "Sec-Fetch-Site": "same-origin",
        "Referer": referer,
    }


def fetch_json(url):
    req = urllib.request.Request(url, headers=headers())
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def series_id_from_page(page_url):
    """Try to extract the numeric series id from a kanpp.tv series page."""
    req = urllib.request.Request(page_url, headers={
        "User-Agent": UA, "Accept": "text/html", "Referer": REFERER,
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        html = r.read().decode("utf-8", "replace")
    m = re.search(r"/api/lines/(\d+)", html)
    if m:
        return m.group(1)
    m = re.search(r"[\"'](?:series_?id|id)[\"']\s*[:=]\s*\"?(\d+)", html)
    if m:
        return m.group(1)
    return None


def find_m3u8(obj):
    """Recursively find the first http(s) URL ending in .m3u8 (or a play URL)."""
    if isinstance(obj, str):
        if ".m3u8" in obj and obj.startswith("http"):
            return obj
        return None
    if isinstance(obj, dict):
        for key in ("url", "m3u8", "play_url", "playUrl", "src"):
            v = obj.get(key)
            if isinstance(v, str) and v.startswith("http") and ".m3u8" in v:
                return v
        for v in obj.values():
            found = find_m3u8(v)
            if found:
                return found
        return None
    if isinstance(obj, list):
        for v in obj:
            found = find_m3u8(v)
            if found:
                return found
    return None


def episode_url(ep):
    """Return an episode's play URL. Prefer its 'url' field (a direct m3u8,
    or a proxy path such as feifan's /api/play/… which serves a playlist);
    fall back to any .m3u8 found inside the object."""
    if isinstance(ep, dict):
        url = ep.get("url")
        if isinstance(url, str) and url:
            return url
    return find_m3u8(ep)


def line_names(obj):
    """All name-like fields of a line object (sourceId + sourceName + …)."""
    names = []
    if isinstance(obj, dict):
        for key in ("sourceId", "sourceName", "name", "line", "title", "label"):
            v = obj.get(key)
            if isinstance(v, str) and v:
                names.append(v.lower())
    return names


def line_name(obj):
    """Display name, e.g. 'ruyi （如意）'."""
    if isinstance(obj, dict):
        sid = obj.get("sourceId") or ""
        sname = obj.get("sourceName") or ""
        if sid and sname and sid.lower() != sname.lower():
            return f"{sid} ({sname})"
        if sid or sname:
            return sid or sname
        for key in ("name", "line", "title", "label"):
            v = obj.get(key)
            if isinstance(v, str) and v:
                return v
    return ""


def episode_label(obj, index):
    if isinstance(obj, dict):
        for key in ("name", "title", "label", "episode", "ep"):
            v = obj.get(key)
            if isinstance(v, (str, int)):
                return str(v)
    return f"episode {index}"


def episode_list(line_obj):
    """Return the episode list of a line object, tolerating field names."""
    if isinstance(line_obj, dict):
        for key in ("episodes", "episode", "list", "items", "videos", "data"):
            v = line_obj.get(key)
            if isinstance(v, list):
                return v
    if isinstance(line_obj, list):
        return line_obj
    return []


def pick_line(lines, wanted):
    wanted = wanted.lower()
    aliases = LINE_ALIASES.get(wanted, (wanted,))
    for line in lines:
        names = line_names(line)
        if any(a in n for a in aliases for n in names):
            return line
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--series-id", help="numeric kanpp.tv series id (e.g. 80612)")
    ap.add_argument("--url", help="kanpp.tv series page URL (id is extracted from it)")
    ap.add_argument("--line", default="ruyi", help="line name: ruyi (default), feifan, zy1080")
    ap.add_argument("--episode", type=int, help="1-based episode number to download")
    ap.add_argument("--list", action="store_true", help="list lines/episodes, download nothing")
    ap.add_argument("--out-dir", default=".", help="output directory (default: current dir)")
    ap.add_argument("--ffmpeg", default=None,
                    help="ffmpeg executable (default: 'ffmpeg' from PATH)")
    args = ap.parse_args()

    series_id = args.series_id
    if not series_id and args.url:
        print(f"extracting series id from {args.url} ...", file=sys.stderr)
        series_id = series_id_from_page(args.url)
        if not series_id:
            print("could not find the series id on that page. Find it in the page "
                  "source (look for /api/lines/<id>) and pass --series-id <id>.",
                  file=sys.stderr)
            return 2
    if not series_id:
        ap.error("give --series-id <id> or --url <kanpp.tv series page>")
    print(f"series id: {series_id}", file=sys.stderr)

    data = fetch_json(API.format(series_id=series_id))
    lines = data.get("lines") if isinstance(data, dict) else None
    if not lines:
        print("the API returned no lines (empty {\"lines\": []}). The request "
              "probably lacked browser headers, or the series id is wrong.",
              file=sys.stderr)
        return 1

    line = pick_line(lines, args.line)
    if not line:
        print(f"line {args.line!r} not found. Available lines:",
              [line_name(x) for x in lines], file=sys.stderr)
        return 1
    eps = episode_list(line)
    print(f"line: {line_name(line)} ({len(eps)} episodes)", file=sys.stderr)

    if args.list or not args.episode:
        for i, ep in enumerate(eps, 1):
            print(f"  {i:3d}. {episode_label(ep, i)}")
        if not args.episode:
            return 0

    if not (1 <= args.episode <= len(eps)):
        print(f"episode {args.episode} out of range (1..{len(eps)})", file=sys.stderr)
        return 1
    ep = eps[args.episode - 1]
    m3u8 = episode_url(ep)
    if not m3u8:
        print(f"no play URL found for episode {args.episode} "
              f"({episode_label(ep, args.episode)}). The line's episode object "
              "may use a different field — inspect it with --list and the raw "
              "API response.", file=sys.stderr)
        return 1
    m3u8 = urllib.parse.urljoin(REFERER, m3u8)

    label = re.sub(r"[\\/:*?\"<>|]", "_", episode_label(ep, args.episode)).strip() or f"ep{args.episode}"
    os.makedirs(args.out_dir, exist_ok=True)
    out = os.path.join(args.out_dir, f"kanpp-{series_id}-{label}.mp4")
    ffmpeg = args.ffmpeg or "ffmpeg"
    print(f"downloading episode {args.episode} ({label}) via ffmpeg HLS ...",
          file=sys.stderr)
    cmd = [ffmpeg, "-y", "-v", "error",
           "-headers", f"Referer: {REFERER}\r\nUser-Agent: {UA}",
           "-i", m3u8, "-c", "copy", out]
    r = subprocess.run(cmd)
    if r.returncode != 0 or not os.path.exists(out) or os.path.getsize(out) == 0:
        print("ffmpeg failed — the m3u8 may have expired or be geo-blocked "
              "(the zy1080 line is region-blocked from many IPs).",
              file=sys.stderr)
        return 1
    print(json.dumps({"ok": True, "file": out, "size": os.path.getsize(out),
                      "series_id": series_id, "episode": args.episode,
                      "line": line_name(line)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
