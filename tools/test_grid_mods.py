# -*- coding: utf-8 -*-
"""离线回归：宫格里的单击 / Ctrl+左键 / Shift+左键 语义（不联网）。"""
import os, sys, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import jm_gui as g

LOG = []
ok = {}


def log(m):
    LOG.append(str(m))
    try:
        print(m, flush=True)
    except UnicodeEncodeError:      # GBK 控制台打不出 ☑/☐
        print(str(m).encode("ascii", "backslashreplace").decode(), flush=True)


app = g.App()
app.update()
app.user = "demo_user"
app.account_label.configure(text="账号：demo_user")
items = [{"album_id": "90%04d" % i, "title": f"示例漫画 第{i}部（示例数据）", "author": "作者",
          "category": "同人", "tags": "示例"} for i in range(1, 13)]
app._show_main()
app._on_favorites(items)
app.offline_demo = True
app.update()


def click(idx, state=0):
    """给第 idx 个格子发 Button-1，state 里塞修饰键（Ctrl=0x4, Shift=0x1）。"""
    cell = app._cells[idx]
    cell["name"].event_generate("<Button-1>", x=5, y=5, state=state)
    app.update_idletasks(); app.update()
    return cell["aid"]


def main():
    app.grid_chk.invoke()
    for _ in range(3):
        app.update_idletasks(); app.update(); time.sleep(0.1)
    log(f"grid cols={app._grid_cols} cells={len(app._cells)}")

    # 1) 纯左键 -> 打开详情，不勾选
    a0 = click(0)
    ok["plain_detail"] = (app.detail_aid == a0) and app.side_var.get() and (a0 not in app.checked)
    log(f"plain: aid={a0} detail={app.detail_aid} side={app.side_var.get()} checked={len(app.checked)}")

    # 2) Ctrl+左键 -> 只切勾选，不换详情
    a1 = click(1, 0x0004)
    ok["ctrl_check"] = (a1 in app.checked) and (app.detail_aid == a0)
    log(f"ctrl: aid={a1} checked={a1 in app.checked} detail_still={app.detail_aid == a0}")
    # 再 Ctrl 一次 -> 取消
    click(1, 0x0004)
    ok["ctrl_uncheck"] = a1 not in app.checked
    log(f"ctrl_again: checked={a1 in app.checked}")

    # 3) Shift+左键 -> 从锚点(第1格)到第3格整段勾选
    a3 = click(3, 0x0001)
    ids = [it["album_id"] for _i, it in app.view_items]
    want = set(ids[1:4])          # 锚点在第 2 格（上一步 Ctrl 点过），到第 4 格

    ok["shift_range"] = want.issubset(app.checked)
    log(f"shift: aid={a3} checked={sorted(app.checked)} want_range={sorted(want)}")

    # 4) 宫格勾选要同步到列表视图的 ☑ 列
    mark = str(app.tree.item(ids[1], "values")[0])
    ok["list_sync"] = mark.startswith("☑")
    log("list_sync: tree_mark=" + mark.encode("unicode_escape").decode())

    # 5) 计数同步
    log(f"counts: {app.count_label.cget('text')}")

    # 6) 切回列表，勾选保持
    app.grid_chk.invoke()
    app.update()
    ok["keep_on_switch"] = (want.issubset(app.checked)) and bool(app.list_frame.winfo_ismapped())
    log(f"switch_back: checked={len(app.checked)} list_mapped={bool(app.list_frame.winfo_ismapped())}")

    # 7) 截图：宫格 + 勾选 + 当前详情蓝框
    app.grid_chk.invoke()
    app.update()
    for _ in range(3):
        app.update_idletasks(); app.update(); time.sleep(0.12)
    p = os.path.join(g.app_dir(), "uicheck_grid_mods.png")
    ok["shot"] = g.capture_window(int(app.winfo_id()), p)
    log(f"shot={ok['shot']} -> {p}")
    app.destroy()


app.after(600, main)
app.mainloop()

keys = ["plain_detail", "ctrl_check", "ctrl_uncheck", "shift_range", "list_sync", "keep_on_switch", "shot"]
result = all(bool(ok.get(k)) for k in keys)
log("RESULT " + ("OK" if result else "FAIL") + f" { {k: ok.get(k) for k in keys} }")
open(os.path.join(g.app_dir(), "tools", "test_grid_mods.log"), "w", encoding="utf-8").write("\n".join(LOG))
sys.exit(0 if result else 1)
