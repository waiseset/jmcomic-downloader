import sys, time
sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"D:\app\Project\DSH\jmcomic")
import jm_web
b = jm_web.Bridge(); acc = b.pick_account("waiseset") or {}
r = b.login("waiseset", acc.get("password") or "", remember=True)
print("LOGIN", r.get("ok"), "profile_favs", (b.user_info or {}).get("album_favorites"), flush=True)
t = time.time(); b._fav_worker()
print("REFRESH1 %.1fs n=%d top=%s" % (time.time()-t, len(b.fav_raw), [it.get("album_id") for it in b.fav_raw[:3]]), flush=True)
cand = "1502290"
res = b.set_favorite(cand)
print("ADD", res.get("ok"), res.get("is_fav"), "head", [it.get("album_id") for it in b.fav_raw[:3]], flush=True)
t = time.time(); b._fav_worker()
top3 = [it.get("album_id") for it in b.fav_raw[:3]]
print("REFRESH2 %.1fs n=%d top=%s cand_at_head=%s" % (time.time()-t, len(b.fav_raw), top3, top3[0] == cand), flush=True)
res = b.set_favorite(cand)
print("REMOVE", res.get("ok"), res.get("is_fav"), "n", len(b.fav_raw), flush=True)
t = time.time(); b._fav_worker()
print("REFRESH3 %.1fs n=%d top=%s cand_present=%s" % (time.time()-t, len(b.fav_raw), [it.get("album_id") for it in b.fav_raw[:3]], any(it.get("album_id") == cand for it in b.fav_raw)), flush=True)
