import asyncio, json, os, tempfile, time, traceback
from jmcomic import JmOption, JmAsyncDownloader

CRED = json.load(open("selftest_cred.json", encoding="utf-8"))
T0 = time.perf_counter()
def ts(): return round(time.perf_counter()-T0, 2)
inflight = 0; peak = 0
events = []

class Timed(JmAsyncDownloader):
    async def download_album(self, album_id):
        orig_get = self.client.get_jm_image
        async def wrapped_get(url):
            global inflight, peak
            inflight += 1; peak = max(peak, inflight)
            t=time.perf_counter()
            try:
                r = await orig_get(url)
                events.append(("img_ok", ts(), url.rsplit("/",1)[-1], round(time.perf_counter()-t,2), inflight))
                return r
            except Exception as e:
                events.append(("img_err", ts(), url.rsplit("/",1)[-1], round(time.perf_counter()-t,2), inflight))
                raise
            finally:
                inflight -= 1
        self.client.get_jm_image = wrapped_get
        for name in ("get_album_detail", "check_photo"):
            orig = getattr(self.client, name)
            async def w(*a, _orig=orig, _name=name, **kw):
                t=time.perf_counter(); print(ts(), "API", _name, "start", flush=True)
                try:
                    r = await _orig(*a, **kw)
                    print(ts(), "API", _name, "done", round(time.perf_counter()-t,2), flush=True)
                    return r
                except Exception as e:
                    print(ts(), "API", _name, "ERR", type(e).__name__, e, flush=True); raise
            setattr(self.client, name, w)
        return await super().download_album(album_id)

async def main():
    out = tempfile.mkdtemp(prefix="jm_bench2_")
    opt = JmOption.construct({
        "dir_rule": {"base_dir": out, "rule": "Bd_Aid_Pindex"},
        "download": {"cache": True, "image": {"decode": True, "suffix": ".png"},
                     "threading": {"image": 48, "photo": 8}, "threading_batch_count": 5},
        "client": {"impl": "api", "postman": {"type": "curl_cffi"}},
        "auth": CRED,
    })
    print(ts(), "login start", flush=True)
    await opt.login_with_option_auth_async()
    print(ts(), "login done", flush=True)
    aid = os.environ.get("AID", "1493118")
    t0 = time.perf_counter()
    try:
        await opt.download_album_async(aid, downloader=Timed, login=False)
        ok = True
    except Exception as e:
        ok = False; print("ERR", type(e).__name__, e); traceback.print_exc()
    print(ts(), f"album={aid} ok={ok} dur={time.perf_counter()-t0:.2f}s peak_inflight={peak} imgs={len(events)}")
    ok_ev = [e for e in events if e[0]=="img_ok"]
    if ok_ev:
        print("first img ok at", ok_ev[0][1], "last at", ok_ev[-1][1])
        print("fetch avg", round(sum(e[3] for e in ok_ev)/len(ok_ev),2))
    print("out", out)
asyncio.run(main())
