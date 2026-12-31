# -*- coding: utf-8 -*-
"""把当前版本发布到 GitHub Release（token 来自 Windows 凭据管理器，不落盘）。"""
import json
import os
import subprocess
import sys
import time

import urllib.request

REPO = "waiseset/jmcomic-downloader"
VERSION = sys.argv[1] if len(sys.argv) > 1 else "1.4.1"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def token():
    r = subprocess.run(["git", "credential", "fill"], input="protocol=https\nhost=github.com\nusername=waiseset\n\n",
                       capture_output=True, text=True, cwd=ROOT)
    for line in r.stdout.splitlines():
        if line.startswith("password="):
            return line.split("=", 1)[1]
    raise SystemExit("no token")


TOKEN = token()


def api(method, path, data=None, headers=None, raw=False):
    h = {"Authorization": "token " + TOKEN, "Accept": "application/vnd.github+json",
         "User-Agent": "jmcomic-release"}
    if headers:
        h.update(headers)
    body = None
    if isinstance(data, dict):
        body = json.dumps(data).encode()
        h["Content-Type"] = "application/json"
    elif data is not None:
        body = data
    url = path if path.startswith("http") else "https://api.github.com" + path
    req = urllib.request.Request(url, data=body, headers=h, method=method)
    with urllib.request.urlopen(req, timeout=120) as r:
        payload = r.read()
        return json.loads(payload) if not raw else payload


notes = (
    f"## JMComic 收藏下载器 v{VERSION}\n\n"
    "性能优化版，修复 v1.4.0 卡顿与「未响应」：\n\n"
    "- 事件合批：工作线程不再直接调 `evaluate_js`，收藏/下载进度 70ms 合并一次\n"
    "- 封面缩略图 ≤320px，内存 + 磁盘双缓存，传输体积约降 10 倍\n"
    "- 宫格 / 列表分批渲染（每帧 120 / 300 条）\n"
    "- 勾选与收藏状态只做增量 DOM 更新；搜索输入防抖 160ms\n"
    "- 修复打包版启动时 pywebview 递归遍历 `Bridge` 导致的界面无响应（`Bridge.__dir__` 只暴露公开方法）\n\n"
    "实测（515 部收藏）：整表重建约 170ms，勾选 100 次约 23ms，键入防抖后渲染约 320ms。\n"
)

try:
    rel = api("POST", f"/repos/{REPO}/releases", {
        "tag_name": f"v{VERSION}",
        "name": f"v{VERSION} — 性能优化版",
        "body": notes,
        "draft": False,
        "prerelease": False,
    })
except Exception:
    rel = api("GET", f"/repos/{REPO}/releases/tags/v{VERSION}")
print("release id", rel["id"], rel["html_url"], flush=True)

assets = [
    (os.path.join(ROOT, "发布", f"JMComic收藏下载器_v{VERSION}.zip"),
     f"JMComicDownloader_v{VERSION}.zip"),
    (os.path.join(ROOT, "发布", "JMComic收藏下载器", "JMComicDownloader.exe"),
     "JMComicDownloader.exe"),
]
for path, name in assets:
    for attempt in range(6):
        try:
            with open(path, "rb") as f:
                data = f.read()
            up = api("POST",
                     f"https://uploads.github.com/repos/{REPO}/releases/{rel['id']}/assets?name={name}",
                     data, {"Content-Type": "application/octet-stream"})
            print("uploaded", name, up.get("state"), up.get("size"), flush=True)
            break
        except Exception as e:
            print("retry", name, attempt + 1, repr(e)[:160], flush=True)
            time.sleep(4)
    else:
        print("FAILED", name, flush=True)
print("RELEASE_DONE", rel["html_url"], flush=True)
