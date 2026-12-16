let sessionId = null;
let contextBlocked = false;
let mock = false;
let vision = false;
const IMAGE_TYPES = ['image/png', 'image/jpeg', 'image/webp'];
const IMAGE_MAX_BYTES = 4 * 1024 * 1024;
const SESSION_KEY = 'cycleTwin.sessionId';
const $ = id => document.getElementById(id);
const labels = {auto:'自动识别', knowledge:'文献检索', distress:'病害查询', cycling:'骑行统计',
  draft:'核查草稿', image_observation:'图片观察', chat:'通用对话',
  risk:'风险评估', simulation:'数字孪生仿真', optimization:'养护优化'};
const states = {ok:'完成', unavailable:'资料不足', no_evidence:'无证据', error:'执行失败', not_implemented:'未实现'};
const OBSERVATION_QUESTION = '只根据这张图描述可见的路表纹理和是否有连续裂纹；对看不清的内容请说看不清，不查询以前的道路记录，不估算宽度深度';
function add(parent, tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  parent.append(node);
  return node;
}
function addPrompt(id, query) {
  const btn = add($('prompts'), 'button');
  add(btn, 'b', '↗');
  add(btn, 'span', labels[id]);
  add(btn, 'small', query);
  btn.onclick = () => {
    $('intent').value = id;
    $('question').value = query;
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
  $('context-bar').value = percent;
  $('context-method').textContent = (context.source === 'qwen4_tokenizer_estimate'
    ? 'Qwen4 分词器估算' : '保守字节上界估算')
    + ' · ' + percent + '% · 含输出与安全余量'
    + (Number.isInteger(context.turn_count) && Number.isInteger(context.max_turns)
      ? ' · 会话 ' + context.turn_count + '/' + context.max_turns + ' 轮' : '');
  $('context-warning').hidden = !context.message;
  $('context-warning').textContent = context.message || '';
}
async function fetchSession(path, body) {
  const response = await fetch(path, {method:'POST', headers:{'Content-Type':'application/json'},
    body:JSON.stringify(body)});
  if (!response.ok) throw Error('session');
  return response.json();
}
function resetComposer() {
  $('intent').value = 'auto';
  $('image').value = '';
  $('imagenote').textContent = '';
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
  showContext(data.context);
  $('session-state').textContent = messages.length ? '会话已恢复' : '新会话';
}
async function replaceSession(clear) {
  const path = clear && sessionId ? '/session/clear' : '/session';
  const data = await fetchSession(path, clear && sessionId ? {session_id:sessionId} : {});
  renderSession(data);
}
for (const [id, title] of Object.entries(labels)) {
  if (id === 'image_observation' || id === 'chat') continue;
  const opt = add($('intent'), 'option', title);
  opt.value = id;
}
for (const [id, query] of [
  ['knowledge','巡检照片能用于骑行测速吗？'], ['distress','查询病害记录和来源'],
  ['cycling','汇总越线率和未知人数'], ['draft','整理一份养护核查报告']
]) addPrompt(id, query);
async function init() {
  try {
    const response = await fetch('/status');
    if (!response.ok) throw Error();
    const data = await response.json();
    $('mode').textContent = data.demo ? '合成演示' : '本地资料';
    $('docs').textContent = data.documents + ' 份';
    $('encoder').textContent = data.encoder;
    mock = data.mock;
    vision = Boolean(data.vision_enabled);
    $('imagebox').hidden = !vision;
    if (vision) {
      const opt = add($('intent'), 'option', labels.image_observation);
      opt.value = 'image_observation';
      addPrompt('image_observation', OBSERVATION_QUESTION);
    }
    $('model').textContent = mock ? '模拟 · 待请求' : vision ? 'Qwen4 · 待请求' : data.model_enabled ? '已配置 · 待请求' : '本地规则';
    for (const id of data.datasets) add($('dataset'), 'option', id).value = id;
    if (data.demo) $('dataset').value = 'demo';
    const notices = [];
    if (data.demo) notices.push('当前记录与文献均为合成样本。');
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
  const service = mock ? '模拟' : vision ? 'Qwen4' : '模型';
  if (result.routing === 'model') $('model').textContent = service + ' · 上次成功';
  if (result.routing === 'rejected') $('model').textContent = service + ' · 返回无效';
  if (result.routing === 'model_unavailable') $('model').textContent = service + ' · 上次失败';
  if (result.routing === 'context') add(panel,'small','复用本会话上次任务，本次未请求模型');
  if (result.routing === 'followup') add(panel,'small','承接上一轮通用解释；使用本会话可复用的上下文，不带引用或记录');
  if (result.intent === 'image_observation') add(panel, 'div', '图片观察 · 不是检测或量测', 'observation');
  const general = result.general_explanation;
  const heading = general ? '通用解释' : result.intent === 'chat' ? '通用对话' : result.routing === 'clarify' ? '需要确认' :
    result.intent === 'image_observation' ? (result.status === 'ok' ? '图片观察' : '图片观察未完成') : states[result.status];
  add(panel, 'strong', 'CycleTwin · ' + heading);
  if (result.routing === 'model_unavailable' && result.intent !== 'image_observation') add(panel,'div','模型不可用，已回退到本地文献检索。','error');
  if (general) {
    add(panel, 'div', general.label, 'general-label');
    add(panel, 'div', general.disclaimer, 'general-disclaimer');
  }
  add(panel, 'div', result.answer, 'answer');
  if (result.plan.length) add(panel, 'p', '计划  ' + result.plan.map(k => labels[k]).join(' → '));
  if (result.history_only) {
    add(panel, 'p', '历史会话仅恢复短问答；原文摘录、工具明细和图片未随会话保存。');
  }
  result.events.forEach(({tool, status, data}, i) => {
    if (!result.history_only && tool === 'knowledge' && status === 'no_evidence' && result.intent !== 'knowledge') {
      add(panel, 'p', '文献检索没有足够依据，未引用原文。');
    }
    if (!result.history_only && tool === 'knowledge' && status === 'ok') for (const ref of data.citations || []) {
      const quote = add(panel, 'blockquote');
      add(quote,'b','原文摘录 · ' + ref.document + ' · PDF 第 ' + ref.page + ' 页');
      add(quote,'div',ref.quote);
      add(quote,'small','页内字符 ' + ref.start + ' · SHA-256 ' + ref.sha256.slice(0,12));
    }
    const event = add(panel, 'details');
    add(event, 'summary', '[' + (i+1) + '] ' + labels[tool] + ' · ' + states[status],
        status === 'ok' ? '' : 'error');
    if (!result.history_only) add(event, 'pre', JSON.stringify(data, null, 2));
  });
}
$('composer').onsubmit = async event => {
  event.preventDefault();
  const question = $('question').value.trim();
  if (!question || $('send').disabled || !sessionId) return;
  const payload = {question, dataset:$('dataset').value || null, intent:$('intent').value, session_id:sessionId};
  const file = vision ? $('image').files[0] : null;
  let notice = '';
  if (file) {
    if (!IMAGE_TYPES.includes(file.type) || !file.size || file.size > IMAGE_MAX_BYTES) {
      $('imagenote').textContent = '图片不支持或超过 4 MiB。';
      return;
    }
    try {
      payload.image = {media_type:file.type, data:await readImage(file)};
    } catch {
      $('imagenote').textContent = '无法读取图片，请重试。';
      return;
    }
    notice = ' [附图片: ' + file.name + ']';
  }
  $('image').value = '';
  $('imagenote').textContent = '';
  const controller = new AbortController();
  $('cancel').hidden = false;
  $('cancel').onclick = () => controller.abort();
  $('send').hidden = true;
  $('dataset').disabled = $('intent').disabled = $('image').disabled = true;
  $('intro').hidden = true;
  $('question').value = '';
  $('send').disabled = $('reset').disabled = $('new-session').disabled = true;
  add($('thread'), 'div', question + notice, 'user');
  const panel = add($('thread'), 'article', '正在核对…');
  panel.scrollIntoView({block:'start'});
  try {
    const response = await fetch('/ask', {method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify(payload), signal:AbortSignal.any([controller.signal, AbortSignal.timeout(125000)])});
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
      } catch {}
      return;
    }
    if (body.context) showContext(body.context);
    if (error && (error.message === 'context_limit' || error.message === 'session_limit')) {
      contextBlocked = true;
      if (body.message) {
        $('context-warning').hidden = false;
        $('context-warning').textContent = body.message;
      }
    }
    const detail = {image_unavailable:'未启用 Qwen4 视觉模式。',
      image_requires_auto:'图片仅支持自动识别或图片观察。',
      invalid_turn:'图片或输入不符合类型、大小或尺寸限制。',
      context_limit:'会话上下文超出预算上限，本轮未发送给模型。请点「新会话」开始新对话。',
      session_limit:body.message || '会话轮数或内存已达上限，请点「新会话」开始新对话。'}[error && error.message];
    panel.textContent = controller.signal.aborted ? '已取消等待，本机任务可能仍在运行。' : '请求未完成，' + (detail || '请检查输入和本地服务后重试。');
    panel.className = 'error';
    if (!$('question').value) $('question').value = question;
  } finally {
    $('dataset').disabled = $('intent').disabled = $('image').disabled = false;
    $('cancel').hidden = true;
    $('send').hidden = false;
    $('send').disabled = contextBlocked || !sessionId;
    $('reset').disabled = $('new-session').disabled = false;
    panel.scrollIntoView({block:'start'});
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
  } else if (file) {
    $('imagenote').textContent = file.name + ' · ' + Math.ceil(file.size / 1024) + ' KiB';
  }
};
$('question').onkeydown = event => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $('composer').requestSubmit();
  }
};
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
$('reset').onclick = () => newConversation(true);
$('new-session').onclick = () => newConversation(false);
init();
