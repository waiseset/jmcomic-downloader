"""无人工干预测试：记录导出/导入（JSON + CSV）与手动添加解析。"""
import json
import os
import sys
import tempfile
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import jm_gui as G

LOG = []


def log(s):
    LOG.append(str(s))


def main():
    tmp = tempfile.mkdtemp(prefix="jmrec_")
    G.RECORDS_FILE = os.path.join(tmp, "records.json")
    G.save_records({})

    app = G.App()
    app.withdraw()
    app.records = {
        "132315": {"id": "132315", "title": "样例A", "dir": os.path.join(tmp, "样例A"),
                   "chapters": 1, "images": 88, "ts": "2026-12-11 19:00:00", "user": "u", "note": ""},
        "601875": {"id": "601875", "title": "样例B,带逗号", "dir": os.path.join(tmp, "样例B"),
                   "chapters": 2, "images": 81, "ts": "2026-12-11 19:10:00", "user": "u", "note": ""},
    }
    G.save_records(app.records)

    # 拦截弹窗与文件对话框
    G.messagebox.showinfo = lambda *a, **k: log(f"info{a[:1]}")
    G.messagebox.showerror = lambda *a, **k: log(f"error{a}")
    G.messagebox.askokcancel = lambda *a, **k: True

    jpath = os.path.join(tmp, "out.json")
    cpath = os.path.join(tmp, "out.csv")

    G.filedialog.asksaveasfilename = lambda **k: jpath
    app.records_export()
    G.filedialog.asksaveasfilename = lambda **k: cpath
    app.records_export()
    log(f"json size={os.path.getsize(jpath)} csv size={os.path.getsize(cpath)}")

    data = json.load(open(jpath, encoding="utf-8"))
    log(f"json items={list(data.get('items', {}))}")
    csv_text = open(cpath, encoding="utf-8-sig").read().splitlines()
    log(f"csv lines={len(csv_text)} head={csv_text[0]}")
    log(f"csv row2={csv_text[2]}")

    # 清空后从 JSON 导入
    app.records = G.remove_records(list(app.records)) or {}
    G.filedialog.askopenfilename = lambda **k: jpath
    app.records_import()
    log(f"after json import: {sorted(app.records)}")

    # 清空后从 CSV 导入
    app.records = G.remove_records(list(app.records)) or {}
    G.filedialog.askopenfilename = lambda **k: cpath
    app.records_import()
    log(f"after csv import: {sorted(app.records)}")
    ok = sorted(app.records) == ["132315", "601875"]

    # 手动添加：序号与相册ID混合
    app.fav_items = [
        {"album_id": "111111", "title": "收藏1", "author": "a", "category": "同人"},
        {"album_id": "222222", "title": "收藏2", "author": "b", "category": "同人"},
        {"album_id": "333333", "title": "收藏3", "author": "c", "category": "短篇"},
    ]
    app.cfg["out_dir"] = tmp
    app._records_win = None
    app.rec_entry_var = type("V", (), {"get": lambda self: "1, 333333, 1493059", "set": lambda self, v: None})()
    app.records_add_manual()
    got = sorted(G.load_records())
    log(f"after manual add: {got}")
    ok &= {"111111", "333333", "1493059"}.issubset(set(got))

    # 删记录
    app.rec_tree = None
    app.destroy()
    log("RESULT: " + ("OK" if ok else "FAIL"))
    with open(os.path.join(HERE, "test_records_io.log"), "w", encoding="utf-8") as f:
        f.write("\n".join(LOG))
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        LOG.append("EXC\n" + traceback.format_exc())
        with open(os.path.join(HERE, "test_records_io.log"), "w", encoding="utf-8") as f:
            f.write("\n".join(LOG))
        sys.exit(2)
