/* nas-bridge 管理端 —— 无依赖，网页 / 安卓 WebView 通用 */
'use strict';

var BASE_KEY = 'nasbridge.base', TOKEN_KEY = 'nasbridge.token';
var state = { base: '', token: '', data: null };

function $(s) { return document.querySelector(s); }
function el(id) { return document.getElementById(id); }
function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
  });
}
function fmtSize(n) {
  n = Number(n) || 0;
  var u = ['B', 'KB', 'MB', 'GB', 'TB'], i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return (i === 0 ? n : n.toFixed(1)) + ' ' + u[i];
}
function fmtTime(sec) {
  if (!sec) return '永不过期';
  var d = new Date(sec * 1000);
  return d.getFullYear() + '-' + ('0' + (d.getMonth() + 1)).slice(-2) + '-' +
    ('0' + d.getDate()).slice(-2) + ' ' + ('0' + d.getHours()).slice(-2) + ':' + ('0' + d.getMinutes()).slice(-2);
}
function toast(msg) {
  var t = el('toast'); t.textContent = msg; t.classList.add('show');
  clearTimeout(t._timer); t._timer = setTimeout(function () { t.classList.remove('show'); }, 2200);
}
function setStatus(text, cls) {
  var s = el('status'); s.textContent = text; s.className = 'pill ' + (cls || 'off');
}

function baseUrl() {
  var b = (state.base || '').trim().replace(/\/+$/, '');
  if (!/^https?:\/\//i.test(b)) b = 'http://' + b;
  return b;
}
function absUrl(u) {
  if (!u) return '';
  return /^https?:\/\//i.test(u) ? u : baseUrl() + (u.charAt(0) === '/' ? u : '/' + u);
}

async function api(path, opts) {
  opts = opts || {};
  var headers = Object.assign({ 'Content-Type': 'application/json' }, opts.headers || {});
  if (state.token) headers['X-Admin-Token'] = state.token;
  var res = await fetch(baseUrl() + path, {
    method: opts.method || 'GET',
    headers: headers,
    body: opts.body ? JSON.stringify(opts.body) : undefined
  });
  var text = await res.text();
  var data = {};
  try { data = JSON.parse(text); } catch (e) { data = { error: text.slice(0, 120) }; }
  if (!res.ok) throw new Error(data.error || ('HTTP ' + res.status));
  return data;
}

async function connect(silent) {
  el('base').value && (state.base = el('base').value.trim());
  el('token').value && (state.token = el('token').value.trim());
  if (!state.base) { if (!silent) toast('请填写服务器地址'); return; }
  if (!state.token) { if (!silent) toast('请填写管理口令'); return; }
  localStorage.setItem(BASE_KEY, state.base);
  localStorage.setItem(TOKEN_KEY, state.token);
  setStatus('连接中…', 'off');
  try {
    await api('/api/state');
    setStatus('已连接', 'on');
    await refresh();
    if (!silent) toast('连接成功');
  } catch (e) {
    setStatus('连接失败', 'err');
    if (!silent) toast('连接失败：' + e.message);
  }
}

async function refresh() {
  try {
    state.data = await api('/api/state');
    el('rootHint').textContent = '根目录：' + state.data.root;
    el('allowCount').textContent = state.data.allowed.length;
    renderFiles(); renderAllowed(); renderLinks(); renderLog();
  } catch (e) { toast('刷新失败：' + e.message); }
}

function renderFiles() {
  var kw = (el('search').value || '').toLowerCase();
  var files = (state.data && state.data.files) || [];
  var allowed = (state.data && state.data.allowed) || [];
  var list = files.filter(function (f) { return !kw || f.path.toLowerCase().indexOf(kw) >= 0; });
  if (!list.length) { el('fileList').innerHTML = '<div class="empty">没有找到文件<br><small>检查根目录是否正确</small></div>'; return; }
  el('fileList').innerHTML = list.map(function (f) {
    var on = allowed.indexOf(f.path) >= 0;
    return '<div class="item' + (on ? ' on' : '') + '">' +
      '<div class="name">' + esc(f.path.split('/').pop()) + '</div>' +
      '<div class="meta">' + fmtSize(f.size) + ' · ' + new Date(f.mtime * 1000).toLocaleDateString() + '</div>' +
      '<div class="path">' + esc(f.path) + '</div>' +
      '<div class="acts">' +
      '<button class="' + (on ? 'ghost' : 'primary') + '" data-act="toggle" data-path="' + esc(f.path) + '">' +
      (on ? '✓ 已允许 · 点击取消' : '＋ 允许下载') + '</button>' +
      '</div></div>';
  }).join('');
}

function renderAllowed() {
  var d = state.data, allowed = (d && d.allowed) || [];
  if (!allowed.length) { el('allowedList').innerHTML = '<div class="empty">还没有允许任何文件<br><small>到「文件」页勾选</small></div>'; return; }
  var stable = {};
  ((d && d.tokens) || []).forEach(function (t) { if (t.kind === 'stable') stable[t.path] = t; });
  var byPath = {};
  ((d && d.files) || []).forEach(function (f) { byPath[f.path] = f; });
  el('allowedList').innerHTML = allowed.map(function (p) {
    var t = stable[p], f = byPath[p] || {};
    return '<div class="item on">' +
      '<div class="name">' + esc(p.split('/').pop()) + '</div>' +
      '<div class="meta">' + fmtSize(f.size) + '</div>' +
      '<div class="path">' + esc(p) + '</div>' +
      (t ? '<div class="link">' + esc(absUrl(t.url)) + '</div>' : '') +
      '<div class="acts">' +
      (t ? '<button class="ghost" data-act="copy" data-url="' + esc(absUrl(t.url)) + '">复制链接</button>' : '') +
      '<button class="ghost" data-act="temp" data-path="' + esc(p) + '">临时链接</button>' +
      '<button class="ghost" data-act="toggle" data-path="' + esc(p) + '">移出白名单</button>' +
      '</div></div>';
  }).join('');
}

function renderLinks() {
  var tokens = (state.data && state.data.tokens) || [];
  var allowed = (state.data && state.data.allowed) || [];
  var sel = el('tempPath');
  if (sel) {
    var keep = sel.value;
    sel.innerHTML = allowed.length
      ? allowed.map(function (p) { return '<option value="' + esc(p) + '">' + esc(p) + '</option>'; }).join('')
      : '<option value="">（请先允许下载文件）</option>';
    if (keep) sel.value = keep;
  }
  if (!tokens.length) { el('linkList').innerHTML = '<div class="empty">暂无链接</div>'; return; }
  el('linkList').innerHTML = tokens.map(function (t) {
    var desc = t.kind === 'stable' ? '长期链接（随白名单自动创建）' :
      '临时链接 · ' + fmtTime(t.expires) + ' · 已用 ' + t.uses + '/' + (t.max_uses || '不限');
    var expired = t.expires && t.expires < Date.now() / 1000;
    return '<div class="item">' +
      '<div class="name">' + esc((t.path || '').split('/').pop()) + '</div>' +
      '<div class="meta">' + desc + (expired ? ' · 已过期' : '') + '</div>' +
      '<div class="link">' + esc(absUrl(t.url)) + '</div>' +
      '<div class="acts">' +
      '<button class="ghost" data-act="copy" data-url="' + esc(absUrl(t.url)) + '">复制</button>' +
      (t.kind === 'temp' ? '<button class="ghost" data-act="revoke" data-token="' + esc(t.token) + '">撤销</button>' : '') +
      '</div></div>';
  }).join('');
}

function renderLog() {
  var log = (state.data && state.data.log) || [];
  if (!log.length) { el('logList').innerHTML = '<div class="empty">暂无下载记录</div>'; return; }
  el('logList').innerHTML = log.slice().reverse().map(function (x) {
    return '<div class="item"><div class="name">' + esc((x.path || '').split('/').pop()) + '</div>' +
      '<div class="meta">' + esc(x.time) + ' · ' + esc(x.ip) + ' · ' + fmtSize(x.bytes) +
      ' · 区间 ' + esc(x.range) + '</div><div class="path">' + esc(x.path) + '</div></div>';
  }).join('');
}

function copyText(text, okMsg) {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(function () { toast(okMsg || '已复制'); },
      function () { fallbackCopy(text); });
  } else { fallbackCopy(text); }
}
function fallbackCopy(text) {
  var ta = document.createElement('textarea'); ta.value = text;
  ta.style.position = 'fixed'; ta.style.opacity = '0';
  document.body.appendChild(ta); ta.select();
  try { document.execCommand('copy'); toast('已复制'); } catch (e) { toast('复制失败，请长按链接'); }
  document.body.removeChild(ta);
}

async function onAction(e) {
  var btn = e.target.closest('[data-act]');
  if (!btn) return;
  var act = btn.dataset.act, path = btn.dataset.path;
  try {
    if (act === 'toggle') {
      var isOn = ((state.data && state.data.allowed) || []).indexOf(path) >= 0;
      await api(isOn ? '/api/deny' : '/api/allow', { method: 'POST', body: { path: path } });
      toast(isOn ? '已移出白名单' : '已允许下载');
      await refresh();
    } else if (act === 'copy') {
      copyText(btn.dataset.url, '下载链接已复制');
    } else if (act === 'temp') {
      // 切到「链接」页并预选该文件，由页面表单生成，避免依赖 WebView 的 prompt
      document.querySelector('[data-tab="links"]').click();
      var sel = el('tempPath');
      if (sel) sel.value = path;
      toast('已选择文件，点「生成并复制链接」');
    } else if (act === 'revoke') {
      await api('/api/revoke', { method: 'POST', body: { token: btn.dataset.token } });
      toast('已撤销'); await refresh();
    }
  } catch (err) { toast('操作失败：' + err.message); }
}

function init() {
  state.base = localStorage.getItem(BASE_KEY) || '';
  state.token = localStorage.getItem(TOKEN_KEY) || '';
  el('base').value = state.base;
  el('token').value = state.token;

  el('btnConnect').addEventListener('click', function () { connect(false); });
  el('btnRefresh').addEventListener('click', refresh);
  el('search').addEventListener('input', renderFiles);
  el('btnToggleToken').addEventListener('click', function () {
    var i = el('token'); i.type = i.type === 'password' ? 'text' : 'password';
    this.textContent = i.type === 'password' ? '显示口令' : '隐藏口令';
  });
  el('tabs').addEventListener('click', function (e) {
    var b = e.target.closest('[data-tab]'); if (!b) return;
    document.querySelectorAll('.tabs button').forEach(function (x) { x.classList.remove('active'); });
    document.querySelectorAll('.panel').forEach(function (x) { x.classList.remove('active'); });
    b.classList.add('active'); el('tab-' + b.dataset.tab).classList.add('active');
  });
  document.addEventListener('click', onAction);
  el('btnTemp').addEventListener('click', async function () {
    var p = el('tempPath').value;
    if (!p) { toast('请先在「文件」页允许下载一个文件'); return; }
    try {
      var r = await api('/api/token', {
        method: 'POST',
        body: {
          path: p,
          hours: parseInt(el('tempHours').value, 10) || 0,
          uses: parseInt(el('tempUses').value, 10) || 0
        }
      });
      copyText(absUrl(r.url), '临时链接已生成并复制');
      await refresh();
    } catch (err) { toast('生成失败：' + err.message); }
  });
  el('btnRoot').addEventListener('click', async function () {
    var r = el('newRoot').value.trim(); if (!r) { toast('请填写路径'); return; }
    try { await api('/api/root', { method: 'POST', body: { root: r } }); toast('根目录已修改'); await refresh(); }
    catch (err) { toast('失败：' + err.message); }
  });

  // PWA（file:// 下会失败，忽略即可）
  if ('serviceWorker' in navigator && location.protocol.indexOf('http') === 0) {
    navigator.serviceWorker.register('sw.js').catch(function () { });
  }
  if (state.base && state.token) connect(true);
}
document.addEventListener('DOMContentLoaded', init);
