# -*- coding: utf-8 -*-
"""把 jm_web.py（WebView2 界面）打包成单文件 exe（PyInstaller）。"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = "JMComicDownloader"


def main():
    os.chdir(HERE)
    args = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean",
        "--onefile", "--windowed",
        "--name", NAME,
        "--icon", "app.ico",
        "--add-data", "ui;ui",
        "--collect-all", "webview",
        "--collect-all", "pythonnet",
        "--collect-all", "clr_loader",
        "--collect-all", "jmcomic",
        "--collect-all", "curl_cffi",
        "--collect-submodules", "PIL",
        "--hidden-import", "webview",
        "--hidden-import", "webview.platforms.winforms",
        "--hidden-import", "webview.platforms.edgechromium",
        "--exclude-module", "matplotlib",
        "--exclude-module", "numpy",
        "--exclude-module", "scipy",
        "--exclude-module", "pandas",
        "--exclude-module", "PyQt5",
        "--exclude-module", "PySide2",
        "jm_web.py",
    ]
    print(" ".join(args))
    r = subprocess.run(args)
    exe = os.path.join(HERE, "dist", NAME + ".exe")
    print("exit:", r.returncode)
    print("exists:", os.path.exists(exe), os.path.getsize(exe) if os.path.exists(exe) else 0)
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
