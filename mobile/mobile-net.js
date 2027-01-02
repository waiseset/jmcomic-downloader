/* jmcomic mobile — 网络与协议层（JS 实现，Android/桌面壳只负责代发 HTTP 与 AES 解密） */
(function (global) {
  'use strict';

  var UA_API = 'Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36';
  var API_DOMAINS = ['www.cdnbtd.net', 'www.cdnutc.cc', 'www.cdngwc.net', 'www.cdngwc.club'];
  var IMG_DOMAINS = [
    'cdn-msp3.jmapiproxy1.cc', 'cdn-msp.jmapinodeudzn.net', 'cdn-msp2.jmapinodeudzn.net',
    'cdn-msp3.jmapinodeudzn.net', 'cdn-msp.jmapiproxy2.cc', 'cdn-msp2.jmapiproxy3.cc',
    'cdn-msp3.jmapiproxy3.cc', 'cdn-msp2.jmapiproxy1.cc', 'cdn-msp.jmdanjonproxy.xyz',
    'cdn-msp2.jmdanjonproxy.vip', 'cdn-msp3.jmdanjonproxy.vip', 'cdn-msp12.jmdanjonproxy.xyz'
  ];
  var SCRAMBLE_220980 = 220980;
  var SCRAMBLE_268850 = 268850;
  var SCRAMBLE_421926 = 421926;
  var ROUTE_KEY = 'jm_route_v2';

  var state = {
    user: '', pwd: '', avs: '', uid: '', jwt: '', cookies: {},
    apiIdx: 0, imgIdx: 0, imgFail: {}, lastError: '', settings: null, tokenParam: '2.1.17',
    /* 线路质量：冷却到期时间 / 连续失败次数 / 最近延迟 / 图床排序 / 最近一次测速结果 */
    apiCool: {}, apiStreak: {}, apiLat: {}, imgCool: {}, imgStreak: {}, imgLat: {},
    apiRR: 0, imgRR: 0, imgRank: null, route: null
  };

  function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  function na() { return global.AndroidNative || null; }

  /* ---------------- 原生能力探测（Edge 预览 / 旧壳里一律返回 false，自动走纯 JS 回退） ---------------- */
  function hasNativeImg() {
    try {
      var n = na();
      if (!n) return false;
      if (typeof global.__nativeImgHook === 'function') return true;
      return typeof n.hasImageOps === 'function' && n.hasImageOps() && typeof n.imageOp === 'function';
    } catch (e) { return false; }
  }

  /* ---------------- base64 / utf8 ---------------- */
  function b64ToBytes(b64) {
    b64 = String(b64 || '');
    if (typeof atob === 'function') {
      var bin = atob(b64);
      var out = new Uint8Array(bin.length);
      for (var i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
      return out;
    }
    if (typeof Buffer !== 'undefined') return new Uint8Array(Buffer.from(b64, 'base64'));
    throw new Error('no base64 decoder');
  }
  function bytesToB64(bytes) {
    if (typeof Buffer !== 'undefined') return Buffer.from(bytes).toString('base64');
    var s = '';
    for (var i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    return btoa(s);
  }
  function utf8Decode(bytes) {
    if (typeof TextDecoder !== 'undefined') return new TextDecoder('utf-8').decode(bytes);
    if (typeof Buffer !== 'undefined') return Buffer.from(bytes).toString('utf8');
    return decodeURIComponent(escape(String.fromCharCode.apply(null, bytes)));
  }
  function utf8Encode(str) {
    if (typeof TextEncoder !== 'undefined') return new TextEncoder().encode(str);
    if (typeof Buffer !== 'undefined') return new Uint8Array(Buffer.from(String(str), 'utf8'));
    var s = unescape(encodeURIComponent(String(str)));
    var out = new Uint8Array(s.length);
    for (var i = 0; i < s.length; i++) out[i] = s.charCodeAt(i);
    return out;
  }
  function md5Hex(str) {
    var n = na();
    if (n && n.md5) return n.md5(String(str));
    if (typeof require === 'function') return require('crypto').createHash('md5').update(String(str)).digest('hex');
    throw new Error('md5 不可用');
  }
  function aesDecrypt(b64, ts) {
    var n = na();
    if (!n || !n.aesDecrypt) throw new Error('aesDecrypt 不可用');
    return n.aesDecrypt(b64, String(ts));
  }

  /* ---------------- HTTP（经本地壳代理 / 长连接池） ---------------- */
  async function http(req) {
    var t0 = Date.now(), resp;
    try {
      if (global.__mobileProxy) resp = await global.__mobileProxy(req);
      else {
        var r = await fetch('/__proxy', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(req) });
        resp = await r.json();
      }
    } catch (e) {
      var err = new Error('网络请求失败：' + (e && e.message ? e.message : e));
      err.net = true; throw err;
    }
    if (!resp || resp.error) {
      var e2 = new Error((resp && resp.error) || '网络请求失败');
      e2.net = true; throw e2;
    }
    resp.ms = Date.now() - t0;
    return resp;
  }

  function cookieHeader() {
    var parts = [];
    if (state.avs) parts.push('AVS=' + state.avs);
    Object.keys(state.cookies || {}).forEach(function (k) {
      if (k === 'AVS') return;
      if (state.cookies[k] != null && state.cookies[k] !== '') parts.push(k + '=' + state.cookies[k]);
    });
    return parts.join('; ');
  }

  /* ---------------- 线路选择：测速排序 + 故障冷却 ---------------- */
  function pickApiDomain(exclude) {
    exclude = exclude || [];
    var now = Date.now(), n = API_DOMAINS.length;
    var start = state.apiRR % n;
    // 第一轮跳过冷却中的域名；都在冷却则按原顺序兜底
    for (var pass = 0; pass < 2; pass++) {
      for (var i = 0; i < n; i++) {
        var d = API_DOMAINS[(start + i) % n];
        if (exclude.indexOf(d) >= 0) continue;
        if (pass === 0 && (state.apiCool[d] || 0) > now) continue;
        return d;
      }
    }
    return API_DOMAINS[start];
  }

  function noteApiSuccess(dom, ms) {
    state.apiStreak[dom] = 0; state.apiCool[dom] = 0;
    if (ms > 0) state.apiLat[dom] = Math.round(ms);
    var idx = API_DOMAINS.indexOf(dom);
    if (idx >= 0) state.apiIdx = idx;
  }
  function noteApiFail(dom) {
    var now = Date.now();
    var prev = state.apiStreak[dom] || 0;
    var streak = prev ? prev + 1 : 1;
    state.apiStreak[dom] = streak;
    state.apiCool[dom] = now + Math.min(120000, 3000 * Math.pow(2, streak - 1));
    // 连续失败 2 次的域名挪到末尾，后续请求优先尝试其它域名
    if (streak >= 2) {
      var i = API_DOMAINS.indexOf(dom);
      if (i >= 0) { API_DOMAINS.splice(i, 1); API_DOMAINS.push(dom); }
    }
  }

  function rankedImgDomains() {
    var out = [];
    (state.imgRank || []).forEach(function (d) { if (IMG_DOMAINS.indexOf(d) >= 0 && out.indexOf(d) < 0) out.push(d); });
    IMG_DOMAINS.forEach(function (d) { if (out.indexOf(d) < 0) out.push(d); });
    return out;
  }
  function pickImgDomain(exclude) {
    exclude = exclude || [];
    var now = Date.now();
    var ranked = rankedImgDomains();
    var healthy = ranked.filter(function (d) { return exclude.indexOf(d) < 0 && (state.imgCool[d] || 0) <= now && (state.imgStreak[d] || 0) < 3; });
    if (!healthy.length) healthy = ranked.filter(function (d) { return exclude.indexOf(d) < 0 && (state.imgCool[d] || 0) <= now; });
    if (!healthy.length) healthy = ranked.filter(function (d) { return exclude.indexOf(d) < 0; });
    if (!healthy.length) return ranked[0];
    // 前 3 个可用域名轮询分摊并发连接（单域名高并发时容易触发 CDN 限速）
    var top = healthy.slice(0, Math.min(3, healthy.length));
    return top[(state.imgRR++) % top.length];
  }
  function noteImgSuccess(dom) {
    if (!dom) return;
    state.imgFail[dom] = 0; state.imgStreak[dom] = 0; state.imgCool[dom] = 0;
  }
  function noteImgFail(dom) {
    if (!dom) return;
    var streak = (state.imgStreak[dom] || 0) + 1;
    state.imgStreak[dom] = streak;
    state.imgFail[dom] = (state.imgFail[dom] || 0) + 1;
    state.imgCool[dom] = Date.now() + Math.min(120000, 6000 * Math.pow(2, streak - 1));
    if (streak >= 2) {
      var arr = rankedImgDomains().filter(function (x) { return x !== dom; });
      arr.push(dom);
      state.imgRank = arr;
    }
  }
  function hostOf(url) {
    try { var m = /^https?:\/\/([^\/]+)/.exec(String(url || '')); return m ? m[1] : ''; } catch (e) { return ''; }
  }
  function imgHeaders() {
    return { 'User-Agent': UA_API, 'Referer': 'https://comic18j-toto.com/', 'Accept': 'image/avif,image/webp,image/apng,image/*,*/*;q=0.8' };
  }
  function photoUrl(dom, pid, filename) {
    return 'https://' + dom + '/media/photos/' + encodeURIComponent(String(pid)) + '/' + encodeURIComponent(String(filename));
  }
  function coverUrl(dom, aid, size) {
    return 'https://' + dom + '/media/albums/' + encodeURIComponent(String(aid)) + String(size || '') + '.jpg';
  }
  /* 返回按优选顺序排列的候选地址（原生管线按顺序故障切换用） */
  function imgUrls(pid, filename, limit) {
    var out = [], n = limit || 5;
    for (var i = 0; i < IMG_DOMAINS.length && out.length < n; i++) {
      var d = pickImgDomain(out.map(hostOf));
      if (!d) break;
      var u = photoUrl(d, pid, filename);
      if (out.indexOf(u) < 0) out.push(u);
    }
    return out;
  }
  function coverUrls(aid, size, limit) {
    var out = [], n = limit || 4;
    for (var i = 0; i < IMG_DOMAINS.length && out.length < n; i++) {
      var d = pickImgDomain(out.map(hostOf));
      if (!d) break;
      var u = coverUrl(d, aid, size);
      if (out.indexOf(u) < 0) out.push(u);
    }
    return out;
  }

  async function probe(dom, path, timeout) {
    var t0 = Date.now();
    try {
      var r = await http({ url: 'https://' + dom + path, method: 'GET', timeout: timeout || 6000, headers: { 'User-Agent': UA_API, 'Accept': '*/*' } });
      var ms = Date.now() - t0;
      if (r.status && r.status < 400 && r.b64 && r.b64.length > 16) {
        var bytes = Math.floor(r.b64.length * 3 / 4);
        return { domain: dom, ok: true, ms: ms, bytes: bytes, kbps: Math.round((bytes / 1024) / Math.max(0.05, ms / 1000)) };
      }
      return { domain: dom, ok: false, ms: ms, error: 'HTTP ' + r.status };
    } catch (e) { return { domain: dom, ok: false, ms: Date.now() - t0, error: String((e && e.message) || e) }; }
  }

  function reorderByRoute(route) {
    if (!route) return;
    function apply(list, rows) {
      if (!rows || !rows.length) return;
      var ok = rows.filter(function (r) { return r && r.ok; }).sort(function (a, b) { return a.ms - b.ms; });
      var bad = rows.filter(function (r) { return r && !r.ok; });
      var ordered = [];
      ok.concat(bad).forEach(function (r) { if (r.domain && list.indexOf(r.domain) >= 0 && ordered.indexOf(r.domain) < 0) ordered.push(r.domain); });
      list.slice().forEach(function (d) { if (ordered.indexOf(d) < 0) ordered.push(d); });
      list.length = 0; ordered.forEach(function (d) { list.push(d); });
    }
    apply(API_DOMAINS, route.api);
    apply(IMG_DOMAINS, route.image);
    (route.api || []).forEach(function (r) { if (r && r.ok) state.apiLat[r.domain] = r.ms; });
    (route.image || []).forEach(function (r) { if (r && r.ok) state.imgLat[r.domain] = r.ms; });
    state.imgRank = IMG_DOMAINS.slice();
  }

  function saveRoute(route) {
    state.route = route;
    try { if (global.localStorage) global.localStorage.setItem(ROUTE_KEY, JSON.stringify(route)); } catch (e) { /* ignore */ }
  }
  function applyCachedRoute() {
    var route = null;
    try { route = JSON.parse(global.localStorage.getItem(ROUTE_KEY) || 'null'); } catch (e) { route = null; }
    if (!route || !route.ts) return false;
    // 24 小时内的测速结果才套用顺序（过期后仍可展示上次结果，但重新走默认顺序）
    if (Date.now() - route.ts * 1000 > 24 * 3600 * 1000) { state.route = route; return false; }
    reorderByRoute(route);
    state.route = route;
    return true;
  }
  function resetRouting() {
    state.apiCool = {}; state.apiStreak = {}; state.imgCool = {}; state.imgStreak = {}; state.imgFail = {};
    state.imgRank = null; state.apiRR = 0; state.imgRR = 0;
  }

  /* 测速：并行探测 4 个 API 域名 + 12 个图床域名，按延迟/可用性重排线路并持久化 */
  async function netTest(opt) {
    opt = opt || {};
    var timeout = opt.timeout || 6000;
    var aid = opt.imgAid || '1493118';
    var t0 = Date.now();
    var jobs = [];
    API_DOMAINS.slice().forEach(function (d) {
      jobs.push(probe(d, '/setting', timeout).then(function (r) { r.kind = 'api'; return r; }));
    });
    IMG_DOMAINS.slice().forEach(function (d) {
      jobs.push(probe(d, '/media/albums/' + encodeURIComponent(String(aid)) + '_3x4.jpg', timeout).then(function (r) { r.kind = 'image'; return r; }));
    });
    var all = await Promise.all(jobs);
    var api = all.filter(function (r) { return r.kind === 'api'; });
    var img = all.filter(function (r) { return r.kind === 'image'; });
    function speed(a, b) { if (a.ok !== b.ok) return a.ok ? -1 : 1; return a.ms - b.ms; }
    api.sort(speed); img.sort(speed);
    var now = Date.now();
    api.forEach(function (r) {
      if (r.ok) { state.apiLat[r.domain] = r.ms; state.apiStreak[r.domain] = 0; state.apiCool[r.domain] = 0; }
      else { state.apiCool[r.domain] = now + 20000; }
    });
    img.forEach(function (r) {
      if (r.ok) { state.imgLat[r.domain] = r.ms; state.imgStreak[r.domain] = 0; state.imgCool[r.domain] = 0; state.imgFail[r.domain] = 0; }
      else { state.imgCool[r.domain] = now + 20000; state.imgStreak[r.domain] = 1; }
    });
    // 注意：前端 renderNetState 以秒为单位显示时间（new Date(ts * 1000)），这里与桌面版 route.ts 保持一致
    var route = { ts: Math.floor(now / 1000), cost_ms: Date.now() - t0, api: api, image: img };
    reorderByRoute(route);
    saveRoute(route);
    return route;
  }

  /* ---------------- API ---------------- */
  /* jmcomic 移动端 API 调用：自动带 token/tokenparam/AVS，失败按测速排序 + 冷却换域重试 */
  async function api(path, opt) {
    opt = opt || {};
    var tries = Math.max(1, opt.retries == null ? 2 : opt.retries);
    var last = null;
    var tried = [];
    for (var i = 0; i < tries; i++) {
      var dom = pickApiDomain(tried);
      tried.push(dom);
      var ts = Math.floor(Date.now() / 1000);
      var headers = {
        'User-Agent': UA_API, 'Accept': 'application/json, text/plain, */*', 'Accept-Language': 'zh-CN,zh;q=0.9',
        'token': md5Hex(String(ts) + '185Hcomic3PAPP7R'), 'tokenparam': String(ts) + ',' + state.tokenParam
      };
      var ck = cookieHeader();
      if (ck) headers['Cookie'] = ck;
      if (state.jwt) headers['Authorization'] = 'Bearer ' + state.jwt;
      var url = 'https://' + dom + path;
      if (opt.params) {
        var qs = new URLSearchParams(opt.params).toString();
        if (qs) url += '?' + qs;
      }
      var body = null;
      if (opt.data) {
        headers['Content-Type'] = 'application/x-www-form-urlencoded';
        body = new URLSearchParams(opt.data).toString();
      }
      try {
        var r = await http({ url: url, method: opt.data ? 'POST' : 'GET', headers: headers, body: body, timeout: opt.timeout || 15000, redirect: opt.redirect !== false });
        var text = utf8Decode(b64ToBytes(r.b64 || ''));
        if (r.status === 401) { var ea = new Error('登录状态已失效，请重新登录'); ea.auth = true; throw ea; }
        if (!r.status || r.status >= 500) { var en = new Error('服务器暂时不可用 (HTTP ' + r.status + ')'); en.net = true; throw en; }
        var j;
        try { j = JSON.parse(text); } catch (e) { var ep = new Error('响应异常 (HTTP ' + r.status + ')'); ep.net = true; throw ep; }
        if (j.code === 401) { var e4 = new Error(j.errorMsg || '请先登录'); e4.auth = true; throw e4; }
        if (j.code !== 200) { var eb = new Error(j.errorMsg || ('请求失败(' + j.code + ')')); eb.biz = true; throw eb; }
        var d = j.data;
        if (typeof d === 'string') {
          var parsed = null;
          try { parsed = JSON.parse(d); } catch (e) { parsed = null; }
          if (parsed === null) parsed = JSON.parse(aesDecrypt(d, String(ts)));
          d = parsed;
        }
        noteApiSuccess(dom, r.ms);
        return d;
      } catch (err) {
        last = err;
        if (err.auth || err.biz) throw err;
        noteApiFail(dom);
        if (i < tries - 1) await sleep(200);
      }
    }
    throw last || new Error('网络错误');
  }

  function mapUserInfo(d) {
    d = d || {};
    var out = {
      uid: String(d.uid == null ? '' : d.uid),
      username: String(d.username || ''),
      level: d.level == null ? '' : d.level,
      level_name: String(d.level_name || ('LV ' + (d.level == null ? '' : d.level))),
      exp: Number(d.exp) || 0,
      nextLevelExp: Number(d.nextLevelExp) || 0,
      expPercent: Number(d.expPercent) || 0,
      coin: Number(d.coin) || 0,
      album_favorites: Number(d.album_favorites) || 0,
      album_favorites_max: Number(d.album_favorites_max) || 0
    };
    ['charge', 'message'].forEach(function (k) { if (d[k] != null) out[k] = d[k]; });
    return out;
  }

  async function login(u, p) {
    var d = await api('/login', { data: { username: u, password: p }, timeout: 20000, retries: 3 });
    if (!d || !d.s) throw new Error('登录失败：响应未返回有效凭证');
    state.user = u; state.pwd = p; state.avs = String(d.s);
    state.uid = String(d.uid == null ? '' : d.uid);
    if (d.jwttoken) state.jwt = String(d.jwttoken);
    state.userInfo = mapUserInfo(d);
    return { userInfo: state.userInfo, raw: d };
  }
  function clearAuth() {
    state.user = ''; state.pwd = ''; state.avs = ''; state.uid = ''; state.jwt = '';
    state.userInfo = null;
  }
  function isAuthed() { return !!state.avs; }
  function authUser() { return state.user; }

  /* ---------------- 图片（纯 JS 回退路径：WebView 内解码 + 去乱序） ---------------- */
  async function fetchImageBytes(pid, filename) {
    var last = null, tried = [];
    for (var attempt = 0; attempt < 4; attempt++) {
      var dom = pickImgDomain(tried);
      tried.push(dom);
      var url = photoUrl(dom, pid, filename);
      try {
        var r = await http({ url: url, method: 'GET', timeout: 20000, headers: imgHeaders() });
        if (r.status !== 200 || !r.b64 || r.b64.length < 200) throw new Error('图片响应异常 (' + r.status + ')');
        var bytes = b64ToBytes(r.b64);
        if (bytes.length < 200) throw new Error('图片数据为空');
        noteImgSuccess(dom);
        return { bytes: bytes, domain: dom, url: url };
      } catch (e) {
        last = e; noteImgFail(dom);
        await sleep(120);
      }
    }
    throw last || new Error('图片下载失败');
  }

  /* 图片分割数（与 jmcomic JmImageTool.get_num 对齐；方括号内为章节ID） */
  function scrambleNum(photoId, filename) {
    var n = na();
    if (n && typeof n.scrambleNum === 'function') {
      try { return n.scrambleNum(String(photoId), String(filename || '')); } catch (e) { /* fall through */ }
    }
    var pid = Number(photoId);
    if (!isFinite(pid) || pid < SCRAMBLE_220980) return 0;
    if (pid < SCRAMBLE_268850) return 10;
    var x = pid < SCRAMBLE_421926 ? 10 : 8;
    /* jmcomic 的 get_num 用不含扩展名的文件名（img_file_name）；/chapter 返回的 images 带 .webp/.jpg 后缀，需先去掉 */
    var base = String(filename || '').replace(/^.*[\\/]/, '').replace(/\.[^.]*$/, '');
    var hex = md5Hex(String(pid) + base);
    var num = hex.charCodeAt(hex.length - 1) % x;
    return num * 2 + 2;
  }

  global.JMNet = {
    VERSION: '2.1.0',
    UA_API: UA_API, API_DOMAINS: API_DOMAINS, IMG_DOMAINS: IMG_DOMAINS,
    state: state, sleep: sleep,
    hasNativeImg: hasNativeImg,
    b64ToBytes: b64ToBytes, bytesToB64: bytesToB64, utf8Decode: utf8Decode, utf8Encode: utf8Encode,
    md5Hex: md5Hex, aesDecrypt: aesDecrypt, http: http, api: api,
    login: login, clearAuth: clearAuth, isAuthed: isAuthed, authUser: authUser,
    mapUserInfo: mapUserInfo, fetchImageBytes: fetchImageBytes, scrambleNum: scrambleNum,
    pickApiDomain: pickApiDomain, pickImgDomain: pickImgDomain, noteImgSuccess: noteImgSuccess, noteImgFail: noteImgFail,
    imgHeaders: imgHeaders, imgUrls: imgUrls, coverUrls: coverUrls, hostOf: hostOf,
    netTest: netTest, applyCachedRoute: applyCachedRoute, resetRouting: resetRouting,
    setCsrf: function (o) { Object.assign(state, o || {}); }
  };
})(typeof window !== 'undefined' ? window : globalThis);
