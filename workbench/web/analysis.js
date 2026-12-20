import {$, esc, num, pct, icon, link, title, source, empty, note, post} from './ui.js';

const metrics = {crossing: '越线', offset: '横向避让', slowdown: '相对减速'};
const keys = Object.keys(metrics);
const names = new Map([['synthetic-center', '中央病害'], ['synthetic-curb', '贴路缘病害']]);
export const candidateName = id => esc(names.get(id) ?? id);

function metricBars(data) {
  return `<div class="metric-bars">${keys.map(key => {
    const metric = data.metrics[key];
    return `<div class="metric-row">
      <span>${metrics[key]}</span>
      <div class="metric-bar">
        <svg viewBox="0 0 200 8" preserveAspectRatio="none" aria-hidden="true">
          <rect width="200" height="8" fill="#eaf0f8"/>
          <rect width="${(metric.rate ?? 0) * 200}" height="8" fill="#3164d8"/>
        </svg>
      </div>
      <strong>${pct(metric.rate)}</strong><span class="fraction">${metric.yes} / ${metric.denominator}</span>
    </div>`;
  }).join('')}</div>`;
}

export function cyclingPanel(data, demo, detail = false) {
  if (data.status !== 'ok' && !data.metrics) {
    return `<section class="panel">${empty('暂无骑行统计', data.status)}</section>`;
  }
  const count = data.cohort.included;
  const c = data.metrics.crossing;
  const threshold = data.thresholds;
  const missing = keys.filter(k => data.metrics[k].missing_warning).map(k => metrics[k]).join('、');
  const context = demo ? '独立合成样本' : source(data.source);
  const comparison = new Map([
    ['at_or_above', '达到或高于判据'], ['below', '低于判据'], ['uncertain', '跨越判据，暂不能判定'],
  ]).get(c.threshold_comparison) ?? '没有纳入样本，暂不能判定';
  return `<section class="panel content-panel behavior">
    ${title('骑行行为', detail ? `<span class="muted">${context}</span>` : link('cycling','查看统计'))}
    <div class="subhead"><span>${detail ? '上游自由流' : context} · 纳入 ${count} / ${data.total} 人</span>
      <span>发生 / 可判定</span></div>
    ${metricBars(data)}
    ${detail ? '' : `<p class="panel-foot">越线未知 ${c.unknown} 人，敏感性范围 ${pct(c.lower)} – ${pct(c.upper)}</p>`}
    ${detail ? `<dl class="facts">
      <div><dt>观测总数</dt><dd>${data.total} 人</dd></div>
      <div><dt>纳入自由流</dt><dd>${count} 人</dd></div>
      <div><dt>排除非自由流</dt><dd>${data.cohort.excluded_nonfree} 人</dd></div>
      <div><dt>自由流未知</dt><dd>${data.cohort.unknown_free_flow} 人</dd></div>
    </dl>` : ''}
  </section>
  ${detail ? `<section class="panel content-panel">
    ${title('可判定样本与敏感性')}
    <div class="table-wrap"><table><thead><tr><th>行为</th><th>发生</th><th>未发生</th><th>未知</th><th>有效分母</th><th>发生率</th><th>缺失率</th><th>敏感性范围</th></tr></thead>
    <tbody>${keys.map(k => {
      const m = data.metrics[k];
      return `<tr><th scope="row">${metrics[k]}</th><td>${m.yes}</td><td>${m.no}</td>
        <td>${m.unknown}</td><td>${m.denominator}</td><td>${pct(m.rate,2)}</td>
        <td class="${m.missing_warning ? 'warning-text' : ''}">${pct(m.missing_rate)}</td><td>${pct(m.lower)} – ${pct(m.upper)}</td></tr>`;
    }).join('')}</tbody></table></div>
    ${missing ? `<p class="notice">${icon('warning',17)}${missing}的缺失率超过 ${pct(threshold.missing_warn)}，请核查未知记录。</p>` : ''}
    ${note('每项发生率使用各自的可判定人数。敏感性上下界分别假设所有未知项均未发生、均发生，并非置信区间。')}
    <dl class="pair-list">
      <div><dt>群体越线率判据 ${pct(threshold.crossing_rate)}</dt><dd>${comparison}</dd></div>
      <div><dt>个体横移 / 相对减速阈值</dt><dd>${num(threshold.offset_m)} m / ${pct(threshold.slowdown)}</dd></div>
      <div><dt>停车 / 推行</dt><dd>${data.speed_counts.stops} 人 / ${data.speed_counts.pushes} 人</dd></div>
      <div><dt>计作完全减速</dt><dd>${data.speed_counts.coded_full_reduction} 人</dd></div>
      <div><dt>逐帧法 / 双断面法</dt><dd>${data.speed_counts.frames} 人 / ${data.speed_counts.gates} 人</dd></div>
      <div><dt>零基线 / 无法判定速度</dt><dd>${data.speed_counts.zero_baseline} 人 / ${data.speed_counts.missing_or_unknown} 人</dd></div>
    </dl>
    ${note((demo ? '骑行样本独立于两种病害情景，切换情景不会改变统计结果。' : '') + '已确认因病害停车或推行的对象计作完全减速，二者可能重叠。')}
    <details><summary>观测文件 SHA-256</summary><code>${esc(data.sha256)}</code></details>
  </section>` : ''}`;
}

function rankedColumn(ranking, width) {
  if (ranking.status !== 'ranked') return '<p class="warning-text">暂不能排序</p>';
  return ranking.groups.map(group => `<div class="rank-row">
    <span class="rank-number">${group.rank}</span>
    <span>${group.candidate_ids.map(candidateName).join('、')}${group.tied ? '（并列）' : ''}</span>
    <strong>${width ? pct(group.value,2) : num(group.value,3).replace(/0$/, '')}</strong>
  </div>`).join('');
}

function rankGraph(report) {
  const left = report.rankings.width_loss, right = report.rankings.behavior_risk;
  const paired = left.groups.length === 2 && right.groups.length === 2 && report.candidates.length === 2;
  const start = left.groups[0]?.candidate_ids[0];
  const reversed = paired && right.groups[0].candidate_ids[0] !== start;
  const y = reversed ? 62 : 20;
  return `<div class="rank-graph">
    <div><h3>净宽损失率</h3>${rankedColumn(left, true)}</div>
    ${paired ? `<svg viewBox="0 0 76 82" aria-hidden="true" preserveAspectRatio="none">
      <path d="M2 20 C33 20 43 ${y} 74 ${y}" fill="none" stroke="#3164d8" stroke-width="2"/>
      <path d="M2 62 C33 62 43 ${82 - y} 74 ${82 - y}" fill="none" stroke="#178379" stroke-width="2"/>
      <g fill="#3164d8"><circle cx="3" cy="20" r="3"/><circle cx="73" cy="${y}" r="3"/></g>
      <g fill="#178379"><circle cx="3" cy="62" r="3"/><circle cx="73" cy="${82 - y}" r="3"/></g>
    </svg>` : '<span></span>'}
    <div><h3>行为评分</h3>${rankedColumn(right, false)}</div>
  </div>`;
}

const holdReasons = {
  no_observations: '没有观测', no_included_observations: '没有纳入样本',
  all_undeterminable: '所有指标不可判定',
  insufficient_evidence_crossing: '越线有效分母为零',
  insufficient_evidence_offset: '横移有效分母为零',
  insufficient_evidence_slowdown: '减速有效分母为零',
  crossing_rate_sensitivity_straddles_5pct: '越线敏感性范围跨越 5% 判据',
  score_sensitivity_interval_overlap: '候选的评分敏感性范围重叠',
};

export function rankingPanel(report, detail = false) {
  if (!report) return `<section class="panel">${empty('无法获取养护排序', 'error')}</section>`;
  const ranking = report.rankings.behavior_risk;
  const onHold = ranking.status === 'hold';
  return `<section class="panel content-panel ranking">
    ${title(detail ? '两种排序对照' : '养护排序', detail ? '<span class="tag">合成实验</span>' : link('priority','调整权重'))}
    ${rankGraph(report)}
    ${onHold ? `<ul class="notice">${ranking.hold_reasons.map(reason => {
      const [ids, code] = reason.split(':');
      return `<li>${ids.split('/').map(candidateName).join('、')}，${esc(holdReasons[code] || code)}</li>`;
    }).join('')}</ul>` : ''}
    <p class="panel-foot">独立合成实验 · 仅比较排序，不作为现场养护建议</p>
  </section>`;
}

export function weightEditor(report) {
  const weights = report.weights;
  return `<section class="panel content-panel">
    ${title('行为评分权重','<button class="text-button" type="button" id="restore-weights">恢复示例</button>')}
    <form id="weights">
      ${keys.map(k => `<label class="weight-row"><span>${metrics[k]}</span>
        <input type="range" name="${k}" aria-label="${metrics[k]}权重" min="0" max="100" step="1" value="${Math.round(weights[k] * 100)}">
        <output>${Math.round(weights[k] * 100)}</output></label>`).join('')}
      <div class="form-actions"><span id="weight-message" role="status">权重按比例归一化后计算</span>
        <button type="submit" class="primary">重新计算</button></div>
    </form>
  </section>`;
}

export function contributions(report) {
  return `<section class="panel content-panel">
    ${title('评分依据')}
    <p class="muted">三个指标按可判定样本计算发生率，再按归一化权重加总。候选观测来自养护实验，与骑行统计使用的样本独立。</p>
    <div class="table-wrap"><table><thead><tr><th>候选情景</th><th>净宽</th><th>纳入</th>
      ${keys.map(k => `<th>${metrics[k]}贡献 <span class="column-note">权重 ${pct(report.weights.normalized[k])}</span></th>`).join('')}
      <th>评分</th><th>敏感性范围</th></tr></thead>
      <tbody>${report.candidates.map(c => `<tr>
        <th scope="row">${candidateName(c.candidate_id)}</th><td>${num(c.width_loss.max_clear_m)} m</td><td>${c.behavior.included} 人</td>
        ${keys.map(k => `<td>${num(c.behavior.metrics[k].score_contribution, 3)}</td>`).join('')}
        <td>${num(c.behavior.score, 3)}</td><td>${num(c.behavior.score_sensitivity.lower,3)} – ${num(c.behavior.score_sensitivity.upper,3)}</td>
      </tr>`).join('')}</tbody>
    </table></div>
    ${report.candidates.map(c => `<details><summary>${candidateName(c.candidate_id)}的样本明细</summary>
      <dl class="pair-list">${keys.map(k => {
        const m = c.behavior.metrics[k];
        return `<div><dt>${metrics[k]}</dt><dd>${m.numerator} / ${m.denominator} · 未知 ${m.unknown} · 发生率 ${pct(m.rate)}</dd></div>`;
      }).join('')}</dl></details>`).join('')}
    ${note('行为评分缺少有效分母、越线率的敏感性范围跨越 5% 判据，或候选得分范围重叠时，系统会保留净宽对照并暂缓行为排序。')}
  </section>`;
}

// Priority V0 for the current video job, via POST /api/priority/v0. The response is shown as
// Method A and Method B side by side, never merged. Server text reaches the page through
// textContent only. The static markup below holds no server values.
const boundaries = ['paint_line', 'curb_edge', 'soft_bollard_line', 'unmarked_lane_edge',
  'none_hard_barrier', 'none_no_adjacent_motor_lane'];
const separations = ['hard_physical', 'non_physical_or_crossable', 'unknown'];
const decimal = /^(\d+(\.\d*)?|\.\d+)$/;
const whole = /^\d+$/;
const jobId = /^video-[a-f0-9]{24}$/;
const requestLimit = 2 * 1024 * 1024; // Bytes. The server rejects larger bodies of this route with 422 and no detail.
const videoErrors = new Map([
  [404, '视频任务已不存在，请重新选择任务。'],
  [409, '视频任务尚未完成，请等待处理结束。'],
]);
const option = value => `<option value="${value}">${value}</option>`;

export function priorityV0Empty() {
  return `<section class="panel">
    <div class="empty">${icon('file', 26)}<h2>养护优先级需要视频任务</h2>
    <p>完成一个视频巡检任务后，这里会用它的单帧断面与车道几何运行 V0 评级。</p>
    ${link('inspection', '前往视频巡检')}</div>
  </section>`;
}

export function priorityV0Panel(job) {
  return `<section class="panel content-panel priority-v0">
    ${title('养护优先级 V0', '<span class="tag">实验</span>')}
    ${note('逐个病害给出方法 A（几何）与方法 B（骑行行为）结果，两列并列显示，不合并为单一等级。结果为实验输出，不作为现场养护建议。')}
    <form id="priority-v0" class="v0-form" data-job="${esc(job)}" novalidate>
      <fieldset class="v0-group">
        <legend>车道与分隔</legend>
        <div class="v0-grid">
          <label class="v0-field">分隔类型
            <select name="divider_type"><option value="">未声明</option>${boundaries.map(option).join('')}</select>
          </label>
        </div>
        ${note('none_* 表示该边界不可跨越。未声明时，方法 B 保留，原因为 crossing_boundary_missing。')}
      </fieldset>
      <fieldset class="v0-group">
        <legend>交通流暴露</legend>
        <div class="v0-grid">
          <label class="v0-field">分隔方式
            <select name="separation" required><option value="">请选择</option>${separations.map(option).join('')}</select>
          </label>
          <label class="v0-field wide">速度样本 (km/h，逗号分隔)
            <input name="speed_samples_kmh" autocomplete="off" placeholder="例如 42, 47, 51">
          </label>
          <label class="v0-field">v85 (km/h)<input name="v85_kmh" inputmode="decimal" autocomplete="off"></label>
          <label class="v0-field">v85 样本数<input name="speed_sample_count" inputmode="numeric" autocomplete="off"></label>
          <label class="v0-field">车辆数<input name="vehicle_count" inputmode="numeric" autocomplete="off"></label>
          <label class="v0-field">观测时长 (s)<input name="duration_s" inputmode="decimal" autocomplete="off"></label>
          <label class="v0-field">车道数<input name="lane_count" inputmode="numeric" autocomplete="off" placeholder="默认 1"></label>
        </div>
        ${note('速度样本与 v85 二选一。车辆数与观测时长需同时填写，车道数需与二者一起填写。留空的项目会使流量或速度区间变宽。')}
      </fieldset>
      <div class="form-actions">
        <span id="priority-v0-message" role="status" class="muted"></span>
        <button type="submit" class="primary">运行 V0 评级</button>
      </div>
    </form>
    <div id="priority-v0-output" aria-live="polite"></div>
  </section>`;
}

// Turns the form into the exposure payload. Blank optional fields are left out, so the server
// widens the interval for them, as its own rules do. Returns {error} for an invalid entry.
function exposureFrom(form) {
  const field = name => form.elements[name].value.trim();
  const fail = error => ({error});
  const separation = field('separation');
  if (!separation) return fail('请选择分隔方式。');
  const exposure = {separation};
  const speeds = field('speed_samples_kmh');
  const v85 = field('v85_kmh');
  const count = field('speed_sample_count');
  const vehicles = field('vehicle_count');
  const duration = field('duration_s');
  const lanes = field('lane_count');
  if (speeds && (v85 || count)) return fail('速度样本与 v85 只能填写一种。');
  if (speeds) {
    const parts = speeds.split(',').map(part => part.trim());
    if (!parts.every(part => decimal.test(part))) return fail('速度样本须为逗号分隔的非负数字。');
    exposure.speed_samples_kmh = parts.map(Number);
  }
  if (v85 || count) {
    if (!v85 || !count) return fail('使用 v85 时，v85 与速度样本数需同时填写。');
    if (!decimal.test(v85)) return fail('v85 须为非负数字。');
    if (!whole.test(count)) return fail('速度样本数须为非负整数。');
    exposure.v85_kmh = Number(v85);
    exposure.speed_sample_count = Number(count);
  }
  if (vehicles) {
    if (!whole.test(vehicles)) return fail('车辆数须为非负整数。');
    exposure.vehicle_count = Number(vehicles);
  }
  if (duration) {
    if (!decimal.test(duration) || Number(duration) <= 0) return fail('观测时长须大于 0。');
    exposure.duration_s = Number(duration);
  }
  if (lanes) {
    if (!whole.test(lanes) || Number(lanes) < 1) return fail('车道数须为不小于 1 的整数。');
    if (!vehicles || !duration) return fail('填写车道数时，车辆数与观测时长也需填写。');
    exposure.lane_count = Number(lanes);
  }
  return {exposure};
}

function node(tag, text = '', className = '') {
  const element = document.createElement(tag);
  if (text !== '') element.textContent = text;
  if (className) element.className = className;
  return element;
}

function listOf(items) {
  if (!Array.isArray(items) || !items.length) return node('span', '无', 'muted');
  const list = node('ul', '', 'v0-list');
  for (const item of items) list.append(node('li', String(item)));
  return list;
}

function interval(value) {
  return Array.isArray(value) && value.length === 2 ? value.join(' – ') : '—';
}

function pair(term, value) {
  const wrap = node('div');
  const dd = node('dd');
  if (value instanceof Node) dd.append(value);
  else dd.textContent = String(value);
  wrap.append(node('dt', term), dd);
  return wrap;
}

function methodList(method = {}) {
  const list = node('dl', '', 'v0-method');
  list.append(
    pair('等级', method.grade ?? '—'),
    pair('等级区间', interval(method.grade_interval)),
    pair('保留原因', listOf(method.hold_reasons)),
    pair('警告', listOf(method.warnings)),
  );
  return list;
}

function defectRow(defect) {
  const row = node('tr');
  const id = node('th', String(defect.distress_id ?? '—'));
  id.scope = 'row';
  const station = defect.station;
  const stationCell = node('td', station
    ? `${num(station.station_m, 2)} m · 损失率 ${num(station.loss_ratio, 3)}` : '—');
  stationCell.dataset.column = '断面';
  const crossing = defect.crossing_boundary ?? {};
  const crossingCell = node('td', '', 'v0-cell');
  crossingCell.dataset.column = '跨越边界';
  crossingCell.append(node('div', String(crossing.status ?? '—')));
  if (crossing.boundary_type) crossingCell.append(node('div', String(crossing.boundary_type), 'muted'));
  if (Array.isArray(defect.warnings) && defect.warnings.length) {
    crossingCell.append(node('div', '警告', 'muted'), listOf(defect.warnings));
  }
  const methodA = node('td', '', 'v0-cell');
  methodA.dataset.column = '方法 A（几何）';
  methodA.append(methodList(defect.method_a));
  const methodB = node('td', '', 'v0-cell');
  methodB.dataset.column = '方法 B（骑行行为）';
  methodB.append(methodList(defect.method_b));
  row.append(id, stationCell, crossingCell, methodA, methodB);
  return row;
}

function headRow(labels) {
  const thead = node('thead');
  const row = node('tr');
  for (const text of labels) row.append(node('th', text));
  thead.append(row);
  return thead;
}

function tableWrap(table) {
  const wrap = node('div', '', 'table-wrap');
  wrap.append(table);
  return wrap;
}

function defectTable(defects) {
  if (!Array.isArray(defects) || !defects.length) return node('p', '没有可评级的病害。', 'muted');
  const table = node('table', '', 'v0-table');
  const body = node('tbody');
  body.append(...defects.map(defectRow));
  table.append(headRow(['病害编号', '断面', '跨越边界', '方法 A（几何）', '方法 B（骑行行为）']), body);
  return tableWrap(table);
}

function measureTable(reference) {
  const detections = reference?.detections;
  if (!Array.isArray(detections) || !detections.length) return null;
  const body = node('tbody');
  for (const detection of detections) {
    const row = node('tr');
    const id = node('th', String(detection.id ?? '—'));
    id.scope = 'row';
    const area = node('td', num(detection.area_m2, 3));
    area.dataset.column = '面积 (m²)';
    const long = node('td', num(detection.long_m, 2));
    long.dataset.column = '长 (m)';
    const short = node('td', num(detection.short_m, 2));
    short.dataset.column = '短 (m)';
    row.append(id, area, long, short);
    body.append(row);
  }
  const table = node('table', '', 'v0-table');
  table.append(headRow(['检测编号', '面积 (m²)', '长 (m)', '短 (m)']), body);
  const caption = node('p', `参考帧 ${reference.frame_id ?? '—'}，时间 ${num(reference.time_s, 2)} s`, 'muted');
  return [node('h3', '参考帧检测尺寸'), caption, tableWrap(table)];
}

function resultView(data) {
  const view = node('div', '', 'v0-result');
  if (typeof data.notice === 'string') view.append(node('p', data.notice, 'notice'));
  if (data.scenario_id) view.append(node('p', `情景编号 ${data.scenario_id}`, 'muted'));
  if (data.status === 'hold') {
    view.append(node('h3', '暂不评级'), listOf(data.hold_reasons));
  } else if (data.status === 'ok') {
    view.append(node('h3', '逐病害结果'), defectTable(data.defects));
    const measures = measureTable(data.gsd_reference);
    if (measures) view.append(...measures);
  } else {
    view.append(node('p', '服务返回了无法识别的结果。', 'warning-text'));
  }
  if (Array.isArray(data.warnings) && data.warnings.length) {
    view.append(node('h3', '警告'), listOf(data.warnings));
  }
  if (Array.isArray(data.limitations) && data.limitations.length) {
    const details = node('details');
    details.append(node('summary', '限制说明'), listOf(data.limitations));
    view.append(details);
  }
  return view;
}

function setBusy(form, busy) {
  form.setAttribute('aria-busy', String(busy));
  form.querySelectorAll('input, select, button').forEach(control => { control.disabled = busy; });
}

export async function runPriorityV0(form) {
  const output = $('#priority-v0-output');
  const say = (text, error = false) => {
    const line = $('#priority-v0-message');
    line.textContent = text;
    line.className = error ? 'warning-text' : 'muted';
  };
  const parsed = exposureFrom(form);
  if (parsed.error) return say(parsed.error, true);
  const job = form.dataset.job;
  if (!jobId.test(job)) return say('视频任务编号无效，请重新选择任务。', true);
  setBusy(form, true);
  output.replaceChildren();
  say('正在读取视频结果…');
  try {
    const video = await post('/api/video/result', {id: job});
    if (!form.isConnected) return;
    if (!video.ok) return say(videoErrors.get(video.status) ?? '无法读取视频结果，请稍后重试。', true);
    const {geometry_v0: geometry, lane, gsd} = video.body ?? {};
    if (!geometry || !lane) return say('视频结果缺少断面或车道信息，无法评级。', true);
    const divider = form.elements.divider_type.value;
    const body = {
      geometry_v0: geometry,
      lane: divider ? {...lane, divider_type: divider} : lane,
      exposure: parsed.exposure,
    };
    if (gsd?.reference) body.gsd = {reference: gsd.reference};
    if (new TextEncoder().encode(JSON.stringify(body)).length > requestLimit) {
      return say('请求超过服务端 8 KB 上限，无法计算。', true);
    }
    say('正在计算…');
    const response = await post('/api/priority/v0', body);
    if (!form.isConnected) return;
    if (response.status === 422) {
      const detail = Array.isArray(response.body?.detail) ? response.body.detail : [];
      say('请求未通过校验，请修正后重试。', true);
      output.replaceChildren(node('p', '服务端返回以下问题：', 'muted'),
        listOf(detail.length ? detail : ['请求无效，或超过服务端请求上限。']));
      return;
    }
    if (!response.ok) return say('计算失败，请检查本地服务后重试。', true);
    output.replaceChildren(resultView(response.body ?? {}));
    say('计算完成。');
  } catch {
    if (form.isConnected) say('无法连接本地服务，请检查服务后重试。', true);
  } finally {
    if (form.isConnected) setBusy(form, false);
  }
}
