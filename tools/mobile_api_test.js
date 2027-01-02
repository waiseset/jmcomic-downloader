/* Node 端验证 mobile-api.js 的真实网络能力（模拟 AndroidNative + 本地 HTTP 代理） */
const fs = require('fs'), path = require('path'), crypto = require('crypto');
const ROOT = 'C:/tmp/jm_mobile_test';
fs.rmSync(ROOT, { recursive: true, force: true }); fs.mkdirSync(ROOT, { recursive: true });

global.window = global;
const APP = {};
global.AndroidNative = APP;
APP.info = () => JSON.stringify({ root: ROOT });
APP.md5 = (s) => crypto.createHash('md5').update(String(s), 'utf8').digest('hex');
APP.aesDecrypt = (b64, ts) => {
  const key = Buffer.from(crypto.createHash('md5').update(String(ts) + '185Hcomic3PAPP7R').digest('hex'), 'utf8');
  const d = crypto.createDecipheriv('aes-256-ecb', key, null); d.setAutoPadding(false);
  const out = Buffer.concat([d.update(Buffer.from(String(b64), 'base64')), d.final()]);
  const p = out[out.length - 1]; return out.subarray(0, out.length - p).toString('utf8');
};
APP.readText = (p) => fs.existsSync(p) ? fs.readFileSync(p, 'utf8') : null;
APP.writeText = (p, t) => { fs.mkdirSync(path.dirname(p), { recursive: true }); fs.writeFileSync(p, String(t), 'utf8'); return true; };
APP.exists = (p) => fs.existsSync(p);
APP.isDir = (p) => { try { return fs.statSync(p).isDirectory(); } catch (e) { return false; } };
APP.mkdirs = (p) => { fs.mkdirSync(p, { recursive: true }); return true; };
APP.listDir = (p) => { try { return JSON.stringify(fs.readdirSync(p, { withFileTypes: true }).map((e) => ({ name: e.name, dir: e.isDirectory(), size: e.isFile() ? fs.statSync(path.join(p, e.name)).size : 0 }))); } catch (e) { return '[]'; } };
APP.delete = (p) => { try { fs.rmSync(p, { recursive: true, force: true }); } catch (e) {} };
APP.move = (a, b) => { fs.mkdirSync(path.dirname(b), { recursive: true }); try { fs.rmSync(b, { force: true }); } catch (e) {} fs.renameSync(a, b); };
APP.readBytes = (p) => fs.existsSync(p) ? fs.readFileSync(p).toString('base64') : null;
APP.writeBytes = (p, b64) => { fs.mkdirSync(path.dirname(p), { recursive: true }); fs.writeFileSync(p, Buffer.from(b64, 'base64')); return true; };
APP.size = (p) => { try { return fs.statSync(p).size; } catch (e) { return 0; } };
APP.toast = () => {}; APP.copyText = () => {};
APP.exportRecords = (j, c) => { const p = path.join(ROOT, 'exports'); fs.mkdirSync(p, { recursive: true }); fs.writeFileSync(path.join(p, 'records.json'), j); fs.writeFileSync(path.join(p, 'records.csv'), c); return { path: p }; };
APP.openPath = () => {};

global.__mobileProxy = async (req) => {
  const ctl = new AbortController(); const to = setTimeout(() => ctl.abort(), req.timeout || 15000);
  try {
    const r = await fetch(req.url, { method: req.method || 'GET', headers: req.headers || {}, body: req.body || undefined, signal: ctl.signal, redirect: 'follow' });
    const buf = Buffer.from(await r.arrayBuffer());
    return { status: r.status, b64: buf.toString('base64'), setCookies: (typeof r.headers.getSetCookie === 'function' ? r.headers.getSetCookie() : []) };
  } catch (e) { return { error: String((e.cause && e.cause.code) || e.name + ': ' + e.message) }; }
  finally { clearTimeout(to); }
};
const events = [];
global.__pyEvents = (arr) => { arr.forEach((e) => events.push(e)); };
require('../mobile/mobile-net.js');
require('../mobile/mobile-api.js');
const API = global.pywebview.api;
const cred = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'selftest_cred.json'), 'utf8'));
const waitEvent = (name, ms) => new Promise((res, rej) => {
  const t0 = Date.now();
  const iv = setInterval(() => {
    const i = events.findIndex((e) => e[0] === name);
    if (i >= 0) { const e = events.splice(i, 1)[0]; clearInterval(iv); res(e[1]); }
    else if (Date.now() - t0 > ms) { clearInterval(iv); rej(new Error('timeout waiting ' + name)); }
  }, 100);
});
const step = process.argv[2] || 'all';
(async () => {
  const b = await API.boot();
  console.log('BOOT', b.version, 'last_user', b.last_user, 'accounts', JSON.stringify(b.accounts), 'records', b.records.length);
  const lr = await API.login(cred.username, cred.password, true);
  console.log('LOGIN', lr.ok, lr.error || '', lr.user_info && JSON.stringify(lr.user_info));
  if (!lr.ok) process.exit(1);
  if (step === 'comments') {
    try {
      const d = await global.JMNet.api('/forum', { params: { mode: 'manhua', aid: '1493118', page: 1, lang: 'chs' }, retries: 1 });
      console.log('RAW type', typeof d, 'keys', d && typeof d === 'object' ? Object.keys(d) : '', 'listlen', d && d.list && d.list.length, 'total', d && d.total);
      if (d && d.list && d.list[0]) console.log('ITEM keys', Object.keys(d.list[0]).join(','), 'content', String(d.list[0].content).slice(0, 60));
    } catch (e) { console.log('RAW ERR', e && e.message); }
    const cm = await API.comments('1493118', 1);
    console.log('COMMENTS', JSON.stringify(cm).slice(0, 400));
    process.exit(0);
  }
  if (step === 'basic' || step === 'all') {
    const r = await API.search('鬼灭', 1, 'w', '0', 'tf');
    console.log('SEARCH', r.ok, r.error || '', 'total', r.total, 'pages', r.pages, 'n', (r.items || []).length, 'first', r.items && r.items[0] && r.items[0].title);
    const d = await API.discover(1, 'w', '0', 'mv');
    console.log('DISCOVER', d.ok, d.error || '', 'total', d.total, 'pages', d.pages, 'n', d.items.length, 'first', d.items[0] && d.items[0].title);
    const det = await API.detail('1493118');
    console.log('DETAIL', det.ok, det.error || '', JSON.stringify(det.detail ? { id: det.detail.id, name: (det.detail.name || '').slice(0, 20), pages: det.detail.pages, episodes: det.detail.episodes, likes: det.detail.likes, is_fav: det.detail.is_fav } : det));
    const cm = await API.comments('1493118', 1);
    console.log('COMMENTS', cm.ok, cm.error || '', 'total', cm.total, 'pages', cm.pages, 'n', cm.items.length, 'first', cm.items[0] && cm.items[0].user + ': ' + (cm.items[0].content || '').slice(0, 24));
    const wl = await API.watch_list(1);
    console.log('WATCHLIST', wl.ok, wl.error || '', 'total', wl.total, 'n', wl.items.length, 'first', wl.items[0] && wl.items[0].title);
    const rk = await API.rankings('week', 1);
    console.log('RANK', rk.ok, rk.error || '', 'total', rk.total, 'n', rk.items && rk.items.length);
    const ms = await API.messages(1);
    console.log('MSGS', ms.ok, ms.error || '', 'total', ms.total, 'n', ms.items && ms.items.length, 'first', ms.items[0] && ms.items[0].user);
  }
  if (step === 'fav' || step === 'all') {
    const rf = API.refresh_favorites();
    console.log('REFRESH', JSON.stringify(rf));
    const ev = await waitEvent('favorites', 180000).catch((e) => ({ timeout: e.message }));
    if (ev && ev.items) {
      console.log('FAVORITES', 'n', ev.items.length, 'total', ev.total, 'info', JSON.stringify(ev.info), 'hint', ev.hint || '');
      console.log('TOP', ev.items.slice(0, 3).map((x) => x.aid + ':' + x.title.slice(0, 18)).join(' | '));
      console.log('CACHE_FILE', fs.existsSync(path.join(ROOT, 'fav_cache_' + cred.username + '.json')));
    } else console.log('FAV_EVENT', JSON.stringify(ev));
  }
  if (step === 'like') {
    const al = await API.like('1493118');
    console.log('LIKE', JSON.stringify(al));
    const sf = await API.set_favorite('1502290');
    console.log('FAV_TOGGLE1', JSON.stringify(sf));
    const sf2 = await API.set_favorite('1502290');
    console.log('FAV_TOGGLE2', JSON.stringify(sf2));
    const ck = await API.checkin();
    console.log('CHECKIN', JSON.stringify(ck).slice(0, 300));
  }
  process.exit(0);
})().catch((e) => { console.error('FAIL', e && e.stack || e); process.exit(1); });
