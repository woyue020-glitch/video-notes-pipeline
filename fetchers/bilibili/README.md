# B站 (Bilibili)

贴链接转 MP3 的网页工具。

## 用法

```bash
cd /data/home/vnp-push/video-notes-pipeline/fetchers/bilibili
npm install
python3 bili_server.py
# 打开 http://127.0.0.1:8083/ ，贴 B 站链接 → 转 MP3
```

后台运行：`./start.sh`（日志 `server.log`）。

环境变量：`BILI_PORT`（默认 8083）、`BILI_MAX_AGE_DAYS`（MP3 保留天数，默认 7）。
