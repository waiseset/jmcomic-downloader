# -*- coding: utf-8 -*-
"""扫描全部收藏，找出多话相册（episode_list > 1）。"""
import os
import sys
import json
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import jm_gui as G

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LOG = os.path.join(HERE, "_multi.log")


def main():
    cred = json.load(open(os.path.join(ROOT, "selftest_cred.json"), encoding="utf-8"))
    favs = json.load(open(os.path.join(ROOT, "favorites.json"), encoding="utf-8"))
    items = favs if isinstance(favs, list) else favs.get("items", [])
    option = G.build_option(cred["username"], cred["password"], os.path.join(HERE, "_probe_out"),
                            suffix=".png", image_threads=8, photo_threads=2)
    option.login_with_option_auth(force=True)

    clients = [option.new_jm_client() for _ in range(8)]
    ids = [it["album_id"] for it in items]
    multi, errs = [], 0

    def probe(i):
        aid = ids[i]
        cl = clients[i % len(clients)]
        for _ in range(3):
            try:
                a = cl.get_album_detail(aid)
                return (aid, len(a.episode_list), a.page_count, a.name[:50])
            except Exception:
                continue
        return (aid, -1, 0, "ERR")

    with ThreadPoolExecutor(max_workers=8) as ex:
        for r in ex.map(probe, range(len(ids))):
            if r[1] > 1:
                multi.append(r)
            elif r[1] < 0:
                errs += 1
    multi.sort(key=lambda x: x[2])
    lines = [f"total={len(ids)} multi={len(multi)} err={errs}", "=== multi (按页数升序):"]
    lines += [f"{a}\tep={e}\tpages={p}\t{n}" for a, e, p, n in multi[:40]]
    open(LOG, "w", encoding="utf-8").write("\n".join(lines))
    print("done multi=", len(multi))


if __name__ == "__main__":
    main()
