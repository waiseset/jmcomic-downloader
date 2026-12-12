# -*- coding: utf-8 -*-
"""对比：同步单部下载 vs 异步单部 vs 异步多部并发。

用法: python bench_async.py [sync|async|async3|all]
日志写入 bench_result.txt（UTF-8，避免控制台 GBK 乱码）。
"""
import asyncio
import os
import shutil
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

LOG = []


def say(msg):
    LOG.append(str(msg))
    print(msg, flush=True)


def app_dir():
    return os.path.dirname(os.path.abspath(__file__))


def count_images(dirpath):
    n = 0
    for root, _dirs, files in os.walk(dirpath):
        n += sum(1 for f in files if f.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".gif")))
    return n


def build_option(user, pwd, out_dir, image=16, photo=3):
    from jmcomic import JmOption
    return JmOption.construct({
        "dir_rule": {"base_dir": out_dir, "rule": "Bd_Aid"},
        "download": {
            "cache": True,
            "image": {"decode": True, "suffix": ".png"},
            "threading": {"image": int(image), "photo": int(photo)},
            "threading_batch_count": 5,
        },
        "client": {"impl": "api", "postman": {"type": "curl_cffi"}},
        "auth": {"username": user, "password": pwd},
    })


def creds():
    import json
    p = os.path.join(app_dir(), "selftest_cred.json")
    with open(p, encoding="utf-8") as f:
        d = json.load(f)
    return d.get("username") or d.get("user"), d.get("password")


def run_sync(album_ids, out, image=16, photo=3):
    user, pwd = creds()
    t0 = time.time()
    opt = build_option(user, pwd, out, image, photo)
    opt.login_with_option_auth(force=True)
    for aid in album_ids:
        opt.download_album(aid)
    dt = time.time() - t0
    total = sum(count_images(os.path.join(out, str(a))) for a in album_ids)
    return dt, total


class CountingDownloader:
    pass


def make_counting_downloader(queue_sink):
    from jmcomic.jm_async_downloader import JmAsyncDownloader

    class Counting(JmAsyncDownloader):
        async def after_image(self, image, img_save_path):
            await super().after_image(image, img_save_path)
            if queue_sink is not None:
                queue_sink(1)

    return Counting


async def run_async(album_ids, out, image=24, photo=4, album_workers=1, counter=None):
    user, pwd = creds()
    opt = build_option(user, pwd, out, image, photo)
    await opt.login_with_option_auth_async()
    sem = asyncio.Semaphore(album_workers)
    dler_cls = make_counting_downloader(counter)
    errs = []

    async def one(aid):
        async with sem:
            try:
                await opt.download_album_async(aid, downloader=dler_cls, login=False,
                                               check_exception=False)
            except Exception as e:
                errs.append((aid, f"{type(e).__name__}: {e}"))

    t0 = time.time()
    await asyncio.gather(*[one(a) for a in album_ids])
    dt = time.time() - t0
    total = sum(count_images(os.path.join(out, str(a))) for a in album_ids)
    return dt, total, errs


def main():
    mode = (sys.argv[1] if len(sys.argv) > 1 else "all").lower()
    base = os.path.join(app_dir(), "bench")
    # 三组测试素材（均为收藏里的短篇/单本）
    A = ["132315"]                     # 88 张
    B = ["1493118"]                    # 43 张
    C = ["132315", "1493118", "1493059"]
    try:
        if mode in ("sync", "all"):
            d = os.path.join(base, "sync")
            shutil.rmtree(d, ignore_errors=True)
            dt, n = run_sync(A, d)
            say(f"SYNC  1 部 132315: {dt:.1f}s, {n} 张, {n / dt:.2f} 张/秒")
        if mode in ("async", "all"):
            d = os.path.join(base, "async")
            shutil.rmtree(d, ignore_errors=True)
            dt, n, errs = asyncio.run(run_async(A, d, image=24, photo=4, album_workers=1))
            say(f"ASYNC 1 部 132315: {dt:.1f}s, {n} 张, {n / dt:.2f} 张/秒, errs={errs}")
            d = os.path.join(base, "async_b")
            shutil.rmtree(d, ignore_errors=True)
            dt, n, errs = asyncio.run(run_async(B, d, image=24, photo=4, album_workers=1))
            say(f"ASYNC 1 部 1493118: {dt:.1f}s, {n} 张, {n / dt:.2f} 张/秒, errs={errs}")
        if mode in ("async3", "all"):
            d = os.path.join(base, "async3")
            shutil.rmtree(d, ignore_errors=True)
            dt, n, errs = asyncio.run(run_async(C, d, image=24, photo=4, album_workers=3))
            say(f"ASYNC 3 部并发(132315/1493118/1493059): {dt:.1f}s, {n} 张, {n / dt:.2f} 张/秒, errs={errs}")
        say("BENCH_DONE")
    except Exception:
        say("BENCH_FAIL\n" + traceback.format_exc())
    finally:
        with open(os.path.join(app_dir(), "bench_result.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(LOG))


if __name__ == "__main__":
    main()
