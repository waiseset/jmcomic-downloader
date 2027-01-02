# -*- coding: utf-8 -*-
"""
JMComic 收藏下载器（GUI 版）

功能：
  1. 启动后自行输入 JM 账号 / 密码登录（不预置任何账号，可多人使用，支持记住多个账号）
  2. 拉取当前账号的全部收藏，列表展示（序号 / 相册ID / 标题 / 作者 / 分类 / 状态）
  3. 支持搜索、分类过滤、勾选、按序号或相册ID批量下载
  4. 异步流水线下载引擎：多部并发 + 图片并发 + 章节并发，下载后统一转 PNG（可选 JPG / 原格式）
  5. 进度条 + 可折叠日志 + 停止按钮 + 导出列表

打包：
  python build_exe.py
"""
import os
import sys
import io
import json
import re
import time
import math
import base64
import shutil
import queue
import logging
import threading
import traceback
import asyncio

# ---------------------------------------------------------------- 基础环境适配
# PyInstaller --windowed 模式下 stdout/stderr 是 None，jmcomic 的日志会炸
if getattr(sys, "stdout", None) is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if getattr(sys, "stderr", None) is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

if sys.platform == "win32":
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from PIL import Image, ImageTk

import jmcomic
from jmcomic import JmOption
from jmcomic.jm_task_context import DownloadControl

import jm_net as net

APP_NAME = "JMComic 收藏下载器"
APP_VERSION = "1.3.9"

# 封面缩略图（列表封面视图 / 详情侧栏）尺寸
THUMB_SIZE = (132, 176)      # 3:4 封面缩略图
COVER_BIG = (208, 277)       # 侧栏大封面
CELL_W = 152
CELL_H = 224

SUFFIX_CHOICES = [
    ("PNG（推荐，无损转码）", ".png"),
    ("JPG（体积小，有损）", ".jpg"),
    ("保持原图格式", ""),
]

CATEGORY_ALL = "全部分类"

# ---------------------------------------------------------------- 主题（语义色）
# 所有界面颜色都从这里取，不在组件里写死色值；切换主题时整体换肤。
THEMES = {
    "light": {
        "bg": "#F3F5F8", "surface": "#FFFFFF", "surface2": "#EDF0F4",
        "surface3": "#E3E8EF", "text": "#1B2028", "muted": "#6B7280",
        "border": "#DCE1E8", "border_strong": "#B9C2CE", "accent": "#2F6BFF",
        "accent_fg": "#FFFFFF", "accent_soft": "#E6EEFF", "selected_bg": "#1F2937",
        "selected_fg": "#FFFFFF", "success": "#1F8A4C", "danger": "#C23B3B",
        "warn": "#A15C00", "hover": "#F7F9FC", "row_alt": "#FAFBFD",
    },
    "dark": {
        "bg": "#14161A", "surface": "#1D2026", "surface2": "#262A32",
        "surface3": "#2F343D", "text": "#E8EAED", "muted": "#9AA3AF",
        "border": "#333A44", "border_strong": "#4A5563", "accent": "#6EA8FF",
        "accent_fg": "#0E1726", "accent_soft": "#22314A", "selected_bg": "#E8EAED",
        "selected_fg": "#14161A", "success": "#58C08A", "danger": "#F07A7A",
        "warn": "#E0A84A", "hover": "#232730", "row_alt": "#22252B",
    },
    "moss": {
        "bg": "#EDF1EC", "surface": "#F8FAF7", "surface2": "#E4EAE2",
        "surface3": "#D9E1D7", "text": "#1E2A22", "muted": "#5E6F63",
        "border": "#CBD6C9", "border_strong": "#A9B9A7", "accent": "#3E7A55",
        "accent_fg": "#FFFFFF", "accent_soft": "#DCEBE0", "selected_bg": "#2F4A3A",
        "selected_fg": "#F4F8F4", "success": "#2E7D4F", "danger": "#B4473E",
        "warn": "#9A6A1E", "hover": "#F1F6EF", "row_alt": "#F4F8F2",
    },
}
THEME_ORDER = ["light", "dark", "moss"]
THEME_LABELS = {"light": "柔光", "dark": "石墨", "moss": "苔绿"}
THEME_DESCS = {
    "light": "柔和灰白 + 深色选中态，适合白天",
    "dark": "炭灰层次 + 浅色选中态，夜间不刺眼",
    "moss": "低饱和苔绿，长时间看不累",
}
FONT_BASE = ("Microsoft YaHei UI", 9)
FONT_BOLD = ("Microsoft YaHei UI", 9, "bold")
FONT_H1 = ("Microsoft YaHei UI", 13, "bold")
FONT_BRAND = ("Microsoft YaHei UI", 15, "bold")
FONT_TITLE = ("Microsoft YaHei UI", 18, "bold")
FONT_SMALL = ("Microsoft YaHei UI", 8)


def theme_colors(name):
    return dict(THEMES.get(name) or THEMES["light"])


# 收藏列表排序：JM 接口的 o=mr 就是「收藏时间」（新收藏在前，越往后越早），
# 其余模式都是在本机对这个顺序再做一次重排。
SORT_TIME_DESC = "收藏时间↓"
SORT_TIME_ASC = "收藏时间↑"
SORT_TITLE = "标题"
SORT_AUTHOR = "作者"
SORT_MODES = [SORT_TIME_DESC, SORT_TIME_ASC, SORT_TITLE, SORT_AUTHOR]


def sort_favorites(items, mode=SORT_TIME_DESC):
    """按显示模式排列收藏。

    收藏时间：接口返回顺序即收藏时间降序（新在前），所以 ↓ 原样、↑ 整体反转，
    这样「越往下越早」在默认模式下天然成立。
    """
    items = list(items or [])
    if mode == SORT_TIME_ASC:
        return list(reversed(items))
    if mode == SORT_TITLE:
        return sorted(items, key=lambda it: (it.get("title") or "").lower())
    if mode == SORT_AUTHOR:
        return sorted(items, key=lambda it: ((it.get("author") or "").lower(),
                                             (it.get("title") or "").lower()))
    return items                      # 收藏时间↓ = 接口顺序


def search_meta_to_album(aid, meta):
    """把 jmcomic 搜索结果 (album_id, meta) 转成界面条目（带收藏状态）。"""
    meta = meta or {}
    cat = meta.get("category")
    if isinstance(cat, dict):
        cat = cat.get("title") or ""
    tags = meta.get("tags")
    if isinstance(tags, (list, tuple)):
        tags = "、".join(str(t) for t in tags)
    return {
        "album_id": str(aid),
        "title": meta.get("name") or "",
        "author": meta.get("author") or "",
        "category": cat or "",
        "tags": tags or "",
        "is_fav": bool(meta.get("is_favorite")),
    }


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def config_path():
    p = os.path.join(app_dir(), "config.json")
    try:
        with open(os.path.join(app_dir(), ".write_test"), "w"):
            pass
        os.remove(os.path.join(app_dir(), ".write_test"))
        return p
    except Exception:
        d = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "JMComicDownloader")
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, "config.json")


def _mask(text):
    if not text:
        return ""
    key = b"jm-downloader-2025"
    raw = text.encode("utf-8")
    return base64.b64encode(bytes(b ^ key[i % len(key)] for i, b in enumerate(raw))).decode("ascii")


def _unmask(blob):
    if not blob:
        return ""
    try:
        key = b"jm-downloader-2025"
        raw = base64.b64decode(blob.encode("ascii"))
        return bytes(b ^ key[i % len(key)] for i, b in enumerate(raw)).decode("utf-8")
    except Exception:
        return ""


def _crash_dump(tag=""):
    """把当前异常栈写到 crash.log，便于「打不开」时排查。"""
    try:
        text = "".join(traceback.format_exception(*sys.exc_info()))
        with open(os.path.join(app_dir(), "crash.log"), "a", encoding="utf-8") as fh:
            fh.write("\n[%s] %s\n%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), tag, text))
    except Exception:
        pass


def default_config():
    return {
        "config_ver": 3,
        "accounts": [],
        "out_dir": os.path.join(app_dir(), "downloads"),
        "suffix": ".png",
        # 下载引擎：同时下载的漫画部数 / 全局图片并发 / 每部的章节并发
        "album_workers": 4,
        "image_threads": 64,
        "photo_threads": 8,
        "skip_exist": True,
        "fav_workers": 4,
        "cover_workers": 4,
        "view_mode": "list",
        "sort_mode": SORT_TIME_DESC,
        "theme": "light",
        "auto_checkin": True,
        "tray": True,
        "only_new": False,
        "last_user": "",
        # 网络（v1.7.0）：代理 / DoH / 自动测速优选线路
        "net_proxy_mode": "auto",
        "net_proxy_url": "",
        "net_doh": False,
        "net_doh_url": "https://doh.pub/dns-query",
        "net_timeout": 12,
        "net_auto_route": True,
    }


def load_config():
    """读配置；缺失/损坏/空文件时补齐默认值并写回，保证 config.json 始终可读。"""
    path = config_path()
    raw = {}
    if os.path.exists(path) and os.path.getsize(path) > 0:
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                raw = data
        except Exception:
            raw = {}
    cfg = default_config()
    cfg.update(raw)
    if not isinstance(cfg.get("accounts"), list):
        cfg["accounts"] = []
    # 配置迁移。注意：必须看「原始文件里的版本」，因为 cfg=default_config() 已经带上了新版本号。
    try:
        raw_ver = int(raw.get("config_ver") or 1)
    except Exception:
        raw_ver = 1
    try:
        ver = int(cfg.get("config_ver") or 1)
    except Exception:
        ver = 1
    if raw_ver <= 1:
        # v1.0 的串行参数（image 16 / photo 3）不再适用：升级到异步引擎默认值
        cfg["album_workers"] = 4
        cfg["image_threads"] = 64
        cfg["photo_threads"] = 8
        cfg["config_ver"] = 3
    elif ver < 3:
        # v1.1-v1.3.5 的迁移判断有 bug，旧默认 16/3 没被升级过；这里补一次。
        # 只改「仍是旧默认值」的配置，用户手动调过的并发数保持不动。
        if cfg.get("image_threads") in (16, 48) and cfg.get("photo_threads") in (3, 8):
            cfg["image_threads"] = 64
            cfg["photo_threads"] = 8
        cfg["config_ver"] = 3
    for k in ("album_workers", "image_threads", "photo_threads", "fav_workers"):
        try:
            cfg[k] = int(cfg[k])
        except Exception:
            cfg[k] = default_config()[k]
    if not os.path.exists(path) or os.path.getsize(path) == 0 or raw != cfg:
        save_config(cfg)
    try:
        net.configure(cfg, route_file=os.path.join(app_dir(), "net_route.json"))
        net.apply_cached_route()
    except Exception:
        pass
    return cfg


def save_config(cfg):
    try:
        with open(config_path(), "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    try:
        net.configure(cfg, route_file=os.path.join(app_dir(), "net_route.json"))
    except Exception:
        pass


# ------------------------------------------------------------------ 日志桥
class QueueLogHandler(logging.Handler):
    def __init__(self, q):
        super().__init__()
        self.q = q
        self.setFormatter(logging.Formatter("%(message)s"))

    def emit(self, record):
        try:
            self.q.put(("log", self.format(record)))
        except Exception:
            pass


# ------------------------------------------------------------------ 选择解析
def parse_selection(text):
    """'3,12,40-45' -> [3, 12, 40, ..., 45]"""
    out = []
    for part in re.split(r"[,，;；\s]+", (text or "").strip()):
        if not part:
            continue
        m = re.fullmatch(r"(\d+)\s*[-~至]\s*(\d+)", part)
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


IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")


def count_images(dirpath, exts=IMG_EXTS):
    n = 0
    if not dirpath or not os.path.isdir(dirpath):
        return 0
    for root, _dirs, files in os.walk(dirpath):
        n += sum(1 for f in files if f.lower().endswith(exts))
    return n


def album_has_images(dirpath):
    """只看第一层/第二层有没有图片，比全量统计快；用于判断是否已下载。"""
    if not os.path.isdir(dirpath):
        return False
    for root, dirs, files in os.walk(dirpath):
        if any(f.lower().endswith(IMG_EXTS) for f in files):
            return True
        if root.count(os.sep) - dirpath.count(os.sep) >= 1:
            dirs[:] = []
    return False


# ------------------------------------------------------------------ 封面 / 详情
COVERS_DIR = "covers"


def covers_dir():
    d = os.path.join(app_dir(), COVERS_DIR)
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return d


def cover_path(aid, size=""):
    return os.path.join(covers_dir(), f"{aid}{size or ''}.jpg")


def fetch_cover(client, aid, size="", tries=3):
    """下载封面到本地缓存（已存在则直接返回）；失败重试几次。"""
    p = cover_path(aid, size)
    if os.path.exists(p) and os.path.getsize(p) > 512:
        return p
    last = None
    for i in range(max(1, tries)):
        try:
            # 注意：jmcomic 按扩展名决定解码方式，临时文件也必须用 .jpg 后缀
            client.download_album_cover(str(aid), p, size)
            if os.path.exists(p) and os.path.getsize(p) > 512:
                return p
            last = RuntimeError("封面文件为空")
        except Exception as e:            # 图床节点随机，失败换一次再试
            last = e
            try:
                if os.path.exists(p) and os.path.getsize(p) <= 512:
                    os.remove(p)
            except Exception:
                pass
            time.sleep(0.4 * (i + 1))
    raise last or RuntimeError("封面下载失败")


def _join_list(value):
    if isinstance(value, (list, tuple)):
        return "、".join(str(x) for x in value if str(x).strip())
    return "" if value is None else str(value)


def album_detail_dict(detail):
    """把 jmcomic 的 JmAlbumDetail 压成 UI 用的字典。"""
    eps = getattr(detail, "episode_list", None) or []
    desc = (getattr(detail, "description", "") or "").strip()
    return {
        "id": str(getattr(detail, "album_id", "")),
        "name": getattr(detail, "name", "") or "",
        "authors": _join_list(getattr(detail, "authors", [])),
        "tags": _join_list(getattr(detail, "tags", [])),
        "works": _join_list(getattr(detail, "works", [])),
        "actors": _join_list(getattr(detail, "actors", [])),
        "pages": int(getattr(detail, "page_count", 0) or 0),
        "episodes": len(eps),
        "pub": _join_list(getattr(detail, "pub_date", "")),
        "updated": _join_list(getattr(detail, "update_date", "")),
        "likes": getattr(detail, "likes", 0),
        "views": getattr(detail, "views", 0),
        "comments": getattr(detail, "comment_count", 0),
        "desc": desc,
    }


# ------------------------------------------------------------------ 下载记录
RECORDS_FILE = "records.json"
ALBUM_MARK = ".jm_album.json"
_records_lock = threading.Lock()


def records_path():
    return os.path.join(app_dir(), RECORDS_FILE)


def load_records():
    """下载记录：{相册ID: {id,title,dir,chapters,images,ts,user}}，坏文件按空处理。"""
    path = records_path()
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        items = data.get("items") if isinstance(data, dict) else data
        recs = {}
        if isinstance(items, dict):
            for k, v in items.items():
                if isinstance(v, dict):
                    v.setdefault("id", str(k))
                    recs[str(k)] = v
        elif isinstance(items, list):
            for v in items:
                if isinstance(v, dict) and v.get("id"):
                    recs[str(v["id"])] = v
        return recs
    except Exception:
        return {}


def save_records(recs):
    path = records_path()
    tmp = path + ".tmp"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                       "items": recs}, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
        return True
    except Exception:
        return False


def add_record(aid, title="", dirpath="", chapters=0, images=0, user="", note=""):
    """写一条下载记录并立刻落盘，返回记录字典。"""
    rec = {
        "id": str(aid),
        "title": title or "",
        "dir": dirpath or "",
        "chapters": int(chapters or 0),
        "images": int(images or 0),
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "user": user or "",
        "note": note or "",
    }
    with _records_lock:
        recs = load_records()
        old = recs.get(rec["id"])
        if old:
            if not rec["dir"]:
                rec["dir"] = old.get("dir", "")
            if not rec["title"]:
                rec["title"] = old.get("title", "")
            if not rec["images"]:
                rec["images"] = int(old.get("images") or 0)
            if not rec["chapters"]:
                rec["chapters"] = int(old.get("chapters") or 0)
        recs[rec["id"]] = rec
        save_records(recs)
    return rec


def remove_records(ids):
    with _records_lock:
        recs = load_records()
        for i in ids:
            recs.pop(str(i), None)
        save_records(recs)
    return recs


# ------------------------------------------------------------------ 落地目录整理
def safe_dirname(name, fallback="未命名"):
    """把相册名清洗成合法的 Windows 目录名。"""
    s = str(name or "").strip()
    s = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", s)
    s = re.sub(r"\s+", " ", s).strip().strip(".")
    if not s:
        s = fallback
    if len(s) > 90:
        s = s[:90].rstrip()
    return s


def read_album_mark(dirpath):
    p = os.path.join(dirpath, ALBUM_MARK)
    if not os.path.isfile(p):
        return None
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def write_album_mark(dirpath, aid, title, chapters):
    p = os.path.join(dirpath, ALBUM_MARK)
    try:
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"album_id": str(aid), "title": title, "chapters": int(chapters),
                       "ts": time.strftime("%Y-%m-%d %H:%M:%S")}, f, ensure_ascii=False)
    except Exception:
        return
    if sys.platform == "win32":
        try:
            import ctypes
            FILE_ATTRIBUTE_HIDDEN = 0x02
            ctypes.windll.kernel32.SetFileAttributesW(str(p), FILE_ATTRIBUTE_HIDDEN)
        except Exception:
            pass


def resolve_album_dir(out_dir, album_name, aid):
    """确定这部漫画的最终目录：<输出目录>/<漫画名>，同名不同相册时追加 [相册ID]。"""
    base = safe_dirname(album_name, fallback=str(aid))
    for attempt in range(50):
        if attempt == 0:
            name = base
        elif attempt == 1:
            name = f"{base} [{aid}]"
        else:
            name = f"{base} [{aid}-{attempt}]"
        path = os.path.join(out_dir, name)
        if not os.path.isdir(path):
            return path
        mark = read_album_mark(path)
        if mark and str(mark.get("album_id")) == str(aid):
            return path
        if mark is None and not album_has_images(path):
            return path
    return os.path.join(out_dir, f"{base} [{aid}-{int(time.time())}]")


def _move_into(src_dir, dst_dir):
    """把 src_dir 下的所有文件移到 dst_dir（同盘走 os.replace，跨盘回退 shutil.move）。"""
    os.makedirs(dst_dir, exist_ok=True)
    moved = 0
    for name in os.listdir(src_dir):
        s = os.path.join(src_dir, name)
        if not os.path.isfile(s):
            continue
        d = os.path.join(dst_dir, name)
        try:
            os.replace(s, d)
        except Exception:
            try:
                shutil.move(s, d)
            except Exception:
                continue
        moved += 1
    return moved


def finalize_album_dir(staging_root, out_dir, aid, album_name="", fallback_title=""):
    """把暂存目录 <staging>/<aid>/<章节序号>/* 整理成最终结构。

    只有一话：<输出>/<漫画名>/00001.png …
    多话    ：<输出>/<漫画名>/第1话/00001.png …、第2话/…
    返回 dict(dir, chapters, images)；暂存目录不存在时返回 None。
    """
    src_root = os.path.join(staging_root, str(aid))
    if not os.path.isdir(src_root):
        return None

    subs = [d for d in os.listdir(src_root) if os.path.isdir(os.path.join(src_root, d))]
    chaps = sorted([d for d in subs if d.isdigit()], key=int)
    if not chaps and album_has_images(src_root):
        chaps = [""]  # 兜底：图片直接落在相册暂存根目录

    target = resolve_album_dir(out_dir, album_name or fallback_title or str(aid), aid)
    os.makedirs(target, exist_ok=True)

    if len(chaps) <= 1:
        src = os.path.join(src_root, chaps[0]) if chaps and chaps[0] else src_root
        _move_into(src, target)
        chapters = 1
    else:
        for i, ch in enumerate(chaps, 1):
            _move_into(os.path.join(src_root, ch), os.path.join(target, f"第{i}话"))
        chapters = len(chaps)

    images = count_images(target)
    write_album_mark(target, aid, os.path.basename(target), chapters)

    try:
        shutil.rmtree(src_root, ignore_errors=True)
        if not os.listdir(staging_root):
            os.rmdir(staging_root)
    except Exception:
        pass

    return {"dir": target, "chapters": chapters, "images": images}


# ------------------------------------------------------------------ 收藏缓存
def fav_cache_path(user):
    safe = re.sub(r"[^0-9A-Za-z_.@-]", "_", user or "default")
    return os.path.join(app_dir(), f"fav_cache_{safe}.json")


def load_fav_cache(user):
    path = fav_cache_path(user)
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        items = data.get("items") if isinstance(data, dict) else data
        if isinstance(items, list) and items:
            return items
    except Exception:
        pass
    return None


def save_fav_cache(user, items, total):
    try:
        with open(fav_cache_path(user), "w", encoding="utf-8") as f:
            json.dump({"user": user, "total": total, "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                       "items": items}, f, ensure_ascii=False)
    except Exception:
        pass


# ------------------------------------------------------------------ JmOption

def merge_favorites(old, new_items):
    """把旧缓存里「这次没取到」的条目补回来，避免因为接口抖动整块消失。

    JM 的收藏列表接口有服务端缓存：刚收藏的条目可能十几分钟都拿不到（profile 数量已变、
    列表 total 还是旧的）。本机在 App 里收藏的条目带 fav_ts，合并时放回最前面，
    其余缺失项仍补到末尾。
    """
    have = {it.get("album_id") for it in new_items}
    back = [it for it in (old or []) if it.get("album_id") and it["album_id"] not in have]
    front = sorted([it for it in back if it.get("fav_ts")],
                   key=lambda x: float(x.get("fav_ts") or 0), reverse=True)
    tail = [it for it in back if not it.get("fav_ts")]
    return front + list(new_items) + tail, len(back)


def gather_favorites(fetch, first_page, total, total_pages, workers=4, log=None,
                     progress=None, max_passes=4):
    """把收藏取全（JM 镜像的分页会抖动，同一部可能在两页出现、也有页被跳过）。

    做法：多轮扫描，记下每部「最小估计位次」=(页-1)*page_size+页内序号，
    直到条数达到 total 或某一轮没有新增为止；最后按估计位次排序即为时间序。
    fetch(page_no, slot) -> JmFavoritePage（slot 挑 client）。
    返回 (items, info)，items 为 [(aid, meta)]。
    """
    page_size = int(getattr(first_page, "page_size", 20) or 20)
    pos = {}            # aid -> [最小估计位次, meta]
    pos_last = {}       # aid -> 最后一轮看到的位次（排序优先用它，避免多轮快照混排）

    def absorb(pno, pg):
        for i, (aid, meta) in enumerate(pg.content):
            aid = str(aid)
            p = (pno - 1) * page_size + i
            cur = pos.get(aid)
            if cur is None:
                pos[aid] = [p, meta]
            elif p < cur[0]:
                cur[0] = p
            pos_last[aid] = p

    absorb(1, first_page)
    failed = []

    def one_pass(pass_no):
        before = len(pos)
        rest = [p for p in range(1, total_pages + 1) if p != 1] if pass_no == 1 \
            else list(range(1, total_pages + 1))     # 补漏轮连第 1 页一起重取

        def task(pno, slot):
            try:
                absorb(pno, fetch(pno, slot))
            except Exception as e:
                failed.append((pass_no, pno))
                if log:
                    log(f"第 {pass_no} 轮第 {pno} 页失败：{type(e).__name__}: {str(e)[:70]}")
            if progress:
                progress(len(pos), total)

        if pass_no == 1:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
                list(ex.map(lambda pno: task(pno, pno % max(1, workers)), rest))
        else:
            for pno in rest:                    # 补漏轮走单条顺序，减少抖动
                task(pno, 0)
        return len(pos) - before

    passes = 0
    while passes < max_passes:
        passes += 1
        grew = one_pass(passes)
        if len(pos) >= total:
            break
        if grew == 0 and passes >= 2:
            break
        if log and len(pos) < total:
            log(f"第 {passes} 轮：已取 {len(pos)}/{total}，继续补漏")

    items = [(aid, meta) for aid, (p, meta) in
             sorted(pos.items(), key=lambda kv: (pos_last.get(kv[0], kv[1][0]), kv[1][0]))]
    total_live = max(int(total or 0), len(items))      # 接口 total 滞后时以实取为准
    return items, {"total": total_live, "got": len(items), "passes": passes,
                   "failed_pages": len(failed), "complete": len(items) >= int(total or 0)}


def build_option(user, pwd, out_dir, suffix=".png", image_threads=64, photo_threads=8,
                 rule="Bd_Aid_Pindex"):
    """统一构造 JmOption。

    注意：账号密码必须放在 "auth" 里，不能塞进 postman.meta_data
    （meta_data 会被当作 request 的 kwargs，报 unexpected keyword 'username'）。
    image_threads 在这里表示「单部漫画内部的图片并发」，全局并发由外层信号量兜住。
    rule 默认 Bd_Aid_Pindex：先落到 <base_dir>/<相册ID>/<章节序号>/，
    下载完成后再由 finalize_album_dir 整理成「漫画名/图片」或「漫画名/第N话/图片」。
    """
    try:
        net.ensure_configured()
        postman = net.postman_config()
        timeout = int(net.settings().get("net_timeout", 12))
        api_domains = net.fast_api_domains()
    except Exception:
        postman = {"type": "curl_cffi", "meta_data": {"impersonate": "chrome"}}
        timeout = 12
        api_domains = []
    client_cfg = {"impl": "api", "postman": postman, "timeout": timeout, "retry_times": 4}
    if api_domains:
        client_cfg["domain"] = {"api": api_domains}
    return JmOption.construct({
        "dir_rule": {"base_dir": out_dir, "rule": rule},
        "download": {
            "cache": True,
            "image": {"decode": True, "suffix": suffix or None},
            "threading": {"image": int(image_threads), "photo": int(photo_threads)},
            "threading_batch_count": 5,
        },
        "client": client_cfg,
        "auth": {"username": user, "password": pwd},
    })


def favorite_folder_fresh(client, page_no=1, order_by="mr"):
    """取收藏页（带缓存穿透参数 _t）。

    JM 的 /favorite 接口存在「用户收藏列表缓存」：在别的客户端（网页/APP）里新加的收藏
    可能十几分钟都不出现在列表里（profile.album_favorites 已经是新数字，列表 total 还是旧数字）。
    实测任意一次写操作（收藏/取消）会让该缓存立刻重建。读接口带上毫秒时间戳 _t 可绕过按 URL
    缓存的镜像 CDN；若镜像不认 _t，仍会自动回退到 jmcomic 自带的 favorite_folder。
    """
    try:
        resp = client.req_api(client.API_FAVORITE, params={
            "page": page_no, "folder_id": "0", "o": order_by,
            "_t": int(time.time() * 1000)})
        return jmcomic.JmPageTool.parse_api_to_favorite_page(resp.model_data, page_no)
    except Exception:
        return client.favorite_folder(page=page_no, order_by=order_by)


def fetch_favorites_page(option, client, page_no, tries=6, log=None, relogin_lock=None):
    """拉取收藏某一页，失败自动重试并重新登录；返回 (page, client)。

    JM 的接口域名会轮换，换域名后偶发 401（請先登入會員），
    重新 login_with_option_auth 拿到新 cookie 再换新 client 即可恢复。
    多线程并发翻页时用 relogin_lock 串行化重登，避免同时改 option.auth。
    """
    last = None
    for attempt in range(1, tries + 1):
        try:
            return favorite_folder_fresh(client, page_no), client
        except Exception as e:
            last = e
            msg = str(e)
            need_login = ("401" in msg) or ("請先登入" in msg) or ("请先登入" in msg) \
                         or ("login" in msg.lower() and "required" in msg.lower())
            if log:
                log(f"收藏第 {page_no} 页第 {attempt} 次失败：{type(e).__name__}: {msg[:100]}")
            time.sleep(min(1.5 * attempt, 5))
            try:
                if relogin_lock is not None:
                    with relogin_lock:
                        if need_login or attempt >= 2:
                            option.login_with_option_auth(force=True)
                            client = option.new_jm_client()
                elif need_login or attempt >= 2:
                    option.login_with_option_auth(force=True)
                    client = option.new_jm_client()
            except Exception as le:
                if log:
                    log(f"    重新登录失败：{type(le).__name__}: {str(le)[:100]}")
    raise last


# ------------------------------------------------------------------ 下载引擎
class DownloadStats:
    __slots__ = ("images", "ok", "fail", "skip", "albums_done", "started")

    def __init__(self):
        self.images = 0
        self.ok = 0
        self.fail = 0
        self.skip = 0
        self.albums_done = 0
        self.started = time.time()

    @property
    def elapsed(self):
        return max(0.001, time.time() - self.started)


def make_counting_downloader(on_image):
    """异步下载器子类：

    - 统计已落盘图片数，并用全局信号量兜住所有部加起来的图片并发；
    - 复用同一份 AsyncJmcomicClient（连接池 / 域名失败统计 / cookie 跨部共享）；
    - 信号量只包住「图片下载」，解密 + PNG 编码放到信号量外，让下一张图立刻开始拉。
    """
    from jmcomic.jm_async_downloader import JmAsyncDownloader
    from jmcomic.common import suffix_not_equal

    class CountingDownloader(JmAsyncDownloader):
        global_sem = None        # asyncio.Semaphore，运行前注入
        shared_client = None     # 所有部共用的 AsyncJmcomicClient
        domain_lock = None       # 首次下载前探测图片域名用
        domains_checked = False
        healthy_domains = None   # 探测通过的图片域名，按轮询分发
        rr_index = 0

        @classmethod
        async def _ensure_domains_healthy(cls, img_url):
            """首次下载前并发探测图片 CDN 域名（单次 2.5s 封顶），把连不上的记成高失败数，
            并返回可用域名列表，之后按轮询把图片分散到各可用域名，避免全部挤在同一个 CDN。"""
            if cls.domains_checked:
                return
            async with cls.domain_lock:
                if cls.domains_checked:
                    return
                try:
                    from jmcomic import JmModuleConfig
                    from jmcomic.jm_toolkit import JmcomicText
                    client = cls.shared_client
                    # 先用 jm_net 测速缓存里的优选图床顺序，命中新鲜缓存就不再现场阻塞探测
                    try:
                        cached = net.last_route()
                        fresh = net.route_fresh(1800)
                        fast = net.fast_image_domains()
                        if cached and fresh and fast and client is not None:
                            fail = client._image_domain_fail_count
                            for item in cached.get("image") or []:
                                fail[item.get("domain")] = 0 if item.get("ok") else 1000
                            cls.healthy_domains = fast[:6]
                            cur = list(JmModuleConfig.DOMAIN_IMAGE_LIST or [])
                            JmModuleConfig.DOMAIN_IMAGE_LIST = fast + [d for d in cur if d not in fast]
                            return
                    except Exception:
                        pass
                    info = JmcomicText.parse_jm_media_url(img_url, prefer_original=False)
                    if info and client is not None and getattr(client, "_session", None) is not None:
                        path, candidates = info
                        headers = {**JmModuleConfig.APP_HEADERS_TEMPLATE,
                                   **JmModuleConfig.APP_HEADERS_IMAGE}
                        async def probe(dom):
                            try:
                                r = await client._session.get(
                                    f"https://{dom}{path}", headers=headers, timeout=1.8)
                                return dom, (r.status_code == 200 and len(r.content) > 0)
                            except Exception:
                                return dom, False
                        results = await asyncio.gather(*[probe(d) for d in candidates])
                        fail = client._image_domain_fail_count
                        healthy = []
                        for dom, ok in results:
                            fail[dom] = 0 if ok else 1000
                            if ok:
                                healthy.append(dom)
                        cls.healthy_domains = healthy or list(candidates)
                except Exception:
                    pass
                finally:
                    cls.domains_checked = True

        @classmethod
        def _rotate_domain(cls):
            """按轮询取下一个可用域名并放到候选列表首位。"""
            try:
                hd = cls.healthy_domains
                if not hd:
                    return
                dom = hd[cls.rr_index % len(hd)]
                cls.rr_index += 1
                from jmcomic import JmModuleConfig
                lst = list(JmModuleConfig.DOMAIN_IMAGE_LIST)
                if dom in lst:
                    i = lst.index(dom)
                    JmModuleConfig.DOMAIN_IMAGE_LIST = lst[i:] + lst[:i]
            except Exception:
                pass

        async def __aenter__(self):
            if CountingDownloader.shared_client is not None:
                self.client = CountingDownloader.shared_client
                return self
            return await super().__aenter__()

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            self.shutdown()     # 只关自己的解码线程池；共享 client 由 _download_all 统一关
            if CountingDownloader.shared_client is None:
                await super().__aexit__(exc_type, exc_val, exc_tb)
            return None

        async def _download_single_image(self, image):
            img_save_path = self.option.decide_image_filepath(image)
            image.save_path = img_save_path
            image.exists = os.path.exists(img_save_path)
            image.cache = self.option.decide_download_cache(image)

            await self.before_image(image, img_save_path)
            if image.skip:
                return
            if image.cache and image.exists:
                await self.after_image(image, img_save_path)
                return

            decode_image = self.option.decide_download_image_decode(image)
            scramble_id = int(image.scramble_id) if image.scramble_id else None
            await CountingDownloader._ensure_domains_healthy(image.download_url)
            CountingDownloader._rotate_domain()
            sem = CountingDownloader.global_sem
            async with self._image_semaphore:
                if sem is not None:
                    async with sem:
                        self.raise_if_cancelled()
                        img_resp = await self.client.get_jm_image(image.download_url)
                else:
                    self.raise_if_cancelled()
                    img_resp = await self.client.get_jm_image(image.download_url)
            img_resp.require_success()

            # 下载信号量已释放，解密 / 转 PNG 编码放进解码线程池并行（jmcomic 2.7.19 起统一走 transfer_to）
            await self._run_in_decode_pool(
                img_resp.transfer_to, img_save_path, scramble_id, decode_image, image.download_url)

            await self.after_image(image, img_save_path)

        async def after_image(self, image, img_save_path):
            await super().after_image(image, img_save_path)
            try:
                on_image()
            except Exception:
                pass

    return CountingDownloader


def _is_cancel_error(exc):
    name = type(exc).__name__
    if "Cancel" in name:
        return True
    text = str(exc).lower()
    return "cancel" in text or "取消" in str(exc)


async def _download_all(user, pwd, out_dir, targets, cfg, queue_, stop_event, stats):
    """异步批量下载：album 级并发 + 全局图片并发 + 每部章节并发。

    下载先落到 <输出>/.jm_staging/<相册ID>/<章节>/，整部下完后由 finalize_album_dir
    整理成「漫画名/图片」或「漫画名/第N话/图片」，并写入下载记录。
    """
    # targets 兼容 ["12345", ...] 与 [("12345", "标题"), ...] 两种形式
    _fixed = []
    for _t in (targets or []):
        if isinstance(_t, (list, tuple)):
            _aid = str(_t[0]) if _t else ""
            _title = _t[1] if len(_t) > 1 and _t[1] is not None else ""
        else:
            _aid, _title = str(_t), ""
        if _aid:
            _fixed.append((_aid, str(_title)))
    targets = _fixed

    album_workers = max(1, int(cfg.get("album_workers", 4)))
    per_album_images = max(4, int(cfg.get("image_threads", 64)))
    photo_threads = max(1, int(cfg.get("photo_threads", 8)))
    global_images = min(256, per_album_images * album_workers)
    suffix = cfg.get("suffix", ".png")
    skip_exist = bool(cfg.get("skip_exist", True))
    staging_root = os.path.join(out_dir, ".jm_staging")

    option = build_option(user, pwd, staging_root, suffix=suffix,
                          image_threads=per_album_images, photo_threads=photo_threads)
    if user and pwd:
        await option.login_with_option_auth_async()

    total = len(targets)
    album_sem = asyncio.Semaphore(album_workers)
    CountingDownloader = make_counting_downloader(lambda: _bump(stats, queue_))
    CountingDownloader.global_sem = asyncio.Semaphore(global_images)
    _fast_domains = None
    try:
        _fast_domains = net.fast_api_domains() or None
    except Exception:
        _fast_domains = None
    shared_client = option.new_jm_async_client(max_clients=global_images,
                                               domain_list=_fast_domains)
    try:
        await net.prepare_async_client(shared_client, max_clients=global_images)
    except Exception:
        pass
    await shared_client.setup()
    CountingDownloader.shared_client = shared_client
    CountingDownloader.domain_lock = asyncio.Lock()
    CountingDownloader.domains_checked = False
    CountingDownloader.healthy_domains = None
    CountingDownloader.rr_index = 0
    control = DownloadControl()

    def refresh_shared_cookies():
        try:
            cookies = option.resolve_auth_cookies()
            if cookies:
                shared_client["cookies"] = cookies
        except Exception:
            pass

    async def watch_stop():
        while not stop_event.is_set():
            await asyncio.sleep(0.25)
        control.cancel("user stopped")

    watcher = asyncio.create_task(watch_stop())

    def skipped_already(aid):
        rec = load_records().get(str(aid)) or {}
        return album_has_images(rec.get("dir") or os.path.join(out_dir, str(aid)))

    async def one(idx, aid, title):
        aid = str(aid)
        if stop_event.is_set():
            return
        if skip_exist and await asyncio.to_thread(skipped_already, aid):
            stats.skip += 1
            stats.albums_done += 1
            queue_.put(("dl_album", (idx, aid, title, "skip", 0)))
            return
        async with album_sem:
            if stop_event.is_set():
                return
            queue_.put(("log", f"[{idx}/{total}] 开始 {aid} {title[:46]}"))
            for attempt in range(1, 4):
                if stop_event.is_set():
                    return
                t_one = time.time()
                try:
                    res = await option.download_album_async(aid, downloader=CountingDownloader,
                                                            login=False, control=control)
                    album = getattr(res, "detail", None)
                    album_name = getattr(album, "name", "") or title
                    info = await asyncio.to_thread(
                        finalize_album_dir, staging_root, out_dir, aid, album_name, title)
                    n = int(info["images"]) if info else 0
                    rec = await asyncio.to_thread(
                        add_record, aid, album_name,
                        info["dir"] if info else "", info["chapters"] if info else 0, n, user)
                    stats.ok += 1
                    stats.albums_done += 1
                    cost = time.time() - t_one
                    queue_.put(("log", f"[{idx}/{total}] 完成 {aid} {n} 张，"
                                       f"{info['chapters'] if info else 1} 话，用时 {cost:.1f}s"))
                    queue_.put(("dl_album", (idx, aid, title, "ok", n)))
                    queue_.put(("dl_record", rec))
                    return
                except Exception as e:
                    if _is_cancel_error(e) or stop_event.is_set():
                        queue_.put(("log", f"[{idx}/{total}] 已停止 {aid}"))
                        return
                    queue_.put(("log", f"[{idx}/{total}] 第 {attempt} 次失败 {aid}: {type(e).__name__}: {str(e)[:120]}"))
                    await asyncio.sleep(min(2 * attempt, 6))
                    try:
                        if user and pwd:
                            await option.login_with_option_auth_async(force=True)
                            refresh_shared_cookies()
                    except Exception:
                        pass
            stats.fail += 1
            stats.albums_done += 1
            queue_.put(("log", f"[{idx}/{total}] 放弃 {aid} {title[:40]}"))
            queue_.put(("dl_album", (idx, aid, title, "fail", 0)))

    try:
        await asyncio.gather(*[one(i, aid, title) for i, (aid, title) in enumerate(targets, 1)])
    finally:
        watcher.cancel()
        CountingDownloader.shared_client = None
        try:
            await shared_client.close()
        except Exception:
            pass


def _bump(stats, queue_):
    stats.images += 1
    if stats.images % 5 == 0:
        queue_.put(("dl_tick", (stats.images, stats.elapsed)))


def run_download_batch(user, pwd, out_dir, targets, cfg, queue_, stop_event):
    """供后台线程调用：跑完整个 asyncio 流程并回传汇总。"""
    stats = DownloadStats()
    try:
        asyncio.run(_download_all(user, pwd, out_dir, targets, cfg, queue_, stop_event, stats))
        err = None
    except Exception:
        err = traceback.format_exc(limit=4)
        queue_.put(("log", "下载任务异常：\n" + err))
    queue_.put(("dl_done", (stats.ok, stats.fail, stats.skip, stats.images, stats.elapsed)))
    return stats


# ------------------------------------------------------------------ 主程序

# ------------------------------------------------------------------ 观看模式
def decode_jm_image_memory(data, image_detail=None):
    """把 JM 图片字节解码成 PIL.Image（含顺序还原），全程在内存中完成，不落盘。"""
    from jmcomic import JmImageTool
    img = JmImageTool.open_image(data)
    img.load()
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGB")
    num = 0
    if image_detail is not None:
        try:
            num = int(JmImageTool.get_num_by_detail(image_detail))
        except Exception:
            num = 0
    if num and num > 1:
        w, h = img.size
        out = Image.new(img.mode, (w, h))
        over = h % num
        step = h // num
        for i in range(num):
            move = step
            y_src = h - (move * (i + 1)) - over
            y_dst = move * i
            if i == 0:
                move += over
            else:
                y_dst += over
            out.paste(img.crop((0, y_src, w, y_src + move)), (0, y_dst))
        img = out
    return img


def fit_image_to_box(img, box_w, box_h):
    if box_w <= 1 or box_h <= 1:
        return img
    w, h = img.size
    scale = min(box_w / max(1, w), box_h / max(1, h))
    nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
    if (nw, nh) == (w, h):
        return img
    return img.resize((nw, nh), Image.LANCZOS)


def _natural_key(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", str(s))]


class ReaderWindow(tk.Toplevel):
    """观看模式：本地已下载优先直接读图；未下载则在线边下边看（内存缓存 + 预取）。"""

    BG = "#141414"
    BAR_BG = "#1f1f1f"

    def __init__(self, app, aid, title=""):
        super().__init__(app)
        self.app = app
        self.aid = str(aid)
        try:
            self.title_text = title or app._title_of(self.aid) or self.aid
        except Exception:
            self.title_text = title or self.aid
        self.title(f"观看 - {self.title_text[:60]}")
        self.configure(bg=self.BG)
        self.geometry("1000x900")
        self.minsize(520, 400)

        self.q = queue.Queue()
        self.loop = None
        self._loop_thread = None
        self.client = None
        self._img_sem = None
        self._domain_lock = None
        self._domains_checked = False
        self._closing = False
        self._loop_closed = False

        self._ready = {}         # idx -> 已缩放 PIL
        self._raw = {}           # idx -> 原始字节（网络模式，用于窗口缩放重绘）
        self._pending = set()
        self._pages = []         # 文件路径列表，或 JmImageDetail 列表
        self._local_mode = True
        self._chapters = []      # [(photo_id, name)] 或 [(name, [paths])]
        self._chapter_idx = 0
        self._cur = 0
        self._chapter_token = 0
        self._photo = None
        self._view_size = (900, 800)
        self._resize_job = None
        self._pending_last = False
        self._error_msg = ""

        self._build_ui()
        self._bind_keys()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(20, self._drain)
        self.after(50, self._start)
        self.focus_set()

    # ---------------------------------------------------------- UI
    def _build_ui(self):
        bar = tk.Frame(self, bg=self.BAR_BG)
        bar.pack(fill="x", side="top")
        self.chapter_box = ttk.Combobox(bar, state="readonly", width=34)
        self.chapter_box.pack(side="left", padx=(8, 6), pady=6)
        self.chapter_box.bind("<<ComboboxSelected>>", self._on_chapter_pick)

        def btn(text, cmd, width=6):
            return tk.Button(bar, text=text, command=cmd, width=width, relief="flat",
                             bg="#2b2b2b", fg="#e6e6e6", activebackground="#3a3a3a",
                             activeforeground="#ffffff", bd=0, highlightthickness=0,
                             font=("Microsoft YaHei UI", 9))

        btn("上一页", self.prev_page, 6).pack(side="left", padx=2)
        btn("下一页", self.next_page, 6).pack(side="left", padx=2)
        self.page_label = tk.Label(bar, text="", bg=self.BAR_BG, fg="#cfcfcf",
                                   font=("Microsoft YaHei UI", 9))
        self.page_label.pack(side="left", padx=8)
        btn("关闭", self.close, 5).pack(side="right", padx=(4, 8))
        self.status_label = tk.Label(bar, text="", bg=self.BAR_BG, fg="#8a8a8a",
                                     font=("Microsoft YaHei UI", 9))
        self.status_label.pack(side="right", padx=6)

        self.canvas = tk.Canvas(self, bg=self.BG, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<Button-1>", self._on_canvas_click)

    def _bind_keys(self):
        for seq, fn in (
            ("<Left>", self.prev_page), ("<Prior>", self.prev_page), ("<Up>", self.prev_page),
            ("<Right>", self.next_page), ("<Next>", self.next_page), ("<Down>", self.next_page),
            ("<space>", self.next_page), ("<Home>", self.first_page), ("<End>", self.last_page),
            ("<Escape>", self.close), ("<r>", self._retry_current), ("<R>", self._retry_current),
        ):
            self.bind(seq, lambda e, f=fn: (f(), "break")[1])
        self.bind("<MouseWheel>", lambda e: (self.next_page() if e.delta < 0 else self.prev_page(), "break")[1])

    def _set_status(self, text):
        try:
            self.status_label.configure(text=text)
        except Exception:
            pass

    def _show_message(self, text):
        self.canvas.delete("all")
        w, h = self._view_size
        self.canvas.create_text(max(1, w // 2), max(1, h // 2), text=text, fill="#9a9a9a",
                                font=("Microsoft YaHei UI", 12), justify="center",
                                width=max(200, w - 80))

    # ---------------------------------------------------------- 启动 / 本地优先
    def _start(self):
        if self._closing:
            return
        self._start_loop()
        local = None
        try:
            d = self.app._album_dir_of(self.aid) if hasattr(self.app, "_album_dir_of") else ""
            if d and os.path.isdir(d):
                local = self._scan_local(d)
        except Exception:
            local = None
        if local:
            self._local_mode = True
            self._chapters = local
            self._chapter_idx = 0
            self._set_chapters_ui()
            self._open_chapter_ui(0)
            return
        self._local_mode = False
        self._set_status("正在获取章节…")
        self._show_message("正在获取章节…")
        self._start_loop()
        self._submit(self._load_album())

    def _scan_local(self, d):
        def imgs_in(p):
            try:
                names = [f for f in os.listdir(p) if f.lower().endswith(IMG_EXTS)]
            except Exception:
                return []
            return [os.path.join(p, f) for f in sorted(names, key=_natural_key)]

        direct = imgs_in(d)
        if direct:
            return [(os.path.basename(d.rstrip("\\/")) or "本地", direct)]
        subs = []
        try:
            for name in sorted(os.listdir(d), key=_natural_key):
                p = os.path.join(d, name)
                if os.path.isdir(p):
                    fs = imgs_in(p)
                    if fs:
                        subs.append((name, fs))
        except Exception:
            pass
        return subs

    def _start_loop(self):
        if self.loop is not None:
            return
        self.loop = asyncio.new_event_loop()

        def run():
            asyncio.set_event_loop(self.loop)
            try:
                self.loop.run_forever()
            finally:
                try:
                    self.loop.close()
                except Exception:
                    pass

        self._loop_thread = threading.Thread(target=run, daemon=True, name="jm-reader")
        self._loop_thread.start()

    def _submit(self, coro):
        if self.loop is None or self._closing:
            try:
                coro.close()
            except Exception:
                pass
            return
        try:
            asyncio.run_coroutine_threadsafe(coro, self.loop)
        except Exception:
            try:
                coro.close()
            except Exception:
                pass

    # ---------------------------------------------------------- 网络加载
    async def _load_album(self):
        try:
            if not getattr(self.app, "option", None):
                raise RuntimeError("未登录，无法在线观看")
            self.client = self.app.option.new_jm_async_client(max_clients=16)
            await self.client.setup()
            self._img_sem = asyncio.Semaphore(8)
            self._domain_lock = asyncio.Lock()
            detail = None
            try:
                detail = (getattr(self.app, "_album_detail_cache", {}) or {}).get(self.aid)
            except Exception:
                detail = None
            if detail is None:
                detail = await self.client.get_album_detail(self.aid)
            album_name = getattr(detail, "name", "") or self.title_text
            eps = list(getattr(detail, "episode_list", None) or [])
            chapters = []
            for i, ep in enumerate(eps):
                try:
                    pid = str(ep[0])
                    nm = str(ep[2]) if len(ep) > 2 and ep[2] else f"第{i+1}话"
                except Exception:
                    continue
                if len(eps) > 1:
                    nm = f"第{i+1}话" if nm == album_name else f"第{i+1}话 · {nm}"
                chapters.append((pid, nm[:60]))
            if not chapters:
                chapters = [(self.aid, "第1话")]
            self._chapters = chapters
            self.q.put(("chapters", chapters))
            await self._load_chapter_async(0, chapters)
        except Exception as e:
            self.q.put(("error", f"{type(e).__name__}: {e}"))

    async def _load_chapter_async(self, idx, chapters=None):
        try:
            chs = chapters if chapters is not None else self._chapters
            pid = chs[idx][0]
            photo = await self.client.get_photo_detail(pid, fetch_album=False)
            pages = [photo[i] for i in range(len(photo))]
            self.q.put(("pages", idx, pages))
        except Exception as e:
            self.q.put(("chapter_fail", idx, f"{type(e).__name__}: {e}"))

    async def _ensure_domains(self, img_url):
        if self._domains_checked or self.client is None:
            return
        if self._domain_lock is None:
            self._domain_lock = asyncio.Lock()
        async with self._domain_lock:
            if self._domains_checked:
                return
            self._domains_checked = True
            try:
                from jmcomic import JmModuleConfig
                from jmcomic.jm_toolkit import JmcomicText
                info = JmcomicText.parse_jm_media_url(img_url, prefer_original=False)
                if not info:
                    return
                path, candidates = info
                headers = {**JmModuleConfig.APP_HEADERS_TEMPLATE, **JmModuleConfig.APP_HEADERS_IMAGE}

                async def probe(dom):
                    try:
                        r = await self.client._session.get(f"https://{dom}{path}",
                                                           headers=headers, timeout=2.5)
                        return dom, (r.status_code == 200 and len(r.content) > 0)
                    except Exception:
                        return dom, False

                results = await asyncio.gather(*[probe(d) for d in candidates])
                fail = self.client._image_domain_fail_count
                healthy = []
                for dom, ok in results:
                    fail[dom] = 0 if ok else 1000
                    if ok:
                        healthy.append(dom)
                if healthy:
                    try:
                        hs = set(healthy)
                        rest = [d for d in JmModuleConfig.DOMAIN_IMAGE_LIST
                                if JmcomicText.parse_to_jm_domain(d) not in hs]
                        JmModuleConfig.DOMAIN_IMAGE_LIST = list(healthy) + rest
                    except Exception:
                        pass
            except Exception:
                pass

    def _rotate_domains(self):
        try:
            from jmcomic import JmModuleConfig
            lst = JmModuleConfig.DOMAIN_IMAGE_LIST
            if lst and len(lst) > 1:
                lst.append(lst.pop(0))
        except Exception:
            pass

    async def _fetch_net(self, idx, page, token):
        try:
            async with self._img_sem:
                url = page.download_url
                await self._ensure_domains(url)
                self._rotate_domains()
                resp = await self.client.get_jm_image(url)
                data = resp.content
            def dec():
                img = decode_jm_image_memory(data, page)
                return fit_image_to_box(img, *self._view_size)
            pil = await asyncio.to_thread(dec)
            self.q.put(("page", token, idx, pil, data))
        except Exception as e:
            self.q.put(("page_fail", token, idx, f"{type(e).__name__}: {e}"))

    async def _fetch_local(self, idx, path, token):
        try:
            def load():
                img = Image.open(path)
                img.load()
                if img.mode not in ("RGB", "RGBA"):
                    img = img.convert("RGB")
                return fit_image_to_box(img, *self._view_size)
            pil = await asyncio.to_thread(load)
            self.q.put(("page", token, idx, pil, None))
        except Exception as e:
            self.q.put(("page_fail", token, idx, f"{type(e).__name__}: {e}"))

    async def _refit_net(self, idx, raw, page, token):
        try:
            def dec():
                img = decode_jm_image_memory(raw, page)
                return fit_image_to_box(img, *self._view_size)
            pil = await asyncio.to_thread(dec)
            self.q.put(("page", token, idx, pil, raw))
        except Exception as e:
            self.q.put(("page_fail", token, idx, f"{type(e).__name__}: {e}"))

    async def _refit_local(self, idx, path, token):
        await self._fetch_local(idx, path, token)

    # ---------------------------------------------------------- 主线程队列
    def _drain(self):
        if self._closing:
            return
        try:
            while True:
                msg = self.q.get_nowait()
                self._handle(msg)
        except queue.Empty:
            pass
        self.after(20, self._drain)

    def _handle(self, msg):
        kind = msg[0]
        if kind == "chapters":
            self._chapters = msg[1]
            self._set_chapters_ui()
        elif kind == "pages":
            self._on_pages(msg[1], msg[2])
        elif kind == "page":
            _, token, idx, pil, raw = msg
            if token != self._chapter_token:
                return
            self._pending.discard(idx)
            self._ready[idx] = pil
            if raw is not None:
                self._raw[idx] = raw
            self._trim_cache()
            if idx == self._cur:
                self._error_msg = ""
                self._render_current()
            self._request_window(self._cur)
        elif kind == "page_fail":
            _, token, idx, err = msg
            if token != self._chapter_token:
                return
            self._pending.discard(idx)
            if idx == self._cur:
                self._error_msg = err
                self._show_message(f"加载失败\n{err}\n\n按 R 重试，或点右侧翻页")
                self._set_status("加载失败")
        elif kind == "chapter_fail":
            self._set_status("章节加载失败")
            self._show_message(f"章节加载失败\n{msg[2]}\n\n按 R 重试")
            self._error_msg = str(msg[2])
        elif kind == "error":
            self._set_status("加载失败")
            self._show_message(f"加载失败\n{msg[1]}")

    # ---------------------------------------------------------- 章节 / 页面
    def _set_chapters_ui(self):
        names = [c[1] for c in self._chapters]
        try:
            self.chapter_box.configure(values=names)
            if names:
                self.chapter_box.current(min(self._chapter_idx, len(names) - 1))
        except Exception:
            pass

    def _on_chapter_pick(self, _evt=None):
        try:
            idx = self.chapter_box.current()
        except Exception:
            idx = -1
        if idx < 0 or idx == self._chapter_idx:
            return
        self._switch_chapter(idx)

    def _switch_chapter(self, idx, to_end=False):
        if not self._chapters:
            return
        idx = max(0, min(idx, len(self._chapters) - 1))
        self._chapter_idx = idx
        try:
            self.chapter_box.current(idx)
        except Exception:
            pass
        self._chapter_token += 1
        self._pending_last = to_end
        self._set_status("正在加载章节…")
        if self._local_mode:
            self._open_chapter_ui(idx)
        else:
            self._pages = []
            self._ready.clear()
            self._raw.clear()
            self._pending.clear()
            self._cur = 0
            self._update_page_label()
            self._show_message("正在加载章节…")
            self._submit(self._load_chapter_async(idx, self._chapters))

    def _open_chapter_ui(self, idx):
        self._chapter_token += 1
        self._chapter_idx = idx
        self._ready.clear()
        self._raw.clear()
        self._pending.clear()
        self._cur = 0
        self._error_msg = ""
        self._pages = list(self._chapters[idx][1])
        self._update_page_label()
        self._render_current()
        self._request_window(0)
        if self._pending_last:
            self._pending_last = False
            if self._pages:
                self._cur = len(self._pages) - 1
                self._render_current()
                self._request_window(self._cur)

    def _on_pages(self, idx, pages):
        if idx != self._chapter_idx:
            return
        self._chapter_token += 1
        self._local_mode = False
        self._pages = list(pages)
        self._ready.clear()
        self._raw.clear()
        self._pending.clear()
        self._cur = 0
        self._error_msg = ""
        try:
            self.chapter_box.current(idx)
        except Exception:
            pass
        self._update_page_label()
        self._render_current()
        self._request_window(0)
        if self._pending_last:
            self._pending_last = False
            if self._pages:
                self._cur = len(self._pages) - 1
                self._render_current()
                self._request_window(self._cur)

    def _request_page(self, idx):
        if self._closing or idx < 0 or idx >= len(self._pages):
            return
        if idx in self._ready or idx in self._pending:
            return
        self._pending.add(idx)
        token = self._chapter_token
        if self._local_mode:
            path = self._pages[idx]
            self._submit(self._fetch_local(idx, path, token))
        else:
            page = self._pages[idx]
            self._submit(self._fetch_net(idx, page, token))

    def _request_window(self, center):
        if not self._pages:
            return
        n = len(self._pages)
        for i in range(center, min(n, center + 8)):
            self._request_page(i)
        if center - 1 >= 0:
            self._request_page(center - 1)

    def _trim_cache(self):
        keep = set(range(max(0, self._cur - 2), self._cur + 11))
        for k in list(self._ready):
            if k not in keep:
                self._ready.pop(k, None)
        for k in list(self._raw):
            if k not in keep:
                self._raw.pop(k, None)

    def _update_page_label(self):
        try:
            if not self._pages:
                self.page_label.configure(text="")
                return
            ch = f"[{self._chapter_idx + 1}/{len(self._chapters)}] " if len(self._chapters) > 1 else ""
            self.page_label.configure(text=f"{ch}{self._cur + 1} / {len(self._pages)}")
        except Exception:
            pass

    def _render_current(self):
        if not self._pages:
            self._show_message("暂无内容")
            return
        n = len(self._pages)
        self._cur = max(0, min(self._cur, n - 1))
        self._update_page_label()
        pil = self._ready.get(self._cur)
        w, h = self._view_size
        if pil is None:
            self._show_message(f"加载中…  {self._cur + 1} / {n}")
            self._request_page(self._cur)
            self._request_window(self._cur)
            return
        try:
            self._photo = ImageTk.PhotoImage(pil)
            self.canvas.delete("all")
            self.canvas.create_image(max(1, w // 2), max(1, h // 2),
                                     image=self._photo, anchor="center")
        except Exception as e:
            self._show_message(f"显示失败\n{type(e).__name__}: {e}")

    def _on_canvas_configure(self, event):
        w, h = max(1, event.width), max(1, event.height)
        if abs(w - self._view_size[0]) < 4 and abs(h - self._view_size[1]) < 4:
            return
        self._view_size = (w, h)
        if self._resize_job is not None:
            try:
                self.after_cancel(self._resize_job)
            except Exception:
                pass
        self._resize_job = self.after(160, self._after_resize)

    def _after_resize(self):
        self._resize_job = None
        if self._closing or not self._pages:
            return
        idx = self._cur
        token = self._chapter_token
        self._ready.clear()
        if self._local_mode:
            self._submit(self._refit_local(idx, self._pages[idx], token))
        elif idx in self._raw:
            raw = self._raw[idx]
            page = self._pages[idx]
            self._submit(self._refit_net(idx, raw, page, token))
        else:
            self._render_current()

    def _on_canvas_click(self, event):
        w = self._view_size[0]
        if event.x < w // 2:
            self.prev_page()
        else:
            self.next_page()

    def first_page(self):
        if not self._pages:
            return
        self._cur = 0
        self._render_current()
        self._request_window(0)

    def last_page(self):
        if not self._pages:
            return
        self._cur = len(self._pages) - 1
        self._render_current()
        self._request_window(self._cur)

    def next_page(self):
        if not self._pages:
            return
        if self._cur + 1 < len(self._pages):
            self._cur += 1
            self._trim_cache()
            self._render_current()
            self._request_window(self._cur)
        elif self._chapter_idx + 1 < len(self._chapters):
            self._switch_chapter(self._chapter_idx + 1)

    def prev_page(self):
        if not self._pages:
            return
        if self._cur > 0:
            self._cur -= 1
            self._render_current()
            self._request_window(self._cur)
        elif self._chapter_idx > 0:
            self._switch_chapter(self._chapter_idx - 1, to_end=True)

    def _retry_current(self):
        if not self._pages:
            return
        idx = self._cur
        self._pending.discard(idx)
        self._ready.pop(idx, None)
        self._error_msg = ""
        self._render_current()

    def close(self):
        if self._closing:
            return
        self._closing = True
        loop, client = self.loop, self.client
        if loop is not None and not self._loop_closed:
            self._loop_closed = True

            def _shutdown():
                try:
                    if client is not None:
                        asyncio.run_coroutine_threadsafe(client.close(), loop).result(timeout=2)
                except Exception:
                    pass
                try:
                    loop.call_soon_threadsafe(loop.stop)
                except Exception:
                    pass

            threading.Thread(target=_shutdown, daemon=True, name="jm-reader-close").start()
        try:
            self.destroy()
        except Exception:
            pass


class App(tk.Tk):
    def report_callback_exception(self, exc, val, tb):      # noqa: N802 (Tk 回调签名)
        """任何界面回调里的异常都不再静默：写 crash.log，界面继续可用。"""
        try:
            text = "".join(traceback.format_exception(exc, val, tb))
            with open(os.path.join(app_dir(), "crash.log"), "a", encoding="utf-8") as fh:
                fh.write("\n[%s]\n%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), text))
            self.log("界面异常（已记录到 crash.log）：%s: %s" % (getattr(exc, "__name__", exc), val))
        except Exception:
            pass

    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME} v{APP_VERSION}")
        self.geometry("1180x720")
        self.minsize(960, 600)

        self.cfg = load_config()
        self.palette = theme_colors(self.cfg.get("theme") or "light")
        self.nav_key = "all"
        self._nav_btns = {}
        self.queue = queue.Queue()
        self.option = None
        self.client = None
        self.user = ""
        self.password = ""
        self.fav_raw = []
        self.fav_items = []
        self.search_items = []
        self.search_mode = False
        self.search_keyword = ""
        self.search_page_no = 1
        self.search_pages = 1
        self.search_total = 0
        self._search_busy = False
        self._fav_busy = False
        self._detail_data = {}
        self.checked = set()
        self.view_items = []
        self.records = load_records()
        self.busy = False
        self.stop_event = threading.Event()
        self.done_cache = {}
        self._settings_win = None
        self._records_win = None
        self._log_visible = False
        self._prog_value = 0
        self._prog_max = 1
        self.detail_aid = ""
        self._detail_loaded = False
        self.offline_demo = False
        self._album_detail_cache = {}
        self._readers = {}
        self._closing = False

        self._setup_style()
        self._setup_logging()

        self.container = ttk.Frame(self)
        self.container.pack(fill="both", expand=True)
        self.login_frame = self._build_login_frame()
        try:
            self.main_frame = self._build_main_frame()
        except Exception:
            # 兜底：主界面构建失败（例如 config 里存了有问题的视图状态）也要能打开
            _crash_dump("build_main_frame")
            self.cfg["view_mode"] = "list"
            self.grid_var = tk.BooleanVar(value=False)
            self.main_frame = self._build_main_frame()
        self._show_login()

        self.bind("<Destroy>", lambda e: setattr(self, "_closing", True), add="+")
        self.after(120, self._pump)

    # ---------------------------------------------------------- 样式 / 日志
    def _setup_style(self):
        style = ttk.Style(self)
        try:
            style.theme_use("clam")          # clam 允许完整控制颜色（vista 主题写不进去）
        except Exception:
            pass
        p = self.palette
        style.configure(".", font=FONT_BASE, background=p["bg"], foreground=p["text"])
        style.configure("TFrame", background=p["bg"])
        style.configure("Card.TFrame", background=p["surface"])
        style.configure("Top.TFrame", background=p["surface"])
        style.configure("Side.TFrame", background=p["surface"])
        style.configure("Bottom.TFrame", background=p["surface"])
        style.configure("TLabel", background=p["bg"], foreground=p["text"])
        style.configure("Sub.TLabel", background=p["bg"], foreground=p["muted"])
        style.configure("Strong.TLabel", background=p["bg"], foreground=p["text"], font=FONT_BOLD)
        style.configure("H1.TLabel", background=p["bg"], foreground=p["text"], font=FONT_H1)
        style.configure("Empty.TLabel", background=p["bg"], foreground=p["muted"], font=("Microsoft YaHei UI", 10))
        style.configure("Card.TLabel", background=p["surface"], foreground=p["text"])
        style.configure("CardSub.TLabel", background=p["surface"], foreground=p["muted"])
        style.configure("CardStrong.TLabel", background=p["surface"], foreground=p["text"], font=FONT_BOLD)
        style.configure("Title.TLabel", background=p["surface"], foreground=p["text"], font=FONT_TITLE)
        style.configure("Top.TLabel", background=p["surface"], foreground=p["text"])
        style.configure("TopSub.TLabel", background=p["surface"], foreground=p["muted"])
        style.configure("Brand.TLabel", background=p["surface"], foreground=p["accent"], font=FONT_BRAND)
        style.configure("LoginBrand.TLabel", background=p["bg"], foreground=p["accent"], font=FONT_BRAND)
        style.configure("Side.TLabel", background=p["surface"], foreground=p["text"])
        style.configure("SideSub.TLabel", background=p["surface"], foreground=p["muted"])
        style.configure("SideHead.TLabel", background=p["surface"], foreground=p["muted"], font=("Microsoft YaHei UI", 8, "bold"))
        style.configure("Bottom.TLabel", background=p["surface"], foreground=p["muted"])
        style.configure("DetailTitle.TLabel", background=p["surface"], foreground=p["text"],
                        font=("Microsoft YaHei UI", 10, "bold"))
        style.configure("TButton", background=p["surface"], foreground=p["text"], bordercolor=p["border"],
                        lightcolor=p["surface"], darkcolor=p["surface"], focuscolor=p["accent"],
                        padding=(10, 5), relief="flat", font=FONT_BASE)
        style.map("TButton",
                  background=[("disabled", p["surface2"]), ("pressed", p["surface3"]), ("active", p["surface2"])],
                  foreground=[("disabled", p["muted"])])
        style.configure("Accent.TButton", background=p["accent"], foreground=p["accent_fg"],
                        bordercolor=p["accent"], lightcolor=p["accent"], darkcolor=p["accent"],
                        focuscolor=p["accent"], font=FONT_BOLD, padding=(12, 6), relief="flat")
        style.map("Accent.TButton",
                  background=[("disabled", p["surface2"]), ("pressed", p["selected_bg"]), ("active", p["accent"])],
                  foreground=[("disabled", p["muted"]), ("pressed", p["selected_fg"])])
        style.configure("Tool.TButton", background=p["surface"], foreground=p["text"],
                        bordercolor=p["border"], lightcolor=p["surface"], darkcolor=p["surface"],
                        padding=(8, 5), relief="flat")
        style.map("Tool.TButton",
                  background=[("active", p["surface2"]), ("pressed", p["surface3"])])
        style.configure("Nav.TButton", background=p["surface"], foreground=p["text"],
                        bordercolor=p["surface"], lightcolor=p["surface"], darkcolor=p["surface"],
                        padding=(12, 9), relief="flat", anchor="w", font=FONT_BASE)
        style.map("Nav.TButton", background=[("active", p["surface2"])], foreground=[("active", p["text"])])
        style.configure("NavSmall.TButton", background=p["surface"], foreground=p["text"],
                        bordercolor=p["surface"], lightcolor=p["surface"], darkcolor=p["surface"],
                        padding=(12, 5), relief="flat", anchor="w", font=FONT_SMALL)
        style.map("NavSmall.TButton", background=[("active", p["surface2"])])
        style.configure("NavActive.TButton", background=p["selected_bg"], foreground=p["selected_fg"],
                        bordercolor=p["selected_bg"], lightcolor=p["selected_bg"], darkcolor=p["selected_bg"],
                        padding=(12, 9), relief="flat", anchor="w", font=FONT_BOLD)
        style.map("NavActive.TButton", background=[("active", p["selected_bg"])],
                  foreground=[("active", p["selected_fg"])])
        style.configure("Toolbutton", background=p["surface"], foreground=p["text"], bordercolor=p["border"],
                        lightcolor=p["surface"], darkcolor=p["surface"], padding=(9, 5), relief="flat")
        style.map("Toolbutton",
                  background=[("selected", p["accent_soft"]), ("active", p["surface2"])],
                  foreground=[("selected", p["accent"])])
        style.configure("TEntry", fieldbackground=p["surface"], foreground=p["text"], bordercolor=p["border"],
                        lightcolor=p["border"], darkcolor=p["border"], insertcolor=p["text"], padding=(7, 5))
        style.map("TEntry", bordercolor=[("focus", p["accent"])], lightcolor=[("focus", p["accent"])],
                  darkcolor=[("focus", p["accent"])])
        style.configure("Search.TEntry", fieldbackground=p["surface"], foreground=p["text"],
                        bordercolor=p["border"], lightcolor=p["border"], darkcolor=p["border"],
                        insertcolor=p["text"], padding=(10, 6))
        style.map("Search.TEntry", bordercolor=[("focus", p["accent"])], lightcolor=[("focus", p["accent"])])
        style.configure("TCombobox", fieldbackground=p["surface"], foreground=p["text"], bordercolor=p["border"],
                        lightcolor=p["border"], darkcolor=p["border"], arrowcolor=p["muted"], padding=(6, 4))
        style.map("TCombobox",
                  fieldbackground=[("readonly", p["surface"])], foreground=[("readonly", p["text"])],
                  selectbackground=[("readonly", p["surface"])], selectforeground=[("readonly", p["text"])],
                  bordercolor=[("focus", p["accent"])])
        style.configure("TCheckbutton", background=p["bg"], foreground=p["text"], focuscolor=p["bg"],
                        indicatorbackground=p["surface"], indicatorforeground=p["accent"],
                        upperbordercolor=p["border_strong"], lowerbordercolor=p["border_strong"])
        style.map("TCheckbutton", background=[("active", p["bg"])], foreground=[("disabled", p["muted"])])
        style.configure("Card.TCheckbutton", background=p["surface"], foreground=p["text"],
                        focuscolor=p["surface"], indicatorbackground=p["surface"],
                        indicatorforeground=p["accent"], upperbordercolor=p["border_strong"],
                        lowerbordercolor=p["border_strong"])
        style.map("Card.TCheckbutton", background=[("active", p["surface"])])
        style.configure("TSpinbox", fieldbackground=p["surface"], foreground=p["text"], bordercolor=p["border"],
                        arrowcolor=p["muted"], lightcolor=p["border"], darkcolor=p["border"], padding=(6, 4))
        style.configure("TMenubutton", background=p["surface"], foreground=p["text"], bordercolor=p["border"],
                        lightcolor=p["surface"], darkcolor=p["surface"], padding=(8, 5), relief="flat")
        style.map("TMenubutton", background=[("active", p["surface2"])])
        style.configure("Treeview", background=p["surface"], fieldbackground=p["surface"], foreground=p["text"],
                        bordercolor=p["border"], borderwidth=0, rowheight=30, font=FONT_BASE)
        style.map("Treeview", background=[("selected", p["accent_soft"])],
                  foreground=[("selected", p["text"])])
        style.configure("Treeview.Heading", background=p["surface2"], foreground=p["muted"],
                        bordercolor=p["border"], relief="flat", padding=(6, 6), font=FONT_BOLD)
        style.map("Treeview.Heading", background=[("active", p["surface3"])])
        try:
            style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        except Exception:
            pass
        style.configure("TScrollbar", troughcolor=p["bg"], background=p["surface2"], bordercolor=p["bg"],
                        arrowcolor=p["muted"], darkcolor=p["surface2"], lightcolor=p["surface2"])
        style.map("TScrollbar", background=[("active", p["surface3"])])
        style.configure("TSeparator", background=p["border"])
        style.configure("Dl.Horizontal.TProgressbar", troughcolor=p["surface2"], background=p["accent"],
                        bordercolor=p["surface2"], lightcolor=p["accent"], darkcolor=p["accent"], thickness=6)
        try:
            self.option_add("*TCombobox*Listbox.background", p["surface"])
            self.option_add("*TCombobox*Listbox.foreground", p["text"])
            self.option_add("*TCombobox*Listbox.selectBackground", p["accent_soft"])
            self.option_add("*TCombobox*Listbox.selectForeground", p["text"])
            self.option_add("*TCombobox*Listbox.font", FONT_BASE)
        except Exception:
            pass

    # ---------------------------------------------------------- 主题切换
    def _style_menu(self, menu):
        p = self.palette
        try:
            menu.configure(background=p["surface"], foreground=p["text"],
                           activebackground=p["accent_soft"], activeforeground=p["text"],
                           disabledforeground=p["muted"], bd=0, relief="flat", font=FONT_BASE)
        except Exception:
            pass
        return menu

    def _restyle_raw_widgets(self):
        p = self.palette
        try:
            self.configure(bg=p["bg"])
        except Exception:
            pass
        prog = getattr(self, "progress", None)
        if prog is not None and prog.winfo_exists():
            prog.configure(bg=p["surface2"])
            try:
                prog.itemconfigure(self._prog_bar, fill=p["accent"])
            except Exception:
                pass
        log_text = getattr(self, "log_text", None)
        if log_text is not None and log_text.winfo_exists():
            log_text.configure(bg=p["surface"], fg=p["text"], insertbackground=p["text"],
                               selectbackground=p["accent_soft"], selectforeground=p["text"])
        detail_text = getattr(self, "detail_text", None)
        if detail_text is not None and detail_text.winfo_exists():
            detail_text.configure(bg=p["surface"], fg=p["text"], insertbackground=p["text"],
                                  selectbackground=p["accent_soft"], selectforeground=p["text"])
            detail_text.tag_configure("k", foreground=p["muted"])
            detail_text.tag_configure("ok", foreground=p["success"])
            detail_text.tag_configure("warn", foreground=p["warn"])
        cover = getattr(self, "detail_cover", None)
        if cover is not None and cover.winfo_exists():
            cover.configure(bg=p["surface2"], fg=p["muted"])
        cover_box = getattr(self, "detail_cover_box", None)
        if cover_box is not None and cover_box.winfo_exists():
            cover_box.configure(bg=p["surface2"])
        canvas = getattr(self, "grid_canvas", None)
        if canvas is not None and canvas.winfo_exists():
            canvas.configure(bg=p["bg"])
        inner = getattr(self, "grid_inner", None)
        if inner is not None and inner.winfo_exists():
            inner.configure(bg=p["bg"])
        tree = getattr(self, "tree", None)
        if tree is not None and tree.winfo_exists():
            tree.tag_configure("odd", background=p["row_alt"])
            tree.tag_configure("done", foreground=p["muted"])
        for menu in list(getattr(self, "_menus", [])):
            try:
                if menu.winfo_exists():
                    self._style_menu(menu)
            except Exception:
                pass
        if getattr(self, "grid_frame", None) is not None and self.grid_var.get():
            self._repaint_cells()

    def _apply_theme(self, name=None, save=True):
        if name:
            self.cfg["theme"] = name if name in THEMES else "light"
            if save:
                save_config(self.cfg)
        self.palette = theme_colors(self.cfg.get("theme") or "light")
        self._setup_style()
        self._restyle_raw_widgets()
        label = THEME_LABELS.get(self.cfg.get("theme") or "light", "柔光")
        for attr in ("theme_btn", "login_theme_btn"):
            w = getattr(self, attr, None)
            if w is not None and w.winfo_exists():
                w.configure(text=f"◐ {label}")
        main = getattr(self, "main_frame", None)
        if main is not None and main.winfo_exists() and main.winfo_ismapped():
            try:
                self.refresh_view()
            except Exception:
                pass

    def _set_theme(self, name):
        if name not in THEMES:
            return
        self._apply_theme(name)
        self.log(f"主题已切换：{THEME_LABELS.get(name, name)}")

    def _cycle_theme(self):
        cur = self.cfg.get("theme") or "light"
        nxt = THEME_ORDER[(THEME_ORDER.index(cur) + 1) % len(THEME_ORDER)] if cur in THEME_ORDER else "light"
        self._set_theme(nxt)

    def _setup_logging(self):
        root = logging.getLogger()
        for h in list(root.handlers):
            root.removeHandler(h)
        root.addHandler(QueueLogHandler(self.queue))
        root.setLevel(logging.INFO)

    # ---------------------------------------------------------- 登录页
    def _build_login_frame(self):
        f = ttk.Frame(self.container, style="TFrame")
        p = self.palette
        cur = self.cfg.get("theme") or "light"
        self.login_theme_btn = ttk.Button(f, text=f"◐ {THEME_LABELS.get(cur, '柔光')}",
                                          style="Tool.TButton", command=self._cycle_theme)
        self.login_theme_btn.place(relx=1.0, x=-18, y=14, anchor="ne")
        ttk.Label(f, text="● JMComic", style="LoginBrand.TLabel").place(x=20, y=14)

        box = ttk.Frame(f, style="Card.TFrame", padding=(30, 26))
        box.place(relx=0.5, rely=0.47, anchor="center")
        ttk.Label(box, text="欢迎回来", style="Title.TLabel").pack(anchor="w")
        ttk.Label(box, text=f"JMComic 收藏下载器 v{APP_VERSION} · 登录后管理收藏、下载与观看",
                  style="CardSub.TLabel").pack(anchor="w", pady=(4, 20))

        ttk.Label(box, text="账号", style="CardSub.TLabel").pack(anchor="w")
        self.user_var = tk.StringVar()
        self.user_combo = ttk.Combobox(box, textvariable=self.user_var, width=32)
        self.user_combo.pack(fill="x", pady=(2, 10))
        ttk.Label(box, text="密码", style="CardSub.TLabel").pack(anchor="w")
        self.pwd_var = tk.StringVar()
        self.pwd_entry = ttk.Entry(box, textvariable=self.pwd_var, width=34, show="*")
        self.pwd_entry.pack(fill="x", pady=(2, 8))

        opt = ttk.Frame(box, style="Card.TFrame")
        opt.pack(fill="x", pady=(0, 14))
        self.remember_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(opt, text="记住本机", variable=self.remember_var,
                        style="Card.TCheckbutton").pack(side="left")
        self.show_pwd_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(opt, text="显示密码", variable=self.show_pwd_var, style="Card.TCheckbutton",
                        command=self._toggle_pwd).pack(side="left", padx=(14, 0))

        self.login_btn = ttk.Button(box, text="登 录", width=30, style="Accent.TButton", command=self.do_login)
        self.login_btn.pack(fill="x", pady=(2, 0))
        self.login_status = ttk.Label(box, text="", style="CardSub.TLabel", wraplength=340)
        self.login_status.pack(anchor="w", pady=(12, 0))

        ttk.Label(f, text="账号资料只保存在本机 · 数据来自你登录的 JM 账号",
                  style="Sub.TLabel").place(relx=0.5, rely=0.93, anchor="center")
        self.user_combo.bind("<<ComboboxSelected>>", self._on_pick_account)
        self.pwd_entry.bind("<Return>", lambda e: self.do_login())
        self._refresh_accounts()
        self.user_combo.focus_set()
        return f

    def _toggle_pwd(self):
        self.pwd_entry.configure(show="" if self.show_pwd_var.get() else "*")

    def _refresh_accounts(self):
        names = [a.get("username", "") for a in self.cfg.get("accounts", []) if a.get("username")]
        self.user_combo.configure(values=names)
        last = self.cfg.get("last_user", "")
        if last and not self.user_var.get():
            self.user_var.set(last)
            self._on_pick_account()

    def _on_pick_account(self, _evt=None):
        name = self.user_var.get().strip()
        for a in self.cfg.get("accounts", []):
            if a.get("username") == name and a.get("password"):
                self.pwd_var.set(_unmask(a["password"]))
                return
        self.pwd_var.set("")

    def _show_login(self):
        self.main_frame.pack_forget()
        self.login_frame.pack(fill="both", expand=True)

    def _show_main(self):
        self.login_frame.pack_forget()
        self.main_frame.pack(fill="both", expand=True)

    # ---------------------------------------------------------- 登录动作
    def do_login(self):
        user = self.user_var.get().strip()
        pwd = self.pwd_var.get()
        if not user or not pwd:
            self.login_status.configure(text="请填写账号和密码")
            return
        self.login_btn.configure(state="disabled", text="登录中…")
        self.login_status.configure(text="正在登录，请稍候…")
        threading.Thread(target=self._login_worker, args=(user, pwd), daemon=True).start()

    def _login_worker(self, user, pwd):
        try:
            option = self._make_option(user, pwd)
            # 用 option.auth 登录：cookie 会写回 option，后续 new_jm_client 自动带上，
            # 换域名也不会丢登录态（直接 client.login 会因域名切换而 401）
            option.login_with_option_auth(force=True)
            client = option.new_jm_client()
            page, client = fetch_favorites_page(
                option, client, 1, tries=4,
                log=lambda m: self.queue.put(("log", m)))
            self.queue.put(("login_ok", (user, pwd, option, client, page.total)))
        except Exception as e:
            self.queue.put(("login_fail", f"{type(e).__name__}: {e}"))

    def _make_option(self, user, pwd):
        out_dir = self.cfg.get("out_dir") or os.path.join(app_dir(), "downloads")
        return build_option(
            user, pwd, out_dir,
            suffix=self.cfg.get("suffix", ".png"),
            image_threads=max(4, int(self.cfg.get("image_threads", 64))),
            photo_threads=max(1, int(self.cfg.get("photo_threads", 8))),
        )

    def _on_login_ok(self, payload):
        user, pwd, option, client, total = payload
        self.user, self.password, self.option, self.client = user, pwd, option, client
        self.login_btn.configure(state="normal", text="登 录")
        self.login_status.configure(text="")
        self._remember_account(user, pwd)
        self.records = load_records()
        self.done_cache = {}
        self.account_label.configure(text=f"账号：{user}")
        self._update_out_label()
        self._show_main()
        self.log(f"登录成功：{user}，收藏 {total} 部")
        self.refresh_favorites()

    def _remember_account(self, user, pwd):
        accounts = [a for a in self.cfg.get("accounts", []) if a.get("username") != user]
        if self.remember_var.get():
            accounts.insert(0, {"username": user, "password": _mask(pwd)})
        else:
            accounts.insert(0, {"username": user, "password": ""})
        self.cfg["accounts"] = accounts[:10]
        self.cfg["last_user"] = user
        save_config(self.cfg)
        self._refresh_accounts()

    # ---------------------------------------------------------- 主界面
    def _build_main_frame(self):
        f = ttk.Frame(self.container, style="TFrame")
        p = self.palette

        # ---------------- 顶栏：品牌 + 全局搜索 + 视图/账号动作
        top = ttk.Frame(f, style="Top.TFrame", padding=(14, 9))
        top.pack(fill="x")
        ttk.Label(top, text="JMComic", style="Brand.TLabel").pack(side="left")
        ttk.Label(top, text=f"v{APP_VERSION}", style="TopSub.TLabel").pack(side="left", padx=(6, 16))

        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(top, textvariable=self.search_var, width=34, style="Search.TEntry")
        self.search_entry.pack(side="left")
        self.search_entry.bind("<Return>", lambda e: self.do_search())
        self.search_var.trace_add("write", lambda *_: self.refresh_view())
        self.search_btn = ttk.Button(top, text="搜全网", style="Tool.TButton", command=self.do_search)
        self.search_btn.pack(side="left", padx=(6, 0))
        self.back_btn = ttk.Button(top, text="返回收藏", style="Tool.TButton", command=self.exit_search)

        self.grid_var = tk.BooleanVar(value=str(self.cfg.get("view_mode") or "list") == "grid")
        self.side_var = tk.BooleanVar(value=False)
        ttk.Button(top, text="切换账号", style="Tool.TButton", command=self.logout).pack(side="right", padx=(6, 0))
        self.theme_btn = ttk.Button(top, text=f"◐ {THEME_LABELS.get(self.cfg.get('theme') or 'light', '柔光')}",
                                    style="Tool.TButton", command=self._cycle_theme)
        self.theme_btn.pack(side="right", padx=(6, 0))
        self.side_chk = ttk.Checkbutton(top, text="详情", style="Toolbutton",
                                        variable=self.side_var, command=self._on_side_chk)
        self.side_chk.pack(side="right", padx=(6, 0))
        self.grid_chk = ttk.Checkbutton(top, text="封面", style="Toolbutton",
                                        variable=self.grid_var, command=self._on_grid_chk)
        self.grid_chk.pack(side="right", padx=(6, 0))
        ttk.Button(top, text="刷新收藏", style="Tool.TButton", command=self.refresh_favorites).pack(
            side="right", padx=(0, 6))

        # ---------------- 主体：左侧导航 + 主内容
        body = ttk.Frame(f, style="TFrame")
        body.pack(fill="both", expand=True, padx=14, pady=(12, 12))

        nav = ttk.Frame(body, style="Side.TFrame", width=196, padding=(8, 12))
        nav.pack(side="left", fill="y")
        nav.pack_propagate(False)
        ttk.Label(nav, text="资料库", style="SideHead.TLabel").pack(anchor="w", padx=6, pady=(0, 6))
        for key, label in (("all", "全部收藏"), ("new", "未下载"), ("done", "已下载")):
            b = ttk.Button(nav, text=label, style="Nav.TButton",
                           command=lambda k=key: self._set_nav(k))
            b.pack(fill="x", pady=1)
            self._nav_btns[key] = b
        ttk.Separator(nav, orient="horizontal").pack(fill="x", pady=(10, 8))
        ttk.Label(nav, text="分类", style="SideHead.TLabel").pack(anchor="w", padx=6, pady=(0, 4))
        self.cat_nav = ttk.Frame(nav, style="Side.TFrame")
        self.cat_nav.pack(fill="x")

        nav_bottom = ttk.Frame(nav, style="Side.TFrame")
        nav_bottom.pack(side="bottom", fill="x")
        ttk.Button(nav_bottom, text="下载记录", style="Tool.TButton",
                   command=self.open_records).pack(fill="x", pady=1)
        ttk.Button(nav_bottom, text="设置", style="Tool.TButton",
                   command=self.open_settings).pack(fill="x", pady=1)
        ttk.Separator(nav_bottom, orient="horizontal").pack(fill="x", pady=6)
        self.account_label = ttk.Label(nav_bottom, text="账号：-", style="Side.TLabel")
        self.account_label.pack(anchor="w")
        self.out_label = ttk.Label(nav_bottom, text="", style="SideSub.TLabel",
                                   wraplength=172, justify="left")
        self.out_label.pack(anchor="w", pady=(2, 0))

        content = ttk.Frame(body, style="TFrame")
        content.pack(side="left", fill="both", expand=True, padx=(14, 0))

        head = ttk.Frame(content, style="TFrame")
        head.pack(fill="x")
        self.header_title = ttk.Label(head, text="全部收藏", style="H1.TLabel")
        self.header_title.pack(side="left")
        self.count_label = ttk.Label(head, text="", style="Sub.TLabel")
        self.count_label.pack(side="left", padx=(12, 0), pady=(4, 0))

        bar = ttk.Frame(content, style="TFrame")
        bar.pack(fill="x", pady=(8, 8))
        ttk.Label(bar, text="分类", style="Sub.TLabel").pack(side="left")
        self.cat_var = tk.StringVar(value=CATEGORY_ALL)
        self.cat_combo = ttk.Combobox(bar, textvariable=self.cat_var, width=10, state="readonly",
                                      values=[CATEGORY_ALL])
        self.cat_combo.pack(side="left", padx=(4, 10))
        self.cat_combo.bind("<<ComboboxSelected>>", lambda e: self.refresh_view())
        ttk.Label(bar, text="排序", style="Sub.TLabel").pack(side="left")
        self.sort_var = tk.StringVar(value=self.cfg.get("sort_mode") or SORT_TIME_DESC)
        self.sort_combo = ttk.Combobox(bar, textvariable=self.sort_var, width=10, state="readonly",
                                       values=SORT_MODES)
        self.sort_combo.pack(side="left", padx=(4, 10))
        self.sort_combo.bind("<<ComboboxSelected>>", lambda e: self._on_sort_change())
        ttk.Button(bar, text="全选", style="Tool.TButton", command=self.check_all_view).pack(side="left")
        ttk.Button(bar, text="清空", style="Tool.TButton", command=self.clear_checked).pack(
            side="left", padx=(4, 0))
        self.only_new = tk.BooleanVar(value=bool(self.cfg.get("only_new", False)))
        ttk.Checkbutton(bar, text="只看未下载", variable=self.only_new,
                        command=self._toggle_only_new).pack(side="left", padx=(10, 0))

        ttk.Button(bar, text="下载", style="Accent.TButton", command=self.download_by_text).pack(
            side="right", padx=(4, 8))
        self.quick_var = tk.StringVar()
        qe = ttk.Entry(bar, textvariable=self.quick_var, width=14)
        qe.pack(side="right")
        qe.bind("<Return>", lambda e: self.download_by_text())
        ttk.Label(bar, text="序号/ID", style="Sub.TLabel").pack(side="right", padx=(0, 4))

        # 中部：列表/宫格 + 右侧详情侧栏（默认不打开）
        mid = ttk.Frame(content, style="TFrame")
        mid.pack(fill="both", expand=True)
        self.sidebar = self._build_sidebar(mid)     # 默认不 pack，即默认关闭
        table_wrap = ttk.Frame(mid, style="TFrame")
        table_wrap.pack(side="left", fill="both", expand=True)
        self.table_wrap = table_wrap
        cols = ("n", "id", "title", "author", "cat", "fav", "state")
        self.list_frame = ttk.Frame(table_wrap, style="TFrame")
        self.list_frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(self.list_frame, columns=cols, show="headings", selectmode="extended")
        heads = {"n": ("选 / 序号", 74), "id": ("相册ID", 84), "title": ("标题", 300),
                 "author": ("作者", 100), "cat": ("分类", 60), "fav": ("收藏", 80),
                 "state": ("状态", 66)}
        for c in cols:
            text, width = heads[c]
            self.tree.heading(c, text=text)
            anchor = "center" if c in ("n", "id", "cat", "fav", "state") else "w"
            self.tree.column(c, width=width, anchor=anchor, stretch=(c == "title"))
        vsb = ttk.Scrollbar(self.list_frame, orient="vertical", command=self.tree.yview)
        hsb = ttk.Scrollbar(self.list_frame, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        vsb.pack(side="right", fill="y")
        hsb.pack(side="bottom", fill="x")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Button-1>", self._on_tree_click)
        self.tree.bind("<Button-3>", self._on_tree_right)
        self.tree.bind("<space>", self._on_space)
        self.tree.bind("<Double-1>", self._on_tree_double)
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.tag_configure("odd", background=p["row_alt"])
        self.tree.tag_configure("done", foreground=p["muted"])

        # 封面宫格视图（与列表互斥显示）；是否显示留到界面搭完再判断
        self._build_grid(table_wrap)
        self.empty_label = ttk.Label(table_wrap, text="", style="Empty.TLabel", justify="center")

        # ---------------- 底部：进度 + 状态 + 动作
        bottom = ttk.Frame(content, style="Bottom.TFrame", padding=(10, 8))
        bottom.pack(fill="x", pady=(10, 0))
        self.progress = tk.Canvas(bottom, height=6, bd=0, highlightthickness=0, bg=p["surface2"])
        self.progress.pack(fill="x")
        self._prog_bar = self.progress.create_rectangle(0, 0, 0, 6, fill=p["accent"], width=0)
        self.progress.bind("<Configure>", lambda e: self._draw_progress())
        line = ttk.Frame(bottom, style="Bottom.TFrame")
        line.pack(fill="x", pady=(6, 0))
        self.status_label = ttk.Label(line, text="就绪", style="Bottom.TLabel")
        self.status_label.pack(side="left")
        self.grid_hint = ttk.Label(line, style="Bottom.TLabel",
                                   text="单击详情 · Ctrl 勾选 · Shift 连选")
        ttk.Button(line, text="日志", style="Tool.TButton", command=self.toggle_log).pack(
            side="right", padx=(6, 0))
        self.more_menu = self._style_menu(tk.Menu(self, tearoff=False))
        self.more_menu.add_command(label="导出收藏列表…", command=self.export_list)
        self.more_menu.add_command(label="打开下载目录", command=self.open_out_dir)
        self.more_menu.add_separator()
        self.more_menu.add_command(label="使用说明", command=self.show_help)
        self.more_btn = ttk.Menubutton(line, text="更多", style="Tool.TButton")
        self.more_btn["menu"] = self.more_menu
        self.more_btn.pack(side="right", padx=(6, 0))
        self.stop_btn = ttk.Button(line, text="停止", state="disabled", command=self.stop_download)
        self.stop_btn.pack(side="right", padx=(6, 0))
        self.dl_btn = ttk.Button(line, text="下载所选", style="Accent.TButton",
                                 command=self.download_checked)
        self.dl_btn.pack(side="right")
        self.search_prev_btn = ttk.Button(line, text="上一页",
                                          command=lambda: self.do_search(self.search_page_no - 1))
        self.search_next_btn = ttk.Button(line, text="下一页",
                                          command=lambda: self.do_search(self.search_page_no + 1))

        # —— 可折叠日志
        self.log_wrap = ttk.Frame(content, style="TFrame")
        self.log_head = ttk.Frame(self.log_wrap, style="TFrame")
        self.log_head.pack(fill="x")
        ttk.Label(self.log_head, text="运行日志", style="Sub.TLabel").pack(side="left")
        ttk.Button(self.log_head, text="清空", style="Tool.TButton", command=self.clear_log).pack(side="right")
        self.log_text = tk.Text(self.log_wrap, height=7, wrap="none", font=("Consolas", 9),
                                bg=p["surface"], fg=p["text"], insertbackground=p["text"],
                                selectbackground=p["accent_soft"], selectforeground=p["text"],
                                bd=0, highlightthickness=0)
        lsb = ttk.Scrollbar(self.log_wrap, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=lsb.set, state="disabled")
        self.log_text.pack(side="left", fill="both", expand=True, pady=(4, 0))
        lsb.pack(side="right", fill="y", pady=(4, 0))

        self._refresh_cat_nav()
        self._set_nav("all", refresh=False)
        self.bind_all("<Control-f>", self._focus_search, add="+")
        if self.grid_var.get():          # 上次退出时是封面视图，直接恢复
            self.list_frame.pack_forget()
            self.grid_frame.pack(fill="both", expand=True)
            self.grid_hint.pack(side="right", padx=(0, 10))
            self.after(60, self._grid_layout)
        return f

    def _focus_search(self, _evt=None):
        try:
            self.search_entry.focus_set()
            self.search_entry.selection_range(0, "end")
        except Exception:
            pass
        return "break"

    def _set_nav(self, key, refresh=True):
        self.nav_key = key if key in ("all", "new", "done") else "all"
        for k, btn in getattr(self, "_nav_btns", {}).items():
            try:
                btn.configure(style="NavActive.TButton" if k == self.nav_key else "Nav.TButton")
            except Exception:
                pass
        if refresh:
            self.refresh_view()

    def _set_cat(self, cat):
        self.cat_var.set(cat or CATEGORY_ALL)
        self.refresh_view()

    def _refresh_cat_nav(self):
        frame = getattr(self, "cat_nav", None)
        combo = getattr(self, "cat_combo", None)
        if frame is None or combo is None:
            return
        try:
            if not frame.winfo_exists():
                return
        except Exception:
            return
        for w in frame.winfo_children():
            w.destroy()
        try:
            values = [str(v) for v in combo["values"]]
        except Exception:
            values = [CATEGORY_ALL]
        cats = [CATEGORY_ALL] + [c for c in values if c != CATEGORY_ALL]
        items = self._current_items()
        counts = {}
        for it in items:
            key = it.get("category") or "其他"
            counts[key] = counts.get(key, 0) + 1
        cur = self.cat_var.get()
        for c in cats:
            n = len(items) if c == CATEGORY_ALL else counts.get(c, 0)
            ttk.Button(frame, text=f"{c}  {n}",
                       style="NavActive.TButton" if c == cur else "NavSmall.TButton",
                       command=lambda cc=c: self._set_cat(cc)).pack(fill="x", pady=1)

    def _update_out_label(self):
        out = self.cfg.get("out_dir", "")
        try:
            self.out_label.configure(text=f"输出：{out}")
        except Exception:
            pass

    def _update_out_label(self):
        self.out_label.configure(text=f"输出：{self.cfg.get('out_dir')}")

    # ---------------------------------------------------------- 详情侧栏
    def _build_sidebar(self, parent):
        p = self.palette
        box = ttk.Frame(parent, style="Card.TFrame", width=300, padding=(12, 10))
        box.pack_propagate(False)

        head = ttk.Frame(box, style="Card.TFrame")
        head.pack(fill="x")
        ttk.Label(head, text="漫画详情", style="CardStrong.TLabel").pack(side="left")
        ttk.Button(head, text="✕", width=3, style="Tool.TButton",
                   command=lambda: self._toggle_sidebar(False)).pack(side="right")

        self.detail_title = ttk.Label(box, text="在列表或封面中点选一部漫画",
                                      wraplength=268, justify="left", style="DetailTitle.TLabel")
        self.detail_title.pack(fill="x", pady=(8, 8))

        self.detail_cover_box = tk.Frame(box, bg=p["surface2"], width=COVER_BIG[0], height=COVER_BIG[1])
        self.detail_cover_box.pack(fill="x")
        self.detail_cover_box.pack_propagate(False)
        self.detail_cover = tk.Label(self.detail_cover_box, bg=p["surface2"], fg=p["muted"], text="封面")
        self.detail_cover.pack(fill="both", expand=True)
        self._detail_cover_img = None

        meta_wrap = ttk.Frame(box, style="Card.TFrame")
        meta_wrap.pack(fill="both", expand=True, pady=(8, 6))
        self.detail_text = tk.Text(meta_wrap, wrap="word", width=10, height=10, bd=0,
                                   highlightthickness=0, font=FONT_BASE,
                                   spacing1=1, spacing3=3, background=p["surface"],
                                   foreground=p["text"], insertbackground=p["text"])
        dsb = ttk.Scrollbar(meta_wrap, orient="vertical", command=self.detail_text.yview)
        self.detail_text.configure(yscrollcommand=dsb.set, state="disabled")
        dsb.pack(side="right", fill="y")
        self.detail_text.pack(side="left", fill="both", expand=True)
        self.detail_text.tag_configure("k", foreground=p["muted"])
        self.detail_text.tag_configure("h", font=FONT_BOLD)
        self.detail_text.tag_configure("ok", foreground=p["success"])
        self.detail_text.tag_configure("warn", foreground=p["warn"])

        act = ttk.Frame(box, style="Card.TFrame")
        act.pack(fill="x")
        ttk.Button(act, text="观看", style="Tool.TButton", command=self._watch_detail).pack(side="left")
        ttk.Button(act, text="下载这一部", style="Accent.TButton",
                   command=self._download_detail).pack(side="left", padx=(4, 0))
        act2 = ttk.Frame(box, style="Card.TFrame")
        act2.pack(fill="x", pady=(4, 0))
        self.detail_fav_btn = ttk.Button(act2, text="收藏", style="Tool.TButton",
                                         command=self._toggle_fav_detail)
        self.detail_fav_btn.pack(side="left")
        ttk.Button(act2, text="打开文件夹", style="Tool.TButton",
                   command=self._open_detail_dir).pack(side="left", padx=(4, 0))
        return box

    def _on_side_chk(self):
        # 勾选框的变量在 command 之前已经被 Tk 翻转，这里直接按变量当前值应用
        self._toggle_sidebar(self.side_var.get())

    def _on_grid_chk(self):
        self._toggle_view(self.grid_var.get())

    def _toggle_sidebar(self, force=None):
        want = self.side_var.get() if force is None else bool(force)
        self.side_var.set(want)
        if want:
            # before=table_wrap：让侧栏先拿到 300px，列表让位（否则被 Treeview 挤成一条）
            self.sidebar.pack(side="right", fill="y", padx=(8, 0), before=self.table_wrap)
            aid = self._current_aid()
            if not aid and self.view_items:
                aid = self.view_items[0][1]["album_id"]
                if self.tree.exists(aid):
                    self.tree.selection_set(aid)
            if aid:
                self._show_detail(aid)
            else:
                self._apply_detail("", {}, None)
        else:
            self.sidebar.pack_forget()
        if getattr(self, "grid_frame", None) is not None and self.grid_var.get():
            self.grid_canvas.update_idletasks()
            self._grid_layout()
            self.after(60, self._grid_layout)

    def _current_aid(self):
        sel = self.tree.selection() if hasattr(self, "tree") else ()
        if sel:
            return sel[0]
        return getattr(self, "detail_aid", "")

    def _item_of(self, aid):
        for it in getattr(self, "fav_items", []):
            if it["album_id"] == aid:
                return it
        for it in getattr(self, "search_items", []):
            if it["album_id"] == aid:
                return it
        return None

    def _is_fav(self, aid):
        it = self._item_of(aid)
        if it is None:
            return False
        if "is_fav" in it:
            return bool(it.get("is_fav"))
        return True          # 收藏列表里的条目默认都已收藏

    def _current_items(self):
        return self.search_items if getattr(self, "search_mode", False) else self.fav_items

    def _show_detail(self, aid):
        aid = str(aid or "")
        if not aid:
            return
        if aid == getattr(self, "detail_aid", "") and (
                getattr(self, "_detail_loaded", False) or getattr(self, "_detail_loading", False)):
            return
        self.detail_aid = aid
        self._detail_loaded = False
        self._detail_loading = False
        self._repaint_cells()          # 换选中部：更新宫格里的蓝色「当前」描边
        it = self._item_of(aid) or {}
        title = it.get("title") or aid
        if len(title) > 52:
            title = title[:51] + "…"
        self.detail_title.configure(text=title)
        self._apply_detail(aid, {
            "id": aid, "name": title, "authors": it.get("author", ""),
            "tags": it.get("tags", ""), "pages": "", "episodes": "",
            "desc": "", "loading": True,
        }, None, keep_cover=True)
        if not self.offline_demo:
            self._detail_loading = True
            threading.Thread(target=self._detail_worker, args=(aid,), daemon=True).start()

    def _detail_worker(self, aid):
        try:
            if not self.option:
                raise RuntimeError("未登录")
            cli = self.option.new_jm_client()
            detail = cli.get_album_detail(aid)
            try:
                cache = getattr(self, "_album_detail_cache", None)
                if cache is not None:
                    cache[aid] = detail
                    if len(cache) > 60:
                        for k in list(cache)[:20]:
                            cache.pop(k, None)
            except Exception:
                pass
            d = album_detail_dict(detail)
            cover_file = None
            try:
                cover_file = fetch_cover(cli, aid, "")
            except Exception:
                cover_file = None
            self.queue.put(("detail", (aid, d, cover_file)))
        except Exception as e:
            self.queue.put(("detail_fail", (aid, f"{type(e).__name__}: {e}")))

    def _apply_detail(self, aid, d, cover_file=None, keep_cover=False):
        d = d or {}
        self._detail_data = d
        if aid:
            it = self._item_of(aid) or {}
            title = d.get("name") or it.get("title") or aid
            self.detail_title.configure(text=title)
        t = self.detail_text
        t.configure(state="normal")
        t.delete("1.0", "end")

        def kv(k, v):
            if v in (None, "", 0) and k not in ("相册ID",):
                return
            t.insert("end", f"{k}　", "k")
            t.insert("end", f"{v}\n")

        kv("相册ID", aid or "-")
        kv("作者", d.get("authors"))
        kv("分类", (self._item_of(aid) or {}).get("category"))
        pages = d.get("pages")
        episodes = d.get("episodes")
        if pages or episodes:
            kv("页数 / 话数", f"{pages or '-'} 页 · {episodes or 1} 话")
        stat = []
        if d.get("views"):
            stat.append(f"浏览 {d['views']}")
        if d.get("likes"):
            stat.append(f"点赞 {d['likes']}")
        if d.get("comments"):
            stat.append(f"评论 {d['comments']}")
        if stat:
            kv("热度", " · ".join(stat))
        if d.get("pub"):
            kv("上传日期", d.get("pub"))
        if d.get("works"):
            kv("作品", d.get("works"))
        if d.get("actors"):
            kv("角色", d.get("actors"))

        if aid:
            done = self._is_done(aid)
            t.insert("end", "状态　", "k")
            t.insert("end", "已下载\n" if done else "未下载\n", "ok" if done else "warn")
            fav = self._is_fav(aid)
            t.insert("end", "收藏　", "k")
            t.insert("end", "已收藏\n" if fav else "未收藏\n", "ok" if fav else "warn")
            btn = getattr(self, "detail_fav_btn", None)
            if btn is not None:
                btn.configure(text="取消收藏" if fav else "收藏")
        if d.get("tags"):
            t.insert("end", "\n标签\n", "h")
            t.insert("end", d["tags"] + "\n")
        if d.get("desc"):
            t.insert("end", "\n简介\n", "h")
            t.insert("end", d["desc"] + "\n")
        if d.get("loading"):
            t.insert("end", "\n正在加载详情…\n", "k")
        if d.get("error"):
            t.insert("end", f"\n详情加载失败：{d['error']}\n", "warn")
        t.configure(state="disabled")

        if cover_file and os.path.exists(cover_file):
            try:
                im = Image.open(cover_file)
                im = im.convert("RGB")
                im.thumbnail(COVER_BIG)
                self._detail_cover_img = ImageTk.PhotoImage(im)
                self.detail_cover.configure(image=self._detail_cover_img, text="")
            except Exception:
                if not keep_cover:
                    self.detail_cover.configure(image="", text="封面加载失败")

    def _download_detail(self):
        aid = getattr(self, "detail_aid", "")
        if not aid:
            return
        self._start_download([(aid, self._title_of(aid))])

    def _watch_detail(self):
        aid = getattr(self, "detail_aid", "")
        if aid:
            self.open_reader(aid, self._title_of(aid))

    def open_reader(self, aid, title=""):
        aid = str(aid or "")
        if not aid:
            return
        try:
            if not hasattr(self, "_readers"):
                self._readers = {}
            w = self._readers.get(aid)
            if w is not None:
                try:
                    if w.winfo_exists():
                        w.lift()
                        w.focus_set()
                        return
                except Exception:
                    pass
            w = ReaderWindow(self, aid, title or self._title_of(aid))
            self._readers[aid] = w

            def _clear(_e=None, _w=w, _aid=aid):
                try:
                    if getattr(_e, "widget", None) is _w:
                        self._readers.pop(_aid, None)
                except Exception:
                    pass
            w.bind("<Destroy>", _clear, add="+")
        except Exception as e:
            self.log(f"打开观看窗口失败：{e}")

    def _open_detail_dir(self):
        aid = getattr(self, "detail_aid", "")
        if aid:
            self._open_album_dir(aid)

    def _on_tree_select(self, event=None):
        if not self.side_var.get():
            return
        sel = self.tree.selection()
        if sel:
            self._show_detail(sel[0])

    # ---------------------------------------------------------- 封面宫格视图
    def _build_grid(self, parent):
        self.grid_frame = ttk.Frame(parent)
        p = self.palette
        self.grid_canvas = tk.Canvas(self.grid_frame, bd=0, highlightthickness=0, bg=p["bg"])
        gsb = ttk.Scrollbar(self.grid_frame, orient="vertical", command=self.grid_canvas.yview)
        self.grid_canvas.configure(yscrollcommand=gsb.set)
        gsb.pack(side="right", fill="y")
        self.grid_canvas.pack(side="left", fill="both", expand=True)
        self.grid_inner = tk.Frame(self.grid_canvas, bg=p["bg"])
        self.grid_canvas.create_window(0, 0, window=self.grid_inner, anchor="nw")
        self.grid_canvas.bind("<Configure>", lambda e: self._grid_layout())
        self.grid_canvas.bind("<MouseWheel>", self._grid_wheel)
        self.grid_inner.bind("<MouseWheel>", self._grid_wheel)
        self._grid_cols = 4
        self._grid_anchor = ""
        self._cells = []
        self._thumb_cache = {}
        self._thumb_pending = set()
        self._thumb_q = queue.Queue()
        self._thumb_workers = []

    def _toggle_view(self, force=None):
        grid = self.grid_var.get() if force is None else bool(force)
        self.grid_var.set(grid)
        self.cfg["view_mode"] = "grid" if grid else "list"
        hint = getattr(self, "grid_hint", None)
        if grid:
            self.list_frame.pack_forget()
            self.grid_frame.pack(fill="both", expand=True)
            if hint is not None:
                hint.pack(side="right", padx=(0, 10))
            self.grid_canvas.update_idletasks()
            self._grid_layout()
        else:
            if hint is not None:
                hint.pack_forget()
            self.grid_frame.pack_forget()
            self.list_frame.pack(fill="both", expand=True)
            self.refresh_view()

    def _grid_wheel(self, event):
        if not self.grid_var.get():
            return
        step = -1 if event.delta > 0 else 1
        self.grid_canvas.yview_scroll(step * 3, "units")
        self.after(15, self._grid_render)

    def _grid_layout(self, *_):
        if not getattr(self, "grid_frame", None) or not self.grid_var.get():
            return
        self._grid_render()

    def _make_cell(self):
        p = self.palette
        fr = tk.Frame(self.grid_inner, bg=p["surface"], highlightthickness=1,
                      highlightbackground=p["surface"])
        box = tk.Frame(fr, bg=p["surface2"], width=THUMB_SIZE[0], height=THUMB_SIZE[1])
        box.pack(pady=(4, 0))
        box.pack_propagate(False)          # 固定像素尺寸，占位文字不会把格子撑变形
        img = tk.Label(box, bg=p["surface2"], fg=p["muted"], bd=0, text="")
        img.pack(fill="both", expand=True)
        star = tk.Label(box, bg=p["surface2"], fg=p["accent"], text="", bd=0,
                        font=("Segoe UI Symbol", 11))
        star.place(relx=1.0, x=-6, y=4, anchor="ne")
        name = tk.Label(fr, bg=p["surface"], fg=p["text"], wraplength=CELL_W - 20, justify="center",
                        font=FONT_SMALL)
        name.pack(fill="x", padx=4, pady=(3, 2))
        cell = {"frame": fr, "box": box, "img": img, "star": star, "name": name, "aid": ""}
        for w in (fr, box, img, star, name):
            w.bind("<Button-1>", lambda e, c=cell: self._cell_click(c, e))
            w.bind("<Button-3>", lambda e, c=cell: self._cell_right(e, c))
            w.bind("<MouseWheel>", self._grid_wheel)
            w.bind("<Enter>", lambda e, c=cell: self._cell_hover(c, True))
            w.bind("<Leave>", lambda e, c=cell: self._cell_hover(c, False))
        return cell

    def _cell_hover(self, cell, on):
        aid = cell.get("aid")
        if not aid:
            return
        p = self.palette
        if not on:
            # 指针只是移进格子的子控件时不算离开
            try:
                w = self.winfo_containing(*self.winfo_pointerxy())
                fr = str(cell["frame"])
                if w is not None and (w is cell["frame"] or str(w).startswith(fr + ".")):
                    return
            except Exception:
                pass
        if aid in self.checked:
            border = p["success"]
        elif aid == getattr(self, "detail_aid", ""):
            border = p["accent"]
        elif on:
            border = p["border_strong"]
        else:
            border = p["surface"]
        try:
            cell["frame"].configure(highlightbackground=border)
        except Exception:
            pass

    def _grid_render(self):
        if not self.grid_var.get():
            return
        items = getattr(self, "view_items", [])
        # 每次渲染都按当前画布宽度重算列数与内容高度，侧栏开关/窗口缩放后自动纠正
        w = max(200, self.grid_canvas.winfo_width())
        cols = max(1, int((w - 16) // CELL_W))
        self._grid_cols = cols
        rows_total = (len(items) + cols - 1) // max(1, cols)
        inner_h = max(1, rows_total * CELL_H + 10)
        if (getattr(self, "_grid_w", 0), getattr(self, "_grid_h", 0)) != (w, inner_h):
            self._grid_w, self._grid_h = w, inner_h
            self.grid_inner.configure(width=w, height=inner_h)
            self.grid_canvas.configure(scrollregion=(0, 0, w, inner_h))
        try:
            top = self.grid_canvas.canvasy(0)
            h = max(1, self.grid_canvas.winfo_height())
        except Exception:
            top, h = 0, 600
        total_rows = (len(items) + cols - 1) // max(1, cols)
        row0 = max(0, int(top // CELL_H))
        row1 = min(total_rows, row0 + int(h // CELL_H) + 2)
        need = max(1, (row1 - row0) * cols)
        while len(self._cells) < need:
            self._cells.append(self._make_cell())

        k = 0
        for r in range(row0, row1):
            for c in range(cols):
                idx = r * cols + c
                if k >= len(self._cells):
                    break
                cell = self._cells[k]
                k += 1
                if idx >= len(items):
                    cell["frame"].place_forget()
                    cell["aid"] = ""
                    continue
                aid, it = items[idx][1]["album_id"], items[idx][1]
                cell["aid"] = aid
                cell["item"] = it
                cell["frame"].place(x=8 + c * CELL_W, y=4 + r * CELL_H,
                                    width=CELL_W - 8, height=CELL_H - 8)
                self._fill_cell(cell, aid, it)
        for cell in self._cells[k:]:
            cell["frame"].place_forget()

    def _fill_cell(self, cell, aid, it):
        p = self.palette
        checked = aid in self.checked
        done = self._is_done(aid)
        title = it.get("title", "")
        if len(title) > 34:
            title = title[:33] + "…"
        prefix = "☑ " if checked else ""
        if getattr(self, "search_mode", False):
            prefix = ("★ " if self._is_fav(aid) else "☆ ") + prefix
        cell["name"].configure(text=prefix + title, bg=p["surface"],
                               fg=p["muted"] if done else p["text"])
        cell["frame"].configure(bg=p["surface"])
        cell["box"].configure(bg=p["surface2"])
        cell["img"].configure(bg=p["surface2"])
        star = cell.get("star")
        if star is not None:
            fav = self._is_fav(aid)
            star.configure(text="★" if fav else "☆", bg=p["surface2"],
                           fg=p["accent"] if fav else p["muted"])
        if checked:
            border = p["success"]                       # 已勾选：绿框
        elif aid == getattr(self, "detail_aid", ""):
            border = p["accent"]                        # 当前详情：强调色框
        else:
            border = p["surface"]
        cell["frame"].configure(highlightbackground=border)
        photo = self._thumb_cache.get(aid)
        if photo is not None:
            cell["img"].configure(image=photo, text="")
        else:
            cell["img"].configure(image="", text="⋯")
            self._request_thumb(aid)

    def _request_thumb(self, aid):
        if aid in self._thumb_cache or aid in self._thumb_pending:
            return
        if os.path.exists(cover_path(aid, "_3x4")):
            self.queue.put(("thumb", aid))
            return
        self._thumb_pending.add(aid)
        self._ensure_thumb_workers()
        self._thumb_q.put(aid)

    def _ensure_thumb_workers(self):
        if self._thumb_workers:
            return
        n = max(1, min(8, int(self.cfg.get("cover_workers") or 4)))
        for _ in range(n):
            t = threading.Thread(target=self._thumb_worker, daemon=True)
            t.start()
            self._thumb_workers.append(t)

    def _thumb_worker(self):
        while not getattr(self, "_closing", False):
            aid = self._thumb_q.get()
            if aid is None:
                return
            try:
                if not os.path.exists(cover_path(aid, "_3x4")):
                    if not self.option:
                        raise RuntimeError("未登录")
                    fetch_cover(self.option.new_jm_client(), aid, "_3x4")
                self.queue.put(("thumb", aid))
            except Exception:
                self.queue.put(("thumb_fail", aid))
            finally:
                self._thumb_pending.discard(aid)

    def _load_thumb(self, aid):
        if aid in self._thumb_cache:
            self._grid_update_aid(aid)
            return
        p = cover_path(aid, "_3x4")
        if not os.path.exists(p):
            return
        try:
            im = Image.open(p).convert("RGB")
        except Exception:
            return
        im.thumbnail(THUMB_SIZE)
        try:
            _rgb = tuple(c // 256 for c in self.winfo_rgb(self.palette["surface2"]))
        except Exception:
            _rgb = (242, 242, 242)
        canvas_img = Image.new("RGB", THUMB_SIZE, _rgb)
        canvas_img.paste(im, ((THUMB_SIZE[0] - im.width) // 2, (THUMB_SIZE[1] - im.height) // 2))
        try:
            self._thumb_cache[aid] = ImageTk.PhotoImage(canvas_img)
        except Exception:
            return
        if len(self._thumb_cache) > 220:      # 控制内存：丢最早的
            for k in list(self._thumb_cache.keys())[:60]:
                self._thumb_cache.pop(k, None)
        self._grid_update_aid(aid)

    def _grid_update_aid(self, aid):
        for cell in self._cells:
            if cell.get("aid") == aid:
                photo = self._thumb_cache.get(aid)
                if photo is not None:
                    cell["img"].configure(image=photo, text="")

    def _cell_click(self, cell, event=None):
        """单击 = 打开详情；Ctrl+左键 = 勾选/取消这一部；Shift+左键 = 从上一部到这里整段勾选。"""
        aid = cell.get("aid")
        if not aid:
            return
        state = 0
        if event is not None:
            try:
                state = int(event.state)
            except Exception:
                state = 0
        ctrl = bool(state & 0x0004)          # Control
        shift = bool(state & 0x0001)         # Shift
        if ctrl or shift:
            if shift:
                self._check_range(aid)
            else:
                self.toggle_check(aid)
            self._grid_anchor = aid
            return
        self._grid_anchor = aid
        if not self.side_var.get():
            self.detail_aid = aid
            self._toggle_sidebar(True)
        self._show_detail(aid)
        self._repaint_cells([aid])

    def _check_range(self, aid):
        """Shift+左键：从锚点（上次点过的格子）到 aid 的整段加进勾选。"""
        ids = [it["album_id"] for _i, it in self.view_items]
        if aid not in ids:
            return
        j = ids.index(aid)
        anchor = getattr(self, "_grid_anchor", "")
        if not anchor or anchor not in ids:
            self.checked.add(aid)
            self._sync_check_marks([aid])
            self._repaint_cells([aid])
            self._update_counts()
            return
        i = ids.index(anchor)
        lo, hi = (i, j) if i <= j else (j, i)
        picked = ids[lo:hi + 1]
        for x in picked:
            self.checked.add(x)
        self._sync_check_marks(picked)
        self._repaint_cells(picked)
        self._update_counts()

    def _sync_check_marks(self, ids=None):
        """把勾选状态同步到列表视图的「☐/☑」列（宫格里勾完切回列表也一致）。"""
        for aid in (ids if ids is not None else list(self.checked)):
            if self.tree.exists(aid):
                vals = list(self.tree.item(aid, "values"))
                parts = str(vals[0]).split(" ", 1)
                mark = "☑" if aid in self.checked else "☐"
                vals[0] = ("%s %s" % (mark, parts[1] if len(parts) > 1 else "")).strip()
                self.tree.item(aid, values=vals)

    def _repaint_cells(self, ids=None):
        """只重画受影响的宫格格子（勾选/当前详情高亮），不重建、不重新解码缩略图。"""
        if not getattr(self, "grid_frame", None) or not self.grid_var.get():
            return
        want = None if ids is None else set(ids)
        for cell in self._cells:
            aid = cell.get("aid")
            if not aid or (want is not None and aid not in want):
                continue
            it = cell.get("item") or self._item_of(aid) or {"album_id": aid, "title": aid}
            self._fill_cell(cell, aid, it)

    def _cell_right(self, event, cell):
        aid = cell.get("aid")
        if not aid:
            return
        self._show_detail(aid) if self.side_var.get() else None
        menu = tk.Menu(self, tearoff=False)
        menu.add_command(label="观看", command=lambda a=aid: self.open_reader(a, self._title_of(a)))
        menu.add_command(label="查看详情", command=lambda: (self._toggle_sidebar(True), self._show_detail(aid)))
        menu.add_command(label="下载这一部",
                         command=lambda: self._start_download([(aid, self._title_of(aid))]))
        fav_label = "取消收藏" if self._is_fav(aid) else "收藏"
        menu.add_command(label=fav_label, command=lambda a=aid: self.toggle_favorite([a]))
        menu.add_command(label="勾选 / 取消勾选", command=lambda: self.toggle_check(aid))
        menu.add_command(label="下载所有勾选项", command=self.download_checked)
        menu.add_separator()
        menu.add_command(label="标记为已下载", command=lambda: self._mark_done([aid]))
        menu.add_command(label="取消已下载标记", command=lambda: self._mark_undone([aid]))
        menu.add_separator()
        menu.add_command(label="打开文件夹", command=lambda: self._open_album_dir(aid))
        menu.add_command(label="复制标题", command=lambda: self._copy(self._title_of(aid)))
        menu.tk_popup(event.x_root, event.y_root)


    def toggle_log(self, force=None):
        want = (not self._log_visible) if force is None else bool(force)
        self._log_visible = want
        if want:
            self.log_wrap.pack(fill="both", expand=False, pady=(8, 0))
        else:
            self.log_wrap.pack_forget()

    def clear_log(self):
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    # ---------------------------------------------------------- 设置
    def open_settings(self):
        if self._settings_win is not None and self._settings_win.winfo_exists():
            self._settings_win.lift()
            self._settings_win.focus_set()
            return
        win = tk.Toplevel(self)
        self._settings_win = win
        win.title("设置")
        win.transient(self)
        win.geometry("780x540")
        win.minsize(740, 500)
        win.configure(bg=self.palette["bg"])
        win.bind("<Escape>", lambda e: win.destroy())

        wrap = ttk.Frame(win, style="TFrame", padding=(14, 14))
        wrap.pack(fill="both", expand=True)
        footer = ttk.Frame(wrap, style="TFrame")
        footer.pack(side="bottom", fill="x", pady=(12, 0))

        side = ttk.Frame(wrap, style="Side.TFrame", width=150, padding=(8, 10))
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        ttk.Label(side, text="设置", style="SideHead.TLabel").pack(anchor="w", padx=6, pady=(0, 8))
        content = ttk.Frame(wrap, style="TFrame")
        content.pack(side="left", fill="both", expand=True, padx=(16, 0))

        out_var = tk.StringVar(value=self.cfg.get("out_dir", ""))
        suffix_labels = [s[0] for s in SUFFIX_CHOICES]
        cur = next((s[0] for s in SUFFIX_CHOICES if s[1] == self.cfg.get("suffix", ".png")), suffix_labels[0])
        suffix_var = tk.StringVar(value=cur)
        workers_var = tk.StringVar(value=str(self.cfg.get("album_workers", 4)))
        images_var = tk.StringVar(value=str(self.cfg.get("image_threads", 64)))
        photos_var = tk.StringVar(value=str(self.cfg.get("photo_threads", 8)))
        skip_var = tk.BooleanVar(value=bool(self.cfg.get("skip_exist", True)))
        theme_var = tk.StringVar(value=self.cfg.get("theme") or "light")

        pages = {}
        nav_btns = {}

        def make_page(key, title, sub):
            pg = ttk.Frame(content, style="TFrame")
            ttk.Label(pg, text=title, style="H1.TLabel").pack(anchor="w")
            ttk.Label(pg, text=sub, style="Sub.TLabel").pack(anchor="w", pady=(2, 14))
            pages[key] = pg

        def show(key):
            for k, pg in pages.items():
                if k == key:
                    pg.pack(fill="both", expand=True)
                else:
                    pg.pack_forget()
            for k, b in nav_btns.items():
                b.configure(style="NavActive.TButton" if k == key else "Nav.TButton")

        make_page("general", "常规", "下载目录与图片格式")
        make_page("download", "下载", "并发与跳过策略（越大越快，也越容易被限流）")
        make_page("appear", "外观", "主题会立即应用到整个界面")
        make_page("data", "数据", "下载记录与封面缓存的存放位置")

        # ---- 常规
        pg = pages["general"]
        form = ttk.Frame(pg, style="TFrame")
        form.pack(fill="x")
        form.columnconfigure(1, weight=1)
        ttk.Label(form, text="下载目录", style="Sub.TLabel").grid(row=0, column=0, sticky="w", pady=8)
        ttk.Entry(form, textvariable=out_var, width=40).grid(row=0, column=1, sticky="we", padx=(10, 6), pady=8)

        def pick():
            d = filedialog.askdirectory(title="选择下载目录", initialdir=out_var.get() or app_dir())
            if d:
                out_var.set(d)

        ttk.Button(form, text="浏览…", style="Tool.TButton", command=pick).grid(row=0, column=2, pady=8)
        ttk.Label(form, text="图片格式", style="Sub.TLabel").grid(row=1, column=0, sticky="w", pady=8)
        ttk.Combobox(form, textvariable=suffix_var, values=suffix_labels, state="readonly",
                     width=30).grid(row=1, column=1, sticky="w", padx=(10, 6), pady=8)
        ttk.Checkbutton(form, text="跳过已下载的漫画（目录里已有图片就跳过）", variable=skip_var).grid(
            row=2, column=0, columnspan=3, sticky="w", pady=(10, 0))

        # ---- 下载
        pg = pages["download"]
        form2 = ttk.Frame(pg, style="TFrame")
        form2.pack(fill="x")
        rows = [
            ("同时下载部数", workers_var, 1, 8, 1, "1-8，网络差时调小"),
            ("每部图片并发", images_var, 8, 128, 4, "单部内部并行下载的图片数，速度主要看它"),
            ("每部章节并发", photos_var, 1, 16, 1, "单本多章节的并行数"),
        ]
        for r, (label, var, lo, hi, inc, hint) in enumerate(rows):
            ttk.Label(form2, text=label, style="Sub.TLabel").grid(row=r, column=0, sticky="w", pady=8)
            ttk.Spinbox(form2, from_=lo, to=hi, increment=inc, textvariable=var,
                        width=10).grid(row=r, column=1, sticky="w", padx=(10, 10), pady=8)
            ttk.Label(form2, text=hint, style="Sub.TLabel").grid(row=r, column=2, sticky="w", pady=8)
        ttk.Label(pg, text="提示：默认每部 64 并发；若日志里大量失败重试，把它降到 32-48 更稳。",
                  style="Sub.TLabel", wraplength=520, justify="left").pack(anchor="w", pady=(10, 0))

        # ---- 外观
        pg = pages["appear"]
        cards_row = ttk.Frame(pg, style="TFrame")
        cards_row.pack(anchor="w")
        theme_cards = {}

        def refresh_cards():
            cur_t = theme_var.get()
            for k, card in theme_cards.items():
                sel = (k == cur_t)
                card.configure(highlightbackground=self.palette["accent"] if sel else self.palette["border"],
                               highlightthickness=2 if sel else 1)
                card._chk.configure(text="✓ 当前" if sel else "选择")

        def pick_theme(k):
            theme_var.set(k)
            refresh_cards()

        for k in THEME_ORDER:
            t = THEMES[k]
            card = tk.Frame(cards_row, bg=t["surface"], highlightthickness=1,
                            highlightbackground=t["border"], padx=12, pady=10, cursor="hand2",
                            width=200, height=190)
            card.pack(side="left", padx=(0, 10))
            card.pack_propagate(False)
            w_name = tk.Label(card, text=THEME_LABELS[k], bg=t["surface"], fg=t["text"], font=FONT_BOLD)
            w_name.pack(anchor="w")
            sw = tk.Frame(card, bg=t["surface"])
            sw.pack(anchor="w", pady=(8, 6))
            for c in ("bg", "surface2", "accent", "selected_bg"):
                tk.Frame(sw, bg=t[c], width=26, height=18, highlightthickness=1,
                         highlightbackground=t["border"]).pack(side="left", padx=(0, 4))
            w_desc = tk.Label(card, text=THEME_DESCS[k], bg=t["surface"], fg=t["muted"],
                              wraplength=170, justify="left", font=FONT_SMALL)
            w_desc.pack(anchor="w")
            chk = tk.Label(card, text="选择", bg=t["surface"], fg=t["accent"], font=FONT_SMALL)
            chk.pack(anchor="w", pady=(10, 0))
            card._chk = chk
            for w in (card, w_name, sw, w_desc, chk):
                w.bind("<Button-1>", lambda e, kk=k: pick_theme(kk))
            for sub in sw.winfo_children():
                sub.bind("<Button-1>", lambda e, kk=k: pick_theme(kk))
            theme_cards[k] = card
        refresh_cards()
        ttk.Label(pg, text="切换主题会同时更新窗口、列表、宫格、侧栏、弹窗与菜单的颜色。",
                  style="Sub.TLabel").pack(anchor="w", pady=(16, 0))

        # ---- 数据
        pg = pages["data"]
        ttk.Label(pg, text=f"下载记录：{records_path()}", style="Sub.TLabel",
                  wraplength=520, justify="left").pack(anchor="w", pady=(0, 6))
        ttk.Label(pg, text=f"封面缓存：{covers_dir()}", style="Sub.TLabel",
                  wraplength=520, justify="left").pack(anchor="w", pady=(0, 12))

        def open_path(path):
            try:
                os.makedirs(path, exist_ok=True)
                os.startfile(path)
            except Exception as exc:
                messagebox.showinfo("提示", f"打开失败：{exc}", parent=win)

        btns2 = ttk.Frame(pg, style="TFrame")
        btns2.pack(anchor="w")
        ttk.Button(btns2, text="打开下载目录", style="Tool.TButton",
                   command=lambda: open_path(self.cfg.get("out_dir") or "")).pack(side="left")
        ttk.Button(btns2, text="打开记录所在目录", style="Tool.TButton",
                   command=lambda: open_path(os.path.dirname(records_path()))).pack(side="left", padx=(6, 0))
        ttk.Button(btns2, text="打开封面缓存", style="Tool.TButton",
                   command=lambda: open_path(covers_dir())).pack(side="left", padx=(6, 0))

        def clear_covers():
            import glob
            files = glob.glob(os.path.join(covers_dir(), "*"))
            if not files:
                messagebox.showinfo("提示", "封面缓存已经是空的", parent=win)
                return
            if not messagebox.askyesno("清理封面缓存",
                                       f"将删除 {len(files)} 个缓存文件（不影响已下载的漫画），继续吗？",
                                       parent=win):
                return
            n = 0
            for f in files:
                try:
                    os.remove(f)
                    n += 1
                except Exception:
                    pass
            self._thumb_cache = {}
            self.log(f"已清理封面缓存 {n} 个文件")
            messagebox.showinfo("提示", f"已清理 {n} 个封面缓存文件", parent=win)

        ttk.Button(pg, text="清理封面缓存", style="Tool.TButton", command=clear_covers).pack(
            anchor="w", pady=(14, 0))

        # ---- 左侧导航
        specs = [("general", "常规"), ("download", "下载"), ("appear", "外观"), ("data", "数据")]
        for key, label in specs:
            b = ttk.Button(side, text=label, style="Nav.TButton",
                           command=lambda k=key: show(k))
            b.pack(fill="x", pady=1)
            nav_btns[key] = b

        # ---- 底部按钮
        def save():
            try:
                workers = max(1, min(8, int(workers_var.get())))
                images = max(4, min(128, int(images_var.get())))
                photos = max(1, min(16, int(photos_var.get())))
            except Exception:
                show("download")
                messagebox.showinfo("提示", "并发数请填写数字", parent=win)
                return
            suffix = dict((s[0], s[1]) for s in SUFFIX_CHOICES).get(suffix_var.get(), ".png")
            self.cfg.update({
                "out_dir": out_var.get().strip() or self.cfg.get("out_dir"),
                "suffix": suffix,
                "album_workers": workers,
                "image_threads": images,
                "photo_threads": photos,
                "skip_exist": bool(skip_var.get()),
                "theme": theme_var.get() if theme_var.get() in THEMES else "light",
            })
            save_config(self.cfg)
            self._update_out_label()
            self.log(f"设置已保存：部数并发 {workers}，图片并发 {images}，章节并发 {photos}，"
                     f"格式 {suffix or '原格式'}，主题 {THEME_LABELS.get(self.cfg['theme'], self.cfg['theme'])}")
            self._apply_theme(self.cfg.get("theme"), save=False)
            win.destroy()

        ttk.Button(footer, text="取消", style="Tool.TButton", command=win.destroy).pack(
            side="right", padx=(6, 0))
        ttk.Button(footer, text="保存", style="Accent.TButton", command=save).pack(side="right")

        self._settings_show = show
        show("general")
        win.grab_set()

    # ---------------------------------------------------------- 下载记录
    def open_records(self):
        if self._records_win is not None and self._records_win.winfo_exists():
            self._records_win.lift()
            self._records_refresh_list()
            return

        win = tk.Toplevel(self)
        win.title("下载记录")
        win.geometry("920x620")
        win.minsize(780, 440)
        win.transient(self)
        win.configure(bg=self.palette["bg"])
        self._records_win = win

        wrap = ttk.Frame(win, padding=(16, 14))
        wrap.pack(fill="both", expand=True)

        head = ttk.Frame(wrap, style="TFrame")
        head.pack(fill="x", pady=(0, 10))
        ttk.Label(head, text="下载记录", style="H1.TLabel").pack(side="left")
        ttk.Label(head, text=f"{records_path()}", style="Sub.TLabel").pack(side="left", padx=(12, 0), pady=(4, 0))

        bar = ttk.Frame(wrap)
        bar.pack(fill="x", pady=(8, 6))
        ttk.Label(bar, text="手动添加").pack(side="left")
        self.rec_entry_var = tk.StringVar()
        e = ttk.Entry(bar, textvariable=self.rec_entry_var, width=30)
        e.pack(side="left", padx=(6, 6))
        e.bind("<Return>", lambda _e: self.records_add_manual())
        ttk.Button(bar, text="添加", width=6, style="Tool.TButton",
                   command=self.records_add_manual).pack(side="left")
        ttk.Label(bar, text="（序号 3,12,40-45 或相册ID）", style="Sub.TLabel").pack(side="left", padx=(6, 0))
        ttk.Button(bar, text="添加主列表勾选项", width=16, style="Tool.TButton",
                   command=self.records_add_checked).pack(side="right")

        cols = ("id", "title", "chapters", "images", "ts", "dir")
        self.rec_tree = ttk.Treeview(wrap, columns=cols, show="headings", selectmode="extended")
        heads = {"id": ("相册ID", 92), "title": ("标题", 380), "chapters": ("话数", 60),
                 "images": ("图片", 62), "ts": ("下载时间", 130), "dir": ("目录", 240)}
        for c in cols:
            text, width = heads[c]
            self.rec_tree.heading(c, text=text)
            self.rec_tree.column(c, width=width, stretch=(c in ("title", "dir")),
                                 anchor="center" if c in ("id", "chapters", "images") else "w")
        bottom = ttk.Frame(wrap)
        bottom.pack(side="bottom", fill="x", pady=(8, 0))
        self.rec_count = ttk.Label(bottom, text="", style="Sub.TLabel")
        self.rec_count.pack(side="left")
        ttk.Button(bottom, text="关闭", width=7, style="Tool.TButton",
                   command=win.destroy).pack(side="right")
        ttk.Button(bottom, text="清空全部", width=9, style="Tool.TButton",
                   command=self.records_clear).pack(side="right", padx=(6, 0))
        ttk.Button(bottom, text="删除选中", width=9, style="Tool.TButton",
                   command=self.records_delete).pack(side="right", padx=(6, 0))
        ttk.Button(bottom, text="导入…", width=7, style="Tool.TButton",
                   command=self.records_import).pack(side="right", padx=(6, 0))
        ttk.Button(bottom, text="导出…", width=7, style="Accent.TButton",
                   command=self.records_export).pack(side="right", padx=(6, 0))

        hsb = ttk.Scrollbar(wrap, orient="horizontal", command=self.rec_tree.xview)
        hsb.pack(side="bottom", fill="x", pady=(4, 0))
        vsb = ttk.Scrollbar(wrap, orient="vertical", command=self.rec_tree.yview)
        vsb.pack(side="right", fill="y")
        self.rec_tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.rec_tree.pack(side="left", fill="both", expand=True)
        self.rec_tree.bind("<Double-1>", self._records_open_dir)
        self._records_refresh_list()

    def _records_refresh_list(self):
        tree = getattr(self, "rec_tree", None)
        if tree is None or not tree.winfo_exists():
            return
        tree.delete(*tree.get_children())
        rows = sorted(self.records.values(), key=lambda r: str(r.get("ts", "")), reverse=True)
        for r in rows:
            tree.insert("", "end", iid=str(r.get("id")),
                        values=(r.get("id", ""), (r.get("title") or "")[:80],
                                r.get("chapters", 0), r.get("images", 0),
                                r.get("ts", ""), r.get("dir", "")))
        if hasattr(self, "rec_count"):
            self.rec_count.configure(text=f"共 {len(rows)} 条记录")

    def _records_open_dir(self, event):
        iid = self.rec_tree.identify_row(event.y)
        if not iid:
            return
        rec = self.records.get(iid) or {}
        d = rec.get("dir") or ""
        if d and os.path.isdir(d):
            try:
                os.startfile(d)
            except Exception as e:
                self.log(f"打开目录失败：{e}")
        else:
            self.log(f"{iid} 的记录里没有可用目录")

    def records_add_manual(self):
        text = (self.rec_entry_var.get() or "").strip()
        if not text:
            return
        tokens = parse_selection(text)
        by_idx = {i: it for i, it in enumerate(self.fav_items, 1)}
        known = {it["album_id"]: it for it in self.fav_items}
        added = []
        for t in tokens:
            aid = None
            if t in by_idx:
                aid = by_idx[t]["album_id"]
            elif str(t) in known:
                aid = str(t)
            elif str(t).isdigit() and len(str(t)) >= 4:
                aid = str(t)
            if not aid:
                continue
            it = known.get(aid) or {}
            rec = self.records.get(aid) or {}
            dirpath = rec.get("dir") or ""
            if not dirpath:
                legacy = os.path.join(self.cfg.get("out_dir"), aid)
                dirpath = legacy if os.path.isdir(legacy) else ""
            add_record(aid, it.get("title", rec.get("title", "")), dirpath, 0,
                       count_images(dirpath) if dirpath else 0, self.user, "manual")
            added.append(aid)
        self.records = load_records()
        self.done_cache = {}
        self.rec_entry_var.set("")
        self._records_refresh_list()
        self.refresh_view()
        self.log(f"手动添加记录 {len(added)} 条：{', '.join(added[:12])}" if added else "没有可添加的序号/ID")
        if not added:
            messagebox.showinfo("提示", "没解析出有效序号或相册ID，示例：3,12 或 1493118")

    def records_add_checked(self):
        ids = list(self.checked)
        if not ids:
            messagebox.showinfo("提示", "主列表里还没有勾选任何漫画")
            return
        self._mark_done(ids)
        self._records_refresh_list()

    def records_delete(self):
        sel = list(self.rec_tree.selection())
        if not sel:
            return
        self.records = remove_records(sel) or {}
        self.done_cache = {}
        self._records_refresh_list()
        self.refresh_view()
        self.log(f"已删除 {len(sel)} 条下载记录")

    def records_clear(self):
        if not self.records:
            return
        if not messagebox.askokcancel("确认", f"清空全部 {len(self.records)} 条下载记录？（不会删除已下载的文件）"):
            return
        self.records = remove_records(list(self.records.keys())) or {}
        self.done_cache = {}
        self._records_refresh_list()
        self.refresh_view()

    def records_export(self):
        if not self.records:
            messagebox.showinfo("提示", "还没有下载记录可导出")
            return
        path = filedialog.asksaveasfilename(title="导出下载记录", defaultextension=".json",
                                            filetypes=[("JSON", "*.json"), ("CSV", "*.csv")],
                                            initialfile="下载记录.json")
        if not path:
            return
        rows = sorted(self.records.values(), key=lambda r: str(r.get("ts", "")))
        try:
            if path.lower().endswith(".csv"):
                import csv
                with open(path, "w", encoding="utf-8-sig", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(["相册ID", "标题", "话数", "图片数", "下载时间", "目录"])
                    for r in rows:
                        w.writerow([r.get("id", ""), r.get("title", ""), r.get("chapters", 0),
                                    r.get("images", 0), r.get("ts", ""), r.get("dir", "")])
            else:
                with open(path, "w", encoding="utf-8") as f:
                    json.dump({"version": 1, "exported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                               "items": self.records}, f, ensure_ascii=False, indent=1)
            self.log(f"已导出下载记录 {len(rows)} 条 → {path}")
            messagebox.showinfo("完成", f"已导出 {len(rows)} 条记录到\n{path}")
        except Exception as e:
            messagebox.showerror("导出失败", str(e))

    def records_import(self):
        path = filedialog.askopenfilename(title="导入下载记录",
                                          filetypes=[("JSON / CSV", "*.json *.csv"), ("所有文件", "*.*")])
        if not path:
            return
        added = 0
        try:
            if path.lower().endswith(".csv"):
                import csv
                with open(path, encoding="utf-8-sig", newline="") as f:
                    for row in csv.DictReader(f):
                        aid = str(row.get("相册ID") or row.get("id") or "").strip()
                        if not aid:
                            continue
                        add_record(aid, row.get("标题") or row.get("title") or "",
                                   row.get("目录") or row.get("dir") or "",
                                   int(row.get("话数") or 0), int(row.get("图片数") or 0),
                                   self.user, "import")
                        added += 1
            else:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
                items = data.get("items") if isinstance(data, dict) else data
                if isinstance(items, dict):
                    iterable = [dict(v, id=v.get("id") or k) for k, v in items.items()]
                else:
                    iterable = items or []
                for r in iterable:
                    aid = str(r.get("id") or r.get("album_id") or "").strip()
                    if not aid:
                        continue
                    add_record(aid, r.get("title", ""), r.get("dir", ""),
                               int(r.get("chapters") or 0), int(r.get("images") or 0),
                               self.user, "import")
                    added += 1
        except Exception as e:
            messagebox.showerror("导入失败", str(e))
            return
        self.records = load_records()
        self.done_cache = {}
        self._records_refresh_list()
        self.refresh_view()
        self.log(f"已导入 {added} 条下载记录 ← {path}")
        messagebox.showinfo("完成", f"已导入 {added} 条记录（重复的按最新覆盖）")

    def logout(self):
        if self.busy:
            messagebox.showinfo("提示", "正在下载，请先停止再切换账号")
            return
        self.user, self.password, self.option, self.client = "", "", None, None
        self.fav_items, self.checked, self.view_items = [], set(), []
        self.done_cache = {}
        self.tree.delete(*self.tree.get_children())
        self.pwd_var.set("")
        self._show_login()
        self.pwd_entry.focus_set()

    # ---------------------------------------------------------- 收藏拉取
    def refresh_favorites(self):
        if not self.option:
            return
        if self.busy:
            messagebox.showinfo("提示", "任务进行中，请稍后再试")
            return
        if not self.fav_items:
            cached = load_fav_cache(self.user)
            if cached:
                self._on_favorites(cached, from_cache=True)
                self.status_label.configure(text=f"已显示本机缓存 {len(cached)} 部，正在联网刷新…")
        else:
            self.status_label.configure(text="正在刷新收藏…")
        self.count_label.configure(text="加载中…")
        threading.Thread(target=self._fav_worker, daemon=True).start()

    def _fav_worker(self):
        try:
            client = self.option.new_jm_client()
            page1, client = fetch_favorites_page(
                self.option, client, 1,
                log=lambda m: self.queue.put(("log", m)))
            total_pages = page1.page_count
            total = page1.total
            self.queue.put(("fav_progress", (1, total_pages, len(page1.content))))

            workers = max(1, min(int(self.cfg.get("fav_workers", 4)), total_pages))
            lock = threading.Lock()
            clients = [client]
            for _ in range(workers - 1):
                try:
                    clients.append(self.option.new_jm_client())
                except Exception:
                    pass

            def fetch(pno, slot):
                cli = clients[slot % len(clients)]
                pg, _ = fetch_favorites_page(
                    self.option, cli, pno,
                    log=lambda m: self.queue.put(("log", m)),
                    relogin_lock=lock)
                return pg

            pairs, info = gather_favorites(
                fetch, page1, total, total_pages, workers=len(clients),
                log=lambda m: self.queue.put(("log", m)),
                progress=lambda done, allp: self.queue.put(("fav_progress", (done, allp, -1))))

            items = [{"album_id": aid,
                      "title": meta.get("name") or "",
                      "author": meta.get("author") or "",
                      "category": (meta.get("category") or {}).get("title") or ""}
                     for aid, meta in pairs]

            # 接口抖动时把「这次没取到」的老条目补回来，宁可多不宁可少
            items, back = merge_favorites(self.fav_raw, items)
            if back:
                self.queue.put(("log", f"本次未取到 {back} 部，已用本机缓存补齐"))
            self.queue.put(("favorites", (items, info)))
        except Exception as e:
            self.queue.put(("fav_fail", f"{type(e).__name__}: {e}"))

    def _on_favorites(self, items, from_cache=False, info=None):
        seen, uniq = set(), []
        for it in items or []:
            aid = str(it.get("album_id"))
            if not aid or aid in seen:
                continue
            seen.add(aid)
            uniq.append(it)
        for it in uniq:
            it.setdefault("is_fav", True)
        self.fav_raw = uniq
        self._apply_sort()
        self.done_cache = {}
        cats = sorted({i.get("category") for i in items if i.get("category")})
        if not getattr(self, "search_mode", False):
            self.cat_combo.configure(values=[CATEGORY_ALL] + cats)
        else:
            fav_ids = {it["album_id"] for it in self.fav_raw}
            for sit in self.search_items:
                sit["is_fav"] = sit["album_id"] in fav_ids
        self.refresh_view()
        if not from_cache:
            got, total = len(self.fav_raw), (info or {}).get("total") or len(self.fav_raw)
            if info and not info.get("complete"):
                self.status_label.configure(
                    text=f"收藏加载完成，共 {got} 部（接口 {total}，缺 {max(0, total - got)}，可点刷新重试）")
                self.log(f"收藏不完整：{got}/{total}，扫了 {info.get('passes')} 轮，"
                         f"失败页 {info.get('failed_pages')}")
            else:
                self.status_label.configure(text=f"收藏加载完成，共 {got} 部")
            self.log(f"收藏加载完成：{got} 部，分类 {', '.join(cats)}")
            save_fav_cache(self.user, self.fav_raw, len(self.fav_raw))

    # ---------------------------------------------------------- 排序
    def _apply_sort(self):
        mode = self.sort_var.get() if getattr(self, "sort_var", None) else SORT_TIME_DESC
        self.fav_items = sort_favorites(self.fav_raw, mode)

    def _on_sort_change(self):
        self.cfg["sort_mode"] = self.sort_var.get()
        self._apply_sort()
        self.refresh_view()
        self.log(f"排序方式：{self.sort_var.get()}")

    # ---------------------------------------------------------- 全网搜索
    def _set_search_ui(self):
        on = bool(getattr(self, "search_mode", False))
        back = getattr(self, "back_btn", None)
        if back is not None:
            if on and not back.winfo_ismapped():
                back.pack(side="left", padx=(4, 0))
            elif not on and back.winfo_ismapped():
                back.pack_forget()
        for b in (getattr(self, "search_next_btn", None), getattr(self, "search_prev_btn", None)):
            if b is None:
                continue
            if on and not b.winfo_ismapped():
                b.pack(side="right", padx=(6, 0))
            elif not on and b.winfo_ismapped():
                b.pack_forget()
        if on:
            try:
                self.search_prev_btn.configure(state="normal" if self.search_page_no > 1 else "disabled")
                self.search_next_btn.configure(
                    state="normal" if self.search_page_no < max(1, self.search_pages) else "disabled")
            except Exception:
                pass

    def do_search(self, page=1):
        if not self.option:
            messagebox.showinfo("提示", "请先登录")
            return
        kw = self.search_var.get().strip()
        if not kw:
            kw = getattr(self, "search_keyword", "") if getattr(self, "search_mode", False) else ""
        if not kw:
            messagebox.showinfo("提示", "请输入要搜索的关键词（支持 +包含 / -排除，如：+全彩 人妻）")
            return
        try:
            page = max(1, int(page))
        except Exception:
            page = 1
        if getattr(self, "_search_busy", False):
            return
        self._search_busy = True
        self.search_keyword = kw
        self.status_label.configure(text=f"正在搜索「{kw}」第 {page} 页…")
        self.count_label.configure(text="搜索中…")
        threading.Thread(target=self._search_worker, args=(kw, page), daemon=True).start()

    def _search_worker(self, kw, page):
        try:
            cli = self.option.new_jm_client()
            pg = cli.search_site(kw, page=page)
            items = [search_meta_to_album(aid, meta) for aid, meta in pg.content]
            self.queue.put(("search_ok", (kw, page, items, pg.total, pg.page_count)))
        except Exception as e:
            self.queue.put(("search_fail", f"{type(e).__name__}: {e}"))

    def _on_search_result(self, kw, page, items, total, pages):
        self._search_busy = False
        fav_ids = {it["album_id"] for it in self.fav_items}
        for it in items:
            it["is_fav"] = it["album_id"] in fav_ids or bool(it.get("is_fav"))
        self.search_items = items
        self.search_mode = True
        self.search_keyword = kw
        self.search_page_no = page
        self.search_total = total
        self.search_pages = max(1, int(pages or 1))
        self.checked.clear()
        by_cat = {}
        for it in items:
            c = it.get("category") or ""
            if c:
                by_cat[c] = by_cat.get(c, 0) + 1
        cats = sorted(by_cat, key=lambda c: (-by_cat[c], c))
        self.cat_var.set(CATEGORY_ALL)
        self.cat_combo.configure(values=[CATEGORY_ALL] + cats)
        self._set_search_ui()
        self.refresh_view()
        self.status_label.configure(text=f"搜索完成：{kw}")
        self.log(f"全网搜索「{kw}」：第 {page}/{self.search_pages} 页，{len(items)} 条，共 {total} 条")

    def exit_search(self):
        self.search_mode = False
        self.search_items = []
        self.search_keyword = ""
        self.checked.clear()
        self.cat_var.set(CATEGORY_ALL)
        self._update_cat_values()
        self.search_var.set("")
        self._set_search_ui()
        self.refresh_view()
        self.status_label.configure(text="已返回收藏列表")

    # ---------------------------------------------------------- 收藏 / 取消收藏
    def toggle_favorite(self, aids):
        ids = [str(a) for a in (aids or []) if a]
        if not ids:
            return
        if not self.option:
            messagebox.showinfo("提示", "请先登录")
            return
        if getattr(self, "_fav_busy", False):
            messagebox.showinfo("提示", "收藏操作进行中，请稍候")
            return
        self._fav_busy = True
        self.status_label.configure(text=f"正在切换 {len(ids)} 部的收藏状态…")
        threading.Thread(target=self._fav_toggle_worker, args=(ids,), daemon=True).start()

    def _fav_toggle_worker(self, ids):
        res = []
        try:
            cli = self.option.new_jm_client()
        except Exception as e:
            cli = None
            err0 = f"{type(e).__name__}: {e}"
        for aid in ids:
            if cli is None:
                res.append((aid, None, err0))
                continue
            try:
                resp = cli.toggle_favorite_album(aid)
                data = getattr(resp, "model_data", None)
                typ = getattr(data, "type", None)
                if typ is None and isinstance(data, dict):
                    typ = data.get("type")
                if typ not in ("add", "remove"):
                    raise RuntimeError(f"未知返回：{data!r}")
                res.append((aid, typ == "add", ""))
            except Exception as e:
                res.append((aid, None, f"{type(e).__name__}: {e}"))
        self.queue.put(("fav_toggle", res))

    def _on_favorite_result(self, res):
        self._fav_busy = False
        ok = 0
        changed = []
        fails = []
        fav_changed = False
        for aid, new_fav, err in res:
            if err:
                fails.append(f"{aid}: {err}")
                continue
            ok += 1
            changed.append(aid)
            for it in list(self.fav_items) + list(self.search_items):
                if it.get("album_id") == aid:
                    it["is_fav"] = bool(new_fav)
            if new_fav:
                if not any(it.get("album_id") == aid for it in self.fav_raw):
                    src = self._item_of(aid) or {"album_id": aid, "title": aid}
                    self.fav_raw.append(dict(src, is_fav=True))
                    fav_changed = True
            else:
                before = len(self.fav_raw)
                self.fav_raw = [it for it in self.fav_raw if it.get("album_id") != aid]
                if len(self.fav_raw) != before:
                    fav_changed = True
        if fav_changed:
            try:
                save_fav_cache(self.user, self.fav_raw, len(self.fav_raw))
            except Exception:
                pass
            self._apply_sort()
            if not self.search_mode:
                self._update_cat_values()
        if changed:
            self.refresh_view()
            self._repaint_cells(changed)
            self._update_detail_fav()
        if fails:
            for m in fails:
                self.log("收藏操作失败：" + m)
            self.status_label.configure(text=f"收藏操作完成：成功 {ok} 部，失败 {len(fails)} 部")
        else:
            self.status_label.configure(text=f"收藏操作完成：{ok} 部")

    def _update_cat_values(self):
        items = self._current_items()
        cats = sorted({i.get("category") for i in items if i.get("category")})
        cur = self.cat_var.get()
        self.cat_combo.configure(values=[CATEGORY_ALL] + cats)
        if cur != CATEGORY_ALL and cur not in cats:
            self.cat_var.set(CATEGORY_ALL)

    def _toggle_fav_detail(self):
        aid = getattr(self, "detail_aid", "")
        if aid:
            self.toggle_favorite([aid])

    def _update_detail_fav(self):
        aid = getattr(self, "detail_aid", "")
        if not aid:
            return
        btn = getattr(self, "detail_fav_btn", None)
        if btn is not None:
            btn.configure(text="取消收藏" if self._is_fav(aid) else "收藏")
        if getattr(self, "_detail_loaded", False):
            self._apply_detail(aid, getattr(self, "_detail_data", {}) or {}, None, keep_cover=True)

    # ---------------------------------------------------------- 列表渲染
    def _is_done(self, aid):
        """是否已下载：优先看下载记录，其次兼容 v1.1 及更早的「输出目录/相册ID」老目录。"""
        if aid in self.records:
            return True
        if aid not in self.done_cache:
            self.done_cache[aid] = album_has_images(os.path.join(self.cfg.get("out_dir"), aid))
        return self.done_cache[aid]

    def _album_dir_of(self, aid):
        rec = self.records.get(aid)
        if rec and rec.get("dir") and os.path.isdir(rec["dir"]):
            return rec["dir"]
        return os.path.join(self.cfg.get("out_dir"), aid)

    def _toggle_only_new(self):
        self.cfg["only_new"] = bool(self.only_new.get())
        self.refresh_view()

    def refresh_view(self):
        kw = self.search_var.get().strip().lower()
        cat = self.cat_var.get()
        only_new = bool(self.only_new.get())
        search_mode = bool(getattr(self, "search_mode", False))
        items = self._current_items()
        nav = getattr(self, "nav_key", "all")
        view = []
        for idx, it in enumerate(items, 1):
            if cat and cat != CATEGORY_ALL and it.get("category") != cat:
                continue
            aid = it["album_id"]
            if only_new and self._is_done(aid):
                continue
            if nav == "new" and self._is_done(aid):
                continue
            if nav == "done" and not self._is_done(aid):
                continue
            if kw and not search_mode:
                blob = f"{idx}\t{aid}\t{it.get('title', '')}\t{it.get('author', '')}".lower()
                if kw not in blob:
                    continue
            view.append((idx, it))
        self.view_items = view

        self.tree.delete(*self.tree.get_children())
        for pos, (idx, it) in enumerate(view):
            aid = it["album_id"]
            mark = "☑" if aid in self.checked else "☐"
            title = it.get("title", "") or ""
            title = title if len(title) <= 90 else title[:90] + "…"
            tags = []
            if pos % 2:
                tags.append("odd")
            done = self._is_done(aid)
            if done:
                tags.append("done")
            fav = "★ 已收藏" if self._is_fav(aid) else "☆ 未收藏"
            self.tree.insert("", "end", iid=aid,
                             values=(f"{mark} {idx}", aid, title, it.get("author", ""),
                                     it.get("category", ""), fav, "已下载" if done else ""),
                             tags=tuple(tags))
        if not view:
            if search_mode:
                msg = "没有找到匹配的漫画\n换个关键词或翻页试试"
            elif nav == "new":
                msg = "当前没有未下载的漫画"
            elif nav == "done":
                msg = "还没有已下载的漫画"
            elif kw:
                msg = "没有匹配的漫画"
            else:
                msg = "收藏夹还是空的\n点右上角「刷新收藏」同步你的收藏"
            self.empty_label.configure(text=msg)
            self.empty_label.place(relx=0.5, rely=0.42, anchor="center")
        else:
            self.empty_label.place_forget()
        if self.grid_var.get():
            self.grid_canvas.update_idletasks()
            self._grid_layout()
        self._update_counts()

    def _update_counts(self):
        items = self._current_items()
        total = len(items)
        done = sum(1 for it in items if self._is_done(it["album_id"]))
        nav = getattr(self, "nav_key", "all")
        if getattr(self, "search_mode", False):
            pages = max(1, int(getattr(self, "search_pages", 1) or 1))
            text = (f"搜索「{self.search_keyword}」第 {self.search_page_no}/{pages} 页 · "
                    f"共 {self.search_total} 条 · 显示 {len(self.view_items)} · "
                    f"已勾选 {len(self.checked)} 部")
        else:
            text = (f"显示 {len(self.view_items)} / 共 {total} 部 · "
                    f"已下载 {done} · 已勾选 {len(self.checked)} 部")
        self.count_label.configure(text=text)
        self.dl_btn.configure(text=f"下载所选({len(self.checked)})" if self.checked else "下载所选")
        title = {"all": "全部收藏", "new": "未下载", "done": "已下载"}.get(nav, "全部收藏")
        if getattr(self, "search_mode", False):
            title = "搜索结果"
        try:
            self.header_title.configure(text=title)
        except Exception:
            pass
        btns = getattr(self, "_nav_btns", {})
        for key, label in (("all", "全部收藏"), ("new", "未下载"), ("done", "已下载")):
            b = btns.get(key)
            if b is None:
                continue
            n = total if key == "all" else (done if key == "done" else total - done)
            try:
                b.configure(text=f"{label}   {n}")
            except Exception:
                pass
        self._refresh_cat_nav()

    def _on_tree_click(self, event):
        if self.tree.identify("region", event.x, event.y) != "cell":
            return
        col = self.tree.identify_column(event.x)
        if col == "#6":                       # 「收藏」列：点一下切换收藏
            iid = self.tree.identify_row(event.y)
            if iid:
                self.toggle_favorite([iid])
            return "break"
        if col != "#1":
            return
        iid = self.tree.identify_row(event.y)
        if not iid:
            return
        if int(getattr(event, "state", 0)) & 0x0001:      # Shift+左键：整段勾选（与宫格一致）
            self._check_range(iid)
        else:
            self.toggle_check(iid)
        self._grid_anchor = iid
        return "break"

    def _on_tree_right(self, event):
        iid = self.tree.identify_row(event.y)
        if not iid:
            return
        if iid not in self.tree.selection():
            self.tree.selection_set(iid)
        sel = list(self.tree.selection()) or [iid]
        first = iid
        menu = tk.Menu(self, tearoff=False)
        menu.add_command(label="观看", command=lambda a=first: self.open_reader(a, self._title_of(a)))
        menu.add_command(label="下载这一部", command=lambda: self._start_download([(first, self._title_of(first))]))
        menu.add_command(label=f"下载选中的 {len(sel)} 部", command=lambda: self._download_ids(sel))
        fav_label = "取消收藏" if self._is_fav(first) else "收藏"
        menu.add_command(label=fav_label, command=lambda a=first: self.toggle_favorite([a]))
        if len(sel) > 1:
            menu.add_command(label=f"切换选中的 {len(sel)} 部收藏状态",
                             command=lambda ids=sel: self.toggle_favorite(ids))
        menu.add_command(label="勾选 / 取消勾选", command=lambda: self.toggle_check(first))
        if len(sel) > 1:
            menu.add_command(label=f"勾选这 {len(sel)} 部",
                             command=lambda: self._check_ids(sel))
        menu.add_separator()
        menu.add_command(label=f"标记为已下载（{len(sel)} 部）", command=lambda: self._mark_done(sel))
        menu.add_command(label="取消已下载标记", command=lambda: self._mark_undone(sel))
        menu.add_separator()
        menu.add_command(label="打开文件夹", command=lambda: self._open_album_dir(first))
        menu.add_command(label="复制标题", command=lambda: self._copy(self._title_of(first)))
        menu.tk_popup(event.x_root, event.y_root)

    def _download_ids(self, ids):
        order = {it["album_id"]: i for i, it in enumerate(self._current_items())}
        sel = sorted(ids, key=lambda a: order.get(a, 10 ** 9))
        self._start_download(self._targets_from_selection(sel))

    def _check_ids(self, ids):
        for aid in ids:
            self.checked.add(aid)
        self.refresh_view()

    def _mark_done(self, ids):
        """把选中项直接写进下载记录（用于补录旧下载 / 手工标记）。"""
        by_id = {it["album_id"]: it for it in self._current_items()}
        n = 0
        for aid in ids:
            it = by_id.get(aid) or {}
            out_dir = self.cfg.get("out_dir")
            rec = self.records.get(aid) or {}
            dirpath = rec.get("dir") or ""
            if not dirpath:
                legacy = os.path.join(out_dir, aid)
                dirpath = legacy if os.path.isdir(legacy) else ""
            add_record(aid, it.get("title", rec.get("title", "")), dirpath,
                       0, count_images(dirpath) if dirpath else 0, self.user, "manual")
            n += 1
        self.records = load_records()
        self.done_cache = {}
        self.refresh_view()
        self.log(f"已标记 {n} 部为已下载（写入下载记录）")

    def _mark_undone(self, ids):
        self.records = remove_records(ids) or {}
        self.done_cache = {}
        self.refresh_view()
        self.log(f"已取消 {len(ids)} 部的已下载标记")

    def _title_of(self, aid):
        it = self._item_of(aid)
        return it.get("title", "") if it else ""

    def _copy(self, text):
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
        except Exception:
            pass

    def _on_space(self, _evt):
        for iid in self.tree.selection():
            self.toggle_check(iid)
        return "break"

    def toggle_check(self, iid):
        if iid in self.checked:
            self.checked.discard(iid)
        else:
            self.checked.add(iid)
        self._sync_check_marks([iid])
        self._repaint_cells([iid])
        self._update_counts()

    def check_all_view(self):
        for _idx, it in self.view_items:
            self.checked.add(it["album_id"])
        self.refresh_view()

    def clear_checked(self):
        self.checked.clear()
        self.refresh_view()

    # ---------------------------------------------------------- 下载动作
    def _targets_from_selection(self, album_ids):
        by_id = {it["album_id"]: it for it in self.fav_items}
        targets = []
        for aid in album_ids:
            it = by_id.get(aid)
            targets.append((aid, it["title"] if it else ""))
        return targets

    def download_checked(self):
        if not self.checked:
            messagebox.showinfo("提示", "还没有勾选任何漫画，点最左侧的 ☐ 勾选。")
            return
        order = {it["album_id"]: i for i, it in enumerate(self._current_items())}
        ids = sorted(self.checked, key=lambda a: order.get(a, 10 ** 9))
        self._start_download(self._targets_from_selection(ids))

    def download_by_text(self):
        text = self.quick_var.get().strip()
        if not text:
            return
        tokens = parse_selection(text)
        if not tokens:
            messagebox.showinfo("提示", "请输入序号或相册ID，如 3,12,40-45")
            return
        by_idx = {i: it for i, it in enumerate(self.fav_items, 1)}
        ids = []
        for t in tokens:
            if t in by_idx:
                ids.append(by_idx[t]["album_id"])
            elif any(it["album_id"] == str(t) for it in self.fav_items):
                ids.append(str(t))
        if not ids:
            messagebox.showinfo("提示", "这些序号不在当前收藏列表中")
            return
        self._start_download(self._targets_from_selection(ids))

    def _start_download(self, targets):
        if self.busy:
            messagebox.showinfo("提示", "已有下载任务在进行")
            return
        if not targets:
            return
        self.busy = True
        self.stop_event.clear()
        self.dl_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self._set_progress(0, len(targets))
        self.log("=" * 56)
        self.log(f"开始下载 {len(targets)} 部 → {self.cfg.get('out_dir')}，格式 "
                 f"{self.cfg.get('suffix') or '原格式'}，部数并发 {self.cfg.get('album_workers')}，"
                 f"每部图片并发 {self.cfg.get('image_threads')}，章节并发 {self.cfg.get('photo_threads')}")
        threading.Thread(target=self._download_worker, args=(targets,), daemon=True).start()

    def _download_worker(self, targets):
        total = len(targets)
        try:
            run_download_batch(self.user, self.password, self.cfg.get("out_dir"),
                               targets, dict(self.cfg), self.queue, self.stop_event)
        except Exception:
            self.queue.put(("log", "任务异常：" + traceback.format_exc(limit=4)))
            self.queue.put(("dl_done", (0, total, 0, 0, 0.0)))

    def stop_download(self):
        self.stop_event.set()
        self.status_label.configure(text="正在停止…（已排队的部不再开始）")

    # ---------------------------------------------------------- 其他动作
    def _open_album_dir(self, aid):
        d = self._album_dir_of(aid)
        if d and os.path.isdir(d):
            try:
                os.startfile(d)
            except Exception as e:
                self.log(f"打开目录失败：{e}")
        else:
            self.log(f"{aid} 还没有下载内容")

    def _on_tree_double(self, event):
        iid = self.tree.identify_row(event.y)
        if iid:
            self._open_album_dir(iid)

    def open_out_dir(self):
        d = self.cfg.get("out_dir")
        try:
            os.makedirs(d, exist_ok=True)
            os.startfile(d)
        except Exception as e:
            messagebox.showinfo("提示", f"打开目录失败：{e}")

    def show_help(self):
        messagebox.showinfo(
            "使用说明",
            "1. 输入自己的 JM 账号、密码后点「登录」（可勾选『记住本机』，下次自动带出）。\n"
            "2. 登录后自动拉取该账号的全部收藏；列表里可搜索（序号/ID/标题/作者）、按分类过滤。\n"
            "   默认按「收藏时间↓」排：第一条是最近收藏的，越往下越早；\n"
            "   「排序」下拉还能切成 收藏时间↑ / 标题 / 作者（序号跟着显示顺序走）。\n"
            "3. 勾选要下载的条目（点最左侧 ☐ 或按空格），也可在右上角输入序号/相册ID（如 3,12,40-45）点「下载」。\n"
            "4. 下载目录结构：\n"
            "   · 只有一话 → 下载目录\\漫画名\\图片文件\n"
            "   · 有多话   → 下载目录\\漫画名\\第1话\\…、下载目录\\漫画名\\第2话\\…\n"
            "5. 每部下完都会写入下载记录（记录.json），列表状态列显示「已下载」；\n"
            "   勾选「只看未下载」可临时只看还没下过的收藏。\n"
            "6. 『记录』窗口：查看/删除记录、手动输入序号或相册ID添加、把主列表勾选项标记为已下载、导出/导入（JSON 或 CSV）。\n"
            "7. 右上角「封面」可切到封面视图：每格一张封面 + 名称。\n"
            "   · 单击封面/名称 = 打开详情（宫格里当前那部会显示蓝色描边）\n"
            "   · Ctrl+左键     = 只勾选/取消这一部（不打开详情）\n"
            "   · Shift+左键    = 从上次点过的那部到这里，整段勾选\n"
            "   列表视图同理：点第一列 ☐ 切换勾选，Shift+点第一列整段勾选。\n"
            "   「详情」开关右侧侧边栏（默认关闭）：显示当前选中漫画的封面、作者、页数/话数、热度、\n"
            "   上传日期、标签、简介与已下载状态，并可一键下载。\n"
            "8. 右键列表 / 封面格可「下载这一部 / 打开文件夹 / 复制标题 / 标记为已下载 / 取消已下载标记」。\n"
            "9. 『设置』里可改下载目录、图片格式、并发数（网络差就把并发调小）、是否跳过已下载。",
        )

    def export_list(self):
        if not self.fav_items:
            messagebox.showinfo("提示", "还没有加载收藏列表")
            return
        path = filedialog.asksaveasfilename(title="导出收藏列表", defaultextension=".csv",
                                            filetypes=[("CSV", "*.csv"), ("Markdown", "*.md")],
                                            initialfile="收藏列表.csv")
        if not path:
            return
        try:
            if path.lower().endswith(".md"):
                lines = ["| 序号 | 相册ID | 标题 | 作者 | 分类 |", "| --- | --- | --- | --- | --- |"]
                for i, it in enumerate(self.fav_items, 1):
                    lines.append(f"| {i} | {it['album_id']} | {it['title'].replace('|', '/')} | "
                                 f"{it['author']} | {it['category']} |")
                with open(path, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines))
            else:
                import csv
                with open(path, "w", encoding="utf-8-sig", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(["序号", "相册ID", "标题", "作者", "分类"])
                    for i, it in enumerate(self.fav_items, 1):
                        w.writerow([i, it["album_id"], it["title"], it["author"], it["category"]])
            self.log(f"已导出：{path}")
            messagebox.showinfo("完成", f"已导出 {len(self.fav_items)} 条到\n{path}")
        except Exception as e:
            messagebox.showerror("导出失败", str(e))

    def log(self, msg):
        if getattr(self, "_closing", False):
            return
        try:
            self.log_text.configure(state="normal")
            self.log_text.insert("end", time.strftime("[%H:%M:%S] ") + str(msg) + "\n")
            if int(self.log_text.index("end-1c").split(".")[0]) > 3000:
                self.log_text.delete("1.0", "500.0")
            self.log_text.see("end")
            self.log_text.configure(state="disabled")
        except tk.TclError:
            pass

    # ---------------------------------------------------------- 进度条
    def _set_progress(self, value, maximum=None):
        if maximum is not None:
            self._prog_max = max(1, int(maximum))
        self._prog_value = max(0, int(value))
        self._draw_progress()

    def _draw_progress(self):
        try:
            w = self.progress.winfo_width() or 1
            ratio = min(1.0, self._prog_value / max(1, self._prog_max))
            self.progress.coords(self._prog_bar, 0, 0, int(w * ratio), 8)
        except Exception:
            pass

    # ---------------------------------------------------------- 消息泵
    def _pump(self):
        if getattr(self, "_closing", False):
            return
        try:
            while True:
                kind, payload = self.queue.get_nowait()
                if kind == "log":
                    self.log(payload)
                elif kind == "login_ok":
                    self._on_login_ok(payload)
                elif kind == "login_fail":
                    self.login_btn.configure(state="normal", text="登 录")
                    self.login_status.configure(text="登录失败：" + payload[:160])
                elif kind == "fav_progress":
                    page_no, total_pages, loaded = payload
                    if loaded >= 0:
                        self.status_label.configure(text=f"正在拉取收藏 {page_no}/{total_pages} 页，已获取 {loaded} 部")
                    else:
                        self.status_label.configure(text=f"正在拉取收藏 {page_no}/{total_pages} 页…")
                    self.count_label.configure(text="加载中…")
                elif kind == "favorites":
                    items, info = payload
                    self._on_favorites(items, info=info)
                elif kind == "fav_fail":
                    self.status_label.configure(text="收藏拉取失败")
                    self.log("收藏拉取失败：" + payload)
                    messagebox.showerror("收藏拉取失败", payload[:400])
                elif kind == "dl_album":
                    idx, aid, title, state, n = payload
                    self._set_progress(self._prog_value + 1)
                    self.done_cache.pop(aid, None)
                    if state in ("ok", "skip") and self.tree.exists(aid):
                        vals = list(self.tree.item(aid, "values"))
                        vals[6] = "已下载"
                        self.tree.item(aid, values=vals, tags=tuple(self.tree.item(aid, "tags")) + ("done",))
                    if state == "ok" and self.only_new.get() and self.tree.exists(aid):
                        self.refresh_view()
                elif kind == "dl_record":
                    self.records[str(payload.get("id"))] = payload
                    self._records_refresh_list()
                elif kind == "detail":
                    aid, d, cover_file = payload
                    if aid == getattr(self, "detail_aid", ""):
                        self._detail_loading = False
                        self._detail_loaded = True
                        self._apply_detail(aid, d, cover_file)
                elif kind == "detail_fail":
                    aid, msg = payload
                    if aid == getattr(self, "detail_aid", ""):
                        self._detail_loading = False
                        self._apply_detail(aid, {"error": msg}, None, keep_cover=True)
                        self.log("详情加载失败：" + msg)
                elif kind == "thumb":
                    self._load_thumb(payload)
                elif kind == "thumb_fail":
                    for cell in getattr(self, "_cells", []):
                        if cell.get("aid") == payload:
                            cell["img"].configure(image="", text="×")
                elif kind == "search_ok":
                    self._on_search_result(*payload)
                elif kind == "search_fail":
                    self._search_busy = False
                    self.status_label.configure(text="搜索失败")
                    self.log("全网搜索失败：" + payload)
                    messagebox.showerror("搜索失败", payload[:400])
                elif kind == "fav_toggle":
                    self._on_favorite_result(payload)
                elif kind == "dl_tick":
                    images, elapsed = payload
                    cur, total = self._prog_value, self._prog_max
                    self.status_label.configure(
                        text=f"下载中 {cur}/{total} 部 · 已存 {images} 张 · {images / elapsed:.1f} 张/秒")
                elif kind == "dl_done":
                    ok, fail, skip, images, elapsed = payload
                    self.busy = False
                    self.dl_btn.configure(state="normal")
                    self.stop_btn.configure(state="disabled")
                    self.done_cache = {}
                    rate = images / elapsed if elapsed else 0
                    self.status_label.configure(
                        text=f"完成：成功 {ok} 部，失败 {fail} 部，跳过 {skip} 部 · {images} 张 · 平均 {rate:.1f} 张/秒")
                    self.log(f"任务结束：成功 {ok}，失败 {fail}，跳过 {skip}，共 {images} 张，"
                             f"耗时 {elapsed:.1f}s（{rate:.1f} 张/秒）")
                    self.refresh_view()
                    if fail:
                        self.toggle_log(True)
                    messagebox.showinfo("下载结束",
                                        f"成功 {ok} 部\n失败 {fail} 部\n跳过（已存在）{skip} 部\n"
                                        f"图片 {images} 张，耗时 {elapsed:.1f} 秒")
        except queue.Empty:
            pass
        except tk.TclError:
            # 窗口正在销毁：停止轮询，不再重排
            return
        if not getattr(self, "_closing", False):
            try:
                self.after(120, self._pump)
            except tk.TclError:
                pass

    # ---------------------------------------------------------- 关闭
    def on_close(self):
        if self.busy and not messagebox.askokcancel("确认退出", "下载任务进行中，确定退出？"):
            return
        self.stop_event.set()
        self._closing = True
        try:
            self.cfg["only_new"] = bool(self.only_new.get())
        except Exception:
            pass
        try:
            self.cfg["sort_mode"] = self.sort_var.get()
        except Exception:
            pass
        try:
            self.cfg["view_mode"] = "grid" if self.grid_var.get() else "list"
        except Exception:
            pass
        save_config(self.cfg)
        self.destroy()


# ------------------------------------------------------------------ 自检模式
def selftest(user="", pwd="", out_dir=None):
    """无界面自检：登录 → 拉第 1 页收藏 → 写日志，用于验证打包是否完好。"""
    log_path = os.path.join(app_dir(), "selftest.log")
    lines = [f"frozen={getattr(sys, 'frozen', False)}", f"python={sys.version}"]
    code = 1
    try:
        option = build_option(user, pwd, out_dir or os.path.join(app_dir(), "downloads"))
        option.login_with_option_auth(force=True)
        client = option.new_jm_client()
        lines.append("login_ok=True")
        page, client = fetch_favorites_page(option, client, 1, tries=5,
                                            log=lambda m: lines.append("  " + m))
        lines.append(f"favorites_total={page.total} pages={page.page_count}")
        lines.append("first=" + (page.content[0][1].get("name", "")[:40] if page.content else "-"))
        code = 0
    except Exception:
        lines.append("ERROR:\n" + traceback.format_exc())
    lines.append("SELFTEST_" + ("OK" if code == 0 else "FAIL"))
    with open(log_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return code


# ------------------------------------------------------------------ 入口
def capture_window(hwnd, path):
    """用 PrintWindow 抓取指定窗口（即使被遮挡），返回是否成功。"""
    try:
        import ctypes
        from ctypes import wintypes
        from PIL import Image

        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        try:
            root = user32.GetAncestor(hwnd, 2)  # GA_ROOT
            if root:
                hwnd = root
        except Exception:
            pass
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        w, h = rect.right - rect.left, rect.bottom - rect.top
        if w <= 0 or h <= 0:
            return False
        hdc = user32.GetWindowDC(hwnd)
        mdc = gdi32.CreateCompatibleDC(hdc)
        bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
        old = gdi32.SelectObject(mdc, bmp)
        user32.PrintWindow(hwnd, mdc, 2)  # PW_RENDERFULLCONTENT

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
                        ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                        ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                        ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                        ("biClrImportant", wintypes.DWORD)]

        bi = BITMAPINFOHEADER()
        bi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bi.biWidth, bi.biHeight = w, -h
        bi.biPlanes, bi.biBitCount, bi.biCompression = 1, 32, 0
        buf = ctypes.create_string_buffer(w * h * 4)
        gdi32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
        img = Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1)
        img.save(path)
        gdi32.SelectObject(mdc, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mdc)
        user32.ReleaseDC(hwnd, hdc)
        return True
    except Exception:
        return False


def uicheck():
    """无网自检界面：渲染登录页 / 主列表页 / 设置页并截图，用于验证打包后 UI 是否正常。"""
    log_lines = []
    shots = []

    def grab(app, name):
        path = os.path.join(app_dir(), f"uicheck_{name}.png")
        try:
            app.lift()
            app.attributes("-topmost", True)
            app.update_idletasks()
            app.update()
            hwnd = int(app.winfo_id())
            ok = capture_window(hwnd, path)
            log_lines.append(f"{name}: {app.winfo_width()}x{app.winfo_height()} shot={ok} -> {path}")
            if ok:
                shots.append(path)
            else:
                from PIL import ImageGrab
                ImageGrab.grab(bbox=(app.winfo_rootx(), app.winfo_rooty(),
                                     app.winfo_rootx() + app.winfo_width(),
                                     app.winfo_rooty() + app.winfo_height())).save(path)
                shots.append(path)
        except Exception:
            log_lines.append(f"{name}: SHOT_FAIL\n" + traceback.format_exc(limit=3))

    app = App()

    def step1():
        grab(app, "login")
        app.user, app.password = "demo_user", "demo_pwd"
        app.account_label.configure(text="账号：demo_user")
        app._show_main()
        app._on_favorites([
            {"album_id": "132315", "title": "示例漫画 A（示例数据）", "author": "作者甲", "category": "同人"},
            {"album_id": "132316", "title": "示例漫画 B（示例数据）", "author": "作者乙", "category": "短篇"},
            {"album_id": "132317", "title": "示例漫画 C（示例数据）", "author": "作者丙", "category": "单本"},
        ])
        app.checked.add("132316")
        app.records = {
            "132315": {"id": "132315", "title": "示例漫画 A（示例数据）", "chapters": 1, "images": 88,
                       "dir": os.path.join(app.cfg.get("out_dir", ""), "132315"),
                       "ts": "2026-12-11 19:30:02", "user": "demo_user", "note": ""},
            "132316": {"id": "132316", "title": "示例漫画 B（示例数据）", "chapters": 2, "images": 120,
                       "dir": os.path.join(app.cfg.get("out_dir", ""), "示例漫画 B（示例数据）"),
                       "ts": "2026-12-11 18:02:41", "user": "demo_user", "note": ""},
        }
        app.refresh_view()
        app._set_progress(2, 3)
        app.status_label.configure(text="下载中 2/3 部 · 已存 61 张 · 9.4 张/秒")
        app.log("界面自检：已渲染 3 条示例数据")
        app.after(700, step2)

    def step2():
        grab(app, "main")
        log_lines.append("views=" + str([(i[0], i[1]["album_id"]) for i in app.view_items]))
        log_lines.append("tree_rows=" + str(len(app.tree.get_children())))
        app.after(150, step2b)

    def step2b():
        app.only_new.set(True)
        app.refresh_view()
        app.update_idletasks()
        app.update()
        grab(app, "main_only_new")
        log_lines.append(f"only_new rows={len(app.tree.get_children())}")
        app.only_new.set(False)
        app.refresh_view()
        app.after(150, step2c)

    def _demo_cover():
        """离线自检：生成本地假封面，避免联网取图。"""
        try:
            from PIL import ImageDraw
            p = cover_path("999999")
            im = Image.new("RGB", (400, 533), (240, 226, 210))
            d = ImageDraw.Draw(im)
            d.rectangle([20, 20, 380, 513], outline=(200, 150, 120), width=4)
            d.text((40, 250), "DEMO COVER", fill=(150, 90, 60))
            im.save(p, quality=90)
            im2 = im.resize((THUMB_SIZE[0] * 2, THUMB_SIZE[1] * 2))
            im2.save(cover_path("999999", "_3x4"), quality=90)
            return p
        except Exception:
            log_lines.append("demo_cover: FAIL\n" + traceback.format_exc(limit=2))
            return None

    def step2c():
        cover = _demo_cover()
        app.grid_chk.invoke()            # 用真实控件点击（回归：命令不许把变量又翻回去）
        app.update_idletasks()
        app.update()
        grab(app, "grid")
        log_lines.append("grid: chk=%s mapped=%s cols=%s cells=%s" % (
            app.grid_var.get(), bool(app.grid_frame.winfo_ismapped()), app._grid_cols, len(app._cells)))
        app.offline_demo = True
        app.side_chk.invoke()
        app.update()                      # 先冲掉 <<TreeviewSelect>> 排队事件，避免覆盖示例详情
        app.detail_aid = "999999"
        app._apply_detail("999999", {
            "id": "999999", "name": "示例漫画 A（示例数据）", "authors": "作者甲",
            "tags": "同人、示例、标签", "pages": 88, "episodes": 1,
            "views": 243315, "likes": 5526, "comments": 12, "pub": "2019-09-13",
            "desc": "这是离线自检用的示例简介，用于验证详情侧栏的排版与封面显示。",
        }, cover)
        app.update_idletasks()
        app.update()
        grab(app, "grid_detail")
        log_lines.append("detail: chk=%s mapped=%s aid=%s" % (
            app.side_var.get(), bool(app.sidebar.winfo_ismapped()), app.detail_aid))
        app.after(150, step2d)

    def step2d():
        app.side_chk.invoke()
        app.update()
        side_off = (not app.side_var.get()) and (not app.sidebar.winfo_ismapped())
        app.grid_chk.invoke()
        app.update()
        grid_off = (not app.grid_var.get()) and (not app.grid_frame.winfo_ismapped()) \
            and bool(app.list_frame.winfo_ismapped())
        log_lines.append("toggle_back: side_off=%s grid_off=%s" % (side_off, grid_off))
        app.grid_chk.invoke()             # 恢复封面视图，留给后续恢复现场
        app.update()
        app.after(150, step3)

    def step3():
        try:
            app.open_settings()
            app.update()
            win = app._settings_win
            if win is not None and win.winfo_exists():
                ok = capture_window(int(win.winfo_id()), os.path.join(app_dir(), "uicheck_settings.png"))
                log_lines.append(f"settings: shot={ok}")
                win.destroy()
        except Exception:
            log_lines.append("settings: FAIL\n" + traceback.format_exc(limit=3))
        app.after(150, step4)

    def step4():
        try:
            app.open_records()
            app.update()
            win = app._records_win
            if win is not None and win.winfo_exists():
                ok = capture_window(int(win.winfo_id()), os.path.join(app_dir(), "uicheck_records.png"))
                log_lines.append(f"records: shot={ok} rows={len(app.rec_tree.get_children())}")
                win.destroy()
        except Exception:
            log_lines.append("records: FAIL\n" + traceback.format_exc(limit=3))
        app.destroy()

    app.after(1200, step1)
    app.mainloop()
    log_lines.append("UICHECK_DONE")
    with open(os.path.join(app_dir(), "uicheck.log"), "w", encoding="utf-8") as f:
        f.write("\n".join(log_lines))
    return 0 if shots else 1


def e2e(timeout_sec=900):
    """端到端自检：真登录 → 拉收藏 → 勾 1 部 → 下载 → 截图，写 e2e.log。"""
    log = []
    app = App()
    cred_path = os.path.join(app_dir(), "selftest_cred.json")
    cred = {}
    if os.path.exists(cred_path):
        with open(cred_path, encoding="utf-8") as f:
            cred = json.load(f)
    app.user_var.set(cred.get("username", ""))
    app.pwd_var.set(cred.get("password", ""))
    state = {"phase": "login", "t0": time.time(), "album": ""}
    done = {"flag": False}

    def shoot(name):
        try:
            app.lift()
            app.attributes("-topmost", True)
            app.update()
            capture_window(int(app.winfo_id()), os.path.join(app_dir(), f"e2e_{name}.png"))
        except Exception:
            log.append("shot fail " + traceback.format_exc(limit=2))

    def finish():
        done["flag"] = True
        log.append("E2E_" + ("DONE" if not state.get("failed") else "FAIL"))
        with open(os.path.join(app_dir(), "e2e.log"), "w", encoding="utf-8") as f:
            f.write("\n".join(log))
        try:
            app.destroy()
        except Exception:
            pass

    def tick():
        if done["flag"]:
            return
        if time.time() - state["t0"] > timeout_sec:
            state["failed"] = True
            log.append("TIMEOUT in phase " + state["phase"])
            finish()
            return
        try:
            if state["phase"] == "login":
                if app.fav_items:
                    log.append(f"login_ok user={app.user} favorites={len(app.fav_items)} "
                               f"rows={len(app.tree.get_children())}")
                    shoot("favorites")
                    album = app.fav_items[0]["album_id"]
                    state["album"] = album
                    app.checked = {album}
                    app.refresh_view()
                    state["phase"] = "download"
                    app.download_checked()
                elif not app.busy and app.login_btn["state"] == "normal" and app.login_status.cget("text"):
                    state["failed"] = True
                    log.append("login_failed: " + str(app.login_status.cget("text")))
                    finish()
                    return
            elif state["phase"] == "download":
                if not app.busy and app.dl_btn["state"] != "disabled":
                    d = app._album_dir_of(state["album"]) or "-"
                    n = count_images(d)
                    rec = app.records.get(str(state["album"]), {})
                    log.append(f"download_done album={state['album']} images={n} dir={d}")
                    log.append(f"record chapters={rec.get('chapters')} images={rec.get('images')} "
                               f"note={rec.get('note')}")
                    if n == 0:
                        state["failed"] = True
                    shoot("downloaded")
                    finish()
                    return
        except Exception:
            state["failed"] = True
            log.append("tick error:\n" + traceback.format_exc(limit=3))
            finish()
            return
        app.after(600, tick)

    app.after(800, tick)
    app.after(1500, app.do_login)
    app.mainloop()
    if not os.path.exists(os.path.join(app_dir(), "e2e.log")):
        with open(os.path.join(app_dir(), "e2e.log"), "w", encoding="utf-8") as f:
            f.write("E2E_NO_LOG")
    return 0 if "E2E_DONE" in "\n".join(log) else 1


def main():
    args = sys.argv[1:]
    if "--selftest" in args:
        cred = os.path.join(app_dir(), "selftest_cred.json")
        user = pwd = ""
        if os.path.exists(cred):
            try:
                with open(cred, encoding="utf-8") as f:
                    c = json.load(f)
                user, pwd = c.get("username", ""), c.get("password", "")
            except Exception:
                pass
        sys.exit(selftest(user, pwd))

    if "--uicheck" in args:
        sys.exit(uicheck())

    if "--e2e" in args:
        sys.exit(e2e())

    try:
        app = App()
        app.protocol("WM_DELETE_WINDOW", app.on_close)
        app.mainloop()
    except Exception:
        _crash_dump("main")
        try:
            import tkinter.messagebox as _mb
            _mb.showerror("启动失败",
                          "程序启动时出错，详情已写入 crash.log：\n"
                          + os.path.join(app_dir(), "crash.log"))
        except Exception:
            pass
        raise


if __name__ == "__main__":
    main()
