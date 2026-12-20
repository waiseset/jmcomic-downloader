import asyncio, json, os, tempfile, time, statistics, traceback
from urllib.parse import urlparse
from jmcomic import JmOption, JmAsyncDownloader

def build_opt(out, it=48, pt=8):
    return JmOption.construct({
        "dir_rule": {"base_dir": out, "rule": "Bd_Aid_Pindex"},
        "download": {"cache": True,
                     "image": {"decode": True, "suffix": ".png"},
                     "threading": {"image": it, "photo": pt},
                     "threading_batch_count": 5},
        "client": {"impl": "api", "postman": {"type": "curl_cffi"}},
        "auth": CRED,
    })

CRED = json.load(open("selftest_cred.json", encoding="utf-8"))
fetch_t, dec_t, urls = [], [], []

class Timed(JmAsyncDownloader):
    async def download_album(self, album_id):
        orig_get = self.client.get_jm_image
        async def wrapped_get(url):
            t0 = time.perf_counter()
            try:
                r = await orig_get(url)
                fetch_t.append(time.perf_counter() - t0)
                urls.append(url)
                return r
            except Exception as e:
                fetch_t.append(time.perf_counter() - t0)
                raise
        self.client.get_jm_image = wrapped_get
        orig_run = self._run_in_decode_pool
        async def wrapped_run(func, *a, **kw):
            t0 = time.perf_counter()
            try:
                return await orig_run(func, *a, **kw)
            finally:
                dec_t.append(time.perf_counter() - t0)
        self._run_in_decode_pool = wrapped_run
        return await super().download_album(album_id)

async def main():
    out = tempfile.mkdtemp(prefix="jm_bench_")
    opt = build_opt(out)
    await opt.login_with_option_auth_async()
    aid = os.environ.get("AID", "1493118")
    t0 = time.perf_counter()
    try:
        res = await opt.download_album_async(aid, downloader=Timed, login=False)
        ok = True
    except Exception as e:
        ok = False
        print("ERR", type(e).__name__, e)
        traceback.print_exc()
    total = time.perf_counter() - t0
    print(f"album={aid} ok={ok} total={total:.2f}s fetch_n={len(fetch_t)} decode_n={len(dec_t)}")
    if fetch_t:
        print(f"fetch avg={statistics.mean(fetch_t):.3f}s p50={statistics.median(fetch_t):.3f}s p90={sorted(fetch_t)[int(len(fetch_t)*0.9)-1]:.3f}s max={max(fetch_t):.3f}s sum={sum(fetch_t):.1f}s")
    if dec_t:
        print(f"decode avg={statistics.mean(dec_t):.3f}s p50={statistics.median(dec_t):.3f}s p90={sorted(dec_t)[int(len(dec_t)*0.9)-1]:.3f}s max={max(dec_t):.3f}s sum={sum(dec_t):.1f}s")
    print("domains:", {urlparse(u).netloc for u in urls[:5]})
    json.dump({"urls": urls, "fetch": fetch_t, "decode": dec_t, "total": total, "out": out},
              open("tools/_speed.json", "w", encoding="utf-8"))

asyncio.run(main())
