/* ReportWriter · 前端 */
const $ = (id) => document.getElementById(id);

const state = {
  mode: 'report',              // report | notes
  taskId: null,
  materials: [],
  running: false,
  logSeq: 0,
  timer: null,
  lastFiles: [],
  auth: null,
  template: null,
  pasteAtRun: '',
  coverHistory: [],
  coverTemplate: null,
};

/* 设置面板状态 */
const configState = {
  fields: [],
  values: {},
  effective: {},
  path: '',
};

/* 课件抽取范围弹窗状态 */
const rangeState = {
  files: [],
  busy: false,
};

/* 复习笔记页面的独立状态（和实验报告互不干扰） */
const noteState = {
  taskId: null,
  materials: [],
  running: false,
  timer: null,
  logSeq: 0,
  files: [],
  skillRoot: '',
  skillOk: true,
  chapterCandidates: [],
  savedChapters: null,
  chaptersTouched: false,
  chaptersExplicit: false,
  chapterSeq: 0,
  exporting: false,
};

function noteRoleOf(m) {
  return (m && m.role) || 'courseware';
}

function switchMode(mode) {
  if (mode !== 'report' && mode !== 'notes') return;
  state.mode = mode;
  const note = mode === 'notes';
  $('reportLayout').hidden = note;
  $('noteLayout').hidden = !note;
  document.querySelectorAll('#topTabs .tab').forEach((t) => {
    const on = t.dataset.mode === mode;
    t.classList.toggle('active', on);
    t.setAttribute('aria-selected', on ? 'true' : 'false');
  });
  if (note) {
    renderNoteMats();
    refreshNoteAuthLine();
  } else {
    refreshPreview();
  }
}

function updatePermWarn() {
  const danger = $('fPermission').value === 'danger-full-access';
  const el = $('permWarn');
  el.hidden = !danger;
  if (danger) {
    el.textContent = '⚠ 完全访问会关闭 DSH 的命令沙箱和审批，模型可以执行任意本机命令（包括 MATLAB）。仅在你信任当前任务时使用。';
  }
}

function refreshAuthLine() {
  const el = $('authLine');
  const key = $('fApiKey').value.trim();
  if (key) {
    el.hidden = false;
    el.className = 'auth-line ok';
    el.textContent = '将使用本次填写的 DEEPSEEK_API_KEY（只传给本次 DSH 进程，不保存）';
    return;
  }
  const auth = state.auth;
  if (!auth) { el.hidden = true; return; }
  el.hidden = false;
  if (auth.mode === 'missing' || auth.mode === 'account_stale') {
    el.className = 'auth-line bad';
    el.textContent = `⚠ ${auth.note || 'DSH 未完成鉴权'}。请打开 DeepSeek Harness 重新登录，或在上方填写 API Key。`;
  } else {
    el.className = 'auth-line ok';
    el.textContent = `DSH 鉴权：${auth.note || '已就绪'}`;
  }
}

function refreshNoteAuthLine() {
  const el = $('nAuthLine');
  if (!el) return;
  const key = $('nApiKey').value.trim();
  if (key) {
    el.hidden = false;
    el.className = 'auth-line ok';
    el.textContent = '将使用本次填写的 DEEPSEEK_API_KEY（只传给本次 DSH 进程，不保存）';
    return;
  }
  const auth = state.auth;
  if (!auth) { el.hidden = true; return; }
  el.hidden = false;
  if (auth.mode === 'missing' || auth.mode === 'account_stale') {
    el.className = 'auth-line bad';
    el.textContent = `⚠ ${auth.note || 'DSH 未完成鉴权'}。请打开 DeepSeek Harness 重新登录，或在上方填写 API Key。`;
  } else {
    el.className = 'auth-line ok';
    el.textContent = `DSH 鉴权：${auth.note || '已就绪'}`;
  }
}

function updateNotePermWarn() {
  const danger = $('nPermission').value === 'danger-full-access';
  const el = $('nPermWarn');
  el.hidden = !danger;
  if (danger) {
    el.textContent = '⚠ 完全访问会关闭 DSH 的命令沙箱和审批，模型可以执行任意本机命令。仅在你信任当前任务时使用。';
  }
}

/* ---------------- 基础工具 ---------------- */
function toast(msg, ms = 2600) {
  const el = $('toast');
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(el._t);
  el._t = setTimeout(() => (el.hidden = true), ms);
}

async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  const ct = res.headers.get('content-type') || '';
  if (ct.includes('application/json')) {
    const data = await res.json();
    if (data.ok === false) throw new Error(data.error || '请求失败');
    return data;
  }
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res;
}

function setState(pill, text) {
  const p = $('statePill');
  p.dataset.state = pill;
  p.textContent = text;
}

/* ---------------- 表单 ---------------- */
const FIELDS = [
  ['course', 'fCourse'], ['title', 'fTitle'], ['name', 'fName'],
  ['cls', 'fCls'], ['sid', 'fSid'], ['teacher', 'fTeacher'], ['date', 'fDate'],
  ['school', 'fSchool'], ['school_font', 'fSchoolFont'], ['school_color', 'fSchoolColor'],
];

function readInfo() {
  const info = {};
  for (const [k, id] of FIELDS) info[k] = $(id).value.trim();
  return info;
}

function writeInfo(info = {}) {
  for (const [k, id] of FIELDS) {
    const el = $(id);
    if (info[k] === undefined || info[k] === null) continue;
    // 历史任务里可能是空串（当年没这两项）：select / 颜色控件不认空值，跳过交给默认值
    if (!info[k] && (el.tagName === 'SELECT' || el.type === 'color')) continue;
    // select 只认得已存在的 option，旧字体名对不上就别动
    if (el.tagName === 'SELECT' && ![...el.options].some((o) => o.value === info[k])) continue;
    el.value = info[k];
  }
}

// 封面字段全部可选：留空的字段不会出现在封面上（单独整行省略）。
function validate(info) {
  return true;
}

/* ---------------- 封面填写历史 ---------------- */
function coverHistoryLabel(r) {
  const bits = [r.course, r.title, r.name].filter(Boolean);
  if (r.sid) bits.push(`学号 …${r.sid.slice(-4)}`);
  if (r.date) bits.push(r.date);
  return bits.join(' · ') || '未命名记录';
}

function renderCoverHistory(records) {
  state.coverHistory = Array.isArray(records) ? records : [];
  const sel = $('fCoverHistory');
  sel.innerHTML = '';
  const placeholder = document.createElement('option');
  placeholder.value = '';
  placeholder.textContent = '选择之前的填写记录…';
  sel.appendChild(placeholder);
  state.coverHistory.forEach((r, i) => {
    const opt = document.createElement('option');
    opt.value = String(i);
    opt.textContent = coverHistoryLabel(r);
    opt.title = [r.cls, r.sid, r.teacher].filter(Boolean).join(' · ');
    sel.appendChild(opt);
  });
  $('btnClearCoverHistory').hidden = state.coverHistory.length === 0;
}

function fillCoverFromHistory(index) {
  const r = state.coverHistory[Number(index)];
  if (!r) return;
  const map = {
    course: 'fCourse', title: 'fTitle', name: 'fName', cls: 'fCls',
    sid: 'fSid', teacher: 'fTeacher', date: 'fDate', school: 'fSchool',
  };
  for (const [k, id] of Object.entries(map)) {
    if (r[k] !== undefined) $(id).value = r[k] || '';
  }
  if (r.school_font && [...$('fSchoolFont').options].some((o) => o.value === r.school_font)) {
    $('fSchoolFont').value = r.school_font;
  }
  if (/^#[0-9a-fA-F]{6}$/.test(r.school_color || '')) {
    $('fSchoolColor').value = r.school_color;
  }
  refreshPreview();
  toast('已填入历史填写记录');
}

async function clearCoverHistory() {
  if (!state.coverHistory.length) return;
  if (!confirm('清除所有本地封面填写记录？此操作不可恢复。')) return;
  try {
    await api('/api/cover/history/clear', { method: 'POST' });
    renderCoverHistory([]);
    toast('已清除历史填写记录');
  } catch (e) {
    toast(`清除失败：${e.message}`);
  }
}

/* ---------------- 课程封面模板 ---------------- */
const tpl = { id: null, name: '', data: null };

function tplMode() {
  const el = document.querySelector('input[name="tplMode"]:checked');
  return el ? el.value : 'builtin';
}

function locValue(loc) {
  if (!loc) return '';
  if (loc.kind === 'para') return `para:${loc.index}`;
  return `cell:${loc.table}:${loc.row}:${loc.cell}`;
}

function parseLoc(v) {
  if (!v) return null;
  if (v.startsWith('para:')) return { kind: 'para', index: Number(v.slice(5)) };
  const n = v.split(':').map(Number);
  return { kind: 'cell', table: n[1], row: n[2], cell: n[3] };
}

function tplFieldDefs() {
  return [
    ['course', '实验课名称'], ['title', '实验名称'], ['name', '姓名'],
    ['cls', '班级'], ['sid', '学号'], ['teacher', '任课教师'], ['date', '实验日期'],
  ];
}

function renderTplMap() {
  const box = $('tplMapList');
  box.innerHTML = '';
  const d = tpl.data;
  if (!d) return;
  const opts = [];
  (d.paragraphs || []).forEach((p) => opts.push({
    v: `para:${p.index}`, t: `第 ${p.index + 1} 段：${p.text.slice(0, 34)}`,
  }));
  (d.cells || []).forEach((c) => opts.push({
    v: `cell:${c.table}:${c.row}:${c.cell}`,
    t: `表 ${c.table + 1} · 第${c.row + 1}行第${c.cell + 1}列：${c.text.slice(0, 24)}`,
  }));
  for (const [key, label] of tplFieldDefs()) {
    const row = document.createElement('div');
    row.className = 'tpl-row-item';
    const lab = document.createElement('span');
    lab.className = 'tpl-field-label';
    lab.textContent = label;
    const sel = document.createElement('select');
    sel.dataset.field = key;
    const o0 = document.createElement('option');
    o0.value = '';
    o0.textContent = '（不填）';
    sel.appendChild(o0);
    for (const o of opts) {
      const op = document.createElement('option');
      op.value = o.v;
      op.textContent = o.t;
      sel.appendChild(op);
    }
    const val = locValue((d.suggestions || {})[key]);
    if (val && [...sel.options].some((o) => o.value === val)) sel.value = val;
    row.append(lab, sel);
    box.appendChild(row);
  }
}

function collectTplMapping() {
  const map = {};
  $('tplMapList').querySelectorAll('select[data-field]').forEach((sel) => {
    const loc = parseLoc(sel.value);
    if (loc) map[sel.dataset.field] = loc;
  });
  return map;
}

async function uploadCoverTemplate(file) {
  const fd = new FormData();
  fd.append('file', file);
  const r = await fetch('/api/template/upload', { method: 'POST', body: fd });
  let d = null;
  try { d = await r.json(); } catch (_) { /* 非 JSON */ }
  if (!r.ok || !d || d.ok === false) {
    throw new Error((d && d.error) || `HTTP ${r.status}`);
  }
  tpl.id = d.id;
  tpl.name = d.name;
  tpl.data = d;
  state.coverTemplate = null;
  $('tplName').textContent = d.name;
  $('tplMap').hidden = false;
  renderTplMap();
  const n = Object.keys(d.suggestions || {}).length;
  $('tplWarn').hidden = n > 0;
  if (n === 0) {
    $('tplWarn').textContent = '没自动识别到字段：请在下面手动选择每个字段要填的位置（常见原因：模板是图片/扫描件，或字段用了文本框）';
  }
  toast(`模板已导入：自动识别 ${n}/7 个字段`);
}

/* ---------------- 封面预览 ---------------- */
let previewTimer = null;

function schedulePreview() {
  clearTimeout(previewTimer);
  previewTimer = setTimeout(refreshPreview, 260);
}

let previewBlobUrl = null;
let previewSeq = 0;

/* 预览走 POST：个人信息不进 URL（否则会留在浏览器历史里） */
async function refreshPreview() {
  const info = readInfo();
  const seq = ++previewSeq;
  try {
    const r = await fetch('/api/preview', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(info),
    });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const blob = await r.blob();
    if (seq !== previewSeq) return;
    if (previewBlobUrl) URL.revokeObjectURL(previewBlobUrl);
    previewBlobUrl = URL.createObjectURL(blob);
    $('previewImg').src = previewBlobUrl;
  } catch (e) {
    if (seq === previewSeq) console.warn('预览生成失败：', e.message);
  }
}

/* ---------------- 生成封面 ---------------- */
async function makeCover(silent = false) {
  const info = readInfo();
  if (!validate(info)) return null;
  const payload = { info, taskId: state.taskId, template_mode: tplMode() };
  if (tplMode() === 'custom') {
    if (tpl.id) {
      const mapping = collectTplMapping();
      if (!Object.keys(mapping).length) {
        toast('字段映射是空的：请在下方至少给一个字段选择位置');
        return null;
      }
      payload.template = { id: tpl.id, mapping };
    } else if (!state.coverTemplate) {
      toast('请先点「选择模板…」导入课程发的封面模板');
      return null;
    }
  }
  try {
    const data = await api('/api/cover', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    state.taskId = data.task.id;
    state.coverTemplate = data.task.cover_template || null;
    if (Array.isArray(data.cover_history)) renderCoverHistory(data.cover_history);
    const kind = state.coverTemplate ? '课程模板' : '内置模板';
    const course = data.task.info.course || '';
    $('coverState').textContent = `已生成 · ${kind}${course ? ' · ' + course : ''}`;
    $('card2').classList.remove('disabled');
    $('card3').classList.remove('disabled');
    enableReplayCard(true);
    loadReplayEnv();
    if (!silent) toast('封面已生成，可以拖入实验材料了');
    return state.taskId;
  } catch (e) {
    toast(`生成封面失败：${e.message}`);
    return null;
  }
}

/* ---------------- 材料 ---------------- */
function icoOf(kind) {
  return {
    图片: '🖼', PDF: '📄', Word: '📝', PPT: '📽', 文本: '📃',
    MATLAB: '🧮', LabVIEW: '🧪', CAD: '📐', EDA: '🔌',
    Keil工程: '🛠', HDL: '🧩', 固件: '💾', Arduino: '🤖',
    压缩包: '🗜', 复现: '📸',
  }[kind] || '📦';
}

function renderTemplate() {
  const tpl = state.template;
  $('templateEmpty').hidden = !!tpl;
  $('templateFile').hidden = !tpl;
  if (!tpl) return;
  $('templateName').textContent = tpl.name || '实验报告模板';
  $('templateSub').textContent =
    [tpl.kind, tpl.size, tpl.note].filter(Boolean).join(' · ');
}

function renderMats() {
  const ul = $('matList');
  ul.innerHTML = '';
  state.materials.forEach((m) => {
    const li = document.createElement('li');
    li.className = 'mat';
    const imgCount = (m.images || []).length;
    li.innerHTML = `
      <div class="ico">${icoOf(m.kind)}</div>
      <div class="meta">
        <div class="nm"></div>
        <div class="sub"></div>
      </div>
      <button class="del" title="移除">×</button>`;
    li.querySelector('.nm').textContent = m.name;
    li.querySelector('.sub').textContent =
      [m.kind, m.size, m.note, imgCount ? `内嵌图 ${imgCount}` : '']
        .filter(Boolean).join(' · ');
    li.querySelector('.del').onclick = () => removeMat(m.path);
    ul.appendChild(li);
  });
}

async function removeMat(path) {
  if (!state.taskId) return;
  try {
    const data = await api(`/api/task/${state.taskId}/materials/remove`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path }),
    });
    applyTask(data.task);
  } catch (e) { toast(e.message); }
}

function applyTask(task) {
  state.taskId = task.id;
  state.materials = task.materials || [];
  state.template = task.template || null;
  state.coverTemplate = task.cover_template || null;
  renderMats();
  renderTemplate();
  setUsage((task.run && task.run.usage) || null);
  const o = task.opts || {};
  $('fOutName').value = o.outname || '';
  $('fPdf').checked = o.export_pdf !== false;
  if (o.course_key) $('fCourseKey').value = o.course_key;
  if (o.permission_mode) $('fPermission').value = o.permission_mode;
  updatePermWarn();
  if (o.extra) $('fExtra').value = o.extra;
  if (task.cover) {
    const kind = state.coverTemplate ? '课程模板' : '内置模板';
    $('coverState').textContent = `已生成 · ${kind}${task.info.course ? ' · ' + task.info.course : ''}`;
    $('card2').classList.remove('disabled');
    $('card3').classList.remove('disabled');
    enableReplayCard(true);
  }
  if (state.coverTemplate) {
    const custom = document.querySelector('input[name="tplMode"][value="custom"]');
    if (custom) custom.checked = true;
    $('btnTplPick').hidden = false;
    $('tplName').textContent = '已保存的课程模板';
    $('tplMap').hidden = true;
    $('previewFoot').textContent = '上方预览是内置版式示意；实际封面按已保存的课程模板生成';
  } else {
    const builtin = document.querySelector('input[name="tplMode"][value="builtin"]');
    if (builtin) builtin.checked = true;
    $('btnTplPick').hidden = true;
    $('tplName').textContent = '';
    $('tplMap').hidden = true;
    $('previewFoot').textContent = '预览按本机字体渲染，最终以生成的 DOCX 为准';
  }
  if (task.replay) replayRestore(task.replay);
  loadReplayEnv();
  replayLog(task);
}

/* 载入历史任务时把日志和产物也恢复出来 */
async function replayLog(task) {
  let lines = [];
  let runState = (task.run && task.run.state) || '';
  let pauseReason = (task.run && task.run.pause_reason) || '';
  try {
    const d = await api(`/api/task/${task.id}/log?from=0`);
    lines = d.lines || [];
    runState = d.state || runState;
    pauseReason = d.pause_reason || pauseReason;
    state.logSeq = d.total || 0;
    if (d.usage) setUsage(d.usage);
    if (d.progress && (d.state === 'running' || d.progress.pct > 0)) setProgress(d.progress);
    if (lines.length) {
      $('logbox').hidden = false;
      $('log').textContent = '';
      appendLog(lines.slice(-800));
    }
  } catch (e) { /* 忽略 */ }

  if (!lines.length) {
    try {
      const r = await fetch(`/api/file/${task.id}/${encodeURIComponent('运行记录.log')}`);
      if (r.ok) {
        const txt = await r.text();
        $('logbox').hidden = false;
        $('log').textContent = txt.split('\n').slice(-600).join('\n');
      }
    } catch (e) { /* 忽略 */ }
  }

  const files = task.files || [];
  if (runState === 'paused') {
    resetRunUI('paused', '已暂停');
    showPaused(pauseReason);
  } else if (files.length) {
    showResult(files);
    resetRunUI('done', '已完成');
  }
}

function showWarnings(warnings) {
  const w = $('matWarn');
  if (!warnings || !warnings.length) {
    w.hidden = true;
    w.textContent = '';
    return;
  }
  w.hidden = false;
  w.textContent = '⚠ ' + warnings.join('；');
}

async function uploadFiles(fileList) {
  const files = Array.from(fileList || []);
  if (!files.length) return;
  if (!state.taskId) {
    const tid = await makeCover(true);
    if (!tid) return;
  }
  const fd = new FormData();
  files.forEach((f) => fd.append('files', f, f.name));
  toast(`正在解析 ${files.length} 个文件…`, 8000);
  try {
    const data = await api(`/api/task/${state.taskId}/upload`, { method: 'POST', body: fd });
    applyTask(data.task);
    toast(`已加入 ${data.added.length} 个材料`);
    showWarnings(data.warnings);
  } catch (e) {
    toast(`上传失败：${e.message}`);
  }
}

async function readFolder() {
  const path = $('folderPath').value.trim();
  if (!path) {
    toast('请先填写或粘贴实验内容文件夹路径');
    $('folderPath').focus();
    return;
  }
  if (!state.taskId) {
    const tid = await makeCover(true);
    if (!tid) return;
  }
  toast('正在读取文件夹…', 12000);
  try {
    const data = await api(`/api/task/${state.taskId}/materials/paths`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ paths: [path] }),
    });
    applyTask(data.task);
    toast(`已从文件夹加入 ${data.added.length} 个材料`);
    showWarnings(data.warnings);
    $('folderPath').value = '';
  } catch (e) {
    toast(`读取文件夹失败：${e.message}`);
  }
}

/* ---------------- 教师模板 ---------------- */
const TEMPLATE_EXTS = ['.docx', '.doc', '.dotx', '.pdf'];

async function uploadTemplate(fileList) {
  const file = Array.from(fileList || [])[0];
  if (!file) return;
  const ext = (file.name.match(/\.[^.]+$/) || [''])[0].toLowerCase();
  if (!TEMPLATE_EXTS.includes(ext)) {
    toast('模板只支持 DOCX / DOC / DOTX / PDF');
    return;
  }
  if (!state.taskId) {
    const tid = await makeCover(true);
    if (!tid) return;
  }
  const fd = new FormData();
  fd.append('file', file, file.name);
  toast('正在解析模板…', 8000);
  try {
    const data = await api(`/api/task/${state.taskId}/template`, { method: 'POST', body: fd });
    applyTask(data.task);
    toast('模板已加入，写报告时会优先按它排版');
    showWarnings(data.warnings);
  } catch (e) {
    toast(`上传模板失败：${e.message}`);
  }
}

async function removeTemplate() {
  if (!state.taskId) return;
  if (!confirm('移除当前实验报告模板？')) return;
  try {
    const data = await api(`/api/task/${state.taskId}/template/remove`, { method: 'POST' });
    applyTask(data.task);
    toast('模板已移除');
  } catch (e) { toast(e.message); }
}

/* ---------------- 运行 ---------------- */
async function runTask() {
  if (state.running) return;
  if (rstate.running) return toast('自动复现进行中，等复现结束再开始写报告');
  if (noteState.running) return toast('复习笔记正在生成中，等它结束再开始写报告');
  const info = readInfo();
  if (!validate(info)) return;
  if (!state.taskId) {
    const tid = await makeCover(true);
    if (!tid) return;
  }
  const paste = $('pasteText').value.trim();
  if (!state.materials.length && !paste) {
    toast('还没有实验内容：拖入材料，或把文字粘到文本框里');
    return;
  }
  state.pasteAtRun = paste;
  const permission = $('fPermission').value;
  if (permission === 'danger-full-access' &&
      !confirm('完全访问会关闭 DSH 的命令沙箱和审批，模型可以执行任意本机命令（包括 MATLAB）。\n\n确定要使用完全访问吗？')) {
    return;
  }

  $('logbox').hidden = false;
  $('log').textContent = '';
  $('result').hidden = true;
  $('pauseBox').hidden = true;
  resetProgress();
  const wantPdf = $('fPdf').checked;
  setProgress({
    pct: 2,
    stage: '启动 DSH',
    state: 'running',
    elapsed: 0,
    complete: false,
    steps: [
      { key: 'start', label: '启动 DSH', state: 'active' },
      { key: 'write', label: '读取材料 · 撰写正文', state: 'pending' },
      { key: 'docx', label: '生成 DOCX', state: 'pending' },
      { key: 'pdf', label: wantPdf ? '导出 PDF' : 'PDF（未勾选）', state: wantPdf ? 'pending' : 'skipped' },
      { key: 'finish', label: '报告完成', state: 'pending' },
    ],
  });
  state.logSeq = 0;
  setState('running', '写作中…');
  $('logState').textContent = '启动中…';
  $('btnRun').disabled = true;
  $('btnCancel').hidden = false;
  $('btnPause').hidden = false;
  $('btnPause').disabled = false;
  $('runHint').textContent = 'DSH 正在读材料、写正文，可能要几分钟到十几分钟';

  try {
    await api(`/api/task/${state.taskId}/run`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        course_key: $('fCourseKey').value,
        export_pdf: $('fPdf').checked,
        outname: $('fOutName').value.trim(),
        permission_mode: permission,
        api_key: $('fApiKey').value.trim(),
        paste_text: paste,
        extra: $('fExtra').value.trim(),
      }),
    });
    state.running = true;
    pollLog();
  } catch (e) {
    toast(e.message);
    resetRunUI('failed', '启动失败');
  }
}

async function pauseRun() {
  if (!state.taskId || !state.running) return;
  if (!confirm('暂停后可以补充材料或完成需要手动操作的步骤，再继续。\n\n当前正在执行的步骤可能会被中断，确定暂停吗？')) return;
  try {
    await api(`/api/task/${state.taskId}/pause`, { method: 'POST' });
    toast('正在暂停，等待当前步骤收尾…', 5000);
    $('btnPause').disabled = true;
  } catch (e) {
    toast(`暂停失败：${e.message}`);
    $('btnPause').disabled = false;
  }
}

async function resumeTask() {
  if (!state.taskId) return;
  const permission = $('fPermission').value;
  if (permission === 'danger-full-access' &&
      !confirm('完全访问会关闭 DSH 的命令沙箱和审批，模型可以执行任意本机命令。\n\n继续使用完全访问吗？')) {
    return;
  }
  $('pauseBox').hidden = true;
  $('result').hidden = true;
  $('btnRun').disabled = true;
  $('btnCancel').hidden = false;
  $('btnPause').hidden = false;
  $('btnPause').disabled = false;
  $('logState').textContent = '继续中…';
  setState('running', '继续中…');
  state.running = true;
  state.logSeq = 0;
  appendLog([[0, 'app', '===== 继续上一次 DSH 会话 =====']]);
  setProgress({
    pct: 2,
    stage: '继续 DSH 会话',
    state: 'running',
    elapsed: 0,
    complete: false,
    steps: [
      { key: 'start', label: '继续 DSH 会话', state: 'active' },
      { key: 'write', label: '继续撰写正文', state: 'pending' },
      { key: 'docx', label: '生成 DOCX', state: 'pending' },
      { key: 'pdf', label: '导出 PDF', state: 'pending' },
      { key: 'finish', label: '报告完成', state: 'pending' },
    ],
  });
  const currentPaste = $('pasteText').value.trim();
  const newPaste = currentPaste === state.pasteAtRun ? '' : currentPaste;
  try {
    await api(`/api/task/${state.taskId}/resume`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        course_key: $('fCourseKey').value,
        export_pdf: $('fPdf').checked,
        outname: $('fOutName').value.trim(),
        permission_mode: permission,
        api_key: $('fApiKey').value.trim(),
        paste_text: newPaste,
        extra: $('fExtra').value.trim(),
      }),
    });
    state.pasteAtRun = currentPaste;
    pollLog();
  } catch (e) {
    state.running = false;
    toast(`继续失败：${e.message}`);
    resetRunUI('paused', '已暂停');
    showPaused($('pauseReason').textContent);
  }
}

async function endPaused() {
  if (!state.taskId) return;
  if (!confirm('结束本次任务？已经生成的文件会保留，但之后不能再从当前会话继续。')) return;
  try {
    await api(`/api/task/${state.taskId}/cancel`, { method: 'POST' });
    $('pauseBox').hidden = true;
    $('result').hidden = true;
    resetRunUI('idle', '已结束');
    toast('已结束本次任务');
  } catch (e) {
    toast(`结束失败：${e.message}`);
  }
}

function appendLog(lines) {
  const box = $('log');
  const frag = document.createDocumentFragment();
  for (const [, stream, text] of lines) {
    const span = document.createElement('span');
    span.className = `s-${stream}`;
    span.textContent = text + '\n';
    frag.appendChild(span);
  }
  box.appendChild(frag);
  box.scrollTop = box.scrollHeight;
}

async function pollLog() {
  clearInterval(state.timer);
  state.timer = setInterval(async () => {
    try {
      const data = await api(`/api/task/${state.taskId}/log?from=${state.logSeq}`);
      if (data.lines.length) {
        appendLog(data.lines);
        state.logSeq = data.total;
      }
      state.lastFiles = data.files || [];
      if (data.progress) setProgress(data.progress);
      setUsage(data.usage);
      if (data.state !== 'running') {
        clearInterval(state.timer);
        state.running = false;
        if (data.state === 'done') {
          resetRunUI('done', '已完成');
          showResult(data.files || []);
        } else if (data.state === 'paused') {
          resetRunUI('paused', '已暂停');
          showPaused(data.pause_reason || '');
        } else if (data.state === 'canceled') {
          resetRunUI('idle', '已中止');
        } else {
          resetRunUI('failed', '失败');
          $('logState').textContent = '失败，看日志最后几行';
        }
      }
    } catch (e) {
      clearInterval(state.timer);
      state.running = false;
      resetRunUI('failed', '连接中断');
    }
  }, 1200);
}

function formatDuration(sec) {
  sec = Math.max(0, Math.round(sec || 0));
  if (sec < 60) return `${sec} 秒`;
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return s ? `${m} 分 ${s} 秒` : `${m} 分钟`;
}

function renderSteps(steps) {
  const ol = $('psteps');
  ol.innerHTML = '';
  if (!Array.isArray(steps) || !steps.length) return;
  for (const s of steps) {
    const li = document.createElement('li');
    const state = s.state || 'pending';
    li.className = `pstep ${state}`;
    li.title = s.label || '';
    const dot = document.createElement('i');
    const label = document.createElement('span');
    label.textContent = s.label || '';
    li.append(dot, label);
    ol.appendChild(li);
  }
}

function updateTopProgress(pct, complete, bad, paused) {
  const top = $('topProgress');
  top.hidden = false;
  top.classList.toggle('full', !!complete);
  top.classList.toggle('bad', !!bad);
  top.classList.toggle('paused', !!paused);
  $('topFill').style.width = pct + '%';
}

function fmtNum(n) {
  return Number(n || 0).toLocaleString('zh-CN');
}

function setUsage(usage) {
  const el = $('tokenLine');
  if (!usage || !usage.steps) {
    el.hidden = true;
    el.textContent = '';
    return;
  }
  const parts = [
    `输入 ${fmtNum(usage.inputTokens)}`,
    `输出 ${fmtNum(usage.outputTokens)}`,
  ];
  if (usage.cacheReadTokens) parts.push(`缓存读 ${fmtNum(usage.cacheReadTokens)}`);
  if (usage.cacheWriteTokens) parts.push(`缓存写 ${fmtNum(usage.cacheWriteTokens)}`);
  parts.push(`总计 ${fmtNum(usage.totalTokens)}`);
  el.hidden = false;
  el.textContent = `Token 用量（${usage.steps} 步）：` + parts.join(' · ');
}

function setProgress(p) {
  if (!p) return;
  const box = $('progress');
  const pct = Math.max(0, Math.min(100, Math.round(p.pct || 0)));
  // 兼容旧版后端：没有 complete 字段时，只有任务成功结束且到 100% 才算完成
  const complete = !!p.complete || (pct >= 100 && p.state === 'done');
  const bad = p.state === 'failed' || p.state === 'canceled';
  const paused = p.state === 'paused';
  box.hidden = false;
  box.classList.toggle('full', complete);
  box.classList.toggle('bad', bad);
  box.classList.toggle('paused', paused);
  box.setAttribute('aria-valuenow', String(pct));
  $('pfill').style.width = pct + '%';
  $('ppct').textContent = pct + '%';
  $('pstage').textContent = complete ? '✅ 报告已完成' : (p.stage || '');

  const meta = [];
  if (p.elapsed) meta.push(`已用时 ${formatDuration(p.elapsed)}`);
  if (p.state === 'running' && !complete && pct < 90) {
    // 写作阶段没有真实百分比，按预计总时长 9 分钟给出剩余时间
    const left = Math.max(0, 540 - (p.elapsed || 0));
    meta.push(left > 60 ? `预计还要约 ${Math.ceil(left / 60)} 分钟` : '快好了');
  }
  if (complete) meta.push('报告文件已生成');
  $('pmeta').textContent = meta.join(' · ');

  updateTopProgress(pct, complete, bad, paused);
  renderSteps(p.steps || []);
}

function resetProgress() {
  const box = $('progress');
  box.hidden = true;
  box.classList.remove('full', 'bad', 'paused');
  box.setAttribute('aria-valuenow', '0');
  $('pfill').style.width = '0%';
  $('ppct').textContent = '0%';
  $('pstage').textContent = '准备中…';
  $('pmeta').textContent = '';
  $('psteps').innerHTML = '';
  const top = $('topProgress');
  top.hidden = true;
  top.classList.remove('full', 'bad', 'paused');
  $('topFill').style.width = '0%';
  setUsage(null);
}

function resetRunUI(pill, text) {
  setState(pill, text);
  $('btnRun').disabled = pill === 'paused';
  $('btnCancel').hidden = true;
  $('btnPause').hidden = true;
  $('btnPause').disabled = false;
  $('pauseBox').hidden = pill !== 'paused';
  $('logState').textContent = text;
  if (pill === 'done') {
    $('runHint').textContent = '报告已生成，见下方结果';
  } else if (pill === 'paused') {
    $('runHint').textContent = '已暂停；补充材料或完成操作后，点「继续写报告」';
  } else {
    $('runHint').textContent = '会先打开 DSH 会话，把封面 + 材料清单丢进去';
  }
}

function showPaused(reason) {
  $('pauseReason').textContent = reason || '等待你完成操作或补充材料。';
  $('pauseBox').hidden = false;
}

function showResult(files) {
  const box = $('result');
  const actions = $('resultActions');
  actions.innerHTML = '';
  const docx = files.find((f) => f.name.endsWith('.docx'));
  const pdf = files.find((f) => f.name.endsWith('.pdf'));
  $('resultTitle').textContent = docx
    ? `✅ 报告已完成：${docx.name}（${docx.size}）`
    : '⚠ 运行结束，但没在输出目录找到 DOCX';

  const mk = (label, cls, fn) => {
    const b = document.createElement('button');
    b.className = `btn ${cls}`;
    b.textContent = label;
    b.onclick = fn;
    actions.appendChild(b);
  };
  if (docx) mk('📖 打开报告', 'primary', () => openTarget('docx'));
  if (pdf) mk('📕 打开 PDF', 'ghost', () => openTarget('pdf'));
  if (docx && !pdf) mk('导出 PDF', 'ghost', exportPdf);
  mk('📂 输出目录', 'ghost', () => openTarget('out'));
  box.hidden = false;
}

async function openTarget(target) {
  try {
    await api(`/api/task/${state.taskId}/open`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ target }),
    });
  } catch (e) { toast(e.message); }
}

async function exportPdf() {
  toast('正在用本机 Word 转 PDF…', 6000);
  try {
    const r = await api(`/api/task/${state.taskId}/pdf`, { method: 'POST' });
    toast('PDF 已导出');
    const data = await api(`/api/task/${state.taskId}`);
    showResult(data.task.files || []);
  } catch (e) { toast(`导出失败：${e.message}`); }
}

/* ================= 复习笔记 ================= */
function readNoteInfo() {
  return {
    course: $('nCourse').value.trim(),
    exam_type: $('nExamType').value,
    exam_date: $('nExamDate').value,
    open_book: $('nOpenBook').value,
    question_types: $('nQuestionTypes').value.trim(),
  };
}

function writeNoteInfo(info = {}) {
  if (info.course !== undefined) $('nCourse').value = info.course || '';
  if (info.exam_type && [...$('nExamType').options].some((o) => o.value === info.exam_type)) {
    $('nExamType').value = info.exam_type;
  }
  if (info.exam_date !== undefined) $('nExamDate').value = info.exam_date || '';
  if (info.open_book && [...$('nOpenBook').options].some((o) => o.value === info.open_book)) {
    $('nOpenBook').value = info.open_book;
  }
  if (info.question_types !== undefined) $('nQuestionTypes').value = info.question_types || '';
}

function renderNoteMats() {
  const groups = { courseware: [], paper: [], extra: [] };
  (noteState.materials || []).forEach((m) => {
    const role = noteRoleOf(m);
    (groups[role] || groups.courseware).push(m);
  });
  const render = (ul, items, emptyText) => {
    ul.innerHTML = '';
    if (!items.length) {
      const li = document.createElement('li');
      li.className = 'note-empty';
      li.textContent = emptyText;
      ul.appendChild(li);
      return;
    }
    items.forEach((m) => {
      const li = document.createElement('li');
      li.className = 'mat';
      const imgCount = (m.images || []).length;
      li.innerHTML = `
        <div class="ico">${icoOf(m.kind)}</div>
        <div class="meta">
          <div class="nm"></div>
          <div class="sub"></div>
        </div>
        <button class="del" title="移除">×</button>`;
      li.querySelector('.nm').textContent = m.name;
      li.querySelector('.sub').textContent =
        [m.kind, m.size, m.note, imgCount ? `内嵌图 ${imgCount}` : '']
          .filter(Boolean).join(' · ');
      li.querySelector('.del').onclick = () => noteRemoveMat(m.path);
      ul.appendChild(li);
    });
  };
  render($('nCourseList'), groups.courseware, '还没有课件；至少上传一份 PPTX / PDF / DOCX');
  render($('nPaperList'), groups.paper, '没有往年试卷（可选）：将按课件强调程度估算重点');
  const has = groups.courseware.length > 0;
  const paused = !$('nPauseBox').hidden;
  $('nRun').disabled = !has || noteState.running || !noteState.skillOk || paused;
  if (!noteState.skillOk) {
    $('nRunHint').textContent = '没找到 exam-cram-notes skill：先在 config.json 配置 note_skill_root';
  } else {
    $('nRunHint').textContent = has
      ? `已就绪：${groups.courseware.length} 份课件、${groups.paper.length} 套试卷 · 全程自动`
      : '上传课件后点这里，全程自动，不需要再回答 skill 的问题';
  }
}

function noteChapterNorm(s) {
  return String(s || '').replace(/\s+/g, '').toLowerCase();
}

function collectNoteChapters() {
  const out = [];
  const seen = new Set();
  const add = (s) => {
    s = String(s || '').trim();
    if (!s) return;
    const key = noteChapterNorm(s);
    if (seen.has(key)) return;
    seen.add(key);
    out.push(s);
  };
  document.querySelectorAll('#nChapterList input[data-chapter]:checked')
    .forEach((el) => add(el.dataset.chapter));
  $('nChapterCustom').value.split(/\r?\n/).forEach(add);
  return out;
}

function collectNoteChaptersForRun() {
  // 没有显式限定范围时返回空数组，后端按“全部章节”处理
  return noteState.chaptersExplicit ? collectNoteChapters() : [];
}

function setNoteChapterState() {
  const selected = collectNoteChapters();
  const total = noteState.chapterCandidates.length;
  const hasCustom = $('nChapterCustom').value.trim().length > 0;
  if (!total && !hasCustom) {
    $('nChapterState').textContent = '未识别到章节，可在下方手动填写范围';
    return;
  }
  if (!noteState.chaptersExplicit || !selected.length) {
    $('nChapterState').textContent = total
      ? `识别到 ${total} 个章节；将生成全部章节`
      : '未识别到章节；将生成全部章节';
    return;
  }
  $('nChapterState').textContent =
    `识别到 ${total} 个章节；已选 ${selected.length} 项${hasCustom ? '（含自定义范围）' : ''}`;
}

function renderNoteChapters(candidates, preferred) {
  noteState.chapterCandidates = Array.isArray(candidates) ? candidates : [];
  const list = $('nChapterList');
  list.innerHTML = '';
  const pref = Array.isArray(preferred) ? preferred : null;
  const prefSet = pref ? new Set(pref.map(noteChapterNorm)) : null;
  const candidateKeys = new Set(noteState.chapterCandidates.map((c) => noteChapterNorm(c.title)));

  if (!noteState.chapterCandidates.length) {
    const empty = document.createElement('div');
    empty.className = 'chapter-empty';
    empty.textContent = '没有从课件里识别到章级标题。可以点「从课件识别章节」重试，或在下方直接填写范围。';
    list.appendChild(empty);
  } else {
    for (const c of noteState.chapterCandidates) {
      const item = document.createElement('label');
      item.className = 'chapter-item';
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.dataset.chapter = c.title;
      cb.checked = prefSet === null ? true : prefSet.has(noteChapterNorm(c.title));
      cb.addEventListener('change', () => {
        noteState.chaptersTouched = true;
        noteState.chaptersExplicit = true;
        setNoteChapterState();
      });
      const title = document.createElement('span');
      title.className = 'ch-title';
      title.textContent = c.title;
      item.append(cb, title);
      if (c.source) {
        const src = document.createElement('span');
        src.className = 'ch-src';
        src.textContent = c.source;
        item.appendChild(src);
      }
      list.appendChild(item);
    }
  }

  if (prefSet) {
    const extras = pref.filter((p) => !candidateKeys.has(noteChapterNorm(p)));
    $('nChapterCustom').value = extras.join('\n');
  }
  setNoteChapterState();
}

async function loadNoteChapters() {
  if (!noteState.taskId) {
    renderNoteChapters([], null);
    return;
  }
  const prev = collectNoteChapters();
  let preferred;
  if (prev.length || noteState.chaptersTouched) {
    preferred = prev;
  } else if (noteState.savedChapters !== null) {
    preferred = noteState.savedChapters;
  } else {
    preferred = null;
  }
  const seq = ++noteState.chapterSeq;
  try {
    const d = await api(`/api/task/${noteState.taskId}/chapters`);
    if (seq !== noteState.chapterSeq) return;
    noteState.savedChapters = null;
    renderNoteChapters(d.chapters || [], preferred);
  } catch (e) {
    if (seq === noteState.chapterSeq) {
      setNoteChapterState();
      const msg = String(e.message || e);
      if (msg.includes('404')) {
        toast('当前运行的后端还是旧版本，请完全退出 ReportWriter 后重新启动。', 7000);
      } else {
        toast(`识别章节失败：${msg}`);
      }
    }
  }
}

function noteChapterSelectAll(checked) {
  document.querySelectorAll('#nChapterList input[data-chapter]')
    .forEach((el) => { el.checked = checked; });
  if (!checked) $('nChapterCustom').value = '';
  noteState.chaptersTouched = true;
  // “全选”= 全部章节（不显式限定，避免漏掉未识别到的章节）；有自定义范围时仍算显式
  noteState.chaptersExplicit = !checked
    ? false
    : $('nChapterCustom').value.trim().length > 0;
  setNoteChapterState();
}

function showNoteWarnings(role, warnings) {
  const el = role === 'paper' ? $('nPaperWarn') : $('nCourseWarn');
  const other = role === 'paper' ? $('nCourseWarn') : $('nPaperWarn');
  if (!warnings || !warnings.length) {
    el.hidden = true;
    el.textContent = '';
    return;
  }
  el.hidden = false;
  el.textContent = '⚠ ' + warnings.join('；');
  if (other) other.hidden = true;
}

async function noteEnsureTask() {
  const info = readNoteInfo();
  if (!info.course) {
    toast('请先填写课程名称');
    $('nCourse').focus();
    return null;
  }
  try {
    const data = await api('/api/note/task', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ taskId: noteState.taskId, info }),
    });
    applyNoteTask(data.task, false);
    return noteState.taskId;
  } catch (e) {
    toast(`创建笔记任务失败：${e.message}`);
    return null;
  }
}

function applyNoteTask(task, syncFields = true) {
  noteState.taskId = task.id;
  noteState.materials = task.materials || [];
  noteState.files = task.files || [];
  if (syncFields) writeNoteInfo(task.info || {});
  const o = task.opts || {};
  if (syncFields) {
    if (o.permission_mode && [...$('nPermission').options].some((x) => x.value === o.permission_mode)) {
      $('nPermission').value = o.permission_mode;
    }
    $('nExtra').value = o.extra || '';
    noteState.savedChapters = Array.isArray(o.chapters) && o.chapters.length
      ? o.chapters.slice() : null;
    noteState.chaptersTouched = false;
    noteState.chaptersExplicit = !!noteState.savedChapters;
    noteState.chapterCandidates = [];
    $('nChapterCustom').value = '';
    $('nCourseRange').value = '';
    renderNoteChapters([], null);
  }
  updateNotePermWarn();
  renderNoteMats();
  const hasCourseware = noteState.materials.some((m) => noteRoleOf(m) === 'courseware');
  if (hasCourseware) {
    loadNoteChapters();
  } else {
    renderNoteChapters([], null);
  }
  setNoteUsage((task.run && task.run.usage) || null);
}

function fileSupportsRange(file) {
  return /\.(pdf|pptx)$/i.test(file.name || '');
}

async function noteUpload(role, fileList) {
  const files = Array.from(fileList || []);
  if (!files.length) return;
  if (role !== 'courseware') return noteUploadBatch(role, files);
  const info = readNoteInfo();
  if (!info.course) {
    toast('请先填写课程名称');
    $('nCourse').focus();
    return;
  }
  if (!files.some(fileSupportsRange)) return noteUploadBatch(role, files);
  openRangeDialog(files);
}

async function noteUploadBatch(role, files) {
  const tid = await noteEnsureTask();
  if (!tid) return;
  const fd = new FormData();
  files.forEach((f) => fd.append('files', f, f.name));
  toast(`正在解析 ${files.length} 个文件…`, 8000);
  try {
    const data = await api(`/api/task/${tid}/upload?role=${encodeURIComponent(role)}`,
      { method: 'POST', body: fd });
    applyNoteTask(data.task, false);
    showNoteWarnings(role, data.warnings);
    toast(`已加入 ${data.added.length} 个${role === 'paper' ? '试卷' : '课件'}文件`);
  } catch (e) {
    toast(`上传失败：${e.message}`);
  }
}

async function noteUploadOne(tid, file, range) {
  const fd = new FormData();
  fd.append('files', file, file.name);
  const qs = `?role=courseware` + (range ? `&range=${encodeURIComponent(range)}` : '');
  return api(`/api/task/${tid}/upload${qs}`, { method: 'POST', body: fd });
}

function openRangeDialog(files) {
  rangeState.files = files;
  rangeState.busy = false;
  const list = $('rangeList');
  list.innerHTML = '';
  const preset = $('nCourseRange').value.trim();
  files.forEach((f, i) => {
    const row = document.createElement('div');
    row.className = 'range-item';
    const meta = document.createElement('div');
    const name = document.createElement('div');
    name.className = 'ri-name';
    name.textContent = f.name;
    const sub = document.createElement('div');
    sub.className = 'ri-sub';
    const supported = fileSupportsRange(f);
    sub.textContent = supported
      ? 'PDF / PPTX：填页码范围，留空=全部'
      : '该格式不支持页码范围，按全文抽取';
    meta.append(name, sub);
    const input = document.createElement('input');
    input.type = 'text';
    input.placeholder = supported ? '例 1-20,35-40' : '全文';
    input.value = supported ? preset : '';
    input.disabled = !supported;
    input.dataset.index = String(i);
    row.append(meta, input);
    list.appendChild(row);
  });
  $('rangeWarn').hidden = true;
  $('rangeWarn').textContent = '';
  $('rangeStatus').textContent = `${files.length} 个文件`;
  $('rangeStart').disabled = false;
  $('rangeStart').textContent = `开始上传（${files.length} 个）`;
  $('rangeClearAll').disabled = false;
  $('rangeClose').disabled = false;
  $('rangeModal').hidden = false;
}

function closeRangeDialog() {
  if (rangeState.busy) return;
  $('rangeModal').hidden = true;
  rangeState.files = [];
}

async function startRangeUpload() {
  if (rangeState.busy || !rangeState.files.length) return;
  rangeState.busy = true;
  $('rangeStart').disabled = true;
  $('rangeClearAll').disabled = true;
  $('rangeClose').disabled = true;
  const tid = await noteEnsureTask();
  if (!tid) {
    rangeState.busy = false;
    $('rangeStart').disabled = false;
    $('rangeClearAll').disabled = false;
    $('rangeClose').disabled = false;
    return;
  }
  const items = rangeState.files.map((file, i) => {
    const input = document.querySelector(`#rangeList input[data-index="${i}"]`);
    const range = input && !input.disabled ? input.value.trim() : '';
    return { file, range };
  });
  const warnings = [];
  const failed = [];
  let ok = 0;
  for (let i = 0; i < items.length; i++) {
    const { file, range } = items[i];
    $('rangeStatus').textContent = `正在上传 ${i + 1}/${items.length}：${file.name}`;
    try {
      const data = await noteUploadOne(tid, file, range);
      if (data.warnings && data.warnings.length) warnings.push(...data.warnings);
      ok++;
    } catch (e) {
      failed.push(`${file.name}：${e.message}`);
    }
  }
  rangeState.busy = false;
  $('rangeStart').disabled = false;
  $('rangeClearAll').disabled = false;
  $('rangeClose').disabled = false;
  if (!ok) {
    const warn = $('rangeWarn');
    warn.hidden = false;
    warn.textContent = '⚠ ' + failed.join('；');
    $('rangeStatus').textContent = '上传失败';
    return;
  }
  $('nCourseRange').value = '';
  try {
    const full = await api(`/api/task/${tid}`);
    applyNoteTask(full.task, false);
  } catch (e) { /* 忽略 */ }
  showNoteWarnings('courseware', warnings);
  $('rangeModal').hidden = true;
  rangeState.files = [];
  if (failed.length) {
    toast(`已上传 ${ok} 个，失败 ${failed.length} 个：${failed[0]}`, 6000);
  } else {
    toast(`已上传 ${ok} 个课件`);
  }
}

async function noteReadFolder(role, inputId) {
  const path = $(inputId).value.trim();
  if (!path) {
    toast('请先填写文件夹路径');
    $(inputId).focus();
    return;
  }
  const tid = await noteEnsureTask();
  if (!tid) return;
  toast('正在读取文件夹…', 12000);
  try {
    const range = role === 'courseware' ? $('nCourseRange').value.trim() : '';
    const data = await api(
      `/api/task/${tid}/materials/paths?role=${encodeURIComponent(role)}`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ paths: [path], range }),
      },
    );
    applyNoteTask(data.task, false);
    showNoteWarnings(role, data.warnings);
    toast(`已从文件夹加入 ${data.added.length} 个文件`);
    $(inputId).value = '';
  } catch (e) {
    toast(`读取文件夹失败：${e.message}`);
  }
}

async function noteRemoveMat(path) {
  if (!noteState.taskId) return;
  try {
    const data = await api(`/api/task/${noteState.taskId}/materials/remove`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path }),
    });
    applyNoteTask(data.task, false);
  } catch (e) { toast(e.message); }
}

async function noteRun() {
  if (noteState.running) return;
  if (state.running) return toast('实验报告正在生成中，等它结束再开始写笔记');
  if (rstate.running) return toast('自动复现进行中，等复现结束再开始写笔记');
  const courseware = noteState.materials.filter((m) => noteRoleOf(m) === 'courseware');
  if (!courseware.length) {
    toast('请先上传课件（PPTX / PDF / DOCX）');
    return;
  }
  const info = readNoteInfo();
  if (!info.course) {
    toast('请先填写课程名称');
    $('nCourse').focus();
    return;
  }
  const permission = $('nPermission').value;
  if (permission === 'danger-full-access' &&
      !confirm('完全访问会关闭 DSH 的命令沙箱和审批，模型可以执行任意本机命令。\n\n确定要使用完全访问吗？')) {
    return;
  }
  const tid = await noteEnsureTask();
  if (!tid) return;

  $('nLogbox').hidden = false;
  $('nLog').textContent = '';
  $('nResult').hidden = true;
  $('nPauseBox').hidden = true;
  resetNoteProgress();
  setNoteProgress({
    pct: 2,
    stage: '启动 DSH',
    state: 'running',
    elapsed: 0,
    complete: false,
    steps: [
      { key: 'start', label: '启动 DSH', state: 'active' },
      { key: 'outline', label: '抽取课件 · 建立大纲', state: 'pending' },
      { key: 'analysis', label: '分析考点 · 统计考频', state: 'pending' },
      { key: 'chapters', label: '逐章撰写笔记', state: 'pending' },
      { key: 'appendix', label: '附录 · 公式口诀', state: 'pending' },
      { key: 'finish', label: '笔记完成', state: 'pending' },
    ],
  });
  noteState.logSeq = 0;
  setState('running', '写笔记中…');
  $('nLogState').textContent = '启动中…';
  $('nRun').disabled = true;
  $('nCancel').hidden = false;
  $('nPause').hidden = false;
  $('nPause').disabled = false;
  $('nRunHint').textContent = 'DSH 正在抽取课件、分析考频、逐章写笔记，可能要十几到几十分钟';

  try {
    await api(`/api/task/${tid}/run`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        info,
        permission_mode: permission,
        api_key: $('nApiKey').value.trim(),
        extra: $('nExtra').value.trim(),
        chapters: collectNoteChaptersForRun(),
      }),
    });
    noteState.running = true;
    pollNoteLog();
  } catch (e) {
    toast(e.message);
    resetNoteRunUI('failed', '启动失败');
  }
}

async function notePause() {
  if (!noteState.taskId || !noteState.running) return;
  if (!confirm('暂停后可以补充课件或试卷，再继续。\n\n当前正在执行的步骤可能会被中断，确定暂停吗？')) return;
  try {
    await api(`/api/task/${noteState.taskId}/pause`, { method: 'POST' });
    toast('正在暂停，等待当前步骤收尾…', 5000);
    $('nPause').disabled = true;
  } catch (e) {
    toast(`暂停失败：${e.message}`);
    $('nPause').disabled = false;
  }
}

async function noteResume() {
  if (!noteState.taskId) return;
  const permission = $('nPermission').value;
  if (permission === 'danger-full-access' &&
      !confirm('完全访问会关闭 DSH 的命令沙箱和审批，模型可以执行任意本机命令。\n\n继续使用完全访问吗？')) {
    return;
  }
  $('nPauseBox').hidden = true;
  $('nResult').hidden = true;
  $('nRun').disabled = true;
  $('nCancel').hidden = false;
  $('nPause').hidden = false;
  $('nPause').disabled = false;
  $('nLogState').textContent = '继续中…';
  setState('running', '继续中…');
  noteState.running = true;
  noteState.logSeq = 0;
  appendNoteLog([[0, 'app', '===== 继续上一次 DSH 会话 =====']]);
  setNoteProgress({
    pct: 2,
    stage: '继续 DSH 会话',
    state: 'running',
    elapsed: 0,
    complete: false,
    steps: [
      { key: 'start', label: '继续 DSH 会话', state: 'active' },
      { key: 'outline', label: '抽取课件 · 建立大纲', state: 'pending' },
      { key: 'analysis', label: '分析考点 · 统计考频', state: 'pending' },
      { key: 'chapters', label: '逐章撰写笔记', state: 'pending' },
      { key: 'appendix', label: '附录 · 公式口诀', state: 'pending' },
      { key: 'finish', label: '笔记完成', state: 'pending' },
    ],
  });
  try {
    await api(`/api/task/${noteState.taskId}/resume`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        info: readNoteInfo(),
        permission_mode: permission,
        api_key: $('nApiKey').value.trim(),
        extra: $('nExtra').value.trim(),
        chapters: collectNoteChaptersForRun(),
      }),
    });
    pollNoteLog();
  } catch (e) {
    noteState.running = false;
    toast(`继续失败：${e.message}`);
    resetNoteRunUI('paused', '已暂停');
    showNotePaused($('nPauseReason').textContent);
  }
}

async function noteEndPaused() {
  if (!noteState.taskId) return;
  if (!confirm('结束本次任务？已经生成的笔记会保留，但之后不能再从当前会话继续。')) return;
  try {
    await api(`/api/task/${noteState.taskId}/cancel`, { method: 'POST' });
    $('nPauseBox').hidden = true;
    resetNoteRunUI('idle', '已结束');
    toast('已结束本次任务');
  } catch (e) {
    toast(`结束失败：${e.message}`);
  }
}

function appendNoteLog(lines) {
  const box = $('nLog');
  const frag = document.createDocumentFragment();
  for (const [, stream, text] of lines) {
    const span = document.createElement('span');
    span.className = `s-${stream}`;
    span.textContent = text + '\n';
    frag.appendChild(span);
  }
  box.appendChild(frag);
  box.scrollTop = box.scrollHeight;
}

async function pollNoteLog() {
  clearInterval(noteState.timer);
  noteState.timer = setInterval(async () => {
    try {
      const data = await api(`/api/task/${noteState.taskId}/log?from=${noteState.logSeq}`);
      if (data.lines.length) {
        appendNoteLog(data.lines);
        noteState.logSeq = data.total;
      }
      noteState.files = data.files || [];
      if (data.progress) setNoteProgress(data.progress);
      setNoteUsage(data.usage);
      if (data.state !== 'running') {
        clearInterval(noteState.timer);
        noteState.running = false;
        if (data.state === 'done') {
          resetNoteRunUI('done', '已完成');
          showNoteResult(data.files || [], !data.progress || data.progress.complete);
        } else if (data.state === 'paused') {
          resetNoteRunUI('paused', '已暂停');
          showNotePaused(data.pause_reason || '');
        } else if (data.state === 'canceled') {
          resetNoteRunUI('idle', '已中止');
          if ((data.files || []).length) showNoteResult(data.files, false);
        } else {
          resetNoteRunUI('failed', '失败');
          if ((data.files || []).length) showNoteResult(data.files, false);
          $('nLogState').textContent = '失败，看日志最后几行';
        }
      }
    } catch (e) {
      clearInterval(noteState.timer);
      noteState.running = false;
      resetNoteRunUI('failed', '连接中断');
    }
  }, 1200);
}

function fmtNoteEta(p) {
  if (p.state !== 'running' || p.complete) return '';
  const left = Math.max(0, 1800 - (p.elapsed || 0));
  if (left > 120) return `预计还要约 ${Math.ceil(left / 60)} 分钟`;
  return '快好了';
}

function renderNoteSteps(steps) {
  const ol = $('nSteps');
  ol.innerHTML = '';
  if (!Array.isArray(steps) || !steps.length) return;
  for (const s of steps) {
    const li = document.createElement('li');
    li.className = `pstep ${s.state || 'pending'}`;
    li.title = s.label || '';
    const dot = document.createElement('i');
    const label = document.createElement('span');
    label.textContent = s.label || '';
    li.append(dot, label);
    ol.appendChild(li);
  }
}

function setNoteUsage(usage) {
  const el = $('nTokenLine');
  if (!usage || !usage.steps) {
    el.hidden = true;
    el.textContent = '';
    return;
  }
  const parts = [
    `输入 ${fmtNum(usage.inputTokens)}`,
    `输出 ${fmtNum(usage.outputTokens)}`,
  ];
  if (usage.cacheReadTokens) parts.push(`缓存读 ${fmtNum(usage.cacheReadTokens)}`);
  if (usage.cacheWriteTokens) parts.push(`缓存写 ${fmtNum(usage.cacheWriteTokens)}`);
  parts.push(`总计 ${fmtNum(usage.totalTokens)}`);
  el.hidden = false;
  el.textContent = `Token 用量（${usage.steps} 步）：` + parts.join(' · ');
}

function setNoteProgress(p) {
  if (!p) return;
  const box = $('nProgress');
  const pct = Math.max(0, Math.min(100, Math.round(p.pct || 0)));
  const complete = !!p.complete || (pct >= 100 && p.state === 'done');
  const bad = p.state === 'failed' || p.state === 'canceled';
  const paused = p.state === 'paused';
  box.hidden = false;
  box.classList.toggle('full', complete);
  box.classList.toggle('bad', bad);
  box.classList.toggle('paused', paused);
  box.setAttribute('aria-valuenow', String(pct));
  $('nFill').style.width = pct + '%';
  $('nPct').textContent = pct + '%';
  $('nStage').textContent = complete ? '✅ 复习笔记已完成' : (p.stage || '');

  const meta = [];
  if (p.elapsed) meta.push(`已用时 ${formatDuration(p.elapsed)}`);
  if (p.chapters) meta.push(`已完成 ${p.chapters} 章`);
  const eta = fmtNoteEta({ ...p, complete });
  if (eta) meta.push(eta);
  if (complete) meta.push('笔记文件已生成');
  $('nMeta').textContent = meta.join(' · ');

  updateTopProgress(pct, complete, bad, paused);
  renderNoteSteps(p.steps || []);
}

function resetNoteProgress() {
  const box = $('nProgress');
  box.hidden = true;
  box.classList.remove('full', 'bad', 'paused');
  box.setAttribute('aria-valuenow', '0');
  $('nFill').style.width = '0%';
  $('nPct').textContent = '0%';
  $('nStage').textContent = '准备中…';
  $('nMeta').textContent = '';
  $('nSteps').innerHTML = '';
  if (state.mode === 'notes') {
    const top = $('topProgress');
    top.hidden = true;
    top.classList.remove('full', 'bad', 'paused');
    $('topFill').style.width = '0%';
  }
  setNoteUsage(null);
}

function resetNoteRunUI(pill, text) {
  setState(pill, text);
  $('nRun').disabled = pill === 'paused' || !noteState.skillOk ||
    !noteState.materials.some((m) => noteRoleOf(m) === 'courseware');
  $('nCancel').hidden = true;
  $('nPause').hidden = true;
  $('nPause').disabled = false;
  $('nPauseBox').hidden = pill !== 'paused';
  $('nLogState').textContent = text;
  if (pill === 'done') {
    $('nRunHint').textContent = '复习笔记已生成，见下方结果';
  } else if (pill === 'paused') {
    $('nRunHint').textContent = '已暂停；补充课件或试卷后点「继续写笔记」';
  } else {
    renderNoteMats();
  }
}

function showNotePaused(reason) {
  $('nPauseReason').textContent = reason || '等待你完成操作或补充材料。';
  $('nPauseBox').hidden = false;
}

function noteFileRel(f) {
  if (f && f.path) return f.path;
  return `输出/复习笔记/${(f && f.name) || ''}`;
}

function showNoteResult(files, complete = true) {
  const box = $('nResult');
  const actions = $('nResultActions');
  actions.innerHTML = '';
  const all = Array.isArray(files) ? files : [];
  const md = all.filter((f) => /\.md$/i.test(f.name || ''));
  const readme = md.find((f) => (f.name || '').toLowerCase() === 'readme.md');
  const analysis = md.find((f) => (f.name || '').startsWith('00-'));
  const docx = all.find((f) => /\.docx$/i.test(f.name || ''));
  const pdf = all.find((f) => /\.pdf$/i.test(f.name || ''));
  if (!complete) {
    $('nResultTitle').textContent =
      `⚠ 运行结束，但笔记不完整：找到 ${md.length} 个 Markdown 文件`;
    $('nResultTitle').style.color = 'var(--amber)';
  } else {
    $('nResultTitle').textContent = md.length
      ? `✅ 复习笔记已完成：${md.length} 个 Markdown 文件`
      : '⚠ 运行结束，但没在输出目录找到笔记文件';
    $('nResultTitle').style.color = md.length ? '' : 'var(--amber)';
  }

  const mk = (label, cls, fn) => {
    const b = document.createElement('button');
    b.className = `btn ${cls}`;
    b.textContent = label;
    b.onclick = fn;
    actions.appendChild(b);
  };
  if (readme) mk('📖 打开 README', 'primary', () => openNoteFile(readme));
  if (analysis) mk('📊 考试分析', 'ghost', () => openNoteFile(analysis));
  if (md.length) {
    if (docx) mk('📘 打开整合 Word', 'ghost', () => openNoteFile(docx));
    else mk('📘 导出整合 Word', 'ghost', () => exportNote('docx'));
    if (pdf) mk('📕 打开整合 PDF', 'ghost', () => openNoteFile(pdf));
    else mk('📕 导出整合 PDF', 'ghost', () => exportNote('pdf'));
  }
  mk('📂 笔记目录', 'ghost', () => openNoteTarget('notes'));
  mk('🗂 输出目录', 'ghost', () => openNoteTarget('out'));

  if (md.length) {
    const list = document.createElement('div');
    list.className = 'note-result-files';
    md.slice(0, 14).forEach((f) => {
      const row = document.createElement('div');
      row.className = 'note-file';
      const nm = document.createElement('span');
      nm.className = 'nf-name';
      nm.textContent = f.rel || f.name;
      const sz = document.createElement('span');
      sz.className = 'nf-size';
      sz.textContent = f.size || '';
      row.append(nm, sz);
      row.onclick = () => openNoteFile(f);
      list.appendChild(row);
    });
    if (md.length > 14) {
      const more = document.createElement('div');
      more.className = 'muted small';
      more.textContent = `……还有 ${md.length - 14} 个文件，见「笔记目录」`;
      list.appendChild(more);
    }
    actions.appendChild(list);
  }
  box.hidden = false;
}

async function openNoteFile(f) {
  if (!noteState.taskId) return;
  try {
    await api(`/api/task/${noteState.taskId}/open`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ target: 'file', path: noteFileRel(f) }),
    });
  } catch (e) { toast(e.message); }
}

async function openNoteTarget(target) {
  if (!noteState.taskId) return toast('还没有笔记任务');
  try {
    await api(`/api/task/${noteState.taskId}/open`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ target }),
    });
  } catch (e) { toast(e.message); }
}

async function exportNote(format) {
  if (!noteState.taskId) return;
  if (noteState.exporting) return toast('正在生成整合版，请稍候…');
  noteState.exporting = true;
  toast(format === 'pdf'
    ? '正在生成整合 Word 并转成 PDF，首次可能较慢…'
    : '正在生成整合 Word…', 15000);
  try {
    await api(`/api/task/${noteState.taskId}/note/export`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ format }),
    });
    const full = await api(`/api/task/${noteState.taskId}`);
    noteState.files = full.task.files || [];
    const prog = full.task.progress || {};
    const complete = prog.complete !== undefined
      ? !!prog.complete
      : noteState.files.some((f) => /\.md$/i.test(f.name || ''));
    showNoteResult(noteState.files, complete);
    toast(format === 'pdf' ? '整合 PDF 已生成' : '整合 Word 已生成', 5000);
  } catch (e) {
    toast(`导出失败：${e.message}`, 6000);
  } finally {
    noteState.exporting = false;
  }
}

async function restoreNoteRun(task) {
  $('nLog').textContent = '';
  $('nLogbox').hidden = true;
  $('nResult').hidden = true;
  $('nPauseBox').hidden = true;
  $('nLogState').textContent = '';
  let data = null;
  try {
    data = await api(`/api/task/${task.id}/log?from=0`);
  } catch (e) { return; }
  noteState.logSeq = data.total || 0;
  if (data.usage) setNoteUsage(data.usage);
  if (data.progress && (data.state === 'running' || data.progress.pct > 0)) {
    setNoteProgress(data.progress);
  }
  const lines = data.lines || [];
  if (lines.length) {
    $('nLogbox').hidden = false;
    $('nLog').textContent = '';
    appendNoteLog(lines.slice(-800));
  }
  if (data.state === 'running' && !noteState.running) {
    noteState.running = true;
    $('nCancel').hidden = false;
    $('nPause').hidden = false;
    $('nRun').disabled = true;
    $('nLogbox').hidden = false;
    pollNoteLog();
  } else if (data.state === 'paused') {
    resetNoteRunUI('paused', '已暂停');
    showNotePaused(data.pause_reason || '');
  } else if (data.state === 'done' ||
             (data.state === 'idle' && data.progress && data.progress.complete)) {
    resetNoteRunUI('done', '已完成');
    showNoteResult(data.files || task.files || [],
                   !data.progress || !!data.progress.complete);
  } else if (data.state === 'failed' || data.state === 'canceled') {
    resetNoteRunUI(data.state === 'failed' ? 'failed' : 'idle',
                   data.state === 'failed' ? '失败' : '已中止');
    if ((data.files || []).length) showNoteResult(data.files, false);
  }
}

function blankNoteTask() {
  noteState.taskId = null;
  noteState.materials = [];
  noteState.files = [];
  noteState.running = false;
  noteState.chapterCandidates = [];
  noteState.savedChapters = null;
  noteState.chaptersTouched = false;
  noteState.chaptersExplicit = false;
  noteState.chapterSeq++;
  clearInterval(noteState.timer);
  noteState.logSeq = 0;
  $('nChapterCustom').value = '';
  $('nCourseRange').value = '';
  $('nCourse').value = '';
  $('nExamType').value = '期末';
  $('nExamDate').value = '';
  $('nOpenBook').value = '闭卷';
  $('nQuestionTypes').value = '';
  $('nExtra').value = '';
  renderNoteMats();
  renderNoteChapters([], null);
  $('nLogbox').hidden = true;
  $('nLog').textContent = '';
  $('nResult').hidden = true;
  $('nPauseBox').hidden = true;
  resetNoteProgress();
  resetNoteRunUI('idle', '未开始');
}

/* ---------------- 自动复现 ---------------- */
const rstate = {
  running: false, timer: null, logSeq: 0,
  stepsDirty: false, env: null, testUrl: null,
};

const EXT_RUNNER = {
  '.m': 'matlab', '.mlx': 'matlab', '.mlapp': 'matlab',
  '.vi': 'labview', '.lvproj': 'labview', '.lvlb': 'labview', '.ctl': 'labview',
  '.dwg': 'cad', '.dxf': 'cad', '.step': 'cad', '.stp': 'cad', '.iges': 'cad',
  '.igs': 'cad', '.stl': 'cad', '.sldprt': 'cad', '.sldasm': 'cad', '.slddrw': 'cad',
};

const REPLAY_DEFAULTS = {
  matlab: '# MATLAB 批处理：运行目标 .m，自动把所有图窗导出为截图\nmatlab_batch',
  labview: 'launch\nwait 15\nactivate\nshot 打开VI\nkey ^r\nwait 6\nshot 运行前面板\nwait 5\nshot 运行结果\nkill',
  cad: 'launch\nwait 25\nshot 打开图纸\nwait 10\nshot 图纸视图\nkill',
  serial: 'serial_open\nwait 2\nserial_read 10',
  generic: 'launch\nwait 8\nshot 启动界面\nwait 5\nshot 运行结果\nkill',
};

function enableReplayCard(on) {
  $('card2b').classList.toggle('disabled', !on);
}

function runnerSel() { return $('rRunner').value; }

function guessRunner() {
  if (runnerSel() !== 'auto') return runnerSel();
  const rel = $('rFile').value;
  const mat = state.materials.find((m) => m.path === rel);
  const name = ((mat && mat.name) || '').toLowerCase();
  const dot = name.lastIndexOf('.');
  const ext = dot >= 0 ? name.slice(dot) : '';
  return EXT_RUNNER[ext] || 'generic';
}

function fillDefaultSteps(force = false) {
  if (!force && rstate.stepsDirty) return;
  const r = runnerSel() === 'auto' ? guessRunner() : runnerSel();
  $('rSteps').value = REPLAY_DEFAULTS[r] || '';
  rstate.stepsDirty = false;
}

async function loadReplayEnv() {
  if (!state.taskId) return;
  try {
    const d = await api(`/api/task/${state.taskId}/replay/env`);
    rstate.env = d;
    const sel = $('rFile');
    const prev = sel.value;
    sel.innerHTML = '<option value="">（无）</option>';
    for (const c of d.candidates || []) {
      const o = document.createElement('option');
      o.value = c.path;
      o.textContent = `${c.name}（${c.kind}）`;
      sel.appendChild(o);
    }
    if ([...sel.options].some((o) => o.value === prev)) sel.value = prev;
    const ps = $('rPort');
    const prevPort = ps.value;
    ps.innerHTML = '<option value="">（不使用）</option>';
    for (const p of (d.env && d.env.serial_ports) || []) {
      const o = document.createElement('option');
      o.value = p;
      o.textContent = p;
      ps.appendChild(o);
    }
    if ([...ps.options].some((o) => o.value === prevPort)) ps.value = prevPort;
    const tools = (d.env && d.env.tools) || {};
    if (!$('rExe').value.trim()) {
      const r = runnerSel() === 'auto' ? guessRunner() : runnerSel();
      const hit = { matlab: tools.matlab, labview: tools.labview, cad: tools.cad }[r];
      if (hit) $('rExe').placeholder = `自动探测到：${hit}`;
    }
  } catch (e) { /* 环境探测失败不阻塞其它功能 */ }
}

function setReplayProgress(p) {
  const box = $('rProgress');
  if (!p) { box.hidden = true; return; }
  const pct = Math.max(0, Math.min(100, Math.round(p.pct || 0)));
  const bad = p.state === 'failed' || p.state === 'canceled';
  const done = p.state === 'done';
  box.hidden = false;
  box.classList.toggle('full', done);
  box.classList.toggle('bad', bad);
  box.setAttribute('aria-valuenow', String(pct));
  $('rFill').style.width = pct + '%';
  $('rPct').textContent = pct + '%';
  $('rStage').textContent = done ? '✅ 复现完成' : (p.stage || '');
  $('rMeta').textContent = p.summary || '';
}

function appendReplayLog(lines) {
  const box = $('rLog');
  const frag = document.createDocumentFragment();
  for (const [, stream, text] of lines) {
    const span = document.createElement('span');
    span.className = `s-${stream}`;
    span.textContent = text + '\n';
    frag.appendChild(span);
  }
  box.appendChild(frag);
  box.scrollTop = box.scrollHeight;
}

function artUrl(a) {
  return `/api/file/${state.taskId}/${a.path.split('/').map(encodeURIComponent).join('/')}`;
}

function renderReplayArtifacts(arts) {
  const wrap = $('rArt');
  wrap.innerHTML = '';
  if (!arts || !arts.length) { wrap.hidden = true; return; }
  wrap.hidden = false;
  for (const a of arts) {
    const isImg = /\.(png|jpe?g|gif|webp)$/i.test(a.name);
    const item = document.createElement('div');
    item.className = isImg ? 'shot' : 'filechip';
    if (isImg) {
      const img = document.createElement('img');
      img.src = artUrl(a);
      img.title = a.name;
      img.onclick = () => window.open(img.src, '_blank');
      const cap = document.createElement('div');
      cap.className = 'cap';
      cap.textContent = a.name;
      item.append(img, cap);
    } else {
      item.textContent = `${a.kind === '复现截图' ? '🖼' : '📃'} ${a.name}`;
      item.title = '点击查看';
      item.onclick = () => window.open(artUrl(a), '_blank');
    }
    wrap.appendChild(item);
  }
}

function setReplayRunning(on) {
  rstate.running = on;
  $('btnReplay').disabled = on;
  $('btnReplayStop').hidden = !on;
  $('rLogState').textContent = on ? '运行中…' : $('rLogState').textContent;
  if (on) setState('running', '复现中…');
}

function resetReplayUI() {
  clearInterval(rstate.timer);
  rstate.running = false;
  rstate.logSeq = 0;
  $('btnReplay').disabled = false;
  $('btnReplayStop').hidden = true;
  $('rLogbox').hidden = true;
  $('rLog').textContent = '';
  $('rLogState').textContent = '';
  $('rProgress').hidden = true;
  $('rArt').hidden = true;
  $('rArt').innerHTML = '';
  $('rTestWrap').hidden = true;
  if (rstate.testUrl) { URL.revokeObjectURL(rstate.testUrl); rstate.testUrl = null; }
  setState('idle', '未开始');
}

function replayRestore(replay) {
  if (!replay) return;
  renderReplayArtifacts(replay.artifacts || []);
  if (replay.state && replay.state !== 'idle') setReplayProgress(replay);
  if (replay.state === 'running' && !rstate.running) {
    $('rLogbox').hidden = false;
    setReplayRunning(true);
    pollReplay();
  } else if (replay.state && replay.state !== 'idle') {
    $('rLogState').textContent = {
      done: '已完成', failed: '失败', canceled: '已停止',
    }[replay.state] || '';
    if (replay.summary) {
      $('rLogbox').hidden = false;
      $('rLogState').textContent += ` · ${replay.summary}`;
    }
  }
}

async function startReplay() {
  if (rstate.running) return toast('复现已经在进行中了');
  if (state.running) return toast('报告正在生成中，不能同时复现');
  if (noteState.running) return toast('复习笔记正在生成中，不能同时复现');
  if (!state.taskId) {
    const tid = await makeCover(true);
    if (!tid) return;
  }
  const plan = {
    runner: runnerSel(),
    file: $('rFile').value,
    exe: $('rExe').value.trim(),
    args: $('rArgs').value.trim(),
    window: $('rWindow').value.trim(),
    shots: parseInt($('rShots').value, 10) || 2,
    interval: parseFloat($('rInterval').value) || 5,
    steps: $('rSteps').value,
    keep_open: false,
    serial: { port: $('rPort').value, baud: parseInt($('rBaud').value, 10) || 9600 },
  };
  if (plan.runner === 'serial' && !plan.serial.port) return toast('串口复现需要先选择 COM 口');
  if (plan.runner === 'matlab' && !plan.file && !plan.exe) return toast('MATLAB 批处理需要先选择一个 .m/.mlx 文件');
  try {
    const d = await api(`/api/task/${state.taskId}/replay/start`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(plan),
    });
    $('rLogbox').hidden = false;
    $('rLog').textContent = '';
    rstate.logSeq = 0;
    setReplayRunning(true);
    toast(`开始复现（${d.steps} 步）· 期间别动鼠标键盘`);
    pollReplay();
  } catch (e) { toast(e.message); }
}

async function pollReplay() {
  clearInterval(rstate.timer);
  rstate.timer = setInterval(async () => {
    try {
      const d = await api(`/api/task/${state.taskId}/replay/state?from=${rstate.logSeq}`);
      if (d.lines && d.lines.length) {
        appendReplayLog(d.lines);
        rstate.logSeq = d.total;
      }
      setReplayProgress(d);
      renderReplayArtifacts(d.artifacts || []);
      if (d.state !== 'running') {
        clearInterval(rstate.timer);
        rstate.running = false;
        $('btnReplay').disabled = false;
        $('btnReplayStop').hidden = true;
        $('rLogState').textContent =
          d.state === 'done' ? '已完成' : d.state === 'canceled' ? '已停止' : '失败';
        setState('idle', d.state === 'done' ? '已完成' : '未开始');
        if (d.state === 'done') toast(`✅ 复现完成：${d.summary || ''}`, 4200);
        else if (d.state === 'canceled') toast('复现已停止');
        else toast(`复现未完成：${d.summary || '看日志最后几行'}`, 5200);
        const full = await api(`/api/task/${state.taskId}`);
        state.materials = full.task.materials || [];
        renderMats();
        loadReplayEnv();
      }
    } catch (e) {
      clearInterval(rstate.timer);
      rstate.running = false;
      $('btnReplay').disabled = false;
      $('btnReplayStop').hidden = true;
      toast(`复现状态获取失败：${e.message}`);
    }
  }, 1000);
}

async function stopReplay() {
  if (!confirm('确定要停止复现吗？已抓到的截图会保留。')) return;
  try {
    await api(`/api/task/${state.taskId}/replay/stop`, { method: 'POST' });
    toast('已请求停止…');
  } catch (e) { toast(e.message); }
}

async function testShot() {
  toast('正在抓取屏幕…');
  try {
    const r = await fetch('/api/replay/testshot');
    if (!r.ok) {
      let msg = `HTTP ${r.status}`;
      try { msg = (await r.json()).error || msg; } catch (_) { /* keep */ }
      throw new Error(msg);
    }
    const blob = await r.blob();
    if (rstate.testUrl) URL.revokeObjectURL(rstate.testUrl);
    rstate.testUrl = URL.createObjectURL(blob);
    $('rTestImg').src = rstate.testUrl;
    $('rTestWrap').hidden = false;
    toast('已抓屏：在图上量好坐标，填进步骤里的 click X Y');
  } catch (e) { toast(`抓屏失败：${e.message}`); }
}

/* ---------------- 设置面板 ---------------- */
async function openConfigPanel() {
  try {
    const d = await api('/api/config');
    configState.fields = d.fields || [];
    configState.values = d.values || {};
    configState.effective = d.effective || {};
    configState.path = d.path || '';
    renderConfigFields();
    $('configWarn').hidden = true;
    $('configWarn').textContent = '';
    $('configPath').textContent = configState.path;
    $('configModal').hidden = false;
  } catch (e) {
    const msg = String(e.message || e);
    if (msg.includes('404')) {
      toast('当前运行的后端还是旧版本，没有设置接口。请完全退出 ReportWriter 后重新启动。', 7000);
    } else {
      toast(`读取设置失败：${msg}`);
    }
  }
}

function renderConfigFields() {
  const box = $('configFields');
  box.innerHTML = '';
  const groups = new Map();
  for (const f of configState.fields) {
    if (!groups.has(f.group)) groups.set(f.group, []);
    groups.get(f.group).push(f);
  }
  for (const [group, fields] of groups) {
    const sec = document.createElement('div');
    sec.className = 'config-group';
    const h = document.createElement('h3');
    h.textContent = group;
    sec.appendChild(h);
    const grid = document.createElement('div');
    grid.className = 'config-grid';
    for (const f of fields) {
      const wrap = document.createElement('label');
      wrap.className = 'field' + (f.wide ? ' wide' : '') + (f.type === 'bool' ? ' chk-field' : '');
      const lab = document.createElement('span');
      lab.textContent = f.label;
      wrap.appendChild(lab);
      let v = configState.values[f.key];
      let input;
      if (f.type === 'bool') {
        const chk = document.createElement('span');
        chk.className = 'chk';
        input = document.createElement('input');
        input.type = 'checkbox';
        input.checked = v === true || v === 1 || String(v).toLowerCase() === 'true';
        chk.append(input, document.createTextNode(' 启用'));
        wrap.appendChild(chk);
      } else if (f.type === 'select') {
        input = document.createElement('select');
        const opts = f.options || [];
        for (const o of opts) {
          const op = document.createElement('option');
          op.value = o.value;
          op.textContent = o.label;
          input.appendChild(op);
        }
        if (!opts.some((o) => o.value === v) && opts.length) v = opts[0].value;
        input.value = v;
      } else if (f.type === 'number') {
        input = document.createElement('input');
        input.type = 'number';
        if (f.min !== undefined) input.min = f.min;
        if (f.max !== undefined) input.max = f.max;
        if (f.step !== undefined) input.step = f.step;
        input.value = v;
      } else if (f.type === 'color') {
        input = document.createElement('input');
        input.type = 'color';
        input.value = /^#[0-9a-fA-F]{6}$/.test(v || '') ? v : '#C41E23';
      } else {
        input = document.createElement('input');
        input.type = 'text';
        input.value = v == null ? '' : v;
        input.spellcheck = false;
      }
      input.dataset.key = f.key;
      if (f.type !== 'bool') wrap.appendChild(input);
      if (f.hint) {
        const hint = document.createElement('div');
        hint.className = 'hint';
        hint.textContent = f.hint;
        wrap.appendChild(hint);
      }
      grid.appendChild(wrap);
    }
    sec.appendChild(grid);
    box.appendChild(sec);
  }
}

function collectConfigValues() {
  const values = {};
  document.querySelectorAll('#configFields [data-key]').forEach((el) => {
    const key = el.dataset.key;
    if (el.type === 'checkbox') values[key] = el.checked;
    else if (el.type === 'number') values[key] = el.value === '' ? '' : Number(el.value);
    else values[key] = el.value;
  });
  return values;
}

function applyConfigResponse(d) {
  const changed = new Set(d.changed || []);
  const eff = d.effective || {};
  const vals = d.values || {};
  if (changed.has('note_skill_root')) {
    noteState.skillRoot = eff.note_skill_root || '';
    noteState.skillOk = !!eff.note_skill_ok;
    $('nSkillPath').textContent = noteState.skillOk
      ? noteState.skillRoot
      : `未找到 exam-cram-notes 的 SKILL.md（当前：${noteState.skillRoot || '未配置'}）`;
    $('nSkillPath').style.color = noteState.skillOk ? '' : 'var(--red)';
    $('nSkillTip').textContent = noteState.skillOk
      ? 'exam-cram-notes skill · 全自动五阶段'
      : '⚠ 未找到 exam-cram-notes skill';
    renderNoteMats();
  }
  if (changed.has('python') && eff.python) {
    const py = String(eff.python).split(/[\\/]/).pop();
    $('footInfo').textContent = `DSH · nuist-stem-lab-report · ${py}`;
    $('nFootInfo').textContent = `DSH · exam-cram-notes · ${py}`;
  }
  if (changed.has('dsh_permission_mode')) {
    const perm = vals.dsh_permission_mode;
    if (perm && [...$('fPermission').options].some((o) => o.value === perm)) {
      $('fPermission').value = perm;
    }
    if (perm && [...$('nPermission').options].some((o) => o.value === perm)) {
      $('nPermission').value = perm;
    }
    updatePermWarn();
    updateNotePermWarn();
  }
  if (changed.has('school_font') && vals.school_font &&
      [...$('fSchoolFont').options].some((o) => o.value === vals.school_font)) {
    $('fSchoolFont').value = vals.school_font;
  }
  if (changed.has('school_color') && /^#[0-9a-fA-F]{6}$/.test(vals.school_color || '')) {
    $('fSchoolColor').value = vals.school_color;
  }
  if (changed.has('school_text')) {
    $('fSchool').placeholder = `例：${vals.school_text || '南京信息工程大学'}`;
  }
  refreshPreview();
}

async function saveConfigPanel() {
  const values = collectConfigValues();
  try {
    const d = await api('/api/config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ values }),
    });
    configState.values = d.values || values;
    configState.effective = d.effective || {};
    renderConfigFields();
    applyConfigResponse(d);
    const warn = $('configWarn');
    if (d.warnings && d.warnings.length) {
      warn.hidden = false;
      warn.textContent = '⚠ ' + d.warnings.join('；');
    } else {
      warn.hidden = true;
      warn.textContent = '';
    }
    toast(d.restart ? '设置已保存；部分设置需重启软件生效' : '设置已保存', 3600);
  } catch (e) {
    toast(`保存失败：${e.message}`, 4200);
  }
}

/* ---------------- 历史任务 ---------------- */
async function openHistory() {
  try {
    const data = await api('/api/tasks');
    const body = $('modalBody');
    body.innerHTML = '';
    if (!data.tasks.length) body.textContent = '还没有历史任务';
    for (const t of data.tasks) {
      const row = document.createElement('div');
      row.className = 'task-item';
      row.innerHTML = `<div><div class="ti-main"></div><div class="ti-sub"></div></div>
        <div class="ti-side"><div class="muted"></div><button class="ti-del" title="删除这个任务及其文件夹">删除</button></div>`;
      const isNote = t.kind === 'notes' || t.kind === 'note';
      row.querySelector('.ti-main').textContent = isNote
        ? `📚 ${t.info.course || '未命名'} · 复习笔记`
        : `${t.info.course || '未命名'} · ${t.info.title || ''}`;
      row.querySelector('.ti-sub').textContent = isNote
        ? [t.info.exam_type, t.info.exam_date, t.info.open_book].filter(Boolean).join(' · ')
        : `${t.info.name || ''} ${t.info.cls || ''} ${t.info.sid || ''}`;
      row.querySelector('.ti-side .muted').textContent = (t.created || '').replace('T', ' ');
      row.querySelector('.ti-del').onclick = async (ev) => {
        ev.stopPropagation();
        await removeTask(t, row);
      };
      row.onclick = async () => {
        if (state.running || noteState.running) {
          toast('有任务正在运行，结束后再载入历史任务');
          return;
        }
        const full = await api(`/api/task/${t.id}`);
        if (full.task.kind === 'notes' || full.task.kind === 'note') {
          switchMode('notes');
          applyNoteTask(full.task, true);
          resetNoteProgress();
          await restoreNoteRun(full.task);
          $('modal').hidden = true;
          toast('已载入历史笔记任务');
          return;
        }
        switchMode('report');
        writeInfo(full.task.info);
        state.taskId = null;
        applyTask(full.task);
        refreshPreview();
        $('modal').hidden = true;
        toast('已载入历史任务');
      };
      body.appendChild(row);
    }
    $('modal').hidden = false;
  } catch (e) { toast(e.message); }
}

/* ---------------- 删除任务 ---------------- */
async function removeTask(t, row) {
  const label = (t.kind === 'notes' || t.kind === 'note')
    ? `${t.info.course || '未命名'} · 复习笔记`
    : `${t.info.course || '未命名'} · ${t.info.title || ''}`;
  if (!confirm(`删除任务「${label}」？\n连同它的整个文件夹（材料、课件、输出）一起删掉，不能恢复。`)) return;
  try {
    await api(`/api/task/${t.id}/delete`, { method: 'POST' });
    row.remove();
    if (!document.querySelector('#modalBody .task-item')) {
      $('modalBody').innerHTML = '<div class="task-empty">还没有历史任务</div>';
    }
    if (state.taskId === t.id) blankTask();
    if (noteState.taskId === t.id) blankNoteTask();
    toast('任务和它的文件夹已删除');
  } catch (e) {
    toast(`删除失败：${e.message}`);
  }
}

/* 当前任务被删掉后，把界面恢复成刚打开的样子 */
function blankTask() {
  state.taskId = null;
  state.materials = [];
  state.template = null;
  state.coverTemplate = null;
  renderMats();
  renderTemplate();
  $('coverState').textContent = '尚未生成';
  $('card2').classList.add('disabled');
  $('card3').classList.add('disabled');
  enableReplayCard(false);
  resetReplayUI();
  tpl.id = null;
  tpl.name = '';
  tpl.data = null;
  $('tplName').textContent = '';
  $('tplMap').hidden = true;
  $('tplMapList').innerHTML = '';
  $('btnTplPick').hidden = true;
  const builtin = document.querySelector('input[name="tplMode"][value="builtin"]');
  if (builtin) builtin.checked = true;
  $('previewFoot').textContent = '预览按本机字体渲染，最终以生成的 DOCX 为准';
  $('logbox').hidden = true;
  $('log').textContent = '';
  $('result').hidden = true;
  resetProgress();
  state.logSeq = 0;
  setState('idle', '未开始');
  resetRunUI('idle', '未开始');
}

/* ---------------- skill 更新检查 ---------------- */
async function checkSkillUpdate(attempt = 0) {
  try {
    const data = await api('/api/skill/update');
    if (data.checking && attempt < 20) {
      setTimeout(() => checkSkillUpdate(attempt + 1), 1200);
      return;
    }
    $('skillUpdate').hidden = !data.available;
  } catch (e) { /* 网络检查失败不打扰用户 */ }
}

async function applySkillUpdate() {
  if (state.running || noteState.running) {
    toast('有任务正在运行，结束后再更新 skill');
    return;
  }
  if (!confirm('下载并更新内置 skill？\n\n更新前会自动备份当前版本；替换失败会保留旧版。')) {
    return;
  }
  const btn = $('btnSkillUpdateApply');
  btn.disabled = true;
  btn.textContent = '更新中…';
  toast('正在下载并更新 skill，可能需要几十秒…', 30000);
  try {
    const d = await api('/api/skill/update/apply', { method: 'POST' });
    $('skillUpdate').hidden = true;
    toast(d.message || 'skill 已更新，下一次写报告时生效', 8000);
  } catch (e) {
    toast(`skill 更新失败：${e.message}`, 8000);
  } finally {
    btn.disabled = false;
    btn.textContent = '立即更新';
  }
}

/* ---------------- 启动 ---------------- */
function todayStr() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

async function boot() {
  try {
    const data = await api('/api/bootstrap');
    state.auth = data.auth || null;
    refreshAuthLine();
    const perm = data.dsh_permission_mode;
    if (perm && [...$('fPermission').options].some((o) => o.value === perm)) {
      $('fPermission').value = perm;
    }
    if (perm && [...$('nPermission').options].some((o) => o.value === perm)) {
      $('nPermission').value = perm;
    }
    updatePermWarn();
    updateNotePermWarn();
    $('fDate').value = data.today || todayStr();
    renderCoverHistory(data.cover_history || []);
    checkSkillUpdate();
    fillDefaultSteps(true);
    // 校名的默认值来自 config.json，可在界面上临时改
    if (data.school_text) $('fSchool').placeholder = `例：${data.school_text}`;
    if (data.school_font) {
      const ok = [...$('fSchoolFont').options].some((o) => o.value === data.school_font);
      if (ok) $('fSchoolFont').value = data.school_font;
    }
    if (data.school_color) $('fSchoolColor').value = data.school_color;
    const sel = $('fCourseKey');
    for (const c of data.courses) {
      const o = document.createElement('option');
      o.value = c.key;
      o.textContent = c.name;
      sel.appendChild(o);
    }
    $('footInfo').textContent =
      `DSH · nuist-stem-lab-report · ${data.python.split('\\').pop()}`;

    noteState.skillRoot = data.note_skill_root || '';
    noteState.skillOk = !!data.note_skill_ok;
    $('nSkillPath').textContent = noteState.skillOk
      ? noteState.skillRoot
      : `未找到 exam-cram-notes 的 SKILL.md。请在 config.json 把 note_skill_root 指向 skill 目录（当前：${noteState.skillRoot || '未配置'}）`;
    $('nSkillPath').style.color = noteState.skillOk ? '' : 'var(--red)';
    $('nFootInfo').textContent =
      `DSH · exam-cram-notes · ${String(data.python || '').split('\\').pop()}`;
    $('nSkillTip').textContent = noteState.skillOk
      ? 'exam-cram-notes skill · 全自动五阶段'
      : '⚠ 未找到 exam-cram-notes skill';
  } catch (e) {
    toast(`后端未就绪：${e.message}`);
  }
  refreshPreview();
  renderNoteMats();
}

/* ---------------- 事件绑定 ---------------- */
FIELDS.forEach(([, id]) => {
  $(id).addEventListener('input', schedulePreview);
  $(id).addEventListener('change', schedulePreview);
});

$('fApiKey').addEventListener('input', refreshAuthLine);
$('fPermission').addEventListener('change', updatePermWarn);

$('btnCover').onclick = () => makeCover(false);
$('fCoverHistory').addEventListener('change', (e) => {
  if (e.target.value !== '') fillCoverFromHistory(e.target.value);
});
$('btnClearCoverHistory').onclick = clearCoverHistory;
$('btnSkillUpdateApply').onclick = applySkillUpdate;
$('btnSkillUpdateDismiss').onclick = () => {
  $('skillUpdate').hidden = true;
  toast('本次启动不再提示；下次启动会重新检查');
};

$('dropzone').onclick = () => $('fileInput').click();
$('fileInput').onchange = (e) => {
  uploadFiles(e.target.files);
  e.target.value = '';
};

$('btnFolder').onclick = readFolder;
$('folderPath').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') {
    e.preventDefault();
    readFolder();
  }
});

$('btnTemplate').onclick = () => $('templateInput').click();
$('btnTemplateReplace').onclick = () => $('templateInput').click();
$('btnTemplateRemove').onclick = removeTemplate;
$('templateInput').onchange = (e) => {
  uploadTemplate(e.target.files);
  e.target.value = '';
};

['dragenter', 'dragover'].forEach((ev) =>
  $('templateBox').addEventListener(ev, (e) => {
    e.preventDefault();
    $('templateBox').classList.add('over');
  }));
['dragleave', 'drop'].forEach((ev) =>
  $('templateBox').addEventListener(ev, (e) => {
    e.preventDefault();
    $('templateBox').classList.remove('over');
  }));
$('templateBox').addEventListener('drop', (e) => uploadTemplate(e.dataTransfer.files));

['dragenter', 'dragover'].forEach((ev) =>
  $('dropzone').addEventListener(ev, (e) => {
    e.preventDefault();
    $('dropzone').classList.add('over');
  }));
['dragleave', 'drop'].forEach((ev) =>
  $('dropzone').addEventListener(ev, (e) => {
    e.preventDefault();
    $('dropzone').classList.remove('over');
  }));
$('dropzone').addEventListener('drop', (e) => uploadFiles(e.dataTransfer.files));

function clipboardFiles(e) {
  const dt = e.clipboardData;
  if (!dt) return [];
  const files = [];
  const seen = new Set();
  const add = (f) => {
    if (!f) return;
    const key = `${f.name}|${f.size}|${f.type}`;
    if (seen.has(key)) return;
    seen.add(key);
    files.push(f);
  };
  if (dt.files) for (const f of dt.files) add(f);
  if (dt.items) {
    for (const item of dt.items) {
      if (item.kind === 'file') add(item.getAsFile());
    }
  }
  return files;
}

document.addEventListener('paste', (e) => {
  if (state.mode === 'notes') return;
  const files = clipboardFiles(e);
  if (!files.length) return;
  const text = e.clipboardData ? e.clipboardData.getData('text/plain') : '';
  if (!text) e.preventDefault();
  uploadFiles(files);
});

document.addEventListener('dragover', (e) => e.preventDefault());
document.addEventListener('drop', (e) => {
  e.preventDefault();
  if (state.mode === 'notes') return;
  if (e.target.closest('#dropzone') || e.target.closest('#templateBox')) return;
  if (e.dataTransfer && e.dataTransfer.files.length) uploadFiles(e.dataTransfer.files);
});

/* ---------------- 课程封面模板事件 ---------------- */
document.querySelectorAll('input[name="tplMode"]').forEach((el) => {
  el.addEventListener('change', () => {
    const custom = tplMode() === 'custom';
    $('btnTplPick').hidden = !custom;
    $('tplMap').hidden = !custom || !tpl.data;
    $('previewFoot').textContent = custom
      ? '上方预览是内置版式示意；实际封面按你导入的课程模板生成'
      : '预览按本机字体渲染，最终以生成的 DOCX 为准';
  });
});
$('btnTplPick').onclick = () => $('tplInput').click();
$('tplInput').onchange = async () => {
  const f = $('tplInput').files[0];
  if (!f) return;
  try {
    await uploadCoverTemplate(f);
    const custom = document.querySelector('input[name="tplMode"][value="custom"]');
    if (custom) custom.checked = true;
    $('btnTplPick').hidden = false;
  } catch (e) {
    toast(`模板导入失败：${e.message}`, 4200);
  }
  $('tplInput').value = '';
};

/* ---------------- 自动复现事件 ---------------- */
$('rRunner').addEventListener('change', () => { fillDefaultSteps(); loadReplayEnv(); });
$('rFile').addEventListener('change', () => { rstate.stepsDirty = false; fillDefaultSteps(); });
$('rSteps').addEventListener('input', () => { rstate.stepsDirty = true; });
$('btnReplay').onclick = startReplay;
$('btnReplayStop').onclick = stopReplay;
$('btnTestShot').onclick = testShot;
$('btnReplayEnv').onclick = () => { loadReplayEnv(); toast('已刷新串口与软件探测结果'); };

/* ---------------- 复习笔记事件 ---------------- */
document.querySelectorAll('#topTabs .tab').forEach((btn) => {
  btn.onclick = () => switchMode(btn.dataset.mode);
});

$('nApiKey').addEventListener('input', refreshNoteAuthLine);
$('nPermission').addEventListener('change', updateNotePermWarn);

function bindNoteDrop(zoneId, inputId, role) {
  $(zoneId).onclick = () => $(inputId).click();
  $(inputId).onchange = (e) => {
    noteUpload(role, e.target.files);
    e.target.value = '';
  };
  ['dragenter', 'dragover'].forEach((ev) =>
    $(zoneId).addEventListener(ev, (e) => {
      e.preventDefault();
      $(zoneId).classList.add('over');
    }));
  ['dragleave', 'drop'].forEach((ev) =>
    $(zoneId).addEventListener(ev, (e) => {
      e.preventDefault();
      $(zoneId).classList.remove('over');
    }));
  $(zoneId).addEventListener('drop', (e) => noteUpload(role, e.dataTransfer.files));
}

bindNoteDrop('nCourseDrop', 'nCourseInput', 'courseware');
bindNoteDrop('nPaperDrop', 'nPaperInput', 'paper');

$('nCourseFolderBtn').onclick = () => noteReadFolder('courseware', 'nCourseFolder');
$('nCourseFolder').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') {
    e.preventDefault();
    noteReadFolder('courseware', 'nCourseFolder');
  }
});
$('nPaperFolderBtn').onclick = () => noteReadFolder('paper', 'nPaperFolder');
$('nPaperFolder').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') {
    e.preventDefault();
    noteReadFolder('paper', 'nPaperFolder');
  }
});

$('nCourseRangeClear').onclick = () => {
  $('nCourseRange').value = '';
  toast('已清空抽取范围');
};
$('nChapterDetect').onclick = () => loadNoteChapters();
$('nChapterAll').onclick = () => noteChapterSelectAll(true);
$('nChapterNone').onclick = () => noteChapterSelectAll(false);
$('nChapterCustom').addEventListener('input', () => {
  noteState.chaptersTouched = true;
  noteState.chaptersExplicit = $('nChapterCustom').value.trim().length > 0;
  setNoteChapterState();
});

$('nRun').onclick = noteRun;
$('nPause').onclick = notePause;
$('nResume').onclick = noteResume;
$('nEndPaused').onclick = noteEndPaused;
$('nCancel').onclick = async () => {
  if (!confirm('确定要中止本次写笔记吗？')) return;
  try {
    await api(`/api/task/${noteState.taskId}/cancel`, { method: 'POST' });
    toast('已发送中止信号');
  } catch (e) { toast(e.message); }
};
$('nOpenWork').onclick = () => openNoteTarget('dir');

$('btnRun').onclick = runTask;
$('btnPause').onclick = pauseRun;
$('btnResume').onclick = resumeTask;
$('btnEndPaused').onclick = endPaused;

$('btnCancel').onclick = async () => {
  if (!confirm('确定要中止本次写作吗？')) return;
  try {
    await api(`/api/task/${state.taskId}/cancel`, { method: 'POST' });
    toast('已发送中止信号');
  } catch (e) { toast(e.message); }
};

$('btnHistory').onclick = openHistory;
$('modalClose').onclick = () => ($('modal').hidden = true);
$('modal').onclick = (e) => { if (e.target.id === 'modal') $('modal').hidden = true; };

$('btnConfig').onclick = openConfigPanel;
$('configClose').onclick = () => ($('configModal').hidden = true);
$('configReload').onclick = openConfigPanel;
$('configSave').onclick = saveConfigPanel;
$('configModal').onclick = (e) => {
  if (e.target.id === 'configModal') $('configModal').hidden = true;
};

$('rangeClose').onclick = closeRangeDialog;
$('rangeStart').onclick = startRangeUpload;
$('rangeClearAll').onclick = () => {
  document.querySelectorAll('#rangeList input:not(:disabled)')
    .forEach((el) => { el.value = ''; });
};
$('rangeModal').onclick = (e) => {
  if (e.target.id === 'rangeModal') closeRangeDialog();
};

$('btnOpenWork').onclick = () => {
  if (!state.taskId) return toast('还没有任务');
  openTarget('dir');
};

$('btnQuit').onclick = async () => {
  if ((state.running || rstate.running || noteState.running) &&
      !confirm('还有任务在运行，确定退出吗？')) return;
  await api('/api/shutdown', { method: 'POST' }).catch(() => {});
  document.body.innerHTML =
    '<div style="display:grid;place-items:center;height:100vh;color:#8493ad;font-family:sans-serif">' +
    '软件已退出，可以关闭这个窗口了</div>';
};

document.addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') runTask();
  if (e.key === 'Escape') $('modal').hidden = true;
});

window.addEventListener('beforeunload', (e) => {
  if (state.running || rstate.running) { e.preventDefault(); e.returnValue = ''; }
});

boot();
