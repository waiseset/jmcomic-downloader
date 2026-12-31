# -*- coding: utf-8 -*-
"""JMComic 收藏下载器 v1.4 —— WebView2 (HTML/CSS) 界面 + Python 后端。

复用 jm_gui.py 里与界面无关的核心函数（配置、收藏抓取、下载引擎、记录、封面、看图解码）。
"""
import os
import sys
import io
import json
import time
import base64
import queue
import asyncio
import threading
import traceback

import jm_gui as core

APP_VERSION = "1.4.1"
TITLE = "JMComic 收藏下载器"

VERSION = APP_VERSION


def _data_url(raw, mime="image/jpeg"):
    return "data:%s;base64,%s" % (mime, base64.b64encode(raw).decode("ascii"))


def _file_data_url(path):
    ext = os.path.splitext(path)[1].lower()
    mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".webp": "image/webp", ".gif": "image/gif", ".bmp": "image/bmp"}.get(ext, "image/jpeg")
    with open(path, "rb") as f:
        return _data_url(f.read(), mime)


def _scaled_data_url(path, max_w=320, quality=72):
    """把原图缩到展示尺寸再 base64（原图常有 1-2MB，直接传会让界面卡顿）。"""
    try:
        from PIL import Image
        with Image.open(path) as im:
            im = im.convert("RGB")
            w, h = im.size
            if max_w and w > max_w:
                im = im.resize((max_w, max(1, int(h * max_w / w))), Image.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=quality, optimize=True)
            return _data_url(buf.getvalue(), "image/jpeg")
    except Exception:
        return _file_data_url(path)


def _thumb_path(aid):
    d = os.path.join(core.app_dir(), "covers", "_thumbs")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return os.path.join(d, str(aid) + ".jpg")


def _thumb_data_url(path, aid):
    """网格缩略图（磁盘缓存，宽度 ≤320），只编码一次。"""
    tp = _thumb_path(aid)
    try:
        if (not os.path.exists(tp)) or os.path.getmtime(tp) < os.path.getmtime(path):
            from PIL import Image
            with Image.open(path) as im:
                im = im.convert("RGB")
                w, h = im.size
                if w > 320:
                    im = im.resize((320, max(1, int(h * 320 / w))), Image.LANCZOS)
                im.save(tp, format="JPEG", quality=70, optimize=True)
        with open(tp, "rb") as f:
            return _data_url(f.read(), "image/jpeg")
    except Exception:
        return _scaled_data_url(path, 320, 70)


def _hwnd_by_title(title):
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    hwnd = user32.FindWindowW(None, title)
    if hwnd:
        return hwnd
    # 兜底：按当前进程 pid 找可见顶层窗口
    pid = os.getpid()
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def cb(h, _l):
        p = wintypes.DWORD()
        user32.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid and user32.IsWindowVisible(h):
            found.append(h)
        return True

    user32.EnumWindows(cb, 0)
    return found[0] if found else 0


class Bridge:
    # pywebview 的 inject_pywebview() 会按 dir(js_api) 递归遍历所有公开属性，
    # 把非方法对象（window / option / client / fav_items ...）也当成 API 命名空间去展开，
    # 在打包版里会卡在 getattr(window.native) 上，界面直接「未响应」。
    # 只暴露可调用的公开方法，递归就此终止。
    def __dir__(self):
        names = []
        for name in object.__dir__(self):
            if name.startswith("_"):
                continue
            try:
                attr = object.__getattribute__(self, name)
            except Exception:
                continue
            if callable(attr):
                names.append(name)
        return names

    def __init__(self):
        self.window = None
        self.cfg = core.load_config()
        self.records = core.load_records()
        self.user = ""
        self.pwd = ""
        self.option = None
        self.client = None
        self.fav_raw = []
        self.fav_items = []
        self.search_items = []
        self.search_mode = False
        self.user_dir = ""
        self.busy = False
        self.stop_event = threading.Event()
        self._detail_cache = {}
        self._cover_mem = {}
        self._thumb_mem = {}
        self._cover_lock = threading.Lock()
        # 事件合批队列：worker 线程只入队，后台泵每 ~70ms 一次性推给 JS
        self._evq = []
        self._evlock = threading.Lock()
        self._ev_thread = None
        self._ev_stop = False
        self._fav_busy = False
        self._dl_queue = None
        self._wloop = None
        self._watch_client = None
        self._watch_cache = {}
        self._domain_checked = False
        self._domain_lock = None
        self._version = VERSION

    # ------------------------------------------------------------ 工具
    def _emit(self, name, payload):
        """线程安全 + 合批：worker 线程不直接 evaluate_js（会阻塞 UI 线程导致未响应）。"""
        if self.window is None:
            return
        try:
            with self._evlock:
                self._evq.append((name, payload))
                if self._ev_thread is None or not self._ev_thread.is_alive():
                    self._ev_stop = False
                    self._ev_thread = threading.Thread(target=self._pump_events, daemon=True)
                    self._ev_thread.start()
        except Exception:
            pass

    def _pump_events(self):
        while not self._ev_stop:
            time.sleep(0.07)
            with self._evlock:
                if not self._evq:
                    continue
                batch = self._evq
                self._evq = []
            items = []
            for name, payload in batch:
                # 连续的同类高频事件只保留最后一条（进度类）
                if items and name == items[-1][0] and name in ("dl_tick", "fav_progress", "log"):
                    items[-1] = [name, payload]
                else:
                    items.append([name, payload])
            try:
                js = "window.__pyEvents && window.__pyEvents(%s)" % json.dumps(items, ensure_ascii=False)
                self.window.evaluate_js(js)
            except Exception:
                pass

    def _log(self, msg):
        self._emit("log", {"text": str(msg)})

    def _out_dir(self):
        d = self.cfg.get("out_dir") or os.path.join(core.app_dir(), "downloads")
        if not os.path.isdir(d):
            try:
                os.makedirs(d, exist_ok=True)
            except Exception:
                pass
        return d

    def _is_done(self, aid):
        if aid in self.records:
            return True
        d = os.path.join(self._out_dir(), aid)
        return core.album_has_images(d)

    def _annotate(self, items):
        out = []
        for it in items or []:
            d = dict(it)
            aid = str(d.get("album_id") or d.get("id") or "")
            if not aid:
                continue
            d["aid"] = aid
            d["title"] = d.get("title") or d.get("name") or ""
            d["author"] = d.get("author") or ""
            d["category"] = d.get("category") or ""
            d["is_fav"] = bool(d.get("is_fav", False))
            d["downloaded"] = self._is_done(aid)
            out.append(d)
        return out

    # ------------------------------------------------------------ 启动 / 配置
    def boot(self):
        # 1.4 新版界面默认封面视图（仅首次迁移，之后尊重用户选择）
        if str(self.cfg.get("ui_ver") or "") != "1.4":
            self.cfg["view_mode"] = "grid"
            self.cfg["ui_ver"] = "1.4"
            try:
                core.save_config(self.cfg)
            except Exception:
                pass
        self.records = core.load_records()
        user = str(self.cfg.get("last_user") or "")
        cached = []
        if user:
            cached = core.load_fav_cache(user) or []
        accounts = []
        for a in self.cfg.get("accounts", []):
            accounts.append({"username": a.get("username", ""),
                             "has_pwd": bool(a.get("password"))})
        theme = self.cfg.get("theme", "light")
        if theme not in ("light", "dark"):
            theme = "light"
        cfg = dict(self.cfg)
        cfg["theme"] = theme
        cfg["out_dir"] = self._out_dir()
        return {
            "version": APP_VERSION,
            "config": cfg,
            "accounts": accounts,
            "last_user": user,
            "favorites": self._annotate(cached),
            "records": self._records_list(),
        }

    def pick_account(self, username):
        for a in self.cfg.get("accounts", []):
            if a.get("username") == username:
                try:
                    return {"username": username, "password": core._unmask(a.get("password", ""))}
                except Exception:
                    return {"username": username, "password": ""}
        return {"username": username, "password": ""}

    def save_settings(self, data):
        if not isinstance(data, dict):
            return {"ok": False}
        allowed = ("out_dir", "suffix", "image_threads", "photo_threads", "album_workers",
                   "skip_exist", "only_new", "sort_mode", "view_mode", "theme", "fav_workers")
        for k in allowed:
            if k in data:
                self.cfg[k] = data[k]
        if self.cfg.get("theme") not in ("light", "dark"):
            self.cfg["theme"] = "light"
        core.save_config(self.cfg)
        if "out_dir" in data:
            try:
                os.makedirs(self._out_dir(), exist_ok=True)
            except Exception:
                pass
        return {"ok": True, "config": dict(self.cfg)}

    def choose_dir(self):
        try:
            import webview
            res = self.window.create_file_dialog(webview.FOLDER_DIALOG)
            if res:
                return {"path": res[0] if isinstance(res, (list, tuple)) else str(res)}
        except Exception as e:
            return {"error": str(e)}
        return {"path": ""}

    def open_path(self, kind="out", aid=""):
        try:
            if kind == "album":
                d = self._album_dir(aid)
            elif kind == "covers":
                d = core.covers_dir()
            else:
                d = self._out_dir()
            if d and os.path.isdir(d):
                os.startfile(d)
                return {"ok": True, "path": d}
            return {"ok": False, "error": "目录不存在"}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def copy_text(self, text):
        try:
            import ctypes
            from ctypes import wintypes
            kernel32 = ctypes.windll.kernel32
            user32 = ctypes.windll.user32
            kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
            kernel32.GlobalLock.restype = wintypes.LPVOID
            kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
            kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
            user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
            data = str(text) + "\0"
            raw = data.encode("utf-16-le")
            h = kernel32.GlobalAlloc(0x0042, len(raw))
            if not h:
                return {"ok": False}
            p = kernel32.GlobalLock(h)
            ctypes.memmove(p, raw, len(raw))
            kernel32.GlobalUnlock(h)
            if user32.OpenClipboard(0):
                user32.EmptyClipboard()
                user32.SetClipboardData(13, h)
                user32.CloseClipboard()
                return {"ok": True}
            return {"ok": False}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # ------------------------------------------------------------ 窗口控制
    def _hwnd(self):
        return _hwnd_by_title(TITLE)

    def win_minimize(self):
        import ctypes
        h = self._hwnd()
        if h:
            ctypes.windll.user32.ShowWindow(h, 6)

    def win_toggle_max(self):
        import ctypes
        h = self._hwnd()
        if h:
            u = ctypes.windll.user32
            u.ShowWindow(h, 9 if u.IsZoomed(h) else 3)
            self._apply_round()

    def win_close(self):
        try:
            if self.window is not None:
                self.window.destroy()
        except Exception:
            pass

    def win_drag(self):
        import ctypes
        h = self._hwnd()
        if h:
            ctypes.windll.user32.ReleaseCapture()
            ctypes.windll.user32.SendMessageW(h, 0xA1, 2, 0)

    def win_resize(self, edge):
        import ctypes
        h = self._hwnd()
        if not h:
            return
        code = {"left": 10, "right": 11, "top": 12, "topleft": 13,
                "topright": 14, "bottom": 15, "bottomleft": 16,
                "bottomright": 17}.get(str(edge), 0)
        if code:
            ctypes.windll.user32.ReleaseCapture()
            ctypes.windll.user32.SendMessageW(h, 0xA1, code, 0)
            self._apply_round()

    def _apply_round(self, radius=14):
        """Win11 圆角 + 深色标题栏；失败则用 SetWindowRgn 兜底。"""
        try:
            import ctypes
            from ctypes import wintypes
            h = self._hwnd()
            if not h:
                return
            u = ctypes.windll.user32
            if u.IsZoomed(h):
                u.SetWindowRgn(h, None, True)
                return
            dark = 1 if self.cfg.get("theme") == "dark" else 0
            dwm = ctypes.windll.dwmapi
            # DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWA_USE_IMMERSIVE_DARK_MODE = 20
            pref = ctypes.c_int(2)
            rc = dwm.DwmSetWindowAttribute(h, 33, ctypes.byref(pref), ctypes.sizeof(pref))
            dm = ctypes.c_int(dark)
            try:
                dwm.DwmSetWindowAttribute(h, 20, ctypes.byref(dm), ctypes.sizeof(dm))
            except Exception:
                pass
            if rc != 0:
                rect = wintypes.RECT()
                u.GetWindowRect(h, ctypes.byref(rect))
                w = max(1, rect.right - rect.left)
                ht = max(1, rect.bottom - rect.top)
                gdi = ctypes.windll.gdi32
                rgn = gdi.CreateRoundRectRgn(0, 0, w + 1, ht + 1, radius * 2, radius * 2)
                u.SetWindowRgn(h, rgn, True)
        except Exception:
            pass

    # ------------------------------------------------------------ 登录 / 收藏
    def login(self, user, pwd, remember=True):
        user = (user or "").strip()
        pwd = pwd or ""
        if not user or not pwd:
            return {"ok": False, "error": "请填写账号和密码"}
        try:
            option = core.build_option(
                user, pwd, self._out_dir(),
                suffix=self.cfg.get("suffix", ".png"),
                image_threads=max(4, int(self.cfg.get("image_threads", 64))),
                photo_threads=max(1, int(self.cfg.get("photo_threads", 8))))
            option.login_with_option_auth(force=True)
            client = option.new_jm_client()
            page, client = core.fetch_favorites_page(
                option, client, 1, tries=4,
                log=lambda m: self._log(m))
            self.user, self.pwd, self.option, self.client = user, pwd, option, client
            self.fav_raw = []
            self.search_mode = False
            self._detail_cache = {}
            self._watch_cache = {}
            self._watch_client = None
            self._domain_checked = False
            self.records = core.load_records()
            # 记住账号
            accounts = [a for a in self.cfg.get("accounts", []) if a.get("username") != user]
            if remember:
                accounts.insert(0, {"username": user, "password": core._mask(pwd)})
            else:
                accounts.insert(0, {"username": user, "password": ""})
            self.cfg["accounts"] = accounts[:10]
            self.cfg["last_user"] = user
            core.save_config(self.cfg)
            cached = core.load_fav_cache(user) or []
            return {"ok": True, "user": user, "total": page.total,
                    "favorites": self._annotate(cached)}
        except Exception as e:
            return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}

    def logout(self):
        self.user = self.pwd = ""
        self.option = None
        self.client = None
        self.fav_raw = []
        self.fav_items = []
        self.search_items = []
        self.search_mode = False
        self._detail_cache = {}
        self._watch_cache = {}
        self._watch_client = None
        return {"ok": True}

    def refresh_favorites(self):
        if not self.option:
            return {"ok": False, "error": "未登录"}
        threading.Thread(target=self._fav_worker, daemon=True).start()
        return {"ok": True}

    def _fav_worker(self):
        try:
            client = self.option.new_jm_client()
            page1, client = core.fetch_favorites_page(
                self.option, client, 1, log=lambda m: self._log(m))
            total_pages = page1.page_count
            total = page1.total
            self._emit("fav_progress", {"done": 1, "pages": total_pages,
                                        "count": len(page1.content), "total": total})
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
                pg, _ = core.fetch_favorites_page(
                    self.option, cli, pno, log=lambda m: self._log(m),
                    relogin_lock=lock)
                return pg

            pairs, info = core.gather_favorites(
                fetch, page1, total, total_pages, workers=len(clients),
                log=lambda m: self._log(m),
                progress=lambda done, allp: self._emit(
                    "fav_progress", {"done": done, "pages": allp, "count": -1, "total": total}))

            items = [{"album_id": aid,
                      "title": meta.get("name") or "",
                      "author": meta.get("author") or "",
                      "category": (meta.get("category") or {}).get("title") or "",
                      "is_fav": True}
                     for aid, meta in pairs]
            items, back = core.merge_favorites(self.fav_raw, items)
            if back:
                self._log("本次未取到 %d 部，已用本机缓存补齐" % back)
            self.fav_raw = items
            core.save_fav_cache(self.user, items, len(items))
            self._emit("favorites", {"items": self._annotate(items), "info": info,
                                     "total": total})
        except Exception as e:
            self._emit("fav_fail", {"error": "%s: %s" % (type(e).__name__, e)})

    def search(self, kw, page=1):
        kw = (kw or "").strip()
        if not self.option:
            return {"ok": False, "error": "请先登录"}
        if not kw:
            return {"ok": False, "error": "请输入关键词"}
        try:
            page = max(1, int(page or 1))
            cli = self.option.new_jm_client()
            pg = cli.search_site(kw, page=page)
            fav_ids = {str(it.get("album_id") or it.get("aid")) for it in self.fav_items}
            items = []
            for aid, meta in pg.content:
                it = core.search_meta_to_album(aid, meta)
                it["is_fav"] = it["album_id"] in fav_ids or bool(it.get("is_fav"))
                items.append(it)
            self.search_items = self._annotate(items)
            return {"ok": True, "kw": kw, "page": page, "items": self.search_items,
                    "total": pg.total, "pages": max(1, int(pg.page_count or 1))}
        except Exception as e:
            return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}

    def set_favorite(self, aid):
        aid = str(aid or "")
        if not self.option or not aid:
            return {"ok": False, "error": "未登录"}
        try:
            cli = self.option.new_jm_client()
            resp = cli.toggle_favorite_album(aid)
            data = getattr(resp, "model_data", None)
            typ = getattr(data, "type", None)
            if typ is None and isinstance(data, dict):
                typ = data.get("type")
            if typ not in ("add", "remove"):
                raise RuntimeError("未知返回：%r" % (data,))
            is_fav = (typ == "add")
            # 更新收藏缓存
            if is_fav:
                if not any(str(it.get("album_id") or it.get("aid")) == aid for it in self.fav_raw):
                    src = None
                    for it in self.fav_items + self.search_items:
                        if it.get("aid") == aid:
                            src = it
                            break
                    if src is None:
                        src = {"aid": aid, "title": aid}
                    self.fav_raw.append({"album_id": aid, "title": src.get("title", ""),
                                         "author": src.get("author", ""),
                                         "category": src.get("category", ""),
                                         "is_fav": True})
            else:
                self.fav_raw = [it for it in self.fav_raw
                                if str(it.get("album_id") or it.get("aid")) != aid]
            core.save_fav_cache(self.user, self.fav_raw, len(self.fav_raw))
            for it in self.fav_items:
                if it.get("aid") == aid:
                    it["is_fav"] = is_fav
            for it in self.search_items:
                if it.get("aid") == aid:
                    it["is_fav"] = is_fav
            return {"ok": True, "aid": aid, "is_fav": is_fav,
                    "favorites": self._annotate(self.fav_raw)}
        except Exception as e:
            return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}

    # ------------------------------------------------------------ 封面 / 详情
    def cover(self, aid):
        aid = str(aid or "")
        with self._cover_lock:
            if aid in self._cover_mem:
                return {"ok": True, "data": self._cover_mem[aid]}
        try:
            path = core.cover_path(aid)
            if not os.path.exists(path):
                if not self.option:
                    return {"ok": False}
                cli = self.option.new_jm_client()
                path = core.fetch_cover(cli, aid)
            if path and os.path.exists(path):
                data = _scaled_data_url(path, 720, 82)
                with self._cover_lock:
                    if len(self._cover_mem) > 12:
                        self._cover_mem.clear()
                    self._cover_mem[aid] = data
                return {"ok": True, "data": data}
        except Exception:
            pass
        return {"ok": False}

    def covers(self, aids):
        """网格批量封面：返回 ≤320px 的缩略图（内存+磁盘缓存），体积约为原图 1/10。"""
        out = {}
        try:
            from concurrent.futures import ThreadPoolExecutor
            aids = [str(a) for a in (aids or []) if a]
            with self._cover_lock:
                for a in aids:
                    if a in self._thumb_mem:
                        out[a] = self._thumb_mem[a]
            miss = [a for a in aids if a not in out]
            if not miss:
                return out

            def one(aid):
                try:
                    path = core.cover_path(aid)
                    if not os.path.exists(path):
                        if not self.option:
                            return None
                        cli = self.option.new_jm_client()
                        path = core.fetch_cover(cli, aid)
                    if path and os.path.exists(path):
                        return _thumb_data_url(path, aid)
                except Exception:
                    pass
                return None

            with ThreadPoolExecutor(max_workers=6) as ex:
                for aid, data in zip(miss, ex.map(one, miss)):
                    if not data:
                        continue
                    out[aid] = data
                    with self._cover_lock:
                        if len(self._thumb_mem) > 600:
                            self._thumb_mem.clear()
                        self._thumb_mem[aid] = data
        except Exception:
            pass
        return out

    def detail(self, aid):
        aid = str(aid or "")
        if not aid:
            return {"ok": False, "error": "缺少相册ID"}
        base = None
        for it in self.fav_items + self.search_items:
            if it.get("aid") == aid:
                base = it
                break
        rec = self.records.get(aid) or {}
        info = {"id": aid, "name": (base or {}).get("title") or rec.get("title") or aid,
                "authors": (base or {}).get("author") or "", "tags": "",
                "pages": "", "episodes": "", "pub": "", "updated": "",
                "likes": "", "views": "", "comments": "", "desc": "",
                "is_fav": bool((base or {}).get("is_fav")) or any(
                    str(it.get("album_id") or it.get("aid")) == aid for it in self.fav_raw),
                "downloaded": self._is_done(aid),
                "dir": rec.get("dir", "")}
        try:
            if self.option:
                detail = self._detail_cache.get(aid)
                if detail is None:
                    cli = self.option.new_jm_client()
                    detail = cli.get_album_detail(aid)
                    self._detail_cache[aid] = detail
                    if len(self._detail_cache) > 60:
                        for k in list(self._detail_cache)[:20]:
                            self._detail_cache.pop(k, None)
                d = core.album_detail_dict(detail)
                merged = dict(info)
                merged.update({k: v for k, v in d.items() if v not in ("", None, 0)})
                merged["id"] = aid
                merged["is_fav"] = info["is_fav"]
                merged["downloaded"] = info["downloaded"]
                merged["dir"] = info["dir"]
                info = merged
        except Exception as e:
            info["error"] = "%s: %s" % (type(e).__name__, e)
        info["cover"] = None
        return {"ok": True, "detail": info}

    # ------------------------------------------------------------ 记录
    def _records_list(self):
        rows = []
        for rec in self.records.values():
            r = dict(rec)
            r["id"] = str(r.get("id") or "")
            rows.append(r)
        rows.sort(key=lambda r: str(r.get("ts", "")), reverse=True)
        return rows

    def records_list(self):
        self.records = core.load_records()
        return {"items": self._records_list()}

    def records_add(self, text, view_ids=None):
        text = (text or "").strip()
        if not text:
            return {"ok": False, "error": "请输入序号或相册ID"}
        tokens = core.parse_selection(text)
        view_ids = [str(x) for x in (view_ids or [])]
        by_idx = {i: aid for i, aid in enumerate(view_ids, 1)}
        known = {}
        for it in self.fav_items + self.search_items:
            known[str(it.get("aid"))] = it
        added = []
        for t in tokens:
            aid = None
            if t in by_idx:
                aid = by_idx[t]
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
                legacy = os.path.join(self._out_dir(), aid)
                dirpath = legacy if os.path.isdir(legacy) else ""
            core.add_record(aid, it.get("title", rec.get("title", "")), dirpath, 0,
                            core.count_images(dirpath) if dirpath else 0,
                            self.user, "manual")
            added.append(aid)
        self.records = core.load_records()
        return {"ok": True, "added": added, "items": self._records_list()}

    def records_remove(self, ids):
        ids = [str(i) for i in (ids or [])]
        if ids:
            core.remove_records(ids)
        self.records = core.load_records()
        return {"ok": True, "items": self._records_list()}

    def records_clear(self):
        try:
            core.save_records({})
        except Exception:
            pass
        self.records = {}
        return {"ok": True, "items": []}

    def records_mark(self, aids):
        for aid in [str(a) for a in (aids or [])]:
            it = None
            for x in self.fav_items + self.search_items:
                if x.get("aid") == aid:
                    it = x
                    break
            d = self._album_dir(aid)
            core.add_record(aid, (it or {}).get("title", ""), d if os.path.isdir(d) else "", 0,
                            core.count_images(d) if os.path.isdir(d) else 0,
                            self.user, "mark")
        self.records = core.load_records()
        return {"ok": True, "items": self._records_list()}

    def records_export(self):
        if not self.records:
            return {"ok": False, "error": "还没有下载记录可导出"}
        try:
            import webview
            path = self.window.create_file_dialog(
                webview.SAVE_DIALOG, save_filename="下载记录.json",
                file_types=("JSON (*.json)", "CSV (*.csv)"))
            if isinstance(path, (list, tuple)):
                path = path[0] if path else ""
            if not path:
                return {"ok": False, "cancelled": True}
            rows = sorted(self.records.values(), key=lambda r: str(r.get("ts", "")))
            if str(path).lower().endswith(".csv"):
                import csv
                with open(path, "w", encoding="utf-8-sig", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(["相册ID", "标题", "话数", "图片数", "下载时间", "目录"])
                    for r in rows:
                        w.writerow([r.get("id", ""), r.get("title", ""), r.get("chapters", 0),
                                    r.get("images", 0), r.get("ts", ""), r.get("dir", "")])
            else:
                with open(path, "w", encoding="utf-8") as f:
                    json.dump({"version": 1,
                               "exported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                               "items": self.records}, f, ensure_ascii=False, indent=1)
            return {"ok": True, "path": path, "count": len(rows)}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def records_import(self):
        try:
            import webview
            res = self.window.create_file_dialog(
                webview.OPEN_DIALOG, allow_multiple=False,
                file_types=("JSON / CSV (*.json;*.csv)", "所有文件 (*.*)"))
            if isinstance(res, (list, tuple)):
                path = res[0] if res else ""
            else:
                path = str(res or "")
            if not path:
                return {"ok": False, "cancelled": True}
            added = 0
            if str(path).lower().endswith(".csv"):
                import csv
                with open(path, encoding="utf-8-sig", newline="") as f:
                    for row in csv.DictReader(f):
                        aid = str(row.get("相册ID") or row.get("id") or "").strip()
                        if not aid:
                            continue
                        core.add_record(aid, row.get("标题") or row.get("title") or "",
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
                    core.add_record(aid, r.get("title", ""), r.get("dir", ""),
                                    int(r.get("chapters") or 0), int(r.get("images") or 0),
                                    self.user, "import")
                    added += 1
            self.records = core.load_records()
            return {"ok": True, "added": added, "items": self._records_list()}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # ------------------------------------------------------------ 下载
    def _album_dir(self, aid):
        rec = self.records.get(str(aid)) or {}
        if rec.get("dir") and os.path.isdir(rec["dir"]):
            return rec["dir"]
        return os.path.join(self._out_dir(), str(aid))

    def download(self, aids):
        if self.busy:
            return {"ok": False, "error": "已有下载任务在进行"}
        ids = [str(a) for a in (aids or []) if a]
        if not ids:
            return {"ok": False, "error": "没有要下载的漫画"}
        self.busy = True
        self.stop_event.clear()
        threading.Thread(target=self._download_worker, args=(ids,), daemon=True).start()
        return {"ok": True, "total": len(ids)}

    def _download_worker(self, targets):
        q = queue.Queue()
        self._dl_queue = q
        t = threading.Thread(
            target=core.run_download_batch,
            args=(self.user, self.pwd, self._out_dir(), targets, dict(self.cfg), q, self.stop_event),
            daemon=True)
        t.start()
        total = len(targets)
        self._emit("dl_start", {"total": total})
        while True:
            try:
                kind, data = q.get(timeout=0.4)
            except queue.Empty:
                if not t.is_alive():
                    break
                continue
            if kind == "dl_tick":
                images, elapsed = data
                self._emit("dl_tick", {"images": images, "elapsed": elapsed})
            elif kind == "dl_album":
                idx, aid, title, status, n = data
                self._emit("dl_album", {"idx": idx, "aid": aid, "title": title,
                                        "status": status, "n": n})
            elif kind == "dl_record":
                self.records = core.load_records()
            elif kind == "log":
                self._log(data)
            elif kind == "dl_done":
                ok, fail, skip, images, elapsed = data
                self.records = core.load_records()
                self.busy = False
                self._emit("dl_done", {"ok": ok, "fail": fail, "skip": skip,
                                       "images": images, "elapsed": elapsed})
                break
        self.busy = False

    def stop_download(self):
        self.stop_event.set()
        return {"ok": True}

    # ------------------------------------------------------------ 观看
    def _start_watch_loop(self):
        if self._wloop is not None:
            return
        self._wloop = asyncio.new_event_loop()

        def run():
            asyncio.set_event_loop(self._wloop)
            try:
                self._wloop.run_forever()
            except Exception:
                pass

        threading.Thread(target=run, daemon=True, name="jm-web-watch").start()

    def _ensure_watch_client(self):
        self._start_watch_loop()
        if self._watch_client is None:
            if not self.option:
                raise RuntimeError("未登录，无法在线观看")
            self._watch_client = self.option.new_jm_async_client(max_clients=16)
            asyncio.run_coroutine_threadsafe(self._watch_client.setup(), self._wloop).result(60)
            self._domain_checked = False
        return self._watch_client

    def _run_watch(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self._wloop).result(240)

    def _local_chapters(self, aid):
        d = self._album_dir(aid)
        if not os.path.isdir(d):
            return None

        def imgs(p):
            try:
                names = [f for f in os.listdir(p) if f.lower().endswith(core.IMG_EXTS)]
            except Exception:
                return []
            return [os.path.join(p, f) for f in sorted(names, key=core._natural_key)]

        direct = imgs(d)
        if direct:
            return [{"name": os.path.basename(d.rstrip("\\/")) or "本地", "_paths": direct}]
        subs = []
        try:
            for name in sorted(os.listdir(d), key=core._natural_key):
                p = os.path.join(d, name)
                if os.path.isdir(p):
                    fs = imgs(p)
                    if fs:
                        subs.append({"name": name, "_paths": fs})
        except Exception:
            pass
        return subs or None

    def watch_chapters(self, aid):
        aid = str(aid or "")
        if not aid:
            return {"ok": False, "error": "缺少相册ID"}
        try:
            local = self._local_chapters(aid)
            if local:
                self._watch_cache[aid] = {"local": True, "chapters": local}
                return {"ok": True, "local": True,
                        "chapters": [{"name": c["name"], "pages": len(c["_paths"])} for c in local]}
            cli = None
            if self.option:
                cli = self.option.new_jm_async_client(max_clients=16)
            self._ensure_watch_client()
            wc = self._watch_client

            async def get_chs():
                detail = self._detail_cache.get(aid)
                if detail is None:
                    detail = await wc.get_album_detail(aid)
                    self._detail_cache[aid] = detail
                eps = list(getattr(detail, "episode_list", None) or [])
                out = []
                for i, ep in enumerate(eps):
                    try:
                        pid = str(ep[0])
                        nm = str(ep[2]) if len(ep) > 2 and ep[2] else "第%d话" % (i + 1)
                    except Exception:
                        continue
                    if len(eps) > 1:
                        nm = "第%d话" % (i + 1) if nm == getattr(detail, "name", "") else \
                            "第%d话 · %s" % (i + 1, nm)
                    out.append({"pid": pid, "name": nm[:60]})
                if not out:
                    out = [{"pid": aid, "name": "第1话"}]
                return out

            chs = self._run_watch(get_chs())
            self._watch_cache[aid] = {"local": False, "chapters": chs}
            return {"ok": True, "local": False,
                    "chapters": [{"name": c["name"], "pages": 0} for c in chs]}
        except Exception as e:
            return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}

    async def _ensure_domains(self, img_url):
        if self._domain_checked or self._watch_client is None:
            return
        if self._domain_lock is None:
            self._domain_lock = asyncio.Lock()
        async with self._domain_lock:
            if self._domain_checked:
                return
            self._domain_checked = True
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
                        r = await self._watch_client._session.get(
                            "https://%s%s" % (dom, path), headers=headers, timeout=2.5)
                        return dom, (r.status_code == 200 and len(r.content) > 0)
                    except Exception:
                        return dom, False

                results = await asyncio.gather(*[probe(d) for d in candidates])
                fail = self._watch_client._image_domain_fail_count
                healthy = []
                for dom, ok in results:
                    fail[dom] = 0 if ok else 1000
                    if ok:
                        healthy.append(dom)
                if healthy:
                    hs = set(healthy)
                    rest = [d for d in JmModuleConfig.DOMAIN_IMAGE_LIST
                            if JmcomicText.parse_to_jm_domain(d) not in hs]
                    JmModuleConfig.DOMAIN_IMAGE_LIST = list(healthy) + rest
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

    async def _fetch_pages_async(self, pid, start, count):
        wc = self._watch_client
        photo = await wc.get_photo_detail(pid, fetch_album=False)
        pages = [photo[i] for i in range(len(photo))]
        total = len(pages)
        start = max(0, int(start))
        end = min(total, start + max(1, int(count)))
        sem = asyncio.Semaphore(6)

        async def one(i):
            async with sem:
                page = pages[i]
                url = page.download_url
                await self._ensure_domains(url)
                self._rotate_domains()
                resp = await wc.get_jm_image(url)
                data = resp.content
            img = await asyncio.to_thread(core.decode_jm_image_memory, data, page)
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGB")
            buf = io.BytesIO()
            img.convert("RGB").save(buf, "JPEG", quality=88)
            return i, _data_url(buf.getvalue(), "image/jpeg")

        out = {}
        errs = {}
        results = await asyncio.gather(*[one(i) for i in range(start, end)],
                                       return_exceptions=True)
        for r in results:
            if isinstance(r, Exception):
                errs[str(getattr(r, "args", ""))] = "%s: %s" % (type(r).__name__, r)
            else:
                out[str(r[0])] = r[1]
        return {"total": total, "images": out, "errors": errs}

    def watch_pages(self, aid, ch, start=0, count=6):
        aid = str(aid or "")
        try:
            ch = int(ch or 0)
            start = int(start or 0)
            count = max(1, min(12, int(count or 6)))
            cache = self._watch_cache.get(aid)
            if not cache:
                r = self.watch_chapters(aid)
                if not r.get("ok"):
                    return r
                cache = self._watch_cache.get(aid) or {}
            chs = cache.get("chapters") or []
            if not chs:
                return {"ok": False, "error": "没有章节"}
            if cache.get("local"):
                paths = chs[max(0, min(ch, len(chs) - 1))]["_paths"]
                out = {}
                for i in range(start, min(len(paths), start + count)):
                    try:
                        out[str(i)] = _file_data_url(paths[i])
                    except Exception as e:
                        out[str(i)] = ""
                return {"ok": True, "local": True, "total": len(paths), "images": out}
            pid = chs[max(0, min(ch, len(chs) - 1))]["pid"]
            self._ensure_watch_client()
            res = self._run_watch(self._fetch_pages_async(pid, start, count))
            res["ok"] = True
            res["local"] = False
            return res
        except Exception as e:
            return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}

    # ------------------------------------------------------------ 其它
    def clear_covers(self):
        try:
            d = core.covers_dir()
            if os.path.isdir(d):
                for f in os.listdir(d):
                    try:
                        os.remove(os.path.join(d, f))
                    except Exception:
                        pass
                td = os.path.join(d, "_thumbs")
                if os.path.isdir(td):
                    for f in os.listdir(td):
                        try:
                            os.remove(os.path.join(td, f))
                        except Exception:
                            pass
            with self._cover_lock:
                self._cover_mem.clear()
                self._thumb_mem.clear()
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}


def ui_dir():
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "ui")


def main():
    # pywebview 6.x 在 WinForms 下会反复把内部异常打到 stderr（无害但刷屏/拖慢消息循环）
    import logging
    try:
        logging.getLogger("pywebview").disabled = True
        logging.getLogger("pywebview").setLevel(logging.CRITICAL)
    except Exception:
        pass
    import webview
    bridge = Bridge()
    window = webview.create_window(
        TITLE, url=os.path.join(ui_dir(), "index.html"),
        width=1180, height=760, min_size=(980, 640), frameless=True,
        background_color="#f6f6f7", js_api=bridge, text_select=False)
    bridge.window = window

    def on_shown():
        time.sleep(0.4)
        bridge._apply_round()

    try:
        window.events.shown += on_shown
        window.events.resized += lambda *_: bridge._apply_round()
    except Exception:
        pass
    webview.start(gui="edgechromium", debug=False, private_mode=False)


if __name__ == "__main__":
    main()
