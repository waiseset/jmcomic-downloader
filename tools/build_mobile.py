# -*- coding: utf-8 -*-
"""构建安卓手机版 APK（不依赖 Gradle / Android Studio）。

用法:
    python tools/build_mobile.py            # 生成 dist_mobile/JMComic_v<APP_VERSION>.apk
可选环境变量:
    JM_MOBILE_JDK    JDK 目录（默认 C:\\tmp\\tools\\jdk21\\jdk-21.0.13.1+2）
    JM_MOBILE_BT     build-tools 目录（默认 C:\\tmp\\tools\\build-tools\\android-14）
    JM_MOBILE_JAR    android.jar（默认 C:\\tmp\\android-sdk\\platforms\\android-34\\android.jar）
"""
import os
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JDK = os.environ.get("JM_MOBILE_JDK", r"C:\tmp\tools\jdk21\jdk-21.0.13.1+2")
BT = os.environ.get("JM_MOBILE_BT", r"C:\tmp\tools\build-tools\android-14")
ANDROID_JAR = os.environ.get("JM_MOBILE_JAR", r"C:\tmp\android-sdk\platforms\android-34\android.jar")
JAVA = os.path.join(JDK, "bin", "java.exe")
JAVAC = os.path.join(JDK, "bin", "javac.exe")
KEYTOOL = os.path.join(JDK, "bin", "keytool.exe")
AAPT2 = os.path.join(BT, "aapt2.exe")
ZIPALIGN = os.path.join(BT, "zipalign.exe")
APKSIGNER = os.path.join(BT, "apksigner.bat")
D8_JAR = os.path.join(BT, "lib", "d8.jar")
_R8_NEW = os.environ.get("JM_MOBILE_R8", os.path.join(r"C:\tmp\tools\r8", "r8-8.5.35.jar"))
if os.path.isfile(_R8_NEW):
    D8_JAR = _R8_NEW
ANDROID_DIR = os.path.join(ROOT, "mobile", "android")
BUILD = os.path.join(ROOT, "mobile", "build")
OUT_DIR = os.path.join(ROOT, "dist_mobile")
APP_VERSION = "2.4.0"


def run(cmd, env=None, cwd=None, check=True):
    print("[cmd]", " ".join('"%s"' % c if " " in c else c for c in cmd), flush=True)
    r = subprocess.run(cmd, env=env, cwd=cwd)
    if check and r.returncode != 0:
        raise SystemExit("command failed: %s" % cmd[0])
    return r.returncode


def main():
    for p in (JAVA, JAVAC, AAPT2, ZIPALIGN, APKSIGNER, D8_JAR, ANDROID_JAR):
        if not os.path.isfile(p):
            raise SystemExit("缺少工具: " + p)
    if os.path.isdir(BUILD):
        shutil.rmtree(BUILD)
    os.makedirs(BUILD)
    os.makedirs(OUT_DIR, exist_ok=True)

    # ---------- 1) 资源 + assets ----------
    res_dir = os.path.join(BUILD, "res")
    shutil.copytree(os.path.join(ANDROID_DIR, "res"), res_dir)
    from PIL import Image
    ico = os.path.join(ROOT, "app.ico")
    im = Image.open(ico)
    try:
        im.size  # noqa
        big = im.convert("RGBA")
    except Exception:
        big = None
    # PIL 打开 ico 默认取最大尺寸；若拿到小图则按最大帧重新载入
    if big is None or big.size[0] < 256:
        with open(ico, "rb") as fh:
            im = Image.open(fh)
        sizes = getattr(im, "ico", None)
        try:
            im2 = Image.open(ico)
            im2.size = (256, 256)
            big = im2.convert("RGBA")
        except Exception:
            pass
    dens = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}
    for name, px in dens.items():
        d = os.path.join(res_dir, "mipmap-" + name)
        os.makedirs(d, exist_ok=True)
        big.resize((px, px), Image.LANCZOS).save(os.path.join(d, "ic_launcher.png"))

    assets_ui = os.path.join(BUILD, "assets", "ui")
    os.makedirs(assets_ui)
    for f in ("style.css", "app.js"):
        shutil.copy2(os.path.join(ROOT, "ui", f), os.path.join(assets_ui, f))
    for f in ("mobile-net.js", "mobile-api.js", "mobile-ui.js", "mobile.css"):
        shutil.copy2(os.path.join(ROOT, "mobile", f), os.path.join(assets_ui, f))
    html = open(os.path.join(ROOT, "ui", "index.html"), encoding="utf-8").read()
    html = html.replace('<link rel="stylesheet" href="style.css">',
                        '<link rel="stylesheet" href="style.css">\n<link rel="stylesheet" href="mobile.css">')
    html = html.replace('<script src="app.js"></script>',
                        '<script src="mobile-net.js"></script>\n<script src="mobile-api.js"></script>\n<script src="mobile-ui.js"></script>\n<script src="app.js"></script>')
    open(os.path.join(assets_ui, "index.html"), "w", encoding="utf-8", newline="\n").write(html)

    # ---------- 2) aapt2 ----------
    res_zip = os.path.join(BUILD, "res.zip")
    run([AAPT2, "compile", "--dir", res_dir, "-o", res_zip])
    gen_dir = os.path.join(BUILD, "gen")
    os.makedirs(gen_dir)
    base_apk = os.path.join(BUILD, "base.apk")
    run([AAPT2, "link", "-o", base_apk, "-I", ANDROID_JAR,
         "--manifest", os.path.join(ANDROID_DIR, "AndroidManifest.xml"),
         "-R", res_zip, "-A", os.path.join(BUILD, "assets"),
         "--java", gen_dir,
         "--min-sdk-version", "26", "--target-sdk-version", "34",
         "--version-code", "6", "--version-name", APP_VERSION,
         "--auto-add-overlay"])

    # ---------- 3) javac ----------
    srcs = [os.path.join(gen_dir, "com", "jmcomic", "mobile", "R.java")]
    src_root = os.path.join(ANDROID_DIR, "src")
    for dp, _dn, fns in os.walk(src_root):
        for fn in fns:
            if fn.endswith(".java"):
                srcs.append(os.path.join(dp, fn))
    classes = os.path.join(BUILD, "classes")
    os.makedirs(classes)
    src_list = os.path.join(BUILD, "srcs.txt")
    with open(src_list, "w", encoding="utf-8") as fh:
        fh.write("\n".join(s.replace("\\", "/") for s in srcs))
    # 注：build-tools 34 自带的 D8 8.2 在 JDK 21 产出的 class 上会 NPE，优先用 R8 8.5.35 的 D8（JM_MOBILE_R8）
    run([JAVAC, "-encoding", "UTF-8", "-source", "8", "-target", "8",
         "-bootclasspath", ANDROID_JAR, "-Xlint:-options",
         "-d", classes, "@" + src_list])

    # ---------- 4) d8 ----------
    dex_dir = os.path.join(BUILD, "dex")
    os.makedirs(dex_dir)
    cls = []
    for dp, _dn, fns in os.walk(classes):
        for fn in fns:
            if fn.endswith(".class"):
                cls.append(os.path.join(dp, fn))
    run([JAVA, "-cp", D8_JAR, "com.android.tools.r8.D8", "--release",
         "--lib", ANDROID_JAR, "--min-api", "26", "--output", dex_dir] + cls)
    dex_file = os.path.join(dex_dir, "classes.dex")
    if not os.path.isfile(dex_file):
        raise SystemExit("d8 未产出 classes.dex")

    # ---------- 5) 打包 ----------
    with zipfile.ZipFile(base_apk, "a", zipfile.ZIP_DEFLATED) as zf:
        zf.write(dex_file, "classes.dex")
    unaligned = os.path.join(BUILD, "unaligned.apk")
    shutil.copy2(base_apk, unaligned)
    aligned = os.path.join(BUILD, "aligned.apk")
    run([ZIPALIGN, "-f", "-p", "4", unaligned, aligned])

    # ---------- 6) 签名 ----------
    ks = os.path.join(ANDROID_DIR, "jmmobile.keystore")
    if not os.path.isfile(ks):
        run([KEYTOOL, "-genkeypair", "-v", "-keystore", ks, "-storepass", "jmcomic2027",
             "-keypass", "jmcomic2027", "-alias", "jmcomic", "-keyalg", "RSA",
             "-keysize", "2048", "-validity", "10000",
             "-dname", "CN=JMComic Mobile, OU=JMComic, O=JMComic, L=Local, C=CN"])
    out_apk = os.path.join(OUT_DIR, "JMComic_v%s.apk" % APP_VERSION)
    env = dict(os.environ)
    env["JAVA_HOME"] = JDK
    env["PATH"] = os.path.join(JDK, "bin") + os.pathsep + env.get("PATH", "")
    run([APKSIGNER, "sign", "--ks", ks, "--ks-key-alias", "jmcomic",
         "--ks-pass", "pass:jmcomic2027", "--key-pass", "pass:jmcomic2027",
         "--min-sdk-version", "26", "--out", out_apk, aligned], env=env)
    r = subprocess.run([APKSIGNER, "verify", "--print-certs", out_apk], env=env, capture_output=True, text=True)
    print(r.stdout.strip())
    print("APK_OK", out_apk, os.path.getsize(out_apk), flush=True)


if __name__ == "__main__":
    main()
