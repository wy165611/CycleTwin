import {$, esc, icon, num, empty, request, readPref, savePref} from './ui.js';
import {samples, initialIndex, scene, readout, roadPanel, sectionTable, records} from './road.js';
import {cyclingPanel, rankingPanel, weightEditor, contributions, priorityV0Empty, priorityV0Panel, runPriorityV0} from './analysis.js';
import {snapshot, printable} from './report.js';
import {videoController, videoRequest} from './video-controller.js';
import {modes, jobName, videoHeading} from './video.js';
import {inspectionPanel, projectWorkflow} from './inspection.js';

const routes = new Map([
  ['overview', '研究工作台'], ['inspection', '巡检流程'], ['distress', '病害档案'],
  ['sections', '断面净宽'], ['cycling', '骑行统计'], ['priority', '养护排序'],
]);
const state = {
  status: null, catalog: null, data: null, priority: null, workflow: null,
  index: 0, plan: readPref('view') === 'plan', pending: false, failed: false,
};
const content = $('#content');
const dialog = $('#dialog');
const narrow = matchMedia('(max-width: 800px)');
let sequence = 0;
let toastTimer;
const route = () => routes.has(location.hash.slice(2)) ? location.hash.slice(2) : 'overview';

const video = videoController({state, render, load, route, message, showDialog,
  refreshChoices: () => {
    if (!state.status || state.pending) return;
    configureDatasets(state.status, state.data?.dataset);
    markPage();
  },
});

function navigation() {
  const entries = ids => ids.map(id =>
    `<a class="nav-item" href="#/${id}">${icon(id, 19)}${routes.get(id)}</a>`).join('');
  $('#navigation').innerHTML = `<div class="nav-group">${entries(['overview', 'inspection', 'distress'])}</div>
    <div class="nav-group"><h2>分析工具</h2>${entries(['sections', 'cycling', 'priority'])}</div>
    <div class="nav-group"><a href="/agent" class="nav-item agent-link">${icon('spark',19)}Agent 研究助手${icon('enter',15)}</a></div>`;
  document.querySelectorAll('[data-icon]').forEach(el => { el.innerHTML = icon(el.dataset.icon); });
}

function markPage() {
  const id = route();
  savePref('route', id);
  document.title = routes.get(id) + ' · CycleTwin';
  $('#title').textContent = routes.get(id);
  document.querySelectorAll('#navigation a').forEach(a => {
    if (a.hash === '#/' + id) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  });
  const datasetPage = !['priority','inspection'].includes(id) || state.catalog?.jobs.some(j => j.stage === 'complete');
  $('#dataset-label').hidden = !datasetPage;
  $('#export').disabled = !state.status || state.pending || (id === 'inspection' && video.processing()) ||
    !(state.data || state.priority || state.workflow);
  $('#content').setAttribute('aria-busy', String(state.pending));
  $('#reload').disabled = state.pending;
  $('#dataset').disabled = state.pending || !state.status || ![...$('#dataset').options].some(o => o.value);
}

function drawer(open = false) {
  const mobile = narrow.matches;
  const shown = mobile && open;
  document.body.classList.toggle('drawer-open', shown);
  $('.scrim').hidden = !shown;
  $('#sidebar').inert = mobile && !shown;
  $('.main-shell').inert = shown;
  $('#menu').setAttribute('aria-expanded', String(shown));
  if (shown) $('#close-menu').focus();
  else if (mobile && $('#sidebar').contains(document.activeElement)) $('#menu').focus();
}

function message(text) {
  clearTimeout(toastTimer);
  $('#toast').textContent = text;
  $('#toast').hidden = false;
  toastTimer = setTimeout(() => { $('#toast').hidden = true; }, 3200);
}

function showDialog(heading, html) {
  dialog.innerHTML = `<div class="dialog-heading"><h2 id="dialog-title">${heading}</h2>
    <button class="icon-button" id="close-dialog" aria-label="关闭">${icon('close')}</button></div>${html}`;
  $('#close-dialog').onclick = () => dialog.close();
  dialog.showModal();
}

function help() {
  showDialog('使用说明', `<div class="help">
    <h3>查看研究数据</h3><p>在页头选择情景或授权数据集。沿路段拖动断面滑杆，比较自由总宽与最大连续净宽。点击病害记录可定位最近的计算断面。</p>
    <h3>视频巡检</h3><p>在巡检流程上传 MP4，接入 YOLO 后可按时间核对识别结果。检测保留像素坐标，四角标定只对选中的单帧有效。切换页头任务可返回其他视频或原数据集。</p>
    <h3>区分三组数据</h3><p>演示的两种病害位置来自道路示例。骑行统计使用同一份独立的匿名样本。养护实验另有两组候选，只用于比较排序。</p>
    <h3>核对来源</h3><p>断面与骑行详情可查看文件摘要。尺度为 B 级时按情景解读。未知的深度和观测不计为零。</p>
    <h3>进入 Agent</h3><p>选择“Agent 研究助手”可查阅授权文献或记录。它会带入当前数据集，但不会自动发送问题。通过左上角返回原模块。</p>
    <h3>导出与隐私</h3><p>导出仅包含当前分析摘要和来源标识，不含逐人观测、原始文件或聊天内容。请在私有目录保存报告。</p>
  </div>`);
}

function configureDatasets(status, current) {
  const options = status.datasets;
  const labels = new Map([['demo','中央病害'], ['curb','贴路缘病害']]);
  const select = $('#dataset');
  const choices = options.map(id => new Option(status.demo ? labels.get(id) ?? id : id, id));
  if (!status.demo || !options.length) choices.unshift(new Option(options.length ? '选择数据集' : '无授权数据集', ''));
  const jobs = state.catalog?.jobs.filter(job => job.stage === 'complete') || [];
  for (const job of jobs) choices.push(new Option(jobName(job), job.id));
  const job = jobs.find(j => j.id === current);
  const expired = current?.startsWith('video-') && !job && !options.includes(current);
  if (expired && status.demo) choices.unshift(new Option('请重新选择', ''));
  select.replaceChildren(...choices);
  select.value = options.includes(current) || job ? current : (status.demo && !expired ? options[0] : '');
  $('#mode').textContent = job ? modes[job.mode] : status.demo ? '合成演示' : '本地资料';
  $('#mode').classList.toggle('neutral', job ? !['example','preview'].includes(job.mode) : !status.demo);
  $('#mode').hidden = false;
  $('#connection').innerHTML = `<span class="dot"></span><span>本地服务已连接</span>`;
  return select.value;
}

function weightRequest() {
  const values = readPref('weights').split(',').map(Number);
  if (values.length !== 3 || !values.some(v => v > 0) ||
      !values.every(v => Number.isFinite(v) && v >= 0 && v <= 1)) return {};
  const [crossing, offset, slowdown] = values;
  return {weights: {crossing, offset, slowdown}};
}

async function load(dataset, reload = false) {
  const token = ++sequence;
  const previousMode = state.status?.demo;
  const oldDataset = state.data?.dataset;
  state.failed = false;
  state.pending = true;
  state.data = null;
  render();
  try {
    const [status, catalog] = !state.status || reload
      ? await Promise.all([request('/status'), videoRequest('list').catch(() => null)])
      : [state.status, state.catalog];
    if (token !== sequence) return;
    if (previousMode !== status.demo) {
      state.priority = null;
      state.workflow = null;
      if (readPref('mode') !== String(status.demo)) dataset = '';
    }
    state.status = status;
    state.catalog = catalog;
    const selected = configureDatasets(status, dataset);
    const isVideo = catalog?.jobs.some(j => j.id === selected);
    if (dataset?.startsWith('video-') && dataset !== selected) message('视频任务已过期或已移除。');
    savePref('mode', String(status.demo));
    savePref('dataset', selected);
    const [data, priority] = await Promise.all([
      isVideo ? videoRequest('result', {id:selected}) :
      selected ? request('/api/overview', {dataset: selected}).catch(() => ({
        dataset: selected, geometry: {status: 'error'}, cycling: {status: 'error'},
      })) : null,
      !isVideo && status.demo && (!state.priority || reload)
        ? request('/api/priority', weightRequest()).catch(() => null)
        : state.priority,
    ]);
    if (token !== sequence) return;
    state.data = data;
    state.priority = isVideo ? null : priority;
    video.restore();
    const g = data?.geometry;
    if (g?.status === 'ok') {
      const keep = (isVideo ? readPref('station-job') === selected :
        !readPref('station-job') && (!oldDataset || oldDataset === selected || status.demo)) &&
        readPref('station-mode') === String(status.demo);
      const saved = keep ? Number(readPref('station', '-1')) : -1;
      state.index = Number.isInteger(saved) && saved >= 0 && saved < samples(g).length
        ? saved : isVideo ? samples(g).reduce((best,row,i,all) => row.max_clear_m < all[best].max_clear_m ? i : best, 0) : initialIndex(g);
      rememberStation();
    }
  } catch {
    if (token !== sequence) return;
    state.failed = true;
    state.status = null;
    state.priority = null;
    $('#mode').hidden = true;
    $('#connection').innerHTML = '<span class="dot down"></span>本地服务未连接';
    $('#dataset').replaceChildren(new Option('暂无数据', ''));
  } finally {
    if (token === sequence) {
      state.pending = false;
      render();
    }
  }
}

function rememberStation() {
  savePref('station-job', state.data?.video?.id || '');
  savePref('station-mode', String(state.status.demo));
  savePref('station', String(state.index));
}

function roadData() {
  const fallback = {status: state.status.datasets.length ? 'select' : 'empty'};
  return state.data ?? {geometry: fallback, cycling: fallback};
}

function render() {
  markPage();
  if (state.pending) {
    content.innerHTML = '<div role="status" class="loading">正在加载本地数据…</div>';
    return;
  }
  if (state.failed || !state.status) {
    content.innerHTML = `<section class="panel">${empty('工作台暂不可用', 'disconnected',
      '<button class="primary" id="retry">重新连接</button>')}</section>`;
    return;
  }
  const {geometry: g, cycling} = roadData();
  const demo = state.status.demo;
  if (route() === 'priority' && state.data?.video) {
    content.innerHTML = videoHeading(state.data.video, false) + priorityV0Panel(state.data.video.id);
  } else if (route() === 'inspection' || state.data?.video) {
    content.innerHTML = video.panel(route() === 'inspection' ? inspectionPanel(state.workflow, demo) : '');
  } else switch (route()) {
    case 'distress':
      content.innerHTML = records(g);
      break;
    case 'sections':
      content.innerHTML = roadPanel(g, state.index, state.plan, true) +
        (g.status === 'ok' ? sectionTable(g, state.index) : '');
      break;
    case 'cycling':
      content.innerHTML = cyclingPanel(cycling, demo, true);
      break;
    case 'priority':
      content.innerHTML = !demo ? `<section class="panel">${empty('养护排序仅供合成实验',
        '本地资料不参与计算。请用 --demo 模式单独启动工作台，再比较两种候选情景。')}</section>` :
        priorityV0Empty() + (!state.priority ? rankingPanel(null) :
        `<div class="split">${rankingPanel(state.priority, true)}${weightEditor(state.priority)}</div>${contributions(state.priority)}`);
      break;
    default:
      if (!state.data) {
        content.innerHTML = `<section class="panel">${empty('选择研究资料', g.status,
          '<a class="primary" href="#/inspection">新建视频巡检</a>')}</section>`;
        break;
      }
      content.innerHTML = roadPanel(g, state.index, state.plan) +
        `<div class="${demo ? 'split' : ''}">${cyclingPanel(cycling, demo)}${demo ? rankingPanel(state.priority) : ''}</div>`;
  }
  // Keep one semantic table. At narrow widths its own column names become
  // inline labels, so no value depends on a horizontally offscreen header.
  content.querySelectorAll('table').forEach(table => {
    const headings = [...table.tHead.rows[0].cells].map(cell => cell.innerText.replace(/\s+/g, ' '));
    for (const row of table.tBodies[0].rows) {
      for (const cell of row.cells) cell.dataset.column = headings[cell.cellIndex];
    }
  });
}

function updateSection(index) {
  const g = state.data.geometry;
  const rows = samples(g);
  if (!rows[index]) return;
  state.index = index;
  rememberStation();
  const row = rows[index];
  $('#station').value = String(index);
  $('#position').value = num(row.s_m) + ' m';
  $('#station').setAttribute('aria-valuetext', num(row.s_m) + ' 米');
  $('#prev').disabled = index === 0;
  $('#next').disabled = index === rows.length - 1;
  $('#scene').innerHTML = scene(g, row, state.plan);
  $('#readout').innerHTML = readout(g, row);
  document.querySelectorAll('[data-row]').forEach(tr => tr.classList.toggle('selected', Number(tr.dataset.row) === index));
}

// Invert the actual SVG transform so picking stays aligned after resize and
// in both projections. Only select a computed sample, including sparse files.
function pickStation(event) {
  const plane = $('.road-plane');
  if (!plane) return false;
  const p = new DOMPoint(event.clientX, event.clientY).matrixTransform(plane.getScreenCTM().inverse());
  if (p.x < 0 || p.x > 600 || p.y < 0 || p.y > 250) return false;
  const g = state.data.geometry;
  const station = p.x / 600 * g.road.length_m;
  const nearest = samples(g).reduce((best, row, i, all) =>
    Math.abs(row.s_m - station) < Math.abs(all[best].s_m - station) ? i : best, 0);
  if (nearest !== state.index) updateSection(nearest);
  return true;
}

content.addEventListener('pointerdown', e => {
  if (e.button !== 0 || !e.isPrimary || !e.target.closest('#scene')) return;
  if (pickStation(e)) $('#scene').setPointerCapture(e.pointerId);
});
content.addEventListener('pointermove', e => {
  if ($('#scene')?.hasPointerCapture(e.pointerId)) pickStation(e);
});

async function runInspection(file) {
  const form = $('.inspection');
  const button = file ? $('#import') : $('#run-demo');
  form.querySelectorAll('button').forEach(b => { b.disabled = true; });
  form.setAttribute('aria-busy', 'true');
  const previous = button.innerHTML;
  button.textContent = file ? '正在解析…' : '正在运行…';
  const version = sequence;
  try {
    if (file && file.size > 1024 * 1024) throw Error();
    const report = file ? JSON.parse((await file.text()).replace(/^\uFEFF/, '')) : await request('/api/inspection', {});
    if (version !== sequence) return;
    state.workflow = projectWorkflow(report, Boolean(file));
    if (route() === 'inspection') {
      render();
      $(file ? '#import' : '#run-demo').focus({preventScroll: true});
    }
    message(state.workflow.status === 'failed' ? '巡检有失败步骤，请查看明细。' : '巡检报告已更新');
  } catch {
    if (!form.isConnected) return;
    button.innerHTML = previous;
    form.removeAttribute('aria-busy');
    form.querySelectorAll('button').forEach(b => { b.disabled = false; });
    $('#workflow-error').textContent = file ? '无法读取报告。请使用 1 MiB 以内的 workflow.py JSON 输出，原有报告保持不变。'
      : '未能获取巡检结果，请检查本地服务后重试。';
  }
}

async function calculate(reset) {
  const form = $('#weights');
  const weights = Object.fromEntries([...new FormData(form)].map(([k,v]) => [k, Number(v) / 100]));
  if (!reset && !Object.values(weights).some(v => v > 0)) {
    $('#weight-message').textContent = '请至少保留一项正权重。';
    return;
  }
  form.closest('section').querySelectorAll('button,input').forEach(b => { b.disabled = true; });
  $('#weight-message').textContent = '正在复算…';
  try {
    const result = await request('/api/priority', reset ? {} : {weights});
    if (!form.isConnected) return;
    state.priority = result;
    savePref('weights', reset ? '' : [weights.crossing, weights.offset, weights.slowdown].join(','));
    render();
    $(reset ? '#restore-weights' : '#weights button').focus({preventScroll: true});
    message(reset ? '已恢复示例权重' : '已重新计算行为评分');
  } catch {
    if (!form.isConnected) return;
    form.closest('section').querySelectorAll('button,input').forEach(b => { b.disabled = false; });
    $('#weight-message').textContent = '复算失败，仍显示上次结果。';
  }
}

content.addEventListener('input', ({target}) => {
  if (target.id === 'station') updateSection(Number(target.value));
  if (target.id === 'query') {
    let count = 0;
    document.querySelectorAll('[data-filter]').forEach(el => {
      el.hidden = !el.dataset.filter.toLowerCase().includes(target.value.trim().toLowerCase());
      if (!el.hidden) count++;
    });
    $('#matches').textContent = count + ' 条记录';
    $('#no-matches').hidden = count > 0;
  }
  if (target.closest('#weights')) {
    target.nextElementSibling.value = target.value;
    $('#weight-message').textContent = '已修改权重，请重新计算';
  }
});

content.addEventListener('submit', e => {
  if (e.target.id === 'weights') { e.preventDefault(); calculate(false); }
  if (e.target.id === 'priority-v0') { e.preventDefault(); runPriorityV0(e.target); }
});
content.addEventListener('change', ({target}) => {
  if (target.id === 'report-file' && target.files[0]) {
    runInspection(target.files[0]);
    target.value = '';
  }
});
content.addEventListener('click', e => {
  const b = e.target.closest('button');
  if (!b) return;
  if (b.dataset.view) {
    state.plan = b.dataset.view === 'plan';
    savePref('view', b.dataset.view);
    document.querySelectorAll('[data-view]').forEach(el => el.setAttribute('aria-pressed', String(el === b)));
    updateSection(state.index);
  }
  if (b.id === 'prev' || b.id === 'next') updateSection(state.index + (b.id === 'prev' ? -1 : 1));
  if (b.dataset.station != null) {
    updateSection(Number(b.dataset.station));
    $('#station').focus();
    $('.road-panel').scrollIntoView({block: 'start'});
  }
  if (b.dataset.locate != null) {
    state.index = Number(b.dataset.locate);
    rememberStation();
    location.hash = '/sections';
  }
  if (b.id === 'retry') load(readPref('dataset'), true);
  if (b.id === 'restore-weights') calculate(true);
  if (b.id === 'run-demo') runInspection();
  if (b.id === 'import') $('#report-file').click();
  if (b.id === 'clear-report') { state.workflow = null; render(); $('#import').focus(); }
});

function exportReport() {
  const report = snapshot(state);
  showDialog('导出研究报告', `<p class="muted">${report.video ? 'JSON 包含抽样时间、像素坐标、模型摘要与复核状态。打印版仅包含摘要。均不包含视频或原始帧。' : '导出当前数据集的断面、骑行统计和已完成的分析摘要。巡检报告与养护实验单独列出。'}</p>
    <div class="export-actions">
      <button id="json" class="secondary">${icon('file')}下载 JSON</button>
      <button id="print" class="primary">${icon('print')}打印 / 存为 PDF</button>
    </div>`);
  $('#json').onclick = () => {
    const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2)], {type:'application/json'}));
    const a = document.createElement('a');
    a.href = url;
    a.download = 'CycleTwin-' + (report.dataset || 'report') + '.json';
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
    dialog.close();
  };
  $('#print').onclick = () => {
    preparePrint();
    dialog.close();
    window.print();
  };
}

function preparePrint() {
  const container = $('#printout');
  container.innerHTML = printable(state);
  container.querySelectorAll('details').forEach(d => { d.open = true; });
}
window.addEventListener('beforeprint', preparePrint);
window.addEventListener('afterprint', () => $('#printout').replaceChildren());

navigation();
drawer();
narrow.addEventListener('change', () => drawer());
$('#menu').onclick = () => drawer(true);
$('#close-menu').onclick = $('.scrim').onclick = () => { drawer(); $('#menu').focus(); };
$('#sidebar').addEventListener('click', e => { if (e.target.closest('a')) drawer(); });
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && !dialog.open && document.body.classList.contains('drawer-open')) {
    drawer();
    $('#menu').focus();
  }
});
$('#skip').onclick = e => { e.preventDefault(); content.focus(); };
$('#dataset').onchange = e => load(e.target.value);
$('#help').onclick = help;
$('#export').onclick = exportReport;
$('#reload').onclick = () => load(state.data?.dataset ?? readPref('dataset'), true);
window.addEventListener('hashchange', () => {
  drawer();
  render();
  window.scrollTo(0, 0);
  content.focus({preventScroll: true});
});
load(readPref('dataset'));
