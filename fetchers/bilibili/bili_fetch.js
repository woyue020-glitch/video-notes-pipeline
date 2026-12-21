#!/usr/bin/env node
// bili_fetch.js — fetch a Bilibili video's best audio stream through a real
// Chromium (Bilibili's CDN rejects non-browser clients with 403/567),
// save it as .m4a. Usage:
//   node bili_fetch.js <videoUrl> <outM4a> [--headed]
// Env: BILI_CDP_PROFILE (Chrome profile dir), BILI_CDP_PORT (default 9223),
//   CHROME_BIN (chromium binary, default 'chromium'), DISPLAY (headed mode).
const CDP = require('chrome-remote-interface');
const { spawn } = require('child_process');
const fs = require('fs');

const CHROME = process.env.CHROME_BIN || 'chromium';
// Chrome profile + CDP port are configurable via env vars; the defaults
// are the paths/ports of the original setup.
const PROFILE = process.env.BILI_CDP_PROFILE || '/data/home/bili-mp3/chrome-profile';
const PORT = parseInt(process.env.BILI_CDP_PORT || '9223', 10);
const CHUNK = 1024 * 512;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const videoUrl = process.argv[2];
  const outFile = process.argv[3];
  const headed = process.argv.includes('--headed');
  if (!videoUrl || !outFile) {
    console.error('usage: node bili_fetch.js <videoUrl> <outM4a> [--headed]');
    process.exit(2);
  }

  const chromeArgs = [
    ...(headed ? [] : ['--headless=new']),
    '--disable-gpu',
    '--no-sandbox',
    '--disable-dev-shm-usage',
    '--mute-audio',
    `--remote-debugging-port=${PORT}`,
    `--user-data-dir=${PROFILE}`,
    '--window-size=1280,800',
    'about:blank',
  ];
  const chrome = spawn(CHROME, chromeArgs, {
    stdio: 'ignore',
    env: { ...process.env, ...(headed ? { DISPLAY: process.env.DISPLAY || ':1' } : {}) },
  });
  // hard guard: never hang forever
  const guard = setTimeout(() => {
    console.error('超时，强制结束');
    try { chrome.kill('SIGKILL'); } catch {}
    process.exit(3);
  }, 300000);

  let client = null;
  let dlClient = null;
  try {
    for (let i = 0; i < 30; i++) {
      try { client = await CDP({ port: PORT }); break; } catch { await sleep(1000); }
    }
    if (!client) throw new Error('连不上 Chrome DevTools');
    const { Page, Runtime } = client;
    await Page.enable();
    await Runtime.enable();
    await Page.navigate({ url: videoUrl });
    await Page.loadEventFired();

    // wait for the player to populate window.__playinfo__
    let audio = null;
    let title = '';
    for (let i = 0; i < 60; i++) {
      let r = null;
      try {
        r = await Runtime.evaluate({
          expression: `(() => {
          const p = window.__playinfo__;
          if (!p || !p.data || !p.data.dash || !p.data.dash.audio) {
            return JSON.stringify({ title: document.title, audio: null });
          }
          return JSON.stringify({ title: document.title, audio: p.data.dash.audio });
        })()`,
          returnByValue: true,
        });
      } catch (e) {
        // page navigated mid-call; retry next second
        await sleep(1000);
        continue;
      }
      const v = JSON.parse(r.result.value);
      title = v.title;
      if (v.audio && v.audio.length) { audio = v.audio; break; }
      await sleep(1000);
    }
    if (!audio) throw new Error('视频信息（__playinfo__）一直没加载出来');
    const best = audio.reduce((a, b) => (a.bandwidth > b.bandwidth ? a : b));
    console.log(JSON.stringify({ title, audioId: best.id, bandwidth: best.bandwidth }));

    // Download the audio stream in a FRESH about:blank tab, not in the video
    // page: the video page can navigate away mid-download (e.g. when a guest
    // preview ends), which kills the CDP target ("Inspected target navigated
    // or closed"). A blank tab never navigates.
    // NOTE: a plain full-file fetch gets HTTP 567 from Bilibili's CDN, so we
    // download in Range chunks, exactly like the player does.
    // Fetch from a bilibili.com page (NOT about:blank): the CDN now rejects
    // about:blank fetches with 403. A favicon.ico page is same-site, so the
    // request carries bilibili Referer/cookies and avoids the video page
    // navigating away mid-download.
    const dlTarget = await CDP.New({ port: PORT, url: 'https://www.bilibili.com/favicon.ico' });
    dlClient = await CDP({ port: PORT, target: dlTarget.id });
    const DLRuntime = dlClient.Runtime;
    await DLRuntime.enable(); await sleep(3000);
    const prep = await DLRuntime.evaluate({
      expression: `window.__biliFetch = (async () => {
        const url = ${JSON.stringify(best.baseUrl)};
        const probe = await fetch(url, { headers: { Range: 'bytes=0-0' } });
        if (!probe.ok && probe.status !== 206) {
          throw new Error('音频流请求失败，状态 ' + probe.status);
        }
        const cr = probe.headers.get('Content-Range') || '';
        const m = /\\/(\\d+)$/.exec(cr);
        const total = m ? parseInt(m[1], 10) : 0;
        if (!total) throw new Error('拿不到音频总长度');
        const SIZE = 1024 * 512;
        const SUB = 1024 * 512;
        window.__biliLen = total;
        window.__biliParts = [];
        for (let off = 0; off < total; off += SIZE) {
          const end = Math.min(off + SIZE - 1, total - 1);
          const res = await fetch(url, { headers: { Range: 'bytes=' + off + '-' + end } });
          if (!res.ok && res.status !== 206) {
            throw new Error('分段请求失败，状态 ' + res.status + ' @' + off);
          }
          const bytes = new Uint8Array(await res.arrayBuffer()); if (bytes.length !== (end-off+1)) throw new Error('short '+off+' '+bytes.length+'/ '+(end-off+1));
          for (let i = 0; i < bytes.length; i += SUB) {
            let bin = '';
            const sub = bytes.subarray(i, i + SUB);
            for (let j = 0; j < sub.length; j++) bin += String.fromCharCode(sub[j]);
            window.__biliParts.push(btoa(bin));
          }
        }
        return total;
      })();`,
      awaitPromise: true,
      returnByValue: true,
    });
    if (prep.exceptionDetails) {
      const d = prep.exceptionDetails.exception
        ? prep.exceptionDetails.exception.description || prep.exceptionDetails.exception.value
        : prep.exceptionDetails.text;
      throw new Error('浏览器内下载失败：' + d);
    }
    const total = prep.result.value;
    const nParts = Math.ceil(total / CHUNK);
    const out = fs.createWriteStream(outFile);
    for (let i = 0; i < nParts; i++) {
      const r = await DLRuntime.evaluate({
        expression: `window.__biliParts[${i}]`,
        returnByValue: true,
      });
      out.write(Buffer.from(r.result.value, 'base64'));
    }
    await new Promise((res, rej) => { out.end((e) => (e ? rej(e) : res())); });
    console.log(JSON.stringify({ ok: true, size: total, parts: nParts, file: outFile }));
  } finally {
    clearTimeout(guard);
    if (dlClient) { try { await dlClient.close(); } catch {} }
    if (client) { try { await client.close(); } catch {} }
    try { chrome.kill('SIGKILL'); } catch {}
  }
  process.exit(0);
})().catch((e) => {
  console.error('ERROR: ' + (e && e.message ? e.message : e));
  process.exit(1);
});
