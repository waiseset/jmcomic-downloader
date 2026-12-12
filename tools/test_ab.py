# -*- coding: utf-8 -*-
"""A/B：同一时段对比「裸 bench 调用」与「jm_gui 引擎」。"""
import asyncio
import os
import queue
import shutil
import sys
import time
import threading
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jm_gui  # noqa: E402
from bench_async import build_option, creds, count_images  # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))
ALBUMS = ["132315", "1493118", "1493059"]
LOG = []


def say(m):
    LOG.append(str(m))
    print(m, flush=True)


async def raw_run(out, image, photo, workers):
    user, pwd = creds()
    opt = build_option(user, pwd, out, image, photo)
    await opt.login_with_option_auth_async()
    sem = asyncio.Semaphore(workers)

    async def one(aid):
        async with sem:
            await opt.download_album_async(aid, login=False, check_exception=False)

    t0 = time.time()
    await asyncio.gather(*[one(a) for a in ALBUMS])
    dt = time.time() - t0
    n = sum(count_images(os.path.join(out, a)) for a in ALBUMS)
    return dt, n


def main():
    try:
        # A: 裸调用，image=48/photo=8/workers=6（此前最快的组合）
        d = os.path.join(ROOT, "ab_raw")
        shutil.rmtree(d, ignore_errors=True)
        dt, n = asyncio.run(raw_run(d, 48, 8, 6))
        say(f"A raw image=48 photo=8 workers=6: {dt:.1f}s {n} 张 {n / dt:.2f}/s")

        # B: 引擎 AW=4 IT=48 PT=4
        d = os.path.join(ROOT, "ab_engine")
        shutil.rmtree(d, ignore_errors=True)
        cfg = {"out_dir": d, "album_workers": 4, "image_threads": 48, "photo_threads": 4,
               "skip_exist": False, "suffix": ".png"}
        user, pwd = creds()
        t0 = time.time()
        jm_gui.run_download_batch(user, pwd, d, [(a, "") for a in ALBUMS], cfg, queue.Queue(),
                                  threading.Event())
        dt = time.time() - t0
        n = sum(count_images(os.path.join(d, a)) for a in ALBUMS)
        say(f"B engine AW=4 IT=48 PT=4: {dt:.1f}s {n} 张 {n / dt:.2f}/s")

        # C: 裸调用，image=12/photo=4/workers=4（和引擎的内部参数一样）
        d = os.path.join(ROOT, "ab_raw12")
        shutil.rmtree(d, ignore_errors=True)
        dt, n = asyncio.run(raw_run(d, 12, 4, 4))
        say(f"C raw image=12 photo=4 workers=4: {dt:.1f}s {n} 张 {n / dt:.2f}/s")
        say("AB_DONE")
    except Exception:
        say("AB_FAIL\n" + traceback.format_exc())
    with open(os.path.join(ROOT, "ab_test.log"), "w", encoding="utf-8") as f:
        f.write("\n".join(LOG))


if __name__ == "__main__":
    main()
