# -*- coding: utf-8 -*-
"""v1.6.0 UI 验收：继续观看、评论、点赞、上下滑动、ESC、下载记录（封面/搜索/双击详情）。"""
import json, os, shutil, subprocess, sys, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import webview  # noqa: E402
import jm_web  # noqa: E402

OUT = os.path.join(ROOT, "shots_web")
TITLE = "JMComic 收藏下载器"
AID = "1493118"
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


def wait(w, code, timeout=90, interval=0.7, what=""):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = js(w, code)
        if v:
            P("[ok] %s (%.1fs)" % (what or code[:40], time.time() - t0))
            return v
        time.sleep(interval)
    P("[TIMEOUT]", what or code[:40])
    return None


def drive(window, bridge):
    res = {}
    time.sleep(4)
    if not wait(window, "!!(window.__state && window.__state.booted)", 30, what="booted"):
        window.destroy()
        return
    cred = json.load(open(os.path.join(ROOT, "selftest_cred.json"), encoding="utf-8"))
    pwd = cred.get("password") or ""
    js(window, """(() => {
        document.querySelector('#loginUser').value = %s;
        document.querySelector('#loginPwd').value = %s;
        document.querySelector('#loginBtn').click();
    })()""" % (repr(cred.get("username", "waiseset")), repr(pwd)))
    if not wait(window, "window.__state.user === 'waiseset'", 120, what="login"):
        P("LOGIN_FAIL", js(window, "document.querySelector('#loginMsg').textContent"))
        window.destroy()
        return
    res["login"] = True
    wait(window, "window.__state.favorites.length > 0", 20, what="favorites list")
    P("[check] version:", js(window, "document.querySelector('#verText').textContent"),
      "favs:", js(window, "window.__state.favorites.length"))

    # 1) 打开 1493118 详情（已有进度 7 + 已点赞）
    js(window, "window.__state.covers.size")
    # 确保该漫画处于当前可见列表；直接在 JS 调用 openDetail（若不存在则先等/搜）
    js(window, "document.querySelector('#openRecords') && (document.querySelectorAll('#modalRecords .sheet').length)")
    js(window, "typeof openDetail")
    js(window, "window.__ui.openDetail('%s')" % AID)
    ok = wait(window, "document.querySelector('#detail').classList.contains('open') && !!document.querySelector('#detailBody .continue-bar') && !!document.querySelector('#dLikeBtn')", 40, what="detail continue+like")
    res["detail_continue"] = bool(ok)
    P("[check] continue:", js(window, "(()=>{const el=document.querySelector('.continue-bar'); return el?el.textContent.replace(/\\s+/g,' ').trim():null;})()"))
    P("[check] likeBtn:", js(window, "document.querySelector('#dLikeBtn') ? document.querySelector('#dLikeBtn').textContent.trim() : null"))
    P("[check] cmtBtn:", js(window, "document.querySelector('#dCommentsBtn') ? document.querySelector('#dCommentsBtn').textContent.trim() : null"))
    time.sleep(0.8)
    shot("v16_detail_continue")

    # 2) 评论
    js(window, "document.querySelector('#dCommentsBtn').click()")
    ok = wait(window, "document.querySelectorAll('#dComments .dc-item').length >= 5", 40, what="comments loaded")
    res["comments"] = bool(ok)
    P("[check] comments:", js(window, "(()=>{const el=document.querySelector('#dComments'); return {n:el.querySelectorAll('.dc-item').length, head:el.querySelector('.dc-head')?el.querySelector('.dc-head').textContent.replace(/\\s+/g,' ').trim():'', first:(el.querySelector('.dc-item .dc-body')||{}).textContent||''};})()"))
    js(window, "(()=>{const e=document.querySelector('#dComments'); if(e) e.scrollIntoView({block:'start'});})()")
    time.sleep(0.6)
    shot("v16_detail_comments")

    # 3) 继续观看
    js(window, "document.querySelector('#detailBody [data-dact=\"watch\"]').click()")
    ok = wait(window, "!!window.__state.watch && document.querySelectorAll('#watchScroll .wpage.has-img').length >= 3 && /\\d+ \\/ \\d+/.test(document.querySelector('#watchPage').textContent)", 60, what="watch first pages")
    res["watch_open"] = bool(ok)
    time.sleep(0.8)
    P("[check] watch:", js(window, "(()=>{const W=window.__state.watch; const sc=document.querySelector('#watchScroll'); return {cur:W?W.cur:-1, ch:W?W.ch:-1, total:W?W.total:-1, page:document.querySelector('#watchPage').textContent, scrollTop:sc.scrollTop, images:document.querySelectorAll('#watchScroll .wpage.has-img').length, pages:document.querySelectorAll('#watchScroll .wpage').length};})()"))
    shot("v16_watch")

    # 4) 向下滚动 → 当前页变化 → 进度保存
    js(window, """(()=>{const sc=document.querySelector('#watchScroll'); const els=sc.children; const el=els[10]||els[els.length-1]; sc.scrollTop=el.offsetTop-6;})()""")
    ok = wait(window, "window.__state.watch && window.__state.watch.cur >= 9", 10, what="scroll to page 10")
    res["scroll"] = bool(ok)
    time.sleep(1.4)
    P("[check] after scroll:", js(window, "(()=>{const W=window.__state.watch; return {cur:W.cur, page:document.querySelector('#watchPage').textContent, prog:window.__state.progress['%s']||null};})()" % AID))
    P("[check] backend progress:", bridge.progress_get(AID).get("progress"))
    shot("v16_watch_scrolled")

    # 5) 键盘 ArrowDown（平滑滚动）→ Escape 关闭并刷新详情继续观看
    top_before = js(window, "document.querySelector('#watchScroll').scrollTop") or 0
    js(window, "document.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowDown',bubbles:true}))")
    ok = wait(window, "document.querySelector('#watchScroll').scrollTop > %s" % (top_before + 40), 8, what="ArrowDown scrolls")
    res["keydown"] = bool(ok)
    P("[check] ArrowDown:", top_before, "->", js(window, "document.querySelector('#watchScroll').scrollTop"))
    time.sleep(0.8)
    js(window, "document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))")
    ok = wait(window, "!window.__state.watch && document.querySelector('#watch').classList.contains('hidden') && document.querySelector('#detail').classList.contains('open') && !!document.querySelector('.continue-bar')", 12, what="Escape closes watch, detail open")
    res["esc_watch"] = bool(ok)
    time.sleep(0.5)
    P("[check] detail after watch:", js(window, "document.querySelector('.continue-bar') ? document.querySelector('.continue-bar').textContent.replace(/\\s+/g,' ').trim() : null"))
    shot("v16_detail_after_watch")

    # 6) Escape 关闭详情
    js(window, "document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))")
    ok = wait(window, "!window.__state.detailAid && !document.querySelector('#detail').classList.contains('open')", 8, what="Escape closes detail")
    res["esc_detail"] = bool(ok)

    # 7) 重新打开观看：应从保存的进度继续
    js(window, "window.__ui.openDetail('%s')" % AID)
    wait(window, "document.querySelector('#detail').classList.contains('open') && !!document.querySelector('#detailBody [data-dact=\"watch\"]')", 30, what="detail reopen")
    time.sleep(0.6)
    js(window, "document.querySelector('#detailBody [data-dact=\"watch\"]').click()")
    ok = wait(window, "!!window.__state.watch && /\\d+ \\/ \\d+/.test(document.querySelector('#watchPage').textContent)", 50, what="watch reopen")
    time.sleep(1.2)
    j = js(window, "(()=>{const W=window.__state.watch; return {cur:W?W.cur:-1, page:document.querySelector('#watchPage').textContent, prog:window.__state.progress['%s']||null};})()" % AID)
    P("[check] resume watch:", j)
    res["resume"] = bool(j and j.get("cur", 0) >= 9)
    shot("v16_watch_resume")
    js(window, "document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))")
    wait(window, "!window.__state.watch", 8, what="watch close 2")
    time.sleep(0.4)
    js(window, "document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))")
    wait(window, "!window.__state.detailAid", 8, what="detail close 2")

    # 8) 下载记录窗口：临时加一条记录用于搜索
    bridge.records_add("1493059")
    js(window, "document.querySelector('#openRecords').click()")
    ok = wait(window, "!document.querySelector('#modalRecords').classList.contains('hidden') && document.querySelectorAll('#recBody tr.rec-row').length >= 2", 20, what="records rows")
    res["records_rows"] = bool(ok)
    wait(window, "document.querySelectorAll('#recBody .rec-cov img').length >= 1", 30, what="records covers")
    time.sleep(0.6)
    P("[check] records:", js(window, "(()=>{const rows=[...document.querySelectorAll('#recBody tr.rec-row')]; return {n:rows.length, covers:document.querySelectorAll('#recBody .rec-cov img').length, count:document.querySelector('#recCount').textContent, path:document.querySelector('#recPath').textContent};})()"))
    shot("v16_records")

    js(window, """(()=>{const i=document.querySelector('#recSearch'); i.value='1493'; i.dispatchEvent(new Event('input',{bubbles:true}));})()""")
    time.sleep(0.7)
    P("[check] records search:", js(window, "({n:document.querySelectorAll('#recBody tr.rec-row').length, count:document.querySelector('#recCount').textContent})"))
    res["records_search"] = js(window, "document.querySelectorAll('#recBody tr.rec-row').length") == 1
    shot("v16_records_search")
    js(window, """(()=>{const i=document.querySelector('#recSearch'); i.value='不存在xyz'; i.dispatchEvent(new Event('input',{bubbles:true}));})()""")
    time.sleep(0.6)
    P("[check] records empty:", js(window, "({n:document.querySelectorAll('#recBody tr.rec-row').length, empty:!document.querySelector('#recEmpty').classList.contains('hidden'), text:document.querySelector('#recEmpty').textContent})"))
    js(window, """(()=>{const i=document.querySelector('#recSearch'); i.value=''; i.dispatchEvent(new Event('input',{bubbles:true}));})()""")
    time.sleep(0.6)

    # 双击记录行 → 详情，弹窗仍在；ESC 先关详情
    js(window, """(()=>{const tr=[...document.querySelectorAll('#recBody tr.rec-row')].find(t=>t.dataset.id==='%s')||document.querySelector('#recBody tr.rec-row'); if(tr) tr.querySelector('td.ttl').dispatchEvent(new MouseEvent('dblclick',{bubbles:true}));})()""" % AID)
    ok = wait(window, "window.__state.detailAid && document.querySelector('#detail').classList.contains('open') && !!document.querySelector('.detail-title') && document.querySelector('.detail-title').textContent.length > 0", 20, what="dblclick record opens detail")
    res["records_dblclick"] = bool(ok)
    time.sleep(0.8)
    P("[check] detail from record:", js(window, "({title:(document.querySelector('.detail-title')||{}).textContent||'', modalOpen:!document.querySelector('#modalRecords').classList.contains('hidden')})"))
    shot("v16_record_detail")
    js(window, "document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))")
    ok = wait(window, "!window.__state.detailAid && !document.querySelector('#modalRecords').classList.contains('hidden')", 8, what="Escape closes detail, records still open")
    res["esc_detail_over_modal"] = bool(ok)
    js(window, "document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))")
    ok = wait(window, "document.querySelector('#modalRecords').classList.contains('hidden')", 8, what="Escape closes records")
    res["esc_records"] = bool(ok)

    P("RESULT", res)
    P("ALL_OK", all(bool(v) for v in res.values()))
    P("UI_V16_DONE")
    time.sleep(0.8)
    window.destroy()


def main():
    rp = os.path.join(ROOT, "records.json")
    bak = os.path.join(ROOT, "tools", "_records_backup_v16.json")
    had = os.path.exists(rp)
    if had:
        shutil.copyfile(rp, bak)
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
                shutil.copyfile(bak, rp)
                os.remove(bak)
            except Exception as e:
                print("restore records fail", e)
        with open(os.path.join(HERE, "ui_v16_check.log"), "w", encoding="utf-8") as f:
            f.write("\n".join(LOG))


if __name__ == "__main__":
    main()
