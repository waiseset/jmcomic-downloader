# -*- coding: utf-8 -*-
"""联网：用完整性采集把 468+ 部收藏取全，核对条数与最新条目。"""
import io, json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import jm_gui as g

LOG = []


def log(m):
    LOG.append(str(m))
    print(m, flush=True)


cred = json.load(io.open(os.path.join(g.app_dir(), "selftest_cred.json"), encoding="utf-8"))
opt = g.build_option(cred["username"], cred["password"], os.path.join(g.app_dir(), "dist", "downloads"))
opt.login_with_option_auth(force=True)
cli = opt.new_jm_client()
lock = __import__("threading").Lock()
clients = [cli] + [opt.new_jm_client() for _ in range(3)]


def fetch(pno, slot):
    c = clients[slot % len(clients)]
    pg, _ = g.fetch_favorites_page(opt, c, pno, log=log, relogin_lock=lock)
    return pg


t0 = time.time()
page1 = fetch(1, 0)
pairs, info = g.gather_favorites(fetch, page1, page1.total, page1.page_count,
                                 workers=4, log=log)
ids = [a for a, _ in pairs]
log(f"info={info}")
log(f"got={len(ids)} elapsed={time.time() - t0:.1f}s")
log("first5=" + repr(ids[:5]))
log("last5=" + repr(ids[-5:]))
log("unique=" + str(len(set(ids))))
ok = info["complete"] and len(set(ids)) == len(ids) and len(ids) >= page1.total
log("RESULT " + ("OK" if ok else "FAIL"))
io.open(os.path.join(g.app_dir(), "tools", "test_fav_live.log"), "w", encoding="utf-8").write("\n".join(LOG))
sys.exit(0 if ok else 1)
