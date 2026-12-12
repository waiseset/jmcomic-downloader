# -*- coding: utf-8 -*-
"""诊断：收藏分页重复的分布形态 + 收藏夹列表。"""
import io, json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import jm_gui as g

out = []
cred = json.load(io.open(os.path.join(g.app_dir(), "selftest_cred.json"), encoding="utf-8"))
opt = g.build_option(cred["username"], cred["password"], os.path.join(g.app_dir(), "dist", "downloads"))
opt.login_with_option_auth(force=True)
cli = opt.new_jm_client()

p1, cli = g.fetch_favorites_page(opt, cli, 1)
out.append(f"total={p1.total} page_count={p1.page_count} page_size={p1.page_size}")
out.append("folder_list=" + repr(getattr(p1, "folder_list", None)))

seen, seq = {}, []
for pno in range(1, p1.page_count + 1):
    for attempt in range(3):
        try:
            pg, cli = g.fetch_favorites_page(opt, cli, pno)
            break
        except Exception as e:
            out.append(f"page {pno} try{attempt} FAIL {str(e)[:60]}")
            time.sleep(1)
    else:
        out.append(f"page {pno} give up")
        continue
    ids = [str(a) for a, _ in pg.content]
    new = [a for a in ids if a not in seen]
    dup = [a for a in ids if a in seen]
    for a in new:
        seen[a] = pno
    seq.append((pno, len(ids), ids[0] if ids else "-", ids[-1] if ids else "-", len(new), len(dup)))
    out.append(f"p{pno:>2} n={len(ids):>2} first={ids[0] if ids else '-'} last={ids[-1] if ids else '-'} new={len(new)} dup={len(dup)}" +
               (f" dupids={dup[:3]}" if dup else ""))

out.append(f"unique={len(seen)} total={p1.total} missing={p1.total - len(seen)}")
io.open(os.path.join(g.app_dir(), "tools", "_favdiag.txt"), "w", encoding="utf-8").write("\n".join(out))
print("done", len(seen), p1.total)
