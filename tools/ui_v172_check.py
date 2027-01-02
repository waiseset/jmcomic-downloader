# -*- coding: utf-8 -*-
"""v1.7.2 UI 验收：已收藏黄色按钮 / 评论独立页 / 删除本地漫画确认 / 打开目录失败提示。"""
import json, os, shutil, subprocess, sys, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import webview  # noqa: E402
import jm_web  # noqa: E402

OUT = os.path.join(ROOT, "shots_web")
TITLE = "JMComic 收藏下载器"
LOG = []
FAKE_AID = "1493118"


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


def btn_info(w, sel):
    return js(w, """(() => {
        const b = document.querySelector(%s);
        if (!b) return null;
        const c = getComputedStyle(b).backgroundColor || '';
        const m = c.match(/\\d+/g) || [];
        const r = +m[0] || 0, g = +m[1] || 0, bl = +m[2] || 0;
        return {text: b.textContent.replace(/\\s+/g, ' ').trim(), cls: String(b.className), bg: c, accent: (r > 170 && g > 100 && bl < 140)};
    })()""" % json.dumps(sel))


def drive(window, bridge):
    res = {}
    time.sleep(3)
    if not wait(window, "!!(window.__state && window.__state.booted)", 30, what="booted"):
        window.destroy(); return
    P("[check] version:", js(window, "document.querySelector('#verText').textContent"))
    js(window, "window.__errs=[]; window.addEventListener('error', e=>window.__errs.push(String(e.message||e))); window.addEventListener('unhandledrejection', e=>window.__errs.push('rej:'+String(e.reason)));")
    cred = json.load(open(os.path.join(ROOT, "selftest_cred.json"), encoding="utf-8"))
    pwd = cred.get("password") or ""
    user = cred.get("username", "waiseset")
    js(window, """(() => {
        document.querySelector('#loginUser').value = %s;
        document.querySelector('#loginPwd').value = %s;
        document.querySelector('#loginBtn').click();
    })()""" % (repr(user), repr(pwd)))
    if not wait(window, "window.__state.user === %s" % json.dumps(user), 120, what="login"):
        P("LOGIN_FAIL", js(window, "document.querySelector('#loginMsg').textContent"))
        window.destroy(); return
    res["login"] = True
    wait(window, "window.__state.favorites.length > 0", 20, what="favorites list")
    time.sleep(0.8)

    # ---- 1. 详情：已收藏按钮为黄色「已收藏」
    js(window, "window.__ui.openDetail('%s')" % FAKE_AID)
    ok = wait(window, "document.querySelector('#detail').classList.contains('open') && !!document.querySelector('#detailBody [data-dact=\"fav\"]')", 40, what="detail open")
    if not ok:
        P("DETAIL_FAIL", js(window, "window.__errs"))
        window.destroy(); return
    wait(window, "!!(window.__state.detail && window.__state.detail.is_fav !== undefined)", 30, what="detail loaded")
    time.sleep(0.4)
    P("[check] detail is_fav:", js(window, "window.__state.detail ? window.__state.detail.is_fav : null"),
      "downloaded:", js(window, "window.__state.detail ? window.__state.detail.downloaded : null"))
    fav = btn_info(window, '#detailBody [data-dact="fav"]')
    P("[check] fav btn:", fav)
    res["fav_yellow"] = bool(fav and fav["text"] == "已收藏" and "fav-on" in fav["cls"] and fav["accent"])
    # 非收藏按钮 = 普通颜色
    normal = btn_info(window, '#detailBody [data-dact="open"]')
    P("[check] normal btn:", normal)
    res["normal_not_yellow"] = bool(normal and not normal["accent"] and normal["text"] == "打开目录")
    # 详情下方不再有评论区
    P("[check] inline comments:", js(window, "({dc: document.querySelectorAll('#detailBody .dc-item, #detailBody #dComments, #detailBody .detail-comments').length, body: document.querySelectorAll('#detailBody .dc-item').length})"))
    res["inline_comments_gone"] = bool(js(window, "document.querySelectorAll('#detailBody .dc-item, #detailBody #dComments, #detailBody .detail-comments').length === 0"))
    shot("v172_detail")

    # ---- 2. 删除按钮出现
    has_del = bool(js(window, "!!document.querySelector('#detailBody [data-dact=\"delete\"]')"))
    res["delete_btn_shown"] = has_del
    P("[check] delete button:", has_del)

    # ---- 3. 未收藏状态渲染：按钮显示「收藏」普通色（本地模拟状态，不改动账号收藏）
    js(window, "window.__state.detail.is_fav = false; window.__ui.updateDetailFav();")
    time.sleep(0.3)
    nf_btn = btn_info(window, '#detailBody [data-dact="fav"]')
    P("[check] unfav simulated btn:", nf_btn)
    res["unfav_normal"] = bool(nf_btn and nf_btn["text"] == "收藏" and "fav-on" not in nf_btn["cls"] and not nf_btn["accent"])
    js(window, "window.__state.detail.is_fav = true; window.__ui.updateDetailFav();")
    time.sleep(0.3)
    fav2 = btn_info(window, '#detailBody [data-dact="fav"]')
    res["fav_restore"] = bool(fav2 and fav2["text"] == "已收藏" and "fav-on" in fav2["cls"] and fav2["accent"])

    # 重新打开 1493118
    js(window, "window.__ui.openDetail('%s')" % FAKE_AID)
    wait(window, "window.__state.detail && String(window.__state.detail.id) === %s && document.querySelector('#detail').classList.contains('open')" % json.dumps(FAKE_AID), 30, what="reopen fake album")
    time.sleep(0.5)

    # ---- 4. 评论独立页
    js(window, "document.querySelector('#detailBody [data-dact=\"comments\"]').click()")
    ok = wait(window, "!document.querySelector('#commentsPage').classList.contains('hidden')", 8, what="comments page open")
    res["comments_page_open"] = bool(ok)
    ok = wait(window, "document.querySelectorAll('#cpageBody .dc-item').length > 0", 40, what="comments loaded")
    res["comments_loaded"] = bool(ok)
    time.sleep(0.6)
    P("[check] comments page:", js(window, "({sub: document.querySelector('#cpageSub').textContent, n: document.querySelectorAll('#cpageBody .dc-item').length, more: !!document.querySelector('#cpageBody #dcMore'), detailOpen: document.querySelector('#detail').classList.contains('open')})"))
    shot("v172_comments")
    n1 = js(window, "document.querySelectorAll('#cpageBody .dc-item').length") or 0
    if js(window, "!!document.querySelector('#cpageBody #dcMore')"):
        js(window, "document.querySelector('#cpageBody #dcMore').click()")
        ok = wait(window, "document.querySelectorAll('#cpageBody .dc-item').length > %d" % n1, 40, what="comments load more")
        res["comments_more"] = bool(ok)
    else:
        res["comments_more"] = True
    # Esc 先关评论页（详情仍在），再关详情
    js(window, "document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))")
    ok = wait(window, "document.querySelector('#commentsPage').classList.contains('hidden')", 5, what="Esc closes comments page")
    res["esc_comments"] = bool(ok and js(window, "document.querySelector('#detail').classList.contains('open')"))
    js(window, "document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))")
    ok = wait(window, "!document.querySelector('#detail').classList.contains('open')", 5, what="Esc closes detail")
    res["esc_detail"] = bool(ok)
    time.sleep(0.3)

    # ---- 5. 删除本地：取消 → 保留；确定 → 删除
    js(window, "window.__ui.openDetail('%s')" % FAKE_AID)
    wait(window, "document.querySelector('#detail').classList.contains('open') && !!document.querySelector('#detailBody [data-dact=\"delete\"]')", 30, what="detail with delete button")
    time.sleep(0.4)
    js(window, "document.querySelector('#detailBody [data-dact=\"delete\"]').click()")
    ok = wait(window, "!document.querySelector('#modalAsk').classList.contains('hidden')", 6, what="ask modal open")
    res["ask_open"] = bool(ok)
    time.sleep(0.4)
    P("[check] ask:", js(window, "({title: document.querySelector('#askTitle').textContent, msg: document.querySelector('#askMsg').textContent.slice(0, 90), ok: document.querySelector('#askOk').textContent})"))
    shot("v172_delete_confirm")
    js(window, "document.querySelector('#askCancel').click()")
    ok = wait(window, "document.querySelector('#modalAsk').classList.contains('hidden')", 4, what="ask cancel closes")
    time.sleep(0.5)
    res["cancel_keeps"] = bool(ok and os.path.isdir(FAKE_DIR) and FAKE_AID in jm_web.core.load_records())
    P("[check] after cancel: dir exists=%s record=%s" % (os.path.isdir(FAKE_DIR), FAKE_AID in jm_web.core.load_records()))

    js(window, "document.querySelector('#detailBody [data-dact=\"delete\"]').click()")
    wait(window, "!document.querySelector('#modalAsk').classList.contains('hidden')", 6, what="ask modal open again")
    time.sleep(0.3)
    js(window, "document.querySelector('#askOk').click()")
    t0 = time.time()
    ok = wait(window, "!document.querySelector('#detailBody [data-dact=\"delete\"]') && !!document.querySelector('#detailBody .badge.warn')", 20, what="deleted state in detail")
    res["deleted_state"] = bool(ok)
    time.sleep(0.8)
    P("[check] after delete: dir exists=%s record=%s toast=%s" % (os.path.isdir(FAKE_DIR), FAKE_AID in jm_web.core.load_records(),
      js(window, "document.querySelector('#toast') ? document.querySelector('#toast').textContent : ''")))
    res["dir_removed"] = not os.path.isdir(FAKE_DIR)
    res["record_removed"] = FAKE_AID not in jm_web.core.load_records()
    res["state_records_removed"] = bool(js(window, "!window.__state.recordIds.has('%s') && (!window.__state.records || !window.__state.records.some(x=>String(x.id)==='%s'))" % (FAKE_AID, FAKE_AID)))
    P("[check] detail now:", js(window, "({badge: (document.querySelector('#detailBody .badge')||{}).textContent, favBtn: (document.querySelector('#detailBody [data-dact=\"fav\"]')||{}).textContent})"))
    shot("v172_deleted")

    # 已删除（未下载）后点「打开目录」→ 应提示目录不存在
    js(window, "document.querySelector('#detailBody [data-dact=\"open\"]').click()")
    ok = wait(window, "document.querySelector('#toast') && document.querySelector('#toast').textContent.indexOf('目录不存在') >= 0", 6, what="open-path missing toast")
    res["open_missing_toast"] = bool(ok)

    # Esc 关详情，再开下载记录确认记录已无 1493118
    js(window, "document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}))")
    wait(window, "!document.querySelector('#detail').classList.contains('open')", 5, what="detail closed after delete")
    js(window, "document.querySelector('#openRecords').click()")
    time.sleep(0.8)
    rec_rows = js(window, "[...document.querySelectorAll('#recBody tr.rec-row')].map(r=>r.dataset.id)")
    P("[check] record rows:", rec_rows)
    res["records_updated"] = (FAKE_AID not in (rec_rows or []))
    js(window, "document.querySelector('#modalRecords [data-close=\"modalRecords\"]').click()")
    time.sleep(0.3)

    P("[check] errs:", js(window, "window.__errs"))
    P("RESULT", json.dumps(res, ensure_ascii=False))
    P("ALL_OK", all(bool(v) for v in res.values()))
    P("UI_V172_DONE")
    time.sleep(0.8)
    window.destroy()


FAKE_DIR = ""


def main():
    global FAKE_DIR
    rp = os.path.join(ROOT, "records.json")
    bak = os.path.join(ROOT, "tools", "_records_backup_v172.json")
    had = os.path.exists(rp)
    if had:
        shutil.copyfile(rp, bak)
    cfgbak = None
    cfgp = os.path.join(ROOT, "config.json")
    if os.path.exists(cfgp):
        cfgbak = open(cfgp, encoding="utf-8").read()
    # 造一个假的本地下载：tmp_v172_out/测试漫画/*.png + records.json 记录
    FAKE_DIR = os.path.join(ROOT, "tmp_v172_out", "测试漫画")
    shutil.rmtree(os.path.join(ROOT, "tmp_v172_out"), ignore_errors=True)
    os.makedirs(FAKE_DIR, exist_ok=True)
    for i in range(1, 4):
        open(os.path.join(FAKE_DIR, "%05d.png" % i), "wb").write(b"\x89PNG\r\n\x1a\n" + b"0" * 60)
    recs = jm_web.core.load_records() if had else {}
    recs[FAKE_AID] = {"id": FAKE_AID, "title": "测试漫画（删除本地演示）", "dir": FAKE_DIR,
                      "chapters": 1, "images": 3, "ts": "2027-01-02 20:00:00", "user": "waiseset", "note": ""}
    jm_web.core.save_records(recs)

    bridge = jm_web.Bridge()
    bridge.cfg["out_dir"] = os.path.join(ROOT, "tmp_v172_out")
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
        try:
            if had:
                shutil.copyfile(bak, rp); os.remove(bak)
            elif os.path.exists(rp):
                os.remove(rp)
        except Exception as e:
            print("restore records fail", e)
        shutil.rmtree(os.path.join(ROOT, "tmp_v172_out"), ignore_errors=True)
        if cfgbak is not None:
            try:
                open(cfgp, "w", encoding="utf-8").write(cfgbak)
            except Exception as e:
                print("restore config fail", e)
        with open(os.path.join(HERE, "ui_v172_check.log"), "w", encoding="utf-8") as f:
            f.write("\n".join(LOG))


if __name__ == "__main__":
    main()
