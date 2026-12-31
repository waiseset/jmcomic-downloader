"""按窗口标题截图（PrintWindow，支持被遮挡/非前台窗口）。用法: python tools/shot.py out.png [标题片段]"""
import ctypes
import sys
from ctypes import wintypes

from PIL import Image

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
user32.SetProcessDPIAware()

hwnd = 0
needle = sys.argv[2] if len(sys.argv) > 2 else "JMComic"
proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
found = []


PID = int(sys.argv[3]) if len(sys.argv) > 3 else 0


def cb(h, l):
    if PID:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        if pid.value != PID:
            return True
    if user32.IsWindowVisible(h):
        n = user32.GetWindowTextLengthW(h)
        if n:
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(h, buf, n + 1)
            if needle in buf.value:
                found.append((h, buf.value))
    return True


user32.EnumWindows(proc(cb), 0)
if not found:
    print("NO_WINDOW", needle)
    sys.exit(2)
def _area(h):
    rr = wintypes.RECT()
    user32.GetWindowRect(h, ctypes.byref(rr))
    return max(0, rr.right - rr.left) * max(0, rr.bottom - rr.top)


exact = [(h, t) for h, t in found if t.strip() == needle]
pool = exact or found
hwnd, title = max(pool, key=lambda x: _area(x[0]))
if len(found) > 1:
    print("candidates:", [t for _, t in found])
r = wintypes.RECT()
user32.GetWindowRect(hwnd, ctypes.byref(r))
w, h = r.right - r.left, r.bottom - r.top
if w <= 0 or h <= 0:
    print("BAD_RECT", w, h)
    sys.exit(3)


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


hdc = user32.GetWindowDC(hwnd)
mdc = gdi32.CreateCompatibleDC(hdc)
bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
gdi32.SelectObject(mdc, bmp)
# PW_RENDERFULLCONTENT = 2
ok = user32.PrintWindow(hwnd, mdc, 2)
if not ok:
    ok = user32.PrintWindow(hwnd, mdc, 0)
bi = BITMAPINFO()
bi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
bi.bmiHeader.biWidth = w
bi.bmiHeader.biHeight = -h
bi.bmiHeader.biPlanes = 1
bi.bmiHeader.biBitCount = 32
bi.bmiHeader.biCompression = 0
buf = ctypes.create_string_buffer(w * h * 4)
gdi32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
img = Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB")
img.save(sys.argv[1])
print("SAVED", sys.argv[1], w, h, "PrintWindow=", bool(ok), "title=", title)
gdi32.DeleteObject(bmp)
gdi32.DeleteDC(mdc)
user32.ReleaseDC(hwnd, hdc)
