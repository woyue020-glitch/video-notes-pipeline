# 知乎 (Zhihu)

`zhihu_fetch.js` — 文章（`zhuanlan.zhihu.com/p/<id>`）、回答（`www.zhihu.com/question/<q>/answer/<a>`）、
想法（`www.zhihu.com/pin/<id>`）、视频（`www.zhihu.com/zvideo/<id>`）。

沙盒/机房 IP 调知乎会被风控（纯 HTTP 403 / 错误码 40362，网页里带 `zh-zse-ck` JS 挑战），
所以用**无头 Chromium** 打开页面（真实浏览器会过挑战），再从 `<script id="js-initialData">`
里取结构化数据：文章/回答/想法取 title + content(HTML) + author + 创建时间；zvideo 取 playlist 里最高清晰度的 MP4。
`run.py` 的 `fetch_zhihu()` 再把 content HTML 转成 Markdown，走 text-only 分支（`prompts/note_text.md`）。

## 知乎 cookie

登录 https://www.zhihu.com 后把完整 Cookie 请求头（含 `z_c0`、`d_c0`、`_xsrf` 等）存到：

```
~/.config/zhihu.cookie      # chmod 600
```

或 `ZHIHU_COOKIE_FILE` 指定路径 / `ZHIHU_COOKIE` 直接给值（semicolon 分隔的 Cookie 字符串）。
cookie 过期或未登录时页面是登录墙（没有 `js-initialData`）→ 脚本报 `no js-initialData`。

## 用法

```bash
node fetchers/zhihu/zhihu_fetch.js "https://zhuanlan.zhihu.com/p/262266851"
```

输出一行 JSON：`{type, id, title, author, created, content, video_url}`。

Env：`ZHIHU_COOKIE_FILE`、`ZHIHU_COOKIE`、`ZHIHU_CDP_PORT`（默认 9239）、`ZHIHU_CDP_PROFILE`、`CHROME_BIN`。
