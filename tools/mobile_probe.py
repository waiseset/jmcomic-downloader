# -*- coding: utf-8 -*-
"""Dump raw JM API response shapes (decrypted) for the mobile JS port."""
import os, sys, json, time, io
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import jm_gui as core
import jm_net as net

OUT = os.path.join(ROOT, "tools", "_samples")
os.makedirs(OUT, exist_ok=True)
cred = json.load(open(os.path.join(ROOT, "selftest_cred.json"), encoding="utf-8"))
opt = core.build_option(cred["username"], cred["password"], os.path.join(ROOT, "tools", "_dl_tmp"))
opt.login_with_option_auth(force=True)
cli = net.shared_sync_client(opt)


def save(name, obj, depth=2):
    path = os.path.join(OUT, name + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    # summarize
    def shape(x, d=0):
        if d >= depth:
            if isinstance(x, dict):
                return "{dict:%d}" % len(x)
            if isinstance(x, list):
                return "{list:%d}" % len(x)
            s = str(x)
            return type(x).__name__ + ":" + (s[:40] + ("…" if len(s) > 40 else ""))
        if isinstance(x, dict):
            return {k: shape(v, d + 1) for k, v in list(x.items())[:40]}
        if isinstance(x, list):
            return [shape(x[0], d + 1)] + (["…x%d" % len(x)] if len(x) > 1 else []) if x else []
        s = str(x)
        return type(x).__name__ + ":" + (s[:40] + ("…" if len(s) > 40 else ""))
    print("=====", name, "=====")
    print(json.dumps(shape(obj), ensure_ascii=False)[:2600])


def api(path, get=True, **kw):
    r = cli.req_api(path, get=get, **kw)
    return r


save("login_setting", json.loads(json.dumps(cli.get("/setting").json())) if False else api("/setting").res_data)
save("favorite_p1", api("/favorite", params={"page": 1, "folder_id": "0", "o": "mr"}).res_data)
save("album", api("/album", params={"id": "1493118"}).res_data, 3)
save("chapter", api("/chapter", params={"id": "1493118"}).res_data, 2)
save("search", api("/search", params={"main_tag": 0, "search_query": "鬼灭", "page": 1, "o": "mr", "t": "a"}).res_data, 2)
save("categories_filter", api("/categories/filter", params={"page": 1, "order": "", "c": "0", "o": "mv_w"}).res_data)
save("week", api("/week", params={"page": 1, "category": "0"}).res_data)
save("watch_list", api("/watch_list", params={"page": 1}).res_data)
save("forum_album", api("/forum", params={"mode": "manhua", "aid": "1493118", "page": 1, "lang": "chs"}).res_data, 3)
save("forum_all", api("/forum", params={"mode": "manhua", "page": 1}).res_data, 2)
save("daily", api("/daily", params={"user_id": cli._user_id}).res_data)
save("user_profile", api("/useredit/" + cli._user_id).res_data)
print("DONE")
