let sessionId = null;
let contextBlocked = false;
let isBusy = false;
let hasConversation = false;
let mock = false;
let vision = false;
let isDemo = false;
let lastCompositionEndAt = null;
let lastUsedTokens = null;
let lastContextPercent = 0;
let animSeq = 0;
let filledTimer = null;
let pendingExample = null;
let undoDraftSnapshot = null;
const activeAnimations = new Map();

const IMAGE_TYPES = ['image/png', 'image/jpeg', 'image/webp'];
const IMAGE_MAX_BYTES = 4 * 1024 * 1024;
const SESSION_KEY = 'cycleTwin.sessionId';
const SIDEBAR_KEY = 'cycleTwin.sidebarWidth';
const SIDEBAR_MIN = 200;
const SIDEBAR_MAX = 380;
const SIDEBAR_DEFAULT = 224;
const SVG_NS = 'http://www.w3.org/2000/svg';
const $ = id => document.getElementById(id);

const labels = {
  auto: '自动识别',
  knowledge: '文献检索',
  distress: '病害查询',
  cycling: '骑行统计',
  draft: '核查草稿',
  image_observation: '图片观察',
  chat: '通用对话',
};

const states = {
  ok: '完成',
  unavailable: '资料不足',
  no_evidence: '无证据',
  error: '执行失败',
  not_implemented: '未实现',
};

const OBSERVATION_QUESTION = '只根据这张图描述可见的路表纹理和是否有连续裂纹；对看不清的内容请说看不清，不查询以前的道路记录，不估算宽度深度';

const ROUTE_EXAMPLES = {
  knowledge: '巡检照片能用于骑行测速吗？',
  distress: '查询病害记录和来源',
  cycling: '汇总越线率和未知人数',
  draft: '整理一份养护核查报告',
  image_observation: OBSERVATION_QUESTION,
};

const PLANNED_DOCS = [
  { id: 'risk', title: '风险评估', desc: '路段综合风险等级判定与预警，尚在规划中，不可作为任务发送。' },
  { id: 'simulation', title: '数字孪生仿真', desc: '基于路段场景的推演仿真，尚在规划中，不可作为任务发送。' },
  { id: 'optimization', title: '养护优化', desc: '养护方案排序与工期优化，尚在规划中，不可作为任务发送。' },
];

const KNOWN_EXAMPLES = new Set(Object.values(ROUTE_EXAMPLES));
const mobileMq = window.matchMedia('(max-width: 860px)');
const reducedMotionMq = window.matchMedia('(prefers-reduced-motion: reduce)');

function getExecutableTasks() {
  const base = ['auto', 'knowledge', 'distress', 'cycling', 'draft'];
  if (vision) base.push('image_observation');
  return base;
}

function getRouteTasks() {
  const base = ['knowledge', 'distress', 'cycling', 'draft'];
  if (vision) base.push('image_observation');
  return base;
}

function add(parent, tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  parent.append(node);
  return node;
}

function makeSvgIcon(kind, size = 20) {
  const svg = document.createElementNS(SVG_NS, 'svg');
  svg.setAttribute('width', String(size));
  svg.setAttribute('height', String(size));
  svg.setAttribute('viewBox', '0 0 20 20');
  svg.setAttribute('fill', 'none');
  svg.setAttribute('stroke', 'currentColor');
  svg.setAttribute('stroke-width', '1.8');
  svg.setAttribute('stroke-linecap', 'round');
  svg.setAttribute('stroke-linejoin', 'round');
  svg.setAttribute('aria-hidden', 'true');
  if (kind === 'logo') {
    svg.setAttribute('viewBox', '0 0 36 36');
    const p = document.createElementNS(SVG_NS, 'path');
    p.setAttribute('d', 'M28 7A14 14 0 1 0 28 29M29 13H17a5 5 0 0 0 0 10h12');
    p.setAttribute('stroke-width', '3.8');
    const c = document.createElementNS(SVG_NS, 'circle');
    c.setAttribute('cx', '30');
    c.setAttribute('cy', '18');
    c.setAttribute('r', '2.4');
    c.setAttribute('fill', 'currentColor');
    c.setAttribute('stroke', 'none');
    svg.append(p, c);
    return svg;
  }
  if (kind === 'bike') {
    svg.setAttribute('viewBox', '0 0 28 20');
    const c1 = document.createElementNS(SVG_NS, 'circle');
    c1.setAttribute('cx', '6.5');
    c1.setAttribute('cy', '14');
    c1.setAttribute('r', '4');
    const c2 = document.createElementNS(SVG_NS, 'circle');
    c2.setAttribute('cx', '21.5');
    c2.setAttribute('cy', '14');
    c2.setAttribute('r', '4');
    const p = document.createElementNS(SVG_NS, 'path');
    p.setAttribute('d', 'M6.5 14L11 6.5L14.5 14H6.5M14.5 14L19 6.5H11L9.5 4H7M12.5 4H9.5M21.5 14L18.5 4H22');
    svg.append(c1, c2, p);
    return svg;
  }
  const paths = {
    knowledge: ['M3.5 4.5h5a2 2 0 0 1 2 2v9.5a1.5 1.5 0 0 0-1.5-1.5h-5.5z', 'M16.5 4.5h-5a2 2 0 0 0-2 2v9.5a1.5 1.5 0 0 1 1.5-1.5h5.5z', 'M5.5 8h2M5.5 10.5h2'],
    distress: ['M3 5h14M3 15h14', 'M5 10l3.2-2.5 3.1 4.2 3.7-2.2 2 1.2'],
    cycling: ['M5.5 14a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z', 'M14.5 14a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z', 'M5.5 11.5l3-4.5h3l2 4.5M12 16v-2.5M14.5 16v-4M17 16v-6'],
    draft: ['M5 3.5h7l3 3V16a1.2 1.2 0 0 1-1.2 1.2H5A1.2 1.2 0 0 1 3.8 16V4.7A1.2 1.2 0 0 1 5 3.5z', 'M7.5 11.2l1.8 1.8 3.5-3.8'],
  };
  for (const d of paths[kind] || paths.draft) {
    const p = document.createElementNS(SVG_NS, 'path');
    p.setAttribute('d', d);
    svg.append(p);
  }
  return svg;
}

function prefersReducedMotion() {
  return reducedMotionMq.matches;
}

function animateNumeric(key, from, to, onFrame, duration = 180) {
  if (activeAnimations.has(key)) {
    cancelAnimationFrame(activeAnimations.get(key));
    activeAnimations.delete(key);
  }
  if (prefersReducedMotion() || !Number.isFinite(from) || !Number.isFinite(to) || from === to) {
    onFrame(to);
    return;
  }
  const start = performance.now();
  const step = now => {
    const t = Math.min(1, (now - start) / duration);
    const eased = 1 - Math.pow(1 - t, 3);
    onFrame(from + (to - from) * eased);
    if (t < 1) {
      activeAnimations.set(key, requestAnimationFrame(step));
    } else {
      activeAnimations.delete(key);
      onFrame(to);
    }
  };
  activeAnimations.set(key, requestAnimationFrame(step));
}

function showToast(message, tone = 'info') {
  const stack = $('toast-stack');
  if (!stack || !message) return;
  while (stack.children.length >= 3) {
    stack.firstElementChild.remove();
  }
  const toast = add(stack, 'div', undefined, 'toast is-' + tone);
  const body = add(toast, 'div', undefined, 'toast-body');
  add(body, 'span', undefined, 'toast-dot').setAttribute('aria-hidden', 'true');
  add(body, 'span', message);
  const close = add(toast, 'button', '×', 'toast-close');
  close.type = 'button';
  close.setAttribute('aria-label', '关闭通知');
  let timer = null;
  let removed = false;
  const dismiss = () => {
    if (removed) return;
    removed = true;
    clearTimeout(timer);
    toast.classList.add('is-leaving');
    setTimeout(() => toast.remove(), prefersReducedMotion() ? 0 : 210);
  };
  const schedule = () => {
    clearTimeout(timer);
    timer = setTimeout(dismiss, 3200);
  };
  close.onclick = dismiss;
  toast.addEventListener('mouseenter', () => clearTimeout(timer));
  toast.addEventListener('mouseleave', schedule);
  schedule();
}

function dismissAllToasts() {
  const stack = $('toast-stack');
  if (stack) stack.replaceChildren();
}

function setNotice(text) {
  const section = $('notice-section');
  const node = $('notice');
  if (!node || !section) return;
  node.textContent = text || '';
  section.hidden = !text;
}

function syncDatasetIndicators() {
  const sel = $('dataset');
  if (!sel) return;
  const val = sel.value;
  const text = sel.selectedOptions[0]?.textContent || '不使用数据集';
  if ($('top-dataset-badge')) {
    $('top-dataset-badge').hidden = !val;
    $('top-dataset-badge').textContent = val ? '数据集: ' + text : '';
  }
}

function syncActionButtons(busy = isBusy) {
  if ($('reset')) $('reset').disabled = busy || !hasConversation;
  if ($('new-session')) $('new-session').disabled = busy;
  if ($('send')) {
    $('send').disabled = busy || contextBlocked || !sessionId;
    $('send').title = contextBlocked ? '已达会话上限，请新建会话' : '发送';
  }
}

function syncQuestionUI() {
  const q = $('question');
  if (!q) return;
  const len = q.value.length;
  const hasDraft = q.value.trim().length > 0;
  const counter = $('char-count');
  if (counter) {
    counter.hidden = len < 400;
    counter.textContent = len + ' / 500';
    counter.classList.toggle('is-max', len >= 500);
  }
  if ($('send')) $('send').classList.toggle('is-empty', !hasDraft);
  if ($('composer')) $('composer').classList.toggle('has-draft', hasDraft);
  q.style.height = 'auto';
  const minH = hasConversation && !hasDraft && document.activeElement !== q ? 26 : 48;
  q.style.height = Math.min(168, Math.max(minH, q.scrollHeight)) + 'px';
}

/* Glass Capsule & Command Palette Spring Gliders */
const SEG_SPRING = { kc: 600, cc: 40, kw: 1100, cw: 30, gain: 0.035, ratio: 0.5, cap: 34, lead: 0.7 };
const CMD_SPRING = { kc: 700, cc: 48, kw: 1100, cw: 34, gain: 0.02, ratio: 0.35, cap: 12, lead: 0.7 };

function createGlider({ axis, spring, pad, itemSelector, thumbSelector, trackUnder = false, squash = false, sheen = false, subpixel = false }) {
  const isX = axis === 'x';
  const s = {
    pos: null,
    v: 0,
    size: 0,
    vs: 0,
    targetPos: 0,
    targetSize: 0,
    crossPos: 0,
    crossSize: 0,
    min: 0,
    max: 0,
    raf: 0,
    last: 0,
    under: null,
    centers: [],
    container: null,
    thumb: null,
  };

  function measure(el, container, cRect) {
    if (subpixel) {
      const rect = el.getBoundingClientRect();
      const size = isX ? rect.width : rect.height;
      const pos = isX
        ? rect.left - cRect.left + container.scrollLeft - container.clientLeft
        : rect.top - cRect.top + container.scrollTop - container.clientTop;
      const crossPos = isX
        ? rect.top - cRect.top + container.scrollTop - container.clientTop
        : rect.left - cRect.left + container.scrollLeft - container.clientLeft;
      const crossSize = isX ? rect.height : rect.width;
      return { size, pos, crossPos, crossSize };
    }
    const size = isX ? el.offsetWidth : el.offsetHeight;
    return {
      size,
      pos: isX ? el.offsetLeft : el.offsetTop,
      crossPos: isX ? el.offsetTop : el.offsetLeft,
      crossSize: isX ? el.offsetHeight : el.offsetWidth,
    };
  }

  function paint() {
    const thumb = s.thumb;
    if (!thumb) return;
    const extra = Math.max(0, s.size - s.targetSize);
    const dir = Math.sign(s.v);
    let start = s.pos - s.size / 2 + dir * extra * (spring.lead - 0.5);
    let end = start + s.size;
    start = Math.max(s.min, start);
    end = Math.min(s.max, end);
    const size = Math.max(end - start, s.targetSize * 0.85);
    if (isX) {
      const sy = squash ? Math.min(1, Math.max(0.9, 1 / Math.sqrt(size / s.targetSize))) : 1;
      thumb.style.width = size + 'px';
      thumb.style.height = s.crossSize + 'px';
      thumb.style.transform = `translate3d(${start}px, ${s.crossPos}px, 0) scaleY(${sy.toFixed(3)})`;
      if (sheen) {
        const offset = -dir * Math.min(1, Math.abs(s.v) / 1500) * 12;
        thumb.style.setProperty('--sheen', (Math.abs(offset) < 0.05 ? 0 : offset).toFixed(1) + 'px');
      }
    } else {
      thumb.style.height = size + 'px';
      thumb.style.transform = `translate3d(0, ${start}px, 0)`;
    }
    if (trackUnder) {
      let best = null;
      let bestDist = Infinity;
      for (const [el, center] of s.centers) {
        const d = Math.abs(center - s.pos);
        if (d < bestDist) {
          bestDist = d;
          best = el;
        }
      }
      if (best !== s.under) {
        if (s.under) delete s.under.dataset.under;
        if (best) best.dataset.under = '';
        s.under = best;
      }
    }
  }

  function step(now) {
    if (!s.thumb || !s.thumb.isConnected || !s.container || !s.container.isConnected) {
      s.raf = 0;
      return;
    }
    let dt = Math.min(0.05, Math.max(0, (now - s.last) / 1000));
    s.last = now;
    const h = 1 / 240;
    while (dt > 0) {
      const d = Math.min(h, dt);
      s.v += (-spring.kc * (s.pos - s.targetPos) - spring.cc * s.v) * d;
      s.pos += s.v * d;
      const stretch = Math.min(Math.abs(s.v) * spring.gain, Math.min(spring.ratio * s.targetSize, spring.cap));
      s.vs += (-spring.kw * (s.size - (s.targetSize + stretch)) - spring.cw * s.vs) * d;
      s.size += s.vs * d;
      dt -= d;
    }
    paint();
    const settled = Math.abs(s.pos - s.targetPos) < 0.3
      && Math.abs(s.size - s.targetSize) < 0.3
      && Math.abs(s.v) < 4
      && Math.abs(s.vs) < 4;
    if (settled) {
      s.pos = s.targetPos;
      s.size = s.targetSize;
      s.v = 0;
      s.vs = 0;
      paint();
      s.thumb.classList.remove('is-moving');
      s.raf = 0;
      return;
    }
    s.raf = requestAnimationFrame(step);
  }

  return {
    moveTo(container, active, instant = false) {
      if (!container) return;
      const thumb = container.querySelector(thumbSelector);
      const cRect = subpixel ? container.getBoundingClientRect() : null;
      const measured = active ? measure(active, container, cRect) : { size: 0 };
      if (!active || !thumb || measured.size === 0) {
        container.classList.remove('has-thumb');
        cancelAnimationFrame(s.raf);
        s.raf = 0;
        return;
      }
      s.container = container;
      s.thumb = thumb;
      s.targetSize = measured.size;
      s.targetPos = measured.pos + measured.size / 2;
      s.crossPos = measured.crossPos;
      s.crossSize = measured.crossSize;
      s.min = pad;
      s.max = (isX ? container.scrollWidth : container.scrollHeight) - pad;
      if (trackUnder) {
        s.centers = [...container.querySelectorAll(itemSelector)].map(el => {
          const m = measure(el, container, cRect);
          return [el, m.pos + m.size / 2];
        });
      }
      container.classList.add('has-thumb');

      if (instant || prefersReducedMotion() || s.pos === null) {
        cancelAnimationFrame(s.raf);
        s.raf = 0;
        s.pos = s.targetPos;
        s.size = s.targetSize;
        s.v = 0;
        s.vs = 0;
        thumb.classList.remove('is-moving');
        paint();
        return;
      }
      if (!s.raf) {
        s.last = performance.now();
        thumb.classList.add('is-moving');
        s.raf = requestAnimationFrame(step);
      }
    },
    reset() {
      cancelAnimationFrame(s.raf);
      s.raf = 0;
      s.pos = null;
      s.v = 0;
      s.vs = 0;
      s.under = null;
      s.centers = [];
      s.thumb = null;
    },
    stop() {
      cancelAnimationFrame(s.raf);
      s.raf = 0;
      if (s.thumb) s.thumb.classList.remove('is-moving');
    },
  };
}

const segGlider = createGlider({
  axis: 'x',
  spring: SEG_SPRING,
  pad: 3,
  itemSelector: 'button',
  thumbSelector: '.seg-thumb',
  trackUnder: true,
  squash: true,
  sheen: true,
  subpixel: true,
});

const cmdGlider = createGlider({
  axis: 'y',
  spring: CMD_SPRING,
  pad: 8,
  itemSelector: '.cmd-item',
  thumbSelector: '.cmd-thumb',
});

function revealActiveTab(tabs, active, instant) {
  if (!tabs || !active || tabs.scrollWidth <= tabs.clientWidth) return;
  const pad = 24;
  const maxScroll = tabs.scrollWidth - tabs.clientWidth;
  const l = Math.max(0, active.offsetLeft - pad);
  const r = Math.min(maxScroll, active.offsetLeft + active.offsetWidth + pad - tabs.clientWidth);
  const target = tabs.scrollLeft > l ? l : tabs.scrollLeft < r ? r : null;
  if (target === null) return;
  tabs.scrollTo({ left: target, behavior: instant || prefersReducedMotion() ? 'auto' : 'smooth' });
}

function updateSegOverflow() {
  const tabs = $('intent-tabs');
  if (!tabs) return;
  const hasOverflow = tabs.scrollWidth > tabs.clientWidth + 1;
  tabs.classList.toggle('is-overflow-start', hasOverflow && tabs.scrollLeft > 1);
  tabs.classList.toggle('is-overflow-end', hasOverflow && tabs.scrollLeft + tabs.clientWidth < tabs.scrollWidth - 1);
}

function positionSegThumb(instant = false) {
  const tabs = $('intent-tabs');
  if (!tabs) return;
  const active = tabs.querySelector('button[aria-checked="true"]');
  if (active && active.offsetWidth > 0) revealActiveTab(tabs, active, instant);
  segGlider.moveTo(tabs, active, instant);
  updateSegOverflow();
}

function closeMobileIntentMenu() {
  const menu = $('mobile-intent-menu');
  const btn = $('mobile-intent-btn');
  if (menu) menu.hidden = true;
  if (btn) btn.setAttribute('aria-expanded', 'false');
}

function syncIntentOptions() {
  const sel = $('intent');
  if (!sel) return;
  const prev = sel.value || 'auto';
  const executable = getExecutableTasks();
  sel.replaceChildren();
  for (const id of executable) {
    const opt = add(sel, 'option', labels[id]);
    opt.value = id;
  }
  sel.value = executable.includes(prev) ? prev : 'auto';
  syncIntentTabs();
  renderRouteBoard();
}

function syncIntentTabs() {
  const tabs = $('intent-tabs');
  const mobileMenu = $('mobile-intent-menu');
  const sel = $('intent');
  if (!tabs || !sel) return;
  segGlider.reset();
  const current = sel.value;
  const disabled = sel.disabled;
  tabs.replaceChildren();
  add(tabs, 'span', undefined, 'seg-thumb').setAttribute('aria-hidden', 'true');
  if (mobileMenu) mobileMenu.replaceChildren();

  for (const option of sel.options) {
    const selected = option.value === current;
    const btn = add(tabs, 'button', option.textContent);
    btn.type = 'button';
    btn.setAttribute('role', 'radio');
    btn.setAttribute('aria-checked', String(selected));
    btn.tabIndex = selected ? 0 : -1;
    btn.dataset.value = option.value;
    btn.disabled = disabled;
    btn.onclick = () => {
      if (sel.disabled) return;
      sel.value = option.value;
      updateIntentSelection();
    };

    if (mobileMenu) {
      const mBtn = add(mobileMenu, 'button', option.textContent);
      mBtn.type = 'button';
      mBtn.setAttribute('role', 'radio');
      mBtn.setAttribute('aria-checked', String(selected));
      mBtn.tabIndex = selected ? 0 : -1;
      mBtn.dataset.value = option.value;
      mBtn.disabled = disabled;
      mBtn.onclick = () => {
        if (sel.disabled) return;
        sel.value = option.value;
        updateIntentSelection();
        closeMobileIntentMenu();
      };
    }
  }
  updateIntentSelection(true);
}

function updateIntentSelection(instant = false) {
  const sel = $('intent');
  if (!sel) return;
  const current = sel.value;
  const disabled = sel.disabled;
  if ($('intent-tabs')) {
    for (const btn of $('intent-tabs').querySelectorAll('button')) {
      const selected = btn.dataset.value === current;
      btn.setAttribute('aria-checked', String(selected));
      btn.tabIndex = selected ? 0 : -1;
      btn.disabled = disabled;
    }
  }
  if ($('mobile-intent-menu')) {
    for (const btn of $('mobile-intent-menu').querySelectorAll('button')) {
      const selected = btn.dataset.value === current;
      btn.setAttribute('aria-checked', String(selected));
      btn.tabIndex = selected ? 0 : -1;
      btn.disabled = disabled;
    }
  }
  if ($('mobile-intent-label')) {
    $('mobile-intent-label').textContent = labels[current] || current;
  }
  if ($('mobile-intent-btn')) {
    $('mobile-intent-btn').disabled = disabled;
  }
  const board = $('route-board');
  if (board) {
    board.dataset.selected = current;
    for (const node of board.querySelectorAll('.route-node')) {
      node.classList.toggle('is-selected', node.dataset.intent === current);
    }
  }
  positionSegThumb(instant);
}

function setInputsDisabled(disabled) {
  if ($('dataset')) $('dataset').disabled = disabled;
  if ($('intent')) $('intent').disabled = disabled;
  if ($('image')) $('image').disabled = disabled;
  updateIntentSelection(true);
}

/* Interactive Route Console + One-Shot Blue Pulse + Draft Protection (F6, F7) */
let routePulseRaf = 0;
let routeEntranceTimer = 0;
let routeEntrancePlayed = false;

function playRouteEntrance() {
  const board = $('route-board');
  if (!board || prefersReducedMotion()) return;
  clearTimeout(routeEntranceTimer);
  board.classList.remove('is-entering');
  void board.offsetWidth;
  board.classList.add('is-entering');
  routeEntranceTimer = setTimeout(() => {
    routeEntranceTimer = 0;
    if ($('intro') && !$('intro').hidden) {
      triggerRoutePulse('draft');
    }
  }, 760);
}

function triggerRoutePulse(intentId) {
  clearTimeout(routeEntranceTimer);
  routeEntranceTimer = 0;
  cancelAnimationFrame(routePulseRaf);
  routePulseRaf = 0;
  const svg = document.querySelector('#route-board .route-svg');
  if (!svg) return;
  const allDots = [...svg.querySelectorAll('.route-pulse-dot')];
  for (const dot of allDots) dot.setAttribute('opacity', '0');
  if (prefersReducedMotion()) return;

  const branches = intentId === 'draft'
    ? ['knowledge', 'distress', 'cycling']
    : (['knowledge', 'distress', 'cycling'].includes(intentId) ? [intentId] : []);
  if (!branches.length) return;

  const pairs = [];
  for (const key of branches) {
    const path = svg.querySelector('.route-branch-' + key);
    const dot = svg.querySelector('.route-pulse-dot[data-branch="' + key + '"]');
    if (path && dot && typeof path.getTotalLength === 'function') {
      pairs.push({ dot, path, len: path.getTotalLength() });
    }
  }
  if (!pairs.length) return;

  const duration = 480;
  const start = performance.now();
  const step = now => {
    const t = Math.min(1, (now - start) / duration);
    const eased = 1 - Math.pow(1 - t, 3);
    const alpha = t < 0.15 ? t / 0.15 : t > 0.8 ? (1 - t) / 0.2 : 1;
    for (const { dot, path, len } of pairs) {
      const pt = path.getPointAtLength(len * eased);
      dot.setAttribute('cx', pt.x.toFixed(1));
      dot.setAttribute('cy', pt.y.toFixed(1));
      dot.setAttribute('opacity', Math.max(0, Math.min(1, alpha)).toFixed(2));
    }
    if (t < 1) {
      routePulseRaf = requestAnimationFrame(step);
    } else {
      for (const { dot } of pairs) dot.setAttribute('opacity', '0');
      routePulseRaf = 0;
    }
  };
  routePulseRaf = requestAnimationFrame(step);
}

function renderRouteBoard() {
  const container = $('route-nodes');
  if (!container) return;
  container.replaceChildren();
  const current = $('intent')?.value || 'auto';
  const board = $('route-board');
  for (const id of getRouteTasks()) {
    const query = ROUTE_EXAMPLES[id];
    const btn = add(container, 'button', undefined, 'route-node' + (current === id ? ' is-selected' : ''));
    btn.type = 'button';
    btn.dataset.intent = id;

    const head = add(btn, 'div', undefined, 'route-node-head');
    add(head, 'span', undefined, 'route-node-dot').setAttribute('aria-hidden', 'true');
    add(head, 'span', labels[id]);
    add(head, 'span', '→', 'route-node-arrow').setAttribute('aria-hidden', 'true');
    add(btn, 'div', query, 'route-node-query');

    const previewOn = () => {
      if (board) board.dataset.preview = id;
    };
    const previewOff = () => {
      if (board && board.dataset.preview === id) delete board.dataset.preview;
    };
    btn.addEventListener('mouseenter', previewOn);
    btn.addEventListener('mouseleave', previewOff);
    btn.addEventListener('focus', previewOn);
    btn.addEventListener('blur', previewOff);
    btn.onclick = () => {
      triggerRoutePulse(id);
      applyExamplePrompt(id, query);
    };
  }
}

function hideDraftConflict() {
  pendingExample = null;
  if ($('draft-conflict')) $('draft-conflict').hidden = true;
}

function hideDraftUndo() {
  undoDraftSnapshot = null;
  if ($('draft-undo-bar')) $('draft-undo-bar').hidden = true;
}

function fillQuestionDirect(id, query) {
  hideDraftConflict();
  $('intent').value = id;
  updateIntentSelection();
  $('question').value = query;
  syncQuestionUI();
  $('question').focus();
  const len = $('question').value.length;
  $('question').setSelectionRange(len, len);
  const comp = $('composer');
  comp.classList.remove('is-filled');
  void comp.offsetWidth;
  comp.classList.add('is-filled');
  clearTimeout(filledTimer);
  filledTimer = setTimeout(() => comp.classList.remove('is-filled'), 520);
}

function applyExamplePrompt(id, query) {
  if (!$('question')) return;
  const currentText = $('question').value.trim();
  if (!currentText || KNOWN_EXAMPLES.has(currentText)) {
    hideDraftUndo();
    fillQuestionDirect(id, query);
    return;
  }
  pendingExample = { id, query };
  if ($('draft-conflict-text')) {
    $('draft-conflict-text').textContent = '输入框已有编辑内容，要如何填入「' + labels[id] + '」示例？';
  }
  if ($('draft-conflict')) $('draft-conflict').hidden = false;
  if ($('draft-insert')) $('draft-insert').focus();
}

if ($('draft-insert')) {
  $('draft-insert').onclick = () => {
    if (!pendingExample) return;
    const { id, query } = pendingExample;
    const cur = $('question').value.trimEnd();
    hideDraftUndo();
    fillQuestionDirect(id, cur ? cur + '\n' + query : query);
  };
}

if ($('draft-replace')) {
  $('draft-replace').onclick = () => {
    if (!pendingExample) return;
    const { id, query } = pendingExample;
    undoDraftSnapshot = { text: $('question').value, intent: $('intent').value };
    fillQuestionDirect(id, query);
    if ($('draft-undo-bar')) $('draft-undo-bar').hidden = false;
  };
}

if ($('draft-cancel')) {
  $('draft-cancel').onclick = () => {
    hideDraftConflict();
    if ($('question')) $('question').focus();
  };
}

if ($('draft-undo')) {
  $('draft-undo').onclick = () => {
    if (!undoDraftSnapshot) return;
    const { text, intent } = undoDraftSnapshot;
    hideDraftUndo();
    if ([...$('intent').options].some(o => o.value === intent)) {
      $('intent').value = intent;
      updateIntentSelection();
    }
    $('question').value = text;
    syncQuestionUI();
    $('question').focus();
    showToast('已恢复替换前的输入内容');
  };
}

function rememberSession(id) {
  try {
    if (id) sessionStorage.setItem(SESSION_KEY, id);
    else sessionStorage.removeItem(SESSION_KEY);
  } catch {}
}

function rememberedSession() {
  try { return sessionStorage.getItem(SESSION_KEY); } catch { return null; }
}

function renderTurns(turnCount, maxTurns, near) {
  const row = $('turn-row');
  const cells = $('turn-cells');
  const text = $('turn-text');
  if (!row || !cells || !text) return;
  if (!Number.isInteger(turnCount) || !Number.isInteger(maxTurns) || maxTurns <= 0) {
    row.hidden = true;
    return;
  }
  row.hidden = false;
  text.textContent = turnCount + '/' + maxTurns;
  if (maxTurns > 40) {
    cells.hidden = true;
    cells.replaceChildren();
    return;
  }
  cells.hidden = false;
  cells.replaceChildren();
  for (let i = 0; i < maxTurns; i++) {
    const cell = add(cells, 'span', undefined, 'turn-cell');
    if (i < turnCount) {
      cell.classList.add('is-used');
      if (near) cell.classList.add('is-near');
    }
  }
}

function showContext(context) {
  if (!context) return;
  const used = Number(context.used_tokens) || 0;
  const limit = Number(context.limit_tokens) || 16384;
  const percent = Math.min(100, Math.max(0, Math.round(used / limit * 100)));
  const fromUsed = lastUsedTokens === null ? 0 : lastUsedTokens;
  const fromPct = lastUsedTokens === null ? 0 : lastContextPercent;
  lastUsedTokens = used;
  lastContextPercent = percent;

  animateNumeric('context-used', fromUsed, used, value => {
    if ($('context-used')) $('context-used').textContent = Math.round(value).toLocaleString('zh-CN');
  }, 240);

  const bar = $('context-bar');
  const fill = $('budget-fill');
  if (fill) {
    fill.classList.toggle('is-warn', percent >= 75 && percent < 90);
    fill.classList.toggle('is-danger', percent >= 90);
    fill.style.setProperty('--budget-pct', percent + '%');
  }
  animateNumeric('context-bar', fromPct, percent, value => {
    const rounded = Math.round(value);
    if (bar) bar.value = rounded;
    if ($('context-pct')) $('context-pct').textContent = rounded + '%';
  }, 240);

  renderTurns(context.turn_count, context.max_turns, Boolean(context.near_turn_limit));
  if ($('context-method')) {
    $('context-method').textContent = (context.source === 'qwen4_tokenizer_estimate'
      ? 'Qwen4 分词器估算' : '保守字节上界估算') + ' · 含输出与安全余量';
  }

  const warningText = context.message || '';
  if ($('context-warning')) {
    $('context-warning').hidden = !warningText;
    $('context-warning').textContent = warningText;
  }
  const mobileAlert = $('mobile-context-alert');
  if (mobileAlert) {
    mobileAlert.hidden = !warningText;
    mobileAlert.textContent = warningText;
  }
  if ($('budget-details') && (percent >= 75 || context.near_turn_limit || warningText)) {
    $('budget-details').open = true;
  }
}

async function fetchSession(path, body) {
  const response = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw Error('session');
  return response.json();
}

function clearImageSelection() {
  if ($('image')) $('image').value = '';
  if ($('image-name')) $('image-name').textContent = '';
  if ($('imagenote')) $('imagenote').textContent = '';
  if ($('clear-image')) $('clear-image').hidden = true;
  if ($('image-preview')) $('image-preview').hidden = true;
}

function resetComposer() {
  $('intent').value = 'auto';
  updateIntentSelection();
  clearImageSelection();
  hideDraftConflict();
  hideDraftUndo();
}

function syncStageThreadState(hasMsgs) {
  hasConversation = hasMsgs;
  const stage = $('stage');
  if (stage) {
    stage.classList.toggle('has-thread', hasMsgs);
    if (!hasMsgs) stage.classList.remove('is-reviewing');
  }
  if ($('intro')) $('intro').hidden = hasMsgs;
  if ($('route-board') && hasMsgs) {
    delete $('route-board').dataset.preview;
    clearTimeout(routeEntranceTimer);
    routeEntranceTimer = 0;
    routeEntrancePlayed = false;
    $('route-board').classList.remove('is-entering');
  } else if (!hasMsgs && !routeEntrancePlayed) {
    routeEntrancePlayed = true;
    playRouteEntrance();
  }
  syncActionButtons();
}

function renderSession(data) {
  sessionId = data.session_id;
  rememberSession(sessionId);
  contextBlocked = Boolean(data.context && data.context.turn_limit_reached);
  $('thread').replaceChildren();
  const messages = data.messages || [];
  for (const message of messages) {
    add($('thread'), 'div', message.question, 'user');
    const panel = add($('thread'), 'article');
    display(panel, message.result, { question: message.question });
  }
  syncStageThreadState(messages.length > 0);
  resetComposer();
  $('question').value = '';
  syncQuestionUI();
  showContext(data.context);
  if ($('session-state')) {
    $('session-state').textContent = messages.length ? '会话已恢复' : '新会话';
  }
}

async function replaceSession(clear) {
  const path = clear && sessionId ? '/session/clear' : '/session';
  const data = await fetchSession(path, clear && sessionId ? { session_id: sessionId } : {});
  renderSession(data);
}

/* Format Helpers */
function formatPct1(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—';
  return (Number(value) * 100).toFixed(1) + '%';
}

function formatPlainPct1(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—';
  return (Number(value) * 100).toFixed(1);
}

function translateRoad(road) {
  if (!road) return '—';
  if (road === 'synthetic-road-01') return '合成路段';
  return road;
}

function translateShape(shape) {
  if (shape === 'contour') return '轮廓';
  if (shape === 'bbox_proxy') return '外接框代理';
  return shape || '—';
}

function translateSource(source) {
  if (source === 'synthetic') return '合成数据';
  return source || '—';
}

/* Literature Blockquote with Highlight + Collapsible Source Details (F15) */
function renderHighlightedQuote(container, text, queryText = '') {
  const targets = ['不能用于骑行测速', '不能用单帧或稀疏巡检照片代替'];
  const qClean = (queryText || '').trim();
  if (qClean.length >= 2 && !targets.includes(qClean) && text.includes(qClean)) {
    targets.push(qClean);
  }
  let remaining = text;
  while (remaining.length > 0) {
    let bestIdx = -1;
    let bestMatch = '';
    for (const phrase of targets) {
      const idx = remaining.indexOf(phrase);
      if (idx >= 0 && (bestIdx < 0 || idx < bestIdx)) {
        bestIdx = idx;
        bestMatch = phrase;
      }
    }
    if (bestIdx < 0) {
      container.append(document.createTextNode(remaining));
      break;
    }
    if (bestIdx > 0) {
      container.append(document.createTextNode(remaining.slice(0, bestIdx)));
    }
    const mark = add(container, 'mark', bestMatch, 'quote-hit');
    mark.setAttribute('data-hit', 'true');
    remaining = remaining.slice(bestIdx + bestMatch.length);
  }
}

function renderCitationBlock(parent, ref, queryText = '') {
  const quote = add(parent, 'blockquote');
  const head = add(quote, 'p', undefined, 'quote-head');
  const b = add(head, 'b');
  b.append(document.createTextNode('原文摘录 · ' + ref.document + ' · '));
  add(b, 'span', 'PDF 第 ' + ref.page + ' 页', 'quote-page-pill');

  const copyBtn = add(head, 'button', '复制摘录', 'quote-copy');
  copyBtn.type = 'button';
  let copyTimer = null;
  copyBtn.onclick = async () => {
    const text = ref.document + ' · PDF 第 ' + ref.page + ' 页\n' + ref.quote;
    try {
      await navigator.clipboard.writeText(text);
      copyBtn.textContent = '✓ 已复制';
      copyBtn.classList.add('is-copied');
      clearTimeout(copyTimer);
      copyTimer = setTimeout(() => {
        copyBtn.textContent = '复制摘录';
        copyBtn.classList.remove('is-copied');
      }, 1500);
    } catch {
      showToast('无法访问剪贴板，请手动选中复制', 'warn');
    }
  };

  const bodyDiv = add(quote, 'div');
  renderHighlightedQuote(bodyDiv, ref.quote, queryText);

  const metaBar = add(quote, 'p', undefined, 'quote-meta-bar');
  const metaBtn = add(metaBar, 'button', '来源详情', 'quote-meta-toggle');
  metaBtn.type = 'button';
  metaBtn.setAttribute('aria-expanded', 'false');
  const metaDetail = add(quote, 'small', '页内字符 ' + ref.start + ' · SHA-256 ' + String(ref.sha256 || '').slice(0, 12), 'quote-meta-detail');
  metaDetail.hidden = true;
  metaBtn.onclick = () => {
    const open = metaDetail.hidden;
    metaDetail.hidden = !open;
    metaBtn.setAttribute('aria-expanded', String(open));
    metaBtn.textContent = open ? '收起详情' : '来源详情';
  };
}

/* Distress Records Table with Chinese Labels & Expandable Raw Fields (F9) */
function renderDistressCard(parent, data, showSyntheticTag) {
  const card = add(parent, 'div', undefined, 'records-card');
  const head = add(card, 'div', undefined, 'records-head');
  add(head, 'span', data.video ? '视频候选 · ' + data.road.slice(-6).toUpperCase() + ' · ' + data.count + ' 条' :
    translateRoad(data.road) + '（' + (data.road || '—') + '）· 共 ' + (data.count ?? 0) + ' 条记录');
  const rightMeta = add(head, 'div', undefined, 'card-badges');
  add(rightMeta, 'span', '系统未判定严重度', 'records-note');
  if (showSyntheticTag && data.source === 'synthetic') {
    add(rightMeta, 'span', '合成数据', 'synthetic-tag');
  }

  const all = Array.isArray(data.records) ? data.records : [];
  const records = all.slice(0, 6);
  if (!records.length) return;
  const tableWrap = add(card, 'div', undefined, 'records-table-wrap');
  const table = add(tableWrap, 'table', undefined, 'records-table');
  const thead = add(table, 'thead');
  const headRow = add(thead, 'tr');
  for (const col of ['编号', '类型', '形态', '记录等级', '来源']) add(headRow, 'th', col);
  const tbody = add(table, 'tbody');

  for (const rec of records) {
    const tr = add(tbody, 'tr', undefined, 'records-row');
    tr.tabIndex = 0;
    tr.setAttribute('aria-expanded', 'false');
    tr.title = '点击查看原始字段';
    add(tr, 'td', rec.id || '—');
    add(tr, 'td', rec.kind || '未分类');
    add(tr, 'td', translateShape(rec.shape));
    const gradeCell = add(tr, 'td');
    add(gradeCell, 'span', rec.grade || '—', 'grade-tag');
    add(tr, 'td', translateSource(rec.source));

    const rawTr = add(tbody, 'tr', undefined, 'record-raw-row');
    rawTr.hidden = true;
    const rawTd = add(rawTr, 'td');
    rawTd.colSpan = 5;
    const grid = add(rawTd, 'div', undefined, 'record-raw-grid');
    const fields = [
      ['distress_id', rec.id || '—'],
      ['kind', rec.kind || 'null'],
      ['shape', rec.shape || '—'],
      ['grade (原始记录等级)', rec.grade || '—'],
      ['source', rec.source || '—'],
      ['road', data.road || '—'],
      ...(data.video ? [
        ['证据时间', rec.time_s + ' s'],
        ['模型置信度', rec.confidence == null ? '测试标记' : (100 * rec.confidence).toFixed(1) + '%'],
        ['人工复核', {confirmed: '已确认', pending: '待复核'}[rec.review]],
      ] : []),
    ];
    for (const [k, v] of fields) {
      const box = add(grid, 'div');
      add(box, 'span', k + ': ');
      add(box, 'b', String(v));
    }

    const toggleRaw = () => {
      const open = rawTr.hidden;
      rawTr.hidden = !open;
      tr.classList.toggle('is-expanded', open);
      tr.setAttribute('aria-expanded', String(open));
    };
    tr.onclick = toggleRaw;
    tr.addEventListener('keydown', event => {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        toggleRaw();
      }
    });
  }
  if ((data.count ?? all.length) > 6) {
    add(card, 'p', '仅显示前 6 条，完整记录见下方工具明细', 'records-more');
  }
}

/* Cycling 3-Reading Calculator & Bicycle Symbols (Steps 4-5, F5) */
function pickPrimaryCyclingMetric(questionText, metrics) {
  const q = questionText || '';
  if ((/降速|减速|速度/.test(q)) && metrics.slowdown) return 'slowdown';
  if ((/偏移|横向/.test(q)) && metrics.offset) return 'offset';
  if (metrics.crossing) return 'crossing';
  return Object.keys(metrics)[0] || 'crossing';
}

function renderCyclingCard(parent, data, showSyntheticTag, questionText = '') {
  const card = add(parent, 'div', undefined, 'cycling-section');
  const cohort = data.cohort || {};
  const thresholds = data.thresholds || {};
  const offsetM = thresholds.offset_m ?? 0.25;
  const slowdownPct = Math.round((thresholds.slowdown ?? 0.15) * 100);
  const crossingThresh = typeof thresholds.crossing_rate === 'number' ? thresholds.crossing_rate : 0.05;
  const crossingPct = Math.round(crossingThresh * 100);

  const metricSpecs = {
    crossing: { title: '群体越线率', unitNoun: '越线', negNoun: '未越线', rule: '阈值：越线率 ' + crossingPct + '%' },
    slowdown: { title: '速度下降率', unitNoun: '降速', negNoun: '未降速', rule: '判定：降速 ≥ ' + slowdownPct + '%' },
    offset: { title: '横向偏移率', unitNoun: '偏移', negNoun: '未偏移', rule: '判定：|偏移| ≥ ' + offsetM + ' m' },
  };
  const compMap = {
    below: '低于阈值（原始精度）',
    at_or_above: '达到或高于阈值（原始精度）',
    uncertain: '跨阈值不确定（原始精度）',
  };

  let activeKey = pickPrimaryCyclingMetric(questionText, data.metrics);
  let activeScenario = 'known';

  const head = add(card, 'div', undefined, 'cycling-head');
  add(head, 'span', '匿名骑行观测 · 纳入 ' + (cohort.included ?? 0) + ' 人');
  if (showSyntheticTag && data.source === 'synthetic') {
    add(head, 'span', '合成数据', 'synthetic-tag');
  }

  const hero = add(card, 'div', undefined, 'cycling-hero');
  const secondaryWrap = add(card, 'div', undefined, 'cycling-secondary');

  function renderHero() {
    hero.replaceChildren();
    const m = data.metrics[activeKey];
    if (!m) return;
    const spec = metricSpecs[activeKey] || { title: activeKey, unitNoun: '符合', negNoun: '未符合', rule: '' };
    const yes = Number(m.yes ?? 0);
    const no = Number(m.no ?? 0);
    const unknown = Number(m.unknown ?? 0);
    const denom = Number(m.denominator ?? (yes + no));
    const total = yes + no + unknown;

    const kpiRow = add(hero, 'div', undefined, 'cycling-kpi-row');
    add(kpiRow, 'div', spec.title + '（' + spec.rule + '）', 'cycling-kpi-title');
    const valEl = add(kpiRow, 'div', '', 'cycling-kpi-value');

    const formulaEl = add(hero, 'div', '', 'cycling-formula');
    const breakdownEl = add(hero, 'div',
      '纳入 ' + total + ' 人 · 可判定 ' + denom + ' 人（' + spec.unitNoun + ' ' + yes + ' 人，' + spec.negNoun + ' ' + no + ' 人）· 未知 ' + unknown + ' 人',
      'cycling-breakdown'
    );

    const boundsRow = add(hero, 'div', undefined, 'cycling-bounds-row');
    if (unknown === 0) {
      add(boundsRow, 'span', '全体上下界合并：' + formatPct1(m.lower) + '（无未知观测）');
    } else {
      add(boundsRow, 'span', '全体上下界：' + formatPlainPct1(m.lower) + '% – ' + formatPct1(m.upper));
    }
    if (activeKey === 'crossing' && m.threshold_comparison && compMap[m.threshold_comparison]) {
      add(boundsRow, 'span', compMap[m.threshold_comparison], 'cycling-judge-badge');
    }
    if (m.missing_warning) {
      add(boundsRow, 'span', '缺失率偏高', 'cycling-judge-badge');
    }

    let tabsWrap = null;
    if (unknown > 0) {
      tabsWrap = add(hero, 'div', undefined, 'scenario-tabs');
      tabsWrap.setAttribute('role', 'group');
      tabsWrap.setAttribute('aria-label', '显示口径');
      const scenarioDefs = [
        ['known', '仅统计可判定者'],
        ['lower', '假设未知者未' + spec.unitNoun],
        ['upper', '假设未知者' + spec.unitNoun],
      ];
      for (const [id, text] of scenarioDefs) {
        const btn = add(tabsWrap, 'button', text);
        btn.type = 'button';
        btn.dataset.scenario = id;
        btn.setAttribute('aria-pressed', String(id === activeScenario));
        btn.onclick = () => {
          if (activeScenario === id) return;
          activeScenario = id;
          applyScenarioState(true);
        };
      }
    }

    const visualWrap = add(hero, 'div');

    function computeReading() {
      if (activeScenario === 'lower' && total > 0) {
        const rate = typeof m.lower === 'number' ? m.lower : yes / total;
        return { num: yes, den: total, rate, empty: false };
      }
      if (activeScenario === 'upper' && total > 0) {
        const rate = typeof m.upper === 'number' ? m.upper : (yes + unknown) / total;
        return { num: yes + unknown, den: total, rate, empty: false };
      }
      if (denom <= 0) {
        return { num: 0, den: 0, rate: null, empty: true };
      }
      const rate = typeof m.rate === 'number' ? m.rate : yes / denom;
      return { num: yes, den: denom, rate, empty: false };
    }

    function renderVisuals() {
      visualWrap.replaceChildren();
      if (total <= 0) return;
      if (total <= 12) {
        const grid = add(visualWrap, 'div', undefined, 'bike-grid');
        grid.setAttribute('aria-label', '共 ' + total + ' 辆骑行观测符号');
        for (let i = 0; i < yes; i++) {
          const u = add(grid, 'div', undefined, 'bike-unit is-yes');
          u.append(makeSvgIcon('bike', 22));
          add(u, 'span', spec.unitNoun);
        }
        for (let i = 0; i < no; i++) {
          const u = add(grid, 'div', undefined, 'bike-unit is-no');
          u.append(makeSvgIcon('bike', 22));
          add(u, 'span', spec.negNoun);
        }
        for (let i = 0; i < unknown; i++) {
          const cls = activeScenario === 'lower' ? 'bike-unit is-assumed-no'
            : activeScenario === 'upper' ? 'bike-unit is-assumed-yes'
            : 'bike-unit is-unknown';
          const lbl = activeScenario === 'lower' ? '假设未' + spec.unitNoun
            : activeScenario === 'upper' ? '假设' + spec.unitNoun
            : '未知';
          const u = add(grid, 'div', undefined, cls);
          u.append(makeSvgIcon('bike', 22));
          add(u, 'span', lbl);
        }
        add(visualWrap, 'p', '图形仅表达汇总人数，不对应具体个人。', 'bike-caption');
      } else {
        const bar = add(visualWrap, 'div', undefined, 'prop-bar');
        const segs = [
          ['is-yes', yes, spec.unitNoun + ' ' + yes],
          ['is-no', no, spec.negNoun + ' ' + no],
          ['is-unknown', unknown, '未知 ' + unknown],
        ];
        for (const [cls, count, label] of segs) {
          if (count <= 0) continue;
          const seg = add(bar, 'div', label, 'prop-seg ' + cls);
          seg.style.width = ((count / total) * 100).toFixed(2) + '%';
        }
        add(visualWrap, 'p', '按汇总人数比例分段，不对应具体个人。', 'bike-caption');
      }
    }

    let lastDisplayedRate = null;
    function applyScenarioState(animate) {
      if (tabsWrap) {
        for (const btn of tabsWrap.querySelectorAll('button')) {
          btn.setAttribute('aria-pressed', String(btn.dataset.scenario === activeScenario));
        }
      }
      const r = computeReading();
      if (r.empty) {
        valEl.classList.add('is-empty-rate');
        valEl.textContent = '暂无可判定记录';
        formulaEl.textContent = '暂无可判定记录（当前可判定人数为 0，不能显示为 0%）';
        lastDisplayedRate = null;
      } else {
        valEl.classList.remove('is-empty-rate');
        formulaEl.textContent = '算式：' + r.num + ' ÷ ' + r.den + ' = ' + formatPct1(r.rate);
        if (animate && lastDisplayedRate !== null && !prefersReducedMotion()) {
          const from = lastDisplayedRate;
          const to = r.rate;
          animateNumeric('cycling-kpi-' + (++animSeq), from, to, v => {
            valEl.textContent = formatPct1(v);
          }, 180);
        } else {
          valEl.textContent = formatPct1(r.rate);
        }
        lastDisplayedRate = r.rate;
      }
      renderVisuals();
    }

    applyScenarioState(false);
    void breakdownEl;
  }

  function renderSecondary() {
    secondaryWrap.replaceChildren();
    for (const key of ['crossing', 'slowdown', 'offset']) {
      if (key === activeKey || !data.metrics[key]) continue;
      const m = data.metrics[key];
      const spec = metricSpecs[key];
      const btn = add(secondaryWrap, 'button', undefined, 'metric-row-btn');
      btn.type = 'button';
      const left = add(btn, 'div');
      add(left, 'span', spec.title, 'metric-row-title');
      add(left, 'span', spec.rule, 'metric-row-rule');
      const right = add(btn, 'div', undefined, 'metric-row-right');
      add(right, 'span', m.denominator > 0 ? formatPct1(m.rate) : '暂无可判定记录', 'metric-row-rate');
      add(right, 'span', '可判定 ' + (m.denominator ?? 0) + ' · 未知 ' + (m.unknown ?? 0), 'metric-row-counts');
      btn.onclick = () => {
        activeKey = key;
        activeScenario = 'known';
        renderHero();
        renderSecondary();
      };
    }
  }

  renderHero();
  renderSecondary();
}

/* Inline Answer Linker (Preserves exact .answer.textContent === result.answer) */
function renderLinkedAnswer(answerEl, text, events, onSelectEvent) {
  answerEl.replaceChildren();
  if (!text) return;
  if (!events || !events.length) {
    answerEl.textContent = text;
    return;
  }

  const lines = text.split('\n');
  lines.forEach((line, lineIdx) => {
    if (lineIdx > 0) answerEl.append(document.createTextNode('\n'));
    const refMatch = /^\[(\d+)\]\s*(.*)$/.exec(line);
    if (refMatch) {
      const idx = Number(refMatch[1]) - 1;
      const ev = events[idx];
      if (ev) {
        const refTag = add(answerEl, 'button', '[' + refMatch[1] + ']', 'inline-ref');
        refTag.type = 'button';
        refTag.dataset.eventIndex = String(idx);
        refTag.dataset.tool = ev.tool;
        refTag.onclick = () => onSelectEvent(idx, refTag);
        answerEl.append(document.createTextNode(' '));

        const bodyText = refMatch[2];
        const phraseMatch = ev.tool === 'cycling'
          ? /(越线可判定 \d+ 人，未知 \d+ 人，越线率 [^。]+|可判定 \d+ 人[，,]?\s*越线 \d+ 人)/.exec(bodyText)
          : ev.tool === 'distress'
            ? /(含 \d+ 条病害记录)/.exec(bodyText)
            : /(原文摘录 \d+ 段)/.exec(bodyText);

        if (phraseMatch) {
          const pos = phraseMatch.index;
          if (pos > 0) answerEl.append(document.createTextNode(bodyText.slice(0, pos)));
          const phraseBtn = add(answerEl, 'button', phraseMatch[1], 'inline-ref');
          phraseBtn.type = 'button';
          phraseBtn.dataset.eventIndex = String(idx);
          phraseBtn.dataset.tool = ev.tool;
          phraseBtn.onclick = () => onSelectEvent(idx, phraseBtn);
          const rest = bodyText.slice(pos + phraseMatch[1].length);
          if (rest) answerEl.append(document.createTextNode(rest));
        } else {
          answerEl.append(document.createTextNode(bodyText));
        }
        return;
      }
    }

    // Single-tool answer sentence linking when events has a matching tool
    if (events.length === 1 && events[0].status === 'ok') {
      const ev = events[0];
      const phraseMatch = ev.tool === 'cycling'
        ? /(越线可判定 \d+ 人，未知 \d+ 人，越线率 [^。]+|可判定 \d+ 人[，,]?\s*越线 \d+ 人)/.exec(line)
        : ev.tool === 'distress'
          ? /(含 \d+ 条病害记录)/.exec(line)
          : null;
      if (phraseMatch) {
        const pos = phraseMatch.index;
        if (pos > 0) answerEl.append(document.createTextNode(line.slice(0, pos)));
        const phraseBtn = add(answerEl, 'button', phraseMatch[1], 'inline-ref');
        phraseBtn.type = 'button';
        phraseBtn.dataset.eventIndex = '0';
        phraseBtn.dataset.tool = ev.tool;
        phraseBtn.onclick = () => onSelectEvent(0, phraseBtn);
        const rest = line.slice(pos + phraseMatch[1].length);
        if (rest) answerEl.append(document.createTextNode(rest));
        return;
      }
    }

    answerEl.append(document.createTextNode(line));
  });
}

function buildBranchSummaryLabel(ev) {
  if (!ev) return '';
  if (ev.status === 'no_evidence') return '未引用';
  if (ev.status === 'unavailable') return '资料不足';
  if (ev.status === 'error') return '执行失败';
  if (ev.status === 'not_implemented') return '未实现';
  if (ev.tool === 'distress') return (ev.data?.count ?? 0) + ' 条';
  if (ev.tool === 'cycling') return (ev.data?.cohort?.included ?? 0) + ' 人';
  if (ev.tool === 'knowledge') return (ev.data?.citations?.length ?? 0) + ' 段';
  return '完成';
}

/* Main Result Card Renderer */
function display(panel, result, meta = {}) {
  panel.replaceChildren();
  panel.className = 'is-settled';
  const service = mock ? '模拟' : vision ? 'Qwen4' : '模型';
  if (result.routing === 'model') {
    $('model').textContent = service + ' · 上次成功';
    $('model').dataset.state = 'ok';
  }
  if (result.routing === 'rejected') {
    $('model').textContent = service + ' · 返回无效';
    $('model').dataset.state = 'error';
  }
  if (result.routing === 'model_unavailable') {
    $('model').textContent = service + ' · 上次失败';
    $('model').dataset.state = 'error';
  }

  const general = result.general_explanation;
  const heading = general ? '通用解释' : result.intent === 'chat' ? '通用对话' : result.routing === 'clarify' ? '需要确认' :
    result.intent === 'image_observation' ? (result.status === 'ok' ? '图片观察' : '图片观察未完成') : states[result.status];

  let headState = 'ok';
  if (general || result.routing === 'clarify') headState = 'warn';
  else if (result.status === 'not_implemented') headState = 'planned';
  else if (result.status === 'error') headState = 'error';
  else if (result.status === 'no_evidence' || result.status === 'unavailable'
      || (result.intent === 'image_observation' && result.status !== 'ok')) headState = 'empty';

  const head = add(panel, 'div', undefined, 'card-head');
  head.dataset.state = headState;
  const titleGroup = add(head, 'div', undefined, 'card-title-group');
  const avatar = add(titleGroup, 'span', undefined, 'card-avatar');
  avatar.append(makeSvgIcon('logo', 16));
  add(titleGroup, 'span', undefined, 'status-dot').setAttribute('aria-hidden', 'true');
  add(titleGroup, 'strong', heading);

  const badges = add(head, 'div', undefined, 'card-badges');
  const showHeadSynthetic = isDemo && result.intent !== 'image_observation';
  if (showHeadSynthetic) {
    add(badges, 'span', '合成数据', 'synthetic-tag');
  }
  if (result.intent === 'image_observation') {
    add(badges, 'span', '图片观察 · 不是检测或量测', 'observation');
  }

  const events = result.events || [];
  const isDraftOrMulti = result.intent === 'draft' || events.length > 1;

  // Compact Result Route Ribbon preserving relative 3->1 positions
  let routeBranchButtons = [];
  if (events.length > 0 && (result.plan?.length || events.length > 1)) {
    const ribbon = add(panel, 'div', undefined, 'result-route');
    const branchesWrap = add(ribbon, 'div', undefined, 'result-route-branches');
    const branchEvents = events
      .map((ev, idx) => ({ ev, idx }))
      .filter(({ ev }) => ev.tool !== 'draft');
    const shownBranches = branchEvents.length ? branchEvents : events.map((ev, idx) => ({ ev, idx }));

    for (const { ev, idx } of shownBranches) {
      const bBtn = add(branchesWrap, 'button', undefined, 'result-route-node');
      bBtn.type = 'button';
      bBtn.dataset.tool = ev.tool;
      bBtn.dataset.status = ev.status;
      bBtn.dataset.eventIndex = String(idx);
      add(bBtn, 'span', labels[ev.tool] || ev.tool);
      add(bBtn, 'span', buildBranchSummaryLabel(ev), 'result-route-badge');
      routeBranchButtons.push(bBtn);
    }

    const hub = add(ribbon, 'div', undefined, 'result-route-hub');
    hub.setAttribute('aria-hidden', 'true');
    const bikeCircle = add(hub, 'span', undefined, 'result-route-bike');
    bikeCircle.append(makeSvgIcon('bike', 16));
    add(hub, 'span', result.intent === 'draft' ? '核查草稿' : (labels[result.intent] || '结果'), 'result-route-terminal');
  }

  if (result.routing === 'context') add(panel, 'small', '复用本会话上次任务，本次未请求模型', 'routing-note');
  if (result.routing === 'followup') add(panel, 'small', '承接上一轮通用解释；使用本会话可复用的上下文，不带引用或记录', 'routing-note');
  if (result.routing === 'model_unavailable' && result.intent !== 'image_observation') {
    add(panel, 'div', '模型不可用，已回退到本地文献检索。', 'inline-error');
  }
  if (general) {
    const banner = add(panel, 'div', undefined, 'general-banner');
    add(banner, 'span', general.label, 'general-label');
    add(banner, 'span', general.disclaimer, 'general-disclaimer');
  }

  // Draft Summary Callout (Step 3)
  if (!result.history_only && result.intent === 'draft' && events.length) {
    const okNames = events.filter(e => e.tool !== 'draft' && e.status === 'ok').map(e => labels[e.tool] || e.tool);
    const missingNames = events.filter(e => e.tool !== 'draft' && e.status !== 'ok').map(e => labels[e.tool] || e.tool);
    const summaryText = missingNames.length
      ? `已找到${okNames.join('、') || '部分资料'}，${missingNames.join('、')}依据不足，需人工复核。`
      : `已汇总${okNames.join('、')}证据，供人工复核。`;
    const statusBar = add(panel, 'div', undefined, 'draft-status-bar' + (missingNames.length ? ' has-gap' : ''));
    add(statusBar, 'span', summaryText, 'draft-status-main');
    add(statusBar, 'span', '各项证据的关联尚未验证', 'draft-status-caution');
  }

  // Shell holding Answer (+ inline single-tool evidence) and Side/Inline Evidence Inspector
  const shell = add(panel, 'div', undefined, 'result-shell');
  const mainCol = add(shell, 'div', undefined, 'result-main');
  const answerEl = add(mainCol, 'div', undefined, 'answer');

  const inspector = add(shell, 'aside', undefined, 'evidence-inspector');
  inspector.setAttribute('aria-label', '证据回查面板');
  inspector.hidden = true;

  let activeReturnState = null;

  function renderInspectorForEvent(idx, triggerEl) {
    const ev = events[idx];
    if (!ev) return;

    const scrollEl = $('stage-scroll');
    const savedScrollTop = scrollEl ? scrollEl.scrollTop : 0;
    activeReturnState = { triggerEl, scrollTop: savedScrollTop, eventIndex: idx };

    for (const refBtn of answerEl.querySelectorAll('.inline-ref')) {
      refBtn.classList.toggle('is-active', Number(refBtn.dataset.eventIndex) === idx);
    }
    for (const bBtn of routeBranchButtons) {
      bBtn.classList.toggle('is-lit', Number(bBtn.dataset.eventIndex) === idx);
    }

    shell.classList.add('has-inspector');
    if ($('stage')) $('stage').classList.add('is-reviewing');
    inspector.hidden = false;
    inspector.replaceChildren();

    const iHead = add(inspector, 'div', undefined, 'inspector-head');
    const iTitle = add(iHead, 'h3', '[' + (idx + 1) + '] ' + (labels[ev.tool] || ev.tool) + ' · 证据回查', 'inspector-title');
    iTitle.tabIndex = -1;
    const iActions = add(iHead, 'div', undefined, 'inspector-actions');
    const returnBtn = add(iActions, 'button', '在草稿中定位', 'btn-return-ref');
    returnBtn.type = 'button';
    const closeBtn = add(iActions, 'button', '收起', 'btn-close-inspector');
    closeBtn.type = 'button';

    const returnToDraft = () => {
      const state = activeReturnState;
      for (const refBtn of answerEl.querySelectorAll('.inline-ref')) refBtn.classList.remove('is-active');
      for (const bBtn of routeBranchButtons) bBtn.classList.remove('is-lit');
      if (state) {
        if (scrollEl) scrollEl.scrollTop = state.scrollTop;
        if (state.triggerEl && state.triggerEl.isConnected) {
          state.triggerEl.scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'center' });
          state.triggerEl.focus();
          if (state.triggerEl.classList.contains('inline-ref')) {
            state.triggerEl.classList.remove('is-returned');
            void state.triggerEl.offsetWidth;
            state.triggerEl.classList.add('is-returned');
          }
        }
      }
      inspector.hidden = true;
      shell.classList.remove('has-inspector');
      if ($('stage') && !$('thread').querySelector('.evidence-inspector:not([hidden])')) {
        $('stage').classList.remove('is-reviewing');
      }
      activeReturnState = null;
    };

    returnBtn.onclick = returnToDraft;
    closeBtn.onclick = returnToDraft;

    const iBody = add(inspector, 'div', undefined, 'inspector-body');
    if (ev.tool === 'cycling' && ev.status === 'ok' && ev.data && ev.data.metrics) {
      renderCyclingCard(iBody, ev.data, !showHeadSynthetic, meta.question || '');
    } else if (ev.tool === 'distress' && ev.status === 'ok' && ev.data) {
      renderDistressCard(iBody, ev.data, !showHeadSynthetic);
    } else if (ev.tool === 'knowledge' && ev.status === 'ok' && ev.data) {
      for (const ref of ev.data.citations || []) {
        renderCitationBlock(iBody, ref, meta.question || '');
      }
    } else if (ev.status === 'no_evidence') {
      const box = add(iBody, 'div', undefined, 'unreferenced-box');
      add(box, 'span', ev.tool === 'knowledge' ? '文献检索未确认直接依据，未引用原文。' : '当前无足够证据，未引用记录。');
      const retryKw = add(box, 'button', '换关键词再检索', 'btn-inline');
      retryKw.type = 'button';
      retryKw.onclick = () => {
        $('intent').value = ev.tool;
        updateIntentSelection();
        $('question').focus();
      };
    } else {
      add(iBody, 'p', '状态：' + (states[ev.status] || ev.status), 'note-line');
    }

    inspector.classList.remove('is-flashing');
    void inspector.offsetWidth;
    inspector.classList.add('is-flashing');
    returnBtn.focus({ preventScroll: true });
  }

  inspector.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !inspector.hidden) {
      event.stopPropagation();
      const btn = inspector.querySelector('.btn-return-ref');
      if (btn) btn.click();
    }
  });

  for (const bBtn of routeBranchButtons) {
    bBtn.onclick = () => {
      const idx = Number(bBtn.dataset.eventIndex);
      renderInspectorForEvent(idx, bBtn);
    };
  }

  renderLinkedAnswer(answerEl, result.answer, events, renderInspectorForEvent);

  if (result.history_only) {
    const hBox = add(mainCol, 'div', undefined, 'history-missing-box');
    add(hBox, 'span', '本轮证据未保存：历史会话仅恢复短问答，原文摘录、记录、统计图表和图片未随会话存储。');
    if (meta.question) {
      const reRunBtn = add(hBox, 'button', '重新检索', 'btn-inline btn-inline-accent');
      reRunBtn.type = 'button';
      reRunBtn.onclick = () => {
        submitRequest({
          question: meta.question,
          dataset: $('dataset').value || null,
          intent: result.intent && [...$('intent').options].some(o => o.value === result.intent) ? result.intent : 'auto',
          hadImage: false,
          imagePayload: null,
          displayNotice: '',
        });
      };
    }
  } else {
    // Primary visual evidence rendered immediately when single-tool OR no_evidence notice
    const evidenceWrap = add(mainCol, 'div', undefined, 'result-evidence-section');
    let hasDirectEvidence = false;

    if (!isDraftOrMulti) {
      events.forEach(({ tool, status, data }) => {
        if (tool === 'knowledge' && status === 'ok') {
          hasDirectEvidence = true;
          for (const ref of data.citations || []) {
            renderCitationBlock(evidenceWrap, ref, meta.question || '');
          }
        } else if (tool === 'cycling' && status === 'ok' && data && data.metrics) {
          hasDirectEvidence = true;
          renderCyclingCard(evidenceWrap, data, showHeadSynthetic, meta.question || '');
        } else if (tool === 'distress' && status === 'ok' && data) {
          hasDirectEvidence = true;
          renderDistressCard(evidenceWrap, data, showHeadSynthetic);
        } else if (status === 'no_evidence') {
          hasDirectEvidence = true;
          const uBox = add(evidenceWrap, 'div', undefined, 'unreferenced-box');
          add(uBox, 'span', '未检索到足够依据，未引用原文。');
          const kwBtn = add(uBox, 'button', '换关键词再检索', 'btn-inline');
          kwBtn.type = 'button';
          kwBtn.onclick = () => {
            $('intent').value = tool;
            updateIntentSelection();
            $('question').focus();
          };
        }
      });
    } else if (events.some(e => e.tool === 'knowledge' && e.status === 'no_evidence')) {
      hasDirectEvidence = true;
      const uBox = add(evidenceWrap, 'div', undefined, 'unreferenced-box');
      add(uBox, 'span', '文献支线未引用：未找到足够匹配的原文依据。');
      const kwBtn = add(uBox, 'button', '单独检索文献', 'btn-inline');
      kwBtn.type = 'button';
      kwBtn.onclick = () => {
        $('intent').value = 'knowledge';
        updateIntentSelection();
        $('question').focus();
      };
    }

    if (!hasDirectEvidence) evidenceWrap.remove();
  }

  // Raw JSON Tool Details (1 <details> per event at bottom, folded cleanly)
  if (events.length) {
    const detailsWrap = add(panel, 'div', undefined, 'tool-details-wrap');
    events.forEach(({ tool, status, data }, i) => {
      const event = add(detailsWrap, 'details');
      const summary = add(event, 'summary', undefined, status === 'ok' ? '' : 'error');
      add(summary, 'span', undefined, 'summary-dot').setAttribute('aria-hidden', 'true');
      add(summary, 'span', '[' + (i + 1) + '] ' + (labels[tool] || tool) + ' · ' + (states[status] || status));
      if (!result.history_only) {
        const jsonText = JSON.stringify(data, null, 2);
        const bar = add(event, 'div', undefined, 'json-bar');
        add(bar, 'span', '原始工具输出 JSON');
        const copyJsonBtn = add(bar, 'button', '复制 JSON', 'json-copy');
        copyJsonBtn.type = 'button';
        copyJsonBtn.onclick = async () => {
          try {
            await navigator.clipboard.writeText(jsonText);
            copyJsonBtn.textContent = '✓ 已复制';
            setTimeout(() => { copyJsonBtn.textContent = '复制 JSON'; }, 1500);
          } catch {
            showToast('无法访问剪贴板', 'warn');
          }
        };
        add(event, 'pre', jsonText);
      }
    });
  }
}

/* Core Submit & Safe Retry Bound to Original Snapshot (F2, F11) */
async function submitRequest(req) {
  if (!req || !req.question || !sessionId) return;
  dismissAllToasts();
  hideDraftConflict();
  hideDraftUndo();

  const payload = {
    question: req.question,
    dataset: req.dataset || null,
    intent: req.intent,
    session_id: sessionId,
  };
  if (req.imagePayload) payload.image = req.imagePayload;

  const controller = new AbortController();
  isBusy = true;
  if ($('cancel')) {
    $('cancel').hidden = false;
    $('cancel').onclick = () => controller.abort();
  }
  if ($('send')) $('send').hidden = true;
  setInputsDisabled(true);
  syncActionButtons(true);
  syncStageThreadState(true);

  add($('thread'), 'div', req.question + (req.displayNotice || ''), 'user');
  const panel = add($('thread'), 'article', '正在核对…', 'is-pending');
  panel.scrollIntoView({ block: 'start' });

  let elapsedTimer = null;
  const startMs = Date.now();
  if ($('elapsed')) {
    $('elapsed').hidden = true;
    $('elapsed').textContent = '';
    elapsedTimer = setInterval(() => {
      const sec = Math.floor((Date.now() - startMs) / 1000);
      if (sec >= 1) {
        $('elapsed').hidden = false;
        $('elapsed').textContent = '已等待 ' + sec + ' s';
      }
    }, 500);
  }

  try {
    const response = await fetch('/ask', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(125000)]),
    });
    let body = null;
    try { body = await response.json(); } catch {}
    controller.signal.throwIfAborted();
    if (!response.ok) {
      const error = Error(body && body.error || '');
      error.payload = body || {};
      throw error;
    }
    if (!body) throw Error('bad_response');
    display(panel, body, { question: req.question });
    if (body.session_id) {
      sessionId = body.session_id;
      rememberSession(sessionId);
    }
    showContext(body.context);
    contextBlocked = Boolean(body.context && body.context.turn_limit_reached);
    if ($('session-state')) $('session-state').textContent = '会话已连接';
  } catch (error) {
    const body = error && error.payload || {};
    if (error && error.message === 'session_expired') {
      rememberSession(null);
      sessionId = null;
      try {
        await replaceSession(false);
        if ($('session-state')) $('session-state').textContent = '会话已过期 · 新会话';
        if (!$('question').value.trim()) {
          $('question').value = req.question;
          syncQuestionUI();
        }
        showToast('原会话已过期，已新建空白会话', 'warn');
      } catch {}
      return;
    }
    if (body.context) showContext(body.context);
    if (error && (error.message === 'context_limit' || error.message === 'session_limit')) {
      contextBlocked = true;
      if (body.message) {
        if ($('context-warning')) {
          $('context-warning').hidden = false;
          $('context-warning').textContent = body.message;
        }
        if ($('mobile-context-alert')) {
          $('mobile-context-alert').hidden = false;
          $('mobile-context-alert').textContent = body.message;
        }
        if ($('budget-details')) $('budget-details').open = true;
      }
      showToast('已触及会话预算上限，请新建会话', 'warn');
    }

    const detail = {
      image_unavailable: '未启用 Qwen4 视觉模式。',
      image_requires_auto: '图片仅支持自动识别或图片观察。',
      invalid_turn: '图片或输入不符合类型、大小或尺寸限制。',
      context_limit: '会话上下文超出预算上限，本轮未发送给模型。请点「新会话」开始新对话。',
      session_limit: body.message || '会话轮数或内存已达上限，请点「新会话」开始新对话。',
    }[error && error.message];
    const msg = controller.signal.aborted
      ? '已取消等待，本机任务可能仍在运行。'
      : '请求未完成，' + (detail || '请检查输入和本地服务后重试。');

    panel.replaceChildren();
    panel.className = 'error';
    const row = add(panel, 'div', undefined, 'error-row');
    add(row, 'span', msg);

    if (!contextBlocked && error?.message !== 'context_limit' && error?.message !== 'session_limit') {
      const retryBtn = add(row, 'button', '重试原请求', 'btn-retry');
      retryBtn.type = 'button';
      retryBtn.onclick = () => {
        if (req.hadImage) {
          showToast('原请求包含图片，请重新附图片后再发送', 'warn');
          if ($('imagebox') && !$('imagebox').hidden) {
            const trigger = $('imagebox').querySelector('.file-trigger');
            if (trigger) trigger.focus();
          }
          return;
        }
        submitRequest({
          question: req.question,
          dataset: req.dataset,
          intent: req.intent,
          hadImage: false,
          imagePayload: null,
          displayNotice: '',
        });
      };
    }

    if (!$('question').value.trim()) {
      $('question').value = req.question;
      syncQuestionUI();
    }
  } finally {
    clearInterval(elapsedTimer);
    isBusy = false;
    if ($('elapsed')) {
      $('elapsed').hidden = true;
      $('elapsed').textContent = '';
    }
    setInputsDisabled(false);
    if ($('cancel')) $('cancel').hidden = true;
    if ($('send')) $('send').hidden = false;
    syncActionButtons(false);
    syncQuestionUI();
    panel.scrollIntoView({ block: 'nearest' });
  }
}

$('composer').onsubmit = async event => {
  event.preventDefault();
  const question = $('question').value.trim();
  if (!question || $('send').disabled || !sessionId) return;
  const dataset = $('dataset').value || null;
  const intent = $('intent').value;
  const file = vision ? $('image').files[0] : null;
  let imagePayload = null;
  let displayNotice = '';

  if (file) {
    if (!IMAGE_TYPES.includes(file.type) || !file.size || file.size > IMAGE_MAX_BYTES) {
      if ($('image-preview')) $('image-preview').hidden = false;
      if ($('image-name')) $('image-name').textContent = '图片未附带';
      $('imagenote').textContent = '图片不支持或超过 4 MiB。';
      showToast('图片格式不支持或超过 4 MiB', 'warn');
      return;
    }
    try {
      imagePayload = { media_type: file.type, data: await readImage(file) };
    } catch {
      if ($('image-preview')) $('image-preview').hidden = false;
      if ($('image-name')) $('image-name').textContent = '读取失败';
      $('imagenote').textContent = '无法读取图片，请重试。';
      showToast('无法读取图片，请重试', 'error');
      return;
    }
    displayNotice = ' [附图片: ' + file.name + ']';
  }
  clearImageSelection();
  $('question').value = '';
  syncQuestionUI();

  await submitRequest({
    question,
    dataset,
    intent,
    hadImage: Boolean(file),
    imagePayload,
    displayNotice,
  });
};

function readImage(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const value = String(reader.result || '');
      const comma = value.indexOf(',');
      if (comma < 0) reject(Error());
      else resolve(value.slice(comma + 1));
    };
    reader.onerror = () => reject(Error());
    reader.readAsDataURL(file);
  });
}

$('image').onchange = () => {
  const file = $('image').files[0];
  $('imagenote').textContent = '';
  if (file && (!IMAGE_TYPES.includes(file.type) || !file.size || file.size > IMAGE_MAX_BYTES)) {
    $('image').value = '';
    if ($('image-preview')) $('image-preview').hidden = false;
    if ($('image-name')) $('image-name').textContent = '图片未附带';
    $('imagenote').textContent = '图片不支持或超过 4 MiB。';
    if ($('clear-image')) $('clear-image').hidden = false;
    showToast('图片不支持或超过 4 MiB', 'warn');
  } else if (file) {
    if ($('image-preview')) $('image-preview').hidden = false;
    if ($('image-name')) $('image-name').textContent = file.name;
    $('imagenote').textContent = file.name + ' · ' + Math.ceil(file.size / 1024) + ' KiB';
    if ($('clear-image')) $('clear-image').hidden = false;
    showToast('已附加图片：' + file.name);
  } else {
    clearImageSelection();
  }
};

if ($('clear-image')) {
  $('clear-image').onclick = () => {
    clearImageSelection();
    showToast('已移除附加图片');
  };
}

$('question').addEventListener('input', () => {
  if (undoDraftSnapshot && $('question').value !== ROUTE_EXAMPLES[pendingExample?.id]) {
    hideDraftUndo();
  }
  syncQuestionUI();
});
$('question').addEventListener('focus', syncQuestionUI);
$('question').addEventListener('blur', syncQuestionUI);
$('question').addEventListener('compositionend', event => {
  lastCompositionEndAt = event.timeStamp;
});
$('question').addEventListener('keydown', event => {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault();
    if (event.isComposing || event.keyCode === 229
        || (lastCompositionEndAt !== null && Math.abs(event.timeStamp - lastCompositionEndAt) < 50)) {
      return;
    }
    $('composer').requestSubmit();
  }
});

/* Unified Clear Confirmation Modal (F1) */
function requestClearConversation() {
  if (!hasConversation || isBusy) return;
  const dialog = $('confirm-clear-dialog');
  if (!dialog) {
    newConversation(true);
    return;
  }
  const turnCount = $('thread')?.querySelectorAll('.user').length || 0;
  if ($('confirm-clear-desc')) {
    $('confirm-clear-desc').textContent =
      '当前会话共 ' + turnCount + ' 轮问答。清空后将删除这些对话与会话记忆并新建空白会话；本机授权资料与数据集不受影响。';
  }
  dialog.returnValue = '';
  dialog.showModal();
}

if ($('confirm-clear-dialog')) {
  $('confirm-clear-dialog').addEventListener('close', () => {
    const val = $('confirm-clear-dialog').returnValue;
    $('confirm-clear-dialog').returnValue = '';
    if (val === 'confirm') {
      newConversation(true);
    }
  });
}

async function newConversation(clear) {
  isBusy = true;
  syncActionButtons(true);
  try {
    await replaceSession(clear);
    if ($('session-state')) {
      $('session-state').textContent = clear ? '已清空 · 新会话' : '新会话';
    }
    showToast(clear ? '已清空对话并建立新会话' : '已新建独立会话');
  } catch {
    showToast('新会话创建失败，请刷新页面后重试', 'error');
  } finally {
    isBusy = false;
    syncActionButtons(false);
  }
}

/* Segmented Radiogroup Keyboard + Mobile Task Menu + Stage Width Observer */
if ($('intent-tabs')) {
  $('intent-tabs').addEventListener('keydown', event => {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    const buttons = [...$('intent-tabs').querySelectorAll('button:not(:disabled)')];
    if (!buttons.length) return;
    const idx = buttons.indexOf(document.activeElement);
    if (idx < 0) return;
    event.preventDefault();
    const next = buttons[(idx + (event.key === 'ArrowRight' ? 1 : -1) + buttons.length) % buttons.length];
    $('intent').value = next.dataset.value;
    updateIntentSelection();
    next.focus();
  });
  $('intent-tabs').addEventListener('scroll', updateSegOverflow, { passive: true });
  if (typeof ResizeObserver === 'function') {
    new ResizeObserver(() => {
      positionSegThumb(true);
      updateSegOverflow();
    }).observe($('intent-tabs'));
  }
}

if ($('mobile-intent-btn') && $('mobile-intent-menu')) {
  $('mobile-intent-btn').onclick = event => {
    event.stopPropagation();
    const menu = $('mobile-intent-menu');
    const opening = menu.hidden;
    menu.hidden = !opening;
    $('mobile-intent-btn').setAttribute('aria-expanded', String(opening));
    if (opening) {
      const checked = menu.querySelector('button[aria-checked="true"]') || menu.querySelector('button');
      if (checked) checked.focus();
    }
  };
  $('mobile-intent-menu').addEventListener('keydown', event => {
    if (event.key === 'Escape') {
      closeMobileIntentMenu();
      $('mobile-intent-btn').focus();
      return;
    }
    if (event.key === 'ArrowLeft' || event.key === 'ArrowRight' || event.key === 'ArrowUp' || event.key === 'ArrowDown') {
      const buttons = [...$('mobile-intent-menu').querySelectorAll('button:not(:disabled)')];
      if (!buttons.length) return;
      const idx = buttons.indexOf(document.activeElement);
      if (idx < 0) return;
      event.preventDefault();
      const step = (event.key === 'ArrowRight' || event.key === 'ArrowDown') ? 1 : -1;
      const next = buttons[(idx + step + buttons.length) % buttons.length];
      $('intent').value = next.dataset.value;
      updateIntentSelection();
      next.focus();
    }
  });
  document.addEventListener('click', event => {
    const wrap = $('mobile-intent-wrap');
    if (wrap && !wrap.contains(event.target)) closeMobileIntentMenu();
  });
}

if ($('stage') && typeof ResizeObserver === 'function') {
  new ResizeObserver(() => {
    const w = $('stage').clientWidth;
    $('stage').classList.toggle('can-split-review', w >= 1000);
  }).observe($('stage'));
}

if ($('dataset')) {
  $('dataset').onchange = () => {
    syncDatasetIndicators();
    const text = $('dataset').selectedOptions[0]?.textContent || '不使用数据集';
    showToast('已切换数据集：' + text);
  };
}

/* Resizable Sidebar */
function applySidebarWidth(width, persist = true) {
  const clamped = Math.min(SIDEBAR_MAX, Math.max(SIDEBAR_MIN, Math.round(width)));
  document.documentElement.style.setProperty('--sidebar-w', clamped + 'px');
  if ($('sidebar-resizer')) $('sidebar-resizer').setAttribute('aria-valuenow', String(clamped));
  if (persist) {
    try { localStorage.setItem(SIDEBAR_KEY, String(clamped)); } catch {}
  }
  return clamped;
}

try {
  const savedWidth = Number(localStorage.getItem(SIDEBAR_KEY));
  if (Number.isFinite(savedWidth) && savedWidth >= SIDEBAR_MIN && savedWidth <= SIDEBAR_MAX) {
    applySidebarWidth(savedWidth, false);
  }
} catch {}

if ($('sidebar-resizer')) {
  const resizer = $('sidebar-resizer');
  resizer.addEventListener('pointerdown', event => {
    if (mobileMq.matches || event.button !== 0) return;
    event.preventDefault();
    resizer.setPointerCapture(event.pointerId);
    document.body.classList.add('is-resizing');
    const sidebarLeft = $('sidebar').getBoundingClientRect().left;
    const onMove = moveEvent => applySidebarWidth(moveEvent.clientX - sidebarLeft, false);
    const onUp = upEvent => {
      resizer.removeEventListener('pointermove', onMove);
      resizer.removeEventListener('pointerup', onUp);
      resizer.removeEventListener('pointercancel', onUp);
      document.body.classList.remove('is-resizing');
      applySidebarWidth(upEvent.clientX - sidebarLeft, true);
    };
    resizer.addEventListener('pointermove', onMove);
    resizer.addEventListener('pointerup', onUp);
    resizer.addEventListener('pointercancel', onUp);
  });

  resizer.addEventListener('dblclick', () => {
    applySidebarWidth(SIDEBAR_DEFAULT, true);
    showToast('已恢复默认栏宽');
  });

  resizer.addEventListener('keydown', event => {
    const current = Number(resizer.getAttribute('aria-valuenow')) || SIDEBAR_DEFAULT;
    if (event.key === 'ArrowLeft') {
      event.preventDefault();
      applySidebarWidth(current - 16, true);
    } else if (event.key === 'ArrowRight') {
      event.preventDefault();
      applySidebarWidth(current + 16, true);
    } else if (event.key === 'Home') {
      event.preventDefault();
      applySidebarWidth(SIDEBAR_MIN, true);
    } else if (event.key === 'End') {
      event.preventDefault();
      applySidebarWidth(SIDEBAR_MAX, true);
    }
  });
}

/* Command Palette (F1, F3, F6, F13 + Vertical Glider + IME Guard) */
let cmdItems = [];
let cmdActiveIndex = 0;
let cmdCompositionEndAt = null;

function buildCommands(hasQuery) {
  const executable = getExecutableTasks();
  const items = [];

  for (const id of executable) {
    items.push({
      group: '常用任务',
      title: '切换任务：' + labels[id],
      meta: '可执行',
      search: id + ' ' + labels[id],
      run: () => {
        if ($('intent').disabled) return;
        $('intent').value = id;
        updateIntentSelection();
        showToast('已切换任务：' + labels[id]);
        $('question').focus();
      },
    });
  }

  for (const id of getRouteTasks()) {
    const query = ROUTE_EXAMPLES[id];
    items.push({
      group: '常用示例',
      title: '填入示例：' + labels[id],
      meta: query.slice(0, 14) + (query.length > 14 ? '…' : ''),
      search: labels[id] + ' ' + query,
      run: () => applyExamplePrompt(id, query),
    });
  }

  if (hasQuery) {
    for (const option of $('dataset').options) {
      items.push({
        group: '数据集',
        title: '切换数据集：' + option.textContent,
        meta: '数据集',
        run: () => {
          if ($('dataset').disabled) return;
          $('dataset').value = option.value;
          syncDatasetIndicators();
          showToast('已切换数据集：' + option.textContent);
        },
      });
    }

    items.push(
      mobileMq.matches
        ? { group: '界面设置', title: '打开工作环境面板', meta: '界面', run: () => openDrawer() }
        : {
            group: '界面设置',
            title: '恢复工作环境默认栏宽',
            meta: '界面',
            run: () => {
              applySidebarWidth(SIDEBAR_DEFAULT, true);
              showToast('已恢复默认栏宽');
            },
          }
    );

    for (const p of PLANNED_DOCS) {
      items.push({
        group: '规划中（只读说明）',
        title: '查看说明：' + p.title,
        meta: '暂未实现',
        search: p.id + ' ' + p.title + ' 规划',
        run: () => {
          if (mobileMq.matches) openDrawer();
          if ($('limits-details')) $('limits-details').open = true;
          if ($('planned-capabilities')) {
            $('planned-capabilities').scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'nearest' });
          }
          showToast(p.desc, 'warn');
        },
      });
    }
  }

  items.push({
    group: '会话管理',
    title: '新建独立会话',
    meta: '会话',
    run: () => newConversation(false),
  });
  items.push({
    group: '会话管理',
    title: '清空当前对话',
    meta: hasConversation ? '需确认' : '当前为空',
    disabled: !hasConversation,
    run: () => requestClearConversation(),
  });

  return items;
}

function positionCmdThumb(instant = false) {
  const list = $('cmd-list');
  if (!list) return;
  const active = list.querySelector('.cmd-item[aria-selected="true"]');
  cmdGlider.moveTo(list, active, instant);
}

function renderCommandList() {
  const list = $('cmd-list');
  const empty = $('cmd-empty');
  if (!list || !empty) return;
  cmdGlider.reset();
  const query = ($('cmd-input')?.value || '').trim().toLowerCase();
  const all = buildCommands(Boolean(query));
  cmdItems = query
    ? all.filter(item => (item.group + ' ' + item.title + ' ' + item.meta + ' ' + (item.search || '')).toLowerCase().includes(query))
    : all;
  if (cmdActiveIndex >= cmdItems.length) cmdActiveIndex = 0;
  list.replaceChildren();
  list.scrollTop = 0;
  empty.hidden = cmdItems.length > 0;
  if (cmdItems.length > 0) {
    add(list, 'span', undefined, 'cmd-thumb').setAttribute('aria-hidden', 'true');
  }

  let lastGroup = '';
  cmdItems.forEach((item, index) => {
    if (item.group !== lastGroup) {
      add(list, 'div', item.group, 'cmd-group');
      lastGroup = item.group;
    }
    const row = add(list, 'div', undefined, 'cmd-item' + (item.disabled ? ' is-disabled' : ''));
    row.id = 'cmd-opt-' + index;
    row.setAttribute('role', 'option');
    row.setAttribute('aria-selected', String(index === cmdActiveIndex));
    if (item.disabled) row.setAttribute('aria-disabled', 'true');
    row.dataset.index = String(index);
    add(row, 'span', item.title, 'cmd-item-title');
    add(row, 'span', item.meta, 'cmd-item-meta');
    row.onmouseenter = () => {
      cmdActiveIndex = index;
      updateCommandHighlight();
    };
    row.onclick = () => executeCommand(index);
  });
  if ($('cmd-input')) {
    $('cmd-input').setAttribute('aria-activedescendant', cmdItems.length ? 'cmd-opt-' + cmdActiveIndex : '');
  }
  positionCmdThumb(true);
}

function updateCommandHighlight() {
  const list = $('cmd-list');
  if (!list) return;
  for (const row of list.querySelectorAll('.cmd-item')) {
    const selected = Number(row.dataset.index) === cmdActiveIndex;
    row.setAttribute('aria-selected', String(selected));
    if (selected) row.scrollIntoView({ block: 'nearest' });
  }
  if ($('cmd-input')) {
    $('cmd-input').setAttribute('aria-activedescendant', cmdItems.length ? 'cmd-opt-' + cmdActiveIndex : '');
  }
  positionCmdThumb(false);
}

function openCommandPalette() {
  const dialog = $('cmd-palette');
  if (!dialog) return;
  if (dialog.open) {
    dialog.close();
    return;
  }
  cmdActiveIndex = 0;
  if ($('cmd-input')) $('cmd-input').value = '';
  renderCommandList();
  if ($('cmd-open')) $('cmd-open').classList.add('is-open');
  dialog.showModal();
  positionCmdThumb(true);
  if ($('cmd-input')) $('cmd-input').focus();
}

function executeCommand(index) {
  const item = cmdItems[index];
  if (!item || item.disabled) return;
  $('cmd-palette').close();
  item.run();
}

if ($('cmd-open')) $('cmd-open').onclick = openCommandPalette;
if ($('cmd-input')) {
  $('cmd-input').addEventListener('compositionend', event => {
    cmdCompositionEndAt = event.timeStamp;
  });
  $('cmd-input').addEventListener('input', () => {
    cmdActiveIndex = 0;
    renderCommandList();
  });
  $('cmd-input').addEventListener('keydown', event => {
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      if (cmdItems.length) {
        cmdActiveIndex = (cmdActiveIndex + 1) % cmdItems.length;
        updateCommandHighlight();
      }
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      if (cmdItems.length) {
        cmdActiveIndex = (cmdActiveIndex - 1 + cmdItems.length) % cmdItems.length;
        updateCommandHighlight();
      }
    } else if (event.key === 'Enter') {
      event.preventDefault();
      if (event.isComposing || event.keyCode === 229
          || (cmdCompositionEndAt !== null && Math.abs(event.timeStamp - cmdCompositionEndAt) < 50)) {
        return;
      }
      executeCommand(cmdActiveIndex);
    }
  });
}
if ($('cmd-palette')) {
  $('cmd-palette').addEventListener('click', event => {
    if (event.target === $('cmd-palette')) $('cmd-palette').close();
  });
  $('cmd-palette').addEventListener('close', () => {
    cmdGlider.stop();
    if ($('cmd-open')) $('cmd-open').classList.remove('is-open');
  });
}

/* Mobile Drawer Focus Isolation (F14) */
function syncSidebarMode() {
  document.body.classList.remove('drawer-open');
  if ($('drawer-backdrop')) $('drawer-backdrop').hidden = true;
  if ($('drawer-open')) $('drawer-open').setAttribute('aria-expanded', 'false');
  if ($('topbar')) $('topbar').inert = false;
  if ($('stage')) $('stage').inert = false;
  if ($('sidebar')) {
    $('sidebar').removeAttribute('role');
    $('sidebar').removeAttribute('aria-modal');
    $('sidebar').inert = mobileMq.matches;
  }
  syncQuestionUI();
}

function openDrawer() {
  if (!mobileMq.matches || !$('sidebar')) return;
  document.body.classList.add('drawer-open');
  if ($('drawer-backdrop')) $('drawer-backdrop').hidden = false;
  if ($('topbar')) $('topbar').inert = true;
  if ($('stage')) $('stage').inert = true;
  $('sidebar').inert = false;
  $('sidebar').setAttribute('role', 'dialog');
  $('sidebar').setAttribute('aria-modal', 'true');
  if ($('drawer-open')) $('drawer-open').setAttribute('aria-expanded', 'true');
  if ($('drawer-close')) $('drawer-close').focus();
}

function closeDrawer(restoreFocus = true) {
  if (!$('sidebar')) return;
  document.body.classList.remove('drawer-open');
  if ($('drawer-backdrop')) $('drawer-backdrop').hidden = true;
  if ($('topbar')) $('topbar').inert = false;
  if ($('stage')) $('stage').inert = false;
  $('sidebar').removeAttribute('role');
  $('sidebar').removeAttribute('aria-modal');
  if (mobileMq.matches) $('sidebar').inert = true;
  if ($('drawer-open')) {
    $('drawer-open').setAttribute('aria-expanded', 'false');
    if (restoreFocus && mobileMq.matches) $('drawer-open').focus();
  }
}

if ($('drawer-open')) $('drawer-open').onclick = openDrawer;
if ($('drawer-close')) $('drawer-close').onclick = () => closeDrawer(true);
if ($('drawer-backdrop')) $('drawer-backdrop').onclick = () => closeDrawer(true);

document.addEventListener('keydown', event => {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault();
    openCommandPalette();
    return;
  }
  if (event.key === 'Escape' && document.body.classList.contains('drawer-open')) {
    closeDrawer(true);
  }
});

mobileMq.addEventListener('change', syncSidebarMode);

function playPageEntrance() {
  if (prefersReducedMotion()) return;
  document.body.classList.add('is-page-entering');
  setTimeout(() => {
    document.body.classList.remove('is-page-entering');
  }, 1450);
}

// Keep the standalone Agent unchanged. The system entry passes only a view
// preference. Authorization remains with /status and the server's allowlist.
function workbenchSelection() {
  if (location.pathname !== '/agent') return null;
  const back = $('back-to-workbench');
  back.hidden = false;
  document.querySelector('.logo').hidden = true;
  try {
    const route = sessionStorage.getItem('ct.workbench.route');
    if (['overview', 'inspection', 'distress', 'sections', 'cycling', 'priority'].includes(route)) {
      back.href = '/#/' + route;
    }
    return sessionStorage.getItem('ct.workbench.dataset');
  } catch {
    return null;
  }
}

async function init() {
  const selection = workbenchSelection();
  if ($('cmd-kbd')) {
    const isMac = /Mac|iPhone|iPad|iPod/i.test(navigator.platform || navigator.userAgent);
    $('cmd-kbd').textContent = isMac ? '⌘K' : 'Ctrl K';
  }
  syncIntentOptions();
  syncSidebarMode();
  playPageEntrance();

  try {
    const response = await fetch('/status');
    if (!response.ok) throw Error();
    const data = await response.json();
    isDemo = Boolean(data.demo);
    $('mode').textContent = isDemo ? '合成演示' : '本地资料';
    $('mode').dataset.state = isDemo ? 'demo' : 'local';
    $('mode').title = isDemo
      ? '当前记录与文献均为合成样本，仅用于离线验证，不代表真实路段或科研结论。'
      : '使用本机授权数据与文献索引。';
    if ($('demo-data-note')) $('demo-data-note').hidden = !isDemo;
    $('docs').textContent = data.documents + ' 份';
    $('encoder').textContent = data.encoder;
    mock = data.mock;
    vision = Boolean(data.vision_enabled);
    if ($('imagebox')) $('imagebox').hidden = !vision;
    syncIntentOptions();

    $('model').textContent = mock ? '模拟 · 待请求' : vision ? 'Qwen4 · 待请求' : data.model_enabled ? '已配置 · 待请求' : '本地规则';
    $('model').dataset.state = 'idle';
    for (const id of data.datasets) add($('dataset'), 'option', id).value = id;
    if (isDemo) $('dataset').value = 'demo';
    if (selection && data.datasets.includes(selection)) $('dataset').value = selection;
    if (location.pathname === '/agent' && selection?.startsWith('video-') && !data.datasets.includes(selection)) {
      // The browser carries only an opaque selection. No footage enters the chat.
      $('dataset').value = '';
      try {
        const jobs = await fetch('/api/video/list', {method:'POST',
          headers:{'Content-Type':'application/json'}, body:'{}'}).then(res => res.json());
        const video = jobs.jobs.find(j => j.id === selection && j.stage === 'complete');
        if (video) {
          const label = {preview:'仅抽帧', example:'合成联调', remote:'远程 YOLO', yolo:'本机 YOLO'}[video.mode];
          add($('dataset'), 'option', label + ' · ' + selection.slice(-6).toUpperCase()).value = selection;
          $('dataset').value = selection;
        }
      } catch { /* Keep an expired task unselected instead of using example records. */ }
    }
    syncDatasetIndicators();

    const notices = [];
    if (!data.documents) notices.push('尚无可检索 PDF，请先在本机建索引。');
    if (data.blank_pages) notices.push(data.blank_pages + ' 页无文字，未做 OCR。');
    if (!isDemo && !mock && !vision && data.model_enabled) {
      notices.push('自动识别会将问题发送至已配置的模型服务。选定任务可跳过模型。');
    }
    setNotice(notices.join(' '));
  } catch {
    $('mode').textContent = '未连接';
    $('mode').dataset.state = 'offline';
    setNotice('无法连接本地服务，请检查启动状态后刷新。');
    return;
  }

  const saved = rememberedSession();
  if (saved) {
    try {
      const response = await fetch('/session/' + encodeURIComponent(saved));
      if (response.ok) {
        renderSession(await response.json());
        $('session-state').textContent = '会话已恢复';
        syncActionButtons();
        return;
      }
      if (response.status !== 404) throw Error();
    } catch {
      $('session-state').textContent = '会话恢复失败';
      setNotice('无法恢复会话，请刷新页面后重试。');
      return;
    }
  }
  try {
    await replaceSession(false);
    $('session-state').textContent = saved ? '会话已过期 · 新会话' : '新会话';
    syncActionButtons();
  } catch {
    $('session-state').textContent = '会话连接失败';
    setNotice('无法建立会话，请刷新页面后重试。');
  }
}

if ($('reset')) $('reset').onclick = requestClearConversation;
if ($('new-session')) $('new-session').onclick = () => newConversation(false);
init();
