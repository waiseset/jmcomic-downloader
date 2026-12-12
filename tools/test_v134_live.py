# -*- coding: utf-8 -*-
"""联网回归 v1.3.4：真实收藏 + 排序切换 + 封面/列表来回切，不能出现重复条目异常。"""
import io, json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import jm_gui as g

LOG = []
ok = {}
crash = os.path.join(g.app_dir(), "crash.log")
if os.path.exists(crash):
    os.remove(crash)


def log(m):
    LOG.append(str(m))
    print(m, flush=True)


cred = json.load(io.open(os.path.join(g.app_dir(), "selftest_cred.json"), encoding="utf-8"))
app = g.App()
app.update()
app.user = cred["username"]
app.password = cred["password"]
app.account_label.configure(text="账号：" + cred["username"])
app.option = g.build_option(cred["username"], cred["password"],
                            os.path.join(g.app_dir(), "dist", "downloads"))
app.option.login_with_option_auth(force=True)
app.client = app.option.new_jm_client()


def main():
    try:
        app._show_main()
        page1, app.client = g.fetch_favorites_page(app.option, app.client, 1)
        items = []
        for aid, meta in page1.content:
            items.append({"album_id": str(aid), "title": meta.get("name") or "",
                          "author": meta.get("author") or "",
                          "category": (meta.get("category") or {}).get("title") or ""})
        app._on_favorites(items)
        app.update()
        rows = [app.tree.item(i, "values")[1] for i in app.tree.get_children()]
        ok["order_matches_api"] = rows == [it["album_id"] for it in items]
        log(f"rows={len(rows)} first3={rows[:3]} api_first3={[i['album_id'] for i in items[:3]]}")

        # 翻页重叠保护：故意塞重复
        dup = items + items[:5]
        app._on_favorites(dup)
        app.update()
        ok["dedupe"] = len(app.fav_items) == len(items)
        log(f"dedupe {len(dup)} -> {len(app.fav_items)}")

        for mode in g.SORT_MODES:
            app.sort_var.set(mode)
            app._on_sort_change()
            app.update()
            time.sleep(0.1)
        ok["sort_cycle"] = True
        log("sort cycle ok: " + " / ".join(g.SORT_MODES))

        app.sort_var.set(g.SORT_TIME_DESC)
        app._on_sort_change()
        for _ in range(3):                       # 反复切视图，以前会抛 Item already exists
            app.grid_chk.invoke(); app.update(); time.sleep(0.15)
            app.grid_chk.invoke(); app.update(); time.sleep(0.15)
        ok["toggle_ok"] = True
        ok["no_crash_log"] = not os.path.exists(crash)
        log(f"toggle ok, crash_log={os.path.exists(crash)}")
    except Exception:
        import traceback
        log("MAIN_FAIL\n" + traceback.format_exc(limit=5))
    app.destroy()


app.after(500, main)
app.mainloop()

keys = ["order_matches_api", "dedupe", "sort_cycle", "toggle_ok", "no_crash_log"]
result = all(bool(ok.get(k)) for k in keys)
log("RESULT " + ("OK" if result else "FAIL") + f" { {k: ok.get(k) for k in keys} }")
io.open(os.path.join(g.app_dir(), "tools", "test_v134_live.log"), "w", encoding="utf-8").write("\n".join(LOG))
sys.exit(0 if result else 1)
