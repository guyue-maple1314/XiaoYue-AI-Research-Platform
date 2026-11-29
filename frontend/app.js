/* 晓悦 XiaoYue 工作台：零构建依赖 SPA。 */
'use strict';

const PHASES = ['intake','search','read','hypothesize','plan','approve','execute','analyze','review','write','archive'];
const PHASE_CN = {intake:'立项',search:'检索',read:'精读',hypothesize:'假设',plan:'方案',approve:'审批',execute:'实验',analyze:'统计',review:'审稿',write:'写作',archive:'归档',completed:'已完成'};
const ROLE_CN = {PI:'PI',检索员:'检索员',精读员:'精读员',假设生成器:'假设生成器',实验工程师:'实验工程师',统计师:'统计师',审稿人:'审稿人'};
const KIND_CN = {hypothesis:'假设', report:'报告', phase:'阶段', review:'审稿', approval:'审批', experiment:'实验', plan:'方案'};
const GRAPH_COLOR = {hypothesis:'#4f8cff', run:'#55c598', evidence:'#e2a33e'};
// 演示/截图模式：禁用 SSE 与轮询，让页面在无头浏览器中快速稳定（?nostream=1）
const NOSTREAM = new URLSearchParams(location.search).get('nostream') === '1';

const S = {
  token: localStorage.getItem('robo_token') || '',
  tid: localStorage.getItem('robo_tid') || '',
  detail: null,
  health: null,
  events: [],
  es: null,
  shownInterruptKey: '',
  decidePending: false,
  livePhase: '',
  view: 'home',
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

function currentPhase(d) {
  return S.livePhase || (d && d.phase) || ((d && d.state && d.state.phase) || '');
}

function artifactUrl(p) {
  const t = S.token ? `&token=${encodeURIComponent(S.token)}` : '';
  return `/api/artifacts?path=${encodeURIComponent(p)}${t}`;
}

function toast(title, body) {
  $('#modal-title').textContent = title;
  $('#modal-body').innerHTML = body;
  $('#modal-actions').innerHTML = '';
  const btn = document.createElement('button');
  btn.className = 'ghost';
  btn.textContent = '知道了';
  btn.onclick = () => $('#modal').classList.add('hidden');
  $('#modal-actions').appendChild(btn);
  $('#modal').classList.remove('hidden');
}

async function api(path, opts = {}) {
  const url = new URL(path, location.origin);
  if (S.token) url.searchParams.set('token', S.token);
  const headers = Object.assign({}, opts.headers || {});
  if (S.token) headers['X-API-Token'] = S.token;
  if (opts.body && !headers['Content-Type']) headers['Content-Type'] = 'application/json';
  const res = await fetch(url, Object.assign({}, opts, {headers}));
  if (res.status === 401) {
    const t = window.prompt('该服务已启用访问令牌，请输入 API Token（X-API-Token）：', S.token);
    if (t) { S.token = t; localStorage.setItem('robo_token', t); return api(path, opts); }
    throw new Error('未授权：缺少 API Token');
  }
  if (!res.ok) {
    let msg = `${res.status}`;
    try { msg += ' ' + (await res.text()).slice(0, 200); } catch (e) {}
    throw new Error(msg);
  }
  const ct = res.headers.get('content-type') || '';
  return ct.includes('json') ? res.json() : res.text();
}

/* ---------------------------------------------------------------- 初始化 */

document.addEventListener('DOMContentLoaded', init);

async function init() {
  bindUI();
  const qs = new URLSearchParams(location.search);
  applyTheme(qs.get('theme') || localStorage.getItem('robo_theme') || 'dark');
  try {
    S.health = await api('/api/health');
    const h = S.health;
    $('#health-badge').textContent = `模型 ${h.models.planner} · Key ${h.api_key_configured ? '已配置' : '未配置'}${h.auth_required ? ' · 令牌' : ''}`;
  } catch (e) {
    $('#health-badge').textContent = '后端未连接：' + e.message;
  }
  await loadProjects();
  const tid = qs.get('project') || S.tid;
  if (tid) await selectProject(tid);
  else $('#btn-delete').classList.add('hidden');  // 未选中项目时「删除项目」无意义
  if (qs.get('view')) switchView(qs.get('view'));
  if (!NOSTREAM) {
    setInterval(() => {
      if (S.tid && !document.hidden) {
        refreshDetail().catch(() => {});
        // 服务重启后左侧列表可能停在「加载失败」，轮询时顺带自动恢复
        loadProjects().catch(() => {});
      }
    }, 5000);
  }
}

function bindUI() {
  $('#tabs').addEventListener('click', (e) => {
    const btn = e.target.closest('.tab');
    if (btn) switchView(btn.dataset.view);
  });
  $('#btn-new').onclick = () => startNewResearch();
  $('#btn-delete').onclick = () => deleteProject();
  $('#btn-refresh').onclick = () => { refreshDetail().catch((e) => toast('刷新失败', esc(e.message))); };
  $('#btn-theme').onclick = () => {
    const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    applyTheme(next); localStorage.setItem('robo_theme', next);
  };
  $('#btn-create').onclick = createProject;
  $('#btn-approve').onclick = () => decide('approve');
  $('#btn-reject').onclick = () => decide('reject');
  $('#btn-clear-stream').onclick = () => { S.events = []; renderStream(); };
  $('#btn-export').onclick = exportBundle;
  $('#btn-ev-search').onclick = searchEvidence;
  $('#ev-search').addEventListener('keydown', (e) => { if (e.key === 'Enter') searchEvidence(); });
  bindImportPanel();
  $('#modal-close').onclick = () => $('#modal').classList.add('hidden');
}

function applyTheme(t) { document.documentElement.dataset.theme = t; }

function switchView(name) {
  S.view = name;
  $$('.tab').forEach((b) => b.classList.toggle('active', b.dataset.view === name));
  $$('.view').forEach((v) => v.classList.toggle('active', v.id === `view-${name}`));
  if (name === 'experiment') renderExperiment();
  if (name === 'stream') renderStream();
  if (name === 'literature') loadLocalLibrary();
  if (name === 'usage') renderUsage();
  if (name === 'graph' && S.detail) { S.graphLoaded = false; renderGraph(S.detail); }
}

/* ---------------------------------------------------------------- 项目 */

async function loadProjects() {
  try {
    const data = await api('/api/projects');
    // 评测批跑（eval-*）默认从工作台列表隐藏，演示时只展示真实研究项目；?alleval=1 可显示
    const showEval = new URLSearchParams(location.search).get('alleval') === '1';
    const projects = (data.projects || []).filter(
      (p) => showEval || !String(p.thread_id).startsWith('eval-')
    );
    const list = $('#proj-list');
    if (!projects.length) { list.innerHTML = '<div class="empty">暂无项目</div>'; return; }
    list.innerHTML = projects.map((p) => {
      const st = p.worker_status || p.phase || '';
      const cls = st === 'done' || st === 'completed' ? 'ok' : (st === 'running' || st === 'queued' ? 'run' : '');
      return `<div class="proj-item ${p.thread_id === S.tid ? 'active' : ''}" data-tid="${esc(p.thread_id)}">
        <div class="t">${esc(p.title || p.thread_id)}</div>
        <div class="m"><span>${esc(p.thread_id)}</span><span class="badge ${cls}">${esc(st)}</span></div>
        <button class="proj-del" data-tid="${esc(p.thread_id)}" title="删除该项目">✕</button>
      </div>`;
    }).join('');
    list.onclick = (e) => {
      const del = e.target.closest('.proj-del');
      if (del) {
        e.stopPropagation();
        deleteProject(del.dataset.tid);
        return;
      }
      const item = e.target.closest('.proj-item');
      if (item) selectProject(item.dataset.tid);
    };
  } catch (e) {
    $('#proj-list').innerHTML = `<div class="empty">加载失败：${esc(e.message)}<br><button id="btn-retry-projects" class="ghost small" style="margin-top:6px">重试</button></div>`;
    const retry = $('#btn-retry-projects');
    if (retry) retry.onclick = () => loadProjects();
  }
}

async function createProject() {
  const question = $('#new-question').value.trim();
  if (!question) { toast('提示', '请填写研究问题'); return; }
  const body = {
    question,
    title: $('#new-title').value.trim(),
    scenario: $('#new-scenario').value,
  };
  const btn = $('#btn-create'); btn.disabled = true; btn.textContent = '正在提交…';
  try {
    const res = await api('/api/projects', {method: 'POST', body: JSON.stringify(body)});
    S.tid = res.thread_id;
    localStorage.setItem('robo_tid', S.tid);
    S.events = [];
    $('#new-question').value = ''; $('#new-title').value = '';
    switchView('board');
    await loadProjects();
    await selectProject(S.tid);
  } catch (e) {
    toast('创建失败', esc(e.message));
  } finally {
    btn.disabled = false; btn.textContent = '启动七角色研究闭环';
  }
}

async function selectProject(tid) {
  S.tid = tid;
  localStorage.setItem('robo_tid', tid);
  S.detail = null;
  S.shownInterruptKey = '';
  S.livePhase = '';
  $$('.proj-item').forEach((el) => el.classList.toggle('active', el.dataset.tid === tid));
  connectSSE();
  await refreshDetail().catch((e) => toast('加载项目失败', esc(e.message)));
  await loadProjects();
}

/* 方案规模：从详情里的 plan.dsl_json 读出「臂 × 种子 × 轮 = run 数、单 run 步数」 */
function planScale(detail) {
  try {
    const raw = (((detail || {}).state || {}).plan || {}).dsl_json;
    if (!raw) return '';
    const dsl = JSON.parse(raw);
    const arms = (dsl.arms || []).length || 1;
    const seeds = (dsl.seeds || []).length || 1;
    const reps = Math.max(1, Number(dsl.n_repeats || 1));
    const steps = Math.max(
      Number((dsl.budget || {}).total_timesteps || 0),
      ...(dsl.arms || []).map((a) => Number((a.parameters || {}).total_timesteps || 0))
    );
    return `${arms} 臂 × ${seeds} 种子 × ${reps} 轮 = ${arms * seeds * reps} 个 run，单 run ${steps} 步`;
  } catch (e) {
    return '';
  }
}

/* 删除项目：清空记忆库与 checkpoint，前端同步清空当前选中 */
async function deleteProject(tid) {
  tid = tid || S.tid;
  if (!tid) { toast('未选择项目', '请先在左侧选择一个项目，再点「删除项目」。'); return; }
  const same = S.tid === tid;
  const title = same ? (((S.detail || {}).project || {}).title || '') : '';
  const label = title ? `「${title}」(${tid})` : tid;
  const ok = window.confirm(
    `确定删除项目 ${label}？\n\n将清空该项目的会话状态、文献与证据、实验记录，删除后无法恢复。`
  );
  if (!ok) return;
  try {
    await api(`/api/projects/${encodeURIComponent(tid)}`, {method: 'DELETE'});
  } catch (e) {
    toast('删除失败', esc(e.message));
    return;
  }
  if (same) {
    if (S.es) { S.es.close(); S.es = null; }
    S.tid = '';
    S.detail = null;
    S.events = [];
    S.shownInterruptKey = '';
    S.livePhase = '';
    localStorage.removeItem('robo_tid');
    $('#proj-title').textContent = '研究工作台';
    $('#proj-meta').textContent = '选择左侧项目，或新建一个研究';
    $('#btn-delete').classList.add('hidden');
    switchView('home');
  }
  toast('已删除', `项目 ${tid} 已删除。`);
  await loadProjects();
}

/* 新建研究：必须是「新开一页」，而不是停留在当前项目（如「岸电」）里 */
function startNewResearch() {
  if (!S.tid) {
    // 本来就没选项目：只切到新建页并把光标放到输入框
    switchView('home');
    const box = $('#new-question');
    if (box) box.focus();
    return;
  }
  if (S.es) { S.es.close(); S.es = null; }
  S.tid = '';
  S.detail = null;
  S.events = [];
  S.shownInterruptKey = '';
  S.decidePending = false;
  S.livePhase = '';
  localStorage.removeItem('robo_tid');
  // 地址栏里的 project 参数也要清掉，刷新后不会又跳回原项目
  const url = new URL(location.href);
  url.searchParams.delete('project');
  history.replaceState({}, '', url);
  $$('.proj-item').forEach((el) => el.classList.remove('active'));
  $('#proj-title').textContent = '新建研究项目';
  $('#proj-meta').textContent = '填写研究问题即可启动；左侧可随时切回已有项目';
  const wb = $('#worker-badge');
  wb.textContent = '';
  wb.classList.add('hidden');
  $('#btn-delete').classList.add('hidden');
  $('#modal').classList.add('hidden');
  resetViews();
  switchView('home');
  const q = $('#new-question');
  if (q) q.focus();
}

/* 清空所有视图里的旧项目内容，避免新建页里还残留上一个项目的数据 */
function resetViews() {
  const put = (sel, html) => { const el = $(sel); if (el) el.innerHTML = html; };
  put('#home-summary', '<div class="empty">尚未选择项目</div>');
  put('#home-pending', '<div class="empty">—</div>');
  put('#timeline', '');
  $('#board-phase').textContent = '';
  put('#board-metrics', '<div class="empty">尚未选择项目</div>');
  put('#board-pending', '');
  $('#board-approval').classList.add('hidden');
  const errBox = $('#board-error');
  if (errBox) { errBox.classList.add('hidden'); errBox.innerHTML = ''; }
  const brief = $('#board-brief');
  if (brief) brief.textContent = '';
  put('#stream', '<div class="empty">尚未选择项目。</div>');
  const dsl = $('#exp-dsl');
  if (dsl) dsl.textContent = '';
  const narr0 = $('#exp-narrative');
  if (narr0) { narr0.textContent = '方案生成后显示在这里。'; narr0.classList.add('muted'); }
  put('#runs-table', '');
  put('#papers', '<div class="empty">尚未选择项目</div>');
  put('#evidences', '');
  put('#ev-search-hits', '');
  put('#report-body', '<div class="empty">尚未选择项目</div>');
  const exp = $('#export-result');
  if (exp) exp.textContent = '';
  put('#trace-summary', '');
  put('#trace-table', '');
}

/* ---------------------------------------------------------------- SSE */

function connectSSE() {
  if (S.es) { S.es.close(); S.es = null; }
  if (!S.tid) return;
  S.events = [];
  renderStream();          // 先渲染空态：刷新/静态预览时面板不会整片空白
  if (NOSTREAM) return;
  const q = S.token ? `?token=${encodeURIComponent(S.token)}` : '';
  const es = new EventSource(`/api/projects/${encodeURIComponent(S.tid)}/events${q}`);
  const types = ['phase_transition','agent_message','tool_call','tool_result','approval_request','approval_result','hitl','run_metric','error'];
  types.forEach((t) => es.addEventListener(t, (ev) => {
    try { onEvent(t, JSON.parse(ev.data)); } catch (e) { /* 忽略坏帧 */ }
  }));
  es.addEventListener('ping', () => {});
  S.es = es;
}

function onEvent(type, payload) {
  S.events.push(payload);
  if (S.events.length > 2000) S.events.splice(0, S.events.length - 2000);
  appendMessage(type, payload);
  if (type === 'phase_transition' && payload.phase) {
    // 节点开始时就先推进时间线，不等状态落盘（长实验期间否则会一直停在上一阶段）
    S.livePhase = payload.phase;
    if (S.detail) { renderBoard(S.detail); renderHome(S.detail); }
    scheduleDetailRefresh();
  } else if (type === 'run_metric') {
    scheduleDetailRefresh();
  }
}

let refreshTimer = null;
function scheduleDetailRefresh() {
  if (refreshTimer) return;
  refreshTimer = setTimeout(() => {
    refreshTimer = null;
    refreshDetail().catch(() => {});
    loadProjects().catch(() => {});
  }, 800);
}

/* ---------------------------------------------------------------- 详情 */

async function refreshDetail() {
  if (!S.tid) return;
  const d = await api(`/api/projects/${encodeURIComponent(S.tid)}`);
  S.detail = d;
  if (!S.livePhase || d.phase === 'completed') S.livePhase = d.phase || S.livePhase;
  renderHeader(d);
  renderHome(d);
  renderBoard(d);
  renderApproval(d);
  renderLiterature(d);
  renderReport(d);
  renderGraph(d);
  if (S.view === 'experiment') renderExperiment();
}

function renderHeader(d) {
  const p = d.project || {};
  $('#btn-delete').classList.remove('hidden');
  $('#proj-title').textContent = p.title || d.thread_id;
  $('#proj-meta').textContent = [p.question, `${d.state.papers ? d.state.papers.length : 0} 篇文献`, `${d.state.evidences ? d.state.evidences.length : 0} 条证据`, `${d.state.runs ? d.state.runs.length : 0} 个 run`].filter(Boolean).join(' · ');
  const wb = $('#worker-badge');
  const st = d.worker_status || '';
  wb.className = 'badge ' + (st === 'done' ? 'ok' : st === 'running' || st === 'queued' ? 'run' : st === 'error' ? 'err' : '');
  wb.textContent = ({queued:'排队中', running:'执行中', done:'已完成', error:'出错'}[st] || st || '');
  wb.classList.toggle('hidden', !st);
  if (d.worker_error) wb.textContent += ' · ' + d.worker_error.slice(0, 60);
}

function renderHome(d) {
  const s = d.state || {};
  const a = (s.analyses || []).slice(-1)[0];
  const p = d.project || {};
  const rows = [
    ['项目', p.thread_id || d.thread_id],
    ['阶段', currentPhase(d) || '—'],
    ['统计判定', a ? (a.supported ? '支持假设' : '未支持假设') : '—'],
    ['审稿决定', s.reviews && s.reviews.length ? s.reviews.slice(-1)[0].decision : '—'],
    ['报告', s.report && s.report.markdown ? `${s.report.markdown.length} 字` : '未生成'],
  ];
  $('#home-summary').innerHTML = rows.map(([k, v]) => `<div class="k">${esc(k)}</div><div>${esc(v)}</div>`).join('');
  const pending = (d.pending || []).map(
    (i) => `<div class="item"><span class="kind">${esc(i.kind)}</span>${esc(i.text)}</div>`
  );
  const round = ((d.interrupts || [])[0] || {}).round || 1;
  if (d.interrupted) {
    pending.unshift(`<div class="item"><span class="kind">approval</span>第 ${round} 轮实验方案待审批
      <button id="btn-go-approve" class="primary small">去审批</button></div>`);
  } else if (currentPhase(d) && currentPhase(d) !== 'completed' && d.worker_status !== 'running' && (d.next || []).length) {
    pending.unshift(`<div class="item"><span class="kind">resume</span>研究停在「${esc(PHASE_CN[currentPhase(d)] || currentPhase(d))}」，可从断点继续
      <button id="btn-resume" class="primary small">继续执行</button></div>`);
  }
  $('#home-pending').innerHTML = pending.length
    ? pending.join('')
    : '<div class="empty">无未决事项</div>';
  const go = $('#btn-go-approve');
  if (go) go.onclick = () => switchView('board');
  const resume = $('#btn-resume');
  if (resume) resume.onclick = resumeProject;
}

function renderBoard(d) {
  const phase = currentPhase(d);
  const idx = phase === 'completed' ? PHASES.length : PHASES.indexOf(phase);
  $('#board-phase').textContent = PHASE_CN[phase] || phase || '—';
  $('#timeline').innerHTML = PHASES.map((p, i) => {
    const cls = i < idx ? 'done' : i === idx ? 'current' : '';
    const line = i < PHASES.length - 1 ? '<div class="tl-line"></div>' : '';
    return `<div class="tl-step ${cls}"><div class="tl-dot">${i + 1}</div><div class="tl-name">${PHASE_CN[p]}</div>${line}</div>`;
  }).join('');

  const s = d.state || {};
  const runs = s.runs || [];
  const ok = runs.filter((r) => r.status === 'success').length;
  const a = (s.analyses || []).slice(-1)[0];
  const kv = [
    ['活跃角色', S.events.length ? `${new Set(S.events.filter(e => e.data && e.data.role).map(e => e.data.role)).size} / 7` : '—（无实时事件）'],
    ['实验运行', `${ok} / ${runs.length}`],
    ['假设', s.hypotheses && s.hypotheses.length ? s.hypotheses.slice(-1)[0].id : '—'],
    ['统计', a ? (a.supported ? '支持' : '未支持') : '—'],
    ['当前任务', d.worker_status ? ({queued:'排队中',running:'执行中',done:'完成',error:'失败'}[d.worker_status] || d.worker_status) : '空闲'],
  ];
  $('#board-metrics').innerHTML = kv.map(([k, v]) => `<div class="k">${esc(k)}</div><div>${esc(v)}</div>`).join('');
  $('#board-pending').innerHTML = (d.pending || []).length
    ? d.pending.map((i) => `<div class="item"><span class="kind">${esc(KIND_CN[i.kind] || i.kind)}</span>${esc(i.text)}</div>`).join('')
    : '<div class="empty">无未决事项</div>';
  // 后台失败时把完整原因直接摆在看板上，避免只看到「当前任务：失败」无从下手
  const errBox = $('#board-error');
  if (errBox) {
    if (d.worker_status === 'error') {
      errBox.classList.remove('hidden');
      errBox.innerHTML = `<b>执行失败</b>：${esc(d.worker_error || '未返回错误信息')}
        <div class="muted small" style="margin-top:4px">处理方式：点下方「继续执行」重试；若是方案规模超限，系统会自动收敛到单机上限再跑。</div>
        <button class="primary small" style="margin-top:6px" onclick="resumeProject()">继续执行</button>`;
    } else {
      errBox.classList.add('hidden');
      errBox.innerHTML = '';
    }
  }
  $('#board-brief').textContent = d.resume_brief || '（暂无）';
}

/* ---------------------------------------------------------------- 审批 */

function approvalPayload(d) {
  const first = (d.interrupts || [])[0] || {};
  return { round: first.round || 1, plan: first.plan || {}, instruction: first.instruction || '' };
}

function armsTable(arms) {
  if (!Array.isArray(arms) || !arms.length) return '';
  const body = arms.map((a) => {
    const params = Object.entries(a.parameters || {})
      .map(([k, v]) => `${k}=${typeof v === 'object' ? JSON.stringify(v) : v}`).join(', ');
    return `<tr><td>${esc(a.name)}</td><td>${esc(a.role)}</td><td>${esc(params)}</td></tr>`;
  }).join('');
  return `<table style="margin-top:6px"><thead><tr><th>实验臂</th><th>角色</th><th>参数</th></tr></thead>
    <tbody>${body}</tbody></table>`;
}

function approvalCardHtml(d) {
  const { round, plan } = approvalPayload(d);
  const kv = [
    ['方案 ID', plan.experiment_id],
    ['名称', plan.name],
    ['环境', plan.env_id],
    ['算法', plan.algorithm],
    ['种子', Array.isArray(plan.seeds) ? `[${plan.seeds.join(', ')}]` : ''],
    ['运行数', plan.n_runs ? `${plan.n_arms} 臂 × ${plan.seeds.length} 种子 = ${plan.n_runs}` : ''],
    ['预算', plan.budget ? Object.entries(plan.budget).map(([k, v]) => `${k}=${v}`).join(', ') : ''],
    ['指标', Array.isArray(plan.metrics) ? plan.metrics.join(', ') : ''],
  ].filter(([, v]) => v !== undefined && v !== null && v !== '');
  return `<div class="narrative">${esc(plan.narrative || '（方案说明缺失，请展开技术细节查看）')}</div>
    <details class="tech" ${plan.narrative ? '' : 'open'}>
      <summary>技术细节（方案 ID / 种子 / 各组参数）</summary>
      <div class="kv">${kv.map(([k, v]) => `<div class="k">${esc(k)}</div><div>${esc(v)}</div>`).join('')}</div>
      ${armsTable(plan.arms)}
    </details>
    <p class="muted small">第 ${round} 轮方案。通过后开始执行实验；若审稿人驳回并产生修订方案，
    默认沿用本次授权自动放行（可取消下方勾选改为每轮确认）。</p>`;
}

function renderApproval(d) {
  const panel = $('#board-approval');
  if (!d.interrupted) {
    panel.classList.add('hidden');
    S.decidePending = false;
    S.shownInterruptKey = '';
    return;
  }
  panel.classList.remove('hidden');
  const html = approvalCardHtml(d);
  $('#approval-summary').innerHTML = html;
  const failed = d.worker_status === 'error';
  if (failed) S.decidePending = false;  // 后台失败时解除锁定，允许重试/驳回
  $('#approval-status').textContent = failed
    ? `执行失败：${d.worker_error || '未知错误'}`
    : (S.decidePending ? '已提交，等待执行…' : '');
  $('#btn-approve').disabled = !!S.decidePending;
  $('#btn-reject').disabled = !!S.decidePending;

  // 同一中断只弹一次；提交后不再重复弹出（等执行结束或出现新一轮方案）
  const key = JSON.stringify(d.interrupts || []).slice(0, 200);
  if (!S.decidePending && S.shownInterruptKey !== key) {
    S.shownInterruptKey = key;
    toast(`等待人工审批（第 ${approvalPayload(d).round} 轮方案）`, html);
    const box = $('#modal-actions');
    box.innerHTML = '';  // 去掉默认「知道了」，只保留审批动作
    const remember = document.createElement('label');
    remember.className = 'inline';
    remember.innerHTML = '<input type="checkbox" id="modal-remember" checked /> 后续修订自动放行';
    const ok = document.createElement('button');
    ok.className = 'primary'; ok.textContent = '通过';
    ok.onclick = () => { $('#modal').classList.add('hidden'); decide('approve'); };
    const no = document.createElement('button');
    no.className = 'danger'; no.textContent = '驳回并修订';
    no.onclick = () => { $('#modal').classList.add('hidden'); decide('reject'); };
    box.append(remember, ok, no);
  }
}

async function decide(decision) {
  if (!S.tid || S.decidePending) return;
  const box = $('#modal-remember') || $('#approve-later-revisions');
  const applyToRevisions = box ? box.checked : true;
  const reason = decision === 'reject' ? (window.prompt('驳回理由（可留空）', '') || '') : '';
  S.decidePending = true;
  $('#btn-approve').disabled = true;
  $('#btn-reject').disabled = true;
  $('#approval-status').textContent = '已提交，等待执行…';
  try {
    await api(`/api/projects/${encodeURIComponent(S.tid)}/decide`, {
      method: 'POST',
      body: JSON.stringify({decision, reason, apply_to_revisions: applyToRevisions}),
    });
    scheduleDetailRefresh();
  } catch (e) {
    S.decidePending = false;
    $('#btn-approve').disabled = false;
    $('#btn-reject').disabled = false;
    $('#approval-status').textContent = '';
    toast('提交失败', esc(e.message));
  }
}

async function resumeProject() {
  if (!S.tid) return;
  const scale = planScale(S.detail);
  const msg = scale
    ? `将从断点继续执行。\n当前方案规模：${scale}，可能消耗大量算力与时间。\n确定继续？`
    : '将从断点继续执行，可能消耗较多模型额度与算力。确定继续？';
  if (!window.confirm(msg)) return;
  try {
    await api(`/api/projects/${encodeURIComponent(S.tid)}/resume`, {method: 'POST'});
    toast('已继续执行', '后台已从断点继续，请观察研究看板。');
    scheduleDetailRefresh();
  } catch (e) {
    toast('继续失败', esc(e.message));
  }
}

/* ---------------------------------------------------------------- 消息流 */

function appendMessage(type, e) {
  const box = $('#stream');
  const placeholder = box.querySelector('.empty');
  if (placeholder) placeholder.remove();  // 有真实事件时撤掉「暂无实时事件」空态
  const role = (e.data && e.data.role) || '';
  const cls = type === 'phase_transition' ? 'phase' : type === 'error' ? 'error' : (type.startsWith('tool') ? 'tool' : '');
  const who = role ? (ROLE_CN[role] || role) : (type === 'phase_transition' ? '流程' : type);
  const tokens = e.data && (e.data.prompt_tokens || e.data.completion_tokens)
    ? `${(e.data.prompt_tokens || 0) + (e.data.completion_tokens || 0)} tok` : '';
  const meta = [PHASE_CN[e.phase] || e.phase, tokens, new Date((e.ts || Date.now() / 1000) * 1000).toLocaleTimeString()].filter(Boolean).join(' · ');
  const detail = e.data && Object.keys(e.data).length ? `<details><summary>事件数据</summary><pre>${esc(JSON.stringify(e.data, null, 2))}</pre></details>` : '';
  const div = document.createElement('div');
  div.className = `msg ${cls}`;
  div.innerHTML = `<div class="top"><span class="who">${esc(who)}</span><span class="meta">${esc(meta)}</span></div>
    <div class="body">${esc(e.message || '')}</div>${detail}`;
  box.appendChild(div);
  if ($('#auto-scroll').checked) box.scrollTop = box.scrollHeight;
}

function renderStream() {
  const box = $('#stream');
  box.innerHTML = '';
  if (!S.events.length) {
    // 空态提示：事件只在页面打开后实时推送，刷新后历史不回放，避免整片空白让人以为坏了
    box.innerHTML = `<div class="empty">暂无实时事件。${NOSTREAM ? '当前为静态预览模式（nostream=1）。' : '页面打开后产生的新事件会实时出现在这里；'}历史过程请看「研究看板」或「用量与追踪」。</div>`;
    return;
  }
  S.events.forEach((e) => appendMessage(e.type, e));
}

/* ---------------------------------------------------------------- 实验 */

let lastExperimentKey = '';
async function renderExperiment() {
  const d = S.detail; if (!d) return;
  const s = d.state || {};
  const plan = s.plan || {};
  $('#exp-dsl').textContent = plan.dsl_json || '（无实验方案）';
  const narr = $('#exp-narrative');
  if (narr) {
    narr.textContent = plan.narrative || (plan.dsl_json ? '（本方案生成于旧版本，暂无文字说明）' : '方案生成后显示在这里。');
    narr.classList.toggle('muted', !plan.narrative);
  }
  const runs = s.runs || [];
  $('#runs-table').innerHTML = `<thead><tr><th>轮次</th><th>运行</th><th>种子</th><th>状态</th><th>mean_return</th><th>success_rate</th><th>产物</th></tr></thead><tbody>` +
    runs.map((r) => `<tr><td>R${Number(r.revision || 0) + 1}</td><td>${esc(r.id)}</td><td>${esc(r.seed)}</td><td>${r.status === 'success' ? '✅' : '❌'} ${esc(r.status)}</td>
      <td>${fmt(r.metrics && r.metrics.mean_return)}</td><td>${fmt(r.metrics && r.metrics.success_rate)}</td>
      <td>${(r.artifacts || []).filter(a => a.endsWith('curves.csv')).map(a => `<a href="${artifactUrl(a)}" target="_blank">曲线</a>`).join(' ') || '—'}</td></tr>`).join('') +
    '</tbody>';
  // 多轮修订会重跑同名 run，用「轮次+状态」做缓存键，避免第二轮的曲线不再重绘
  const key = JSON.stringify(runs.map((r) => [r.id, r.revision, r.status]));
  if (key !== lastExperimentKey) { lastExperimentKey = key; await drawCurves(runs); }
}

function fmt(v) { return v == null ? '—' : (typeof v === 'number' ? v.toFixed(3) : String(v)); }

async function drawCurves(runs) {
  const canvas = $('#curve-canvas');
  const ctx = canvas.getContext('2d');
  const W = canvas.width, H = canvas.height;
  ctx.clearRect(0, 0, W, H);
  const series = {};
  for (const r of runs.filter((x) => x.status === 'success')) {
    const arm = String(r.id).split('/')[1] || 'arm';
    const path = (r.artifacts || []).find((a) => a.endsWith('curves.csv'));
    if (!path) continue;
    try {
      const text = await fetch(artifactUrl(path)).then((x) => x.text());
      const rows = text.trim().split(/\r?\n/).slice(1).map((ln) => ln.split(','));
      const pts = rows.map((c) => [Number(c[0]), Number(c[2])]).filter((p) => isFinite(p[0]) && isFinite(p[1]));
      if (pts.length) (series[arm] = series[arm] || []).push(pts);
    } catch (e) { /* 单个曲线失败不影响其它 */ }
  }
  const arms = Object.keys(series);
  if (!arms.length) { ctx.fillStyle = '#8b97a8'; ctx.font = '13px sans-serif'; ctx.fillText('暂无曲线数据', 24, 34); return; }
  const curves = {};
  for (const arm of arms) {
    const seeds = series[arm];
    const n = Math.min(...seeds.map((x) => x.length));
    curves[arm] = Array.from({length: n}, (_, i) => [seeds[0][i][0], seeds.reduce((acc, x) => acc + x[i][1], 0) / seeds.length]);
  }
  const xs = Object.values(curves).flat().map((p) => p[0]);
  const ys = Object.values(curves).flat().map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs) || 1, y0 = Math.min(...ys), y1 = Math.max(...ys) || 1;
  const L = 52, R = 16, T = 18, B = 34;
  const px = (x) => L + (x - x0) / Math.max(1e-9, x1 - x0) * (W - L - R);
  const py = (y) => H - B - (y - y0) / Math.max(1e-9, y1 - y0) * (H - T - B);

  ctx.strokeStyle = 'rgba(139,151,168,.35)'; ctx.lineWidth = 1;
  ctx.beginPath(); ctx.moveTo(L, T); ctx.lineTo(L, H - B); ctx.lineTo(W - R, H - B); ctx.stroke();
  ctx.fillStyle = '#8b97a8'; ctx.font = '11px sans-serif';
  for (let i = 0; i <= 4; i++) {
    const y = y0 + (y1 - y0) * i / 4;
    ctx.fillText(y.toFixed(1), 6, py(y) + 4);
    ctx.strokeStyle = 'rgba(139,151,168,.15)';
    ctx.beginPath(); ctx.moveTo(L, py(y)); ctx.lineTo(W - R, py(y)); ctx.stroke();
  }
  const palette = ['#4f8cff', '#55c598', '#e2a33e', '#b07aff', '#e05a5a'];
  arms.forEach((arm, i) => {
    const c = palette[i % palette.length];
    ctx.strokeStyle = c; ctx.lineWidth = 1.8; ctx.beginPath();
    curves[arm].forEach(([x, y], j) => { const X = px(x), Y = py(y); j ? ctx.lineTo(X, Y) : ctx.moveTo(X, Y); });
    ctx.stroke();
    ctx.fillStyle = c; ctx.fillRect(W - R - 120, T + 12 * i, 10, 3);
    ctx.fillStyle = '#8b97a8'; ctx.fillText(arm.slice(-24), W - R - 104, T + 12 * i + 5);
  });
  ctx.fillStyle = '#8b97a8'; ctx.fillText('timesteps', W - R - 60, H - 10);
}

/* ---------------------------------------------------------------- 文献 */

function bindImportPanel() {
  const toggle = $('#btn-import-toggle');
  if (toggle) toggle.onclick = () => $('#import-panel').classList.toggle('hidden');
  const refresh = $('#btn-local-refresh');
  if (refresh) refresh.onclick = () => loadLocalLibrary();
  const fileInput = $('#import-file');
  if (fileInput) {
    fileInput.onchange = () => {
      const file = fileInput.files && fileInput.files[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = () => {
        $('#import-text').value = String(reader.result || '');
        $('#import-result').textContent = `已读取文件：${file.name}`;
      };
      reader.onerror = () => toast('读取失败', '无法读取该文件，请改用粘贴文本');
      reader.readAsText(file, 'utf-8');  // 只读文本填充，不上传文件
    };
  }
  const btn = $('#btn-import');
  if (btn) {
    btn.onclick = (e) => {
      if (e) e.preventDefault();  // 阻止任何表单默认提交
      importBibliography();
    };
  }
}

async function importBibliography() {
  const text = ($('#import-text').value || '').trim();
  if (!text) { toast('提示', '请先粘贴题录内容或选择文件'); return; }
  const btn = $('#btn-import');
  btn.disabled = true; btn.textContent = '导入中…';
  try {
    const res = await api('/api/library/import', {
      method: 'POST',
      body: JSON.stringify({ text }),
    });
    const msg = `已导入 ${res.imported || 0} 篇（格式：${res.format || '未知'}）`;
    $('#import-result').textContent = msg;
    toast('导入完成', esc(msg));
    await loadLocalLibrary();
    await refreshDetail().catch(() => {});
  } catch (e) {
    $('#import-result').textContent = '导入失败：' + e.message;
    toast('导入失败', esc(e.message));
  } finally {
    btn.disabled = false; btn.textContent = '导入';
  }
}

/* 本地文献库（全局共享）：检索入库 + 用户导入的题录 */
async function loadLocalLibrary() {
  const box = $('#local-lib');
  if (!box) return;
  box.innerHTML = '<div class="empty">加载中…</div>';
  try {
    const data = await api('/api/library?limit=50');
    const papers = data.papers || [];
    if (!papers.length) {
      box.innerHTML = '<div class="empty">本地文献库为空。可点上方「导入题录」，把知网/EndNote/RefWorks 导出的 RIS 或 BibTeX 导入。</div>';
      return;
    }
    box.innerHTML = papers.map((p) => {
      const src = String(p.source || '');
      const tag = src.startsWith('import:') ? '导入' : (src || '检索');
      const authors = (p.authors || []).slice(0, 3).join(', ');
      const meta = [authors, p.year, p.venue].filter(Boolean).map(esc).join(' · ');
      const cited = p.citation_count == null ? '' : ` <span class="muted small">被引 ${esc(p.citation_count)}</span>`;
      return `<div class="paper">
        <div class="pt">${esc(p.title || p.paper_id)}</div>
        <div class="pa">${meta}</div>
        <div class="pa"><span class="badge">${esc(tag)}</span>${cited}</div>
      </div>`;
    }).join('');
  } catch (e) {
    box.innerHTML = `<div class="empty">加载失败：${esc(e.message)}</div>`;
  }
}

function renderLiterature(d) {
  const s = d.state || {};
  const papers = s.papers || [];
  $('#papers').innerHTML = papers.length ? papers.map((p) => `
    <div class="paper">
      <div class="pt">${esc(p.title || p.id)}</div>
      <div class="pa">${esc(p.id)} · ${esc(p.source || '')} ${p.year ? '· ' + p.year : ''}</div>
      <div class="row small">
        ${p.url ? `<a href="${esc(p.url)}" target="_blank">原文</a>` : ''}
        ${p.pdf_path ? `<a href="${artifactUrl(p.pdf_path)}" target="_blank">PDF</a>` : ''}
        ${p.abstract ? `<details><summary>摘要</summary><div class="small muted">${esc(p.abstract).slice(0, 800)}</div></details>` : ''}
      </div>
    </div>`).join('') : '<div class="empty">暂无文献</div>';

  const evs = s.evidences || [];
  $('#evidences').innerHTML = evs.map((e) => `
    <div class="ev">
      <div><span class="eid">[${esc(e.id)}]</span>
        <span class="verify ${e.anchor_verified ? 'ok' : 'no'}">${e.anchor_verified ? '已核验锚点' : '摘要级证据'}</span></div>
      <div class="claim">${esc(e.claim)}</div>
      <div class="src">${esc(e.paper_id)}${e.page ? ' · p' + e.page : ''}${e.quote ? ' · “' + esc(e.quote).slice(0, 160) + '”' : ''}</div>
      <div class="row small"><button class="ghost small" data-cite="${esc(e.id)}">查看引用回答</button></div>
    </div>`).join('') || '<div class="empty">暂无证据</div>';
  $$('#evidences [data-cite]').forEach((btn) => {
    btn.onclick = () => {
      const id = btn.dataset.cite;
      const used = S.events.filter((x) => JSON.stringify(x).includes(id)).slice(-5);
      toast('引用该证据的事件', used.length ? `<pre class="pre">${esc(JSON.stringify(used, null, 2)).slice(0, 3000)}</pre>` : '<p>当前会话事件中未出现该证据引用。</p>');
    };
  });
}

async function searchEvidence() {
  const q = $('#ev-search').value.trim();
  if (!q || !S.tid) return;
  try {
    const res = await api(`/api/projects/${encodeURIComponent(S.tid)}/search?q=${encodeURIComponent(q)}&k=5`);
    $('#ev-search-hits').innerHTML = (res.hits || []).length ? res.hits.map((h) => `
      <div class="item"><span class="eid">[${esc(h.id)}]</span>
        <span class="muted">相关度 ${h.score}</span><br/>${esc(h.text).slice(0, 240)}</div>`).join('')
      : '<div class="empty">无匹配证据</div>';
  } catch (e) { toast('检索失败', esc(e.message)); }
}

/* ---------------------------------------------------------------- 报告 */

function renderReport(d) {
  const md = ((d.state || {}).report || {}).markdown || '';
  $('#report-body').innerHTML = md ? markdownToHtml(md) : '<div class="empty">报告尚未生成</div>';
  $$('#report-body img').forEach((img) => {
    const src = img.getAttribute('src') || '';
    if (src.startsWith('figures/') && S.health && S.health.data_dir) {
      img.src = artifactUrl(`${S.health.data_dir}/figures/${src.slice('figures/'.length)}`);
    } else if (src && !src.startsWith('http') && S.health) {
      img.src = artifactUrl(`${S.health.data_dir}/${src}`);
    }
  });
}

async function exportBundle() {
  if (!S.tid) return;
  const btn = $('#btn-export'); btn.disabled = true; btn.textContent = '导出中…';
  try {
    const res = await api(`/api/projects/${encodeURIComponent(S.tid)}/export`, {method: 'POST'});
    $('#export-result').innerHTML = `已导出 ${res.n_files} 个文件 → <code>${esc(res.bundle_dir)}</code>`;
  } catch (e) { toast('导出失败', esc(e.message)); }
  finally { btn.disabled = false; btn.textContent = '导出复现包'; }
}

function markdownToHtml(md) {
  const lines = String(md).replace(/\r/g, '').split('\n');
  const out = [];
  let i = 0;
  const inline = (t) => esc(t)
    .replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>')
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/!\[([^\]]*)\]\(([^)]+)\)/g, '<img alt="$1" src="$2" />')
    .replace(/\[([A-Za-z0-9:_\-]+-ev\d+)\]/g, '<span class="ref-chip">[$1]</span>');
  while (i < lines.length) {
    const ln = lines[i];
    if (/^```/.test(ln)) {
      const buf = [];
      i++;
      while (i < lines.length && !/^```/.test(lines[i])) { buf.push(esc(lines[i])); i++; }
      i++;
      out.push(`<pre class="pre">${buf.join('\n')}</pre>`);
      continue;
    }
    if (/^\s*\|/.test(ln) && i + 1 < lines.length && /^\s*\|[\s:\-|]+\|?\s*$/.test(lines[i + 1])) {
      const head = ln.split('|').slice(1, -1).map((c) => c.trim());
      i += 2;
      const rows = [];
      while (i < lines.length && /^\s*\|/.test(lines[i])) {
        rows.push(lines[i].split('|').slice(1, -1).map((c) => c.trim()));
        i++;
      }
      out.push('<table><thead><tr>' + head.map((h) => `<th>${inline(h)}</th>`).join('') + '</tr></thead><tbody>' +
        rows.map((r) => '<tr>' + r.map((c) => `<td>${inline(c)}</td>`).join('') + '</tr>').join('') + '</tbody></table>');
      continue;
    }
    const h = /^(#{1,4})\s+(.*)$/.exec(ln);
    if (h) { out.push(`<h${h[1].length}>${inline(h[2])}</h${h[1].length}>`); i++; continue; }
    if (/^\s*[-*]\s+/.test(ln)) {
      const items = [];
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
        items.push(`<li>${inline(lines[i].replace(/^\s*[-*]\s+/, ''))}</li>`); i++;
      }
      out.push(`<ul>${items.join('')}</ul>`); continue;
    }
    if (/^\s*\d+\.\s+/.test(ln)) {
      const items = [];
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        items.push(`<li>${inline(lines[i].replace(/^\s*\d+\.\s+/, ''))}</li>`); i++;
      }
      out.push(`<ol>${items.join('')}</ol>`); continue;
    }
    if (/^>\s?/.test(ln)) { out.push(`<blockquote>${inline(ln.replace(/^>\s?/, ''))}</blockquote>`); i++; continue; }
    if (!ln.trim()) { i++; continue; }
    out.push(`<p>${inline(ln)}</p>`);
    i++;
  }
  return out.join('\n');
}

/* ---------------------------------------------------------------- 谱系图 */

function renderGraph(d) {
  if (S.view !== 'graph' && S.graphLoaded) return;
  api(`/api/projects/${encodeURIComponent(d.thread_id)}/graph`).then((g) => {
    S.graphLoaded = true;
    const svg = $('#graph-svg');
    const byKind = {hypothesis: [], run: [], evidence: []};
    (g.nodes || []).forEach((n) => { (byKind[n.kind] = byKind[n.kind] || []).push(n); });
    const cols = [['hypothesis', 100], ['run', 400], ['evidence', 760]];
    const pos = {};
    cols.forEach(([kind, x]) => {
      const list = byKind[kind] || [];
      list.forEach((n, i) => {
        pos[n.id] = {x, y: 60 + (i + 0.5) * (480 / Math.max(1, list.length))};
      });
    });
    const lines = (g.edges || []).filter((e) => pos[e.source] && pos[e.target]).map((e) => {
      const a = pos[e.source], b = pos[e.target];
      return `<path d="M${a.x + 14},${a.y} C${(a.x + b.x) / 2},${a.y} ${(a.x + b.x) / 2},${b.y} ${b.x - 14},${b.y}"
        fill="none" stroke="rgba(139,151,168,.45)" stroke-width="1" />`;
    }).join('');
    const nodes = (g.nodes || []).filter((n) => pos[n.id]).map((n) => {
      const p = pos[n.id];
      const color = GRAPH_COLOR[n.kind] || '#8b97a8';
      const label = esc(String(n.label || n.id)).slice(0, 26);
      return `<g><circle cx="${p.x}" cy="${p.y}" r="12" fill="${color}" opacity=".9" />
        <text x="${p.x + 18}" y="${p.y + 4}" class="node-label">${label}</text>
        <text x="${p.x + 18}" y="${p.y + 16}" class="node-sub">${esc(n.id).slice(0, 26)}</text></g>`;
    }).join('');
    svg.innerHTML = lines + nodes;
    $('#graph-legend').innerHTML = `<span><i style="background:${GRAPH_COLOR.hypothesis}"></i>假设</span>
      <span><i style="background:${GRAPH_COLOR.run}"></i>实验运行</span>
      <span><i style="background:${GRAPH_COLOR.evidence}"></i>证据</span>`;
  }).catch(() => {});
}

/* ---------------------------------------------------------------- 用量 */

async function renderUsage() {
  try {
    const t = await api('/api/traces?limit=100');
    const s = t.summary || {};
    $('#trace-summary').innerHTML = [
      ['调用次数', s.calls ?? 0], ['总 token', s.tokens ?? 0],
      ['缓存命中', s.cached ?? 0], ['失败', s.errors ?? 0], ['平均耗时', (s.avg_latency_ms ?? 0) + ' ms'],
    ].map(([k, v]) => `<div class="k">${esc(k)}</div><div>${esc(v)}</div>`).join('');
    $('#trace-table').innerHTML = '<thead><tr><th>时间</th><th>角色</th><th>用途</th><th>prompt</th><th>completion</th><th>耗时</th><th>缓存</th><th>状态</th></tr></thead><tbody>' +
      (t.traces || []).map((r) => `<tr><td>${new Date(r.ts * 1000).toLocaleString()}</td><td>${esc(r.role)}</td><td>${esc(r.purpose)}</td>
        <td>${r.prompt_tokens}</td><td>${r.completion_tokens}</td><td>${Math.round(r.latency_ms)} ms</td>
        <td>${r.cached ? '✅' : '—'}</td><td>${esc(r.status)}</td></tr>`).join('') + '</tbody>';
  } catch (e) {
    $('#trace-summary').innerHTML = `<div class="empty">${esc(e.message)}</div>`;
  }
}

/* 视图切换时补充加载 */
const _switchView = switchView;
switchView = function (name) {
  _switchView(name);
  if (name === 'usage') renderUsage();
  if (name === 'graph' && S.detail) { S.graphLoaded = false; renderGraph(S.detail); }
};
