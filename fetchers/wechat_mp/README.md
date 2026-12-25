# 微信公众号 (WeChat Official Account)

`wechat_mp_fetch.py` — 抓 `mp.weixin.qq.com/s/...` 文章页（SSR，**不需要 cookie**）→ 一行 JSON。

页面是服务端渲染的，直接请求就能拿到内嵌数据：
- 标题：`var msg_title` 或 `<meta property="og:title">`
- 公众号：`var nickname = htmlDecode("…")` / `<meta name="author">`
- 发布时间：`var ct = "1654852603"`（unix 秒）或 `createTime = '2022-06-10 17:16'`
- 正文：`<div id="js_content">…</div>` 的内部 HTML（深度计数取子树，避开 img/br 等空元素）
- 文章 id：URL 的 `/s/<id>` 或 `sn=` 参数

`run.py` 的 `fetch_gzh()` 会把 `content` 用 `_html_to_md()` 转成 Markdown（`<p>`/`<section>`/`<h2>`/`<a>`/`<b>`/`<img>` 等），
写进 `out/transcript_cleaned.md`，然后走 text-only 分支（`prompts/note_text.md`）→ to_note。

注意：**数据中心/机房 IP 常会拿到微信的「环境异常」验证页**（页里没有 `js_content`）——
此时脚本报 `微信返回了验证/环境异常页`。如遇此情况，可换网络环境/走代理，或后续加无头 Chromium 兜底。

## 用法

```bash
python3 fetchers/wechat_mp/wechat_mp_fetch.py "https://mp.weixin.qq.com/s/<id>"
```

输出 JSON：`{id, url, title, account, author, created, content(html)}`。
