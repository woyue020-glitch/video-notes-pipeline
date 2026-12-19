/**
 * 分集列表（签名版）：POST /novel/player/video_detail/v1。
 *
 * 2026-12-01 实测：未签名的 detail 接口稳定 200+0，需要注册设备身份 + 签名才能拿到分集列表。
 * 2026-12-20 起单一「v5 签名 + 固定档案」路线也稳定 200+0，按 jackotom/hongguo-drama 10.0.3
 * （GPL-3.0-only）src/native/app-source.js 的 videoDetailRequest / fetchAppEpisodeList 移植：
 *  - 7 个边缘域名依次尝试，前 4 个用 player 签名（x-argus/x-ladon），后 3 个用纯 JS v5 签名；
 *  - 空响应或业务 code=110001（身份风控拒绝）时重置设备身份并轮换设备档案，换域名换身份再试；
 *  - 签名参数里的设备字段取自身份对应的档案（playback-device.identityProfileParams）。
 */
const axios = require('axios');
const { gzipSync } = require('zlib');
const { signPlaybackV5 } = require('./playback-v5');
const { signPlayer } = require('./playback-signature');
const {
  getPlaybackDevice,
  resetPlaybackDevice,
  identityProfileParams,
} = require('./playback-device');
const log = require('./logger');

const DETAIL_API = 'https://api5-normal-sinfonlineb.fqnovel.com/novel/player/video_detail/v1/';
const APP_DETAIL_EDGE_HOSTS = Object.freeze([
  'api5-normal-sinfonlineb.fqnovel.com',
  'api5-normal-sinfonlinea.fqnovel.com',
  'api5-normal-sinfonlinec.fqnovel.com',
  'api5-normal-hl.fqnovel.com',
  'api5-normal-lf.fqnovel.com',
  'api3-normal-hl.fqnovel.com',
  'api3-normal-lq.fqnovel.com',
]);
const PLAYER_ATTEMPTS = 4; // 前 4 个域名用 player 签名，其余用 v5 签名
const BUSINESS_RETRY_CODE = 110001; // 身份被风控拒绝：换身份可重试
// 与上游 signedRoute 实际发出的 UA 对齐（player 分支固定 legacy UA，v5 分支 okhttp）
const PLAYER_UA = 'com.phoenix.read/71332 (Linux; U; Android 16; zh_CN; 25053RT47C; Build/BP2A.250605.031.A3; Cronet/TTNetVersion:04657795 2026-01-23 QuicVersion:c67e9834 2025-09-08)';
const V5_UA = 'okhttp/4.12.0';
const DETAIL_TOTAL_MS = 30000;
const DETAIL_REQUEST_MS = 10000;

function buildPayload(seriesId) {
  return JSON.stringify({
    series_id: String(seriesId),
    biz_param: {
      caller_scene: 'single_col',
      detail_page_version: 0,
      from_video_id: '',
      need_all_video_definition: false,
      need_mp4_align: false,
      source: 4,
      video_id_type: 1,
    },
  });
}

// vid/series_id 超过 2^53 会被 JSON.parse 丢精度；先转成字符串再解析（同 hongguo-drama）。
function quoteLargeIds(text) {
  return text.replace(/("(?:vid|series_id)"\s*:\s*)(-?\d{16,})(?=\s*[,}\]])/g, '$1"$2"');
}

// 签名对 query 字节级敏感，需保持与上游 python urllib.parse.quote 一致的 ['!'*'()'] 编码
function pythonUrlEncode(values) {
  return Object.entries(values).map(([key, value]) => {
    const encode = (item) => encodeURIComponent(String(item == null ? '' : item))
      .replace(/[!'()]/g, (ch) => `%${ch.charCodeAt(0).toString(16).toUpperCase()}`);
    return `${encode(key)}=${encode(value)}`;
  }).join('&');
}

function detailUrlForHost(host) {
  const parsed = new URL(DETAIL_API);
  parsed.hostname = host;
  return parsed.href;
}

function buildDetailValues(identity) {
  const fp = identityProfileParams(identity);
  return {
    aid: '8662', app_name: 'novelread', version_code: '74532', version_name: '7.4.5.32',
    update_version_code: '74532', manifest_version_code: '74532', os: 'android', ssmix: 'a',
    channel: 'update_64', device_platform: 'android', device_type: fp.device_type,
    device_brand: fp.device_brand, os_version: fp.os_version, os_api: fp.os_api, ac: 'wifi', language: 'zh',
    host_abi: 'arm64-v8a', iid: identity.iid, cdid: identity.cdid, device_id: identity.device_id,
  };
}

/** 按认证方式组装 detail 请求（player = x-argus/x-ladon 查询串签名，v5 = 纯 JS v5 签名） */
function buildDetailRequest(hostUrl, identity, auth, body) {
  const values = buildDetailValues(identity);
  if (auth === 'player') {
    const requestTicket = Date.now();
    const khronos = Math.floor(requestTicket / 1000);
    const query = pythonUrlEncode({ ...values, ts: String(khronos), _rticket: String(requestTicket) });
    const signature = signPlayer({ query, body, ts: khronos });
    return {
      url: `${hostUrl}?${query}`,
      headers: {
        'User-Agent': PLAYER_UA,
        Accept: 'application/json; charset=utf-8,application/x-protobuf',
        'x-ss-req-ticket': signature['x-ss-req-ticket'],
        'sdk-version': '2',
        'x-xs-from-web': '0',
        'passport-sdk-version': '5051452',
        'x-ss-dp': '8662',
        'x-khronos': signature['x-khronos'],
        'x-ladon': signature['x-ladon'],
        'x-argus': signature['x-argus'],
        'x-ss-stub': signature['x-ss-stub'],
        'Content-Type': 'application/json; charset=UTF-8',
        'Content-Encoding': 'gzip',
      },
    };
  }
  const signed = signPlaybackV5({ base: hostUrl, values, body, now: Date.now(), field21: 312 });
  return {
    url: signed.url,
    headers: {
      ...signed.headers,
      'User-Agent': V5_UA,
      Accept: 'application/json',
      'Content-Type': 'application/json; charset=utf-8',
      'Content-Encoding': 'gzip',
    },
  };
}

function classifyRetryableNetworkError(e) {
  return ['ECONNABORTED', 'ETIMEDOUT', 'ECONNRESET', 'ECONNREFUSED', 'EAI_AGAIN', 'ENOTFOUND', 'EPIPE', 'ERR_NETWORK']
    .includes(String(e?.code || ''));
}

/** 发送一次 detail 请求。错误带 retryable/emptyResponse/business/businessCode/status 分类。 */
async function sendDetailRequest(hostUrl, identity, auth, sid, timeoutMs) {
  const body = gzipSync(Buffer.from(buildPayload(sid)));
  const req = buildDetailRequest(hostUrl, identity, auth, body);
  let res;
  try {
    res = await axios.post(req.url, body, {
      headers: req.headers,
      timeout: timeoutMs,
      maxRedirects: 0,
      responseType: 'arraybuffer',
      transformResponse: [(d) => d],
      validateStatus: () => true,
    });
  } catch (e) {
    throw Object.assign(new Error(`detail 请求网络错误（${e.code || e.message}）`), {
      code: e.code,
      retryable: classifyRetryableNetworkError(e),
    });
  }
  const buf = Buffer.from(res.data || []);
  const logid = res.headers && res.headers['x-tt-logid'];
  const suffix = logid ? ' logid=' + logid : '';
  if (res.status >= 300 && res.status < 400) {
    throw Object.assign(new Error(`detail 接口返回重定向（HTTP ${res.status}）${suffix}`), { status: res.status, retryable: false });
  }
  if (res.status !== 200) {
    throw Object.assign(new Error(`detail 接口 HTTP ${res.status}${suffix}`), {
      status: res.status,
      retryable: res.status >= 500 && res.status <= 599,
    });
  }
  if (!buf.length) {
    throw Object.assign(new Error(`detail 接口返回空响应（HTTP 200，0 字节）${suffix}`), { emptyResponse: true, retryable: true });
  }

  let json;
  try {
    json = JSON.parse(quoteLargeIds(buf.toString('utf8')));
  } catch (_) {
    throw Object.assign(new Error(`detail 接口响应不是合法 JSON（HTTP 200，${buf.length} 字节）${suffix}`), { retryable: false });
  }
  const code = Number(json?.code ?? json?.Code ?? -1);
  if (code !== 0) {
    throw Object.assign(
      new Error(`detail 接口业务失败 code=${json?.code} ${json?.message || ''}${suffix}`),
      { business: true, businessCode: code, retryable: code === BUSINESS_RETRY_CODE },
    );
  }
  return { json, suffix, auth };
}

/**
 * 用注册设备身份 + 签名请求分集列表（边缘域名轮询 + 签名方式轮换 + 设备档案轮换）。
 * @param {string|number} seriesId
 * @returns {Promise<{series_id:string, series_title:string, cover:string, total:number,
 *   episodes:Array<{vid:string, vid_index:number, title:string, series_id:string,
 *   series_title:string, cover:string}>, source:string}>}
 */
async function fetchEpisodeListSigned(seriesId) {
  const sid = String(seriesId || '');
  if (!/^\d{1,30}$/.test(sid)) throw new Error('剧集编号无效');

  const deadline = Date.now() + DETAIL_TOTAL_MS;
  let result = null;
  let lastError = null;
  for (let attempt = 0; attempt < APP_DETAIL_EDGE_HOSTS.length; attempt++) {
    if (Date.now() >= deadline) break;
    const identity = await getPlaybackDevice();
    const host = APP_DETAIL_EDGE_HOSTS[attempt];
    const auth = attempt < PLAYER_ATTEMPTS ? 'player' : 'v5';
    const timeoutMs = Math.max(1000, Math.min(DETAIL_REQUEST_MS, deadline - Date.now()));
    try {
      result = await sendDetailRequest(detailUrlForHost(host), identity, auth, sid, timeoutMs);
      break;
    } catch (e) {
      lastError = e;
      // 身份被网关/风控拒绝：重置并轮换设备档案，下一个域名换新身份再试
      if (e.emptyResponse || e.businessCode === BUSINESS_RETRY_CODE) resetPlaybackDevice();
      if (!e.retryable) throw e;
      log.warn(`[List] ${host}（${auth}）失败: ${e.message}，换下一个入口重试`);
    }
  }
  if (!result) throw lastError || new Error('detail 接口请求超时（未及尝试任何入口）');
  const { json, suffix, auth: usedAuth } = result;

  const data = json.data || {};
  const vd = data.video_data || (data[sid] && data[sid].video_data) || data[sid] || {};
  const rows = Array.isArray(vd.video_list) ? vd.video_list : [];
  if (!rows.length) {
    throw new Error(`detail 接口没有分集列表${suffix}`);
  }
  if (vd.series_id != null && String(vd.series_id) !== sid) {
    throw new Error(`detail 返回的剧集与请求不一致${suffix}`);
  }

  const seriesTitle = typeof vd.series_title === 'string' && vd.series_title ? vd.series_title : '未命名短剧';
  const seriesCover = typeof vd.series_cover === 'string' ? vd.series_cover : (typeof vd.cover_url === 'string' ? vd.cover_url : '');
  const episodes = rows
    .map((item, index) => ({
      vid: String(item?.vid || ''),
      vid_index: Number(item?.vid_index) > 0 ? Number(item.vid_index) : index + 1,
      title: typeof item?.title === 'string' ? item.title : '',
      series_id: sid,
      series_title: seriesTitle,
      cover: (typeof item?.cover_url === 'string' && item.cover_url) || seriesCover,
    }))
    .filter((item) => /^\d{1,30}$/.test(item.vid))
    .sort((a, b) => a.vid_index - b.vid_index);

  if (!episodes.length) {
    throw new Error(`detail 分集列表不含有效 vid${suffix}`);
  }
  const uniqueCount = new Set(episodes.map((item) => item.vid)).size;
  if (uniqueCount !== episodes.length) {
    throw new Error(`detail 分集列表存在重复 vid（${episodes.length} 条中仅 ${uniqueCount} 个唯一）${suffix}`);
  }
  const declared = Number(vd.episode_cnt);
  if (Number.isFinite(declared) && declared > 0 && declared !== episodes.length) {
    throw new Error(`detail 分集列表不完整（接口声明 ${declared} 集，解析到 ${episodes.length} 集）${suffix}`);
  }

  log.info(`[List] 《${seriesTitle}》共 ${episodes.length} 集（${usedAuth} 签名）`);
  return {
    series_id: sid,
    series_title: seriesTitle,
    cover: seriesCover || (episodes[0] && episodes[0].cover) || '',
    total: episodes.length,
    episodes,
    source: 'app-signed',
  };
}

module.exports = { fetchEpisodeListSigned };
