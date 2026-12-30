#!/usr/bin/env node
// threads_fetch.js — Threads 帖子 -> 正文 + 高赞回复（作者/赞数/文本）。
// Logged-out headless Chromium renders the post and a first batch of replies;
// more replies need a login ("Log in to see more replies").
//
// Usage: node threads_fetch.js <threads post url>
// Env: THREADS_CDP_PORT (default 9250), THREADS_CDP_PROFILE, CHROME_BIN (default chromium)
// Output: one JSON line {code, handle, text, age, replies:[{author, likes, text}]}
const CDP = require('chrome-remote-interface');
const { spawn } = require('child_process');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const PORT = parseInt(process.env.THREADS_CDP_PORT || '9250', 10);
const PROFILE = process.env.THREADS_CDP_PROFILE || '/data/home/threads-mp3/chrome-profile';
const CHROME = process.env.CHROME_BIN || 'chromium';

function parseCount(s) {
  s = String(s || '').trim().replace(/,/g, '');
  const m = s.match(/^([\d.]+)\s*([KkMm万wW]?)$/);
  if (m) {
    let n = parseFloat(m[1]);
    const u = m[2].toLowerCase();
    if (u === 'k') n *= 1000; else if (u === 'm') n *= 1000000; else if (u === '万' || u === 'w') n *= 10000;
    return Math.round(n);
  }
  return 0;
}

function parseCard(txt) {
  const lines = String(txt || '').split('\n').map(s => s.trim()).filter(Boolean);
  const ti = lines.indexOf('Translate');
  if (ti < 0) return null;
  let timeIdx = -1;
  const AGE_RE = /^(now|just now|\d+\s*[hmdw]|\d{1,2}\/\d{1,2}\/\d{2,4}|\d{4}-\d{2}-\d{2})$/i;
  for (let i = 0; i < Math.min(ti, 6); i++) {
    if (AGE_RE.test(lines[i])) { timeIdx = i; break; }
  }
  if (timeIdx <= 0) return null;
  const author = lines[timeIdx - 1];
  const tl = lines.slice(timeIdx + 1, ti);
  const origLen = tl.length;
  // 作者自己的回复卡片会在正文前多出 "· / Author / handle / 21h" 几行 —— 去掉
  while (tl.length && (/^[·•]$/.test(tl[0]) || tl[0] === 'Author' || tl[0] === author || AGE_RE.test(tl[0]))) tl.shift();
  const isAuthor = tl.length !== origLen || lines.slice(0, ti).includes('Author');
  return {
    author: author,
    age: lines[timeIdx],
    text: tl.join('\n').trim(),
    likes: parseCount(lines[ti + 1]),
    isAuthor: isAuthor,
  };
}

(async () => {
  const url = process.argv[2];
  if (!url) { console.error('usage: node threads_fetch.js <threads post url>'); process.exit(2); }
  const m0 = url.match(/\/@([^/]+)\/post\/([A-Za-z0-9_-]+)/);
  const wantCode = m0 ? m0[2] : '';
  const chrome = spawn(CHROME, ['--headless=new', '--disable-gpu', '--no-sandbox', '--disable-dev-shm-usage',
    '--mute-audio', `--remote-debugging-port=${PORT}`, `--user-data-dir=${PROFILE}`,
    '--window-size=1280,900', 'about:blank'], { stdio: 'ignore' });
  let client;
  try {
    for (let i = 0; i < 30; i++) { try { client = await CDP({ port: PORT }); break; } catch { await sleep(1000); } }
    if (!client) throw new Error('cannot connect CDP on port ' + PORT);
    const { Page, Runtime } = client;
    await Page.enable();
    await Page.navigate({ url });
    await sleep(8000);
    let data = null;
    for (let attempt = 0; attempt < 8 && !data; attempt++) {
      if (attempt > 0 && attempt % 2 === 1) {
        try { await Page.navigate({ url }); await sleep(6000); } catch (e) {}
      }
      const expr = `(() => {
        const seen = new Set(); const posts = [];
        for (const a of document.querySelectorAll('a[href*="/post/"]')) {
          const href = a.getAttribute('href') || '';
          const m = href.match(/\\/@([^/]+)\\/post\\/([A-Za-z0-9_-]+)/);
          if (!m || seen.has(m[2])) continue;
          let e = a, txt = '';
          for (let i = 0; i < 15 && e && e.parentElement; i++) {
            e = e.parentElement;
            const t = e.innerText || '';
            if (t.includes('Translate') && t.length < 3000) { txt = t; break; }
          }
          if (!txt) continue;
          seen.add(m[2]);
          // 优先用 srcset 的第一项（dst-jpg_e35 无尺寸上限、约 10 倍大小）；i.src 是 s320x320 缩略图
          const bestSrc = (i) => {
            const ss = String(i.srcset || '').split(',')[0].trim().split(/\\s+/)[0];
            return ss || i.currentSrc || i.src || '';
          };
          const imgs = [...new Set([...e.querySelectorAll('img')]
            .map(i => ({ src: bestSrc(i), w: i.naturalWidth || i.width || 0, h: i.naturalHeight || i.height || 0, alt: i.alt || '' }))
            .filter(i => i.src && Math.max(i.w, i.h) >= 120 && !/profile picture|profile photo/i.test(i.alt || ''))
            .map(i => i.src))].slice(0, 20);
          posts.push({ code: m[2], handle: m[1], txt, imgs });
        }
        return JSON.stringify({ posts, title: document.title, href: location.href });
      })()`;
      try {
        const r = await Promise.race([
          Runtime.evaluate({ returnByValue: true, expression: expr }),
          sleep(15000).then(() => null),
        ]);
        const v = r && r.result && r.result.value;
        if (v) {
          const d = JSON.parse(v);
          if (d.posts && d.posts.length) {
            data = d.posts.map(p => ({ code: p.code, handle: p.handle, card: parseCard(p.txt), imgs: p.imgs || [] }));
            data.title = d.title;
            // share links (threads.com/share/<id>) redirect via JS to /@user/post/<code> —
            // take the post code from the landed URL when the input had none
            const hm = String(d.href || '').match(/\/@([^/]+)\/post\/([A-Za-z0-9_-]+)/);
            data.wantCode = wantCode || (hm ? hm[2] : '');
          }
        }
      } catch (e) {}
      if (!data) await sleep(2000);
    }
    if (!data) throw new Error('no post/replies rendered (login wall or layout change): ' + url);
    const root = data.find(p => p.code === data.wantCode) || data[0];
    if (!root || !root.card) throw new Error('root post card not parsed: ' + url);
    const seenReply = new Set();
    const replies = data.filter(p => p !== root && p.card && p.card.text)
      .map(p => ({ author: p.card.author || p.handle, likes: p.card.likes, text: p.card.text, is_author: !!p.card.isAuthor, images: p.imgs || [] }))
      .sort((a, b) => b.likes - a.likes)
      .filter(r => {                      // 同一评论可能以多张卡片出现：按作者+正文去重
        const k = r.author + '\u0000' + r.text.replace(/\s+/g, '');
        if (seenReply.has(k)) return false;
        seenReply.add(k);
        return true;
      });
    console.log(JSON.stringify({
      code: root.code, handle: root.handle, text: root.card.text, age: root.card.age,
      likes: root.card.likes, images: root.imgs || [], replies,
    }));
  } catch (e) {
    console.error('threads_fetch: ' + (e && e.message));
    process.exitCode = 1;
  } finally {
    try { if (client) await client.close(); } catch (e) {}
    try { chrome.kill('SIGKILL'); } catch (e) {}
  }
})();
