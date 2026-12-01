/**
 * 分集列表（签名版）：POST /novel/player/video_detail/v1，纯 JS v5 签名。
 *
 * 请求形状取自 jackotom/hongguo-drama 的 videoDetailRequest()
 * （src/native/app-source.js，GPL-3.0-only），签名复用本目录 playback-v5.js。
 * 2026-12-01 实测：未签名的 detail 接口稳定 200+0，v5 签名后可返回完整分集列表。
 */
const axios = require('axios');
const { gzipSync } = require('zlib');
const { signPlaybackV5 } = require('./playback-v5');
const { getPlaybackDevice } = require('./playback-device');
const { PRELOAD_PROFILE } = require('./preload-playback');
const log = require('./logger');

const DETAIL_API = 'https://api5-normal-sinfonlineb.fqnovel.com/novel/player/video_detail/v1/';
const NETWORK_ATTEMPTS = 2;
const NETWORK_RETRY_DELAY_MS = 500;

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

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

// 仅当错误来自网络层（无 HTTP 状态、非空响应、非业务拒绝）时值得原地重试。
function isRetryableNetworkError(e) {
  return !e || (!e.status && !e.emptyResponse && !e.business);
}

/** 发送一次签名 detail 请求，返回解析后的 JSON。错误带 status/emptyResponse/business 分类。 */
async function sendDetailRequest(sid, identity) {
  const values = {
    ...PRELOAD_PROFILE,
    iid: identity.iid,
    cdid: identity.cdid,
    device_id: identity.device_id,
  };
  const body = gzipSync(Buffer.from(buildPayload(sid)));
  const signed = signPlaybackV5({ base: DETAIL_API, values, body, now: Date.now(), field21: 312 });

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
  const suffix = logid ? ' logid=' + logid : '';
  if (res.status >= 300 && res.status < 400) {
    throw Object.assign(new Error(`detail 接口返回重定向（HTTP ${res.status}）${suffix}`), { status: res.status });
  }
  if (res.status !== 200) {
    throw Object.assign(new Error(`detail 接口 HTTP ${res.status}${suffix}`), { status: res.status });
  }
  if (!buf.length) {
    throw Object.assign(new Error(`detail 接口返回空响应（HTTP 200，0 字节）${suffix}`), { emptyResponse: true });
  }

  let json;
  try {
    json = JSON.parse(quoteLargeIds(buf.toString('utf8')));
  } catch (_) {
    throw new Error(`detail 接口响应不是合法 JSON（HTTP 200，${buf.length} 字节）${suffix}`);
  }
  if (Number(json?.code ?? json?.Code ?? -1) !== 0) {
    throw Object.assign(
      new Error(`detail 接口业务失败 code=${json?.code} ${json?.message || ''}${suffix}`),
      { business: true },
    );
  }
  return { json, suffix };
}

async function sendDetailWithRetry(sid, identity) {
  let lastError = null;
  for (let attempt = 0; attempt < NETWORK_ATTEMPTS; attempt++) {
    try {
      return await sendDetailRequest(sid, identity);
    } catch (e) {
      lastError = e;
      if (!isRetryableNetworkError(e) || attempt === NETWORK_ATTEMPTS - 1) throw e;
      log.warn(`[List] detail 请求网络失败（${e.code || e.message}），${NETWORK_RETRY_DELAY_MS}ms 后重试`);
      await sleep(NETWORK_RETRY_DELAY_MS);
    }
  }
  throw lastError || new Error('detail 请求失败');
}

/**
 * 用注册设备身份 + 纯 JS v5 签名请求分集列表。
 * @param {string|number} seriesId
 * @returns {Promise<{series_id:string, series_title:string, cover:string, total:number,
 *   episodes:Array<{vid:string, vid_index:number, title:string, series_id:string,
 *   series_title:string, cover:string}>, source:string}>}
 */
async function fetchEpisodeListSigned(seriesId) {
  const sid = String(seriesId || '');
  if (!/^\d{1,30}$/.test(sid)) throw new Error('剧集编号无效');

  const identity = await getPlaybackDevice();
  let result;
  try {
    result = await sendDetailWithRetry(sid, identity);
  } catch (e) {
    // 空响应通常意味着设备身份被拒：续期一次再试（与旧 fetchDetailViaApp 的恢复逻辑一致）。
    if (!e.emptyResponse) throw e;
    const renewed = await getPlaybackDevice(identity);
    if (renewed === identity) throw e;
    result = await sendDetailWithRetry(sid, renewed);
  }
  const { json, suffix } = result;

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

  log.info(`[List] 《${seriesTitle}》共 ${episodes.length} 集（v5 签名）`);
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
