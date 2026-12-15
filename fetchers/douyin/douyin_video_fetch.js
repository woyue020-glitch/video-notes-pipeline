#!/usr/bin/env node
// Douyin video fetch: headless Chromium loads the video page (it carries the
// secsdk signature the API demands), we capture the /aweme/v1/web/aweme/detail
// response, take video.play_addr.url_list[0] (no-watermark direct link) and
// download the MP4 over plain HTTP.
//
// Usage: node douyin_video_fetch.js <videoUrl|awemeId> <outMp4> [--mp3]
// Env: DOUYIN_CDP_PROFILE, CHROME_BIN

const { spawn } = require('child_process');
const fs = require('fs');
const https = require('https');
const CDP = require('chrome-remote-interface');

const CHROME = process.env.CHROME_BIN || 'chromium';
const PROFILE = process.env.DOUYIN_CDP_PROFILE || '/data/home/douyin-mp3/chrome-profile';
const PORT = parseInt(process.env.DOUYIN_CDP_PORT || '9224', 10);
const UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function main() {
  const args = process.argv.slice(2);
  const wantMp3 = args.includes('--mp3');
  const [input, outFile] = args.filter((a) => a !== '--mp3');
  if (!input || !outFile) {
    console.error('usage: node douyin_video_fetch.js <videoUrl|awemeId> <outMp4> [--mp3]');
    process.exit(2);
  }
  const videoUrl = /^\d{15,25}$/.test(input) ? `https://www.douyin.com/video/${input}` : input;

  const chrome = spawn(CHROME, [
    '--headless=new', '--disable-gpu', '--no-sandbox', '--disable-dev-shm-usage',
    '--mute-audio', `--remote-debugging-port=${PORT}`, `--user-data-dir=${PROFILE}`,
    '--window-size=1280,800', 'about:blank',
  ], { stdio: 'ignore' });

  let client;
  try {
    for (let i = 0; i < 30; i++) {
      try { client = await CDP({ port: PORT }); break; } catch { await sleep(1000); }
    }
    if (!client) throw new Error('cannot connect CDP on port ' + PORT);
    const { Network, Page } = client;
    await Network.enable();
    await Page.enable();

    let aweme = null;
    const wanted = new Set();

    Network.responseReceived(({ requestId, response }) => {
      if (response.url.includes('/aweme/v1/web/aweme/detail')) wanted.add(requestId);
    });
    Network.loadingFinished(async ({ requestId }) => {
      if (!wanted.has(requestId) || aweme) return;
      try {
        const body = await Network.getResponseBody({ requestId });
        const json = JSON.parse(body.body);
        if (json && json.aweme_detail && json.aweme_detail.video) {
          aweme = json.aweme_detail;
        }
      } catch (e) { /* body evicted or not JSON */ }
    });

    await Page.navigate({ url: videoUrl });
    const t0 = Date.now();
    while (!aweme && Date.now() - t0 < 40000) await sleep(500);
    if (!aweme) throw new Error('detail API response not captured within 40s (verification wall?)');

    const urls = (aweme.video && aweme.video.play_addr && aweme.video.play_addr.url_list) || [];
    if (!urls.length) throw new Error('play_addr.url_list empty in detail response');
    const title = (aweme.desc || aweme.aweme_id || 'video').replace(/[\\/:*?"<>|\r\n]+/g, ' ').trim().slice(0, 60);
    console.log(JSON.stringify({ aweme_id: aweme.aweme_id, title, urls: urls.length, url0: urls[0].slice(0, 90) + '...' }));

    await download(urls[0], outFile);
    console.log('saved', outFile, fs.statSync(outFile).size);

    if (wantMp3) {
      const mp3 = outFile.replace(/\.mp4$/i, '') + '.mp3';
      await new Promise((resolve, reject) => {
        const ff = spawn('ffmpeg', ['-y', '-v', 'error', '-i', outFile, '-vn', '-c:a', 'libmp3lame', '-b:a', '192k', mp3], { stdio: 'ignore' });
        ff.on('error', reject);
        ff.on('close', (c) => (c === 0 ? resolve() : reject(new Error('ffmpeg exit ' + c))));
      });
      console.log('saved', mp3);
    }
  } finally {
    try { if (client) await client.close(); } catch {}
    try { chrome.kill('SIGKILL'); } catch {}
  }
}

function download(url, dest) {
  return new Promise((resolve, reject) => {
    const tmp = dest + '.tmp';
    const f = fs.createWriteStream(tmp);
    const req = https.get(url, { headers: { 'User-Agent': UA, Referer: 'https://www.douyin.com/' } }, (res) => {
      if (res.statusCode && res.statusCode >= 300 && res.statusCode < 400 && res.headers.location) {
        f.close(); fs.rmSync(tmp, { force: true });
        return download(res.headers.location, dest).then(resolve, reject);
      }
      if (res.statusCode !== 200) {
        f.close(); fs.rmSync(tmp, { force: true });
        return reject(new Error('download HTTP ' + res.statusCode));
      }
      res.pipe(f);
      f.on('finish', () => f.close(() => { fs.renameSync(tmp, dest); resolve(); }));
    });
    req.on('error', (e) => { try { f.close(); fs.rmSync(tmp, { force: true }); } catch {} reject(e); });
  });
}

main().catch((e) => { console.error('ERR', e.message); process.exit(1); });
