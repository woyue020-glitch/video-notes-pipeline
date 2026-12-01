#!/usr/bin/env python3
"""B站转 MP3 — tiny web service (stdlib only, no Flask needed).

Env: BILI_PORT (default 8083), BILI_MAX_AGE_DAYS (converted files are
deleted after this many days; default 7).

Routes:
  GET  /                  -> index.html
  POST /api/convert       -> {"url": "..."} -> {"ok": true, "job_id": ...}
  GET  /api/status/<id>   -> job status (poll while working)
  GET  /api/list           -> recent mp3 files
  GET  /files/<name>.mp3   -> download the mp3
"""
import json
import os
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import bili_audio

BASE = os.path.dirname(os.path.abspath(__file__))
FILES = os.path.join(BASE, "files")
os.makedirs(FILES, exist_ok=True)
PORT = int(os.environ.get("BILI_PORT", "8083"))
MAX_AGE_DAYS = int(os.environ.get("BILI_MAX_AGE_DAYS", "7"))

jobs = {}
jobs_lock = threading.Lock()
convert_lock = threading.Lock()  # one browser conversion at a time (CDP port/profile)


def cleanup():
    now = time.time()
    for name in os.listdir(FILES):
        p = os.path.join(FILES, name)
        if name.endswith(".mp3") and now - os.path.getmtime(p) > MAX_AGE_DAYS * 86400:
            try:
                os.remove(p)
            except OSError:
                pass


def run_job(job_id, url):
    def progress(stage, info):
        with jobs_lock:
            jobs[job_id].update({
                "stage": stage,
                "title": info.get("title"),
                "duration": info.get("duration"),
            })

    try:
        with convert_lock:
            info = bili_audio.convert(url, FILES, progress=progress)
        with jobs_lock:
            jobs[job_id].update({
                "status": "done",
                "stage": "done",
                "title": info["title"],
                "duration": info["duration"],
                "file": info["file"],
                "size": info["size"],
                "download_url": f"/files/{urllib.parse.quote(info['file'])}",
            })
    except Exception as e:  # noqa: BLE001 - surface any failure to the UI
        with jobs_lock:
            jobs[job_id].update({"status": "error", "error": str(e)[:300]})


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _file(self, path, ctype, download=None):
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        if download:
            self.send_header(
                "Content-Disposition",
                f"attachment; filename*=UTF-8''{urllib.parse.quote(download)}",
            )
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        p = urllib.parse.urlparse(self.path)
        if p.path == "/":
            self._file(os.path.join(BASE, "index.html"), "text/html; charset=utf-8")
        elif p.path.startswith("/files/"):
            name = urllib.parse.unquote(p.path[len("/files/"):])
            if "/" in name or ".." in name or not name.endswith(".mp3"):
                return self.send_error(400)
            self._file(os.path.join(FILES, name), "audio/mpeg", download=name)
        elif p.path == "/api/list":
            items = []
            for name in sorted(
                os.listdir(FILES),
                key=lambda n: os.path.getmtime(os.path.join(FILES, n)),
                reverse=True,
            )[:20]:
                if name.endswith(".mp3"):
                    st = os.stat(os.path.join(FILES, name))
                    items.append({"file": name, "size": st.st_size,
                                  "mtime": int(st.st_mtime)})
            self._json({"files": items})
        elif p.path.startswith("/api/status/"):
            jid = p.path[len("/api/status/"):]
            with jobs_lock:
                job = jobs.get(jid)
            if not job:
                return self._json({"status": "unknown"}, 404)
            self._json(job)
        else:
            self.send_error(404)

    def do_POST(self):
        p = urllib.parse.urlparse(self.path)
        if p.path != "/api/convert":
            return self.send_error(404)
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return self._json({"ok": False, "error": "请求不是有效的 JSON"}, 400)
        url = (body.get("url") or "").strip()
        if not url or ("bilibili.com" not in url
                       and "b23.tv" not in url
                       and "bili2233.cn" not in url):
            return self._json(
                {"ok": False, "error": "请粘贴 Bilibili 视频链接（bilibili.com / b23.tv）"},
                400,
            )
        cleanup()
        jid = f"job-{int(time.time() * 1000)}"
        with jobs_lock:
            jobs[jid] = {"status": "working", "stage": "starting", "url": url}
        threading.Thread(target=run_job, args=(jid, url), daemon=True).start()
        self._json({"ok": True, "job_id": jid})


if __name__ == "__main__":
    print(f"bili-mp3 server on 0.0.0.0:{PORT}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
