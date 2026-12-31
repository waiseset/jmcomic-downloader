# -*- coding: utf-8 -*-
"""检测窗口是否响应：找标题窗 + SendMessageTimeout(WM_NULL)。"""
import ctypes
import sys
from ctypes import wintypes

user32 = ctypes.windll.user32
WM_NULL = 0
SMTO_ABORTIFHUNG = 0x2


def find_by_title(substr):
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, buf, 256)
        if substr in buf.value and user32.IsWindowVisible(hwnd):
            found.append((hwnd, buf.value))
        return True

    user32.EnumWindows(cb, 0)
    return found


def ping(hwnd):
    res = ctypes.c_size_t(0)
    ok = user32.SendMessageTimeoutW(hwnd, WM_NULL, 0, 0, SMTO_ABORTIFHUNG, 2000,
                                    ctypes.byref(res))
    return ok


if __name__ == "__main__":
    sub = sys.argv[1] if len(sys.argv) > 1 else "JMComic"
    for h, t in find_by_title(sub):
        print(f"hwnd={h} responding={bool(ping(h))} title={t}")
