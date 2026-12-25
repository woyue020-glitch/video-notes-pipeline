#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fetch a WeChat Official Account (微信公众号) article page (SSR) and print JSON.

mp.weixin.qq.com article pages are server-rendered: the raw HTML contains the
article (`#js_content`), title (`var msg_title` / og:title), account (`var nickname`)
and publish time (`var ct`). No login/cookie needed — but datacenter IPs may get
WeChat's 「环境异常」 verification page instead (reported as an error here).

Usage: python3 wechat_mp_fetch.py <mp.weixin.qq.com article url>
Output: one JSON line {id, title, account, author, created, content(html), url}
"""
import html as html_mod
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


class _JsString:
    pass


def _js_unescape(s):
    # handle \xNN, \uNNNN, \' \" \\ escapes in JS string literals
    def rep(m):
        t = m.group(1)
        if t[0] == "x":
            return chr(int(t[1:], 16))
        if t[0] == "u":
            return chr(int(t[1:], 16))
        return {"n": "\n", "t": "\t", "r": "\r"}.get(t, t)
    return re.sub(r"\\(x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|.)", rep, s)


def _meta(html, prop=None, name=None):
    if prop:
        m = re.search(r'<meta\s+property="%s"\s+content="([^"]*)"' % re.escape(prop), html) or \
            re.search(r'<meta\s+content="([^"]*)"\s+property="%s"' % re.escape(prop), html)
    else:
        m = re.search(r'<meta\s+name="%s"\s+content="([^"]*)"' % re.escape(name), html) or \
            re.search(r'<meta\s+content="([^"]*)"\s+name="%s"' % re.escape(name), html)
    return html_mod.unescape(m.group(1)).strip() if m else ""


VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
             "meta", "param", "source", "track", "wbr"}


class _ContentExtractor(HTMLParser):
    """Collect the inner HTML of the element with id="js_content" (handles nested divs)."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.depth = 0
        self.parts = []
        self.done = False

    def handle_starttag(self, tag, attrs):
        if self.done:
            return
        attrd = dict(attrs)
        if self.depth == 0:
            if attrd.get("id") == "js_content":
                self.depth = 1
            return
        self.parts.append(self.get_starttag_text() or ("<" + tag + ">"))
        if tag not in VOID_TAGS:
            self.depth += 1

    def handle_endtag(self, tag):
        if self.done or self.depth == 0 or tag in VOID_TAGS:
            return
        self.depth -= 1
        if self.depth == 0:
            self.done = True
            return
        self.parts.append("</" + tag + ">")

    def handle_data(self, data):
        if self.depth > 0 and not self.done:
            self.parts.append(data)

    def handle_entityref(self, name):
        if self.depth > 0 and not self.done:
            self.parts.append("&" + name + ";")

    def handle_charref(self, name):
        if self.depth > 0 and not self.done:
            self.parts.append("&#" + name + ";")


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,*/*"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            final = r.geturl()
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}: {url}")
    text = raw.decode("utf-8", "replace")
    if "环境异常" in text or 'id="js_content"' not in text:
        raise RuntimeError("微信返回了验证/环境异常页（或不是文章页）— datacenter IP 可能被风控: " + url[:80])
    title = ""
    m = re.search(r"var msg_title = ['\"](.*?)['\"]\.html\(", text) or re.search(r"var msg_title = ['\"](.*?)['\"]\s*[;\n]", text)
    if m:
        title = _js_unescape(m.group(1)).strip()
    if not title:
        title = _meta(text, prop="og:title")
    account = ""
    m = re.search(r'var nickname = htmlDecode\("(.*?)"\)', text)
    if m:
        account = m.group(1).strip()
    if not account:
        account = _meta(text, name="author")
    author = _meta(text, name="author") or account
    created = None
    m = re.search(r'var ct = "(\d{9,11})"', text)
    if m:
        created = int(m.group(1))
    else:
        m = re.search(r"createTime = '(\d{4})-(\d{2})-(\d{2})", text)
        if m:
            created = m.group(0)
    p = _ContentExtractor()
    p.feed(text)
    content = "".join(p.parts).strip()
    # article id: last /s/<id> or sn= param
    aid = ""
    mm = re.search(r"/s/([A-Za-z0-9_-]{6,})", final) or re.search(r"[?&]sn=([0-9a-f]+)", final)
    if mm:
        aid = mm.group(1)
    return {
        "id": aid, "url": final, "title": title, "account": account, "author": author,
        "created": created, "content": content,
    }


def main():
    if len(sys.argv) < 2:
        print("usage: wechat_mp_fetch.py <mp.weixin.qq.com article url>", file=sys.stderr)
        return 2
    try:
        d = fetch(sys.argv[1])
    except Exception as e:  # noqa: BLE001
        print(f"wechat_mp: {str(e)[:240]}", file=sys.stderr)
        return 1
    print(json.dumps(d, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
