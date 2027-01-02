# -*- coding: utf-8 -*-
"""v1.7.0 网络加速层自检：代理/测速/共享会话/观看批次/下载引擎。"""
import io
import json
import os
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

OUT = []
def p(*a):
    s = " ".join(str(x) for x in a)
    OUT.append(s)
    try:
        print(s, flush=True)
    except Exception:
        pass

def main():
    cred = json.load(open(os.path.join(ROOT, "selftest_cred.json"), encoding="utf-8"))
    user, pwd = cred["username"], cred["password"]
    import jm_gui as core
    import jm_net as net
    cfg = core.load_config()
    net.configure(cfg, route_file=os.path.join(ROOT, "net_route.json"))
    p("PROXY", net.proxy_state())
    p("POSTMAN", json.dumps(net.postman_config(), default=str)[:300])

    t0 = time.time()
    r = net.run_speedtest(timeout=6, apply=True)
    p("SPEEDTEST %.1fs api=%d ok=%d img=%d ok=%d" % (
        time.time() - t0, len(r["api"]), sum(1 for x in r["api"] if x["ok"]),
        len(r["image"]), sum(1 for x in r["image"] if x["ok"])))
    for x in r["api"]:
        p("  api", x.get("domain"), x.get("ok"), x.get("ms"), x.get("code"))
    for x in r["image"]:
        p("  img", x.get("domain"), x.get("ok"), x.get("ms"), x.get("kbps"), x.get("kb"))

    # 同步共享会话
    t0 = time.time()
    opt = core.build_option(user, pwd, os.path.join(ROOT, "tmp_net_out"))
    resp = opt.login_with_option_auth(force=True)
    p("LOGIN %.2fs" % (time.time() - t0))
    cli = net.shared_sync_client(opt)
    for i in range(3):
        t0 = time.time()
        pg = cli.favorite_folder(page=1)
        p("FAV page1 #%d %.2fs total=%s" % (i + 1, time.time() - t0, pg.total))

    # 观看（headless Bridge）
    import jm_web
    b = jm_web.Bridge()
    t0 = time.time()
    lr = b.login(user, pwd, True)
    p("BRIDGE login ok=%s %.2fs" % (lr.get("ok"), time.time() - t0))
    t0 = time.time()
    ch = b.watch_chapters("1493118")
    p("WATCH chapters ok=%s %.2fs err=%s" % (ch.get("ok"), time.time() - t0, ch.get("error")))
    for start, cnt in ((0, 8), (8, 8), (16, 8)):
        t0 = time.time()
        wp = b.watch_pages("1493118", 0, start, cnt)
        n = len(wp.get("images") or {})
        p("WATCH pages %d+%d ok=%s %.2fs got=%d errs=%s" % (
            start, cnt, wp.get("ok"), time.time() - t0, n, list((wp.get("errors") or {}).values())[:2]))

    # 下载引擎
    import jm_gui
    out = os.path.join(ROOT, "tmp_net_dl")
    shutil.rmtree(out, ignore_errors=True)
    q = __import__("queue").Queue()
    stop = __import__("threading").Event()
    t0 = time.time()
    done = []
    def worker():
        jm_gui.run_download_batch(user, pwd, out, ["1493059"], cfg, q, stop)
    import threading
    th = threading.Thread(target=worker, daemon=True)
    th.start()
    while th.is_alive() or not q.empty():
        try:
            item = q.get(timeout=0.5)
        except Exception:
            continue
        if item and item[0] == "dl_done":
            done.append(item[1])
            break
        if item and item[0] in ("log",):
            p("  eng:", str(item[1])[:140])
    th.join(3)
    p("DOWNLOAD done=%s %.2fs" % (done, time.time() - t0))
    out_files = []
    for base, dirs, files in os.walk(out):
        for f in files:
            if f.lower().endswith(".png"):
                out_files.append(os.path.join(base, f))
    p("DOWNLOAD png=%d" % len(out_files))

    open(os.path.join(ROOT, "tools", "test_net_v17.log"), "w", encoding="utf-8").write("\n".join(OUT))

try:
    main()
except Exception as e:
    import traceback
    p("ERROR", traceback.format_exc())
    open(os.path.join(ROOT, "tools", "test_net_v17.log"), "w", encoding="utf-8").write("\n".join(OUT))

