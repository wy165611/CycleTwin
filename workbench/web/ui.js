// Shared, dependency-free UI primitives. Escape all record strings at the HTML boundary.
const paths = {
  overview: 'M3 3h7v7H3zm11 0h7v7h-7zM3 14h7v7H3zm11 0h7v7h-7z',
  inspection: 'M5 5h10a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2Zm12 5 5-3v10l-5-3M7 9h4',
  distress: 'M7 3h10l4 18H3ZM13 3l-2 6 3 2-4 5 2 5M8 11l3-2',
  sections: 'M4 4v16M20 4v16M4 12h16M8 8l-4 4 4 4M16 8l4 4-4 4',
  cycling: 'M8.5 16.5a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0Zm14 0a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0ZM5 16.5 9 9l3 7.5H5ZM12 16.5 16 9H9L8 6H6M19 16.5 15.2 5H18',
  priority: 'M4 5h15v3H4zm0 6h11v3H4zm0 6h7v3H4z',
  spark: 'M10 4q1 7 8 8-7 1-8 8-1-7-8-8 7-1 8-8ZM19 2v6M16 5h6M19 16v5m-2.5-2.5h5',
  export: 'M5 12v7a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-7M12 15V3M7 8l5-5 5 5',
  download: 'M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4M12 3v12m-5-5 5 5 5-5',
  database: 'M20 6c0 4-16 4-16 0s16-4 16 0ZM4 6v12c0 4 16 4 16 0V6M4 12c0 4 16 4 16 0',
  menu: 'M3 5h18M3 12h18M3 19h18', close: 'M6 6l12 12M18 6 6 18',
  down: 'm6 9 6 6 6-6', left: 'm15 6-6 6 6 6', right: 'm9 6 6 6-6 6',
  arrow: 'M4 12h16m-6-6 6 6-6 6', enter: 'M6 18 18 6M6 6h12v12',
  refresh: 'M3 11a9 9 0 0 1 16-5l2 3M21 4v5h-5M21 13a9 9 0 0 1-16 5l-2-3M3 20v-5h5',
  help: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM9 9a3 3 0 1 1 5 2.2c-1.4 1.1-2 1-2 2.7M12 17h.01',
  info: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 11v5M12 7.5h.01',
  layers: 'm2 8 10-5 10 5-10 5ZM2 12l10 5 10-5M2 16l10 5 10-5',
  map: 'm3 6 6-3 6 3 6-3v15l-6 3-6-3-6 3ZM9 3v15M15 6v15',
  cube: 'm12 2 9 5v10l-9 5-9-5V7Zm0 10 9-5M12 12 3 7m9 5v10',
  plan: 'M4 5h16v14H4zM9 5v14m6-14v14',
  warning: 'M10.3 4a2 2 0 0 1 3.4 0l8 14a2 2 0 0 1-1.7 3H4a2 2 0 0 1-1.7-3ZM12 9v4m0 4h.01',
  check: 'm5 12 4 4L19 6', file: 'M5 3h9l5 5v13H5zm9 0v5h5M9 12h6m-6 4h6',
  print: 'M7 8V3h10v5M7 17H3v-7a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v7h-4M7 14h10v7H7zM17 11h.2',
  run: 'm7 4 13 8-13 8Z', search: 'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6',
  locate: 'M19 12a7 7 0 1 1-14 0 7 7 0 0 1 14 0Zm-7-10v5m0 10v5M2 12h5m10 0h5',
  copy: 'M9 9h12v12H9zM5 15H3V3h12v2',
};

export const $ = selector => document.querySelector(selector);
export const esc = value => String(value ?? '').replace(/[&<>"']/g, c =>
  ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
export const num = (value, digits = 2) => Number.isFinite(value) ? value.toFixed(digits) : '—';
export const pct = (value, digits = 1) => Number.isFinite(value)
  ? `${Number((value * 100).toFixed(digits))}%` : '—';
export const icon = (name, size = 18) => `<svg class="icon" aria-hidden="true" width="${size}" height="${size}"
  viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">
  <path d="${paths[name]}"/></svg>`;
export const link = (route, title) => `<a class="text-link" href="#/${route}">${title}${icon('arrow', 16)}</a>`;
export const title = (name, extra = '') => `<div class="panel-heading"><h2>${name}</h2>${extra}</div>`;
export const note = text => `<p class="hint">${icon('info', 16)}<span>${text}</span></p>`;
export const source = value => ({
  measured: '实测', manual: '人工记录', inferred: '推断', synthetic: '合成数据',
  scenario: '设定情景', unknown: '来源未知',
})[value] ?? '来源未知';

const reasons = {
  unlinked: '本任务未关联独立骑行观测。',
  uncalibrated: '视频未标定，保留像素坐标，不报告米制净宽。',
  no_projected_candidates: '选定画面内没有可用候选，暂不计算净宽。',
  missing: '授权目录中缺少对应文件。请核对数据集名称和文件后重新加载。',
  invalid: '文件未通过格式、尺度或权限校验。请用对应命令行工具检查输入。',
  too_large: '数据超出交互视图的处理上限。请缩小批次，或用 sections.py 离线计算。',
  unavailable: '人工观测需要先配置 CT_PARAMS 的四项阈值，再重启服务。',
  no_evidence: '没有可纳入的自由流观测。请核对样本和上游自由流编码。',
  disconnected: '无法连接服务。请确认服务已启动，然后重新加载。',
  error: '加载失败。请检查服务与输入文件，然后重新加载。',
  empty: '请在服务端配置 CT_DATASETS 和 CT_DATA_ROOT，重启后选择授权数据集。',
  select: '请从页头选择一个已授权的数据集。',
};

export function empty(label, status, action = '') {
  return `<div class="empty">${icon(status === 'error' ? 'warning' : 'file', 26)}
    <h2>${esc(label)}</h2><p>${esc(reasons[status] ?? status)}</p>${action}</div>`;
}

export async function request(path, body) {
  const res = await fetch(path, body === undefined ? {cache: 'no-store'} : {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error('request_failed');
  return res.json();
}

export function readPref(key, fallback = '') {
  try { return sessionStorage.getItem('ct.workbench.' + key) ?? fallback; }
  catch { return fallback; }
}
export function savePref(key, value) {
  try { sessionStorage.setItem('ct.workbench.' + key, value); } catch { /* Optional view state. */ }
}

// Like request, but returns the status and parsed body, so callers can show server detail on 422.
export async function post(path, body) {
  const res = await fetch(path, {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => null);
  return {ok: res.ok, status: res.status, body: data};
}
