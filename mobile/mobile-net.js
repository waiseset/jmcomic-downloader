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

  var state = {
    user: '', pwd: '', avs: '', uid: '', jwt: '', cookies: {},
    apiIdx: 0, imgIdx: 0, imgFail: {}, lastError: '', settings: null, tokenParam: '2.1.17'
  };

  function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  function na() { return global.AndroidNative || null; }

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

  /* ---------------- HTTP（经本地壳代理） ---------------- */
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

  /* jmcomic 移动端 API 调用：自动带 token/tokenparam/AVS，失败换域名重试 */
  async function api(path, opt) {
    opt = opt || {};
    var tries = Math.max(1, opt.retries == null ? 2 : opt.retries);
    var last = null;
    for (var i = 0; i < tries; i++) {
      var dom = API_DOMAINS[state.apiIdx % API_DOMAINS.length];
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
        return d;
      } catch (err) {
        last = err;
        if (err.auth || err.biz) throw err;
        state.apiIdx = (state.apiIdx + 1) % API_DOMAINS.length;
        if (i < tries - 1) await sleep(250);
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

  /* ---------------- 图片 ---------------- */
  async function fetchImageBytes(pid, filename) {
    var last = null;
    for (var attempt = 0; attempt < 3; attempt++) {
      var dom = IMG_DOMAINS[state.imgIdx % IMG_DOMAINS.length];
      var url = 'https://' + dom + '/media/photos/' + encodeURIComponent(String(pid)) + '/' + encodeURIComponent(String(filename));
      try {
        var r = await http({
          url: url, method: 'GET', timeout: 20000,
          headers: { 'User-Agent': UA_API, 'Referer': 'https://comic18j-toto.com/', 'Accept': 'image/avif,image/webp,image/apng,image/*,*/*;q=0.8' }
        });
        if (r.status !== 200 || !r.b64 || r.b64.length < 200) throw new Error('图片响应异常 (' + r.status + ')');
        var bytes = b64ToBytes(r.b64);
        if (bytes.length < 200) throw new Error('图片数据为空');
        state.imgFail[dom] = 0;
        return { bytes: bytes, domain: dom, url: url };
      } catch (e) {
        last = e; state.imgFail[dom] = (state.imgFail[dom] || 0) + 1; state.imgIdx++;
        await sleep(120);
      }
    }
    throw last || new Error('图片下载失败');
  }

  /* 图片分割数（与 jmcomic JmImageTool.get_num 对齐；方括号内为章节ID） */
  function scrambleNum(photoId, filename) {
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
    VERSION: '2.0.0',
    UA_API: UA_API, API_DOMAINS: API_DOMAINS, IMG_DOMAINS: IMG_DOMAINS,
    state: state, sleep: sleep,
    b64ToBytes: b64ToBytes, bytesToB64: bytesToB64, utf8Decode: utf8Decode, utf8Encode: utf8Encode,
    md5Hex: md5Hex, aesDecrypt: aesDecrypt, http: http, api: api,
    login: login, clearAuth: clearAuth, isAuthed: isAuthed, authUser: authUser,
    mapUserInfo: mapUserInfo, fetchImageBytes: fetchImageBytes, scrambleNum: scrambleNum,
    setCsrf: function (o) { Object.assign(state, o || {}); }
  };
})(typeof window !== 'undefined' ? window : globalThis);
