// Editable proposals stay in the current view until an explicit confirmation succeeds.
export function outlineMarkup(outline, frame, factor) {
  const draft = outline?.state === 'draft' ? outline : null;
  const pts = draft?.points ?? frame.reviewed_outline?.points;
  if (!pts?.length) return '';
  const c = draft ? '#ffc451' : '#5affc5';
  const vertices = draft ? pts.map(([x,y], i) =>
    `<circle data-vertex="${i}" cx="${x}" cy="${y}" r="${factor*(i===draft.vertex ? 5 : 3)}" fill="${i===draft.vertex ? '#fff' : c}" stroke="#223" stroke-width="${factor}" />`).join('') : '';
  return `<g><polygon data-outline="${draft ? 'draft' : 'confirmed'}" points="${pts.join(' ')}" fill="${c}" fill-opacity=".22" stroke="${c}" stroke-width="${factor*2}" />${vertices}</g>`;
}

export function outlinePanel(outline, frame, enabled, demo) {
  if (demo) return '';
  const saved = frame.reviewed_outline;
  const subtitle = saved ? `本帧已确认面积占比 ${(saved.fraction*100).toFixed(1)}%（图像平面，不是实际面积）` : '未确认的轮廓不会用于量测。';
  if (outline?.state !== 'draft') {
    const busy = outline?.state === 'loading';
    return `<div class="video-settings outline-panel"><h3>非机动车道勾画</h3><p>${subtitle}</p>
      <div class="toolbar"><button id="auto-outline" class="secondary" ${!enabled || busy ? 'disabled' : ''}>${busy?'正在勾画…':'自动勾画本帧'}</button>
      <button id="outline-manual" class="text-button">手工画边线</button>
      ${saved ? '<button id="clear-outline" class="text-button">撤销本帧已确认轮廓</button>' : ''}</div>
      <p role="status">${outline?.notice || (enabled ? '' : '未配置可用车道模型，仍可手工画边线。')}</p></div>`;
  }
  const {points, vertex, choices, choice} = outline;
  const [x,y] = points[vertex];
  return `<div class="video-settings outline-panel"><h3>候选车道 · 待确认</h3>
    <label>本帧候选 <select id="outline-choice">${choices.map((c,i)=>`<option value="${i}" ${i===choice?'selected':''}>车道 ${i+1} · 置信度 ${Math.round(c.confidence*100)}%</option>`).join('')}</select></label>
    <p>点击顶点选中，再点击画面移动它；也可直接修改像素坐标。仅确认选中的车道，换帧会放弃草稿。</p>
    <label>顶点 <select id="outline-vertex">${points.map((_,i)=>`<option value="${i}" ${i===vertex?'selected':''}>${i+1}</option>`).join('')}</select></label>
    <div class="point-fields"><label>X <input id="outline-x" type="number" step="any" value="${x}"></label>
    <label>Y <input id="outline-y" type="number" step="any" value="${y}"></label></div>
    <div class="toolbar"><button id="add-vertex" class="text-button" ${points.length>=256?'disabled':''}>插入顶点</button>
    <button id="drop-vertex" class="text-button" ${points.length<=3?'disabled':''}>删除顶点</button></div>
    <div class="toolbar"><button id="confirm-outline" class="primary">确认本帧轮廓</button>
    <button id="discard-outline" class="text-button">放弃候选</button></div><p role="status">${outline.notice || ''}</p></div>`;
}

export function chooseOutline(draft, idx) {
  draft.choice = idx;
  draft.points = draft.choices[idx].points.map(p => p.slice());
  draft.vertex = 0;
  draft.notice = '';
}

export function setVertex(draft, x, y, video) {
  if (![x,y].every(Number.isFinite) || x<0 || y<0 || x>video.width || y>video.height) return false;
  draft.points[draft.vertex] = [Number(x.toFixed(2)),Number(y.toFixed(2))];
  draft.notice = '';
  return true;
}

export const outlineError = code => ({
  busy:'已有车道推理正在运行，请稍后再试。',
  lane_model_failed:'车道模型未能完成推理。可重试或手工画边线。',
  lane_model_unavailable:'未配置可用车道模型。可手工画边线。',
  lane_model_wrong_task:'权重不是分割模型。可手工画边线。',
  invalid_outline:'轮廓越界、面积太小或边线自交，请调整顶点后再确认。',
  stale_outline:'这批候选已失效，请放弃后重新勾画。'
})[code] || '车道操作失败。请重试或手工画边线。';
