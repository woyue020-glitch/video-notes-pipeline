#!/usr/bin/env python3
"""Download a Douyin video via the web API (a_bogus-signed), visitor cookie only.

Usage:
  python3 douyin_api_fetch.py <link-or-aweme-id> [--out DIR] [--mp3]
  python3 douyin_api_fetch.py --list <user-profile-url> [--count 15]

<link> can be a douyin.com/video/<id> URL, a v.douyin.com short link, or a
share text containing one. Nothing is logged in: cookies are visitor-level
(ttwid / UIFID) fetched fresh from douyin.com.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import Cookie, CookieJar

from ab_sign import ab_sign

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

COMMON = {
    "device_platform": "webapp",
    "aid": "6383",
    "channel": "channel_pc_web",
    "pc_client_type": "1",
    "version_code": "190500",
    "version_name": "19.5.0",
    "cookie_enabled": "true",
    "screen_width": "1920",
    "screen_height": "1080",
    "browser_language": "zh-CN",
    "browser_platform": "Win32",
    "browser_name": "Chrome",
    "browser_version": "120.0.0.0",
    "browser_online": "true",
}


def log(*a):
    print("[douyin-api]", *a, file=sys.stderr, flush=True)


class Session:
    def __init__(self):
        self.jar = CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.opener.addheaders = [("User-Agent", UA)]

    def cookie_str(self):
        return "; ".join(f"{c.name}={c.value}" for c in self.jar)

    def load_netscape(self, path):
        """Load cookies from a Netscape cookies.txt (as exported by yt-dlp/curl)."""
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        except OSError as e:
            log("cookie file not readable:", path, e)
            return 0
        n = 0
        for line in lines:
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 7:
                continue
            domain, _flag, path_, _secure, _exp, name, value = parts[:7]
            try:
                self.jar.set_cookie(Cookie(
                    0, name, value, None, False,
                    domain, True, domain.startswith("."), path_, True, False,
                    str(int(float(_exp))) if _exp.isdigit() else None, False,
                    None, None, {}))
                n += 1
            except Exception:  # noqa: BLE001
                continue
        log(f"loaded {n} cookies from {path}")
        return n

    def load_any(self, path):
        """Load cookies from a Netscape cookies.txt or a raw 'k=v; k=v' string."""
        try:
            text = open(path, encoding="utf-8", errors="replace").read()
        except OSError as e:
            log("cookie file not readable:", path, e)
            return 0
        if "\t" in text and ("Netscape" in text[:200] or text.count("\t") > 10):
            return self.load_netscape(path)
        n = 0
        for part in text.replace("\n", ";").split(";"):
            part = part.strip()
            if "=" not in part:
                continue
            name, value = part.split("=", 1)
            name = name.strip()
            if not name:
                continue
            try:
                self.jar.set_cookie(Cookie(
                    0, name, value, None, False, ".douyin.com", True, True, "/", True, False,
                    None, False, None, None, {}))
                n += 1
            except Exception:  # noqa: BLE001
                continue
        log(f"loaded {n} raw cookies from {path}")
        return n

    def warm(self, cookie_file=None):
        """Get visitor cookies (ttwid etc.)."""
        for u in ("https://live.douyin.com/1", "https://www.douyin.com/"):
            try:
                self.opener.open(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=20).read(2048)
                break
            except Exception as e:  # noqa: BLE001
                log("warm failed", u, e)
        log("visitor cookies:", [c.name for c in self.jar])

    def get_json(self, url, referer="https://www.douyin.com/"):
        req = urllib.request.Request(url, headers={
            "User-Agent": UA,
            "Referer": referer,
            "Accept": "application/json, text/plain, */*",
            "Cookie": self.cookie_str(),
            "x-tt-argus": "1",
        })
        try:
            with self.opener.open(req, timeout=25) as r:
                return r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")


def resolve_input(sess, text):
    """Return (aweme_id, sec_user_id)."""
    text = text.strip()
    if re.fullmatch(r"\d{15,25}", text):
        return text, None
    m = re.search(r"https?://[^\s,，]+", text)
    url = m.group(0) if m else text
    if "v.douyin.com" in url:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with sess.opener.open(req, timeout=20) as r:
                url = r.geturl()
            log("short link ->", url[:120])
        except Exception as e:  # noqa: BLE001
            log("short link resolve failed:", e)
    vid = re.search(r"/video/(\d+)", url) or re.search(r"modal_id=(\d+)", url) or re.search(r"aweme_id=(\d+)", url)
    uid = re.search(r"/user/([^/?&]+)", url)
    return (vid.group(1) if vid else None, uid.group(1) if uid else None)


def detail(sess, aweme_id):
    params = dict(COMMON)
    params["aweme_id"] = aweme_id
    q = urllib.parse.urlencode(params)
    url = "https://www.douyin.com/aweme/v1/web/aweme/detail/?" + q + "&a_bogus=" + urllib.parse.quote(ab_sign(q, UA), safe="")
    st, body = sess.get_json(url, referer=f"https://www.douyin.com/video/{aweme_id}")
    log("detail status", st, "len", len(body))
    if st != 200 or "ArgusSecurityPlugin" in body:
        raise RuntimeError(f"detail failed: HTTP {st}: {body[:300]}")
    return json.loads(body)


def user_posts(sess, sec_user_id, count=15):
    params = dict(COMMON)
    params.update({"sec_user_id": sec_user_id, "max_cursor": "0", "count": str(count),
                   "publish_video_strategy_type": "2", "update_version_code": "170400"})
    q = urllib.parse.urlencode(params)
    url = "https://www.douyin.com/aweme/v1/web/aweme/post/?" + q + "&a_bogus=" + urllib.parse.quote(ab_sign(q, UA), safe="")
    st, body = sess.get_json(url, referer=f"https://www.douyin.com/user/{sec_user_id}")
    log("post list status", st, "len", len(body))
    if st != 200 or "ArgusSecurityPlugin" in body:
        raise RuntimeError(f"post list failed: HTTP {st}: {body[:300]}")
    return json.loads(body)


def pick_video_url(aweme):
    video = aweme.get("video") or {}
    addr = video.get("play_addr") or {}
    urls = addr.get("url_list") or []
    return urls[0] if urls else ""


def download(url, path):
    if not url:
        raise RuntimeError("empty video url")
    tmp = path + ".tmp"
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Referer": "https://www.douyin.com/",
    })
    total = 0
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        while True:
            chunk = r.read(65536)
            if not chunk:
                break
            f.write(chunk)
            total += len(chunk)
    os.replace(tmp, path)
    log(f"downloaded {total/1024/1024:.1f} MB -> {path}")


def safe_name(s, n=40):
    s = re.sub(r"[^\w一-鿿\- ]", "", s or "").strip()
    return (s[:n] or "video")


def to_mp3(mp4, mp3):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", mp4, "-vn",
                    "-c:a", "libmp3lame", "-q:a", "4", mp3], check=True)
    log("mp3 ->", mp3)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("target", help="video link / aweme id / user profile url")
    ap.add_argument("--out", default=".", help="output directory")
    ap.add_argument("--mp3", action="store_true", help="also extract mp3")
    ap.add_argument("--list", action="store_true", help="list a user's latest works")
    ap.add_argument("--count", type=int, default=15)
    ap.add_argument("--cookie-file", default=os.environ.get("DOUYIN_COOKIE_FILE", "/data/home/.config/douyin/cookie.txt"))
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    sess = Session()
    cookie_file = args.cookie_file
    if cookie_file and not os.path.exists(cookie_file):
        fallback = "/data/home/douyin-mp3/cookies.txt"
        log("cookie file missing:", cookie_file, "-> fallback", fallback)
        cookie_file = fallback
    if cookie_file:
        sess.load_any(cookie_file)
    sess.warm()
    aweme_id, sec_user = resolve_input(sess, args.target)

    if args.list or (sec_user and not aweme_id):
        if not sec_user:
            raise SystemExit("not a user profile url")
        data = user_posts(sess, sec_user, args.count)
        items = data.get("aweme_list") or []
        for it in items:
            print(json.dumps({
                "aweme_id": it.get("aweme_id"),
                "title": (it.get("desc") or "").strip(),
                "create_time": it.get("create_time"),
                "duration_ms": (it.get("video") or {}).get("duration"),
                "video_url": pick_video_url(it),
            }, ensure_ascii=False))
        log("listed", len(items))
        return

    if not aweme_id:
        raise SystemExit(f"cannot extract video id from: {args.target}")

    data = detail(sess, aweme_id)
    aweme = data.get("aweme_detail") or {}
    if not aweme:
        raise SystemExit("no aweme_detail in response: " + json.dumps(data)[:300])
    url = pick_video_url(aweme)
    title = safe_name(aweme.get("desc") or aweme_id)
    out_mp4 = os.path.join(args.out, f"{aweme_id}_{title}.mp4")
    log("title:", (aweme.get("desc") or "")[:80])
    download(url, out_mp4)
    if args.mp3:
        to_mp3(out_mp4, os.path.splitext(out_mp4)[0] + ".mp3")
    print(out_mp4)


if __name__ == "__main__":
    main()
