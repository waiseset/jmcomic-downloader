# -*- coding: utf-8 -*-
"""v1.3 联网验证：封面宫格（缩略图加载）+ 详情侧栏（真实详情 + 封面）。"""
import os, sys, json, time, threading, traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import jm_gui as g

LOG = []


def log(m):
    LOG.append(str(m))
    print(m, flush=True)


def grab(app, name):
    p = os.path.join(g.app_dir(), f"v13_{name}.png")
    for _ in range(4):
        app.update_idletasks(); app.update(); time.sleep(0.12)
    ok = g.capture_window(int(app.winfo_id()), p)
    log(f"shot {name} ok={ok}")
    return p


app = g.App()
log(f"version={g.APP_VERSION}")
app.update()
app.user = json.load(open("selftest_cred.json", encoding="utf-8"))["username"]
pwd = json.load(open("selftest_cred.json", encoding="utf-8"))["password"]
ok = {}

def boot():
    try:
        opt = g.build_option(app.user, pwd, os.path.join(g.app_dir(), "downloads"))
        opt.login_with_option_auth(force=True)
        cli = opt.new_jm_client()
        page = cli.favorite_folder(page=1)
        items = []
        for aid, meta in page.content:
            items.append({"album_id": str(aid), "title": meta.get("name", ""),
                          "author": "、".join(meta.get("author") or []),
                          "category": (meta.get("category") or {}).get("title", ""),
                          "tags": "、".join(meta.get("tags") or [])})
        app.option, app.client, app.password = opt, cli, pwd
        app.account_label.configure(text=f"账号：{app.user}")
        app._show_main()
        app._on_favorites(items)
        app.grid_var.set(True)
        app._toggle_view(True)
        app.update()
        log(f"grid items={len(items)} cols={app._grid_cols} cells={len(app._cells)}")
        app.after(200, wait_thumbs)
    except Exception:
        log("BOOT_FAIL\n" + traceback.format_exc(limit=4))
        app.destroy()

def wait_thumbs(tries=0):
    loaded = len(app._thumb_cache)
    pending = len(app._thumb_pending)
    if tries % 4 == 0:
        log(f"thumbs loaded={loaded} pending={pending}")
    if (loaded >= min(4, len(app.view_items))) or tries > 60:
        grab(app, "grid")
        ok["thumbs"] = loaded
        app.after(300, open_detail)
        return
    app.after(500, lambda: wait_thumbs(tries + 1))

def open_detail():
    app.side_var.set(True)
    app._toggle_sidebar(True)
    app.update(); app.update_idletasks()
    grab(app, "grid_side")
    app._show_detail(app.view_items[0][1]["album_id"])
    app.after(500, wait_detail, 0)

def wait_detail(n):
    txt = app.detail_text.get("1.0", "end")
    if ("页数" in txt and "状态" in txt) or n > 40:
        grab(app, "detail")
        log("detail_text_head=" + txt.strip().replace("\n", " | ")[:200])
        log(f"cover_exists={os.path.exists(g.cover_path(app.detail_aid))} "
            f"cover_img={app._detail_cover_img is not None}")
        ok["detail"] = "页数" in txt
        finish()
        return
    app.after(500, wait_detail, n + 1)

def finish():
    app.destroy()


app.after(800, boot)
app.mainloop()

result = all([ok.get("thumbs"), ok.get("detail")])
log("RESULT " + ("OK" if result else "FAIL") + f" {ok}")
open(os.path.join(g.app_dir(), "tools", "test_v13.log"), "w", encoding="utf-8").write("\n".join(LOG))
sys.exit(0 if result else 1)
