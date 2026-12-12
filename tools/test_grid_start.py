# -*- coding: utf-8 -*-
"""回归：config.json 里 view_mode=grid 时启动/登录后必须正常进入封面视图（不能崩）。"""
import io, json, os, shutil, sys, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import jm_gui as g

LOG = []
ok = {}
cfg_path = g.config_path()
backup = cfg_path + ".testbak"
if os.path.exists(cfg_path):
    shutil.copy2(cfg_path, backup)


def log(m):
    LOG.append(str(m))
    try:
        print(m, flush=True)
    except UnicodeEncodeError:
        print(str(m).encode("ascii", "backslashreplace").decode(), flush=True)


def write_cfg(mode):
    cfg = g.default_config()
    cfg.update({"view_mode": mode, "out_dir": os.path.join(g.app_dir(), "downloads")})
    io.open(cfg_path, "w", encoding="utf-8").write(json.dumps(cfg, ensure_ascii=False, indent=1))


write_cfg("grid")
crash = os.path.join(g.app_dir(), "crash.log")
if os.path.exists(crash):
    os.remove(crash)

app = g.App()
app.update()
app.user = "demo_user"
app.account_label.configure(text="账号：demo_user")
items = [{"album_id": "90%04d" % i, "title": f"示例漫画 第{i}部（示例数据）", "author": "作者",
          "category": "同人", "tags": "示例"} for i in range(1, 10)]
app.offline_demo = True


def main():
    try:
        app._show_main()                 # 之前在 view_mode=grid 时会在这里抛 AttributeError
        app._on_favorites(items)
        for _ in range(4):
            app.update_idletasks(); app.update(); time.sleep(0.12)
        ok["grid_on_start"] = app.grid_var.get() and bool(app.grid_frame.winfo_ismapped())
        ok["hint_shown"] = bool(app.grid_hint.winfo_ismapped())
        ok["no_crash_log"] = not os.path.exists(crash)
        ok["cells"] = len(app._cells) > 0
        log(f"grid_on_start={ok['grid_on_start']} hint={ok['hint_shown']} cells={len(app._cells)} "
            f"crash_log={os.path.exists(crash)}")
        shot = g.capture_window(int(app.winfo_id()), os.path.join(g.app_dir(), "uicheck_grid_start.png"))
        ok["shot"] = shot
        log(f"shot={shot}")
        # 切回列表也正常
        app.grid_chk.invoke()
        app.update()
        ok["back_to_list"] = bool(app.list_frame.winfo_ismapped()) and not app.grid_frame.winfo_ismapped()
        log(f"back_to_list={ok['back_to_list']}")
    except Exception:
        import traceback
        log("MAIN_FAIL\n" + traceback.format_exc(limit=4))
        ok["main"] = False
    app.destroy()


app.after(600, main)
app.mainloop()

if os.path.exists(backup):
    shutil.move(backup, cfg_path)

keys = ["grid_on_start", "hint_shown", "no_crash_log", "cells", "shot", "back_to_list"]
result = all(bool(ok.get(k)) for k in keys)
log("RESULT " + ("OK" if result else "FAIL") + f" { {k: ok.get(k) for k in keys} }")
io.open(os.path.join(g.app_dir(), "tools", "test_grid_start.log"), "w", encoding="utf-8").write("\n".join(LOG))
sys.exit(0 if result else 1)
