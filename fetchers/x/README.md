# X

只读公开 X 内容：帖子、评论、thread、时间线、搜索、用户、媒体。

## 用法

```bash
python3 fetchers/x/scripts/xkit.py status
python3 fetchers/x/scripts/xkit.py read <x-post-url>
python3 fetchers/x/scripts/xkit.py comments <x-post-url> --count 20
python3 fetchers/x/scripts/xkit.py thread <x-post-url>
python3 fetchers/x/scripts/xkit.py scrape <handle> --count 20
python3 fetchers/x/scripts/xkit.py search "<keywords>" --count 10
python3 fetchers/x/scripts/xkit.py media <x-post-url> --download <dir>
```

状态文件默认 `~/.xkit_state.json`。MIT 授权，见 `LICENSE-muse-xkit`。
