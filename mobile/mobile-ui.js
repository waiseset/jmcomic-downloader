/* ===== 手机版界面增强：侧栏抽屉、遮罩等 ===== */
(function () {
  'use strict';
  function ready(fn) {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', fn);
    else fn();
  }
  ready(function () {
    var tb = document.getElementById('titlebar');
    var ws = document.getElementById('workspace');
    if (!tb || !ws) return;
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
