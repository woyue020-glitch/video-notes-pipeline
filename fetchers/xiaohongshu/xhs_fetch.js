#!/usr/bin/env node
// xhs_fetch.js — fetch a Xiaohongshu (rednote) video's audio straight to MP3
// without ever saving the video file: a real Chromium gets the video's direct
// play URL, then ffmpeg streams that URL and writes only the audio track.
// Decoupled like the Douyin fetcher: this module only produces MP3s; the
// mp3-to-md stage is separate and unchanged.
// Usage:
//   node xhs_fetch.js <noteUrl> <outMp3> [--headed]
// Env: XHS_CDP_PROFILE (Chrome profile dir), XHS_CDP_PORT (default 9225),
//   CHROME_BIN (chromium binary, default 'chromium'), DISPLAY (headed mode).
const CDP = require('chrome-remote-interface');
const { spawn } = require('child_process');
const fs = require('fs');
const path = require('path');

let OUT_FILE = '';
function keepShot() {
  // 失败时把验证墙/登录页截图留在工作目录里，方便事后判断（/tmp/xhs-page.png 会被下次运行覆盖）
  try {
    if (OUT_FILE && fs.existsSync('/tmp/xhs-page.png')) {
      fs.copyFileSync('/tmp/xhs-page.png', path.join(path.dirname(OUT_FILE), 'xhs-page.png'));
    }
  } catch {}
}

const CHROME = process.env.CHROME_BIN || 'chromium';
// Chrome profile + CDP port are configurable via env vars; the defaults
// are the paths/ports of the original setup.
const PROFILE = process.env.XHS_CDP_PROFILE || '/data/home/xiaohongshu-mp3/chrome-profile';
const PORT = parseInt(process.env.XHS_CDP_PORT || '9225', 10);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const noteUrl = process.argv[2];
  const outFile = process.argv[3];
  OUT_FILE = outFile || '';
  const headed = process.argv.includes('--headed');
  if (!noteUrl || !outFile) {
    console.error('usage: node xhs_fetch.js <noteUrl> <outMp3> [--headed]');
    process.exit(2);
  }
  // The redirect URL carries the inner note URL URL-encoded (item%2F…,
  // xsec_token%3D…), so decode before extracting the noteId / token.
  let decodedUrl = noteUrl;
  try { decodedUrl = decodeURIComponent(noteUrl); } catch {}
  const noteIdMatch = decodedUrl.match(/(?:item|explore)\/([0-9a-f]{24})/);
  const noteId = noteIdMatch ? noteIdMatch[1] : '';
  // URL order (2026-12-05): try the DIRECT discovery URL first, then the
  // given URL. The direct URL skips the login wrapper, which is what
  // triggers 安全限制 300012 "IP at risk". The bare URL (no xsec_token)
  // still hits 300031/300011, so a token is required for the direct URL.
  const tokenMatch = decodedUrl.match(/[?&]xsec_token=([^&]+)/);
  const xsecToken = tokenMatch ? tokenMatch[1] : '';
  // xsec_source 必须跟 token 原样配对（app_share 的 token 配 app_share，pc_share 的配 pc_share；
  // 改错/删掉 xsec_source 会被带到 /404/sec_… 或空白页 —— 见 2026-12 的社区实测）
  const srcMatch = decodedUrl.match(/[?&]xsec_source=([^&]+)/);
  const xsecSource = srcMatch ? decodeURIComponent(srcMatch[1]) : 'app_share';
  const isDirect = /(?:xiaohongshu|rednote)\.com\/discovery\/item\//.test(noteUrl);
  let urlsToTry = [noteUrl];
  if (noteId && xsecToken) {
    const directUrl = `https://www.xiaohongshu.com/discovery/item/${noteId}?xsec_token=${encodeURIComponent(xsecToken)}&xsec_source=${encodeURIComponent(xsecSource)}`;
    urlsToTry = [directUrl, noteUrl];  // 2026-12-31: 一律先试干净的直链（带原 xsec_source）；rednote.com 长分享链接偶发白屏/卡死
    console.log(JSON.stringify({ directFirst: true, isDirect, xsecSource, directUrl: directUrl.slice(0, 120) + '...' }));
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
  const guard = setTimeout(() => {
    console.error('超时，强制结束');
    keepShot();
    try { chrome.kill('SIGKILL'); } catch {}
    process.exit(3);
  }, 300000);

  let client = null;
  try {
    for (let i = 0; i < 30; i++) {
      try { client = await CDP({ port: PORT }); break; } catch { await sleep(1000); }
    }
    if (!client) throw new Error('连不上 Chrome DevTools');
    const { Page, Runtime } = client;
    await Page.enable();
    await Runtime.enable();
    // NOTE: do NOT enable the Network domain. Its request events flood the
    // CDP channel on this page and starve evaluate/screenshot responses.
    // The video URL is found via performance resource entries instead.
    const withTimeout = (promise, ms, label) =>
      Promise.race([
        promise,
        sleep(ms).then(() => { throw new Error('TIMEOUT:' + label); }),
      ]);
    // Try one URL: navigate, then poll for the video's direct play URL.
    // Returns { playUrl, title } or null if no play URL was found.
    async function attempt(attemptUrl) {
      console.log(JSON.stringify({ navigating: true }));
      await Page.navigate({ url: attemptUrl });
      // loadEventFired sometimes never fires on this page — do not hang on it.
      await Promise.race([Page.loadEventFired(), sleep(15000)]);
      await sleep(4000);
      console.log(JSON.stringify({ loaded: true }));
      // Keep a much larger resource-timing buffer so the media URLs the
      // player fetches are not evicted before the poll reads them.
      try {
        await withTimeout(Runtime.evaluate({ expression: 'try { performance.setResourceTimingBufferSize(2000); "buffer-ok"; } catch (e) { "buffer-fail:" + e.message; }', returnByValue: true }), 10000, 'buffer');
      } catch (e) { console.log(JSON.stringify({ bufferError: String(e.message).slice(0, 120) })); }

      // screenshot for a login / verification wall check
      try {
        const shot = await withTimeout(Page.captureScreenshot({ format: 'png' }), 15000, 'screenshot');
        fs.writeFileSync('/tmp/xhs-page.png', Buffer.from(shot.data, 'base64'));
      } catch (e) { console.log(JSON.stringify({ shotError: String(e.message).slice(0, 120) })); }

      // 未登录访问时 rednote 可能弹「Log in」弹窗挡住播放器 —— 关掉它再轮询直链
      const dismissLogin = async () => {
        try {
          const dr = await withTimeout(Runtime.evaluate({
            expression: `(() => {
              const sels = ['.close-circle', '.close-mask-dark', '.close-box'];
              for (const s of sels) { const e = document.querySelector(s); if (e) { try { e.click(); } catch {} return s; } }
              document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
              return 'Escape';
            })()`,
            returnByValue: true,
          }), 8000, 'dismiss');
          return dr.result && dr.result.value;
        } catch (e) { return 'err:' + String(e.message).slice(0, 60); }
      };
      console.log(JSON.stringify({ dismissLogin: await dismissLogin() }));

      // Poll for the video's direct play URL: media requests first, then the
      // __INITIAL_STATE__ blob as a fallback. The <video> element itself only
      // carries a blob: URL (MSE streaming), which ffmpeg cannot use.
      let playUrl = '';
      let title = '';
      let stuck = 0;  // 页面偶发「加载完但 JS 卡死」→ evaluate 全部超时；连续超时就重新导航
      for (let i = 0; i < 90; i++) {
        if (i % 10 === 0) {
          console.log(JSON.stringify({ iter: i }));
          if (i > 0) await dismissLogin();
        }
        // If the app bounced us off the note page (e.g. to a login page),
        // go back to the note.
        try {
          const hr = await withTimeout(
            Runtime.evaluate({ expression: 'location.href', returnByValue: true }), 10000, 'href');
          if (hr.result.value && noteId && !hr.result.value.includes(noteId)) {
            console.log(JSON.stringify({ bouncedTo: hr.result.value }));
            await Page.navigate({ url: attemptUrl });
            await Promise.race([Page.loadEventFired(), sleep(15000)]);
            await sleep(4000);
            continue;
          }
        } catch (e) { stuck += 1; console.log(JSON.stringify({ hrefError: String(e.message).slice(0, 120) })); }
        let r;
        try {
          r = await withTimeout(Runtime.evaluate({
            expression: `(() => {
              try {
                const videos = [...document.querySelectorAll('video')];
                const v = videos.find(x => x.duration && x.duration > 5)
                  || videos[videos.length - 1];
                try { if (v && v.paused) v.play().catch(() => {}); } catch {}
                const html = document.documentElement.innerHTML;
                const hasInit = html.indexOf('__INITIAL_STATE__') !== -1;
                let initVideo = [];
                if (hasInit) {
                  const seg = html.slice(html.indexOf('__INITIAL_STATE__'), html.indexOf('__INITIAL_STATE__') + 200000);
                  const bs = String.fromCharCode(92);
                  initVideo = [...new Set(seg.split('"').filter(p => p.indexOf('xhscdn') !== -1 && (p.indexOf('.mp4') !== -1 || p.indexOf('.m3u8') !== -1)))].slice(0, 10).map(s => s.split(bs + 'u002F').join('/').split(bs + '/').join('/'));
                }
                const res = performance.getEntriesByType('resource').map(e => e.name)
                  .filter(u => !/\\.(js|css|json|png|jpg|jpeg|webp|svg|woff2?|ttf|ico)(\\?|#|$)/i.test(u))
                  .filter(u => /rednotecdn|xhscdn|\\.mp4(\\?|#|$)|\\.m3u8|sns-video|stream\\//i.test(u));
                return JSON.stringify({
                  title: document.title,
                  hasVideo: !!v, videoCount: videos.length,
                  readyState: v ? v.readyState : -1,
                  currentTime: v ? v.currentTime : -1, duration: v ? v.duration : -1,
                  paused: v ? v.paused : true,
                  hasInit, initVideo,
                  rawCount: performance.getEntriesByType('resource').length,
                  resources: res.slice(0, 50),
                });
              } catch (e) {
                return JSON.stringify({ __error: String((e && e.message) || e) });
              }
            })()`,
            returnByValue: true,
          }), 10000, 'main');
        } catch (e) {
          stuck += 1;
          console.log(JSON.stringify({ evalError: String((e && e.message) || e).slice(0, 200), iter: i }));
          if (stuck >= 3) {
            console.log(JSON.stringify({ stuck: true, reloading: true, iter: i }));
            stuck = 0;
            try {
              await withTimeout(Page.navigate({ url: attemptUrl }), 20000, 'reload');
              await Promise.race([Page.loadEventFired(), sleep(15000)]);
              await sleep(4000);
              await dismissLogin();
            } catch (e2) { console.log(JSON.stringify({ reloadError: String(e2.message).slice(0, 120) })); }
          }
          await sleep(1000);
          continue;
        }
        const raw = r && r.result && r.result.value;
        if (!raw) {
          stuck += 1;
          if (i % 5 === 4) console.log(JSON.stringify({ noRaw: true, iter: i, exc: r && r.exceptionDetails ? (r.exceptionDetails.text + ' | ' + (r.exceptionDetails.exception && r.exceptionDetails.exception.description || '')).slice(0, 300) : null }));
          await sleep(1000);
          continue;
        }
        const v = JSON.parse(raw);
        if (v.__error) { stuck += 1; console.log(JSON.stringify({ pageError: v.__error })); await sleep(1000); continue; }
        stuck = 0;
        title = v.title;
        if (v.resources && v.resources.length) {
          // The player fetches the media as a progressive MP4 on the
          // rednote CDN (…/stream/…_258.mp4). Prefer a stream MP4; fall back
          // to any MP4 / m3u8, then to the __INITIAL_STATE__ URLs.
          const media = v.resources.find((u) => /stream\//i.test(u) && /\.mp4(\?|#|$)/i.test(u))
            || v.resources.find((u) => /\.mp4(\?|#|$)/i.test(u))
            || v.resources.find((u) => /\.m3u8/i.test(u));
          if (media) { playUrl = media; break; }
        }
        if (v.initVideo && v.initVideo.length) { playUrl = v.initVideo[0]; break; }
        if (i % 5 === 4) console.log(JSON.stringify({ waiting: true, title: v.title, hasVideo: v.hasVideo, readyState: v.readyState, currentTime: v.currentTime, duration: v.duration, paused: v.paused, hasInit: v.hasInit, rawCount: v.rawCount, resources: v.resources }));
        await sleep(1000);
      }
      if (!playUrl) return null;
      return { playUrl, title };
    }

    let result = null;
    for (const url of urlsToTry) {
      result = await attempt(url);
      if (result) break;
      console.log(JSON.stringify({ urlFailed: url.slice(0, 100) + '...', tryingNext: true }));
    }
    if (!result) throw new Error('一直没拿到视频直链（可能有验证墙，见 /tmp/xhs-page.png）');
    let playUrl = result.playUrl.replace(/\\u002F/g, '/').replace(/&amp;/g, '&');
    const title = result.title;
    console.log(JSON.stringify({ title, playUrl: playUrl.slice(0, 120) + '...' }));

    // Stream the play URL straight into ffmpeg: only the MP3 is written,
    // the video file is never saved to disk.
    await new Promise((resolve, reject) => {
      const ff = spawn('ffmpeg', [
        '-v', 'error',
        '-headers', 'Referer: https://www.rednote.com/\r\nUser-Agent: Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        '-i', playUrl,
        '-vn', '-c:a', 'libmp3lame', '-b:a', '192k',
        '-metadata', `title=${title}`,
        '-y', outFile,
      ], { stdio: ['ignore', 'pipe', 'pipe'] });
      let err = '';
      ff.stderr.on('data', (d) => { err += d.toString(); });
      ff.on('error', reject);
      ff.on('close', (code) => {
        if (code === 0 && fs.existsSync(outFile) && fs.statSync(outFile).size > 0) resolve();
        else reject(new Error('ffmpeg 失败 (code ' + code + '): ' + err.slice(-500)));
      });
    });
    const size = fs.statSync(outFile).size;
    console.log(JSON.stringify({ ok: true, size, file: outFile }));
  } finally {
    clearTimeout(guard);
    if (client) { try { await client.close(); } catch {} }
    try { chrome.kill('SIGKILL'); } catch {}
  }
  process.exit(0);
})().catch((e) => {
  keepShot();
  console.error('ERROR: ' + (e && e.message ? e.message : e));
  process.exit(1);
});
