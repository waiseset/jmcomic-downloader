import sys, time
sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\app\Project\DSH\jmcomic")
import jm_gui as core
import jm_web
b = jm_web.Bridge()
acc = b.pick_account("waiseset") or {}
print("PWD_SAVED", bool(acc.get("password")), flush=True)
r = b.login("waiseset", acc.get("password") or "", remember=True)
print("LOGIN", r.get("ok"), "favs", len(b.fav_raw), flush=True)
opt = b.option
cli = opt.new_jm_client()
pg = core.favorite_folder_fresh(cli, 1)
print("FRESH_PAGE total", pg.total, "top", [str(a) for a, _ in pg.content[:3]], flush=True)
# --- in-app favorite add/remove
cand = None
fav_ids = {str(it.get("album_id")) for it in b.fav_raw}
sp = cli.search_site("鬼灭", page=1)
for aid, meta in sp.content:
    if str(aid) not in fav_ids:
        cand = str(aid); break
print("CAND", cand, flush=True)
t0 = time.time()
res = b.set_favorite(cand)
print("SET_FAVORITE", res.get("ok"), res.get("is_fav"), "%.1fs" % (time.time() - t0), flush=True)
pg2 = core.favorite_folder_fresh(opt.new_jm_client(), 1)
print("AFTER_ADD total", pg2.total, "top", [str(a) for a, _ in pg2.content[:3]], "cand_top", str(pg2.content[0][0]) == cand, flush=True)
res2 = b.set_favorite(cand)
print("UNSET", res2.get("ok"), res2.get("is_fav"), flush=True)
pg3 = core.favorite_folder_fresh(opt.new_jm_client(), 1)
print("AFTER_REMOVE total", pg3.total, "top", [str(a) for a, _ in pg3.content[:3]], flush=True)
