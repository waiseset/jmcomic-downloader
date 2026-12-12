# -*- coding: utf-8 -*-
"""并发参数调优：同一组 3 部，不同 (image_threads, photo_threads, album_workers)。"""
import asyncio
import os
import shutil
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bench_async import build_option, creds, count_images, app_dir  # noqa: E402

ALBUMS = ["132315", "1493118", "1493059"]
LOG = []


def say(m):
    LOG.append(str(m))
    print(m, flush=True)


async def run(album_ids, out, image, photo, workers):
    user, pwd = creds()
    opt = build_option(user, pwd, out, image, photo)
    await opt.login_with_option_auth_async()
    sem = asyncio.Semaphore(workers)
    errs = []

    async def one(aid):
        async with sem:
            try:
                await opt.download_album_async(aid, login=False, check_exception=False)
            except Exception as e:
                errs.append(f"{aid}:{type(e).__name__}")

    t0 = time.time()
    await asyncio.gather(*[one(a) for a in album_ids])
    dt = time.time() - t0
    n = sum(count_images(os.path.join(out, str(a))) for a in album_ids)
    return dt, n, errs


def main():
    base = os.path.join(app_dir(), "bench2")
    combos = [(24, 4, 3), (36, 6, 3), (48, 8, 6), (64, 10, 8)]
    for image, photo, workers in combos:
        d = os.path.join(base, f"i{image}_p{photo}_w{workers}")
        shutil.rmtree(d, ignore_errors=True)
        try:
            dt, n, errs = asyncio.run(run(ALBUMS, d, image, photo, workers))
            say(f"image={image:2d} photo={photo:2d} albums={workers}: {dt:5.1f}s {n:3d} 张 {n / dt:5.2f} 张/秒 errs={errs}")
        except Exception:
            say(f"image={image} photo={photo} albums={workers}: FAIL\n{traceback.format_exc(limit=4)}")
    say("TUNE_DONE")
    with open(os.path.join(app_dir(), "bench_tune.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(LOG))


if __name__ == "__main__":
    main()
