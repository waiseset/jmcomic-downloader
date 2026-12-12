# -*- coding: utf-8 -*-
"""回归：收藏排序（默认收藏时间降序 = 接口顺序，越往下越早）。"""
import io, os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import jm_gui as g

LOG = []
ok = {}


def log(m):
    LOG.append(str(m))
    print(m, flush=True)


# 模拟接口返回：收藏时间降序（新 → 旧）
raw = [{"album_id": a, "title": t, "author": au, "category": "同人"}
       for a, t, au in [("300", "C 作品", "张三"), ("200", "A 作品", "李四"),
                        ("100", "B 作品", "张三")]]

modes = {m: [it["album_id"] for it in g.sort_favorites(raw, m)] for m in g.SORT_MODES}
log("modes=" + repr(modes))
ok["time_desc_keeps_server_order"] = modes[g.SORT_TIME_DESC] == ["300", "200", "100"]
ok["time_asc_reversed"] = modes[g.SORT_TIME_ASC] == ["100", "200", "300"]
ok["title_sorted"] = modes[g.SORT_TITLE] == ["200", "100", "300"]      # A/B/C
# Unicode 序：张(U+5F20) < 李(U+674E)，同作者再按标题：张三→B(100)/C(300)，然后李四(200)
ok["author_sorted"] = modes[g.SORT_AUTHOR] == ["100", "300", "200"]

app = g.App()
app.update()
app.user = "demo_user"
app.account_label.configure(text="账号：demo_user")
app.offline_demo = True


def main():
    try:
        app._show_main()
        app._on_favorites(raw)
        app.update()
        rows = [app.tree.item(i, "values")[1] for i in app.tree.get_children()]
        ok["tree_time_desc"] = rows == ["300", "200", "100"]
        log(f"rows(time_desc)={rows}")

        app.sort_var.set(g.SORT_TIME_ASC)
        app._on_sort_change()
        app.update()
        rows = [app.tree.item(i, "values")[1] for i in app.tree.get_children()]
        ok["tree_time_asc"] = rows == ["100", "200", "300"]
        log(f"rows(time_asc)={rows}")

        app.sort_var.set(g.SORT_TITLE)
        app._on_sort_change()
        app.update()
        rows = [app.tree.item(i, "values")[1] for i in app.tree.get_children()]
        ok["tree_title"] = rows == ["200", "100", "300"]
        ok["cfg_saved"] = app.cfg.get("sort_mode") == g.SORT_TITLE
        log(f"rows(title)={rows} cfg={app.cfg.get('sort_mode')}")

        # 序号跟着显示顺序走：序号 1 应对应当前第一行
        app.sort_var.set(g.SORT_TIME_DESC)
        app._on_sort_change()
        app.update()
        ok["index_matches_view"] = app.fav_items[0]["album_id"] == "300"
        log(f"first_by_index={app.fav_items[0]['album_id']}")

        g.capture_window(int(app.winfo_id()), os.path.join(g.app_dir(), "uicheck_sort.png"))
        ok["shot"] = True
    except Exception:
        import traceback
        log("MAIN_FAIL\n" + traceback.format_exc(limit=4))
        ok["main"] = False
    app.destroy()


app.after(600, main)
app.mainloop()

keys = ["time_desc_keeps_server_order", "time_asc_reversed", "title_sorted", "author_sorted",
        "tree_time_desc", "tree_time_asc", "tree_title", "cfg_saved", "index_matches_view", "shot"]
result = all(bool(ok.get(k)) for k in keys)
log("RESULT " + ("OK" if result else "FAIL") + f" { {k: ok.get(k) for k in keys} }")
io.open(os.path.join(g.app_dir(), "tools", "test_sort.log"), "w", encoding="utf-8").write("\n".join(LOG))
sys.exit(0 if result else 1)
