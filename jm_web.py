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
import re
import html as _html
import asyncio
import threading
import traceback
import shutil

import jm_gui as core
import jm_net as net

APP_VERSION = "1.7.2"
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


def _draw_app_icon(size=64):
    """原 JM 图标样式，白底黑图案（托盘兜底用）：两条短横条 + 放大的 JM 字母。"""
    try:
        from PIL import Image, ImageDraw, ImageFont
        S = max(16, int(size))
        K = 4  # 超采样
        W = S * K
        im = Image.new("RGBA", (W, W), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        r = int(W * 0.22)
        d.rounded_rectangle([0, 0, W - 1, W - 1], radius=r, fill=(255, 255, 255, 255),
                            outline=(28, 28, 30, 255), width=max(1, int(W * 0.03)))
        ink = (24, 24, 26, 255)
        def bar(x0, y0, x1, y1, rad):
            d.rounded_rectangle([int(W * x0), int(W * y0), int(W * x1), int(W * y1)],
                                radius=int(W * rad), fill=ink)
        bar(0.20, 0.14, 0.80, 0.255, 0.04)
        bar(0.20, 0.295, 0.80, 0.41, 0.04)
        try:
            f = ImageFont.truetype(r"C:\Windows\Fonts\arialbd.ttf", int(W * 0.58))
        except Exception:
            f = ImageFont.load_default()
        text = "JM"
        bbox = d.textbbox((0, 0), text, font=f)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        x = (W - tw) // 2 - bbox[0]
        y = int(W * 0.925) - th - bbox[1]
        d.text((x, y), text, font=f, fill=ink)
        return im.resize((S, S), Image.LANCZOS)
    except Exception:
        return None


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
        self.user_info = {}
        self.discover_items = []
        self.watch_items = []
        self.rank_items = []
        self.msg_items = []
        self._maximized = False
        self._normal_rect = None
        self._tray = None
        self._allow_close = False
        self._checkin_busy = False
        self._checkin_done = False
        self._photo_cache = {}
        self._net_route = None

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

    def _fav_ids(self):
        ids = set()
        for it in self.fav_raw or []:
            v = str(it.get("album_id") or it.get("aid") or "")
            if v:
                ids.add(v)
        return ids

    def _parse_user_info(self, resp):
        rd = getattr(resp, "res_data", None)
        if not isinstance(rd, dict):
            return {}
        keys = ("uid", "username", "level", "level_name", "exp", "nextLevelExp",
                "expPercent", "coin", "album_favorites", "album_favorites_max",
                "charge", "message")
        return {k: rd.get(k) for k in keys}

    def _refresh_user_info(self):
        try:
            if not (self.option and self.user):
                return {}
            cli = net.shared_sync_client(self.option)
            resp = cli.login(self.user, self.pwd)
            info = self._parse_user_info(resp)
            if info:
                self.user_info = info
            return self.user_info
        except Exception:
            return self.user_info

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
            "user_info": self.user_info,
            "checkin_done": self._checkin_done,
            "records": self._records_list(),
            "net": self._net_summary(),
        }

    # ------------------------------------------------------------ 网络（v1.7.0）
    def _net_summary(self):
        try:
            route = net.last_route() or {}
        except Exception:
            route = {}
        try:
            pstate = net.proxy_state()
        except Exception:
            pstate = {"mode": "auto", "url": "", "system": "", "active": False}
        return {"proxy": pstate, "route": route, "settings": net.settings()}

    def net_info(self):
        """返回当前代理状态与上次线路测速结果。"""
        return {"ok": True, "net": self._net_summary()}

    def _net_route_done(self, route):
        """后台测速完成：更新 API 域名顺序，并把结果推给界面。"""
        try:
            self._net_route = route
            if self.option and net.fast_api_domains():
                self.option.client.domain = {"api": net.fast_api_domains()}
        except Exception:
            pass
        try:
            self._emit("net_route", {"net": self._net_summary()})
        except Exception:
            pass

    def net_test(self, maxtime=8):
        """立即测速全部 API / 图床域名并应用优选结果（设置页「开始测速」）。"""
        try:
            try:
                timeout = max(3, min(15, int(maxtime or 8)))
            except Exception:
                timeout = 8
            route = net.run_speedtest(timeout=timeout, apply=True)
            self._net_route = route
            ok_api = [x for x in route.get("api") or [] if x.get("ok")]
            ok_img = [x for x in route.get("image") or [] if x.get("ok")]
            if ok_api and self.option:
                try:
                    self.option.client.domain = {"api": net.fast_api_domains()}
                except Exception:
                    pass
            if net.settings().get("net_doh"):
                try:
                    net.warm_doh(net._warm_hosts())
                except Exception:
                    pass
            self._log("线路测速：API %d/%d 可用，图床 %d/%d 可用，用时 %.1fs" % (
                len(ok_api), len(route.get("api") or []),
                len(ok_img), len(route.get("image") or []),
                (route.get("cost_ms") or 0) / 1000.0))
            return {"ok": True, "net": self._net_summary()}
        except Exception as e:
            return {"ok": False, "error": "%s: %s" % (type(e).__name__, e),
                    "net": self._net_summary()}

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
                   "skip_exist", "only_new", "sort_mode", "view_mode", "theme", "fav_workers",
                   "auto_checkin", "tray", "net_proxy_mode", "net_proxy_url", "net_doh",
                   "net_doh_url", "net_timeout", "net_auto_route")
        for k in allowed:
            if k in data:
                self.cfg[k] = data[k]
        if self.cfg.get("theme") not in ("light", "dark"):
            self.cfg["theme"] = "light"
        core.save_config(self.cfg)
        try:
            net.configure(self.cfg)
            if self.option:
                # 网络设置变更后重建客户端域名顺序，下次请求即生效
                self.option.client.domain = {"api": net.fast_api_domains()}
        except Exception:
            pass
        if "out_dir" in data:
            try:
                os.makedirs(self._out_dir(), exist_ok=True)
            except Exception:
                pass
        return {"ok": True, "config": dict(self.cfg), "net": self._net_summary()}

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

    def _get_rect(self, h=None):
        import ctypes
        from ctypes import wintypes
        h = h or self._hwnd()
        r = wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(h, ctypes.byref(r))
        return (r.left, r.top, max(1, r.right - r.left), max(1, r.bottom - r.top))

    def _work_area(self, x=None, y=None):
        """返回 (left, top, w, h)；给定屏幕坐标时取该坐标所在显示器的工作区。"""
        import ctypes
        from ctypes import wintypes
        if x is not None and y is not None:
            try:
                class POINT(ctypes.Structure):
                    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

                class MONITORINFO(ctypes.Structure):
                    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

                u = ctypes.windll.user32
                hmon = u.MonitorFromPoint(POINT(int(x), int(y)), 2)  # DEFAULTTONEAREST
                mi = MONITORINFO()
                mi.cbSize = ctypes.sizeof(MONITORINFO)
                if hmon and u.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                    r = mi.rcWork
                    if r.right > r.left and r.bottom > r.top:
                        return (r.left, r.top, r.right - r.left, r.bottom - r.top)
            except Exception:
                pass
        r = wintypes.RECT()
        try:
            ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0)
            if r.right > r.left and r.bottom > r.top:
                return (r.left, r.top, r.right - r.left, r.bottom - r.top)
        except Exception:
            pass
        return (0, 0, 1280, 800)

    def _set_rect(self, h, x, y, w, ht):
        import ctypes
        ctypes.windll.user32.SetWindowPos(h, 0, int(x), int(y), int(w), int(ht),
                                          0x0004 | 0x0010)  # NOZORDER | NOACTIVATE

    def win_minimize(self):
        import ctypes
        h = self._hwnd()
        if h:
            ctypes.windll.user32.ShowWindow(h, 6)

    def win_toggle_max(self):
        import ctypes
        h = self._hwnd()
        if not h:
            return {"maximized": False}
        u = ctypes.windll.user32
        if self._maximized:
            x, y, w, ht = self._normal_rect or self._work_area()
            if u.IsIconic(h):
                u.ShowWindow(h, 9)
            self._set_rect(h, x, y, w, ht)
            self._maximized = False
            self._normal_rect = None
        else:
            cx, cy, cw, ch = self._get_rect(h)
            self._normal_rect = (cx, cy, cw, ch)
            x, y, w, ht = self._work_area(cx + cw // 2, cy + ch // 2)
            self._set_rect(h, x, y, w, ht)
            self._maximized = True
        self._apply_round()
        return {"maximized": self._maximized}

    def win_is_max(self):
        return {"maximized": self._maximized}

    def win_bounds(self):
        h = self._hwnd()
        if not h:
            return {"ok": False}
        x, y, w, ht = self._get_rect(h)
        return {"ok": True, "x": x, "y": y, "w": w, "h": ht, "maximized": self._maximized}

    def win_move(self, x, y):
        h = self._hwnd()
        if not h or self._maximized:
            return {"ok": False}
        import ctypes
        ctypes.windll.user32.SetWindowPos(h, 0, int(x), int(y), 0, 0,
                                          0x0001 | 0x0004 | 0x0010)  # NOSIZE|NOZORDER|NOACTIVATE
        return {"ok": True}

    def win_drag_prepare(self, sx, sy):
        """从最大化状态拖动：先恢复原大小，让光标落在标题栏上。"""
        if not self._maximized:
            return {"ok": False}
        import ctypes
        h = self._hwnd()
        if not h:
            return {"ok": False}
        wa = self._work_area()
        nx, ny, nw, nh = self._normal_rect or (
            wa[0] + 60, wa[1] + 40, max(980, wa[2] - 120), max(640, wa[3] - 80))
        fx = (float(sx) - wa[0]) / max(1.0, float(wa[2]))
        fx = min(max(fx, 0.02), 0.98)
        x = int(float(sx) - fx * nw)
        y = int(float(sy) - max(14.0, nh * 0.03))
        self._maximized = False
        self._set_rect(h, x, y, nw, nh)
        self._apply_round()
        return {"ok": True, "x": x, "y": y, "w": nw, "h": nh}

    def win_close(self):
        if self.cfg.get("tray", True):
            self._hide_to_tray()
        else:
            self._quit()

    def _quit(self, icon=None, item=None):
        self._allow_close = True
        try:
            if self._tray is not None:
                self._tray.stop()
        except Exception:
            pass
        try:
            if self.window is not None:
                self.window.destroy()
        except Exception:
            pass

    def _show_from_tray(self, icon=None, item=None):
        try:
            if self.window is not None:
                self.window.show()
                self.window.restore()
            self._apply_round()
        except Exception:
            pass

    def _hide_to_tray(self):
        try:
            self._ensure_tray()
            if self.window is not None:
                self.window.hide()
        except Exception:
            pass

    def _tray_image(self):
        try:
            from PIL import Image
            for p in (os.path.join(getattr(sys, "_MEIPASS", ""), "app.ico"),
                      os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.ico")):
                if p and os.path.exists(p):
                    return Image.open(p).convert("RGBA").resize((64, 64))
        except Exception:
            pass
        try:
            return _draw_app_icon(64)
        except Exception:
            return None

    def _ensure_tray(self):
        if self._tray is not None:
            return
        try:
            import pystray
        except Exception:
            return
        img = self._tray_image()
        if img is None:
            return
        self._tray = pystray.Icon(
            "jmcomic-downloader", img, TITLE,
            pystray.Menu(
                pystray.MenuItem("显示主界面", self._show_from_tray, default=True),
                pystray.MenuItem("退出 JMComic", self._quit),
            ))
        try:
            self._tray.run_detached()
        except Exception:
            self._tray = None

    def _on_closing(self):
        if self._allow_close:
            return True
        if self.cfg.get("tray", True):
            self._hide_to_tray()
            return False
        return True

    def win_drag(self, sx=0, sy=0, dx=0, dy=0):
        """前端自绘拖动：首次调用记录起点（最大化时先还原），之后按屏幕位移移动窗口。"""
        import ctypes
        h = self._hwnd()
        if not h:
            return {"ok": False}
        dx, dy = int(round(float(dx))), int(round(float(dy)))
        d = getattr(self, "_drag", None)
        if not d:
            wa = self._work_area(dx, dy)
            if self._maximized:
                nx, ny, nw, nh = self._normal_rect or (
                    wa[0] + 80, wa[1] + 60,
                    max(980, int(wa[2] * 0.86)), max(620, int(wa[3] * 0.84)))
                nw = min(nw, wa[2])
                nh = min(nh, wa[3])
                fx = min(max((dx - wa[0]) / max(1.0, float(wa[2])), 0.05), 0.95)
                wx = int(dx - fx * nw)
                wy = int(dy - 16)
                wx = max(wa[0], min(wx, wa[0] + wa[2] - nw))
                wy = max(wa[1], min(wy, wa[1] + wa[3] - nh))
                self._maximized = False
                self._normal_rect = None
                self._drag = {"ax": wx, "ay": wy, "dx": dx, "dy": dy}
                self._set_rect(h, wx, wy, nw, nh)
                self._apply_round()
                return {"ok": True, "restored": True}
            x, y, w, ht = self._get_rect(h)
            self._drag = {"ax": x, "ay": y, "dx": dx, "dy": dy}
            return {"ok": True, "restored": False}
        nx = d["ax"] + (dx - d["dx"])
        ny = d["ay"] + (dy - d["dy"])
        wa = self._work_area(dx, dy)
        _, _, w, ht = self._get_rect(h)
        ny = max(wa[1], ny)
        nx = max(wa[0] - w + 120, min(nx, wa[0] + wa[2] - 120))
        if not self._maximized:
            ctypes.windll.user32.SetWindowPos(h, 0, int(nx), int(ny), 0, 0,
                                              0x0001 | 0x0004 | 0x0010)
        return {"ok": True, "x": nx, "y": ny}

    def win_drag_end(self, dx=0, dy=0):
        """拖动结束：窗口贴到工作区顶部则自动最大化（类似 Windows 贴边）。"""
        self._drag = None
        h = self._hwnd()
        if not h:
            return {"ok": False, "maximized": self._maximized}
        if self._maximized:
            return {"ok": True, "maximized": True}
        x, y, w, ht = self._get_rect(h)
        wa = self._work_area(x + w // 2, y + ht // 2)
        if y <= wa[1] + 2:
            return dict(self.win_toggle_max(), ok=True)
        return {"ok": True, "maximized": self._maximized}

    def win_resize(self, edge):
        import ctypes
        h = self._hwnd()
        if not h:
            return
        if self._maximized:
            self.win_toggle_max()
            return {"ok": True, "maximized": False}
        self._maximized = False
        self._normal_rect = None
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
            dwm = ctypes.windll.dwmapi
            pref = ctypes.c_int(1 if self._maximized else 2)
            # DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWA_USE_IMMERSIVE_DARK_MODE = 20
            rc = dwm.DwmSetWindowAttribute(h, 33, ctypes.byref(pref), ctypes.sizeof(pref))
            dm = ctypes.c_int(1 if self.cfg.get("theme") == "dark" else 0)
            try:
                dwm.DwmSetWindowAttribute(h, 20, ctypes.byref(dm), ctypes.sizeof(dm))
            except Exception:
                pass
            if u.IsZoomed(h) or self._maximized:
                u.SetWindowRgn(h, None, True)
                return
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
            login_resp = option.login_with_option_auth(force=True)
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
            self._checkin_done = False
            self._photo_cache = {}
            try:
                net.reset_clients()
                net.apply_cached_route()
                net.background_setup(log=self._log, on_route=self._net_route_done)
            except Exception:
                pass
            self.user_info = self._parse_user_info(login_resp)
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
            self.fav_items = self._annotate(cached)
            if self.cfg.get("auto_checkin", True):
                threading.Thread(target=self._auto_checkin, daemon=True).start()
            return {"ok": True, "user": user, "total": page.total,
                    "favorites": self._annotate(cached),
                    "user_info": self.user_info}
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
        self.user_info = {}
        self.discover_items = []
        self.watch_items = []
        self.rank_items = []
        self.msg_items = []
        self._checkin_done = False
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
            # 资料里的收藏数来自登录接口，列表接口偶发滞后（服务端缓存）：不一致时重取一次第 1 页
            profile_total = int(self.user_info.get("album_favorites") or 0)
            hint = ""
            if profile_total and int(total or 0) < profile_total - 2:
                self._log("收藏列表 total=%s < 资料收藏数 %s，缓存可能滞后，重取第 1 页…" % (total, profile_total))
                time.sleep(1.2)
                try:
                    page1b, client = core.fetch_favorites_page(
                        self.option, self.option.new_jm_client(), 1,
                        log=lambda m: self._log(m))
                    if int(page1b.total or 0) >= int(total or 0):
                        page1, total = page1b, page1b.total
                        total_pages = page1.page_count
                except Exception as e:
                    self._log("重取第 1 页失败：%s" % str(e)[:80])
                if int(total or 0) < profile_total - 2:
                    hint = ("JM 收藏列表返回 %s 部，账号资料显示 %s 部，列表可能仍在缓存中，稍后再刷新试试"
                            % (total, profile_total))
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
            self.fav_items = self._annotate(items)
            core.save_fav_cache(self.user, items, len(items))
            self._emit("favorites", {"items": self.fav_items, "info": info,
                                     "total": total, "hint": hint})
        except Exception as e:
            self._emit("fav_fail", {"error": "%s: %s" % (type(e).__name__, e)})

    def search(self, kw, page=1, time="a", category="0", order="mr"):
        kw = (kw or "").strip()
        if not self.option:
            return {"ok": False, "error": "请先登录"}
        if not kw:
            return {"ok": False, "error": "请输入关键词"}
        try:
            page = max(1, int(page or 1))
            time = str(time or "a")
            if time not in ("a", "t", "w", "m"):
                time = "a"
            category = str(category or "0")
            if not re.match(r"^[A-Za-z0-9_]+$", category):
                category = "0"
            order = str(order or "mr")
            if order not in ("mr", "mv", "tf", "mp", "new", "old", "md", "tr"):
                order = "mr"
            cli = net.shared_sync_client(self.option)
            pg = cli.search_site(kw, page=page, order_by=order, time=time, category=category)
            fav_ids = {str(it.get("album_id") or it.get("aid")) for it in self.fav_items}
            items = []
            for aid, meta in pg.content:
                it = core.search_meta_to_album(aid, meta)
                it["is_fav"] = it["album_id"] in fav_ids or bool(it.get("is_fav"))
                items.append(it)
            self.search_items = self._annotate(items)
            return {"ok": True, "kw": kw, "page": page, "items": self.search_items,
                    "total": pg.total, "pages": max(1, int(pg.page_count or 1)),
                    "time": time, "category": category, "order": order}
        except Exception as e:
            return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}

    def set_favorite(self, aid):
        aid = str(aid or "")
        if not self.option or not aid:
            return {"ok": False, "error": "未登录"}
        try:
            cli = net.shared_sync_client(self.option)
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
                    # 新收藏按「收藏时间↓」应排在最前；带上 fav_ts 供 merge_favorites 在
                    # 服务端列表缓存滞后时把它留在头部
                    self.fav_raw.insert(0, {"album_id": aid, "title": src.get("title", ""),
                                            "author": src.get("author", ""),
                                            "category": src.get("category", ""),
                                            "is_fav": True, "fav_ts": time.time()})
            else:
                self.fav_raw = [it for it in self.fav_raw
                                if str(it.get("album_id") or it.get("aid")) != aid]
            core.save_fav_cache(self.user, self.fav_raw, len(self.fav_raw))
            for it in self.fav_items:
                if it.get("aid") == aid:
                    it["is_fav"] = is_fav
            for lst in (self.fav_items, self.search_items, self.discover_items,
                        self.watch_items, self.rank_items):
                for it in lst:
                    if str(it.get("aid") or it.get("album_id")) == aid:
                        it["is_fav"] = is_fav
            return {"ok": True, "aid": aid, "is_fav": is_fav,
                    "favorites": self._annotate(self.fav_raw)}
        except Exception as e:
            return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}

    # ------------------------------------------------------------ 发现 / 观看记录 / 排行榜 / 留言 / 打卡
    def _mark_fav(self, items):
        fav = self._fav_ids()
        for it in items:
            if it.get("is_fav") is None:
                it["is_fav"] = str(it.get("aid")) in fav
            elif str(it.get("aid")) in fav:
                it["is_fav"] = True
            else:
                it["is_fav"] = bool(it.get("is_fav"))
        return items

    def discover(self, page=1, time="a", category="0", order="mv"):
        if not self.option:
            return {"ok": False, "error": "请先登录"}
        try:
            page = max(1, int(page or 1))
            time = str(time or "a")
            if time not in ("a", "t", "w", "m"):
                time = "a"
            category = str(category or "0")
            if not re.match(r"^[A-Za-z0-9_]+$", category):
                category = "0"
            order = str(order or "mv")
            if order not in ("mr", "mv", "tf", "mp", "new", "old", "md", "tr"):
                order = "mv"
            cli = net.shared_sync_client(self.option)
            pg = cli.categories_filter(page, time, category, order)
            items = [core.search_meta_to_album(aid, meta) for aid, meta in pg.content]
            self.discover_items = self._annotate(self._mark_fav(items))
            return {"ok": True, "page": page, "items": self.discover_items,
                    "total": pg.total, "pages": max(1, int(pg.page_count or 1)),
                    "time": time, "category": category, "order": order}
        except Exception as e:
            return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}

    def watch_list(self, page=1):
        if not self.option:
            return {"ok": False, "error": "请先登录"}
        try:
            page = max(1, int(page or 1))
            cli = net.shared_sync_client(self.option)
            pg = cli.watch_list(page)
            items = [core.search_meta_to_album(aid, meta) for aid, meta in pg.content]
            self.watch_items = self._annotate(self._mark_fav(items))
            return {"ok": True, "page": page, "items": self.watch_items,
                    "total": pg.total, "pages": max(1, int(pg.page_count or 1))}
        except Exception as e:
            return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}

    def rankings(self, kind="week", page=1, category="0"):
        if not self.option:
            return {"ok": False, "error": "请先登录"}
        try:
            page = max(1, int(page or 1))
            kind = str(kind or "week")
            if kind not in ("day", "week", "month"):
                kind = "week"
            category = str(category or "0")
            if not re.match(r"^[A-Za-z0-9_]+$", category):
                category = "0"
            cli = net.shared_sync_client(self.option)
            fn = {"day": cli.day_ranking, "week": cli.week_ranking,
                  "month": cli.month_ranking}[kind]
            pg = fn(page, category)
            items = [core.search_meta_to_album(aid, meta) for aid, meta in pg.content]
            self.rank_items = self._annotate(self._mark_fav(items))
            return {"ok": True, "kind": kind, "page": page, "category": category,
                    "items": self.rank_items, "total": pg.total,
                    "pages": max(1, int(pg.page_count or 1))}
        except Exception as e:
            return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}

    def messages(self, page=1):
        if not self.option:
            return {"ok": False, "error": "请先登录"}
        try:
            page = max(1, int(page or 1))
            cli = net.shared_sync_client(self.option)
            resp = cli.req_api("/forum", params={"mode": "manhua", "page": page})
            rd = getattr(resp, "res_data", None)
            if not isinstance(rd, dict):
                rd = {}
            lst = rd.get("list") or []
            items = []
            for it in lst:
                if not isinstance(it, dict):
                    continue
                content = re.sub(r"<[^>]+>", " ", str(it.get("content") or ""))
                content = _html.unescape(content)
                content = re.sub(r"\s+", " ", content).strip()
                items.append({
                    "cid": str(it.get("CID") or ""),
                    "aid": str(it.get("AID") or ""),
                    "user": str(it.get("username") or it.get("nickname") or ""),
                    "time": str(it.get("addtime") or ""),
                    "likes": it.get("likes") or 0,
                    "album": str(it.get("name") or ""),
                    "content": content[:400],
                })
            try:
                total = int(rd.get("total") or len(items))
            except Exception:
                total = len(items)
            self.msg_items = items
            return {"ok": True, "page": page, "items": items, "total": total,
                    "pages": max(1, (total + 9) // 10)}
        except Exception as e:
            return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}

    def checkin(self, auto=False):
        if not (self.option and self.client):
            return {"ok": False, "error": "请先登录"}
        if self._checkin_busy:
            return {"ok": False, "error": "正在打卡，请稍候"}
        self._checkin_busy = True
        try:
            cli = net.shared_sync_client(self.option)
            r = cli.daily_checkin()
            code = int(getattr(r, "code", 0) or 0)
            msg = str(getattr(r, "msg", "") or "").strip()
            already = (code == 1)
            self._checkin_done = True
            self._refresh_user_info()
            text = ("今日已打卡" if already else "打卡成功") + ((" · " + msg) if msg else "")
            return {"ok": True, "already": already, "rewards": msg, "msg": text,
                    "auto": bool(auto), "user_info": self.user_info}
        except Exception as e:
            return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}
        finally:
            self._checkin_busy = False

    def _auto_checkin(self):
        try:
            r = self.checkin(auto=True)
            r["auto"] = True
            self._emit("checkin", r)
        except Exception:
            pass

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
                cli = net.shared_sync_client(self.option)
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
                        cli = net.shared_sync_client(self.option)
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
                "liked": aid in self._liked_set(),
                "is_fav": bool((base or {}).get("is_fav")) or any(
                    str(it.get("album_id") or it.get("aid")) == aid for it in self.fav_raw),
                "downloaded": self._is_done(aid),
                "dir": rec.get("dir", "")}
        try:
            if self.option:
                detail = self._detail_cache.get(aid)
                if detail is None:
                    cli = net.shared_sync_client(self.option)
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
                merged["liked"] = bool(getattr(detail, "liked", False)) or info["liked"]
                info = merged
        except Exception as e:
            info["error"] = "%s: %s" % (type(e).__name__, e)
        info["cover"] = None
        return {"ok": True, "detail": info, "progress": self._progress_of(aid)}

    # ------------------------------------------------------------ 观看进度 / 点赞 / 评论
    def _progress_path(self):
        return os.path.join(core.app_dir(), "reader_progress.json")

    def _progress_all(self):
        try:
            with open(self._progress_path(), "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
        return {}

    def _progress_of(self, aid):
        bucket = self._progress_all().get(self.user or "") or {}
        rec = bucket.get(str(aid or ""))
        return rec if isinstance(rec, dict) else None

    def progress_get(self, aid):
        return {"ok": True, "progress": self._progress_of(aid)}

    def progress_save(self, aid, ch=0, page=0, total=0, title=""):
        aid = str(aid or "")
        if not aid:
            return {"ok": False, "error": "缺少相册ID"}
        try:
            ch = max(0, int(ch or 0))
            page = max(0, int(page or 0))
            total = max(0, int(total or 0))
        except Exception:
            return {"ok": False, "error": "参数错误"}
        data = self._progress_all()
        user = self.user or ""
        bucket = data.get(user)
        if not isinstance(bucket, dict):
            bucket = {}
            data[user] = bucket
        old = bucket.get(aid) if isinstance(bucket.get(aid), dict) else {}
        rec = {"aid": aid, "title": title or old.get("title") or "",
               "ch": ch, "page": page, "total": total or int(old.get("total") or 0),
               "ts": time.time()}
        bucket[aid] = rec
        if len(bucket) > 300:
            for k in sorted(bucket, key=lambda k: float((bucket[k] or {}).get("ts") or 0))[:len(bucket) - 300]:
                bucket.pop(k, None)
        try:
            os.makedirs(core.app_dir(), exist_ok=True)
            tmp = self._progress_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self._progress_path())
        except Exception:
            pass
        return {"ok": True, "progress": rec}

    def progress_list(self):
        bucket = self._progress_all().get(self.user or "") or {}
        rows = [dict(v) for v in bucket.values() if isinstance(v, dict)]
        rows.sort(key=lambda r: float(r.get("ts") or 0), reverse=True)
        return {"ok": True, "items": rows}

    def _likes_path(self):
        return os.path.join(core.app_dir(), "liked_albums.json")

    def _likes_all(self):
        try:
            with open(self._likes_path(), "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
        return {}

    def _liked_set(self):
        user = self.user or ""
        arr = self._likes_all().get(user) or []
        return set(str(x) for x in arr) if isinstance(arr, list) else set()

    def like(self, aid):
        aid = str(aid or "")
        if not aid:
            return {"ok": False, "error": "缺少相册ID"}
        if not self.option:
            return {"ok": False, "error": "未登录"}
        try:
            cli = net.shared_sync_client(self.option)
            resp = cli.like_album(aid)
            rd = getattr(resp, "res_data", None)
            msg = str(rd.get("msg") or "") if isinstance(rd, dict) else ""
            status = str(rd.get("status") or "") if isinstance(rd, dict) else ""
            code = str(rd.get("code") or "") if isinstance(rd, dict) else ""
            ok = ("成功" in msg) or status == "success" or code == "200"
            if not ok:
                return {"ok": False, "error": msg or "点赞失败"}
        except Exception as e:
            return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}
        data = self._likes_all()
        user = self.user or ""
        arr = data.get(user)
        if not isinstance(arr, list):
            arr = []
            data[user] = arr
        if aid not in arr:
            arr.append(aid)
        try:
            os.makedirs(core.app_dir(), exist_ok=True)
            tmp = self._likes_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self._likes_path())
        except Exception:
            pass
        return {"ok": True, "liked": True, "msg": msg or "点赞成功"}

    def comments(self, aid, page=1):
        aid = str(aid or "")
        if not aid:
            return {"ok": False, "error": "缺少相册ID"}
        if not self.option:
            return {"ok": False, "error": "未登录"}
        try:
            page = max(1, int(page or 1))
            cli = net.shared_sync_client(self.option)
            resp = cli.req_api("/forum", params={"mode": "manhua", "aid": aid, "page": page, "lang": "chs"})
            md = getattr(resp, "model_data", None)
            if not isinstance(md, dict):
                md = getattr(resp, "res_data", None)
            if not isinstance(md, dict):
                return {"ok": False, "error": "评论数据格式异常"}
            raw = md.get("list") or []
            total = int(md.get("total") or 0)

            def strip_html(s):
                s = str(s or "")
                s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
                s = re.sub(r"</p>", "\n", s, flags=re.I)
                s = re.sub(r"<[^>]+>", "", s)
                s = _html.unescape(s)
                s = re.sub(r"[ \t\r\f\v]+", " ", s)
                s = re.sub(r"\n{3,}", "\n\n", s)
                return s.strip()

            def conv(it):
                exp = it.get("expinfo") if isinstance(it.get("expinfo"), dict) else {}
                return {
                    "cid": str(it.get("CID") or ""),
                    "uid": str(it.get("UID") or ""),
                    "user": str(it.get("nickname") or it.get("username") or ""),
                    "username": str(it.get("username") or ""),
                    "level": str(exp.get("level_name") or ""),
                    "level_num": int(exp.get("level") or 0),
                    "likes": str(it.get("likes") or "0"),
                    "time": str(it.get("addtime") or ""),
                    "content": strip_html(it.get("content")),
                    "replies": [conv(x) for x in (it.get("replys") or []) if isinstance(x, dict)][:5],
                }

            items = [conv(it) for it in raw if isinstance(it, dict)]
            size = len(raw) or 10
            pages = max(1, (total + size - 1) // size) if total else max(1, page)
            return {"ok": True, "items": items, "total": total, "page": page, "pages": pages}
        except Exception as e:
            return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}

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

    def delete_local(self, aid):
        """删除某部漫画在本机的下载目录（只允许下载目录内的子目录），同时移除下载记录。"""
        aid = str(aid or "")
        if not aid:
            return {"ok": False, "error": "缺少相册ID"}
        out = os.path.abspath(self._out_dir())
        d = os.path.abspath(self._album_dir(aid))
        try:
            if os.path.commonpath([out, d]) != out or d == out:
                return {"ok": False, "error": "目录不在下载目录内，已拒绝删除"}
        except Exception:
            return {"ok": False, "error": "路径无效"}
        if not os.path.isdir(d):
            return {"ok": False, "error": "没有找到本地漫画目录"}
        images = core.count_images(d)
        try:
            shutil.rmtree(d)
        except Exception as e:
            return {"ok": False, "error": "删除失败：%s" % e}
        try:
            core.remove_records([aid])
        except Exception:
            pass
        self.records = core.load_records()
        return {"ok": True, "removed": d, "images": images, "items": self._records_list()}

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
            domains = None
            try:
                net.ensure_configured()
                domains = net.fast_api_domains() or None
            except Exception:
                domains = None
            self._watch_client = self.option.new_jm_async_client(
                max_clients=24, domain_list=domains)
            try:
                net.apply_cached_route()
            except Exception:
                pass
            asyncio.run_coroutine_threadsafe(
                net.prepare_async_client(self._watch_client, max_clients=24),
                self._wloop).result(30)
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
                        "progress": self._progress_of(aid),
                        "chapters": [{"name": c["name"], "pages": len(c["_paths"])} for c in local]}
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
                    "progress": self._progress_of(aid),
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
                # 已有新鲜测速结果就直接用，不再现场阻塞探测
                try:
                    fast = net.fast_image_domains() if net.route_fresh(1800) else []
                    if fast:
                        fail = self._watch_client._image_domain_fail_count
                        cached = (net.last_route() or {}).get("image") or []
                        for item in cached:
                            fail[item.get("domain")] = 0 if item.get("ok") else 1000
                        cur = list(JmModuleConfig.DOMAIN_IMAGE_LIST or [])
                        JmModuleConfig.DOMAIN_IMAGE_LIST = fast + [d for d in cur if d not in fast]
                        return
                except Exception:
                    pass
                info = JmcomicText.parse_jm_media_url(img_url, prefer_original=False)
                if not info:
                    return
                path, candidates = info
                headers = {**JmModuleConfig.APP_HEADERS_TEMPLATE, **JmModuleConfig.APP_HEADERS_IMAGE}

                async def probe(dom):
                    try:
                        r = await self._watch_client._session.get(
                            "https://%s%s" % (dom, path), headers=headers, timeout=1.8)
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
        photo = self._photo_cache.get(pid)
        if photo is None:
            photo = await wc.get_photo_detail(pid, fetch_album=False)
            self._photo_cache[pid] = photo
            if len(self._photo_cache) > 40:
                for k in list(self._photo_cache.keys())[:10]:
                    self._photo_cache.pop(k, None)
        pages = [photo[i] for i in range(len(photo))]
        total = len(pages)
        start = max(0, int(start))
        end = min(total, start + max(1, int(count)))
        sem = asyncio.Semaphore(12)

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
            img.convert("RGB").save(buf, "JPEG", quality=85)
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
            count = max(1, min(16, int(count or 6)))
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


def _selftest_download():
    """无界面自检：登录 + 下载指定相册到 selftest_out，结果写 selftest_dl.log。"""
    log = os.path.join(os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__)), "selftest_dl.log")

    def w(msg):
        try:
            with io.open(log, "a", encoding="utf-8") as f:
                f.write("%s %s\n" % (time.strftime("%H:%M:%S"), msg))
        except Exception:
            pass

    try:
        b = Bridge()
        user = os.environ.get("JM_USER") or str(b.cfg.get("last_user") or "")
        acc = b.pick_account(user) if user else {}
        pwd = os.environ.get("JM_PWD") or (acc or {}).get("password") or ""
        out = os.environ.get("JM_SELFTEST_OUT") or os.path.join(os.path.dirname(log), "selftest_out")
        aid = os.environ.get("JM_SELFTEST_AID") or "132315"
        q = queue.Queue()
        stop = threading.Event()
        core.run_download_batch(user, pwd, out,
                                [aid],
                                {"image_threads": 48, "photo_threads": 4, "album_workers": 2,
                                 "suffix": ".png", "skip_exist": False}, q, stop)
        done = None
        while True:
            try:
                kind, payload = q.get_nowait()
            except queue.Empty:
                break
            if kind == "dl_done":
                done = payload
            elif kind == "log" and ("异常" in str(payload)):
                w("LOG " + str(payload)[:1500])
        w("DONE %r user=%s aid=%s" % (done, user, aid))
    except Exception:
        w("ERR " + traceback.format_exc())


def main():
    if "--selftest-download" in sys.argv:
        _selftest_download()
        return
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
        TITLE, url=os.path.join(ui_dir(), "index.html") + "?v=" + APP_VERSION,
        width=1180, height=760, min_size=(980, 640), frameless=True,
        easy_drag=False,
        background_color="#f6f6f7", js_api=bridge, text_select=False)
    bridge.window = window
    try:
        window.events.closing += bridge._on_closing
    except Exception:
        pass

    def on_shown():
        time.sleep(0.4)
        bridge._apply_round()

    try:
        window.events.shown += on_shown
        window.events.resized += lambda *_: bridge._apply_round()
    except Exception:
        pass
    webview.start(gui="edgechromium", debug=False, private_mode=True)


if __name__ == "__main__":
    main()
