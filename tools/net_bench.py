# -*- coding: utf-8 -*-
"""测量网络层各项优化在真实相册上的收益：会话复用、系统代理、DoH RESOLVE、并发。"""
import asyncio
import io
import json
import os
import sys
import time
import urllib.request

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from curl_cffi import requests as cr, CurlOpt, CurlHttpVersion
import jmcomic
import jm_gui as core

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "tools", "_net_bench")
os.makedirs(OUT, exist_ok=True)
URLS_FILE = os.path.join(OUT, "urls.json")


def get_urls():
    if os.path.isfile(URLS_FILE):
        return json.load(open(URLS_FILE, encoding="utf-8"))
    cred = json.load(open(os.path.join(ROOT, "selftest_cred.json"), encoding="utf-8"))
    opt = core.build_option(cred["username"], cred["password"], OUT)
    cli = opt.new_jm_client()
    detail = cli.get_album_detail("1493118")
    pid = detail.episode_list[0][0]
    photo = cli.get_photo_detail(pid, fetch_album=False)
    urls = []
    for i in range(len(photo)):
        p = photo[i]
        urls.append(p.download_url)
    json.dump(urls, open(URLS_FILE, "w", encoding="utf-8"))
    return urls


def proxy_dict():
    try:
        p = urllib.request.getproxies()
        u = p.get("http") or p.get("https")
        if u:
            if "://" not in u:
                u = "http://" + u
            return {"http": u, "https": u}
    except Exception:
        pass
    return None


def doh_resolve(host, doh="https://doh.pub/dns-query"):
    s = cr.Session(impersonate="chrome", timeout=6)
    try:
        r = s.get(doh, params={"name": host, "type": "A"}, headers={"accept": "application/dns-json"}, timeout=6)
        j = r.json()
        return [a.get("data") for a in j.get("Answer", []) if a.get("type") == 1]
    finally:
        s.close()


async def fetch_all(urls, concurrency, session_kwargs, label):
    t0 = time.time()
    sem = asyncio.Semaphore(concurrency)
    s = cr.AsyncSession(**session_kwargs)
    sizes = 0
    ok = 0
    errs = {}

    async def one(u):
        nonlocal sizes, ok
        async with sem:
            try:
                r = await s.get(u, timeout=20)
                if r.status_code == 200 and len(r.content) > 1000:
                    sizes += len(r.content)
                    ok += 1
                else:
                    errs[str(r.status_code)] = errs.get(str(r.status_code), 0) + 1
            except Exception as e:
                k = type(e).__name__
                errs[k] = errs.get(k, 0) + 1

    await asyncio.gather(*[one(u) for u in urls])
    await s.close()
    dt = time.time() - t0
    print("%-34s conc=%-3s %5.2fs ok=%s/%s %.0fKB %.2f img/s  %s" % (
        label, concurrency, dt, ok, len(urls), sizes / 1024, ok / max(dt, 0.001), errs or ""))
    return dt


async def main():
    urls = get_urls()
    print("URLS", len(urls), urls[0])
    sysproxy = proxy_dict()
    print("SYSTEM PROXY", sysproxy)
    from urllib.parse import urlsplit
    host = urlsplit(urls[0]).hostname
    ips = doh_resolve(host)
    print("DOH", host, ips)
    n = 20
    sample = urls[:n]
    for conc in (8, 16, 32):
        await fetch_all(sample, conc, {"impersonate": "chrome", "discard_cookies": True}, "direct")
    if sysproxy:
        await fetch_all(sample, 16, {"impersonate": "chrome", "discard_cookies": True, "proxies": sysproxy}, "system-proxy")
        await fetch_all(sample, 32, {"impersonate": "chrome", "discard_cookies": True, "proxies": sysproxy}, "system-proxy")
    if ips:
        resolve = ["%s:443:%s" % (host, ",".join(ips))]
        try:
            await fetch_all(sample, 16, {"impersonate": "chrome", "discard_cookies": True,
                                          "curl_options": {CurlOpt.RESOLVE: resolve}}, "doh-resolve")
            print("RESOLVE OK")
        except Exception as e:
            print("RESOLVE FAIL", type(e).__name__, e)
        await fetch_all(sample, 16, {"impersonate": "chrome", "discard_cookies": True,
                                     "curl_options": {CurlOpt.HTTP_VERSION: CurlHttpVersion.V2_0}}, "http2")
    # API latency: fresh per request vs reused session vs reused session w/ proxy
    api = "https://www.cdnbtd.cc/latest/?page=0"
    t0 = time.time()
    for _ in range(5):
        s = cr.Session(impersonate="chrome", timeout=8)
        s.get(api, timeout=8)
        s.close()
    print("API fresh-per-req 5x: %.0fms avg" % ((time.time() - t0) * 1000 / 5))
    for label, kw in (("api session direct", {}), ("api session proxy", {"proxies": sysproxy} if sysproxy else None)):
        if kw is None:
            continue
        s = cr.Session(impersonate="chrome", timeout=8, **kw)
        s.get(api, timeout=8)
        t0 = time.time()
        for _ in range(5):
            s.get(api, timeout=8)
        print("%s 5x: %.0fms avg" % (label, (time.time() - t0) * 1000 / 5))
        s.close()


asyncio.run(main())
