# v1.5.3 改动清单（源码已改，待打包）

1. **拖动只在标题栏生效**：`jm_web.py` 的 `webview.create_window(...)` 增加 `easy_drag=False`。
   pywebview 默认 `easy_drag=True` 会让整个窗口任意位置都能拖动（选中文字、框选时也会把窗口拖走）。
2. **新收藏不显示**：`ui/app.js` 收到 `favorites` 事件后，若列表数量 < 账号资料里的收藏数，
   自动再触发一次刷新（换节点重取，最多一次，点「刷新收藏」可重置）；收藏被当前排序/筛选隐藏时给出明确提示。
3. **全选按钮**：`ui/index.html` 工具行新增 `#selAllBtn`（仅「全部收藏 / 未下载 / 已下载 / 搜索结果」显示），
   点击切换全选 / 取消全选；`ui/app.js` 新增 `toggleSelectAll()` / `allVisibleChecked()`。
4. **Ctrl+F**：非登录页时聚焦并选中搜索框。
5. **Ctrl+A**：焦点不在输入框时全选当前列表（等同「全选」按钮）。
6. **滚动条常显**：`ui/style.css` 把 `::-webkit-scrollbar-thumb` 由透明改为常显（hover 加深）。
7. **侧栏**：`#sidebar` 可整体纵向滚动，`.nav-item` 高度 34→38px、`#nav` 间距 2→4px、分类行 30→32px、
   分组标题与底部间距加大；修掉经验条 `var(--line)` 未定义导致底色缺失的问题。

版本号：`jm_web.py` / `ui/index.html` / `ui/app.js` / `README.md` / `使用说明.md` → 1.5.3。

构建：双击 `build_v153.bat`（或 `python build_web.py`）→ `dist\JMComicDownloader.exe`。
