#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One-shot pipeline: link -> download -> transcribe -> clean -> note -> publish.

Usage:
  python3 run.py <url>
  python3 run.py <url> --no-publish        # stop before pushing to the site repo
  python3 run.py <url> --work-dir DIR      # default /data/home/pipeline-jobs/<id>

Supported links:
  Douyin         v.douyin.com/… / douyin.com/video/…
  Xiaohongshu    xhslink.com/… / xhslink.cn/… / xiaohongshu.com/…

Result: notes/<platform>/<title>.md in the working dir, copied into
/data/home/shipin-biji-repo/src/content/notes/ and pushed (auto-deploy).
"""

import argparse
import datetime
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DOUYIN_DIR = ROOT / "fetchers" / "douyin"
XHS_DIR = ROOT / "fetchers" / "xiaohongshu"
MP3_TO_MD = ROOT / "mp3-to-md"
MD_TO_NOTE = ROOT / "md-to-note"
WHISPER_PY = Path("/data/home/whisper-venv/bin/python")
WHISPER_MODEL = Path("/data/home/models/whisper-small")
SITE_REPO = Path("/data/home/shipin-biji-repo")
JOBS = Path("/data/home/pipeline-jobs")


def log(msg):
    print(f"\n=== {msg}", flush=True)


def run(cmd, cwd=None, timeout=None):
    print("$", " ".join(str(c) for c in cmd), flush=True)
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        sys.stderr.write((r.stderr or "")[-2000:] + "\n")
        raise SystemExit(f"command failed ({r.returncode}): {cmd[0]} {cmd[1] if len(cmd) > 1 else ''}")
    return r.stdout or ""


def run_stream(cmd, cwd=None, timeout=None):
    """Like run() but echoes each output line immediately (for live progress)."""
    print("$", " ".join(str(c) for c in cmd), flush=True)
    p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding="utf-8", errors="replace", bufsize=1)
    try:
        for line in p.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
        rc = p.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        raise SystemExit("command timed out")
    if rc != 0:
        raise SystemExit(f"command failed ({rc}): {cmd[0]}")
    return


def dur_seconds(s):
    try:
        m, sec = str(s).split(":")
        return int(m) * 60 + int(sec)
    except (ValueError, AttributeError):
        return 0


def detect(url):
    u = url.strip()
    if "douyin.com" in u:
        return "douyin"
    if "xhslink.com" in u or "xhslink.cn" in u or "xiaohongshu.com" in u:
        return "xiaohongshu"
    raise SystemExit(f"unsupported link: {u}")


def strip_tags(title):
    return re.sub(r"\s*#[^\s#]+.*$", "", title or "").strip()


def probe_duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True,
    ).stdout.strip()
    try:
        sec = int(round(float(out)))
    except ValueError:
        return ""
    m, s = divmod(sec, 60)
    return f"{m:02d}:{s:02d}"


def fetch_douyin(url, work):
    out = run(["node", "douyin_video_fetch.js", url, str(work)], cwd=DOUYIN_DIR, timeout=900)
    info = None
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("{") and '"aweme_id"' in line:
            info = json.loads(line)
    if not info:
        raise SystemExit("douyin fetch gave no metadata")
    files = list(work.glob("*.mp4"))
    if not files:
        raise SystemExit("douyin fetch gave no mp4")
    mp4 = files[0]
    # 不需要视频，只要音频：抽出 audio.mp3 后把 mp4 删掉
    audio = work / "audio.mp3"
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp4), "-vn", "-ac", "1", "-ar", "16000", str(audio)], timeout=1200)
    mp4.unlink()
    return audio, {
        "id": str(info["aweme_id"]),
        "title": strip_tags(info.get("title", "")),
        "author": info.get("author", ""),
        "source": info.get("link", url),
        "date": datetime.date.today().isoformat(),
    }


def fetch_xhs(url, work_arg):
    out = run(["node", "xhs_meta.js", url], cwd=XHS_DIR, timeout=300)
    meta = {}
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("{"):
            meta = json.loads(line)
    href = meta.get("href") or url
    m = re.search(r"(?:item|explore)/([0-9a-f]{24})", href)
    nid = m.group(1) if m else datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    work = work_arg or (JOBS / "xiaohongshu" / nid)
    work.mkdir(parents=True, exist_ok=True)
    mp3 = work / "audio.mp3"
    if mp3.is_file() and mp3.stat().st_size > 0:
        print("reuse existing audio:", mp3)
    else:
        run(["node", "xhs_fetch.js", url, str(mp3)], cwd=XHS_DIR, timeout=900)
    title = (meta.get("title") or "").strip()
    title = re.sub(r"\s*[-\u2013\u2014|]\s*(rednote|\u5c0f\u7ea2\u4e66)\s*$", "", title, flags=re.I).strip()
    if not title or "\u6caaICP\u5907" in title:
        title = (meta.get("desc") or "").strip()
    title = strip_tags(title) or nid
    date = datetime.date.today().isoformat()
    try:
        if meta.get("timeMs"):
            date = datetime.datetime.fromtimestamp(int(meta["timeMs"]) / 1000).date().isoformat()
    except (ValueError, OSError):
        pass
    return mp3, {
        "id": nid,
        "title": title,
        "author": meta.get("nickname") or "",
        "source": url,
        "date": date,
    }


def transcribe(media, out_dir, total=0):
    out_dir.mkdir(parents=True, exist_ok=True)
    py = WHISPER_PY if WHISPER_PY.exists() else Path(sys.executable)
    print(f"[transcribe] total={total}s", flush=True)
    run_stream([
        str(py), "transcribe_chunks.py",
        "--input", str(media),
        "--model", str(WHISPER_MODEL),
        "--output-dir", str(out_dir),
        "--language", "zh",
        "--chunk-seconds", "60",
    ], cwd=MP3_TO_MD, timeout=3600)
    return out_dir / "transcript.txt"


def clean(transcript):
    run([sys.executable, "clean_api.py", str(transcript), "--template", "faithful", "--no-stream"],
        cwd=MP3_TO_MD, timeout=1800)
    return transcript.with_name(transcript.stem + "_cleaned.md")


def make_note(cleaned, meta, platform, work):
    meta = dict(meta)
    meta.pop("id", None)
    meta.setdefault("description", "")
    meta_path = work / "meta.json"
    meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    notes_dir = work / "notes"
    run([sys.executable, "to_note.py", str(cleaned), "--platform", platform,
         "--meta", str(meta_path), "--out-dir", str(notes_dir)],
        cwd=MD_TO_NOTE, timeout=1800)
    files = sorted((notes_dir / platform).glob("*.md"))
    if not files:
        raise SystemExit("to_note gave no file")
    return files[-1]


def publish(note_md, title):
    target_dir = SITE_REPO / "src" / "content" / "notes"
    if not target_dir.is_dir():
        raise SystemExit(f"site repo not found: {SITE_REPO}")
    subprocess.run(["git", "pull", "--rebase", "-q", "origin", "main"], cwd=SITE_REPO,
                   capture_output=True, text=True)
    dst = target_dir / (title.replace("/", "-") + ".md")
    shutil.copy(note_md, dst)
    run(["git", "add", "src/content/notes"], cwd=SITE_REPO, timeout=120)
    st = subprocess.run(["git", "status", "--porcelain"], cwd=SITE_REPO, capture_output=True, text=True)
    if not st.stdout.strip():
        return dst  # already published, nothing changed
    msg = f"note: {title}\n\nCo-Authored-By: Claude Haiku 4.5 (1M context) <noreply@anthropic.com>"
    run(["git", "commit", "-q", "-m", msg], cwd=SITE_REPO, timeout=120)
    r = subprocess.run(["git", "push", "origin", "main"], cwd=SITE_REPO, capture_output=True, text=True)
    if r.returncode != 0:
        subprocess.run(["git", "pull", "--rebase", "-q", "origin", "main"], cwd=SITE_REPO,
                       capture_output=True, text=True)
        r = subprocess.run(["git", "push", "origin", "main"], cwd=SITE_REPO, capture_output=True, text=True)
        if r.returncode != 0:
            raise SystemExit("git push failed: " + (r.stderr or "")[-500:])
    return dst


def main():
    ap = argparse.ArgumentParser(description="link -> download -> transcribe -> clean -> note -> publish")
    ap.add_argument("url")
    ap.add_argument("--no-publish", action="store_true", help="do not push to the site repo")
    ap.add_argument("--work-dir", default=None)
    args = ap.parse_args()

    platform = detect(args.url)
    work_arg = Path(args.work_dir) if args.work_dir else None
    log(f"platform: {platform}")

    log("1/5 download")
    if platform == "douyin":
        work = work_arg or (JOBS / "douyin" / datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
        work.mkdir(parents=True, exist_ok=True)
        media, meta = fetch_douyin(args.url, work)
    else:
        # 小红书：work 目录固定为 JOBS/xiaohongshu/<note_id>；已有 audio.mp3 就直接复用，不再重复下载
        media, meta = fetch_xhs(args.url, work_arg)
        work = media.parent
    meta["duration"] = probe_duration(media)
    print("media:", media)
    print("meta:", json.dumps(meta, ensure_ascii=False))

    log("2/5 transcribe")
    transcript = transcribe(media, work / "out", dur_seconds(meta.get("duration")))

    log("3/5 clean (API)")
    cleaned = clean(transcript)

    log("4/5 to_note (API)")
    note = make_note(cleaned, meta, platform, work)
    print("note:", note)

    if args.no_publish:
        log("5/5 publish skipped (--no-publish)")
        print("done:", note)
        return 0

    log("5/5 publish -> shipin-biji")
    dst = publish(note, meta["title"])
    print("published:", dst)
    return 0


if __name__ == "__main__":
    sys.exit(main())
