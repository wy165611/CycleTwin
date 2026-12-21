import {chooseOutline, setVertex, outlineError} from './outline.js';
import {$, readPref, savePref} from './ui.js';
import {errorText, laneErrorText, terminal, uploadPanel, progressPanel, historyPanel, videoPage, viewer, addLanePoint, emptyLaneDraft, laneFields, laneGroups, lanePointFrom} from './video.js';

// Matches the backend SRT_LIMIT. Larger files are refused before the upload starts.
const SRT_LIMIT = 1024 * 1024;

export async function videoRequest(action, data = {}) {
  const response = await fetch('/api/video/' + action, {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(data),
  });
  const body = await response.json();
  if (!response.ok) throw Error(body.error);
  return body;
}

export function videoController({state, render, load, route, message, showDialog, refreshChoices}) {
  const view = {id: null, frame: 0, page: 0, query: '', mapping: null, lane: null};
  const draft = {file: null, srt: null, rate: 2, error: '', open: false};
  const content = $('#content');
  const current = () => state.data?.video;
  let upload, poll, writing = false;

  function restore() {
    const v = current();
    if (view.id !== v?.id) {
      const saved = v ? Number(readPref('frame-' + v.id, '-1')) : -1;
      Object.assign(view, {id:v?.id, page:0, query:'', mapping:null, lane:null, outline:null,
        frame: v?.frames[saved] ? saved : v?.calibration?.frame ?? v?.candidates[0]?.best ?? 0});
      draft.open = false;
    }
    clearTimeout(poll);
    const job = state.catalog?.jobs.find(j => !terminal(j));
    if (job && !upload) watch(job.id);
  }

  function panel(legacy) {
    if (route() !== 'sections') view.mapping = null;
    if (route() !== 'inspection' || draft.open) { view.lane = null; view.outline = null; }
    if (route() !== 'inspection') return videoPage(state, route(), view);
    const cfg = state.catalog;
    if (!cfg) return '<section class="panel content-panel">视频服务未连接，请刷新后重试。</section>' + legacy;
    const running = cfg.jobs.find(j => !terminal(j));
    if (upload || running) return progressPanel(running, upload) + historyPanel(cfg, current()?.id);
    if (current() && !draft.open) return videoPage(state, route(), view);
    return uploadPanel(cfg, draft) + historyPanel(cfg) + (current() ? '' : legacy);
  }

  function progress() {
    const job = state.catalog?.jobs.find(j => !terminal(j));
    if (!$('#video-progress') || (!job && !upload)) return;
    const next = document.createElement('template');
    next.innerHTML = progressPanel(job, upload);
    for (const selector of ['h2', 'progress', '[role="status"]']) {
      $('#video-progress ' + selector).replaceWith(next.content.querySelector(selector));
    }
  }

  function watch(id) {
    clearTimeout(poll);
    poll = setTimeout(async () => {
      const catalog = state.catalog;
      try {
        const status = await videoRequest('status', {id});
        if (catalog !== state.catalog) return;
        const job = catalog.jobs.find(j => j.id === id);
        if (!job) return;
        Object.assign(job, status);
        if (!terminal(status)) {
          progress();
          watch(id);
          return;
        }
        const completed = job.stage === 'complete';
        if (completed && route() === 'inspection') {
          draft.open = false;
          await load(id, true);
          window.scrollTo(0,0);
        } else if (route() === 'inspection') {
          draft.open = true;
          draft.error = errorText(job.error);
          render();
        }
        if (route() !== 'inspection') {
          refreshChoices();
          message(completed ? '视频处理完成，可在巡检流程查看结果。' : errorText(job.error));
        }
      } catch (err) {
        if (catalog !== state.catalog) return;
        if (err.message === 'unknown_job') return load(state.data?.dataset, true);
        message('进度暂时不可用，请点击页头刷新。');
      }
    }, 650);
  }

  function pick(file) {
    let error = '';
    if (!file || !/\.mp4$/i.test(file.name)) error = '请选择一个 MP4 文件。';
    else if (file.size <= 0 || file.size > state.catalog.max_bytes) error = errorText('file_size');
    draft.file = error ? null : file;
    draft.error = error;
    render();
    ($('#start-video').disabled ? $('#pick-video') : $('#start-video')).focus({preventScroll: true});
  }

  function pickSrt(file) {
    if (!file || !/\.srt$/i.test(file.name)) draft.error = '请选择一个 SRT 字幕文件。';
    else if (file.size <= 0 || file.size > SRT_LIMIT) draft.error = errorText('invalid_srt');
    else {
      draft.srt = file;
      draft.error = '';
    }
    render();
    $('#pick-srt')?.focus({preventScroll: true});
  }

  function sendFile(cfg) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      upload = {xhr, percent:0};
      xhr.open('POST', '/api/video/upload');
      // With an SRT, the body is multipart/form-data. The browser then sets Content-Type and the
      // boundary. The backend requires the srt part before the video part.
      let body = draft.file;
      if (draft.srt) {
        body = new FormData();
        body.append('srt', draft.srt, draft.srt.name);
        body.append('video', draft.file, draft.file.name);
      } else xhr.setRequestHeader('Content-Type','video/mp4');
      xhr.setRequestHeader('X-Video-Mode',cfg.mode);
      xhr.setRequestHeader('X-Sample-Rate',String(draft.rate));
      if (cfg.mode === 'remote') xhr.setRequestHeader('X-Frame-Target',cfg.target);
      xhr.responseType = 'json';
      xhr.upload.onprogress = event => {
        if (!event.lengthComputable || upload?.xhr !== xhr) return;
        upload.percent = 100 * event.loaded / event.total;
        progress();
      };
      xhr.onload = () => xhr.status === 202 && xhr.response?.id
        ? resolve(xhr.response) : reject(Error(xhr.response?.error));
      xhr.onerror = () => reject(Error('failed'));
      xhr.onabort = () => reject(Error('cancelled'));
      xhr.send(body);
    });
  }

  async function submit(example) {
    const cfg = state.catalog;
    if (upload || writing || cfg.jobs.some(j => !terminal(j))) return;
    if (!example && (!draft.file || (cfg.mode === 'remote' && !$('#consent')?.checked))) return;
    draft.error = '';
    try {
      if (example) upload = {percent:0};
      const pending = example ? videoRequest('example') : sendFile(cfg);
      render();
      const job = await pending;
      if (!example && draft.file) savePref('filename-' + job.id, draft.file.name);
      draft.file = null;
      draft.srt = null;
      if (!state.catalog.jobs.some(j => j.id === job.id)) state.catalog.jobs.unshift(job);
      watch(job.id);
    } catch (err) {
      draft.error = errorText(err.message);
      message(draft.error);
    } finally {
      upload = null;
      if (route() === 'inspection') render();
    }
  }

  async function change(action, fields, id = current()?.id) {
    if (writing) return;
    writing = true;
    try {
      const result = await videoRequest(action, {id,...fields});
      if (action === 'delete') {
        savePref('filename-' + id, '');
        savePref('frame-' + id, '');
        await load(id === state.data?.dataset ? '' : state.data?.dataset, true);
        message('任务和临时预览帧已移除。');
        return;
      }
      if (current()?.id !== id) return;
      if (action === 'calibrate') {
        view.mapping = null;
        savePref('station', '-1');
      }
      if (action === 'review') savePref('station', '-1');
      if (action === 'lane' && result.lane.status === 'ok') view.lane = null;
      const y = window.scrollY;
      await load(id, true);
      if (action === 'review') {
        const count = current()?.candidates.length ?? 0;
        if (view.page && view.page * 30 >= count) view.page = 0;
        document.querySelector(`[data-candidate="${fields.candidate}"][data-review="${fields.review}"]`)?.focus({preventScroll:true});
        message('复核状态已更新。');
      }
      if (action === 'link') message(result.linked ? '已关联授权观测。' : '已解除关联。');
      if (action === 'lane' && fields.clear) message(result.lane.status === 'ok' ? '已清除手工车道，回到模型车道结果。' : '已清除手工车道，模型没有可用的车道结果。');
      else if (action === 'lane') message(result.lane.status === 'ok' ? '手工车道已计算。' : '手工车道未通过，请查看车道原因后调整端点。');
      if (action === 'calibrate') {
        message(fields.calibration ? '单帧标定已更新。' : '已清除标定。');
        window.scrollTo(0,0);
      } else window.scrollTo(0,y);
    } catch (err) {
      const text = action === 'lane' ? laneErrorText(err.message) : errorText(err.message);
      const box = $('#map-error') || $('#lane-error');
      if (box) box.textContent = text;
      else message(text);
      if ($('#link-observations')) $('#link-observations').value = current()?.linked || '';
    } finally {
      writing = false;
    }
  }

  function setFrame(value) {
    const v = current();
    if (!v?.frames[value] || value === view.frame) return;
    view.frame = value;
    view.outline = null;
    savePref('frame-'+v.id, String(value));
    if (view.mapping) view.mapping.points = [];
    if (view.lane) view.lane.lines = emptyLaneDraft().lines;
    // Preserve the active input while dragging, including its pointer capture.
    const next = document.createElement('template');
    next.innerHTML = viewer(v, value, view.mapping, state.data?.gsd, view.lane, null, state.catalog?.lane_model);
    const range = $('#frame-index');
    const newRange = next.content.querySelector('#frame-index');
    range.value = String(value);
    range.setAttribute('aria-valuetext', newRange.getAttribute('aria-valuetext'));
    for (const selector of ['.frame-side .road-heading','.frame-stage','.timeline-center svg','.video-viewer .video-settings']) {
      $(selector).replaceWith(next.content.querySelector(selector));
    }
    if ($('.outline-panel') && next.content.querySelector('.outline-panel')) $('.outline-panel').replaceWith(next.content.querySelector('.outline-panel'));
    for (const b of content.querySelectorAll('[data-move]')) b.disabled = !v.frames[value + Number(b.dataset.move)];
  }

  function point(event) {
    const svg = $('#frame-overlay');
    const p = new DOMPoint(event.clientX, event.clientY).matrixTransform(svg.getScreenCTM().inverse());
    const v = current();
    if (p.x < 0 || p.y < 0 || p.x > v.width || p.y > v.height) return;
    if (view.mapping.points.length === 4) return message('已有四个点。可直接修改坐标或重选角点。');
    view.mapping.points.push([+p.x.toFixed(2), +p.y.toFixed(2)]);
    render();
  }

  // Reads the lane form into view.lane, which keeps the draft until the request succeeds.
  function syncLane() {
    const form = new FormData($('#lane-form'));
    const draft = view.lane;
    draft.target = form.get('target') || 'a';
    draft.type = form.get('type') || '';
    for (const [group] of laneGroups) {
      for (let k = 0; k < 2; k++) {
        draft.lines[group][k] = lanePointFrom(form.get(`${group}${k}x`), form.get(`${group}${k}y`));
      }
    }
  }
  function refreshLaneStage() {
    const next = document.createElement('template');
    next.innerHTML = viewer(current(), view.frame, null, state.data?.gsd, view.lane);
    $('.frame-stage').replaceWith(next.content.querySelector('.frame-stage'));
  }
  function lanePoint(event) {
    const svg = $('#frame-overlay');
    const p = new DOMPoint(event.clientX, event.clientY).matrixTransform(svg.getScreenCTM().inverse());
    const v = current();
    if (p.x < 0 || p.y < 0 || p.x > v.width || p.y > v.height) return;
    if (!addLanePoint(view.lane, [+p.x.toFixed(2), +p.y.toFixed(2)])) {
      message('当前目标已有两个端点，请切换写入目标或清空端点。');
      return;
    }
    render();
  }

  content.addEventListener('dragover', e => {
    if (!e.target.closest('#pick-video')) return;
    e.preventDefault();
    $('#pick-video').classList.add('dragging');
  });
  content.addEventListener('dragleave', e => e.target.closest('#pick-video')?.classList.remove('dragging'));
  content.addEventListener('drop', e => {
    if (!e.target.closest('#pick-video')) return;
    e.preventDefault();
    if (!$('#pick-video').disabled) pick(e.dataTransfer.files.length === 1 ? e.dataTransfer.files[0] : null);
  });
  content.addEventListener('change', ({target}) => {
    const od = view.outline;
    if (od?.state === 'draft') {
      if (target.id === 'outline-choice') { chooseOutline(od, Number(target.value)); render(); }
      if (target.id === 'outline-vertex') { od.vertex = Number(target.value); render(); }
      if (['outline-x','outline-y'].includes(target.id)) {
        if (!setVertex(od, $('#outline-x').valueAsNumber, $('#outline-y').valueAsNumber, current()))
          od.notice = '坐标必须位于画面内。';
        // Do not replace the focused form as a click is about to submit it.
        const panel = $('.outline-panel');
        panel.querySelector('[role=status]').textContent = od.notice;
        $('#outline-x').value = od.points[od.vertex][0];
        $('#outline-y').value = od.points[od.vertex][1];
        const next = document.createElement('template');
        next.innerHTML = viewer(current(), view.frame, null, state.data?.gsd, null, od, state.catalog?.lane_model);
        $('.frame-stage').replaceWith(next.content.querySelector('.frame-stage'));
      }
    }
    if (target.closest('#lane-form')) syncLane();
    if (target.id === 'video-file' && target.files[0]) pick(target.files[0]);
    if (target.id === 'srt-file' && target.files[0]) pickSrt(target.files[0]);
    if (target.id === 'sample-rate') draft.rate = Number(target.value);
    if (target.id === 'consent') $('#start-video').disabled = !draft.file || !target.checked;
    if (target.id === 'link-observations') change('link',{dataset:target.value || null});
  });
  content.addEventListener('compositionend', ({target}) => {
    if (target.id === 'filter-candidates') target.dispatchEvent(new Event('input', {bubbles:true}));
  });
  content.addEventListener('input', ({target, isComposing}) => {
    if (isComposing) return;
    if (target.id === 'frame-index') setFrame(Number(target.value));
    if (target.id === 'filter-candidates') {
      view.page = 0;
      view.query = target.value;
      const cursor = target.selectionStart;
      render();
      const field = $('#filter-candidates');
      field.focus({preventScroll: true});
      field.setSelectionRange(cursor, cursor);
    }
    if (target.closest('#calibration-form')) {
      const form = new FormData($('#calibration-form'));
      const points = [];
      for (let i=0; i<4; i++) {
        if (!form.get('x'+i) || !form.get('y'+i)) break;
        points.push([Number(form.get('x'+i)),Number(form.get('y'+i))]);
      }
      view.mapping.points = points;
      for (const name of ['length_m','width_m','error_m','reference']) view.mapping[name] = form.get(name);
      const next = document.createElement('template');
      next.innerHTML = viewer(current(), view.frame, view.mapping);
      $('.frame-stage').replaceWith(next.content.querySelector('.frame-stage'));
    }
    if (target.closest('#lane-form')) {
      syncLane();
      refreshLaneStage();
    }
  });
  content.addEventListener('submit', event => {
    if (event.target.id === 'lane-form') {
      event.preventDefault();
      syncLane();
      const {fields, error} = laneFields(view.frame, view.lane, current());
      if (error) $('#lane-error').textContent = error;
      else change('lane', fields);
      return;
    }
    if (event.target.id !== 'calibration-form') return;
    event.preventDefault();
    const {points,reference,length_m,width_m,error_m} = view.mapping;
    change('calibrate',{calibration:{frame:view.frame, points, reference,
      length_m:Number(length_m),width_m:Number(width_m),error_m:Number(error_m)}});
  });
  content.addEventListener('click', async e => {
    const od = view.outline;
    if (od?.state === 'draft' && e.target.closest('#frame-overlay')) {
      const vertex = e.target.closest('[data-vertex]');
      if (vertex) od.vertex = Number(vertex.dataset.vertex);
      else {
        const p = new DOMPoint(e.clientX,e.clientY).matrixTransform($('#frame-overlay').getScreenCTM().inverse());
        setVertex(od,p.x,p.y,current());
      }
      render();
      return;
    }
    if (e.target.closest('.mapping #frame-overlay')) return point(e);
    if (e.target.closest('.laning #frame-overlay')) return lanePoint(e);
    const b = e.target.closest('button');
    if (!b) return;
    const d = b.dataset;
    if (b.id === 'auto-outline') {
      const ticket = {state:'loading'}, id = current().id, frame = view.frame;
      view.outline = ticket;
      render();
      try {
        const result = await videoRequest('outline',{id,frame});
        if (view.outline !== ticket || current()?.id !== id || view.frame !== frame) return;
        if (result.candidates.length) {
          Object.assign(ticket, {state:'draft', token:result.token, choices:result.candidates});
          chooseOutline(ticket,0);
        } else Object.assign(ticket,{state:'none',notice:'未检出有效车道轮廓，可手工画边线。'});
      } catch (err) {
        if (view.outline !== ticket) return;
        Object.assign(ticket,{state:'none',notice:outlineError(err.message)});
      }
      render(); return;
    }
    if (b.id === 'outline-manual') { view.outline=null; view.lane=emptyLaneDraft(); render(); return; }
    if (b.id === 'clear-outline') {
      if (writing) return;
      const id=current().id, frame=view.frame;
      writing=true;
      try { await videoRequest('clear-outline',{id,frame}); if(current()?.id===id){view.outline=null;await load(id,true);} }
      catch (err) { message(outlineError(err.message)); }
      finally { writing=false; }
      return;
    }
    if (b.id === 'discard-outline') { view.outline=null; render(); return; }
    if (od?.state === 'draft') {
      if (b.id === 'add-vertex') {
        const a=od.points[od.vertex], c=od.points[(od.vertex+1)%od.points.length];
        od.points.splice(++od.vertex,0,a.map((v,i)=>+((v+c[i])/2).toFixed(2))); render(); return;
      }
      if (b.id === 'drop-vertex') { od.points.splice(od.vertex,1); od.vertex %= od.points.length; render(); return; }
      if (b.id === 'confirm-outline') {
        if (writing) return;
        const id=current().id, frame=view.frame;
        writing=true;
        try {
          await videoRequest('confirm-outline',{id,frame,token:od.token,choice:od.choice,points:od.points});
          if (current()?.id !== id) return;
          if (view.outline === od) view.outline=null;
          await load(id,true);
          message('已确认本帧车道轮廓。');
        } catch (err) { if (view.outline===od) { od.notice=outlineError(err.message); render(); } }
        finally { writing=false; }
        return;
      }
    }
    if (b.id === 'pick-video') $('#video-file').click();
    if (b.id === 'pick-srt') $('#srt-file').click();
    if (b.id === 'clear-srt') { draft.srt = null; draft.error = ''; render(); }
    if (b.id === 'try-example') submit(true);
    if (b.id === 'start-video') submit(false);
    if (b.id === 'new-video') {
      draft.open = true;
      draft.error = '';
      render();
      $('#pick-video').focus();
    }
    if (b.id === 'cancel-video') {
      if (upload) upload.xhr?.abort();
      else {
        const job = state.catalog.jobs.find(j => !terminal(j));
        if (!job) return;
        try {
          await videoRequest('cancel',{id:job.id});
          message('正在取消，请等待当前帧处理结束。');
        } catch { message('请刷新任务状态。'); }
      }
    }
    if (d.openJob) {
      draft.open = false;
      await load(d.openJob,true);
      window.scrollTo(0,0);
    }
    if (d.removeJob) {
      showDialog('移除视频任务', '<p>当前服务中的预览帧、候选和标定将一并删除。需要保留时请先导出报告。</p><div class="export-actions"><button class="secondary" id="keep-job">取消</button><button id="delete-job" class="primary">确认移除</button></div>');
      $('#keep-job').onclick = () => $('#dialog').close();
      $('#delete-job').onclick = () => { $('#dialog').close(); change('delete',{},d.removeJob); };
    }
    if (d.move) setFrame(view.frame + Number(d.move));
    if (d.frame) {
      view.outline = null;
      view.frame = Number(d.frame);
      savePref('frame-'+view.id,d.frame);
      draft.open = false;
      location.hash = '/inspection';
    }
    if (d.page) { view.page = Number(d.page); render(); window.scrollTo(0,0); }
    if (d.review) change('review',{review:d.review,candidate:d.candidate});
    if (b.id === 'start-map') {
      view.mapping = {points:[]};
      render();
    }
    if (b.id === 'cancel-map') { view.mapping = null; render(); }
    if (b.id === 'start-lane') { view.outline=null; view.lane = emptyLaneDraft(); render(); }
    if (b.id === 'cancel-lane') { view.lane = null; render(); }
    if (b.id === 'clear-lane') change('lane', {clear: true});
    if (b.id === 'reset-lane') { view.lane.lines = emptyLaneDraft().lines; render(); }
    if (b.id === 'reset-points') { view.mapping.points = []; render(); }
    if (b.id === 'clear-map') change('calibrate', {calibration:null});
  });
  function processing() {
    return Boolean(upload || state.catalog?.jobs.some(j => !terminal(j)));
  }
  return {restore, panel, processing};
}
