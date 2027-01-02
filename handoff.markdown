# handoff — video-notes pipeline（视频笔记流水线）

给接手的人/模型看的交接说明：读完这一份就能独立跑下一轮。
最后更新：2027-01-01（UTC）

## 是什么

链接 → 音频/正文 → whisper 转写 → LLM 清洗 → 笔记（摘要 / 导图 / Threads 高赞评论对比）
→ 推到 `shipin-biji` 站点（Astro + Cloudflare Pages 自动部署，https://shipin-biji.pages.dev ）。

## 环境

| 东西 | 位置 |
| --- | --- |
| 沙盒 | instabox `box-bc73aa`（本机 wrapper `./instabox-woyue020`；工作目录 `D:\PARK\instantboxService`） |
| VPS | `root@198.44.20.203`（ssh key `~/.ssh/racknerd_198.44.20.203_ecdsa`） |
| 服务 | VPS `video-notes-web.service`（`/opt/video-notes-web/video-notes-web.py`，:8880） |
| 页面 | https://shipin-biji.pages.dev/pipeline （Pages Function 反代到 VPS） |
| pipeline 仓库 | `woyue020-glitch/video-notes-pipeline` → 沙盒 `/data/home/vnp-push/video-notes-pipeline` |
| site 仓库 | `woyue020-glitch/shipin-biji` → 沙盒 `/data/home/shipin-biji-repo`（推 main 自动部署） |

沙盒被挂起（空闲 / cooldown）后：`./instabox-woyue020 resume box-bc73aa`，或调 VPS `GET /api/wake`。
沙盒空闲 10 分钟会被服务 `idle_suspender` **主动 pause**（正常 pause：不产生 cooldown，会清「连续 max-run」计数）。

## 唯一入口：VPS 队列（不要再直接 `run.py`）

```bash
# 提交（可一次多个链接，支持 --force）
ssh -i ~/.ssh/racknerd_198.44.20.203_ecdsa root@198.44.20.203 \
    '/opt/video-notes-web/submit.sh "<url1>" ["<url2>"] [--force]'      # → {"ids":["jN"]}

# 状态（box 状态 + 最近 job：id / status / step / url / error）
ssh -i ~/.ssh/racknerd_198.44.20.203_ecdsa root@198.44.20.203 '/opt/video-notes-web/status.sh'

# 历史日志（每个 job 结束/失败都追加一条，含完整 log）
ssh -i ~/.ssh/racknerd_198.44.20.203_ecdsa root@198.44.20.203 'tail -1 /opt/video-notes-web/jobs.jsonl'
```

- worker 是**单线程串行**：一次只跑一个 job（自动唤醒沙盒、去重、发布）
- **不要**在沙盒里直接 `instabox exec … run.py`：不进队列、`jobs.jsonl` 没记录，而且可能跟队列任务抢固定的 CDP 端口/Chrome profile
- 不要随便 `systemctl restart video-notes-web`：重启会清空内存里的 job 列表（`jobs.jsonl` 还在），并会打断正在跑的 job；重启前先确认队列空
- `run.py` 手工跑也可以（`python3 run.py <url> [--no-publish] [--force]`），但日志重定向要带 stderr：`> x.log 2>&1`

## 服务端行为（video-notes-web.py）

- `jobs.jsonl`：job 结束追加 `at/id/url/force/status/step/exitCode/error/note/log`（可用 `VNP_JOBS_LOG` 改路径）
- `idle_suspender`：无排队/运行 job 且空闲 `VNP_IDLE_SUSPEND_MIN`（默认 10）分钟 → `instabox suspend`（正常 pause，不产生 cooldown）
- cooldown 时间显示为**北京时间（UTC+8）**（`_cooldown_cn`）
- `cleanup_loop`：每 6h 在 box running 时跑 `cleanup_jobs.py`
- `/api/wake`、`/api/run`（`{"links":"…","force":false}`，header `X-Pipeline-Token`）、`/api/state`、`/api/episodes`

## 已支持的平台（11）

抖音、小红书、B站、YouTube、X（text-only 推文/图文）、视频号（元宝 cookie）、知乎（cookie）、
微信公众号（SSR）、Threads（text-only） 、kanpp.tv、红果。

细节：`README.md`、`docs/支持的视频平台与使用方法.md`、`fetchers/<平台>/README.md`。

- 笔记 frontmatter：`title/author/source/date/duration/description/platform` + `summary`（三段论）+ `mindmap`（markmap）
- Threads 额外：正文末尾 `## 高赞评论对比`（引用评论原文 ≤120 字、按实际主题分组、`（作者本人）` 标注）
- 纯文字帖（X/视频号图文/知乎/公众号/Threads）跳过下载/转写/清洗，走 `note_text` 模板

## 最近改动（2026-12-27 ~ 29）

- Threads 支持（含 `threads.com/share/<code>` 分享链接、回复去重、is_author 修正）
- 小红书：`xhs_meta` 3 次重试 + `_xhs_meta_ok`、标题兜底、`xhs_fetch` 失败重试 1 次、失败截图 `<work>/xhs-page.png`、
  **关闭未登录登录弹窗**（`.close-circle` / `.mask` / Escape，轮询每 10 轮再试）
- `run.py`：`clean_orphan_chromes()`（run 前后杀 ppid==1 且 >10min 的 pipeline chromium）、
  `kill_profile_chromes(platform)`（下载前后杀同 profile 的**孤儿树**；不动活的 fetcher 浏览器）、
  profile hints 覆盖 xhs/threads/zhihu/douyin/bilibili/youtube
- VPS：`jobs.jsonl`、`idle_suspender`、UTC+8 cooldown、`submit.sh` / `status.sh`
- site：`content.config.ts` 枚举 + `index.astro` platforms 加了 知乎 / 微信公众号 / Threads / 截图整理

## 小红书 Moltskin 试点（2026-12-29 起 · 2026-12-30 默认关闭）

> **结果：失败，已回退默认（VNP_XHS_MOLTSKIN 默认 0 / 用系统 chromium）。** 2026-12-30 j23（小红书）用 moltskin 内核跑
> `xhs_fetch`：页面加载后被 rednote 反复弹回首页（`bouncedTo https://www.rednote.com/`）→ 300s 超时 ×2；
> 同一链接 / 同一 profile 换回系统 chromium 手动跑，一遍就拿到直链（8.6MB）。需要再试可设 `VNP_XHS_MOLTSKIN=1`。
>
> 更深一层（2026-12-30 发现）：rednote 笔记页**加载完成后偶发渲染进程卡死**（`Runtime.evaluate` 全部 10s 超时、
> 截图 `Internal error`）——默认 chromium 也会。`xhs_fetch.js` 已加兜底（pipeline `0c29923`）：evaluate 都有 10s 超时；
> 轮询连续 3 次 evaluate 超时 → `Page.navigate` 重新加载该页再继续。（j25 复用 audio.mp3 已发《高颜值女生身边的同性恋朋友》。）


- 背景：默认 chromium headless 的指纹是 `HeadlessChrome/154 · Linux · UTC · 800x600 · en-US`，容易吃红书风控
  （登录弹窗 / `xhs_meta kept landing on login/empty page` / 300s 超时）
- 试点：`run.py` 里 `_xhs_env()` 给 `xhs_meta.js` / `xhs_fetch.js` 传
  `CHROME_BIN=/data/home/moltskin/moltskin-chrome.sh` + `TZ=Asia/Shanghai`（wrapper 带 `--moltskin-*` flags：
  Windows-Chrome 159 指纹、zh-CN、1920x1080、canvas/audio 噪声等）；`VNP_XHS_MOLTSKIN=0` 可一键回退系统 chromium
- 内核：`/data/home/moltskin/moltskin-chromium/chrome`（Chromium 159.0.8154.113 补丁版，SHA-256 校验过；总 766MB）
- 其它平台暂未启用；观察点：xhs_meta 第 1 次通过率 / 登录弹窗超时频次 / `300012 IP at risk`
- 已实测：真实 xhs profile（`/data/home/xiaohongshu-mp3/chrome-profile`）配 moltskin 内核可跑通 xhs_meta（无登录弹窗）

### 指纹对比（2026-12-29 实测，headless+CDP）

| 项 | 系统 chromium | Moltskin 内核 |
| --- | --- | --- |
| UA | `HeadlessChrome/154 · X11; Linux x86_64` | `Chrome/159 · Windows NT 10.0; Win64` |
| platform | `Linux x86_64` | `Win32` |
| languages | `en-US, en` | `zh-CN, zh` |
| 时区 | `UTC` (offset 0) | `Asia/Shanghai` (offset -480) |
| screen | `800x600@1` | `1920x1080@1` |
| hardwareConcurrency / deviceMemory | 4 / — | 8 / 8 |
| WebGL | `ANGLE (Google, Vulkan … SwiftShader …)` | `ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 … Direct3D11 …)` |
| canvas toDataURL | 29650 B | 29910 B（噪声生效，同会话内稳定） |
| navigator.webdriver | false | false |

- **坑：不加 `--enable-unsafe-swiftshader` 时 Moltskin 的 WebGL 是 null**（无 GPU 环境）。已写进 wrapper 的 flag 列表；加完 WebGL 正常返回伪装的 RTX 3060
- canvas 噪声同一会话内两次 `toDataURL` 结果一致（不会每次请求变）
- 改不了的：底层仍是 Linux 沙盒、出口是 RackNerd LA 的机房 IP（红书 `300012 IP at risk` 的主因之一）
- wrapper：`/data/home/moltskin/moltskin-chrome.sh`（一个可复用的 `CHROME_BIN`；`TZ=Asia/Shanghai`、Windows-Chrome159 指纹 + `--enable-unsafe-swiftshader`）

## 2026-12-30 修复：对话笔记说话人重复

- 现象：《北大硕士裸辞…》里同一句被写成 `{s:说话人B}：…` 和 `{s:说话人A}：…` 两遍，还夹了很多空行
- 原因：声纹 diarization 噪声大（小节 seq 出现 `B1.1 A1.1 B2.9 A1.8 B1.3 A11.5 B2.3` 这种 1–2 秒碎片），
  而 prompt 要求「轮次顺序和人数必须跟 seq 一致」→ LLM 复制原文凑轮次
- 修复（pipeline `88569f7`）：
  - `to_note.py` `diarize_sections`：丢弃 <1.5s 的碎片跑（只剩碎片时退到 <0.8s），并合并相邻同说话人
  - `to_note.py` 新增 `merge_duplicate_dialogue_turns()`：相邻的重复轮次（同一句文本换个说话人）删掉；压 3+ 空行；`##` 前补空行
  - `prompts/note.md`：同一句原文只能写给一个说话人；seq 的短碎片可并入主要说话人（少分一轮没关系）
- 已重新生成《北大硕士裸辞…》→ 标题变成《我，北大硕士，裸辞大厂后才发现生活另有出路｜好奇韩大爷》（67 turns、无重复），
  站内替换旧文件（site `d0b021f`）；顺手对《不过尔尔，无心自困》做了同样的去重
- **后续（2026-12-30，V2b 提示词）**：A/B 实测后把对话规则改成「`seq` 只是参考；每轮=连续切片、半句/插话也行；允许被打断
  （`——`/`……`）；语义+seq 一起看；不能把同一句复制给两人；**必须保留全部 `## mm:ss–mm:ss` 标题**」
  （pipeline `857361c`，记录见 `docs/dialogue-prompt-ab-2026-12-30/README.md`：V1 72 轮/1 重复/覆盖率 .993，
  V2b 0 重复/覆盖率 1.000/59 标题；`normalize_speaker_tags` 兼容 `{ s: X }` 空格）
  - 用它重新生成并发布：**《北大硕士裸辞后的生活转向》**（`src/content/notes/北大硕士裸辞后的生活转向.md`，
    site `d9a01e8`；68 turns、0 重复、59/59 标题），删掉旧文件名；补了 categories.json（心理与成长）
  - 注意：to_note 每次输出的标题会变（同篇多次跑出过 3 种标题），换标题=换 slug/URL；且新提示词偶尔仍会少标题
    （一次跑丢了 `06:12/09:27`），重跑一次即 59/59 —— 生成后最好检查 `^## mm:ss` 数量 = 源文小节数

## 2026-12-31 Threads 帖子图片

- `threads_fetch.js` 收集卡片里的图片（排除头像 alt=profile picture），优先 `srcset` 的高分辨率 URL（`dst-jpg_e35_tt6`，比 `src` 的 s320x320 大 ~10 倍）
- `run.py`：下载到 `work/images/threads-<code>-N.jpg`（原帖 + 作者补充回复，按 URL 去重）→ `out/images.json` → 笔记正文（`## 高赞评论对比` 前）插入 `![原帖图片 N](/images/…)` → 发布时复制到站点 `public/images/`（`git add public/images`）
- 不做识图/OCR（用户要求“直接存图”）；示例：《Marketing与GTM快速入门框架》带 6 张原帖图
- 注意：Threads 的 `Runtime.evaluate` 偶发卡死（同 rednote），threads_fetch 有 15s race + 重试；probe 里也遇到两次

## 2026-12-31 小红书纯 HTTP 快路径（xhs_http.py）

- 起因：小红书笔记页被登录墙/白屏挡住时，浏览器轮询 `performance` 拿不到视频直链（超时 300s×2）
- 解法（websearch 得来）：页面 HTML 的 `window.__INITIAL_STATE__.noteData.data.noteData` 里就有
  `video.media.stream.h264[0].masterUrl`（公开 CDN 直链，无需 cookie/Referer）、`originVideoKey`、`imageList`；
  **必须用移动 UA（iPhone Safari）**，桌面 UA 会落到登录页
- `fetchers/xiaohongshu/xhs_http.py`：移动 UA 抓页面 → 解析 state → 输出 JSON / `--download out.mp4`；
  `run.py` 的 `fetch_xhs()` **先试它**（带重试，SSL handshake 偶发超时），成功就跳过浏览器；失败/非视频才回退浏览器路径
- 另修：`xhs_fetch.js` 重建直链时保留原 `xsec_source`（之前写死 app_share，pc_share 的 token 对不上），且一律先试干净直链
- 另：`xhs_fetch.js` evaluate 也直接读 `__INITIAL_STATE__` 的 `masterUrl`/`originVideoKey`
- 验证：`https://xhslink.com/o/35vdGJYDApJ`（《【大跌】黄金的正确处理方式》，type=video，8:39，65MB）走通

## 2027-01-01 页面新入口：「粘贴文本」直通开关

- 页面（`shipin-biji/src/pages/pipeline.astro`）加模式切换：「贴链接」/「粘贴文本」；贴文本 → `POST /api/run {"text": "..."}`
- VPS（`video-notes-web.py`）：`/api/run` 接受 `text` → job `kind: text`（`url` 显示为「文本：前40字…」，`_text` 存全文、快照时剔除）；
  `process()` 把文本写到 `/tmp/vnp_text_<hash>.txt` → `instabox cp` 到 `/data/home/pipeline-jobs/text/<hash>/input.txt` →
  `run.py --text-file ...`
- `run.py` 新增 `--text-file`：**跳过下载/转写/清洗** → `to_note --platform mixed --template note_text`（小标题 + summary + mindmap）→ publish；
  platform/source 都是「服务器文件」；**去重**按正文（去空白）sha1 前 12 位：`/data/home/pipeline-jobs/text/<hash>/PUBLISHED` 存在 → 输出 `already published` 不再发
- 页面对 text job 的步骤条只显示 检查沙盒 → 整理笔记 → 发布（跳过下载/转写/清洗）；文本失败不给「重试」按钮（重新粘贴即可）
- 冒烟测试已过（发了一篇测试笔记并删除）

## 协作约定：改动走「分支 → PR → 合并」

自 2027-01-01 起，本仓库和 shipin-biji 的改动：**新建分支 → 提交 → 开 PR → 合并**（gh pr merge），不要直接 push main。

### 2027-01-01 已发布链接显示文章标题

- VPS `video-notes-web.py`：job 完成（含 already published）时记 `noteTitle` = 笔记文件名去掉 `.md`
- 页面 `pipeline.astro`：「已发布：<文章标题> ↗」链接文字用 `job.noteTitle`（无则回退「打开文章」）
- 已按新流程合并：shipin-biji PR #1（分支 `pipeline-note-title-link` → merge `47fc4e1`）

## 2027-01-01 小宇宙（播客）平台

- `fetchers/xiaoyuzhou/xiaoyuzhou_fetch.py`：纯 HTTP（无需浏览器/cookie），解析 `www.xiaoyuzhoufm.com/episode/<eid>` 的 `__NEXT_DATA__`
  （title / pubDate / duration / description / `enclosure.url` 或 `media.source.url` = media.xyzcdn.net 的 m4a）→ `--download out.m4a`
- `run.py` `fetch_xiaoyuzhou()`：m4a → ffmpeg `audio.mp3`；`author` = 播客名（podcast.title）；`date` 用 pubDate 转 UTC+8；
  付费/私密单集（payType != FREE / isPrivateMedia）报错
- 站点 schema enum + index 筛选加了「小宇宙」；to_note PLATFORM_LABELS 加 `xiaoyuzhou: 小宇宙`
- 样例：《167.相亲坦白局：从因子筛选到认识自己》（财自由，78 分钟）走通

## 2027-01-01 日历页（/calendar/）

- `src/pages/calendar.astro`：月份小日历（有发布的日子高亮 + 篇数，点日期跳到当天）+ 按天倒序时间线；Base 导航加「日历」
- 「发布日」= `scripts/gen-publish-dates.mjs`（package.json 的 build 前置）从 git 历史生成 `src/data/publish-dates.json`（已 gitignore）：
  首次新增该笔记的提交日期（UTC+9）；workflow checkout 改 `fetch-depth: 0`
- 根提交 `3d3273e` 一次性导入的 384 篇用 frontmatter `date` 兜底（383 篇有日期）；`git log -M` 解析改名 → 改名笔记继承旧名日期；
  只输出当前存在的笔记（519 篇）
- calendar.astro 在 publish-dates 缺失该 slug 时退回 frontmatter date

## 2027-01-01 code review（9 条）+ simplify（8 处）修复批次

- review（全 nit）：`merge_duplicate_dialogue_turns` 只去重 >8 字的相同句（保留「对。」短插话）；`run_text_mode` 用 frontmatter title
  当 commit message、`--force` 换标题时删旧笔记；xhs_http 遇到图文直接报「小红书图文笔记暂不支持」；`publish()` 只 `git add`
  本次图片路径 + 打印 `note-title:` 行（VPS 优先用它当链接文字）；`xhs_http.parse_state` 的 `</script>` 切片 guard；
  VPS 文本临时文件用完删、上传后 `job.pop("_text")`（simplify）
- simplify：run.py `_last_json()` helper 替换 7 处重复解析；text 模式 work 目录 = input.txt 所在目录（不再重复算 sha1）；
  `normalize_speaker_tags` 合并单 regex；`_threads_save_images` 去多余 import；calendar.astro 去掉 byMonth 二级索引；
  pipeline.astro 文本/链接提交共用 `postRun()`；gen-publish-dates 同路径不读两次 frontmatter
- 合并：pipeline PR #3（review）/ #4（simplify）；shipin-biji PR #5（gen-publish-dates 改名）/ #6（simplify）

## 2027-01-01 作者页（/authors/ + /authors/<slug>/）

- `src/lib/author.ts`：`authorName`（空 → 未知作者）、`authorSlug`（小写、空格→`-`、保留 `\p{L}\p{N}\p{M}_-`，空 → unknown）、
  `authorHref` → `/authors/<slug>/`、`groupByAuthor(notes)`（按 slug 分组，组内 date 倒序 + title 排序）
- `src/pages/authors/index.astro`：作者总览（按篇数降序）；`src/pages/authors/[slug].astro`：单个作者全部笔记
- 首页卡片 / 系列卡 / 笔记页作者名改为作者页链接；Base 导航加「作者」
- 合并：shipin-biji PR #8（功能）/ #9（`.author-page > h2` 限定，不覆盖 `.note-list h2`）/ #10（simplify）

## 2027-01-01 code review（6 条）+ simplify 批次（作者页 + 文本模式）

- review（全 nit）：`publish(..., remove=())` 在 `git pull --rebase` 之后删旧笔记文件（pull 前删会被 rebase 拒绝）；
  dedupe 命中分支（含 text 模式）也打 `note-title:`；`run_text_mode` docstring 改成真实契约；
  `_print_note_title` 折叠空白/换行（VPS 单行正则）；删除一次性脚本 `pr_fix_review.sh`
- simplify：run.py 三处重复的「already published / published / note-title」抽成 `_report_existing(note_md)`；
  作者页共用 `groupByAuthor`；`authorSlug` 改单行正则
- 合并：pipeline PR #6（review）/ #7（simplify）；shipin-biji PR #9（CSS）/ #10（simplify）

## 2027-01-02 批量导入已有转录稿（孙宇晨《财富自由革命之路》145 篇）

- 本地已有 145 篇 ASR 转录 md（frontmatter title/source/duration + `## Raw Transcript` + 行首 `[HH:MM:SS]`），
  跳过下载/转写/清洗，走「文本直通」（note_text 模板：小标题+摘要+导图）→ 发布；作者 孙宇晨；platform 服务器文件
- 走 VPS 队列的文本任务（POST /api/run `{"text": …}`）：排在 URL 任务后面按顺序跑（001–007 先直接跑完后，余下 138 篇为 j20–j157）
- 元数据：队列只传文本 → `run.py` 文本模式读工作目录里的 `meta.json`
  （`pipeline-jobs/text/<sha1(去空白正文)[:12]>/meta.json` 预放 title/author/source/duration；CLI `--text-author/-title/-source/-duration` 优先）；
  `--text-title` 给了就强制写回 frontmatter（LLM 会把非空标题擅自改写）
- 标题去掉「孙宇晨：」前缀、保留集数序号；正文去掉 `## Raw Transcript` 和大段 `[HH:MM:SS]`；集数标题 145 个无重名
- 工具：本地 `vnp-batch-text.py <目录或文件...> --author 孙宇晨 [--limit N] [--dry-run]`：
  解析（frontmatter/时间戳/作者前缀）→ 写 meta.json 侧车 → 提交队列；已发布（PUBLISHED）或已入队（同 hash）自动跳过，可重复运行
- 合并：pipeline PR #9（文本模式元数据参数）/ #10（_force_note_title）/ #11（meta.json 侧车）

## 2027-01-02 事故：cooldown 清空队列（issue #13）+ 修复

- 经过：138 篇文本任务（j20–j157）入队后，沙盒 22:15 UTC 连续跑满 free 档 max-run 进入 machine_cooldown
  （cooldownUntil 22:27:19Z）；j18 YouTube 转写失败，worker 随即取下一个 → j19–j159 每 2 秒就 wake 失败一个 →
  6 分钟内 138 篇全被判 error、队列被清空。**不是**服务重启丢内存队列（服务没重启，pid 481023 一直在）
- 修复 `video-notes-web.py`：`process()` 里 `ensure_running` 因 `machine_cooldown` 失败时不再直接 error，
  按 `_cooldown_secs_left()` 睡到冷却结束再重试（单次最多 300s，总上限 3 小时；`/api/state` 显示「沙盒冷却中，约 N 分钟后自动重试…」）
- 修复 `vnp-batch-text.py`：/api/state 里只有 `status ∈ queued/running/waking` 才算已入队（error 的会被重新提交）
- 恢复：j160 跑完后部署新 `video-notes-web.py`（VPS 备份 `.bak-20270102`）重启 → 重新提交 → 138 篇入队（新编号 j1–j138），已发布 7 篇自动跳过
- 后续（issue #13 建议，已实现，待队列跑空自动部署）：
  - `pending.json`：未结束 job（queued/running/waking）入队/结束时写盘；启动 `restore_pending()` 重新入队
  - 启动后台 `restore_from_scan()`：扫沙盒 `pipeline-jobs/text`（有 meta.json + input.txt、无 PUBLISHED）→ 不在队列且非终态 error 的重新入队
    （恢复的 job 无 `_text` 时直接用盒里已有的 input.txt 跑）
  - `jobs.jsonl` 记录加 `hash`（终态 error 的 hash 不再被自动重排，防重启重试死循环）
  - 对账：`python3 /opt/video-notes-web/video-notes-web.py --reconcile`（pending.json / 活跃队列 / 盘上未完成文本目录）
  - 部署：VPS `/opt/video-notes-web/deploy_after_drain.sh` watcher，每 60s 看 /api/state，0 活跃任务时备份旧文件、换 `video-notes-web.py.new`、restart（日志 `/var/log/vps_deploy_after_drain.log`）

## 2027-01-02 批量导入收尾：140/145 发布 + author/title 修复 + 5 篇被内容审核拦

- 队列结果（23:41–01:15 UTC）：138 篇文本任务 133 done / 5 error（均为 MiniMax `HTTP 422 input new_sensitive (1026)`）
  + 之前 001–007 = 140/145 已发布
- 5 篇被拦（MiniMax 输入内容审核，测前缀 ~274 字含 江泽民/习近平/李克强 等即触发；不是 token 长度问题）：
  035《权力的游戏》与互联网战争相似性、066【番外】新文化趋势（演讲）、100【荐书】我们的使命与担当、
  112【医疗】中医与巫师、123【家人边界】三观决定家庭的财富（hash 0ed1ee790a83/3a557539709b/7f2ebd1f11b2/925db03b9456/c66510bc76a7，目录有 out/rerun.log，无 PUBLISHED）
- 修复 1：`vnp-batch-text.py` 的 items 缺 `author` 字段 → meta.json 侧车 author 为空 → 120 篇 author 空/「孙雨辰」等（LLM 猜的）
  已补 `"author": author`；已发布的 140 篇已在 shipin-biji 修 author 为 孙宇晨（commit `dae5a4f`，deploy success）
- 修复 2：`run_text_mode` 只有 `--text-title` 才 `_force_note_title`；队列走侧车 title 时没生效 → 50 篇被 LLM 改了标题
  已改成 `if meta["title"]:`（pipeline PR #16 已合并）；已发布的 50 篇按侧车原题重命名（同 commit `dae5a4f`）
- 恢复后 service 01:16 自动重启（watcher deploy）→ `restore_from_scan` 把 5 个未完成文本目录重新入队 → 仍 422

## 2027-01-02 兜底模型（Cloudflare Workers AI）+ 5 篇补完：145/145

- `clean_api.py` 加可选 `[fallback]` provider（config.ini 段，不入库；`config.ini.example` 有模板）：
  主模型调用抛 `OSError`（HTTPError/URLError/读取超时）→ 换 fallback 重试一次；`extra` 字段可传 `{"chat_template_kwargs": {"enable_thinking": false}}`；
  `_nonstream` 容忍 `message.content == null`。pipeline PR #18（功能）/ #19（review 修：catch OSError、去掉 dead `_is_fallback`）/ #21（simplify：`_read_provider` 共用解析、`_truthy`、主模型失败后本进程后续直接用兜底、空回复也走兜底）
- 沙盒 `mp3-to-md/config.ini` 加了 `[fallback]`：Cloudflare Workers AI OpenAI 兼容接口
  `https://api.cloudflare.com/client/v4/accounts/a2cc175a92fa037a63204fc222aee543/ai/v1`，model `@cf/google/gemma-4-26b-a4b-it`，stream=no，max_tokens=8192
- MiniMax 422 `input new_sensitive (1026)` → 自动切 gemma（实测约 16s 出稿，标题由 `_force_note_title` 改回原题）
- 5 篇重新入队（j6–j10）→ 全部 done publish：035 / 066 / 100 / 112 / 123，author=孙宇晨、标题正确，deploy success
  → **145/145 全部发布**
- `vnp-batch-text.py`：`ib()` 剥掉本机 http(s)_proxy/all_proxy 环境变量（instabox CLI 直连 API，走代理会失败）

## 已知问题 / 待办

1. **沙盒中途被 pause（2026-12-29 05:32:50Z）**：j5 转写到 120/225s 时 box 被 pause，j5 在 VPS 侧 error
   （`取不到任务日志`）；但 resume 后盒内进程继续跑完并发布。**不是** `idle_suspender`（journal 无 `[idle]`）——
   怀疑是 instabox 自己的 auto idle pause 把 background exec 判成空闲。若复现：跑 job 期间定时 touch / 查 instabox 文档。
2. **小红书登录墙**：profile 从没登录过（只有游客 cookie `a1/gid/…`；`web_session` 是游客 session）。
   rednote 会随机弹 `Log in` 弹窗挡播放器 → `xhs_fetch` 轮询不到直链 → 300s 超时 → 重试仍超时（"xhs_fetch failed"）。
   现在会先尝试点掉弹窗；根治 = 给 `/data/home/xiaohongshu-mp3/chrome-profile` 登一次账号（需要用户提供 cookie 或 headed 登录）。
3. **`xhs_meta kept landing on the login/empty page (3 tries)`**：间歇性 IP 风控，过一阵重试即可。
4. **平台值越界会让全站部署失败**：`platform` 必须同时出现在 `src/content.config.ts` 的 `z.enum` 和
   `src/pages/index.astro` 的 `platforms`；否则 Astro build ↑ `InvalidContentEntryDataError` → Cloudflare 不部署
   （2026-12-28 「截图整理」就卡过一次，卡了 9 条笔记）。
5. 偶发 `WebSocket is not open: readyState 3 (CLOSED)`（CDP 断）——`xhs_meta` 3 次重试 / `xhs_fetch` 1 次重试兜住。
6. **别误杀别人的 chrome**：`kill_profile_chromes` 只杀孤儿树（root 浏览器 ppid==1）；无差别杀会把正在跑的 fetcher 杀掉
   （曾误杀 j6 的 chrome）。
7. 遗留 chromium 曾占 3.7GB（>1 天孤儿）；现已一次性清过 + `clean_orphan_chromes` 每次 run 自动清。

## 沙盒清理记录（2026-12-29）

另一 session 按审计清单清过，`/data` 现在 16G 用 / 3.9G 可用（81%）：

- **已删**（~370M）：`liteloadercc-eval-20261228`（136M）、`douyin-api-test`（105M）、`hkj-yue-test`（67M）、
  `crisp-eval-20261217`（28M）、`kr-wave1`（24M）、`video-notes-handoff`（11M）、独立 `/data/home/mp3-to-md`（30M，无独一份配置）、
  `runpy-*.log`
- **保留（别删）**：`material-pipeline`（576M，雪梨课程流水线的验收副本：百度网盘授权/飞书归档/第181课验收记录）、
  `Library` + `xwechat_files`（个人微信数据）、`yt-pot-venv`、`diarization`、五个平台 profile、`whisper-venv`、`models`、
  `china-market-research`、`mofcom-backfill`、`vnp-push/video-notes-pipeline`、`shipin-biji-repo`
- **`pipeline-jobs`（129M）**：不手动清 —— `cleanup_jobs.py` 自动管（已发布 >2 天删重中间产物、保留 notes/meta.json/PUBLISHED，
  小红书目录保留以复用 audio；失败/未发布 >7 天整目录删）。先看清单可 `python3 cleanup_jobs.py --dry-run`
- **VPS `/opt/video-notes-web` 没闲置、别删**（2026-12-29 仍 active，jobs.jsonl 里有当天 j3–j6 记录）
- zhihu profile 实际是 `/tmp/zhihu-cdp-profile`（`zhihu_fetch.js` 默认 `os.tmpdir()`），不是 `/data/home/zhihu-mp3`（不存在）；
  `run.py` 的 hint 已修正（`6cf7281`）
- 本地 repo：scratch 归档到 `archive/vnp-edit-scratch-2026-12-29/`；根目录 41 张旧调试截图（5.5MB）、重复的 `instabox-proxy-kit-*.zip`、
  archive 里 8 张忽略截图已删

## 常用命令

```bash
# 站点部署状态
ssh -i ~/.ssh/racknerd_198.44.20.203_ecdsa root@198.44.20.203 \
  'systemctl status video-notes-web --no-pager | head -5'

# 在沙盒里看 site repo 的 CI
./instabox-woyue020 exec --timeout 60 box-bc73aa -- bash -c \
  'cd /data/home/shipin-biji-repo && gh run list --limit 5'

# 本地工作副本（无 remote，只做编辑）；改完要 cp 到沙盒 repo 再 commit/push
#   D:\PARK\instantboxService：vnp-edit/（编辑区）、pipeline-docs/（文档镜像）、video-notes-web.py
```

## 相关文件

- 本地：`vnp-edit/run.py`、`vnp-edit/threads_fetch.js`、`vnp-edit/xhs_fetch.js`、`video-notes-web.py`
- 沙盒：`/data/home/vnp-push/video-notes-pipeline/`（run.py + fetchers + md-to-note + mp3-to-md）
- 记忆：`~/.claude/projects/D--PARK-instantboxService/memory/`（instabox cooldown 规则等）
