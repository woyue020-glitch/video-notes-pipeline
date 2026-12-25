#!/usr/bin/env node
// Douyin video fetch: headless Chromium loads the video page (it carries the
// secsdk signature the API demands), we capture the /aweme/v1/web/aweme/detail
// response, take video.play_addr.url_list[0] (no-watermark direct link) and
// download the MP4 over plain HTTP.
//
// Usage: node douyin_video_fetch.js <videoUrl|awemeId> [outMp4|outDir] [--mp3]
//   If [outMp4] is omitted or is a directory, the file is named
//   "<作者>｜<标题>｜<aweme_id>.mp4" (the aweme_id is the link id) and a
//   sidecar .json records the link + author.
// Env: DOUYIN_CDP_PROFILE, CHROME_BIN

const { spawn } = require('child_process');
const fs = require('fs');
const path = require('path');
const https = require('https');
const CDP = require('chrome-remote-interface');

const CHROME = process.env.CHROME_BIN || 'chromium';
const PROFILE = process.env.DOUYIN_CDP_PROFILE || '/data/home/douyin-mp3/chrome-profile';
const PORT = parseInt(process.env.DOUYIN_CDP_PORT || '9224', 10);
const UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const http = require('http');

function httpRaw(url, headers, redirectsLeft = 3) {
  return new Promise((resolve, reject) => {
    const u = new URL(url);
    const lib = u.protocol === 'http:' ? http : https;
    const req = lib.get(u, { headers: headers || {} }, (res) => {
      if (res.statusCode >= 300 && res.statusCode < 400 && res.headers.location && redirectsLeft > 0) {
        res.resume();
        const next = new URL(res.headers.location, u).toString();
        httpRaw(next, headers, redirectsLeft - 1).then(resolve, reject);
        return;
      }
      let body = '';
      res.setEncoding('utf8');
      res.on('data', (c) => { body += c; });
      res.on('end', () => resolve({ status: res.statusCode, headers: res.headers, body }));
    });
    req.on('error', reject);
    req.setTimeout(20000, () => req.destroy(new Error('timeout')));
  });
}

async function resolveAwemeId(link) {
  const m0 = String(link).match(/(?:video|note)\/(\d{15,25})/);
  if (m0) return m0[1];
  let cur = link;
  for (let i = 0; i < 5; i++) {
    let r;
    try { r = await httpRaw(cur, { 'User-Agent': UA, 'Accept': 'text/html,*/*' }, 0); } catch (e) { break; }
    const loc = r.headers && r.headers.location;
    if (loc) {
      const m = String(loc).match(/(?:video|note)\/(\d{15,25})/);
      if (m) return m[1];
      cur = new URL(loc, cur).toString();
      continue;
    }
    const m = String(r.body || '').match(/"aweme_id"\s*:\s*"(\d{15,25})"/) || String(r.body || '').match(/\/video\/(\d{15,25})/);
    if (m) return m[1];
    break;
  }
  return '';
}

// The detail API answers without a signature when Origin is open.douyin.com
// (see hey-yx/allparse docs/research/01-douyin-tiktok-api.md — 30/30 in their tests).
async function fetchDetailDirect(awemeId) {
  const url = `https://www.douyin.com/aweme/v1/web/aweme/detail/?aweme_id=${awemeId}&aid=6383`;
  const r = await httpRaw(url, {
    'User-Agent': UA,
    'Origin': 'https://open.douyin.com',
    'Referer': 'https://www.douyin.com/',
    'Accept': 'application/json, text/plain, */*',
  });
  if (r.status !== 200) return { error: 'HTTP ' + r.status };
  try { return JSON.parse(r.body); } catch (e) { return { error: 'bad json' }; }
}

function filterReason(j) {
  const fd = (j && j.filter_detail) || {};
  if (!fd || !Object.keys(fd).length) return '';
  return `${fd.filter_reason || 'unavailable'} ${fd.detail_msg || fd.notice || ''}`.trim();
}

async function main() {
  const args = process.argv.slice(2);
  const wantMp3 = args.includes('--mp3');
  const [input, outArg] = args.filter((a) => a !== '--mp3');
  if (!input) {
    console.error('usage: node douyin_video_fetch.js <videoUrl|awemeId> [outMp4|outDir] [--mp3]');
    process.exit(2);
  }
  const videoUrl = /^\d{15,25}$/.test(input) ? `https://www.douyin.com/video/${input}` : input;

  // Fast path: direct detail API (Origin: open.douyin.com) — no Chromium / signature needed.
  let aweme = null;
  try {
    const aid = await resolveAwemeId(videoUrl);
    if (aid) {
      const j = await fetchDetailDirect(aid);
      if (j && j.aweme_detail && j.aweme_detail.video) {
        aweme = j.aweme_detail;
        console.error('detail-api-direct hit', aid);
      } else if (j && j.filter_detail && Object.keys(j.filter_detail).length) {
        console.error('detail-api-direct 作品不可见:', filterReason(j));
      } else {
        console.error('detail-api-direct no aweme_detail:', (j && j.error) || 'empty');
      }
    }
  } catch (e) { console.error('detail-api-direct error:', e && e.message); }

  const chrome = aweme ? null : spawn(CHROME, [
    '--headless=new', '--disable-gpu', '--no-sandbox', '--disable-dev-shm-usage',
    '--mute-audio', `--remote-debugging-port=${PORT}`, `--user-data-dir=${PROFILE}`,
    '--window-size=1280,800', 'about:blank',
  ], { stdio: 'ignore' });

  let client;
  try {
    if (!aweme) {
      for (let i = 0; i < 30; i++) {
        try { client = await CDP({ port: PORT }); break; } catch { await sleep(1000); }
      }
      if (!client) throw new Error('cannot connect CDP on port ' + PORT);
      const { Network, Page } = client;
      await Network.enable();
      await Page.enable();

      const wanted = new Set();
      let filterNote = '';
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
          } else if (json && json.filter_detail && Object.keys(json.filter_detail).length) {
            filterNote = filterReason(json);
          }
        } catch (e) { /* body evicted or not JSON */ }
      });

      await Page.navigate({ url: videoUrl });
      const t0 = Date.now();
      while (!aweme && Date.now() - t0 < 40000) await sleep(500);
      if (!aweme) throw new Error('detail API response not captured within 40s' + (filterNote ? ' — 作品不可见: ' + filterNote : ' (verification wall?)'));
    }

    const urls = (aweme.video && aweme.video.play_addr && aweme.video.play_addr.url_list) || [];
    if (!urls.length) throw new Error('play_addr.url_list empty in detail response');
    const author = ((aweme.author && aweme.author.nickname) || '').trim();
    const title = (aweme.desc || aweme.aweme_id || 'video').replace(/[\\/:*?"<>|\r\n]+/g, ' ').trim().slice(0, 60);
    const link = `https://www.douyin.com/video/${aweme.aweme_id}`;
    console.log(JSON.stringify({ aweme_id: aweme.aweme_id, author, link, title, urls: urls.length, url0: urls[0].slice(0, 90) + '...' }));

    const safe = (s) => String(s || '').replace(/[\\/:*?"<>|\r\n]+/g, ' ').trim();
    let outFile = outArg;
    if (!outFile || /[\\/]$/.test(outFile) || (fs.existsSync(outFile) && fs.statSync(outFile).isDirectory())) {
      const dir = outFile || '.';
      fs.mkdirSync(dir, { recursive: true });
      const name = [safe(author) || 'author', safe(title) || aweme.aweme_id, aweme.aweme_id].join('｜') + '.mp4';
      outFile = path.join(dir, name);
    }

    await download(urls[0], outFile);
    fs.writeFileSync(outFile.replace(/\.mp4$/i, '.json'),
      JSON.stringify({ aweme_id: aweme.aweme_id, author, title, link }, null, 2));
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
    try { if (chrome) chrome.kill('SIGKILL'); } catch {}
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
