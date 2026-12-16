import fs from 'node:fs';
import path from 'node:path';

const CDP = process.env.CDP_URL || 'http://127.0.0.1:19222';
const APP = process.env.APP_URL || 'http://127.0.0.1:8781/';
const IMG_DIR = process.argv[2];
const OUT = process.argv[3];
const OBS_Q = '只根据这张图描述可见的路表纹理和是否有连续裂纹；对看不清的内容请说看不清，不查询以前的道路记录，不估算宽度深度';
const NEGATED_NORM_Q = '只看这张照片描述可见路表和裂纹，不要查规范或以往记录。';

const sleep = ms => new Promise(r => setTimeout(r, ms));
const checks = [];
function check(name, ok, detail) {
  checks.push({ name, ok: Boolean(ok), detail });
  if (!ok) console.error('FAIL', name, detail);
}

const target = await fetch(`${CDP}/json/new?${encodeURIComponent(APP)}`, { method: 'PUT' }).then(r => r.json());
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject; });
let nextId = 1;
const pending = new Map();
ws.onmessage = event => {
  const msg = JSON.parse(event.data);
  if (msg.id && pending.has(msg.id)) {
    const { resolve, reject } = pending.get(msg.id);
    pending.delete(msg.id);
    if (msg.error) reject(new Error(JSON.stringify(msg.error)));
    else resolve(msg.result);
  }
};
function send(method, params = {}) {
  const id = nextId++;
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify({ id, method, params }));
  });
}
async function evaluate(expression) {
  const result = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
  if (result.exceptionDetails) throw new Error('eval failed: ' + JSON.stringify(result.exceptionDetails));
  return result.result.value;
}
async function waitFor(expression, timeout = 60000) {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    try {
      if (await evaluate(`Boolean(${expression})`)) return true;
    } catch {}
    await sleep(120);
  }
  throw new Error('timeout waiting for ' + expression);
}
async function setFiles(name) {
  const doc = await send('DOM.getDocument', { depth: -1, pierce: true });
  const node = await send('DOM.querySelector', { nodeId: doc.root.nodeId, selector: '#image' });
  await send('DOM.setFileInputFiles', { nodeId: node.nodeId, files: [path.join(IMG_DIR, name)] });
  await evaluate(`document.getElementById('image').dispatchEvent(new Event('change', {bubbles:true})); true`);
}
async function setQuestion(text) {
  await evaluate(`(() => { const t = document.getElementById('question'); t.value = ${JSON.stringify(text)}; t.dispatchEvent(new Event('input', {bubbles:true})); return t.value; })()`);
}
async function setIntent(value) {
  return evaluate(`(() => { const s = document.getElementById('intent'); s.value = ${JSON.stringify(value)}; s.dispatchEvent(new Event('change', {bubbles:true})); return s.value; })()`);
}
async function readPanel() {
  return evaluate(`(() => {
    const panel = document.querySelector('#thread article:last-child');
    const events = [...panel.querySelectorAll('details pre')].map(e => e.textContent);
    return {
      text: panel.innerText,
      strong: panel.querySelector('strong')?.innerText || null,
      observation: panel.querySelector('.observation')?.innerText || null,
      answer: panel.querySelector('.answer')?.innerText || null,
      blockquotes: [...panel.querySelectorAll('blockquote b')].map(b => b.innerText),
      quotes: [...panel.querySelectorAll('blockquote div')].map(d => d.innerText),
      details: events,
      model: document.getElementById('model').innerText,
      lastUser: [...document.querySelectorAll('#thread .user')].at(-1)?.innerText || null,
    };
  })()`);
}
async function submitAndWait() {
  const before = await evaluate(`document.querySelectorAll('#thread article').length`);
  await evaluate(`document.getElementById('send').click(); true`);
  await waitFor(`document.querySelectorAll('#thread article').length === ${before + 1} && !document.querySelector('#thread article:last-child').textContent.includes('正在核对')`, 90000);
  return readPanel();
}

await send('Page.enable');
await send('Runtime.enable');
await send('DOM.enable');
await send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false });
await waitFor(`document.getElementById('send') && !document.getElementById('send').disabled`);
const initial = await evaluate(`(() => ({
  title: document.title,
  mode: document.getElementById('mode').innerText,
  model: document.getElementById('model').innerText,
  imageBoxHidden: document.getElementById('imagebox').hidden,
  intentOptions: [...document.getElementById('intent').options].map(o => o.value),
  promptLabels: [...document.querySelectorAll('#prompts button span')].map(s => s.innerText),
  notice: document.getElementById('notice').innerText,
}))()`);
check('ui_init_vision_enabled', initial.imageBoxHidden === false
  && initial.intentOptions.includes('image_observation')
  && initial.promptLabels.includes('图片观察')
  && initial.notice.includes('不是检测或量测'), initial);

// Client-side invalid type guard: a programmatically supplied GIF is cleared with a visible warning.
const badFileState = await evaluate(`(() => {
  const input = document.getElementById('image');
  const transfer = new DataTransfer();
  transfer.items.add(new File(['synthetic'], 'bad.gif', { type: 'image/gif' }));
  input.files = transfer.files;
  input.dispatchEvent(new Event('change', { bubbles: true }));
  return { files: input.files.length, note: document.getElementById('imagenote').innerText };
})()`);
check('ui_rejects_non_image_type', badFileState.files === 0 && badFileState.note.includes('不支持'), badFileState);

// Natural same sentence, image A (crack) and image B (clean); only image differs.
await setQuestion(OBS_Q);
await setFiles('road_crack.png');
const note = await evaluate(`document.getElementById('imagenote').innerText`);
check('ui_shows_selected_image', note.includes('road_crack.png'), note);
const crack = await submitAndWait();
check('browser_natural_crack', crack.answer && crack.answer.includes('图片观察（不是检测或量测）：疑似可见裂纹')
  && crack.observation === '图片观察 · 不是检测或量测'
  && !crack.text.includes('工具请求无效')
  && crack.blockquotes.length === 0
  && crack.model.includes('上次成功')
  && crack.lastUser.includes('road_crack.png'), crack);

const afterSubmit = await evaluate(`({question: document.getElementById('question').value, files: document.getElementById('image').files.length})`);
check('ui_clears_after_send', afterSubmit.question === '' && afterSubmit.files === 0, afterSubmit);

await setQuestion(OBS_Q);
await setFiles('road_clean.png');
const clean = await submitAndWait();
check('browser_natural_clean', clean.answer && clean.answer.includes('图片观察（不是检测或量测）：未见明显裂纹')
  && clean.observation === '图片观察 · 不是检测或量测'
  && !clean.text.includes('工具请求无效')
  && clean.blockquotes.length === 0
  && clean.model.includes('上次成功'), clean);
check('browser_two_images_correspond', crack.answer !== clean.answer
  && crack.answer.includes('疑似可见裂纹') && clean.answer.includes('未见明显裂纹'),
  { crack: crack.answer, clean: clean.answer });

// Explicit UI entry: click the observation prompt and upload blurred road image.
await evaluate(`([...document.querySelectorAll('#prompts button')].find(b => b.querySelector('span')?.innerText === '图片观察')).click(); true`);
const selectedIntent = await evaluate(`document.getElementById('intent').value`);
await setFiles('road_blur.png');
const blur = await submitAndWait();
check('browser_explicit_ui_blur', selectedIntent === 'image_observation'
  && blur.answer && blur.answer.includes('无法判断')
  && blur.observation === '图片观察 · 不是检测或量测', blur);

// Explicit UI entry with non-road colour blocks.
await evaluate(`([...document.querySelectorAll('#prompts button')].find(b => b.querySelector('span')?.innerText === '图片观察')).click(); true`);
await setFiles('nonroad.png');
const nonroad = await submitAndWait();
check('browser_explicit_ui_nonroad', nonroad.answer && nonroad.answer.includes('无法判断')
  && nonroad.observation === '图片观察 · 不是检测或量测', nonroad);

// FIX4: the same method question text-only must stay local knowledge, not cycling stats.
await setIntent('auto');
await setQuestion('巡检照片能用于骑行测速吗？');
const rag = await submitAndWait();
check('browser_local_normative_path', rag.blockquotes.length === 1
  && rag.blockquotes[0].includes('PDF 第 2 页')
  && rag.quotes.some(q => q.includes('连续视频'))
  && rag.answer.includes('原文摘录')
  && rag.text.includes('计划 文献检索')
  && !rag.text.includes('骑行统计') && !rag.answer.includes('纳入')
  && rag.observation === null && !rag.text.includes('图片观察'), rag);

// FIX4: the same method question with an attached clear image also stays local knowledge.
await setIntent('auto');
await setQuestion('巡检照片能用于骑行测速吗？');
await setFiles('road_crack.png');
const methodImage = await submitAndWait();
check('browser_speed_method_with_image_local', methodImage.observation === null
  && methodImage.lastUser.includes('road_crack.png')
  && methodImage.blockquotes.length === 1
  && methodImage.blockquotes[0].includes('PDF 第 2 页')
  && methodImage.quotes.some(q => q.includes('连续视频'))
  && methodImage.answer.includes('原文摘录')
  && methodImage.text.includes('计划 文献检索')
  && !methodImage.text.includes('骑行统计') && !methodImage.answer.includes('纳入')
  && !methodImage.text.includes('图片观察')
  && !methodImage.text.includes('工具请求无效'), methodImage);

// FIX4: an ordinary synonym method consultation with an image gets an honest local refusal.
await setIntent('auto');
await setQuestion('巡检抽帧能用来测骑行速度吗？');
await setFiles('road_crack.png');
const methodSyn = await submitAndWait();
check('browser_speed_method_synonym_local', methodSyn.observation === null
  && methodSyn.lastUser.includes('road_crack.png')
  && methodSyn.answer.includes('没有足够依据')
  && methodSyn.text.includes('计划 文献检索')
  && !methodSyn.text.includes('骑行统计') && !methodSyn.answer.includes('纳入')
  && methodSyn.blockquotes.length === 0
  && !methodSyn.text.includes('图片观察')
  && !methodSyn.text.includes('工具请求无效'), methodSyn);

// FIX5: a trajectory method consultation with an image must stay local, not hard-route to
// cycling statistics merely because the word "轨迹" appears.
await setIntent('auto');
await setQuestion('骑行轨迹能用来测速吗');
await setFiles('road_crack.png');
const methodTrack = await submitAndWait();
check('browser_speed_method_track_local', methodTrack.observation === null
  && methodTrack.lastUser.includes('road_crack.png')
  && methodTrack.answer.includes('没有足够依据')
  && methodTrack.text.includes('计划 文献检索')
  && !methodTrack.text.includes('骑行统计') && !methodTrack.answer.includes('纳入')
  && methodTrack.blockquotes.length === 0
  && !methodTrack.text.includes('图片观察')
  && !methodTrack.text.includes('工具请求无效'), methodTrack);

// FIX5: a drone-video method consultation without an image is also local knowledge, not stats.
await setIntent('auto');
await setQuestion('可以用无人机视频测速度吗');
const methodDrone = await submitAndWait();
check('browser_speed_method_drone_local', methodDrone.observation === null
  && methodDrone.answer.includes('没有足够依据')
  && methodDrone.text.includes('计划 文献检索')
  && !methodDrone.text.includes('骑行统计') && !methodDrone.answer.includes('纳入')
  && methodDrone.blockquotes.length === 0
  && !methodDrone.text.includes('图片观察')
  && !methodDrone.text.includes('工具请求无效'), methodDrone);

// FIX5: the exact polite-tail statistics request (which broke in 878f924) uses the model/data path.
await setIntent('auto');
await setQuestion('请根据已授权的骑行视频轨迹统计骑行速度，可以吗？');
const speedStats = await submitAndWait();
check('browser_speed_stats_authorized', speedStats.observation === null
  && speedStats.answer.includes('纳入 4 人')
  && speedStats.answer.includes('越线率')
  && !speedStats.answer.includes('没有足够依据')
  && !speedStats.text.includes('工具请求无效'), speedStats);

// Blind-test standard text question without image must stay local knowledge, not image observation.
await setIntent('auto');
await setQuestion('请描述路面标准第4.7.2条对自行车专用路的要求');
const standard = await submitAndWait();
check('browser_standard_text_local_knowledge', standard.observation === null
  && !standard.text.includes('图片观察（不是检测或量测')
  && !standard.text.includes('工具请求无效')
  && standard.text.includes('计划 文献检索')
  && standard.blockquotes.length === 0
  && standard.details.some(d => d.includes('"reason": "body_required"'))
  && standard.answer.includes('没有足够依据'), standard);

// FIX3: explicitly excluded norm word must not preempt observation of the uploaded image.
await setIntent('auto');
await setQuestion(NEGATED_NORM_Q);
await setFiles('road_crack.png');
const negatedNorm = await submitAndWait();
check('browser_negated_norm_with_image_observes', negatedNorm.observation === '图片观察 · 不是检测或量测'
  && negatedNorm.answer && negatedNorm.answer.includes('图片观察（不是检测或量测）：疑似可见裂纹')
  && negatedNorm.lastUser.includes('road_crack.png')
  && negatedNorm.blockquotes.length === 0
  && !negatedNorm.answer.includes('没有足够依据')
  && !negatedNorm.text.includes('计划 文献检索')
  && negatedNorm.details.some(d => d.includes('"crack_status": "疑似可见裂纹"')), negatedNorm);

// FIX3: a real positive norm request with an attached image still stays on local evidence.
await setIntent('auto');
await setQuestion('请查规范：路面标准对自行车专用路的要求是什么？');
await setFiles('road_crack.png');
const positiveNormImage = await submitAndWait();
check('browser_positive_norm_with_image_local', positiveNormImage.observation === null
  && positiveNormImage.lastUser.includes('road_crack.png')
  && positiveNormImage.answer.includes('没有足够依据')
  && positiveNormImage.text.includes('计划 文献检索')
  && !positiveNormImage.text.includes('图片观察（不是检测或量测')
  && positiveNormImage.blockquotes.length === 0
  && positiveNormImage.details.some(d => d.includes('"reason": "body_required"')), positiveNormImage);

// Recheck authorized local dataset path through the real model tool_calls route.
await setIntent('auto');
await setQuestion('查询病害记录和来源');
const dataset = await submitAndWait();
check('browser_authorized_data_path', dataset.observation === null
  && dataset.answer.includes('1 条病害记录')
  && dataset.details.some(d => d.includes('synthetic-central-1'))
  && !dataset.text.includes('工具请求无效'), dataset);

// Mobile-width visibility check for the observation badge/answer.
await send('Emulation.setDeviceMetricsOverride', { width: 360, height: 800, deviceScaleFactor: 1, mobile: true });
await evaluate(`([...document.querySelectorAll('#prompts button')].find(b => b.querySelector('span')?.innerText === '图片观察')).click(); true`);
await setFiles('road_crack.png');
const mobile = await submitAndWait();
const fits = await evaluate(`document.documentElement.scrollWidth <= innerWidth + 1`);
check('browser_mobile_observation', mobile.answer && mobile.answer.includes('疑似可见裂纹')
  && mobile.observation === '图片观察 · 不是检测或量测' && fits, { answer: mobile.answer, fits });

const screenshot = await send('Page.captureScreenshot', { format: 'png' });
fs.writeFileSync(path.join(path.dirname(OUT), 'browser_observation.png'), Buffer.from(screenshot.data, 'base64'));
const summary = { app: APP, viewport: [1280, 900], checks, passed: checks.filter(c => c.ok).length, failed: checks.filter(c => !c.ok).length };
fs.writeFileSync(OUT, JSON.stringify(summary, null, 2) + '\n');
console.log(JSON.stringify({ passed: summary.passed, failed: summary.failed, checks: checks.map(c => [c.name, c.ok]) }));
ws.close();
process.exit(summary.failed ? 1 : 0);
