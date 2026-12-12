# -*- coding: utf-8 -*-
"""把 jm_gui.py 打包成单文件 exe（PyInstaller）。"""
import os
import shutil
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
        "--collect-all", "jmcomic",
        "--collect-all", "curl_cffi",
        "--collect-submodules", "PIL",
        "--hidden-import", "jmcomic",
        "--exclude-module", "matplotlib",
        "--exclude-module", "numpy",
        "--exclude-module", "scipy",
        "--exclude-module", "pandas",
        "--exclude-module", "PyQt5",
        "--exclude-module", "PySide2",
        "jm_gui.py",
    ]
    print(" ".join(args))
    r = subprocess.run(args)
    exe = os.path.join(HERE, "dist", NAME + ".exe")
    print("exit:", r.returncode)
    print("exists:", os.path.exists(exe), os.path.getsize(exe) if os.path.exists(exe) else 0)
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
