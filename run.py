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
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DOUYIN_DIR = ROOT / "fetchers" / "douyin"
XHS_DIR = ROOT / "fetchers" / "xiaohongshu"
BILI_DIR = ROOT / "fetchers" / "bilibili"
YT_DIR = ROOT / "fetchers" / "youtube"
KANPP_DIR = ROOT / "fetchers" / "kanpp"
HONGGUO_DIR = ROOT / "fetchers" / "hongguo"
X_DIR = ROOT / "fetchers" / "x"
X_READ_PY = X_DIR / "x_read.py"
WEIXIN_RESOLVE = ROOT / "fetchers" / "weixin" / "weixin_resolve.py"
ZHIHU_DIR = ROOT / "fetchers" / "zhihu"
WECHAT_MP_FETCH = ROOT / "fetchers" / "wechat_mp" / "wechat_mp_fetch.py"
THREADS_DIR = ROOT / "fetchers" / "threads"
XIAOYUZHOU_FETCH = ROOT / "fetchers" / "xiaoyuzhou" / "xiaoyuzhou_fetch.py"
XHS_HTTP = XHS_DIR / "xhs_http.py"
MP3_TO_MD = ROOT / "mp3-to-md"
MD_TO_NOTE = ROOT / "md-to-note"
WHISPER_PY = Path("/data/home/whisper-venv/bin/python")
WHISPER_MODEL = Path("/data/home/models/whisper-small")
SITE_REPO = Path("/data/home/shipin-biji-repo")
JOBS = Path("/data/home/pipeline-jobs")


def log(msg):
    print(f"\n=== {msg}", flush=True)


PIPELINE_PROFILE_HINTS = (
    "/data/home/xiaohongshu-mp3/",
    "/data/home/threads-mp3/",
    "/tmp/zhihu-cdp-profile",  # zhihu_fetch.js default: path.join(os.tmpdir(), 'zhihu-cdp-profile')
    "/data/home/douyin-mp3/",
    "/data/home/bili-mp3/",
    "/data/home/youtube-mp3/",
)


def clean_orphan_chromes():
    """Kill leftover chromium processes of this pipeline whose parent is gone (ppid == 1).

    A fetcher normally kills its chromium in `finally`, but when the node process is
    killed first (timeout, SIGKILL, interrupted exec) the browser is orphaned and keeps
    holding RAM for days (and stoped instabox's idle pause from ever firing)."""
    import glob
    import signal

    killed = 0
    try:
        uptime = float(open("/proc/uptime").read().split()[0])
    except OSError:
        return 0
    hz = os.sysconf("SC_CLK_TCK")
    for d in glob.glob("/proc/[0-9]*"):
        try:
            stat = open(d + "/stat", encoding="utf-8", errors="replace").read()
            f = stat[stat.rfind(")") + 2:].split()
            if int(f[1]) != 1:  # alive fetcher's chromium has ppid == its node pid -> leave
                continue
            cmd = open(d + "/cmdline", "rb").read().replace(b"\0", b" ").decode("utf-8", "replace")
            if "chromium" not in cmd or "crashpad" in cmd:
                continue
            if not any(h in cmd for h in PIPELINE_PROFILE_HINTS):
                continue
            if uptime - float(f[19]) / hz < 600:  # just started — not a leftover yet
                continue
            os.kill(int(d.rsplit("/", 1)[-1]), signal.SIGKILL)
            killed += 1
        except (OSError, ValueError, IndexError):
            continue
    if killed:
        print(f"[cleanup] killed {killed} orphan chromium process(es)", flush=True)
    return killed


PLATFORM_PROFILE_HINTS = {
    "xiaohongshu": "xiaohongshu-mp3",
    "threads": "threads-mp3",
    "zhihu": "zhihu-cdp-profile",
    "douyin": "douyin-mp3",
    "bilibili": "bili-mp3",
    "youtube": "youtube-mp3",
}


def kill_profile_chromes(platform):
    """Before a fetcher spawns chromium, kill any *orphaned* chromium still holding
    that fetcher's profile dir — chromium's singleton lock makes a fresh launch
    attach to the stale browser (old page state / broken CDP).

    Only orphan trees are killed (root browser's parent is gone, ppid == 1). A
    chromium whose parent is still alive belongs to a running fetcher and is left
    alone, so consecutive / concurrent runs never kill each other's browser."""
    import glob
    import signal

    hint = PLATFORM_PROFILE_HINTS.get(platform)
    if not hint:
        return 0
    procs = {}
    for d in glob.glob("/proc/[0-9]*"):
        try:
            pid = int(d.rsplit("/", 1)[-1])
            stat = open(d + "/stat", encoding="utf-8", errors="replace").read()
            ppid = int(stat[stat.rfind(")") + 2:].split()[1])
            cmd = open(d + "/cmdline", "rb").read().replace(b"\0", b" ").decode("utf-8", "replace")
        except (OSError, ValueError, IndexError):
            continue
        procs[pid] = (ppid, cmd)
    is_chrome = {pid for pid, (_, cmd) in procs.items() if "chromium" in cmd and "crashpad" not in cmd}
    children = {}
    for pid, (ppid, _) in procs.items():
        children.setdefault(ppid, []).append(pid)

    def tree(pid):
        out = [pid]
        for c in children.get(pid, []):
            if c in is_chrome:
                out.extend(tree(c))
        return out

    killed = 0
    for pid in is_chrome:
        ppid, cmd = procs[pid]
        if ppid in is_chrome or ppid != 1:  # not a tree root, or its parent is still alive
            continue
        if hint not in cmd:
            continue
        for p in tree(pid):
            try:
                os.kill(p, signal.SIGKILL)
                killed += 1
            except OSError:
                pass
    if killed:
        print(f"[prep] killed {killed} stale chromium process(es) still on the {hint} profile", flush=True)
    return killed


def run(cmd, cwd=None, timeout=None, env=None):
    print("$", " ".join(str(c) for c in cmd), flush=True)
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)
    if r.returncode != 0:
        err = (r.stderr or "")[-2000:]
        if err:
            # stdout (not stderr): merged logs stay single-copy, stdout-only log redirects still see it
            print(err, flush=True)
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
        parts = [int(x) for x in str(s).split(":")]
    except (ValueError, TypeError):
        return 0
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    return 0


def detect(url):
    u = url.strip()
    if "douyin.com" in u:
        return "douyin"
    if "xhslink.com" in u or "xhslink.cn" in u or "xiaohongshu.com" in u or "rednote.com" in u:
        return "xiaohongshu"
    if "bilibili.com" in u or "b23.tv" in u:
        return "bilibili"
    if "youtube.com" in u or "youtu.be" in u:
        return "youtube"
    if "kanpp.tv" in u:
        return "kanpp"
    if "hongguoduanju.com" in u or "hongguo" in u:
        return "hongguo"
    if re.search(r"(?:^|//)(?:www\.|mobile\.)?(?:x|twitter)\.com/", u):
        return "x"
    if "weixin.qq.com/sph/" in u or "channels.weixin.qq.com/finder-preview" in u:
        return "weixin"
    if "mp.weixin.qq.com" in u:
        return "gzh"
    if "zhihu.com" in u:
        return "zhihu"
    if "threads.com/" in u or "threads.net/" in u:
        return "threads"
    if "xiaoyuzhoufm.com" in u:
        return "xiaoyuzhou"
    raise SystemExit(f"unsupported link: {u}")


def _last_json(out):
    """Last JSON-object line printed by a fetcher script (each prints one JSON line at the end)."""
    for line in reversed((out or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                continue
    return None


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
    if sec >= 3600:
        h, rem = divmod(sec, 3600)
        m, s = divmod(rem, 60)
        return f"{h}:{m:02d}:{s:02d}"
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
        "title": strip_tags(info.get("title", "")) or (info.get("title") or "").strip(),
        "author": info.get("author", ""),
        "source": info.get("link", url),
        "date": datetime.date.today().isoformat(),
    }


def resolve_url(url, timeout=20):
    """Follow short-link redirects (e.g. xhslink) to get the canonical URL."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.geturl()
    except Exception:
        return url


DOUYIN_ID_RE = re.compile(r"(?:video|note|share/video)/(\d{15,25})")


def douyin_video_id(url):
    """Best-effort aweme id for a douyin URL (direct pattern or short-link redirect)."""
    u = str(url or "").strip()
    if re.fullmatch(r"\d{15,25}", u):
        return u
    m = DOUYIN_ID_RE.search(u) or re.search(r"modal_id=(\d{15,25})", u)
    if m:
        return m.group(1)
    final = resolve_url(url, timeout=15)
    m = DOUYIN_ID_RE.search(final) or re.search(r"modal_id=(\d{15,25})", final)
    return m.group(1) if m else ""


XHS_ITEM_RE = re.compile(r"(?:item|explore)/([0-9a-f]{24})")
XHS_LOGIN_TITLE_RE = re.compile(r"^\s*(log\s*in|login|\u767b\u5f55)", re.I)


def _xhs_meta_ok(meta):
    """False when xhs_meta landed on the login / verification page (junk title, no author/time)."""
    if not meta:
        return False
    title = (meta.get("title") or "").strip()
    href = (meta.get("href") or "").lower()
    if not title or "/login" in href:
        return False
    return not XHS_LOGIN_TITLE_RE.match(title)


def resolve_xhs_href(href):
    """Return a note URL that carries the note id (and xsec_token if present).

    xhs_meta sometimes lands on a login page; its href is then
    https://www.rednote.com/login?redirectPath=<encoded note url>. Decode it.
    """
    href = href or ""
    if XHS_ITEM_RE.search(href):
        return href
    if "redirectPath=" in href:
        rp = urllib.parse.parse_qs(urllib.parse.urlparse(href).query).get("redirectPath", [""])[0]
        rp = urllib.parse.unquote(rp)
        if XHS_ITEM_RE.search(rp):
            return rp
    return ""


MOLTSKIN_CHROME = Path("/data/home/moltskin/moltskin-chrome.sh")


def _xhs_env():
    """小红书 Moltskin 试点（2026-12-29 试过，2026-12-30 已默认关闭）：
    用 Moltskin 反检测 Chromium 内核 + 中文时区（默认 chromium headless 是 HeadlessChrome/Linux/UTC/800x600）。
    实测：moltskin 内核下 xhs_fetch 打开笔记页后被 rednote 反复弹回首页（bouncedTo https://www.rednote.com/），
    300s 超时；同链接默认 chromium 一遍就拿到直链。故默认用回系统 chromium，VNP_XHS_MOLTSKIN=1 可重新启用。"""
    if os.environ.get("VNP_XHS_MOLTSKIN", "0") != "1" or not MOLTSKIN_CHROME.is_file():
        return None
    env = dict(os.environ)
    env["CHROME_BIN"] = str(MOLTSKIN_CHROME)
    env.setdefault("TZ", "Asia/Shanghai")
    return env


def _xhs_http_fetch(url):
    """纯 HTTP 快路径（移动 UA + __INITIAL_STATE__）：视频笔记直接拿 masterUrl 下载。
    成功返回 (audio.mp3, meta)；不是视频 / 解析不到 / 任何失败 → None（回退浏览器路径）。"""
    d = None
    for attempt in (1, 2, 3):   # 网络偶发（SSL handshake timed out）→ 重试
        try:
            out = run([sys.executable, str(XHS_HTTP), url], timeout=120)
            d = _last_json(out)
        except SystemExit:
            d = None
        if d:
            break
        if attempt < 3:
            time.sleep(2)
    if not d or not d.get("video_url"):
        if d and d.get("type") and d.get("type") != "video":
            raise SystemExit(f"xhs_http: 小红书{('图文' if d.get('type') == 'normal' else d.get('type'))}笔记暂不支持（只做视频）：{url}")
        return None
    nid = d.get("noteId") or ""
    if not nid:
        return None
    work = JOBS / "xiaohongshu" / nid
    work.mkdir(parents=True, exist_ok=True)
    mp3 = work / "audio.mp3"
    if not (mp3.is_file() and mp3.stat().st_size > 0):
        mp4 = work / "video.mp4"
        ok = False
        for attempt in (1, 2, 3):   # 直接下 masterUrl（公开 CDN），不再回源解析（xhslink 的 TLS 偶发超时）
            try:
                req = urllib.request.Request(d["video_url"], headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=120) as r, open(mp4, "wb") as f:
                    shutil.copyfileobj(r, f, 1 << 16)
                if mp4.is_file() and mp4.stat().st_size > 1000:
                    ok = True
                    break
            except Exception as e:  # noqa: BLE001
                print(f"xhs_http: video download failed ({str(e)[:80]}), retry {attempt}/3", flush=True)
                time.sleep(3)
        if not ok:
            return None
        to_mp3(mp4, mp3)
    title = (d.get("title") or "").strip() or (d.get("desc") or "").strip()
    date = datetime.date.today().isoformat()
    try:
        if d.get("timeMs"):
            date = datetime.datetime.fromtimestamp(int(d["timeMs"]) / 1000,
                                                   datetime.timezone(datetime.timedelta(hours=8))).date().isoformat()
    except (TypeError, ValueError, OSError):
        pass
    meta = {"id": nid, "title": title or nid, "author": (d.get("nickname") or "").strip(),
            "source": d.get("href") or url, "date": date}
    print(f"xhs_http: {d.get('type')} note ok — {meta['title'][:40]}", flush=True)
    return mp3, meta


def fetch_xhs(url, work_arg):
    http_res = _xhs_http_fetch(url)
    if http_res:
        return http_res
    env = _xhs_env()
    meta = {}
    try:
        out = run(["node", "xhs_meta.js", url], cwd=XHS_DIR, timeout=300, env=env)
        for line in out.splitlines():
            line = line.strip()
            if line.startswith("{"):
                meta = json.loads(line)
    except SystemExit:
        print("xhs_meta failed; will reuse cached audio if available", flush=True)
    resolved = resolve_xhs_href(meta.get("href"))
    for attempt in (2, 3):
        if resolved and _xhs_meta_ok(meta):
            break
        print(f"xhs_meta failed or landed on a login/empty page; retrying ({attempt}/3)", flush=True)
        try:
            out2 = run(["node", "xhs_meta.js", url], cwd=XHS_DIR, timeout=300, env=env)
            meta2 = {}
            for line in out2.splitlines():
                line = line.strip()
                if line.startswith("{"):
                    meta2 = json.loads(line)
            if meta2 and (_xhs_meta_ok(meta2) or not _xhs_meta_ok(meta)):
                meta = meta2
            resolved = resolve_xhs_href(meta.get("href"))
        except SystemExit:
            pass
    if not _xhs_meta_ok(meta):
        raise SystemExit("xhs_meta kept landing on the login/empty page (3 tries) — retry later")
    href = resolved or meta.get("href") or ("" if meta else resolve_url(url))
    m = XHS_ITEM_RE.search(href or "")
    nid = m.group(1) if m else datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    work = work_arg or (JOBS / "xiaohongshu" / nid)
    work.mkdir(parents=True, exist_ok=True)
    mp3 = work / "audio.mp3"
    if mp3.is_file() and mp3.stat().st_size > 0:
        print("reuse existing audio:", mp3)
    else:
        if not meta:
            raise SystemExit("xhs_meta failed and no existing audio.mp3 in " + str(work))
        # Prefer the note URL resolved by xhs_meta (rednote/xiaohongshu item URL, which
        # carries xsec_token) over the bare short link — otherwise xhs_fetch cannot build
        # the direct discovery URL and always hits the verification wall.
        fetch_url = resolved or url
        shot = work / "xhs-page.png"  # 上一轮（含本次失败尝试）留下的验证墙截图：重试前清掉，避免误导
        if shot.is_file():
            shot.unlink()
        for attempt in (1, 2):
            try:
                run(["node", "xhs_fetch.js", fetch_url, str(mp3)], cwd=XHS_DIR, timeout=900, env=env)
                break
            except (SystemExit, subprocess.TimeoutExpired):
                if mp3.is_file() and mp3.stat().st_size == 0:
                    mp3.unlink()
                if attempt == 2:
                    raise
                print("xhs_fetch failed; retrying once (2/2)", flush=True)
                time.sleep(5)
    meta_ok = _xhs_meta_ok(meta)
    prev = {}
    if not meta_ok:
        mp = work / "meta.json"
        if mp.is_file():
            try:
                prev = json.loads(mp.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                prev = {}
    title = (meta.get("title") or "").strip() if meta_ok else ""
    title = re.sub(r"\s*[-\u2013\u2014|]\s*(rednote|\u5c0f\u7ea2\u4e66)\s*$", "", title, flags=re.I).strip()
    if not title or "\u6caaICP\u5907" in title:
        title = (meta.get("desc") or "").strip() if meta_ok else ""
    title = strip_tags(title) or strip_tags(prev.get("title", "")) or nid
    date = datetime.date.today().isoformat()
    try:
        if meta_ok and meta.get("timeMs"):
            date = datetime.datetime.fromtimestamp(int(meta["timeMs"]) / 1000).date().isoformat()
        elif prev.get("date"):
            date = prev["date"]
    except (ValueError, OSError):
        pass
    return mp3, {
        "id": nid,
        "title": title,
        "author": (meta.get("nickname") if meta_ok else "") or prev.get("author") or "",
        "source": url,
        "date": date,
    }


def http_json(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def to_mp3(src, dst):
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", str(dst)], timeout=1200)
    src.unlink()


def fetch_bilibili(url, work):
    m4a = work / "audio.m4a"
    out = run(["node", "bili_fetch.js", url, str(m4a)], cwd=BILI_DIR, timeout=1500)
    audio = work / "audio.mp3"
    to_mp3(m4a, audio)
    m = re.search(r"(BV[0-9A-Za-z]{10})", url)
    bvid = m.group(1) if m else "bilibili"
    title, author = bvid, ""
    for line in out.splitlines():
        line = line.strip()
        if line.startswith("{") and '"title"' in line:
            try:
                title = (json.loads(line).get("title") or title)
            except json.JSONDecodeError:
                pass
    title = title.replace("_哔哩哔哩_bilibili", "").strip() or bvid
    try:  # title + author via bili_audio's buvid3 API path
        code = ("import json,bili_audio as b;i=b.fetch_view(%r);"
                "print(json.dumps({'title':i.get('title',''),'owner':i.get('owner','')},ensure_ascii=False))" % (bvid,))
        r = subprocess.run([sys.executable, "-c", code], cwd=BILI_DIR, capture_output=True, text=True, timeout=60)
        if r.returncode == 0 and r.stdout.strip():
            info = json.loads(r.stdout.strip().splitlines()[-1])
            title = info.get("title") or title
            author = info.get("owner") or author
    except Exception:
        pass
    return audio, {"id": bvid, "title": strip_tags(title), "author": author, "source": url,
                   "date": datetime.date.today().isoformat()}


def _x_read_post(handle, tid):
    out = run([sys.executable, str(X_READ_PY), tid, handle or ""], timeout=180)
    d = _last_json(out)
    if not d:
        raise SystemExit("x read returned no json")
    if d.get("error"):
        raise SystemExit("x read failed: " + str(d["error"])[:200])
    return d


def fetch_x(url, work):
    """X (Twitter) post via fetchers/x/scripts/xkit.py (public channels).

    Video posts: download the mp4 -> audio.mp3 (then transcribe as usual).
    Text-only posts: use the 文案 directly (media=None; transcribe/clean skipped).
    """
    m = re.search(r"(?:x|twitter)\.com/([A-Za-z0-9_]{1,20})/status/(\d{1,25})", url, re.I)
    if not m:
        raise SystemExit(f"cannot parse x post url: {url}")
    handle, tid = m.group(1), m.group(2)
    d = _x_read_post(handle, tid)
    author = d.get("author") or {}
    author_name = (author.get("name") or author.get("screen_name") or "").strip()
    text = (d.get("text") or "").strip()
    date = datetime.date.today().isoformat()
    try:
        ts = int(d.get("created_timestamp") or 0)
        if ts > 0:
            date = datetime.datetime.fromtimestamp(ts).date().isoformat()
    except (TypeError, ValueError, OSError):
        pass
    # 标题 = 文案第一句（去掉句末标点；太长才截断，截断时去掉末尾标点）
    first = re.split(r"[。！？!?\n]", text.strip(), maxsplit=1)[0].strip()
    title = strip_tags(first).rstrip("，,、；;：:—- ").strip()
    if len(title) > 50:
        title = title[:50].rstrip("，,、；;：:—- ").strip()
    title = title or f"{author_name or handle} 的 X 帖子"
    meta = {"id": tid, "title": title, "author": author_name,
            "source": f"https://x.com/{handle}/status/{tid}", "date": date}
    out_dir = work / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    video = next((it.get("url") for it in d.get("media", [])
                  if it.get("kind") == "video" and it.get("url")), "")
    if video:
        raw = work / "video.mp4"
        run(["curl", "-sSL", "-A", "Mozilla/5.0", "--max-time", "600", "-o", str(raw), video], timeout=660)
        if not raw.is_file() or raw.stat().st_size < 1000:
            raise SystemExit("x video download failed: " + video[:120])
        audio = work / "audio.mp3"
        to_mp3(raw, audio)
        return audio, meta
    if not text:
        raise SystemExit("x post has no video and no text")
    (out_dir / "transcript_cleaned.md").write_text(text + "\n", encoding="utf-8")
    return None, meta


def fetch_weixin(url, work):
    """WeChat Channels (视频号) share link -> audio.mp3 (Yuanbao parse + public feed API).

    Video posts: download mp4 -> audio.mp3 (transcribe as usual).
    Image/text (图文) posts: use the caption directly (media=None, text-only template).
    """
    out = run([sys.executable, str(WEIXIN_RESOLVE), url], timeout=180)
    d = _last_json(out)
    if not d:
        raise SystemExit("weixin resolve returned no json")
    desc = (d.get("description") or "").strip()
    author = (d.get("author") or "").strip()
    date = datetime.date.today().isoformat()
    try:
        ct = int(d.get("create_time") or 0)
        if ct > 0:
            date = datetime.datetime.fromtimestamp(ct, datetime.timezone(datetime.timedelta(hours=8))).date().isoformat()
    except (TypeError, ValueError, OSError):
        pass
    first = re.split(r"[。！？!?\n]", desc, maxsplit=1)[0].strip() if desc else ""
    title = strip_tags(first).rstrip("，,、；;：:—- ").strip()
    if len(title) > 50:
        title = title[:50].rstrip("，,、；;：:—- ").strip()
    title = title or f"{author or d.get('id')} 的视频号"
    meta = {"id": d.get("id") or "", "title": title, "author": author,
            "source": d.get("share_url") or url, "date": date}
    out_dir = work / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    video_url = d.get("video_url")
    if video_url:
        raw = work / "video.mp4"
        run(["curl", "-sSL", "-A", "Mozilla/5.0", "-e", "https://channels.weixin.qq.com/",
             "--max-time", "900", "-o", str(raw), video_url], timeout=960)
        if not raw.is_file() or raw.stat().st_size < 1000:
            raise SystemExit("weixin video download failed")
        audio = work / "audio.mp3"
        to_mp3(raw, audio)
        return audio, meta
    if d.get("needs_cookie"):
        raise SystemExit(
            "weixin: 需要元宝 cookie（hy_user + hy_token）— 登录 yuanbao.tencent.com 后把完整 Cookie "
            f"写到 {d.get('cookie_file')}（chmod 600），然后重试")
    if desc:
        print("weixin: no video url (" + str(d.get("video_error") or "")[:120] + ") — use caption text")
        (out_dir / "transcript_cleaned.md").write_text(desc + "\n", encoding="utf-8")
        return None, meta
    raise SystemExit("weixin post has no video url and no caption: " + str(d.get("video_error") or "")[:160])


def _html_to_md(html):
    """Zhihu content HTML -> simple Markdown."""
    import html as _html
    s = html or ""
    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", s, flags=re.S | re.I)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"<h[1-4][^>]*>(.*?)</h[1-4]>",
               lambda m: "\n\n## " + re.sub(r"<[^>]+>", "", m.group(1)).strip() + "\n\n", s, flags=re.S | re.I)
    s = re.sub(r'<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
               lambda m: "[" + re.sub(r"<[^>]+>", "", m.group(2)).strip() + "](" + m.group(1) + ")",
               s, flags=re.S | re.I)
    s = re.sub(r"<img[^>]*>", "", s, flags=re.I)
    s = re.sub(r"<(?:b|strong)[^>]*>(.*?)</(?:b|strong)>", r"**\1**", s, flags=re.S | re.I)
    s = re.sub(r"<li[^>]*>(.*?)</li>", lambda m: "\n- " + re.sub(r"<[^>]+>", "", m.group(1)).strip(), s, flags=re.S | re.I)
    s = re.sub(r"<blockquote[^>]*>(.*?)</blockquote>",
               lambda m: "\n> " + re.sub(r"<[^>]+>", "", m.group(1)).strip() + "\n", s, flags=re.S | re.I)
    s = re.sub(r"</?p[^>]*>", "\n\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = _html.unescape(s)
    lines = [ln.strip() for ln in s.splitlines()]
    out, blank = [], 0
    for ln in lines:
        if not ln:
            blank += 1
            if blank <= 1 and out:
                out.append("")
        else:
            out.append(ln)
            blank = 0
    return "\n".join(out).strip()


def fetch_zhihu(url, work):
    """Zhihu article / answer / pin / zvideo via headless Chromium (js-initialData)."""
    out = run(["node", "zhihu_fetch.js", url], cwd=ZHIHU_DIR, timeout=180)
    d = _last_json(out)
    if not d:
        raise SystemExit("zhihu fetch returned no json")
    title = (d.get("title") or "").strip()
    author = (d.get("author") or "").strip()
    date = datetime.date.today().isoformat()
    cr = d.get("created")
    try:
        if isinstance(cr, (int, float)) and cr > 0:
            date = datetime.datetime.fromtimestamp(cr, datetime.timezone(datetime.timedelta(hours=8))).date().isoformat()
        elif isinstance(cr, str) and re.match(r"\d{4}-\d{2}-\d{2}", cr):
            date = cr[:10]
    except (TypeError, ValueError, OSError):
        pass
    meta = {"id": d.get("id") or "", "title": title or (author + " 的回答" if author else "知乎"),
            "author": author, "source": url, "date": date}
    out_dir = work / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    if d.get("type") == "zvideo" and d.get("video_url"):
        raw = work / "video.mp4"
        run(["curl", "-sSL", "-A", "Mozilla/5.0", "-e", "https://www.zhihu.com/", "--max-time", "900",
             "-o", str(raw), d["video_url"]], timeout=960)
        if not raw.is_file() or raw.stat().st_size < 1000:
            raise SystemExit("zhihu zvideo download failed")
        audio = work / "audio.mp3"
        to_mp3(raw, audio)
        return audio, meta
    md = _html_to_md(d.get("content") or "")
    if not md:
        raise SystemExit("zhihu content is empty: " + url)
    (out_dir / "transcript_cleaned.md").write_text(md + "\n", encoding="utf-8")
    return None, meta


def fetch_gzh(url, work):
    """WeChat Official Account (微信公众号) article via SSR page parse (no cookie)."""
    out = run([sys.executable, str(WECHAT_MP_FETCH), url], timeout=120)
    d = _last_json(out)
    if not d:
        raise SystemExit("wechat_mp fetch returned no json")
    title = (d.get("title") or "").strip()
    author = (d.get("author") or d.get("account") or "").strip()
    date = datetime.date.today().isoformat()
    cr = d.get("created")
    try:
        if isinstance(cr, (int, float)) and cr > 0:
            date = datetime.datetime.fromtimestamp(cr, datetime.timezone(datetime.timedelta(hours=8))).date().isoformat()
        elif isinstance(cr, str) and re.match(r"\d{4}-\d{2}-\d{2}", cr):
            date = cr[:10]
    except (TypeError, ValueError, OSError):
        pass
    meta = {"id": d.get("id") or "", "title": title or author or "微信公众号文章",
            "author": author, "source": d.get("url") or url, "date": date}
    md = _html_to_md(d.get("content") or "")
    if not md:
        raise SystemExit("wechat_mp content is empty: " + url)
    out_dir = work / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "transcript_cleaned.md").write_text(md + "\n", encoding="utf-8")
    return None, meta


def fetch_xiaoyuzhou(url, work):
    """小宇宙 (xiaoyuzhoufm.com) podcast episode: Next.js SSR __NEXT_DATA__ -> m4a -> audio.mp3."""
    raw = work / "audio.m4a"
    out = run([sys.executable, str(XIAOYUZHOU_FETCH), url, "--download", str(raw)], timeout=1800)
    d = _last_json(out)
    if not d:
        raise SystemExit("xiaoyuzhou fetch returned no json")
    if not raw.is_file() or raw.stat().st_size < 1000:
        raise SystemExit("xiaoyuzhou audio download missing/small")
    audio = work / "audio.mp3"
    to_mp3(raw, audio)
    date = datetime.date.today().isoformat()
    try:
        pd = (d.get("pubDate") or "").replace("Z", "+00:00")
        if pd:
            date = datetime.datetime.fromisoformat(pd).astimezone(
                datetime.timezone(datetime.timedelta(hours=8))).date().isoformat()
    except (ValueError, TypeError, OSError):
        pass
    meta = {
        "id": d.get("eid") or "",
        "title": (d.get("title") or "").strip() or "小宇宙播客",
        "author": (d.get("podcast") or d.get("author") or "").strip(),
        "source": d.get("url") or url,
        "date": date,
    }
    return audio, meta


def fetch_threads(url, work):
    """Threads post (logged-out headless Chromium): text + top-liked replies."""
    out = run(["node", "threads_fetch.js", url], cwd=THREADS_DIR, timeout=240)
    d = _last_json(out)
    if not d:
        raise SystemExit("threads fetch returned no json")
    text = (d.get("text") or "").strip()
    if not text:
        raise SystemExit("threads post has no text")
    handle = (d.get("handle") or "").strip()
    code = (d.get("code") or "").strip()
    first = re.split(r"[。！？!?\n]", text, maxsplit=1)[0].strip()
    title = strip_tags(first).rstrip("，,、；;：:—- ").strip()
    if len(title) > 50:
        title = title[:50].rstrip("，,、；;：:—- ").strip()
    title = title or f"{handle} 的 Threads 帖子"
    meta = {"id": code, "title": title, "author": handle,
            "source": f"https://www.threads.com/@{handle}/post/{code}",
            "date": datetime.date.today().isoformat()}
    out_dir = work / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "transcript_cleaned.md").write_text(text + "\n", encoding="utf-8")
    replies = d.get("replies") or []
    if replies:
        (out_dir / "comments.json").write_text(
            json.dumps({"text": text, "author": handle, "replies": replies[:20]}, ensure_ascii=False), encoding="utf-8")
    _threads_save_images(d, code, work, out_dir)
    return None, meta


def _threads_save_images(d, code, work, out_dir):
    """Download the post's images (root post + author's own replies) -> work/images/threads-<code>-N.<ext>,
    and write out/images.json for the note. No vision/OCR — images are only stored and embedded."""
    urls = []
    for u in (d.get("images") or []):
        urls.append((u, "原帖图片"))
    for r in (d.get("replies") or []):
        if r.get("is_author"):
            for u in (r.get("images") or []):
                urls.append((u, "作者补充图片"))
    seen, items = set(), []
    img_dir = work / "images"
    for u, kind in urls:
        if not u or u in seen:
            continue
        seen.add(u)
        idx = len(items) + 1
        ext = ".webp" if ".webp" in u else (".png" if ".png" in u else ".jpg")
        name = f"threads-{code}-{idx}{ext}"
        dst = img_dir / name
        try:
            img_dir.mkdir(parents=True, exist_ok=True)
            req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.threads.com/"})
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
            if len(data) < 500:
                continue
            dst.write_bytes(data)
        except Exception as e:  # noqa: BLE001
            print(f"threads image download failed ({str(e)[:80]}): {u[:80]}", flush=True)
            continue
        items.append({"file": name, "alt": f"{kind} {idx}", "src": u})
    if items:
        (out_dir / "images.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
        print(f"threads images: {len(items)} saved", flush=True)


def threads_images_attach(note, work):
    """Embed saved Threads images into the note body (before ## 高赞评论对比) and return the files to publish."""
    lj = work / "out" / "images.json"
    if not lj.is_file():
        return []
    try:
        imgs = json.loads(lj.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    files, blocks = [], []
    for it in imgs:
        f = work / "images" / it.get("file", "")
        if not f.is_file():
            continue
        files.append(f)
        blocks.append(f"![{it.get('alt') or '原帖图片'}](/images/{f.name})")
    if not blocks:
        return []
    text = note.read_text(encoding="utf-8")
    block = "\n\n".join(blocks) + "\n"
    marker = "\n## 高赞评论对比"
    if marker in text:
        text = text.replace(marker, "\n" + block + marker, 1)
    else:
        text = text.rstrip() + "\n\n" + block
    note.write_text(text, encoding="utf-8")
    print(f"threads images attached: {len(files)}", flush=True)
    return files


def fetch_youtube(url, work):
    audio = work / "audio.mp3"
    env = dict(os.environ)
    if os.environ.get("YTDLP"):
        pass
    elif Path("/data/home/yt-pot-venv/bin/yt-dlp").exists():
        env["YTDLP"] = "/data/home/yt-pot-venv/bin/yt-dlp"   # 2026.11+ (new JS challenge support)
    elif Path("/data/bin/yt-dlp").exists():
        env["YTDLP"] = "/data/bin/yt-dlp"
    run(["bash", "youtube_fetch.sh", url, str(audio)], cwd=YT_DIR, timeout=1800, env=env)
    m = re.search(r"(?:v=|youtu\.be/|shorts/)([A-Za-z0-9_-]{11})", url)
    vid = m.group(1) if m else "youtube"
    title, author = "youtube " + vid, ""
    try:
        d = http_json("https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote(url, safe=""))
        title = d.get("title") or title
        author = d.get("author_name") or ""
    except Exception:
        pass
    return audio, {"id": vid, "title": strip_tags(title), "author": author, "source": url,
                   "date": datetime.date.today().isoformat()}


def fetch_kanpp(url, work, ep):
    run([sys.executable, "kanpp_fetch.py", "--url", url, "--episode", str(ep), "--out-dir", str(work)],
        cwd=KANPP_DIR, timeout=1800)
    mp4s = sorted(work.glob("*.mp4"))
    if not mp4s:
        raise SystemExit("kanpp fetch gave no mp4")
    audio = work / "audio.mp3"
    to_mp3(mp4s[0], audio)
    m = re.search(r"/tv/([^/?#]+)", url)
    name = urllib.parse.unquote(m.group(1)) if m else "kanpp"
    return audio, {"id": f"{name}-ep{ep}", "title": f"{name} 第{ep}集", "author": "", "source": url,
                   "date": datetime.date.today().isoformat()}


def fetch_hongguo(url, work, ep):
    run(["node", "hongguo_fetch.js", url, "--ep", str(ep), "--out", str(work)], cwd=HONGGUO_DIR, timeout=1800)
    mp3s = sorted(work.glob("ep*.mp3"))
    if not mp3s:
        raise SystemExit("hongguo fetch gave no mp3")
    audio = work / "audio.mp3"
    if mp3s[0] != audio:
        mp3s[0].replace(audio)
    meta = {}
    mp = work / "meta.json"
    if mp.exists():
        try:
            meta = json.loads(mp.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            meta = {}
    series = meta.get("series_title") or meta.get("title") or ""
    title = f"{series} 第{ep}集".strip() if series else f"红果 第{ep}集"
    ep_meta = next((e for e in (meta.get("episodes") or []) if e.get("vid_index") == ep), {}) if isinstance(meta.get("episodes"), list) else {}
    author = meta.get("author") or meta.get("series_author") or ep_meta.get("author") or ""
    return audio, {"id": str(meta.get("series_id") or "hongguo") + f"-ep{ep}", "title": strip_tags(title),
                   "author": author, "source": url, "date": datetime.date.today().isoformat()}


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


def make_note(cleaned, meta, platform, work, audio=None, template=None, comments=None):
    meta = dict(meta)
    meta.pop("id", None)
    meta.setdefault("description", "")
    meta_path = work / "meta.json"
    meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    notes_dir = work / "notes"
    cmd = [sys.executable, "to_note.py", str(cleaned), "--platform", platform,
           "--meta", str(meta_path), "--out-dir", str(notes_dir)]
    if audio:
        cmd += ["--audio", str(audio)]
    if template:
        cmd += ["--template", template]
    if comments:
        cmd += ["--comments", str(comments)]
    run(cmd, cwd=MD_TO_NOTE, timeout=2400)
    files = sorted((notes_dir / platform).glob("*.md"), key=lambda p: p.stat().st_mtime)
    if not files:
        raise SystemExit("to_note gave no file")
    return files[-1]


PLACEHOLDER_IDS = ("bilibili", "youtube")  # fetch_* fallbacks when the url has no id


def _note_title(head):
    for line in head.splitlines():
        if line.startswith("title:"):
            raw = line[len("title:"):].strip()
            try:
                return str(json.loads(raw)).strip()
            except Exception:  # noqa: BLE001
                return raw.strip().strip('"').strip()
    return ""


def find_existing_note(platform, url=None, meta=None):
    """Return an already-published site note path for this url / media id, else None.

    kanpp / hongguo share one series URL across episodes, so no url-based dedupe there.
    """
    if platform in ("kanpp", "hongguo"):
        return None
    notes_dir = SITE_REPO / "src" / "content" / "notes"
    if not notes_dir.is_dir():
        return None
    want = {str(url).strip()} if url else set()
    ids = []
    titles = set()
    if meta:
        src = str(meta.get("source") or "").strip()
        if src:
            want.add(src)
        mid = str(meta.get("id") or "").strip()
        if mid and mid.lower() not in PLACEHOLDER_IDS and len(mid) >= 6:
            ids.append(mid)
        if platform == "xiaohongshu":
            # xhs notes store the short-link source (no note id), so also match by title
            t = str(meta.get("title") or "").strip()
            if t:
                titles.add(t)
    for f in sorted(notes_dir.glob("*.md")):
        try:
            head = f.read_text(encoding="utf-8", errors="ignore")[:1500]
        except OSError:
            continue
        if titles and _note_title(head) in titles:
            return f
        m = re.search(r'^source:\s*"?([^"\n]+)"?\s*$', head, re.M)
        if not m:
            continue
        s = m.group(1).strip()
        if s in want:
            return f
        for i in ids:
            if re.search(r"(?<![0-9A-Za-z])" + re.escape(i) + r"(?![0-9A-Za-z])", s):
                return f
    return None


def publish(note_md, title, images=(), remove=()):
    target_dir = SITE_REPO / "src" / "content" / "notes"
    if not target_dir.is_dir():
        raise SystemExit(f"site repo not found: {SITE_REPO}")
    subprocess.run(["git", "pull", "--rebase", "-q", "origin", "main"], cwd=SITE_REPO,
                   capture_output=True, text=True)
    # Remove old note files (e.g. a --force text re-run whose title changed) only after the pull:
    # a working tree with unstaged deletions makes `git pull --rebase` refuse to run.
    for old in remove:
        f = target_dir / old
        if f.is_file():
            f.unlink()
            print("removed old note:", f.name, flush=True)
    # note_md was already named by to_note's safe_name (capped at 80 chars); the raw
    # title can be a whole paragraph and exceed the 255-byte filename limit.
    dst = target_dir / note_md.name
    shutil.copy(note_md, dst)
    add_paths = ["src/content/notes"] + [f"public/images/{Path(p).name}" for p in images]
    run(["git", "add", *add_paths], cwd=SITE_REPO, timeout=120)
    st = subprocess.run(["git", "status", "--porcelain", "--", *add_paths], cwd=SITE_REPO,
                        capture_output=True, text=True)
    if st.stdout.strip():
        msg = f"note: {title}\n\nCo-Authored-By: Claude Haiku 4.5 (1M context) <noreply@anthropic.com>"
        run(["git", "commit", "-q", "-m", msg], cwd=SITE_REPO, timeout=120)
    # also push if a previous run left an unpushed commit
    subprocess.run(["git", "fetch", "-q", "origin"], cwd=SITE_REPO, capture_output=True, text=True)
    ahead = subprocess.run(["git", "rev-list", "--count", "origin/main..HEAD"], cwd=SITE_REPO,
                           capture_output=True, text=True).stdout.strip()
    if not ahead or ahead == "0":
        _print_note_title(note_md)
        return dst  # nothing new to push
    r = subprocess.run(["git", "push", "origin", "main"], cwd=SITE_REPO, capture_output=True, text=True)
    if r.returncode != 0:
        subprocess.run(["git", "pull", "--rebase", "-q", "origin", "main"], cwd=SITE_REPO,
                       capture_output=True, text=True)
        r = subprocess.run(["git", "push", "origin", "main"], cwd=SITE_REPO, capture_output=True, text=True)
        if r.returncode != 0:
            raise SystemExit("git push failed: " + (r.stderr or "")[-500:])
    _print_note_title(note_md)
    return dst


def _report_existing(note_md):
    print(f"already published: {note_md}")
    print(f"published: {note_md}")
    _print_note_title(note_md)


def _print_note_title(note_md):
    """Emit `note-title: <frontmatter title>` so the VPS page can show the real title (not the
    safe_name-mangled filename) as the 已发布 link text."""
    try:
        t = _note_title(Path(note_md).read_text(encoding="utf-8")[:2000])
    except OSError:
        t = ""
    if t:
        print("note-title: " + re.sub(r"\s+", " ", t).strip(), flush=True)


def _force_note_title(note_md, title):
    """meta 指定了标题时强制写回 frontmatter（提示词偶尔会改写非空 title），文件名跟着改。"""
    src = Path(note_md)
    text = src.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        return note_md
    fm = m.group(1)
    line = "title: " + json.dumps(title, ensure_ascii=False)
    fm = re.sub(r"^title:.*$", lambda _: line, fm, count=1, flags=re.M) if re.search(r"^title:", fm, re.M) else line + "\n" + fm
    fname = re.sub(r'[\\/:*?"<>|\r\n]+', " ", title).strip()[:80] or "note"
    dst = src.with_name(fname + ".md")
    if dst != src:
        src.unlink()
    dst.write_text("---\n" + fm + "\n---\n" + text[m.end():], encoding="utf-8")
    return dst


def run_text_mode(args):
    """纯文本直通模式（页面「粘贴文本」入口）：跳过下载/转写/清洗，直接 to_note（note_text 模板：小标题 + 摘要 + 导图）→ 发布。
    工作目录 = --text-file 所在目录（VPS 把文本传到 pipeline-jobs/text/<sha1(正文去空白)[:12]>/input.txt）；
    去重：该目录有 PUBLISHED + notes/*.md 就跳过。"""
    text = Path(args.text_file).read_text(encoding="utf-8").strip()
    if not text:
        raise SystemExit("empty text file: " + str(args.text_file))
    work = Path(args.text_file).resolve().parent  # VPS uploads it to pipeline-jobs/text/<hash>/input.txt
    work.mkdir(parents=True, exist_ok=True)
    prev = sorted((work / "notes").rglob("*.md")) if (work / "notes").is_dir() else []
    if not args.force and (work / "PUBLISHED").is_file() and prev:
        _report_existing(prev[-1])
        return 0
    out_dir = work / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    cleaned = out_dir / "transcript_cleaned.md"
    cleaned.write_text(text + "\n", encoding="utf-8")
    meta = {
        "title": args.text_title,
        "author": args.text_author,
        "source": args.text_source,
        "date": datetime.date.today().isoformat(),
        "duration": args.text_duration,
    }
    # 批量导入：VPS 队列只传文本，元数据预先放在工作目录的 meta.json 里（CLI 参数优先）
    side = work / "meta.json"
    if side.is_file():
        try:
            extra = json.loads(side.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            extra = {}
        for k in ("title", "author", "source", "duration"):
            if not meta[k] and str(extra.get(k) or "").strip():
                meta[k] = str(extra[k]).strip()
    meta["source"] = meta["source"] or "服务器文件"
    log("4/5 to_note (API)")
    note = make_note(cleaned, meta, "mixed", work, template="note_text")
    if args.text_title:
        note = _force_note_title(note, args.text_title)
    print("note:", note)
    if args.no_publish:
        log("5/5 publish skipped (--no-publish)")
        print("done:", note)
        return 0
    log("5/5 publish -> shipin-biji")
    note_title = _note_title(note.read_text(encoding="utf-8")[:2000]) or note.stem
    # --force 重跑时若 to_note 起了新标题 → 删掉上次发布的旧笔记文件（在 publish 的 pull 之后删）
    remove = [old.name for old in prev if old.name != note.name]
    dst = publish(note, note_title, remove=remove)
    (work / "PUBLISHED").write_text(datetime.datetime.now().isoformat(timespec="seconds"), encoding="utf-8")
    print("published:", dst)
    return 0


def main():
    ap = argparse.ArgumentParser(description="link -> download -> transcribe -> clean -> note -> publish")
    ap.add_argument("url", nargs="?")
    ap.add_argument("--text-file", default=None, help="纯文本直通模式：读这个文件里的文本，跳过下载/转写/清洗，直接 to_note + 发布")
    ap.add_argument("--text-author", default="", help="文本模式：作者（默认空 → 显示 未知作者）")
    ap.add_argument("--text-title", default="", help="文本模式：标题（默认空 → to_note 自拟）")
    ap.add_argument("--text-source", default="", help="文本模式：来源（默认 服务器文件）")
    ap.add_argument("--text-duration", default="", help="文本模式：时长（如 00:25:58）")
    ap.add_argument("--no-publish", action="store_true", help="do not push to the site repo")
    ap.add_argument("--work-dir", default=None)
    ap.add_argument("--ep", type=int, default=1, help="episode number (kanpp / hongguo, default 1)")
    ap.add_argument("--force", action="store_true", help="ignore dedupe: re-run even if this url/id was already published")
    args = ap.parse_args()
    if args.text_file:
        return run_text_mode(args)
    if not args.url:
        raise SystemExit("usage: run.py <url> | run.py --text-file FILE")

    try:
        clean_orphan_chromes()
    except Exception:
        pass

    try:  # best-effort retention in the background (published 2d -> drop heavy; failed 7d -> remove)
        subprocess.Popen([sys.executable, str(ROOT / "cleanup_jobs.py")], cwd=ROOT,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass

    m_ep = re.search(r"#ep=(\d+)", args.url)
    url = args.url.split("#", 1)[0]
    ep = int(m_ep.group(1)) if m_ep else args.ep

    platform = detect(url)
    work_arg = Path(args.work_dir) if args.work_dir else None
    log(f"platform: {platform}" + (f" ep={ep}" if platform in ("kanpp", "hongguo") else ""))

    if not args.force:
        pre_meta = None
        if platform == "douyin":
            did = douyin_video_id(url)
            if did:
                pre_meta = {"id": did}
        hit = find_existing_note(platform, url, pre_meta)
        if hit:
            _report_existing(hit)
            return 0

    try:
        kill_profile_chromes(platform)
    except Exception:
        pass
    log("1/5 download")
    if platform == "xiaohongshu":
        # 小红书：work 目录固定为 JOBS/xiaohongshu/<note_id>；已有 audio.mp3 就直接复用，不再重复下载
        media, meta = fetch_xhs(url, work_arg)
        work = media.parent
    else:
        work = work_arg or (JOBS / platform / datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
        work.mkdir(parents=True, exist_ok=True)
        if platform == "douyin":
            media, meta = fetch_douyin(url, work)
        elif platform == "bilibili":
            media, meta = fetch_bilibili(url, work)
        elif platform == "youtube":
            media, meta = fetch_youtube(url, work)
        elif platform == "kanpp":
            media, meta = fetch_kanpp(url, work, ep)
        elif platform == "hongguo":
            media, meta = fetch_hongguo(url, work, ep)
        elif platform == "x":
            media, meta = fetch_x(url, work)
        elif platform == "weixin":
            media, meta = fetch_weixin(url, work)
        elif platform == "zhihu":
            media, meta = fetch_zhihu(url, work)
        elif platform == "gzh":
            media, meta = fetch_gzh(url, work)
        elif platform == "threads":
            media, meta = fetch_threads(url, work)
        elif platform == "xiaoyuzhou":
            media, meta = fetch_xiaoyuzhou(url, work)
        else:
            raise SystemExit(f"unsupported platform: {platform}")
    try:
        kill_profile_chromes(platform)  # 清掉 fetcher 没杀干净的 chrome（如 CDP 断开后残留）
    except Exception:
        pass
    if not args.force:
        hit = find_existing_note(platform, url, meta)
        if hit:
            _report_existing(hit)
            return 0
    meta["duration"] = probe_duration(media) if media else ""
    print("media:", media)
    print("meta:", json.dumps(meta, ensure_ascii=False))

    if media is None:
        # X text-only post: 文案 is already clean text — skip transcribe & clean
        log("2/5 transcribe (skipped: text-only post)")
        log("3/5 clean (skipped)")
        cleaned = work / "out" / "transcript_cleaned.md"
    else:
        log("2/5 transcribe")
        transcript = transcribe(media, work / "out", dur_seconds(meta.get("duration")))

        log("3/5 clean (API)")
        cleaned = clean(transcript)

    log("4/5 to_note (API)")
    cmt = work / "out" / "comments.json"
    note = make_note(cleaned, meta, platform, work, audio=media,
                     template=("note_text" if media is None else None),
                     comments=(cmt if platform == "threads" and cmt.is_file() else None))
    thread_imgs = []
    if platform == "threads":
        try:
            thread_imgs = threads_images_attach(note, work)
        except Exception as e:  # noqa: BLE001
            print("threads images attach failed:", str(e)[:120], flush=True)
    print("note:", note)

    if args.no_publish:
        log("5/5 publish skipped (--no-publish)")
        print("done:", note)
        try:
            clean_orphan_chromes()
        except Exception:
            pass
        return 0

    if thread_imgs:
        img_dst = SITE_REPO / "public" / "images"
        img_dst.mkdir(parents=True, exist_ok=True)
        for f in thread_imgs:
            shutil.copy(f, img_dst / f.name)
    log("5/5 publish -> shipin-biji")
    dst = publish(note, meta["title"], images=thread_imgs)
    (work / "PUBLISHED").write_text(datetime.datetime.now().isoformat(timespec="seconds"), encoding="utf-8")
    print("published:", dst)
    try:
        clean_orphan_chromes()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
