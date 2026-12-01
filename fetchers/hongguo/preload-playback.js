/**
 * preload 播放路线（纯 JS v5 签名，无需 SDK 材料/emulator）。
 *
 * 请求形状与签名实现来自 jackotom/hongguo-drama（GPL-3.0-only）：
 * - src/native/playback-v5.js（本目录同名文件的 vendored 副本）
 * - preload 路线的 profile/body 取自其 src/native/app-source.js 的 preloadRequest()
 * 签名算法源头标注：woshishiq1/drpys via N3urda/hongguoTV。
 *
 * 与 multi_video_model/v1 不同，reading.snssdk.com 的 preload/v1 在 v5 签名下
 * 仍然返回完整 video_model（2026-12-01 实测：5 档片源、main_url、spade_a）。
 */
const axios = require('axios');
const crypto = require('crypto');
const { gzipSync } = require('zlib');
const { signPlaybackV5 } = require('./playback-v5');
const { getPlaybackDevice } = require('./playback-device');
const log = require('./logger');

const PRELOAD_API = 'https://reading.snssdk.com/novel/player/multi_video_model/preload/v1';
const VIDEO_HOSTS = ['qznovelvod.com', 'fqnovelvod.com', 'douyinvod.com'];

// 74532 profile：preload 路线的 query 使用该版本的设备/版本字段（非注册 profile）。
const PRELOAD_PROFILE = {
  aid: '8662', app_name: 'novelread',
  version_code: '74532', version_name: '7.4.5.32',
  update_version_code: '74532', manifest_version_code: '74532',
  os: 'android', ssmix: 'a', channel: 'update_64', device_platform: 'android',
  device_type: '25053RT47C', device_brand: 'Redmi', os_version: '16', os_api: '36',
  ac: 'wifi', language: 'zh', host_abi: 'arm64-v8a',
};

function buildPayload(vid, contentType) {
  return JSON.stringify({
    biz_param: {
      detail_page_version: 0, device_level: 2, disable_digg_stat: false,
      disable_video_relate_book: false, need_all_video_definition: true,
      need_mp4_align: false, use_os_player: false, use_server_dns: false,
      video_platform: 1024,
    },
    mixed_video_id_map: { [contentType]: [String(vid)] },
    dr_scene: 'preload',
  });
}

function checkedVideoUrl(raw) {
  let url;
  try {
    url = new URL(String(raw || ''));
  } catch (_) {
    return null;
  }
  if (url.protocol !== 'https:' || url.username || url.password || (url.port && url.port !== '443') ||
      !VIDEO_HOSTS.some((domain) => url.hostname === domain || url.hostname.endsWith('.' + domain))) {
    return null;
  }
  return url.href;
}

// 与 hongguo.js 相同的 spade URL 解密（model.key_seed 加密的片源地址）。
const SPADE_URL_SALT = Buffer.from(
  '4dd4c2e6b83162090e52b3c7a6733ba41cb2462b829ab58a196b39db57177524f49baf7f08e8d68d26a72e37c1a95a2f1f05a51892aef2949732b62a38aadd58',
  'hex',
);

function decryptSpadeUrl(value, seed) {
  const raw = Buffer.from(String(value || ''), 'base64');
  if (raw.length < 5) throw new Error('片源加密 URL 长度不足');
  if (raw[0] !== 0xa8 || raw[2] !== 0x01 || raw[3] !== 0x00) throw new Error('片源加密 URL 头格式不符');
  const cipherLength = Math.floor((raw.length - 4) / 16) * 16;
  if (!cipherLength) throw new Error('片源加密 URL 不含完整分组');
  const h1 = crypto.createHash('sha512').update(seed).digest();
  const h2 = crypto.createHash('sha512').update(Buffer.concat([h1, SPADE_URL_SALT])).digest();
  const decipher = crypto.createDecipheriv('aes-128-cbc', h2.subarray(0, 16), h2.subarray(16, 32));
  decipher.setAutoPadding(false);
  let plain = Buffer.concat([decipher.update(raw.subarray(4, 4 + cipherLength)), decipher.final()]);
  if (plain.length) {
    const padding = plain[plain.length - 1];
    if (padding >= 1 && padding <= 16 && padding <= plain.length) plain = plain.subarray(0, plain.length - padding);
  }
  while (plain.length && plain[plain.length - 1] === 0) plain = plain.subarray(0, plain.length - 1);
  return plain.toString('utf8');
}

function pickBestStream(model) {
  const raw = model && model.video_list;
  const rows = Array.isArray(raw) ? raw : raw && typeof raw === 'object' ? Object.values(raw) : [];
  const keySeed = model && model.key_seed ? Buffer.from(String(model.key_seed), 'base64') : null;
  const resolveUrl = (candidate) => {
    if (typeof candidate !== 'string' || !candidate) return null;
    if (!keySeed) return checkedVideoUrl(candidate);
    try {
      return checkedVideoUrl(decryptSpadeUrl(candidate, keySeed));
    } catch (_) {
      // 混合下发时该候选可能是明文：解密失败后按明文再校验一次
      return checkedVideoUrl(candidate);
    }
  };
  let best = null;
  const streams = [];
  for (const row of rows) {
    if (!row || typeof row !== 'object') continue;
    const meta = row.video_meta || {};
    const candidates = [row.main_url, row.backup_url, ...(Array.isArray(row.backup_url_list) ? row.backup_url_list : [])];
    let url = null;
    for (const candidate of candidates) {
      url = resolveUrl(candidate);
      if (url) break;
    }
    if (!url) continue;
    const pixels = Number(meta.vwidth || 0) * Number(meta.vheight || 0);
    const bitrate = Number(meta.real_bitrate || meta.bitrate || 0);
    const stream = {
      url,
      spadeA: (row.encrypt_info && row.encrypt_info.spade_a) || row.spade_a || null,
      codec: meta.codec_type || row.codec_type || '',
      definition: meta.definition || '',
      pixels,
      bitrate,
    };
    streams.push(stream);
    if (!best || pixels > best.pixels || (pixels === best.pixels && bitrate > best.bitrate)) best = stream;
  }
  return best ? { best, streams } : null;
}

/**
 * 用注册设备身份 + 纯 JS v5 签名请求 preload 接口，返回最佳片源。
 * @param {string|number} vid 分集 vid
 * @param {string} contentType 内容类型（默认 '1004'）
 */
async function fetchPlayUrlViaPreload(vid, contentType = '1004') {
  const identity = await getPlaybackDevice();
  const values = {
    ...PRELOAD_PROFILE,
    iid: identity.iid,
    cdid: identity.cdid,
    device_id: identity.device_id,
  };
  const body = gzipSync(Buffer.from(buildPayload(vid, contentType)));
  const signed = signPlaybackV5({ base: PRELOAD_API, values, body, now: Date.now(), field21: 312 });

  const res = await axios.post(signed.url, body, {
    headers: {
      'User-Agent': 'okhttp/4.12.0',
      Accept: 'application/json',
      'Content-Type': 'application/json; charset=utf-8',
      'Content-Encoding': 'gzip',
      ...signed.headers,
    },
    timeout: 20000,
    maxRedirects: 0,
    responseType: 'arraybuffer',
    transformResponse: [(d) => d],
    validateStatus: () => true,
  });
  const buf = Buffer.from(res.data || []);
  const logid = res.headers && res.headers['x-tt-logid'];
  if (res.status >= 300 && res.status < 400) {
    throw Object.assign(new Error(`preload 接口返回重定向（HTTP ${res.status}）${logid ? ' logid=' + logid : ''}`), { status: res.status });
  }
  if (res.status !== 200) {
    throw Object.assign(new Error(`preload 接口 HTTP ${res.status}${logid ? ' logid=' + logid : ''}`), { status: res.status });
  }
  if (!buf.length) {
    throw Object.assign(new Error(`preload 接口返回空响应（HTTP 200，0 字节）${logid ? ' logid=' + logid : ''}`), { emptyResponse: true });
  }
  let json;
  try {
    json = JSON.parse(buf.toString('utf8'));
  } catch (_) {
    throw new Error(`preload 接口响应不是合法 JSON（HTTP 200，${buf.length} 字节）${logid ? ' logid=' + logid : ''}`);
  }
  if (Number(json?.code ?? json?.Code ?? -1) !== 0) {
    throw new Error(`preload 接口业务失败 code=${json?.code} ${json?.message || ''}${logid ? ' logid=' + logid : ''}`);
  }
  const entry = json?.data?.[String(vid)];
  let model = entry?.video_model;
  if (typeof model === 'string') {
    try {
      model = JSON.parse(model);
    } catch (_) {
      throw new Error('video_model 解析失败');
    }
  }
  if (!model || typeof model !== 'object') {
    throw new Error(`preload 响应缺少 video_model${logid ? ' logid=' + logid : ''}`);
  }
  const picked = pickBestStream(model);
  if (!picked) {
    throw new Error(`video_model 中没有可用的片源${logid ? ' logid=' + logid : ''}`);
  }
  const { best, streams } = picked;
  log.info(`[Play] vid=${vid} preload 片源: ${best.definition || '?'} ${best.codec || '?'} spade=${best.spadeA ? 'yes' : 'no'}`);
  return {
    url: best.url,
    spadeA: best.spadeA,
    codec: best.codec,
    definition: best.definition,
    expiry: entry?.expire_time,
    source: 'preload',
    streams,
  };
}

module.exports = { fetchPlayUrlViaPreload, PRELOAD_PROFILE };
