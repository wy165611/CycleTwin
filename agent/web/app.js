const $ = id => document.getElementById(id);
const labels = {auto:'自动识别', knowledge:'文献检索', distress:'病害查询', cycling:'骑行统计',
  draft:'核查草稿', risk:'风险评估', simulation:'数字孪生仿真', optimization:'养护优化'};
const states = {ok:'完成', unavailable:'资料不足', no_evidence:'无证据', error:'执行失败', not_implemented:'未实现'};
function add(parent, tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  parent.append(node);
  return node;
}
for (const [id, title] of Object.entries(labels)) {
  const opt = add($('intent'), 'option', title);
  opt.value = id;
}
for (const [id, query] of [
  ['knowledge','巡检照片能用于骑行测速吗？'], ['distress','查询病害记录和来源'],
  ['cycling','汇总越线率和未知人数'], ['draft','整理一份养护核查报告']
]) {
  const btn = add($('prompts'), 'button');
  add(btn, 'b', '↗');
  add(btn, 'span', labels[id]);
  add(btn, 'small', query);
  btn.onclick = () => {
    $('intent').value = id;
    $('question').value = query;
    $('question').focus();
  };
}
async function init() {
  try {
    const response = await fetch('/status');
    if (!response.ok) throw Error();
    const data = await response.json();
    $('mode').textContent = data.demo ? '合成演示' : '本地资料';
    $('docs').textContent = data.documents + ' 份';
    $('encoder').textContent = data.encoder;
    $('model').textContent = data.model_enabled ? '已配置模型' : '本地规则';
    for (const id of data.datasets) add($('dataset'), 'option', id).value = id;
    if (data.demo) $('dataset').value = 'demo';
    const notices = [];
    if (data.demo) notices.push('当前记录与文献均为合成样本。');
    if (!data.documents) notices.push('尚无可检索 PDF，请先在本机建索引。');
    if (data.blank_pages) notices.push(data.blank_pages + ' 页无文字，未做 OCR。');
    notices.push(data.model_enabled ? '自动识别会将问题发送至已配置的模型服务。选定任务可跳过模型。' : '未启用语言模型，引用直接摘自原文。');
    $('notice').textContent = notices.join(' ');
    $('send').disabled = false;
  } catch {
    $('mode').textContent = '未连接';
    $('notice').textContent = '无法连接本地服务，请检查启动状态后刷新。';
  }
}
function display(panel, result) {
  panel.replaceChildren();
  add(panel, 'strong', 'CycleTwin · ' + states[result.status]);
  if (result.routing === 'model_unavailable') add(panel,'div','模型不可用，已回退到本地文献检索。','error');
  add(panel, 'div', result.answer, 'answer');
  add(panel, 'p', '计划  ' + result.plan.map(k => labels[k]).join(' → '));
  result.events.forEach(({tool, status, data}, i) => {
    if (tool === 'knowledge') for (const ref of data.citations || []) {
      const quote = add(panel, 'blockquote');
      add(quote,'b',ref.document + ' · PDF 第 ' + ref.page + ' 页');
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
  $('intro').hidden = true;
  $('question').value = '';
  $('send').disabled = $('reset').disabled = true;
  add($('thread'), 'div', question, 'user');
  const panel = add($('thread'), 'article', '正在核对…');
  panel.scrollIntoView({block:'start'});
  try {
    const response = await fetch('/ask', {method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify(payload), signal:AbortSignal.timeout(125000)});
    if (!response.ok) throw Error();
    display(panel, await response.json());
  } catch {
    panel.textContent = '请求未完成，请检查输入和本地服务后重试。';
    panel.className = 'error';
    $('question').value = question;
  } finally {
    $('send').disabled = $('reset').disabled = false;
    panel.scrollIntoView({block:'start'});
  }
};
$('question').onkeydown = event => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $('composer').requestSubmit();
  }
};
$('reset').onclick = () => {
  $('thread').replaceChildren();
  $('intro').hidden = false;
  $('question').value = '';
};
init();
