# -*- coding: utf-8 -*-
"""v1.5.3 UI 验证：全选按钮、Ctrl+A、Ctrl+F、滚动条、侧栏可滚动。"""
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
TITLE = "JMComic 收藏下载器"


def shot(name):
    path = os.path.join(OUT, name + ".png")
    try:
        r = subprocess.run([sys.executable, os.path.join(HERE, "shot.py"), path, TITLE, str(os.getpid())],
                           capture_output=True, text=True, timeout=30)
        print("[shot]", name, (r.stdout or r.stderr).strip()[:140], flush=True)
    except Exception as e:
        print("[shot-fail]", name, e, flush=True)


def js(w, code):
    try:
        return w.evaluate_js(code)
    except Exception as e:
        print("[js-err]", code[:70], e, flush=True)
        return None


def wait(w, code, timeout=90, interval=0.7, what=""):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = js(w, code)
        if v:
            print("[ok] %s (%.1fs)" % (what or code[:40], time.time() - t0), flush=True)
            return v
        time.sleep(interval)
    print("[TIMEOUT]", what or code[:40], flush=True)
    return None


def drive(window, bridge):
    time.sleep(4)
    if not wait(window, "!!(window.__state && window.__state.booted)", 30, what="booted"):
        window.destroy()
        return
    acc = bridge.pick_account("waiseset") or {}
    pwd = acc.get("password") or ""
    js(window, """(() => {
        document.querySelector('#loginUser').value = 'waiseset';
        document.querySelector('#loginPwd').value = %s;
        document.querySelector('#loginBtn').click();
    })()""" % repr(pwd))
    if not wait(window, "window.__state.user === 'waiseset'", 90, what="login"):
        print("LOGIN_FAIL", flush=True)
        window.destroy()
        return
    wait(window, "window.__state.favorites.length > 0 && !window.__state.favLoading", 180, what="favorites")
    time.sleep(1.0)

    print("[check] nav-items:", js(window, "Array.from(document.querySelectorAll('.nav-item')).slice(0,4).map(b=>b.dataset.nav+':'+b.getBoundingClientRect().height)"))
    print("[check] selAllBtn:", js(window, """(()=>{const b=document.querySelector('#selAllBtn');
        return {exists:!!b, hidden:b?b.classList.contains('hidden'):null, text:b?b.textContent:'', visible:!!b && b.offsetParent!==null};})()"""))
    js(window, "document.querySelector('#selAllBtn').click()")
    time.sleep(0.5)
    print("[check] after click:", js(window, "({checked:window.__state.checked.size, view:window.__state.viewItems.length, text:document.querySelector('#selAllBtn').textContent})"))
    shot("v153_select_all")
    js(window, "document.querySelector('#selAllBtn').click()")
    time.sleep(0.3)
    print("[check] after unclick:", js(window, "window.__state.checked.size"))
    # Ctrl+A
    js(window, "document.activeElement && document.activeElement.blur && document.activeElement.blur(); document.body.focus()")
    js(window, "document.dispatchEvent(new KeyboardEvent('keydown',{key:'a',ctrlKey:true,bubbles:true}))")
    time.sleep(0.4)
    print("[check] ctrl+a:", js(window, "window.__state.checked.size"))
    # Ctrl+F
    js(window, "document.dispatchEvent(new KeyboardEvent('keydown',{key:'f',ctrlKey:true,bubbles:true}))")
    time.sleep(0.3)
    print("[check] ctrl+f focus:", js(window, "document.activeElement ? document.activeElement.id : ''"))
    # scrollbar / sidebar
    print("[check] content scrollbar w:", js(window, "(()=>{const el=document.querySelector('#content'); return el.offsetWidth - el.clientWidth;})()"))
    print("[check] sidebar:", js(window, "(()=>{const el=document.querySelector('#sidebar'); return {sh:el.scrollHeight, ch:el.clientHeight, oy:getComputedStyle(el).overflowY};})()"))
    print("[check] thumb css:", js(window, "(()=>{const el=document.querySelector('#content'); return getComputedStyle(el,'::-webkit-scrollbar-thumb').backgroundColor;})()"))
    shot("v153_main")
    print("UI_V153_DONE", flush=True)
    time.sleep(0.8)
    window.destroy()


def main():
    bridge = jm_web.Bridge()
    window = webview.create_window(
        TITLE, url=os.path.join(ROOT, "ui", "index.html") + "?v=" + jm_web.APP_VERSION,
        width=1180, height=760, min_size=(980, 640), frameless=True, easy_drag=False,
        background_color="#f6f6f7", js_api=bridge, text_select=False)
    bridge.window = window
    window.events.shown += lambda: (time.sleep(0.4), bridge._apply_round())
    window.events.resized += lambda *_: bridge._apply_round()
    threading.Thread(target=drive, args=(window, bridge), daemon=True).start()
    webview.start(gui="edgechromium", debug=False, private_mode=True)


if __name__ == "__main__":
    main()
