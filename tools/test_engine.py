# -*- coding: utf-8 -*-
"""直接验证 jm_gui 的异步下载引擎（不启动界面）。"""
import os
import queue
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jm_gui  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bench3")
LOG = []


def main():
    import json
    with open(os.path.join(jm_gui.app_dir(), "selftest_cred.json"), encoding="utf-8") as f:
        cred = json.load(f)
    cfg = jm_gui.load_config()
    cfg["out_dir"] = OUT
    cfg["album_workers"] = int(os.environ.get("AW", "4"))
    cfg["image_threads"] = int(os.environ.get("IT", "48"))
    cfg["photo_threads"] = int(os.environ.get("PT", "4"))
    cfg["skip_exist"] = False
    targets = [(a, "") for a in sys.argv[1:]] or [("132315", ""), ("1493118", ""), ("1493059", "")]
    q = queue.Queue()
    stop = __import__("threading").Event()
    t0 = time.time()
    try:
        jm_gui.run_download_batch(cred.get("username"), cred.get("password"), OUT, targets, cfg, q, stop)
    except Exception:
        LOG.append("ENGINE_FAIL\n" + traceback.format_exc())
    dt = time.time() - t0
    n = sum(jm_gui.count_images(os.path.join(OUT, aid)) for aid, _t in targets)
    LOG.append(f"albums={len(targets)} cfg=({cfg['album_workers']},{cfg['image_threads']},{cfg['photo_threads']}) "
               f"time={dt:.1f}s images={n} rate={n / dt:.2f} 张/秒")
    msgs = []
    while True:
        try:
            msgs.append(q.get_nowait())
        except queue.Empty:
            break
    for kind, payload in msgs:
        if kind in ("dl_done",):
            LOG.append(f"{kind} {payload}")
    LOG.append("ENGINE_DONE")
    with open(os.path.join(jm_gui.app_dir(), "engine_test.log"), "w", encoding="utf-8") as f:
        f.write("\n".join(LOG))


if __name__ == "__main__":
    main()
