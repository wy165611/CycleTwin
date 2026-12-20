import {esc, icon, num, pct, link, title, source, empty, note} from './ui.js';

export const samples = g => g.sweep.length ? g.sweep : g.sections;
export const initialIndex = g => samples(g).reduce((best, row, i, all) =>
  Math.abs(row.s_m - g.road.length_m / 2) < Math.abs(all[best].s_m - g.road.length_m / 2) ? i : best, 0);

function cycleMark(x, y) {
  return `<g transform="translate(${x} ${y})" fill="none" stroke="#f5faff" stroke-width="3.6" stroke-linecap="round" stroke-linejoin="round" opacity=".92">
    <circle cx="-17" cy="8" r="11"/><circle cx="16" cy="8" r="11"/>
    <path d="M-17 8-8-10 0 8H-17M0 8 10-10H-8L-10-16H-16M16 8 8-18H16M-13-16H-6"/>
    <path d="M32 1h28m-8-8 9 8-9 8" stroke-width="4"/>
  </g>`;
}

// The lane is drawn in a 600 × 250 normalized plane. Only the labels, section
// intervals and positions carry measurements. Project both views from one map.
export function scene(g, row, plan) {
  const {length_m: length, width_m: width} = g.road;
  const [ax, ay, bx, by, x0, y0] = plan ? [1.04, 0, 0, .82, 68, 72] : [.84, -.26, .53, .46, 61, 200];
  const at = (x, y) => [x0 + x * ax + y * bx, y0 + x * ay + y * by];
  const point = (x, y, lift = 0) => {
    const [u, v] = at(x, y);
    return `${u.toFixed(2)},${(v - lift).toFixed(2)}`;
  };
  const sx = s => s / length * 600;
  const dy = d => d / width * 250;
  const s = sx(row.s_m);
  const [x, y] = at(s, 0);
  const [endX, endY] = at(s, 250);
  const height = plan ? 0 : 40;
  const labelX = Math.min(685, Math.max(75, x + (plan ? 0 : 14)));
  const labelY = Math.max(24, y - height - 25);
  const record = g.distresses.map(item => `<polygon points="${item.points.map(
    ([u, v]) => `${sx(u)},${dy(v)}`).join(' ')}" stroke="#ffcc92" stroke-width="2.5" fill="url(#damage)"/>`).join('');
  const ticks = Array.from({length: 31}, (_, i) => {
    const a = i * 20;
    const [lx, ly] = at(a, 250);
    const large = i % 5 === 0;
    return `<line x1="${lx}" x2="${lx}" y1="${ly + 14}" y2="${ly + (large ? 23 : 18)}"
      stroke="${large ? '#7589a3' : '#afbece'}"/>
      ${large ? `<text x="${lx}" y="${ly + 40}" text-anchor="middle" class="meter-label">${+num(length * i / 30, 2)} m</text>` : ''}`;
  }).join('');
  const plane = plan ? '' : `<polygon points="${point(s, 0)} ${point(s, 0, height)} ${point(s, 250, height)} ${point(s, 250)}"
    fill="#5598ff" fill-opacity=".4" stroke="#235cd9" stroke-width="1.5"/>`;
  const deck = plan ? '' : `<polygon points="${point(0, 0)} ${point(0, 250)} ${point(600, 250)} ${point(600, 250, -12)} ${point(0, 250, -12)} ${point(0, 0, -12)}" fill="#92a6bb"/>
    <polygon points="${point(0, 0)} ${point(0, 250)} ${point(0, 250, -12)} ${point(0, 0, -12)}" fill="#647990"/>
    <path d="M${point(0, 0, -6)} L${point(0, 250, -6)} ${point(600, 250, -6)}" stroke="#c2d1df" fill="none"/>`;
  return `<svg class="road-svg" viewBox="0 0 760 370" role="img" aria-label="道路示意，长 ${num(length)} 米，宽 ${num(width)} 米，当前断面 ${num(row.s_m)} 米，最大连续净宽 ${num(row.max_clear_m)} 米">
    <defs>
      <pattern id="damage" width="13" height="13" patternUnits="userSpaceOnUse" patternTransform="rotate(35)">
        <rect width="13" height="13" fill="#e57935"/><rect width="5" height="13" fill="#ffac60"/>
      </pattern>
      <pattern id="curb" width="33.33" height="13" patternUnits="userSpaceOnUse">
        <rect width="33.33" height="13" fill="#9cabbc"/><rect width="32" height="11" rx="1" fill="#dae3ed"/>
      </pattern>
      <clipPath id="lane"><rect width="600" height="250"/></clipPath>
    </defs>
    ${deck}
    <g class="road-plane" transform="matrix(${ax} ${ay} ${bx} ${by} ${x0} ${y0})">
      <rect width="600" height="250" fill="#415571"/>
      <rect y="15" width="600" height="220" fill="#506786"/>
      <path d="M0 15H600 M0 235H600" stroke="#e0ebf6" stroke-width="4"/>
      <path d="M0 5H600" stroke="#dce7f1" stroke-width="3" stroke-dasharray="30 16"/>
      <rect y="241" width="600" height="12" fill="url(#curb)"/>
      ${cycleMark(83, 125)}${cycleMark(484, 125)}
      <g clip-path="url(#lane)">${record}</g>
    </g>
    ${ticks}
    ${plane}
    <path d="M${point(s, 0)} L${point(s, 250)}" stroke="white" stroke-width="6" stroke-opacity=".95"/>
    <path d="M${point(s, 0)} L${point(s, 250)}" stroke="#2452cc" stroke-width="3"/>
    <g fill="#2452cc" stroke="white" stroke-width="2.5"><circle cx="${x}" cy="${y}" r="6"/><circle cx="${endX}" cy="${endY}" r="6"/></g>
    <path d="M${labelX} ${labelY + 11} L${x} ${y - height}" stroke="#2452cc" stroke-width="1.5" fill="none"/>
    <g transform="translate(${labelX} ${labelY})">
      <rect x="-53" y="-15" width="106" height="30" rx="6" fill="#2452cc"/>
      <text y="5" text-anchor="middle" fill="white" font-size="15" font-weight="600">s = ${num(row.s_m)} m</text>
    </g>
  </svg>`;
}

function coverage(row, width) {
  const intervals = [...row.free_m.map(range => ({range, occupied: false})),
    ...row.occupied_m.map(range => ({range, occupied: true}))].sort((a, b) => a.range[0] - b.range[0]);
  const parts = intervals.map(({range: [a, b], occupied}) => {
    const x = a / width * 300;
    const w = (b - a) / width * 300;
    return `<rect x="${x}" y="4" width="${w}" height="24" fill="${occupied ? 'url(#cut-hatch)' : '#187f76'}" stroke="#fff" stroke-width="1.5"/>
      ${w > 40 ? `<text x="${x + w / 2}" y="46" text-anchor="middle">${num(b - a)}</text>` : ''}`;
  }).join('');
  const description = intervals.map(({range: [a, b], occupied}) =>
    `${occupied ? '占用' : '自由'} ${num(a)} 至 ${num(b)} 米`).join('，');
  return `<svg class="coverage" viewBox="0 0 300 52" role="img" aria-label="${description}">
    <defs><pattern id="cut-hatch" width="9" height="9" patternUnits="userSpaceOnUse" patternTransform="rotate(35)">
      <rect width="9" height="9" fill="#da6929"/><rect width="3.5" height="9" fill="#f59d58"/></pattern></defs>
    ${parts}</svg>`;
}

export function readout(g, row) {
  return `<div class="value-title">最大连续净宽</div>
    <div class="main-value">${num(row.max_clear_m)} <span>m</span></div>
    <div class="bar-title"><span>横向分布（m）</span><span>路缘侧 ${icon('arrow', 14)}</span></div>
    ${coverage(row, g.road.width_m)}
    <div class="legend cut-legend"><span><i class="key free"></i>自由区间</span><span><i class="key occupied"></i>病害占用</span></div>
    <dl class="pair-list">
      <div><dt>病害占用宽度</dt><dd>${num(Math.max(0, g.road.width_m - row.total_free_m))} m</dd></div>
      <div><dt>自由总宽</dt><dd>${num(row.total_free_m)} m</dd></div>
      <div><dt>净宽损失率</dt><dd>${pct(row.loss_ratio, 2)}</dd></div>
    </dl>`;
}

export function roadPanel(g, index, plan, detail = false) {
  if (g.status !== 'ok') return `<section class="panel">${empty('暂无法展示路段', g.status)}</section>`;
  const rows = samples(g);
  const row = rows[index];
  const info = g.road;
  return `<section class="panel road-panel">
    <div class="road-side">
      <div class="road-heading"><div><h2>路段视图</h2>
        <div class="lane-meta"><span>长 ${num(info.length_m)} m</span><span>宽 ${num(info.width_m)} m</span>
          <span>${esc(info.grade)} 级尺度</span></div></div>
        <div class="segmented" role="group" aria-label="图形视角">
          <button data-view="iso" aria-pressed="${!plan}">${icon('cube',16)}轴测</button>
          <button data-view="plan" aria-pressed="${plan}">${icon('plan',16)}俯视</button>
        </div>
      </div>
      <div class="drawing">
        <div id="scene" title="点击路面，定位最近的计算断面">${scene(g, row, plan)}</div>
        <div class="map-meta"><span class="map-source">${source(info.source)} · 示意图</span>
          <a href="#/distress" class="map-count"><i class="key occupied"></i>${g.frame != null ? '投影 ' + g.distresses.length + ' 个' : '病害 ' + g.distresses.length + ' 处'} ${icon('right',14)}</a></div>
      </div>
      <div class="sweep">
        <label for="station">${icon('locate',17)}选择断面</label>
        <button class="icon-button" id="prev" aria-label="上一断面" ${index === 0 ? 'disabled' : ''}>${icon('left',16)}</button>
        <input type="range" id="station" min="0" max="${rows.length - 1}" step="1" value="${index}" aria-valuetext="${num(row.s_m)} 米" ${rows.length === 1 ? 'disabled' : ''}>
        <button class="icon-button" id="next" aria-label="下一断面" ${index === rows.length - 1 ? 'disabled' : ''}>${icon('right',16)}</button>
        <output for="station" id="position">${num(row.s_m)} m</output>
      </div>
    </div>
    <aside class="section-stats" aria-label="选中断面">
      ${title('断面净宽', detail ? '' : link('sections', '查看详情'))}
      <div id="readout">${readout(g, row)}</div>
    </aside>
  </section>`;
}

export function sectionTable(g, active) {
  const rows = samples(g);
  return `<section class="panel content-panel">
    ${title(g.frame != null ? '单帧情景断面' : '原始断面清单', `<span class="muted">${g.sections.length} 个断面</span>`)}
    <div class="table-wrap"><table><thead><tr><th>纵向位置 s</th><th>自由总宽</th><th>最大连续净宽</th><th>净宽损失率</th><th>定位</th></tr></thead>
    <tbody>${g.sections.map((row, i) => {
      const index = g.sweep.length ? rows.findIndex(x => x.s_m === row.s_m) : i;
      return `<tr data-row="${index}" class="${active === index ? 'selected' : ''}"><th scope="row">${num(row.s_m)} m</th>
        <td>${num(row.total_free_m)} m</td><td>${num(row.max_clear_m)} m</td><td>${pct(row.loss_ratio, 2)}</td>
        <td><button class="text-button" data-station="${index}" aria-label="定位至 ${num(row.s_m)} 米断面">${icon('locate',16)}查看</button></td></tr>`;
    }).join('')}</tbody></table></div>
    ${note((g.frame != null ? '在所选帧内独立计算各位置。' : g.sweep.length ? '滑杆按 0.1 m 重新计算，表格保留示例文件指定的断面。' : '滑杆和表格都按文件中的顺序展示，包括重复断面。') +
      '净宽损失率 = 1 − 最大连续净宽 ÷ 路宽。仅描述各断面的几何关系，不能判断纵向可达性。')}
    <details><summary>来源与尺度</summary><dl class="pair-list">
      <div><dt>道路编号</dt><dd>${esc(g.road.id)}</dd></div>
      <div><dt>情景</dt><dd>${esc(g.scenario_id || '未指定')}</dd></div>
      <div><dt>尺度与误差界</dt><dd>${esc(g.road.grade)} 级 · ${num(g.road.error_bound_m, 3)} m</dd></div>
      <div><dt>${g.frame != null ? '情景' : '文件'} SHA-256</dt><dd><code>${esc(g.sha256)}</code></dd></div>
    </dl></details></section>`;
}

export function records(g) {
  if (g.status !== 'ok') return `<section class="panel">${empty('暂无病害档案', g.status)}</section>`;
  const rows = samples(g);
  return `<section class="panel content-panel">
    ${title('病害记录', `<span id="matches" class="muted">${g.distresses.length} 条记录</span>`)}
    <label class="search">${icon('search',17)}<input id="query" type="search" autocomplete="off" placeholder="按编号或类型查找" aria-label="按编号或类型查找"></label>
    <div id="records">${g.distresses.map(d => {
      const ss = d.points.map(p => p[0]), ds = d.points.map(p => p[1]);
      const low = Math.min(...ss), high = Math.max(...ss);
      const mid = (low + high) / 2;
      const closest = rows.reduce((a, r, i) => Math.abs(mid - r.s_m) < Math.abs(mid - rows[a].s_m) ? i : a, 0);
      return `<article class="record" data-filter="${esc(d.id + ' ' + (d.kind || ''))}">
        <header><div><h3>${esc(d.id)}</h3><p class="muted">${esc(d.kind || '未标注类型')} · ${source(d.source)} · ${esc(d.grade)} 级尺度</p></div>
          <button data-locate="${closest}" class="text-button">${icon('locate',16)}最近断面 ${num(rows[closest].s_m)} m</button></header>
        <dl class="facts">
          <div><dt>几何表达</dt><dd>${d.shape === 'contour' ? '轮廓' : '框代理'}</dd></div>
          <div><dt>沿路范围 s</dt><dd>${num(low)} – ${num(high)} m</dd></div>
          <div><dt>横向范围 d</dt><dd>${num(Math.min(...ds))} – ${num(Math.max(...ds))} m</dd></div>
          <div><dt>深度</dt><dd>${d.depth_m == null ? '未测量' : num(d.depth_m, 3) + ' m'}</dd></div>
        </dl>
        <details><summary>查看局部坐标 · ${d.points.length} 个顶点</summary><p class="coordinates">${d.points.map(p => `(${num(p[0],3)}, ${num(p[1],3)})`).join('　')}</p></details>
      </article>`;
    }).join('')}</div>
    <p id="no-matches" class="muted" ${g.distresses.length ? 'hidden' : ''}>${g.distresses.length ? '没有匹配记录，请更换关键词。' : '输入明确声明该路段无病害记录。'}</p>
    ${note('坐标单位为米。s 沿道路前进方向增加，d 从车道内侧向路缘增加。未编码的类型和深度保持未知。')}
  </section>`;
}
