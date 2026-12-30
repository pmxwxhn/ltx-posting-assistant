// javdb-lite.js — 轻量自包含的 JavDB 客户端（纯 HTTP，无平台依赖）
// 供 generate-drafts-ltx.js 在分发包中使用：
//   queryJavdb(code) -> { targetInfo: {code, found, score, votes, href, title, matched} }
//   fetchDetail(href, code) -> { title, info: {title, titleCn, ...}, actors: [...], cover }
//
// 只依赖 Node 内建 fetch（Node 18+；推荐 Node 24）。
const UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36';
const BASE = 'https://javdb.com';

function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }

function parseScore(s) {
  const m = String(s || '').match(/([0-9]+(?:\.[0-9]+)?)\s*分/);
  const n = String(s || '').match(/([0-9,]+)\s*人/);
  return m ? { score: parseFloat(m[1]), votes: n ? parseInt(n[1].replace(/,/g, '')) : null } : null;
}

function decodeHtml(s) {
  return String(s || '')
    .replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&nbsp;/g, ' ');
}

function parseSearchHtml(html) {
  const out = [];
  const parts = String(html || '').split('class="item"').slice(1);
  for (const b of parts) {
    const hm = b.match(/href="(\/v\/[A-Za-z0-9]+)"/);
    if (!hm) continue;
    const tm = b.match(/class="video-title"[^>]*>([\s\S]*?)<\/div>/);
    const titleText = tm ? decodeHtml(tm[1].replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()) : '';
    const sm = b.match(/class="score"[^>]*>([\s\S]*?)<\/div>/);
    const str = sm ? sm[1].replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ') : '';
    const im = b.match(/<img[^>]+src="([^"]+)"/);
    out.push({
      code: titleText,
      score: str,
      href: BASE + hm[1],
      cover: im ? im[1] : '',
    });
  }
  return out;
}

function normCodeStr(s) {
  return String(s || '').toUpperCase().replace(/[\s_\-]/g, '');
}
function itemMatchesCode(itemCode, codes) {
  const norm = normCodeStr(itemCode);
  if (!norm) return false;
  for (const c of codes) {
    const k = normCodeStr(c);
    if (!k) continue;
    if (norm === k) return true;
    if (norm.startsWith(k) && !/[0-9]/.test(norm.charAt(k.length))) return true;
  }
  return false;
}

async function httpGet(url, timeoutMs = 20000) {
  const r = await fetch(url, {
    headers: { 'User-Agent': UA, 'Accept-Language': 'zh-CN,zh;q=0.9', Accept: 'text/html' },
    signal: AbortSignal.timeout(timeoutMs),
  });
  return { status: r.status, text: await r.text() };
}

async function queryJavdb(code) {
  const url = BASE + '/search?q=' + encodeURIComponent(String(code || '').trim()) + '&f=all';
  let html = null, lastErr = null;
  for (let i = 0; i < 3; i++) {
    try {
      const res = await httpGet(url);
      html = res.text;
      if (html && /JavDB/i.test((html.match(/<title>([^<]*)/) || [])[1] || '')) break;
      lastErr = new Error('unexpected page');
    } catch (e) { lastErr = e; }
    await sleep(2000 * (i + 1));
  }
  if (!html) throw new Error('JavDB 搜索失败: ' + (lastErr && lastErr.message));
  const items = parseSearchHtml(html);
  const target = items.find(x => itemMatchesCode(x.code, [code])) || null;
  let targetInfo;
  if (target) {
    const p = parseScore(target.score);
    targetInfo = {
      code,
      found: true,
      score: p ? p.score : null,
      votes: p ? p.votes : null,
      title: target.code.slice(0, 60),
      href: target.href,
      matched: true,
    };
  } else {
    targetInfo = { code, found: false, score: null, votes: null, title: null, href: null, matched: false };
  }
  return { targetInfo };
}

function parseDetailHtml(html, code) {
  const info = {};
  // 标题区: <h2 class="title is-4"> <strong>SNIS-291 </strong> <strong class="current-title">中文标题 </strong> ... <span class="origin-title">日文原标题</span>
  const cm = html.match(/class="current-title"[^>]*>([\s\S]*?)<\/strong>/);
  const om = html.match(/class="origin-title"[^>]*>([\s\S]*?)<\/span>/);
  const titleCn = cm ? decodeHtml(cm[1].replace(/<[^>]+>/g, '').trim()) : null;
  const titleOrig = om ? decodeHtml(om[1].replace(/<[^>]+>/g, '').trim()) : null;
  if (titleOrig) info.title = titleOrig;
  if (titleCn) info.titleCn = titleCn;

  // 信息字段：<div class="panel-block"> <strong>片商:</strong> ... <span class="value">S1 NO.1 STYLE</span>
  const re = /<div class="panel-block[^"]*">\s*<strong>([^<]+)<\/strong>\s*&nbsp;\s*<span class="value">([\s\S]*?)<\/span>/g;
  const map = { '日期': 'date', '時長': 'duration', '时长': 'duration', '片商': 'studio', '系列': 'series', '導演': 'director', '导演': 'director', '評分': 'rating', '评分': 'rating' };
  let m;
  while ((m = re.exec(html)) !== null) {
    const label = m[1].replace(/[：:\s]/g, '');
    const key = map[label];
    if (!key) continue;
    let val = m[2].replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').replace(/&nbsp;/g, ' ').trim();
    info[key] = val;
  }
  info.studio = info.studio || null;
  info.date = info.date || null;

  // 演员：只要带 actor-female class 的 a 标签
  const actors = [];
  const are = /<a[^>]*class="actor-female"[^>]*>([^<]+)<\/a>/g;
  while ((m = are.exec(html)) !== null) {
    const name = decodeHtml(m[1].trim());
    if (name && name.length < 30 && !actors.includes(name)) actors.push(name);
  }

  // 封面
  const cvm = html.match(/<img[^>]*class="video-cover"[^>]*src="([^"]+)"/) ||
              html.match(/<img[^>]*src="([^"]+jdbstatic[^"]+)"[^>]*class="video-cover"/);
  const cover = cvm ? cvm[1] : null;
  return { titleCn, titleOrig, info, actors, cover };
}

async function fetchDetail(href, code) {
  let html = null, lastErr = null;
  for (let i = 0; i < 3; i++) {
    try {
      const res = await httpGet(href);
      html = res.text;
      if (html && html.length > 2000) break;
    } catch (e) { lastErr = e; }
    await sleep(2000 * (i + 1));
  }
  if (!html) throw new Error('JavDB 详情失败: ' + (lastErr && lastErr.message));
  const d = parseDetailHtml(html, code);
  return {
    title: d.titleOrig || d.titleCn || null,
    info: Object.assign({}, d.info, { title: d.titleOrig, titleCn: d.titleCn }),
    actors: d.actors,
    cover: d.cover,
  };
}

module.exports = { queryJavdb, fetchDetail, parseSearchHtml, parseDetailHtml };
