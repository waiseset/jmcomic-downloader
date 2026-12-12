"""Download selected JMComic albums as PNG.

Usage:
  python jm_download.py 3,12,40-45        # 收藏列表序号
  python jm_download.py --id 1493118      # 相册ID
"""
import argparse
import json
import os
import re
import sys
import time

from jmcomic import JmOption

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "downloads")
FAV = os.path.join(BASE, "favorites.json")
USER = os.environ.get("JM_USER", "YOUR_JM_USER")
PWD = os.environ.get("JM_PWD", "YOUR_JM_PASSWORD")

LOG = os.path.join(BASE, "download.log")


def log(msg):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def build_option():
    option = JmOption.construct({
        "dir_rule": {"base_dir": OUT, "rule": "Bd_Aid"},
        "download": {
            "cache": True,
            "image": {"decode": True, "suffix": ".png"},
            "threading": {"image": 24, "photo": 3},
            "threading_batch_count": 5,
        },
        "client": {
            "impl": "api",
            "postman": {"type": "curl_cffi"},
        },
        "auth": {"username": USER, "password": PWD},
    })
    try:
        option.login_with_option_auth(force=True)
        log("登录成功")
    except Exception as e:
        log(f"登录失败（继续尝试下载）: {type(e).__name__}: {str(e)[:160]}")
    return option


def parse_selection(text):
    """'3,12,40-45' -> [3,12,40,...45]"""
    out = []
    for part in re.split(r"[,，\s]+", text.strip()):
        if not part:
            continue
        m = re.fullmatch(r"(\d+)\s*[-~]\s*(\d+)", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            out.extend(range(min(a, b), max(a, b) + 1))
        elif part.isdigit():
            out.append(int(part))
    seen, uniq = set(), []
    for x in out:
        if x not in seen:
            seen.add(x)
            uniq.append(x)
    return uniq


def resolve(option, indices, ids, use_all=False):
    """Return list of (label, album_id, title)."""
    with open(FAV, encoding="utf-8") as f:
        fav = json.load(f)["items"]

    targets = []
    if use_all:
        for i, it in enumerate(fav, 1):
            targets.append((str(i), it["album_id"], it["title"]))
    for idx in indices:
        if 1 <= idx <= len(fav):
            it = fav[idx - 1]
            targets.append((str(idx), it["album_id"], it["title"]))
        else:
            log(f"序号 {idx} 超出范围 1..{len(fav)}，跳过")
    by_id = {it["album_id"]: (str(i), it["title"]) for i, it in enumerate(fav, 1)}
    for aid in ids:
        label, title = by_id.get(str(aid), ("-", ""))
        targets.append((label, str(aid), title))

    seen, uniq = set(), []
    for t in targets:
        if t[1] not in seen:
            seen.add(t[1])
            uniq.append(t)
    return uniq


def count_png(dirpath):
    n = 0
    for root, _, files in os.walk(dirpath):
        n += sum(1 for f in files if f.lower().endswith(".png"))
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("selection", nargs="?", default="", help="序号，如 3,12,40-45")
    ap.add_argument("--id", dest="ids", default="", help="相册ID，逗号分隔")
    ap.add_argument("--all", action="store_true", help="下载全部收藏")
    ap.add_argument("--retry", type=int, default=3)
    args = ap.parse_args()

    os.makedirs(OUT, exist_ok=True)
    option = build_option()
    indices = parse_selection(args.selection) if args.selection else []
    ids = parse_selection(args.ids) if args.ids else []
    targets = resolve(option, indices, ids, args.all)
    if not targets:
        print("没有解析到任何目标")
        return 1

    log(f"开始下载 {len(targets)} 部 -> {OUT}")
    ok = fail = 0
    results = []
    for label, aid, title in targets:
        album_dir = os.path.join(OUT, aid)
        for attempt in range(1, args.retry + 1):
            try:
                log(f"[序号{label}] album {aid} 第{attempt}次尝试: {title[:60]}")
                album, downloader = option.download_album(aid)
                break
            except Exception as e:
                log(f"  失败: {type(e).__name__}: {str(e)[:200]}")
                time.sleep(2 * attempt)
        else:
            fail += 1
            results.append((label, aid, title, "FAILED", 0))
            continue
        n = count_png(album_dir)
        total = downloader.downloader_context.record_success_count if hasattr(downloader, "downloader_context") else n
        results.append((label, aid, title, "OK", n))
        if n > 0:
            ok += 1
        else:
            fail += 1
        log(f"  ✅ 完成，PNG 文件数={n}，目录={album_dir}")

    # 汇总
    lines = ["", "===== 下载汇总 ====="]
    for label, aid, title, status, n in results:
        lines.append(f"{status:6} 序号{label:>4}  {aid:>8}  PNG={n:<4}  {title[:70]}")
    lines.append(f"成功 {ok} 部，失败 {fail} 部，输出目录 {OUT}")
    with open(os.path.join(BASE, "download_report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    for l in lines:
        print(l, flush=True)
    return 0 if fail == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
