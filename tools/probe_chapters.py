# -*- coding: utf-8 -*-
"""找多话相册：从 favorites.json 里抽查 episode 数与页数。"""
import os
import sys
import json

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import jm_gui as G

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LOG = os.path.join(HERE, "_chapters.log")


def main():
    cred = json.load(open(os.path.join(ROOT, "selftest_cred.json"), encoding="utf-8"))
    favs = json.load(open(os.path.join(ROOT, "favorites.json"), encoding="utf-8"))
    items = favs if isinstance(favs, list) else favs.get("items", [])
    option = G.build_option(cred["username"], cred["password"], os.path.join(HERE, "_probe_out"),
                            suffix=".png", image_threads=8, photo_threads=2)
    option.login_with_option_auth(force=True)
    client = option.new_jm_client()
    lines = []
    multi = []
    for it in items[:60]:
        aid = it["album_id"]
        try:
            a = client.get_album_detail(aid)
            line = f"{aid}\tep={len(a.episode_list)}\tpages={a.page_count}\t{a.name[:40]}"
            lines.append(line)
            if len(a.episode_list) > 1:
                multi.append((aid, len(a.episode_list), a.page_count, a.name[:40]))
        except Exception as e:
            lines.append(f"{aid}\tERR\t{type(e).__name__}: {e}")
    lines.append("=== multi:")
    for m in multi:
        lines.append(str(m))
    open(LOG, "w", encoding="utf-8").write("\n".join(lines))
    print("done", len(multi))


if __name__ == "__main__":
    main()
