# 第二阶段验收记录

范围限本地助手与配套测试。对照 main 64baf4859e1f55d9fc8088153f6550349bbc0ce6，原系统代码、数据契约、脚本及既有测试均未修改。软件回归不代表研究门禁通过。

## 从干净副本复跑

Linux、Python 3.12.14、ffmpeg/ffprobe、Bash、cmp。安装脚本锁定主要 Python 依赖；浏览器验收另用已安装 Playwright Python 1.62.0 的解释器及 Chromium 156。需确保 8765、8767 空闲。先在检出目标提交的仓库根目录打包，避免携带本机未跟踪资料。不要只导出 agent 子目录，测试会复用主项目模块和示例。

```bash
work="$(mktemp -d)"
git archive --format=tar --prefix=CycleTwin/ HEAD > "$work/source.tar"
tar -xf "$work/source.tar" -C "$work"
cd "$work/CycleTwin"
export CT_VENV="$work/venv"
sh agent/install.sh
# 如系统 python 没有 Playwright，可在验收环境单独安装该 Python 包
"$CT_VENV/bin/python" -m pip install playwright==1.62.0
export CT_BROWSER_PYTHON="$CT_VENV/bin/python"
export CT_CHROMIUM="$(command -v chromium)"
export OPENBLAS_NUM_THREADS=1
"$CT_VENV/bin/python" -m agent.benchmark.run "$work/corpus" --download > "$work/first.json"
bash agent/accept.sh "$work/corpus"
```

已有依赖和经核验的四份文件时，只需指定 CT_VENV、CT_BROWSER_PYTHON 和绝对语料目录，运行最后一行。脚本不自动下载 PDF、浏览器或模型。首次下载需有权访问公开来源。如哈希不符或无法访问，须明确记录阻塞，不得用测试样本代替。脚本启动两个回环服务并在退出时结束子进程。

## 实测

|分组|通过 / 总数|失败|跳过|
|---|---:|---:|---:|
|主项目 pytest|139 / 139|0|0|
|Agent 核心、检索、HTTP 边界|17 / 17|0|0|
|Agent 任务与模拟 HTTP 协议|27 / 27|0|0|
|基准包校验、六类合成数据、离线模板|3 / 3|0|0|
|pytest 合计|186 / 186|0|0|
|独立 Chromium 宽度组（1280、360）|2 / 2|0|0|
|原工作流、静态断面、试点统计 CLI|3 / 3|0|0|
|生成样本复跑断面与统计 CLI|2 / 2|0|0|

检索脚本复现已存的基线只证明可重复。32 道有据题的 Top-1 命中 12、未命中 20，Top-3 命中 18、未命中 14，跳过 0。无据探针仅 1/4 无结果，另 3 题有误召回。引文重定位 103/103。[题库与失败分析](benchmark/README.md) 提供语种分组、增量检查和来源。排除了受复制限制的一份文件。

## 缺陷和边界

- 浏览器首次测试用单页快捷接口创建第二标签页时失败，改用显式浏览器上下文后两种宽度均验证同一上下文内标签页隔离。取消仅停止浏览器等待，服务端处理断开连接，仍可能继续工作。
- 模拟响应含非白名单、路径参数或多次调用时拒绝整次提议。无效提议没有工具事件。模拟接口可测 SSE，页面仍采用非流式响应。未用真实语言模型。
- [六类样本](fixtures/README.md) 经过静态契约和现有统计入口复跑，风险和仿真只验证未实现状态。没有真实轨迹或新科研指标。
- 词项相似度无法判断证据充分性，目录误召回和跨语言漏检仍在。未测试 BGE、真机移动端、并发负载、GPU、模型服务或部署。
- [下一阶段准备清单](a10/README.md) 仅含候选依据和离线预检。须另获授权并完成许可、资源、私网、认证、费用和回滚检查后才能考虑真实验证。
