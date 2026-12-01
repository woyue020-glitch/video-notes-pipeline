/**
 * 媒体下载（带网络重试）。
 *
 * 失败分类：
 * - 网络错误（ECONNRESET/ETIMEDOUT/ENOTFOUND 等，无 response）：原地重试；
 * - 403/404/410：可能是 CDN 节点或 Referer 校验，重试时带 Referer，随后交给上层重新取源；
 * - 空响应：视为失败并重试。
 * 上层（hongguo_fetch）在最终失败时会重新请求播放地址（换 CDN 节点）再试一次。
 */
const axios = require('axios');
const log = require('./logger');
const { UA, VIDEO_REFERER } = require('./hongguo');

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/**
 * @param {string} url 媒体地址
 * @param {{attempts?: number, timeoutMs?: number}} [options]
 * @returns {Promise<Buffer>}
 */
async function downloadBytes(url, options = {}) {
  const attempts = Math.max(1, Number(options.attempts) || 3);
  const timeoutMs = Number(options.timeoutMs) || 120000;
  const base = { 'User-Agent': UA, Accept: '*/*' };
  let lastError = null;
  for (let attempt = 0; attempt < attempts; attempt++) {
    const headers = { ...base };
    if (attempt > 0) headers.Referer = VIDEO_REFERER;
    try {
      const res = await axios.get(url, {
        headers,
        timeout: timeoutMs,
        responseType: 'arraybuffer',
        maxContentLength: Infinity,
        maxBodyLength: Infinity,
        validateStatus: (s) => s === 200 || s === 206,
      });
      const buf = Buffer.from(res.data || []);
      if (!buf.length) throw new Error('下载返回空响应');
      return buf;
    } catch (e) {
      lastError = e;
      const status = e.response ? e.response.status : null;
      const reason = status ? `HTTP ${status}` : (e.code || e.message);
      // 404/410 等永久错误不重试（交给上层重新取源）；仅网络错误、403、408、429、5xx 重试。
      const retryable = !status || status === 403 || status === 408 || status === 429 || status >= 500;
      if (retryable && attempt < attempts - 1) {
        const wait = 500 * (attempt + 1);
        log.warn(`[Download] 第 ${attempt + 1} 次失败（${reason}），${wait}ms 后重试`);
        await sleep(wait);
        continue;
      }
      log.warn(`[Download] 第 ${attempt + 1} 次失败（${reason}），放弃`);
      throw e;
    }
  }
  throw lastError || new Error('download failed');
}

module.exports = { downloadBytes };
