# CycleTwin 研究助手 · 最终交接与验收说明（阶段五）

单一入口文档。汇总固定代码 SHA、依赖、可复跑命令与预期输出、离线演示、显式开启 Qwen 路由、权重来源与校验、部署维护步骤、安全收尾与回滚、本轮实测结果与已知边界。阶段三、四的详细记录见 [a10/phase3/README.md](a10/phase3/README.md) 与 [a10/phase4/README.md](a10/phase4/README.md)。

本文件不含凭证、主机私人标识、模型权重、PDF 全文、索引或真实数据。

## 1. 固定代码 SHA 与草稿 PR

| 项目 | 值 |
|---|---|
| 固定功能代码 SHA（本轮复测） | `d81d9095379df6baf955cc72a9cde75a03181555`（`feat/agent-phase-4`） |
| 阶段五分支 / 变更 | `feat/agent-phase-5`：仅新增本文件、`agent/a10/phase5/`、配置样板注释，未改功能代码 |
| 草稿 PR | #12（阶段三，base main）· #13（阶段四，base `feat/agent-phase-3`）· #14（阶段五，base `feat/agent-phase-4`） |
| 合并状态 | 全部 draft，未合并；未推送 `main` |

默认始终 `CT_ENABLE_MODEL=0`（完全离线）。模型路由仅在操作者显式启用时生效。

部署现状（CT-P5-FIX1 修订）：当前 A10 上实际运行的 `/mnt/workspace/qwen3-14b/serve.sh` 是阶段三早期版本，**不含** `keyfile.py` 密钥前置校验（直接读取密钥文件后启动 vLLM）；带 fail-closed 校验的是仓库模板 `agent/a10/phase3/serve.example.sh` + `keyfile.py`，**下次重新部署才采用**。不要简单重跑旧 `serve.sh`（旧脚本遇到空或不安全密钥文件仍会启动模型）。本轮未替换该脚本、未重启服务。

## 2. 依赖与环境

- Python 3.12（Linux 实测 3.12.13；macOS 3.12/3.13 测试通过）。
- Python 依赖（锁定版本）：根 [requirements.txt](../requirements.txt)（`pydantic==2.13.4`、`shapely==2.1.2`）与 [agent/requirements.txt](requirements.txt)（`pypdf==6.10.0`、`qdrant-client==1.17.1`、`httpx==0.29.0`、`reportlab==4.4.10`）；测试另需 `pytest`。安装脚本见 [install.sh](install.sh)。
- 系统工具：`ffmpeg`/`ffprobe` 需支持 `fd` 协议（仅工程视频测试与工作流需要；Agent 核心/证据/模型联测不需要）。
  - 检查：`ffmpeg -protocols 2>/dev/null | grep -qw fd && echo fd-ok`
  - Linux 实测用 conda-forge FFmpeg 7.1.1（含 fd）；Ubuntu 22.04 自带 4.4.2 未编译 fd，会导致 4+2 项工程测试失败（环境限制，非代码问题）。
- 无 Node、无外部服务依赖。

## 3. 可复跑命令与预期输出

### 3.1 全量测试（Linux 干净 checkout，含 fd FFmpeg）

```bash
python -m pytest -q
```

预期：`246 passed, 20 subtests passed`（含原 Phase 2 测试、阶段三 20 项、阶段四 9 项）。本机 macOS 同命令为 237 passed / 4 failed / 5 errors（均既有的 ffmpeg/x265、Linux 专属 `renameat2`、大小写不敏感文件系统环境限制）。

### 3.2 离线演示（默认 `CT_ENABLE_MODEL=0`）

```bash
export CT_VENV="$HOME/.local/share/cycletwin-agent/venv"   # 或自有隔离 venv
sh agent/install.sh        # 首次安装依赖
sh agent/run.sh --demo     # 绑定 127.0.0.1:8765；可用 --port 换端口
```

预期 (`GET /status`)：`demo=true, model_enabled=false, mock=false, encoder="离线词项", documents=1`。
合成 PDF 第 2 页含“巡检照片不能用于骑行测速，应另用连续视频核对”。用回环 HTTP 验证（页面/CLI 同一 `/ask`）：

| 输入 | 预期 |
|---|---|
| `巡检照片`（dataset=demo） | knowledge ok，引用第 2 页，摘录含“连续视频” |
| `查询病害`（dataset=demo） | distress ok，count 1 |
| `骑行`（dataset=demo） | cycling ok，cohort 4 |
| `巡检照片核查报告`（dataset=demo） | draft，四步计划，ok |
| `风险评估` / `仿真` / `优化` | 分别 `not_implemented`，data 为空 |
| `再查一次` + previous | `routing=context`，复用上次任务 |

启动时若 8765 被占用，换 `--port`；本轮本机验证用 8781。

### 3.3 显式开启 Qwen 路由（使用已部署的回环服务）

最小配置样板见 [config.example.sh](config.example.sh)（复制到仓库外私有副本，勿提交密钥）。私有副本中设置：

```sh
export CT_ENABLE_MODEL=1
export CT_BASE_URL="http://127.0.0.1:8766/v1"
export CT_MODEL="ct-candidate"
export CT_TIMEOUT=30
# CT_API_KEY 从 0600 受限文件在服务进程内读取并 export，不写入本文件、命令行或日志
```

行为边界：模型仅用于自动模式意图分类（发送 system + 本轮问题，最多 240 字符、`max_tokens=24`、`temperature=0`，显式 `chat_template_kwargs.enable_thinking=false`；不发送历史、不发 `tools`/`tool_choice`，不宣称原生工具调用）。超时/HTTP 错误/空文本/非枚举文本回退本地规则（`model_unavailable` → 文献检索）。证据与工具策略由本地确定性代码决定，无证据固定拒答，不由模型编造。`previous` 上下文仅本地保留、不发给模型。

真机联测命令（经既有 SSH 在 A10 的干净 checkout；密钥文件路径由操作者传入）：

```bash
# 现有部署的回环鉴权核验（只读）：health 200、未认证 401、错误密钥 401、认证 models 200、chat 200
python agent/a10/phase3/verify.py --key-file <restricted-key-file> --base http://127.0.0.1:8766
python agent/a10/phase4/verify_live.py --key-file <restricted-key-file> \
  --base-url http://127.0.0.1:8766/v1 --model ct-candidate --run-sha "$(git rev-parse HEAD)"
```

第一条对**当前已部署服务**验证现有回环鉴权（不依赖旧 `serve.sh` 的前置校验，只读；本轮实测 5/5，UTC 2026-12-15T20:35:40Z）。预期：阶段三 5 项核验（health 200、未认证 401、错误密钥 401、认证 models 200 含模型、chat 200 且模型/内容匹配）；阶段四 **11 / 11** 通过（C01–C11，含中英文短问、多轮 context、合成统计/查询、保留工具 not_implemented、第 2 页有据原文、无据拒答）。两份脚本只输出固定字段/布尔/枚举，不含密钥、提示原文或原始响应文本。

新版带 `keyfile.py` 前置校验的启动模板是 `agent/a10/phase3/serve.example.sh`：它拒绝空/空白/非法格式/不安全权限/非普通/符号链接密钥文件后再启动 vLLM。当前部署的旧 `serve.sh` 不具备该校验，不能把旧脚本当作新流程重启；升级（下次部署）须先用模板替换部署脚本与 `keyfile.py` 后再启动。本轮未改当前实例或服务。

### 3.4 冻结题集复跑（四份公开 PDF；先核 SHA-256）

四份 PDF 来自阶段二公开来源（哈希见 [agent/benchmark/sources.json](benchmark/sources.json)）：
`beijing cfad254f…`、`delft e04c15a9…`、`maintenance 2a46c8e1…`、`uav 08476457…`。

```bash
# 放在仓库外私有目录 corpus/；先 sha256sum corpus/*.pdf 对照 sources.json
export CT_ENABLE_MODEL=0 CT_DATASETS="" CT_PARAMS="" CT_BGE_DIR=""
export CT_INDEX=/tmp/ct-lex CUDA_VISIBLE_DEVICES="" PYTHONPATH=$PWD
python -m agent.rag corpus/beijing.pdf corpus/delft.pdf corpus/maintenance.pdf corpus/uav.pdf
for s in evidence holdout pairs final scope; do
  python agent/benchmark/gate.py corpus --questions agent/benchmark/$s.psv
done
```

预期（与冻结记录逐字节一致）：

| 题集 | 有据题引用 | 负例无引用 | 备注 |
|---|---|---|---|
| evidence（16 题） | 8/8 | 8/8 | |
| holdout（13 题） | 6/6 | 7/7 | |
| pairs（10 题） | 5/5 | 5/5 | |
| final（6 题） | 3/3 | 3/3 | |
| scope（4 题） | 2/2 | 2/2 | S04「第5.4.4条过街带宽度」为已知保守错拒，保留不放宽 |

原 45 题合计：22/22 正例引用、0/23 负例误引。输出文件哈希与仓库记录一致（evidence `25cf2997…`、holdout `117ead74…`、pairs `46f1b12f…`、final `f26e0aed…`、scope `d5caa0a0…`）。

### 3.5 权重来源与校验

- 模型：`Qwen/Qwen3-14B-AWQ`，HF revision `31c69efc29464b6bb0aee1398b5a7b50a99340c3`，许可证 Apache-2.0，AWQ 4-bit（group 128、gemm），`Qwen3ForCausalLM`，原生上下文 32768（部署设 `--max-model-len 1024`）。
- 两个权重 SHA-256：`model-00001-of-00002.safetensors` = `668eb0f1356638310db286f4819b223c12e3916934123f1a81b2b2c0e148c6a2`；`model-00002-of-00002.safetensors` = `c3c1625df80fe01211038bfa520629ebde6adf776556aa80cd49696d986d6657`。全部 13 个文件哈希见 [phase3/results.json](a10/phase3/results.json)。
- 来源：hf-mirror 元数据（revision 与 LFS SHA-256）；因 hf-mirror 权重直链 502，改由 ModelScope 同名官方仓库下载，逐文件 SHA-256 与 HF LFS 值比对一致。
- 校验：`sha256sum /mnt/workspace/qwen3-14b/model/*.safetensors` 对照上述值；`/mnt/workspace/qwen3-14b/model` 下为本机部署路径，不入库。

## 4. 部署与维护恢复步骤（摘要）

完整细节见 [a10/phase3/README.md](a10/phase3/README.md)。

- 预检：A10 单卡、驱动 580.178.04、CUDA 13.0、空闲显存充足；预装 Python 3.12.13、vllm 0.27.1、torch 2.13.0+cu130；不升级驱动。
- 专用目录 `/mnt/workspace/qwen3-14b/{model,cache,run,logs}`；服务以 `nobody`（uid 65534）经 `setpriv` 运行，只监听 `127.0.0.1:8766`。
- **当前部署事实**：A10 上实际运行的 `/mnt/workspace/qwen3-14b/serve.sh` 是阶段三早期版本，**没有** `keyfile.py` 前置密钥校验（直接 `VLLM_API_KEY="$(cat run/api_key)"` 后启动 vLLM）。带 fail-closed 校验的是仓库模板 `agent/a10/phase3/serve.example.sh` + `keyfile.py`（普通文件、非符号链接、0600、属主匹配、32–256 位合法字符，不合格不启动；密钥仅经环境变量 `VLLM_API_KEY` 注入，不打印、不进 argv/日志），**下次重新部署才采用**。
- **新流程不能简单重跑旧 `serve.sh`**：旧脚本遇到空或不安全密钥文件不会拒绝，会直接启动模型。下次部署升级时须先按模板替换部署脚本与 `keyfile.py`（以 nobody 运行模板脚本、密钥文件 0600 属 nobody），确认前置校验通过后再启动。本轮不改当前实例、不替换旧脚本、不重启。
- 启动参数：`--served-model-name ct-candidate --quantization awq --max-model-len 1024 --gpu-memory-utilization 0.85 --tensor-parallel-size 1 --max-num-seqs 1`。
- 重启/恢复（下一次采用新版模板后）：先确认旧进程已退出（见 §5），再用模板脚本启动；轮询 `GET /health` 到 200（启动约 3 分钟，权重加载 9.44 GiB、KV 缓存 7.75 GiB）。不关实例。当前已部署服务本轮未重启。
- 密钥轮换：先停服务 → 替换 0600 密钥文件 → 重新启动 → 用 verify 脚本确认旧密钥 401、新密钥可用。删除密钥文件本身不会轮换运行中服务的密钥。
- 回滚：把 Agent 配置改回 `CT_ENABLE_MODEL=0` 并重启 Agent，即恢复完全离线；模型权重与配置保留，不删除。

## 5. 安全收尾与回滚（先读）

1. **优先恢复离线**：把 Agent 运行配置中的 `CT_ENABLE_MODEL` 置 `0`（默认值）并重启 Agent。模型服务可保持运行，不影响离线路径。
2. **模型服务的核验与显式停止**（[stop_service.py](a10/phase5/stop_service.py)、[stop_service.example.sh](a10/phase5/stop_service.example.sh)）：
   - **默认只读**：无参数或 `--check-only` 只做核验，绝不发信号；真正停止必须显式 `--stop`。
   - **以服务账户 uid 运行**（如 `setpriv --reuid=65534 --regid=65534 --clear-groups`），才能读取 `/proc/<pid>/fd` 把监听 socket inode 精确归属到被测进程。以 root 等无法读取 fd 的身份运行会 fail-closed（非零退出、`fd_access_denied_run_as_service_uid`、不发信号）；不接受仅文本匹配。
   - 核验项（任一失败即非零退出且不发信号）：PID 文件为普通非链接文件且为数字；`/proc/<pid>/cmdline` 与专用 `vllm serve <dir>/model ... --served-model-name ct-candidate --host 127.0.0.1 --port 8766` 逐参数匹配；进程 uid=65534 且非僵尸；`/proc/net/tcp` 中该端口**唯一** LISTEN 且地址为 `127.0.0.1:8766`（无 `0.0.0.0`/tcp6 监听）、其 socket inode 由被测 PID 的 fd 持有；GPU 计算进程都属于被测进程树；回环 `/metrics`（免认证）中 `vllm:num_requests_running` 与 `vllm:num_requests_waiting` 均为 0（指标缺失/不可读即停止流程，不放宽保护）；GPU 利用率采样 ≤2%**仅作补充**（阈值未放宽）。
   - `--stop` 执行：`pidfd_open` → 重验身份（cmdline/starttime）→ 仅一次 `pidfd_send_signal(SIGTERM)`；等待退出（≤60 秒）后确认监听与 GPU 进程消失。**无普通 PID kill 回退、无 SIGKILL、无强杀重试**；pidfd 不可用即非零退出且不发信号。
   - 命令（仅在 Dot 决定停止时执行；本轮未执行）：
     ```bash
     setpriv --reuid=65534 --regid=65534 --clear-groups \
       python3 agent/a10/phase5/stop_service.py --check-only   # 只读
     setpriv --reuid=65534 --regid=65534 --clear-groups \
       python3 agent/a10/phase5/stop_service.py --stop         # 显式停止
     ```
   - 手动回滚说明：自动停止不适用时不要强杀；先按 `CT_ENABLE_MODEL=0` 恢复 Agent 离线；确需人工停止时由责任人按上述核验项逐项确认，只对核验过的专用进程正常终止一次，不按名称/裸 PID/`kill -9`；权重与配置保留。
   - 禁止：裸 PID/进程名 `kill`/`pkill`、触碰其他用户进程、重置 GPU、关机/重启/修改防火墙或 SSH。停止进程不等于停机；权重与配置保留。此前阶段三 README 中的裸 PID 停止命令已作废删除。
3. 本轮交付**未执行停止、未发送信号**，模型服务保持运行（PID 文件 `/mnt/workspace/qwen3-14b/run/server.pid`，PID 14858），供 Dot 做最后复测后决定是否停止。

## 6. 本轮验收结果（实跑，2026-12-15 20:02 UTC / 2026-12-16 04:02 CST；固定代码 SHA `d81d909…`）

| 项目 | 类型 | 结果 |
|---|---|---|
| 干净 Linux checkout 全量 pytest（fd FFmpeg 7.1.1） | 真实执行 | 246 passed, 20 subtests passed, 0 failed |
| 离线演示（`CT_ENABLE_MODEL` 未设置=0） | 真实执行（合成夹具） | 8/8 cases（D01–D08）；`/status` 确认 `model_enabled=false` |
| 冻结 45 题（公开 PDF，SHA 已核） | 真实执行（确定性本地） | 22/22 正例引用、23/23 负例无引用；哈希与记录一致 |
| scope 四题 | 真实执行（确定性本地） | 2/2 引用、2/2 拒答；S04 已知错拒保留 |
| 阶段三健康/鉴权/对话 | 真实 A10 服务 | 5/5 ok（health 200、未认证 401、错误密钥 401、认证 models 200、chat 200） |
| 阶段四 11 项合成 `/ask` | 真实 A10 模型 | 11/11 通过（C01–C11） |
| 严格停止只读核验（nobody uid，`--check-only`） | 真实（只读） | ok；pid 14858 / uid 65534 / 127.0.0.1:8766 / inode 归属 / gpu_util 0 / running=0 waiting=0；exit 0；未发信号 |
| 停止核验以 root 运行 | 真实（只读） | fail-closed：exit 2，`fd_access_denied_run_as_service_uid`，无信号 |
| 停止工具离线单测（虚构数据/进程） | 假数据 / 假进程 | Linux 9/9（含 dummy 子进程 pidfd 一次 SIGTERM）；macOS 8 过 1 跳过 |
| 现有部署回环鉴权核验（`verify.py`，只读） | 真实 A10 服务 | 5/5 ok，UTC 2026-12-15T20:35:40Z |
| 本机 headless Chrome 最小 DOM 冒烟 | 真实（本机离线演示） | DOM 含 `id="send"`、`合成演示`、`离线词项`；演示进程已停止 |
| `agent/tests/test_model.py`（CPU/假模型） | 假模型（`ct-mock`/注入响应） | 9/9 通过（配置拒绝、超时/503 回退、离线默认、思考关闭字段、提示上限、上下文不上送、HTTP 文本路由） |
| Playwright `browser_check.py` 全量 UI 回归 | 未测 | 本机与 A10 均无 playwright 模块；A10 无 Chromium |
| BGE-M3 稠密检索路径 | 未测 | 无冻结 CPU 导出，未重跑 |
| 长上下文/并发/吞吐/科研质量 | 未测 | 超出本阶段范围（部署限 1024 上下文、单并发） |

本轮清理：A10 上临时目录、临时索引、克隆与传输的四份公开 PDF 均在验收后删除；模型服务保持运行未重启。此前阶段由 Dot 完成的独立复核不在本表计数（本表只陈述本轮自动化/CLI 实测）。

## 7. 已知边界与未完成项

- Qwen 仅参与自动模式的意图分类（返回单一意图枚举），不生成答案、引用或参数；答案与页码原文由本地证据门控产生。
- 无证据请求固定返回拒绝文本，不由模型编造；`previous` 多轮上下文仅本地复用，不发给模型。
- 风险 / 仿真 / 养护优化仍为 `not_implemented`；未扩大研究范围或改变科研判据。
- 未评估真实科研数据、长上下文（部署上限 1024）、并发、吞吐或回答质量；未做训练。
- S04「第5.4.4条过街带宽度不应小于多少？」为已知保守错拒，保留为边界记录，未放宽规则。
- 未改系统、未购买算力、未公开端口；未进入下一阶段。

## 8. 配套记录

- 阶段三部署/验证记录：[a10/phase3/README.md](a10/phase3/README.md)、[a10/phase3/results.json](a10/phase3/results.json)
- 阶段四联测记录：[a10/phase4/README.md](a10/phase4/README.md)、[a10/phase4/results.json](a10/phase4/results.json)
- 阶段五验收记录：[a10/phase5/results.json](a10/phase5/results.json)、[a10/phase5/stop_service.py](a10/phase5/stop_service.py)、[a10/phase5/stop_service.example.sh](a10/phase5/stop_service.example.sh)、[a10/phase5/test_stop_service.py](a10/phase5/test_stop_service.py)
- 配置样板：[config.example.sh](config.example.sh)
- 证据基准与题集：[benchmark/README.md](benchmark/README.md)、[benchmark/EVIDENCE.md](benchmark/EVIDENCE.md)
