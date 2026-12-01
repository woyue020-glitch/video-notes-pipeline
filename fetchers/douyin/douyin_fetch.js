#!/usr/bin/env node
// douyin_fetch.js — fetch a Douyin video's audio straight to MP3 without
// ever saving the video file: a real Chromium gets the video's direct play
// URL, then ffmpeg streams that URL and writes only the audio track.
// Usage:
//   node douyin_fetch.js <videoUrl> <outMp3> [--headed]
// Env: DOUYIN_CDP_PROFILE (Chrome profile dir), DOUYIN_CDP_PORT (default 9224),
//   CHROME_BIN (chromium binary, default 'chromium'), DISPLAY (headed mode).
const CDP = require('chrome-remote-interface');
const { spawn } = require('child_process');
const fs = require('fs');

const CHROME = process.env.CHROME_BIN || 'chromium';
// Chrome profile + CDP port are configurable via env vars; the defaults
// are the paths/ports of the original setup. Point DOUYIN_CDP_PROFILE at
// your own Chromium profile dir (it is created if missing).
const PROFILE = process.env.DOUYIN_CDP_PROFILE || '/data/home/douyin-mp3/chrome-profile';
const PORT = parseInt(process.env.DOUYIN_CDP_PORT || '9224', 10);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const videoUrl = process.argv[2];
  const outFile = process.argv[3];
  const headed = process.argv.includes('--headed');
  if (!videoUrl || !outFile) {
    console.error('usage: node douyin_fetch.js <videoUrl> <outMp3> [--headed]');
    process.exit(2);
  }
  const videoIdMatch = videoUrl.match(/video\/(\d+)/);
  const videoId = videoIdMatch ? videoIdMatch[1] : '';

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
    console.log(JSON.stringify({ navigating: true }));
    await Page.navigate({ url: videoUrl });
    // loadEventFired sometimes never fires on this page (long-polling
    // resources) — do not hang on it.
    await Promise.race([Page.loadEventFired(), sleep(15000)]);
    await sleep(4000);
    console.log(JSON.stringify({ loaded: true }));
    // Keep a much larger resource-timing buffer so the media URLs the
    // player fetches are not evicted before the poll reads them.
    try {
      await Runtime.evaluate({ expression: 'try { performance.setResourceTimingBufferSize(2000); "buffer-ok"; } catch (e) { "buffer-fail:" + e.message; }', returnByValue: true });
    } catch (e) { console.log(JSON.stringify({ bufferError: String(e.message).slice(0, 120) })); }

    // screenshot for a captcha / verification wall check
    try {
      const shot = await withTimeout(Page.captureScreenshot({ format: 'png' }), 15000, 'screenshot');
      fs.writeFileSync('/tmp/douyin-page.png', Buffer.from(shot.data, 'base64'));
    } catch (e) { console.log(JSON.stringify({ shotError: String(e.message).slice(0, 120) })); }

    // Poll for the video's direct play URL: intercepted media requests
    // first, then the <video> element's src / embedded play_addr.
    let playUrl = '';
    let title = '';
    for (let i = 0; i < 90; i++) {
      if (i % 10 === 0) console.log(JSON.stringify({ iter: i }));
      // If the app bounced us off the video page (e.g. to the homepage),
      // go back to the video.
      try {
        const hr = await withTimeout(
          Runtime.evaluate({ expression: 'location.href', returnByValue: true }), 10000, 'href');
        if (hr.result.value && videoId && !hr.result.value.includes(videoId)) {
          console.log(JSON.stringify({ bouncedTo: hr.result.value }));
          await Page.navigate({ url: videoUrl });
          await Promise.race([Page.loadEventFired(), sleep(15000)]);
          await sleep(4000);
          continue;
        }
      } catch (e) { console.log(JSON.stringify({ hrefError: String(e.message).slice(0, 120) })); }
      // Dismiss the "Log in to Douyin" modal whenever it appears (it pauses
      // playback and blocks the stream), then make sure the video plays.
      try {
        await withTimeout(Runtime.evaluate({
          expression: `(() => {
            const heads = [...document.querySelectorAll('*')].filter(e => e.children.length === 0 && (e.textContent || '').trim() === 'Log in to Douyin');
            if (heads.length) {
              let n = heads[0];
              for (let k = 0; k < 8 && n; k++) {
                n = n.parentElement;
                // Hide (do NOT remove) the modal: removing its node makes the
                // app's router bounce back to the homepage.
                if (n && getComputedStyle(n).position === 'fixed') { n.style.display = 'none'; return 'modal-hidden'; }
              }
            }
            const videos = [...document.querySelectorAll('video')];
            const v = videos.find(x => x.duration && x.duration > 5)
              || videos.find(x => x.currentSrc && x.currentSrc.startsWith('blob:'))
              || videos[videos.length - 1];
            if (v && v.paused) { v.play().catch(() => {}); }
            return 'ok';
          })()`,
          returnByValue: true,
        }), 10000, 'modal');
      } catch (e) { console.log(JSON.stringify({ modalError: String(e.message).slice(0, 120) })); }
      let r;
      try {
        r = await withTimeout(Runtime.evaluate({
          expression: `(() => {
            try {
              // The page has several <video> elements; the first one is a
              // silent loading placeholder (uuu_265.mp4). Pick the real
              // player video: one with a real duration, else a blob src.
              const videos = [...document.querySelectorAll('video')];
              const v = videos.find(x => x.duration && x.duration > 5)
                || videos.find(x => x.currentSrc && x.currentSrc.startsWith('blob:'))
                || videos[videos.length - 1];
              const src = v ? (v.currentSrc || v.src || '') : '';
              try { if (v && v.paused) v.play().catch(() => {}); } catch {}
              const html = document.documentElement.innerHTML;
              const hasPlayAddr = html.indexOf('play_addr') !== -1;
              let play = '';
              if (hasPlayAddr) {
                const seg = html.slice(html.indexOf('play_addr'), html.indexOf('play_addr') + 3000);
                const m = /"url_list"\\s*:\\s*\\[\\s*"([^"]+)"/.exec(seg);
                if (m) play = m[1];
              }
              const res = performance.getEntriesByType('resource').map(e => e.name)
                .filter(u => !/douyin-pc-web|uuu_/i.test(u))
                .filter(u => !/\\.(js|css|json|png|jpg|jpeg|webp|svg|woff2?|ttf|ico)(\\?|#|$)/i.test(u))
                .filter(u => /video_id=|\\.mp4(\\?|#|$)|aweme\\/v1\\/play|mime_type=video|\\.m3u8|\\.mpd|video\\/tos|media-audio|media-video/i.test(u));
              return JSON.stringify({
                title: document.title, videoSrc: src, playAddr: play,
                hasVideo: !!v, videoCount: videos.length,
                videoSrcs: videos.map(x => ({ src: (x.currentSrc || x.src || '').slice(0, 90), duration: x.duration, readyState: x.readyState, paused: x.paused })),
                readyState: v ? v.readyState : -1,
                networkState: v ? v.networkState : -1,
                currentTime: v ? v.currentTime : -1, duration: v ? v.duration : -1,
                paused: v ? v.paused : true,
                hasPlayAddrInHtml: hasPlayAddr,
                rawCount: performance.getEntriesByType('resource').length,
                rawSample: performance.getEntriesByType('resource').slice(-5).map(e => e.name.slice(0, 120)),
                resources: res.slice(0, 50),
              });
            } catch (e) {
              return JSON.stringify({ __error: String((e && e.message) || e) });
            }
          })()`,
          returnByValue: true,
        }), 10000, 'main');
      } catch (e) {
        console.log(JSON.stringify({ evalError: String((e && e.message) || e).slice(0, 200), iter: i }));
        await sleep(1000);
        continue;
      }
      const raw = r && r.result && r.result.value;
      if (!raw) {
        if (i % 5 === 4) console.log(JSON.stringify({ noRaw: true, iter: i, exc: r && r.exceptionDetails ? (r.exceptionDetails.text + ' | ' + (r.exceptionDetails.exception && r.exceptionDetails.exception.description || '')).slice(0, 300) : null, resultDesc: r && r.result ? r.result.description : null }));
        await sleep(1000);
        continue;
      }
      const v = JSON.parse(raw);
      if (v.__error) { console.log(JSON.stringify({ pageError: v.__error })); await sleep(1000); continue; }
      title = v.title;
      const candidate = (v.videoSrc && v.videoSrc.startsWith('http')) ? v.videoSrc : v.playAddr;
      // never accept the silent loading-placeholder asset
      if (candidate && (candidate.includes('douyin-pc-web') || candidate.includes('uuu_'))) {
        if (i % 5 === 4) console.log(JSON.stringify({ waiting: true, title: v.title, videoCount: v.videoCount, videoSrcs: v.videoSrcs, resources: v.resources }));
        await sleep(1000);
        continue;
      }
      if (candidate && candidate.startsWith('http') && !candidate.startsWith('blob:')) {
        playUrl = candidate;
        break;
      }
      if (v.resources && v.resources.length) {
        // the player fetched media — for an MP3 we want the AUDIO track
        // (media-audio-mp4a), not the video-only track (media-video-avc1).
        const media = v.resources.find((u) => /media-audio/i.test(u))
          || v.resources.find((u) => /video_id=|aweme\/v1\/play/.test(u))
          || v.resources.find((u) => /\.mp4(\?|#|$)/.test(u) && !/douyin-pc-web|uuu_/i.test(u));
        if (media) { playUrl = media; break; }
      }
      if (i % 5 === 4) console.log(JSON.stringify({ waiting: true, title: v.title, hasVideo: v.hasVideo, readyState: v.readyState, networkState: v.networkState, currentTime: v.currentTime, duration: v.duration, paused: v.paused, hasPlayAddrInHtml: v.hasPlayAddrInHtml, rawCount: v.rawCount, rawSample: v.rawSample, resources: v.resources }));
      await sleep(1000);
    }
    if (!playUrl) throw new Error('一直没拿到视频直链（可能有验证墙，见 /tmp/douyin-page.png）');
    playUrl = playUrl.replace(/\\u002F/g, '/').replace(/&amp;/g, '&');
    console.log(JSON.stringify({ title, playUrl: playUrl.slice(0, 120) + '...' }));

    // Stream the play URL straight into ffmpeg: only the MP3 is written,
    // the video file is never saved to disk.
    await new Promise((resolve, reject) => {
      const ff = spawn('ffmpeg', [
        '-v', 'error',
        '-headers', 'Referer: https://www.douyin.com/\r\nUser-Agent: Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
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
  console.error('ERROR: ' + (e && e.message ? e.message : e));
  process.exit(1);
});
