const CDP = require('chrome-remote-interface');
// Diagnostic helper: dump a YouTube watch page's streaming info (SABR
// URLs, itag formats) to JSON. The primary YouTube route is the yt-dlp
// SABR fork — see README.md. Usage:
//   node yt-geturl.js <watchUrl> [outJson]
// Env: YT_CDP_PROFILE (Chrome profile dir), YT_CDP_PORT (default 9226),
//   CHROME_BIN (chromium binary, default 'chromium').
const { spawn } = require('child_process');
const fs = require('fs');
const CHROME = process.env.CHROME_BIN || 'chromium';
const PROFILE = process.env.YT_CDP_PROFILE || '/data/home/youtube-mp3/chrome-profile';
const PORT = parseInt(process.env.YT_CDP_PORT || '9226', 10);
const OUT = process.argv[3] || 'urls.json';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const watchUrl = process.argv[2];
  if (!watchUrl) { console.error('usage: node yt-geturl.js <watchUrl> [outJson]'); process.exit(2); }
  const chrome = spawn(CHROME, [
    '--headless=new', '--disable-gpu', '--no-sandbox', '--disable-dev-shm-usage',
    '--autoplay-policy=no-user-gesture-required', '--mute-audio',
    `--remote-debugging-port=${PORT}`,
    `--user-data-dir=${PROFILE}`,
    '--window-size=1280,800', 'about:blank',
  ], { stdio: 'ignore' });
  let client = null;
  try {
    for (let i = 0; i < 30; i++) {
      try { client = await CDP({ port: PORT }); break; } catch { await sleep(1000); }
    }
    if (!client) throw new Error('no CDP');
    const { Page, Runtime } = client;
    await Page.enable();
    await Runtime.enable();
    await Page.navigate({ url: watchUrl });
    await Promise.race([Page.loadEventFired(), sleep(15000)]);
    await sleep(8000);
    const r = await Runtime.evaluate({
      expression: `(() => {
        const out = {};
        try {
          const sd = (window.ytInitialPlayerResponse || {}).streamingData || {};
          out.serverAbrStreamingUrl = sd.serverAbrStreamingUrl || '';
          out.formats = (sd.formats || []).map((f) => ({ itag: f.itag, url: f.url || '' }));
          const v = document.querySelector('video');
          if (v) { v.muted = true; v.play().catch(() => {}); }
          out.title = document.title;
          out.href = location.href;
        } catch (e) { out.error = String(e); }
        return JSON.stringify(out);
      })()`,
      returnByValue: true,
    });
    const data = JSON.parse(r.result.value);
    // also grab a live SABR videoplayback URL after playback starts
    await sleep(15000);
    const r2 = await Runtime.evaluate({
      expression: `(() => {
        const entries = performance.getEntriesByType('resource').map((e) => e.name);
        const vp = entries.filter((u) => u.indexOf('videoplayback') !== -1);
        const v = document.querySelector('video');
        return JSON.stringify({ sabrUrls: vp.slice(0, 3), currentTime: v ? v.currentTime : -1, paused: v ? v.paused : true });
      })()`,
      returnByValue: true,
    });
    Object.assign(data, JSON.parse(r2.result.value));
    fs.writeFileSync(OUT, JSON.stringify(data, null, 2));
    console.log(JSON.stringify({ wrote: OUT, itag18: (data.formats[0] || {}).url ? 'yes' : 'no', sabrCount: (data.sabrUrls || []).length }));
  } finally {
    if (client) { try { await client.close(); } catch {} }
    // NOTE: intentionally NOT killing chrome — it stays alive for curl tests.
  }
  process.exit(0);
})().catch((e) => { console.error('ERROR: ' + e.message); process.exit(1); });
