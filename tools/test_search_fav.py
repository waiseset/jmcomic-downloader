# -*- coding: utf-8 -*-
"""全网搜索 + 收藏/取消收藏 回归测试。

用法：
    python tools/test_search_fav.py          # 离线（不联网）
    python tools/test_search_fav.py --net    # 真实账号：搜索、加收藏、取消收藏（会复原）
"""
import io
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jm_gui import APP_VERSION, App, build_option, search_meta_to_album  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = [
    {"album_id": "132315", "title": "示例漫画 A（示例数据）", "author": "作者甲", "category": "同人"},
    {"album_id": "132316", "title": "示例漫画 B（示例数据）", "author": "作者乙", "category": "短篇"},
    {"album_id": "132317", "title": "示例漫画 C（示例数据）", "author": "作者丙", "category": "单本"},
]


def make_app():
    app = App()
    app.withdraw()
    app.offline_demo = True
    app._show_main()
    app._on_favorites([dict(x) for x in DEMO])
    return app


def offline():
    # 1) 元数据映射
    a = search_meta_to_album("1502290", {
        "name": "搜索结果 A", "author": "x", "category": {"id": 1, "title": "同人"},
        "tags": ["a", "b"], "is_favorite": False})
    b = search_meta_to_album("1502291", {
        "name": "搜索结果 B", "author": "y", "category": {"title": "短篇"},
        "tags": "c", "is_favorite": True})
    assert a["title"] == "搜索结果 A" and a["category"] == "同人" and a["tags"] == "a、b" \
        and a["is_fav"] is False, a
    assert b["is_fav"] is True and b["tags"] == "c", b
    print("meta_ok", a, b)

    app = make_app()
    # 2) 收藏列表有收藏列
    cols = app.tree["columns"]
    assert len(cols) == 7, cols
    assert app.tree.item("132315")["values"][5] == "★ 已收藏"

    # 3) 搜索结果显示，未收藏的画 ☆
    app._on_search_result("鬼灭", 1, [a, b], 120, 2)
    app.update()
    assert app.search_mode and len(app.view_items) == 2
    assert app.tree.item("1502290")["values"][5] == "☆ 未收藏"
    assert app.tree.item("1502291")["values"][5] == "★ 已收藏"
    assert "搜索「鬼灭」" in app.count_label["text"], app.count_label["text"]
    assert not app.back_btn.winfo_ismapped()
    print("search_ok", app.count_label["text"])

    # 4) 加收藏
    app._on_favorite_result([("1502290", True, "")])
    app.update()
    assert app.tree.item("1502290")["values"][5] == "★ 已收藏"
    assert any(x["album_id"] == "1502290" for x in app.fav_raw)
    assert app._is_fav("1502290") is True
    print("fav_add_ok")

    # 5) 详情侧栏按钮文案 + 状态行
    app._toggle_sidebar(True)
    app._show_detail("1502290")
    app.update()
    assert app.detail_fav_btn["text"] == "取消收藏", app.detail_fav_btn["text"]

    # 6) 取消收藏
    app._on_favorite_result([("1502290", False, "")])
    app.update()
    assert app.tree.item("1502290")["values"][5] == "☆ 未收藏"
    assert not any(x["album_id"] == "1502290" for x in app.fav_raw)
    assert app.detail_fav_btn["text"] == "收藏"
    print("fav_remove_ok")

    # 7) 退出搜索回到收藏列表
    app.exit_search()
    app.update()
    assert not app.search_mode
    assert [x[1]["album_id"] for x in app.view_items] == ["132315", "132316", "132317"]
    app.destroy()
    print("OFFLINE RESULT OK")


def net():
    cred_path = os.path.join(ROOT, "selftest_cred.json")
    cred = json.load(io.open(cred_path, encoding="utf-8"))
    user, pwd = cred["username"], cred["password"]
    out_dir = os.path.join(ROOT, "tools", "_search_fav_out")
    opt = build_option(user, pwd, out_dir)
    t0 = time.time()
    ok = opt.login_with_option_auth(force=True)
    print("login", ok, "%.1fs" % (time.time() - t0))
    assert ok, "登录失败"

    kw = "鬼灭"
    cli = opt.new_jm_client()
    pg = cli.search_site(kw, page=1)
    print("search kw=%s total=%s pages=%s items=%d" % (kw, pg.total, pg.page_count, len(pg.content)))
    items = [search_meta_to_album(aid, meta) for aid, meta in pg.content]
    assert items, "搜索无结果"
    pick = next((it for it in items if not it["is_fav"]), None)
    assert pick is not None, "第一页没有未收藏的条目"
    aid = pick["album_id"]
    print("pick", aid, pick["title"][:30], "is_fav=", pick["is_fav"])

    def fav_state(client, album_id):
        page = client.search_site(kw, page=1)
        for a, meta in page.content:
            if str(a) == str(album_id):
                return bool(meta.get("is_favorite"))
        raise AssertionError("搜索结果里找不到 " + str(album_id))

    state_before = favor = False
    favor = False
    try:
        resp = cli.toggle_favorite_album(aid)
        typ = resp.model_data.type
        print("toggle add ->", typ)
        assert typ == "add", typ
        favor = True
        time.sleep(1.5)
        now = fav_state(opt.new_jm_client(), aid)
        print("after add is_favorite=", now)
        assert now is True, "加收藏后搜索仍未标记为收藏"

        # App 级：搜索 → 收藏按钮 → 取消收藏按钮
        app = make_app()
        app.option = opt
        app.user = user
        app._on_search_result(kw, 1, items, pg.total, pg.page_count)
        app.update()
        app.toggle_favorite([aid])
        t0 = time.time()
        while app._fav_busy and time.time() - t0 < 40:
            app.update()
            time.sleep(0.1)
        app.update()
        assert not app._fav_busy, "收藏线程超时"
        print("app remove ->", app.tree.item(aid)["values"][5], "fav_raw=",
              any(x["album_id"] == aid for x in app.fav_raw))
        assert app._is_fav(aid) is False
        time.sleep(1.0)
        now = fav_state(opt.new_jm_client(), aid)
        print("after remove is_favorite=", now)
        assert now is False, "取消收藏后搜索仍标记为收藏"
        favor = False
        app.destroy()
    finally:
        if favor:
            print("cleanup: 再次取消收藏", aid)
            try:
                cli.toggle_favorite_album(aid)
            except Exception as e:
                print("cleanup failed:", e)
    print("NET RESULT OK")


if __name__ == "__main__":
    print("APP_VERSION", APP_VERSION)
    offline()
    if "--net" in sys.argv:
        net()
