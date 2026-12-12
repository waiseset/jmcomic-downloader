# -*- coding: utf-8 -*-
"""v1.3.1 回归验证：真实点「详情」「封面」按钮 / 点封面格，都必须有反应。

背景：v1.3.0 的 Checkbutton command 直接绑在 _toggle_sidebar/_toggle_view 上，
而 Tk 会在回调前先翻转变量，导致函数把变量又翻回去 —— 按钮点了没反应。
本脚本用 widget.invoke() 与 event_generate("<Button-1>") 模拟真人点击。
"""
import os, sys, json, time, traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import jm_gui as g

LOG = []
ok = {}


def log(m):
    LOG.append(str(m))
    print(m, flush=True)


def grab(app, name):
    p = os.path.join(g.app_dir(), f"v13b_{name}.png")
    for _ in range(4):
        app.update_idletasks(); app.update(); time.sleep(0.12)
    shot = g.capture_window(int(app.winfo_id()), p)
    log(f"shot {name} ok={shot}")
    return p


cred = json.load(open("selftest_cred.json", encoding="utf-8"))
app = g.App()
app.update()
log(f"version={g.APP_VERSION}")


def boot():
    try:
        opt = g.build_option(cred["username"], cred["password"],
                             os.path.join(g.app_dir(), "downloads"))
        opt.login_with_option_auth(force=True)
        cli = opt.new_jm_client()
        page, cli = g.fetch_favorites_page(opt, cli, 1, log=log)
        items = []
        for aid, meta in page.content:
            items.append({"album_id": str(aid), "title": meta.get("name", ""),
                          "author": "、".join(meta.get("author") or []),
                          "category": (meta.get("category") or {}).get("title", ""),
                          "tags": "、".join(meta.get("tags") or [])})
        app.option, app.client, app.password = opt, cli, cred["password"]
        app.user = cred["username"]
        app.account_label.configure(text=f"账号：{app.user}")
        app._show_main()
        app._on_favorites(items)
        app.update()
        log(f"items={len(items)} view={len(app.view_items)}")
        app.after(300, step_side_on)
    except Exception:
        log("BOOT_FAIL\n" + traceback.format_exc(limit=4))
        app.destroy()


def step_side_on():
    """点「详情」：侧栏必须真的出现，并加载当前/首部的真实详情。"""
    app.side_chk.invoke()                 # 真人点击
    app.update_idletasks(); app.update()
    mapped = bool(app.sidebar.winfo_ismapped())
    ok["side_on"] = app.side_var.get() and mapped
    log(f"side_on: chk={app.side_var.get()} mapped={mapped} aid={app.detail_aid}")
    app.after(300, wait_detail, 0)


def wait_detail(n):
    txt = app.detail_text.get("1.0", "end")
    if ("页数" in txt and "状态" in txt) or n > 40:
        aid = app.detail_aid
        ok["detail_text"] = "页数" in txt
        ok["cover"] = os.path.exists(g.cover_path(aid)) if aid else False
        log(f"detail: aid={aid} text_ok={'页数' in txt} cover={ok['cover']} img={app._detail_cover_img is not None}")
        grab(app, "detail")
        app.after(200, step_grid_on)
        return
    app.after(400, wait_detail, n + 1)


def step_grid_on():
    """点「封面」：切到宫格，并等缩略图出来。"""
    app.grid_chk.invoke()
    app.update_idletasks(); app.update()
    ok["grid_on"] = app.grid_var.get() and bool(app.grid_frame.winfo_ismapped())
    log(f"grid_on: chk={app.grid_var.get()} mapped={bool(app.grid_frame.winfo_ismapped())} "
        f"cols={app._grid_cols} cells={len(app._cells)}")
    app.after(300, wait_thumbs, 0)


def wait_thumbs(n):
    if len(app._thumb_cache) >= min(4, len(app.view_items)) or n > 60:
        grab(app, "grid")
        log(f"thumbs={len(app._thumb_cache)}")
        app.after(200, step_cell_click)
        return
    app.after(400, wait_thumbs, n + 1)


def step_cell_click():
    """点封面/名称：必须切到那一部。"""
    prev = app.detail_aid
    target = None
    for cell in app._cells:
        if cell.get("aid") and cell["aid"] != prev:
            target = cell
            break
    if not target:
        ok["cell_click"] = False
        log("cell_click: no candidate cell")
        return step_side_off()
    target["name"].event_generate("<Button-1>", x=5, y=5)
    app.update_idletasks(); app.update()
    ok["cell_click"] = (app.detail_aid == target["aid"])
    log(f"cell_click: want={target['aid']} got={app.detail_aid} title={app.detail_title.cget('text')[:24]}")
    app.after(300, step_side_off)


def step_side_off():
    app.side_chk.invoke()
    app.update()
    ok["side_off"] = (not app.side_var.get()) and (not app.sidebar.winfo_ismapped())
    log(f"side_off: chk={app.side_var.get()} mapped={bool(app.sidebar.winfo_ismapped())}")
    app.grid_chk.invoke()
    app.update()
    ok["grid_off"] = (not app.grid_var.get()) and (not app.grid_frame.winfo_ismapped()) \
        and bool(app.list_frame.winfo_ismapped())
    log(f"grid_off: chk={app.grid_var.get()} grid_mapped={bool(app.grid_frame.winfo_ismapped())} "
        f"list_mapped={bool(app.list_frame.winfo_ismapped())}")
    finish()


def finish():
    app.destroy()


app.after(800, boot)
app.mainloop()

keys = ["side_on", "detail_text", "cover", "grid_on", "cell_click", "side_off", "grid_off"]
result = all(bool(ok.get(k)) for k in keys)
log("RESULT " + ("OK" if result else "FAIL") + f" { {k: ok.get(k) for k in keys} }")
open(os.path.join(g.app_dir(), "tools", "test_v13b.log"), "w", encoding="utf-8").write("\n".join(LOG))
sys.exit(0 if result else 1)
