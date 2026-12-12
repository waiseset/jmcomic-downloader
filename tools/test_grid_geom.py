# -*- coding: utf-8 -*-
"""离线几何自检：侧栏与宫格列数/坐标是否真的重排（不联网）。"""
import os, sys, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import jm_gui as g

LOG = []
def log(m):
    LOG.append(str(m)); print(m, flush=True)

app = g.App()
app.update()
app.user = "demo_user"
app.account_label.configure(text="账号：demo_user")
items = [{"album_id": f"9000{i}", "title": f"示例漫画 第{i}部（示例数据）", "author": "作者",
          "category": "同人", "tags": "示例"} for i in range(1, 21)]
app._show_main()
app._on_favorites(items)
app.update()

def dump(tag):
    cw = app.grid_canvas.winfo_width()
    xs = sorted({c["frame"].winfo_x() for c in app._cells if c["frame"].winfo_ismapped()})
    ws = sorted({c["frame"].winfo_width() for c in app._cells if c["frame"].winfo_ismapped()})
    log(f"{tag}: canvas_w={cw} cols={app._grid_cols} sidebar_w={app.sidebar.winfo_width() if app.sidebar.winfo_ismapped() else 0} xs={xs[:9]} ws={ws}")

def step1():
    app.grid_chk.invoke()          # 无侧栏
    for _ in range(3):
        app.update_idletasks(); app.update(); time.sleep(0.1)
    dump("grid_no_side")
    app.side_chk.invoke()          # 开侧栏
    for _ in range(4):
        app.update_idletasks(); app.update(); time.sleep(0.15)
    dump("grid_with_side")
    app.after(200, step2)

def step2():
    app.grid_chk.invoke()          # 回列表
    for _ in range(3):
        app.update_idletasks(); app.update(); time.sleep(0.1)
    log(f"list_mode: grid_mapped={bool(app.grid_frame.winfo_ismapped())} list_mapped={bool(app.list_frame.winfo_ismapped())} canvas_w={app.grid_canvas.winfo_width()}")
    app.destroy()

app.after(500, step1)
app.mainloop()

ok = True
open(os.path.join(g.app_dir(), "tools", "test_grid_geom.log"), "w", encoding="utf-8").write("\n".join(LOG))
sys.exit(0 if ok else 1)
