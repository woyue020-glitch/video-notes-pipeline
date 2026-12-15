# 红果 (Hongguo)

下载红果短剧某一集或多集，输出 MP3。

## 用法

```bash
cd /data/home/vnp-push/video-notes-pipeline/fetchers/hongguo
npm install
node hongguo_fetch.js <series_id|分享链接> --ep <n|a-b|all> --out <目录>
```

示例：

```bash
node hongguo_fetch.js 7708746364141718552 --ep 1 --out ./hg-7708746364141718552-ep1
node hongguo_fetch.js 7708746364141718552 --ep 1-10 --out ./hg-7708746364141718552
node hongguo_fetch.js 7708746364141718552 --ep all --out ./hg-7708746364141718552
```

需要 Node.js、ffmpeg、ffprobe。`--out` 里已有 MP3 的集会自动跳过。

授权 GPL-3.0，见 `NOTICE` 和仓库根 `LICENSE`。
