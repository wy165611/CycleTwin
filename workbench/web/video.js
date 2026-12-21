import {outlineMarkup, outlinePanel} from './outline.js';
import {esc, icon, num, pct, title, link, note, empty, readPref} from './ui.js';
import {roadPanel, sectionTable} from './road.js';
import {cyclingPanel} from './analysis.js';

export const terminal = job => ['complete', 'failed', 'cancelled'].includes(job.stage);
export const modes = {example: '合成联调', yolo: '本机 YOLO', remote: '远程 YOLO', preview: '仅抽帧'};
export const reviews = {pending: '待复核', confirmed: '已确认', dismissed: '已排除'};
export const jobName = job => {
  const name = readPref('filename-' + job.id);
  return `${name || modes[job.mode]} · ${job.id.slice(-6).toUpperCase()}`;
};
const stages = {
  queued: '排队中', load_model: '加载模型', probe: '解析视频', detect: '抽帧与识别',
  sample: '抽取巡检帧', aggregate: '合并候选', complete: '已完成', cancelled: '已取消', failed: '失败',
};
const errors = new Map(Object.entries({
  invalid_video: '无法解码视频。请选择完整的 MP4 文件，建议使用 H.264 或 H.265 编码。',
  incomplete_video: '视频不完整，未发布部分结果。请检查原文件。',
  resolution: '画面尺寸超限，请缩小到 4096 × 2304 像素以内。',
  too_long: '视频超过处理上限。请分成 30 分钟以内的片段。',
  too_many_results: '候选或预览帧过多。请缩短视频，或调整模型置信度阈值。',
  invalid_config: '模型配置有误。请检查权重路径、推理设备或远程地址，只启用一种方式。',
  missing_decoder: '缺少视频解码依赖。请安装 workbench/requirements-video.txt 并重启。',
  missing_yolo: '未安装 YOLO。请安装 workbench/requirements-yolo.txt 并重启。',
  wrong_task: '只支持 YOLO 检测和分割权重。请更换模型后重启。',
  model_failed: '权重加载失败。请核对模型版本、文件和推理环境。',
  inference_failed: '模型执行失败。请检查设备、可用显存与权重类型。',
  invalid_output: '识别结果不符合接口要求，请检查类别、框和轮廓坐标。',
  model_changed: '推理服务在任务中更换了模型或参数。请核对配置后重新上传。',
  remote_failed: '远程识别失败。请检查推理服务、连接和凭据后重试。',
  model_mismatch: '推理方式已变更，请刷新页面并确认发送目标。',
  busy: '已有视频正在处理，请在该任务完成后再试。',
  job_limit: '临时任务已满，请导出所需报告后移除旧任务。',
  file_size: '请选择大于 0 且不超过 4 GiB 的 MP4 文件。',
  invalid_srt: 'SRT 字幕无法读取。请使用不超过 1 MiB 的 UTF-8 文本文件。',
  unknown_job: '任务已移除或服务已重启，请刷新后重新选择。',
  invalid_projection: '标定无效。请按顺序选择四个不同的角点，形成凸四边形，并检查尺度和误差界。',
  invalid_lane_setting: '分界类型无效，请从下拉列表中重新选择。',
  cancelled: '已取消本次任务。',
}));
export const errorText = code => errors.get(code) || '任务未完成。请检查视频与工作台服务，重新尝试。';
const jobState = job => `<span class="state ${job.stage === 'complete' ? 'passed' : job.stage === 'failed' ? 'failed' : 'pending'}">${stages[job.stage]}</span>`;
export const stamp = t => {
  const ticks = Math.round(t * 100);
  return `${String(Math.floor(ticks / 6000)).padStart(2,'0')}:${num(ticks % 6000 / 100).padStart(5,'0')}`;
};
const selected = (current, expected) => current === expected ? ' selected' : '';
const short = code => esc(code.slice(0, 12));
const active = video => video.candidates.filter(t => t.review !== 'dismissed');

// Text reaches the DOM only through textContent. The nodes are serialized into the innerHTML
// render path, which parses the escaped markup back to the same text.
const dom = (tag, attrs = {}, content = null) => {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(attrs)) if (value != null) node.setAttribute(name, value);
  if (Array.isArray(content)) node.append(...content.filter(Boolean));
  else if (content instanceof Node) node.append(content);
  else if (content != null) node.textContent = String(content);
  return node;
};
const html = node => node.outerHTML;
const pair = (label, value) => dom('div', {}, [dom('dt', {}, label), dom('dd', {}, value)]);
const metres = (value, digits = 2, sign = '') => Number.isFinite(value) ? `${sign}${num(value, digits)} m` : '—';
const srtStatuses = {
  not_supplied: '未提供', parsed: '已解析', empty: '无有效字幕块',
  unsupported_structure: '块结构不受支持', unsupported_timing: '时间行不受支持',
  invalid_range_or_order: '时间范围或顺序有误',
};
const laneStatuses = {ok: '已识别', hold: '待复核', unavailable: '不可用'};
const frameWarnings = {
  dzoom_missing_default_1: 'DZoom 缺失，按 1 计算。',
  rel_alt_unit_assumed_m: '相对高度未标单位，按米计。',
};
const scaleWarnings = {
  relative_altitude_not_verified_as_ground_height: '相对高度未核实为路面离地高。',
  nadir_gsd_only_no_depth: '仅为垂直方向 GSD，不含深度。',
  hfov_nominal_not_calibrated: 'HFOV 为标称值，未经标定。',
};
const reasonTexts = {
  gsd_not_run: '未提供 SRT 字幕，GSD 未运行，不输出米制量测。',
  gsd_uncalibrated: '没有帧同时具备有效相对高度与 DZoom，无法换算为米。',
  srt_not_supplied: '未提供 SRT 字幕。',
  srt_empty: 'SRT 中没有字幕块。',
  srt_unsupported_structure: 'SRT 块结构不受支持。',
  srt_unsupported_timing: 'SRT 时间行格式不受支持。',
  srt_invalid_range_or_order: 'SRT 时间范围或顺序有误。',
  no_cue_within_tolerance: '最近字幕超出匹配容差。',
  altitude_unusable: '相对高度不可用。',
  dzoom_unsupported: 'DZoom 不受支持。',
  lane_not_detected: '画面中没有车道类检测，可手工标注左右边线。',
  lane_contour_missing: '车道检测缺少轮廓，无法量测宽度。',
  lane_geometry_invalid: '车道轮廓无效，无法量测宽度。',
  lane_too_small: '车道区域过小，截面数量不足。',
  lane_not_elongated: '车道区域不呈带状，无法确定行进方向。',
  lane_fragmented: '车道检测分裂为多块，宽度可能偏差。',
  lane_occluded: '车道存在遮挡、断开或空洞，宽度可能偏差。',
  width_spread_high: '车道宽度沿长度变化较大。',
  lines_not_overlapping: '两条手工边线在纵向上没有重叠。',
  lines_cross: '两条手工边线相交，宽度无效。',
  manual_frame_uncalibrated: '所选手动车道帧没有可用换算。',
  no_projected_candidates: '参考帧内没有可投影到车道上的保留候选。',
  geometry_invalid: '几何情景未通过校验。',
  lane_failed: '车道计算失败。',
};
const reasonText = code => reasonTexts[code] ?? `原因代码 ${code}`;
const reasonList = codes => codes?.length
  ? [dom('ul', {class: 'scale-warnings'}, codes.map(code => dom('li', {}, reasonText(code))))] : [];
const warningList = (codes, texts) => codes?.length
  ? [dom('ul', {class: 'scale-warnings'}, codes.map(code => dom('li', {}, texts[code] ?? code)))] : [];

// Divider types are the V0 CrossingBoundary.boundary_type values in priority_grading_v0.py.
export const dividerLabels = {
  paint_line: '油漆标线', curb_edge: '路缘石边线', soft_bollard_line: '柔性隔离桩线',
  unmarked_lane_edge: '无标线车道边缘', none_hard_barrier: '无（硬隔离，不可跨越）',
  none_no_adjacent_motor_lane: '无（无相邻机动车道）',
};
const travelTexts = {travel_up: '图像上方', travel_down: '图像下方', travel_left: '图像左侧', travel_right: '图像右侧'};
const trafficTexts = {right_hand: '右侧通行', left_hand: '左侧通行'};
const motorTexts = {
  lane_divider: '机动车侧由分界线判定', image_left: '机动车侧在图像左侧', image_right: '机动车侧在图像右侧',
  image_up: '机动车侧在图像上方', image_down: '机动车侧在图像下方',
};
export const assumptionText = a => a
  ? `方向假设：行进方向为${travelTexts[a.travel_direction] ?? '未知方向'}，${trafficTexts[a.traffic] ?? '通行方式未知'}；${motorTexts[a.motor_side] ?? '机动车侧未知'}。`
  : '方向假设：未运行车道计算。';
export const laneGroups = [['a', '左侧边线'], ['b', '右侧边线'], ['d', '分界线（可选）']];
const laneOffset = {a: 0, b: 2, d: 4};  // endpoint numbers 1 to 6, in form order
export const emptyLaneDraft = (target = 'a') => ({
  target, type: '', lines: {a: [null, null], b: [null, null], d: [null, null]},
});
// Form values are strings. An empty or non-numeric pair is an empty endpoint.
export const lanePointFrom = (x, y) => {
  if (x == null || x === '' || y == null || y === '') return null;
  const point = [Number(x), Number(y)];
  return point.every(Number.isFinite) ? point : null;
};
// Fills the first empty endpoint of the target line. Returns false when that line already has two.
export const addLanePoint = (draft, point) => {
  const slots = draft.lines[draft.target];
  const next = slots.indexOf(null);
  if (next < 0) return false;
  slots[next] = point;
  return true;
};
const sameEnds = line => line[0][0] === line[1][0] && line[0][1] === line[1][1];
// Body of POST /api/video/lane without id. Returns {error} or {fields}.
export function laneFields(frame, draft, {width, height}) {
  const {a, b, d} = draft.lines;
  const divided = d.some(Boolean);
  const lines = divided ? [a, b, d] : [a, b];
  const complete = line => line.every(Boolean);
  const inside = ([x, y]) => x >= 0 && y >= 0 && x <= width && y <= height;
  let error = '';
  if (!Number.isInteger(frame) || frame < 0) error = '请先选择一个抽样帧。';
  else if (!complete(a) || !complete(b)) error = '左右边线各需要两个端点。';
  else if (divided && !complete(d)) error = '分界线需要两个端点，或全部留空。';
  else if (!lines.every(line => line.every(inside))) error = '端点需位于画面之内。';
  else if (lines.some(sameEnds)) error = '同一条线的两个端点不能重合。';
  else if (draft.type && !Object.hasOwn(dividerLabels, draft.type)) error = '分界类型无效，请重新选择。';
  if (error) return {error};
  const fields = {
    frame, line_a_px: a.map(p => [...p]), line_b_px: b.map(p => [...p]), divider_type: draft.type || null,
  };
  if (divided) fields.divider_px = d.map(p => [...p]);
  return {fields};
}
const laneErrors = {invalid_request: '车道端点无效。请确认每条线的两个端点不同且位于画面内，两条边线大致同向。'};
export const laneErrorText = code => Object.hasOwn(laneErrors, code) ? laneErrors[code] : errorText(code);

function measureFacts(gsd, id) {
  const m = gsd?.reference?.detections?.find(d => d.id === id);
  if (!m) return [pair('单帧量测', gsd?.reference ? '参考帧无此候选' : '未换算为米')];
  return [
    pair('单帧面积', `${num(m.area_m2, 3)} m²`),
    pair('长 × 短', `${num(m.long_m)} × ${num(m.short_m)} m`),
    pair('长边误差界', metres(m.long_error_bound_m, 3, '±')),
    pair('量测', m.bbox_proxy ? 'bbox_proxy · 框代理' : '轮廓外接矩形'),
  ];
}

function frameScale(row) {
  return dom('div', {class: 'frame-scale'}, [
    dom('dl', {class: 'pair-list'}, [
      pair('相对高度 H', metres(row.altitude_m)),
      pair('GSD', Number.isFinite(row.gsd_m) ? `${num(row.gsd_m, 4)} m/px` : '—'),
      pair('换算', row.status === 'ok' ? '已换算' : reasonText(row.reason)),
    ]),
    ...warningList(row.warnings, frameWarnings),
  ]);
}

function srtRow(valid, srt) {
  return html(dom('div', {class: 'srt-row'}, [
    dom('input', {type: 'file', id: 'srt-file', accept: '.srt,text/plain', hidden: ''}),
    dom('button', {id: 'pick-srt', type: 'button', class: 'secondary', disabled: valid ? null : ''},
      srt ? srt.name : '选择 SRT 字幕（可选）'),
    srt ? dom('button', {id: 'clear-srt', type: 'button', class: 'text-button'}, '移除字幕') : null,
    dom('span', {class: 'muted'}, '用于单帧 GSD 换算；未提供时只输出像素量测。'),
  ]));
}

function scalePanel(v, {gsd, lane = {}, scenario = null, assumptions = null, manual = false}) {
  if (!gsd) return null;
  const ref = gsd.reference;
  const frame = ref ? gsd.frames[ref.frame] ?? {} : {};
  const labels = new Map(v.candidates.map(t => [t.id, t.label]));
  const counted = gsd.frames.filter(row => row.status === 'ok').length;
  const ok = scenario !== null && scenario.status !== 'hold';
  const rows = (ref?.detections ?? []).map(d => dom('tr', {}, [
    dom('th', {scope: 'row'}, d.id),
    dom('td', {}, labels.get(d.id) ?? '未知类别'),
    dom('td', {}, num(d.area_m2, 3)),
    dom('td', {}, `${num(d.long_m)} × ${num(d.short_m)}`),
    dom('td', {}, metres(d.long_error_bound_m, 3, '±')),
    dom('td', {}, d.bbox_proxy ? [dom('span', {class: 'proxy-mark'}, 'bbox_proxy'), ' 框代理'] : '轮廓'),
  ]));
  return dom('section', {class: 'panel content-panel scale-panel'}, [
    dom('div', {class: 'panel-heading'}, [dom('h2', {}, '尺度与车道依据')]),
    dom('p', {class: 'hint'}, 'GSD 由 SRT 相对高度与 DJI Flip 标称 HFOV 估算。相对高度不是路面离地高，结果不含深度，也未验证实际精度。'),
    dom('dl', {class: 'pair-list scale-pairs'}, [
      pair('机型与视场', `DJI Flip · HFOV ${num(gsd.hfov_deg, 2)}°（标称）`),
      pair('画面与裁切', `${v.width} × ${v.height} px · 16:9 裁切未核对`),
      pair('相对高度误差', `${metres(gsd.altitude_error_m, 2, '±')} · ${gsd.altitude_error_status === 'supplied' ? '已提供实测值' : (gsd.altitude_error_status ?? '未运行')}`),
      pair('SRT 字幕', srtStatuses[gsd.srt_status] ?? '未运行'),
      pair('已换算帧', `${counted} / ${gsd.frames.length} 帧`),
    ]),
    ...warningList(gsd.warnings, scaleWarnings),
    dom('h3', {}, '车道'),
    dom('dl', {class: 'pair-list scale-pairs'}, [
      pair('状态', laneStatuses[lane.status] ?? `未通过（${lane.status ?? '未知'}）`),
      pair('分界类型', dividerLabels[lane.divider_type] ?? '未声明'),
      pair('分隔线 d', metres(lane.divider_d_m)),
      pair('宽度 / 长度', `${metres(lane.width_m)} / ${metres(lane.length_m)}`),
      pair('误差界', metres(lane.error_m, 2, '±')),
    ]),
    ...reasonList(lane.reasons),
    dom('p', {class: 'muted'}, assumptionText(assumptions)),
    manual && v.mode !== 'preview'
      ? dom('div', {class: 'toolbar'}, [
        dom('button', {id: 'start-lane', type: 'button', class: 'secondary'}, lane.source === 'manual' ? '重画车道' : '手工标注车道'),
        lane.source === 'manual' ? dom('button', {id: 'clear-lane', type: 'button', class: 'text-button'}, '清除手工车道') : null,
      ])
      : null,
    dom('h3', {}, '几何情景'),
    dom('dl', {class: 'pair-list scale-pairs'}, [
      pair('状态', ok ? '已生成' : '待定'),
      ...(ok ? [pair('病害与路段', `${scenario.distresses?.length ?? 0} 个 · ${metres(scenario.road?.length)} × ${metres(scenario.road?.width)}`)] : []),
    ]),
    ...(ok ? [] : reasonList(scenario?.reasons)),
    dom('h3', {}, '参考帧量测'),
    ref ? dom('p', {class: 'muted'}, `${stamp(ref.time_s)} · H ${metres(frame.altitude_m)} · GSD ${Number.isFinite(frame.gsd_m) ? `${num(frame.gsd_m, 4)} m/px` : '—'}`) : null,
    rows.length
      ? dom('div', {class: 'table-wrap'}, dom('table', {class: 'measure-table'}, [
        dom('thead', {}, dom('tr', {}, ['编号', '类别', '面积 (m²)', '长 × 短 (m)', '长边误差界', '量测'].map(h => dom('th', {scope: 'col'}, h)))),
        dom('tbody', {}, rows),
      ]))
      : dom('p', {class: 'muted'}, ref ? '参考帧没有保留候选。' : '没有可用的参考帧，不输出米制量测。'),
  ]);
}

export function progressPanel(job, upload) {
  const sending = Boolean(upload);
  const generating = sending && !upload.xhr;
  const value = generating ? null : sending ? upload.percent : job.duration_s ? Math.min(99, Math.floor(100 * (job.elapsed_s || 0) / job.duration_s)) : null;
  return `<section id="video-progress" class="panel content-panel">
    ${title(generating ? '生成合成视频' : sending ? '正在上传视频' : stages[job.stage],
      generating ? '' : `<button id="cancel-video" class="text-button">取消任务</button>`)}
    <progress max="100" ${value == null ? '' : `value="${value}"`} aria-label="视频处理进度"></progress>
    <p class="muted" role="status">${generating ? '正在创建测试画面…' : sending ? `已上传 ${num(upload.percent,0)}%` :
      `${esc(jobName(job))}　已抽取 ${job.sampled} 帧${job.mode !== 'preview' ? ' · 检测 ' + job.detections + ' 次' : ''}`}</p>
  </section>`;
}

function configPanel(cfg, rate) {
  const name = modes[cfg.mode] || '暂不可用';
  const info = {
    preview: cfg.example ? '演示模式不加载权重。上传仅抽帧，试跑合成视频可体验识别联动。' : '尚未接入病害模型。仍可上传视频，在抽样帧上单独勾画车道。',
    yolo: `置信度阈值 ${pct(cfg.confidence)}。首次识别时加载权重。`,
    remote: '由已配置的独立服务处理抽样帧。',
  };
  return `<aside class="video-settings">
    <div class="setting-head"><h3>病害模型</h3><span class="tag ${cfg.mode === 'preview' ? '' : 'neutral'}">${name}</span></div>
    <p class="muted">${info[cfg.mode] || errorText(cfg.mode)}</p>
    ${cfg.mode === 'remote' ? `<label class="remote-consent"><input id="consent" type="checkbox">允许将抽样帧发送至 ${esc(cfg.target)}</label>` : ''}
    <label class="setting-head" for="sample-rate">抽帧频率
      <select id="sample-rate" class="video-select"><option value="1"${selected(rate,1)}>每秒 1 帧</option>
      <option value="2"${selected(rate,2)}>每秒 2 帧</option></select>
    </label>
    <p class="muted">车道自动勾画：${cfg.lane_model === 'configured' ? '已配置，选帧后按需运行' : '未配置，仍可手动画线'}。</p>
    <details><summary>如何接入 best.pt</summary>
      <p>在工作台所在机器设置 CT_VIDEO_WEIGHTS 为可信权重的绝对路径，安装 YOLO 依赖后以本地资料模式启动。</p>
      <p>分开部署时，在推理机器加载权重，工作台只配置 CT_VIDEO_ENDPOINT 和 CT_VIDEO_TOKEN。接入步骤见项目的“视频巡检”说明。</p>
    <p>车道分割权重单独设置 CT_LANE_WEIGHTS，不要填入病害模型栏。</p>
    </details>
  </aside>`;
}

export function uploadPanel(cfg, draft) {
  const file = draft.file;
  const valid = ['preview','yolo','remote'].includes(cfg.mode);
  return `<section class="panel video-upload" id="video-upload">
    <div class="content-panel">
      ${title('新建视频巡检', cfg.example ? `<button id="try-example" class="text-button">${icon('run',16)}试跑合成视频</button>` : '')}
      <button id="pick-video" type="button" class="drop-target" ${valid ? '' : 'disabled'}>
        ${icon(file ? 'inspection' : 'export',28)}
        <strong>${file ? esc(file.name) : '选择或拖入巡检视频'}</strong>
        <span>${file ? `${num(file.size / 1048576, 1)} MiB · 点击更换` : 'MP4 · 不超过 4 GiB 和 30 分钟'}</span>
      </button>
      <input type="file" id="video-file" accept=".mp4,video/mp4" hidden>
      ${srtRow(valid, draft.srt)}
      <div class="form-actions">
        <span class="muted">原视频处理后删除，预览帧保留至服务关闭。</span>
        <button id="start-video" class="primary" ${file && valid && cfg.mode !== 'remote' ? '' : 'disabled'}>
          ${icon('run',16)}${cfg.mode === 'preview' ? '上传并抽帧' : '上传并识别'}</button>
      </div>
      <p id="video-error" class="warning-text" role="alert">${esc(draft.error)}</p>
    </div>
    ${configPanel(cfg, draft.rate)}
  </section>`;
}

export function historyPanel(cfg, current) {
  const jobs = cfg.jobs.filter(terminal);
  if (!jobs.length) return '';
  return `<section class="panel content-panel job-history">
    ${title('本次会话', `<span class="muted">${jobs.length} / ${cfg.max_jobs} 个视频任务</span>`)}
    ${jobs.map(j => `<div class="job-row">
      <div><h3>${esc(jobName(j))} ${jobState(j)}</h3>
      <p class="muted">${j.stage === 'failed' ? errorText(j.error) : j.stage === 'cancelled' ? '未保留结果' :
        `${j.width} × ${j.height} · ${j.sampled} 帧${j.mode === 'preview' ? '' : ' · ' + j.count + ' 条原始候选'}`}</p></div>
      <div class="toolbar">
        ${j.id === current ? '<span class="muted">当前任务</span>' :
          j.stage === 'complete' ? `<button class="text-button" data-open-job="${j.id}" aria-label="查看任务 ${j.id.slice(-6)} 的结果">查看结果</button>` : ''}
        <button class="text-button remove-job" data-remove-job="${j.id}" aria-label="移除任务 ${j.id.slice(-6)}">移除</button>
      </div></div>`).join('')}
  </section>`;
}

const laneColour = {a: '#92ffde', b: '#8ab4ff', d: '#ffac54'};
function laneMarkup(draft, factor) {
  return Object.keys(laneColour).map(group => {
    const colour = laneColour[group];
    const points = draft.lines[group].filter(Boolean);
    const edge = points.length > 1 ? `<polyline points="${points.join(' ')}" stroke="${colour}" fill="none" stroke-width="${factor*2}"${group === 'd' ? ' stroke-dasharray="8 6"' : ''}/>` : '';
    const ends = draft.lines[group].map((p, k) => p ? `<g transform="translate(${p[0]} ${p[1]}) scale(${factor})">
      <circle r="12" stroke="#122960" stroke-width="2" fill="${colour}"/><text y="5" text-anchor="middle" fill="#122960" font-size="15">${laneOffset[group] + k + 1}</text></g>` : '').join('');
    return edge + ends;
  }).join('');
}
function overlay(video, frame, points, lanes = null, outline = null) {
  const excluded = new Set(video.candidates.filter(t => t.review === 'dismissed').map(t => t.id));
  const factor = video.width / (matchMedia('(max-width: 550px)').matches ? 520 : 800);
  const hits = frame.detections.map(d => {
    const [x, y, r, b] = d.box;
    const color = excluded.has(d.id) ? '#bac6d8' : '#ffac54';
    const top = Math.max(0, y-24*factor);
    const left = Math.max(0, Math.min(x, video.width-73*factor));
    return `<g stroke="${color}" stroke-width="${factor*2.5}" fill="none">
      ${d.contour ? `<polygon points="${d.contour.join(' ')}" fill="${color}" fill-opacity=".25"/>` :
        `<rect x="${x}" y="${y}" width="${r-x}" height="${b-y}"/>`}
      <g transform="translate(${left} ${top}) scale(${factor})" stroke="none">
        <rect width="73" height="24" rx="3" fill="${color}"/>
        <text x="6" y="17" font-size="16" font-weight="650" fill="#16243d">${d.id}</text>
      </g></g>`;
  }).join('');
  const markers = points?.length ? `<polyline points="${points.join(' ')} ${points.length === 4 ? points[0] : ''}" stroke="#92ffde" fill="none" stroke-width="${factor*2}"/>
    ${points.map(([x,y],i)=>`<g transform="translate(${x} ${y}) scale(${factor})">
      <circle r="12" stroke="#122960" stroke-width="2" fill="#92ffde"/><text y="5" text-anchor="middle" fill="#122960" font-size="15">${i+1}</text></g>`).join('')}` : '';
  return `<svg id="frame-overlay" viewBox="0 0 ${video.width} ${video.height}" role="img" aria-label="${frame.detections.length} 个检测标记">
    <image href="/api/video/frame/${video.id}/${video.frames.indexOf(frame)}.jpg" width="${video.width}" height="${video.height}" preserveAspectRatio="none"/>
    ${outlineMarkup(outline, frame, factor)}${hits}${markers}${lanes ? laneMarkup(lanes, factor) : ''}</svg>`;
}

function timeline(video, index) {
  const n = video.frames.length;
  // Group long timelines visually. The input below still selects every sample.
  const bins = Math.min(n, 150);
  const bin = i => Math.floor(i * bins / n);
  const counts = Array(bins).fill(0);
  video.frames.forEach((f,i) => { counts[bin(i)] = Math.max(counts[bin(i)], f.detections.length); });
  const max = Math.max(1, ...counts);
  const bars = counts.map((count,i) => {
    const h = 3 + 21 * count / max;
    return `<rect x="${i+.07}" y="${24-h}" width=".86" height="${h}" fill="${i === bin(index) ? '#2452cc' : count ? '#e78a48' : '#ccd5e3'}"/>`;
  }).join('');
  return `<div class="frame-timeline">
    <button class="icon-button" data-move="-1" aria-label="上一抽样帧" ${index === 0 ? 'disabled' : ''}>${icon('left')}</button>
    <div class="timeline-center">
      <svg aria-hidden="true" viewBox="0 0 ${bins} 24" preserveAspectRatio="none">${bars}</svg>
      <input id="frame-index" type="range" min="0" max="${n-1}" step="1" value="${index}"
        aria-label="选择抽样帧" aria-valuetext="${stamp(video.frames[index].time_s)}" ${n === 1 ? 'disabled' : ''}>
    </div>
    <button class="icon-button" data-move="1" aria-label="下一抽样帧" ${index === n-1 ? 'disabled' : ''}>${icon('right')}</button>
  </div>`;
}

function hitList(v, frame, row) {
  const summary = v.mode === 'preview' ? '尚未运行模型' : '当前帧 · ' + frame.detections.length + ' 次检测';
  return `<aside class="video-settings frame-inspector">
    ${title(summary)}
    ${frame.detections.length ? `<div class="hit-list">${frame.detections.map(d => {
      const item = v.candidates.find(t => t.id === d.id);
      return `<div><h3>${d.id}　${esc(d.label)}</h3>
        <p class="muted">${d.contour ? '分割轮廓' : '检测框'} · ${v.mode === 'example' ? '测试标记' : pct(d.confidence)} · ${reviews[item.review]}</p>
        <p class="muted">位置 (${num(d.box[0],0)}, ${num(d.box[1],0)}) – (${num(d.box[2],0)}, ${num(d.box[3],0)}) px</p></div>`;
    }).join('')}</div>` :
      `<p class="muted">${v.mode === 'preview' ? '本次仅解码预览。接入模型后，请重新上传视频识别。' : '此帧未检出候选。可以移动下方时间轴检查其他画面。'}</p>`}
    <dl class="pair-list">
      <div><dt>已抽帧</dt><dd>${v.sampled} 帧</dd></div>
      <div><dt>累计检测</dt><dd>${v.mode === 'preview' ? '未运行' : v.detections + ' 次'}</dd></div>
      <div><dt>保留候选</dt><dd>${v.mode === 'preview' ? '—' : active(v).length + ' 条'}</dd></div>
    </dl>
    ${row ? html(frameScale(row)) : ''}
    ${v.candidates.length ? link('distress','去病害档案复核') : ''}
  </aside>`;
}

export function viewer(v, index, calibrating = null, gsd = null, laning = null, outline = null, laneModel = null) {
  const frame = v.frames[index];
  return `<section class="panel video-viewer" id="video-viewer">
    <div class="frame-side">
      <div class="road-heading"><div>
        <h2>巡检影像 · ${stamp(frame.time_s)}</h2>
        <p class="muted">${v.width} × ${v.height} px · 原视频第 ${frame.index + 1} 帧</p>
      </div><span class="tag neutral">${index+1} / ${v.sampled} 帧</span></div>
      <div class="frame-stage ${calibrating ? 'mapping' : ''}${laning ? ' laning' : ''}">${overlay(v, frame, calibrating?.points, laning, outline)}</div>
      ${timeline(v, index)}
    </div>
    ${calibrating ? calibrationForm(calibrating) : laning ? laneForm(laning) : hitList(v, frame, gsd?.frames?.[index])}
  ${!calibrating && !laning && laneModel !== null ? outlinePanel(outline, frame, laneModel === 'configured', v.mode === 'example') : ''}
  </section>`;
}

function calibrationForm(draft) {
  const labels = ['起点内侧', '终点内侧', '终点路缘', '起点路缘'];
  return `<form class="video-settings calibration" id="calibration-form">
    ${title('单帧平面标定', '<button type="button" class="text-button" id="cancel-map">取消</button>')}
    <p class="muted">按顺序点击已知矩形的四角，也可输入像素坐标。换帧会清空未提交的点。</p>
    ${labels.map((label,i) => `<div class="point-fields"><span>${i+1} · ${label}</span>
      ${['x','y'].map((axis,k) => `<input aria-label="${label} ${axis}" type="number" required min="0" step="any" placeholder="${axis}"
        name="${axis}${i}" value="${draft.points[i]?.[k] ?? ''}">`).join('')}</div>`).join('')}
    <div class="toolbar"><button id="reset-points" class="text-button" type="button">重选角点</button></div>
    ${[['length_m','实测长度 (m)'],['width_m','实测宽度 (m)'],['error_m','误差界 (m)'],['reference','标定编号']].map(([key,label]) =>
      `<label class="setting-head">${label}<input name="${key}" required ${key === 'reference' ? 'type="text" maxlength="64" pattern="\\S+"' : 'type="number" min="0.000001" step="any"'} value="${esc(draft[key])}"></label>`).join('')}
    <button class="primary" type="submit">计算本帧断面</button>
    <p class="warning-text" role="alert" id="map-error"></p>
  </form>`;
}

function laneForm(draft) {
  return `<form class="video-settings calibration lane-form" id="lane-form">
    ${title('手工车道标注', '<button type="button" class="text-button" id="cancel-lane">取消</button>')}
    <p class="muted">图像上方为行进方向，右侧通行。选择写入目标后在画面上点击端点，也可直接输入像素坐标。分界线可留空。换帧会清空未提交的端点。</p>
    <label class="setting-head" for="lane-target">写入目标
      <select id="lane-target" name="target" class="video-select">${laneGroups.map(([g, text]) =>
        `<option value="${g}"${selected(draft.target, g)}>${text}</option>`).join('')}</select></label>
    ${laneGroups.map(([g, text]) => [0, 1].map(k => `<div class="point-fields"><span>${laneOffset[g] + k + 1} · ${text}端点 ${k + 1}</span>
      ${['x', 'y'].map((axis, n) => `<input aria-label="${text}端点 ${k + 1} ${axis}" type="number" min="0" step="any" placeholder="${axis}"
        name="${g}${k}${axis}" value="${draft.lines[g][k]?.[n] ?? ''}">`).join('')}</div>`).join('')).join('')}
    <label class="setting-head" for="lane-type">分界类型
      <select id="lane-type" name="type" class="video-select"><option value="">未声明</option>${Object.entries(dividerLabels).map(([value, text]) =>
        `<option value="${value}"${selected(draft.type, value)}>${text}</option>`).join('')}</select></label>
    <div class="toolbar"><button id="reset-lane" class="text-button" type="button">清空端点</button></div>
    <button class="primary" type="submit">计算车道</button>
    <p class="warning-text" role="alert" id="lane-error"></p>
  </form>`;
}

export function videoHeading(video, inspection) {
  const model = video.model;
  const description = video.mode === 'example' ? '色块模拟识别，仅用于联调。' :
    video.mode === 'preview' ? '未运行检测模型。' :
      `${model.task === 'segment' ? '实例分割' : '目标检测'} · 置信度阈值 ${pct(model.confidence)} · 模型 ${short(model.sha256)}`;
  return `<section class="panel content-panel video-summary">
    <div class="panel-heading"><h2>${esc(jobName(video))}</h2>${inspection ?
      '<button type="button" id="new-video" class="secondary">新建巡检</button>' : link('inspection','查看任务')}</div>
    <p class="muted">${num(video.duration_s)} s · ${video.sample_rate} FPS 抽帧 · ${description}</p>
    ${inspection ? `<ol class="stage-list">${[
      ['视频解码', video.decoded + ' 帧'], ['巡检抽帧', video.sampled + ' 帧'],
      ['模型识别', video.mode === 'preview' ? null : video.detections + ' 次'],
      ['相邻帧合并', video.mode === 'preview' ? null : video.count + ' 条候选'],
    ].map(([label,value]) => `<li>${icon(value ? 'check' : 'info',16)}<span>${label}　${value || '未运行'}</span></li>`).join('')}</ol>
    <details><summary>查看数据来源</summary><p>视频 SHA-256</p><code>${esc(video.sha256)}</code>
    ${model ? `<p>模型 SHA-256 · 推理尺寸 ${model.image_size} px</p><code>${esc(model.sha256)}</code>` : ''}</details>` : ''}
  </section>`;
}

function reviewControls(t) {
  return `<div class="toolbar review-controls" aria-label="${t.id} 人工复核">
    ${Object.entries(reviews).map(([value, text]) => `<button type="button" data-candidate="${t.id}" data-review="${value}"
      aria-pressed="${t.review === value}">${text}</button>`).join('')}
  </div>`;
}

function archive(v, page, query, gsd) {
  if (v.mode === 'preview') return `<section class="panel">${empty('未运行病害模型','本次仅抽取视频帧。接入权重后重新上传，即可生成病害候选。',link('inspection','返回巡检'))}</section>`;
  const matched = v.candidates.filter(t => (t.id+' '+t.label+' '+reviews[t.review]).toLowerCase().includes(query.trim().toLowerCase()));
  const pages = Math.ceil(matched.length / 30);
  page = Math.min(page, Math.max(0, pages-1));
  return `<section class="panel content-panel">
    ${title('视频病害候选', `<span class="muted">${active(v).length} 条保留 · ${v.candidates.filter(t => t.review === 'confirmed').length} 条确认</span>`)}
    ${note('仅合并相邻抽样帧内同类且框重叠率达到 35% 的检测。候选可能重复或漏检。排除后，断面情景和 Agent 摘要会同步更新。')}
    <label class="search">${icon('search',17)}<input type="search" id="filter-candidates" autocomplete="off"
      placeholder="按编号、类别或复核状态查找" aria-label="查找视频候选" value="${esc(query)}"></label>
    ${matched.slice(page*30, page*30+30).map(t => {
      const first = v.frames[t.first], last = v.frames[t.last], best = v.frames[t.best];
      const hit = best.detections.find(d => d.id === t.id);
      return `<article class="record video-record" id="record-${t.id}">
        <header><div><h3>${t.id}　${esc(t.label)}</h3>
        <p class="muted">${stamp(first.time_s)} – ${stamp(last.time_s)} · ${t.last-t.first+1} 帧</p></div>
        ${reviewControls(t)}</header>
        <dl class="facts"><div><dt>最高置信度</dt><dd>${v.mode === 'example' ? '模拟标记' : pct(t.confidence)}</dd></div>
          <div><dt>图像记录</dt><dd>${hit.contour ? '分割轮廓' : '检测框'} · C 级</dd></div>
          <div><dt>框宽 × 高 (px)</dt><dd>${num(hit.box[2]-hit.box[0],1)} × ${num(hit.box[3]-hit.box[1],1)}</dd></div>
          <div><dt>证据帧</dt><dd><button class="text-button" data-frame="${t.best}">${icon('locate',16)}${stamp(best.time_s)} 查看</button></dd></div>
          ${measureFacts(gsd, t.id).map(html).join('')}</dl>
      </article>`;
    }).join('')}
    ${!matched.length ? `<p class="muted">${v.candidates.length ? '无匹配候选，请更换关键词。' : '抽样帧中没有检出候选，不能据此确定路面没有病害。'}</p>` : ''}
    ${pages > 1 ? `<div class="form-actions"><button class="secondary" data-page="${page-1}" ${page === 0 ? 'disabled' : ''}>上一页</button>
      <span>${page+1} / ${pages}</span><button class="secondary" data-page="${page+1}" ${page+1 >= pages ? 'disabled' : ''}>下一页</button></div>` : ''}
  </section>`;
}

function widthContext(v, g, detail) {
  if (!v.candidates.length) {
    return `<section class="panel content-panel">
      ${title('暂无断面依据')}
      <p class="muted">${v.mode === 'preview' ? '仅抽帧任务没有病害坐标。接入模型后，请重新上传视频。' : '抽样帧未检出候选，无法据此确定净宽。'}</p>
      ${link('inspection','返回视频巡检')}
    </section>`;
  }
  const c = v.calibration;
  const info = c ? `仅用于 ${stamp(v.frames[c.frame].time_s)} 的单帧平面情景。标定 ${esc(c.reference)}，误差界 ${num(c.error_m,3)} m。` :
    '像素坐标无法直接换算成米。请选择显示完整已知矩形的画面，为该帧标注路面四角。';
  return `<section class="panel content-panel">
    ${title(c ? '单帧净宽情景' : '断面净宽待标定', detail ? '' : link('sections','查看断面'))}
    <p class="muted">${info}</p>
    ${g.status === 'no_projected_candidates' ? '<p class="warning-text">所选范围内没有保留候选，暂不计算净宽。</p>' : ''}
    ${g.status === 'too_large' ? '<p class="warning-text">轮廓超出交互计算量，请选择候选较少的画面。</p>' : ''}
    ${g.status === 'ok' ? note(`按本帧保留的检测估算，含 ${g.proxies} 个矩形包络。轮廓和包络不代表实际不可通行范围，不能推算深度。`) : ''}
    ${detail && v.mode !== 'preview' ? `<div class="toolbar">
      <button class="secondary" id="start-map">${icon('locate',16)}${c ? '重新标定' : '选择标定帧'}</button>
      ${c ? `<button class="text-button" data-frame="${c.frame}">查看对应画面</button>
        <button class="text-button" id="clear-map">清除标定</button>` : ''}</div>` : ''}
  </section>`;
}

function observations(v, status) {
  return `<section class="panel content-panel">
    ${title('关联骑行观测', link('inspection','核对巡检帧'))}
    <p class="muted">仅关联同一路段、同一时段的匿名观测。病害检测和低频抽帧无法推算骑行速度或避让行为。</p>
    ${!status.demo && status.datasets.length ? `<label>授权数据集　
      <select id="link-observations" class="video-select"><option value="">未关联</option>
        ${status.datasets.map(id => `<option value="${esc(id)}"${selected(v.linked, id)}>${esc(id)}</option>`).join('')}</select></label>` :
      `<p class="muted">${status.demo ? '演示任务不关联骑行样本。' : '尚未配置授权数据集，请检查 CT_DATASETS 和 CT_DATA_ROOT。'}</p>`}
  </section>`;
}

function maintenance(v, geometry, stats) {
  const items = active(v);
  const confirmed = items.filter(t => t.review === 'confirmed');
  return `<section class="panel content-panel">
    ${title('养护复核清单', link('distress','核对候选'))}
    <p class="muted">本次巡检保留 ${items.length} 条候选，已确认 ${confirmed.length} 条。按出现时间列出，置信度不代表严重程度。</p>
    ${confirmed.length ? `<div class="table-wrap"><table><thead><tr><th>编号</th><th>类型</th><th>首次出现</th><th>复核依据</th></tr></thead>
      <tbody>${confirmed.map(t => `<tr><th>${t.id}</th><td>${esc(t.label)}</td><td>${stamp(v.frames[t.first].time_s)}</td>
        <td><button class="text-button" data-frame="${t.best}">查看画面</button></td></tr>`).join('')}</tbody></table></div>` :
      '<p>暂无人工确认的候选。</p>'}
    <dl class="pair-list">
      <div><dt>断面依据</dt><dd>${geometry.status === 'ok' ? '单帧估算情景' : '尚无可用断面'}</dd></div>
      <div><dt>骑行观测</dt><dd>${stats.status === 'ok' ? '已关联' : '尚无可用观测'}</dd></div>
    </dl>
    ${note('现有养护评分只适用于独立的合成实验。视频任务不生成现场风险等级或施工顺序。')}
  </section>`;
}

export function videoPage(state, route, view) {
  const {video: v, geometry: g, cycling, gsd, lane, geometry_v0: scenario, assumptions} = state.data;
  const heading = videoHeading(v, route === 'inspection');
  const scale = () => {
    const node = scalePanel(v, {gsd, lane, scenario, assumptions, manual: route === 'inspection' && !view.lane});
    return node ? html(node) : '';
  };
  if (route === 'inspection') return heading + viewer(v, view.frame, null, gsd, view.lane, view.outline, state.catalog?.lane_model) + scale() + historyPanel(state.catalog, v.id);
  if (route === 'distress') return heading + archive(v, view.page, view.query, gsd);
  if (route === 'cycling') return heading + observations(v, state.status) +
    (v.linked ? cyclingPanel(cycling, false, true) : '');
  if (route === 'priority') return heading + maintenance(v, g, cycling);
  if (route === 'sections' && view.mapping) return heading + viewer(v, view.frame, view.mapping);
  const detail = route === 'sections';
  const road = g.status === 'ok' ? roadPanel(g, state.index, state.plan, detail) +
    (detail ? sectionTable(g, state.index) : '') : '';
  if (detail) return heading + widthContext(v, g, true) + scale() + road;
  const review = `<section class="panel content-panel">
    ${title('病害候选', v.candidates.length ? link('distress','进入档案') : '')}
    <p class="muted">${v.mode === 'preview' ? '仅完成视频解码与抽帧。' : `共检测 ${v.detections} 次，按相邻帧合并后保留 ${active(v).length} 条候选。`}</p>
    <div class="toolbar">${link('cycling', '骑行观测')}${link('priority','养护复核')}</div>
  </section>`;
  return heading + (road || viewer(v, view.frame, null, gsd)) + `<div class="split">${widthContext(v,g,false)}${review}</div>` +
    (v.linked ? cyclingPanel(cycling, false) : '');
}
