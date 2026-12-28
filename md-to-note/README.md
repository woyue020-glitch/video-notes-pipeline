# md-to-note

`mp3-to-md` 的产物只是「原文」。这里再调一次 API，把正文 + 元数据整理成**网页接受的笔记格式**，输出到 `../notes/<平台>/<标题>.md`。

## 用法

```bash
python3 to_note.py <input.md> --platform douyin \
  --title "标题" --author "作者" --source "https://..." \
  --date 2026-12-15 --duration 02:24 --description "简介"

# 或者把元数据放 JSON：
python3 to_note.py <input.md> --meta meta.json --platform douyin
```

- 输入：`../mp3-to-md` 的产物（`transcript.txt` 或 `*_cleaned.md`）
- 输出：`../notes/<platform>/<title>.md`
- 标题：元数据 `title` 为空 / 纯数字（如 aweme_id）/ 只有话题标签时，`note.md` 会让模型依据正文自拟 ≤20 字标题；仍为空或为数字则回退到 `description`、再回退 `作者｜日期`；文件名跟随最终 frontmatter `title`
- 模板：`prompts/note.md`（`--template note`，或传任意 `.md` 路径）；纯文字帖（X、视频号图文、知乎文章/回答）用 `--template note_text`（`prompts/note_text.md`：按内容 `## 小标题` 分段，不要时间戳）
- 三段论摘要：`prompts/summary.md` 让模型读完整篇正文后输出 2–4 组「大前提 / 小前提 / 结论」+「一句话」，
  写入 frontmatter 的 `summary: |`（站点笔记页的「摘要」页签会显示）；`--no-summary` 可关闭
- 论证结构导图：`prompts/mindmap.md` 生成「核心主张 → 论点 → 论据」的大纲（`#`/`##`/`- ` 缩进），写入 frontmatter 的 `mindmap: |`（站点笔记页的「导图」页签用 markmap 渲染）；`--no-mindmap` 可关闭
- 高赞评论对比：`--comments comments.json`（`{text, author, replies:[{author,likes,text,is_author}]}`）→ 在正文末尾追加 `## 高赞评论对比`（在 summary/mindmap 之后生成，不影响它们）；`prompts/comments.md` 要求：**保留评论原文**（照抄，>120 字截断 + `…`）、**按实际内容/主题分组**（不硬套 支持/反对/补充）、标「（作者本人）」的算作者自己的补充不算读者观点、末尾一段「对比」
- API 配置：复用 `../mp3-to-md/config.ini`（或 `CLEAN_API_*` 环境变量）
- 输出格式：YAML frontmatter（title / author / source / date / duration /
  description / platform，外加可选的 `summary` / `mindmap`）+ 正文 `## mm:ss–mm:ss` 分段（纯文字帖是 `## 小标题`）—— 与笔记站
  `shipin-biji` 的 `src/content/notes/*.md` 一致，可直接复制过去发布。
