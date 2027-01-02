# -*- coding: utf-8 -*-
"""网络加速层（v1.7.0）。

思路参考 JMComic-qt / Breeze 的分流与网络设置，在 jmcomic 之上补上四块能力：

1. 会话复用：用 ``curl_cffi_session``（持久 curl_cffi Session 连接池）替代默认的
   ``curl_cffi``（每次请求新建连接 + TLS 握手），同步客户端按线程复用；
   异步客户端（观看 / 下载）注入统一的 AsyncSession（代理、超时、RESOLVE）。
2. 代理：可选「自动（跟随系统）」「系统代理」「直连」「自定义」。
   Windows 上通过 ``urllib.request.getproxies()`` 读取注册表里的系统代理
   （Clash / v2rayN 等开启系统代理后即可被自动使用）。
3. DoH：可选通过 DoH（JSON API）解析域名并用 curl ``RESOLVE`` 固定 IP，
   绕开本机 DNS 污染；解析结果带 TTL 缓存，解析失败自动回退系统 DNS。
4. 线路测速：并发探测全部 API 域名与图床域名，按延迟 / 下载速度排序优选，
   结果写入 ``net_route.json`` 并排在 jmcomic 的全局域名列表前面；
   图床优先使用速度最快的若干节点轮询分发（观看 / 下载共用）。
"""
import json
import os
import threading
import time
import urllib.request

_DEFAULTS = {
    "net_proxy_mode": "auto",     # auto | system | direct | custom
    "net_proxy_url": "",          # custom: http://127.0.0.1:7897 / socks5://127.0.0.1:7897
    "net_doh": False,             # 使用 DoH 解析结果 + curl RESOLVE
    "net_doh_url": "https://doh.pub/dns-query",
    "net_timeout": 12,            # 单请求超时（秒）
    "net_auto_route": True,       # 登录后 / 手动测速优选线路
}

_CFG = dict(_DEFAULTS)
_configured = False
_configuring = False
_lock = threading.RLock()
_doh_cache = {}       # host -> (ts, [ip...])
_route = None         # {"ts":float,"api":[{...}],"image":[{...}]}
_route_file = None
_route_loaded = False
_bg_started = False
_bg_lock = threading.Lock()

# 测速用的固定小图（60KB 左右，任意图床都有）
PROBE_IMAGE_PATH = "/media/albums/1493118_3x4.jpg"


# ------------------------------------------------------------------ 配置
def configure(cfg, route_file=None):
    global _configured, _configuring, _route_file
    _configuring = True
    try:
        for k, dv in _DEFAULTS.items():
            v = (cfg or {}).get(k, dv)
            if k == "net_timeout":
                try:
                    v = max(4, min(60, int(v)))
                except Exception:
                    v = dv
            elif k in ("net_doh", "net_auto_route"):
                v = bool(v)
            elif k == "net_proxy_mode":
                v = str(v or "auto").strip().lower()
                if v not in ("auto", "system", "direct", "custom"):
                    v = "auto"
            elif k == "net_doh_url":
                v = str(v or dv).strip() or dv
            elif k == "net_proxy_url":
                v = str(v or "").strip()
            with _lock:
                _CFG[k] = v
        if route_file:
            _route_file = route_file
    finally:
        _configured = True
        _configuring = False


def ensure_configured():
    if _configured or _configuring:
        return
    try:
        import jm_gui as core
        core.load_config()
    except Exception:
        pass
    if not _configured:
        configure({})


def settings():
    ensure_configured()
    with _lock:
        return dict(_CFG)


# ------------------------------------------------------------------ 代理
def normalize_proxy(url):
    url = str(url or "").strip()
    if not url:
        return ""
    if "://" not in url:
        url = "http://" + url
    return url


def system_proxy_url():
    """读取系统代理（Windows 注册表 Internet Settings / 环境变量）。"""
    try:
        p = urllib.request.getproxies()
    except Exception:
        p = {}
    if not p:
        return ""
    addr = p.get("http") or p.get("https") or p.get("socks") or ""
    addr = str(addr).strip()
    if not addr:
        return ""
    # Windows 系统代理禁用时的特殊写法
    if addr.lower() in ("none", "direct"):
        return ""
    if "://" not in addr:
        addr = ("socks5h://" if p.get("socks") and not (p.get("http") or p.get("https")) else "http://") + addr
    return addr


def proxy_url():
    ensure_configured()
    with _lock:
        mode = _CFG.get("net_proxy_mode", "auto")
        custom = _CFG.get("net_proxy_url", "")
    if mode == "direct":
        return ""
    if mode == "custom":
        return normalize_proxy(custom)
    # auto / system
    return system_proxy_url()


def proxies():
    u = proxy_url()
    if not u:
        return None
    return {"http": u, "https": u}


def proxy_state():
    u = proxy_url()
    sysu = system_proxy_url()
    with _lock:
        mode = _CFG.get("net_proxy_mode", "auto")
    return {"mode": mode, "url": u, "system": sysu, "active": bool(u)}


# ------------------------------------------------------------------ DoH
def _doh_enabled():
    ensure_configured()
    with _lock:
        return bool(_CFG.get("net_doh"))


def doh_resolve(host, force=False, timeout=5):
    """DoH 解析 A 记录（带 10 分钟缓存）；未开启或失败返回 []。"""
    if not host or not _doh_enabled():
        return []
    now = time.time()
    with _lock:
        ent = _doh_cache.get(host)
        if ent and not force and now - ent[0] < 600:
            return list(ent[1])
        url = _CFG.get("net_doh_url") or _DEFAULTS["net_doh_url"]
    ips = []
    try:
        from curl_cffi import requests as cr
        kw = {"impersonate": "chrome", "timeout": timeout}
        pr = proxies()
        if pr:
            kw["proxies"] = pr
        s = cr.Session(**kw)
        try:
            r = s.get(url, params={"name": host, "type": "A"},
                      headers={"accept": "application/dns-json"}, timeout=timeout)
            j = r.json()
            for a in (j.get("Answer") or []):
                try:
                    if int(a.get("type", 0)) == 1:
                        ip = str(a.get("data") or "").strip()
                        if ip and ip not in ips:
                            ips.append(ip)
                except Exception:
                    continue
        finally:
            s.close()
    except Exception:
        ips = []
    with _lock:
        _doh_cache[host] = (now, ips)
    return ips


def warm_doh(hosts):
    """并发预解析一批域名，供后续 curl RESOLVE 使用。"""
    if not _doh_enabled():
        return {}
    hosts = [h for h in dict.fromkeys([str(x).strip() for x in hosts if x]) if h]
    if not hosts:
        return {}
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=min(8, len(hosts))) as ex:
        list(ex.map(lambda h: doh_resolve(h), hosts))
    out = {}
    for h in hosts:
        ips = doh_resolve(h)
        if ips:
            out[h] = ips
    return out


def resolve_entries():
    """从缓存构造 curl --resolve 列表（host:443:ip1,ip2）。"""
    entries = []
    with _lock:
        items = list(_doh_cache.items())
    now = time.time()
    for host, (ts, ips) in items:
        if now - ts > 900 or not ips:
            continue
        entries.append("%s:443:%s" % (host, ",".join(ips[:2])))
    return entries


def curl_options():
    """构造 curl_options（连接超时 / TCP keepalive / RESOLVE）。"""
    ensure_configured()
    opts = {}
    try:
        from curl_cffi import CurlOpt
        timeout = int(_CFG.get("net_timeout", 12))
        opts[CurlOpt.CONNECTTIMEOUT] = max(3, min(8, timeout))
        opts[CurlOpt.TCP_KEEPALIVE] = 1
        ent = resolve_entries()
        if ent:
            opts[CurlOpt.RESOLVE] = ent
    except Exception:
        opts = {}
    return opts


def postman_config():
    """给 jmcomic option 用的 postman 配置：持久会话 + 代理 + curl_options。"""
    ensure_configured()
    with _lock:
        timeout = int(_CFG.get("net_timeout", 12))
    meta = {"impersonate": "chrome", "timeout": timeout}
    pr = proxies()
    if pr:
        meta["proxies"] = pr
    co = curl_options()
    if co:
        meta["curl_options"] = co
    return {"type": "curl_cffi_session", "meta_data": meta}


# ------------------------------------------------------------------ 共享同步客户端
_tls = threading.local()


def _tls_clients():
    store = getattr(_tls, "clients", None)
    if store is None:
        store = {}
        _tls.clients = store
    return store


def shared_sync_client(option):
    """按线程复用同一个 JmApiClient（连接池 / TLS 会话复用），并同步最新 cookies。"""
    if option is None:
        return None
    store = _tls_clients()
    key = id(option)
    cli = store.get(key)
    if cli is None:
        cli = option.new_jm_client()
        store[key] = cli
        return cli
    try:
        cookies = option.resolve_auth_cookies()
        if cookies:
            cli.postman.meta_data["cookies"] = cookies
    except Exception:
        pass
    return cli


def reset_clients():
    """重新登录 / 退出登录后清掉本线程缓存的客户端。"""
    try:
        _tls.clients = {}
    except Exception:
        pass


# ------------------------------------------------------------------ 异步客户端
def async_session_kwargs(max_clients=16):
    ensure_configured()
    with _lock:
        timeout = int(_CFG.get("net_timeout", 12))
    kw = {
        "timeout": timeout,
        "impersonate": "chrome",
        "max_clients": max(1, int(max_clients or 16)),
        "discard_cookies": True,
    }
    pr = proxies()
    if pr:
        kw["proxies"] = pr
    co = curl_options()
    if co:
        kw["curl_options"] = co
    return kw


async def prepare_async_client(client, max_clients=None):
    """在事件循环里为 jmcomic 的异步客户端注入带代理 / RESOLVE 的 AsyncSession。"""
    from curl_cffi.requests import AsyncSession
    if client is None:
        return None
    if max_clients is None:
        max_clients = getattr(client, "_max_clients_hint", 16) or 16
    if getattr(client, "_session", None) is None:
        client._session = AsyncSession(**async_session_kwargs(max_clients))
    return client


# ------------------------------------------------------------------ 线路测速
def _api_domains():
    try:
        from jmcomic import JmModuleConfig
        return list(JmModuleConfig.DOMAIN_API_LIST or [])
    except Exception:
        return []


def _image_domains():
    try:
        from jmcomic import JmModuleConfig
        return list(JmModuleConfig.DOMAIN_IMAGE_LIST or [])
    except Exception:
        return []


def _route_path():
    if _route_file:
        return _route_file
    try:
        import jm_gui as core
        return os.path.join(core.app_dir(), "net_route.json")
    except Exception:
        return ""


def _load_route():
    global _route, _route_loaded
    if _route_loaded:
        return _route
    _route_loaded = True
    p = _route_path()
    try:
        if p and os.path.isfile(p):
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                _route = d
    except Exception:
        _route = None
    return _route


def save_route(route):
    global _route, _route_loaded
    _route = route
    _route_loaded = True
    p = _route_path()
    if not p:
        return
    try:
        with open(p, "w", encoding="utf-8") as f:
            json.dump(route, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def route_fresh(ttl=1800):
    r = _load_route()
    try:
        return bool(r and time.time() - float(r.get("ts") or 0) < ttl)
    except Exception:
        return False


def _sort_api(results):
    ok = [x for x in results if x.get("ok")]
    bad = [x for x in results if not x.get("ok")]
    ok.sort(key=lambda x: (int(x.get("ms") or 99999), int(x.get("code") or 0)))
    return ok + bad


def _sort_image(results):
    ok = [x for x in results if x.get("ok")]
    bad = [x for x in results if not x.get("ok")]
    ok.sort(key=lambda x: -float(x.get("kbps") or 0))
    return ok + bad


def _probe_api(dom, timeout):
    from curl_cffi import requests as cr
    t0 = time.time()
    s = None
    try:
        kw = {"impersonate": "chrome", "timeout": timeout}
        pr = proxies()
        if pr:
            kw["proxies"] = pr
        s = cr.Session(**kw)
        t2 = time.time()
        r = s.get("https://%s/latest/?page=0" % dom, timeout=timeout)
        ms = (time.time() - t2) * 1000
        code = int(getattr(r, "status_code", 0) or 0)
        body_ok = code == 200 and len(getattr(r, "content", b"") or b"") > 0
        return {"domain": dom, "ok": body_ok, "ms": int(round(ms)), "total_ms": int((time.time() - t0) * 1000),
                "code": code}
    except Exception as e:
        return {"domain": dom, "ok": False, "ms": int((time.time() - t0) * 1000),
                "code": 0, "err": type(e).__name__}
    finally:
        if s is not None:
            try:
                s.close()
            except Exception:
                pass


def _probe_image(dom, timeout):
    from curl_cffi import requests as cr
    t0 = time.time()
    s = None
    try:
        kw = {"impersonate": "chrome", "timeout": timeout}
        pr = proxies()
        if pr:
            kw["proxies"] = pr
        s = cr.Session(**kw)
        t2 = time.time()
        r = s.get("https://%s%s" % (dom, PROBE_IMAGE_PATH), timeout=timeout)
        dt = max(0.001, time.time() - t2)
        code = int(getattr(r, "status_code", 0) or 0)
        n = len(getattr(r, "content", b"") or b"")
        ok = code == 200 and n > 1000
        return {"domain": dom, "ok": ok, "ms": int(round(dt * 1000)),
                "kbps": round(n / 1024.0 / dt, 1), "kb": round(n / 1024.0, 1), "code": code}
    except Exception as e:
        return {"domain": dom, "ok": False, "ms": int((time.time() - t0) * 1000),
                "kbps": 0, "kb": 0, "code": 0, "err": type(e).__name__}
    finally:
        if s is not None:
            try:
                s.close()
            except Exception:
                pass


def run_speedtest(api_domains=None, image_domains=None, timeout=None, apply=True):
    """并发测速全部 API / 图床域名，返回排序后的结果，并可选应用优选结果。"""
    ensure_configured()
    from concurrent.futures import ThreadPoolExecutor
    if timeout is None:
        timeout = min(8, int(_CFG.get("net_timeout", 12)))
    apis = list(api_domains or _api_domains())
    imgs = list(image_domains or _image_domains())
    # 去掉可能的 URL 前缀
    apis = [d.replace("https://", "").replace("http://", "").strip("/") for d in apis if d]
    imgs = [d.replace("https://", "").replace("http://", "").strip("/") for d in imgs if d]
    apis = list(dict.fromkeys(apis))
    imgs = list(dict.fromkeys(imgs))
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=min(12, max(1, len(apis) + len(imgs)))) as ex:
        fa = [ex.submit(_probe_api, d, timeout) for d in apis]
        fi = [ex.submit(_probe_image, d, timeout) for d in imgs]
        api_res = [f.result() for f in fa]
        img_res = [f.result() for f in fi]
    api_sorted = _sort_api(api_res)
    img_sorted = _sort_image(img_res)
    route = {
        "ts": time.time(),
        "cost_ms": int((time.time() - t0) * 1000),
        "proxy": proxy_state(),
        "api": api_sorted,
        "image": img_sorted,
    }
    if apply:
        apply_route(route, save=True)
    return route


def apply_route(route, save=False):
    """把测速结果套用到 jmcomic 的全局域名列表，并记录最优域名。"""
    if not route:
        return
    global _route, _route_loaded
    _route = route
    _route_loaded = True
    if save:
        save_route(route)
    try:
        from jmcomic import JmModuleConfig
        api_ok = [x["domain"] for x in route.get("api") or [] if x.get("ok")]
        if api_ok:
            cur = list(JmModuleConfig.DOMAIN_API_LIST or [])
            merged = api_ok + [d for d in cur if d not in api_ok]
            JmModuleConfig.DOMAIN_API_LIST = merged
            JmModuleConfig.DOMAIN_API_UPDATED_LIST = merged
        img_ok = [x["domain"] for x in route.get("image") or [] if x.get("ok")]
        if img_ok:
            cur = list(JmModuleConfig.DOMAIN_IMAGE_LIST or [])
            rest = [d for d in cur if d not in img_ok]
            JmModuleConfig.DOMAIN_IMAGE_LIST = img_ok + rest
    except Exception:
        pass


def apply_cached_route(force=False):
    """加载缓存的测速结果并套用（没有缓存时什么也不做）。"""
    r = _load_route()
    if not r:
        return None
    ts = float(r.get("ts") or 0)
    if not force and time.time() - ts > 6 * 3600:
        return None
    apply_route(r, save=False)
    return r


def fast_api_domains():
    r = _load_route()
    if not r:
        return []
    out = [x["domain"] for x in r.get("api") or [] if x.get("ok")]
    try:
        import jmcomic
        for d in jmcomic.JmModuleConfig.DOMAIN_API_LIST or []:
            if d not in out:
                out.append(d)
    except Exception:
        pass
    return out


def fast_image_domains():
    r = _load_route()
    if not r:
        return []
    return [x["domain"] for x in r.get("image") or [] if x.get("ok")]


def last_route():
    return _load_route()


def _warm_hosts():
    hosts = list(_api_domains()) + list(_image_domains())
    extra = []
    try:
        from jmcomic import JmModuleConfig
        for u in (getattr(JmModuleConfig, "API_URL_DOMAIN_SERVER_LIST", None) or []):
            try:
                from urllib.parse import urlsplit
                h = urlsplit(str(u)).hostname
                if h:
                    extra.append(h)
            except Exception:
                pass
    except Exception:
        pass
    return hosts + extra


def background_setup(log=None, force=False, on_route=None):
    """登录后后台执行：测速优选 + DoH 预热。不阻塞任何界面操作。"""
    global _bg_started
    ensure_configured()
    if _bg_started and not force:
        return False
    with _bg_lock:
        if _bg_started and not force:
            return False
        _bg_started = True

    def run():
        global _bg_started
        try:
            try:
                apply_cached_route()
            except Exception:
                pass
            auto_route = bool(_CFG.get("net_auto_route", True))
            if auto_route and (force or not route_fresh()):
                r = run_speedtest(apply=True)
                if log:
                    ok_api = [x for x in r["api"] if x.get("ok")]
                    ok_img = [x for x in r["image"] if x.get("ok")]
                    log("线路测速完成：API %d/%d 可用（最快 %s %dms），图床 %d/%d 可用（最快 %s %.0fKB/s）" % (
                        len(ok_api), len(r["api"]),
                        ok_api[0]["domain"] if ok_api else "-", ok_api[0]["ms"] if ok_api else 0,
                        len(ok_img), len(r["image"]),
                        ok_img[0]["domain"] if ok_img else "-", ok_img[0]["kbps"] if ok_img else 0))
            if _doh_enabled():
                warm_doh(_warm_hosts())
                if log:
                    log("DoH 预解析完成（%d 条域名）" % len(resolve_entries()))
            if on_route:
                try:
                    on_route(_load_route())
                except Exception:
                    pass
        except Exception as e:
            if log:
                try:
                    log("网络优选失败：%s: %s" % (type(e).__name__, str(e)[:80]))
                except Exception:
                    pass
        finally:
            _bg_started = False

    threading.Thread(target=run, daemon=True, name="jm-net-bg").start()
    return True


def reset_background():
    global _bg_started
    _bg_started = False
