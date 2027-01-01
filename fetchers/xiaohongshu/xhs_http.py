#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""小红书 (rednote) 笔记抓取 — 纯 HTTP（移动 UA + SSR __INITIAL_STATE__），不用浏览器。

用 iPhone Safari UA 打开 xhslink.com 短链 / discovery 链接，页面 HTML 的
window.__INITIAL_STATE__.noteData.data.noteData 里有全部数据：
  title / desc / type / time / noteId / user{nickname,…} /
  video.media.stream.{h264,h265,av1,h266}[0].masterUrl（公开 CDN 直链，无需 Referer/cookie）/
  video.consumer.originVideoKey（原画 key，可拼 https://sns-video-bd.xhscdn.com/<key>）/ imageList
桌面 UA 会落到登录页，所以必须移动 UA。

用法: python3 xhs_http.py <url> [--download OUT.mp4]
输出: 一行 JSON {noteId, title, desc, type, nickname, timeMs, video_url, video_size, duration_ms, origin_key, images, href}
"""
import json
import re
import sys
import urllib.request

UA_MOBILE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 "
             "(KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1")


def fetch_html(url, timeout=40):
    req = urllib.request.Request(url, headers={"User-Agent": UA_MOBILE, "Accept-Language": "zh-CN,zh;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.geturl(), r.read().decode("utf-8", "replace")


def parse_state(html):
    i = html.find("__INITIAL_STATE__")
    if i < 0:
        return None
    seg = html[i:]
    seg = seg[seg.find("=") + 1:]
    end = seg.find("</script>")
    if end != -1:
        seg = seg[:end]
    seg = re.sub(r"(?<=[:,\[])undefined(?=[,}\]])", "null", seg)
    try:
        return json.loads(seg)
    except json.JSONDecodeError:
        return None


def parse_note(url):
    href, html = fetch_html(url)
    st = parse_state(html)
    if not st:
        raise SystemExit("xhs_http: no __INITIAL_STATE__ (login wall? desktop page?) " + href[:100])
    nd = (st.get("noteData") or {}).get("data") or {}
    note = nd.get("noteData") or {}
    if not note or not note.get("noteId"):
        # PC 结构：note.noteDetailMap[*].note
        nm = ((st.get("note") or {}).get("noteDetailMap") or {})
        for v in nm.values():
            if isinstance(v, dict) and v.get("note"):
                note = v["note"]
                break
    if not note or not note.get("noteId"):
        raise SystemExit("xhs_http: note data not found in state: " + href[:100])
    user = note.get("user") or {}
    video = note.get("video") or {}
    stream = ((video.get("media") or {}).get("stream") or {})
    video_url, vsize, vdur = "", 0, 0
    for codec in ("h264", "h265", "av1", "h266"):
        arr = stream.get(codec) or []
        if isinstance(arr, list) and arr and isinstance(arr[0], dict):
            u = arr[0].get("masterUrl") or arr[0].get("url") or ((arr[0].get("backupUrls") or [None])[0])
            if u:
                u = str(u)
                if u.startswith("//"):
                    u = "https:" + u
                video_url = u
                vsize = int(arr[0].get("size") or 0)
                vdur = int(arr[0].get("duration") or 0)
                break
    origin_key = ((video.get("consumer") or {}).get("originVideoKey")) or ""
    images = []
    for im in (note.get("imageList") or []):
        if isinstance(im, dict):
            u = im.get("urlDefault") or im.get("url") or im.get("urlPre")
            if u:
                images.append(str(u))
    return {
        "noteId": note.get("noteId") or "",
        "title": (note.get("title") or "").strip(),
        "desc": (note.get("desc") or "").strip(),
        "type": note.get("type") or "",
        "nickname": user.get("nickname") or user.get("nickName") or user.get("name") or "",
        "timeMs": note.get("time") or 0,
        "video_url": video_url,
        "video_size": vsize,
        "duration_ms": vdur,
        "origin_key": origin_key,
        "images": images[:20],
        "href": href,
    }


def download(url, out):
    req = urllib.request.Request(url, headers={"User-Agent": UA_MOBILE})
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
        print("usage: xhs_http.py <url> [--download OUT.mp4]", file=sys.stderr)
        return 2
    url = args[0]
    out = None
    if "--download" in args:
        i = args.index("--download")
        if i + 1 < len(args):
            out = args[i + 1]
    d = parse_note(url)
    if out:
        if not d.get("video_url"):
            raise SystemExit("xhs_http: no video_url (type=%s)" % d.get("type"))
        n = download(d["video_url"], out)
        if n < 1000:
            raise SystemExit("xhs_http: video download too small (%d)" % n)
        d["downloaded"] = n
    print(json.dumps(d, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
