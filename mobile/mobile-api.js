/* jmcomic mobile — Bridge 实现（替代桌面 pywebview 后端：直接用 JS 调 JM API + Canvas 解码 + 原生文件存储） */
(function (global) {
  'use strict';

  var NET = global.JMNet;
  var VERSION = '2.4.0';
  var INDEX_KEY = 'jmcomic-mobile-2.0';
  var EXT_IMAGE = /\.(png|jpe?g|webp|gif|bmp)$/i;

  /* ============================================================ 基础工具 */
  function ANC() { return global.AndroidNative || null; }
  function sleep(ms) { return NET.sleep(ms); }
  function escRe(s) { return String(s).replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); }
  function J() {
    var arr = [];
    for (var i = 0; i < arguments.length; i++) if (arguments[i] != null && arguments[i] !== '') arr.push(String(arguments[i]));
    var s = arr.join('/');
    return s.replace(/\\/g, '/').replace(/\/{2,}/g, '/').replace(/\/$/, '') || '/';
  }
  function fmtTs(ts) {
    var d = new Date(ts || Date.now());
    var p = function (x) { return String(x).padStart(2, '0'); };
    return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' + p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
  }
  function tsToDate(sec) {
    var n = Number(sec);
    if (!n) return '';
    var d = new Date(n * 1000); if (isNaN(d.getTime())) return '';
    var p = function (x) { return String(x).padStart(2, '0'); };
    return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate());
  }
  function safeDirname(name, fallback) {
    var s = String(name || '').replace(/[\\/:*?"<>|\x00-\x1f]/g, ' ').replace(/\s+/g, ' ').trim().replace(/[. ]+$/g, '');
    if (s.length > 90) s = s.slice(0, 90).trim();
    return s || String(fallback || 'album');
  }
  function authorText(a) {
    if (Array.isArray(a)) return a.filter(Boolean).join(' / ');
    return a == null ? '' : String(a);
  }
  function errMsg(e) { return (e && e.message) ? e.message : String(e || '未知错误'); }
  function friendly(e) {
    var m = errMsg(e);
    if (e && e.auth) return '登录状态已失效，请重新登录';
    if (/Failed to fetch|NetworkError|网络|超时|timeout/i.test(m)) return m || '网络错误，请检查网络后重试';
    return m;
  }
  function localImgUrl(p) { return '/__img?p=' + encodeURIComponent(J(p)); }
  function localFileUrl(p) { return '/__local?p=' + encodeURIComponent(J(p)); }
  function hasNativeImg() { try { return !!(NET && NET.hasNativeImg && NET.hasNativeImg()); } catch (e) { return false; } }

  /* 原生图片管线并发闸门：避免同时解码过多大图导致手机内存吃紧 */
  var NATIVE_MAX = 16, _nativeActive = 0, _nativeQueue = [];
  function _nativeNext() { var fn = _nativeQueue.shift(); if (fn) { _nativeActive++; fn(); } else _nativeActive = Math.max(0, _nativeActive - 1); }
  async function runNativeImgOp(req) {
    await new Promise(function (resolve) { if (_nativeActive < NATIVE_MAX) { _nativeActive++; resolve(); } else _nativeQueue.push(resolve); });
    try {
      if (typeof global.__nativeImgHook === 'function') return await global.__nativeImgHook(req);
      var resp = await fetch('/__op', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(req) });
      return await resp.json();
    } finally { _nativeNext(); }
  }
  function noteNativeOk(res, urls) {
    var host = (res && res.cdn) || NET.hostOf(urls && urls[0]);
    if (host) NET.noteImgSuccess(host);
  }
  function noteNativeFail(urls) {
    var host = NET.hostOf(urls && urls[0]);
    if (host) NET.noteImgFail(host);
  }

  /* ============================================================ 原生文件访问 */
  var _root = null;
  function info() {
    try { var n = ANC(); return n && n.info ? JSON.parse(n.info()) : {}; } catch (e) { return {}; }
  }
  function root() {
    if (_root == null) { var inf = info(); _root = inf.root || '.'; }
    return _root;
  }
  function readText(path) { try { var n = ANC(); return n ? n.readText(path) : null; } catch (e) { return null; } }
  function writeText(path, text) { try { var n = ANC(); var p = J(path); n.mkdirs(p.substring(0, p.lastIndexOf('/'))); return !!n.writeText(p, String(text)); } catch (e) { return false; } }
  function exists(p) { try { return !!ANC().exists(J(p)); } catch (e) { return false; } }
  function isDir(p) { try { return !!ANC().isDir(J(p)); } catch (e) { return false; } }
  function ensureDir(p) { try { ANC().mkdirs(J(p)); return true; } catch (e) { return false; } }
  function deletePath(p) { try { var n = ANC(); if (!n || !n.delete) return false; var r = n.delete(J(p)); return r !== false; } catch (e) { return false; } }
  function listDir(p) {
    try { var n = ANC(); var s = n.listDir(J(p)); var a = JSON.parse(s || '[]'); return Array.isArray(a) ? a : []; } catch (e) { return []; }
  }
  function readJson(path, fallback) {
    try { var t = readText(path); if (!t) return fallback; var d = JSON.parse(t); return d == null ? fallback : d; } catch (e) { return fallback; }
  }
  function writeJson(path, obj) { return writeText(path, JSON.stringify(obj, null, 1)); }
  function naturalCmp(a, b) { return String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: 'base' }); }

  /* ============================================================ 事件推送 */
  var _evq = [], _evTimer = null;
  function emit(name, payload) {
    _evq.push([name, payload]);
    if (_evTimer) return;
    _evTimer = setTimeout(function () {
      _evTimer = null;
      var arr = _evq.splice(0, _evq.length);
      try { if (typeof global.__pyEvents === 'function') global.__pyEvents(arr); } catch (e) { /* ignore */ }
    }, 40);
  }

  /* ============================================================ 配置 */
  var CFG = null;
  function cfgPath() { return J(root(), 'config.json'); }
  function defaultConfig() {
    return {
      config_ver: 4, accounts: [], out_dir: (info().out || J(root(), 'downloads')), suffix: '.jpg',
      album_workers: 2, image_threads: 12, photo_threads: 4, skip_exist: true, fav_workers: 6, cover_workers: 4,
      view_mode: 'grid', sort_mode: 'time_desc', theme: 'light', auto_checkin: true, tray: false, only_new: false,
      last_user: '', net_proxy_mode: 'auto', net_proxy_url: '', net_doh: false, net_doh_url: 'https://doh.pub/dns-query',
      net_timeout: 15, net_auto_route: true, ui_ver: '1.4',
      reader_auto: false, reader_speed: 6, reader_filter: false, reader_margin_on: false, reader_margin: 30
    };
  }
  function loadCfg() {
    var def = defaultConfig();
    var raw = readJson(cfgPath(), null);
    var cfg = def;
    if (raw && typeof raw === 'object' && !Array.isArray(raw)) {
      Object.keys(raw).forEach(function (k) { cfg[k] = raw[k]; });
    }
    if (!cfg.out_dir) cfg.out_dir = def.out_dir;
    if (!Array.isArray(cfg.accounts)) cfg.accounts = [];
    if (['light', 'dark'].indexOf(cfg.theme) < 0) cfg.theme = 'light';
    // v4：手机端默认从「逐部串行」升级为「部级并发」，并把旧默认值迁移到新默认（保留用户自定义值）
    var rawVer = (raw && typeof raw.config_ver === 'number') ? raw.config_ver : 0;
    if (rawVer < 4) {
      if (Number(cfg.album_workers) === 1 || cfg.album_workers == null || cfg.album_workers === '') cfg.album_workers = 2;
      if (Number(cfg.fav_workers) === 4 || cfg.fav_workers == null || cfg.fav_workers === '') cfg.fav_workers = 6;
      cfg.config_ver = 4;
      try { writeJson(cfgPath(), cfg); } catch (e) { /* ignore */ }
    }
    CFG = cfg;
    return cfg;
  }
  function saveCfg() { try { writeJson(cfgPath(), CFG); } catch (e) { /* ignore */ } }

  /* 密码混淆（UTF-8 XOR + base64） */
  function xorBytes(bytes, key) {
    var kb = NET.utf8Encode(key), out = new Uint8Array(bytes.length);
    for (var i = 0; i < bytes.length; i++) out[i] = bytes[i] ^ kb[i % kb.length];
    return out;
  }
  function maskPwd(pwd) { try { return NET.bytesToB64(xorBytes(NET.utf8Encode(String(pwd || '')), INDEX_KEY)); } catch (e) { return ''; } }
  function unmaskPwd(m) { try { if (!m) return ''; return NET.utf8Decode(xorBytes(NET.b64ToBytes(String(m)), INDEX_KEY)); } catch (e) { return ''; } }

  /* ============================================================ 运行态 */
  var USER = '', PWD = '', USER_INFO = null, CHECKIN_DONE = false, CHECKIN_BUSY = false;
  var FAV_RAW = [], FAV_BUSY = false, SEARCH_ITEMS = [], DETAIL_CACHE = {}, PHOTO_CACHE = {}, WATCH_STATE = {};
  var RECORDS = {}, BUSY = false, STOP = false, LIKES = {};

  /* ---- 收藏缓存 ---- */
  function favCachePath(user) { return J(root(), 'fav_cache_' + String(user || '').replace(/[^0-9A-Za-z_.-]/g, '_') + '.json'); }
  function normalizeFavItem(it) {
    if (!it || typeof it !== 'object') return null;
    var aid = String(it.aid || it.album_id || it.id || '').replace(/^JM/i, '');
    if (!aid) return null;
    var x = { aid: aid, title: it.title || it.name || '', author: authorText(it.author), category: catTitle(it.category), tags: Array.isArray(it.tags) ? it.tags : [], is_fav: true };
    if (it.fav_ts) x.fav_ts = it.fav_ts;
    return x;
  }
  function loadFavCache(user) {
    if (!user) return [];
    var d = readJson(favCachePath(user), null);
    var arr = d && Array.isArray(d.items) ? d.items : (Array.isArray(d) ? d : []);
    var out = [], seen = {};
    arr.forEach(function (it) { var x = normalizeFavItem(it); if (x && !seen[x.aid]) { seen[x.aid] = 1; out.push(x); } });
    return out;
  }
  function saveFavCache(user, items) {
    if (!user) return;
    writeJson(favCachePath(user), { user: user, total: items.length, saved_at: fmtTs(), items: items });
  }

  /* ---- 点赞本地记录 ---- */
  function likesAll() { if (!LIKES || typeof LIKES !== 'object') LIKES = {}; return LIKES; }
  function loadLikes() { LIKES = readJson(J(root(), 'liked_albums.json'), {}); if (!LIKES || typeof LIKES !== 'object') LIKES = {}; return LIKES; }
  function likedSet() { var u = USER || ''; var a = likesAll()[u]; return new Set(Array.isArray(a) ? a.map(String) : []); }
  function isLiked(aid) { return likedSet().has(String(aid)); }
  function saveLiked(aid) {
    var d = likesAll(); var u = USER || ''; if (!Array.isArray(d[u])) d[u] = [];
    if (d[u].indexOf(String(aid)) < 0) d[u].push(String(aid));
    writeJson(J(root(), 'liked_albums.json'), d);
  }

  /* ============================================================ 记录 / 进度 */
  function recordsPath() { return J(root(), 'records.json'); }
  function loadRecords() {
    var data = readJson(recordsPath(), null);
    var items = data && typeof data === 'object' ? (data.items != null ? data.items : data) : {};
    var recs = {};
    if (Array.isArray(items)) { items.forEach(function (v) { if (v && v.id != null) recs[String(v.id)] = normalizeRec(v); }); }
    else if (items && typeof items === 'object') { Object.keys(items).forEach(function (k) { var v = items[k]; if (v && typeof v === 'object') recs[String(v.id || k)] = normalizeRec(v); }); }
    RECORDS = recs; return recs;
  }
  function normalizeRec(v) {
    return { id: String(v.id || ''), title: v.title || '', dir: v.dir || '', chapters: Number(v.chapters) || 0, images: Number(v.images) || 0, ts: v.ts || '', user: v.user || '', note: v.note || '' };
  }
  function saveRecords() { writeJson(recordsPath(), { items: RECORDS }); }
  function addRecord(aid, title, dirpath, chapters, images, user, note) {
    var id = String(aid || ''); if (!id) return null;
    RECORDS = loadRecords();
    var old = RECORDS[id] || {};
    var rec = {
      id: id, title: title || old.title || '', dir: dirpath || old.dir || '',
      chapters: Number(chapters) || Number(old.chapters) || 0, images: Number(images) || Number(old.images) || 0,
      ts: fmtTs(), user: user || old.user || '', note: note || ''
    };
    RECORDS[id] = rec; saveRecords(); return rec;
  }
  function recordsList() {
    loadRecords();
    var rows = Object.keys(RECORDS).map(function (k) { var r = Object.assign({}, RECORDS[k]); r.id = String(r.id || k); return r; });
    rows.sort(function (a, b) { return String(b.ts || '').localeCompare(String(a.ts || '')); });
    return rows;
  }
  function countImages(dir) {
    if (!dir || !isDir(dir)) return 0;
    var n = 0;
    listDir(dir).forEach(function (e) { if (!e.dir && EXT_IMAGE.test(e.name)) n++; });
    return n;
  }
  function albumDirOf(aid) {
    aid = String(aid || '');
    var rec = RECORDS[aid];
    if (rec && rec.dir && isDir(rec.dir) && countImages(rec.dir) > 0) return rec.dir;
    // 有些记录只存目录没有图片计数，仍然可用
    if (rec && rec.dir && isDir(rec.dir)) return rec.dir;
    var legacy = J(CFG.out_dir, aid);
    if (isDir(legacy) && countImages(legacy) > 0) return legacy;
    return '';
  }
  function resolveAlbumDir(outDir, albumName, aid) {
    var base = safeDirname(albumName, aid);
    var cand = J(outDir, base);
    if (!exists(cand)) return cand;
    var mark = readJson(J(cand, '.jm_album.json'), null);
    if (mark && String(mark.aid) === String(aid)) return cand;
    if (!mark) {
      var rec = RECORDS[String(aid)];
      if (rec && rec.dir === cand) return cand;
      if (countImages(cand) === 0 && listDir(cand).every(function (e) { return !e.dir; })) return cand;
    }
    return J(outDir, base + ' [' + aid + ']');
  }

  var PROGRESS_CACHE = null;
  function progressPath() { return J(root(), 'reader_progress.json'); }
  function progressAll() { if (!PROGRESS_CACHE) { var d = readJson(progressPath(), {}); PROGRESS_CACHE = (d && typeof d === 'object') ? d : {}; } return PROGRESS_CACHE; }
  function progressOf(aid) {
    var b = progressAll()[USER || ''] || {}; var r = b[String(aid || '')];
    return (r && typeof r === 'object') ? r : null;
  }
  function progressSave(aid, ch, page, total, title) {
    aid = String(aid || ''); if (!aid) return { ok: false, error: '缺少相册ID' };
    ch = Math.max(0, parseInt(ch, 10) || 0); page = Math.max(0, parseInt(page, 10) || 0); total = Math.max(0, parseInt(total, 10) || 0);
    var data = progressAll(); var u = USER || ''; if (!data[u] || typeof data[u] !== 'object') data[u] = {};
    var old = data[u][aid] || {};
    var rec = { aid: aid, title: title || old.title || '', ch: ch, page: page, total: total || Number(old.total) || 0, ts: Date.now() / 1000 };
    data[u][aid] = rec;
    writeJson(progressPath(), data);
    return { ok: true, progress: rec };
  }

  /* ============================================================ 条目映射 */
  function catTitle(c) { if (!c) return ''; if (typeof c === 'string') return c; return c.title || c.name || ''; }
  function isFav(aid) { aid = String(aid); for (var i = 0; i < FAV_RAW.length; i++) if (String(FAV_RAW[i].aid) === aid) return true; return false; }
  function metaToItem(meta, aid, isFavDefault) {
    meta = meta || {};
    aid = String(aid || meta.id || meta.aid || '').replace(/^JM/i, '');
    if (!aid) return null;
    var it = {
      aid: aid, title: meta.name || meta.title || '', author: authorText(meta.author), category: catTitle(meta.category),
      tags: Array.isArray(meta.tags) ? meta.tags : (meta.tags ? [String(meta.tags)] : []),
      is_fav: meta.is_favorite != null ? !!meta.is_favorite : (isFavDefault != null ? !!isFavDefault : isFav(aid))
    };
    if (meta.description) it.desc = meta.description;
    return it;
  }
  function mapContent(content, isFavDefault) {
    var out = [];
    (content || []).forEach(function (entry) {
      var aid, meta;
      if (Array.isArray(entry)) { aid = entry[0]; meta = entry[1] || {}; }
      else { meta = entry || {}; aid = meta.id || meta.aid; }
      var it = metaToItem(meta, aid, isFavDefault);
      if (it) out.push(it);
    });
    return out;
  }
  function markFavIn(items) { var set = new Set(FAV_RAW.map(function (x) { return String(x.aid); })); (items || []).forEach(function (it) { it.is_fav = set.has(String(it.aid)); }); return items; }

  /* ============================================================ 收藏抓取 */
  async function fetchFavPage(pageNo, tries) {
    tries = tries || 3;
    var last = null;
    for (var t = 0; t < tries; t++) {
      try {
        var d = await NET.api('/favorite', { params: { page: pageNo, folder_id: '0', o: 'mr', _t: Date.now() }, retries: 2, timeout: 15000 });
        var items = mapContent(d && (d.content || d.list || d.items), true);
        var total = Number(d && d.total) || 0;
        return { total: total, items: items, page: pageNo };
      } catch (e) { last = e; await sleep(350); }
    }
    throw last || new Error('收藏接口失败');
  }

  /* ============================================================ 封面 / 图片 */
  function coversDir() { return J(root(), 'covers'); }
  function coverFile(aid, size) { return J(coversDir(), String(aid) + (size || '') + '.jpg'); }
  function previewsDir() { return J(root(), 'previews'); }
  function previewFile(pid, fn) { return J(previewsDir(), String(pid) + '_' + baseNameNoExt(fn) + '_q86.jpg'); }
  function bytesMime(bytes, filename) {
    if (bytes && bytes.length > 12) {
      if (bytes[0] === 0x89 && bytes[1] === 0x50) return 'image/png';
      if (bytes[0] === 0xFF && bytes[1] === 0xD8) return 'image/jpeg';
      if (bytes[0] === 0x47 && bytes[1] === 0x49) return 'image/gif';
      if (bytes[0] === 0x52 && bytes[1] === 0x49 && bytes[8] === 0x57) return 'image/webp';
      if (bytes[0] === 0x42 && bytes[1] === 0x4D) return 'image/bmp';
    }
    return /\.png$/i.test(filename || '') ? 'image/png' : /\.webp$/i.test(filename || '') ? 'image/webp' : 'image/jpeg';
  }
  async function fetchCoverRaw(aid, size) {
    size = size || '';
    var n = ANC();
    var f = coverFile(aid, size);
    if (exists(f) && countSizeSafe(f) > 200) {
      if (hasNativeImg()) return { dataUrl: localImgUrl(f), bytes: countSizeSafe(f), local: true };
      try { var b64 = n.readBytes(f); if (b64 && b64.length > 200) { var bytes = NET.b64ToBytes(b64); return { dataUrl: 'data:' + bytesMime(bytes) + ';base64,' + b64, bytes: bytes }; } } catch (e) { /* refetch */ }
    }
    /* 原生管线：封面取图在后台 Java 线程完成，直接落盘到 covers/，JS 只拿本地 URL（不再经 base64 来回搬运） */
    if (hasNativeImg()) {
      ensureDir(coversDir());
      var urls = NET.coverUrls(aid, size, 4);
      var res = null;
      try { res = await runNativeImgOp({ mode: 'cover', urls: urls, headers: NET.imgHeaders(), dest: f, timeout: 15000 }); } catch (e) { res = { ok: false, error: errMsg(e) }; }
      if (res && res.ok && res.bytes > 200) { noteNativeOk(res, urls); return { dataUrl: res.url, bytes: res.bytes, local: true }; }
      noteNativeFail(urls);
      throw new Error((res && res.error) || '封面下载失败');
    }
    var last = null;
    for (var attempt = 0; attempt < 3; attempt++) {
      var url = NET.coverUrls(aid, size, 1)[0];
      try {
        var r = await NET.http({ url: url, method: 'GET', timeout: 12000, headers: NET.imgHeaders() });
        if (r.status !== 200 || !r.b64 || r.b64.length < 200) throw new Error('HTTP ' + r.status);
        var bytes = NET.b64ToBytes(r.b64);
        if (bytes.length < 200) throw new Error('封面为空');
        ensureDir(coversDir());
        try { n.writeBytes(f, r.b64); } catch (e) { /* ignore */ }
        NET.noteImgSuccess(NET.hostOf(url));
        return { dataUrl: 'data:' + bytesMime(bytes) + ';base64,' + r.b64, bytes: bytes };
      } catch (e) { last = e; NET.noteImgFail(NET.hostOf(url)); await sleep(120); }
    }
    throw last || new Error('封面下载失败');
  }
  async function coverDataUrl(aid, size) { try { var c = await fetchCoverRaw(aid, size); return c.dataUrl; } catch (e) { return ''; } }
  async function coverMap(ids, size) {
    ids = (ids || []).map(String).filter(Boolean);
    if (!ids.length || !ANC()) return {};
    var out = {}, idx = 0;
    var run = async function () {
      while (true) {
        if (idx >= ids.length) return;
        var aid = ids[idx++];
        var url = await coverDataUrl(aid, size != null ? size : '_3x4');
        if (url) out[aid] = url;
      }
    };
    var ws = []; for (var i = 0; i < Math.min(8, ids.length); i++) ws.push(run());
    await Promise.all(ws); return out;
  }

  async function bitmapFromBytes(bytes, mime) {
    if (typeof createImageBitmap === 'function') {
      return await createImageBitmap(new Blob([bytes], { type: mime }));
    }
    return await new Promise(function (resolve, reject) {
      var blob = new Blob([bytes], { type: mime }); var url = URL.createObjectURL(blob);
      var img = new Image();
      img.onload = function () { URL.revokeObjectURL(url); resolve(img); };
      img.onerror = function () { URL.revokeObjectURL(url); reject(new Error('图片解码失败')); };
      img.src = url;
    });
  }
  function canvasFromBitmap(bmp, num) {
    var w = bmp.width || bmp.naturalWidth, h = bmp.height || bmp.naturalHeight;
    var cv = document.createElement('canvas'); cv.width = w; cv.height = h;
    var ctx = cv.getContext('2d');
    if (num > 1) {
      var over = h % num, base = Math.floor(h / num);
      for (var i = 0; i < num; i++) {
        var move = base, ySrc = h - move * (i + 1) - over, yDst = move * i;
        if (i === 0) move += over; else yDst += over;
        ctx.drawImage(bmp, 0, ySrc, w, move, 0, yDst, w, move);
      }
    } else ctx.drawImage(bmp, 0, 0, w, h);
    return cv;
  }
  function flatCanvas(cv, bg) {
    var out = document.createElement('canvas'); out.width = cv.width; out.height = cv.height;
    var c = out.getContext('2d'); c.fillStyle = bg || '#ffffff'; c.fillRect(0, 0, out.width, out.height); c.drawImage(cv, 0, 0);
    return out;
  }
  function canvasBlob(cv, mime, quality) {
    return new Promise(function (resolve, reject) {
      cv.toBlob(function (b) { b ? resolve(b) : reject(new Error('图片编码失败')); }, mime, quality);
    });
  }
  async function decodeImageData(bytes, pid, filename) {
    var mime = bytesMime(bytes, filename);
    var bmp = await bitmapFromBytes(bytes, mime);
    var num = NET.scrambleNum(pid, filename);
    var cv = canvasFromBitmap(bmp, num);
    try { if (bmp.close) bmp.close(); } catch (e) { /* ignore */ }
    return cv;
  }
  async function bytesToDataUrlJpeg(bytes, pid, filename, quality, maxW) {
    var cv = await decodeImageData(bytes, pid, filename);
    var out = flatCanvas(cv, '#ffffff');
    var w = out.width, h = out.height;
    if (maxW && w > maxW) { var small = document.createElement('canvas'); small.width = maxW; small.height = Math.round(h * maxW / w); small.getContext('2d').drawImage(out, 0, 0, small.width, small.height); out = small; }
    var blob = await canvasBlob(out, 'image/jpeg', quality || 0.86);
    var buf = new Uint8Array(await blob.arrayBuffer());
    return 'data:image/jpeg;base64,' + NET.bytesToB64(buf);
  }

  /* ============================================================ 章节解析 */
  async function albumRaw(aid, fresh) {
    aid = String(aid);
    var c = DETAIL_CACHE[aid];
    if (!fresh && c && (Date.now() - (c._ts || 0) < 300000)) return c;
    var raw = await NET.api('/album', { params: { id: aid }, retries: 3 });
    if (!raw || typeof raw !== 'object') throw new Error('相册数据异常');
    raw._ts = Date.now(); DETAIL_CACHE[aid] = raw; return raw;
  }
  function chaptersOf(album, aid) {
    aid = String(aid);
    var series = Array.isArray(album && album.series) ? album.series.filter(function (s) { return s && (s.id != null || s.photo_id != null); }) : [];
    var list = [];
    if (series.length > 1 || (series.length === 1 && String(series[0].id != null ? series[0].id : series[0].photo_id) !== aid)) {
      series.forEach(function (s, i) {
        list.push({ pid: String(s.id != null ? s.id : s.photo_id), name: '第' + (i + 1) + '话', rawName: String(s.name || ''), index: i });
      });
    } else {
      list.push({ pid: aid, name: '第1话', rawName: '', index: 0 });
    }
    return list;
  }
  async function chapterImages(pid) {
    pid = String(pid);
    var c = PHOTO_CACHE[pid];
    if (c && (Date.now() - c.ts < 900000)) return c;
    var d = await NET.api('/chapter', { params: { id: pid }, retries: 3 });
    if (!d || !Array.isArray(d.images) || !d.images.length) throw new Error('章节没有图片数据');
    var rec = { images: d.images.slice(), total: d.images.length, name: d.name || '', ts: Date.now() };
    clearDead('PHOTO_CACHE', 60);
    PHOTO_CACHE[pid] = rec; return rec;
  }
  function clearDead(name, limit) {
    var keys = Object.keys(PHOTO_CACHE); if (keys.length > limit) { keys.sort(function (a, b) { return (PHOTO_CACHE[a].ts || 0) - (PHOTO_CACHE[b].ts || 0); }).slice(0, keys.length - Math.floor(limit * 0.7)).forEach(function (k) { delete PHOTO_CACHE[k]; }); }
  }

  /* ============================================================ 详情 / 评论 */
  function albumDetailDict(raw, aid) {
    var series = Array.isArray(raw.series) ? raw.series : [];
    var episodes = series.length > 1 || (series.length === 1 && String(series[0].id != null ? series[0].id : series[0].photo_id) !== String(aid)) ? series.length : 1;
    var dir = albumDirOf(aid);
    return {
      id: String(raw.id || aid), name: raw.name || '', authors: authorText(raw.author), category: catTitle(raw.category),
      tags: Array.isArray(raw.tags) ? raw.tags.join('、') : String(raw.tags || ''),
      works: raw.works || '', actors: authorText(raw.actors),
      pages: Number(raw.total_photos) || 0, episodes: episodes,
      pub: tsToDate(raw.addtime), updated: tsToDate(raw.update_time || raw.updatetime || ''),
      likes: raw.likes == null ? '' : String(raw.likes), views: raw.total_views == null ? '' : String(raw.total_views),
      comments: raw.comment_total == null ? '' : String(raw.comment_total),
      desc: raw.description || '', liked: !!(raw.liked || isLiked(aid)), is_fav: isFav(aid) || !!raw.is_favorite,
      downloaded: !!dir, dir: dir
    };
  }
  function decodeEntities(s) {
    var named = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ', ldquo: '“', rdquo: '”', lsquo: '‘', rsquo: '’', hellip: '…', mdash: '—', ndash: '–', middot: '·' };
    return String(s).replace(/&(#x?[0-9a-fA-F]+|[a-zA-Z]+);/g, function (m, ent) {
      if (ent[0] === '#') {
        var code = ent[1] === 'x' || ent[1] === 'X' ? parseInt(ent.slice(2), 16) : parseInt(ent.slice(1), 10);
        try { return String.fromCodePoint(code); } catch (e) { return m; }
      }
      return named[ent] != null ? named[ent] : m;
    });
  }
  function stripHtml(s) {
    s = String(s == null ? '' : s);
    s = s.replace(/<br\s*\/?>/gi, '\n').replace(/<\/p>/gi, '\n').replace(/<[^>]+>/g, '');
    s = decodeEntities(s);
    return s.replace(/[ \t\r\f\v]+/g, ' ').replace(/\n{3,}/g, '\n\n').trim();
  }
  function convComment(it) {
    var exp = (it && it.expinfo && typeof it.expinfo === 'object') ? it.expinfo : {};
    return {
      cid: String(it.CID || ''), uid: String(it.UID || ''), user: String(it.nickname || it.username || ''), username: String(it.username || ''),
      level: String(exp.level_name || ''), level_num: parseInt(exp.level, 10) || 0, likes: String(it.likes == null ? '0' : it.likes),
      time: String(it.addtime || ''), content: stripHtml(it.content),
      replies: (Array.isArray(it.replys) ? it.replys : []).filter(function (x) { return x && typeof x === 'object'; }).slice(0, 5).map(convComment)
    };
  }

  /* ============================================================ 下载引擎 */
  function extOf(suffix) { suffix = String(suffix || '.jpg').toLowerCase(); if (['.png', '.jpg', '.jpeg', '.webp'].indexOf(suffix) < 0) return '.jpg'; return suffix; }
  function outMimeOf(suffix) { suffix = extOf(suffix); return suffix === '.png' ? 'image/png' : suffix === '.webp' ? 'image/webp' : 'image/jpeg'; }
  function baseNameNoExt(fn) { return String(fn || '').replace(/^.*[\\/]/, '').replace(/\.[^.]+$/, '').replace(/[^0-9A-Za-z_\-]/g, '') || ('img' + Date.now()); }
  function pad5(n) { return String(n).padStart(5, '0'); }

  async function poolRun(items, limit, fn, stop) {
    var idx = 0;
    var run = async function () {
      while (true) {
        if (stop && stop()) return;
        if (idx >= items.length) return;
        var my = items[idx++];
        await fn(my);
      }
    };
    var ws = []; for (var w = 0; w < Math.max(1, Math.min(limit, items.length)); w++) ws.push(run());
    await Promise.all(ws);
  }

  function moveFilesInto(srcDir, dstDir, totalMap) {
    var entries = listDir(srcDir);
    ensureDir(dstDir);
    entries.forEach(function (e) {
      if (e.dir) return;
      var dst = J(dstDir, e.name);
      try { ANC().move(J(srcDir, e.name), dst); totalMap.files++; } catch (err) { /* ignore */ }
    });
  }

  async function downloadAlbumChapters(aid, album, chapters, staging, st, t0) {
    var suffix = extOf(CFG.suffix); var mime = outMimeOf(suffix);
    var nativeMode = hasNativeImg();
    var perAlbum = Math.max(1, Math.min(32, parseInt(CFG.image_threads, 10) || 12));
    var chImages = [];
    for (var ci = 0; ci < chapters.length; ci++) {
      var ch = chapters[ci];
      var photo = await chapterImages(ch.pid);
      chImages.push(photo.images);
      var chDir = J(staging, String(ci + 1));
      ensureDir(chDir);
      var jobs = photo.images.map(function (fn, i) { return { fn: fn, i: i }; });
      var failed = 0, stopCh = false;
      await poolRun(jobs, perAlbum, async function (job) {
        if (STOP) { stopCh = true; return; }
        var base = baseNameNoExt(job.fn) || pad5(job.i + 1);
        var dest = J(chDir, base + suffix);
        if (CFG.skip_exist && exists(dest) && countSizeSafe(dest) > 100) { return; }
        var ok = false;
        for (var tryN = 0; tryN < 2 && !ok; tryN++) {
          try {
            if (nativeMode) {
              /* 原生管线：Java 线程并发完成 取图→去乱序→转码→写盘，WebView 完全不接触图片字节 */
              var urls = NET.imgUrls(ch.pid, job.fn, 4);
              ensureDir(chDir);
              var res = await runNativeImgOp({ mode: 'download', urls: urls, headers: NET.imgHeaders(), pid: ch.pid, filename: job.fn, dest: dest, suffix: suffix, quality: 93, timeout: 20000 });
              if (!res || !res.ok) { noteNativeFail(urls); throw new Error((res && res.error) || '图片下载失败'); }
              noteNativeOk(res, urls);
            } else {
              var r = await NET.fetchImageBytes(ch.pid, job.fn);
              var cv = await decodeImageData(r.bytes, ch.pid, job.fn);
              var outCv = (mime === 'image/png') ? cv : flatCanvas(cv, '#ffffff');
              var blob = await canvasBlob(outCv, mime, 0.93);
              var buf = new Uint8Array(await blob.arrayBuffer());
              ensureDir(chDir);
              ANC().writeBytes(dest, NET.bytesToB64(buf));
            }
            ok = true;
            st.images++;
            if (st.images % 3 === 0 || st.images === 1) emit('dl_tick', { images: st.images, elapsed: (Date.now() - t0) / 1000 });
          } catch (e) { if (tryN === 0) await sleep(200); }
        }
        if (!ok) failed++;
      }, function () { return STOP; });
      if (STOP) throw Object.assign(new Error('已停止'), { stopped: true });
      if (failed > 0) throw new Error('有 ' + failed + ' 张图片下载失败');
    }
    return chImages;
  }
  function countSizeSafe(p) { try { var n = ANC(); return n.size ? n.size(J(p)) : 1; } catch (e) { return 0; } }

  async function dlWorker(ids) {
    var st = { ok: 0, fail: 0, skip: 0, images: 0, elapsed: 0 };
    var t0 = Date.now();
    emit('dl_start', { total: ids.length });
    loadRecords();
    var total = parseInt(CFG.album_workers, 10) || 2;
    var concurrency = Math.max(1, Math.min(6, total, ids.length));
    var nextIdx = 0;
    var runOne = async function (idx) {
      var aid = String(ids[idx] || '').replace(/^JM/i, '');
      if (!aid) { st.fail++; emit('dl_album', { idx: idx, aid: aid, title: '', status: 'fail', n: 0 }); return; }
      if (STOP) return;
      var oldRec = RECORDS[aid] || {};
      var title = oldRec.title || '';
      var favIt = FAV_RAW.find(function (x) { return String(x.aid) === aid; });
      if (favIt) title = favIt.title || title;
      // 跳过已下载
      var exDir = '';
      if (CFG.skip_exist) { exDir = albumDirOf(aid); if (!exDir && oldRec.dir && isDir(oldRec.dir)) exDir = oldRec.dir; }
      if (exDir) {
        st.skip++; emit('dl_album', { idx: idx, aid: aid, title: title || aid, status: 'skip', n: countImages(exDir) }); return;
      }
      var album = null, chapters = [], outDir = CFG.out_dir;
      var doneAlbum = false, lastErr = null;
      for (var attempt = 0; attempt < 3 && !doneAlbum && !STOP; attempt++) {
        try {
          ensureDir(outDir);
          var stagingRoot = J(outDir, '.jm_staging');
          var staging = J(stagingRoot, aid);
          if (attempt === 0) deletePath(staging);
          ensureDir(staging);
          album = await albumRaw(aid, true);
          title = album.name || title || aid;
          chapters = chaptersOf(album, aid);
          await downloadAlbumChapters(aid, album, chapters, staging, st, t0);
          // 整理目录
          var dest = resolveAlbumDir(outDir, title, aid);
          ensureDir(dest);
          var multi = chapters.length > 1;
          var moved = { files: 0 };
          if (multi) {
            for (var c = 0; c < chapters.length; c++) moveFilesInto(J(staging, String(c + 1)), J(dest, '第' + (c + 1) + '话'), moved);
          } else moveFilesInto(J(staging, '1'), dest, moved);
          deletePath(staging);
          try { if (listDir(stagingRoot).length === 0) deletePath(stagingRoot); } catch (e) { /* ignore */ }
          var imgN = countImages(dest);
          writeJson(J(dest, '.jm_album.json'), { aid: aid, title: title, chapters: chapters.length, images: imgN, ts: fmtTs() });
          addRecord(aid, title, dest, chapters.length, imgN, USER, '');
          emit('dl_record', { rec: RECORDS[aid] });
          st.ok++; st.elapsed = (Date.now() - t0) / 1000;
          emit('dl_album', { idx: idx, aid: aid, title: title, status: 'ok', n: imgN });
          doneAlbum = true;
        } catch (e) {
          lastErr = e;
          if (STOP || (e && e.stopped)) break;
          if (e && e.auth) { try { await NET.login(USER, PWD); } catch (e2) { /* ignore */ } }
          await sleep(600);
        }
      }
      if (!doneAlbum) {
        st.fail++; st.elapsed = (Date.now() - t0) / 1000;
        emit('dl_album', { idx: idx, aid: aid, title: title || aid, status: 'fail', n: 0 });
      }
    };
    var worker = async function () {
      while (!STOP) {
        var my = nextIdx++;
        if (my >= ids.length) return;
        try { await runOne(my); } catch (e) { /* runOne 内部已兜底计数 */ }
      }
    };
    var ws = []; for (var w = 0; w < concurrency; w++) ws.push(worker());
    await Promise.all(ws);
    st.elapsed = (Date.now() - t0) / 1000;
    BUSY = false; STOP = false;
    emit('dl_done', { ok: st.ok, fail: st.fail, skip: st.skip, images: st.images, elapsed: st.elapsed });
  }

  /* ============================================================ 观看 */
  function localChapterList(dir) {
    if (!dir || !isDir(dir)) return [];
    var entries = listDir(dir) || [];
    var imgs = entries.filter(function (e) { return !e.dir && EXT_IMAGE.test(e.name); }).map(function (e) { return e.name; }).sort(naturalCmp);
    var chapters = [];
    if (imgs.length) chapters.push({ name: '第1话', pid: '', images: imgs.map(function (n) { return J(dir, n); }) });
    entries.filter(function (e) { return e.dir; }).sort(function (a, b) { return naturalCmp(a.name, b.name); }).forEach(function (d) {
      var sub = listDir(J(dir, d.name)).filter(function (e) { return !e.dir && EXT_IMAGE.test(e.name); }).map(function (e) { return e.name; }).sort(naturalCmp);
      if (sub.length) chapters.push({ name: d.name, pid: '', images: sub.map(function (n) { return J(dir, d.name, n); }) });
    });
    return chapters;
  }
  function fileToDataUrl(path) {
    try {
      var n = ANC(); var b64 = n.readBytes(path); if (!b64) return '';
      var ext = (path.match(/\.[^.]+$/) || [''])[0].toLowerCase();
      var mime = ext === '.png' ? 'image/png' : ext === '.webp' ? 'image/webp' : ext === '.gif' ? 'image/gif' : 'image/jpeg';
      return 'data:' + mime + ';base64,' + b64;
    } catch (e) { return ''; }
  }

  /* ============================================================ Bridge API */
  var API = {};

  API.boot = async function () {
    loadCfg(); loadRecords(); loadLikes();
    try { NET.applyCachedRoute(); } catch (e) { /* ignore */ }
    if (String(CFG.ui_ver || '') !== '1.4' && String(CFG.ui_ver || '') !== '1.5') { CFG.ui_ver = '1.4'; saveCfg(); }
    var cached = CFG.last_user ? loadFavCache(CFG.last_user) : [];
    return {
      version: VERSION,
      config: Object.assign({}, CFG, { out_dir: CFG.out_dir }),
      accounts: CFG.accounts.map(function (a) { return { username: a.username || '', has_pwd: !!a.password }; }),
      last_user: CFG.last_user || '',
      favorites: cached,
      user_info: USER_INFO, checkin_done: CHECKIN_DONE, records: recordsList(), net: API._netSummary()
    };
  };

  API.login = async function (user, pwd, remember) {
    user = String(user || '').trim(); pwd = String(pwd || '');
    if (!user || !pwd) return { ok: false, error: '请填写账号和密码' };
    var lr;
    try { lr = await NET.login(user, pwd); } catch (e) {
      var m = errMsg(e);
      if (e && e.auth) m = '账号或密码错误';
      return { ok: false, error: '登录失败：' + m };
    }
    USER = user; PWD = pwd; USER_INFO = lr.userInfo; CHECKIN_DONE = false;
    DETAIL_CACHE = {}; PHOTO_CACHE = {}; WATCH_STATE = {}; SEARCH_ITEMS = []; PROGRESS_CACHE = null;
    loadCfg(); loadRecords(); loadLikes();
    // 记住账号
    if (remember !== false) {
      var acc = CFG.accounts.find(function (a) { return a.username === user; });
      if (!acc) { acc = { username: user, password: '' }; CFG.accounts.push(acc); }
      acc.password = maskPwd(pwd);
    } else {
      CFG.accounts = CFG.accounts.filter(function (a) { return a.username !== user; });
    }
    CFG.last_user = user; saveCfg();
    var cached = loadFavCache(user); FAV_RAW = cached;
    if (CFG.auto_checkin) { setTimeout(function () { API._doCheckin(true).catch(function () { }); }, 1500); }
    // 登录后后台自动测速一次（24 小时内测过就跳过），按延迟/可用性重排 API 与图床线路
    if (CFG.net_auto_route !== false) {
      var lastRoute = NET.state.route;
      var stale = !lastRoute || !lastRoute.ts || (Date.now() / 1000 - lastRoute.ts > 12 * 3600) || !lastRoute.image || !lastRoute.image.length;
      if (stale) setTimeout(function () { API.net_test().then(function (res) { if (res && res.ok && res.net) emit('net_route', { net: res.net }); }).catch(function () { }); }, 1200);
    }
    return { ok: true, user: user, total: cached.length, favorites: cached.slice(), user_info: USER_INFO };
  };

  API.logout = function () {
    STOP = true; BUSY = false; NET.clearAuth();
    USER = ''; PWD = ''; USER_INFO = null; CHECKIN_DONE = false; CHECKIN_BUSY = false;
    FAV_RAW = []; FAV_BUSY = false; SEARCH_ITEMS = []; DETAIL_CACHE = {}; PHOTO_CACHE = {}; WATCH_STATE = {}; PROGRESS_CACHE = null; LIKES = {};
    return { ok: true };
  };

  API.pick_account = function (username) {
    loadCfg();
    var a = CFG.accounts.find(function (x) { return x.username === username; });
    return { username: username, password: a ? unmaskPwd(a.password) : '' };
  };

  API.save_settings = function (data) {
    if (!data || typeof data !== 'object') return { ok: false };
    loadCfg();
    var allowed = ['out_dir', 'suffix', 'image_threads', 'photo_threads', 'album_workers', 'skip_exist', 'only_new', 'sort_mode', 'view_mode', 'theme', 'fav_workers', 'auto_checkin', 'tray', 'net_proxy_mode', 'net_proxy_url', 'net_doh', 'net_doh_url', 'net_timeout', 'net_auto_route', 'reader_auto', 'reader_speed', 'reader_filter', 'reader_margin_on', 'reader_margin'];
    allowed.forEach(function (k) { if (k in data) CFG[k] = data[k]; });
    if (['light', 'dark'].indexOf(CFG.theme) < 0) CFG.theme = 'light';
    if (!CFG.out_dir) CFG.out_dir = defaultConfig().out_dir;
    saveCfg(); try { ensureDir(CFG.out_dir); } catch (e) { /* ignore */ }
    return { ok: true, config: Object.assign({}, CFG), net: API._netSummary() };
  };

  API.choose_dir = function () { return { path: CFG.out_dir }; };
  API.open_path = function (kind, aid) {
    var dir = kind === 'covers' ? coversDir() : (aid ? albumDirOf(aid) : CFG.out_dir);
    if (!dir || !exists(dir)) return { ok: false, error: '目录不存在（可能还未下载）' };
    try {
      if (ANC() && ANC().openPath) ANC().openPath(J(dir));
      else if (ANC() && ANC().toast) ANC().toast('目录：' + dir);
    } catch (e) { /* ignore */ }
    return { ok: true, path: dir };
  };

  /* 删除某部漫画的本地下载（只允许删除下载目录内的子目录），并移除下载记录；收藏与观看进度不受影响 */
  API.delete_local = function (aid) {
    aid = String(aid || '').trim(); if (!aid) return { ok: false, error: '缺少相册ID' };
    loadCfg(); loadRecords();
    var dir = albumDirOf(aid);
    var rec = RECORDS[aid];
    if (!dir && rec && rec.dir && isDir(rec.dir)) dir = rec.dir;
    if (!dir || !isDir(dir)) return { ok: false, error: '没有找到本地漫画目录' };
    var norm = function (p) { return J(p).replace(/\/+$/, ''); };
    var out = norm(CFG.out_dir);
    var d = norm(dir);
    var lc = function (s) { return s.toLowerCase(); };
    if (!out || lc(d).indexOf(lc(out) + '/') !== 0) return { ok: false, error: '目录不在下载目录内，已拒绝删除' };
    var images = countImages(d);
    var okDel = false;
    try { var n = ANC(); if (n && n.delete) okDel = (n.delete(d) !== false); } catch (e) { okDel = false; }
    if (!okDel && isDir(d)) return { ok: false, error: '删除失败，请检查存储空间或权限' };
    if (RECORDS[aid]) { delete RECORDS[aid]; saveRecords(); }
    if (DETAIL_CACHE[aid]) { DETAIL_CACHE[aid].downloaded = false; DETAIL_CACHE[aid].dir = ''; }
    return { ok: true, removed: d, images: images, items: recordsList() };
  };
  API.copy_text = function (text) { try { ANC().copyText(String(text == null ? '' : text)); } catch (e) { /* ignore */ } return { ok: true }; };

  /* ---- 收藏 ---- */
  API.refresh_favorites = function () {
    if (!USER || !NET.isAuthed()) return { ok: false, error: '请先登录' };
    if (FAV_BUSY) return { ok: true, total: FAV_RAW.length, busy: true };
    FAV_BUSY = true;
    API._favRun().catch(function (e) { FAV_BUSY = false; emit('fav_fail', { error: friendly(e) }); });
    return { ok: true, total: FAV_RAW.length };
  };
  API._favRun = async function () {
    try {
      var profileTotal = Number((USER_INFO && USER_INFO.album_favorites) || 0);
      emit('fav_progress', { done: 0, pages: 0, count: 0, total: 0 });
      var page1 = await fetchFavPage(1, 4);
      var total = page1.total;
      if (total < profileTotal - 2) {
        await sleep(1200);
        try { var p1b = await fetchFavPage(1, 2); if (p1b.total > total) { page1 = p1b; total = p1b.total; } } catch (e) { /* ignore */ }
      }
      var pageSize = page1.items.length || 20;
      var pages = Math.max(1, Math.ceil(total / pageSize));
      var all = {}; var pos = {};
      page1.items.forEach(function (it, i) { var p = i + 1; if (!pos[it.aid] || p < pos[it.aid]) { pos[it.aid] = p; all[it.aid] = it; } });
      var done = 1, donePages = 1; emit('fav_progress', { done: 1, pages: pages, count: Object.keys(all).length, total: total });
      var pending = []; for (var p = 2; p <= pages; p++) pending.push(p);
      for (var pass = 0; pass < 3 && pending.length; pass++) {
        var next = [], idx = 0;
        var run = async function () {
          while (true) {
            if (idx >= pending.length) return;
            var pno = pending[idx++];
            try {
              var r = await fetchFavPage(pno, 2);
              r.items.forEach(function (it, i) {
                var p = (pno - 1) * pageSize + i + 1;
                if (!pos[it.aid] || p < pos[it.aid]) { pos[it.aid] = p; all[it.aid] = it; }
              });
              donePages++;
            } catch (e) { next.push(pno); }
            emit('fav_progress', { done: Math.min(pages, donePages), pages: pages, count: Object.keys(all).length, total: total });
          }
        };
    var favWorkers = Math.max(1, Math.min(8, parseInt(CFG.fav_workers, 10) || 6));
    var ws = []; for (var w = 0; w < Math.min(favWorkers, pending.length); w++) ws.push(run());
        await Promise.all(ws);
        pending = next; if (pending.length) await sleep(400);
      }
      var ids = Object.keys(all).sort(function (a, b) { return pos[a] - pos[b]; });
      var newItems = ids.map(function (aid) { return all[aid]; });
      newItems.forEach(function (it) { it.is_fav = true; });
      var oldCache = loadFavCache(USER);
      var newSet = {}; newItems.forEach(function (it) { newSet[it.aid] = 1; });
      var back = oldCache.filter(function (it) { return !newSet[it.aid]; });
      var front = back.filter(function (it) { return it.fav_ts; }).sort(function (a, b) { return Number(b.fav_ts || 0) - Number(a.fav_ts || 0); });
      var tail = back.filter(function (it) { return !it.fav_ts; });
      var merged = front.concat(newItems, tail);
      FAV_RAW = merged; markFavIn(SEARCH_ITEMS);
      saveFavCache(USER, merged);
      FAV_BUSY = false;
      var hint = '';
      if (profileTotal && merged.length < profileTotal - 2) hint = 'JM 收藏列表返回 ' + merged.length + ' 部，账号资料显示 ' + profileTotal + ' 部，列表可能仍在缓存中，稍后再刷新试试';
      emit('favorites', { items: merged.map(function (x) { return Object.assign({}, x, { is_fav: true }); }), info: { pages: pages, done: pages, failed: pending.length, complete: pending.length === 0 }, total: merged.length, hint: hint });
    } catch (e) { FAV_BUSY = false; emit('fav_fail', { error: friendly(e) }); }
  };

  API.set_favorite = async function (aid) {
    aid = String(aid || ''); if (!aid) return { ok: false, error: '缺少相册ID' };
    if (!NET.isAuthed()) return { ok: false, error: '请先登录' };
    try {
      var d = await NET.api('/favorite', { data: { aid: aid }, retries: 1 });
      var type = String((d && d.type) || '');
      var nowFav = type === 'add' ? true : type === 'remove' ? false : !isFav(aid);
      FAV_RAW = FAV_RAW.filter(function (x) { return String(x.aid) !== aid; });
      if (nowFav) {
        var base = SEARCH_ITEMS.find(function (x) { return String(x.aid) === aid; }) || (DETAIL_CACHE[aid] ? metaToItem(DETAIL_CACHE[aid], aid, true) : null) || { aid: aid, title: aid, author: '', category: '', tags: [], is_fav: true };
        var it = Object.assign({}, base, { aid: aid, is_fav: true, fav_ts: Date.now() / 1000 });
        FAV_RAW.unshift(it);
      }
      SEARCH_ITEMS.forEach(function (x) { if (String(x.aid) === aid) x.is_fav = nowFav; });
      if (DETAIL_CACHE[aid]) DETAIL_CACHE[aid].is_favorite = nowFav;
      saveFavCache(USER, FAV_RAW);
      return { ok: true, is_fav: nowFav, msg: (d && d.msg) || '' };
    } catch (e) { return { ok: false, error: friendly(e) }; }
  };

  /* ---- 搜索 / 发现 / 观看记录 / 排行 / 留言 ---- */
  API.search = async function (kw, page, time, cat, order) {
    kw = String(kw || '').trim(); if (!kw) return { ok: false, error: '请输入搜索词' };
    if (!NET.isAuthed()) return { ok: false, error: '请先登录' };
    page = Math.max(1, parseInt(page, 10) || 1);
    time = ['a', 't', 'w', 'm'].indexOf(time) >= 0 ? time : 'a';
    order = ['mr', 'mv', 'tf', 'mp', 'tr', 'md'].indexOf(order) >= 0 ? order : 'mr';
    try {
      var d = await NET.api('/search', { params: { main_tag: 0, search_query: kw, page: page, o: order, t: time }, retries: 3 });
      var items = mapContent(d && d.content, false);
      if ((!items.length) && d && d.redirect_aid) {
        var raw = await albumRaw(d.redirect_aid, true);
        var it = metaToItem(raw, d.redirect_aid, isFav(d.redirect_aid)); if (it) items = [it];
      }
      markFavIn(items);
      var total = Number(d && d.total) || items.length;
      var size = items.length || 20;
      var pages = Math.max(1, Math.ceil(total / size));
      SEARCH_ITEMS = items;
      return { ok: true, items: items, page: page, pages: pages, total: total, kw: kw };
    } catch (e) { return { ok: false, error: friendly(e) }; }
  };

  API.discover = async function (page, time, cat, order) {
    if (!NET.isAuthed()) return { ok: false, error: '请先登录' };
    page = Math.max(1, parseInt(page, 10) || 1);
    time = ['a', 't', 'w', 'm'].indexOf(time) >= 0 ? time : 'w';
    order = ['mv', 'tf', 'mp', 'tr', 'md', 'mr'].indexOf(order) >= 0 ? order : 'mv';
    cat = cat || '0';
    var o = order + (time === 'a' ? '' : '_' + time);
    try {
      var d = await NET.api('/categories/filter', { params: { page: page, order: '', c: cat, o: o }, retries: 3 });
      var items = mapContent(d && (d.content || d.list), false); markFavIn(items);
      var total = Number(d && d.total) || items.length;
      var size = items.length || 80; var pages = Math.max(1, Math.ceil(total / size));
      return { ok: true, items: items, page: page, pages: pages, total: total };
    } catch (e) { return { ok: false, error: friendly(e) }; }
  };

  API.watch_list = async function (page) {
    if (!NET.isAuthed()) return { ok: false, error: '请先登录' };
    page = Math.max(1, parseInt(page, 10) || 1);
    try {
      var d = await NET.api('/watch_list', { params: { page: page }, retries: 2 });
      var list = Array.isArray(d) ? d : ((d && (d.list || d.content)) || []);
      var items = mapContent(list, false); markFavIn(items);
      var total = Array.isArray(d) ? items.length : (Number(d && d.total) || items.length);
      var size = items.length || 20; var pages = Math.max(1, Math.ceil(total / size));
      return { ok: true, items: items, page: page, pages: pages, total: total };
    } catch (e) { return { ok: false, error: friendly(e) }; }
  };

  API.rankings = async function (kind, page, category) {
    if (!NET.isAuthed()) return { ok: false, error: '请先登录' };
    kind = ['day', 'week', 'month'].indexOf(kind) >= 0 ? kind : 'week';
    page = Math.max(1, parseInt(page, 10) || 1);
    var o = 'mv_' + (kind === 'day' ? 't' : kind === 'month' ? 'm' : 'w');
    try {
      var d = await NET.api('/categories/filter', { params: { page: page, order: '', c: category || '0', o: o }, retries: 3 });
      var items = mapContent(d && (d.content || d.list), false); markFavIn(items);
      var total = Number(d && d.total) || items.length;
      var size = items.length || 80; var pages = Math.max(1, Math.ceil(total / size));
      return { ok: true, items: items, page: page, pages: pages, total: total, kind: kind };
    } catch (e) { return { ok: false, error: friendly(e) }; }
  };

  API.messages = async function (page) {
    if (!NET.isAuthed()) return { ok: false, error: '请先登录' };
    page = Math.max(1, parseInt(page, 10) || 1);
    try {
      var d = await NET.api('/forum', { params: { mode: 'manhua', page: page }, retries: 2 });
      var list = (d && (d.list || d.content)) || [];
      var items = list.filter(function (it) { return it && typeof it === 'object'; }).map(function (it) {
        var content = stripHtml(it.content).replace(/\s+/g, ' ').trim();
        return { cid: String(it.CID || ''), aid: String(it.AID || ''), user: String(it.username || it.nickname || ''), time: String(it.addtime || ''), likes: it.likes || 0, album: String(it.name || ''), content: content.slice(0, 400) };
      });
      var total = Number(d && d.total) || items.length;
      return { ok: true, page: page, items: items, total: total, pages: Math.max(1, Math.ceil(total / 10)) };
    } catch (e) { return { ok: false, error: friendly(e) }; }
  };

  /* ---- 账号信息 / 打卡 / 点赞 / 评论 ---- */
  API._doCheckin = async function (auto) {
    if (!USER || !NET.isAuthed()) return { ok: false, error: '请先登录' };
    if (CHECKIN_BUSY) return { ok: false, error: '正在打卡，请稍候' };
    CHECKIN_BUSY = true;
    try {
      var uid = (USER_INFO && USER_INFO.uid) || NET.state.uid;
      var daily = await NET.api('/daily', { params: { user_id: uid }, retries: 2 });
      var did = daily && daily.daily_id;
      if (!did) throw new Error('签到信息缺少 daily_id');
      var d = await NET.api('/daily_chk', { data: { user_id: uid, daily_id: did }, retries: 1 });
      var msg = String((d && d.msg) || '');
      var already = /已[经經]?[签簽]到/.test(msg);
      var ok = already || (d && d.status === 'ok') || /Jcoin|EXP/i.test(msg);
      CHECKIN_DONE = true;
      if (ok) { try { var lr = await NET.login(USER, PWD); USER_INFO = lr.userInfo; } catch (e) { /* ignore */ } }
      CHECKIN_BUSY = false;
      var payload = { ok: ok, already: already, rewards: already ? '' : msg, msg: ok ? (already ? '今天已经打过卡了' : (msg || '打卡成功')) : ('打卡失败：' + (msg || '未知错误')), auto: !!auto, user_info: USER_INFO };
      if (!ok) return { ok: false, error: payload.msg, user_info: USER_INFO };
      if (auto) emit('checkin', payload);
      return payload;
    } catch (e) { CHECKIN_BUSY = false; return { ok: false, error: '打卡失败：' + friendly(e) }; }
  };
  API.checkin = function () { return API._doCheckin(false); };

  API.like = async function (aid) {
    aid = String(aid || ''); if (!aid) return { ok: false, error: '缺少相册ID' };
    if (!NET.isAuthed()) return { ok: false, error: '请先登录' };
    try {
      var d = await NET.api('/like', { data: { id: aid }, retries: 1 });
      var ok = true;
      if (d && typeof d === 'object' && Object.keys(d).length) {
        var status = d.status == null ? 'ok' : d.status;
        var code = d.code == null ? 200 : d.code;
        if (['ok', 'success', 1, '1'].indexOf(status) < 0 || [200, '200'].indexOf(code) < 0 || d.error) ok = false;
      }
      if (!ok) return { ok: false, error: (d && (d.msg || d.error)) || '点赞失败' };
      saveLiked(aid);
      return { ok: true, liked: true, msg: (d && d.msg) || '点赞成功' };
    } catch (e) { return { ok: false, error: friendly(e) }; }
  };

  API.comments = async function (aid, page) {
    aid = String(aid || ''); if (!aid) return { ok: false, error: '缺少相册ID' };
    if (!NET.isAuthed()) return { ok: false, error: '请先登录' };
    page = Math.max(1, parseInt(page, 10) || 1);
    try {
      var d = await NET.api('/forum', { params: { mode: 'manhua', aid: aid, page: page, lang: 'chs' }, retries: 2 });
      var raw = (d && (d.list || d.content)) || [];
      var items = raw.filter(function (it) { return it && typeof it === 'object'; }).map(convComment);
      var total = Number(d && d.total) || 0;
      var size = raw.length || 10;
      return { ok: true, items: items, total: total, page: page, pages: Math.max(1, total ? Math.ceil(total / size) : page) };
    } catch (e) { return { ok: false, error: friendly(e) }; }
  };

  /* ---- 详情 / 封面 ---- */
  API.detail = async function (aid) {
    aid = String(aid || ''); if (!aid) return { ok: false, error: '缺少相册ID' };
    if (!NET.isAuthed()) return { ok: false, error: '请先登录' };
    loadRecords();
    try {
      var raw = await albumRaw(aid, false);
      var d = albumDetailDict(raw, aid);
      return { ok: true, detail: d, progress: progressOf(aid) };
    } catch (e) { return { ok: false, error: friendly(e), progress: progressOf(aid) }; }
  };
  API.cover = async function (aid) {
    aid = String(aid || ''); if (!aid) return { ok: false, error: '缺少相册ID' };
    var url = await coverDataUrl(aid, '');
    return url ? { ok: true, data: url } : { ok: false, error: '封面加载失败' };
  };
  API.covers = function (ids) { return coverMap(Array.isArray(ids) ? ids : [], '_3x4'); };
  API.clear_covers = function () { deletePath(coversDir()); return { ok: true }; };

  /* ---- 观看 / 进度 ---- */
  API.progress_save = function (aid, ch, page, total, title) { return progressSave(aid, ch, page, total, title); };
  API.progress_get = function (aid) { return { ok: true, progress: progressOf(aid) }; };
  API.progress_list = function () {
    var b = progressAll()[USER || ''] || {}; var rows = Object.keys(b).map(function (k) { return b[k]; }).filter(function (x) { return x && typeof x === 'object'; });
    rows.sort(function (a, b2) { return Number(b2.ts || 0) - Number(a.ts || 0); });
    return { ok: true, items: rows };
  };

  API.watch_chapters = async function (aid) {
    aid = String(aid || ''); if (!aid) return { ok: false, error: '缺少相册ID' };
    loadRecords(); loadLikes();
    var dir = albumDirOf(aid);
    var local = localChapterList(dir);
    if (local.length) {
      WATCH_STATE[aid] = { local: true, dir: dir, chapters: local.map(function (c) { return { name: c.name, pages: c.images.length }; }) };
      return { ok: true, local: true, progress: progressOf(aid), chapters: local.map(function (c) { return { name: c.name, pages: c.images.length }; }) };
    }
    if (!NET.isAuthed()) return { ok: false, error: '请先登录' };
    try {
      // 5 分钟内已取过相册详情（例如刚从详情页点「观看」）就直接复用，免去一次网络往返
      var raw = await albumRaw(aid, false);
      var chs = chaptersOf(raw, aid);
      var multi = chs.length > 1;
      var chapters = chs.map(function (c, i) {
        var nm = multi ? ('第' + (i + 1) + '话') : (c.name || '第1话');
        if (multi && c.rawName && c.rawName !== raw.name) nm += ' · ' + c.rawName;
        return { pid: c.pid, name: nm, pages: multi ? 0 : (Number(raw.total_photos) || 0) };
      });
      WATCH_STATE[aid] = { local: false, pid: aid, chapters: chapters };
      return { ok: true, local: false, progress: progressOf(aid), chapters: chapters.map(function (c) { return { name: c.name, pages: c.pages }; }), title: raw.name || '', liked: !!(raw.liked || isLiked(aid)), likes: raw.likes == null ? '' : String(raw.likes) };
    } catch (e) { return { ok: false, error: friendly(e) }; }
  };

  API.watch_pages = async function (aid, ch, start, count) {
    aid = String(aid || ''); ch = Math.max(0, parseInt(ch, 10) || 0); start = Math.max(0, parseInt(start, 10) || 0); count = Math.max(1, Math.min(16, parseInt(count, 10) || 6));
    loadRecords();
    var dir = albumDirOf(aid);
    var local = localChapterList(dir);
    if (local.length) {
      if (ch >= local.length) return { ok: false, error: '章节不存在' };
      var imgsL = local[ch].images; var outL = {};
      var useUrl = hasNativeImg();
      for (var i = start; i < Math.min(imgsL.length, start + count); i++) {
        var u = useUrl ? localFileUrl(imgsL[i]) : fileToDataUrl(imgsL[i]); if (u) outL[String(i)] = u;
      }
      return { ok: true, total: imgsL.length, images: outL, local: true };
    }
    if (!NET.isAuthed()) return { ok: false, error: '请先登录' };
    try {
      var ws = WATCH_STATE[aid];
      if (!ws || !ws.chapters || !ws.chapters[ch]) {
        var cr = await API.watch_chapters(aid); if (!cr.ok) return cr;
        ws = WATCH_STATE[aid];
        if (!ws || !ws.chapters[ch]) return { ok: false, error: '章节不存在' };
      }
      var pid = ws.chapters[ch].pid;
      var photo = await chapterImages(pid);
      var total = photo.images.length;
      if (ws.chapters[ch].pages !== total) ws.chapters[ch].pages = total;
      var images = {}, errors = {}, idx = start;
      if (hasNativeImg()) {
        /* 原生管线：并发取图 → Java 端解码去乱序 → JPEG 落盘到 previews/ → 返回本地 URL 给 <img> 显示 */
        ensureDir(previewsDir());
        var nativeRun = async function () {
          while (true) {
            var my = idx++; if (my >= total || my >= start + count) return;
            var fn = photo.images[my];
            var pf = previewFile(pid, fn);
            if (exists(pf) && countSizeSafe(pf) > 800) { images[String(my)] = localImgUrl(pf); continue; }
            var okN = false, lastN = null;
            for (var t = 0; t < 2 && !okN; t++) {
              var urls = NET.imgUrls(pid, fn, 4);
              try {
                var res = await runNativeImgOp({ mode: 'preview', urls: urls, headers: NET.imgHeaders(), pid: pid, filename: fn, dest: pf, quality: 86, timeout: 20000 });
                if (res && res.ok && res.bytes > 200) { images[String(my)] = res.url; noteNativeOk(res, urls); okN = true; }
                else { noteNativeFail(urls); lastN = new Error((res && res.error) || '图片下载失败'); }
              } catch (e) { lastN = e; }
              if (!okN && t === 0) await sleep(150);
            }
            if (!okN) errors[String(my)] = errMsg(lastN);
          }
        };
        var nwork = []; for (var nw = 0; nw < Math.min(10, count); nw++) nwork.push(nativeRun());
        await Promise.all(nwork);
        return { ok: true, total: total, images: images, errors: errors, local: false };
      }
      var run = async function () {
        while (true) {
          var my = idx++; if (my >= total || my >= start + count) return;
          var fn = photo.images[my]; var ok = false, lastErr = null;
          for (var attempt = 0; attempt < 2 && !ok; attempt++) {
            try {
              var r = await NET.fetchImageBytes(pid, fn);
              var dataUrl = await bytesToDataUrlJpeg(r.bytes, pid, fn, 0.86);
              images[String(my)] = dataUrl; ok = true;
            } catch (e) { lastErr = e; await sleep(150); }
          }
          if (!ok) errors[String(my)] = errMsg(lastErr);
        }
      };
      var workers = []; for (var w = 0; w < Math.min(6, count); w++) workers.push(run());
      await Promise.all(workers);
      return { ok: true, total: total, images: images, errors: errors, local: false };
    } catch (e) { return { ok: false, error: friendly(e) }; }
  };

  /* ---- 下载 ---- */
  API.download = function (aids) {
    if (!USER || !NET.isAuthed()) return { ok: false, error: '请先登录' };
    if (BUSY) return { ok: false, error: '已有下载任务在进行' };
    aids = (Array.isArray(aids) ? aids : []).map(function (x) { return String(x || '').trim(); }).filter(Boolean);
    if (!aids.length) return { ok: false, error: '没有要下载的漫画' };
    loadCfg(); loadRecords();
    BUSY = true; STOP = false;
    API._dlRun(aids).catch(function (e) { BUSY = false; STOP = false; emit('dl_done', { ok: 0, fail: aids.length, skip: 0, images: 0, elapsed: 0, error: errMsg(e) }); });
    return { ok: true, total: aids.length };
  };
  API._dlRun = function (ids) { return dlWorker(ids); };
  API.stop_download = function () { STOP = true; return { ok: true }; };

  /* ---- 下载记录 ---- */
  API.records_list = function () { return { items: recordsList() }; };

  API.records_add = function (text, viewIds) {
    text = String(text || '').trim(); if (!text) return { ok: false, error: '请输入序号或相册ID' };
    loadRecords();
    var tokens = text.split(/[,，\s]+/).map(function (s) { return s.trim(); }).filter(Boolean);
    var byIdx = {}; (viewIds || []).forEach(function (aid, i) { byIdx[i + 1] = String(aid); });
    var known = {}; FAV_RAW.forEach(function (it) { known[String(it.aid)] = it; }); SEARCH_ITEMS.forEach(function (it) { known[String(it.aid)] = it; });
    var added = [];
    tokens.forEach(function (t) {
      var aid = null;
      var m = t.match(/^(\d+)-(\d+)$/);
      if (m) { for (var k = parseInt(m[1], 10); k <= parseInt(m[2], 10); k++) addOne(String(k)); return; }
      addOne(t);
      function addOne(tok) {
        aid = null;
        if (byIdx[tok]) aid = byIdx[tok];
        else if (known[tok]) aid = tok;
        else if (/^\d+$/.test(tok) && tok.length >= 4) aid = tok;
        if (!aid) return;
        var it = known[aid] || {}; var rec = RECORDS[aid] || {};
        var dir = rec.dir || ''; if (!dir) { var legacy = J(CFG.out_dir, aid); if (isDir(legacy)) dir = legacy; }
        addRecord(aid, it.title || rec.title || '', dir, 0, dir ? countImages(dir) : 0, USER, 'manual');
        added.push(aid);
      }
    });
    RECORDS = loadRecords();
    return { ok: true, added: added, items: recordsList() };
  };

  API.records_remove = function (ids) { loadRecords(); (ids || []).forEach(function (id) { delete RECORDS[String(id)]; }); saveRecords(); return { ok: true, items: recordsList() }; };
  API.records_clear = function () { RECORDS = {}; saveRecords(); return { ok: true, items: [] }; };

  API.records_mark = function (aids) {
    loadRecords();
    (aids || []).forEach(function (aid) {
      aid = String(aid || ''); if (!aid) return;
      var it = (FAV_RAW.find(function (x) { return String(x.aid) === aid; })) || SEARCH_ITEMS.find(function (x) { return String(x.aid) === aid; }) || DETAIL_CACHE[aid] || {};
      var dir = albumDirOf(aid);
      addRecord(aid, it.title || it.name || '', dir, 0, dir ? countImages(dir) : 0, USER, 'mark');
    });
    RECORDS = loadRecords();
    return { ok: true, items: recordsList() };
  };

  function csvCell(s) { s = String(s == null ? '' : s); return /[",\r\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s; }
  API.records_export = function () {
    loadRecords();
    var rows = recordsList(); if (!rows.length) return { ok: false, error: '没有记录可导出' };
    var json = JSON.stringify({ items: RECORDS }, null, 1);
    var lines = ['相册ID,标题,话数,图片数,下载时间,目录'];
    rows.forEach(function (r) { lines.push([csvCell(r.id), csvCell(r.title), csvCell(r.chapters), csvCell(r.images), csvCell(r.ts), csvCell(r.dir)].join(',')); });
    var csv = '\ufeff' + lines.join('\r\n');
    var res = null;
    try { res = ANC().exportRecords(json, csv); } catch (e) { res = null; }
    var path = (res && res.path) || '';
    return { ok: true, path: path, count: rows.length };
  };

  API.records_import = function () {
    return new Promise(function (resolve) {
      try {
        var input = document.createElement('input'); input.type = 'file'; input.accept = '.json,.csv,application/json,text/csv'; input.style.display = 'none';
        document.body.appendChild(input);
        input.onchange = function () {
          var f = input.files && input.files[0]; if (!f) { try { input.remove(); } catch (e) { /* ignore */ } resolve({ ok: false, cancelled: true }); return; }
          var fr = new FileReader();
          fr.onload = function () {
            try {
              var text = String(fr.result || '').replace(/^\ufeff/, ''); var added = 0;
              loadRecords();
              if (/^\s*[{[]/.test(text)) {
                var data = JSON.parse(text); var items = Array.isArray(data) ? data : (data.items || {});
                if (Array.isArray(items)) { items.forEach(function (r) { if (r && r.id != null) { addRecord(r.id, r.title, r.dir, r.chapters, r.images, USER, 'import'); added++; } }); }
                else Object.keys(items).forEach(function (k) { var r = items[k]; if (r && typeof r === 'object') { addRecord(r.id || k, r.title, r.dir, r.chapters, r.images, USER, 'import'); added++; } });
              } else {
                var lines = text.split(/\r?\n/).filter(function (l) { return l.trim(); });
                var parseCsv = function (line) {
                  var out = [], cur = '', q = false;
                  for (var i = 0; i < line.length; i++) { var ch = line[i]; if (q) { if (ch === '"') { if (line[i + 1] === '"') { cur += '"'; i++; } else q = false; } else cur += ch; } else if (ch === '"') q = true; else if (ch === ',') { out.push(cur); cur = ''; } else cur += ch; }
                  out.push(cur); return out;
                };
                var header = parseCsv(lines[0]).map(function (h) { return h.replace(/^\ufeff/, '').trim(); });
                var idxOf = function (names) { for (var i = 0; i < header.length; i++) if (names.indexOf(header[i]) >= 0) return i; return -1; };
                var iId = idxOf(['相册ID', 'id', 'ID']), iTitle = idxOf(['标题', 'title']), iCh = idxOf(['话数', 'chapters']), iImg = idxOf(['图片数', 'images']), iDir = idxOf(['目录', 'dir']);
                if (iId < 0) throw new Error('CSV 缺少 相册ID 列');
                for (var li = 1; li < lines.length; li++) {
                  var cols = parseCsv(lines[li]); var rid = (cols[iId] || '').trim(); if (!rid) continue;
                  addRecord(rid, iTitle >= 0 ? cols[iTitle] : '', iDir >= 0 ? cols[iDir] : '', iCh >= 0 ? cols[iCh] : 0, iImg >= 0 ? cols[iImg] : 0, USER, 'import'); added++;
                }
              }
              RECORDS = loadRecords();
              resolve({ ok: true, added: added, items: recordsList() });
            } catch (e) { resolve({ ok: false, error: '导入失败：' + errMsg(e) }); }
            finally { try { input.remove(); } catch (e) { /* ignore */ } }
          };
          fr.onerror = function () { resolve({ ok: false, error: '读取文件失败' }); try { input.remove(); } catch (e) { /* ignore */ } };
          fr.readAsText(f);
        };
        input.click();
      } catch (e) { resolve({ ok: false, error: errMsg(e) }); }
    });
  };

  /* ---- 网络工具 ---- */
  API._netSummary = function () {
    loadCfg();
    return {
      proxy: { mode: CFG.net_proxy_mode || 'auto', url: '', system: '', active: false },
      route: NET.state.route || null,
      settings: { net_proxy_mode: CFG.net_proxy_mode, net_proxy_url: CFG.net_proxy_url, net_timeout: CFG.net_timeout, net_doh: CFG.net_doh, net_doh_url: CFG.net_doh_url, net_auto_route: CFG.net_auto_route }
    };
  };
  API.net_test = async function (max) {
    try {
      var route = await NET.netTest({ timeout: 6000 });
      var net = API._netSummary();
      net.route = route;
      return { ok: true, net: net };
    } catch (e) { return { ok: false, error: friendly(e) }; }
  };

  /* ---- 窗口（移动端不适用，全部安全空实现） ---- */
  ['win_minimize', 'win_toggle_max', 'win_close', 'win_drag', 'win_drag_end', 'win_resize', 'win_is_max'].forEach(function (name) {
    API[name] = function () {
      var val = (name === 'win_toggle_max' || name === 'win_is_max' || name === 'win_drag_end') ? { maximized: false } : { ok: true };
      return Promise.resolve(val);
    };
  });

  global.pywebview = { api: API };
  global.__jmMobile = { version: VERSION, API: API };

  // 通知 app.js 启动
  var fire = function () { try { global.dispatchEvent(new Event('pywebviewready')); } catch (e) { /* ignore */ } };
  if (typeof setTimeout === 'function') setTimeout(fire, 30);

  if (typeof module !== 'undefined' && module.exports) module.exports = { API: API, VERSION: VERSION };
})(typeof window !== 'undefined' ? window : globalThis);
