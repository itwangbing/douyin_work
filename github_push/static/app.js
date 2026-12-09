/* 抖音文案工作台 —— 前端逻辑 */
const $ = (s, r) => (r || document).querySelector(s);
const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

const STATE = {
  library: { topics: [], keywords: [], rules: [] },
  analysis: null,
  topics: [],           // 本次选题（可多选）
  draft: null,
  usedNos: [],
  materialIds: null,   // null = 全部启用项
  matItems: [],
  generating: false,   // 生成任务进行中（锁，防止切页回来重复点击）
  activeVersion: 0,    // 当前选中的文案篇索引
};

/* ---------------------------------------------- 基础工具 */
function toast(msg, isErr) {
  const t = $('#toast');
  t.textContent = msg;
  t.style.background = isErr ? '#c8442e' : '#22262c';
  t.classList.add('show');
  clearTimeout(t._tm);
  t._tm = setTimeout(() => t.classList.remove('show'), 3600);
}
async function api(url, opts) {
  let r;
  try {
    r = await fetch(url, opts);
  } catch (e) {
    // fetch 在网络层直接失败（连接被重置/请求体过大被服务端断开）时给友好提示
    throw new Error('连接中断：文件可能过大或服务未响应。请确认文件大小（上限 1GB）后重试');
  }
  let j = {};
  try { j = await r.json(); }
  catch (e) {
    if (r.status === 413) throw new Error('文件过大，超出服务端 1GB 上限，请压缩或拆分后再传');
    throw new Error('服务端无响应（HTTP ' + r.status + '）');
  }
  if (!r.ok && j.message) throw new Error(j.message);
  return j;
}
const postJSON = (url, body) => api(url, {
  method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body || {})
});
function setStatus(el, msg, kind) {
  const e = typeof el === 'string' ? $(el) : el;
  if (!e) return;
  e.className = 'status' + (kind ? ' ' + kind : '');
  e.innerHTML = msg || '';
}

/* ---------------------------------------------- 主题系统 */
const THEMES = {
  cream: '奶油粉', peach: '蜜桃橘', mint: '薄荷绿',
  galaxy: '星空紫', milk: '奶盖蓝', auto: '跟随系统'
};
function applyTheme(name) {
  const t = THEMES[name] ? name : 'cream';
  if (t === 'auto') {
    const prefersDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
    document.documentElement.setAttribute('data-theme', prefersDark ? 'galaxy' : 'milk');
    $('#themeName').textContent = '跟随系统';
  } else {
    document.documentElement.setAttribute('data-theme', t);
    $('#themeName').textContent = THEMES[t];
  }
  $$('.theme-dot').forEach(d => d.classList.toggle('on', d.dataset.theme === t));
  try { localStorage.setItem('dcs_theme', t); } catch (e) {}
}
$('#themeBtn').onclick = (e) => { e.stopPropagation(); $('#themePop').classList.toggle('open'); };
document.addEventListener('click', (e) => {
  if (!e.target.closest('.theme-wrap')) $('#themePop').classList.remove('open');
});
$$('.theme-dot').forEach(d => d.onclick = () => {
  applyTheme(d.dataset.theme);
  $('#themePop').classList.remove('open');
});
(function initTheme() {
  let saved = 'cream';
  try { saved = localStorage.getItem('dcs_theme') || 'cream'; } catch (e) {}
  applyTheme(saved);
})();

/* ---------------------------------------------- 页面切换（由左侧导航调用） */
const PAGE_LOADERS = {
  auth: () => loadBasicAuth(),
  library: () => {},
  hotspots: () => { loadHotspots(); loadHotMaterials(); },
  generate: () => { loadMaterialPicker(); },
  drafts: () => loadDrafts(),
  viral: () => loadViralLibrary(),
  materials: () => loadMaterials(),
  files: () => loadFiles(),
  prompts: () => loadCopyPrompts(),
  cover: () => loadCoverPage(),
};
window.showPage = function (key) {
  // 切换页面时关闭所有弹窗（确认框、回收站、编辑框等）
  $$('.modal-mask.open').forEach(m => m.classList.remove('open'));
  $$('.page').forEach(p => p.classList.remove('active'));
  const sec = $('#page-' + key);
  if (sec) sec.classList.add('active');
  if (PAGE_LOADERS[key]) PAGE_LOADERS[key]();
};
$$('.tab').forEach(btn => btn.onclick = () => window.showPage(btn.dataset.tab));

/* ---------------------------------------------- 文案提示词（类型列表 + 单选提示词） */
const CP = { types: [], current: '', editing: null, editingType: false };
async function loadCopyPrompts() {
  try {
    const j = await api('/api/copy_prompts');
    CP.types = j.items || [];
    if (!CP.types.some(t => t.key === CP.current)) CP.current = CP.types[0] ? CP.types[0].key : '';
    renderCopyPrompts();
  } catch (e) {
    const box = $('#cpItems');
    if (box) box.textContent = '加载失败：' + e.message;
  }
}
function renderCopyPrompts() {
  const side = $('#cpTypes');
  if (!side) return;
  side.innerHTML = '';
  CP.types.forEach(t => {
    const b = document.createElement('button');
    b.className = 'cp-type' + (t.key === CP.current ? ' active' : '');
    const name = document.createElement('span');
    name.textContent = t.label;
    const cnt = document.createElement('small');
    cnt.textContent = (t.items || []).length + ' 条';
    b.append(name, cnt);
    b.onclick = () => { CP.current = t.key; renderCopyPrompts(); };
    side.appendChild(b);
    if (!t.builtin) {
      const row = document.createElement('div');
      row.className = 'cp-type-ops';
      const bEdit = document.createElement('button');
      bEdit.className = 'btn';
      bEdit.textContent = '编辑';
      bEdit.onclick = (e) => { e.stopPropagation(); openCopyTypeModal(t); };
      const bDel = document.createElement('button');
      bDel.className = 'btn';
      bDel.textContent = '删除';
      bDel.onclick = (e) => { e.stopPropagation(); deleteCopyType(t); };
      row.append(bEdit, bDel);
      side.appendChild(row);
    }
  });
  renderCopyItems();
}
function renderCopyItems() {
  const t = CP.types.find(x => x.key === CP.current);
  const box = $('#cpItems');
  const title = $('#cpTitle');
  const addBtn = $('#cpBtnAddItem');
  if (!box) return;
  box.innerHTML = '';
  if (!t) {
    title.textContent = '请选择文案类型';
    addBtn.hidden = true;
    return;
  }
  title.textContent = t.label;
  addBtn.hidden = false;

  // 内置类型先展示默认写作要求，方便对照
  if (t.builtin) {
    const d = document.createElement('div');
    d.className = 'cp-default';
    d.innerHTML = '<b>内置写作要求（默认）</b>';
    const p = document.createElement('p');
    p.textContent = t.default || '（无）';
    d.appendChild(p);
    box.appendChild(d);
  }

  if (!(t.items || []).length) {
    const empty = document.createElement('p');
    empty.className = 'hint';
    empty.textContent = t.builtin
      ? '还没有自定义提示词。点右上角「＋ 新增提示词」添加；未选中任何提示词时，生成文案使用上面的内置写作要求。'
      : '该类型还没有提示词。点右上角「＋ 新增提示词」添加。';
    box.appendChild(empty);
  }

  (t.items || []).forEach(it => {
    const row = document.createElement('div');
    row.className = 'cp-item' + (it.id === t.selected ? ' selected' : '');

    const radio = document.createElement('input');
    radio.type = 'radio';
    radio.name = 'cpSel_' + t.key;
    radio.checked = it.id === t.selected;
    radio.onchange = () => selectCopyItem(t.key, it.id);

    const main = document.createElement('div');
    main.className = 'cp-item-main';
    const nm = document.createElement('b');
    nm.textContent = it.name;
    const tx = document.createElement('p');
    tx.textContent = it.text;
    main.append(nm, tx);

    const ops = document.createElement('div');
    ops.className = 'cp-ops';
    const bEdit = document.createElement('button');
    bEdit.className = 'btn';
    bEdit.textContent = '编辑';
    bEdit.onclick = () => openCopyItemEdit(t, it);
    const bDel = document.createElement('button');
    bDel.className = 'btn';
    bDel.textContent = '删除';
    bDel.onclick = () => deleteCopyItem(t, it);
    ops.append(bEdit, bDel);

    row.append(radio, main, ops);
    box.appendChild(row);
  });
}
async function selectCopyItem(key, id) {
  try {
    const j = await postJSON('/api/copy_prompts/' + key + '/select', { id });
    CP.types = j.items || CP.types;
    renderCopyPrompts();
    updateCopyTypeHint();
    toast('已切换为生成时使用的提示词');
  } catch (e) {
    toast(e.message, true);
    renderCopyPrompts();
  }
}
async function deleteCopyItem(t, it) {
  const ok = await askConfirm('删除提示词', '确定删除「' + it.name + '」吗？删除后不可恢复。', '删除');
  if (!ok) return;
  try {
    const j = await postJSON('/api/copy_prompts/' + t.key + '/items/' + it.id + '/delete', {});
    CP.types = j.items || CP.types;
    renderCopyPrompts();
    updateCopyTypeHint();
    toast('已删除');
  } catch (e) {
    toast(e.message, true);
  }
}
function openCopyItemEdit(t, it) {
  CP.editing = { key: t.key, id: it ? it.id : null };
  $('#cpEditTitle').textContent = it ? '编辑提示词（' + t.label + '）' : '新增提示词（' + t.label + '）';
  $('#cpEditName').value = it ? it.name : '';
  $('#cpEditText').value = it ? it.text : '';
  setStatus('#cpEditStatus', '');
  $('#cpEditModal').classList.add('open');
}
function closeCopyItemEdit() { $('#cpEditModal').classList.remove('open'); CP.editing = null; }
async function saveCopyItemEdit() {
  if (!CP.editing) return;
  const name = $('#cpEditName').value.trim() || '提示词';
  const text = $('#cpEditText').value.trim();
  if (!text) { setStatus('#cpEditStatus', '提示词内容不能为空', 'err'); return; }
  const { key, id } = CP.editing;
  try {
    const j = id
      ? await postJSON('/api/copy_prompts/' + key + '/items/' + id, { name, text })
      : await postJSON('/api/copy_prompts/' + key + '/items', { name, text });
    CP.types = j.items || CP.types;
    closeCopyItemEdit();
    renderCopyPrompts();
    updateCopyTypeHint();
    toast(j.message || '已保存');
  } catch (e) {
    setStatus('#cpEditStatus', e.message, 'err');
  }
}
let CP_TYPE_EDIT_KEY = '';
function openCopyTypeModal(t) {
  CP_TYPE_EDIT_KEY = t && t.key ? t.key : '';
  $('#cpTypeName').value = t ? t.label : '';
  $('#cpTypeGuide').value = t ? (t.guide || '') : '';
  $('#cpTypeTitle').textContent = t ? '编辑文案类型' : '新增文案类型';
  $('#cpTypeOk').textContent = t ? '保存' : '新增';
  setStatus('#cpTypeStatus', '');
  $('#cpTypeModal').classList.add('open');
}
async function deleteCopyType(t) {
  const ok = await askConfirm('删除文案类型', '确定删除「' + t.label + '」及其下所有提示词吗？删除后不可恢复。', '删除');
  if (!ok) return;
  try {
    const j = await api('/api/copy_prompts/type/' + t.key, { method: 'DELETE' });
    CP.types = j.items || CP.types;
    if (CP.current === t.key) CP.current = '';
    renderCopyPrompts();
    loadCopyTypeOptions();
    toast(j.message || '已删除');
  } catch (e) {
    toast(e.message, true);
  }
}
async function saveCopyType() {
  const label = $('#cpTypeName').value.trim();
  if (!label) { setStatus('#cpTypeStatus', '请填写文案类型名称', 'err'); return; }
  const body = { label, guide: $('#cpTypeGuide').value.trim() };
  try {
    let j;
    if (CP_TYPE_EDIT_KEY) {
      j = await postJSON('/api/copy_prompts/type/' + CP_TYPE_EDIT_KEY + '/edit', body);
    } else {
      j = await postJSON('/api/copy_prompts/type', body);
      CP.current = (j.items[j.items.length - 1] || {}).key || CP.current;
    }
    CP.types = j.items || CP.types;
    CP_TYPE_EDIT_KEY = '';
    $('#cpTypeModal').classList.remove('open');
    renderCopyPrompts();
    loadCopyTypeOptions();
    toast(j.message || '已新增');
  } catch (e) {
    setStatus('#cpTypeStatus', e.message, 'err');
  }
}
$('#cpBtnAddType').onclick = openCopyTypeModal;
$('#cpTypeClose').onclick = $('#cpTypeCancel').onclick = () => $('#cpTypeModal').classList.remove('open');
$('#cpTypeOk').onclick = saveCopyType;
$('#cpBtnAddItem').onclick = () => {
  const t = CP.types.find(x => x.key === CP.current);
  if (t) openCopyItemEdit(t, null);
};
$('#cpEditClose').onclick = $('#cpEditCancel').onclick = closeCopyItemEdit;
$('#cpEditOk').onclick = saveCopyItemEdit;


/* ---------------------------------------------- ① 基础授权（豆包 / 图片模型 / AI 大模型） */
function authBadge(sel, ok, text) {
  const el = $(sel); if (!el) return;
  el.textContent = text;
  el.className = 'auth-st ' + (ok ? 'ok' : 'no');
}

async function loadBasicAuth() {
  try {
    const j = await api('/api/authz/status');
    // 豆包
    const db = !!j.doubao;
    setStatus('#doubaoAuthStatus', db ? '✅ 豆包已登录（登录状态已保存）' : '⚠️ 尚未登录豆包', db ? 'ok' : 'err');
    authBadge('#doubaoBadge', db, db ? '✓ 已授权' : '未授权');
    // 图片模型
    const img = j.image || {};
    authBadge('#imageBadge', !!j.image_ready, img.tested ? '✓ 测试通过' : '待测试');
    if (img.base_url) $('#azImgBase').value = img.base_url || '';
    if (img.model) $('#azImgModel').value = img.model || '';
    if (img.method) $('#azImgMethod').value = img.method || 'POST';
    $('#azImgSaved').textContent = img.at ? ('上次测试：' + img.at) : '';
    if (!$('#azImgKey').value) $('#azImgKey').placeholder = img.api_key_set
      ? ('已保存 ' + (img.api_key_masked || '') + '（留空沿用）') : 'sk-…';
    // AI 大模型
    authBadge('#llmBadge', !!j.llm_ready, (j.llms || []).length
      ? ((j.llm_ready ? '✓ ' : '') + (j.llms || []).length + ' 个接口') : '未配置');
    renderLlmList(j.llms || []);
    // 顶部总览
    const ready = db && j.image_ready && j.llm_ready;
    const any = db || j.image_ready || j.llm_ready;
    const ov = $('#authOverall');
    if (ov) {
      ov.textContent = ready ? '全部授权就绪' : (any ? '部分授权已配置' : '尚未配置授权');
      ov.className = 'badge' + (ready ? ' all-ok' : '');
    }
  } catch (e) { setStatus('#doubaoAuthStatus', '❌ ' + e.message, 'err'); }
  loadImageDir();
}

/* 抖音图文图片存储位置：读取与保存（保存时后端会迁移旧图片） */
async function loadImageDir() {
  const input = $('#imageDirInput'); if (!input) return;
  try {
    const j = await api('/api/image_dir');
    input.value = j.image_dir || '';
  } catch (e) { setStatus('#imageDirStatus', '❌ ' + e.message, 'err'); }
}

$('#btnSaveImageDir') && ($('#btnSaveImageDir').onclick = async () => {
  const btn = $('#btnSaveImageDir'), input = $('#imageDirInput');
  const dir = (input.value || '').trim();
  if (!dir) { setStatus('#imageDirStatus', '❌ 请填写存储目录', 'err'); return; }
  btn.disabled = true;
  setStatus('#imageDirStatus', '保存中…', '');
  try {
    const j = await postJSON('/api/image_dir', { image_dir: dir });
    input.value = j.image_dir || dir;
    setStatus('#imageDirStatus', '✅ ' + (j.message || '已保存'), 'ok');
  } catch (e) {
    setStatus('#imageDirStatus', '❌ ' + e.message, 'err');
  } finally {
    btn.disabled = false;
  }
});

function renderLlmList(llms) {
  const box = $('#llmList'); if (!box) return;
  if (!llms.length) { box.innerHTML = '<div class="muted" style="padding:6px 2px">还没有添加大模型接口，请在下方填写并测试。</div>'; return; }
  box.innerHTML = llms.map(c => `
    <div class="llm-item ${c.tested ? 'ok' : ''}">
      <div class="llm-main">
        <b>${esc(c.name || c.model || '未命名接口')}</b>
        <span class="llm-meta">${esc(c.model || '')} · ${esc(c.base_url || '')}</span>
        <span class="llm-key">KEY ${esc(c.api_key_masked || '未保存')}</span>
        ${c.tested ? '<span class="llm-tag">✓ 通过</span>' : '<span class="llm-tag no">未通过</span>'}
        ${c.at ? `<span class="llm-at">${esc(c.at)}</span>` : ''}
      </div>
      <div class="llm-ops">
        <button class="btn small" data-llm-edit="${esc(c.id)}">修改</button>
        <button class="btn small ghost" data-llm-del="${esc(c.id)}">删除</button>
      </div>
    </div>`).join('');
  box.querySelectorAll('[data-llm-edit]').forEach(b => b.onclick = () => {
    const c = llms.find(x => x.id === b.dataset.llmEdit); if (!c) return;
    $('#azLlmId').value = c.id; $('#azLlmName').value = c.name || '';
    $('#azLlmBase').value = c.base_url || ''; $('#azLlmModel').value = c.model || '';
    $('#azLlmKey').placeholder = c.api_key_masked ? ('已保存 ' + c.api_key_masked + '（留空沿用）') : 'sk-…';
    $('#azLlmKey').value = '';
    $('#llmAddTitle').textContent = '✎ 修改大模型接口（' + (c.name || c.model || c.id) + '）';
    $('#llmAddBox').open = true;
    $('#llmAddBox').scrollIntoView({ behavior: 'smooth', block: 'center' });
  });
  box.querySelectorAll('[data-llm-del]').forEach(b => b.onclick = async () => {
    if (!confirm('确定删除这个大模型接口吗？')) return;
    try {
      const j = await postJSON('/api/authz/llm_clear', { id: b.dataset.llmDel });
      toast('已删除');
      const pub = j.public || {};
      const n = (pub.llms || []).length;
      authBadge('#llmBadge', !!pub.llm_ready, n ? ((pub.llm_ready ? '✓ ' : '') + n + ' 个接口') : '未配置');
      renderLlmList(pub.llms || []);
    } catch (e) { toast(e.message, true); }
  });
}

$('#btnDoubaoCheck').onclick = async () => {
  const btn = $('#btnDoubaoCheck'), old = btn.textContent;
  btn.disabled = true; btn.textContent = '检测中…';
  setStatus('#doubaoAuthStatus', '正在检测豆包登录状态…');
  try {
    const j = await api('/api/doubao/authorized');
    setStatus('#doubaoAuthStatus', j.message || '', j.authorized ? 'ok' : '');
    authBadge('#doubaoBadge', !!j.authorized, j.authorized ? '✓ 已授权' : '未授权');
    if (j.authorized) toast('豆包已登录，登录状态已保存');
  } catch (e) { setStatus('#doubaoAuthStatus', '❌ ' + e.message, 'err'); }
  finally { btn.disabled = false; btn.textContent = old; }
};

$('#btnDoubaoLogin').onclick = async () => {
  try {
    const j = await postJSON('/api/doubao/login', {});
    setStatus('#doubaoAuthStatus', j.message || '', j.authorized ? 'ok' : '');
    toast(j.message || '已打开豆包');
    if (j.authorized) authBadge('#doubaoBadge', true, '✓ 已授权');
  } catch (e) { setStatus('#doubaoAuthStatus', '❌ ' + e.message, 'err'); }
};

$('#btnImgTest').onclick = async () => {
  const btn = $('#btnImgTest'), old = btn.textContent;
  btn.disabled = true; btn.textContent = '测试中…';
  setStatus('#imgAuthStatus', '正在连接图片模型…');
  try {
    const j = await postJSON('/api/authz/image_test', { image: {
      api_key: $('#azImgKey').value.trim(),
      base_url: $('#azImgBase').value.trim(),
      model: $('#azImgModel').value.trim(),
      method: $('#azImgMethod').value,
    }});
    if (j.ok) {
      setStatus('#imgAuthStatus', '✅ ' + (j.note || '测试通过，已保存') , 'ok');
      authBadge('#imageBadge', true, '✓ 测试通过');
      toast('图片模型测试通过，已保存');
      $('#azImgKey').value = '';
      await loadBasicAuth();
    } else {
      setStatus('#imgAuthStatus', '❌ ' + (j.error || '测试失败'), 'err');
      authBadge('#imageBadge', false, '未通过');
    }
  } catch (e) { setStatus('#imgAuthStatus', '❌ ' + e.message, 'err'); }
  finally { btn.disabled = false; btn.textContent = old; }
};

$('#btnLlmTest').onclick = async () => {
  const btn = $('#btnLlmTest'), old = btn.textContent;
  btn.disabled = true; btn.textContent = '测试中…';
  setStatus('#llmAuthStatus', '正在请求大模型…');
  try {
    const j = await postJSON('/api/authz/llm_test', { llm: {
      id: $('#azLlmId').value.trim(),
      name: $('#azLlmName').value.trim(),
      api_key: $('#azLlmKey').value.trim(),
      base_url: $('#azLlmBase').value.trim(),
      model: $('#azLlmModel').value.trim(),
    }});
    if (j.ok) {
      setStatus('#llmAuthStatus', '✅ ' + (j.note || '测试通过'), 'ok');
      toast('大模型接口已保存并生效');
      $('#azLlmId').value = ''; $('#azLlmKey').value = '';
      $('#llmAddTitle').textContent = '＋ 添加 / 修改大模型接口';
      await loadBasicAuth();
    } else {
      setStatus('#llmAuthStatus', '❌ ' + (j.error || '测试失败'), 'err');
    }
  } catch (e) { setStatus('#llmAuthStatus', '❌ ' + e.message, 'err'); }
  finally { btn.disabled = false; btn.textContent = old; }
};

$('#btnLlmReset').onclick = () => {
  ['azLlmId','azLlmName','azLlmKey','azLlmBase','azLlmModel'].forEach(id => { const el = $('#' + id); if (el) el.value = ''; });
  $('#azLlmKey').placeholder = 'sk-…';
  $('#llmAddTitle').textContent = '＋ 添加 / 修改大模型接口';
  setStatus('#llmAuthStatus', '');
};

// 授权状态只在进入授权页 / 页面打开时读取一次，不再定时轮询
loadBasicAuth();

/* ---------------------------------------------- ② 选题清单 */
const drop = $('#drop'), libFile = $('#libFile');
drop.onclick = () => libFile.click();
['dragenter', 'dragover'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add('over'); }));
['dragleave', 'drop'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove('over'); }));
drop.addEventListener('drop', e => {
  if (e.dataTransfer.files.length) uploadLib(e.dataTransfer.files);
});
libFile.onchange = () => { if (libFile.files.length) uploadLib(libFile.files); };

async function uploadLib(files) {
  const fd = new FormData();
  for (const f of files) fd.append('files', f);
  setStatus('#libStatus', '解析中…');
  try {
    const j = await api('/api/library/upload', { method: 'POST', body: fd });
    STATE.library = j.library || STATE.library;
    STATE.usedNos = [];
    setStatus('#libStatus', '✅ ' + j.message, 'ok');
    toast(j.message);
    renderTopics(); renderKeywords(); renderRules();
  } catch (e) { setStatus('#libStatus', '❌ ' + e.message, 'err'); toast(e.message, true); }
  libFile.value = '';
}

/* 选题清单：表头字段筛选（单选/多选可切换）+ 多选确认 + 分享 */
const TOPIC_SEL = new Set();   // 已勾选的选题序号
const TF_FIELDS = [
  { key: 'group', label: '组别', get: t => String(t.group || '') },
  { key: 'structure', label: '结构', get: t => String(t.structure || '') },
  { key: 'format', label: '形式/CTA', get: t => String(t.format || t.cta || '') },
];
const TF_PENDING = {};   // 输入框中正在编辑的文字（未确认）
const TF_APPLIED = {};   // 点击确认或回车后生效的文字
let TF_APPLIED_Q = '';   // 生效的关键词
TF_FIELDS.forEach(f => {
  TF_PENDING[f.key] = '';
  TF_APPLIED[f.key] = [];
});

/* 导入日期筛选：TF_DATE 为 {from, to}（YYYY-MM-DD，闭区间）；null 表示不限 */
let TF_DATE = null;

function ymd(d) {
  const z = n => String(n).padStart(2, '0');
  return d.getFullYear() + '-' + z(d.getMonth() + 1) + '-' + z(d.getDate());
}
function dateRangeOf(key) {
  const today = new Date();
  if (key === 'today') return { from: ymd(today), to: ymd(today) };
  if (key === 'yesterday') {
    const y = new Date(today); y.setDate(y.getDate() - 1);
    return { from: ymd(y), to: ymd(y) };
  }
  const days = parseInt(key, 10);
  const start = new Date(today); start.setDate(start.getDate() - (days - 1));
  return { from: ymd(start), to: ymd(today) };
}

/* 空格分隔多个词，任一词命中即算匹配（OR）；字段内不区分大小写 */
function parseTerms(s) {
  return String(s || '').trim().toLowerCase().split(/\s+/).filter(Boolean);
}

function topicMatch(t) {
  if (TF_DATE) {
    // 导入时间为「YYYY-MM-DD HH:MM」，比较时只取日期部分；旧的纯日期记录也兼容
    const d = (t.imported_at || '').slice(0, 10);
    if (!d || d < TF_DATE.from || d > TF_DATE.to) return false;
  }
  for (const f of TF_FIELDS) {
    const terms = TF_APPLIED[f.key];
    if (!terms.length) continue;
    const val = f.get(t).toLowerCase();
    if (!terms.some(w => val.includes(w))) return false;
  }
  if (TF_APPLIED_Q) {
    const hay = [t.no, t.theme, t.dy_title, t.sph_title, t.keywords, t.pain_points || t.pain].join(' ').toLowerCase();
    if (!hay.includes(TF_APPLIED_Q)) return false;
  }
  return true;
}

function renderTopicFilterPanel() {
  const panel = $('#topicFilterPanel');
  // 输入框只在首次渲染时创建，之后刷新结果不重建，避免打断用户输入
  if (!panel.dataset.ready) {
    panel.innerHTML = TF_FIELDS.map(f => `
      <label class="tf-field">
        <span class="tf-field-name">${esc(f.label)}</span>
        <input class="tf-input" data-f="${f.key}" placeholder="输入关键词，空格分隔多个，任一命中即可">
      </label>`).join('');
    panel.dataset.ready = '1';
    panel.querySelectorAll('.tf-input').forEach(inp => {
      inp.addEventListener('keydown', (ev) => { if (ev.key === 'Enter') applyTopicFilter(); });
      inp.addEventListener('input', () => { TF_PENDING[inp.dataset.f] = inp.value; });
    });
  }
  panel.querySelectorAll('.tf-input').forEach(inp => { inp.value = TF_PENDING[inp.dataset.f] || ''; });
}

function renderTopics() {
  const tb = $('#topicTable tbody');
  const topics = STATE.library.topics || [];
  const rows = topics.filter(topicMatch);
  $('#libCount').textContent = rows.length === topics.length ? topics.length + ' 条' : rows.length + ' / ' + topics.length + ' 条';
  renderTopicFilterPanel();
  tb.innerHTML = '';
  rows.forEach(t => {
    const tr = document.createElement('tr');
    tr.title = '双击编辑此选题';
    tr.innerHTML = `
      <td><input type="checkbox" class="topic-check topic-pick" ${TOPIC_SEL.has(Number(t.no)) ? 'checked' : ''} title="勾选后可多选"></td>
      <td>${esc(t.no)}</td>
      <td>${esc(t.group || '')}</td>
      <td>${esc(t.theme || '')}</td>
      <td>${esc(t.dy_title || '')}</td>
      <td>${esc(t.sph_title || '')}</td>
      <td>${esc(t.keywords || '')}</td>
      <td>${esc(t.structure || '')}</td>
      <td>${esc(t.format || t.cta || '')}</td>
      <td>${esc(t.pain_points || t.pain || '')}</td>
      <td>${esc(t.imported_at || '未知')}</td>
      <td><button class="del-x" title="删除此行">✕</button></td>`;
    tr.ondblclick = (ev) => {
      if (ev.target.closest('.del-x') || ev.target.closest('.topic-pick')) return;
      openTopicEdit(t);
    };
    tr.querySelector('.del-x').onclick = () => {
      STATE.library.topics.splice(STATE.library.topics.indexOf(t), 1);
      TOPIC_SEL.delete(Number(t.no));
      renderTopics();
    };
    tr.querySelector('.topic-pick').onchange = (ev) => {
      if (ev.target.checked) TOPIC_SEL.add(Number(t.no)); else TOPIC_SEL.delete(Number(t.no));
      syncTopicSelection(rows);
    };
    tb.appendChild(tr);
  });
  syncTopicSelection(rows);
}

function syncTopicSelection(rows) {
  $('#topicFilterInfo').textContent = '已勾选 ' + TOPIC_SEL.size + ' 条';
  const all = $('#topicSelAll');
  const n = rows.filter(t => TOPIC_SEL.has(Number(t.no))).length;
  all.checked = rows.length > 0 && n === rows.length;
  all.indeterminate = n > 0 && n < rows.length;
  // 有勾选（含全选）时才显示删除按钮，并显示已选数量
  const del = $('#btnDeleteTopics');
  if (del) {
    del.style.display = TOPIC_SEL.size ? '' : 'none';
    del.textContent = '🗑 删除所选（' + TOPIC_SEL.size + '）';
  }
}

/* 删除勾选的选题：先确认，再保存回选题清单 */
$('#btnDeleteTopics').onclick = async () => {
  const nos = new Set(TOPIC_SEL);
  if (!nos.size) return;
  if (!confirm('确认删除选中的 ' + nos.size + ' 条选题？删除后会保存到选题清单，无法撤销。')) return;
  const before = STATE.library.topics || [];
  const keep = before.filter(t => !nos.has(Number(t.no)));
  try {
    const j = await postJSON('/api/library/topics', { topics: keep });
    STATE.library = j.library;
    TOPIC_SEL.clear();
    renderTopics();
    toast('已删除 ' + (before.length - keep.length) + ' 条选题');
  } catch (e) { toast(e.message, true); }
};
$('#btnConfirmTopic').onclick = () => {
  const list = (STATE.library.topics || []).filter(x => TOPIC_SEL.has(Number(x.no)));
  if (!list.length) { toast('请先勾选至少一条选题', true); return; }
  STATE.topics = list;
  renderGenTopic();
  updateGenGate();
  window.showPage('generate');
  toast('已设为本次选题：' + list.length + ' 条');
};

/* 表头筛选：三个文本框 + 搜索框，点确认或回车才刷新结果 */
function applyTopicFilter() {
  TF_FIELDS.forEach(f => { TF_APPLIED[f.key] = parseTerms(TF_PENDING[f.key]); });
  TF_APPLIED_Q = ($('#topicFilter').value || '').trim().toLowerCase();
  renderTopics();
}

/* 日期快捷按钮：直接设置日期条件并刷新，不需要再点确认 */
document.querySelectorAll('.tf-quick').forEach(btn => {
  btn.addEventListener('click', () => {
    TF_DATE = dateRangeOf(btn.dataset.range);
    $('#topicDate').value = TF_DATE.from === TF_DATE.to ? TF_DATE.from : '';
    applyTopicFilter();
  });
});
$('#topicDate').addEventListener('change', (ev) => {
  const v = ev.target.value;
  TF_DATE = v ? { from: v, to: v } : null;
  applyTopicFilter();
});
$('#btnDateClear').onclick = () => {
  TF_DATE = null;
  $('#topicDate').value = '';
  applyTopicFilter();
};
$('#btnTopicFilter').onclick = applyTopicFilter;
$('#topicFilter').addEventListener('keydown', (ev) => { if (ev.key === 'Enter') applyTopicFilter(); });
$('#btnTopicFilterReset').onclick = () => {
  TF_FIELDS.forEach(f => { TF_PENDING[f.key] = ''; });
  $('#topicFilter').value = '';
  TF_DATE = null;
  $('#topicDate').value = '';
  applyTopicFilter();
};

$('#topicSelAll').onchange = (ev) => {
  const rows = (STATE.library.topics || []).filter(topicMatch);
  rows.forEach(t => { if (ev.target.checked) TOPIC_SEL.add(Number(t.no)); else TOPIC_SEL.delete(Number(t.no)); });
  renderTopics();
};

/* 分享：导出当前筛选结果为可交互 HTML；未勾选时导出全部筛选结果 */
$('#btnShareTopics').onclick = () => {
  const all = (STATE.library.topics || []).filter(topicMatch);
  const picked = all.filter(t => TOPIC_SEL.has(Number(t.no)));
  const list = picked.length ? picked : all;
  if (!list.length) { toast('没有可分享的选题', true); return; }
  const html = buildTopicShareHtml(list);
  const blob = new Blob([html], { type: 'text/html;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = '选题分享_' + Date.now() + '.html';
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  toast('已导出 ' + list.length + ' 条选题');
};

function buildTopicShareHtml(list) {
  const cols = [['no', '#'], ['group', '组别'], ['theme', '主题'], ['dy_title', '抖音标题'], ['sph_title', '视频号标题'], ['keywords', '核心关键词'], ['structure', '结构'], ['format', '形式/CTA']];
  const val = (t, k) => k === 'format' ? (t.format || t.cta || '') : (t[k] || '');
  const rows = list.map(t => '<tr>' + cols.map(([k]) => '<td>' + esc(val(t, k)) + '</td>').join('') + '</tr>').join('');
  const heads = cols.map(([k, label]) => '<th>' + label + '</th>').join('');
  return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>选题清单分享（${list.length} 条）</title>
<style>
body{margin:0;font-family:"Microsoft YaHei",system-ui,sans-serif;background:#fff7f8;color:#2a2a33;}
header{padding:18px 24px;background:#ff7a92;color:#fff;}
header h1{margin:0;font-size:20px;}
header p{margin:4px 0 0;font-size:13px;opacity:.9;}
.wrap{padding:16px 24px;}
.bar{display:flex;gap:10px;align-items:center;margin-bottom:12px;flex-wrap:wrap;}
.bar input{padding:7px 10px;border:1px solid #f0c4cc;border-radius:8px;min-width:240px;}
.bar button{padding:7px 12px;border:none;border-radius:8px;background:#ff7a92;color:#fff;cursor:pointer;}
.tbl{overflow:auto;border:1px solid #f0d6dc;border-radius:10px;background:#fff;}
table{border-collapse:collapse;width:100%;font-size:13px;}
th,td{border-bottom:1px solid #f3e3e7;padding:8px 10px;text-align:left;vertical-align:top;}
th{position:sticky;top:0;background:#ffeef2;cursor:pointer;white-space:nowrap;}
tr:hover td{background:#fff9fa;}
tr.hid{display:none;}
td{min-width:90px;max-width:320px;}
.cnt{font-size:12px;color:#888;}
</style></head><body>
<header><h1>选题清单</h1><p>共 ${list.length} 条 · 点击表头可排序 · 可在搜索框实时筛选</p></header>
<div class="wrap">
<div class="bar"><input id="q" placeholder="搜索主题 / 标题 / 关键词"><span class="cnt" id="cnt"></span></div>
<div class="tbl"><table id="tb"><thead><tr>${heads}</tr></thead><tbody>${rows}</tbody></table></div>
</div>
<script>
(function(){
  var tb=document.getElementById('tb'),q=document.getElementById('q'),cnt=document.getElementById('cnt');
  var total=tb.tBodies[0].rows.length;
  function upd(){var v=q.value.trim().toLowerCase(),n=0;
    Array.prototype.forEach.call(tb.tBodies[0].rows,function(r){
      var ok=!v||r.textContent.toLowerCase().indexOf(v)>-1;r.className=ok?'':'hid';if(ok)n++;});
    cnt.textContent='显示 '+n+' / '+total+' 条';}
  q.addEventListener('input',upd);upd();
  Array.prototype.forEach.call(tb.tHead.rows[0].cells,function(th,i){
    var asc=true;th.addEventListener('click',function(){
      var rows=Array.prototype.slice.call(tb.tBodies[0].rows);
      rows.sort(function(a,b){var x=a.cells[i].textContent,y=b.cells[i].textContent;
        var nx=parseFloat(x),ny=parseFloat(y);
        if(!isNaN(nx)&&!isNaN(ny))return asc?nx-ny:ny-nx;
        return asc?x.localeCompare(y,'zh'):y.localeCompare(x,'zh');});
      asc=!asc;rows.forEach(function(r){tb.tBodies[0].appendChild(r);});});
  });
})();
</script></body></html>`;
}
// 选题编辑弹窗：target 为已有选题对象（修改）；为 null 时表示新增一行
let TOPIC_EDITING = null;

function openTopicEdit(target) {
  TOPIC_EDITING = target || null;
  const t = target || {};
  $('#topicEditTitle').textContent = target ? '编辑选题 #' + (t.no ?? '') : '新增选题';
  $('#teNo').value = target ? (t.no ?? '') : ((STATE.library.topics || []).length + 1);
  $('#teGroup').value = t.group || '';
  $('#teTheme').value = t.theme || '';
  $('#teDy').value = t.dy_title || '';
  $('#teSph').value = t.sph_title || '';
  $('#teKeywords').value = t.keywords || '';
  $('#teStructure').value = t.structure || '';
  $('#teFormat').value = t.format || t.cta || '';
  $('#tePain').value = t.pain_points || t.pain || '';
  setStatus('#topicEditStatus', '');
  $('#topicEditModal').classList.add('open');
}

function closeTopicEdit() {
  $('#topicEditModal').classList.remove('open');
  TOPIC_EDITING = null;
}

$('#topicEditOk').onclick = () => {
  const no = parseInt($('#teNo').value, 10);
  if (!no || no < 1) { setStatus('#topicEditStatus', '序号必须是大于 0 的整数', 'err'); return; }
  const list = STATE.library.topics || (STATE.library.topics = []);
  const dup = list.find(x => Number(x.no) === no && x !== TOPIC_EDITING);
  if (dup) { setStatus('#topicEditStatus', '序号 ' + no + ' 已存在，请换一个', 'err'); return; }
  const data = {
    no,
    group: $('#teGroup').value.trim(),
    theme: $('#teTheme').value.trim(),
    dy_title: $('#teDy').value.trim(),
    sph_title: $('#teSph').value.trim(),
    keywords: $('#teKeywords').value.trim(),
    structure: $('#teStructure').value.trim(),
    format: $('#teFormat').value.trim(),
    pain_points: $('#tePain').value.trim(),
  };
  const isEdit = !!TOPIC_EDITING;
  if (isEdit) {
    Object.assign(TOPIC_EDITING, data);
  } else {
    list.push(data);
  }
  closeTopicEdit();
  renderTopics();
  toast(isEdit ? '已修改，记得点「保存选题」' : '已新增一行，记得点「保存选题」');
};
$('#topicEditCancel').onclick = closeTopicEdit;
$('#topicEditClose').onclick = closeTopicEdit;

$('#btnAddTopic').onclick = () => openTopicEdit(null);
$('#btnSaveTopics').onclick = async () => {
  try {
    const j = await postJSON('/api/library/topics', { topics: STATE.library.topics });
    STATE.library = j.library;
    toast(j.message || '已保存');
  } catch (e) { toast(e.message, true); }
};
$('#btnSaveKw').onclick = async () => {
  try {
    const j = await postJSON('/api/library/keywords', { keywords: STATE.library.keywords });
    STATE.library = j.library; toast(j.message || '已保存');
  } catch (e) { toast(e.message, true); }
};

function renderKeywords() {
  const box = $('#kwTable');
  const kws = STATE.library.keywords || [];
  if (!kws.length) { box.innerHTML = '<p class="muted" style="padding:12px">未解析到关键词</p>'; return; }
  let html = '<table><thead><tr><th style="width:130px">词簇</th><th>关键词</th><th style="width:110px">意图</th><th style="width:230px">建议用法</th></tr></thead><tbody>';
  kws.forEach((k, i) => {
    const words = Array.isArray(k.words) ? k.words.join('、') : (k.words || '');
    html += `<tr data-i="${i}">
      <td><input data-k="cluster" value="${esc(k.cluster || '')}"></td>
      <td><input data-k="words" value="${esc(words)}"></td>
      <td><input data-k="intent" value="${esc(k.intent || '')}"></td>
      <td><input data-k="advice" value="${esc(k.advice || '')}"></td></tr>`;
  });
  html += '</tbody></table>';
  box.innerHTML = html;
  box.querySelectorAll('[data-k]').forEach(inp => {
    inp.oninput = () => {
      const tr = inp.closest('tr'), i = +tr.dataset.i, k = STATE.library.keywords[i];
      const f = inp.dataset.k;
      if (f === 'words') k.words = inp.value.split(/[、，,]/).map(s => s.trim()).filter(Boolean);
      else k[f] = inp.value;
    };
  });
}
function renderRules() {
  const box = $('#rulesBox');
  const rules = STATE.library.rules || [];
  box.innerHTML = rules.length ? rules.map(r => `<div>• ${esc(r)}</div>`).join('') : '<span class="muted">无</span>';
}

/* ---------------------------------------------- ③ 拆解 */
$('#btnAnalyze').onclick = async () => {
  const url = $('#anUrl').value.trim();
  const manual = $('#anText').value;
  if (!url && !manual.trim()) { toast('请填写链接或粘贴视频文案', true); return; }
  $('#btnAnalyze').disabled = true;
  setStatus('#anStatus', '已提交豆包，正在联网分析…');
  try {
    const sub = await postJSON('/api/analyze/link', { url, manual_text: manual, note: $('#anNote').value });
    let j = null;
    for (let i = 0; i < 300; i++) {
      await new Promise(r => setTimeout(r, 2000));
      const s = await api('/api/analyze/job/' + sub.job_id);
      if (s.status === 'done' || s.status === 'ok') { j = s; break; }
      setStatus('#anStatus', (s.stage || '分析中') + '（' + (s.progress || 0) + '%）');
    }
    if (!j) throw new Error('等待豆包分析超时');
    STATE.analysis = j.analysis;
    renderAnalysis(j.analysis);
    updateGenGate();
    $('#anRaw').textContent = (j.analysis && j.analysis._raw) || '';
    $('#anFetched').open = true;
    setStatus('#anStatus', '✅ ' + (j.message || '拆解完成'), 'ok');
    toast('拆解完成');
  } catch (e) { setStatus('#anStatus', '❌ ' + e.message, 'err'); toast(e.message, true); }
  finally { $('#btnAnalyze').disabled = false; }
};

function fld(label, value, key, multi) {
  if (multi) {
    const arr = Array.isArray(value) ? value : String(value || '').split('\n').filter(Boolean);
    return `<label class="fld"><span>${esc(label)}</span><textarea class="listedit" data-ak="${esc(key)}">${esc(arr.join('\n'))}</textarea></label>`;
  }
  return `<label class="fld"><span>${esc(label)}</span><input data-ak="${esc(key)}" value="${esc(typeof value === 'object' ? JSON.stringify(value) : (value == null ? '' : value))}"></label>`;
}
function renderAnalysis(a) {
  $('#anResultCard').style.display = '';
  const box = $('#anResult');
  const S = a.style || {}, D = a.subject_direction || {}, ST = a.structure || {}, SEO = a.seo || {}, T = a.transferable || {};
  let h = '';

  if (a._parse_ok === false) {
    h += `<div class="an-block"><p class="hint">⚠️ 豆包回答未能解析为结构化字段，下方已保留原文，可在「内容概述」中查看并手动整理。</p></div>`;
  }

  // 爆款模型：用户核心诉求——提炼可复用公式，供后续新选题仿写
  if (a.viral_model) {
    h += `<div class="an-block"><h4>可复用的爆款模型 <span class="tag">照此仿写新选题</span></h4>
      <textarea class="listedit" data-ak="viral_model" rows="4">${esc(a.viral_model)}</textarea></div>`;
  }

  h += `<div class="an-block"><h4>内容概述</h4><textarea class="listedit" data-ak="content_summary">${esc(a.content_summary || '')}</textarea></div>`;

  h += `<div class="an-block"><h4>主体风格与方向</h4><div class="fldset">
    ${fld('所属赛道/主题方向', D.domain, 'subject_direction.domain')}
    ${fld('目标人群画像', D.target_audience, 'subject_direction.target_audience')}
    ${fld('打中的痛点', D.pain_point, 'subject_direction.pain_point')}
    ${fld('提供的价值/结论', D.value_point, 'subject_direction.value_point')}
    ${fld('人设与口吻', S.persona, 'style.persona')}
    ${fld('语言风格', S.tone, 'style.tone')}
    ${fld('节奏', S.pacing, 'style.pacing')}
    ${fld('画面风格与拍摄手法', S.visual, 'style.visual')}
    ${fld('字幕/花字风格', S.text_style, 'style.text_style')}
    ${fld('最具辨识度的记忆点', S.distinctive, 'style.distinctive')}
  </div></div>`;

  h += `<div class="an-block"><h4>结构拆解 <span class="tag">钩子/节奏/CTA</span></h4><div class="fldset">
    ${fld('钩子类型', ST.hook_type, 'structure.hook_type')}
    ${fld('前3秒怎么开口/画面', ST.hook_3s, 'structure.hook_3s')}
    ${fld('建议时长', ST.duration, 'structure.duration')}
    ${fld('结尾转化动作', ST.cta, 'structure.cta')}
  </div>
  <div style="margin-top:12px"><span class="muted">分段结构（每行一段，可自由增删）</span>
  <textarea class="listedit" data-ak="structure.beats" rows="8">${esc((ST.beats || []).map(b => `[${b.time || ''}] ${b.content || ''} —— ${b.purpose || ''}`).join('\n'))}</textarea></div></div>`;

  h += `<div class="an-block"><h4>话题标签</h4><textarea class="listedit" data-ak="tags" rows="3">${esc((a.tags || []).join('\n'))}</textarea></div>`;

  h += `<div class="an-block"><h4>关键词与 SEO</h4><div class="fldset">
    ${fld('主关键词', SEO.core_keyword, 'seo.core_keyword')}
    ${fld('标题公式', SEO.title_pattern, 'seo.title_pattern')}
    ${fld('埋词位置建议', SEO.keyword_placement, 'seo.keyword_placement')}
  </div><div style="margin-top:12px">${fld('长尾词（每行一个）', SEO.long_tail, 'seo.long_tail', true)}</div></div>`;

  h += `<div class="an-block"><h4>可复用模板 <span class="tag">迁移到我们的选题</span>
    <span class="btns inline" style="margin-left:auto">
      <button class="btn small primary" id="btnSaveViral">💾 保存到爆款内容库</button>
    </span></h4>
  <label class="fld"><span>分镜/脚本结构模板</span><textarea class="listedit" data-ak="transferable.structure_template">${esc(T.structure_template || '')}</textarea></label>
  <div class="fldset">${fld('开头句式', T.hook_templates, 'transferable.hook_templates', true)}
  ${fld('CTA 句式', T.cta_templates, 'transferable.cta_templates', true)}
  ${fld('不可照抄的部分', T.do_not_copy, 'transferable.do_not_copy', true)}</div></div>`;

  h += `<div class="an-block"><h4>风险提示</h4><textarea class="listedit" data-ak="risks" rows="3">${esc((a.risks || []).join('\n'))}</textarea></div>`;

  box.innerHTML = h;
  bindAnalysisInputs();
  const sv = $('#btnSaveViral');
  if (sv) sv.onclick = () => saveCurrentAnalysisToViral();
}
async function saveCurrentAnalysisToViral() {
  if (!STATE.analysis) { toast('请先完成拆解分析', true); return; }
  const btn = $('#btnSaveViral');
  if (btn) { btn.disabled = true; btn.textContent = '保存中…'; }
  try {
    const r = await postJSON('/api/viral/save', {
      analysis: STATE.analysis,
      name: (STATE.analysis.viral_model || STATE.analysis.content_summary || '').slice(0, 40),
      source_url: (STATE.analysis._source_video || {}).url || '',
    });
    toast(r.message || '已保存');
    STATE.viralReplaceId = r.item && r.item.id;
    if (btn) { btn.textContent = '已保存 ✓'; }
  } catch (e) {
    toast('保存失败：' + e.message, true);
    if (btn) { btn.textContent = '💾 保存到爆款内容库'; }
  } finally {
    if (btn) btn.disabled = false;
  }
}
function bindAnalysisInputs() {
  $$('#anResult [data-ak]').forEach(el => {
    el.oninput = () => {
      if (!STATE.analysis) return;
      const path = el.dataset.ak.split('.');
      let obj = STATE.analysis;
      for (let i = 0; i < path.length - 1; i++) {
        if (obj[path[i]] == null) obj[path[i]] = {};
        obj = obj[path[i]];
      }
      const last = path[path.length - 1];
      if (el.tagName === 'TEXTAREA') {
        const raw = el.value;
        if (last === 'beats') {
          obj[last] = raw.split('\n').filter(Boolean).map(l => {
            const m = l.match(/^\[(.*?)\]\s*(.*?)(?:\s*——\s*(.*))?$/);
            return m ? { time: m[1], content: m[2], purpose: m[3] || '' } : { time: '', content: l, purpose: '' };
          });
        } else {
          obj[last] = raw.split('\n').map(s => s.trim()).filter(Boolean);
        }
      } else {
        obj[last] = el.value;
      }
    };
  });
}
$('#btnReAnalyze').onclick = async () => {
  if (!STATE.analysis) return;
  const v = $('#anVideoInfo') ? $('#anVideoInfo').value : '';
  setStatus('#anStatus', '按修改后的拆解重新生成中…');
  try {
    const j = await postJSON('/api/analyze/link', {
      url: (STATE.analysis._source_video || {}).url || '',
      manual_text: (STATE.analysis._source_video || {}).manual_text || '',
      note: '以下是人工修正后的拆解结构，请据此重新输出更准确的分析：\n' + JSON.stringify(stripPriv(STATE.analysis))
    });
    STATE.analysis = j.analysis; renderAnalysis(j.analysis);
    setStatus('#anStatus', '✅ 已重新分析', 'ok');
  } catch (e) { setStatus('#anStatus', '❌ ' + e.message, 'err'); }
};
function stripPriv(o) { const r = {}; for (const k in o) if (!k.startsWith('_')) r[k] = o[k]; return r; }
$('#btnAnalysisToGen').onclick = () => {
  if (!STATE.analysis) { toast('请先做拆解分析', true); return; }
  window.showPage('generate');
  toast('拆解结果已带入生成页');
};

/* ---------------------------------------------- ④ 生成 */
function renderGenTopic() {
  const box = $('#genTopicBox');
  const list = STATE.topics || [];
  if (!list.length) { box.classList.remove('has'); box.innerHTML = '<span class="muted">未选择选题。</span>'; updateGenCountHint(); return; }
  box.classList.add('has');
  box.innerHTML = `<div class="kv"><b>已选 ${list.length} 条选题</b></div>` + list.map(t => `
    <div class="gen-topic-item">
      <div class="t-no">#${esc(t.no)} ${esc(t.group || '')}</div>
      <h4>${esc(t.theme || '')}</h4>
      <div class="kv"><b>抖音标题：</b>${esc(t.dy_title || '')}</div>
      <div class="kv"><b>关键词：</b>${esc(t.keywords || '')}</div>
    </div>`).join('');
  updateGenCountHint();
  updateGenGate();
}

/* 每条选题生成的篇数 = 生成篇数输入值；总文案数 = 选题数 × 每条篇数 */
function genPerTopicCount() {
  let c = parseInt($('#genCount').value, 10);
  if (!c || c < 1) c = 1;
  if (c > 10) c = 10;
  return c;
}
function updateGenCountHint() {
  const hint = $('#genTotalHint');
  if (!hint) return;
  const n = (STATE.topics || []).length;
  hint.textContent = n ? '本次将生成 ' + n + ' 条选题 × ' + genPerTopicCount() + ' 篇 = ' + (n * genPerTopicCount()) + ' 篇文案' : '';
}
$('#btnGoTopics').onclick = () => window.showPage('library');
$('#btnGoViralFromAnalyze').onclick = () => window.showPage('viral');

/* 生成文案按钮门禁：本次选题 + 勾选至少一份公司资料即可点；拆解结果可选，有则用于对齐结构 */
function updateGenGate() {
  const hasTopic = (STATE.topics || []).length > 0;
  const hasMat = (STATE.materialIds || []).length > 0;
  const busy = !!STATE.generating;
  const ready = hasTopic && hasMat;
  const ok = ready && !busy;
  const btn = $('#btnGenerate');
  if (btn) btn.disabled = !ok;
  const miss = [];
  if (!hasTopic) miss.push('本次选题');
  if (!hasMat) miss.push('引用的公司资料');
  const hint = $('#genGateHint');
  if (hint) {
    if (busy) {
      hint.innerHTML = '⏳ 正在生成中，完成后才能再次点击生成';
    } else if (ok) {
      hint.innerHTML = STATE.analysis ? '✅ 已齐备（含拆解结构），可以生成文案' : '✅ 已齐备（未做拆解，按选题与资料生成），可以生成文案';
    } else {
      hint.innerHTML = '生成文案需同时具备：<b>' + miss.map(esc).join('、') + '</b>（还缺 ' + miss.length + ' 项）';
    }
  }
  return ok;
}

async function loadMaterialPicker() {
  const box = $('#matPicker');
  try {
    const j = await api('/api/materials');
    STATE.matItems = j.items || [];
    if (STATE.materialIds === null) STATE.materialIds = STATE.matItems.filter(i => i.enabled).map(i => i.id);
    renderMatPicker();
    updateGenGate();
  } catch (e) { box.innerHTML = '<span class="muted">加载失败</span>'; }
}
function renderMatPicker() {
  const box = $('#matPicker');
  if (!STATE.matItems.length) { box.innerHTML = '<span class="muted">还没有公司资料。可到「公司资料」页添加后，此处即可勾选。</span>'; return; }
  box.innerHTML = STATE.matItems.map(m => `
    <label class="mat-pick ${STATE.materialIds.includes(m.id) ? 'on' : ''}" data-id="${esc(m.id)}">
      <input type="checkbox" ${STATE.materialIds.includes(m.id) ? 'checked' : ''}>
      <div><b>${esc(m.name)}</b><span>${esc(m.category)}${m.file_path ? ' · 📎 文件将上传豆包' : ''}</span></div>
    </label>`).join('');
  box.querySelectorAll('.mat-pick').forEach(el => {
    el.onclick = (ev) => {
      const id = el.dataset.id;
      const cb = el.querySelector('input');
      if (ev.target !== cb) cb.checked = !cb.checked;
      const i = STATE.materialIds.indexOf(id);
      if (cb.checked && i === -1) STATE.materialIds.push(id);
      if (!cb.checked && i > -1) STATE.materialIds.splice(i, 1);
      el.classList.toggle('on', cb.checked);
      updateGenGate();
    };
  });
}
$('#btnGoMaterials').onclick = () => window.showPage('materials');

/* 生成篇数：下拉预设与手填双向联动 */
$('#genCountPreset').onchange = (e) => { $('#genCount').value = e.target.value; };
$('#genCount').oninput = (e) => {
  let v = parseInt(e.target.value, 10);
  if (!isNaN(v) && v >= 1 && v <= 10) {
    const opts = Array.from($('#genCountPreset').options).map(o => o.value);
    $('#genCountPreset').value = opts.includes(String(v)) ? String(v) : '';
  } else {
    $('#genCountPreset').value = '';
  }
  updateGenCountHint();
};
$('#genCountPreset').addEventListener('change', updateGenCountHint);

/* 视频时长：下拉预设与手填双向联动 */
$('#genDurationPreset').onchange = (e) => { $('#genDuration').value = e.target.value; };
$('#genDuration').oninput = (e) => {
  const opts = Array.from($('#genDurationPreset').options).map(o => o.value);
  $('#genDurationPreset').value = opts.includes(String(e.target.value)) ? String(e.target.value) : '';
};

/* 文案类型：从接口加载全部类型（含用户新增），切换时显示该类型当前生效的写作要求 */
let COPY_TYPES = [];
async function loadCopyTypeOptions() {
  try {
    const j = await api('/api/copy_prompts');
    COPY_TYPES = j.items || [];
  } catch (e) {
    COPY_TYPES = [];
  }
  const sel = $('#genCopyType');
  if (!sel) return;
  const prev = sel.value || 'auto';
  sel.innerHTML = '<option value="auto">智能匹配（沿用对标视频）</option>' +
    COPY_TYPES.map(t => '<option value="' + t.key + '">' + t.label + '</option>').join('');
  sel.value = [...sel.options].some(o => o.value === prev) ? prev : 'auto';
  updateCopyTypeHint();
}
function currentCopyGuide(t) {
  const it = (t.items || []).find(x => x.id === t.selected);
  return it ? it.text : t.default;
}
function updateCopyTypeHint() {
  const v = $('#genCopyType').value;
  const hint = $('#copyTypeHint');
  if (!hint) return;
  if (v === 'auto') { hint.textContent = '不额外限定，完全沿用对标视频的结构与节奏。'; return; }
  const t = COPY_TYPES.find(x => x.key === v);
  hint.textContent = t ? currentCopyGuide(t).slice(0, 120) : '';
}
$('#genCopyType').onchange = updateCopyTypeHint;
loadCopyTypeOptions();

$('#btnGenerate').onclick = async () => {
  if (STATE.generating) { toast('文案正在生成中，请稍候', true); return; }
  const topics = STATE.topics || [];
  if (!topics.length) { toast('请先到选题清单勾选选题并确认为本次选题', true); return; }
  if (!(STATE.materialIds || []).length) { toast('请至少勾选一份引用的公司资料', true); return; }
  const count = genPerTopicCount();
  $('#genCount').value = count;
  updateGenCountHint();

  // 上锁：切页返回也不会重置（STATE.generating 常驻，直到全部任务结束）
  STATE.generating = true;
  updateGenGate();
  let durationMin = ($('#genDuration').value || '').trim();
  if (durationMin) {
    const dm = parseFloat(durationMin);
    durationMin = (isNaN(dm) || dm <= 0) ? '' : dm;
  }
  const copyType = $('#genCopyType').value || 'auto';
  const total = topics.length;
  const drafts = [];
  let failed = 0;
  try {
    for (let k = 0; k < total; k++) {
      const t = topics[k];
      $('#genStatus').textContent = '第 ' + (k + 1) + '/' + total + ' 条选题（#' + t.no + '）已提交豆包，正在生成 ' + count + ' 篇…';
      try {
        const j = await postJSON('/api/generate', {
          topic: t,
          analysis: STATE.analysis || {},
          material_ids: STATE.materialIds,
          platform: $('#genPlatform').value,
          opening: ($('#genOpening').value || '').trim(),
          ending: ($('#genEnding').value || '').trim(),
          count: count,
          duration_min: durationMin,
          copy_type: copyType,
        });
        // 轮询任务：豆包回答完成后，后端解析并保存草稿
        let done = null;
        for (let i = 0; i < 300 && !done; i++) {
          await new Promise(r => setTimeout(r, 2000));
          const s = await api('/api/generate/job/' + j.job_id);
          if (s.status === 'done') done = s.draft;
          else $('#genStatus').textContent = '第 ' + (k + 1) + '/' + total + ' 条：' + (s.stage || '生成中') + '（' + (s.progress || 0) + '%）';
        }
        if (!done) throw new Error('等待超时');
        drafts.push(done);
      } catch (e) {
        failed++;
        toast('#' + t.no + ' 生成失败：' + e.message, true);
      }
    }
    if (drafts.length) {
      // 合并所有选题的文案篇：每篇记录来源选题编号，便于区分
      const merged = [];
      drafts.forEach((d, idx) => {
        const vs = (d.result && d.result.versions) || [];
        const src = topics[idx] ? topics[idx].no : (idx + 1);
        vs.forEach(v => merged.push(Object.assign({}, v, { source_no: src })));
      });
      const base = drafts[0];
      STATE.draft = Object.assign({}, base, {
        result: Object.assign({}, base.result || {}, { versions: merged }),
        merged_from: drafts.map(d => d.id || null),
      });
      STATE.activeVersion = 0;
      renderGenResult(STATE.draft);
    }
    $('#genStatus').textContent = '';
    const expect = total * count;
    const got = drafts.reduce((n, d) => n + ((d.result && d.result.versions) || []).length, 0);
    toast('生成完成：' + total + ' 条选题 × ' + count + ' 篇，共 ' + got + ' / ' + expect + ' 篇' + (failed ? '，' + failed + ' 条失败' : ''), failed > 0);
  } catch (e) { $('#genStatus').textContent = ''; toast(e.message, true); }
  finally {
    STATE.generating = false;   // 无论成功失败都解锁
    updateGenGate();
  }
};
$('#btnRegen').onclick = () => $('#btnGenerate').click();

function currentVersions() {
  const r = (STATE.draft && STATE.draft.result) || {};
  let vs = r.versions;
  if (!Array.isArray(vs) || !vs.length) vs = [];
  return vs;
}
function platLabel(p) { return p === 'shipinhao' ? '视频号' : '抖音'; }

function renderGenResult(draft) {
  const r = draft.result || {};
  let versions = currentVersions();
  // 兜底：若后端没给 versions（老草稿），现地进行一次结构归一化
  if (!versions.length && (r.douyin || r.shipinhao)) {
    versions = [];
    ['douyin', 'shipinhao'].forEach(p => {
      const b = r[p];
      if (!b || typeof b !== 'object') return;
      const tags = Array.isArray(b.tags) ? b.tags : String(b.tags || '').split('\n').filter(Boolean);
      versions.push({
        title: b.title || (platLabel(p) + '文案'),
        content: [b.hook_3s, b.script, b.cta].filter(Boolean).join('\n\n'),
        tags: tags.slice(0, 5),
        platform: p,
      });
    });
    r.versions = versions;
  }
  if (STATE.activeVersion >= versions.length) STATE.activeVersion = 0;

  // 标签页
  const tabs = $('#genTabs');
  if (versions.length > 1) {
    tabs.innerHTML = versions.map((v, i) =>
      `<button class="gen-tab ${i === STATE.activeVersion ? 'on' : ''}" data-vi="${i}">${v.source_no ? '#' + esc(String(v.source_no)) + ' ' : ''}第 ${i + 1} 篇<span class="plat">${esc(platLabel(v.platform))}</span></button>`
    ).join('');
    tabs.querySelectorAll('.gen-tab').forEach(b => b.onclick = () => {
      STATE.activeVersion = parseInt(b.dataset.vi, 10);
      renderGenResult(STATE.draft);
      if (typeof renderRewriteResult === 'function') renderRewriteResult();
    });
  } else {
    tabs.innerHTML = '';
  }

  const box = $('#genResult');
  if (!versions.length) {
    box.innerHTML = `<div class="gen-empty"><div class="ge-icon">✍️</div><p>未能解析出文案，请查看任务日志</p></div>`;
    return;
  }
  const v = versions[STATE.activeVersion] || {};
  const tags = Array.isArray(v.tags) ? v.tags.slice(0, 5) : [];
  let tagHtml = tags.map((t, i) => `
    <span class="copy-tag-wrap">
      <input class="copy-tag" data-ti="${i}" value="${esc(t)}" maxlength="24">
      <button class="tag-x" data-ti="${i}" title="删除标签">×</button>
    </span>`).join('');
  box.innerHTML = `
    <div class="copy-meta">第 ${STATE.activeVersion + 1} / ${versions.length} 篇 · ${esc(platLabel(v.platform))}</div>
    <div class="copy-block">
      <div class="cb-label"><span>标题</span></div>
      <input class="copy-title" data-f="title" value="${esc(v.title || '')}" placeholder="输入标题">
    </div>
    <div class="copy-block">
      <div class="cb-label"><span>文案内容</span>
        <span class="cb-tools">
          <button class="cb-tool" id="btnBeautify" title="自动分段并优化排版">✨ 美化排版</button>
          <button class="cb-tool" id="btnClearFmt" title="清除多余空行">整理</button>
        </span>
      </div>
      <textarea class="copy-content" data-f="content" placeholder="文案内容，可自由编辑与排版">${esc(v.content || '')}</textarea>
    </div>
    <div class="copy-block">
      <div class="cb-label"><span>话题标签 <span class="tag-hint">最多 5 个</span></span></div>
      <div class="copy-tags" id="copyTags">
        ${tagHtml}
        <button class="btn-add-tag" id="btnAddTag" ${tags.length >= 5 ? 'disabled' : ''}>+ 添加标签</button>
      </div>
    </div>
    ${r._raw ? `<details class="tips"><summary>查看 AI 原始返回</summary><pre class="pre" style="max-height:260px;overflow:auto;font-size:12px">${esc(r._raw)}</pre></details>` : ''}
  `;
  bindResultInputs();
  if (typeof renderRewriteResult === 'function') renderRewriteResult();
}

function bindResultInputs() {
  const v = () => {
    const vs = currentVersions();
    return vs[STATE.activeVersion] || null;
  };
  // 标题 / 内容
  $$('#genResult [data-f]').forEach(el => {
    el.oninput = () => {
      const cur = v(); if (!cur) return;
      cur[el.dataset.f] = el.value;
    };
  });
  // 标签输入
  $$('#copyTags .copy-tag').forEach(el => {
    el.oninput = () => {
      const cur = v(); if (!cur || !Array.isArray(cur.tags)) return;
      cur.tags[parseInt(el.dataset.ti, 10)] = el.value;
    };
  });
  // 删除标签
  $$('#copyTags .tag-x').forEach(btn => {
    btn.onclick = () => {
      const cur = v(); if (!cur || !Array.isArray(cur.tags)) return;
      cur.tags.splice(parseInt(btn.dataset.ti, 10), 1);
      renderGenResult(STATE.draft);
    };
  });
  // 添加标签
  const addBtn = $('#btnAddTag');
  if (addBtn) addBtn.onclick = () => {
    const cur = v(); if (!cur) return;
    if (!Array.isArray(cur.tags)) cur.tags = [];
    if (cur.tags.length >= 5) return;
    cur.tags.push('');
    renderGenResult(STATE.draft);
    const inputs = $$('#copyTags .copy-tag');
    if (inputs.length) inputs[inputs.length - 1].focus();
  };
  // 美化排版：按空行/句号分段，去掉行首杂符
  const beaut = $('#btnBeautify');
  if (beaut) beaut.onclick = () => {
    const ta = $('#genResult [data-f="content"]');
    const cur = v(); if (!ta || !cur) return;
    let text = ta.value.replace(/\r/g, '');
    text = text.split('\n').map(s => s.trim()).filter(Boolean).join('\n');
    text = text.replace(/([。！？!?；;])\s*(?=[^\n])/g, '$1\n\n')
               .replace(/\n{3,}/g, '\n\n');
    ta.value = text; cur.content = text;
    toast('已美化排版');
  };
  const tidy = $('#btnClearFmt');
  if (tidy) tidy.onclick = () => {
    const ta = $('#genResult [data-f="content"]');
    const cur = v(); if (!ta || !cur) return;
    const text = ta.value.replace(/\r/g, '').split('\n').map(s => s.trim()).filter(Boolean).join('\n');
    ta.value = text; cur.content = text;
    toast('已整理');
  };
}
/* 文案改写图文：把当前篇交给豆包改写成图文笔记版。
   结果单独存到 STATE.draft.rewriteResults[篇索引]，绝不改动原抖音文案 versions[i]。 */
function getRewriteStore() {
  if (!STATE.draft) return null;
  if (!STATE.draft.rewriteResults || typeof STATE.draft.rewriteResults !== 'object') STATE.draft.rewriteResults = {};
  return STATE.draft.rewriteResults;
}
function renderRewriteResult() {
  const card = $('#rewriteResultCard'), box = $('#rewriteResult');
  if (!card || !box) return;
  const store = getRewriteStore();
  const rec = store && store[String(STATE.activeVersion)];
  if (!rec) { card.style.display = 'none'; box.innerHTML = ''; return; }
  card.style.display = '';
  const tags = Array.isArray(rec.tags) ? rec.tags.slice(0, 5) : [];
  box.innerHTML = `
    <div class="copy-meta">由第 ${Number(rec.sourceVersion) + 1} 篇抖音文案改写 · ${esc(rec.at || '')}</div>
    <div class="copy-block">
      <div class="cb-label"><span>图文标题</span></div>
      <input class="rw-title" value="${esc(rec.title || '')}" placeholder="图文笔记标题">
    </div>
    <div class="copy-block">
      <div class="cb-label"><span>图文正文</span></div>
      <textarea class="rw-content" rows="12" placeholder="图文笔记正文">${esc(rec.content || '')}</textarea>
    </div>
    <div class="copy-block">
      <div class="cb-label"><span>话题标签 <span class="tag-hint">最多 5 个</span></span></div>
      <div class="copy-tags">
        ${tags.map((t, i) => `<span class="copy-tag-static">${esc(t)}</span>`).join('')}
      </div>
    </div>`;
  // 编辑实时回写（只写独立的 rewriteResults，不碰 versions）
  const rt = $('.rw-title', box), rc = $('.rw-content', box);
  if (rt) rt.oninput = () => { rec.title = rt.value; };
  if (rc) rc.oninput = () => { rec.content = rc.value; };
}

$('#btnRewriteImage').onclick = async () => {
  const vs = currentVersions();
  const v = vs[STATE.activeVersion];
  if (!v) { toast('请先生成文案', true); return; }
  const btn = $('#btnRewriteImage');
  const oldText = btn.textContent;
  btn.disabled = true;
  let status = $('.rewrite-status');
  if (!status) {
    status = document.createElement('span');
    status.className = 'rewrite-status';
    btn.parentNode.appendChild(status);
  }
  try {
    const j = await postJSON('/api/rewrite/image_note', {
      title: v.title || '',
      content: v.content || '',
      tags: v.tags || [],
      platform: v.platform || 'douyin',
    });
    for (let i = 0; i < 300; i++) {
      await new Promise(r => setTimeout(r, 2000));
      const s = await api('/api/rewrite/job/' + j.job_id);
      if (s.status === 'done') {
        const rr = s.result || {};
        const store = getRewriteStore();
        store[String(STATE.activeVersion)] = {
          title: rr.title || '', content: rr.content || '',
          tags: Array.isArray(rr.tags) ? rr.tags.slice(0, 5) : [],
          platform: v.platform || 'douyin',
          sourceVersion: STATE.activeVersion,
          at: new Date().toLocaleString('zh-CN'),
        };
        renderRewriteResult();
        toast('已生成图文笔记（独立展示，原抖音文案未改动）');
        return;
      }
      status.textContent = '改写中 ' + (s.progress || 0) + '%';
    }
    throw new Error('改写超时');
  } catch (e) {
    toast(e.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = oldText;
    if (status) status.textContent = '';
  }
};

$('#btnClearRewrite').onclick = () => {
  const store = getRewriteStore(); if (!store) return;
  if (!confirm('确定清除当前篇的图文笔记改写结果吗？原抖音文案不受影响。')) return;
  delete store[String(STATE.activeVersion)];
  renderRewriteResult();
  toast('已清除图文笔记');
};

$('#btnExportRewrite').onclick = async () => {
  const store = getRewriteStore();
  const rec = store && store[String(STATE.activeVersion)];
  if (!rec) { toast('当前篇还没有图文笔记改写结果', true); return; }
  try {
    const j = await postJSON('/api/export/rewrite', { rewrite: rec });
    const blob = new Blob([j.content], { type: 'text/markdown;charset=utf-8' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'image_note_' + Date.now() + '.md';
    a.click();
    toast('已导出图文笔记');
  } catch (e) { toast(e.message, true); }
};

$('#btnSaveDraft').onclick = async () => {
  if (!STATE.draft) return;
  try {
    const j = await postJSON('/api/drafts/save', { draft: STATE.draft });
    toast(j.message || '已保存');
    loadDrafts();
  } catch (e) { toast(e.message, true); }
};
$('#btnExport').onclick = async () => {
  if (!STATE.draft) return;
  const r = await fetch('/api/export', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ draft: STATE.draft })
  });
  const blob = await r.blob();
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'douyin_copy_' + Date.now() + '.md';
  a.click();
  toast('已导出');
};

/* ---------------------------------------------- ⑤ 公司资料 */
async function loadMaterials() {
  const j = await api('/api/materials');
  STATE.matItems = j.items || [];
  $('#matCount').textContent = j.total + ' 份（启用 ' + j.enabled + '）';
  const sel = $('#matCat');
  if (!sel.options.length) {
    sel.innerHTML = (j.categories || []).map(c => `<option>${esc(c)}</option>`).join('');
  }
  const list = $('#matList');
  if (!STATE.matItems.length) { list.innerHTML = '<span class="muted">暂无资料</span>'; return; }
  list.innerHTML = STATE.matItems.map(m => `
    <div class="mat-item" data-id="${esc(m.id)}">
      <div class="mi-head">
        <div><b>${esc(m.name)}</b> <span class="mi-cat">${esc(m.category)}</span></div>
        <div class="btns inline">
          <label class="mini"><input type="checkbox" data-act="enable" ${m.enabled ? 'checked' : ''}> 启用</label>
          <button class="btn small" data-act="del">删除</button>
        </div>
      </div>
      <textarea rows="3" data-act="content">${esc(m.content || '')}</textarea>
    </div>`).join('');

  list.querySelectorAll('.mat-item').forEach(el => {
    const id = el.dataset.id;
    const item = STATE.matItems.find(i => i.id === id);
    el.querySelector('[data-act="content"]').oninput = (e) => { item.content = e.target.value; };
    el.querySelector('[data-act="enable"]').onchange = async (e) => {
      item.enabled = e.target.checked;
      await postJSON('/api/materials/' + id, { enabled: e.target.checked });
      toast('已更新');
    };
    el.querySelector('[data-act="del"]').onclick = async () => {
      if (!confirm('删除资料「' + item.name + '」？')) return;
      await api('/api/materials/' + id, { method: 'DELETE' });
      loadMaterials();
    };
  });
}
$('#btnAddMat').onclick = async () => {
  const name = $('#matName').value.trim(), content = $('#matContent').value;
  if (!content.trim()) { toast('内容为空', true); return; }
  try {
    const j = await postJSON('/api/materials', { name, content, category: $('#matCat').value });
    $('#matName').value = ''; $('#matContent').value = '';
    toast(j.message || '已添加'); loadMaterials();
  } catch (e) { toast(e.message, true); }
};
const mDrop = $('#matDrop'), mFile = $('#matFile');
mDrop.onclick = () => mFile.click();
['dragenter', 'dragover'].forEach(ev => mDrop.addEventListener(ev, e => { e.preventDefault(); mDrop.classList.add('over'); }));
['dragleave', 'drop'].forEach(ev => mDrop.addEventListener(ev, e => { e.preventDefault(); mDrop.classList.remove('over'); }));
mDrop.addEventListener('drop', e => { if (e.dataTransfer.files.length) uploadMat(e.dataTransfer.files); });
mFile.onchange = () => { if (mFile.files.length) uploadMat(mFile.files); };
async function uploadMat(files) {
  const fd = new FormData();
  for (const f of files) fd.append('file', f);
  fd.append('category', $('#matCat').value || '其他');
  setStatus('#matStatus', '导入中…');
  try {
    const j = await api('/api/materials/upload', { method: 'POST', body: fd });
    setStatus('#matStatus', '✅ ' + j.message, 'ok'); loadMaterials();
  } catch (e) { setStatus('#matStatus', '❌ ' + e.message, 'err'); }
}

/* ---------------------------------------------- ⑥ 文案库 */
async function loadDrafts() {
  const j = await api('/api/drafts');
  const list = $('#draftList');
  const ds = j.drafts || [];
  if (!ds.length) { list.innerHTML = '<span class="muted">还没有保存的文案</span>'; return; }
  list.innerHTML = ds.map(d => {
    const t = d.topic || {}, r = d.result || {};
    const title = (r.douyin && r.douyin.title) || t.dy_title || '（未命名）';
    return `<div class="draft-item">
      <div><h4>${esc(title)}</h4>
        <div class="muted">#${esc(t.no)} ${esc(t.group || '')} · ${esc(t.theme || '')} · ${esc(d.created_at || '')}</div></div>
      <div class="btns inline">
        <button class="btn small" data-id="${esc(d.id)}" data-act="open">打开编辑</button>
        <button class="btn small" data-id="${esc(d.id)}" data-act="del">删除</button>
      </div></div>`;
  }).join('');
  list.querySelectorAll('[data-act]').forEach(b => b.onclick = async () => {
    const d = ds.find(x => x.id === b.dataset.id);
    if (b.dataset.act === 'open') {
      openDraftEdit(d);
    } else {
      if (!confirm('删除这份文案？')) return;
      await api('/api/drafts/' + d.id, { method: 'DELETE' });
      loadDrafts();
    }
  });
}
$('#btnReloadDrafts').onclick = loadDrafts;

/* ---------------------------------------------- 文案库：编辑弹窗 */
// 当前编辑的草稿（深拷贝一份，保存时整体写回草稿）
const DRAFT_EDIT = { draft: null, active: 0, kind: 'douyin' };

function openDraftEdit(d) {
  DRAFT_EDIT.draft = JSON.parse(JSON.stringify(d));
  DRAFT_EDIT.active = 0;
  DRAFT_EDIT.kind = 'douyin';
  setDraftEditKind('douyin');
  $('#draftEditModal').classList.add('open');
}

function closeDraftEdit() {
  $('#draftEditModal').classList.remove('open');
  DRAFT_EDIT.draft = null;
}

function draftVersions() {
  const r = (DRAFT_EDIT.draft && DRAFT_EDIT.draft.result) || {};
  return Array.isArray(r.versions) ? r.versions : [];
}

function setDraftEditKind(kind) {
  DRAFT_EDIT.kind = kind;
  $$('#draftEditTabs .gen-tab').forEach(b => b.classList.toggle('on', b.dataset.kind === kind));
  renderDraftEditBody();
}

function renderDraftEditBody() {
  const body = $('#draftEditBody');
  if (!DRAFT_EDIT.draft) { body.innerHTML = ''; return; }
  const vs = draftVersions();
  if (!vs.length) { body.innerHTML = '<span class="muted">这份文案没有可编辑的内容</span>'; return; }
  if (DRAFT_EDIT.active >= vs.length) DRAFT_EDIT.active = 0;
  const idx = DRAFT_EDIT.active;
  const v = vs[idx] || {};
  const rw = ((DRAFT_EDIT.draft.rewriteResults) || {})[String(idx)];

  // 多篇时可切换篇数
  const pick = vs.length > 1
    ? `<div class="copy-meta">选择篇数：${vs.map((_, i) =>
        `<button class="gen-tab ${i === idx ? 'on' : ''}" data-dvi="${i}">第 ${i + 1} 篇</button>`).join('')}</div>`
    : '';

  if (DRAFT_EDIT.kind === 'douyin') {
    const tags = Array.isArray(v.tags) ? v.tags.slice(0, 5) : [];
    body.innerHTML = `${pick}
      <div class="copy-block">
        <div class="cb-label"><span>标题</span>${deCopyBtn('title')}</div>
        <input class="de-title" value="${esc(v.title || '')}" placeholder="输入标题">
      </div>
      <div class="copy-block">
        <div class="cb-label"><span>文案内容</span>
          <span class="cb-tools">${deBeautifyBtn()}${deCopyBtn('content')}</span></div>
        <textarea class="de-content copy-content" placeholder="文案内容">${esc(v.content || '')}</textarea>
      </div>
      <div class="copy-block">
        <div class="cb-label"><span>话题标签 <span class="tag-hint">最多 5 个，每行一个</span></span>${deCopyBtn('tags')}</div>
        <textarea class="de-tags" rows="3" placeholder="每行一个标签">${esc(tags.join('\n'))}</textarea>
      </div>`;
  } else {
    // 图文笔记版：没有生成则各字段留空，图片区域保留空位
    const tags = rw && Array.isArray(rw.tags) ? rw.tags.slice(0, 5) : [];
    body.innerHTML = `${pick}
      <div class="copy-block">
        <div class="cb-label"><span>标题</span>
          <span class="cb-tools">
            <button class="btn small" id="btnDeImage" title="生图功能暂未开放">生图</button>
            ${deCopyBtn('title')}
          </span>
        </div>
        <input class="de-title" value="${esc(rw ? rw.title || '' : '')}" placeholder="${rw ? '图文标题' : '尚未生成图文笔记，可在生成页点「文案改写图文」'}" ${rw ? '' : 'disabled'}>
      </div>
      <div class="copy-block">
        <div class="cb-label"><span>图片</span></div>
        <div class="de-images"></div>
      </div>
      <div class="copy-block">
        <div class="cb-label"><span>文案内容</span>
          <span class="cb-tools">${deBeautifyBtn()}${deCopyBtn('content')}</span></div>
        <textarea class="de-content copy-content" placeholder="图文正文" ${rw ? '' : 'disabled'}>${esc(rw ? rw.content || '' : '')}</textarea>
      </div>
      <div class="copy-block">
        <div class="cb-label"><span>话题标签 <span class="tag-hint">最多 5 个，每行一个</span></span>${deCopyBtn('tags')}</div>
        <textarea class="de-tags" rows="3" placeholder="每行一个标签" ${rw ? '' : 'disabled'}>${esc(tags.join('\n'))}</textarea>
      </div>`;
  }

  body.querySelectorAll('[data-dvi]').forEach(b => b.onclick = () => {
    DRAFT_EDIT.active = parseInt(b.dataset.dvi, 10);
    renderDraftEditBody();
  });
  const bi = $('#btnDeImage');
  if (bi) bi.onclick = () => toast('生图功能暂未开放', true);
  body.querySelectorAll('[data-de-copy]').forEach(b => b.onclick = () => deCopy(b.dataset.deCopy));
  const bb = $('#btnDeBeautify');
  if (bb) bb.onclick = () => {
    collectDraftEdit();
    const ta = $('#draftEditBody .de-content');
    if (!ta) return;
    ta.value = beautifyText(ta.value);
    collectDraftEdit();
    toast('已美化排版');
  };
}

/* 复制 / 美化：弹窗字段用的共用工具 */
function deCopyBtn(field) {
  return `<button class="cb-tool" data-de-copy="${field}" title="复制">📋 复制</button>`;
}
function deBeautifyBtn() {
  return `<button class="cb-tool" id="btnDeBeautify" title="自动分段并优化排版">✨ 美化排版</button>`;
}
// 与生成页「美化排版」规则一致：去行首尾空白、按句末标点分段、压缩多余空行
function beautifyText(raw) {
  let text = String(raw || '').replace(/\r/g, '');
  text = text.split('\n').map(s => s.trim()).filter(Boolean).join('\n');
  text = text.replace(/([。！？!?；;])\s*(?=[^\n])/g, '$1\n\n').replace(/\n{3,}/g, '\n\n');
  return text;
}
async function deCopy(field) {
  collectDraftEdit();
  const body = $('#draftEditBody');
  const el = field === 'title' ? $('.de-title', body)
           : field === 'content' ? $('.de-content', body)
           : $('.de-tags', body);
  if (!el) return;
  let text = el.value;
  // 标签按空白/换行拼成一行，便于直接粘贴到发布页
  if (field === 'tags') text = text.split('\n').map(s => s.trim()).filter(Boolean).map(s => s.startsWith('#') ? s : '#' + s).join(' ');
  if (!text.trim()) { toast('没有可复制的内容', true); return; }
  const btn = document.querySelector(`#draftEditBody [data-de-copy="${field}"]`);
  console.log('[deCopy] field=%s len=%d btn=%s', field, text.length, !!btn);
  // 先用同步方式复制（execCommand 在 QtWebEngine 中最稳定），失败再尝试 clipboard API
  let ok = false;
  const ta = document.createElement('textarea');
  ta.value = text; ta.setAttribute('readonly', '');
  ta.style.position = 'fixed'; ta.style.top = '0'; ta.style.left = '0'; ta.style.opacity = '0';
  document.body.appendChild(ta);
  ta.focus(); ta.select(); ta.setSelectionRange(0, text.length);
  try { ok = document.execCommand('copy'); } catch (e) { console.log('[deCopy] execCommand error', e); }
  ta.remove();
  console.log('[deCopy] execCommand ok=%s', ok);
  if (!ok && navigator.clipboard) {
    try {
      // 超时保护：clipboard API 在部分内嵌环境里会一直挂起不返回
      await Promise.race([
        navigator.clipboard.writeText(text),
        new Promise((_, rej) => setTimeout(() => rej(new Error('timeout')), 1500)),
      ]);
      ok = true;
    } catch (e) { console.log('[deCopy] clipboard error', e && e.message); }
  }
  if (!ok) { toast('复制失败，请手动选中复制', true); return; }
  // 成功反馈：按钮文字变成「已复制」，约 1 秒后恢复
  if (btn) {
    btn.textContent = '✅ 已复制';
    clearTimeout(btn._tm);
    btn._tm = setTimeout(() => { btn.textContent = '📋 复制'; }, 1000);
  } else {
    toast('已复制');
  }
}

// 编辑内容实时写回到弹窗内的草稿副本
function collectDraftEdit() {
  const d = DRAFT_EDIT.draft;
  if (!d) return;
  const idx = DRAFT_EDIT.active;
  const body = $('#draftEditBody');
  const titleEl = $('.de-title', body), contentEl = $('.de-content', body), tagsEl = $('.de-tags', body);
  if (!titleEl || !contentEl || !tagsEl) return;
  const tags = tagsEl.value.split('\n').map(s => s.trim()).filter(Boolean).slice(0, 5);
  if (DRAFT_EDIT.kind === 'douyin') {
    const vs = draftVersions();
    if (vs[idx]) Object.assign(vs[idx], { title: titleEl.value, content: contentEl.value, tags });
  } else {
    const store = d.rewriteResults || {};
    const rec = store[String(idx)];
    if (rec) Object.assign(rec, { title: titleEl.value, content: contentEl.value, tags });
  }
}

$('#draftEditBody').addEventListener('input', collectDraftEdit);
$('#draftEditTabs').querySelectorAll('.gen-tab').forEach(b => b.onclick = () => {
  collectDraftEdit();
  setDraftEditKind(b.dataset.kind);
});
$('#draftEditClose').onclick = closeDraftEdit;
$('#btnDraftEditCancel').onclick = closeDraftEdit;
$('#btnDraftEditSave').onclick = async () => {
  if (!DRAFT_EDIT.draft) return;
  collectDraftEdit();
  try {
    await postJSON('/api/drafts/save', { draft: DRAFT_EDIT.draft });
    toast('已保存');
    closeDraftEdit();
    loadDrafts();
  } catch (e) { toast(e.message, true); }
};

/* ---------------------------------------------- ③ 热点与选题创作 */
const HOT_PERIODS = [
  ['half_year', '近半年'], ['three_months', '近3个月'], ['month', '本月'], ['now', '当下'],
];
const HOT_KINDS = { current: '当前热点', cross_border: '跨境相关热点' };
// kind 取值：'current' | 'cross_border' | 'industry:<行业ID>'
const HOT_STATE = { data: null, kind: 'current', period: 'now', selected: [], matItems: [] };

// 把 kind 映射到具体的四时效数据对象；找不到返回 null
function hotBlockOf(kind) {
  const d = HOT_STATE.data;
  if (!d) return null;
  if (kind === 'current' || kind === 'cross_border') return d[kind] || null;
  if (kind.startsWith('industry:')) {
    const iid = kind.slice('industry:'.length);
    const ind = (d.industries || []).find(x => x.id === iid);
    return ind ? ind.periods : null;
  }
  return null;
}

function heatBadge(heat) {
  const h = String(heat || '').trim();
  if (!h) return '';
  let cls = 'heat-low';
  if (/高|hot|high/i.test(h)) cls = 'heat-high';
  else if (/中|mid|medium/i.test(h)) cls = 'heat-mid';
  return `<span class="heat-badge ${cls}">🔥 ${esc(h)}</span>`;
}

async function loadHotspots() {
  try {
    const j = await api('/api/hotspots');
    HOT_STATE.data = j.hotspots || HOT_STATE.data;
    if (HOT_STATE.data && HOT_STATE.data.updated_at) {
      const el = $('#hotUpdated');
      if (el) el.textContent = '更新于 ' + HOT_STATE.data.updated_at;
    }
    renderHotIndustryTabs();
    syncCrossBorderTab();
    syncHotTabs();
    renderHotList();
  } catch (e) { setStatus('#hotStatus', '❌ ' + e.message, 'err'); }
}

// 热点标识：kind|period|title。用标题而非下标，热点增删后选中状态不会错位。
function hotKeyOf(kind, period, h) {
  return kind + '|' + period + '|' + (h.title || '');
}

// 已隐藏的热点（删除记录）
function isHotRemoved(key) {
  const rm = (HOT_STATE.data && HOT_STATE.data.removed) || [];
  return rm.indexOf(key) >= 0;
}

function renderHotIndustryTabs() {
  const box = $('#hotIndustryTabs');
  if (!box) return;
  const inds = (HOT_STATE.data && HOT_STATE.data.industries) || [];
  box.innerHTML = inds.map(ind =>
    `<button data-kind="industry:${esc(ind.id)}" data-iid="${esc(ind.id)}" class="ind-tab ${HOT_STATE.kind === 'industry:' + ind.id ? 'on' : ''}"
       title="${esc(ind.requirement || '')}">${esc(ind.name)}<span class="hot-del" data-del-ind="${esc(ind.id)}" title="删除该行业热点">×</span></button>`
  ).join('');
  box.querySelectorAll('button').forEach(b => b.onclick = (ev) => {
    const x = ev.target.closest('.hot-del');
    if (x) { ev.stopPropagation(); deleteIndustryTab(b.dataset.iid, b.textContent.replace('×', '').trim()); return; }
    HOT_STATE.kind = b.dataset.kind;
    syncHotTabs();
    renderHotList();
  });
}

// 跨境相关热点整栏：删除后隐藏标签，可在「已删除」中复原
function syncCrossBorderTab() {
  const btn = $('#btnCrossBorder');
  if (!btn) return;
  const removed = !!(HOT_STATE.data && HOT_STATE.data.cross_border_removed_at);
  btn.style.display = removed ? 'none' : '';
  if (removed && HOT_STATE.kind === 'cross_border') HOT_STATE.kind = 'current';
}

async function deleteCrossBorder() {
  const yes = await askConfirm('删除跨境相关热点',
    '确定删除「跨境相关热点」整栏吗？删除后会移入「已删除」，可在 30 天内复原。', '删除');
  if (!yes) return;
  try {
    await api('/api/hotspots/cross_border', { method: 'DELETE' });
    toast('已删除「跨境相关热点」，可在「已删除」中复原');
    await loadHotspots();
  } catch (e) { toast(e.message, true); }
}

$('#btnDelCrossBorder') && ($('#btnDelCrossBorder').onclick = (ev) => {
  ev.stopPropagation();
  deleteCrossBorder();
});

// 删除行业热点：确认后移入「已删除」，可在 30 天内复原
async function deleteIndustryTab(iid, name) {
  const yes = await askConfirm('删除行业热点',
    '确定删除「' + name + '」吗？删除后会移入「已删除」，可在 30 天内复原。', '删除');
  if (!yes) return;
  try {
    await api('/api/hotspots/industry/' + encodeURIComponent(iid), { method: 'DELETE' });
    if (HOT_STATE.kind === 'industry:' + iid) HOT_STATE.kind = 'current';
    toast('已删除「' + name + '」，可在「已删除」中复原');
    await loadHotspots();
  } catch (e) { toast(e.message, true); }
}

// 同步「分类」「时效」标签的高亮状态
function syncHotTabs() {
  $$('#hotKindTabs > button[data-kind]').forEach(x => x.classList.toggle('on', x.dataset.kind === HOT_STATE.kind));
  $$('#hotIndustryTabs button').forEach(x => x.classList.toggle('on', x.dataset.kind === HOT_STATE.kind));
  $$('#hotPeriodTabs button').forEach(x => x.classList.toggle('on', x.dataset.period === HOT_STATE.period));
  // 只有选中了行业标签时，才显示「↻」刷新按钮
  const rb = $('#btnRefreshIndustry');
  if (rb) rb.style.display = HOT_STATE.kind.startsWith('industry:') ? '' : 'none';
}

function renderHotList() {
  const wrap = $('#hotList');
  if (!wrap) return;
  const { kind, period } = HOT_STATE;
  const block = hotBlockOf(kind);
  // 过滤掉用户已删除的热点
  const items = ((block && block[period]) || []).filter(h => !isHotRemoved(hotKeyOf(kind, period, h)));
  if (!items.length) {
    wrap.innerHTML = '<div class="empty-hint">该分类下暂无热点。点「刷新热点」联网检索。</div>';
    return;
  }
  wrap.innerHTML = '<div class="hot-list-scroll">' + items.map(h => {
    const key = hotKeyOf(kind, period, h);
    const chosen = HOT_STATE.selected.some(s => s.key === key);
    return `<div class="hot-item${chosen ? ' chosen' : ''}" data-key="${esc(key)}">
      <div class="hot-main">
        <div class="hot-title">${esc(h.title || '（无标题）')} ${heatBadge(h.heat)}</div>
        <div class="hot-summary">${esc(h.summary || '')}</div>
        ${h.reason ? `<div class="hot-reason">💡 ${esc(h.reason)}</div>` : ''}
      </div>
      <div class="btns inline" style="flex-direction:column;gap:6px;align-items:flex-end">
        <button class="btn small ${chosen ? '' : 'primary'}" data-act="pick" data-key="${esc(key)}">${chosen ? '取消' : '选择'}</button>
        <button class="hot-del" data-act="del" data-key="${esc(key)}" title="删除这条热点">✕</button>
      </div>
    </div>`;
  }).join('') + '</div>';
  wrap.querySelectorAll('[data-act="pick"]').forEach(b => b.onclick = () => toggleHot(b.dataset.key, kind, period));
  wrap.querySelectorAll('[data-act="del"]').forEach(b => b.onclick = () => removeHot(b.dataset.key));
}

// 选中/取消热点。key 为 kind|period|title，在当前数据里按标题查找对象。
function toggleHot(key, kind, period) {
  const idx = HOT_STATE.selected.findIndex(s => s.key === key);
  if (idx >= 0) {
    HOT_STATE.selected.splice(idx, 1);
  } else {
    const block = hotBlockOf(kind);
    const title = key.slice((kind + '|' + period + '|').length);
    const h = ((block && block[period]) || []).find(x => (x.title || '') === title);
    if (h) HOT_STATE.selected.push({ key, kind, period, ...h });
  }
  renderHotList();
  renderSelectedHots();
}

// 确认弹窗：返回 Promise<boolean>，确认为 true
function askConfirm(title, text, okText) {
  return new Promise(resolve => {
    $('#confirmTitle').textContent = title;
    $('#confirmText').textContent = text;
    $('#confirmOk').textContent = okText || '确认';
    $('#confirmModal').classList.add('open');
    const finish = (v) => {
      $('#confirmModal').classList.remove('open');
      $('#confirmOk').onclick = $('#confirmCancel').onclick = $('#confirmClose').onclick = null;
      resolve(v);
    };
    $('#confirmOk').onclick = () => finish(true);
    $('#confirmCancel').onclick = () => finish(false);
    $('#confirmClose').onclick = () => finish(false);
  });
}

// 删除（隐藏）一条通用热点：先确认，再写入后端删除记录
async function removeHot(key) {
  const yes = await askConfirm('删除热点', '确定删除这条热点吗？删除后不再显示在列表中。', '删除');
  if (!yes) return;
  try {
    await postJSON('/api/hotspots/remove', { key });
    if (HOT_STATE.data) {
      HOT_STATE.data.removed = (HOT_STATE.data.removed || []).concat([key]);
    }
    HOT_STATE.selected = HOT_STATE.selected.filter(s => s.key !== key);
    renderHotList();
    renderSelectedHots();
    toast('已删除该热点');
  } catch (e) { toast(e.message, true); }
}

// ---------------- 已删除的行业热点（回收站）
let RECYCLE_ITEMS = [];

async function loadRecycle() {
  try {
    const j = await api('/api/hotspots/removed');
    RECYCLE_ITEMS = j.items || [];
  } catch (e) { RECYCLE_ITEMS = []; toast(e.message, true); }
  renderRecycleList();
}

function renderRecycleList() {
  const box = $('#recycleList');
  if (!box) return;
  const q = ($('#recycleSearch').value || '').trim();
  const items = RECYCLE_ITEMS.filter(x => !q || (x.name || '').includes(q));
  if (!items.length) {
    box.innerHTML = '<span class="muted">' + (RECYCLE_ITEMS.length ? '没有匹配的行业热点' : '回收站是空的') + '</span>';
    return;
  }
  box.innerHTML = items.map(x => {
    const left = daysLeft(x.removed_at);
    return `<div class="recycle-item">
      <div class="ri-main"><b>${esc(x.name || '')}</b>
        <span class="muted">删除于 ${esc((x.removed_at || '').replace('T', ' ').slice(0, 16))}，${left} 天后自动删除</span></div>
      <div class="ri-btns">
        <button class="btn" data-restore="${esc(x.id)}">复原</button>
        <button class="btn" data-purge="${esc(x.id)}">删除</button>
      </div></div>`;
  }).join('');
  box.querySelectorAll('[data-restore]').forEach(b => b.onclick = () => restoreIndustry(b.dataset.restore));
  box.querySelectorAll('[data-purge]').forEach(b => b.onclick = () => purgeIndustry(b.dataset.purge));
}

function daysLeft(removedAt) {
  const t = Date.parse((removedAt || '').slice(0, 19).replace('T', ' '));
  if (isNaN(t)) return 30;
  const left = Math.ceil((t + 30 * 86400000 - Date.now()) / 86400000);
  return Math.max(0, left);
}

async function restoreIndustry(iid) {
  const item = RECYCLE_ITEMS.find(x => x.id === iid);
  const name = item ? item.name : '该行业';
  const isCross = iid === '__cross_border__';
  const yes = await askConfirm('复原' + (isCross ? '跨境相关热点' : '行业热点'),
    '确定复原「' + name + '」吗？复原后会回到热点雷达的' + (isCross ? '标签栏' : '行业标签') + '中。', '复原');
  if (!yes) return;
  try {
    await postJSON('/api/hotspots/removed/' + encodeURIComponent(iid) + '/restore', {});
    $('#recycleModal').classList.remove('open');
    toast('已复原「' + name + '」');
    await loadHotspots();
  } catch (e) { toast(e.message, true); }
}

async function purgeIndustry(iid) {
  const item = RECYCLE_ITEMS.find(x => x.id === iid);
  const name = item ? item.name : '该行业';
  const yes = await askConfirm('彻底删除', '确定彻底删除「' + name + '」吗？彻底删除后无法恢复。', '彻底删除');
  if (!yes) return;
  try {
    await api('/api/hotspots/removed/' + encodeURIComponent(iid), { method: 'DELETE' });
    toast('已彻底删除「' + name + '」');
    await loadRecycle();
  } catch (e) { toast(e.message, true); }
}

$('#btnRecycle') && ($('#btnRecycle').onclick = () => {
  $('#recycleSearch').value = '';
  $('#recycleModal').classList.add('open');
  loadRecycle();
});
$('#recycleClose') && ($('#recycleClose').onclick = () => $('#recycleModal').classList.remove('open'));
$('#recycleSearch') && $('#recycleSearch').addEventListener('input', renderRecycleList);

function renderSelectedHots() {
  const box = $('#selectedHotBox');
  const cnt = $('#selHotCount');
  if (cnt) cnt.textContent = '已选 ' + HOT_STATE.selected.length + ' 个热点';
  if (!box) return;
  if (!HOT_STATE.selected.length) {
    box.innerHTML = '<span class="muted">尚未选择热点，可直接在下方填写行业生成。</span>';
    return;
  }
  box.innerHTML = HOT_STATE.selected.map(s =>
    `<span class="hot-chip">${esc(s.title || '')}${heatBadge(s.heat)}<b data-key="${esc(s.key)}">✕</b></span>`
  ).join('');
  box.querySelectorAll('.hot-chip b').forEach(b => b.onclick = () => {
    // 芯片上只做取消选中：从已选列表中移除，不需要重新定位数据
    HOT_STATE.selected = HOT_STATE.selected.filter(s => s.key !== b.dataset.key);
    renderHotList();
    renderSelectedHots();
  });
}

// 分类切换（通用两类；行业标签由 renderHotIndustryTabs 绑定）
$$('#hotKindTabs > button[data-kind]').forEach(b => b.onclick = () => {
  HOT_STATE.kind = b.dataset.kind;
  syncHotTabs();
  renderHotList();
});
$$('#hotPeriodTabs button').forEach(b => b.onclick = () => {
  HOT_STATE.period = b.dataset.period;
  syncHotTabs();
  renderHotList();
});

// 刷新热点（豆包联网）
$('#btnFetchHotspots') && ($('#btnFetchHotspots').onclick = async () => {
  const btn = $('#btnFetchHotspots');
  btn.disabled = true; btn.textContent = '检索中…';
  setStatus('#hotStatus', '已提交豆包，正在联网检索热点（约1-3分钟）…');
  try {
    const sub = await postJSON('/api/hotspots/fetch', {});
    const jid = sub.job_id;
    let done = false;
    for (let i = 0; i < 320 && !done; i++) {
      await new Promise(r => setTimeout(r, 2000));
      const j = await api('/api/hotspots/fetch/job/' + jid);
      if (j.status === 'done' || j.status === 'ok') {
        HOT_STATE.data = j.hotspots;
        if (HOT_STATE.data && HOT_STATE.data.updated_at) {
          const el = $('#hotUpdated'); if (el) el.textContent = '更新于 ' + HOT_STATE.data.updated_at;
        }
        renderHotIndustryTabs();
        syncHotTabs();
        renderHotList();
        setStatus('#hotStatus', '✅ 热点已更新，共 ' +
          (HOT_STATE.data.current.now.length + HOT_STATE.data.cross_border.now.length) + ' 条当下热点', 'ok');
        toast('热点已更新');
        done = true;
      } else if (j.status === 'failed') {
        setStatus('#hotStatus', '❌ ' + (j.message || '抓取失败'), 'err');
        done = true;
      } else if (j.stage) {
        setStatus('#hotStatus', (j.progress || 0) + '% · ' + j.stage);
      }
    }
    if (!done) setStatus('#hotStatus', '⚠️ 检索超时，请查看任务日志', 'err');
  } catch (e) { setStatus('#hotStatus', '❌ ' + e.message, 'err'); }
  btn.disabled = false; btn.textContent = '刷新热点';
});

/* ---------- 选题区：公司资料勾选（与生成页的勾选相互独立） ---------- */
async function loadHotMaterials() {
  const box = $('#hotMatList');
  if (!box) return;
  try {
    const j = await api('/api/materials');
    HOT_STATE.matItems = j.items || [];
    // 默认勾选全部启用的资料
    if (HOT_STATE.matIds === undefined) {
      HOT_STATE.matIds = HOT_STATE.matItems.filter(i => i.enabled).map(i => i.id);
    }
    renderHotMaterials();
  } catch (e) { box.innerHTML = '<span class="muted">资料加载失败</span>'; }
}
function renderHotMaterials() {
  const box = $('#hotMatList');
  if (!box) return;
  const ids = HOT_STATE.matIds || [];
  if (!HOT_STATE.matItems || !HOT_STATE.matItems.length) {
    box.innerHTML = '<span class="muted">还没有公司资料。请先到「公司资料」页添加。</span>';
    return;
  }
  box.innerHTML = HOT_STATE.matItems.map(m => {
    const on = ids.indexOf(m.id) >= 0;
    return `<label class="${on ? 'on' : ''}" data-id="${esc(m.id)}">
      <input type="checkbox" ${on ? 'checked' : ''}> ${esc(m.name)}</label>`;
  }).join('');
  box.querySelectorAll('label').forEach(el => {
    el.onclick = (ev) => {
      const id = el.dataset.id;
      const cb = el.querySelector('input');
      if (ev.target !== cb) cb.checked = !cb.checked;
      const arr = HOT_STATE.matIds || (HOT_STATE.matIds = []);
      const i = arr.indexOf(id);
      if (cb.checked && i === -1) arr.push(id);
      if (!cb.checked && i > -1) arr.splice(i, 1);
      el.classList.toggle('on', cb.checked);
    };
  });
}

/* ---------- 行业热点：加号弹窗、新增、按行业刷新 ---------- */
function openIndustryModal() {
  $('#industryName').value = '';
  $('#industryReq').value = '';
  setStatus('#industryStatus', '');
  $('#industryModal').classList.add('open');
  setTimeout(() => $('#industryName').focus(), 50);
}
function closeIndustryModal() { $('#industryModal').classList.remove('open'); }

// 轮询一个 job（行业热点用），完成后回调 onDone(j)；超时或失败给出提示
async function pollIndustryJob(jid, statusSel, onDone) {
  for (let i = 0; i < 320; i++) {
    await new Promise(r => setTimeout(r, 2000));
    const j = await api('/api/hotspots/industry/job/' + jid);
    if (j.status === 'done' || j.status === 'ok') { onDone(j); return true; }
    if (j.status === 'failed') { setStatus(statusSel, '❌ ' + (j.message || '检索失败'), 'err'); return false; }
    if (j.stage) setStatus(statusSel, (j.progress || 0) + '% · ' + j.stage);
  }
  setStatus(statusSel, '⚠️ 检索超时，请查看任务日志', 'err');
  return false;
}

$('#btnAddIndustry') && ($('#btnAddIndustry').onclick = openIndustryModal);
$('#btnRefreshIndustry') && ($('#btnRefreshIndustry').onclick = refreshCurrentIndustry);
$('#industryClose') && ($('#industryClose').onclick = closeIndustryModal);
$('#industryCancel') && ($('#industryCancel').onclick = closeIndustryModal);

$('#industryConfirm') && ($('#industryConfirm').onclick = async () => {
  const name = ($('#industryName').value || '').trim();
  const requirement = ($('#industryReq').value || '').trim();
  if (!name) { toast('请填写行业名称', true); return; }
  const btn = $('#industryConfirm');
  btn.disabled = true; btn.textContent = '检索中…';
  setStatus('#industryStatus', '已提交豆包，正在检索「' + name + '」热点（约1-3分钟）…');
  try {
    const sub = await postJSON('/api/hotspots/industry', { name, requirement });
    const ok = await pollIndustryJob(sub.job_id, '#industryStatus', j => {
      HOT_STATE.data = j.hotspots;
      const newest = (HOT_STATE.data.industries || []).slice(-1)[0];
      if (newest) HOT_STATE.kind = 'industry:' + newest.id;
      renderHotIndustryTabs();
      syncHotTabs();
      renderHotList();
      toast('「' + name + '」热点已添加');
      closeIndustryModal();
    });
    if (!ok) { /* 状态已在 pollIndustryJob 中显示 */ }
  } catch (e) { setStatus('#industryStatus', '❌ ' + e.message, 'err'); }
  btn.disabled = false; btn.textContent = '确认添加';
});

// 行业标签的「刷新」：只刷新当前选中的行业
async function refreshCurrentIndustry() {
  const iid = HOT_STATE.kind.startsWith('industry:') ? HOT_STATE.kind.slice('industry:'.length) : '';
  if (!iid) { toast('请先选择一个行业标签', true); return; }
  setStatus('#hotStatus', '已提交豆包，正在刷新该行业热点（约1-3分钟）…');
  try {
    const sub = await postJSON('/api/hotspots/industry/' + iid + '/refresh', {});
    await pollIndustryJob(sub.job_id, '#hotStatus', j => {
      HOT_STATE.data = j.hotspots;
      renderHotIndustryTabs();
      syncHotTabs();
      renderHotList();
      setStatus('#hotStatus', '✅ 行业热点已刷新', 'ok');
    });
  } catch (e) { setStatus('#hotStatus', '❌ ' + e.message, 'err'); }
}

// 选题与方向生成
$('#btnGenTopicIdeas') && ($('#btnGenTopicIdeas').onclick = async () => {
  const btn = $('#btnGenTopicIdeas');
  const industry = ($('#hotIndustry').value || '').trim();
  const reference = ($('#hotReference').value || '').trim();
  const hots = HOT_STATE.selected.map(s => ({ title: s.title, summary: s.summary, reason: s.reason, heat: s.heat }));
  if (!hots.length && !industry) { toast('请选择热点或填写相关行业', true); return; }
  const matIds = HOT_STATE.matIds || [];
  if (!matIds.length) { toast('请至少勾选一份公司资料', true); return; }
  const resultBox = $('#topicIdeaResult');
  resultBox.innerHTML = '<div class="empty-hint">已提交豆包，正在生成选题方向（约1-3分钟）…</div>';
  btn.disabled = true; btn.textContent = '生成中…';
  try {
    const sub = await postJSON('/api/hotspots/topics/generate', {
      hotspots: hots, industry, reference, material_ids: matIds,
    });
    const jid = sub.job_id;
    let done = false;
    for (let i = 0; i < 320 && !done; i++) {
      await new Promise(r => setTimeout(r, 2000));
      const j = await api('/api/hotspots/topics/job/' + jid);
      if (j.status === 'done' || j.status === 'ok') {
        renderTopicIdeas(j.topics || []);
        setStatus('#topicIdeaStatus', '✅ 已生成 ' + (j.topics || []).length + ' 条选题，勾选后确认', 'ok');
        done = true;
      } else if (j.status === 'failed') {
        resultBox.innerHTML = '<div class="empty-hint">❌ ' + esc(j.message || '生成失败') + '</div>';
        done = true;
      } else if (j.stage) {
        resultBox.innerHTML = '<div class="empty-hint">' + (j.progress || 0) + '% · ' + esc(j.stage) + '</div>';
      }
    }
    if (!done) resultBox.innerHTML = '<div class="empty-hint">⚠️ 生成超时，请查看任务日志</div>';
  } catch (e) {
    resultBox.innerHTML = '<div class="empty-hint">❌ ' + esc(e.message) + '</div>';
  }
  btn.disabled = false; btn.textContent = '选题和方向生成';
});

let TOPIC_IDEAS = [];
function renderTopicIdeas(topics) {
  const box = $('#topicIdeaResult');
  TOPIC_IDEAS = topics;
  if (!topics.length) { box.innerHTML = '<div class="empty-hint">豆包未返回有效选题，请调整行业或参考资料后重试。</div>'; return; }
  const rows = topics.map((t, i) => `<tr data-i="${i}">
    <td style="width:34px"><input type="checkbox" class="ideaChk" ${i < 3 ? 'checked' : ''}></td>
    <td>${esc(t.group || '')}</td>
    <td>${esc(t.theme || '')}</td>
    <td>${esc(t.dy_title || '')}</td>
    <td>${esc(t.sph_title || '')}</td>
    <td class="cust">${esc(t.customer || '')}</td>
    <td>${esc(t.pain_points || '')}</td>
    <td>${esc(t.content_focus || '')}</td>
    <td>${esc(t.keywords || '')}</td>
    <td>${esc(t.structure || '')}</td>
    <td>${esc(t.format || '')}</td>
  </tr>`).join('');
  box.innerHTML = `<div class="idea-result-head">
      <span class="hint">已生成 ${topics.length} 条，勾选需要的（默认勾选前3条）</span>
      <button class="btn primary" id="btnConfirmIdeas">确认加入选题清单</button>
    </div>
    <div class="table-wrap"><table class="idea-table"><thead><tr>
      <th style="width:34px"><input type="checkbox" id="ideaSelAll" title="全选 / 取消全选"></th><th>组别</th><th>主题</th><th>抖音标题</th><th>视频号标题</th>
      <th>客户群体</th><th>最在意的痛点</th><th>客户最想看的内容</th>
      <th>核心关键词</th><th>结构</th><th>形式/CTA</th>
    </tr></thead><tbody>${rows}</tbody></table></div>`;
  $('#btnConfirmIdeas').onclick = confirmTopicIdeas;
  // 全选：同步所有行；行勾选变化时同步全选框（全选 / 半选 / 未选）
  const syncAll = () => {
    const chks = $$('.ideaChk');
    const n = chks.filter(c => c.checked).length;
    const all = $('#ideaSelAll');
    all.checked = chks.length > 0 && n === chks.length;
    all.indeterminate = n > 0 && n < chks.length;
  };
  $('#ideaSelAll').onchange = (ev) => {
    $$('.ideaChk').forEach(c => { c.checked = ev.target.checked; });
    syncAll();
  };
  $$('.ideaChk').forEach(c => c.addEventListener('change', syncAll));
  syncAll();
}

async function confirmTopicIdeas() {
  const checks = $$('.ideaChk');
  const selected = [];
  checks.forEach((c, i) => { if (c.checked) selected.push(TOPIC_IDEAS[i]); });
  if (!selected.length) { toast('请先勾选至少一条选题', true); return; }
  try {
    const j = await postJSON('/api/hotspots/topics/confirm', { topics: selected });
    STATE.library = j.library;
    renderTopics();
    toast(j.message || '已加入选题清单');
    setStatus('#topicIdeaStatus', '✅ ' + (j.message || '已加入'), 'ok');
  } catch (e) { toast(e.message, true); }
}

/* ---------------------------------------------- ⑧ 爆款内容库 */
let VIRAL_ITEMS = [];
async function loadViralLibrary() {
  const wrap = $('#viralList');
  if (!wrap) return;
  try {
    const j = await api('/api/viral');
    VIRAL_ITEMS = j.items || [];
    const cnt = $('#viralCount');
    if (cnt) cnt.textContent = VIRAL_ITEMS.length + ' 个';
    if (!VIRAL_ITEMS.length) {
      wrap.innerHTML = '<div class="empty-hint">内容库还是空的。到「③ 抖音文案生成」拆解爆款链接后，在「可复用模板」区点「保存到爆款内容库」即可沉淀模板，随时调用仿写。</div>';
      return;
    }
    const kw = (($('#viralSearch') && $('#viralSearch').value) || '').trim().toLowerCase();
    const list = VIRAL_ITEMS.filter(it => !kw || JSON.stringify(it).toLowerCase().indexOf(kw) >= 0);
    wrap.innerHTML = list.map(it => {
      const vm = it.viral_model || it.content_summary || '（未命名模板）';
      const d = it.domain || '';
      const tags = Array.isArray(it.tags) ? it.tags.slice(0, 5).join(' · ') : (it.tags || '');
      const dt = it.created_at || '';
      return `<div class="viral-item" data-id="${esc(it.id)}">
        <div class="viral-main">
          <h4>${esc(String(vm).slice(0, 80))}</h4>
          <div class="muted">${esc(d)}${d && tags ? ' · ' : ''}${esc(tags)}</div>
          <div class="muted tiny">${esc(dt)}${it.source_url ? ' · ' + esc(it.source_url) : ''}</div>
        </div>
        <div class="btns inline">
          <button class="btn small primary" data-act="use">调用仿写</button>
          <button class="btn small" data-act="view">查看模板</button>
          <button class="btn small" data-act="del">删除</button>
        </div>
      </div>`;
    }).join('') || '<div class="empty-hint">没有匹配的模板</div>';
    wrap.querySelectorAll('[data-act]').forEach(b => b.onclick = async () => {
      const it = VIRAL_ITEMS.find(x => x.id === b.closest('.viral-item').dataset.id);
      if (!it) return;
      const act = b.dataset.act;
      if (act === 'use') {
        // 把保存的完整拆解还原到生成流程，作为仿写框架
        const full = it.full || it;
        STATE.analysis = full;
        STATE.viralReplaceId = it.id;
        renderAnalysis(full);
        window.showPage('generate');
        toast('已载入模板，修改「本次选题」后即可生成仿写文案');
      } else if (act === 'view') {
        showViralDetail(it);
      } else if (act === 'del') {
        if (!confirm('删除这个爆款模板？')) return;
        await api('/api/viral/' + it.id, { method: 'DELETE' });
        loadViralLibrary();
        toast('已删除');
      }
    });
  } catch (e) {
    wrap.innerHTML = '<div class="empty-hint">加载失败：' + esc(e.message) + '</div>';
  }
}
function showViralDetail(it) {
  const modal = $('#viralDetailModal');
  const body = $('#viralDetailBody');
  if (!modal || !body) return;
  const T = it.transferable || {};
  const rows = [
    ['模板名称', it.name],
    ['来源链接', it.source_url],
    ['赛道方向', it.domain],
    ['爆款公式', it.viral_model],
    ['钩子类型', it.hook_type],
    ['脚本结构模板', T.structure_template || it.structure_template],
    ['开头句式', (T.hook_templates || it.hook_templates || []).join('\n')],
    ['CTA 句式', (T.cta_templates || it.cta_templates || []).join('\n')],
    ['不可照抄', (T.do_not_copy || it.do_not_copy || []).join('\n')],
    ['话题标签', (it.tags || []).join(' · ')],
    ['内容概述', it.content_summary],
  ];
  // 短字段两列并排，长字段（多行）单独整行，整体宽而扁、适应窗口
  const shortRows = rows.filter(([k]) => ['模板名称', '来源链接', '赛道方向', '钩子类型', '话题标签'].includes(k));
  const longRows = rows.filter(([k]) => !shortRows.some(s => s[0] === k));
  let html = '<div class="vgrid">';
  html += shortRows.map(([k, v]) => `<div class="vcell"><b>${esc(k)}</b><div>${esc(v || '—')}</div></div>`).join('');
  html += '</div>';
  html += longRows.map(([k, v]) => `<div class="vblock"><h4>${esc(k)}</h4><div>${esc(v || '—')}</div></div>`).join('');
  body.innerHTML = html;
  modal.classList.add('open');
}
$('#btnReloadViral') && ($('#btnReloadViral').onclick = loadViralLibrary);
$('#viralSearch') && ($('#viralSearch').oninput = loadViralLibrary);
$('#btnExportViral') && ($('#btnExportViral').onclick = () => { window.location.href = '/api/viral/export'; });
$('#viralDetailClose') && ($('#viralDetailClose').onclick = () => $('#viralDetailModal').classList.remove('open'));

/* ---------------------------------------------- 设置弹窗（版本 / 更新） */
const settingsModal = $('#settingsModal');
function openSettings() {
  settingsModal.classList.add('open');
  loadVersion();
}
function closeSettings() { settingsModal.classList.remove('open'); }
$('#settingsBtn').onclick = openSettings;
$('#settingsClose').onclick = closeSettings;
settingsModal.onclick = (e) => { if (e.target === settingsModal) closeSettings(); };
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeSettings(); });

async function loadVersion() {
  try {
    const j = await api('/api/version');
    $('#verCurrent').textContent = 'v' + (j.installed_version || j.code_version);
    $('#verRemote').textContent = j.code_version ? 'v' + j.code_version : '—';
    setTopVer(j.installed_version || j.code_version, null);
    $('#updUrl').value = j.update_url || GITHUB_UPDATE_SOURCE;
    const ch = j.changes || [];
    $('#verChanges').innerHTML = ch.length
      ? ch.slice().reverse().map(c => `<div>· <b>v${c.n}</b>（${c.date}）${esc(c.desc || '')}</div>`).join('')
      : '<div class="muted">暂无修改记录</div>';
    $('#verInfo').innerHTML = `
      <div>· 程序版本：v${esc(j.code_version)}</div>
      <div>· 已安装版本：v${esc(j.installed_version || j.code_version)}</div>
      <div>· 数据目录：${esc(j.data_dir)}</div>
      <div>· 上次更新：${esc(j.last_update || '从未更新')}</div>`;
  } catch (e) { toast('读取版本信息失败：' + e.message, true); }
}
const GITHUB_UPDATE_SOURCE = 'https://raw.githubusercontent.com/itwangbing/douyin_work/main/github_push/version.json';
$('#btnEditUpdUrl').onclick = () => {
  const inp = $('#updUrl');
  inp.readOnly = !inp.readOnly;
  $('#btnEditUpdUrl').textContent = inp.readOnly ? '✏️ 编辑' : '🔒 锁定';
  if (!inp.readOnly) inp.focus();
};
$('#btnCheckUpdate').onclick = async () => {
  const btn = $('#btnCheckUpdate');
  btn.disabled = true;
  $('#updStatus').textContent = '检查中…';
  $('#updBar').style.width = '30%';
  try {
    const source = $('#updUrl').value.trim() || GITHUB_UPDATE_SOURCE;
    await postJSON('/api/version/source', { update_url: source });
    const j = await postJSON('/api/version/check', { update_url: source });
    const r = j.result || {};
    $('#updBar').style.width = '100%';
    if (!r.ok) {
      $('#updStatus').textContent = '❌ ' + (r.message || '检查失败');
      $('#verRemote').textContent = '—';
      return;
    }
    $('#verRemote').textContent = 'v' + r.remote_version;
    setTopVer(r.current, r.remote_version);
    if (!r.has_update) {
      $('#updStatus').textContent = '✅ ' + (r.message || '已是最新');
      $('#btnApplyUpdate').style.display = 'none';
      toast('已是最新版本');
      return;
    }
    // 发现新版本：显示「立即更新」按钮，由用户手动点击
    startupRemoteVersion = r.remote_version;
    $('#updStatus').textContent = '🎉 发现新版本 v' + r.remote_version + '，请点击「⬇️ 立即更新」完成更新';
    $('#btnApplyUpdate').style.display = '';
    $('#btnApplyUpdate').disabled = false;
    toast('发现新版本 v' + r.remote_version);
  } catch (e) {
    $('#updStatus').textContent = '❌ ' + e.message;
    $('#updBar').style.width = '0%';
  } finally { btn.disabled = false; }
};
// 启动时自动检查：远端版本与本地不同则弹出设置窗口，等待用户点「立即更新」
let startupRemoteVersion = null;
function setTopVer(local, remote) {
  const el = $('#topVer');
  if (!el) return;
  let t = local ? '当前 v' + local : '';
  if (remote) t += (local && remote !== local ? '  ·  最新 v' + remote : '  ·  已是最新');
  el.textContent = t;
}
async function startupUpdateCheck() {
  try {
    const source = GITHUB_UPDATE_SOURCE;
    const j = await postJSON('/api/version/check', { update_url: source });
    const r = j.result || {};
    if (r.ok && r.remote_version) setTopVer(r.current, r.remote_version);
    if (!r.ok || !r.remote_version || r.remote_version === r.current) return;
    startupRemoteVersion = r.remote_version;
    openSettings();
    $('#verRemote').textContent = 'v' + r.remote_version;
    $('#updStatus').textContent = '🎉 发现新版本 v' + r.remote_version + '，请点击「⬇️ 立即更新」完成更新';
    $('#btnApplyUpdate').style.display = '';
    $('#btnApplyUpdate').disabled = false;
  } catch (e) { /* 启动检查失败不打扰用户 */ }
}
$('#btnApplyUpdate').onclick = async () => {
  if (!startupRemoteVersion) { toast('请先点击「检查更新」', true); return; }
  if (!confirm('将下载并覆盖安装新版本 v' + startupRemoteVersion + '。\n你的数据（授权、选题、资料、文案库）不会受影响。\n\n继续吗？')) return;
  $('#btnApplyUpdate').disabled = true;
  await runUpdate(startupRemoteVersion);
};
setTimeout(startupUpdateCheck, 1500);

async function runUpdate(expectedVersion) {
  $('#updBar').style.width = '10%';
  const timer = setInterval(() => {
    const w = parseFloat($('#updBar').style.width || '10');
    if (w < 85) $('#updBar').style.width = (w + 7) + '%';
  }, 700);
  try {
    const j = await postJSON('/api/version/apply', { expected_version: expectedVersion });
    const r = j.result || {};
    clearInterval(timer);
    if (r.ok) {
      $('#updBar').style.width = '100%';
      $('#updStatus').textContent = '✅ ' + (r.message || '更新完成，软件即将重启');
      toast('更新完成，软件即将重启');
      setTimeout(() => location.reload(), 1500);
    } else {
      $('#updStatus').textContent = '❌ ' + (r.message || '更新失败');
      $('#updBar').style.width = '0%';
      toast(r.message || '更新失败', true);
    }
  } catch (e) {
    clearInterval(timer);
    $('#updStatus').textContent = '❌ ' + e.message;
    $('#updBar').style.width = '0%';
  }
}


/* ---------------------------------------------- ⑦ 文件管理 */
async function loadFiles() {
  try {
    const j = await api('/api/datadir');
    $('#ddData').value = j.data_dir || '';
    $('#ddUploads').value = j.uploads_dir || '';
    const files = j.files || [];
    $('#fileCount').textContent = files.length + ' 个';
    const tb = $('#fileTable tbody');
    tb.innerHTML = files.length ? files.map(f => `
      <tr>
        <td>${esc(f.name)}</td>
        <td>${(f.size / 1024).toFixed(1)} KB</td>
        <td>${esc(f.mtime)}</td>
        <td><button class="btn small" data-del="${esc(f.name)}">删除</button></td>
      </tr>`).join('')
      : '<tr><td colspan="4" class="muted" style="padding:16px">还没有上传文件。到「选题清单」或「公司资料」页上传后，文件会出现在这里。</td></tr>';
    tb.querySelectorAll('[data-del]').forEach(b => b.onclick = async () => {
      if (!confirm('删除存档文件「' + b.dataset.del + '」？\\n（不会影响已解析的内容）')) return;
      try {
        const r = await postJSON('/api/datadir/file', { name: b.dataset.del });
        toast(r.message || '已删除');
        loadFiles();
      } catch (e) { toast(e.message, true); }
    });
  } catch (e) {
    setStatus('#ddStatus', '❌ ' + e.message, 'err');
  }
}
$('#btnReloadFiles').onclick = loadFiles;
$('#btnOpenDataDir').onclick = async () => {
  try { const r = await postJSON('/api/datadir/open', { target: 'data' }); toast(r.message); }
  catch (e) { toast(e.message, true); }
};
$('#btnOpenUploads').onclick = async () => {
  try { const r = await postJSON('/api/datadir/open', { target: 'uploads' }); toast(r.message); }
  catch (e) { toast(e.message, true); }
};

/* ---------------------------------------------- 启动 */
(async function init() {
  try { await loadBasicAuth(); } catch (e) {}
  try {
    const j = await api('/api/library');
    STATE.library = j.library || STATE.library;
    renderTopics(); renderKeywords(); renderRules();
  } catch (e) {}
  loadMaterialPicker();
  // 桌面窗口左侧导航通过 #key 切换到对应界面
  const key = (location.hash || '').replace('#', '');
  if (key && $('#page-' + key)) window.showPage(key);
})();
// 窗口内嵌页面：左侧导航只改 hash，这里监听后切换界面，不重新加载页面
window.addEventListener('hashchange', () => {
  const key = (location.hash || '').replace('#', '');
  if (key && $('#page-' + key)) window.showPage(key);
});

/* ---------------------------------------------- AI封面生成 */
let COVER_FILE = null;
let COVER_POLL = null;
let COVER_LAST_DATA_URL = '';
async function loadCoverPage() {
  try {
    const s = await api('/api/cover/styles');
    const sel = $('#coverStyle');
    if (sel && !sel.options.length) {
      sel.innerHTML = (s.styles || []).map(x => `<option value="${esc(x.key)}">${esc(x.label)}：${esc(x.desc)}</option>`).join('');
    }
    const d = await api('/api/drafts');
    COVER_DRAFTS = (d.drafts || []).map(x => {
      const r = x.result || {}, t = x.topic || {};
      return { id: x.id, title: (r.douyin && r.douyin.title) || t.dy_title || '（未命名）' };
    });
    renderCoverDraftList();
  } catch (e) { toast(e.message, true); }
}
let COVER_DRAFTS = [];
let COVER_LIST_OPEN = true;
function renderCoverDraftList() {
  const kw = ($('#coverDraftSearch').value || '').trim().toLowerCase();
  const picked = $('#coverDraft').value;
  const list = COVER_DRAFTS.filter(x => !kw || x.title.toLowerCase().includes(kw));
  const box = $('#coverDraftList');
  box.hidden = !COVER_LIST_OPEN;
  if (!COVER_DRAFTS.length) {
    box.innerHTML = '<p class="muted">文案库里还没有文案</p>';
  } else if (!list.length) {
    box.innerHTML = '<p class="muted">没有匹配的文案标题</p>';
  } else {
    box.innerHTML = list.map(x => `<div class="cover-draft-item${x.id === picked ? ' active' : ''}" data-id="${esc(x.id)}">${esc(x.title)}</div>`).join('');
  }
  const cur = COVER_DRAFTS.find(x => x.id === picked);
  $('#coverDraftPicked').textContent = cur ? '已选择：' + cur.title : '';
  $('#coverDraftReselect').hidden = !cur || COVER_LIST_OPEN;
}
$('#coverDraftSearch').onfocus = () => { COVER_LIST_OPEN = true; renderCoverDraftList(); };
$('#coverDraftSearch').oninput = () => { COVER_LIST_OPEN = true; renderCoverDraftList(); };
$('#coverDraftReselect').onclick = () => {
  COVER_LIST_OPEN = true;
  renderCoverDraftList();
  $('#coverDraftSearch').focus();
};
$('#coverDraftList').onclick = (e) => {
  const item = e.target.closest('.cover-draft-item');
  if (!item) return;
  $('#coverDraft').value = item.dataset.id;
  COVER_LIST_OPEN = false;
  renderCoverDraftList();
};
function syncCoverRadioActive() {
  document.querySelectorAll('.cover-radio').forEach(l => {
    const input = l.querySelector('input[type="radio"]');
    l.classList.toggle('active', !!(input && input.checked));
  });
}
document.querySelectorAll('input[name="coverSource"]').forEach(r => r.onchange = () => {
  const isBase = document.querySelector('input[name="coverSource"]:checked').value === 'base';
  $('#coverBaseBox').hidden = !isBase;
  $('#coverCopyBox').hidden = isBase;
  syncCoverRadioActive();
});
syncCoverRadioActive();
$('#coverDrop').onclick = () => $('#coverFile').click();
$('#coverFile').onchange = (e) => {
  COVER_FILE = e.target.files[0] || null;
  $('#coverDropText').textContent = COVER_FILE ? '已选择：' + COVER_FILE.name : '点击选择底图';
};
$('#btnCoverGen').onclick = async () => {
  const source = document.querySelector('input[name="coverSource"]:checked').value;
  const style = $('#coverStyle').value;
  const ratio = $('#coverRatio').value.trim();
  const fd = new FormData();
  fd.append('style', style);
  fd.append('ratio', ratio);
  if (source === 'base') {
    if (!COVER_FILE) return toast('请先选择底图', true);
    if (!$('#coverText').value.trim()) return toast('请填写图片上的文字', true);
    fd.append('base', COVER_FILE);
    fd.append('text', $('#coverText').value.trim());
  } else {
    const id = $('#coverDraft').value;
    if (!id) return toast('请先在文案库选择一条文案', true);
    fd.append('draft_id', id);
  }
  const btn = $('#btnCoverGen');
  btn.disabled = true;
  const st = $('#coverStatus');
  st.hidden = false;
  st.textContent = source === 'base' ? '正在合成封面，请稍候…' : '正在生成中，请稍候…（通常需要几十秒）';
  $('#coverResult').innerHTML = '';
  try {
    const j = await api('/api/cover/generate', { method: 'POST', body: fd });
    pollCover(j.job_id);
  } catch (e) {
    btn.disabled = false;
    st.textContent = '';
    st.hidden = true;
    toast(e.message, true);
  }
};
function pollCover(jid) {
  clearInterval(COVER_POLL);
  COVER_POLL = setInterval(async () => {
    try {
      const j = await api('/api/cover/job/' + jid);
      if (j.status === 'running') return;
      clearInterval(COVER_POLL);
      $('#btnCoverGen').disabled = false;
      $('#coverStatus').hidden = true;
      if (j.status === 'done') {
        COVER_LAST_DATA_URL = j.data_url || '';
        $('#coverResult').innerHTML = `<img src="${j.data_url}" alt="封面" style="max-width:360px;border-radius:8px;margin-top:12px">`;
        $('#coverDonePath').textContent = '保存位置：' + (j.path || '');
        $('#coverDoneModal').classList.add('open');
      } else {
        toast('封面生成失败：' + (j.error || '未知错误'), true);
      }
    } catch (e) {
      clearInterval(COVER_POLL);
      $('#btnCoverGen').disabled = false;
      $('#coverStatus').hidden = true;
      toast(e.message, true);
    }
  }, 2000);
}
$('#coverDoneClose').onclick = () => $('#coverDoneModal').classList.remove('open');
$('#coverDoneOk').onclick = () => $('#coverDoneModal').classList.remove('open');
$('#coverDoneDownload').onclick = () => {
  if (!COVER_LAST_DATA_URL) return toast('没有可下载的封面', true);
  const a = document.createElement('a');
  a.href = COVER_LAST_DATA_URL;
  a.download = '封面_' + new Date().toISOString().slice(0, 19).replace(/[:T]/g, '') + '.png';
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
};
