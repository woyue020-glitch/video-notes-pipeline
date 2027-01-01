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
import os
import re
import subprocess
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
    "weixin": "视频号", "zhihu": "知乎", "gzh": "微信公众号", "threads": "Threads", "x": "X", "xiaoyuzhou": "小宇宙", "mixed": "服务器文件",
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


# ---- deterministic colour annotation (no model) ----
NUM_BODY = r"(?<![\d.:])[0-9]+(?:\.[0-9]+)?(?:%|％|万|亿|千|元|块|美元|刀|倍|K|k|年|个月|天|小时|分钟|岁|人|次|个)?(?![\d.:])"
RISK_WORDS = (
    "千万别", "千万不要", "千万别信", "警惕", "风险", "骗局", "诈骗", "陷阱", "踩坑", "避坑",
    "误区", "警告", "切记", "上当", "被骗", "违法", "违规", "吃亏", "被坑", "忽悠",
    "割韭菜", "画饼", "套路", "雷区", "红线", "底线", "危险", "小心", "慎重", "谨慎",
    "忌讳", "坑人", "亏损", "亏钱", "赔钱", "失败", "被拒", "代价", "后悔", "反噬",
)
ACTION_VERBS = (
    "拉黑", "举报", "投递", "面试", "筛选", "谈判", "避开", "复盘", "压缩", "争取",
    "拒绝", "拆解", "拆开", "模仿", "复制", "练习", "训练", "学习", "读书", "阅读",
    "写作", "拍摄", "剪辑", "发布", "运营", "涨粉", "变现", "带货", "直播", "创作",
    "砍掉", "聚焦", "规划", "记录", "记账", "对比", "比价", "验证", "测试", "观察",
    "分析", "总结", "反思", "整理", "收集", "沟通", "汇报", "申请", "报名", "应聘",
    "坚持", "培养", "养成", "戒掉", "打卡", "监督", "奖励",
    "转行", "跳槽", "涨薪", "谈薪", "砍价", "存钱", "攒钱", "省钱", "花钱", "攒下",
    "存下", "止损", "投资", "理财", "定投", "复利", "还清", "借债", "借钱", "赚钱",
    "花钱", "试错", "试水", "上线", "交付", "合作", "成交", "签单",
)
KEY_WORDS = (
    "关键", "本质", "核心", "一定要", "真正", "结论", "重点", "秘诀", "区别", "记住",
    "最", "为什么", "怎么", "如何", "方法", "步骤", "原因", "结果", "导致", "因为",
    "所以", "但是", "然而", "不过", "意味着", "说明", "总结", "一句话", "说白了",
    "换句话说", "重点是", "关键是", "最重要的是", "第一条", "第二条", "建议", "经验",
    "教训", "提醒", "秘密", "真相", "现实", "事实", "规律", "原则", "逻辑", "前提",
    "误区", "技巧", "套路", "代价", "风险",
)


def _alt(words):
    return "|".join(re.escape(w) for w in sorted(set(words), key=len, reverse=True))


ANNOTATE_RE = re.compile(
    f"(?P<r>{_alt(RISK_WORDS)})|(?P<v>{_alt(ACTION_VERBS)})|(?P<n>{NUM_BODY})"
)


def _annotate_plain(seg):
    def rep(m):
        if m.group("r") is not None:
            return "{r:" + m.group("r") + "}"
        if m.group("v") is not None:
            return "{v:" + m.group("v") + "}"
        return "{n:" + m.group("n") + "}"
    return ANNOTATE_RE.sub(rep, seg)


def _sentence_score(s):
    sc = 0
    if re.search(NUM_BODY, s):
        sc += 2
    if any(w in s for w in RISK_WORDS):
        sc += 2
    if any(w in s for w in KEY_WORDS):
        sc += 1
    if 8 <= len(s) <= 40:
        sc += 1
    return sc


def _annotate_line(line, highlight_idx=None):
    parts = [p for p in re.split(r"(?<=[。！？!?])", line) if p]
    out = []
    for pi, part in enumerate(parts):
        if highlight_idx is not None and pi == highlight_idx:
            core = part.strip()
            lead = part[: len(part) - len(part.lstrip())]
            out.append(lead + "==" + core + "==")
        else:
            out.append(_annotate_plain(part))
    return "".join(out)


PROTECT_RE = re.compile(r"!?\[[^\]\n]*\]\([^)\n]*\)|`[^`\n]*`|https?://[^\s)\]>]+")


def annotate_rules(text):
    """Add ==重点== / {v:动词} / {n:数字} / {r:风险} with plain rules (no model).

    Per `##` section: highlight the single best sentence (score from numbers,
    risk words, key words, length); annotate risk words, action verbs and
    numbers elsewhere in the section's lines. Headings and frontmatter are kept.
    """
    saved = {}

    def _prot(m):
        k = chr(0xE000 + len(saved))
        saved[k] = m.group(0)
        return k

    text = PROTECT_RE.sub(_prot, text)
    lines = text.splitlines()
    out = []
    in_front = False
    section = []  # indices into `lines` for the current section body

    def flush_section():
        if not section:
            return
        cands = []
        for li in section:
            parts = [p for p in re.split(r"(?<=[。！？!?])", lines[li]) if p]
            for pi, part in enumerate(parts):
                core = part.strip()
                if not (6 <= len(core) <= 50) or "=" in core or "{" in core or "}" in core:
                    continue
                sc = _sentence_score(core)
                if sc >= 3:
                    cands.append((sc, -abs(len(core) - 22), li, pi))
        best = max(cands)[2:] if cands else None
        for li in section:
            hl = best[1] if best and best[0] == li else None
            out.append(_annotate_line(lines[li], hl))
        section.clear()

    for idx, line in enumerate(lines):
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
            flush_section()
            out.append(line)
            continue
        if not line.strip():
            out.append(line)
            continue
        section.append(idx)
    flush_section()
    res = "\n".join(out)
    for k, v in saved.items():
        res = res.replace(k, v)
    return res


def classify_speakers(text, cfg):
    """Small LLM call: monologue vs dialogue/multi + speaker names."""
    try:
        prompt = load_template("speakers")
    except SystemExit:
        return "monologue", []
    try:
        out = clean_api.call_api(text[:8000], prompt, cfg).strip()
        m = re.search(r"\{.*\}", out, re.S)
        d = json.loads(m.group(0)) if m else {}
    except Exception as e:  # noqa: BLE001
        print(f"[speakers] classify failed ({e}); treating as monologue", file=sys.stderr)
        return "monologue", []
    mode = d.get("mode") if d.get("mode") in ("monologue", "dialogue", "multi") else "monologue"
    sp = [str(x).strip()[:20] for x in (d.get("speakers") or []) if str(x).strip()][:4]
    if mode == "monologue":
        sp = []
    elif len(sp) < 2:
        return "monologue", []
    return mode, sp


WHISPER_PY = Path("/data/home/whisper-venv/bin/python")
DIARIZE_PY = MP3_TO_MD / "diarize.py"


HEAD_RE = re.compile(r"^## (\d+:\d\d)\s*[-–—]\s*(\d+:\d\d)", re.M)


def _turns_key(m):
    return m.group(1) + "–" + m.group(2)


def _t2s(x):
    a, b = [int(v) for v in x.split(":")]
    return a * 60 + b


def diarize_sections(audio, text, num_speakers):
    """Run diarization on the audio and label each `## mm:ss–mm:ss` section.

    Each turn gets `seq`: the speaker sequence inside that section as
    "A9.2 B12.3 A5.1" (letter + seconds, consecutive runs of the same
    speaker merged), ordered by start time.
    """
    py = WHISPER_PY if WHISPER_PY.exists() else Path(sys.executable)
    outj = Path(audio).with_suffix(".diar.json")

    def _cache_valid():
        try:
            d0 = json.loads(outj.read_text(encoding="utf-8"))
            if not d0.get("segments"):
                return False
            if "num_clusters_requested" in d0:
                return (d0.get("num_clusters_requested") == num_speakers
                        and d0.get("audio_bytes") == os.path.getsize(audio))
            # legacy cache (before those fields existed): compare the speaker count
            return d0.get("num_speakers") == num_speakers
        except (OSError, json.JSONDecodeError):
            return False

    if outj.exists() and _cache_valid():
        print(f"[diarize] reuse cached {outj.name}", file=sys.stderr)
    else:
        try:
            r = subprocess.run(
                [str(py), str(DIARIZE_PY), str(audio), str(outj), "--num-speakers", str(num_speakers)],
                capture_output=True, text=True, timeout=1800)
        except Exception as e:  # noqa: BLE001
            print(f"[diarize] failed: {e}", file=sys.stderr)
            return None
        if r.returncode != 0 or not outj.exists():
            print(f"[diarize] skipped: {(r.stderr or '').strip()[-200:]}", file=sys.stderr)
            return None
        print(f"[diarize] {(r.stderr or '').strip().splitlines()[-1] if (r.stderr or '').strip() else 'ok'}",
              file=sys.stderr)
    try:
        d = json.loads(outj.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    segs = d.get("segments") or []
    turns = []
    for m in HEAD_RE.finditer(text):
        a, b = _t2s(m.group(1)), _t2s(m.group(2))
        runs = []  # [label, seconds] in time order
        for sg in segs:
            o = min(b, sg["end"]) - max(a, sg["start"])
            if o <= 0:
                continue
            lab = sg["label"]
            if runs and runs[-1][0] == lab:
                runs[-1][1] += o
            else:
                runs.append([lab, o])
        # 声纹噪声会制造很多 1–2 秒的小碎片（A/B 乱跳）→ 丢掉 <1.5s 的碎片并合并相邻同人
        if len(runs) > 1:
            kept = [r for r in runs if r[1] >= 1.5]
            if not kept:
                kept = [r for r in runs if r[1] >= 0.8] or runs
            merged = []
            for lab, sec in kept:
                if merged and merged[-1][0] == lab:
                    merged[-1][1] += sec
                else:
                    merged.append([lab, sec])
            runs = merged
        if not runs:
            continue
        sv = max(runs, key=lambda r: r[1])
        seq = " ".join(f"{lab}{sec:.1f}" for lab, sec in runs)
        turns.append({"t": _turns_key(m), "s": sv[0], "seq": seq})
    return turns or None


def build_letter_digest(text, turns, max_sections=16):
    """Compact digest: per section heading -> [main speaker] seq=... + first ~240 chars.
    For long notes only a sample of sections (first 3 + evenly spaced)."""
    by_t = {x["t"]: x for x in turns}
    blocks, cur = [], []
    for line in text.splitlines():
        m = HEAD_RE.match(line)
        if m:
            if cur:
                blocks.append("\n".join(cur))
            t = _turns_key(m)
            x = by_t.get(t)
            tag = f"[{x['s']}] seq={x['seq']}" if x else "[?]"
            cur = [f"## {t} {tag}"]
        elif cur and line.strip() and len("\n".join(cur)) < 300:
            cur.append(line[:200])
    if cur:
        blocks.append("\n".join(cur))
    if len(blocks) > max_sections:
        n = len(blocks)
        idx = sorted(set([0, 1, 2] + [round(i * (n - 1) / (max_sections - 3)) for i in range(max_sections - 2)]))
        blocks = [blocks[k] for k in idx if k < n]
    return "\n\n".join(blocks)


def map_letters_to_names(text, turns, cfg):
    """Ask the model which name each diarization letter belongs to."""
    try:
        prompt = load_template("speakers_map")
    except SystemExit:
        return {}
    digest = build_letter_digest(text, turns)
    try:
        out = clean_api.call_api(digest, prompt, cfg).strip()
        m = re.search(r"\{.*\}", out, re.S)
        d = json.loads(m.group(0)) if m else {}
    except Exception as e:  # noqa: BLE001
        print(f"[map] failed: {e}", file=sys.stderr)
        return {}
    return {str(k).strip().upper(): str(v).strip() for k, v in d.items() if str(v).strip()}


def inject_speakers_fm(result, mode, speakers):
    """Add layout/speakers to the frontmatter (deterministic, not model-made)."""
    if not speakers or not result.startswith("---"):
        return result
    i = result.find("\n---", 3)
    if i == -1:
        return result
    add = "\nlayout: dialogue\nspeakers: " + json.dumps(speakers, ensure_ascii=False)
    return result[:i] + add + result[i:]


def normalize_speaker_tags(text):
    """Fix malformed { s: Name } / {s:Name：} / {s:Name:} -> {s:Name}."""
    text = re.sub(r"\{\s*s\s*:\s*([^{}\n]+?)\s*\}",
                  lambda m: "{s:" + re.sub(r"[:：]\s*$", "", m.group(1)).strip() + "}", text)
    return re.sub(r"\{s:([^{}\n:：]+)[:：]\}", r"{s:\1}", text)


def fix_dialogue_blank_lines(text):
    """Put a blank line before every `{s:…}` turn so markdown keeps turns apart."""
    out = []
    for line in text.splitlines():
        if line.lstrip().startswith("{s:") and out and out[-1].strip() != "" and not out[-1].lstrip().startswith("#"):
            out.append("")
        out.append(line)
    return "\n".join(out)


def merge_duplicate_dialogue_turns(text):
    """Drop a turn line that repeats the previous turn's exact text under another speaker
    (the model padding turns to satisfy a noisy diarization seq), and collapse 3+ blank lines."""
    out = []
    prev_body = None
    for line in text.splitlines():
        s = line.strip()
        m = re.match(r"^\{s:([^}]*)\}[:：]?\s*(.*)$", s)
        if m:
            body = m.group(2).strip()
            # 只把「整句被复制给两个说话人」当噪声；「对。」「嗯。」这类短插话可由两人各说一次
            if prev_body is not None and body and body == prev_body and len(body) > 8:
                while out and out[-1].strip() == "":
                    out.pop()
                continue
            prev_body = body
            out.append(line)
        else:
            if s:
                prev_body = None
            if s.startswith("## ") and out and out[-1].strip() != "":
                out.append("")
            out.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out))


def apply_corrections(text):
    """Deterministic pre-corrections from corrections.txt (`wrong => right`)."""
    f = HERE / "corrections.txt"
    if not f.is_file():
        return text
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=>" not in line:
            continue
        wrong, right = [x.strip() for x in line.split("=>", 1)]
        if wrong:
            text = text.replace(wrong, right)
    return text


def safe_name(s):
    s = re.sub(r'[\\/:*?"<>|\r\n]+', " ", s or "").strip()
    return (s[:80] or "note")


CHUNK_LIMIT = 6000
DESCRIBE_PROMPT = ("下面是一篇视频笔记的开头。请用一句 30 字以内的话概括这个视频讲了什么，"
                   "直接输出这句话，不要引号、不要解释。")


def _summary_input(body):
    """Plain-text body for the summary call (strip colour markup, keep speaker names)."""
    s = re.sub(r"\{s:([^}]*)\}", r"\1：", body)
    s = re.sub(r"==([^=\n]+?)==", r"\1", s)
    s = re.sub(r"\{(?:v|n|r):([^{}\n]+?)\}", r"\1", s)
    return s


def _aux_call(template, label, body, cfg):
    """One small model call (summary / mindmap); an empty result is retried once."""
    try:
        prompt = load_template(template)
    except SystemExit:
        return ""
    for attempt in (1, 2):
        try:
            out = clean_api.call_api(_summary_input(body), prompt, cfg).strip()
        except Exception as e:  # noqa: BLE001
            print(f"[{label}] failed ({e}); skipped", file=sys.stderr)
            return ""
        out = re.sub(r"^```[a-zA-Z]*\n", "", out)
        out = re.sub(r"\n```$", "", out).strip()
        if out:
            return out
        if attempt == 1:
            print(f"[{label}] empty result; retrying once", file=sys.stderr)
    print(f"[{label}] empty result; skipped", file=sys.stderr)
    return ""


def make_summary(body, cfg):
    """Syllogism-style summary (prompts/summary.md); empty string on failure."""
    return _aux_call("summary", "summary", body, cfg)


def make_mindmap(body, cfg):
    """Argument-structure outline (prompts/mindmap.md) for markmap; '' on failure."""
    return _aux_call("mindmap", "mindmap", body, cfg)


def inject_mindmap_fm(result, mindmap):
    """Insert a YAML block scalar `mindmap: |` at the end of the frontmatter."""
    if not mindmap or not result.startswith("---"):
        return result
    i = result.find("\n---", 3)
    if i == -1:
        return result
    lines = [("  " + ln.rstrip()) if ln.strip() else "" for ln in mindmap.splitlines()]
    block = "\nmindmap: |\n" + "\n".join(lines)
    return result[:i] + block + result[i:]


def inject_summary_fm(result, summary):
    """Insert a YAML block scalar `summary: |` at the end of the frontmatter."""
    if not summary or not result.startswith("---"):
        return result
    i = result.find("\n---", 3)
    if i == -1:
        return result
    lines = [("  " + ln.rstrip()) if ln.strip() else "" for ln in summary.splitlines()]
    block = "\nsummary: |\n" + "\n".join(lines)
    return result[:i] + block + result[i:]


def _strip_frontmatter(s):
    if s.startswith("---"):
        i = s.find("\n---", 3)
        if i != -1:
            j = s.find("\n", i + 1)
            if j != -1:
                return s[j + 1:].lstrip("\n")
    return s


def chunk_sections(text, limit):
    parts = re.split(r"(?=^## )", text, flags=re.M)
    chunks, cur = [], ""
    for part in parts:
        if cur and len(cur) + len(part) > limit:
            chunks.append(cur)
            cur = part
        else:
            cur += part
    if cur.strip():
        chunks.append(cur)
    return chunks or [text]


def describe(text, cfg):
    try:
        d = clean_api.call_api(text[:1500], DESCRIBE_PROMPT, cfg).strip().strip('"\u201c\u201d')
        return d.splitlines()[0][:60] if d else ""
    except Exception:  # noqa: BLE001
        return ""


def make_frontmatter(meta, description):
    def q(v):
        return json.dumps(str(v), ensure_ascii=False)
    lines = ["---"]
    for k in ("title", "author", "source", "date", "duration"):
        lines.append(f"{k}: {q(meta.get(k, ''))}")
    lines.append(f"description: {q(description)}")
    lines.append(f"platform: {q(meta.get('platform', ''))}")
    if meta.get("layout") == "dialogue":
        lines.append("layout: dialogue")
        lines.append("speakers: " + json.dumps(meta.get("speakers") or [], ensure_ascii=False))
    lines.append("---")
    return "\n".join(lines)


def format_chunked(text, meta, prompt, cfg):
    chunks = chunk_sections(text, CHUNK_LIMIT)
    print(f"[notes] chunked formatting: {len(chunks)} chunks", file=sys.stderr)
    out = []
    for i, ch in enumerate(chunks, 1):
        m = dict(meta)
        if meta.get("turns"):
            heads = {_turns_key(mm) for mm in HEAD_RE.finditer(ch)}
            m["turns"] = [t for t in meta["turns"] if t["t"] in heads]
        us = "元数据：\n" + json.dumps(m, ensure_ascii=False) + "\n\n正文：\n" + ch
        part = _strip_frontmatter(clean_api.call_api(us, prompt, cfg).strip())
        out.append(part)
        print(f"  [chunk {i}/{len(chunks)}] {len(ch)} chars -> {len(part)}", file=sys.stderr)
    desc = meta.get("description") or describe(text, cfg)
    fm = make_frontmatter({**meta, "description": desc}, desc)
    return fm + "\n\n" + "\n\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser(description="mp3-to-md markdown -> website-format note (API)")
    ap.add_argument("input", help="markdown file from mp3-to-md")
    ap.add_argument("--platform", default="mixed", help="sub-folder under notes/ (e.g. douyin)")
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT), help="notes root (default: ../notes)")
    ap.add_argument("--template", default=DEFAULT_TEMPLATE, help="prompt template name or .md path")
    ap.add_argument("--meta", default=None, help="JSON file with metadata")
    ap.add_argument("--audio", default=None, help="audio file for speaker diarization (optional)")
    ap.add_argument("--no-summary", action="store_true", help="skip the syllogism summary (frontmatter summary:)")
    ap.add_argument("--no-mindmap", action="store_true", help="skip the argument mindmap outline (frontmatter mindmap:)")
    ap.add_argument("--comments", default=None, help="JSON {text, replies:[{author,likes,text}]} -> append '## 高赞评论对比' section")
    for k in META_KEYS:
        ap.add_argument(f"--{k}", default=None)
    args = ap.parse_args()

    src = Path(args.input)
    if not src.is_file():
        raise SystemExit(f"input not found: {src}")
    text = src.read_text(encoding="utf-8").strip()
    if not text:
        raise SystemExit("input is empty")
    text = apply_corrections(text)

    meta = {"title": src.stem, "author": "", "source": "", "date": "", "duration": "", "description": ""}
    meta["platform"] = PLATFORM_LABELS.get(args.platform, args.platform)
    if args.meta:
        meta.update({k: v for k, v in json.loads(Path(args.meta).read_text(encoding="utf-8")).items() if k in META_KEYS + ("platform",)})
    for k in META_KEYS:
        v = getattr(args, k)
        if v is not None:
            meta[k] = v
    cfg = clean_api.load_config()
    if not cfg["api_key"]:
        raise SystemExit("no API key: see ../mp3-to-md/config.ini or CLEAN_API_* env vars")

    # 1) speaker structure (monologue vs dialogue) — small separate call
    mode, speakers = classify_speakers(text, cfg)
    print(f"[speakers] mode={mode} speakers={speakers}", file=sys.stderr)
    if speakers:
        meta["speakers"] = speakers
        meta["layout"] = "dialogue"
        if args.audio:
            turns = diarize_sections(args.audio, text, len(speakers))
            if turns:
                letters = sorted({ch for x in turns for ch in re.findall(r"[A-Z]", x["seq"])})
                mapping = map_letters_to_names(text, turns, cfg)
                # keep only plausible names: generic 说话人X, or the name really occurs in the text
                mapping = {k: v for k, v in mapping.items()
                           if k in letters and (v.startswith("说话人") or v in text)}
                if len(mapping) < len(letters):
                    # fallback: zip letters with the classify_speakers names (ordered by speaking time)
                    mapping = {L: (speakers[i] if i < len(speakers) else f"说话人{L}")
                               for i, L in enumerate(letters)}
                meta["turns"] = turns
                meta["map"] = mapping
                meta["speakers"] = [mapping[L] for L in letters if L in mapping] or speakers
                print(f"[diarize] turns: {len(turns)} sections; map={mapping}", file=sys.stderr)

    prompt = load_template(args.template)
    print(f"[to_note] {src.name} -> template={args.template} model={cfg['model']} len={len(text)}", file=sys.stderr)
    if len(text) > CHUNK_LIMIT:
        result = format_chunked(text, meta, prompt, cfg)
    else:
        user_text = "元数据：\n" + json.dumps(meta, ensure_ascii=False) + "\n\n正文：\n" + text
        result = clean_api.call_api(user_text, prompt, cfg).strip()
        result = inject_speakers_fm(result, mode, meta.get("speakers") or speakers)
    result = normalize_speaker_tags(result)
    result = annotate_rules(result)
    result = fix_dialogue_blank_lines(result)
    result = merge_duplicate_dialogue_turns(result)
    if not args.no_summary:
        summ = make_summary(_strip_frontmatter(result), cfg)
        if summ:
            result = inject_summary_fm(result, summ)
            print(f"[summary] {len(summ)} chars", file=sys.stderr)
    if not args.no_mindmap:
        mm = make_mindmap(_strip_frontmatter(result), cfg)
        if mm:
            result = inject_mindmap_fm(result, mm)
            print(f"[mindmap] {len(mm)} chars", file=sys.stderr)

    # 标题兜底：frontmatter title 为空 / 纯数字 id（aweme_id 等）→ 用 description；再不行 作者｜日期
    head = result.split("\n---", 1)[0]

    def _fm_str(key):
        m = re.search(r"^" + key + r":\s*(.*?)\s*$", head, re.M)
        if not m:
            return ""
        raw = m.group(1).strip()
        try:
            return str(json.loads(raw)).strip()
        except Exception:  # noqa: BLE001
            return raw.strip('"').strip()

    cur_title = _fm_str("title")
    if (not cur_title) or re.fullmatch(r"\d{6,}", cur_title):
        new_title = _fm_str("description") or str(meta.get("description") or "").strip()
        if not new_title:
            base = str(meta.get("author") or "").strip() or "未命名笔记"
            day = str(meta.get("date") or "").strip()
            new_title = f"{base}｜{day}" if day else base
        result = re.sub(r"^title:.*$", "title: " + json.dumps(new_title, ensure_ascii=False),
                        result, count=1, flags=re.M)
        meta["title"] = new_title
        print(f"[title] fallback -> {new_title}", file=sys.stderr)
    else:
        meta["title"] = cur_title   # filename must follow the final frontmatter title

    if args.comments:
        try:
            cd = json.loads(Path(args.comments).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            cd = {}
        rs = cd.get("replies") or []
        if rs:
            lines = ["【帖子作者】" + str(cd.get("author") or ""), "【帖子正文】", str(cd.get("text") or "").strip(), "", "【高赞评论】"]
            for i, r in enumerate(rs[:20], 1):
                tag = "（作者本人）" if r.get("is_author") else ""
                lines.append(f"{i}. {r.get('author', '')}{tag}（{r.get('likes', 0)} 赞）：{r.get('text', '')}")
            cs = _aux_call("comments", "comments", "\n".join(lines), cfg)
            if cs:
                result = result.rstrip() + "\n\n## 高赞评论对比\n\n" + cs + "\n"
                print(f"[comments] {len(cs)} chars", file=sys.stderr)
        else:
            print("[comments] no replies in comments json; skipped", file=sys.stderr)

    out_dir = Path(args.out_dir) / safe_name(args.platform)
    out_dir.mkdir(parents=True, exist_ok=True)
    dst = out_dir / (safe_name(meta["title"]) + ".md")
    dst.write_text(result + "\n", encoding="utf-8")
    print(f"[done] {dst} ({len(result)} chars)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
