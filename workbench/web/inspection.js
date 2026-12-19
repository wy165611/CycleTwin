import {esc, icon, title, note} from './ui.js';

const steps = new Map([
  ['setup', ['生成合成片段', '仅在合成演示中使用临时文件']],
  ['probe', ['视频盘点', '读取 MP4 尺寸、帧率与时长']],
  ['frames', ['巡检抽帧', '按 2 FPS 抽取巡检图像']],
  ['labels', ['标注配对', '检查图像与 YOLO 矩形框的配对和格式']],
  ['srt', ['字幕预检', '检查字幕时序和显式单位']],
  ['log', ['飞行日志', '只检查文件是否存在']],
  ['geometry_demo', ['断面示例', '独立的合成净宽示例，与视频内容无关']],
]);
const states = {passed: '通过', failed: '失败', skipped: '跳过', pending: '未运行'};
const reasons = new Map([
  ['not_supplied', '未提供资料'], ['not_requested', '未请求该步骤'], ['missing', '未找到文件'],
  ['probe_failed', '视频盘点未通过'], ['extraction_failed', '抽帧未完成'],
  ['setup_failed', '合成片段生成失败'], ['temporary_io', '请检查临时目录权限'],
  ['synthetic_video_generation', '请检查 FFmpeg 是否可用'],
  ['output_exists', '输出目录已存在，请更换目录'],
  ['check_input_or_ffprobe', '请检查 MP4 和 ffprobe 的 fd 支持'],
  ['check_output_or_ffmpeg', '请在支持 renameat2 的 Linux 环境检查输出目录和 FFmpeg'],
  ['cannot_scan_dataset', '请检查授权的标注目录'],
]);

// Local report imports are projected in the browser. Do not retain or render
// paths, identifiers, hashes, arbitrary strings or the original report.
function detail(key, step) {
  const count = n => Number.isSafeInteger(n) && n >= 0;
  if (step.status !== 'passed') return reasons.get(step.reason) ??
    (step.status === 'failed' ? '请检查原报告的错误明细' : '该步骤未执行');
  if (key === 'probe' && count(step.width_px) && count(step.height_px)) {
    return `${step.width_px} × ${step.height_px} px${Number.isFinite(step.duration_s) ? ' · ' + step.duration_s.toFixed(2) + ' s' : ''}`;
  }
  if (key === 'frames' && count(step.frame_count)) return `抽取 ${step.frame_count} 帧`;
  if (key === 'labels' && count(step.counts?.pairs)) return `配对 ${step.counts.pairs} 组`;
  if (key === 'srt' && count(step.cue_count)) return `解析 ${step.cue_count} 条字幕`;
  if (key === 'log') return '日志文件存在';
  if (key === 'geometry_demo') return '独立的合成示例已计算';
  return '检查完成';
}

export function projectWorkflow(report, imported = false) {
  if (!['synthetic', 'operator'].includes(report?.mode) || !report.steps
      || !['passed', 'failed', 'skipped'].includes(report.status)) throw Error();
  const rows = [];
  for (const [key, [name]] of steps) {
    if (!Object.hasOwn(report.steps, key)) {
      if (key === 'setup' || (report.steps.setup && Object.keys(report.steps).length === 1)) continue;
      throw Error();
    }
    const step = report.steps[key];
    if (!['passed', 'failed', 'skipped'].includes(step?.status)) throw Error();
    rows.push({name, status: step.status, detail: detail(key, step)});
  }
  const status = rows.some(r => r.status === 'failed') ? 'failed' :
    rows.some(r => r.status === 'passed') ? 'passed' : 'skipped';
  if (!rows.length || report.status !== status) throw Error();
  return {mode: report.mode, status, rows, imported};
}

export function inspectionPanel(report, demo) {
  const rows = report?.rows ?? [...steps.entries()].filter(([key]) => key !== 'setup')
    .map(([, [name, detail]]) => ({name, status: 'pending', detail}));
  return `<section class="panel content-panel inspection">
    ${title('巡检流程', report ? `<span class="tag ${report.mode === 'operator' ? 'neutral' : ''}">${report.imported ? '已导入 · ' : ''}${report.mode === 'synthetic' ? '合成演示' : '操作员报告'}</span>` : '')}
    <p class="muted">导入 workflow.py 生成的 JSON 报告。文件仅在当前浏览器解析，无需上传视频或提供本地路径。</p>
    <div class="toolbar">
      ${demo ? `<button id="run-demo" type="button" class="primary">${icon('run',16)}运行合成巡检</button>` : ''}
      <button id="import" type="button" class="secondary">${icon('export',16)}导入巡检报告</button>
      <input id="report-file" type="file" accept=".json,application/json" hidden>
      ${report ? '<button id="clear-report" type="button" class="text-button">清除当前报告</button>' : ''}
    </div>
    <p class="warning-text" id="workflow-error" role="alert"></p>
    <ol class="workflow">${rows.map(({name, status, detail}) => `<li>
      <div><h3>${esc(name)}</h3><p>${esc(detail)}</p></div>
      <span class="state ${status}">${states[status]}</span></li>`).join('')}</ol>
    ${note('2 FPS 抽帧供巡检使用。骑行速度需另用连续视频核对。完整抽帧需要 Linux 和支持 fd 协议的 FFmpeg、ffprobe。')}
    <details><summary>如何生成巡检报告</summary>
      <p>在仓库根目录的 Python 环境中执行下方命令，再导入生成的 JSON 文件。请将报告保存在私有目录。</p>
      <pre><code>python workflow.py --demo &gt; /tmp/cycletwin-demo.json</code></pre>
      <p>检查获授权的本地资料时，请按 README 设置变量，抽帧输出须使用新目录。</p>
      <pre><code>python workflow.py --mp4 "$VIDEO" --source "$SOURCE" --frames "$NEW_DIR" --dataset "$DATA_ROOT" --classes "$CLASS_COUNT" --srt "$SRT" --log "$LOG" &gt; "$REPORT"</code></pre>
    </details>
  </section>`;
}
