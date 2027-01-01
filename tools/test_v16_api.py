# -*- coding: utf-8 -*-
"""v1.6.0 后端 API 实测：阅读进度 / 点赞 / 评论 / 详情 liked+progress。"""
import io, os, sys, time, json
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import jm_web

LOG = []
def P(*a):
    line = " ".join(str(x) for x in a)
    print(line)
    LOG.append(line)

b = jm_web.Bridge()
cred = json.load(open(os.path.join(ROOT, "selftest_cred.json"), encoding="utf-8"))
r = b.login(cred["username"], cred["password"], remember=False)
P("LOGIN", r.get("ok"), r.get("user"))

aid = "1493118"
# 进度：清掉旧记录后保存
r1 = b.progress_save(aid, 0, 7, 43, "测试进度")
P("SAVE1", r1.get("ok"), r1.get("progress", {}).get("page"))
r2 = b.progress_get(aid)
P("GET1", r2.get("progress", {}).get("page"), r2.get("progress", {}).get("total"))
r3 = b.progress_list()
P("LIST1", len(r3.get("items") or []), r3.get("items", [{}])[0].get("aid"))

# 评论
c = b.comments(aid, 1)
items = c.get("items") or []
P("COMMENTS", c.get("ok"), "total", c.get("total"), "n", len(items), "pages", c.get("pages"))
if items:
    P("CMT0", items[0]["user"], "|", items[0]["time"], "|", items[0]["content"][:40], "| replies", len(items[0]["replies"]))
c2 = b.comments(aid, 2)
P("COMMENTS2", c2.get("ok"), len(c2.get("items") or []), (c2.get("items") or [{}])[0].get("cid") != (items[0]["cid"] if items else None))

# 点赞
lk = b.like(aid)
P("LIKE", lk.get("ok"), lk.get("liked"), lk.get("msg"))
lk2 = b.like(aid)
P("LIKE_AGAIN", lk2.get("ok"), lk2.get("liked"))

# 详情带 liked/progress
d = b.detail(aid)
det = d.get("detail") or {}
P("DETAIL", d.get("ok"), det.get("liked"), det.get("likes"), "progress", (d.get("progress") or {}).get("page"), "comments", det.get("comments"))

# 观看章节带进度
w = b.watch_chapters(aid)
P("WATCHCH", w.get("ok"), w.get("local"), len(w.get("chapters") or []), "progress", (w.get("progress") or {}).get("page"))

# 校验写盘文件
for fn in ("reader_progress.json", "liked_albums.json"):
    p = os.path.join(ROOT, fn)
    P("FILE", fn, os.path.exists(p), os.path.getsize(p) if os.path.exists(p) else 0)

ok = (r.get("ok") and r1.get("ok") and r2.get("progress", {}).get("page") == 7 and c.get("ok") and c.get("total", 0) > 0
      and len(items) > 0 and lk.get("ok") and lk.get("liked") and det.get("liked") is True
      and (d.get("progress") or {}).get("page") == 7 and w.get("ok"))
P("RESULT", "OK" if ok else "FAIL")
io.open(os.path.join(ROOT, "tools", "test_v16_api.log"), "w", encoding="utf-8").write("\n".join(LOG))
sys.exit(0 if ok else 1)
