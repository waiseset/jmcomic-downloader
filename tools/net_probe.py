# -*- coding: utf-8 -*-
"""探查当前环境的网络线路：直连 / 系统代理 / 各 API 与图床域名 / DoH / 反代域名 / RESOLVE。"""
import io
import os
import sys
import time
import json
import urllib.request

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

from curl_cffi import requests as cr, CurlOpt, CurlHttpVersion

PROXY = None
try:
    p = urllib.request.getproxies()
    PROXY = p.get("http") or p.get("https")
except Exception as e:
    print("getproxies err", e)
print("SYSTEM_PROXY", PROXY)


def run(label, fn):
    t0 = time.time()
    try:
        r = fn()
        print("%-44s %6.0fms  %s" % (label, (time.time() - t0) * 1000, r[:110]))
    except Exception as e:
        print("%-44s %6.0fms  ERR %s: %s" % (label, (time.time() - t0) * 1000, type(e).__name__, str(e)[:90]))


API_HOSTS = ["www.cdnbtd.cc", "www.cdnutc.cc", "www.cdngwc.net", "www.cdngwc.club",
             "www.cdnbtd.net", "www.cdnutc.club", "jm2-api.jpacg.cc"]
IMG_HOSTS = ["cdn-msp.jmapiproxy1.cc", "cdn-msp.jmapiproxy3.cc", "cdn-msp.jmapinodeudzn.net",
             "cdn-msp.jmdanjonproxy.xyz", "cdn-msp3.jmapiproxy3.cc", "jm2-img.jpacg.cc"]

for mode in ("direct", "system"):
    proxies = None
    if mode == "system":
        if not PROXY:
            print("NO SYSTEM PROXY, skip")
            break
        proxies = {"http": "http://" + PROXY if "://" not in PROXY else PROXY,
                   "https": "http://" + PROXY if "://" not in PROXY else PROXY}
    print("\n==== mode=%s ====" % mode)
    for h in API_HOSTS:
        def f(h=h, proxies=proxies):
            s = cr.Session(impersonate="chrome", proxies=proxies, timeout=6)
            try:
                r = s.get("https://%s/latest/?page=0" % h, timeout=6)
                return "%s len=%s" % (r.status_code, len(r.content))
            finally:
                s.close()
        run("API " + h, f)

    for h in IMG_HOSTS:
        def f(h=h, proxies=proxies):
            s = cr.Session(impersonate="chrome", proxies=proxies, timeout=10)
            try:
                r = s.get("https://%s/media/albums/1493118_3x4.jpg" % h, timeout=10)
                return "%s len=%s ct=%s" % (r.status_code, len(r.content), r.headers.get("content-type"))
            finally:
                s.close()
        run("IMG " + h, f)

# DoH
print("\n==== DoH ====")
for doh in ["https://parse.jpacg.cc/parse", "https://doh.pub/dns-query", "https://cloudflare-dns.com/dns-query"]:
    for host in ["www.cdngwc.net", "cdn-msp.jmapiproxy1.cc"]:
        def f(doh=doh, host=host):
            s = cr.Session(impersonate="chrome", timeout=6)
            try:
                r = s.get(doh, params={"name": host, "type": "A"}, headers={"accept": "application/dns-json"}, timeout=6)
                j = r.json()
                ips = [a.get("data") for a in j.get("Answer", []) if a.get("type") == 1]
                return "%s ips=%s" % (r.status_code, ips[:4])
            finally:
                s.close()
        run("DOH %s %s" % (doh.split("/")[2], host), f)
