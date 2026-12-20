import {esc, num, pct, source, empty} from './ui.js';
import {scene, samples} from './road.js';
import {modes, reviews, stamp} from './video.js';
import {candidateName, rankingPanel} from './analysis.js';

export function snapshot(state) {
  const g = state.data?.geometry ?? {status: 'empty'};
  const v = state.data?.video;
  return {
    schema_version: v ? '0.2' : '0.1', mode: v ? v.mode : state.status.demo ? 'synthetic' : 'local',
    ...(v ? {video: v, scope:'sampled_video_candidates',
      notes: '相邻帧合并，非独立病害处数。断面仅为标定帧估算情景，骑行观测另行关联。'} : {}),
    dataset: state.data?.dataset ?? null,
    geometry: g.status === 'ok' ? {
      status: 'ok', road: g.road, scenario_id: g.scenario_id, sha256: g.sha256,
      ...(v ? {frame:g.frame, time_s:g.time_s, proxies:g.proxies, distresses:g.distresses} : {}),
      count: g.distresses.length, sections: g.sections, selected: samples(g)[state.index],
    } : g,
    cycling: state.data?.cycling ?? {status: 'empty'},
    repair_experiment: v ? null : state.priority, inspection_summary: v ? null : state.workflow,
  };
}

function geometrySummary(g, report) {
  const row = report.geometry.selected;
  if (!row) return empty('无断面结果', report.geometry.status);
  // The workspace can still be in the DOM while the print copy is visible.
  const image = scene(g, row, true).replaceAll(/(id="|url\(#)(damage|curb|lane)/g, '$1print-$2');
  return `<h2>断面几何</h2>
    <p>道路 ${esc(g.road.id)} · ${source(g.road.source)} · 情景 ${esc(g.scenario_id || '未指定')} · ${g.road.grade} 级尺度 · 误差界 ${num(g.road.error_bound_m, 3)} m</p>
    <div class="print-geometry">
      <div>${image}</div>
      <div><h3>断面 s = ${num(row.s_m)} m</h3>
        <p>长 ${num(g.road.length_m)} m，宽 ${num(g.road.width_m)} m，${report.video ? '投影记录 ' + g.distresses.length + ' 个' : '病害 ' + g.distresses.length + ' 处'}</p>
        <p>最大连续净宽 <strong>${num(row.max_clear_m)} m</strong></p>
        <p>自由总宽 ${num(row.total_free_m)} m，损失率 ${pct(row.loss_ratio,2)}</p>
      </div>
    </div>
    <table><thead><tr><th>纵向位置 s</th><th>自由总宽</th><th>最大连续净宽</th><th>净宽损失率</th></tr></thead>
      <tbody>${g.sections.map(r => `<tr><td>${num(r.s_m)} m</td><td>${num(r.total_free_m)} m</td><td>${num(r.max_clear_m)} m</td><td>${pct(r.loss_ratio,2)}</td></tr>`).join('')}</tbody>
    </table>
    <p>列表保留输入断面顺序。净宽损失率按 1 − 最大连续净宽 / 路宽计算，不推断纵向可达性。</p>
    <p class="digest">${report.video ? '单帧情景' : '道路文件'} SHA-256　${esc(g.sha256)}</p>`;
}

function cyclingSummary(c, demo) {
  if (!c.metrics) return empty('无骑行统计', c.status);
  const items = [['crossing', '越线'], ['offset', '横向避让'], ['slowdown', '相对减速']];
  const t = c.thresholds;
  return `<h2>骑行统计</h2>
    <p>${demo ? '独立合成样本，与病害位置无关' : source(c.source)} · 观测 ${c.total} 人，纳入 ${c.cohort.included} 人，排除非自由流 ${c.cohort.excluded_nonfree} 人，自由流未知 ${c.cohort.unknown_free_flow} 人。</p>
    <table><thead><tr><th>行为</th><th>发生</th><th>有效分母</th><th>未知</th><th>发生率</th><th>缺失率</th><th>敏感性范围</th></tr></thead>
      <tbody>${items.map(([key, label]) => {
        const m = c.metrics[key];
        return `<tr><th>${label}</th><td>${m.yes}</td><td>${m.denominator}</td><td>${m.unknown}</td>
          <td>${pct(m.rate,2)}</td><td>${pct(m.missing_rate)}${m.missing_warning ? ' *' : ''}</td>
          <td>${pct(m.lower)} – ${pct(m.upper)}</td></tr>`;
      }).join('')}</tbody>
    </table>
    <p>横移阈值 ${num(t.offset_m)} m，减速阈值 ${pct(t.slowdown)}，群体越线率判据 ${pct(t.crossing_rate)}。* 表示缺失率超过 ${pct(t.missing_warn)}。</p>
    <p>主率按可判定人数计算。上下界是未知项均未发生或均发生时的结果。因病害停车 ${c.speed_counts.stops} 人，推行 ${c.speed_counts.pushes} 人，合计按完全减速编码 ${c.speed_counts.coded_full_reduction} 人。</p>
    <p class="digest">观测文件 SHA-256　${esc(c.sha256)}</p>`;
}

function prioritySummary(report) {
  if (!report) return '';
  const keys = ['crossing', 'offset', 'slowdown'];
  const weights = report.weights.normalized;
  return `<div class="print-extra">${rankingPanel(report, true)}
    <h2>评分依据</h2>
    <p>候选样本独立于前页骑行统计。越线、横向避让和相对减速的权重依次为 ${keys.map(k => pct(weights[k], 2)).join('、')}。</p>
    <table><thead><tr><th>候选情景</th><th>连续净宽</th><th>越线</th><th>横向避让</th><th>相对减速</th><th>评分范围</th></tr></thead>
      <tbody>${report.candidates.map(c => `<tr>
        <th>${candidateName(c.candidate_id)}</th><td>${num(c.width_loss.max_clear_m)} m</td>
        ${keys.map(k => {
          const m = c.behavior.metrics[k];
          return `<td>${m.numerator} / ${m.denominator}<br>贡献 ${num(m.score_contribution,3)}</td>`;
        }).join('')}
        <td>${num(c.behavior.score_sensitivity.lower,3)} – ${num(c.behavior.score_sensitivity.upper,3)}</td>
      </tr>`).join('')}</tbody>
    </table>
    <p>每项列出发生人数 / 可判定人数，以及发生率与归一化权重的乘积。评分范围按未知项的两种极端情况计算。</p>
    </div>`;
}

function inspectionSummary(workflow) {
  if (!workflow) return '';
  const states = {passed: '通过', failed: '失败', skipped: '跳过'};
  return `<h2>独立巡检摘要 · ${workflow.mode === 'synthetic' ? '合成' : '操作员资料'}</h2>
    <table><thead><tr><th>步骤</th><th>结果</th><th>说明</th></tr></thead><tbody>
    ${workflow.rows.map(r => `<tr><td>${esc(r.name)}</td><td>${states[r.status]}</td><td>${esc(r.detail)}</td></tr>`).join('')}
    </tbody></table>`;
}

function videoSummary(v) {
  const real = v.mode !== 'example' && v.mode !== 'preview';
  const count = v.candidates.filter(t => t.review !== 'dismissed').length;
  const calibration = v.calibration;
  return `<h2>视频巡检 · ${modes[v.mode]}</h2>
    <p>${v.width} × ${v.height} px · ${num(v.duration_s)} s · 每秒 ${v.sample_rate} 帧，共抽样 ${v.sampled} 帧。</p>
    <p class="digest">视频 SHA-256　${esc(v.sha256)}</p>
    ${v.model ? `<p class="digest">模型 SHA-256　${esc(v.model.sha256)} · 阈值 ${pct(v.model.confidence)}</p>` : ''}
    <p>${v.mode === 'preview' ? '未运行模型。' : `检测 ${v.detections} 次，按相邻帧合并后保留 ${count} 条候选，不代表独立病害处数。`}</p>
    ${v.candidates.length ? `<table><thead><tr><th>编号</th><th>类别</th><th>证据帧</th><th>置信度</th><th>复核</th></tr></thead><tbody>
      ${v.candidates.slice(0,100).map(t => `<tr><th>${t.id}</th><td>${esc(t.label)}</td><td>${stamp(v.frames[t.best].time_s)}</td>
        <td>${real ? pct(t.confidence) : '模拟标记'}</td><td>${reviews[t.review]}</td></tr>`).join('')}</tbody></table>` : ''}
    ${v.candidates.length > 100 ? '<p>打印前 100 条，完整候选见 JSON。</p>' : ''}
    ${calibration ? `<p>仅标定 ${stamp(v.frames[calibration.frame].time_s)}，编号 ${esc(calibration.reference)}。矩形包络与轮廓只用于单帧情景估算。</p>` : ''}
    ${v.linked ? `<p>独立骑行观测　${esc(v.linked)}</p>` : ''}`;
}

export function printable(state) {
  if (!state.status || state.pending) return '<h1>CycleTwin</h1><p>数据尚未就绪，请加载后再打印。</p>';
  const report = snapshot(state);
  const demo = report.video ? report.mode === 'example' : state.status.demo;
  return `<div class="print-header">
      <h1>CycleTwin 研究报告 · ${demo ? '合成演示' : '本地资料'}</h1>
      <span>${esc(new Date().toLocaleDateString('zh-CN'))}</span>
    </div>
    <p>数据集　${esc(report.dataset || '未选择')}${demo ? '　仅用于软件演示，不作为现场研究证据。' : ''}</p>
    ${report.video ? videoSummary(report.video) : ''}
    ${geometrySummary(state.data?.geometry, report)}
    ${cyclingSummary(report.cycling, demo)}
    ${prioritySummary(report.repair_experiment)}
    ${inspectionSummary(report.inspection_summary)}`;
}
