/**
 * playback-device.js - 匿名播放设备注册 + 设备档案轮换
 *
 * 红果 App 的播放接口（novel/player/multi_video_model/v1）现在要求请求里带一台
 * 「已注册设备」的 device_id / install_id，否则网关直接返回 HTTP 200 + 0 字节。
 * 这里复刻匿名设备注册：gzip(JSON) + sha512 校验 + AES-128-CBC（ttEncrypt），
 * 注册成功后返回设备身份，供后续播放请求拼进 query。
 *
 * 移植自 jackotom/hongguo-drama (GPL-3.0-only) src/native/playback-device.js，
 * 其 ttEncrypt 与注册字段源自 tsukiyo-zero/hongguoTV (GPL-3.0-only) 的 DeviceRegister。
 *
 * 2026-12-20：同步上游 10.0.3 的设备档案轮换 —— 6 组机型档案（DEVICE_PROFILES），
 * 注册时按当前档案填设备字段；请求被风控拒绝（空响应 / 业务 110001）后
 * resetPlaybackDevice() 轮换到下一组档案重新注册，避免同一指纹反复被拒。
 */
const crypto = require('crypto');
const { gzipSync } = require('zlib');
const axios = require('axios');

const REGISTER_URL = 'https://log5-applog-lf.fqnovel.com/service/2/device_register/?tt_data=a&cronet_version=8d40f833_2026-03-03&ttnet_version=4.2.243.31-douyin&use_store_region_cookie=1';
const REGISTER_VERSION = '74732';
const KDF_SALT = Buffer.from('4dd4c2e6b83162090e52b3c7a6733ba41cb2462b829ab58a196b39db57177524f49baf7f08e8d68d26a72e37c1a95a2f1f05a51892aef2949732b62a38aadd58', 'hex');

// 机型档案（字段取自上游 DEVICE_PROFILES）：注册 header、签名 query 与 UA 共用同一组，
// 保证「设备身份」与「请求声称的设备」一致。
const DEVICE_PROFILES = Object.freeze([
  Object.freeze({
    id: 'redmi-25053rt47c',
    device_model: '25053RT47C',
    device_brand: 'Redmi',
    device_manufacturer: 'Redmi',
    os_version: '16',
    os_api: 36,
    density_dpi: 520,
    resolution: '1280x2772',
    rom: 'eng.root.20231116.160340',
    rom_version: 'W528JS release-keys',
    build_id: 'BP2A.250605.031.A3',
  }),
  Object.freeze({
    id: 'xiaomi-24117rk2cc',
    device_model: '24117RK2CC',
    device_brand: 'Xiaomi',
    device_manufacturer: 'Xiaomi',
    os_version: '15',
    os_api: 35,
    density_dpi: 480,
    resolution: '1440x3200',
    rom: 'V816.0.12.0.VOKCNXM',
    rom_version: 'AQ3A.240829.003 release-keys',
    build_id: 'AQ3A.240829.003',
  }),
  Object.freeze({
    id: 'oppo-pkb110',
    device_model: 'PKB110',
    device_brand: 'OPPO',
    device_manufacturer: 'OPPO',
    os_version: '15',
    os_api: 35,
    density_dpi: 480,
    resolution: '1264x2780',
    rom: 'PKB110_15.0.0.401',
    rom_version: 'AP3A.240617.008 release-keys',
    build_id: 'AP3A.240617.008',
  }),
  Object.freeze({
    id: 'vivo-v2405a',
    device_model: 'V2405A',
    device_brand: 'vivo',
    device_manufacturer: 'vivo',
    os_version: '15',
    os_api: 35,
    density_dpi: 480,
    resolution: '1260x2800',
    rom: 'PD2405_A_15.0.9.5',
    rom_version: 'AP3A.240905.015 release-keys',
    build_id: 'AP3A.240905.015',
  }),
  Object.freeze({
    id: 'honor-ptp-an10',
    device_model: 'PTP-AN10',
    device_brand: 'HONOR',
    device_manufacturer: 'HONOR',
    os_version: '15',
    os_api: 35,
    density_dpi: 480,
    resolution: '1280x2800',
    rom: 'MagicOS 9.0.0.145',
    rom_version: 'HONORPTP-AN10 release-keys',
    build_id: 'HONORPTP-AN10',
  }),
  Object.freeze({
    id: 'oneplus-pjz110',
    device_model: 'PJZ110',
    device_brand: 'OnePlus',
    device_manufacturer: 'OnePlus',
    os_version: '15',
    os_api: 35,
    density_dpi: 560,
    resolution: '1440x3168',
    rom: 'PJZ110_15.0.0.305',
    rom_version: 'AP3A.240617.008 release-keys',
    build_id: 'AP3A.240617.008',
  }),
]);

let profileCursor = 0;
const identityProfiles = new WeakMap();
let registration = null;
let refreshAfter = 0;
let retryAfter = 0;

function getCurrentDeviceProfile() {
  return DEVICE_PROFILES[profileCursor % DEVICE_PROFILES.length];
}

function getDeviceProfileForIdentity(identity) {
  if (identity && typeof identity === 'object' && identityProfiles.has(identity)) {
    return identityProfiles.get(identity);
  }
  return getCurrentDeviceProfile();
}

function rotateDeviceProfile() {
  profileCursor = (profileCursor + 1) % DEVICE_PROFILES.length;
  return getCurrentDeviceProfile();
}

/** 身份对应档案的设备字段（拼进签名 query 的设备参数，与上游 identityProfileParams 对齐） */
function identityProfileParams(identity) {
  const profile = getDeviceProfileForIdentity(identity);
  return {
    device_type: profile.device_model,
    device_brand: profile.device_brand,
    os_version: String(profile.os_version),
    os_api: String(profile.os_api),
    resolution: String(profile.resolution || '').replace('x', '*'),
    dpi: String(profile.density_dpi),
  };
}

/** 与身份档案匹配的请求 UA（与上游 buildProfileUserAgent 对齐） */
function buildProfileUserAgent(identity, versionCode = REGISTER_VERSION) {
  const profile = getDeviceProfileForIdentity(identity);
  return `com.phoenix.read/${versionCode} (Linux; U; Android ${profile.os_version}; zh_CN; ${profile.device_model}; Build/${profile.build_id}; Cronet/TTNetVersion:04657795 2026-01-23 QuicVersion:c67e9834 2025-09-08)`;
}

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
  const activeProfile = getCurrentDeviceProfile();
  try {
    const now = Date.now();
    const cdid = crypto.randomUUID();
    const header = {
      display_name: '红果免费短剧', update_version_code: 74732, manifest_version_code: 74732,
      app_version_minor: '7.4.7.32', aid: 8662, channel: 'update_64', package: 'com.phoenix.read',
      app_version: '7.4.7.32', version_code: 74732, sdk_version: '3.7.0-rc.34-fanqie-xiaoshuo',
      sdk_target_version: 29, git_hash: '3a88f4e', os: 'Android',
      os_version: activeProfile.os_version, os_api: activeProfile.os_api,
      device_model: activeProfile.device_model, device_brand: activeProfile.device_brand,
      device_manufacturer: activeProfile.device_manufacturer,
      cpu_abi: 'arm64-v8a', release_build: 'b5e187f', density_dpi: activeProfile.density_dpi, display_density: 'mdpi',
      resolution: activeProfile.resolution, language: 'zh', timezone: 8, access: 'wifi', not_request_sender: 0,
      carrier: 'CHINA MOBILE', mcc_mnc: '46000',
      rom: activeProfile.rom, rom_version: activeProfile.rom_version, cdid,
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
      'User-Agent': `com.phoenix.read/${REGISTER_VERSION} (Linux; U; Android ${activeProfile.os_version}; zh_CN; ${activeProfile.device_model}; Build/${activeProfile.build_id})`,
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
    const identity = Object.freeze({ device_id, iid, cdid });
    identityProfiles.set(identity, activeProfile);
    return identity;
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

/** 丢弃当前身份并（默认）轮换到下一组设备档案，下次 getPlaybackDevice() 会用新档案重新注册。 */
function resetPlaybackDevice({ rotateProfile = true } = {}) {
  registration = null;
  refreshAfter = 0;
  retryAfter = 0;
  if (rotateProfile) rotateDeviceProfile();
}

module.exports = {
  DEVICE_PROFILES,
  getCurrentDeviceProfile,
  getDeviceProfileForIdentity,
  rotateDeviceProfile,
  identityProfileParams,
  buildProfileUserAgent,
  getPlaybackDevice,
  registerPlaybackDevice,
  resetPlaybackDevice,
};
