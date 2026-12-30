#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fetch a 小宇宙 (xiaoyuzhoufm.com) podcast episode — plain HTTP, no browser/cookie.

The episode page is Next.js SSR: the episode JSON sits in
<script id="__NEXT_DATA__" type="application/json">…</script> (props.pageProps.episode):
title / pubDate / duration / description / enclosure.url (m4a on media.xyzcdn.net) /
podcast {title, author, …}. The audio URL is a public CDN link (no auth).

Usage: python3 xiaoyuzhou_fetch.py <episode url> [--download OUT.m4a]
Output: one JSON line {eid, title, podcast, author, pubDate, duration, description,
        audio_url, size, mime, payType}
"""
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
EID_RE = re.compile(r"/episode/([0-9a-f]{16,32})")


def http_get(url, timeout=40, headers=None):
    h = {"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    return urllib.request.urlopen(req, timeout=timeout)


def parse_episode(url):
    m = EID_RE.search(url or "")
    if not m:
        raise SystemExit("xiaoyuzhou: not an episode url (need /episode/<id>): " + str(url))
    eid = m.group(1)
    try:
        page = http_get(url, timeout=40).read().decode("utf-8", "replace")
    except urllib.error.URLError as e:
        raise SystemExit(f"xiaoyuzhou: http error: {e}")
    mm = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S)
    if not mm:
        raise SystemExit("xiaoyuzhou: no __NEXT_DATA__ in page (not the episode page?)")
    try:
        data = json.loads(mm.group(1))
    except json.JSONDecodeError:
        raise SystemExit("xiaoyuzhou: __NEXT_DATA__ is not valid json")
    pp = (data.get("props") or {}).get("pageProps") or {}
    ep = pp.get("episode") or {}
    if not ep:
        raise SystemExit("xiaoyuzhou: episode not found in pageProps (removed / login wall?)")
    pod = ep.get("podcast") or {}
    enc = ep.get("enclosure") or {}
    media = ep.get("media") or {}
    audio_url = enc.get("url") or ((media.get("source") or {}).get("url")) or ""
    if ep.get("isPrivateMedia") or (ep.get("payType") and ep.get("payType") != "FREE"):
        raise SystemExit(f"xiaoyuzhou: paid/private episode (payType={ep.get('payType')}) — cannot fetch audio")
    return {
        "eid": ep.get("eid") or eid,
        "title": (ep.get("title") or "").strip(),
        "podcast": (pod.get("title") or "").strip(),
        "author": (pod.get("author") or "").strip(),
        "pubDate": ep.get("pubDate") or "",
        "duration": ep.get("duration") or 0,
        "description": (ep.get("description") or "").strip(),
        "audio_url": audio_url,
        "size": media.get("size") or 0,
        "mime": media.get("mimeType") or "audio/mp4",
        "payType": ep.get("payType") or "",
        "url": f"https://www.xiaoyuzhoufm.com/episode/{ep.get('eid') or eid}",
    }


def download(url, out, referer="https://www.xiaoyuzhoufm.com/"):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": referer})
    n = 0
    with urllib.request.urlopen(req, timeout=120) as r, open(out, "wb") as f:
        while True:
            buf = r.read(1 << 16)
            if not buf:
                break
            f.write(buf)
            n += len(buf)
    return n


def main():
    args = sys.argv[1:]
    if not args:
        print("usage: xiaoyuzhou_fetch.py <episode url> [--download OUT.m4a]", file=sys.stderr)
        return 2
    url = args[0]
    out = None
    if "--download" in args:
        i = args.index("--download")
        if i + 1 < len(args):
            out = args[i + 1]
    d = parse_episode(url)
    if out:
        if not d.get("audio_url"):
            raise SystemExit("xiaoyuzhou: no audio url in episode data")
        n = download(d["audio_url"], out)
        if n < 1000:
            raise SystemExit(f"xiaoyuzhou: audio download too small ({n} bytes)")
        d["downloaded"] = n
    print(json.dumps(d, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
