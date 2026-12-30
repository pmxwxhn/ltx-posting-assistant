// LTX 版草稿生成 - 扫描 LTX\代发帖 → JavDB 元数据 → 演员映射 → LTX 模板渲染
// 可移植化：所有路径/版本走环境变量（actions.gen_drafts 按配置注入）；缺省时回退到本机旧布局
const path = require('path');
const fs = require('fs');
const { execFileSync } = require('child_process');
const { DatabaseSync } = require('node:sqlite');
const HERE = __dirname;
const ENV = process.env;
// JavDB 客户端：
//   模式 LTX_JAVDB_MODE = lite（强制纯 HTTP，自包含、无需 CDP/平台）
//                     = platform（强制平台模块，走 115 浏览器 CDP + 油猴翻译）
//                     = auto（默认）：优先平台模块，调用失败自动回退 javdb-lite
const JAVDB_MODE = String(ENV.LTX_JAVDB_MODE || 'auto').toLowerCase();
function _loadLite() {
  const cands = [ENV.LTX_JAVDB_LITE, path.join(HERE, 'javdb-lite.js'), path.join(HERE, 'ltx', 'javdb-lite.js')].filter(Boolean);
  for (const c of cands) { try { if (fs.existsSync(c)) return require(c); } catch (e) {} }
  return null;
}
function _loadPlatform() {
  const errs = [];
  for (const c of [ENV.LTX_JAVDB_MODULE].filter(Boolean)) {
    try { if (fs.existsSync(c)) return require(c); else errs.push('不存在: ' + c); } catch (e) { errs.push(String(e && e.message || e).slice(0, 120)); }
  }
  if (errs.length) console.log('  [JavDB] 平台模块不可用: ' + errs.join(' | '));
  return null;
}
const _liteMod = JAVDB_MODE === 'platform' ? null : _loadLite();
const _platMod = JAVDB_MODE === 'lite' ? null : _loadPlatform();
console.log('  [JavDB] 模式=' + JAVDB_MODE + ' 平台模块=' + (!!_platMod) + ' lite模块=' + (!!_liteMod));
if (!_platMod && !_liteMod) throw new Error('找不到 JavDB 客户端模块（javdb-lite.js）');
const javdb = {
  async queryJavdb(code) {
    let r = null;
    if (_platMod && JAVDB_MODE !== 'lite') {
      try { r = await _platMod.queryJavdb(code); }
      catch (e) {
        if (!_liteMod) throw e;
        console.log('  [JavDB] 平台查询失败(' + String(e && e.message || e).slice(0, 200) + ')，回退 javdb-lite 纯 HTTP');
      }
    }
    if (_liteMod && (!r || !(r.targetInfo && r.targetInfo.href))) {
      try { const lr = await _liteMod.queryJavdb(code); if (lr && lr.targetInfo && lr.targetInfo.href) r = lr; } catch (e) { if (!r) throw e; }
    }
    if (r) return r;
    if (_liteMod) return _liteMod.queryJavdb(code);
    return _platMod.queryJavdb(code);
  },
  async fetchDetail(href, code) {
    let r = null;
    if (_platMod && JAVDB_MODE !== 'lite') {
      try { r = await _platMod.fetchDetail(href, code); }
      catch (e) {
        if (!_liteMod) throw e;
        console.log('  [JavDB] 平台详情失败(' + String(e && e.message || e).slice(0, 200) + ')，回退 javdb-lite 纯 HTTP');
      }
    }
    const hasCn = !!(r && r.info && r.info.titleCn);
    if (_liteMod && !hasCn) {
      try {
        const lr = await _liteMod.fetchDetail(href, code);
        if (lr && lr.info && lr.info.titleCn) {
          if (r && r.info) { // 合并：平台有则用平台，缺中文译名用 lite 补
            r.info.titleCn = r.info.titleCn || lr.info.titleCn;
            r.info.title = r.info.title || lr.info.title;
            if (!r.actors || !r.actors.length) r.actors = lr.actors;
          } else r = lr;
        }
      } catch (e) { if (!r) throw e; }
    }
    if (r) return r;
    if (_liteMod) return _liteMod.fetchDetail(href, code);
    return _platMod.fetchDetail(href, code);
  },
};

const TODO_DIR = ENV.LTX_TODO_DIR || path.join(HERE, 'LTX', '代发帖');
const WM_DIR = ENV.LTX_WM_DIR || path.join(HERE, 'LTX', '水印压制');      // 水印成品目录：源片不可用时的视频参数来源
const BASE = ENV.LTX_BASE || path.join(HERE, 'ltx');
const OUT_DIR = ENV.LTX_OUT_DIR || path.join(BASE, 'out');
const ACTRESS_DB = ENV.LTX_ACTRESS_DB || path.join(HERE, 'actress-map.db');
const FFPROBE = ENV.LTX_FFPROBE || 'C:\\ffmpeg\\bin\\ffprobe.exe';
const PROMO_IMG = ENV.LTX_PROMO_IMG || path.join(HERE, 'LTX', '文宣图.png');
const LTX_VERSION = ENV.LTX_VERSION || '13.2';   // 标题标签里的 Jasna 版本号

function extractCode(filename) {
  const m = filename.match(/([A-Z]{2,8}-\d{2,6})/i);  // 允许番号不在开头（www.98T.la@SNIS-976_...）
  return m ? m[1].toUpperCase() : null;
}

function probe(videoPath) {
  const out = execFileSync(FFPROBE, ['-v','error','-select_streams','v:0','-show_entries','stream=width,height,r_frame_rate,codec_name','-show_entries','format=duration,size,bit_rate','-of','json', videoPath], { encoding: 'utf8', maxBuffer: 20*1024*1024 });
  const j = JSON.parse(out);
  const s = (j.streams && j.streams[0]) || {};
  const f = j.format || {};
  let fps = null;
  if (s.r_frame_rate) { const [n, d] = s.r_frame_rate.split('/').map(Number); fps = d ? Math.round(n/d*100)/100 : n; }
  return {
    width: s.width || null, height: s.height || null,
    fps, codec: s.codec_name || null,
    durationSec: f.duration ? parseFloat(f.duration) : null,
    sizeBytes: f.size ? parseInt(f.size) : null,
    bitrate: f.bit_rate ? parseInt(f.bit_rate) : null
  };
}

function escRe(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); }

// 源片不在待发帖文件夹（或只是个 0 字节占位文件）时，改用水印成品读视频参数。
// 水印成品 WWW.98T.LA@<番号>_...mp4 才是真正要发出去的片子，最终帖子本来也从它取实测参数；
// 用它拿时长才能把价格算对（价格由时长决定），并不该因为源片不可读就让整条草稿变成 error 条目。
function findWatermarked(code) {
  try {
    const r = new RegExp('WWW\\.98T\\.LA@' + escRe(code) + '([_-]|$)', 'i');
    const hit = fs.readdirSync(WM_DIR).find(n => /\.(mp4|mkv)$/i.test(n) && r.test(n));
    return hit ? path.join(WM_DIR, hit) : null;
  } catch (e) { return null; }
}

// 标题专用（2026-09 用户要求）：译名尾部已有的 "——中文名" 补成 "——中文名（日文原名）"。
// 无论中文名与日文名是否相同都加括号；只影响“拟用标题”，正文【资源名称】/【出演女优】等字段保持中文名不变。
function titleWithJp(cnFinal, cn, jp) {
  if (!cnFinal || !cn || !jp) return cnFinal;
  const r = new RegExp(escRe('——' + cn) + '$');
  if (!r.test(cnFinal)) return cnFinal;
  return cnFinal.replace(r, '——' + cn + '（' + jp + '）');
}

function normCnTitle(cn, leadJp, leadCn) {
  if (!cn) return null;
  let t = String(cn).trim();
  // 去番号前缀
  t = t.replace(/^[A-Z0-9]{2,8}-\d{2,6}\s*/, '');
  // 去尾部 ——xxx（任意，多为女优名）
  t = t.replace(/(?:——[^—\s]{1,12})+$/, '');
  // 若结尾是已知女优名（空格/短横分隔），移除
  for (const name of [leadCn, leadJp]) {
    if (!name) continue;
    const r = escRe(name);
    t = t.replace(new RegExp('[\\s-]*' + r + '$'), '');
  }
  t = t.trim();
  if (leadCn && !t.endsWith('——' + leadCn)) t = t + '——' + leadCn;
  return t;
}

function fmtSize(bytes) {
  const gb = bytes / 1e9;
  return gb >= 10 ? gb.toFixed(1) : gb.toFixed(2).replace(/\.?0+$/, '') || '0';
}

function fmtDur(sec) { return Math.round(sec / 60); }

function resLabel(w, h) {
  if (!h) return null;
  if (h >= 2160) return { title: '4K', body: '4K（3840*2160）' };
  if (h >= 1440) return { title: '2K', body: '2K（2560*1440）' };
  if (h >= 1080) return { title: '1080P', body: '1080P（1920*1080）' };
  return { title: h + 'P', body: h + 'P（' + (w||'?') + '*' + h + '）' };
}

function priceFor(durMin) {
  // JA-LTX 独立定价（LTX 版规第四节）：区间左闭右开，180 分钟以上封顶 14 金
  if (durMin < 55) return 6;
  if (durMin < 90) return 8;
  if (durMin < 140) return 10;
  if (durMin < 180) return 12;
  return 14;
}

function renderDraft(item) {
  const L = [];
  L.push('# LTX 发帖草稿 — ' + item.code);
  L.push('');
  L.push('> 源文件：' + item.file);
  L.push('> 生成时间：' + new Date().toISOString().slice(0, 10) + ' · JASNA LTX ' + LTX_VERSION + ' 版规自动生成，发帖前请人工核对');
  L.push('');
  L.push('---');
  L.push('');
  const tag = '【破解/ED2K/Jasna' + LTX_VERSION + '-LTX】';
  const title = tag + item.code + ' ' + item.cnTitleFinal + '【1V/' + item.sizeText + 'G/' + item.durMin + '分钟/1K】';
  L.push('## 一、拟用标题');
  L.push('');
  L.push('    ' + title);
  L.push('');
  L.push('- 类型标签：**破解 / LTX**（JASNA LTX ' + LTX_VERSION + '）');
  L.push('- 女优：**' + (item.leadCn || item.leadJp || '待确认') + '**');
  L.push('');
  L.push('## 二、售价（LTX 独立定价）');
  L.push('');
  L.push('- ' + item.durMin + ' 分钟 → **' + item.price + ' 金**（40-55=6 / 55-90=8 / 90-140=10 / 140-180=12 / 180+=14）');
  L.push('');
  L.push('## 三、素材清单（序号即上传顺序）');
  L.push('');
  L.push('| # | 素材 | 说明 |');
  L.push('|---|---|---|');
  L.push('| 0 | 文宣图 | 程序复制 |');
  L.push('| 1 | 作品官方封面 | DMM 横版封面 |');
  L.push('| 2 | PotPlayer缩略图 | PotPlayer 5x5 |');
  L.push('| 3 | 搜索查重图 | 查重图文件夹按番号获取 |');
  L.push('| 4 | 水印添加图 | 抽帧自动生成 |');
  L.push('| 5 | 工程图 | LTX 工程图（激活 + LTX 模型 + 文件名带 www.98T.la@） |');
  L.push('| 6 | 资源上传截图 | 115 上传截图 |');
  L.push('| 7 | 展示图 | 12 张 GIF |');
  L.push('| 8 | 程序日志 | 软件导出 .txt（版规强制） |');
  L.push('');
  L.push('## 四、JavDB 元数据（供核对）');
  L.push('');
  L.push('- 原题：' + (item.titleOrig || '无'));
  L.push('- 中文译名：' + (item.titleCn || '无'));
  L.push('- 女优：' + (item.leadCn || item.leadJp || '无'));
  L.push('- 日期：' + (item.date || '无'));
  L.push('- 片商：' + (item.studio || '无'));
  L.push('- 评分：' + (item.score != null ? item.score + '分 (' + item.votes + '票)' : '无'));
  L.push('- JavDB：' + (item.href || '无'));
  L.push('');
  if (!item.found) {
    L.push('> ⚠️ JavDB 未查到元数据：请确认 115 浏览器已开启 CDP 9222 并登录；重新生成草稿可补元数据。');
    L.push('');
  }
  L.push('## 五、视频实测参数');
  L.push('');
  L.push('- 分辨率：' + (item.video.width || '?') + '×' + (item.video.height || '?') + ' / ' + (item.video.codec || '?'));
  L.push('- 帧率：' + (item.video.fps != null ? item.video.fps + ' fps' : '?'));
  L.push('- 时长：' + (item.video.durationSec != null ? (item.video.durationSec/60).toFixed(1) + ' 分钟' : '?'));
  L.push('- 大小：' + (item.video.sizeBytes != null ? (item.video.sizeBytes/1e9).toFixed(2) + ' GB' : '?'));
  L.push('');
  L.push('## 六、发帖前待办');
  L.push('');
  L.push('- [ ] 工程图：显示激活 + 已选 LTX 模型 + 文件名带 www.98T.la@ 前缀');
  L.push('- [ ] 程序日志：软件导出 .txt（缺失罚 100 金并删帖）');
  L.push('- [ ] LOGO 水印：官方 20% 宽、每 30 分钟交替');
  L.push('- [ ] 115 上传（文件名带 www.98T.la@ 前缀）并截图');
  L.push('- [ ] 查重 / 预告（LTX 与破解独立查重）');
  return L.join('\n');
}

(async () => {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const videos = fs.readdirSync(TODO_DIR).filter(f => /\.(mp4|mkv|avi|wmv|ts|m2ts)$/i.test(f));
  const db = new DatabaseSync(ACTRESS_DB, { readOnly: true });
  // 演员名清洗：映射库按纯净姓名索引，任何分隔符/性别符号残留都会让查询静默失配
  const cleanName = (s) => String(s == null ? '' : s).replace(/[♀♂]/g, '').replace(/^[\s,，、]+|[\s,，、]+$/g, '').trim();
  const getActressCn = (jp) => { const n = cleanName(jp); if (!n) return null; const r = db.prepare('SELECT dir_name FROM actress_map WHERE javdb_name = ?').get(n); return r ? r.dir_name : null; };
  // 先读旧草稿：已有完整数据的番号直接复用，不再查 JavDB
  let oldData = [];
  try { oldData = JSON.parse(fs.readFileSync(path.join(BASE, 'drafts-data.json'), 'utf8')); } catch {}
  const oldByCode = {};
  if (Array.isArray(oldData)) { for (const o of oldData) { if (o && o.code) oldByCode[o.code] = o; } }
  const FORCE = process.argv.includes('--force') || process.env.LTX_FORCE_REFRESH === '1';
  // 可复用条件：同一文件名 + 上次成功 + 有可用中文标题/演员（占位符不算）
  function canReuse(old, fileName) {
    if (!old || old.error) return false;
    if (old.file !== fileName) return false;
    if (!old.cnTitleFinal) return false;
    if (/中文译名待补充/.test(old.cnTitleFinal)) return false;
    if (!old.leadCn && !old.titleCn) return false;
    return true;
  }
  const results = [];
  for (const v of videos) {
    const code = extractCode(v);
    if (!code) { results.push({ file: v, error: '番号提取失败' }); continue; }
    // ---- 复用分支：已有草稿且未强制刷新 ----
    const oldItem = oldByCode[code];
    if (!FORCE && canReuse(oldItem, v)) {
      try {
        const todoPath = path.join(TODO_DIR, v);
        let video = oldItem.video || null;
        let videoSource = oldItem.videoSource || 'todo';
        let sizeChanged = true;
        try {
          const st = fs.statSync(todoPath);
          if (video && video.sizeBytes && Math.abs(st.size - video.sizeBytes) < 1024) sizeChanged = false;
        } catch {}
        if (sizeChanged) {
          try { video = probe(todoPath); videoSource = 'todo'; }
          catch (e) {
            const wmPath = findWatermarked(code);
            if (wmPath) { try { video = probe(wmPath); videoSource = 'watermarked'; } catch {} }
          }
        }
        if (!video) video = oldItem.video || {};
        const durMin2 = video.durationSec ? fmtDur(video.durationSec) : oldItem.durMin;
        const item = {
          ...oldItem,
          file: v,
          video,
          videoSource,
          sizeText: video.sizeBytes ? fmtSize(video.sizeBytes) : oldItem.sizeText,
          durMin: durMin2 != null ? durMin2 : oldItem.durMin,
          res: resLabel(video.width, video.height),
          price: durMin2 != null ? priceFor(durMin2) : oldItem.price
        };
        results.push(item);
        fs.writeFileSync(path.join(OUT_DIR, code + '.md'), renderDraft(item), 'utf8');
        console.log('REUSE ' + code + ' | ' + item.cnTitleFinal + '（复用已有草稿，跳过 JavDB 查询）');
        continue;
      } catch (e) {
        console.log('复用失败，转重新查询: ' + code + ' ' + (e && e.message || e));
      }
    }
    try {
      const todoPath = path.join(TODO_DIR, v);
      let video = null, videoSource = null;
      try { video = probe(todoPath); videoSource = 'todo'; } catch (e) { video = null; }
      if (!video || !video.sizeBytes) {
        const wmPath = findWatermarked(code);
        if (wmPath) {
          try {
            video = probe(wmPath);
            videoSource = 'watermarked';
            console.log('  ' + code + ' 源片不可用（' + v + '），改用水印成品读参数: ' + path.basename(wmPath));
          } catch (e) { video = null; }
        }
      }
      if (!video) { video = { width: null, height: null, fps: null, codec: null, durationSec: null, sizeBytes: null, bitrate: null }; }
      const q = await javdb.queryJavdb(code);
      let d = null;
      if (q.targetInfo && q.targetInfo.href) d = await javdb.fetchDetail(q.targetInfo.href, code);
      const actors = ((d && d.actors) || []).map(cleanName).filter(Boolean);
      const leadJp = actors[0] || null;
      const leadCn = getActressCn(leadJp);
      const titleCn = d && d.info.titleCn ? d.info.titleCn : null;
      const cnFinal = normCnTitle(titleCn, leadJp, leadCn) || (code + '（中文译名待补充）');
      const res = resLabel(video.width, video.height);
      const durMin = video.durationSec ? fmtDur(video.durationSec) : null;
      const item = {
        file: v, code,
        video,
        videoSource,
        found: !!d,
        titleOrig: d ? (d.info.title || d.title) : null,
        titleCn,
        cnTitleFinal: cnFinal,
        date: d ? d.info.date : null,
        studio: d ? d.info.studio : null,
        series: d ? d.info.series : null,
        director: d ? d.info.director : null,
        score: q.targetInfo ? q.targetInfo.score : null,
        votes: q.targetInfo ? q.targetInfo.votes : null,
        actorsJp: actors, leadJp, leadCn,
        cover: d ? d.cover : null,
        href: q.targetInfo ? q.targetInfo.href : null,
        sizeText: video.sizeBytes ? fmtSize(video.sizeBytes) : '?',
        durMin: durMin != null ? durMin : '?',
        res,
        price: durMin != null ? priceFor(durMin) : '?'
      };
      results.push(item);
      const md = renderDraft(item);
      fs.writeFileSync(path.join(OUT_DIR, code + '.md'), md, 'utf8');
      console.log('OK ' + code + ' | ' + cnFinal + ' | ' + (video.sizeBytes/1e9).toFixed(2) + 'GB | ' + durMin + '分');
    } catch (e) {
      results.push({ file: v, code, error: String(e && e.message || e) });
      console.log('FAIL ' + code + ' | ' + (e && e.message || e));
    }
  }
  db.close();
  // ---- 合并写入（防数据丢失，多场景）----
  // 场景A：本次成功 → 直接用新数据（更新）
  // 场景B：本次失败(error) 但旧条目成功 → 保留旧成功数据（避免元数据被覆盖丢失）
  // 场景C：本次不在待发帖文件夹、旧条目成功 → 保留旧条目（供已完成的素材/发帖用）
  const merged = [];
  const seen = new Set();
  for (const r of results) {
    if (r.code && seen.has(r.code)) continue;   // 防重复
    if (r.code) seen.add(r.code);
    if (r.error) {
      // 本次失败：若有旧成功数据则保留旧的，否则保留 error 条目
      const old = oldByCode[r.code];
      if (old && !old.error) {
        merged.push({ ...old, file: r.file || old.file });   // 用旧数据，文件名为当前
        console.log('MERGE ' + r.code + '：本次失败，保留旧成功数据');
      } else {
        merged.push(r);
      }
    } else {
      merged.push(r);
    }
  }
  // 场景C：旧成功条目不在本次结果里 → 追加保留
  for (const code in oldByCode) {
    const o = oldByCode[code];
    if (!seen.has(code) && o && !o.error) {
      merged.push(o);
      console.log('KEEP ' + code + '：不在待发帖文件夹，保留旧成功数据');
    }
  }
  fs.writeFileSync(path.join(BASE, 'drafts-data.json'), JSON.stringify(merged, null, 2), 'utf8');
  const errs = merged.filter(r => r.error);
  console.log('=== 完成：共 ' + merged.length + ' 个（含保留/合并 ' + (merged.length - videos.length) + '），失败 ' + errs.length + ' 个 ===');
})();
