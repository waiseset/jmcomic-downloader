/* v2.2.0 手机端本地记录操作离线测试：open_path / delete_local（不联网） */
const fs = require('fs'), path = require('path'), crypto = require('crypto');
const ROOT = 'C:/tmp/jm_mobile_ops_test';
fs.rmSync(ROOT, { recursive: true, force: true }); fs.mkdirSync(path.join(ROOT, 'downloads'), { recursive: true });

global.window = global;
const APP = {};
global.AndroidNative = APP;
const opened = [], deleted = [];
APP.info = () => JSON.stringify({ root: ROOT });
APP.md5 = (s) => crypto.createHash('md5').update(String(s), 'utf8').digest('hex');
APP.aesDecrypt = () => '';
APP.readText = (p) => fs.existsSync(p) ? fs.readFileSync(p, 'utf8') : null;
APP.writeText = (p, t) => { fs.mkdirSync(path.dirname(p), { recursive: true }); fs.writeFileSync(p, String(t), 'utf8'); return true; };
APP.exists = (p) => fs.existsSync(p);
APP.isDir = (p) => { try { return fs.statSync(p).isDirectory(); } catch (e) { return false; } };
APP.mkdirs = (p) => { fs.mkdirSync(p, { recursive: true }); return true; };
APP.listDir = (p) => { try { return JSON.stringify(fs.readdirSync(p, { withFileTypes: true }).map((e) => ({ name: e.name, dir: e.isDirectory(), size: e.isFile() ? fs.statSync(path.join(p, e.name)).size : 0 }))); } catch (e) { return '[]'; } };
APP.delete = (p) => { deleted.push(p); try { fs.rmSync(p, { recursive: true, force: true }); return true; } catch (e) { return false; } };
APP.move = (a, b) => { fs.mkdirSync(path.dirname(b), { recursive: true }); fs.renameSync(a, b); return true; };
APP.readBytes = (p) => fs.existsSync(p) ? fs.readFileSync(p).toString('base64') : null;
APP.writeBytes = (p, b64) => { fs.mkdirSync(path.dirname(p), { recursive: true }); fs.writeFileSync(p, Buffer.from(b64, 'base64')); return true; };
APP.size = (p) => { try { return fs.statSync(p).size; } catch (e) { return 0; } };
APP.toast = () => {}; APP.copyText = () => {};
APP.exportRecords = () => ({ path: ROOT });
APP.openPath = (p) => { opened.push(p); return true; };
APP.imageOp = undefined;
global.__mobileProxy = async () => ({ status: 503, b64: '', setCookies: [] });
const events = [];
global.__pyEvents = (arr) => { arr.forEach((e) => events.push(e)); };
require('../mobile/mobile-net.js');
require('../mobile/mobile-api.js');
const API = global.pywebview.api;

function mkAlbum(out, name, n) {
  const d = path.join(out, name);
  fs.mkdirSync(d, { recursive: true });
  for (let i = 1; i <= n; i++) fs.writeFileSync(path.join(d, ('0000' + i).slice(-5) + '.jpg'), 'x');
  return d;
}
(async () => {
  const out = path.join(ROOT, 'downloads');
  const a1 = mkAlbum(out, '本地测试漫画A', 3);
  const a2 = mkAlbum(out, '本地测试漫画B', 2);
  const outside = path.join(ROOT, 'outside_important'); fs.mkdirSync(outside, { recursive: true });
  fs.writeFileSync(path.join(outside, 'keep.txt'), 'keep');
  const cfg = { out_dir: out, cfg_ver: 2 };
  fs.writeFileSync(path.join(ROOT, 'config.json'), JSON.stringify(cfg, null, 1), 'utf8');
  const recs = { version: 1, items: {
    '900001': { id: '900001', title: '本地测试漫画A', dir: a1, chapters: 1, images: 3, ts: '2027-01-02 19:00:00' },
    '900002': { id: '900002', title: '本地测试漫画B', dir: a2, chapters: 2, images: 2, ts: '2027-01-02 18:00:00' },
    '900003': { id: '900003', title: '手工记录（目录不存在）', dir: '', chapters: 0, images: 0, ts: '2027-01-02 17:00:00' },
  } };
  fs.writeFileSync(path.join(ROOT, 'records.json'), JSON.stringify(recs, null, 1), 'utf8');
  const b = await API.boot();
  const r = {};
  const o1 = await API.open_path('album', '900001');
  const fw = (x) => String(x || '').replace(/\\/g, '/');
  r.open_existing = o1.ok === true && fw(opened[opened.length - 1]) === fw(a1);
  const o2 = await API.open_path('album', '900003');
  r.open_missing = o2.ok === false && String(o2.error || '').includes('目录不存在');
  const o3 = await API.open_path('out');
  r.open_out = o3.ok === true && fw(opened[opened.length - 1]) === fw(out);
  const d1 = await API.delete_local('900001');
  r.delete_ok = d1.ok === true && d1.images === 3 && !fs.existsSync(a1) && fs.existsSync(a2);
  r.delete_record = !fs.existsSync(path.join(ROOT, 'records.json')) || !JSON.parse(fs.readFileSync(path.join(ROOT, 'records.json'), 'utf8')).items['900001'];
  r.items_left = Array.isArray(d1.items) && d1.items.length === 2 && d1.items.every((x) => x.id !== '900001');
  const d2 = await API.delete_local('900002');
  r.delete_count = d2.ok === true && d2.images === 2;
  const d3 = await API.delete_local('900003');
  r.delete_missing = d3.ok === false;
  // 拒绝删除下载根目录之外的东西：伪造记录
  const recs2 = JSON.parse(fs.readFileSync(path.join(ROOT, 'records.json'), 'utf8'));
  recs2.items['900009'] = { id: '900009', title: 'x', dir: outside, chapters: 0, images: 0, ts: '' };
  fs.writeFileSync(path.join(ROOT, 'records.json'), JSON.stringify(recs2, null, 1), 'utf8');
  await API.records_list();
  const d4 = await API.delete_local('900009');
  r.reject_outside = d4.ok === false && fs.existsSync(path.join(outside, 'keep.txt')) && fs.existsSync(outside);
  // 越界路径
  const d5 = await API.delete_local('../outside_important');
  r.reject_traversal = d5.ok === false && fs.existsSync(outside);
  const rl = await API.records_list();
  r.records_after = JSON.stringify(rl.items.map((x) => String(x.id)).sort()) === JSON.stringify(['900003', '900009']);
  console.log('RL', JSON.stringify(rl.items.map((x) => x.id)), 'OPENED', JSON.stringify(opened.map(fw)));
  console.log('CHECKS', JSON.stringify(r));
  const ok = Object.values(r).every(Boolean);
  console.log(ok ? 'MOBILE_OPS_OK' : 'MOBILE_OPS_FAIL');
  process.exit(ok ? 0 : 1);
})().catch((e) => { console.log('ERR', e && e.stack || e); process.exit(1); });
