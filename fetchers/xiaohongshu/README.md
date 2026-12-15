# 小红书 (Xiaohongshu)

下载一条笔记的视频音频为 MP3。

## 用法

```bash
cd /data/home/vnp-push/video-notes-pipeline/fetchers/xiaohongshu
npm install
node xhs_fetch.js <noteUrl> <outMp3>
node xhs_meta.js <noteUrl>     # 只要元数据（作者、发布时间、简介）
```

`<noteUrl>` 可以是 `xhslink.cn` 短链或小红书笔记链接。

环境变量：`XHS_CDP_PROFILE`、`XHS_CDP_PORT`（默认 9225）、`CHROME_BIN`。
