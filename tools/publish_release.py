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


NOTES = {
    "2.4.0": (
        "## JMComic 手机版（Android）v2.4.0\n\n"
        "**观看页重做：沉浸式阅读体验**\n\n"
        "- **去掉顶栏**：观看页不再显示标题栏，左上角只保留一个圆形返回按钮（与翻页按钮同样的圆形半透明样式）。\n"
        "- **点屏幕中间显示 / 隐藏全部控件**：在漫画区域中间单击，左上角返回、左右翻页按钮、左下角进度和底部「阅读设置」按钮一起出现；再点一下全部隐藏，只剩纯漫画内容（隐藏时按钮不可见也不可点）。屏幕左右约 1/4 仍为上一页 / 下一页翻页区。\n"
        "- **观看进度在左下角**：固定悬浮的进度胶囊 `第 X / Y 页`（多话同时显示 `第 X 话`），不参与排版。\n"
        "- **阅读设置**（底部居中「阅读设置」按钮打开底部抽屉，颜色跟随浅色 / 深色主题）：\n"
        "  - **自动翻页**：开关 + 翻页速度 2–20 秒/页（默认 6 秒/页）。手动滑动或点翻页按钮会重新计时，到最后一页自动停止并提示。\n"
        "  - **阅读滤镜**：开关；仅在阅读界面生效，约 38% 黑色遮罩压暗漫画内容（按钮与进度不压暗），降低夜间阅读亮度。\n"
        "  - **两侧留白**：开关 + 每侧留白比例 0–40%（默认 30%）；留白填充色随主题（浅色浅灰 / 深色近黑），竖屏单页阅读效果。\n"
        "  - 面板内还可给当前漫画点赞（显示点赞数）、多话作品可切换章节。\n"
        "  - 设置持久化到 `config.json`：`reader_auto`、`reader_speed`、`reader_filter`、`reader_margin_on`、`reader_margin`，旧配置自动补默认值。\n"
        "- **修复滑到最底部画面抖动**：手机端不再显示会改变滚动高度的「已读完」结束条，进度与阅读设置改为不参与布局的悬浮胶囊，滑动到底部滚动高度不再跳变。\n\n"
        "**验证**：手机页面混合预览（390×844 视口、真实登录与 43 页漫画）21 项检查全部通过：控件初始可见 / 点击屏幕中间隐藏并恢复、圆形返回 44×44、进度左下角、阅读设置面板、滚动到底部前后滚动高度一致（805 → 805）、打开面板时自动翻页暂停、关闭后按 2 秒/页自动推进、阅读滤镜遮罩 0.38、两侧留白 30%（页面宽 150px / 视口 374px，左右各留 112px）、浅色主题填充 rgb(241,242,244)、设置记忆、返回键先关面板再关阅读；桌面版回归 13 项全部通过（桌面顶栏、翻页按钮、点击中部不触发手机控件、滚动与键盘翻页正常）；`mobile-api.js` 持久化 Node 壳 7 项检查全部通过。APK 已重新编译（versionName=2.4.0 / versionCode=6，148,728 字节），aapt2 校验通过且内置页面资源已同步。**尚未在实体手机上实测**。\n\n"
        "桌面版保持 v1.7.2 不变（共享界面资源已做隔离，桌面回归通过）。\n"
    ),
    "2.3.0": (
        "## JMComic 手机版（Android）v2.3.0\n\n"
        "- **「打开目录」支持更多打开方式**：应用私有目录（Android/data/...）多数文件管理器看不到，点「打开目录」后先把这部漫画（含 `第1话`、`第2话` 等子目录）复制到公共 `手机存储/Download/JMComic/<目录名>`；安卓 10+ 走 MediaStore 无需权限，安卓 8–9 首次申请存储权限，已存在且大小相同的文件会跳过。\n"
        "- 复制完成后弹出「打开方式 · <目录名>」，可选 4 种：\n"
        "  1. **系统文件管理器**（文档界面直接定位到 `Download/JMComic/<目录名>`）\n"
        "  2. **相册 / 图片查看器**（打开第 1 张图，再选一次具体看图应用）\n"
        "  3. **更多应用打开文件夹（全部应用）**（交给任意应用处理该目录）\n"
        "  4. **分享 ZIP 压缩包**（生成 `<目录名>.zip` 到 `Download/JMComic/` 并调起系统分享，可发微信 / QQ / 网盘等）\n"
        "- 复制失败、权限被拒或系统无对应文件管理器时，自动回退到旧的打开目录方式。\n\n"
        "**验证**：APK 已重新编译打包（versionName=2.3.0 / versionCode=5，140,536 字节），aapt2 校验清单与权限（WRITE_EXTERNAL_STORAGE maxSdk 28），dex 含导出 / ZIP / 分享方法，内置页面资源已同步；桌面 Chromium 手机视口 + Node 壳回归通过。**打开目录的新增原生逻辑尚未在实体手机上实测**。\n\n"
        "桌面版保持 v1.7.2 不变。\n"
    ),
    "2.2.0": (
        "## JMComic 手机版（Android）v2.2.0\n\n"
        "- **收藏按钮状态**：详情页已收藏的漫画显示黄色高亮的「已收藏」，未收藏的漫画显示普通样式「收藏」\n"
        "- **评论独立页面**：评论不再内嵌在详情下方，点「查看评论 · N」进入只有评论的页面（支持加载更多），左上角返回或系统返回键回到详情\n"
        "- **删除本地漫画**：已下载的漫画在详情页新增「删除本地」，二次确认后删除手机上的图片与下载记录，保留收藏与观看进度\n"
        "- **打开目录**：去掉「存储位置」提示，改为「打开目录」——点击后系统弹出「打开方式」选择器，由用户选择文件管理器等应用打开该漫画的下载目录\n\n"
        "**验证**：手机页面混合预览（390×844）通过：登录页隐藏搜索框、635 部收藏、详情按钮样式（已收藏黄色 rgb(238,155,78)）、打开目录、独立评论页与逐层返回；删除本地 / 打开目录 / 记录删除经 Node 单元测试 12 项全部通过。**尚未在实体手机上实测**。\n\n"
        "桌面版同步发布 v1.7.2。\n"
    ),
    "1.7.2": (
        "## JMComic 收藏下载器 v1.7.2\n\n"
        "- **收藏按钮状态**：详情页已收藏的漫画显示黄色高亮的「已收藏」；未收藏的漫画显示普通样式「收藏」\n"
        "- **独立评论页**：评论不再显示在详情下方，点「查看评论 · N」进入只有评论的页面（标题栏显示漫画名与评论总数，支持加载更多）；按 Esc 先返回详情，再按 Esc 关闭详情\n"
        "- **删除本地漫画**：已下载的漫画在详情页新增「删除本地」按钮——二次确认后删除磁盘上的图片文件与下载记录（收藏状态、观看进度不受影响，之后仍可重新下载）；取消不做任何改动\n\n"
        "**验证**：桌面端 UI 自动化检查 20 项全部通过（黄色已收藏 / 未收藏普通样式 / 独立评论页 / 删除本地二次确认与磁盘清理 / 取消保留 / 打开目录）；冻结 exe 自检通过。\n\n"
        "手机版同步发布 v2.2.0。\n"
    ),
    "2.1.0": (
        "## JMComic 手机版（Android）v2.1.0\n\n"
        "全面提速与去桌面化：\n\n"
        "- **原生图片管线**：Java 端用 `HttpURLConnection` + `BitmapFactory` 并发取图/解码/去分片乱序（透明 PNG 压白底、JPEG 编码），观看页 `<img>` 直接显示本地预览图（不再是 WebView Canvas 解码 + data URL），实测 43 页漫画首屏约 1.5 秒、滑动即时；并修复观看首图分片错位（分片数须用不含扩展名的文件名计算）\n"
        "- **下载提速**：下载同样走原生图片管线（JPEG q93），同章并发 10 路、多域名换线重试；实测 14 张约 4.3 秒落盘\n"
        "- **接口连接池**：共享 `HttpURLConnection`（keep-alive / gzip / 4 域名切换 / 401 自动重登）\n"
        "- **观看体验**：预取窗口 4 页、每批最多 16 张；观看进度实时保存，详情页「继续观看」一键续读\n"
        "- **手机端去电脑化**：不再显示 Esc / Ctrl / Shift / 双击 / 右键 / 滚轮 / 托盘等桌面提示与设置项；左上角「‹ 返回」与系统返回键逐层退出（观看 → 详情 → 记录 / 设置 → 搜索）；下载记录改为手机卡片行，单击进详情；设置精简为手机适用的项\n\n"
        "**验证**：桌面 Chromium 390×844 视口 + Node 壳服务全流程联调通过（真实登录 → 635 部收藏 → 详情 / 评论 → 观看 43 页滚动与进度写入 → 下载 14 张 4.3 秒落盘 → 记录单击进详情 → 返回键逐层返回 → 设置精简检查）。**尚未在实体手机上实测**。\n\n"
        "桌面版保持不变（最新桌面版仍为 v1.7.1）。\n"
    ),
    "2.0.0": (
        "## JMComic 手机版（Android）v2.0.0\n\n"
        "首个原生安卓版本：一个本地 WebView 壳 + 纯 JavaScript 实现的 JM 客户端，全部逻辑在手机上完成，不依赖电脑或服务器。\n\n"
        "**安装**：下载 `JMComic_v2.0.0.apk` 传到手机安装（Android 8.0+，需允许安装未知来源应用）。\n\n"
        "- **界面**：与桌面版一致（发现 / 搜索+筛选 / 收藏 / 详情 / 观看 / 下载记录 / 设置），三套主题，3 列封面宫格\n"
        "- **详情与互动**：封面、作者、页数话数、热度、标签、简介；**点赞**、**查看评论**（含子回复、分页加载更多）\n"
        "- **观看**：上下滑动连续阅读（参考 Breeze / JMComic-qt），图片并发预取；**观看进度自动保存**，详情页顶部「继续观看」条一键续读；`Esc` / 系统返回键逐层返回\n"
        "- **下载**：图片在手机内用 Canvas 解密分片并转码写入应用私有目录（单话平铺 / 多话按话分目录），共享连接池并发下载\n"
        "- **下载记录**：每行封面缩略图 + 标题 / 相册ID / 目录搜索 + 双击记录打开该漫画详情页\n"
        "- **账号**：显示 LV / 经验条 / J Coins / 可收藏数；每日打卡（可设置自动打卡）；切换账号二次确认\n\n"
        "**验证**：在桌面 Chromium（与手机 WebView 同内核）390×844 视口 + Node 壳服务中完成全流程联调：真实登录 → 635 部收藏 → 详情 / 评论 → 观看 43 页滚动与进度写入 → 真实下载 14 张（4.5 秒）→ 下载记录封面 / 搜索 / 双击进详情 → 逐层返回。**尚未在实体手机上实测**。\n\n"
        "桌面版保持不变（最新桌面版仍为 v1.7.1）。\n"
    ),
    "1.7.1": (
        "## JMComic \u6536\u85cf\u4e0b\u8f7d\u5668 v1.7.1\n\n"
        "- \u5e94\u7528\u56fe\u6807\u66f4\u65b0\uff1aJM \u5b57\u6bcd\u653e\u5927\u5230\u56fe\u6807\u9ad8\u5ea6\u7ea6 42%\uff0c\u6c34\u5e73\u5c45\u4e2d\uff0c\u4efb\u52a1\u680f / \u684c\u9762\u5c0f\u5c3a\u5bf8\u4e0b\u4e5f\u80fd\u770b\u6e05\n"
        "- \u6807\u9898\u680f\u4e0e\u767b\u5f55\u9875\u54c1\u724c\u6807\u8bb0\u540c\u6b65\u6539\u7248\n"
    ),
    "1.7.0": (
        "## JMComic \u6536\u85cf\u4e0b\u8f7d\u5668 v1.7.0\n\n"
        "**\u7f51\u7edc\u52a0\u901f\uff08\u53c2\u8003 JMComic-qt \u5206\u6d41\u4e0e\u4ee3\u7406\u601d\u8def\uff09**\n\n"
        "- \u6301\u4e45\u5316 curl \u4f1a\u8bdd\u590d\u7528\uff1a\u63a5\u53e3 / \u56fe\u5e8a / \u89c2\u770b\u5171\u7528\u8fde\u63a5\u6c60\uff0c\u4e0d\u518d\u6bcf\u6b21\u91cd\u65b0\u63e1\u624b\n"
        "- \u81ea\u52a8\u8bc6\u522b\u7cfb\u7edf\u4ee3\u7406\uff08\u5982 Clash 127.0.0.1:7897\uff09\uff0c\u4e5f\u53ef\u76f4\u8fde / \u624b\u52a8\u6307\u5b9a HTTP\u00b7SOCKS \u4ee3\u7406\n"
        "- API \u57df\u540d\u4e0e\u56fe\u5e8a\u57df\u540d\u6d4b\u901f\u5206\u6d41\uff1a\u767b\u5f55\u540e\u540e\u53f0\u81ea\u52a8\u6d4b\u901f\uff0c\u4f18\u9009\u7ebf\u8def\u7f13\u5b58 30 \u5206\u949f\uff0c\u53ef\u5728\u8bbe\u7f6e\u00b7\u7f51\u7edc\u91cc\u300c\u7acb\u5373\u6d4b\u901f\u300d\n"
        "- \u53ef\u9009 DoH \u89e3\u6790\uff08curl RESOLVE\uff0c\u907f\u514d DNS \u6c61\u67d3 / \u89e3\u6790\u8d85\u65f6\uff09\u4e0e\u53ef\u8c03\u8bf7\u6c42\u8d85\u65f6\n"
        "- \u89c2\u770b\uff1a\u56fe\u7247\u5e76\u53d1 6\u219212\u3001\u9884\u53d6\u7a97\u53e3\u52a0\u5927\u5230 6 \u9875\uff0c\u540c\u4e00\u672c\u4e66\u590d\u7528\u4e00\u6761 async \u4f1a\u8bdd\u4e0e\u56fe\u5e8a\u6392\u5e8f\n"
        "- \u4e0b\u8f7d\uff1a\u5171\u4eab async \u4f1a\u8bdd + \u4f18\u9009\u57df\u540d\uff1b\u5b9e\u6d4b 47 \u5f20\u6f2b\u753b 6.7 \u79d2\u5b8c\u6210\uff08\u542b PNG \u8f6c\u6362\uff09\n"
    ),
    "1.6.0": (
        "## JMComic \u6536\u85cf\u4e0b\u8f7d\u5668 v1.6.0\n\n"
        "- **\u89c2\u770b\u6a21\u5f0f\u5347\u7ea7**\uff1a\u4e0a\u4e0b\u6ed1\u52a8\u8fde\u7eed\u9605\u8bfb\uff0c\u6eda\u8f6e / \u65b9\u5411\u952e / PageUp\u00b7PageDown / \u7a7a\u683c\u7ffb\u9875\uff1b\n"
        "  \u6bcf\u7ae0\u7ed3\u5c3e\u63d0\u793a\u300c\u5df2\u8bfb\u5b8c\u300d\u5e76\u53ef\u4e00\u952e\u8fdb\u5165\u4e0b\u4e00\u8bdd\n"
        "- **\u89c2\u770b\u8fdb\u5ea6\u4fdd\u5b58**\uff1a\u81ea\u52a8\u8bb0\u5f55\u6bcf\u90e8\u6f2b\u753b\u7684\u8bdd\u6570\u4e0e\u9875\u7801\uff08reader_progress.json\uff09\uff0c\n"
        "  \u8be6\u60c5\u9875\u65b0\u589e\u300c\u7ee7\u7eed\u89c2\u770b\u300d\u6761\uff08\u663e\u793a\u4e0a\u6b21\u8bfb\u5230\u7b2c\u51e0\u8bdd\u7b2c\u51e0\u9875\uff09\uff0c\u518d\u6b21\u6253\u5f00\u81ea\u52a8\u5b9a\u4f4d\n"
        "- **\u70b9\u8d5e**\uff1a\u89c2\u770b\u9875\u4e0e\u8be6\u60c5\u9875\u53ef\u70b9\u8d5e\uff0c\u5df2\u8d5e\u72b6\u6001\u6309\u8d26\u53f7\u672c\u5730\u8bb0\u4f4f\uff08liked_albums.json\uff09\n"
        "- **\u8bc4\u8bba**\uff1a\u8be6\u60c5\u9875\u300c\u67e5\u770b\u8bc4\u8bba\u300d\u52a0\u8f7d\u8be5\u6f2b\u753b\u8bc4\u8bba\uff08\u542b\u5b50\u56de\u590d\uff09\uff0c\u652f\u6301\u5206\u9875\u300c\u52a0\u8f7d\u66f4\u591a\u300d\n"
        "- **\u4e0b\u8f7d\u8bb0\u5f55\u7a97\u53e3**\uff1a\u5e26\u5c01\u9762\u7f29\u7565\u56fe\u3001\u652f\u6301\u641c\u7d22\uff08\u6807\u9898/\u76f8\u518cID/\u76ee\u5f55\uff09\uff0c\n"
        "  \u53cc\u51fb\u8bb0\u5f55\u6216\u6807\u9898\u76f4\u63a5\u8df3\u8f6c\u6f2b\u753b\u8be6\u60c5\uff08\u80fd\u5728\u8bb0\u5f55\u4e0a\u9762\u6253\u5f00\uff09\n"
        "- **Esc \u8fd4\u56de**\uff1a\u89c2\u770b\u9875 Esc \u9000\u56de\u8be6\u60c5\uff1b\u8be6\u60c5 Esc \u9000\u56de\u4e0a\u4e00\u5c42\uff08\u4e0b\u8f7d\u8bb0\u5f55\u7a97\u53e3\uff09\n"
    ),
    "1.5.3": (
        "## JMComic \u6536\u85cf\u4e0b\u8f7d\u5668 v1.5.3\n\n"
        "- \u62d6\u52a8\u7a97\u53e3\u53ea\u5728\u6807\u9898\u680f\u751f\u6548\uff08\u5173\u95ed\u6574\u7a97\u62d6\u52a8\uff09\n"
        "- \u5de5\u5177\u884c\u65b0\u589e\u300c\u5168\u9009\u300d\u6309\u94ae\uff1b\u652f\u6301 Ctrl+A \u5168\u9009\u3001Ctrl+F \u805a\u7126\u641c\u7d22\n"
        "- \u4e3b\u754c\u9762\u6eda\u52a8\u6761\u5e38\u663e\u3001\u5de6\u4fa7\u680f\u53ef\u6eda\u52a8\u4e14\u95f4\u8ddd\u66f4\u5bbd\u677e\n"
        "- \u6536\u85cf\u5217\u8868\u6570\u91cf\u5c11\u4e8e\u8d26\u53f7\u8d44\u6599\u6536\u85cf\u6570\u65f6\u81ea\u52a8\u91cd\u8bd5\u4e00\u6b21\n"
    ),
    "1.5.2": (
        "## JMComic 收藏下载器 v1.5.2\n\n"
        "**修复：新收藏的漫画刷新后看不到**\n\n"
        "- JM 的收藏列表接口有服务端缓存：在站外（网页 / 手机 APP）新收藏的漫画，列表里可能十几分钟不出现\n"
        "  （账号资料里的收藏数已经变了，列表 total 还是旧数字）\n"
        "- App 内点星收藏的新条目现在带收藏时间戳：立即置顶，刷新遇到旧列表时也不会被挤到末尾或丢掉\n"
        "- 刷新收藏时若「列表数量 < 资料显示收藏数」，会重取一次第 1 页，并在界面提示列表可能仍在缓存中\n"
    ),
    "1.5.1": (
        "## JMComic 收藏下载器 v1.5.1\n\n"
        "**修复：**\n\n"
        "- **下载功能修复**：jmcomic 升级到 2.7.19 后图片保存接口变更，旧代码调用已不存在的 `_save_raw`，导致所有图片下载失败；改用新版 `transfer_to`，并修复批量下载目标传参错误\n"
        "- 登录中「正在登录…」提示与「已下载」徽标改为中性色（仅错误提示为红色）\n"
        "- 顶部标题栏整条可拖动（含搜索框空白处），双击仍可最大化 / 还原\n"
    ),
    "1.5.0": (
        "## JMComic 收藏下载器 v1.5.0\n\n"
        "功能大版本：\n\n"
        "- **发现页**（侧边栏最上）：热门漫画，支持 时间 / 分类 / 排序筛选与分页\n"
        "- **搜索筛选**：搜索框右侧按钮，可设 时间 / 分类 / 排序；支持 `+词` 必含 / `-词` 排除\n"
        "- **我的**：观看记录、排行榜（周榜 / 日榜 / 月榜）、留言记录（全站最新留言）\n"
        "- **每日打卡**：一键签到 + 设置里「登录后自动打卡」开关\n"
        "- **账号信息**：左下角显示 LV、经验条与百分比、J Coins、可收藏数（现有 / 上限）\n"
        "- **系统托盘**：关窗默认最小化到托盘（可设置关闭），托盘图标可恢复 / 退出\n"
        "- **切换账号二次确认**：防止误触\n"
        "- **修复**：全屏 / 最大化后任务栏可见、拖动还原尺寸正确、双击最大化正常；登录页隐藏搜索框\n"
        "- 新图标：原 JM 图标样式改为白底黑图案\n"
    ),
    "1.4.1": (
        "## JMComic 收藏下载器 v1.4.1\n\n"
        "性能优化版，修复 v1.4.0 卡顿与「未响应」：事件合批、封面缩略图缓存、分批渲染、增量更新、Bridge.__dir__ 修复。\n"
    ),
}
notes = NOTES.get(VERSION, f"## JMComic 收藏下载器 v{VERSION}\n")
try:
    rel = api("POST", f"/repos/{REPO}/releases", {
        "tag_name": f"v{VERSION}",
        "name": f"v{VERSION}",
        "body": notes,
        "draft": False,
        "prerelease": False,
    })
except Exception:
    rel = api("GET", f"/repos/{REPO}/releases/tags/v{VERSION}")
print("release id", rel["id"], rel["html_url"], flush=True)

if VERSION.startswith("2."):
    assets = [
        (os.path.join(ROOT, "发布", f"JMComic手机版_v{VERSION}.zip"),
         f"JMComic_Android_v{VERSION}.zip"),
        (os.path.join(ROOT, "发布", f"JMComic_v{VERSION}.apk"),
         f"JMComic_v{VERSION}.apk"),
    ]
else:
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
