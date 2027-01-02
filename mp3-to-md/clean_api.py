#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Clean / tidy a transcript with an OpenAI-compatible chat API.

Input : transcript.txt produced by transcribe_chunks.py  (`[start - end] text`
        lines), or any plain text / Markdown file.
Output: <stem>_cleaned.md next to the input (or in --out-dir).

The prompt is a template file, not built in — see the prompts/ directory.
  --template faithful   (default) keep the original wording, keep timestamps
  --template digest     optional key-points summary template
  --template path/to/any.md   use your own template
  --list-templates      show the available templates

Configuration (API key etc.), env vars take priority over config.ini:
  CLEAN_API_KEY    / OPENAI_API_KEY
  CLEAN_API_BASE   / OPENAI_BASE_URL   (default https://api.minimaxi.com/v1)
  CLEAN_API_MODEL  / OPENAI_MODEL      (default MiniMax-M3)
config.ini (next to this script, git-ignored):
  [api]
  api_key = ...
  base_url = https://api.minimaxi.com/v1
  model = MiniMax-M3
  stream = yes
  temperature = 0.3
  max_tokens = 32768

Usage:
  python3 clean_api.py transcript.txt
  python3 clean_api.py out/transcript.txt --template digest --out-dir notes/
  python3 clean_api.py some-dir/            # every .txt in the directory
"""

import argparse
import configparser
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROMPTS_DIR = HERE / "prompts"
CONFIG_PATH = HERE / "config.ini"
DEFAULT_SUFFIX = "_cleaned.md"
DEFAULT_BASE = "https://api.minimaxi.com/v1"
DEFAULT_MODEL = "MiniMax-M3"
REQUEST_TIMEOUT = 600
DEFAULT_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


# ---------------- 配置 ----------------
def _truthy(v):
    return str(v).strip().lower() in ("yes", "true", "1", "on")


def _read_provider(sec, defaults):
    """Parse one provider section ([api]/[minimax] or [fallback]) into a provider dict."""
    p = {
        "api_key": sec.get("api_key", "").strip(),
        "base_url": sec.get("base_url", "").strip() or defaults["base_url"],
        "model": sec.get("model", "").strip() or defaults["model"],
        "stream": _truthy(sec.get("stream", "yes" if defaults["stream"] else "no")),
        "temperature": float(sec["temperature"]) if sec.get("temperature") else defaults["temperature"],
        "max_tokens": int(sec["max_tokens"]) if sec.get("max_tokens") else defaults["max_tokens"],
        "headers": {},
        "think": _truthy(sec.get("think", "no")),
        "extra": {},
    }
    for key in ("extra_headers", "extra"):
        raw = sec.get(key, "").strip()
        if raw:
            try:
                val = json.loads(raw)
            except json.JSONDecodeError:
                raise SystemExit(f"config.ini: {key} is not valid JSON")
            if key == "extra_headers":
                p["headers"].update(val)
            else:
                p["extra"] = val
    oc_session = sec.get("x_opencode_session", "").strip()
    if oc_session:
        p["headers"]["x-opencode-session"] = oc_session
    return p


def _fallback_sections(cp):
    """兜底 provider 段，按尝试顺序：[fallback]、[fallback2]、[fallback3] …"""
    sections = [cp["fallback"]] if cp.has_section("fallback") else []
    numbered = []
    for name in cp.sections():
        m = re.fullmatch(r"fallback[_-]?(\d+)", name)
        if m:
            numbered.append((int(m.group(1)), cp[name]))
    sections.extend(sec for _, sec in sorted(numbered))
    return sections


def load_config():
    """env > config.ini > 默认值"""
    cfg = {
        "api_key": "",
        "base_url": DEFAULT_BASE,
        "model": DEFAULT_MODEL,
        "stream": True,
        "temperature": 0.3,
        "max_tokens": 32768,
        "headers": {},
        "think": False,   # MiniMax: thinking disabled by default (fast; huge <think> on noisy ASR otherwise)
        "extra": {},      # extra payload fields merged into the request body (fallback providers)
        "fallbacks": [],  # optional [fallback], [fallback2], ... providers: tried in order when the primary call fails
    }
    if CONFIG_PATH.exists():
        cp = configparser.ConfigParser()
        cp.read(CONFIG_PATH, encoding="utf-8")
        sec = cp["api"] if cp.has_section("api") else (cp["minimax"] if cp.has_section("minimax") else None)
        base = {k: cfg[k] for k in ("base_url", "model", "stream", "temperature", "max_tokens")}
        if sec is not None:
            cfg.update(_read_provider(sec, base))
        # 兜底模型（可选）：主模型调用失败（如 MiniMax 422 input new_sensitive）时依次尝试
        fb_defaults = {**base, "base_url": "", "model": "", "stream": False, "max_tokens": 8192}
        for fb_sec in _fallback_sections(cp):
            fb = _read_provider(fb_sec, fb_defaults)
            if fb["api_key"] and fb["base_url"] and fb["model"]:
                cfg["fallbacks"].append(fb)

    for key in ("CLEAN_API_KEY", "OPENAI_API_KEY", "MINIMAX_API_KEY"):
        if os.environ.get(key, "").strip():
            cfg["api_key"] = os.environ[key].strip()
            break
    for key in ("CLEAN_API_BASE", "OPENAI_BASE_URL"):
        if os.environ.get(key, "").strip():
            cfg["base_url"] = os.environ[key].strip()
            break
    for key in ("CLEAN_API_MODEL", "OPENAI_MODEL"):
        if os.environ.get(key, "").strip():
            cfg["model"] = os.environ[key].strip()
            break
    if os.environ.get("CLEAN_API_HEADERS", "").strip():
        try:
            cfg["headers"].update(json.loads(os.environ["CLEAN_API_HEADERS"]))
        except json.JSONDecodeError:
            raise SystemExit("CLEAN_API_HEADERS is not valid JSON")
    if os.environ.get("CLEAN_OPENCODE_SESSION", "").strip():
        cfg["headers"]["x-opencode-session"] = os.environ["CLEAN_OPENCODE_SESSION"].strip()
    if _truthy(os.environ.get("CLEAN_THINK", "")):
        cfg["think"] = True
    return cfg


# ---------------- 模板 ----------------
def list_templates():
    out = []
    if PROMPTS_DIR.is_dir():
        for p in sorted(PROMPTS_DIR.glob("*.md")):
            first = ""
            for line in p.read_text(encoding="utf-8").splitlines():
                s = line.strip()
                if s and not s.startswith("#"):
                    first = s
                    break
            out.append((p.stem, first))
    return out


def load_template(name):
    """name 是 prompts/ 下的文件名（不含 .md），或是一个 .md 路径。"""
    p = Path(name)
    if p.suffix == ".md" and p.is_file():
        return p, p.read_text(encoding="utf-8")
    candidate = PROMPTS_DIR / f"{name}.md"
    if not candidate.is_file():
        names = ", ".join(n for n, _ in list_templates()) or "(none)"
        raise SystemExit(f"unknown template '{name}'. available: {names}")
    return candidate, candidate.read_text(encoding="utf-8")


# ---------------- 调用 API ----------------
THINK_OPEN = '<think>'
THINK_CLOSE = '</think>'


class ThinkFilter:
    """Drop <think>...</think> blocks from a streaming delta stream."""

    OPEN = "<think>"
    CLOSE = "</think>"

    def __init__(self):
        self.in_think = False
        self.buf = ""

    def feed(self, delta):
        out = []
        self.buf += delta
        while self.buf:
            tag = self.CLOSE if self.in_think else self.OPEN
            idx = self.buf.find(tag)
            if idx == -1:
                keep = len(tag) - 1
                if len(self.buf) > keep:
                    safe = self.buf[:-keep] if keep > 0 else self.buf
                    if not self.in_think:
                        out.append(safe)
                    self.buf = self.buf[-keep:] if keep > 0 else ""
                break
            if self.in_think:
                self.buf = self.buf[idx + len(tag):]
                self.in_think = False
            else:
                out.append(self.buf[:idx])
                self.buf = self.buf[idx + len(tag):]
                self.in_think = True
        return "".join(out)

    def flush(self):
        if self.in_think:
            self.buf = ""
            return ""
        out, self.buf = self.buf, ""
        return out


def _is_minimax(cfg):
    return "minimax" in str(cfg.get("base_url", "")).lower() or str(cfg.get("model", "")).lower().startswith("minimax")


_primary_down = False  # 主模型在本进程里失败过：后面的调用直接用兜底（多 chunk 时不再每块先等主模型超时）


def _provider_name(p):
    """日志用短名：模型名 + base_url 里的 Cloudflare account id 前缀（有的话）。"""
    name = p.get("model") or "?"
    m = re.search(r"/accounts/([^/]+)", p.get("base_url", ""))
    if m:
        name += f"@{m.group(1)[:8]}"
    return name


def call_api(text, system_prompt, cfg):
    global _primary_down
    fbs = cfg.get("fallbacks") or []
    if fbs and _primary_down:
        return _call_fallbacks(text, system_prompt, fbs)
    try:
        out = _call_provider(text, system_prompt, cfg)
    except OSError as e:  # URLError/HTTPError and read timeouts (TimeoutError / ConnectionError) are OSError
        if not fbs:
            raise
        print(f"[clean_api] {_provider_name(cfg)} failed ({getattr(e, 'code', e)}); "
              f"fallback -> {_provider_name(fbs[0])}", file=sys.stderr, flush=True)
        _primary_down = True
        return _call_fallbacks(text, system_prompt, fbs)
    if fbs and not out.strip():
        print(f"[clean_api] {_provider_name(cfg)} returned an empty reply; "
              f"fallback -> {_provider_name(fbs[0])}", file=sys.stderr, flush=True)
        return _call_fallbacks(text, system_prompt, fbs)
    return out


def _call_fallbacks(text, system_prompt, fbs):
    """依次尝试兜底 provider：抛 OSError 或回复为空就换下一个；都失败则抛最后一个错误/返回最后的空回复。
    成功的那个挪到列表最前，本进程后续调用优先用它（如第一个账号 429 额度用完后不再每次都先撞它）。"""
    for i, fb in enumerate(fbs):
        last = i == len(fbs) - 1
        try:
            out = _call_provider(text, system_prompt, fb)
        except OSError as e:
            if last:
                raise
            print(f"[clean_api] fallback {_provider_name(fb)} failed ({getattr(e, 'code', e)}); "
                  f"next -> {_provider_name(fbs[i + 1])}", file=sys.stderr, flush=True)
            continue
        if out.strip() or last:
            if i:
                fbs.insert(0, fbs.pop(i))
            return out
        print(f"[clean_api] fallback {_provider_name(fb)} returned an empty reply; "
              f"next -> {_provider_name(fbs[i + 1])}", file=sys.stderr, flush=True)


def _call_provider(text, system_prompt, cfg):
    url = cfg["base_url"].rstrip("/") + "/chat/completions"
    payload = {
        "model": cfg["model"],
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": text},
        ],
        "max_tokens": cfg["max_tokens"],
        "temperature": cfg["temperature"],
        "stream": cfg["stream"],
    }
    if cfg["stream"]:
        payload["stream_options"] = {"include_usage": True}
    if not cfg.get("think", False) and _is_minimax(cfg):
        payload["thinking"] = {"type": "disabled"}   # MiniMax-specific; don't send to other providers
    if cfg.get("extra"):
        payload.update(cfg["extra"])
    headers = {
        "Authorization": f"Bearer {cfg['api_key']}",
        "Content-Type": "application/json",
        "User-Agent": DEFAULT_UA,
    }
    headers.update(cfg.get("headers") or {})
    if cfg["stream"]:
        headers["Accept"] = "text/event-stream"
    req = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                                 headers=headers, method="POST")

    if cfg["stream"]:
        return _stream(req)
    return _nonstream(req)


def _stream(req):
    parts, tf = [], ThinkFilter()
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
        for raw in resp:
            line = raw.decode("utf-8", "ignore").rstrip("\r\n")
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                chunk = json.loads(data)
            except json.JSONDecodeError:
                continue
            for choice in chunk.get("choices", []):
                delta = (choice.get("delta") or {}).get("content", "")
                if delta:
                    out = tf.feed(delta)
                    if out:
                        parts.append(out)
                        sys.stdout.write(out)
                        sys.stdout.flush()
    rest = tf.flush()
    if rest:
        parts.append(rest)
        sys.stdout.write(rest)
    print()
    return "".join(parts)


def _nonstream(req):
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    content = body["choices"][0]["message"].get("content") or ""
    content = re.sub(re.escape(THINK_OPEN) + ".*?" + re.escape(THINK_CLOSE), "", content, flags=re.DOTALL)
    content = re.sub(re.escape(THINK_OPEN) + ".*$", "", content, flags=re.DOTALL)
    return content.strip()


def split_chunks(text, limit):
    """Split long input into chunks at timestamp/heading block boundaries.

    MiniMax-M3 spends a lot of its max_tokens budget on <think>; a 6k-char
    transcript can exhaust it without ever writing the answer. Cleaning in
    ~2-3k-char chunks keeps each call fast and bounded.
    """
    if not limit or len(text) <= limit:
        return [text]
    blocks, cur = [], []
    for ln in text.splitlines():
        if (ln.startswith("## ") or ln.startswith("[")) and cur:
            blocks.append("\n".join(cur))
            cur = []
        cur.append(ln)
    if cur:
        blocks.append("\n".join(cur))
    chunks, buf = [], ""
    for b in blocks:
        if buf and len(buf) + 1 + len(b) > limit:
            chunks.append(buf)
            buf = b
        else:
            buf = buf + ("\n" if buf else "") + b
    if buf:
        chunks.append(buf)
    return chunks or [text]


# ---------------- 主流程 ----------------
def collect_inputs(target):
    p = Path(target)
    if p.is_file():
        return [p]
    if p.is_dir():
        return sorted(x for x in p.glob("*.txt") if x.is_file())
    raise SystemExit(f"path not found: {target}")


def main():
    ap = argparse.ArgumentParser(description="Clean/tidy a transcript with an OpenAI-compatible chat API")
    ap.add_argument("target", nargs="?", help="transcript.txt / a directory of .txt / omit to use ./transcript.txt")
    ap.add_argument("--template", default="faithful", help="prompt template: a name in prompts/ or a .md path (default: faithful)")
    ap.add_argument("--out-dir", default=None, help="output directory (default: next to the input file)")
    ap.add_argument("--suffix", default=DEFAULT_SUFFIX, help=f"output suffix (default: {DEFAULT_SUFFIX})")
    ap.add_argument("--model", default=None, help="override model")
    ap.add_argument("--api-base", default=None, help="override OpenAI-compatible base URL")
    ap.add_argument("--temperature", type=float, default=None)
    ap.add_argument("--max-tokens", type=int, default=None)
    ap.add_argument("--no-stream", action="store_true", help="disable streaming")
    ap.add_argument("--think", action="store_true", help="let the model think (default: thinking disabled)")
    ap.add_argument("--chunk-chars", type=int, default=2500,
                    help="split longer inputs into chunks of about this many chars, clean each, join (0 = off)")
    ap.add_argument("--header", action="append", default=[], metavar="NAME: VALUE", help="extra request header (repeatable)")
    ap.add_argument("--list-templates", action="store_true", help="list available templates and exit")
    args = ap.parse_args()

    if args.list_templates:
        for name, desc in list_templates():
            print(f"{name:12s} {desc}")
        return 0

    cfg = load_config()
    if args.model:
        cfg["model"] = args.model
    if args.api_base:
        cfg["base_url"] = args.api_base
    if args.temperature is not None:
        cfg["temperature"] = args.temperature
    if args.max_tokens:
        cfg["max_tokens"] = args.max_tokens
    if args.no_stream:
        cfg["stream"] = False
    if args.think:
        cfg["think"] = True
    for h in args.header:
        if ":" in h:
            k, v = h.split(":", 1)
            cfg["headers"][k.strip()] = v.strip()
    if not cfg["api_key"]:
        raise SystemExit("no API key: set CLEAN_API_KEY / OPENAI_API_KEY, or [api] api_key in config.ini "
                         "(copy config.ini.example)")

    template_path, system_prompt = load_template(args.template)
    print(f"[template] {template_path.name} | model={cfg['model']} | stream={cfg['stream']}", file=sys.stderr)

    target = args.target or "transcript.txt"
    inputs = collect_inputs(target)
    if not inputs:
        raise SystemExit(f"no .txt files found in {target}")
    out_dir = Path(args.out_dir) if args.out_dir else None
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)

    failed = 0
    for i, src in enumerate(inputs, 1):
        text = src.read_text(encoding="utf-8").strip()
        if not text:
            print(f"[{i}/{len(inputs)}] {src.name}: empty, skipped", file=sys.stderr)
            continue
        chunks = split_chunks(text, args.chunk_chars)
        print(f"[{i}/{len(inputs)}] {src.name} ({len(text)} chars, {len(chunks)} chunk(s))", file=sys.stderr)
        t0 = time.time()
        parts = []
        err = False
        for ci, chunk in enumerate(chunks, 1):
            if len(chunks) > 1:
                print(f"  [chunk {ci}/{len(chunks)}] {len(chunk)} chars", file=sys.stderr)
            try:
                part = call_api(chunk, system_prompt, cfg)
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", "ignore")
                print(f"\n[API error] HTTP {e.code}: {body[:500]}", file=sys.stderr)
                err = True
                break
            except urllib.error.URLError as e:
                print(f"\n[network error] {e.reason}", file=sys.stderr)
                err = True
                break
            if not part.strip():
                print(f"\n[empty result] chunk {ci}/{len(chunks)}: API returned no content", file=sys.stderr)
                err = True
                break
            parts.append(part.strip())
        if err:
            failed += 1
            continue
        result = "\n\n".join(parts)
        if not result.strip():
            print(f"\n[empty result] {src.name}: API returned no content", file=sys.stderr)
            failed += 1
            continue
        dst_dir = out_dir or src.parent
        dst = dst_dir / (src.stem + args.suffix)
        dst.write_text(result.strip() + "\n", encoding="utf-8")
        print(f"[done] {dst} ({len(result)} chars, {time.time() - t0:.1f}s)", file=sys.stderr)

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
