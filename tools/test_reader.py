# -*- coding: utf-8 -*-
"""观看模式自检：本地目录（多话）优先读取 + 翻页/切话/关闭；联网加载（可选）。"""
import os, sys, shutil, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import jm_gui as G
from PIL import Image, ImageDraw


def make_tmp():
    d = tempfile.mkdtemp(prefix="jm_reader_")
    for ci, name in enumerate(["第1话", "第2话"], 1):
        sub = os.path.join(d, name)
        os.makedirs(sub, exist_ok=True)
        for i in range(1, 3):
            im = Image.new("RGB", (400, 600), (30 * ci, 40 * i, 120))
            dr = ImageDraw.Draw(im)
            dr.text((20, 20), f"{name} page {i}", fill=(255, 255, 255))
            im.save(os.path.join(sub, f"{i:05d}.png"))
    return d


def pump(app, sec):
    end = time.time() + sec
    while time.time() < end:
        try:
            app.update()
        except Exception:
            break
        time.sleep(0.02)


def main():
    app = G.App()
    app.offline_demo = True
    tmp = make_tmp()
    app._album_dir_of = lambda aid: tmp
    app._title_of = lambda aid: "本地测试漫画"
    app.open_reader("999999", "本地测试漫画")
    pump(app, 1.5)
    w = app._readers.get("999999")
    ok = True
    def check(name, cond, detail=""):
        nonlocal ok
        print(f"{name}: {cond} {detail}")
        if not cond:
            ok = False
    check("window", w is not None and w.winfo_exists())
    check("chapters", len(w._chapters) == 2, w._chapters)
    check("pages", len(w._pages) == 2, w._pages)
    check("ready", 0 in w._ready, list(w._ready))
    items = w.canvas.find_all()
    check("canvas_image", len(items) >= 1, items)
    check("label", "1 / 2" in w.page_label.cget("text"), w.page_label.cget("text"))
    w.next_page(); pump(app, 0.6)
    check("next", w._cur == 1 and 1 in w._ready, (w._cur, list(w._ready)))
    w._switch_chapter(1); pump(app, 1.0)
    check("switch_ch", w._chapter_idx == 1 and 0 in w._ready, (w._chapter_idx, list(w._ready)))
    w.close(); pump(app, 0.4)
    check("closed", "999999" not in app._readers, app._readers)
    shutil.rmtree(tmp, ignore_errors=True)
    if "--net" in sys.argv:
        net_app = G.App()
        net_app.offline_demo = True
        out = tempfile.mkdtemp(prefix="jm_reader_net_")
        net_app.option = G.build_option("", "", out)
        net_app._album_dir_of = lambda aid: ""
        net_app._title_of = lambda aid: "网络测试"
        t0 = time.time()
        net_app.open_reader("1493118", "网络测试")
        nw = net_app._readers.get("1493118")
        deadline = time.time() + 30
        while time.time() < deadline and nw is not None and 0 not in nw._ready:
            try:
                net_app.update()
            except Exception:
                break
            time.sleep(0.02)
        first = time.time() - t0
        check("net_ready", nw is not None and 0 in nw._ready, f"first_page={first:.2f}s pages={len(nw._pages) if nw else 0}")
        if nw and 0 in nw._ready:
            nw.next_page()
            pump(net_app, 1.5)
            check("net_next", nw._cur == 1 and 1 in nw._ready, (nw._cur, list(nw._ready)))
            nw.close()
            pump(net_app, 0.3)
        shutil.rmtree(out, ignore_errors=True)
        try: net_app.destroy()
        except Exception: pass
    try:
        app.destroy()
    except Exception:
        pass
    print("RESULT", "OK" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
