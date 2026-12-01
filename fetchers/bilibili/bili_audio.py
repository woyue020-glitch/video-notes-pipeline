#!/usr/bin/env python3
"""Bilibili audio downloader: BV/av/b23.tv URL -> MP3 (no login, buvid3 cookie).

Bilibili's web/API endpoints reject datacenter IPs (HTTP 412 / error page)
unless the request carries a buvid3 cookie. We fetch one from the
finger/spi endpoint first, then use it for the view + playurl calls.
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
REFERER = "https://www.bilibili.com/"
CACHE_DIR = os.path.expanduser("~/.cache/bili-mp3")
BUVID_FILE = os.path.join(CACHE_DIR, "buvid3.txt")


def _req(url, headers=None, timeout=30):
    h = {"User-Agent": UA, "Referer": REFERER}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def get_buvid3():
    try:
        with open(BUVID_FILE) as f:
            b = f.read().strip()
            if b:
                return b
    except OSError:
        pass
    data = json.loads(_req("https://api.bilibili.com/x/frontend/finger/spi"))
    b = data["data"]["b_3"]
    os.makedirs(CACHE_DIR, exist_ok=True)
    with open(BUVID_FILE, "w") as f:
        f.write(b)
    return b


def _api(url, buvid3):
    return json.loads(_req(url, {"Cookie": f"buvid3={buvid3}"}))


def parse_bvid(url):
    """Return (bvid, aid) — one of them is None."""
    url = url.strip()
    m = re.search(r"BV[0-9A-Za-z]{10}", url)
    if m:
        return m.group(0), None
    m = re.search(r"av(\d+)", url)
    if m:
        return None, m.group(1)
    if "b23.tv" in url or "bili2233.cn" in url:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=30) as r:
            return parse_bvid(r.geturl())
    raise ValueError("链接里找不到 BV 号或 av 号")


def fetch_view(bvid=None, aid=None):
    buvid3 = get_buvid3()
    q = f"bvid={bvid}" if bvid else f"aid={aid}"
    d = _api(f"https://api.bilibili.com/x/web-interface/view?{q}", buvid3)
    if d.get("code") != 0:
        raise RuntimeError(f"获取视频信息失败: {d.get('message')}")
    v = d["data"]
    pages = v.get("pages") or []
    return {
        "bvid": v["bvid"],
        "aid": v["aid"],
        "title": v["title"],
        "cid": pages[0]["cid"] if pages else None,
        "duration": v.get("duration"),
        "pic": v.get("pic"),
        "owner": (v.get("owner") or {}).get("name", ""),
        "buvid3": buvid3,
    }


def fetch_audio_url(bvid, cid, buvid3):
    d = _api(
        f"https://api.bilibili.com/x/player/playurl?"
        f"bvid={bvid}&cid={cid}&qn=0&fnval=4048&fourk=1",
        buvid3,
    )
    if d.get("code") != 0:
        raise RuntimeError(f"获取播放地址失败: {d.get('message')}")
    audios = d["data"]["dash"]["audio"]
    if not audios:
        raise RuntimeError("这个视频没有可下载的音频流（可能需要登录/会员）")
    best = max(audios, key=lambda a: a["bandwidth"])
    return best["baseUrl"]


def download(url, dest, buvid3=None):
    h = {"User-Agent": UA, "Referer": REFERER}
    if buvid3:
        h["Cookie"] = f"buvid3={buvid3}"
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
        while True:
            chunk = r.read(1024 * 256)
            if not chunk:
                break
            f.write(chunk)
    return dest


def to_mp3(src, dst, title=None):
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", src,
           "-vn", "-c:a", "libmp3lame", "-b:a", "192k"]
    if title:
        cmd += ["-metadata", f"title={title}"]
    cmd.append(dst)
    subprocess.run(cmd, check=True)
    return dst


def safe_name(s, maxlen=60):
    s = re.sub(r'[\\/:*?"<>|]', "_", s).strip()
    s = re.sub(r"\s+", " ", s)
    return s[:maxlen] or "bilibili-audio"


BILI_FETCH_JS = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "bili_fetch.js")


def download_via_browser(video_url, dest):
    """Download the best audio stream through headless Chromium (CDP).

    Bilibili's CDN rejects plain HTTP clients (403/567) but serves the real
    browser, which fetches the stream in Range chunks like the player does.
    Retries once in headed mode on the box desktop if headless fails.
    """
    last_err = ""
    for extra in ([], ["--headed"]):
        cmd = ["node", BILI_FETCH_JS, video_url, dest] + extra
        env = dict(os.environ)
        if "--headed" in extra:
            env.setdefault("DISPLAY", ":1")
        try:
            r = subprocess.run(cmd, capture_output=True, text=True,
                               timeout=300, env=env)
        except subprocess.TimeoutExpired:
            last_err = "浏览器下载超时"
            continue
        last_err = ((r.stderr or "") + (r.stdout or "")).strip()
        if r.returncode == 0 and os.path.exists(dest) and os.path.getsize(dest) > 0:
            return dest
    raise RuntimeError(f"浏览器下载失败: {last_err[-300:]}")


def convert(url, outdir, progress=None):
    """Full pipeline: bilibili URL -> mp3 path + info dict."""
    bvid, aid = parse_bvid(url)
    info = fetch_view(bvid, aid)
    if progress:
        progress("fetching", info)
    os.makedirs(outdir, exist_ok=True)
    base = safe_name(info["title"])
    stamp = time.strftime("%Y%m%d-%H%M%S")
    tmp = os.path.join(outdir, f".{base}-{stamp}.m4a")
    mp3 = os.path.join(outdir, f"{base}-{stamp}.mp3")
    if progress:
        progress("downloading", info)
    video_url = f"https://www.bilibili.com/video/{info['bvid']}/"
    download_via_browser(video_url, tmp)
    if progress:
        progress("converting", info)
    to_mp3(tmp, mp3, title=info["title"])
    os.remove(tmp)
    info["file"] = os.path.basename(mp3)
    info["path"] = mp3
    info["size"] = os.path.getsize(mp3)
    return info


if __name__ == "__main__":
    url = sys.argv[1]
    outdir = sys.argv[2] if len(sys.argv) > 2 else os.path.expanduser("~/bili-mp3/files")
    info = convert(url, outdir, progress=lambda s, i: print(f"[{s}] {i['title']}", flush=True))
    print(json.dumps(
        {k: info[k] for k in ("bvid", "title", "duration", "file", "size")},
        ensure_ascii=False,
    ))
