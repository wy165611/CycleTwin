import {esc, num, pct, icon, link, title, source, empty, note} from './ui.js';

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
