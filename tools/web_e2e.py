"""WebView UI 端到端冒烟：真实登录 → 列表/封面/详情/观看/搜索/记录/设置 + 截图。
用法: python tools/web_e2e.py [--no-login]
"""
import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import webview  # noqa: E402

import jm_web  # noqa: E402

OUT = os.path.join(ROOT, "shots_web")
os.makedirs(OUT, exist_ok=True)
TITLE = "JMComic 收藏下载器"
LOGIN = "--no-login" not in sys.argv


def shot(name):
    path = os.path.join(OUT, name + ".png")
    try:
        r = subprocess.run([sys.executable, os.path.join(HERE, "shot.py"), path, TITLE, str(os.getpid())],
                           capture_output=True, text=True, timeout=30)
        print("[shot]", name, (r.stdout or r.stderr).strip()[:160], flush=True)
    except Exception as e:
        print("[shot-fail]", name, e, flush=True)


def js(window, code):
    try:
        return window.evaluate_js(code)
    except Exception as e:
        print("[js-err]", code[:60], e, flush=True)
        return None


def wait(window, code, timeout=60, interval=0.6, what=""):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = js(window, code)
        if v:
            print("[ok] %s (%.1fs)" % (what or code[:40], time.time() - t0), flush=True)
            return v
        time.sleep(interval)
    print("[TIMEOUT] %s" % (what or code[:40]), flush=True)
    return None


def drive(window, bridge):
    time.sleep(4)
    if not wait(window, "!!(window.__state && window.__state.booted)", 30, what="booted"):
        shot("00_boot_fail")
        window.destroy()
        return
    print("[state] accounts=%r last=%r" % (
        js(window, "(window.__state.accounts||[]).map(a=>a.username)"),
        js(window, "document.querySelector('#loginUser').value")), flush=True)
    shot("01_login")
    if LOGIN:
        acc = bridge.pick_account("waiseset")
        pwd = (acc or {}).get("password") or ""
        if not pwd:
            print("[ERR] 没有保存的密码", flush=True)
            window.destroy()
            return
        js(window, """(() => {
            document.querySelector('#loginUser').value = 'waiseset';
            document.querySelector('#loginPwd').value = %s;
            document.querySelector('#loginPwd').dispatchEvent(new Event('input', {bubbles:true}));
            document.querySelector('#loginBtn').click();
        })()""" % repr(pwd).replace("'", "'"))
        if not wait(window, "window.__state.user === 'waiseset'", 90, what="login"):
            shot("02_login_fail")
            print("[ERR] 登录失败 msg=%r" % js(window, "document.querySelector('#loginMsg').textContent"), flush=True)
            window.destroy()
            return
        wait(window, "window.__state.favorites.length > 0 && !window.__state.favLoading", 150, what="favorites")
        if js(window, "window.__state.view") != "grid":
            js(window, "document.querySelector('#viewSeg button[data-view=\"grid\"]').click()")
            time.sleep(0.8)
        wait(window, "document.querySelectorAll('#grid .cover-wrap img').length >= 6", 45, what="covers")
        shot("02_main_grid")
        print("[state] fav=%s view=%s" % (
            js(window, "window.__state.favorites.length"),
            js(window, "window.__state.view")), flush=True)

        # 暗色
        js(window, "document.querySelector('#themeBtn').click()")
        time.sleep(1.0)
        shot("03_main_dark")
        js(window, "document.querySelector('#themeBtn').click()")
        time.sleep(0.6)

        # 详情
        js(window, "document.querySelector('#grid .card').click()")
        wait(window, "document.querySelector('#detail').classList.contains('open') && !!document.querySelector('#detailBody [data-dact=\"watch\"]') && (document.querySelector('#dCover').getAttribute('src')||'').length > 0", 30, what="detail open+cover")
        time.sleep(0.5)
        shot("04_detail")
        js(window, "document.querySelector('#detailClose').click()")
        time.sleep(0.4)

        # 列表视图
        js(window, "document.querySelector('#viewSeg button[data-view=\"list\"]').click()")
        time.sleep(0.8)
        shot("05_list")
        js(window, "document.querySelector('#viewSeg button[data-view=\"grid\"]').click()")
        time.sleep(0.6)

        # 搜索
        js(window, """(() => {
            const i = document.querySelector('#searchInput');
            i.value = '鬼灭';
            i.dispatchEvent(new Event('input', {bubbles: true}));
            i.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
        })()""")
        if wait(window, "window.__state.searchMode && window.__state.searchItems.length > 0", 60, what="search"):
            time.sleep(1.0)
            print("[dbg] nav", js(window, "[...document.querySelectorAll('#nav .nav-item')].map(b=>b.className+':'+getComputedStyle(b).backgroundColor).join('|')"), flush=True)
            print("[dbg] sort", js(window, "JSON.stringify({dbg:window.__sortDbg||null, value:document.querySelector('#sortSel').value, idx:document.querySelector('#sortSel').selectedIndex, n:document.querySelector('#sortSel').options.length, mode:window.__state.cfg&&window.__state.cfg.sort_mode})"), flush=True)
            shot("06_search")
            js(window, "document.querySelector('#backFav').click()")
            time.sleep(0.6)

        # 记录
        js(window, "document.querySelector('#openRecords').click()")
        time.sleep(1.2)
        shot("07_records")
        js(window, "document.querySelector('#modalRecords [data-close]').click()")
        time.sleep(0.4)

        # 设置
        js(window, "document.querySelector('#openSettings').click()")
        time.sleep(0.8)
        shot("08_settings")
        js(window, "document.querySelector('#modalSettings [data-close]').click()")
        time.sleep(0.4)

        # 观看
        js(window, "document.querySelector('#grid .card').click()")
        wait(window, "document.querySelector('#detail').classList.contains('open')", 15, what="detail again")
        time.sleep(0.6)
        js(window, "document.querySelector('#detailBody [data-dact=\"watch\"]').click()")
        ok = wait(window, "window.__state.watch && (document.querySelector('#watchImg').getAttribute('src')||'').length > 0", 60, what="watch image")
        if ok:
            time.sleep(0.5)
            shot("09_watch")
            js(window, "document.querySelector('#watchNext').click()")
            time.sleep(2.0)
            print("[watch] page=%r" % js(window, "document.querySelector('#watchPage').textContent"), flush=True)
            shot("10_watch_next")
        else:
            shot("09_watch_fail")
            print("[watch] err=%r" % js(window, "document.querySelector('#toast').textContent"), flush=True)
        js(window, "document.querySelector('#watchClose').click()")
        time.sleep(0.4)
        js(window, "document.querySelector('#detailClose').click()")

        print("[final] user=%r fav=%s" % (
            js(window, "window.__state.user"), js(window, "window.__state.favorites.length")), flush=True)
    print("WEB_E2E_DONE", flush=True)
    time.sleep(1.0)
    window.destroy()


def main():
    bridge = jm_web.Bridge()
    window = webview.create_window(
        TITLE, url=os.path.join(ROOT, "ui", "index.html"),
        width=1180, height=760, min_size=(980, 640), frameless=True,
        background_color="#f6f6f7", js_api=bridge, text_select=False)
    bridge.window = window
    window.events.shown += lambda: (time.sleep(0.4), bridge._apply_round())
    window.events.resized += lambda *_: bridge._apply_round()
    threading.Thread(target=drive, args=(window, bridge), daemon=True).start()
    webview.start(gui="edgechromium", debug=False, private_mode=False)


if __name__ == "__main__":
    main()
