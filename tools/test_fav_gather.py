# -*- coding: utf-8 -*-
"""回归：收藏完整性采集（缺页/短页/重复 → 顺序重扫补齐）+ 缓存并集。"""
import io, os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import jm_gui as g

LOG, ok = [], {}


def log(m):
    LOG.append(str(m))
    print(m, flush=True)


class FakePage:
    def __init__(self, content, total=None, page_size=20):
        self.content = content
        self.total = total or 0
        self.page_size = page_size


ALL = [str(900000 - i) for i in range(45)]        # 45 部，接口时间序（新→旧）
PAGE_SIZE = 20


def make_page(pno, ids):
    chunk = ids[(pno - 1) * PAGE_SIZE: pno * PAGE_SIZE]
    return FakePage([(a, {"name": "标题" + a, "author": "作者", "category": {"title": "同人"}})
                     for a in chunk], total=len(ids), page_size=PAGE_SIZE)


class Flaky:
    """第一轮：第 2 页超时、第 3 页只给半页（模拟接口抖动/分页位移）。"""

    def __init__(self):
        self.calls = []

    def __call__(self, pno, slot):
        self.calls.append(pno)
        if slot != 0 and pno == 2:                # 并发阶段第 2 页失败
            raise TimeoutError("timeout")
        ids = ALL
        if slot != 0 and pno == 3:                # 并发阶段第 3 页被截断
            return make_page(pno, ids[:25])
        return make_page(pno, ids)


flaky = Flaky()
pairs, info = g.gather_favorites(flaky, make_page(1, ALL), total=45, total_pages=3,
                                 workers=3, log=log)
got = [a for a, _ in pairs]
log(f"flaky info={info} got={len(got)}")
ok["flaky_complete"] = info["complete"] and got == ALL
ok["flaky_rescan_used"] = flaky.calls.count(2) >= 2 and flaky.calls.count(3) >= 2

# 分页位移：扫描期间收藏变化，第 2 页从上一页末尾重复一条（iid 冲突的老 bug 源头）
class Shift:
    def __call__(self, pno, slot):
        if pno == 2:
            return FakePage([(a, {"name": "标题" + a, "author": "作者",
                                  "category": {"title": "同人"}}) for a in ALL[19:39]],
                            total=len(ALL), page_size=PAGE_SIZE)
        if pno == 3:                              # 位移后尾页只剩 6 条
            return FakePage([(a, {"name": "标题" + a, "author": "作者",
                                  "category": {"title": "同人"}}) for a in ALL[39:45]],
                            total=len(ALL), page_size=PAGE_SIZE)
        return make_page(pno, ALL)


pairs2, info2 = g.gather_favorites(Shift(), make_page(1, ALL), total=45, total_pages=3, workers=1)
log(f"shift info={info2} got={len(pairs2)}")
ok["shift_complete"] = info2["complete"] and [a for a, _ in pairs2] == ALL

# 缓存并集：新数据缺了 2 部，用旧缓存补回，且新的在前
old = [{"album_id": a, "title": "旧" + a, "author": "", "category": ""} for a in ALL[40:]]
new = [{"album_id": a, "title": "新" + a, "author": "", "category": ""} for a in ALL[:43]]
merged, back = g.merge_favorites(old, new)
log(f"merge back={back} total={len(merged)} first={merged[0]['album_id']} last={merged[-1]['album_id']}")
ok["merge_backfill"] = back == 2 and len(merged) == 45 and merged[0]["album_id"] == ALL[0]
ok["merge_keeps_time_order"] = [m["album_id"] for m in merged[:43]] == ALL[:43]
ok["merge_no_dup"] = len({m["album_id"] for m in merged}) == 45

keys = ["flaky_complete", "flaky_rescan_used", "shift_complete",
        "merge_backfill", "merge_keeps_time_order", "merge_no_dup"]
result = all(bool(ok.get(k)) for k in keys)
log("RESULT " + ("OK" if result else "FAIL") + f" { {k: ok.get(k) for k in keys} }")
io.open(os.path.join(g.app_dir(), "tools", "test_fav_gather.log"), "w", encoding="utf-8").write("\n".join(LOG))
sys.exit(0 if result else 1)
