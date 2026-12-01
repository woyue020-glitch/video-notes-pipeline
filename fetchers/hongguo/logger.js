/**
 * logger.js - 轻量诊断日志
 *
 * 默认只输出到控制台；主进程调用 setLogFile() 后，每行同时追加写入文件。
 * 打包版没有可见控制台，落盘日志是排查「未获取到有效播放地址」这类问题的唯一线索。
 * 写日志失败（磁盘满、权限）不会影响主流程；正常下载成功不写文件，
 * 单次运行的增量很小，只在启动时按体积把旧文件改名保留一份。
 */
const fs = require('fs');
const path = require('path');

const TAGS = { info: 'INFO', warn: 'WARN', error: 'ERROR' };
const MAX_BYTES = 5 * 1024 * 1024;

let filePath = null;

function setLogFile(p) {
  if (!p) return;
  try {
    fs.mkdirSync(path.dirname(p), { recursive: true });
    // 启动时限制总体积：超过 5MB 就把上一份改名为 .1（覆盖旧的 .1），避免无限增长
    if (fs.existsSync(p) && fs.statSync(p).size > MAX_BYTES) {
      try { fs.unlinkSync(p + '.1'); } catch (_) {}
      fs.renameSync(p, p + '.1');
    }
    filePath = p;
  } catch (e) {
    filePath = null;
    console.error('[Logger] 初始化日志文件失败:', e.message);
  }
}

function getLogFile() {
  return filePath;
}

function stringify(arg) {
  if (typeof arg === 'string') return arg;
  if (arg instanceof Error) return arg.message;
  try {
    return JSON.stringify(arg);
  } catch (_) {
    return String(arg);
  }
}

function append(level, args) {
  const fn = level === 'warn' ? console.warn : level === 'error' ? console.error : console.log;
  fn(...args);
  if (!filePath) return;
  const line = `${new Date().toISOString()} ${TAGS[level]} ${args.map(stringify).join(' ')}\n`;
  try {
    fs.appendFileSync(filePath, line);
  } catch (_) {
    // 日志写失败不能影响下载主流程
  }
}

module.exports = {
  setLogFile,
  getLogFile,
  info: (...a) => append('info', a),
  warn: (...a) => append('warn', a),
  error: (...a) => append('error', a),
};
