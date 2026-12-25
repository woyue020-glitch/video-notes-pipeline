#!/usr/bin/env node
// zhihu_fetch.js — fetch a Zhihu article / answer / pin / zvideo page with a real
// headless Chromium (zhihu blocks plain HTTP from datacenter IPs with a JS challenge)
// and print the structured data from the page's js-initialData as one JSON line.
//
// Usage: node zhihu_fetch.js <zhihu-url>
// Env: ZHIHU_COOKIE_FILE (default ~/.config/zhihu.cookie), ZHIHU_COOKIE (raw Cookie value),
//      ZHIHU_CDP_PORT (default 9239), ZHIHU_CDP_PROFILE, CHROME_BIN (default chromium)
const CDP = require('chrome-remote-interface');
const { spawn } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

const PORT = parseInt(process.env.ZHIHU_CDP_PORT || '9239', 10);
const PROFILE = process.env.ZHIHU_CDP_PROFILE || path.join(os.tmpdir(), 'zhihu-cdp-profile');
const CHROME = process.env.CHROME_BIN || 'chromium';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function cookiePairs() {
  let s = (process.env.ZHIHU_COOKIE || '').trim();
  if (!s) {
    const f = process.env.ZHIHU_COOKIE_FILE || path.join(os.homedir(), '.config', 'zhihu.cookie');
    try { s = fs.readFileSync(f, 'utf8').trim(); } catch (e) { s = ''; }
  }
  if (!s) return [];
  return s.split(';').map((x) => x.trim()).filter((x) => x.includes('=')).map((x) => {
    const i = x.indexOf('=');
    return [x.slice(0, i), x.slice(i + 1)];
  });
}

(async () => {
  const url = process.argv[2];
  if (!url) { console.error('usage: node zhihu_fetch.js <zhihu-url>'); process.exit(2); }
  const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--no-sandbox', '--disable-dev-shm-usage',
    '--mute-audio', `--remote-debugging-port=${PORT}`, `--user-data-dir=${PROFILE}`,
    '--window-size=1280,900', 'about:blank'], { stdio: 'ignore' });
  let client;
  try {
    for (let i = 0; i < 30; i++) { try { client = await CDP({ port: PORT }); break; } catch { await sleep(1000); } }
    if (!client) throw new Error('cannot connect CDP on port ' + PORT);
    const { Network, Page, Runtime } = client;
    await Network.enable();
    await Page.enable();
    let nc = 0;
    for (const [name, value] of cookiePairs()) {
      try { await Network.setCookie({ name, value, domain: '.zhihu.com', path: '/' }); nc++; } catch (e) { console.error('dbg cookie err', name, e && e.message); }
    }
    await Page.navigate({ url });
    await sleep(4000);
    let raw = '';
    for (let i = 0; i < 30 && !raw; i++) {
      try {
        const r = await Promise.race([
          Runtime.evaluate({ returnByValue: true,
            expression: `(() => { const el = document.getElementById('js-initialData'); return el ? (el.textContent || '') : ''; })()` }),
          sleep(3000).then(() => ({ __timeout: true })),
        ]);
        if (r && !r.__timeout && r.result && typeof r.result.value === 'string' && r.result.value.length > 100) raw = r.result.value;
      } catch (e) {}
      if (!raw) await sleep(1000);
    }
    if (!raw) throw new Error('no js-initialData (blocked / login wall / timeout): ' + url);
    let state = {};
    try { state = (JSON.parse(raw).initialState) || {}; } catch (e) { throw new Error('bad js-initialData json'); }
    const ents = state.entities || {};
    let type = 'article', m;
    if ((m = url.match(/\/answer\/(\d+)/))) type = 'answer';
    else if ((m = url.match(/\/zvideo\/(\d+)/))) type = 'zvideo';
    else if ((m = url.match(/\/pin\/(\d+)/))) type = 'pin';
    let id = '';
    if (type === 'answer') id = (url.match(/\/answer\/(\d+)/) || [])[1] || '';
    else if (type === 'zvideo') id = (url.match(/\/zvideo\/(\d+)/) || [])[1] || '';
    else if (type === 'pin') id = (url.match(/\/pin\/(\d+)/) || [])[1] || '';
    else id = (url.match(/\/p\/(\d+)/) || url.match(/\/article\/(\d+)/) || [])[1] || '';
    const boxName = { answer: 'answers', article: 'articles', zvideo: 'zvideos', pin: 'pins' }[type];
    const box = ents[boxName] || {};
    const e = box[id] || (Array.isArray(box) ? null : Object.values(box)[0]);
    if (!e) throw new Error('entity not found in js-initialData: ' + type + ' ' + id);
    const nm = (a) => (a && (a.name || a.nickname)) || '';
    const out = { type, id: String(e.id || id), title: '', author: '', created: null, content: '', video_url: null };
    if (type === 'article') {
      out.title = e.title || '';
      out.content = e.content || '';
      out.author = nm(e.author);
      out.created = e.created || e.updated || null;
    } else if (type === 'answer') {
      const q = e.question || {};
      let qt = q.title || '';
      if (!qt && q.id && ents.questions && ents.questions[q.id]) qt = ents.questions[q.id].title || '';
      out.title = qt;
      out.content = e.content || '';
      out.author = nm(e.author);
      out.created = e.createdTime || e.created || null;
    } else if (type === 'pin') {
      out.title = (e.excerpt || e.excerptTitle || '').slice(0, 60);
      out.content = e.content || '';
      out.author = nm(e.author);
      out.created = e.created || e.createdTime || null;
    } else if (type === 'zvideo') {
      out.title = e.title || '';
      out.author = nm(e.author);
      out.created = e.created || e.createdTime || null;
      const pl = e.playlist || [];
      let bestUrl = '', bestScore = -1;
      for (const p of pl) {
        const u = p.url || (p.hd && p.hd.url) || (p.sd && p.sd.url) || (p.fhd && p.fhd.url) || '';
        if (!u) continue;
        const sc = Number(p.height || p.bitrate || p.quality || 0) + (p.url ? 1 : 0);
        if (sc > bestScore) { bestScore = sc; bestUrl = u; }
      }
      out.video_url = bestUrl || null;
    }
    console.log(JSON.stringify(out));
  } catch (err) {
    console.error('zhihu_fetch: ' + (err && err.message));
    process.exitCode = 1;
  } finally {
    try { if (client) await client.close(); } catch (e) {}
    try { chrome.kill('SIGKILL'); } catch (e) {}
  }
})();
