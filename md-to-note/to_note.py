#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Turn an mp3-to-md markdown into a website-format note (one more API call).

Input : the markdown from mp3-to-md (transcript or *_cleaned.md).
Output: notes/<platform>/<title>.md   — format defined by prompts/note.md.

Usage:
  python3 to_note.py <input.md> --platform douyin \
      --title "..." --author "..." --source "https://..." \
      --date 2026-12-15 --duration 02:24 --description "..."
  python3 to_note.py <input.md> --meta meta.json --platform douyin

  --meta is a JSON file with any of: title, author, source, date, duration, description.
  Default title = input file stem. Default platform = mixed.

Config: reuses ../mp3-to-md/config.ini (or CLEAN_API_* env vars) for the API key.
Template: --template note  -> prompts/note.md ; or pass any .md path.
"""

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MP3_TO_MD = HERE.parent / "mp3-to-md"
sys.path.insert(0, str(MP3_TO_MD))

import clean_api  # noqa: E402  (shared config loader + API caller)

PROMPTS_DIR = HERE / "prompts"
DEFAULT_TEMPLATE = "note"
DEFAULT_OUT = HERE.parent / "notes"
META_KEYS = ("title", "author", "source", "date", "duration", "description")
PLATFORM_LABELS = {
    "bilibili": "B站", "douyin": "抖音", "xiaohongshu": "小红书",
    "youtube": "YouTube", "hongguo": "红果", "kanpp": "kanpp.tv",
    "weixin": "视频号", "x": "X", "mixed": "服务器文件",
}


def load_template(name):
    p = Path(name)
    if p.suffix == ".md" and p.is_file():
        return p.read_text(encoding="utf-8")
    candidate = PROMPTS_DIR / f"{name}.md"
    if not candidate.is_file():
        names = ", ".join(x.stem for x in sorted(PROMPTS_DIR.glob("*.md"))) or "(none)"
        raise SystemExit(f"unknown template '{name}'. available: {names}")
    return candidate.read_text(encoding="utf-8")


COLOR_MARK = re.compile(r"==[^=\n]+?==|\{[vnr]:[^{}\n]+?\}")
NUM_RE = re.compile(r"(?<![\d.:])[0-9]+(?:\.[0-9]+)?(?:%|％|万|亿|千|元|块|美元|刀|倍|K|k|年|个月|天|小时|分钟|岁|人|次|个)?(?![\d.:])")


def _annotate_segment(seg):
    return NUM_RE.sub(lambda m: "{n:" + m.group(0) + "}", seg)


def annotate_numbers(text):
    """Wrap bare numbers outside existing colour markup / headings as {n:…}."""
    out, in_front = [], False
    for idx, line in enumerate(text.splitlines()):
        if idx == 0 and line.strip() == "---":
            in_front = True
            out.append(line)
            continue
        if in_front:
            out.append(line)
            if line.strip() == "---":
                in_front = False
            continue
        if line.lstrip().startswith("#"):
            out.append(line)
            continue
        res, pos = [], 0
        for m in COLOR_MARK.finditer(line):
            res.append(_annotate_segment(line[pos:m.start()]))
            res.append(m.group(0))
            pos = m.end()
        res.append(_annotate_segment(line[pos:]))
        out.append("".join(res))
    return "\n".join(out)


def safe_name(s):
    s = re.sub(r'[\\/:*?"<>|\r\n]+', " ", s or "").strip()
    return (s[:80] or "note")


def main():
    ap = argparse.ArgumentParser(description="mp3-to-md markdown -> website-format note (API)")
    ap.add_argument("input", help="markdown file from mp3-to-md")
    ap.add_argument("--platform", default="mixed", help="sub-folder under notes/ (e.g. douyin)")
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT), help="notes root (default: ../notes)")
    ap.add_argument("--template", default=DEFAULT_TEMPLATE, help="prompt template name or .md path")
    ap.add_argument("--meta", default=None, help="JSON file with metadata")
    for k in META_KEYS:
        ap.add_argument(f"--{k}", default=None)
    args = ap.parse_args()

    src = Path(args.input)
    if not src.is_file():
        raise SystemExit(f"input not found: {src}")
    text = src.read_text(encoding="utf-8").strip()
    if not text:
        raise SystemExit("input is empty")

    meta = {"title": src.stem, "author": "", "source": "", "date": "", "duration": "", "description": ""}
    meta["platform"] = PLATFORM_LABELS.get(args.platform, args.platform)
    if args.meta:
        meta.update({k: v for k, v in json.loads(Path(args.meta).read_text(encoding="utf-8")).items() if k in META_KEYS + ("platform",)})
    for k in META_KEYS:
        v = getattr(args, k)
        if v is not None:
            meta[k] = v

    prompt = load_template(args.template)
    user_text = "元数据：\n" + json.dumps(meta, ensure_ascii=False) + "\n\n正文：\n" + text

    cfg = clean_api.load_config()
    if not cfg["api_key"]:
        raise SystemExit("no API key: see ../mp3-to-md/config.ini or CLEAN_API_* env vars")

    print(f"[to_note] {src.name} -> template={args.template} model={cfg['model']}", file=sys.stderr)
    result = clean_api.call_api(user_text, prompt, cfg).strip()
    result = annotate_numbers(result)

    out_dir = Path(args.out_dir) / safe_name(args.platform)
    out_dir.mkdir(parents=True, exist_ok=True)
    dst = out_dir / (safe_name(meta["title"]) + ".md")
    dst.write_text(result + "\n", encoding="utf-8")
    print(f"[done] {dst} ({len(result)} chars)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
