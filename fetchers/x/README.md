# X fetcher (muse-xkit, patched)

Read-only public X access: post, comments, thread, timeline, search,
trends/hot, user, media listing/download. No X login, cookies, API key,
or writes.

Upstream: https://github.com/Jonnyhlkw/muse-xkit
Commit: d2c505e7b01b5406e05035254890510c98e8b996
License: MIT, see `LICENSE-muse-xkit` (Copyright (c) 2026 Jonnyhlkw).
This repository as a whole remains GPL-3.0.

## Local safety patches

- HTTP 429 in the generic fetcher stops the run; no retry, Tor circuit
  rotation, IP/identity change, or endpoint switch to continue that provider.
- Curl treats 429 as definitive and does not proxy-retry it.
- DuckDuckGo, Startpage, Tavily and You.com legs are disabled by default
  because upstream rotates Tor circuits on challenges/rate limits.
  Do not enable them without first removing that behaviour.
- Tor auto-probe and SearXNG autostart are off by default.
- Grok, Weir and syndication external CLIs are disabled.
- Remaining search channels are Nitter public instances, an already-running
  local SearXNG if configured/discovered, Exa anonymous index (429 skips
  the leg), and FxEmbed fallback. Availability is upstream-dependent.

## Use

```bash
python3 fetchers/x/scripts/xkit.py status
python3 fetchers/x/scripts/xkit.py read <x-post-url>
python3 fetchers/x/scripts/xkit.py comments <x-post-url> --count 20
python3 fetchers/x/scripts/xkit.py thread <x-post-url>
python3 fetchers/x/scripts/xkit.py scrape <handle> --count 20
python3 fetchers/x/scripts/xkit.py search "<keywords>" --count 10
python3 fetchers/x/scripts/xkit.py media <x-post-url> --download <dir>
```

State defaults to `~/.xkit_state.json`; never commit state, media, logs,
cookies or keys. Media downloads are host-whitelisted and capped at 50 MB/file.
