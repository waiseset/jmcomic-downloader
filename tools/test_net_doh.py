# -*- coding: utf-8 -*-
"""v1.7.0 网络层：代理模式切换 / DoH(RESOLVE) 路径验证。"""
import json, os, sys, time
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
OUT = []
def p(*a):
    line = " ".join(str(x) for x in a)
    OUT.append(line)
    try:
        print(line, flush=True)
    except Exception:
        pass

def main():
    import jm_gui as core
    import jm_net as net
    cfg = core.load_config()
    base = dict(cfg)
    # 代理模式
    for mode, url, want_proxy in (("direct", "", False), ("custom", "127.0.0.1:7897", True),
                                  ("system", "", None), ("auto", "", None)):
        c = dict(base, net_proxy_mode=mode, net_proxy_url=url)
        net.configure(c)
        st = net.proxy_state()
        ok = True if want_proxy is None else (bool(st["url"]) == want_proxy)
        p("PROXY_MODE", mode, "ok=%s" % ok, st["url"])
    # DoH
    c = dict(base, net_doh=True, net_doh_url="https://doh.pub/dns-query")
    net.configure(c)
    t0 = time.time()
    w = net.warm_doh(["www.cdngwc.club", "cdn-msp.jmapiproxy3.cc"])
    p("DOH warm %.2fs" % (time.time() - t0), {k: v[:2] for k, v in w.items()})
    ent = net.resolve_entries()
    p("RESOLVE entries:", ent)
    co = net.curl_options()
    p("CURL_OPTS has RESOLVE:", any(str(k).endswith("RESOLVE") or k == 1027 for k in co), "keys=", list(co.keys()))
    post = net.postman_config()
    p("POSTMAN type:", post["type"], "has curl_opts:", "curl_options" in post["meta_data"], "proxy:", bool(post["meta_data"].get("proxies")))
    cred = json.load(open(os.path.join(ROOT, "selftest_cred.json"), encoding="utf-8"))
    t0 = time.time()
    opt = core.build_option(cred["username"], cred["password"], os.path.join(ROOT, "tmp_net_doh"))
    opt.login_with_option_auth(force=True)
    cli = net.shared_sync_client(opt)
    pg = cli.favorite_folder(page=1)
    p("DOH login+fav %.2fs total=%s" % (time.time() - t0, pg.total))
    # 观看（DoH 开启下的异步客户端）
    import jm_web
    b = jm_web.Bridge()
    lr = b.login(cred["username"], cred["password"], True)
    p("BRIDGE login", lr.get("ok"))
    t0 = time.time()
    ch = b.watch_chapters("1493118")
    p("WATCH chapters %.2fs ok=%s" % (time.time() - t0, ch.get("ok")))
    t0 = time.time()
    wp = b.watch_pages("1493118", 0, 0, 6)
    p("WATCH pages %.2fs ok=%s got=%d errs=%s" % (time.time() - t0, wp.get("ok"), len(wp.get("images") or {}),
                                                   list((wp.get("errors") or {}).values())[:1]))
    # 恢复原配置
    net.configure(base)
    open(os.path.join(ROOT, "tools", "test_net_doh.log"), "w", encoding="utf-8").write("\n".join(OUT))

try:
    main()
except Exception:
    import traceback
    p("ERROR", traceback.format_exc())
    open(os.path.join(ROOT, "tools", "test_net_doh.log"), "w", encoding="utf-8").write("\n".join(OUT))
