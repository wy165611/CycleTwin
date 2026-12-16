let sessionId = null;
let contextBlocked = false;
let mock = false;
let vision = false;
let isDemo = false;
let lastCompositionEndAt = null;
const IMAGE_TYPES = ['image/png', 'image/jpeg', 'image/webp'];
const IMAGE_MAX_BYTES = 4 * 1024 * 1024;
const SESSION_KEY = 'cycleTwin.sessionId';
const $ = id => document.getElementById(id);
const labels = {
  auto: '自动识别',
  knowledge: '文献检索',
  distress: '病害查询',
  cycling: '骑行统计',
  draft: '核查草稿',
  image_observation: '图片观察',
  chat: '通用对话',
  risk: '风险评估',
  simulation: '数字孪生仿真',
  optimization: '养护优化',
};
const states = {
  ok: '完成',
  unavailable: '资料不足',
  no_evidence: '无证据',
  error: '执行失败',
  not_implemented: '未实现',
};
const OBSERVATION_QUESTION = '只根据这张图描述可见的路表纹理和是否有连续裂纹；对看不清的内容请说看不清，不查询以前的道路记录，不估算宽度深度';
const mobileMq = window.matchMedia('(max-width: 860px)');

function add(parent, tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  parent.append(node);
  return node;
}

function updateCharCount() {
  const counter = $('char-count');
  if (counter) counter.textContent = $('question').value.length + ' / 500';
}

function syncIntentTabs() {
  const tabs = $('intent-tabs');
  if (!tabs) return;
  const current = $('intent').value;
  const disabled = $('intent').disabled;
  tabs.replaceChildren();
  for (const option of $('intent').options) {
    const btn = add(tabs, 'button', option.textContent);
    btn.type = 'button';
    btn.setAttribute('role', 'radio');
    btn.setAttribute('aria-checked', String(option.value === current));
    btn.dataset.value = option.value;
    btn.disabled = disabled;
    btn.onclick = () => {
      if ($('intent').disabled) return;
      $('intent').value = option.value;
      updateIntentSelection();
    };
  }
}

function updateIntentSelection() {
  const tabs = $('intent-tabs');
  if (!tabs) return;
  const current = $('intent').value;
  const disabled = $('intent').disabled;
  for (const btn of tabs.querySelectorAll('button')) {
    btn.setAttribute('aria-checked', String(btn.dataset.value === current));
    btn.disabled = disabled;
  }
}

function setInputsDisabled(disabled) {
  $('dataset').disabled = $('intent').disabled = $('image').disabled = disabled;
  updateIntentSelection();
}

function addPrompt(id, query) {
  const btn = add($('prompts'), 'button');
  btn.type = 'button';
  add(btn, 'b', '↗');
  add(btn, 'span', labels[id]);
  add(btn, 'small', query);
  btn.onclick = () => {
    $('intent').value = id;
    updateIntentSelection();
    $('question').value = query;
    updateCharCount();
    $('question').focus();
  };
  return btn;
}

function rememberSession(id) {
  try {
    if (id) sessionStorage.setItem(SESSION_KEY, id);
    else sessionStorage.removeItem(SESSION_KEY);
  } catch {}
}

function rememberedSession() {
  try { return sessionStorage.getItem(SESSION_KEY); } catch { return null; }
}

function showContext(context) {
  if (!context) return;
  const used = Number(context.used_tokens) || 0;
  const limit = Number(context.limit_tokens) || 16384;
  const percent = Math.min(100, Math.max(0, Math.round(used / limit * 100)));
  $('context-used').textContent = used.toLocaleString('zh-CN');
  const bar = $('context-bar');
  bar.value = percent;
  bar.classList.toggle('is-warn', percent >= 75 && percent < 90);
  bar.classList.toggle('is-danger', percent >= 90);
  $('context-method').textContent = (context.source === 'qwen4_tokenizer_estimate'
    ? 'Qwen4 分词器估算' : '保守字节上界估算')
    + ' · ' + percent + '% · 含输出与安全余量'
    + (Number.isInteger(context.turn_count) && Number.isInteger(context.max_turns)
      ? ' · 会话 ' + context.turn_count + '/' + context.max_turns + ' 轮' : '');
  const warningText = context.message || '';
  $('context-warning').hidden = !warningText;
  $('context-warning').textContent = warningText;
  const mobileAlert = $('mobile-context-alert');
  if (mobileAlert) {
    mobileAlert.hidden = !warningText;
    mobileAlert.textContent = warningText;
  }
}

async function fetchSession(path, body) {
  const response = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw Error('session');
  return response.json();
}

function resetComposer() {
  $('intent').value = 'auto';
  updateIntentSelection();
  $('image').value = '';
  $('imagenote').textContent = '';
  if ($('clear-image')) $('clear-image').hidden = true;
}

function renderSession(data) {
  sessionId = data.session_id;
  rememberSession(sessionId);
  contextBlocked = Boolean(data.context && data.context.turn_limit_reached);
  $('thread').replaceChildren();
  const messages = data.messages || [];
  for (const message of messages) {
    add($('thread'), 'div', message.question, 'user');
    const panel = add($('thread'), 'article');
    display(panel, message.result);
  }
  $('intro').hidden = messages.length > 0;
  resetComposer();
  $('question').value = '';
  updateCharCount();
  showContext(data.context);
  $('session-state').textContent = messages.length ? '会话已恢复' : '新会话';
}

async function replaceSession(clear) {
  const path = clear && sessionId ? '/session/clear' : '/session';
  const data = await fetchSession(path, clear && sessionId ? { session_id: sessionId } : {});
  renderSession(data);
}

function formatPct(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—';
  return (Number(value) * 100).toFixed(1) + '%';
}

function renderCyclingCard(panel, data) {
  const card = add(panel, 'div', undefined, 'metrics-card');
  const head = add(card, 'div', undefined, 'card-subhead');
  const cohort = data.cohort || {};
  add(head, 'span', '匿名观测指标概览 · 纳入 ' + (cohort.included ?? 0) + ' 人');
  if (data.source === 'synthetic' || isDemo) add(head, 'span', '合成数据', 'synthetic-tag');
  const grid = add(card, 'div', undefined, 'metrics-grid');
  const specs = [
    ['offset', '横向偏移'],
    ['slowdown', '速度下降'],
    ['crossing', '群体越线'],
  ];
  const compMap = {
    below: '低于阈值',
    at_or_above: '达到或高于阈值',
    uncertain: '跨阈值（不确定）',
  };
  for (const [key, title] of specs) {
    const m = data.metrics[key];
    if (!m) continue;
    const cell = add(grid, 'div', undefined, 'metric-cell');
    add(cell, 'div', title, 'metric-name');
    add(cell, 'div', formatPct(m.rate), 'metric-value');
    const meter = add(cell, 'meter', undefined, 'metric-meter');
    meter.min = 0;
    meter.max = 1;
    meter.value = typeof m.rate === 'number' ? m.rate : 0;
    const parts = [
      '有效 ' + (m.yes ?? 0) + '/' + (m.denominator ?? 0),
      '未知 ' + (m.unknown ?? 0),
      '区间 [' + formatPct(m.lower) + ', ' + formatPct(m.upper) + ']',
    ];
    if (key === 'crossing' && m.threshold_comparison && compMap[m.threshold_comparison]) {
      parts.push(compMap[m.threshold_comparison]);
    }
    if (m.missing_warning) parts.push('缺失率偏高');
    add(cell, 'div', parts.join(' · '), 'metric-sub');
  }
}

function renderDistressCard(panel, data) {
  const card = add(panel, 'div', undefined, 'records-card');
  const head = add(card, 'div', undefined, 'card-subhead');
  add(head, 'span', '路段 ' + (data.road || '—') + ' · 共 ' + (data.count ?? 0) + ' 条记录');
  if (data.source === 'synthetic' || isDemo) add(head, 'span', '合成数据', 'synthetic-tag');
  const records = Array.isArray(data.records) ? data.records.slice(0, 6) : [];
  if (!records.length) return;
  const list = add(card, 'ul', undefined, 'records-list');
  for (const rec of records) {
    const li = add(list, 'li');
    add(li, 'span', (rec.id || '—') + ' · ' + (rec.kind || '未分类'));
    add(li, 'span', (rec.shape || '—') + ' · 等级 ' + (rec.grade || '—') + ' · ' + (rec.source || '—'));
  }
}

for (const [id, title] of Object.entries(labels)) {
  if (id === 'image_observation' || id === 'chat') continue;
  const opt = add($('intent'), 'option', title);
  opt.value = id;
}
syncIntentTabs();

for (const [id, query] of [
  ['knowledge', '巡检照片能用于骑行测速吗？'],
  ['distress', '查询病害记录和来源'],
  ['cycling', '汇总越线率和未知人数'],
  ['draft', '整理一份养护核查报告'],
]) addPrompt(id, query);

$('intent').onchange = updateIntentSelection;

async function init() {
  try {
    const response = await fetch('/status');
    if (!response.ok) throw Error();
    const data = await response.json();
    isDemo = Boolean(data.demo);
    $('mode').textContent = isDemo ? '合成演示' : '本地资料';
    if ($('synthetic-pill')) $('synthetic-pill').hidden = !isDemo;
    if ($('demo-data-note')) $('demo-data-note').hidden = !isDemo;
    $('docs').textContent = data.documents + ' 份';
    $('encoder').textContent = data.encoder;
    mock = data.mock;
    vision = Boolean(data.vision_enabled);
    $('imagebox').hidden = !vision;
    if (vision) {
      const opt = add($('intent'), 'option', labels.image_observation);
      opt.value = 'image_observation';
      syncIntentTabs();
      addPrompt('image_observation', OBSERVATION_QUESTION);
    }
    $('model').textContent = mock ? '模拟 · 待请求' : vision ? 'Qwen4 · 待请求' : data.model_enabled ? '已配置 · 待请求' : '本地规则';
    for (const id of data.datasets) add($('dataset'), 'option', id).value = id;
    if (isDemo) $('dataset').value = 'demo';
    const notices = [];
    if (isDemo) notices.push('当前记录与文献均为合成样本。');
    if (!data.documents) notices.push('尚无可检索 PDF，请先在本机建索引。');
    if (data.blank_pages) notices.push(data.blank_pages + ' 页无文字，未做 OCR。');
    notices.push(mock ? '本机模拟服务只按规则提议任务，不生成答案。' : vision ? 'Qwen4 模式：问题和可选图片会发送至固定回环模型服务；原文与数值仍由本地工具生成。图片观察仅基于当前图片，不是检测或量测。自动模式中的问候、普通聊天和路面概念由 Qwen4 直接作答；纯概念解释醒目标注“Qwen4 通用解释 · 未检索到依据”（非规范引用），不冒充规范引用。普通聊天与概念解释共享本会话允许复用的上下文，不把引用原文、记录、工具输出或之前的图片带入模型。' : data.model_enabled ? '自动识别会将问题发送至已配置的模型服务。选定任务可跳过模型。' : '未启用语言模型，引用直接摘自原文。');
    $('notice').textContent = notices.join(' ');
  } catch {
    $('mode').textContent = '未连接';
    $('notice').textContent = '无法连接本地服务，请检查启动状态后刷新。';
    return;
  }
  const saved = rememberedSession();
  if (saved) {
    try {
      const response = await fetch('/session/' + encodeURIComponent(saved));
      if (response.ok) {
        renderSession(await response.json());
        $('session-state').textContent = '会话已恢复';
        $('send').disabled = contextBlocked;
        return;
      }
      if (response.status !== 404) throw Error();
    } catch {
      $('session-state').textContent = '会话恢复失败';
      $('notice').textContent = '无法恢复会话，请刷新页面后重试。';
      return;
    }
  }
  try {
    await replaceSession(false);
    $('session-state').textContent = saved ? '会话已过期 · 新会话' : '新会话';
    $('send').disabled = contextBlocked;
  } catch {
    $('session-state').textContent = '会话连接失败';
    $('notice').textContent = '无法建立会话，请刷新页面后重试。';
  }
}

function display(panel, result) {
  panel.replaceChildren();
  panel.className = '';
  const service = mock ? '模拟' : vision ? 'Qwen4' : '模型';
  if (result.routing === 'model') $('model').textContent = service + ' · 上次成功';
  if (result.routing === 'rejected') $('model').textContent = service + ' · 返回无效';
  if (result.routing === 'model_unavailable') $('model').textContent = service + ' · 上次失败';

  const general = result.general_explanation;
  const heading = general ? '通用解释' : result.intent === 'chat' ? '通用对话' : result.routing === 'clarify' ? '需要确认' :
    result.intent === 'image_observation' ? (result.status === 'ok' ? '图片观察' : '图片观察未完成') : states[result.status];

  const head = add(panel, 'div', undefined, 'card-head');
  add(head, 'strong', 'CycleTwin · ' + heading);
  const badges = add(head, 'div', undefined, 'card-badges');
  if (isDemo && result.intent !== 'image_observation') {
    add(badges, 'span', '合成数据', 'synthetic-tag');
  }
  if (result.intent === 'image_observation') {
    add(badges, 'span', '图片观察 · 不是检测或量测', 'observation');
  }

  if (result.routing === 'context') add(panel, 'small', '复用本会话上次任务，本次未请求模型', 'routing-note');
  if (result.routing === 'followup') add(panel, 'small', '承接上一轮通用解释；使用本会话可复用的上下文，不带引用或记录', 'routing-note');
  if (result.routing === 'model_unavailable' && result.intent !== 'image_observation') {
    add(panel, 'div', '模型不可用，已回退到本地文献检索。', 'inline-error');
  }
  if (general) {
    const banner = add(panel, 'div', undefined, 'general-banner');
    add(banner, 'span', general.label, 'general-label');
    add(banner, 'span', general.disclaimer, 'general-disclaimer');
  }
  add(panel, 'div', result.answer, 'answer');
  if (result.plan && result.plan.length) {
    add(panel, 'p', '计划  ' + result.plan.map(k => labels[k]).join(' → '), 'plan-line');
  }
  if (result.history_only) {
    add(panel, 'p', '历史会话仅恢复短问答；原文摘录、工具明细和图片未随会话保存。', 'note-line');
  }
  (result.events || []).forEach(({ tool, status, data }, i) => {
    if (!result.history_only && tool === 'knowledge' && status === 'no_evidence' && result.intent !== 'knowledge') {
      add(panel, 'p', '文献检索没有足够依据，未引用原文。', 'note-line');
    }
    if (!result.history_only && tool === 'knowledge' && status === 'ok') {
      for (const ref of data.citations || []) {
        const quote = add(panel, 'blockquote');
        add(quote, 'b', '原文摘录 · ' + ref.document + ' · PDF 第 ' + ref.page + ' 页');
        add(quote, 'div', ref.quote);
        add(quote, 'small', '页内字符 ' + ref.start + ' · SHA-256 ' + ref.sha256.slice(0, 12));
      }
    }
    if (!result.history_only && tool === 'cycling' && status === 'ok' && data && data.metrics) {
      renderCyclingCard(panel, data);
    }
    if (!result.history_only && tool === 'distress' && status === 'ok' && data) {
      renderDistressCard(panel, data);
    }
    const event = add(panel, 'details');
    add(event, 'summary', '[' + (i + 1) + '] ' + labels[tool] + ' · ' + states[status],
      status === 'ok' ? '' : 'error');
    if (!result.history_only) add(event, 'pre', JSON.stringify(data, null, 2));
  });
}

$('composer').onsubmit = async event => {
  event.preventDefault();
  const question = $('question').value.trim();
  if (!question || $('send').disabled || !sessionId) return;
  const payload = { question, dataset: $('dataset').value || null, intent: $('intent').value, session_id: sessionId };
  const file = vision ? $('image').files[0] : null;
  let notice = '';
  if (file) {
    if (!IMAGE_TYPES.includes(file.type) || !file.size || file.size > IMAGE_MAX_BYTES) {
      $('imagenote').textContent = '图片不支持或超过 4 MiB。';
      return;
    }
    try {
      payload.image = { media_type: file.type, data: await readImage(file) };
    } catch {
      $('imagenote').textContent = '无法读取图片，请重试。';
      return;
    }
    notice = ' [附图片: ' + file.name + ']';
  }
  $('image').value = '';
  $('imagenote').textContent = '';
  if ($('clear-image')) $('clear-image').hidden = true;
  const controller = new AbortController();
  $('cancel').hidden = false;
  $('cancel').onclick = () => controller.abort();
  $('send').hidden = true;
  setInputsDisabled(true);
  $('intro').hidden = true;
  $('question').value = '';
  updateCharCount();
  $('send').disabled = $('reset').disabled = $('new-session').disabled = true;
  add($('thread'), 'div', question + notice, 'user');
  const panel = add($('thread'), 'article', '正在核对…');
  panel.scrollIntoView({ block: 'start' });
  try {
    const response = await fetch('/ask', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(125000)]),
    });
    let body = null;
    try { body = await response.json(); } catch {}
    controller.signal.throwIfAborted();
    if (!response.ok) {
      const error = Error(body && body.error || '');
      error.payload = body || {};
      throw error;
    }
    if (!body) throw Error('bad_response');
    display(panel, body);
    if (body.session_id) { sessionId = body.session_id; rememberSession(sessionId); }
    showContext(body.context);
    contextBlocked = Boolean(body.context && body.context.turn_limit_reached);
    $('session-state').textContent = '会话已连接';
  } catch (error) {
    const body = error && error.payload || {};
    if (error && error.message === 'session_expired') {
      rememberSession(null);
      sessionId = null;
      try {
        await replaceSession(false);
        $('session-state').textContent = '会话已过期 · 新会话';
        $('notice').textContent = '会话已过期，已新建空白会话；旧上下文未继续使用。';
        $('question').value = question;
        updateCharCount();
      } catch {}
      return;
    }
    if (body.context) showContext(body.context);
    if (error && (error.message === 'context_limit' || error.message === 'session_limit')) {
      contextBlocked = true;
      if (body.message) {
        $('context-warning').hidden = false;
        $('context-warning').textContent = body.message;
        if ($('mobile-context-alert')) {
          $('mobile-context-alert').hidden = false;
          $('mobile-context-alert').textContent = body.message;
        }
      }
    }
    const detail = {
      image_unavailable: '未启用 Qwen4 视觉模式。',
      image_requires_auto: '图片仅支持自动识别或图片观察。',
      invalid_turn: '图片或输入不符合类型、大小或尺寸限制。',
      context_limit: '会话上下文超出预算上限，本轮未发送给模型。请点「新会话」开始新对话。',
      session_limit: body.message || '会话轮数或内存已达上限，请点「新会话」开始新对话。',
    }[error && error.message];
    panel.textContent = controller.signal.aborted
      ? '已取消等待，本机任务可能仍在运行。'
      : '请求未完成，' + (detail || '请检查输入和本地服务后重试。');
    panel.className = 'error';
    if (!$('question').value) {
      $('question').value = question;
      updateCharCount();
    }
  } finally {
    setInputsDisabled(false);
    $('cancel').hidden = true;
    $('send').hidden = false;
    $('send').disabled = contextBlocked || !sessionId;
    $('reset').disabled = $('new-session').disabled = false;
    panel.scrollIntoView({ block: 'start' });
  }
};

function readImage(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const value = String(reader.result || '');
      const comma = value.indexOf(',');
      if (comma < 0) reject(Error());
      else resolve(value.slice(comma + 1));
    };
    reader.onerror = () => reject(Error());
    reader.readAsDataURL(file);
  });
}

$('image').onchange = () => {
  const file = $('image').files[0];
  $('imagenote').textContent = '';
  if (file && (!IMAGE_TYPES.includes(file.type) || !file.size || file.size > IMAGE_MAX_BYTES)) {
    $('imagenote').textContent = '图片不支持或超过 4 MiB。';
    $('image').value = '';
    if ($('clear-image')) $('clear-image').hidden = true;
  } else if (file) {
    $('imagenote').textContent = file.name + ' · ' + Math.ceil(file.size / 1024) + ' KiB';
    if ($('clear-image')) $('clear-image').hidden = false;
  } else if ($('clear-image')) {
    $('clear-image').hidden = true;
  }
};

if ($('clear-image')) {
  $('clear-image').onclick = () => {
    $('image').value = '';
    $('imagenote').textContent = '';
    $('clear-image').hidden = true;
  };
}

$('question').addEventListener('input', updateCharCount);
$('question').addEventListener('compositionend', event => {
  lastCompositionEndAt = event.timeStamp;
});
$('question').addEventListener('keydown', event => {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault();
    if (event.isComposing || event.keyCode === 229
        || (lastCompositionEndAt !== null && Math.abs(event.timeStamp - lastCompositionEndAt) < 50)) {
      return;
    }
    $('composer').requestSubmit();
  }
});

async function newConversation(clear) {
  $('reset').disabled = $('new-session').disabled = true;
  try {
    await replaceSession(clear);
    $('notice').textContent = clear
      ? '已清空对话并新建独立会话，旧上下文未继续使用。'
      : '已新建独立会话，旧上下文未带入。';
    $('session-state').textContent = clear ? '已清空 · 新会话' : '新会话';
  } catch {
    $('notice').textContent = '新会话创建失败，请刷新页面后重试。';
  } finally {
    $('reset').disabled = $('new-session').disabled = false;
    $('send').disabled = contextBlocked || !sessionId;
  }
}

function syncSidebarMode() {
  document.body.classList.remove('drawer-open');
  if ($('drawer-backdrop')) $('drawer-backdrop').hidden = true;
  if ($('drawer-open')) $('drawer-open').setAttribute('aria-expanded', 'false');
  if ($('sidebar')) $('sidebar').inert = mobileMq.matches;
}

function openDrawer() {
  if (!mobileMq.matches || !$('sidebar')) return;
  document.body.classList.add('drawer-open');
  if ($('drawer-backdrop')) $('drawer-backdrop').hidden = false;
  $('sidebar').inert = false;
  if ($('drawer-open')) $('drawer-open').setAttribute('aria-expanded', 'true');
  if ($('drawer-close')) $('drawer-close').focus();
}

function closeDrawer(restoreFocus = true) {
  if (!$('sidebar')) return;
  document.body.classList.remove('drawer-open');
  if ($('drawer-backdrop')) $('drawer-backdrop').hidden = true;
  if (mobileMq.matches) $('sidebar').inert = true;
  if ($('drawer-open')) {
    $('drawer-open').setAttribute('aria-expanded', 'false');
    if (restoreFocus && mobileMq.matches) $('drawer-open').focus();
  }
}

if ($('drawer-open')) $('drawer-open').onclick = openDrawer;
if ($('drawer-close')) $('drawer-close').onclick = () => closeDrawer(true);
if ($('drawer-backdrop')) $('drawer-backdrop').onclick = () => closeDrawer(true);
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && document.body.classList.contains('drawer-open')) {
    closeDrawer(true);
  }
});
mobileMq.addEventListener('change', syncSidebarMode);
syncSidebarMode();

$('reset').onclick = () => newConversation(true);
$('new-session').onclick = () => newConversation(false);
init();
