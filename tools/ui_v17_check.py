# -*- coding: utf-8 -*-
"""v1.7.0 UI 验收：网络设置页 + 测速 + 观看/下载速度。"""
import json, os, shutil, subprocess, sys, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import webview  # noqa: E402
import jm_web  # noqa: E402

OUT = os.path.join(ROOT, "shots_web")
TITLE = "JMComic 收藏下载器"
AID = "1493118"
DL_AID = "1492908"
LOG = []


def P(*a):
    line = " ".join(str(x) for x in a)
    print(line, flush=True)
    LOG.append(line)


def shot(name):
    path = os.path.join(OUT, name + ".png")
    try:
        r = subprocess.run([sys.executable, os.path.join(HERE, "shot.py"), path, TITLE, str(os.getpid())],
                           capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=30)
        P("[shot]", name, (r.stdout or r.stderr).strip()[:120])
    except Exception as e:
        P("[shot-fail]", name, e)


def js(w, code):
    try:
        return w.evaluate_js(code)
    except Exception as e:
        P("[js-err]", code[:80], e)
        return None


def wait(w, code, timeout=90, interval=0.5, what=""):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = js(w, code)
        if v:
            P("[ok] %s (%.2fs)" % (what or code[:40], time.time() - t0))
            return v
        time.sleep(interval)
    P("[TIMEOUT]", what or code[:40])
    return None


def drive(window, bridge):
    res = {}
    time.sleep(3)
    if not wait(window, "!!(window.__state && window.__state.booted)", 30, what="booted"):
        window.destroy(); return
    P("[check] version:", js(window, "document.querySelector('#verText').textContent"))
    js(window, "window.__errs=[]; window.addEventListener('error', e=>window.__errs.push(String(e.message||e))); window.addEventListener('unhandledrejection', e=>window.__errs.push('rej:'+String(e.reason)));")
    cred = json.load(open(os.path.join(ROOT, "selftest_cred.json"), encoding="utf-8"))
    pwd = cred.get("password") or ""
    js(window, """(() => {
        document.querySelector('#loginUser').value = %s;
        document.querySelector('#loginPwd').value = %s;
        document.querySelector('#loginBtn').click();
    })()""" % (repr(cred.get("username", "waiseset")), repr(pwd)))
    t0 = time.time()
    if not wait(window, "window.__state.user === 'waiseset'", 90, what="login"):
        P("LOGIN_FAIL", js(window, "document.querySelector('#loginMsg').textContent"))
        window.destroy(); return
    res["login"] = True
    wait(window, "window.__state.favorites.length > 0", 20, what="favorites list")
    # 等后台测速完成（登录后触发）
    ok = wait(window, "!!(window.__state.net && window.__state.net.route && window.__state.net.route.ts)", 30, what="auto speedtest")
    res["auto_speedtest"] = bool(ok)
    time.sleep(1.0)

    # 设置 → 网络
    js(window, "document.querySelector('#openSettings').click()")
    wait(window, "!document.querySelector('#modalSettings').classList.contains('hidden')", 8, what="settings open")
    js(window, "document.querySelector('#setNav button[data-page=\"network\"]').click()")
    time.sleep(0.6)
    info = js(window, "({page:!document.querySelector('#modalSettings section[data-page=\"network\"]').classList.contains('hidden'), mode:document.querySelector('#setProxyMode').value, proxy:document.querySelector('#setProxyUrl').value, state:document.querySelector('#netStateText').textContent, rows:document.querySelectorAll('#netRoute .nr-row').length})")
    P("[check] net page:", info)
    res["net_page"] = bool(info and info.get("page") and info.get("rows", 0) >= 8)
    shot("v17_net_settings")

    # 立即测速
    js(window, "document.querySelector('#netTestBtn').click()")
    ok = wait(window, "window.__state.net && window.__state.net.route && (Date.now() - window.__state.net.route.ts*1000) < 15000", 30, what="manual speedtest")
    P("[check] errs after click:", js(window, "window.__errs"))
    if not ok:
        r2 = js(window, "window.__ui.runNetTest().then(r => JSON.stringify(r).slice(0, 300))")
        P("[check] direct runNetTest:", r2)
        P("[check] errs after direct:", js(window, "window.__errs"))
        ok = wait(window, "window.__state.net && window.__state.net.route && (Date.now() - window.__state.net.route.ts*1000) < 15000", 20, what="manual speedtest direct")
    res["net_test"] = bool(ok)
    time.sleep(0.8)
    P("[check] net rows:", js(window, "(()=>{const rows=[...document.querySelectorAll('#netRoute .nr-row')]; return {n:rows.length, first:rows.slice(0,3).map(r=>r.textContent.replace(/\\s+/g,' ').trim()), img:rows.slice(5,8).map(r=>r.textContent.replace(/\\s+/g,' ').trim())};})()"))
    shot("v17_net_speedtest")
    js(window, "document.querySelector('#modalSettings [data-close=\"modalSettings\"]').click()")
    wait(window, "document.querySelector('#modalSettings').classList.contains('hidden')", 5, what="settings close")

    # 观看测速：1493118（已下载则本地，否则在线）
    t0 = time.time()
    js(window, "window.__ui.openWatch('%s')" % AID)
    ok = wait(window, "!!window.__state.watch && document.querySelectorAll('#watchScroll .wpage.has-img').length >= 1", 30, interval=0.25, what="watch first image")
    res["watch_first"] = bool(ok)
    first_t = time.time() - t0
    wait(window, "!!window.__state.watch && document.querySelectorAll('#watchScroll .wpage.has-img').length >= 6", 20, interval=0.25, what="watch 6 images")
    six_t = time.time() - t0
    P("[perf] watch local=%s first_img=%.2fs six_imgs=%.2fs total=%s" % (
        js(window, "window.__state.watch ? window.__state.watch.local : null"), first_t, six_t,
        js(window, "window.__state.watch ? window.__state.watch.total : null")))
    time.sleep(0.6)
    shot("v17_watch")

    # 跳到第 20 页（在中间，需网络拉取）
    t0 = time.time()
    js(window, "window.__ui.watchGoto(0, 20)")
    ok = wait(window, "!!window.__state.watch && window.__state.watch.cur >= 19 && (()=>{const W=window.__state.watch; return W.cache.has(W.ch+':'+W.cur) || W.cache.has(W.ch+':'+(W.cur+1));})()", 25, interval=0.2, what="watch jump page 20")
    res["watch_jump"] = bool(ok)
    P("[perf] watch jump_to_20=%.2fs cur=%s loaded=%s" % (time.time() - t0,
        js(window, "window.__state.watch ? window.__state.watch.cur : -1"),
        js(window, "window.__state.watch ? window.__state.watch.cache.size : -1")))
    time.sleep(0.6)
    shot("v17_watch_page20")
    js(window, "document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))")
    wait(window, "!window.__state.watch", 6, what="watch closed")

    # 下载测速：1492908（47 张），走详情页「下载这部」按钮（等同用户操作），输出到临时目录
    tmp_out = os.path.join(ROOT, "tmp_v17_dl")
    shutil.rmtree(tmp_out, ignore_errors=True)
    os.makedirs(tmp_out, exist_ok=True)
    bridge.cfg["out_dir"] = tmp_out
    js(window, "window.__ui.openDetail('%s')" % DL_AID)
    wait(window, "document.querySelector('#detail').classList.contains('open') && !!document.querySelector('#detailBody [data-dact=\"download\"]')", 30, what="detail open for download")
    t0 = time.time()
    js(window, "document.querySelector('#detailBody [data-dact=\"download\"]').click()")
    wait(window, "window.__state.busy === true", 5, what="download started")
    ok = wait(window, "window.__state.busy === false", 120, interval=0.4, what="download done")
    shutil.rmtree(tmp_out, ignore_errors=True)
    res["download"] = bool(ok)
    P("[check] errs:", js(window, "window.__errs"))
    el = time.time() - t0
    st = js(window, "document.querySelector('#statusText') ? document.querySelector('#statusText').textContent : ''")
    P("[perf] download %s -> %.2fs | status: %s" % (DL_AID, el, st))
    res["download_fast"] = el < 20
    time.sleep(0.5)
    shot("v17_download_done")

    P("RESULT", res)
    P("ALL_OK", all(bool(v) for v in res.values()))
    P("UI_V17_DONE")
    time.sleep(0.8)
    window.destroy()


def main():
    rp = os.path.join(ROOT, "records.json")
    bak = os.path.join(ROOT, "tools", "_records_backup_v17.json")
    had = os.path.exists(rp)
    if had:
        shutil.copyfile(rp, bak)
    cfgbak = None
    cfgp = os.path.join(ROOT, "config.json")
    if os.path.exists(cfgp):
        cfgbak = open(cfgp, encoding="utf-8").read()
    bridge = jm_web.Bridge()
    window = webview.create_window(
        TITLE, url=os.path.join(ROOT, "ui", "index.html") + "?v=" + jm_web.APP_VERSION,
        width=1180, height=760, min_size=(980, 640), frameless=True, easy_drag=False,
        background_color="#f6f6f7", js_api=bridge, text_select=False)
    bridge.window = window
    window.events.shown += lambda: (time.sleep(0.4), bridge._apply_round())
    window.events.resized += lambda *_: bridge._apply_round()
    threading.Thread(target=drive, args=(window, bridge), daemon=True).start()
    try:
        webview.start(gui="edgechromium", debug=False, private_mode=True)
    finally:
        if had:
            try:
                shutil.copyfile(bak, rp); os.remove(bak)
            except Exception as e:
                print("restore records fail", e)
        if cfgbak is not None:
            try:
                open(cfgp, "w", encoding="utf-8").write(cfgbak)
            except Exception as e:
                print("restore config fail", e)
        with open(os.path.join(HERE, "ui_v17_check.log"), "w", encoding="utf-8") as f:
            f.write("\n".join(LOG))


if __name__ == "__main__":
    main()
