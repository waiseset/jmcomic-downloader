# -*- coding: utf-8 -*-
"""探测：album 章节数 + rule 'Bd_Atitle_Pindex' 的落盘结构（同步下载）。"""
import os
import sys
import json
import shutil
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import jm_gui as G

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "_probe_out")
AIDS = ["1493059", "132315"]
LOG = os.path.join(HERE, "_probe.log")
lines = []


def log(m):
    lines.append(str(m))


def main():
    cred = json.load(open(os.path.join(os.path.dirname(HERE), "selftest_cred.json"), encoding="utf-8"))
    user, pwd = cred["username"], cred["password"]
    shutil.rmtree(OUT, ignore_errors=True)
    os.makedirs(OUT, exist_ok=True)

    option = G.build_option(user, pwd, OUT, suffix=".png", image_threads=8, photo_threads=2)
    option.dir_rule.rule_dsl = "Bd_Atitle_Pindex"
    option.dir_rule.parser_list = option.dir_rule.get_rule_parser_list("Bd_Atitle_Pindex")
    option.login_with_option_auth(force=True)
    client = option.new_jm_client()
    for aid in AIDS:
        album = client.get_album_detail(aid)
        log(f"{aid}: name={album.name!r} episodes={len(album.episode_list)} page_count={album.page_count}")

    for aid in AIDS:
        try:
            res = option.download_album(aid)
            album = res.detail
            log(f"downloaded {aid} -> {album.name!r}")
            root = os.path.join(OUT, album.name)
            log(f"  root exists={os.path.isdir(root)}")
            for cur, dirs, files in os.walk(root):
                rel = os.path.relpath(cur, root)
                n_img = len([f for f in files if f.lower().endswith(G.IMG_EXTS)])
                log(f"    [{rel}] dirs={sorted(dirs)} imgs={n_img} files={sorted(files)[:3]}")
        except Exception:
            log(f"download {aid} failed:\n{traceback.format_exc(limit=3)}")


if __name__ == "__main__":
    try:
        main()
    finally:
        with open(LOG, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        print("written", LOG)
