#!/usr/bin/env node
/**
 * hongguo_fetch.js — headless Hongguo (红果短剧) episode fetcher (API-based, NO browser).
 *
 * Reuses the protocol core from woyue020-glitch/hongguo (GPL-3.0, see LICENSE/NOTICE):
 *   hongguo.js + playback-device.js + logger.js
 *   - App API (api5-normal-sinfonlineb.fqnovel.com) with anonymous device registration
 *     (no login, no cookies, no user account)
 *   - Web fallback (hongguoduanju.com player page, plaintext MP4) when the App API fails
 *   - CENC-AES-CTR decrypt (spade_a) in memory via decryptMp4Buffer
 *
 * Flow per episode:
 *   resolveSeriesId -> fetchEpisodeList -> fetchPlayUrlSingle
 *   -> download encrypted bytes -> decryptMp4Buffer (in memory, if spadeA)
 *   -> pipe decrypted Buffer to ffmpeg stdin (-vn) -> MP3 ONLY.
 * No .mp4 file ever touches disk.
 *
 * Usage:
 *   node hongguo_fetch.js <series_id|share_url> --ep <n|a-b|all> --out <dir>
 * Examples:
 *   node hongguo_fetch.js 7708746364141718552 --ep 1 --out /data/home/mp3-to-md/hongguo-7708746364141718552-ep1
 *   node hongguo_fetch.js 7708746364141718552 --ep 1-10 --out /data/home/mp3-to-md/hongguo-7708746364141718552
 *
 * Output in --out: ep<N>.mp3 + meta.json + fetch.log
 */
const fs = require('fs');
const path = require('path');
const axios = require('axios');
const { spawn, execFile } = require('child_process');
const hongguo = require('./hongguo');
const log = require('./logger');
const { downloadBytes } = require('./download');

function parseArgs(argv) {
  const args = { input: null, ep: '1', out: null };
  const rest = [];
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--ep') args.ep = argv[++i];
    else if (a === '--out') args.out = argv[++i];
    else if (a.startsWith('--ep=')) args.ep = a.slice(5);
    else if (a.startsWith('--out=')) args.out = a.slice(6);
    else rest.push(a);
  }
  args.input = rest[0] || null;
  if (!args.input) throw new Error('usage: node hongguo_fetch.js <series_id|share_url> --ep <n|a-b|all> --out <dir>');
  if (!args.out) throw new Error('missing --out <dir>');
  return args;
}

function selectEpisodes(episodes, spec) {
  const sorted = [...episodes].sort((a, b) => (a.vid_index || 0) - (b.vid_index || 0));
  if (spec === 'all') return sorted;
  const range = spec.match(/^(\d+)-(\d+)$/);
  if (range) {
    const lo = parseInt(range[1], 10);
    const hi = parseInt(range[2], 10);
    if (lo > hi) throw new Error('bad --ep range: ' + lo + '-' + hi);
    const picked = sorted.filter((e) => e.vid_index >= lo && e.vid_index <= hi);
    if (!picked.length) throw new Error('no episodes in range ' + lo + '-' + hi + ' (total ' + sorted.length + ')');
    return picked;
  }
  const n = parseInt(spec, 10);
  if (!Number.isFinite(n)) throw new Error('bad --ep spec: ' + spec);
  const one = sorted.find((e) => e.vid_index === n);
  if (!one) throw new Error('episode ' + n + ' not in list (total ' + sorted.length + ')');
  return [one];
}

/** Pipe a (decrypted) MP4 Buffer into ffmpeg stdin, audio-only MP3 out. */
function mp3FromBuffer(buf, outPath) {
  return new Promise((resolve, reject) => {
    const ff = spawn('ffmpeg', [
      '-hide_banner', '-loglevel', 'error',
      '-i', 'pipe:0', '-vn', '-c:a', 'libmp3lame', '-q:a', '2', '-y', outPath,
    ], { stdio: ['pipe', 'inherit', 'inherit'] });
    ff.on('error', reject);
    ff.on('close', (code) => {
      if (code === 0) resolve();
      else reject(new Error('ffmpeg exited with code ' + code));
    });
    ff.stdin.on('error', () => {});
    ff.stdin.end(buf);
  });
}

function probeDuration(file) {
  return new Promise((resolve) => {
    execFile('ffprobe', ['-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', file],
      (err, stdout) => {
        if (err) return resolve(null);
        const v = parseFloat(String(stdout || '').trim());
        resolve(Number.isFinite(v) ? v : null);
      });
  });
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  fs.mkdirSync(args.out, { recursive: true });
  log.setLogFile(path.join(args.out, 'fetch.log'));

  const seriesId = await hongguo.resolveSeriesId(args.input);
  log.info('[Fetch] series_id=' + seriesId);

  const list = await hongguo.fetchEpisodeList(seriesId);
  log.info('[Fetch] 《' + list.series_title + '》共 ' + list.total + ' 集 (source=' + (list.source || 'api') + ')');

  const eps = selectEpisodes(list.episodes, args.ep);
  log.info('[Fetch] selected: ' + eps.map((e) => e.vid_index).join(','));

  const results = [];
  for (const ep of eps) {
    const mp3Name = 'ep' + ep.vid_index + '.mp3';
    const mp3Path = path.join(args.out, mp3Name);
    if (fs.existsSync(mp3Path)) {
      log.info('[Fetch] ep' + ep.vid_index + ' MP3 already exists, skip');
      results.push({
        vid: ep.vid,
        vid_index: ep.vid_index,
        title: ep.title || '',
        series_id: seriesId,
        series_title: list.series_title,
        status: 'skipped',
        play_source: null,
        codec: '',
        spade: false,
        mp3: mp3Path,
        mp3_bytes: fs.statSync(mp3Path).size,
        duration_sec: null,
      });
      continue;
    }
    let play = await hongguo.fetchPlayUrlSingle(ep.vid, seriesId);
    if (!play || !play.url) {
      throw new Error('ep' + ep.vid_index + ' vid=' + ep.vid + ': no play URL (App API + web fallback both failed)');
    }
    log.info('[Fetch] ep' + ep.vid_index + ' vid=' + ep.vid + ' source=' + play.source +
      ' codec=' + (play.codec || '?') + ' spade=' + (play.spadeA ? 'yes' : 'no'));

    let buf;
    try {
      buf = await downloadBytes(play.url);
    } catch (e) {
      // 原地重试已用尽：重新取一次播放地址（换 CDN 节点/新签名）再试一次
      log.warn('[Fetch] ep' + ep.vid_index + ' 下载失败（' + e.message + '），重新取源后重试');
      const retryPlay = await hongguo.fetchPlayUrlSingle(ep.vid, seriesId).catch(() => null);
      if (!retryPlay || !retryPlay.url || retryPlay.url === play.url) throw e;
      play = retryPlay;
      log.info('[Fetch] ep' + ep.vid_index + ' 重新取源成功: source=' + play.source +
        ' codec=' + (play.codec || '?') + ' spade=' + (play.spadeA ? 'yes' : 'no'));
      buf = await downloadBytes(play.url);
    }
    log.info('[Fetch] ep' + ep.vid_index + ' downloaded ' + buf.length + ' bytes');
    if (play.spadeA) {
      const key = hongguo.deriveKey(play.spadeA);
      if (!key) throw new Error('ep' + ep.vid_index + ': deriveKey failed');
      buf = hongguo.decryptMp4Buffer(buf, key);
      log.info('[Fetch] ep' + ep.vid_index + ' decrypted ' + buf.length + ' bytes');
    }
    await mp3FromBuffer(buf, mp3Path);
    const duration = await probeDuration(mp3Path);
    const size = fs.statSync(mp3Path).size;
    log.info('[Fetch] ep' + ep.vid_index + ' MP3 done: ' + mp3Path + ' ' + size + ' bytes' +
      (duration ? ' duration=' + duration.toFixed(1) + 's' : ''));
    results.push({
      vid: ep.vid,
      vid_index: ep.vid_index,
      title: ep.title || '',
      series_id: seriesId,
      series_title: list.series_title,
      status: 'done',
      play_source: play.source,
      codec: play.codec || '',
      spade: !!play.spadeA,
      mp3: mp3Path,
      mp3_bytes: size,
      duration_sec: duration,
    });
  }

  const meta = {
    series_id: seriesId,
    series_title: list.series_title,
    cover: list.cover || '',
    total_episodes: list.total,
    episode_list_source: list.source || 'api',
    fetched_at: new Date().toISOString(),
    episodes: results,
  };
  fs.writeFileSync(path.join(args.out, 'meta.json'), JSON.stringify(meta, null, 2));
  console.log(JSON.stringify(meta, null, 2));
}

main().catch((e) => {
  log.error('[Fetch] FAILED: ' + (e && e.message ? e.message : e));
  if (e && e.stack) console.error(e.stack);
  process.exit(1);
});
