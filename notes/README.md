# notes/

网站接受的笔记格式（由 `../md-to-note/to_note.py` 生成）。

```
notes/<平台>/<标题>.md
```

每篇顶部有 title / author / source / date / duration / description，正文按 `## mm:ss–mm:ss` 分段。

## 更新线上网站

流程文档：[`更新线上网站.md`](./更新线上网站.md)（运维文档，不是笔记）。
一键脚本：[`update-site.sh`](./update-site.sh)，先 `bash notes/update-site.sh --dry-run` 预演。
注意：本站是 Cloudflare Pages Direct Upload，git push 本仓库不会更新网站。
