let previous = null;
let lastGeneralQuestion = null;
let mock = false;
let vision = false;
const IMAGE_TYPES = ['image/png', 'image/jpeg', 'image/webp'];
const IMAGE_MAX_BYTES = 4 * 1024 * 1024;
const $ = id => document.getElementById(id);
const labels = {auto:'自动识别', knowledge:'文献检索', distress:'病害查询', cycling:'骑行统计',
  draft:'核查草稿', image_observation:'图片观察',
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
for (const [id, title] of Object.entries(labels)) {
  if (id === 'image_observation') continue;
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
    notices.push(mock ? '本机模拟服务只按规则提议任务，不生成答案。' : vision ? 'Qwen4 模式：问题和可选图片会发送至固定回环模型服务；原文与数值仍由本地工具生成。图片观察仅基于当前图片，不是检测或量测。无依据且问题明确只问通用概念时，Qwen4 生成短解释并在本地校验，页面醒目标注“Qwen4 通用解释 · 未检索到依据”（非规范引用），不提供规范引用。普通短追问只承接上一轮成功通用解释的原问题，不发送引用或记录。' : data.model_enabled ? '自动识别会将问题发送至已配置的模型服务。选定任务可跳过模型。' : '未启用语言模型，引用直接摘自原文。');
    $('notice').textContent = notices.join(' ');
    $('send').disabled = false;
  } catch {
    $('mode').textContent = '未连接';
    $('notice').textContent = '无法连接本地服务，请检查启动状态后刷新。';
  }
}
function display(panel, result) {
  panel.replaceChildren();
  const service = mock ? '模拟' : vision ? 'Qwen4' : '模型';
  if (result.routing === 'model') $('model').textContent = service + ' · 上次成功';
  if (result.routing === 'rejected') $('model').textContent = service + ' · 返回无效';
  if (result.routing === 'model_unavailable') $('model').textContent = service + ' · 上次失败';
  if (result.routing === 'context') add(panel,'small','复用本页上次任务，本次未请求模型');
  if (result.routing === 'followup') add(panel,'small','承接上一轮通用解释；仅带上一轮短问题，未带引用或记录');
  if (result.intent === 'image_observation') add(panel, 'div', '图片观察 · 不是检测或量测', 'observation');
  const general = result.general_explanation;
  const heading = general ? '通用解释' : result.routing === 'clarify' ? '需要确认' :
    result.intent === 'image_observation' ? (result.status === 'ok' ? '图片观察' : '图片观察未完成') : states[result.status];
  add(panel, 'strong', 'CycleTwin · ' + heading);
  if (result.routing === 'model_unavailable' && result.intent !== 'image_observation') add(panel,'div','模型不可用，已回退到本地文献检索。','error');
  if (general) {
    add(panel, 'div', general.label, 'general-label');
    add(panel, 'div', general.disclaimer, 'general-disclaimer');
  }
  add(panel, 'div', result.answer, 'answer');
  if (result.plan.length) add(panel, 'p', '计划  ' + result.plan.map(k => labels[k]).join(' → '));
  result.events.forEach(({tool, status, data}, i) => {
    if (tool === 'knowledge' && status === 'no_evidence' && result.intent !== 'knowledge') {
      add(panel, 'p', '文献检索没有足够依据，未引用原文。');
    }
    if (tool === 'knowledge' && status === 'ok') for (const ref of data.citations || []) {
      const quote = add(panel, 'blockquote');
      add(quote,'b','原文摘录 · ' + ref.document + ' · PDF 第 ' + ref.page + ' 页');
      add(quote,'div',ref.quote);
      add(quote,'small','页内字符 ' + ref.start + ' · SHA-256 ' + ref.sha256.slice(0,12));
    }
    const event = add(panel, 'details');
    add(event, 'summary', '[' + (i+1) + '] ' + labels[tool] + ' · ' + states[status],
        status === 'ok' ? '' : 'error');
    add(event, 'pre', JSON.stringify(data, null, 2));
  });
}
$('composer').onsubmit = async event => {
  event.preventDefault();
  const question = $('question').value.trim();
  if (!question || $('send').disabled) return;
  const payload = {question, dataset:$('dataset').value || null, intent:$('intent').value};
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
  if (previous && payload.intent === 'auto' && !payload.image && ['再查一次','重复上次'].includes(question)) {
    payload.previous = previous;
  }
  if (lastGeneralQuestion && payload.intent === 'auto' && !payload.image
      && !['再查一次','重复上次'].includes(question)) {
    payload.general_context = {question:lastGeneralQuestion};
  }
  lastGeneralQuestion = null;
  const controller = new AbortController();
  $('cancel').hidden = false;
  $('cancel').onclick = () => controller.abort();
  $('send').hidden = true;
  $('dataset').disabled = $('intent').disabled = $('image').disabled = true;
  $('intro').hidden = true;
  $('question').value = '';
  $('send').disabled = $('reset').disabled = true;
  add($('thread'), 'div', question + notice, 'user');
  const panel = add($('thread'), 'article', '正在核对…');
  panel.scrollIntoView({block:'start'});
  try {
    const response = await fetch('/ask', {method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify(payload), signal:AbortSignal.any([controller.signal, AbortSignal.timeout(125000)])});
    if (!response.ok) {
      let code = '';
      try { code = (await response.json()).error || ''; } catch {}
      throw Error(code);
    }
    const result = await response.json();
    controller.signal.throwIfAborted();
    display(panel, result);
    if (result.general_explanation) {
      previous = null;
      lastGeneralQuestion = result.general_context && result.general_context.question || null;
    } else if (result.status === 'ok' && result.routing !== 'context' && result.intent !== 'image_observation') {
      previous = {question, dataset:payload.dataset, intent:result.intent};
    }
  } catch (error) {
    const detail = {image_unavailable:'未启用 Qwen4 视觉模式。',
      image_requires_auto:'图片仅支持自动识别或图片观察。',
      invalid_turn:'图片或输入不符合类型、大小或尺寸限制。'}[error && error.message];
    panel.textContent = controller.signal.aborted ? '已取消等待，本机任务可能仍在运行。' : '请求未完成，' + (detail || '请检查输入和本地服务后重试。');
    panel.className = 'error';
    if (!$('question').value) $('question').value = question;
  } finally {
    $('dataset').disabled = $('intent').disabled = $('image').disabled = false;
    $('cancel').hidden = true;
    $('send').hidden = false;
    $('send').disabled = $('reset').disabled = false;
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
$('dataset').onchange = () => { previous = null; lastGeneralQuestion = null; };
$('reset').onclick = () => {
  previous = null;
  lastGeneralQuestion = null;
  $('intent').value = 'auto';
  $('image').value = '';
  $('imagenote').textContent = '';
  $('thread').replaceChildren();
  $('intro').hidden = false;
  $('question').value = '';
};
init();
