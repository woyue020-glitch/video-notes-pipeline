#!/usr/bin/env node
// xhs_meta.js — read a Xiaohongshu note's metadata (author, publish time,
// description) from the page's __INITIAL_STATE__ in a real Chromium.
// Usage: node xhs_meta.js <noteUrl>
// Env: XHS_CDP_PROFILE (Chrome profile dir), XHS_CDP_PORT (default 9225),
//   CHROME_BIN (chromium binary, default 'chromium').
const CDP = require('chrome-remote-interface');
const { spawn } = require('child_process');

const CHROME = process.env.CHROME_BIN || 'chromium';
// Chrome profile + CDP port are configurable via env vars; the defaults
// are the paths/ports of the original setup.
const PROFILE = process.env.XHS_CDP_PROFILE || '/data/home/xiaohongshu-mp3/chrome-profile';
const PORT = parseInt(process.env.XHS_CDP_PORT || '9225', 10);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const noteUrl = process.argv[2];
  if (!noteUrl) { console.error('usage: node xhs_meta.js <noteUrl>'); process.exit(2); }
  const chrome = spawn(CHROME, [
    '--headless=new', '--disable-gpu', '--no-sandbox', '--disable-dev-shm-usage',
    '--mute-audio', `--remote-debugging-port=${PORT}`, `--user-data-dir=${PROFILE}`,
    '--window-size=1280,800', 'about:blank',
  ], { stdio: 'ignore' });
  const guard = setTimeout(() => { try { chrome.kill('SIGKILL'); } catch {} process.exit(3); }, 180000);
  let client = null;
  try {
    for (let i = 0; i < 30; i++) {
      try { client = await CDP({ port: PORT }); break; } catch { await sleep(1000); }
    }
    if (!client) throw new Error('no CDP');
    const { Page, Runtime } = client;
    await Page.enable();
    await Runtime.enable();
    await Page.navigate({ url: noteUrl });
    await Promise.race([Page.loadEventFired(), sleep(15000)]);
    await sleep(5000);
    const r = await Runtime.evaluate({
      expression: `(() => {
        try {
          const html = document.documentElement.innerHTML;
          const out = { title: document.title, href: location.href };
          const i = html.indexOf('__INITIAL_STATE__');
          out.hasInit = i !== -1;
          if (out.hasInit) {
            const seg = html.slice(i, i + 400000);
            const m = seg.match(/"noteDetailMap"\\s*:\\s*\\{[^}]*"note"\\s*:\\s*\\{/);
            out.hasNoteMap = !!m;
            // pull a few fields with tolerant regexes
            const pick = (re) => { const mm = seg.match(re); return mm ? mm[1] : null; };
            out.noteTitle = pick(/"title"\\s*:\\s*"((?:[^"\\\\]|\\\\.)*)"/);
            out.desc = pick(/"desc"\\s*:\\s*"((?:[^"\\\\]|\\\\.)*)"/);
            out.nickname = pick(/"nickname"\\s*:\\s*"((?:[^"\\\\]|\\\\.)*)"/);
            out.userId = pick(/"userId"\\s*:\\s*"([^"]*)"/);
            out.timeMs = pick(/"time"\\s*:\\s*(\\d{13})/);
            out.type = pick(/"type"\\s*:\\s*"([^"]*)"/);
          }
          out.bodyText = (document.body ? document.body.innerText : '').slice(0, 2000);
          return JSON.stringify(out);
        } catch (e) { return JSON.stringify({ __error: String(e && e.message || e) }); }
      })()`,
      returnByValue: true,
    });
    console.log(r.result.value);
  } finally {
    clearTimeout(guard);
    if (client) { try { await client.close(); } catch {} }
    try { chrome.kill('SIGKILL'); } catch {}
  }
  process.exit(0);
})().catch((e) => { console.error('ERROR: ' + (e && e.message ? e.message : e)); process.exit(1); });
