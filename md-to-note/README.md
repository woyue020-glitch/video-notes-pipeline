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
- 模板：`prompts/note.md`（`--template note`，或传任意 `.md` 路径）
- API 配置：复用 `../mp3-to-md/config.ini`（或 `CLEAN_API_*` 环境变量）
