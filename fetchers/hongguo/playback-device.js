/**
 * playback-device.js - 匿名播放设备注册
 *
 * 红果 App 的播放接口（novel/player/multi_video_model/v1）现在要求请求里带一台
 * 「已注册设备」的 device_id / install_id，否则网关直接返回 HTTP 200 + 0 字节。
 * 这里复刻匿名设备注册：gzip(JSON) + sha512 校验 + AES-128-CBC（ttEncrypt），
 * 注册成功后返回设备身份，供后续播放请求拼进 query。
 *
 * 移植自 jackotom/hongguo-drama (GPL-3.0-only) src/native/playback-device.js，
 * 其 ttEncrypt 与注册字段源自 tsukiyo-zero/hongguoTV (GPL-3.0-only) 的 DeviceRegister。
 */
const crypto = require('crypto');
const { gzipSync } = require('zlib');
const axios = require('axios');

const REGISTER_URL = 'https://log5-applog-lf.fqnovel.com/service/2/device_register/?tt_data=a&cronet_version=8d40f833_2026-03-03&ttnet_version=4.2.243.31-douyin&use_store_region_cookie=1';
const REGISTER_UA = 'com.phoenix.read/74732 (Linux; U; Android 16; zh_CN; 25053RT47C; Build/BP2A.250605.031.A3)';
const KDF_SALT = Buffer.from('4dd4c2e6b83162090e52b3c7a6733ba41cb2462b829ab58a196b39db57177524f49baf7f08e8d68d26a72e37c1a95a2f1f05a51892aef2949732b62a38aadd58', 'hex');

let registration = null;
let refreshAfter = 0;
let retryAfter = 0;

function responseId(response, name) {
  const preferred = response?.[`${name}_str`];
  const value = preferred === undefined || preferred === null || preferred === '' ? response?.[name] : preferred;
  if (typeof value === 'number') return Number.isSafeInteger(value) && value > 0 ? String(value) : '';
  return typeof value === 'string' && /^\d{1,30}$/.test(value) && /[1-9]/.test(value) ? value : '';
}

async function postRegistration(data, headers) {
  const res = await axios.post(REGISTER_URL, data, {
    headers,
    timeout: 8000,
    responseType: 'arraybuffer',
    transformResponse: [(d) => d],
    validateStatus: () => true,
    maxContentLength: 2 * 1024 * 1024,
    maxBodyLength: 1024 * 1024,
  });
  const buf = Buffer.from(res.data || []);
  if (res.status !== 200) throw Object.assign(new Error(`HTTP ${res.status}`), { status: res.status });
  if (!buf.length) throw Object.assign(new Error('注册接口返回空响应'), { code: 'EMPTY_RESPONSE' });
  try {
    return JSON.parse(buf.toString('utf8'));
  } catch (_) {
    throw Object.assign(new Error('注册接口响应不是 JSON'), { code: 'INVALID_RESPONSE' });
  }
}

async function registerPlaybackDevice() {
  try {
    const now = Date.now();
    const cdid = crypto.randomUUID();
    const header = {
      display_name: '红果免费短剧', update_version_code: 74732, manifest_version_code: 74732,
      app_version_minor: '7.4.7.32', aid: 8662, channel: 'update_64', package: 'com.phoenix.read',
      app_version: '7.4.7.32', version_code: 74732, sdk_version: '3.7.0-rc.34-fanqie-xiaoshuo',
      sdk_target_version: 29, git_hash: '3a88f4e', os: 'Android', os_version: '16', os_api: 36,
      device_model: '25053RT47C', device_brand: 'Redmi', device_manufacturer: 'Redmi',
      cpu_abi: 'arm64-v8a', release_build: 'b5e187f', density_dpi: 520, display_density: 'mdpi',
      resolution: '1280x2772', language: 'zh', timezone: 8, access: 'wifi', not_request_sender: 0,
      carrier: 'CHINA MOBILE', mcc_mnc: '46000', rom: 'eng.root.20231116.160340',
      rom_version: 'W528JS release-keys', cdid,
      sig_hash: '56a962410c494bbaf0b58dba20cae56f', openudid: crypto.randomBytes(8).toString('hex'),
      clientudid: crypto.randomUUID(), ipv6_list: [], region: 'CN', tz_name: 'Asia/Shanghai',
      tz_offset: 28800, sim_region: 'cn', sim_serial_number: [], oaid_may_support: false,
      req_id: crypto.randomUUID(), device_platform: 'android',
      custom: { account_region_src: 'fallback', account_region: 'cn', host_bit: 64, dragon_device_type: 'phone' },
      pre_installed_channel: '', apk_first_install_time: now, is_system_app: 0, sdk_flavor: 'china', guest_mode: 0,
    };
    const compressed = gzipSync(Buffer.from(JSON.stringify({ magic_tag: 'ss_app_log', header, _gen_time: now })));
    const random = crypto.randomBytes(32);
    const derived = crypto.createHash('sha512').update(Buffer.concat([
      crypto.createHash('sha512').update(random).digest(), KDF_SALT,
    ])).digest();
    const cipher = crypto.createCipheriv('aes-128-cbc', derived.subarray(0, 16), derived.subarray(16, 32));
    const plaintext = Buffer.concat([crypto.createHash('sha512').update(compressed).digest(), compressed]);
    const data = Buffer.concat([Buffer.from('746305100000', 'hex'), random, cipher.update(plaintext), cipher.final()]);

    const response = await postRegistration(data, {
      'User-Agent': REGISTER_UA,
      Accept: 'application/json',
      'Content-Type': 'application/octet-stream;tt-data=a',
      'log-encode-type': 'gzip',
      'x-ss-dp': '8662',
      'x-ss-req-ticket': String(now),
      'x-vc-bdturing-sdk-version': '4.0.3.cn',
      lc: '101',
      'sdk-version': '2',
      'passport-sdk-version': '5051452',
      'x-neptune': '-8|50:51:59:30:40:47:49:39',
      'x-ss-stub': crypto.createHash('md5').update(data).digest('hex').toUpperCase(),
    });

    if (Number(response?.code ?? response?.Code ?? 0) !== 0) {
      throw Object.assign(new Error('注册被拒绝'), { code: 'BUSINESS_REJECTED' });
    }
    const device_id = responseId(response, 'device_id');
    const iid = responseId(response, 'install_id');
    if (!device_id || !iid) throw Object.assign(new Error('注册响应缺少设备标识'), { code: 'INVALID_RESPONSE' });
    return Object.freeze({ device_id, iid, cdid });
  } catch (error) {
    const status = Number(error?.status);
    const reason = Number.isInteger(status) && status >= 300
      ? `HTTP_${status}`
      : error?.code && ['EMPTY_RESPONSE', 'INVALID_RESPONSE', 'BUSINESS_REJECTED'].includes(error.code)
        ? error.code
        : error?.code || 'UNKNOWN';
    throw Object.assign(new Error(`匿名播放设备注册失败（${reason}）`), { code: 'DEVICE_REGISTRATION_FAILED', reason });
  }
}

/**
 * 取当前进程共享的设备身份。传入 rejected 时表示该身份已被服务端拒绝，
 * 最多每分钟续期一次，避免并发下载同时重建。
 */
function getPlaybackDevice(rejectedDevice) {
  if (retryAfter && Date.now() >= retryAfter) {
    registration = null;
    retryAfter = 0;
  }
  if (rejectedDevice && registration) {
    const previous = registration;
    return previous.then((current) => {
      if (registration !== previous || current !== rejectedDevice || Date.now() < refreshAfter) return registration;
      refreshAfter = Date.now() + 60000;
      const renewal = Promise.resolve().then(() => registerPlaybackDevice()).catch((error) => {
        if (registration === renewal) registration = previous;
        throw error;
      });
      registration = renewal;
      return registration;
    });
  }
  registration ||= Promise.resolve().then(() => registerPlaybackDevice()).catch((error) => {
    retryAfter = Date.now() + 10000;
    throw error;
  });
  return registration;
}

module.exports = { getPlaybackDevice, registerPlaybackDevice };
