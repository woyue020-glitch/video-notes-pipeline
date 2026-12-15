# kanpp.tv

下载 kanpp.tv 的单集 MP4。

## 用法

```bash
python3 kanpp_fetch.py --series-id 80612 --episode 2 [--line ruyi] [--out-dir ./out]
python3 kanpp_fetch.py --url https://www.kanpp.tv/tv/<剧名> --episode 2
python3 kanpp_fetch.py --series-id 80612 --list      # 只看线路/集数，不下载
```

`--line` 可选 `ruyi`（默认）、`feifan`、`zy1080`。
