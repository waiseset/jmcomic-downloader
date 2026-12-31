# -*- coding: utf-8 -*-
"""v1.5.0 端到端冒烟：发现/观看记录/排行榜/留言页、搜索筛选、打卡、确认切换、窗口状态。"""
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


def shot(name):
    path = os.path.join(OUT, name + ".png")
    try:
        r = subprocess.run([sys.executable, os.path.join(HERE, "shot.py"), path, TITLE, str(os.getpid())],
                           capture_output=True, text=True, timeout=30)
        print("[shot]", name, (r.stdout or r.stderr).strip()[:120], flush=True)
    except Exception as e:
        print("[shot-fail]", name, e, flush=True)


def js(window, code):
    try:
        return window.evaluate_js(code)
    except Exception as e:
        print("[js-err]", code[:70], e, flush=True)
        return None


def wait(window, code, timeout=90, interval=0.8, what=""):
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
    if not wait(window, "!!(window.__state && window.__state.booted)", 40, what="booted"):
        shot("v15_00_boot_fail")
        window.destroy()
        return
    shot("v15_01_login")
    print("[login] search_hidden=%r" % js(window, "getComputedStyle(document.querySelector('#searchbox')).display"), flush=True)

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
    })()""" % repr(pwd))
    if not wait(window, "window.__state.user === 'waiseset'", 120, what="login"):
        shot("v15_02_login_fail")
        print("[ERR] 登录失败 msg=%r" % js(window, "document.querySelector('#loginMsg').textContent"), flush=True)
        window.destroy()
        return
    wait(window, "window.__state.favorites.length > 0 && !window.__state.favLoading", 180, what="favorites")
    print("[acc] info=%r" % js(window, "JSON.stringify(window.__state.userInfo)"), flush=True)
    print("[acc] level=%r coins=%r favs=%r exp=%r" % (
        js(window, "document.querySelector('#accLevel').textContent"),
        js(window, "document.querySelector('#accCoins').textContent"),
        js(window, "document.querySelector('#accFavs').textContent"),
        js(window, "document.querySelector('#accExp').textContent")), flush=True)
    print("[chk] checkinBtn=%r text=%r" % (
        js(window, "!!document.querySelector('#checkinBtn')"),
        js(window, "document.querySelector('#checkinBtn').textContent.trim()")), flush=True)
    wait(window, "document.querySelectorAll('#grid .cover-wrap img').length >= 6", 60, what="covers")
    shot("v15_03_main")

    # 发现
    js(window, "document.querySelector('#nav [data-nav=\"discover\"]').click()")
    if wait(window, "window.__state.nav==='discover' && window.__state.discover.items.length>0 && !window.__state.discover.loading", 120, what="discover"):
        wait(window, "document.querySelectorAll('#grid .cover-wrap img').length >= 4", 45, what="discover covers")
        print("[discover] total=%r page=%r title=%r filters=%r" % (
            js(window, "window.__state.discover.total"),
            js(window, "window.__state.discover.page"),
            js(window, "document.querySelector('#pageTitle').textContent"),
            js(window, "getComputedStyle(document.querySelector('#discFilters')).display")), flush=True)
        shot("v15_04_discover")
        # 换筛选：今日 + 最新
        js(window, """(() => {
            const a = document.querySelector('#discOrder'); a.value='mr'; a.dispatchEvent(new Event('change',{bubbles:true}));
        })()""")
        wait(window, "window.__state.discover.order==='mr' && !window.__state.discover.loading", 90, what="discover order")
        time.sleep(0.8)
        shot("v15_05_discover_order")

    # 观看记录
    js(window, "document.querySelector('#nav2 [data-nav=\"watch\"]').click()")
    if wait(window, "window.__state.nav==='watch' && !window.__state.watchList.loading", 90, what="watchlist"):
        time.sleep(0.6)
        print("[watch] total=%r items=%r" % (
            js(window, "window.__state.watchList.total"),
            js(window, "window.__state.watchList.items.length")), flush=True)
        shot("v15_06_watchlist")

    # 排行榜
    js(window, "document.querySelector('#nav2 [data-nav=\"rank\"]').click()")
    if wait(window, "window.__state.nav==='rank' && window.__state.rank.items.length>0 && !window.__state.rank.loading", 120, what="rank"):
        wait(window, "document.querySelectorAll('#grid .cover-wrap img').length >= 4", 45, what="rank covers")
        time.sleep(0.6)
        print("[rank] total=%r kind=%r tabs=%r" % (
            js(window, "window.__state.rank.total"),
            js(window, "window.__state.rank.kind"),
            js(window, "document.querySelectorAll('#headRight [data-rank]').length")), flush=True)
        shot("v15_07_rank")

    # 留言记录
    js(window, "document.querySelector('#nav2 [data-nav=\"msgs\"]').click()")
    if wait(window, "window.__state.nav==='msgs' && !window.__state.msgs.loading", 90, what="msgs"):
        time.sleep(0.8)
        print("[msgs] total=%r items=%r html_len=%r" % (
            js(window, "window.__state.msgs.total"),
            js(window, "window.__state.msgs.items.length"),
            js(window, "document.querySelector('#msgs').innerHTML.length")), flush=True)
        shot("v15_08_msgs")

    # 搜索 + 筛选
    js(window, "document.querySelector('#nav [data-nav=\"all\"]').click()")
    time.sleep(1.2)
    js(window, "document.querySelector('#searchFilterBtn').click()")
    time.sleep(0.5)
    shot("v15_09_searchpanel")
    js(window, """(() => {
        const i = document.querySelector('#searchInput');
        i.value = '鬼灭';
        i.dispatchEvent(new Event('input', {bubbles:true}));
        const t = document.querySelector('#searchTime'); t.value='w'; t.dispatchEvent(new Event('change',{bubbles:true}));
        const o = document.querySelector('#searchOrder'); o.value='tf'; o.dispatchEvent(new Event('change',{bubbles:true}));
        document.querySelector('#searchApply').click();
    })()""")
    if wait(window, "window.__state.searchMode && window.__state.searchItems.length>0 && !window.__state.searchLoading", 120, what="search"):
        time.sleep(1.0)
        print("[search] total=%r time=%r order=%r" % (
            js(window, "window.__state.searchTotal"),
            js(window, "window.__state.searchTime"),
            js(window, "window.__state.searchOrder")), flush=True)
        shot("v15_10_search")

    # 切换账号确认弹窗
    js(window, "document.querySelector('#logoutBtn').click()")
    time.sleep(0.6)
    print("[confirm] visible=%r acc=%r" % (
        js(window, "!document.querySelector('#modalConfirm').classList.contains('hidden')"),
        js(window, "document.querySelector('#confirmAcc').textContent")), flush=True)
    shot("v15_11_confirm")
    js(window, "document.querySelector('#modalConfirm [data-close]').click()")
    time.sleep(0.4)

    # 窗口：最大化/还原/拖动
    b0 = bridge.win_bounds()
    print("[win] before=%r work=%r" % (b0, bridge._work_area(400, 300)), flush=True)
    r1 = bridge.win_toggle_max()
    time.sleep(0.4)
    b1 = bridge.win_bounds()
    print("[win] max=%r bounds=%r" % (r1, b1), flush=True)
    shot("v15_12_max")
    r2 = bridge.win_toggle_max()
    time.sleep(0.4)
    b2 = bridge.win_bounds()
    print("[win] restore=%r bounds=%r" % (r2, b2), flush=True)
    # 从最大化状态开始拖动：应还原并移动
    bridge.win_toggle_max(); time.sleep(0.3)
    bridge.win_drag(600, 20, 600, 20)
    bridge.win_drag(600, 20, 700, 120)
    r3 = bridge.win_drag_end(700, 120)
    time.sleep(0.4)
    b3 = bridge.win_bounds()
    print("[win] drag=%r bounds=%r" % (r3, b3), flush=True)
    shot("v15_13_drag_restored")

    print("[done] view=%r fav=%s" % (js(window, "window.__state.view"), js(window, "window.__state.favorites.length")), flush=True)
    print("WEB_E2E_V15_DONE", flush=True)
    time.sleep(1.0)
    window.destroy()


def main():
    bridge = jm_web.Bridge()
    window = webview.create_window(
        TITLE, url=os.path.join(ROOT, "ui", "index.html") + "?v=" + jm_web.APP_VERSION,
        width=1180, height=760, min_size=(980, 640), frameless=True,
        background_color="#f6f6f7", js_api=bridge, text_select=False)
    bridge.window = window
    window.events.shown += lambda: (time.sleep(0.4), bridge._apply_round())
    window.events.resized += lambda *_: bridge._apply_round()
    threading.Thread(target=drive, args=(window, bridge), daemon=True).start()
    webview.start(gui="edgechromium", debug=False, private_mode=True)


if __name__ == "__main__":
    main()
