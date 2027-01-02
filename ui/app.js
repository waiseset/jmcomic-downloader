/* ============================================================
   JMComic 收藏下载器 · v1.4 WebView UI
   ============================================================ */
(() => {
'use strict';

const $  = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => (
  { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const api = () => (window.pywebview && window.pywebview.api) || null;
/* 手机版（Android WebView）标志：由 mobile/mobile-ui.js 在 app.js 之前同步设置 */
const MOBILE = !!window.__IS_MOBILE__;

/* base64 data URL → blob URL：避免把几十 KB 的 base64 反复塞进 innerHTML */
function toBlobUrl(dataUrl) {
  try {
    if (!dataUrl || dataUrl.slice(0, 5) !== 'data:') return dataUrl;
    const i = dataUrl.indexOf(',');
    if (i < 0) return dataUrl;
    const head = dataUrl.slice(0, i);
    const mime = (head.match(/data:([^;]+)/) || [])[1] || 'image/jpeg';
    const bin = atob(dataUrl.slice(i + 1));
    const u8 = new Uint8Array(bin.length);
    for (let k = 0; k < bin.length; k++) u8[k] = bin.charCodeAt(k);
    return URL.createObjectURL(new Blob([u8], { type: mime }));
  } catch (e) {
    return dataUrl;
  }
}

const S = {
  booted: false,
  _renderKey: '',
  favRev: 0,
  coverPending: new Set(),
  searchLoading: false,
  cfg: {},
  accounts: [],
  user: '',
  favorites: [],
  favLoading: false,
  favProgress: '',
  searchItems: [],
  searchMode: false,
  searchKw: '',
  searchPage: 1,
  searchPages: 1,
  searchTotal: 0,
  nav: 'all',
  cat: '',
  keyword: '',
  onlyNew: false,
  sort: 'time_desc',
  view: 'grid',
  checked: new Set(),
  lastIndex: -1,
  viewItems: [],
  records: [],
  recordIds: new Set(),
  covers: new Map(),
  coverQueue: [],
  coverTimer: null,
  detail: null,
  detailAid: '',
  detailSeq: 0,
  busy: false,
  dl: { total: 0, done: 0, images: 0, start: 0, lastT: 0, lastI: 0, speed: 0 },
  log: [],
  theme: 'light',
  watch: null,
  favBusy: false,
  userInfo: {},
  checkinDone: false,
  maximized: false,
  prevNav: 'all',
  discover: { items: [], page: 1, pages: 1, total: 0, time: 'w', cat: '0', order: 'mv', loading: false },
  watchList: { items: [], page: 1, pages: 1, total: 0, loading: false },
  rank: { items: [], page: 1, pages: 1, total: 0, kind: 'week', loading: false },
  msgs: { items: [], page: 1, pages: 1, total: 0, loading: false },
  searchTime: 'a',
  searchCat: '0',
  searchOrder: 'mr',
  progress: {},
  comments: {},
  commentsAid: '',
  recCovers: {},
  recKeyword: '',
  reader: { auto: false, speed: 6, filter: false, marginOn: false, margin: 30 },
};

/* ---------------------------------------------------------------- 基础工具 */
let toastTimer = null;
function toast(msg, ms = 2400) {
  const t = $('#toast');
  t.textContent = msg;
  t.classList.add('on');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove('on'), ms);
}
function setStatus(text) { $('#statusText').textContent = text || ''; }

function setTheme(t, save = true) {
  if (t !== 'dark') t = 'light';
  S.theme = t;
  document.documentElement.dataset.theme = t;
  const icon = t === 'dark' ? '#i-sun' : '#i-moon';
  $$('#themeBtn use, #loginTheme use').forEach((u) => u.setAttribute('href', icon));
  if (save && api()) {
    S.cfg.theme = t;
    api().save_settings({ theme: t }).catch(() => {});
  }
  if (S.settingsOpen) markThemeCards();
}

function normItem(it, isFavDefault = false) {
  if (!it) return null;
  const aid = String(it.aid || it.album_id || it.id || '');
  if (!aid) return null;
  const x = Object.assign({}, it, {
    aid,
    title: it.title || it.name || '',
    author: it.author || '',
    category: it.category || '',
    is_fav: it.is_fav == null ? isFavDefault : !!it.is_fav,
  });
  x._legacyDone = !!it.downloaded;
  x.downloaded = S.recordIds.has(aid) || x._legacyDone;
  return x;
}
function reindex() {
  S.favorites.forEach((it, i) => { it._order = i; });
}
function annotateFavorites(items) {
  const out = [];
  const seen = new Set();
  (items || []).forEach((it) => {
    const x = normItem(it, true);
    if (!x || seen.has(x.aid)) return;
    seen.add(x.aid);
    out.push(x);
  });
  return out;
}
function refreshDownloadedFlags() {
  [...S.favorites, ...S.searchItems, ...(S.discover.items || []), ...(S.watchList.items || []),
   ...(S.rank.items || [])].forEach((it) => {
    it.downloaded = S.recordIds.has(it.aid) || it._legacyDone;
  });
  S.favRev = (S.favRev || 0) + 1;
}
function findItem(aid) {
  const pools = [S.favorites, S.searchItems, S.discover.items, S.watchList.items, S.rank.items];
  for (const pool of pools) {
    const x = (pool || []).find((y) => y.aid === aid);
    if (x) return x;
  }
  return null;
}
const isFavPage = () => ['all', 'undone', 'done'].includes(S.nav);
const isListPage = () => ['discover', 'watch', 'rank'].includes(S.nav);
function adoptItems(raw) {
  const items = annotateFavorites(raw);
  items.forEach((it, i) => {
    const src = (raw || [])[i];
    if (src && src.is_fav != null) it.is_fav = !!src.is_fav;
  });
  return items;
}

/* ---------------------------------------------------------------- 过滤 / 排序 */
const SORT_FN = {
  time_desc: (a, b) => (a._order || 0) - (b._order || 0),
  time_asc: (a, b) => (b._order || 0) - (a._order || 0),
  title: (a, b) => String(a.title).localeCompare(String(b.title), 'zh'),
  author: (a, b) => String(a.author).localeCompare(String(b.author), 'zh'),
};

function visibleItems() {
  if (S.searchMode) {
    let arr = S.searchItems.slice();
    if (S.onlyNew) arr = arr.filter((it) => !it.downloaded);
    return arr; // 搜索结果保持服务端相关度顺序
  }
  if (S.nav === 'discover') return (S.discover.items || []).slice();
  if (S.nav === 'watch') return (S.watchList.items || []).slice();
  if (S.nav === 'rank') return (S.rank.items || []).slice();
  if (S.nav === 'msgs') return (S.msgs.items || []).slice();
  let arr = S.favorites.slice();
  arr = arr.filter((it) => {
    if (S.nav === 'undone' && it.downloaded) return false;
    if (S.nav === 'done' && !it.downloaded) return false;
    if (S.cat && it.category !== S.cat) return false;
    if (S.keyword) {
      const k = S.keyword.toLowerCase();
      if (!((it.title + ' ' + it.author + ' ' + it.aid).toLowerCase().includes(k))) return false;
    }
    return true;
  });
  if (S.onlyNew) arr = arr.filter((it) => !it.downloaded);
  arr.sort(SORT_FN[S.sort] || SORT_FN.time_desc);
  return arr;
}

/* ---------------------------------------------------------------- 侧栏 / 顶栏 */
function renderAccount() {
  $('#accountName').textContent = S.user || '未登录';
  const ui = S.userInfo || {};
  $('#accLevel').textContent = ui.level != null ? ui.level : '-';
  $('#accExp').textContent = ui.exp != null
    ? `${ui.exp}/${ui.nextLevelExp != null ? ui.nextLevelExp : '-'}` +
      (ui.expPercent != null ? ` (${Number(ui.expPercent).toFixed(1)}%)` : '')
    : '';
  $('#accCoins').textContent = ui.coin != null ? ui.coin : '-';
  $('#accFavs').textContent = (ui.album_favorites != null ? ui.album_favorites : '-') + '/' +
    (ui.album_favorites_max != null ? ui.album_favorites_max : '-');
  const bar = $('#accBar');
  if (bar) bar.style.width = Math.max(0, Math.min(100, Number(ui.expPercent) || 0)) + '%';
  const b = $('#checkinBtn');
  if (b) {
    b.disabled = !S.user || S.checkinDone;
    b.innerHTML = `<svg class="ico"><use href="#i-cal"/></svg>${S.checkinDone ? '已打卡' : '每日打卡'}`;
  }
}

function renderNav() {
  const favs = S.favorites;
  const done = favs.filter((x) => x.downloaded).length;
  $('#cntAll').textContent = favs.length;
  $('#cntDone').textContent = done;
  $('#cntUndone').textContent = favs.length - done;
  $$('#nav .nav-item, #nav2 .nav-item').forEach((b) => {
    b.classList.toggle('active', !S.searchMode && b.dataset.nav === S.nav);
  });
  // 分类（仅收藏页有效）
  const counts = new Map();
  favs.forEach((it) => {
    const c = it.category || '其他';
    counts.set(c, (counts.get(c) || 0) + 1);
  });
  const colors = ['#EE9B4E', '#3D7BFA', '#2F9E6B', '#C56BD8', '#D4574F', '#39A9B5', '#B58B45', '#7A87F0'];
  let html = `<button class="cat-item ${!S.cat ? 'active' : ''}" data-cat="">
      <span class="cat-dot" style="background:var(--faint)"></span>
      <span class="cat-name">全部分类</span><span class="cat-count">${favs.length}</span></button>`;
  Array.from(counts.keys()).sort((a, b) => counts.get(b) - counts.get(a)).forEach((c, i) => {
    html += `<button class="cat-item ${S.cat === c ? 'active' : ''}" data-cat="${esc(c)}">
      <span class="cat-dot" style="background:${colors[i % colors.length]}"></span>
      <span class="cat-name">${esc(c)}</span><span class="cat-count">${counts.get(c)}</span></button>`;
  });
  $('#catList').innerHTML = html;
  const hideCat = isListPage() || !!S.searchMode;
  $('#catList').classList.toggle('hidden', hideCat);
  $('#catTitle').classList.toggle('hidden', hideCat);
  renderAccount();
}

const PAGE_META = {
  discover: ['发现', 'DISCOVER · 热门推荐'],
  all: ['全部收藏', 'LIBRARY'],
  undone: ['未下载', 'LIBRARY'],
  done: ['已下载', 'LIBRARY'],
  watch: ['观看记录', 'HISTORY'],
  rank: ['排行榜', 'RANKING'],
  msgs: ['留言记录', 'MESSAGES'],
};

function pageHtml(page, pages, total, unit) {
  return `<span class="chip">第 ${page} / ${pages} 页 · 共 ${total} ${unit || '条'}</span>
    <button class="btn small" id="pagePrev" ${page <= 1 ? 'disabled' : ''}>上一页</button>
    <button class="btn small" id="pageNext" ${page >= pages ? 'disabled' : ''}>下一页</button>`;
}

function renderHead() {
  let title, kicker;
  if (S.searchMode) {
    title = '搜索结果';
    kicker = 'SEARCH · ' + S.searchKw;
  } else {
    const m = PAGE_META[S.nav] || PAGE_META.all;
    title = m[0];
    kicker = m[1];
    if (S.nav === 'msgs') kicker += ' · 全站最新留言';
  }
  $('#pageTitle').textContent = title;
  $('#kicker').textContent = kicker;
  const unit = (S.nav === 'msgs' && !S.searchMode) ? '条' : '部';
  let _shown = S.viewItems.length;
  if (S.searchMode) _shown = S.searchTotal;
  else if (S.nav === 'discover') _shown = S.discover.total;
  else if (S.nav === 'watch') _shown = S.watchList.total;
  else if (S.nav === 'rank') _shown = S.rank.total;
  else if (S.nav === 'msgs') _shown = S.msgs.total;
  $('#chipCount').textContent = (_shown || S.viewItems.length) + ' ' + unit;
  const right = $('#headRight');
  if (S.searchMode) {
    right.innerHTML = pageHtml(S.searchPage, S.searchPages, S.searchTotal, '条');
  } else if (S.nav === 'discover') {
    right.innerHTML = pageHtml(S.discover.page, S.discover.pages, S.discover.total, '部');
  } else if (S.nav === 'watch') {
    right.innerHTML = pageHtml(S.watchList.page, S.watchList.pages, S.watchList.total, '部');
  } else if (S.nav === 'rank') {
    const kinds = [['week', '周榜'], ['day', '日榜'], ['month', '月榜']];
    right.innerHTML = `<div class="rank-tabs">${kinds.map(([k, n]) =>
      `<button class="btn small ${S.rank.kind === k ? 'on' : ''}" data-rank="${k}">${n}</button>`).join('')}</div>` +
      pageHtml(S.rank.page, S.rank.pages, S.rank.total, '部');
  } else if (S.nav === 'msgs') {
    right.innerHTML = pageHtml(S.msgs.page, S.msgs.pages, S.msgs.total, '条');
  } else {
    const done = S.favorites.filter((x) => x.downloaded).length;
    right.innerHTML = `<span class="chip">收藏 ${S.favorites.length}</span>
      <span class="chip">已下载 ${done}</span>`;
  }
  $('#sortSel').value = S.sort;
  $('#sortSel').classList.toggle('hidden', !(isFavPage() || S.searchMode));
  $('#onlyNew').checked = S.onlyNew;
  $('#onlyNew').closest('label').classList.toggle('hidden', !(isFavPage() || S.searchMode));
  $('#discFilters').classList.toggle('hidden', !(S.nav === 'discover' && !S.searchMode));
  $('#discTime').value = S.discover.time;
  $('#discCat').value = S.discover.cat;
  $('#discOrder').value = S.discover.order;
  $('#backFav').classList.toggle('hidden', !S.searchMode);
  $('#refreshBtn').classList.toggle('hidden', S.searchMode || !isFavPage());
  const selAll = $('#selAllBtn');
  if (selAll) {
    selAll.classList.toggle('hidden', !(isFavPage() || S.searchMode));
    selAll.textContent = allVisibleChecked() ? '取消全选' : '全选';
  }
  $('#viewSeg').classList.toggle('hidden', S.nav === 'msgs' && !S.searchMode);
  $$('#viewSeg button').forEach((b) => b.classList.toggle('on', b.dataset.view === S.view));
  $('#searchInput').value = S.searchMode ? S.searchKw : S.keyword;
  $('#searchClear').classList.toggle('hidden', !$('#searchInput').value);
}

/* ---------------------------------------------------------------- 内容渲染 */
function updateLoading() {
  const loading = $('#loading');
  const busy = S.favLoading || S.searchLoading || S.discover.loading || S.watchList.loading ||
    S.rank.loading || S.msgs.loading;
  loading.classList.toggle('hidden', !busy);
  if (!busy) return;
  let text = '正在加载…';
  if (S.favLoading) text = S.favProgress || '正在加载收藏…';
  else if (S.searchLoading) text = '正在搜索…';
  else if (S.discover.loading) text = '正在加载发现…';
  else if (S.watchList.loading) text = '正在加载观看记录…';
  else if (S.rank.loading) text = '正在加载排行榜…';
  else if (S.msgs.loading) text = '正在加载留言记录…';
  $('#loadingText').textContent = text;
}

function renderContent() {
  const items = S.viewItems;
  const msgsMode = S.nav === 'msgs' && !S.searchMode;
  const grid = $('#grid');
  const list = $('#list');
  const msgs = $('#msgs');
  const empty = $('#empty');
  const busy = S.favLoading || S.searchLoading || S.discover.loading || S.watchList.loading ||
    S.rank.loading || S.msgs.loading;
  grid.classList.toggle('hidden', msgsMode || S.view !== 'grid' || !items.length);
  list.classList.toggle('hidden', msgsMode || S.view !== 'list' || !items.length);
  msgs.classList.toggle('hidden', !msgsMode || !items.length);
  empty.classList.toggle('hidden', items.length > 0 || busy);
  if (!items.length) {
    if (msgsMode) { renderMsgs(items); grid.innerHTML = ''; list.innerHTML = ''; return; }
    let big = '这里还没有内容', sub = '登录并刷新收藏，或换个筛选条件。';
    if (S.searchMode) { big = '没有搜索结果'; sub = '换个关键词或筛选条件试试，支持 +包含 / -排除。'; }
    else if (S.nav === 'discover') { big = '没有发现内容'; sub = '换个时间/分类/排序再试。'; }
    else if (S.nav === 'watch') { big = '还没有观看记录'; sub = '在详情页点「观看」后，这里会记录看到哪一话。'; }
    else if (S.nav === 'rank') { big = '排行榜暂时没有内容'; sub = '稍后再试，或切换其它榜单。'; }
    else if (S.nav === 'msgs') { big = '还没有留言记录'; sub = '你在评论区发的留言会显示在这里。'; }
    else if (S.nav === 'undone' && S.favorites.length) { big = '全部下载完成'; sub = '没有未下载的收藏了。'; }
    else if (S.nav === 'done' && S.favorites.length) { big = '还没有已下载的漫画'; sub = '去「全部收藏」挑几部吧。'; }
    else if (S.favorites.length && (S.cat || S.keyword || S.onlyNew)) { big = '没有符合条件的漫画'; sub = '清空搜索或切换分类看看。'; }
    else if (!S.favorites.length && !S.favLoading) { big = '收藏夹是空的'; sub = '收藏几部漫画后点「刷新收藏」。'; }
    empty.innerHTML = `<div class="circle"><svg><use href="#i-grid"/></svg></div>
      <div class="big">${esc(big)}</div><div class="sub">${esc(sub)}</div>`;
    grid.innerHTML = '';
    list.innerHTML = '';
    msgs.innerHTML = '';
    return;
  }
  if (msgsMode) {
    grid.innerHTML = '';
    list.innerHTML = '';
    renderMsgs(items);
    return;
  }
  if (S.view === 'grid') {
    list.innerHTML = '';
    renderGridChunked(items);
  } else {
    grid.innerHTML = '';
    renderListChunked(items);
  }
}

/* 分批渲染：先画第一屏，剩余用 rAF 分帧追加，避免一次 innerHTML 几百张卡片卡住主线程 */
function renderGridChunked(items) {
  const grid = $('#grid');
  const STEP = 120;
  S._gridSeq = (S._gridSeq || 0) + 1;
  const seq = S._gridSeq;
  if (coverIO) coverIO.disconnect();
  grid.innerHTML = items.slice(0, STEP).map(cardHtml).join('');
  observeCovers(grid.querySelectorAll('.cover-wrap'));
  let i = STEP;
  const step = () => {
    if (seq !== S._gridSeq || S.view !== 'grid') return;
    if (i >= items.length) return;
    const end = Math.min(items.length, i + STEP);
    grid.insertAdjacentHTML('beforeend', items.slice(i, end).map(cardHtml).join(''));
    observeCovers(grid.querySelectorAll('.cover-wrap:not([data-obs])'));
    i = end;
    if (i < items.length) requestAnimationFrame(step);
  };
  if (i < items.length) requestAnimationFrame(step);
}
function renderListChunked(items) {
  const list = $('#list');
  const STEP = 300;
  S._listSeq = (S._listSeq || 0) + 1;
  const seq = S._listSeq;
  list.innerHTML = listHtml(items.slice(0, STEP));
  if (items.length <= STEP) return;
  let i = STEP;
  const step = () => {
    if (seq !== S._listSeq || S.view !== 'list') return;
    const end = Math.min(items.length, i + STEP);
    list.insertAdjacentHTML('beforeend', items.slice(i, end).map(listRowHtml).join(''));
    i = end;
    if (i < items.length) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

function cardHtml(it) {
  const aid = it.aid;
  const checked = S.checked.has(aid);
  const cover = S.covers.get(aid);
  return `<div class="card ${checked ? 'checked' : ''} ${it.downloaded ? 'done' : ''} ${S.detailAid === aid ? 'current' : ''}" data-aid="${aid}">
    <div class="cover-wrap" data-cover="${aid}">${cover ? `<img class="cover" src="${cover}" alt="">` : ''}</div>
    <button class="star ${it.is_fav ? 'on' : ''}" data-act="fav" title="${it.is_fav ? '已收藏' : '收藏'}"><svg class="ico"><use href="#i-star"/></svg></button>
    <div class="checkmark" data-act="check" title="${MOBILE ? '勾选' : '勾选（Shift 连续）'}"><svg><use href="#i-check"/></svg></div>
    <div class="done-tag">已下载</div>
    <div class="title">${esc(it.title || it.aid)}</div>
  </div>`;
}

function listHtml(items) {
  return `<div class="list-head">
      <span></span><span>相册ID</span><span>标题</span><span>作者</span><span>分类</span><span></span><span>状态</span>
    </div>` + items.map(listRowHtml).join('');
}

function listRowHtml(it) {
  const checked = S.checked.has(it.aid);
  return `<div class="list-row ${checked ? 'checked' : ''}" data-aid="${it.aid}">
      <span class="cb" data-act="check"><svg><use href="#i-check"/></svg></span>
      <span class="id">${esc(it.aid)}</span>
      <span class="t">${esc(it.title || it.aid)}</span>
      <span class="muted t">${esc(it.author || '')}</span>
      <span class="muted">${esc(it.category || '')}</span>
      <button class="star ${it.is_fav ? 'on' : ''}" data-act="fav" title="${it.is_fav ? '已收藏' : '收藏'}"><svg class="ico"><use href="#i-star"/></svg></button>
      <span class="state ${it.downloaded ? 'done' : ''}">${it.downloaded ? '已下载' : '未下载'}</span>
    </div>`;
}

/* ---------------------------------------------------------------- 封面懒加载 */
let coverIO = null;
function observeCovers(nodes) {
  if (!coverIO) {
    coverIO = new IntersectionObserver((entries) => {
      entries.forEach((en) => {
        if (!en.isIntersecting) return;
        const el = en.target;
        const aid = el.dataset.cover;
        coverIO.unobserve(el);
        delete el.dataset.obs;
        if (!aid || S.covers.has(aid) || S.coverPending.has(aid)) return;
        S.coverPending.add(aid);
        S.coverQueue.push(aid);
      });
      scheduleCovers();
    }, { root: $('#content'), rootMargin: '300px 0px' });
  }
  (nodes || []).forEach((el) => {
    if (el.dataset.obs) return;
    el.dataset.obs = '1';
    coverIO.observe(el);
  });
}
function scheduleCovers() {
  if (S.coverTimer) return;
  if (!S.coverQueue.length || !api()) return;
  S.coverTimer = setTimeout(async () => {
    S.coverTimer = null;
    if (!S.coverQueue.length || !api()) return;
    const batch = S.coverQueue.splice(0, 24);
    let res = {};
    try { res = await api().covers(batch); } catch (e) { res = {}; }
    Object.keys(res || {}).forEach((aid) => {
      if (res[aid]) {
        S.covers.set(aid, toBlobUrl(res[aid]));
        if (S.covers.size > 900) {
          const k = S.covers.keys().next().value;
          const old = S.covers.get(k);
          if (old && old.slice(0, 5) === 'blob:') URL.revokeObjectURL(old);
          S.covers.delete(k);
        }
      }
    });
    batch.forEach((aid) => {
      S.coverPending.delete(aid);
      const data = S.covers.get(aid);
      if (!data) return;
      const wrap = $(`#grid .cover-wrap[data-cover="${aid}"]`);
      if (wrap && !wrap.querySelector('img')) {
        const img = document.createElement('img');
        img.className = 'cover';
        img.src = data;
        img.alt = '';
        wrap.appendChild(img);
      }
    });
    if (S.coverQueue.length) scheduleCovers();
  }, 40);
}

/* ---------------------------------------------------------------- 主渲染 */
function renderAll(force) {
  S.viewItems = visibleItems();
  renderNav();
  renderHead();
  renderSelbar();
  updateLoading();
  // 列表「结构」没变时只同步勾选/当前/下载状态，绝不重建几百张卡片
  const key = [S.favRev, S.view, S.searchMode ? 1 : 0, S.searchKw, S.searchPage, S.nav,
               S.cat, S.keyword, S.onlyNew ? 1 : 0, S.sort, S.searchTime, S.searchCat,
               S.searchOrder, S.rank.kind].join('\u0001');
  if (!force && key === S._renderKey) {
    syncCardVisuals();
    return;
  }
  S._renderKey = key;
  renderContent();
}

function syncCardVisuals() {
  const byId = new Map(S.viewItems.map((x) => [x.aid, x]));
  $$('#grid .card').forEach((c) => {
    const aid = c.dataset.aid;
    c.classList.toggle('checked', S.checked.has(aid));
    c.classList.toggle('current', S.detailAid === aid);
    const it = byId.get(aid);
    if (it) c.classList.toggle('done', !!it.downloaded);
  });
  $$('#list .list-row').forEach((r) => {
    const aid = r.dataset.aid;
    r.classList.toggle('checked', S.checked.has(aid));
    const it = byId.get(aid);
    if (it) {
      const st = r.querySelector('.state');
      if (st) {
        st.classList.toggle('done', !!it.downloaded);
        st.textContent = it.downloaded ? '已下载' : '未下载';
      }
    }
  });
}

function renderSelbar() {
  const bar = $('#selbar');
  const n = S.checked.size;
  bar.classList.toggle('hidden', n === 0 && !S.busy);
  $('#selNum').textContent = n;
  const sb = $('#selAllBtn');
  if (sb) sb.textContent = allVisibleChecked() ? '取消全选' : '全选';
  $('#selDownload').disabled = n === 0 || S.busy;
  $('#selMark').disabled = n === 0;
  $('#selDownload').classList.toggle('hidden', S.busy);
  $('#dlBar').classList.toggle('hidden', !S.busy);
  if (S.busy) {
    const pct = S.dl.total ? Math.min(100, Math.round(S.dl.done / S.dl.total * 100)) : 0;
    $('#dlFill').style.width = (S.dl.done && S.dl.total ? Math.max(4, pct) : pct) + '%';
    $('#dlText').textContent = `下载中 ${S.dl.done}/${S.dl.total} 部 · 已存 ${S.dl.images} 张` +
      (S.dl.speed ? ` · ${S.dl.speed.toFixed(1)} 张/秒` : '');
  }
}

/* ---------------------------------------------------------------- 选择 / 收藏 */
function toggleCheck(aid, ev) {
  const idx = S.viewItems.findIndex((x) => x.aid === aid);
  if (ev && ev.shiftKey && S.lastIndex >= 0 && idx >= 0) {
    const [a, b] = [Math.min(S.lastIndex, idx), Math.max(S.lastIndex, idx)];
    const add = !S.checked.has(aid);
    for (let i = a; i <= b; i++) {
      const id = S.viewItems[i].aid;
      if (add) S.checked.add(id); else S.checked.delete(id);
    }
  } else if (S.checked.has(aid)) {
    S.checked.delete(aid);
  } else {
    S.checked.add(aid);
  }
  S.lastIndex = idx;
  updateCheckVisuals();
  renderSelbar();
}
function updateCheckVisuals() {
  $$('#grid .card').forEach((c) => c.classList.toggle('checked', S.checked.has(c.dataset.aid)));
  $$('#list .list-row').forEach((r) => r.classList.toggle('checked', S.checked.has(r.dataset.aid)));
}
function clearChecked() {
  S.checked.clear();
  S.lastIndex = -1;
  updateCheckVisuals();
  renderSelbar();
}
function allVisibleChecked() {
  return S.viewItems.length > 0 && S.viewItems.every((it) => S.checked.has(it.aid));
}
function toggleSelectAll() {
  if (!S.viewItems.length) { toast('当前列表没有可选择的漫画'); return; }
  if (allVisibleChecked()) {
    S.viewItems.forEach((it) => S.checked.delete(it.aid));
    S.lastIndex = -1;
    updateCheckVisuals();
    renderSelbar();
    toast('已取消全选');
    return;
  }
  S.viewItems.forEach((it) => S.checked.add(it.aid));
  S.lastIndex = S.viewItems.length - 1;
  updateCheckVisuals();
  renderSelbar();
  toast(`已全选 ${S.viewItems.length} 部`);
}

async function toggleFav(aid) {
  if (S.favBusy || !api()) return;
  S.favBusy = true;
  let r;
  try { r = await api().set_favorite(aid); } catch (e) { r = { ok: false, error: String(e) }; }
  S.favBusy = false;
  if (!r || !r.ok) { toast((r && r.error) || '收藏操作失败'); return; }
  const isFav = !!r.is_fav;
  const apply = (it) => { if (it && it.aid === aid) it.is_fav = isFav; };
  apply(findItem(aid));
  S.searchItems.forEach(apply);
  if (isFav) {
    if (!S.favorites.some((x) => x.aid === aid)) {
      const base = findItem(aid) || { aid, title: aid };
      const x = normItem({ ...base, is_fav: true, downloaded: false }, true);
      x.is_fav = true;
      S.favorites.unshift(x);
    }
  } else {
    S.favorites = S.favorites.filter((x) => x.aid !== aid);
  }
  reindex();
  S.favRev = (S.favRev || 0) + 1;
  refreshDownloadedFlags();
  if (S.detail && String(S.detail.id) === String(aid)) S.detail.is_fav = isFav;
  if (String(S.detailAid) === String(aid)) updateDetailFav();
  renderAll();
  if (isFav && !visibleItems().some((x) => x.aid === aid)) {
    toast('已收藏（被当前排序或筛选隐藏，切到「全部收藏」可查看）', 3600);
  } else {
    toast(isFav ? '已收藏' : '已取消收藏');
  }
}

/* ---------------------------------------------------------------- 详情 */
async function openDetail(aid) {
  if (!aid) return;
  S.detailAid = aid;
  S.detailSeq++;
  const seq = S.detailSeq;
  const rec = (S.records || []).find((x) => String(x.id) === String(aid));
  const base = findItem(aid) || (rec ? { aid, title: rec.title || aid, downloaded: true } : { aid, title: aid });
  S.detail = {
    id: aid, name: base.title || aid, authors: base.author || '', tags: '', pages: '',
    episodes: '', pub: '', updated: '', likes: '', views: '', comments: '', desc: '',
    is_fav: !!base.is_fav, downloaded: !!base.downloaded, dir: '', liked: false, progress: null,
  };
  $('#detailBody').innerHTML = `<div class="detail-loading"><span class="spinner"></span>正在加载详情…</div>`;
  $('#detail').classList.add('open');
  $('#drawerMask').classList.remove('hidden');
  $$('#grid .card').forEach((c) => c.classList.toggle('current', c.dataset.aid === aid));
  let r;
  try { r = await api().detail(aid); } catch (e) { r = { ok: false, error: String(e) }; }
  if (seq !== S.detailSeq) return;
  if (r && r.ok) {
    S.detail = r.detail;
    S.detail.progress = r.progress || S.progress[aid] || null;
    if (r.progress) S.progress[aid] = r.progress;
  } else {
    S.detail.error = (r && r.error) || '加载失败';
    S.detail.progress = S.progress[aid] || null;
  }
  renderDetail();
  // 封面
  api().cover(aid).then((cr) => {
    if (seq !== S.detailSeq || !cr || !cr.ok) return;
    const img = $('#dCover');
    if (img) img.src = cr.data;
  }).catch(() => {});
}

function fmtTs(ts) {
  const n = Number(ts) || 0;
  if (!n) return '';
  const d = new Date(n * 1000);
  if (isNaN(d.getTime())) return '';
  const p = (x) => String(x).padStart(2, '0');
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

function commentHtml(c) {
  const reps = (c.replies || []).map((r) => `<div class="dc-reply"><b>${esc(r.user || r.username || '')}</b><div class="dc-body">${esc(r.content || '')}</div></div>`).join('');
  return `<div class="dc-item">
    <div class="dc-top"><span class="dc-user">${esc(c.user || c.username || '匿名')}</span>${c.level ? `<span class="dc-level">${esc(c.level)}</span>` : ''}<span class="dc-time">${esc(c.time || '')}</span></div>
    <div class="dc-body">${esc(c.content || '')}</div>
    ${(c.likes && String(c.likes) !== '0') ? `<div class="dc-likes">赞 ${esc(c.likes)}</div>` : ''}
    ${reps}
  </div>`;
}

/* 评论：独立页面（只有评论列表），从详情「查看评论」进入 */
function renderCommentsPage() {
  const aid = S.commentsAid;
  const body = $('#cpageBody');
  if (!aid || !body) return;
  const st = S.comments[aid] || { items: [], page: 0, pages: 1, total: 0, loading: false };
  const d = (S.detail && String(S.detail.id) === String(aid)) ? S.detail : null;
  const it = findItem(aid);
  const title = (d && d.name) || (it && it.title) || ('#' + aid);
  $('#cpageSub').textContent = title + (st.total ? ' · 共 ' + st.total + ' 条评论' : '');
  let html = '';
  if (st.loading && !st.items.length) html = '<div class="dc-empty">正在加载评论…</div>';
  else if (st.error && !st.items.length) html = `<div class="dc-empty">加载失败：${esc(st.error)}</div>`;
  else if (!st.items.length) html = '<div class="dc-empty">还没有评论</div>';
  else html = st.items.map(commentHtml).join('');
  if (st.page < st.pages) html += `<button class="btn dc-more" id="dcMore">加载更多评论（${st.page}/${st.pages}）</button>`;
  else if (st.items.length) html += '<div class="dc-end">已经到底了</div>';
  body.innerHTML = html;
}

function openComments(aid) {
  if (!aid || !api()) return;
  aid = String(aid);
  S.commentsAid = aid;
  if (!S.comments[aid]) S.comments[aid] = { items: [], page: 0, pages: 1, total: 0, loading: false };
  $('#commentsPage').classList.remove('hidden');
  renderCommentsPage();
  $('#cpageScroll').scrollTop = 0;
  loadComments(aid, 1, true);
}

function closeComments() {
  S.commentsAid = '';
  const p = $('#commentsPage');
  if (p) p.classList.add('hidden');
}

async function loadComments(aid, page = 1, fresh = false) {
  const st = S.comments[aid] || { items: [], page: 0, pages: 1, total: 0, loading: false };
  if (st.loading) return;
  st.loading = true;
  st.error = '';
  S.comments[aid] = st;
  if (S.commentsAid === String(aid)) renderCommentsPage();
  let r;
  try { r = await api().comments(aid, page); } catch (e) { r = { ok: false, error: String(e) }; }
  st.loading = false;
  if (!r || !r.ok) {
    st.error = (r && r.error) || '加载评论失败';
    toast(st.error);
    if (S.commentsAid === String(aid)) renderCommentsPage();
    return;
  }
  if (fresh || page <= 1) st.items = r.items || [];
  else st.items = st.items.concat(r.items || []);
  st.page = r.page || page;
  st.pages = r.pages || 1;
  st.total = r.total || 0;
  if (S.commentsAid === String(aid)) renderCommentsPage();
}

function updateDetailLike() {
  const d = S.detail;
  if (!d) return;
  const btn = $('#dLikeBtn');
  if (!btn) return;
  btn.classList.toggle('liked', !!d.liked);
  const n = (d.likes === '' || d.likes == null) ? '' : ' · ' + d.likes;
  btn.innerHTML = `<svg class="ico"><use href="#i-like"/></svg>${d.liked ? '已点赞' : '点赞'}${n}`;
}

async function likeDetail(aid) {
  if (!api()) return;
  const d = S.detail;
  if (!d || String(d.id) !== String(aid)) return;
  if (d.liked) { toast('已经点过赞了'); return; }
  const btn = $('#dLikeBtn');
  if (btn) btn.disabled = true;
  let r;
  try { r = await api().like(aid); } catch (e) { r = { ok: false, error: String(e) }; }
  if (btn) btn.disabled = false;
  if (!r || !r.ok) { toast((r && r.error) || '点赞失败'); return; }
  d.liked = true;
  d.likes = (Number(d.likes) || 0) + 1;
  updateDetailLike();
  toast('点赞成功');
}

function renderDetail() {
  const d = S.detail || {};
  const cover = S.covers.get(d.id);
  const prog = S.progress[d.id] || d.progress || null;
  const meta = [];
  meta.push(['相册ID', esc(d.id || '')]);
  if (d.authors) meta.push(['作者', esc(d.authors)]);
  if (d.category) meta.push(['分类', esc(d.category)]);
  const pages = d.pages ? `${d.pages} 页` : '';
  const eps = d.episodes ? `${d.episodes} 话` : '';
  if (pages || eps) meta.push(['页数 / 话数', [pages, eps].filter(Boolean).join(' · ')]);
  const hot = [];
  if (d.views) hot.push('浏览 ' + d.views);
  if (d.likes) hot.push('点赞 ' + d.likes);
  if (d.comments) hot.push('评论 ' + d.comments);
  if (hot.length) meta.push(['热度', esc(hot.join(' · '))]);
  if (d.pub) meta.push(['上传日期', esc(d.pub)]);
  meta.push(['状态', `<span class="badge ${d.downloaded ? 'ok' : 'warn'}">${d.downloaded ? '已下载' : '未下载'}</span>`]);
  const tags = String(d.tags || '').split(/[、,，]/).map((s) => s.trim()).filter(Boolean);
  let html = '';
  if (prog) {
    const multi = Number(d.episodes) > 1;
    const chTxt = multi ? `第 ${(prog.ch | 0) + 1} 话 · ` : '';
    const tot = prog.total ? ` / ${prog.total} 页` : '';
    html += `<div class="continue-bar" data-dact="resume" title="继续观看">
      <div class="cb-ico"><svg class="ico"><use href="#i-play"/></svg></div>
      <div class="cb-text"><div class="cb-t">继续观看</div>
      <div class="cb-s">${chTxt}第 ${(prog.page | 0) + 1} 页${tot}${prog.ts ? ' · ' + fmtTs(prog.ts) : ''}</div></div>
      <div class="cb-go">继续 ›</div></div>`;
  }
  html += `<div class="detail-cover"><img id="dCover" alt="" ${cover ? `src="${cover}"` : ''}></div>
    <div class="detail-title">${esc(d.name || d.id || '')}</div>
    <div class="meta">${meta.map(([k, v]) => `<div class="meta-row"><span class="meta-k">${k}</span><span class="meta-v">${v}</span></div>`).join('')}</div>`;
  if (tags.length) {
    html += `<div class="tags">${tags.slice(0, 18).map((t) => `<span class="tag">${esc(t)}</span>`).join('')}</div>`;
  }
  if (d.desc) html += `<div class="desc">${esc(d.desc)}</div>`;
  if (d.error) html += `<div class="desc" style="color:var(--red)">详情加载失败：${esc(d.error)}</div>`;
  const likeN = (d.likes === '' || d.likes == null) ? '' : ' · ' + d.likes;
  html += `<div class="detail-actions">
      <button class="btn primary" data-dact="download"><svg class="ico"><use href="#i-download"/></svg>下载这部</button>
      <button class="btn" data-dact="watch"><svg class="ico"><use href="#i-play"/></svg>${prog ? '继续观看' : '观看'}</button>
      <button class="btn${d.is_fav ? ' fav-on' : ''}" data-dact="fav" title="${d.is_fav ? '已收藏，点击取消收藏' : '收藏这部漫画'}"><svg class="ico"><use href="#i-star"/></svg>${d.is_fav ? '已收藏' : '收藏'}</button>
      <button class="btn" data-dact="open" title="打开本地目录"><svg class="ico"><use href="#i-folder"/></svg>打开目录</button>
      ${d.downloaded ? '<button class="btn danger" data-dact="delete" title="删除本地图片文件"><svg class="ico"><use href="#i-trash"/></svg>删除本地</button>' : ''}
      <button class="btn ${d.liked ? 'liked' : ''}" data-dact="like" id="dLikeBtn"><svg class="ico"><use href="#i-like"/></svg>${d.liked ? '已点赞' : '点赞'}${likeN}</button>
      <button class="btn" data-dact="comments" id="dCommentsBtn"><svg class="ico"><use href="#i-comment"/></svg>查看评论${d.comments ? ' · ' + d.comments : ''}</button>
    </div>`;
  $('#detailBody').innerHTML = html;
}
function updateDetailFav() {
  const d = S.detail;
  if (!d) return;
  const btn = $('#detailBody [data-dact="fav"]');
  if (!btn) return;
  btn.classList.toggle('fav-on', !!d.is_fav);
  btn.title = d.is_fav ? '已收藏，点击取消收藏' : '收藏这部漫画';
  btn.innerHTML = `<svg class="ico"><use href="#i-star"/></svg>${d.is_fav ? '已收藏' : '收藏'}`;
}
function closeDetail() {
  S.detailAid = '';
  S.detailSeq++;
  $('#detail').classList.remove('open');
  $('#drawerMask').classList.add('hidden');
  $$('#grid .card').forEach((c) => c.classList.remove('current'));
}

/* ---------------------------------------------------------------- 搜索 */
async function doSearch(page = 1) {
  const kw = ($('#searchInput').value || '').trim();
  if (!kw) { exitSearch(); return; }
  if (!api()) return;
  if (!S.user) { toast('请先登录'); return; }
  if (!S.searchMode) S.prevNav = S.nav;
  setStatus(`正在搜索「${kw}」第 ${page} 页…`);
  S.searchLoading = true;
  updateLoading();
  let r;
  try {
    r = await api().search(kw, page, S.searchTime, S.searchCat, S.searchOrder);
  } catch (e) { r = { ok: false, error: String(e) }; }
  S.searchLoading = false;
  updateLoading();
  if (!r || !r.ok) { toast((r && r.error) || '搜索失败'); setStatus('搜索失败'); return; }
  S.searchMode = true;
  S.searchKw = kw;
  S.searchItems = adoptItems(r.items);
  S.searchPage = r.page;
  S.searchPages = r.pages;
  S.searchTotal = r.total;
  S.checked.clear();
  S.cat = '';
  S.keyword = '';
  S.onlyNew = false;
  $('#onlyNew').checked = false;
  S.favRev = (S.favRev || 0) + 1;
  S.viewItems = visibleItems();
  renderAll();
  setStatus(`搜索完成：${kw} · 第 ${r.page}/${r.pages} 页 · ${r.items.length} 条，共 ${r.total} 条`);
}
function exitSearch() {
  S.searchMode = false;
  S.searchKw = '';
  S.searchItems = [];
  S.searchPage = 1;
  S.searchPages = 1;
  S.searchTotal = 0;
  S.nav = S.prevNav || 'all';
  S.checked.clear();
  S.favRev = (S.favRev || 0) + 1;
  renderAll();
  setStatus('已返回');
}

/* ---------------------------------------------------------------- 发现 / 观看记录 / 排行榜 / 留言 */
async function loadDiscover(page = 1) {
  const d = S.discover;
  if (!api() || !S.user) return;
  d.loading = true;
  updateLoading();
  setStatus('正在加载发现…');
  let r;
  try { r = await api().discover(page, d.time, d.cat, d.order); } catch (e) { r = { ok: false, error: String(e) }; }
  d.loading = false;
  updateLoading();
  if (!r || !r.ok) { toast((r && r.error) || '加载发现失败'); renderAll(); return; }
  d.items = adoptItems(r.items);
  d.page = r.page;
  d.pages = r.pages;
  d.total = r.total;
  S.favRev = (S.favRev || 0) + 1;
  S.viewItems = visibleItems();
  renderAll();
  setStatus(`发现 · 第 ${d.page}/${d.pages} 页 · 共 ${d.total} 部`);
}

async function loadWatchList(page = 1) {
  const w = S.watchList;
  if (!api() || !S.user) return;
  w.loading = true;
  updateLoading();
  setStatus('正在加载观看记录…');
  let r;
  try { r = await api().watch_list(page); } catch (e) { r = { ok: false, error: String(e) }; }
  w.loading = false;
  updateLoading();
  if (!r || !r.ok) { toast((r && r.error) || '加载观看记录失败'); renderAll(); return; }
  w.items = adoptItems(r.items);
  w.page = r.page;
  w.pages = r.pages;
  w.total = r.total;
  S.favRev = (S.favRev || 0) + 1;
  S.viewItems = visibleItems();
  renderAll();
  setStatus(`观看记录 · 第 ${w.page}/${w.pages} 页 · 共 ${w.total} 部`);
}

async function loadRank(kind, page = 1) {
  const rk = S.rank;
  if (!api() || !S.user) return;
  rk.kind = kind || rk.kind || 'week';
  rk.loading = true;
  updateLoading();
  setStatus('正在加载排行榜…');
  let r;
  try { r = await api().rankings(rk.kind, page); } catch (e) { r = { ok: false, error: String(e) }; }
  rk.loading = false;
  updateLoading();
  if (!r || !r.ok) { toast((r && r.error) || '加载排行榜失败'); renderAll(); return; }
  rk.items = adoptItems(r.items);
  rk.page = r.page;
  rk.pages = r.pages;
  rk.total = r.total;
  S.favRev = (S.favRev || 0) + 1;
  S.viewItems = visibleItems();
  renderAll();
  setStatus(`排行榜（${rk.kind === 'day' ? '日榜' : rk.kind === 'month' ? '月榜' : '周榜'}） · 第 ${rk.page}/${rk.pages} 页 · 共 ${rk.total} 部`);
}

async function loadMsgs(page = 1) {
  const ms = S.msgs;
  if (!api() || !S.user) return;
  ms.loading = true;
  updateLoading();
  setStatus('正在加载留言记录…');
  let r;
  try { r = await api().messages(page); } catch (e) { r = { ok: false, error: String(e) }; }
  ms.loading = false;
  updateLoading();
  if (!r || !r.ok) { toast((r && r.error) || '加载留言记录失败'); renderAll(); return; }
  ms.items = r.items || [];
  ms.page = r.page;
  ms.pages = r.pages;
  ms.total = r.total;
  S.favRev = (S.favRev || 0) + 1;
  S.viewItems = visibleItems();
  renderAll();
  setStatus(`留言记录 · 第 ${ms.page}/${ms.pages} 页 · 共 ${ms.total} 条`);
}

function renderMsgs(items) {
  const box = $('#msgs');
  box.innerHTML = items.map((m) => `<div class="msg-item">
      <div class="msg-head">
        <span class="msg-user">${esc(m.user || '匿名')}</span>
        <span class="msg-time">${esc(m.time || '')}</span>
        <span class="msg-likes">${m.likes ? '赞 ' + esc(String(m.likes)) : ''}</span>
      </div>
      ${m.aid && m.album ? `<div class="msg-album" data-aid="${esc(m.aid)}">${esc(m.album)}</div>` : ''}
      <div class="msg-body">${esc(m.content || '')}</div>
    </div>`).join('');
}

function loadCurrentPage() {
  if (S.searchMode) return;
  if (S.nav === 'discover') loadDiscover(S.discover.page || 1);
  else if (S.nav === 'watch') loadWatchList(S.watchList.page || 1);
  else if (S.nav === 'rank') loadRank(S.rank.kind || 'week', S.rank.page || 1);
  else if (S.nav === 'msgs') loadMsgs(S.msgs.page || 1);
}

async function doCheckin() {
  if (!api() || !S.user || S.checkinDone) return;
  const b = $('#checkinBtn');
  if (b) b.disabled = true;
  let r;
  try { r = await api().checkin(); } catch (e) { r = { ok: false, error: String(e) }; }
  if (r && r.ok) {
    S.checkinDone = true;
    if (r.user_info) S.userInfo = r.user_info;
    renderAccount();
    toast(r.already ? '今天已经打过卡了' : ('打卡成功' + (r.rewards ? '：' + r.rewards : '')));
    setStatus(r.msg || '打卡完成');
  } else {
    toast((r && r.error) || '打卡失败');
    renderAccount();
  }
}

/* ---------------------------------------------------------------- 刷新收藏 */
async function refreshFavorites() {
  if (!api() || !S.user) return;
  S.favLoading = true;
  S.favProgress = '正在刷新收藏…';
  renderAll();
  setStatus('正在刷新收藏…');
  try {
    const r = await api().refresh_favorites();
    if (!r || !r.ok) { S.favLoading = false; toast((r && r.error) || '刷新失败'); renderAll(); }
  } catch (e) {
    S.favLoading = false;
    toast('刷新失败：' + e);
    renderAll();
  }
}

/* ---------------------------------------------------------------- 下载 */
async function startDownload(ids) {
  if (S.busy) { toast('已有下载任务在进行'); return; }
  ids = ids.filter(Boolean);
  if (!ids.length) { toast('还没有勾选漫画'); return; }
  let r;
  try { r = await api().download(ids); } catch (e) { r = { ok: false, error: String(e) }; }
  if (!r || !r.ok) { toast((r && r.error) || '启动下载失败'); return; }
  S.busy = true;
  S.dl = { total: ids.length, done: 0, images: 0, start: Date.now(), lastT: Date.now(), lastI: 0, speed: 0 };
  renderSelbar();
  setStatus(`开始下载 ${ids.length} 部…`);
}

/* ---------------------------------------------------------------- 观看（上下滑动） */
async function openWatch(aid, title) {
  if (!api()) return;
  if (S.detail && String(S.detail.id) === String(aid)) title = title || S.detail.name;
  const W = {
    aid, title: title || aid, chapters: [], ch: 0, total: 0, local: false,
    cache: new Map(), pending: new Set(), failed: new Set(), cur: 0, maxLoaded: -1,
    pumping: false, seq: 0, progressTimer: 0, lastSaved: '', _savedOnce: false,
    liked: !!(S.detail && String(S.detail.id) === String(aid) && S.detail.liked),
    likes: (S.detail && String(S.detail.id) === String(aid)) ? S.detail.likes : '',
    autoTimer: 0,
  };
  S.watch = W;
  const wEl = $('#watch');
  wEl.classList.remove('hidden');
  wEl.classList.remove('ui-hidden');
  wEl.classList.remove('panel-open');
  applyReaderPrefs();
  renderReaderPanel();
  updateWatchProgressUi();
  $('#watchTitle').textContent = title || aid;
  $('#watchCh').innerHTML = '<option>加载中…</option>';
  $('#watchPage').textContent = '';
  $('#watchScroll').innerHTML = '';
  $('#watchScroll').scrollTop = 0;
  $('#watchEnd').classList.add('hidden');
  $('#watchSpin').classList.remove('hidden');
  updateWatchLike();
  let r;
  try { r = await api().watch_chapters(aid); } catch (e) { r = { ok: false, error: String(e) }; }
  if (S.watch !== W) return;
  if (!r || !r.ok) {
    toast((r && r.error) || '无法打开');
    closeWatch();
    return;
  }
  W.local = !!r.local;
  W.chapters = r.chapters || [];
  $('#watchCh').innerHTML = W.chapters.map((c, i) =>
    `<option value="${i}">${esc(c.name)}${c.pages ? '（' + c.pages + ' 页）' : ''}</option>`).join('');
  const pr = r.progress || null;
  let ch = 0, page = 0;
  if (pr) {
    ch = Math.min(Math.max(0, parseInt(pr.ch, 10) || 0), Math.max(0, W.chapters.length - 1));
    page = Math.max(0, parseInt(pr.page, 10) || 0);
    S.progress[aid] = pr;
    if (page > 0 || ch > 0) toast(`已回到上次进度：第 ${ch + 1} 话 · 第 ${page + 1} 页`, 2600);
  }
  $('#watchCh').value = String(ch);
  fillWatchChapterSelect();
  await watchGoto(ch, page);
}

function updateWatchLike() {
  const W = S.watch;
  if (!W) return;
  const btn = $('#watchLike');
  if (btn) {
    btn.classList.toggle('on', !!W.liked);
    const t = $('#watchLikeText');
    if (t) t.textContent = W.liked ? '已点赞' : '点赞';
    const lk = $('#watchLikes');
    if (lk) lk.textContent = (W.likes != null && W.likes !== '') ? '👍 ' + W.likes : '';
  }
  renderReaderPanel();
}

async function watchLike() {
  const W = S.watch;
  if (!W) return;
  if (W.liked) { toast('已经点过赞了'); return; }
  const btn = $('#watchLike');
  if (btn) btn.disabled = true;
  let r;
  try { r = await api().like(W.aid); } catch (e) { r = { ok: false, error: String(e) }; }
  if (btn) btn.disabled = false;
  if (S.watch !== W) return;
  if (!r || !r.ok) { toast((r && r.error) || '点赞失败'); return; }
  W.liked = true;
  W.likes = (Number(W.likes) || 0) + 1;
  updateWatchLike();
  if (S.detail && String(S.detail.id) === String(W.aid)) S.detail.liked = true;
  toast('点赞成功');
}

function watchPageCountText() {
  const W = S.watch;
  if (!W) return '';
  return W.total ? `${W.cur + 1} / ${W.total}` : `${W.cur + 1}`;
}

function watchBuildPages() {
  const W = S.watch;
  if (!W) return;
  const box = $('#watchScroll');
  const need = W.total || 0;
  if (!need) return;
  while (box.children.length < need) {
    const i = box.children.length;
    const el = document.createElement('div');
    el.className = 'wpage';
    el.dataset.idx = String(i);
    el.innerHTML = `<img data-idx="${i}" alt="" draggable="false"><div class="wspin"><span class="spinner"></span></div>`;
    box.appendChild(el);
  }
}

function watchApplyImages() {
  const W = S.watch;
  if (!W) return;
  const box = $('#watchScroll');
  Array.from(box.querySelectorAll('.wpage')).forEach((el) => {
    const i = parseInt(el.dataset.idx, 10);
    if (el.classList.contains('has-img')) return;
    const key = W.ch + ':' + i;
    const data = W.cache.get(key);
    if (data) {
      const img = el.querySelector('img');
      if (img) img.src = data;
      el.classList.add('has-img');
      el.classList.remove('err');
    } else if (W.failed.has(key) && !el.classList.contains('err')) {
      el.classList.add('err');
      const sp = el.querySelector('.wspin');
      if (sp) sp.innerHTML = '<span>这一页加载失败，可切换章节后重试</span>';
    }
  });
}

function watchPageEls() {
  return Array.from($('#watchScroll').children);
}

function watchScrollToIndex(idx, smooth) {
  const W = S.watch;
  if (!W) return;
  const sc = $('#watchScroll');
  const els = watchPageEls();
  if (!els.length) return;
  idx = Math.max(0, Math.min(els.length - 1, idx));
  const top = els[idx].offsetTop - 6;
  try { sc.scrollTo({ top, behavior: smooth ? 'smooth' : 'auto' }); } catch (e) { sc.scrollTop = top; }
}

function watchUpdateCurrent() {
  const W = S.watch;
  if (!W) return;
  const sc = $('#watchScroll');
  const els = watchPageEls();
  if (!els.length) return;
  const y = sc.scrollTop + sc.clientHeight * 0.32;
  let cur = 0;
  for (let i = 0; i < els.length; i++) {
    if (els[i].offsetTop <= y) cur = i; else break;
  }
  const changed = cur !== W.cur;
  W.cur = cur;
  $('#watchPage').textContent = watchPageCountText();
  updateWatchProgressUi();
  const endBox = $('#watchEnd');
  if (MOBILE) {
    // 手机端结束条不参与布局（显示/隐藏它会改变滚动高度，导致滑到最底部时画面抖动）
    if (endBox) endBox.classList.add('hidden');
  } else if (endBox) {
    const atEnd = W.total && W.cur >= W.total - 1 && (sc.scrollTop + sc.clientHeight >= sc.scrollHeight - 6);
    if (atEnd && W.total) {
      endBox.classList.remove('hidden');
      if (W.ch + 1 < W.chapters.length) {
        $('#watchEndText').textContent = `已读完第 ${W.ch + 1} 话`;
        $('#watchNextCh').classList.remove('hidden');
      } else {
        $('#watchEndText').textContent = '已经看完了，按 Esc 返回';
        $('#watchNextCh').classList.add('hidden');
      }
    } else {
      endBox.classList.add('hidden');
    }
  }
  if (changed || !W._savedOnce) {
    W._savedOnce = true;
    watchSaveProgress(false);
  }
  watchPump();
}

function watchSaveProgress(immediate) {
  const W = S.watch;
  if (!W || !api()) return;
  const save = () => {
    if (S.watch !== W) return;
    const key = W.ch + ':' + W.cur;
    if (W.lastSaved === key) return;
    W.lastSaved = key;
    const rec = { aid: W.aid, title: W.title, ch: W.ch, page: W.cur, total: W.total || 0, ts: Date.now() / 1000 };
    S.progress[W.aid] = rec;
    try { api().progress_save(W.aid, W.ch, W.cur, W.total || 0, W.title).catch(() => {}); } catch (e) { /* ignore */ }
    if (S.detail && String(S.detail.id) === String(W.aid)) {
      S.detail.progress = rec;
    }
  };
  if (immediate) { clearTimeout(W.progressTimer); W.progressTimer = 0; save(); return; }
  if (W.progressTimer) return;
  W.progressTimer = setTimeout(() => { W.progressTimer = 0; save(); }, 700);
}

async function watchFetch(ch, start, count) {
  const W = S.watch;
  if (!W) return null;
  const key = ch + ':' + start + ':' + count;
  if (W.pending.has(key)) return null;
  W.pending.add(key);
  let r;
  try { r = await api().watch_pages(W.aid, ch, start, count); } catch (e) { r = { ok: false, error: String(e) }; }
  W.pending.delete(key);
  if (S.watch !== W || W.ch !== ch) return null;
  if (!r || !r.ok) return { ok: false, error: (r && r.error) || '加载图片失败' };
  if (r.total) W.total = r.total;
  const imgs = r.images || {};
  Object.keys(imgs).forEach((k) => {
    if (imgs[k]) {
      W.cache.set(ch + ':' + k, imgs[k]);
      W.failed.delete(ch + ':' + k);
      const n = parseInt(k, 10);
      if (!isNaN(n) && n > W.maxLoaded) W.maxLoaded = n;
    }
  });
  const end = Math.min(W.total || start + count, start + count);
  for (let i = start; i < end; i++) {
    if (!imgs[String(i)]) W.failed.add(ch + ':' + i);
  }
  return r;
}

function watchNextMissing() {
  const W = S.watch;
  if (!W) return -1;
  const total = W.total || 0;
  const fwdEnd = total ? Math.min(total - 1, W.cur + 6) : W.cur + 6;
  for (let i = W.cur; i <= fwdEnd; i++) {
    const k = W.ch + ':' + i;
    if (!W.cache.has(k) && !W.failed.has(k)) return i;
  }
  const back = Math.max(0, W.cur - 1);
  for (let i = W.cur - 1; i >= back; i--) {
    const k = W.ch + ':' + i;
    if (!W.cache.has(k) && !W.failed.has(k)) return i;
  }
  return -1;
}

async function watchPump() {
  const W = S.watch;
  if (!W || W.pumping) return;
  W.pumping = true;
  const ch = W.ch;
  try {
    while (S.watch === W && W.ch === ch) {
      const miss = watchNextMissing();
      if (miss < 0) break;
      const count = Math.min(8, (W.total || miss + 8) - miss);
      if (count <= 0) break;
      const r = await watchFetch(ch, miss, count);
      if (S.watch !== W || W.ch !== ch) break;
      watchBuildPages();
      watchApplyImages();
      if (!r) break;
      if (r.ok === false) { toast(r.error || '加载图片失败'); break; }
      await new Promise((res) => setTimeout(res, 0));
    }
  } finally {
    if (S.watch === W) W.pumping = false;
  }
}

async function watchGoto(ch, idx) {
  const W = S.watch;
  if (!W) return;
  if (ch < 0 || ch >= W.chapters.length) return;
  if (W._savedOnce && (W.ch !== ch || W.cur !== (parseInt(idx, 10) || 0))) {
    try { await api().progress_save(W.aid, W.ch, W.cur, W.total || 0, W.title); } catch (e) { /* ignore */ }
  }
  W.ch = ch;
  W.cur = Math.max(0, parseInt(idx, 10) || 0);
  W.total = 0;
  W.maxLoaded = -1;
  W.failed = new Set();
  W.lastSaved = '';
  const seq = ++W.seq;
  $('#watchCh').value = String(ch);
  const wmCh = $('#wmCh');
  if (wmCh) wmCh.value = String(ch);
  const sc = $('#watchScroll');
  sc.innerHTML = '';
  sc.scrollTop = 0;
  $('#watchEnd').classList.add('hidden');
  $('#watchPage').textContent = (W.cur + 1) + ' / …';
  updateWatchProgressUi();
  $('#watchSpin').classList.remove('hidden');
  const start = Math.max(0, W.cur - 1);
  const r = await watchFetch(ch, start, 10);
  if (S.watch !== W || seq !== W.seq) return;
  $('#watchSpin').classList.add('hidden');
  if (!r || r.ok === false) { toast((r && r.error) || '加载图片失败'); return; }
  watchBuildPages();
  watchApplyImages();
  $('#watchPage').textContent = watchPageCountText();
  updateWatchProgressUi();
  requestAnimationFrame(() => {
    if (S.watch !== W || seq !== W.seq) return;
    watchScrollToIndex(W.cur, false);
    watchUpdateCurrent();
    watchPump();
  });
  watchAutoSchedule();
}

function watchNext() {
  const W = S.watch;
  if (!W) return;
  if (W.total && W.cur + 1 < W.total) watchScrollToIndex(W.cur + 1, true);
  else if (W.ch + 1 < W.chapters.length) watchGoto(W.ch + 1, 0);
}
function watchPrev() {
  const W = S.watch;
  if (!W) return;
  if (W.cur > 0) watchScrollToIndex(W.cur - 1, true);
  else if (W.ch > 0) {
    const prevCh = W.ch - 1;
    const n = W.chapters[prevCh].pages || 1;
    watchGoto(prevCh, Math.max(0, n - 1));
  }
}
function watchScrollByView(mult) {
  const sc = $('#watchScroll');
  if (!sc) return;
  const h = sc.clientHeight * 0.82 * mult;
  try { sc.scrollBy({ top: h, behavior: 'smooth' }); } catch (e) { sc.scrollTop += h; }
}

function closeWatch() {
  const W = S.watch;
  if (!W) return;
  watchAutoClear();
  watchSaveProgress(true);
  clearTimeout(W.progressTimer);
  W.seq++;
  const aid = W.aid;
  S.watch = null;
  const wEl = $('#watch');
  wEl.classList.add('hidden');
  wEl.classList.remove('panel-open');
  wEl.classList.remove('ui-hidden');
  $('#watchScroll').innerHTML = '';
  $('#watchEnd').classList.add('hidden');
  if (S.detail && S.detailAid && String(S.detailAid) === String(aid)) {
    S.detail.progress = S.progress[aid] || S.detail.progress || null;
    S.detail.liked = W.liked;
    S.detail.likes = W.likes;
    renderDetail();
  }
}

/* ---------------------------------------------------------------- 手机端阅读体验（自动翻页 / 阅读滤镜 / 两侧留白） */
const READER_DEFAULTS = { auto: false, speed: 6, filter: false, marginOn: false, margin: 30 };

function readReaderPrefs(cfg) {
  const c = cfg || {};
  const num = (v, lo, hi, d) => { const n = parseInt(v, 10); return isNaN(n) ? d : Math.max(lo, Math.min(hi, n)); };
  return {
    auto: !!c.reader_auto,
    speed: num(c.reader_speed, 2, 20, 6),
    filter: !!c.reader_filter,
    marginOn: !!c.reader_margin_on,
    margin: num(c.reader_margin, 0, 40, 30),
  };
}

function applyReaderPrefs() {
  const w = $('#watch');
  if (!w) return;
  const r = S.reader || READER_DEFAULTS;
  w.classList.toggle('r-filter', !!r.filter);
  const m = r.marginOn ? Math.max(0, Math.min(40, Number(r.margin) || 0)) : 0;
  w.style.setProperty('--w-gap', m + '%');
}

function renderReaderPanel() {
  if (!MOBILE) return;
  const r = S.reader || READER_DEFAULTS;
  const setv = (id, prop, val) => { const el = $('#' + id); if (el) el[prop] = val; };
  setv('wmAuto', 'checked', !!r.auto);
  setv('wmFilter', 'checked', !!r.filter);
  setv('wmMarginOn', 'checked', !!r.marginOn);
  const sp = $('#wmAutoSpeed');
  if (sp) { sp.value = String(r.speed); sp.style.setProperty('--pct', Math.round((Number(r.speed) - 2) / 18 * 100) + '%'); }
  const spv = $('#wmAutoVal');
  if (spv) spv.textContent = `${Number(r.speed)} 秒/页`;
  const mg = $('#wmMargin');
  if (mg) { mg.value = String(r.margin); mg.disabled = !r.marginOn; mg.style.setProperty('--pct', Math.round(Number(r.margin) / 40 * 100) + '%'); }
  const mgv = $('#wmMarginVal');
  if (mgv) mgv.textContent = `${Number(r.margin)} %`;
  const wl = $('#wmLikes');
  const W = S.watch;
  if (wl && W) wl.textContent = (W.likes != null && W.likes !== '') ? '👍 ' + W.likes : '为当前作品点个赞';
  const lb = $('#wmLike');
  if (lb && W) { lb.textContent = W.liked ? '已点赞' : '点赞'; lb.classList.toggle('on', !!W.liked); }
  const mc = $('#wmCh');
  if (mc && W && W.chapters && W.chapters.length) mc.value = String(W.ch || 0);
}

function fillWatchChapterSelect() {
  const W = S.watch;
  const sel = $('#wmCh');
  if (!W || !sel) return;
  sel.innerHTML = (W.chapters || []).map((c, i) =>
    `<option value="${i}">${esc(c.name)}${c.pages ? '（' + c.pages + ' 页）' : ''}</option>`).join('');
  sel.value = String(W.ch || 0);
  const row = $('#wmChapterRow');
  if (row) row.style.display = (W.chapters && W.chapters.length > 1) ? '' : 'none';
}

function updateWatchProgressUi() {
  const W = S.watch;
  const el = $('#wmProgressText');
  if (!W || !el) return;
  const chIdx = (W.ch || 0) + 1, chN = (W.chapters && W.chapters.length) || 1;
  const pg = (W.cur || 0) + 1, total = W.total || 0;
  let txt = `第 ${pg} / ${total ? total : '…'} 页`;
  if (chN > 1) txt += ` · 第 ${chIdx}/${chN} 话`;
  el.textContent = txt;
}

function saveReaderPrefs(patch) {
  Object.assign(S.reader, patch || {});
  const keys = {
    reader_auto: !!S.reader.auto,
    reader_speed: Number(S.reader.speed),
    reader_filter: !!S.reader.filter,
    reader_margin_on: !!S.reader.marginOn,
    reader_margin: Number(S.reader.margin),
  };
  Object.assign(S.cfg || {}, keys);
  const a = api();
  if (a && a.save_settings) {
    try {
      const r = a.save_settings(keys);
      if (r && typeof r.catch === 'function') r.catch(() => {});
    } catch (e) { /* ignore */ }
  }
  applyReaderPrefs();
  renderReaderPanel();
  watchAutoSchedule();
}

function watchAutoClear() {
  const W = S.watch;
  if (W && W.autoTimer) { clearTimeout(W.autoTimer); W.autoTimer = 0; }
}

function watchAutoCanRun() {
  const W = S.watch;
  if (!MOBILE || !W || !S.reader || !S.reader.auto) return false;
  const w = $('#watch');
  if (!w || w.classList.contains('panel-open')) return false;
  return true;
}

function watchAutoSchedule() {
  const W = S.watch;
  if (!W) return;
  watchAutoClear();
  if (!watchAutoCanRun()) return;
  const wait = Math.max(2, Math.min(20, Number(S.reader.speed) || 6)) * 1000;
  W.autoTimer = setTimeout(() => {
    W.autoTimer = 0;
    if (S.watch !== W || !watchAutoCanRun()) return;
    const hasNextPage = W.total && W.cur + 1 < W.total;
    const hasNextCh = W.ch + 1 < W.chapters.length;
    if (!hasNextPage && !hasNextCh) {
      saveReaderPrefs({ auto: false });
      toast('已到最后一页，自动翻页已停止');
      return;
    }
    if (!W.total) { watchAutoSchedule(); return; }
    watchNext();
    watchAutoSchedule();
  }, wait);
}

function watchAutoKick() {
  const W = S.watch;
  if (W && S.reader && S.reader.auto) watchAutoSchedule();
}

function openWatchPanel() {
  const w = $('#watch');
  if (!w || !S.watch) return;
  w.classList.remove('ui-hidden');
  w.classList.add('panel-open');
  renderReaderPanel();
  watchAutoClear();
}

function closeWatchPanel() {
  const w = $('#watch');
  if (!w) return;
  w.classList.remove('panel-open');
  watchAutoSchedule();
}

/* ---------------------------------------------------------------- 记录 */
async function loadRecords() {
  if (!api()) return;
  try {
    const r = await api().records_list();
    S.records = r.items || [];
  } catch (e) { /* ignore */ }
  S.recordIds = new Set(S.records.map((x) => String(x.id)));
  refreshDownloadedFlags();
  renderRecords();
  recordsLoadCovers();
}

async function recordsLoadCovers() {
  if (!api()) return;
  const need = (S.records || []).map((r) => String(r.id)).filter((id) => id && !S.recCovers[id]);
  if (!need.length) return;
  try {
    const map = await api().covers(need.slice(0, 80));
    if (map && typeof map === 'object') {
      let got = false;
      Object.keys(map).forEach((aid) => { if (map[aid]) { S.recCovers[aid] = toBlobUrl(map[aid]); got = true; } });
      if (got) renderRecords();
    }
  } catch (e) { /* ignore */ }
}

function renderRecords() {
  const all = S.records || [];
  const kw = (S.recKeyword || '').trim().toLowerCase();
  const rows = kw ? all.filter((r) => {
    const s = [r.id, r.title, r.dir, r.ts].map((x) => String(x || '').toLowerCase()).join(' ');
    return kw.split(/\s+/).every((w) => s.includes(w));
  }) : all;
  $('#recCount').textContent = kw ? `显示 ${rows.length} / 共 ${all.length} 条记录` : `${all.length} 条记录`;
  $('#recPath').textContent = MOBILE ? '点一条记录查看详情' : 'records.json · 双击查看详情';
  const empty = $('#recEmpty');
  empty.textContent = kw ? '没有匹配的记录' : '还没有下载记录。下载完成会自动记录，也可以手动添加。';
  empty.classList.toggle('hidden', rows.length > 0);
  $('#recBody').innerHTML = rows.map((r) => {
    const id = String(r.id || '');
    const cov = S.recCovers[id];
    const ts = typeof r.ts === 'number' ? fmtTs(r.ts) : (r.ts || '');
    return `<tr class="rec-row" data-id="${esc(id)}" title="${MOBILE ? '点击查看漫画详情' : '双击查看漫画详情'}">
      <td class="cov"><div class="rec-cov">${cov ? `<img src="${cov}" alt="">` : '封面'}</div></td>
      <td class="id">${esc(id)}</td>
      <td class="ttl" title="${esc(r.title || '')}">${esc(r.title || '')}</td>
      <td>${esc(r.chapters || 0)}</td>
      <td>${esc(r.images || 0)}</td>
      <td>${esc(ts)}</td>
      <td class="dir" title="${esc(r.dir || '')}">${esc(r.dir || '')}</td>
      <td><button class="icon-btn" data-act="del" title="删除"><svg class="ico"><use href="#i-trash"/></svg></button></td>
    </tr>`;
  }).join('');
}
async function openRecordsModal() {
  $('#modalRecords').classList.remove('hidden');
  S.recordsOpen = true;
  await loadRecords();
  renderAll();
}
function closeModal(id) {
  if (id === 'modalAsk') { closeAsk(false); return; }
  $('#' + id).classList.add('hidden');
  if (id === 'modalRecords') S.recordsOpen = false;
  if (id === 'modalSettings') S.settingsOpen = false;
}

/* 手机端：系统返回键（Java onBackPressed 调用 window.__mBack()）。
   按「最上层」顺序关闭当前覆盖层；返回 true 表示已消费，false 交给系统（退出到后台）。 */
function mobileBack() {
  if (S.watch) {
    const w = $('#watch');
    if (w && w.classList.contains('panel-open')) { closeWatchPanel(); return true; }
    closeWatch(); return true;
  }
  if (!$('#ctx').classList.contains('hidden')) { $('#ctx').classList.add('hidden'); return true; }
  if (!$('#searchPanel').classList.contains('hidden')) { $('#searchPanel').classList.add('hidden'); return true; }
  if (!$('#modalConfirm').classList.contains('hidden')) { closeModal('modalConfirm'); return true; }
  if (!$('#modalAsk').classList.contains('hidden')) { closeAsk(false); return true; }
  if (!$('#commentsPage').classList.contains('hidden')) { closeComments(); return true; }
  if (S.detailAid) { closeDetail(); return true; }
  if (!$('#modalRecords').classList.contains('hidden')) { closeModal('modalRecords'); return true; }
  if (!$('#modalSettings').classList.contains('hidden')) { closeModal('modalSettings'); return true; }
  if (S.searchMode) { exitSearch(); return true; }
  if (document.body.classList.contains('m-nav-open')) { document.body.classList.remove('m-nav-open'); return true; }
  return false;
}
window.__mBack = mobileBack;


/* ---------------------------------------------------------------- 网络（v1.7.0） */
function renderNetState(net) {
  if (net) S.net = net;
  const n = S.net || {};
  const pr = n.proxy || {};
  const txt = $('#netStateText');
  if (txt) txt.textContent = pr.active ? `当前代理：${pr.url}` : (MOBILE ? '当前：直连（使用手机网络）' : '当前：直连（未使用代理）');
  const box = $('#netRoute');
  if (!box) return;
  const r = n.route || {};
  if (!r.ts) {
    box.innerHTML = '<div class="nr-row"><span class="nr-dom">尚未测速：登录后会自动测速，也可点「立即测速」。</span></div>';
    return;
  }
  const when = new Date(r.ts * 1000).toLocaleString();
  const esc = (x) => String(x == null ? '' : x).replace(/[<>&"]/g, (c) => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;', '"': '&quot;' }[c]));
  const row = (x, kind) => {
    const val = x.ok ? (kind === 'api' ? `${x.ms} ms` : `${Math.round(x.kbps || 0)} KB/s`) : '不可用';
    return `<div class="nr-row"><span class="nr-dom">${x.ok ? '●' : '○'} ${esc(x.domain)}</span><span class="nr-val ${x.ok ? '' : 'nr-bad'}">${val}</span></div>`;
  };
  const api = r.api || [], img = r.image || [];
  box.innerHTML = `<div class="nr-head"><span>上次测速：${esc(when)}（${(Math.round((r.cost_ms || 0) / 100) / 10)}s）</span></div>`
    + '<div class="nr-head"><span>API 线路（按延迟）</span></div>' + api.map((x) => row(x, 'api')).join('')
    + '<div class="nr-head"><span>图床线路（按速度）</span></div>' + img.map((x) => row(x, 'image')).join('');
}
async function runNetTest() {
  const btn = $('#netTestBtn');
  if (btn) btn.disabled = true;
  const txt = $('#netStateText');
  if (txt) txt.textContent = '正在测速 API / 图床线路（使用已保存的设置）…';
  let r;
  try { r = await api().net_test(8); } catch (e) { r = { ok: false, error: String(e) }; }
  if (btn) btn.disabled = false;
  if (r && r.ok) {
    renderNetState(r.net || S.net);
    toast('测速完成，已应用优选线路');
  } else {
    toast('测速失败：' + ((r && r.error) || '未知错误'));
    renderNetState(S.net);
  }
  return r;
}

/* ---------------------------------------------------------------- 设置 */
function openSettings() {
  const c = S.cfg;
  $('#setOutDir').value = c.out_dir || '';
  $('#setSuffix').value = c.suffix == null ? '.png' : c.suffix;
  $('#setSkip').checked = c.skip_exist !== false;
  $('#setAlbum').value = c.album_workers || 4;
  $('#setImg').value = c.image_threads || 64;
  $('#setPhoto').value = c.photo_threads || 8;
  $('#setFav').value = c.fav_workers || 4;
  $('#setOnlyNew').checked = !!c.only_new;
  $('#setAutoCheckin').checked = c.auto_checkin !== false;
  $('#setTray').checked = c.tray !== false;
  $('#setProxyMode').value = c.net_proxy_mode || 'auto';
  $('#setProxyUrl').value = c.net_proxy_url || '';
  $('#setNetTimeout').value = c.net_timeout || 12;
  $('#setDohUrl').value = c.net_doh_url || 'https://doh.pub/dns-query';
  $('#setDoh').checked = !!c.net_doh;
  $('#setAutoRoute').checked = c.net_auto_route !== false;
  renderNetState(S.net || null);
  S.settingsOpen = true;
  markThemeCards();
  $('#modalSettings').classList.remove('hidden');
  showSetPage('general');
}
function showSetPage(page) {
  $$('#setNav button').forEach((b) => b.classList.toggle('on', b.dataset.page === page));
  $$('#modalSettings section[data-page]').forEach((s) => s.classList.toggle('hidden', s.dataset.page !== page));
  if (page === 'network') renderNetState(S.net || null);
}
function markThemeCards() {
  $$('.theme-card').forEach((c) => c.classList.toggle('on', c.dataset.theme === S.theme));
}
async function saveSettings() {
  const payload = {
    out_dir: $('#setOutDir').value,
    suffix: $('#setSuffix').value,
    skip_exist: $('#setSkip').checked,
    album_workers: parseInt($('#setAlbum').value, 10) || 4,
    image_threads: parseInt($('#setImg').value, 10) || 64,
    photo_threads: parseInt($('#setPhoto').value, 10) || 8,
    fav_workers: parseInt($('#setFav').value, 10) || 4,
    only_new: $('#setOnlyNew').checked,
    auto_checkin: $('#setAutoCheckin').checked,
    tray: $('#setTray').checked,
    net_proxy_mode: $('#setProxyMode').value,
    net_proxy_url: $('#setProxyUrl').value.trim(),
    net_timeout: parseInt($('#setNetTimeout').value, 10) || 12,
    net_doh_url: $('#setDohUrl').value.trim() || 'https://doh.pub/dns-query',
    net_doh: $('#setDoh').checked,
    net_auto_route: $('#setAutoRoute').checked,
    theme: S.theme,
  };
  let r;
  try { r = await api().save_settings(payload); } catch (e) { r = { ok: false, error: String(e) }; }
  if (r && r.ok) {
    S.cfg = r.config;
    if (r.net) { S.net = r.net; renderNetState(S.net); }
    if ('only_new' in payload) {
      // 不同步到当前筛选，避免误以为列表被清空
    }
    toast('设置已保存');
    closeModal('modalSettings');
  } else {
    toast((r && r.error) || '保存失败');
  }
}

/* ---------------------------------------------------------------- 右键菜单 */
function showCtx(ev, aid) {
  ev.preventDefault();
  const it = findItem(aid) || { aid, title: aid };
  const ctx = $('#ctx');
  const items = [
    ['下载这部', 'download'],
    ['观看', 'watch'],
    [it.is_fav ? '已收藏' : '收藏', 'fav'],
    ['sep'],
    ['打开目录', 'open'],
    ...(it.downloaded ? [['删除本地漫画', 'deleteLocal']] : []),
    ['复制标题', 'copyTitle'],
    ['复制相册ID', 'copyId'],
    ['sep'],
    ['标记为已下载', 'mark'],
  ];
  ctx.innerHTML = items.map((x) => {
    if (x === 'sep') return '<div class="sep"></div>';
    return `<button data-ctx="${x[1]}">${x[0]}</button>`;
  }).join('');
  ctx.classList.remove('hidden');
  const w = ctx.offsetWidth || 170, h = ctx.offsetHeight || 200;
  const x = Math.min(ev.clientX, window.innerWidth - w - 8);
  const y = Math.min(ev.clientY, window.innerHeight - h - 8);
  ctx.style.left = x + 'px';
  ctx.style.top = y + 'px';
  ctx.dataset.aid = aid;
}
async function ctxAction(act) {
  const ctx = $('#ctx');
  const aid = ctx.dataset.aid;
  ctx.classList.add('hidden');
  if (!aid) return;
  const it = findItem(aid) || { aid, title: aid };
  if (act === 'download') startDownload([aid]);
  else if (act === 'watch') openWatch(aid, it.title);
  else if (act === 'fav') toggleFav(aid);
  else if (act === 'open') openPath('album', aid);
  else if (act === 'deleteLocal') deleteLocalAlbum(aid);
  else if (act === 'copyTitle') api().copy_text(it.title || aid);
  else if (act === 'copyId') api().copy_text(aid);
  else if (act === 'mark') {
    const r = await api().records_mark([aid]);
    S.records = r.items || S.records;
    S.recordIds = new Set(S.records.map((x) => String(x.id)));
    refreshDownloadedFlags();
    renderAll();
    if (S.recordsOpen) renderRecords();
    toast('已标记为已下载');
  }
}

/* ---------------------------------------------------------------- 打开目录 / 通用确认 / 删除本地 */
function openPath(kind, aid) {
  if (!api()) return;
  Promise.resolve(api().open_path(kind, aid)).then((r) => {
    if (r && r.ok === false) toast(r.error || '目录不存在（可能还未下载）');
  }).catch((e) => toast(String(e)));
}

function askConfirm(opts) {
  return new Promise((resolve) => {
    const m = $('#modalAsk');
    const ok = $('#askOk');
    $('#askTitle').textContent = opts.title || '请确认';
    $('#askMsg').textContent = opts.message || '';
    ok.textContent = opts.okText || '确定';
    ok.classList.toggle('danger-solid', opts.danger !== false);
    m.classList.remove('hidden');
    const done = (v) => {
      m.classList.add('hidden');
      ok.onclick = null;
      $('#askCancel').onclick = null;
      $('#askX').onclick = null;
      m._askDone = null;
      resolve(v);
    };
    m._askDone = done;
    ok.onclick = () => done(true);
    $('#askCancel').onclick = () => done(false);
    $('#askX').onclick = () => done(false);
  });
}

function closeAsk(v) {
  const m = $('#modalAsk');
  if (m && !m.classList.contains('hidden') && m._askDone) m._askDone(!!v);
}

async function deleteLocalAlbum(aid) {
  if (!aid || !api()) return;
  aid = String(aid);
  const d = (S.detail && String(S.detail.id) === aid) ? S.detail : null;
  const it = findItem(aid) || {};
  const name = (d && d.name) || it.title || ('#' + aid);
  const yes = await askConfirm({
    title: '删除本地漫画',
    message: `确定删除《${name}》的本地图片吗？\n\n删除后会从磁盘移除已下载的图片文件，并去掉下载记录；收藏与观看进度不受影响，之后仍可重新下载或观看。`,
    okText: '删除',
    danger: true,
  });
  if (!yes) return;
  let r;
  try { r = await api().delete_local(aid); } catch (e) { r = { ok: false, error: String(e) }; }
  if (!r || !r.ok) { toast((r && r.error) || '删除失败'); return; }
  S.records = r.items || (S.records || []).filter((x) => String(x.id) !== aid);
  S.recordIds = new Set(S.records.map((x) => String(x.id)));
  [...S.favorites, ...S.searchItems, ...(S.discover.items || []), ...(S.watchList.items || []),
   ...(S.rank.items || [])].forEach((x) => { if (x && String(x.aid) === aid) x._legacyDone = false; });
  if (S.detail && String(S.detail.id) === aid) {
    S.detail.downloaded = false;
    S.detail.dir = '';
    const badge = $('#detailBody .badge');
    if (badge) { badge.className = 'badge warn'; badge.textContent = '未下载'; }
    const del = $('#detailBody [data-dact="delete"]');
    if (del) del.remove();
  }
  refreshDownloadedFlags();
  renderAll();
  if (S.recordsOpen) renderRecords();
  const n = Number(r.images) || 0;
  toast(n ? `已删除本地漫画（${n} 张图片）` : '已删除本地漫画');
}

/* ---------------------------------------------------------------- 登录 */
function showLogin() {
  document.body.classList.add('logged-out');
  $('#login').classList.remove('hidden');
  $('#workspace').classList.add('hidden');
  syncAccounts();
}
function syncAccounts() {
  const dl = $('#accList');
  dl.innerHTML = S.accounts.map((a) => `<option value="${esc(a.username)}"></option>`).join('');
}
async function doLogin() {
  const u = ($('#loginUser').value || '').trim();
  const p = $('#loginPwd').value || '';
  const remember = $('#loginRemember').checked;
  if (!u || !p) { $('#loginMsg').className = 'msg err'; $('#loginMsg').textContent = '请填写账号和密码'; return; }
  $('#loginMsg').className = 'msg';
  $('#loginMsg').textContent = '正在登录…';
  $('#loginBtn').disabled = true;
  let r;
  try { r = await api().login(u, p, remember); } catch (e) { r = { ok: false, error: String(e) }; }
  $('#loginBtn').disabled = false;
  if (!r || !r.ok) { $('#loginMsg').className = 'msg err'; $('#loginMsg').textContent = (r && r.error) || '登录失败'; return; }
  $('#loginMsg').className = 'msg';
  $('#loginMsg').textContent = '';
  S.user = r.user;
  S.userInfo = r.user_info || {};
  S.checkinDone = false;
  S.nav = 'all';
  S.favorites = annotateFavorites(r.favorites || []);
  reindex();
  await loadRecords();
  enterApp();
  S.favLoading = true;
  renderAll();
  setTimeout(refreshFavorites, 60);
}
async function enterApp() {
  document.body.classList.remove('logged-out');
  $('#login').classList.add('hidden');
  $('#workspace').classList.remove('hidden');
  renderAccount();
  S.viewItems = visibleItems();
  renderAll();
  setStatus(`登录成功：${S.user}`);
}
async function logout() {
  try { await api().logout(); } catch (e) { /* ignore */ }
  S.user = '';
  S.userInfo = {};
  S.checkinDone = false;
  S.favorites = [];
  S.searchItems = [];
  S.searchMode = false;
  S.nav = 'all';
  S.cat = '';
  S.keyword = '';
  S.checked.clear();
  S.detailAid = '';
  S.records = [];
  S.recordIds = new Set();
  S.discover.items = []; S.watchList.items = []; S.rank.items = []; S.msgs.items = [];
  closeDetail();
  closeComments();
  showLogin();
  renderAccount();
}

/* ---------------------------------------------------------------- 事件绑定 */
function bindUI() {
  // 窗口
  $('#winMin').addEventListener('click', () => api().win_minimize());
  $('#winMax').addEventListener('click', () => api().win_toggle_max().then((r) => applyMaxIcon(r && r.maximized)));
  $('#winClose').addEventListener('click', () => api().win_close());
  function applyMaxIcon(v) {
    S.maximized = !!v;
    $('#winMax').classList.toggle('restore', S.maximized);
    $('#winMax').title = S.maximized ? '还原' : '最大化';
  }
  api().win_is_max().then((r) => applyMaxIcon(r && r.maximized)).catch(() => {});
  // 自绘拖动：不用窗口原生 drag，保证能跨显示器 / 半屏最大化后还原
  const tb = $('#titlebar');
  let drag = null;
  tb.addEventListener('mousedown', (e) => {
    if (e.button !== 0) return;
    if (e.target.closest('button, input, select, textarea, .pop, .winbtns')) return;
    if (e.detail === 2) { api().win_toggle_max().then((r) => applyMaxIcon(r && r.maximized)); return; }
    drag = { sx: Math.round(e.screenX * (window.devicePixelRatio || 1)), sy: Math.round(e.screenY * (window.devicePixelRatio || 1)), moved: 0 };
  });
  window.addEventListener('mousemove', (e) => {
    if (!drag) return;
    drag.moved++;
    if (drag.moved < 3) return;
    api().win_drag(drag.sx, drag.sy, Math.round(e.screenX * (window.devicePixelRatio || 1)), Math.round(e.screenY * (window.devicePixelRatio || 1)));
  });
  window.addEventListener('mouseup', (e) => {
    if (!drag) return;
    const d = drag;
    drag = null;
    if (d.moved < 3) return;
    api().win_drag_end(Math.round(e.screenX * (window.devicePixelRatio || 1)), Math.round(e.screenY * (window.devicePixelRatio || 1))).then((r) => {
      if (r && typeof r.maximized === 'boolean') applyMaxIcon(r.maximized);
    }).catch(() => {});
  });
  $('#titlebar').addEventListener('dblclick', (e) => { e.preventDefault(); });
  $$('.rz').forEach((z) => z.addEventListener('mousedown', (e) => {
    e.preventDefault();
    e.stopPropagation();
    api().win_resize(z.dataset.edge);
  }));

  // 主题
  $('#themeBtn').addEventListener('click', () => setTheme(S.theme === 'dark' ? 'light' : 'dark'));
  $('#loginTheme').addEventListener('click', () => setTheme(S.theme === 'dark' ? 'light' : 'dark'));

  // 搜索
  const si = $('#searchInput');
  let searchDebounce = null;
  si.addEventListener('input', () => {
    $('#searchClear').classList.toggle('hidden', !si.value);
    if (S.searchMode) return;
    clearTimeout(searchDebounce);
    searchDebounce = setTimeout(() => {
      S.keyword = si.value.trim();
      renderAll();
    }, 160);
  });
  si.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); doSearch(1); }
    if (e.key === 'Escape') { si.blur(); }
  });
  $('#searchClear').addEventListener('click', () => {
    si.value = '';
    $('#searchClear').classList.add('hidden');
    if (S.searchMode) exitSearch(); else { S.keyword = ''; renderAll(); }
    si.focus();
  });
  // 搜索筛选面板
  const panel = $('#searchPanel');
  $('#searchFilterBtn').addEventListener('click', (e) => {
    e.stopPropagation();
    panel.classList.toggle('hidden');
  });
  $('#searchTime').addEventListener('change', (e) => { S.searchTime = e.target.value; });
  $('#searchCat').addEventListener('change', (e) => { S.searchCat = e.target.value; });
  $('#searchOrder').addEventListener('change', (e) => { S.searchOrder = e.target.value; });
  $('#searchReset').addEventListener('click', () => {
    S.searchTime = 'a'; S.searchCat = '0'; S.searchOrder = 'mr';
    $('#searchTime').value = 'a'; $('#searchCat').value = '0'; $('#searchOrder').value = 'mr';
  });
  $('#searchApply').addEventListener('click', () => {
    panel.classList.add('hidden');
    if (($('#searchInput').value || '').trim()) doSearch(1);
  });
  document.addEventListener('mousedown', (e) => {
    if (!panel.classList.contains('hidden') && !e.target.closest('#searchPanel') &&
        !e.target.closest('#searchFilterBtn')) panel.classList.add('hidden');
  });
  $('#backFav').addEventListener('click', exitSearch);
  $('#refreshBtn').addEventListener('click', () => { S._favRetried = false; refreshFavorites(); });

  // 侧栏导航
  function onNavClick(e) {
    const b = e.target.closest('.nav-item');
    if (!b || !b.dataset.nav) return;
    if (S.searchMode) { S.searchMode = false; S.searchItems = []; }
    S.nav = b.dataset.nav;
    S.cat = '';
    S.checked.clear();
    S.lastIndex = -1;
    S.favRev = (S.favRev || 0) + 1;
    S.viewItems = visibleItems();
    renderAll();
    loadCurrentPage();
  }
  $('#nav').addEventListener('click', onNavClick);
  $('#nav2').addEventListener('click', onNavClick);
  $('#catList').addEventListener('click', (e) => {
    const b = e.target.closest('.cat-item');
    if (!b) return;
    if (S.searchMode) { S.searchMode = false; S.searchItems = []; }
    if (isListPage()) S.nav = 'all';
    S.cat = b.dataset.cat || '';
    S.favRev = (S.favRev || 0) + 1;
    S.viewItems = visibleItems();
    renderAll();
  });
  $('#openRecords').addEventListener('click', openRecordsModal);
  $('#openSettings').addEventListener('click', openSettings);
  $('#logoutBtn').addEventListener('click', () => {
    if (!S.user) { showLogin(); return; }
    $('#confirmAcc').textContent = S.user;
    $('#modalConfirm').classList.remove('hidden');
  });
  $('#confirmSwitch').addEventListener('click', () => {
    closeModal('modalConfirm');
    logout();
  });

  // 工具行
  $('#viewSeg').addEventListener('click', (e) => {
    const b = e.target.closest('button[data-view]');
    if (!b) return;
    S.view = b.dataset.view;
    S.cfg.view_mode = S.view;
    S._renderKey = '';
    api().save_settings({ view_mode: S.view }).catch(() => {});
    renderContent();
    renderHead();
  });
  $('#sortSel').addEventListener('change', (e) => {
    S.sort = e.target.value;
    api().save_settings({ sort_mode: S.sort }).catch(() => {});
    renderAll();
  });
  $('#onlyNew').addEventListener('change', (e) => {
    S.onlyNew = e.target.checked;
    renderAll();
  });
  $('#selAllBtn').addEventListener('click', toggleSelectAll);

  // 内容区
  $('#content').addEventListener('click', (e) => {
    const msg = e.target.closest('.msg-album');
    if (msg) { openDetail(msg.dataset.aid); return; }
    const card = e.target.closest('.card, .list-row');
    if (!card) return;
    const aid = card.dataset.aid;
    const actEl = e.target.closest('[data-act]');
    if (actEl) {
      e.stopPropagation();
      if (actEl.dataset.act === 'fav') toggleFav(aid);
      else if (actEl.dataset.act === 'check') toggleCheck(aid, e);
      return;
    }
    if (e.target.closest('.star')) return;
    openDetail(aid);
  });
  $('#content').addEventListener('contextmenu', (e) => {
    const card = e.target.closest('.card, .list-row');
    if (!card) return;
    showCtx(e, card.dataset.aid);
  });
  $('#headRight').addEventListener('click', (e) => {
    const tab = e.target.closest('[data-rank]');
    if (tab) { loadRank(tab.dataset.rank, 1); return; }
    const prev = e.target.closest('#pagePrev');
    const next = e.target.closest('#pageNext');
    if (!prev && !next) return;
    const dir = next ? 1 : -1;
    if (S.searchMode) doSearch(S.searchPage + dir);
    else if (S.nav === 'discover') loadDiscover(S.discover.page + dir);
    else if (S.nav === 'watch') loadWatchList(S.watchList.page + dir);
    else if (S.nav === 'rank') loadRank(S.rank.kind, S.rank.page + dir);
    else if (S.nav === 'msgs') loadMsgs(S.msgs.page + dir);
  });

  // 选中条
  $('#selDownload').addEventListener('click', () => startDownload(Array.from(S.checked)));
  $('#selClear').addEventListener('click', clearChecked);
  $('#selMark').addEventListener('click', async () => {
    if (!S.checked.size) return;
    const r = await api().records_mark(Array.from(S.checked));
    S.records = r.items || S.records;
    S.recordIds = new Set(S.records.map((x) => String(x.id)));
    refreshDownloadedFlags();
    renderAll();
    toast(`已标记 ${S.checked.size} 部为已下载`);
  });
  $('#dlStop').addEventListener('click', () => { api().stop_download(); setStatus('正在停止…'); });

  // 详情
  $('#detailClose').addEventListener('click', closeDetail);
  $('#drawerMask').addEventListener('click', closeDetail);
  $('#detailBody').addEventListener('click', (e) => {
    const b = e.target.closest('[data-dact]');
    if (!b || !S.detailAid) return;
    const aid = S.detailAid;
    const act = b.dataset.dact;
    if (act === 'download') startDownload([aid]);
    else if (act === 'watch' || act === 'resume') openWatch(aid, (S.detail && S.detail.name) || aid);
    else if (act === 'fav') toggleFav(aid);
    else if (act === 'open') openPath('album', aid);
    else if (act === 'delete') deleteLocalAlbum(aid);
    else if (act === 'like') likeDetail(aid);
    else if (act === 'comments') openComments(aid);
  });

  // 评论页
  $('#cpageBack').addEventListener('click', closeComments);
  $('#cpageRefresh').addEventListener('click', () => {
    if (S.commentsAid) loadComments(S.commentsAid, 1, true);
  });
  $('#cpageBody').addEventListener('click', (e) => {
    if (!e.target.closest('#dcMore')) return;
    const aid = S.commentsAid;
    if (!aid || !api()) return;
    const st = S.comments[aid];
    loadComments(aid, ((st && st.page) || 1) + 1);
  });

  // 观看
  $('#watchClose').addEventListener('click', closeWatch);
  $('#watchBack').addEventListener('click', closeWatch);
  $('#watchPrev').addEventListener('click', watchPrev);
  $('#watchNext').addEventListener('click', watchNext);
  $('#watchNextCh').addEventListener('click', () => {
    const W = S.watch;
    if (W && W.ch + 1 < W.chapters.length) watchGoto(W.ch + 1, 0);
  });
  $('#watchLike').addEventListener('click', watchLike);
  $('#watchCh').addEventListener('change', (e) => watchGoto(parseInt(e.target.value, 10) || 0, 0));
  $('#watchScroll').addEventListener('scroll', () => {
    const W = S.watch;
    if (!W) return;
    if (W._raf) cancelAnimationFrame(W._raf);
    W._raf = requestAnimationFrame(() => {
      if (S.watch !== W) return;
      watchUpdateCurrent();
      if (MOBILE && S.reader && S.reader.auto) watchAutoSchedule();
    });
  }, { passive: true });
  if (MOBILE) {
    // 手机端阅读层：点屏幕中间显示/隐藏控件；底部「阅读设置」打开面板
    $('#wmBack').addEventListener('click', closeWatch);
    $('#wmPrev').addEventListener('click', () => { watchPrev(); watchAutoKick(); });
    $('#wmNext').addEventListener('click', () => { watchNext(); watchAutoKick(); });
    $('#wmSettings').addEventListener('click', openWatchPanel);
    $('#wmPanelClose').addEventListener('click', closeWatchPanel);
    $('#watchPanelMask').addEventListener('click', closeWatchPanel);
    $('#wmLike').addEventListener('click', watchLike);
    $('#wmCh').addEventListener('change', (e) => { watchGoto(parseInt(e.target.value, 10) || 0, 0); });
    $('#wmAuto').addEventListener('change', (e) => {
      saveReaderPrefs({ auto: !!e.target.checked });
      toast(e.target.checked ? '已开启自动翻页' : '已关闭自动翻页');
    });
    $('#wmAutoSpeed').addEventListener('input', (e) => {
      const v = Math.max(2, Math.min(20, parseInt(e.target.value, 10) || 6));
      S.reader.speed = v;
      renderReaderPanel();
      watchAutoKick();
    });
    $('#wmAutoSpeed').addEventListener('change', () => saveReaderPrefs({ speed: S.reader.speed }));
    $('#wmFilter').addEventListener('change', (e) => saveReaderPrefs({ filter: !!e.target.checked }));
    $('#wmMarginOn').addEventListener('change', (e) => saveReaderPrefs({ marginOn: !!e.target.checked }));
    $('#wmMargin').addEventListener('input', (e) => {
      const v = Math.max(0, Math.min(40, parseInt(e.target.value, 10) || 0));
      S.reader.margin = v;
      renderReaderPanel();
      applyReaderPrefs();
    });
    $('#wmMargin').addEventListener('change', () => saveReaderPrefs({ margin: S.reader.margin }));
    $('#watchBody').addEventListener('click', (e) => {
      if (!S.watch) return;
      if (e.target && e.target.closest && e.target.closest('button, select, input, label, a, .watch-end')) return;
      const rect = e.currentTarget.getBoundingClientRect();
      if (!rect.width) return;
      const x = e.clientX - rect.left;
      // 仅中间区域切换；左右边缘留给翻页按钮所在区域
      if (x < rect.width * 0.25 || x > rect.width * 0.75) return;
      $('#watch').classList.toggle('ui-hidden');
    });
  }
  document.addEventListener('keydown', (e) => {
    if (S.watch) {
      if (e.key === 'Escape') { e.preventDefault(); closeWatch(); return; }
      if (e.target && e.target.tagName === 'SELECT') return;
      if (e.key === 'ArrowDown' || e.key === 'ArrowRight') { e.preventDefault(); watchScrollByView(1); return; }
      if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') { e.preventDefault(); watchScrollByView(-1); return; }
      if (e.key === 'PageDown') { e.preventDefault(); watchScrollByView(1); return; }
      if (e.key === 'PageUp') { e.preventDefault(); watchScrollByView(-1); return; }
      if (e.key === ' ') { e.preventDefault(); watchScrollByView(e.shiftKey ? -1 : 1); return; }
      if (e.key === 'Home') { e.preventDefault(); watchScrollToIndex(0, false); return; }
      if (e.key === 'End') {
        e.preventDefault();
        const W = S.watch;
        if (W && W.total) watchScrollToIndex(W.total - 1, false);
        return;
      }
      return;
    }
    if (e.key === 'Escape') {
      if (!$('#ctx').classList.contains('hidden')) { $('#ctx').classList.add('hidden'); return; }
      if (!$('#searchPanel').classList.contains('hidden')) { $('#searchPanel').classList.add('hidden'); return; }
      if (!$('#modalConfirm').classList.contains('hidden')) { closeModal('modalConfirm'); return; }
      if (!$('#modalAsk').classList.contains('hidden')) { closeAsk(false); return; }
      if (!$('#commentsPage').classList.contains('hidden')) { closeComments(); return; }
      if (S.detailAid) { closeDetail(); return; }
      if (!$('#modalRecords').classList.contains('hidden')) { closeModal('modalRecords'); return; }
      if (!$('#modalSettings').classList.contains('hidden')) { closeModal('modalSettings'); return; }
      if (S.searchMode) { exitSearch(); return; }
      return;
    }
    const tag = (document.activeElement && document.activeElement.tagName) || '';
    const inField = ['INPUT', 'TEXTAREA', 'SELECT'].includes(tag);
    if ((e.ctrlKey || e.metaKey) && (e.key === 'f' || e.key === 'F')) {
      if (!$('#login').classList.contains('hidden')) return;
      e.preventDefault();
      si.focus();
      si.select();
      return;
    }
    if ((e.ctrlKey || e.metaKey) && (e.key === 'a' || e.key === 'A')) {
      if (inField) return;
      if (!isFavPage() && !S.searchMode) return;
      e.preventDefault();
      toggleSelectAll();
      return;
    }
    if (e.key === '/' && !inField) {
      e.preventDefault();
      si.focus();
    }
  });

  // 记录窗口
  $('#recAddBtn').addEventListener('click', async () => {
    const text = $('#recAdd').value;
    const r = await api().records_add(text, S.viewItems.map((x) => x.aid));
    if (!r.ok) { toast(r.error || '添加失败'); return; }
    S.records = r.items || [];
    S.recordIds = new Set(S.records.map((x) => String(x.id)));
    refreshDownloadedFlags();
    renderRecords();
    renderAll();
    $('#recAdd').value = '';
    toast(r.added.length ? `已添加 ${r.added.length} 条记录` : '没有解析出有效序号或相册ID');
  });
  $('#recCheckedBtn').addEventListener('click', async () => {
    if (!S.checked.size) { toast('主列表里还没有勾选任何漫画'); return; }
    const r = await api().records_mark(Array.from(S.checked));
    S.records = r.items || [];
    S.recordIds = new Set(S.records.map((x) => String(x.id)));
    refreshDownloadedFlags();
    renderRecords();
    renderAll();
    toast('已添加当前勾选');
  });
  $('#recExport').addEventListener('click', async () => {
    const r = await api().records_export();
    if (r.ok) toast(`已导出 ${r.count} 条 → ${r.path}`);
    else if (!r.cancelled) toast(r.error || '导出失败');
  });
  $('#recImport').addEventListener('click', async () => {
    const r = await api().records_import();
    if (r.ok) {
      S.records = r.items || [];
      S.recordIds = new Set(S.records.map((x) => String(x.id)));
      refreshDownloadedFlags();
      renderRecords();
      renderAll();
      toast(`已导入 ${r.added} 条记录`);
    } else if (!r.cancelled) toast(r.error || '导入失败');
  });
  $('#recClear').addEventListener('click', async () => {
    const r = await api().records_clear();
    S.records = r.items || [];
    S.recordIds = new Set();
    refreshDownloadedFlags();
    renderRecords();
    renderAll();
    toast('已清空下载记录');
  });
  let recSearchTimer = 0;
  $('#recSearch').addEventListener('input', (e) => {
    const v = e.target.value || '';
    clearTimeout(recSearchTimer);
    recSearchTimer = setTimeout(() => { S.recKeyword = v; renderRecords(); }, 120);
  });
  $('#recBody').addEventListener('dblclick', (e) => {
    if (e.target.closest('[data-act="del"]')) return;
    const tr = e.target.closest('tr.rec-row');
    if (tr && tr.dataset.id) openDetail(tr.dataset.id);
  });
  $('#recBody').addEventListener('click', async (e) => {
    const b = e.target.closest('[data-act="del"]');
    if (!b) {
      if (MOBILE) {
        // 手机端没有「双击」：点按记录任意位置直接进入漫画详情
        const tr1 = e.target.closest('tr.rec-row');
        if (tr1 && tr1.dataset.id) openDetail(tr1.dataset.id);
        return;
      }
      const ttl = e.target.closest('td.ttl');
      if (ttl) {
        const tr0 = ttl.closest('tr.rec-row');
        if (tr0 && tr0.dataset.id) openDetail(tr0.dataset.id);
      }
      return;
    }
    const tr = b.closest('tr');
    const aid = tr && tr.dataset.id;
    if (!aid) return;
    const r = await api().records_remove([aid]);
    S.records = r.items || [];
    S.recordIds = new Set(S.records.map((x) => String(x.id)));
    refreshDownloadedFlags();
    renderRecords();
    renderAll();
  });
  // 弹窗关闭
  $$('[data-close]').forEach((b) => b.addEventListener('click', () => closeModal(b.dataset.close)));
  $$('.modal').forEach((m) => m.addEventListener('mousedown', (e) => {
    if (e.target === m) closeModal(m.id);
  }));

  // 设置
  $('#setNav').addEventListener('click', (e) => {
    const b = e.target.closest('button[data-page]');
    if (b) showSetPage(b.dataset.page);
  });
  $('#setBrowse').addEventListener('click', async () => {
    const r = await api().choose_dir();
    if (r && r.path) $('#setOutDir').value = r.path;
  });
  $('#setSave').addEventListener('click', saveSettings);
  $('#netTestBtn').addEventListener('click', runNetTest);
  $('.theme-cards').addEventListener('click', (e) => {
    const c = e.target.closest('.theme-card');
    if (!c) return;
    setTheme(c.dataset.theme, false);
  });
  $('#setOpenOut').addEventListener('click', () => openPath('out'));
  $('#setOpenCovers').addEventListener('click', () => openPath('covers'));
  $('#setClearCovers').addEventListener('click', async () => {
    const r = await api().clear_covers();
    if (r.ok) { S.covers.clear(); toast('封面缓存已清空'); if (S.view === 'grid') renderContent(); }
  });

  // 登录
  $('#loginBtn').addEventListener('click', doLogin);
  $('#loginPwd').addEventListener('keydown', (e) => { if (e.key === 'Enter') doLogin(); });
  $('#loginUser').addEventListener('keydown', (e) => { if (e.key === 'Enter') $('#loginPwd').focus(); });
  $('#eyeBtn').addEventListener('click', () => {
    const p = $('#loginPwd');
    p.type = p.type === 'password' ? 'text' : 'password';
    $('#eyeBtn').textContent = p.type === 'password' ? '显示' : '隐藏';
  });

  // 发现筛选
  $('#discTime').addEventListener('change', (e) => { S.discover.time = e.target.value; loadDiscover(1); });
  $('#discCat').addEventListener('change', (e) => { S.discover.cat = e.target.value; loadDiscover(1); });
  $('#discOrder').addEventListener('change', (e) => { S.discover.order = e.target.value; loadDiscover(1); });
  // 打卡
  $('#checkinBtn').addEventListener('click', doCheckin);

  // 右键菜单动作
  $('#ctx').addEventListener('click', (e) => {
    const b = e.target.closest('[data-ctx]');
    if (b) ctxAction(b.dataset.ctx);
  });
  document.addEventListener('mousedown', (e) => {
    if (!e.target.closest('#ctx')) $('#ctx').classList.add('hidden');
  });

  // 窗口尺寸变化后需要重新计算列数（CSS grid 自动），封面布局无需处理
}

/* ---------------------------------------------------------------- Python 事件 */
window.__pyEvent = function (name, d) {
  try {
    if (name === 'log') {
      S.log.push(d.text);
      if (S.log.length > 300) S.log.shift();
      return;
    }
    if (name === 'fav_progress') {
      S.favLoading = true;
      S.favProgress = `正在刷新收藏 ${d.done}/${d.pages} 页` + (d.count > 0 ? `（已取 ${d.count} 部）` : '');
      $('#loadingText').textContent = S.favProgress;
      setStatus(S.favProgress);
      return;
    }
    if (name === 'favorites') {
      S.favLoading = false;
      S.favProgress = '';
      S.favorites = annotateFavorites(d.items || []);
      reindex();
      S.favRev = (S.favRev || 0) + 1;
      S.viewItems = visibleItems();
      renderAll();
      const info = d.info || {};
      const want = Number((S.userInfo || {}).album_favorites || 0);
      const short = Math.max(0, want - S.favorites.length);
      if (!short) S._favRetried = false;
      if (info && info.complete === false) {
        setStatus(`收藏加载完成：${S.favorites.length} 部（接口 ${d.total}，缺 ${Math.max(0, (d.total || 0) - S.favorites.length)}，可点刷新重试）`);
      } else {
        setStatus(`收藏加载完成，共 ${S.favorites.length} 部`);
      }
      // 列表比账号资料的收藏数少：多半是 JM 收藏接口的服务端缓存，自动重取一次（换节点）
      if (short > 0 && !S._favRetried && !S.favLoading) {
        S._favRetried = true;
        setStatus(`收藏数量偏少（${S.favorites.length}/${want}），正在重试一次…`);
        setTimeout(() => { if (api()) refreshFavorites(); }, 1500);
      }
      if (d.hint) { toast(d.hint); setStatus(d.hint); }
      return;
    }
    if (name === 'fav_fail') {
      S.favLoading = false;
      S.favProgress = '';
      renderAll();
      toast('刷新收藏失败：' + d.error);
      setStatus('收藏刷新失败');
      return;
    }
    if (name === 'checkin') {
      if (d && d.user_info) S.userInfo = d.user_info;
      S.checkinDone = true;
      renderAccount();
      if (d && d.auto) toast(d.already ? '今日已自动打卡' : '已自动打卡');
      else if (d && d.msg) setStatus(d.msg);
      return;
    }
    if (name === 'net_route') {
      if (d && d.net) { S.net = d.net; renderNetState(S.net); }
      return;
    }
    if (name === 'dl_start') {
      S.busy = true;
      S.dl.total = d.total || 0;
      S.dl.done = 0;
      S.dl.images = 0;
      S.dl.start = Date.now();
      S.dl.lastT = Date.now();
      S.dl.lastI = 0;
      S.dl.speed = 0;
      renderSelbar();
      return;
    }
    if (name === 'dl_tick') {
      S.dl.images = d.images || 0;
      const now = Date.now();
      const dt = (now - S.dl.lastT) / 1000;
      if (dt >= 0.8) {
        S.dl.speed = (S.dl.images - S.dl.lastI) / dt;
        S.dl.lastI = S.dl.images;
        S.dl.lastT = now;
      }
      renderSelbar();
      return;
    }
    if (name === 'dl_album') {
      S.dl.done = Math.min(S.dl.total, (S.dl.done || 0) + 1);
      if (d.status === 'ok' || d.status === 'skip') {
        const it = findItem(d.aid);
        if (it) { it.downloaded = true; }
      }
      setStatus(`[${d.idx + 1}/${S.dl.total}] ${d.title || d.aid} · ${d.status === 'ok' ? '完成' : d.status === 'skip' ? '跳过' : '失败'}`);
      renderSelbar();
      return;
    }
    if (name === 'dl_done') {
      S.busy = false;
      renderSelbar();
      setStatus(`下载完成：成功 ${d.ok} · 失败 ${d.fail} · 跳过 ${d.skip} · ${d.images} 张 · ${Number(d.elapsed || 0).toFixed(1)}s`);
      toast(`下载完成：成功 ${d.ok}，失败 ${d.fail}，跳过 ${d.skip}，共 ${d.images} 张`);
      loadRecords().then(() => renderAll());
      return;
    }
  } catch (e) {
    console.error('pyEvent', name, e);
  }
};

window.__pyEvents = function (arr) {
  if (!Array.isArray(arr)) return;
  for (let i = 0; i < arr.length; i++) {
    try { window.__pyEvent(arr[i][0], arr[i][1]); } catch (e) { console.error(e); }
  }
};

/* ---------------------------------------------------------------- 启动 */
async function boot() {
  if (S.booted) return;
  S.booted = true;
  const b = await api().boot();
  S.net = b.net || null;
  S.cfg = b.config || {};
  S.reader = readReaderPrefs(S.cfg);
  S.accounts = b.accounts || [];
  S.userInfo = b.user_info || {};
  S.checkinDone = !!b.checkin_done;
  S.theme = S.cfg.theme === 'dark' ? 'dark' : 'light';
  S.view = S.cfg.view_mode === 'list' ? 'list' : 'grid';
  // 兼容旧版 Tk 配置里的 sort_mode（中文标签）；只接受新版排序值
  const _sorts = ['time_desc', 'time_asc', 'title', 'author'];
  S.sort = _sorts.includes(S.cfg.sort) ? S.cfg.sort
         : (_sorts.includes(S.cfg.sort_mode) ? S.cfg.sort_mode : 'time_desc');
  S.onlyNew = !!S.cfg.only_new;
  S.records = b.records || [];
  S.recordIds = new Set(S.records.map((x) => String(x.id)));
  setTheme(S.theme, false);
  $('#verText').textContent = 'v' + (b.version || '1.7.2');
  $('#loginVer').textContent = 'v' + (b.version || '1.7.2');
  syncAccounts();
  bindUI();
  if (b.last_user) {
    $('#loginUser').value = b.last_user;
    try {
      const acc = await api().pick_account(b.last_user);
      if (acc && acc.password) $('#loginPwd').value = acc.password;
    } catch (e) { /* ignore */ }
  }
  // 未登录时顶栏搜索框隐藏（需求6）
  document.body.classList.add('logged-out');
  // 若上次会话已登录（缓存），仍需点击登录；这里展示登录页
  $('#loginBtn').focus();
  $('#login').classList.remove('hidden');
}

window.__state = S;
window.__ui = { openDetail, closeDetail, openWatch, closeWatch, openRecordsModal, closeModal, openComments, closeComments, loadComments, deleteLocalAlbum, askConfirm, watchGoto, watchPrev, watchNext, runNetTest, renderNetState, renderDetail, updateDetailFav, openWatchPanel, closeWatchPanel, applyReaderPrefs, renderReaderPanel, saveReaderPrefs, watchAutoSchedule, readReaderPrefs };

window.addEventListener('pywebviewready', () => {
  boot().catch((e) => {
    const m = document.createElement('div');
    m.style.cssText = 'position:fixed;inset:0;display:flex;align-items:center;justify-content:center;color:#c33;background:#fff;z-index:999;font-size:14px';
    m.textContent = '启动失败：' + e;
    document.body.appendChild(m);
  });
});

})();
