/* ===== 手机版界面增强：侧栏抽屉、遮罩、手机端文案/设置适配 ===== */
(function () {
  'use strict';
  // app.js 在 mobile-ui.js 之后加载：这里同步打标，app.js 读取后切换为手机交互/文案
  window.__IS_MOBILE__ = true;
  try { document.documentElement.classList.add('is-mobile'); } catch (e) { /* ignore */ }
  function ready(fn) {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', fn);
    else fn();
  }
  function hide(el) { if (el) el.style.display = 'none'; }
  function setText(el, s) { if (el) el.textContent = s; }
  function setAttr(el, k, v) { if (el) el.setAttribute(k, v); }
  /* 去掉桌面端专属提示（Esc / Ctrl+A / 双击 / 托盘 / 目录 等），并隐藏手机上无意义的设置项 */
  function adaptDesktopText() {
    setAttr(document.getElementById('selAllBtn'), 'title', '全选 / 取消全选');
    setAttr(document.getElementById('watchBack'), 'title', '返回');
    setAttr(document.getElementById('watchClose'), 'title', '关闭');
    setAttr(document.getElementById('watchPrev'), 'title', '上一页');
    setAttr(document.getElementById('watchNext'), 'title', '下一页');
    setAttr(document.getElementById('searchInput'), 'placeholder', '搜索名称或描述（回车或筛选搜全网）');
    var recSearch = document.getElementById('recSearch');
    setAttr(recSearch, 'placeholder', '搜索记录：标题 / 相册ID');
    var ms = document.getElementById('modalSettings');
    if (!ms) return;
    // 常规：目录选择（手机保存目录固定为应用存储）、系统托盘
    var out = document.getElementById('setOutDir');
    if (out) {
      var row = out.closest('.f-row'); hide(row);
      var lab = row && row.previousElementSibling;
      if (lab && lab.classList && lab.classList.contains('f-label')) hide(lab);
    }
    var tray = document.getElementById('setTray'); if (tray) hide(tray.closest('label'));
    var generalSub = ms.querySelector('section[data-page="general"] .sub');
    setText(generalSub, '图片格式与下载选项');
    // 下载：手机端按图片并发取图，不区分章节并发；说明改为手机可调项
    var photo = document.getElementById('setPhoto');
    if (photo) { var pd = photo.closest('div'); hide(pd); }
    var dlSub = ms.querySelector('section[data-page="download"] .sub');
    setText(dlSub, '同时下载部数 × 每部图片并发；网络不稳时建议 1–2 部、每部 8–12');
    // 网络：手机不支持自定义代理 / DoH，只保留超时、自动测速与线路结果
    ['setProxyMode', 'setProxyUrl', 'setDohUrl'].forEach(function (id) {
      var el = document.getElementById(id);
      if (!el) return;
      var box = el.closest('div'); hide(box);
      var l = box && box.previousElementSibling;
      if (l && l.classList && l.classList.contains('f-label')) hide(l);
    });
    var doh = document.getElementById('setDoh'); if (doh) hide(doh.closest('label'));
    var netSub = ms.querySelector('section[data-page="network"] .sub');
    setText(netSub, '线路测速优选（API 分流 / 图床分流），并记住最快的线路');
    // 数据：保留「打开下载目录 / 打开封面缓存」，由系统「打开方式」选择器决定用哪个应用打开
    var dataHint = ms.querySelector('section[data-page="data"] .hint');
    setText(dataHint, '下载记录保存在本机，可在「下载记录」里导出 / 导入。「打开下载目录」会弹出系统应用选择，选文件管理器即可查看。');
  }
  ready(function () {
    var tb = document.getElementById('titlebar');
    var ws = document.getElementById('workspace');
    if (!tb || !ws) return;
    adaptDesktopText();
    if (!document.getElementById('mMenuBtn')) {
      var btn = document.createElement('button');
      btn.id = 'mMenuBtn';
      btn.type = 'button';
      btn.setAttribute('aria-label', '菜单');
      btn.innerHTML = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M4 6h16M4 12h16M4 18h16"/></svg>';
      tb.insertBefore(btn, tb.firstChild);
    }
    if (!document.getElementById('mMask')) {
      var mask = document.createElement('div');
      mask.id = 'mMask';
      ws.appendChild(mask);
    }
    function setOpen(on) {
      document.body.classList.toggle('m-nav-open', !!on);
    }
    document.getElementById('mMenuBtn').addEventListener('click', function () {
      setOpen(!document.body.classList.contains('m-nav-open'));
    });
    document.getElementById('mMask').addEventListener('click', function () { setOpen(false); });
    // 侧栏内点选导航 / 打开弹窗后自动收起抽屉
    ws.addEventListener('click', function (e) {
      var t = e.target;
      if (!t || !t.closest) return;
      if (t.closest('#sidebar .nav-item, #sidebar .cat-item, #sidebar #openRecords, #sidebar #openSettings')) {
        setOpen(false);
      }
    }, true);
    // 打开详情/观看时收起抽屉
    document.addEventListener('click', function (e) {
      var t = e.target;
      if (!t || !t.closest) return;
      if (t.closest('.card, .list-row')) setOpen(false);
    }, true);
    // 返回前景时确保抽屉关闭（避免残留）
    window.addEventListener('pageshow', function () { setOpen(false); });
  });
})();
