#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Resolve a WeChat Channels (视频号) share link -> meta + playable video URL.

Adapted from the public approach used by ythx-101/sph-download & ltaoo/wx_channels_download:
  1. the public preview API gives caption/author/etc (no login needed, no video url)
  2. with a logged-in Yuanbao (元宝) cookie (hy_user + hy_token) we ask
     yuanbao.tencent.com/api/weixin/get_parse_result for a temporary token+eid,
     then call channels.weixin.qq.com/finder-preview/api/feed/get_feed_info
     with it to get the playable video URL.

CLI: python3 weixin_resolve.py <share-link-or-text>
Prints one JSON line: id/share_url/description/author/create_time/video_url/cover_url/notice
Cookie lookup: $SPH_YUANBAO_COOKIE (value) > $SPH_COOKIE_FILE / $WEIXIN_COOKIE_FILE (path)
               > ~/.config/sph-download/yuanbao.cookie > fetchers/weixin/yuanbao.cookie
"""
import argparse
import datetime
import html
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent

PREVIEW_HOST = "https://channels.weixin.qq.com"
PREVIEW_FEED_API = PREVIEW_HOST + "/finder-preview/api/feed/get_feed_info"
YUANBAO_HOST = "https://yuanbao.tencent.com"
YUANBAO_PARSE_API = YUANBAO_HOST + "/api/weixin/get_parse_result"

USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
              "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HTTP_TIMEOUT = 25
REQUIRED_FIELDS = ("hy_user", "hy_token")
_AUTH_ERROR_CODES = {"20000", "401", "1001", "20036"}


class SphError(RuntimeError):
    pass


class LoginExpiredError(SphError):
    pass


def parse_share_id(text):
    text = (text or "").strip()
    m = (re.search(r"weixin\.qq\.com/sph/([A-Za-z0-9_-]+)", text)
         or re.search(r"channels\.weixin\.qq\.com/finder-preview/pages/sph\?[^#\s]*?\bid=([A-Za-z0-9_-]+)", text)
         or re.search(r"[?&]id=([A-Za-z0-9_-]+)", text))
    if m:
        return m.group(1)
    if re.fullmatch(r"[A-Za-z0-9_-]{6,32}", text):
        return text
    raise SphError(f"cannot parse a 视频号 short id from: {text!r}")


def share_url_of(short_id):
    return f"https://weixin.qq.com/sph/{short_id}"


def _strip_html(text):
    if not text:
        return ""
    cleaned = re.sub(r"<br\s*/?>", " ", str(text), flags=re.I)
    cleaned = re.sub(r"<[^>]+>", "", cleaned)
    return re.sub(r"\s+", " ", html.unescape(cleaned)).strip()


def _post_json(url, payload, headers):
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
        return json.load(resp)


def cookie_file_default():
    for env in ("SPH_COOKIE_FILE", "WEIXIN_COOKIE_FILE"):
        v = os.environ.get(env, "").strip()
        if v:
            return os.path.expanduser(v)
    return os.path.join(os.path.expanduser("~"), ".config", "sph-download", "yuanbao.cookie")


def load_cookie():
    """Return (cookie string or None, source description)."""
    val = os.environ.get("SPH_YUANBAO_COOKIE", "").strip()
    if val:
        return val, "env SPH_YUANBAO_COOKIE"
    for path in (cookie_file_default(), str(HERE / "yuanbao.cookie")):
        if os.path.isfile(path):
            try:
                v = Path(path).read_text(encoding="utf-8").strip()
            except OSError:
                continue
            if v:
                return v, path
    return None, cookie_file_default()


def parse_cookie(s):
    out = {}
    for item in (s or "").split(";"):
        item = item.strip()
        if "=" in item:
            k, v = item.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def fetch_public_feed(short_id):
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/plain, */*",
        "User-Agent": USER_AGENT,
        "Origin": PREVIEW_HOST,
        "Referer": f"{PREVIEW_HOST}/finder-preview/pages/sph?id={short_id}",
    }
    return _post_json(PREVIEW_FEED_API, {"baseReq": {"generalToken": ""}, "shortUri": short_id}, headers)


def _extract_video_url(feed_info):
    for field in ("h264VideoInfo", "h265VideoInfo"):
        url = (feed_info.get(field) or {}).get("videoUrl")
        if url:
            return url
    return feed_info.get("videoUrl") or None


def fetch_video_url(share_url, cookie):
    cmap = parse_cookie(cookie)
    lacking = [k for k in REQUIRED_FIELDS if not cmap.get(k)]
    if lacking:
        raise LoginExpiredError(f"元宝 cookie 缺少 {'、'.join(lacking)} — 请重新登录元宝网页端并更新 cookie 文件")
    headers = {
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Content-Type": "application/json",
        "Origin": YUANBAO_HOST,
        "Referer": YUANBAO_HOST + "/",
        "User-Agent": USER_AGENT,
        "X-Requested-With": "XMLHttpRequest",
        "X-Source": "web",
        "X-Platform": "mac",
        "X-Language": "zh-CN",
        "X-Id": cmap["hy_user"],
        "T-Userid": cmap["hy_user"],
        "Cookie": cookie.strip(),
    }
    try:
        parsed = _post_json(YUANBAO_PARSE_API, {"type": "video_channel_url", "url": share_url, "scene": 1}, headers)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise LoginExpiredError(f"元宝 cookie 已失效（HTTP {e.code}）— 请重新登录元宝网页端并更新 cookie 文件") from None
        raise SphError(f"yuanbao parse request failed (HTTP {e.code})") from None
    err_obj = parsed.get("error") or {}
    err_code = str(err_obj.get("code") or parsed.get("code") or "")
    if err_code in _AUTH_ERROR_CODES:
        raise LoginExpiredError(f"元宝 cookie 已失效（错误码 {err_code}）— 请重新登录元宝网页端并更新 cookie 文件")
    data = parsed.get("data") or {}
    playable = data.get("playable_url") or ""
    export_id = data.get("wx_export_id") or ""
    token = ""
    if playable:
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(playable).query)
        token = (qs.get("token") or [""])[0]
        export_id = (qs.get("eid") or [export_id])[0]
    if not export_id or not token:
        raise SphError(f"没有拿到临时访问凭据（code={parsed.get('code')}, msg={parsed.get('msg')}）"
                       " — 这条链接可能不是视频或已失效")
    rid = f"{int(time.time()):x}-" + "".join(random.choice("0123456789abcdef") for _ in range(8))
    page = PREVIEW_HOST + "/finder-preview/pages/feed"
    api_url = f"{PREVIEW_FEED_API}?_rid={rid}&_pageUrl={urllib.parse.quote(page, safe=':')}"
    referer = (f"{page}?entry_card_type=48&comment_scene=39&appid=0"
               f"&token={urllib.parse.quote(token, safe='')}"
               f"&entry_scene=0&eid={urllib.parse.quote(export_id, safe='')}")
    feed_resp = _post_json(api_url, {"baseReq": {"generalToken": token}, "exportId": export_id}, {
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Content-Type": "application/json",
        "Origin": PREVIEW_HOST,
        "Referer": referer,
        "User-Agent": USER_AGENT,
    })
    if feed_resp.get("errCode") != 0:
        raise SphError(f"预览接口返回错误: errCode={feed_resp.get('errCode')} {feed_resp.get('errMsg')}")
    data2 = feed_resp.get("data") or {}
    err2 = data2.get("errMsg") or {}
    if err2.get("type") or _strip_html(err2.get("title")):
        raise SphError(f"视频不可播放: {_strip_html(err2.get('title'))} {_strip_html(err2.get('content'))}".strip())
    video_url = _extract_video_url(data2.get("feedInfo") or {})
    if not video_url:
        raise SphError("解析成功但没有视频地址（可能是纯图文动态）")
    return video_url


def resolve(link, meta_only=False):
    short_id = parse_share_id(link)
    share_url = share_url_of(short_id)
    try:
        public_feed = fetch_public_feed(short_id)
    except urllib.error.HTTPError as e:
        raise SphError(f"公开预览接口请求失败（HTTP {e.code}）") from None
    if public_feed.get("errCode") != 0:
        raise SphError(f"公开预览接口返回错误: errCode={public_feed.get('errCode')} {public_feed.get('errMsg')}")
    data = public_feed.get("data") or {}
    feed = data.get("feedInfo") or {}
    author = data.get("authorInfo") or {}
    err = data.get("errMsg") or {}
    ct = feed.get("createtime")
    tz_cn = datetime.timezone(datetime.timedelta(hours=8))
    out = {
        "id": short_id,
        "share_url": share_url,
        "description": feed.get("description") or "",
        "author": author.get("nickname") or "",
        "create_time": ct,
        "create_time_iso": datetime.datetime.fromtimestamp(ct, tz_cn).isoformat() if ct else None,
        "cover_url": feed.get("coverUrl") or None,
        "notice": _strip_html(err.get("title")) or None,
        "video_url": None,
    }
    if meta_only:
        return out
    cookie, src = load_cookie()
    if not cookie:
        out["needs_cookie"] = True
        out["cookie_file"] = src
        return out
    try:
        out["video_url"] = fetch_video_url(share_url, cookie)
    except LoginExpiredError:
        raise
    except SphError as e:      # 图文动态等：有 cookie 也拿不到视频地址
        out["video_error"] = str(e)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("link")
    ap.add_argument("--meta-only", action="store_true")
    args = ap.parse_args()
    try:
        out = resolve(args.link, args.meta_only)
    except SphError as e:
        print(f"weixin: {e}", file=sys.stderr)
        return 1
    except Exception as e:  # noqa: BLE001
        print(f"weixin: unexpected error: {str(e)[:200]}", file=sys.stderr)
        return 1
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
