# 阶段三：A10 上部署并验证 Qwen3-14B-AWQ

在既有授权的 A10 实例上，用预装运行时部署官方 `Qwen/Qwen3-14B-AWQ`，只在远程回环地址启动一个带认证的 OpenAI 兼容服务，供下一阶段使用。未接入 CycleTwin 默认路径，未训练，不构成科研验证。

## 脚本修正（CT-P3-FIX1 / FIX2）与真机状态

本轮只改仓库内 `agent/a10/phase3/` 的模板、脚本与测试；**没有重启、轮换密钥或改动运行中的服务**。

- 仓库修正：
  - `keyfile.py`：启动与验证前校验密钥文件——必须是普通文件（拒绝符号链接、目录、FIFO 等），权限不含组/其他位（0600 或更严），非 root 时属主须为当前账户，内容 32–256 位 `[0-9A-Za-z_-]`、非空或纯空白、仅允许末尾换行；错误信息不回显密钥。
  - `serve.example.sh`：在加载运行时前调用 `keyfile.py`，上述任一不满足即非零退出，不启动 vLLM；密钥只经环境变量注入，脚本不启用 xtrace、不写入 argv。
  - `verify.py` / `verify.example.sh`：只用标准库，仅连接明确的 `127.0.0.1`（拒绝 `localhost`、其他地址、凭据、路径、查询串）；密钥在进程内读取，不使用代理环境变量、不跟随重定向。
  - **CT-P3-FIX2 输出脱敏**：报告只含固定字段与枚举——顶层 `schema`/`utc`/`ok`/`error`/`checks`，校验通过后才出现 `target={host:"127.0.0.1",port}`；每项检查为 `check`、`status`、`ok`、`latency_s`、`error` 以及布尔 `model_listed`/`model_match`/`content_match`。`error` 仅取 `status_mismatch`、`response_too_large`、`invalid_json`、`json_not_object`、`schema_mismatch`、`model_not_listed`、`model_field_mismatch`、`content_mismatch`、`timeout`、`transport_error`；顶层配置错误仅 `invalid_target`、`key_rejected`。**不输出原始响应体/片段、模型 ID 列表、答案文本或输入 URL**（校验失败时不回显 URL）。
  - **结构错误与上限**：响应最多读取 64 KiB，超限为 `response_too_large`；非 JSON、非对象 JSON、字段结构不符均为显式失败并非零退出。请求体与比较规则保持（`model`、`messages`、`max_tokens`、`temperature:0`、`chat_template_kwargs.enable_thinking=false`，比较模型别名与预期内容）。
  - `test_verify.py`：标准库离线测试（20 项），覆盖 503、状态码正确但数据不符、非对象 JSON、非法 JSON、结构不符、超限响应、超时、空/空白/不安全权限/符号链接/目录/非法格式密钥、非回环、带凭据 URL 不回显、代理环境、重定向、全通过，以及坏密钥不触发假 vLLM、好密钥不进 argv；用虚构响应与标记断言 stdout/stderr 不含原始内容；密钥只用虚构值。
- 真机状态（未改变）：运行中的服务仍是本阶段早先启动的进程（`/mnt/workspace/qwen3-14b/run/server.pid`，01:42:11 CST 启动）；CT-P3-FIX2 未改 A10 上的服务或脚本，也未重新部署。FIX1 时复制到 `/mnt/workspace/qwen3-14b/verify-tools/` 的旧版 `verify.py` 只用于当时的复测，本轮未更新该副本。

## 预检（实跑，只读）

- 主机：指定 DSW A10 实例（SSH 别名 `dsw-a10`），Ubuntu 22.04.5，8 CPU，29 GiB 内存。
- GPU：NVIDIA A10 ×1，驱动 580.178.04，CUDA 13.0，总显存 23028 MiB；预检时未用 0 MiB、空闲 22588 MiB、无其他计算进程。
- 磁盘：`/` 与 `/mnt/workspace` 各 96 GiB 可用。
- 账户：系统只有 `root` 与 `nobody`，没有普通登录账户。为不改动系统设置，服务用 `setpriv --reuid=65534 --regid=65534 --clear-groups` 以 `nobody` 运行。
- 预装运行时（未新增系统依赖）：Python 3.12.13、vllm 0.27.1、torch 2.13.0+cu130、transformers 5.16.1、tokenizers 0.23.1、safetensors 0.8.0。

## 模型

- 仓库 `Qwen/Qwen3-14B-AWQ`，HF revision `31c69efc29464b6bb0aee1398b5a7b50a99340c3`，许可证 Apache-2.0；AWQ 4-bit（group 128、gemm），架构 `Qwen3ForCausalLM`，原生上下文 32768。
- 两个权重文件（约 4.99 GB 各一）SHA-256 与 HF LFS 元数据一致：`668eb0f1356638310db286f4819b223c12e3916934123f1a81b2b2c0e148c6a2`、`c3c1625df80fe01211038bfa520629ebde6adf776556aa80cd49696d986d6657`；全部 13 个文件见 [results.json](results.json)。
- 下载来源：HF 直连不可达；`hf-mirror.com` 的元数据接口可用并给出上述 revision 与 LFS SHA-256，但权重直链返回 502；最终从 ModelScope 上同名官方仓库 `Qwen/Qwen3-14B-AWQ` 下载，13 个文件的 SHA-256 与 HF LFS 值逐一比对一致。模型目录无自定义 Python 代码，`trust_remote_code` 未开启。
- 部署目录：`/mnt/workspace/qwen3-14b/{model,cache,run,logs}`，由专用脚本 `serve.sh` 启动。

## 启动

模板见 [serve.example.sh](serve.example.sh)。要点：

- 监听仅 `127.0.0.1:8766`（脚本拒绝非回环地址）；`--served-model-name ct-candidate --quantization awq --max-model-len 1024 --gpu-memory-utilization 0.85 --tensor-parallel-size 1 --max-num-seqs 1`。
- 密钥文件由 `keyfile.py` 先校验（普通文件、非符号链接、0600、属主匹配、32–256 位合法字符、非空/纯空白），不通过则不启动；合规密钥经环境变量 `VLLM_API_KEY` 注入，不出现在命令行、日志或仓库中。
- 离线环境变量 `HF_HUB_OFFLINE=1`、`TRANSFORMERS_OFFLINE=1`、`VLLM_NO_USAGE_STATS=1`；缓存与临时目录都在专用目录内。
- 实测时间：进程 01:42:11 CST 启动，01:45:06 CST HTTP 就绪（约 3 分钟）；加载权重 9.44 GiB、耗时 6.66 s；启动后显存 18071 MiB 已用 / 4518 MiB 空闲。

## 验证（实跑，仅合成短问题）

当前验证入口为 `verify.py`（标准库，仅回环、进程内读密钥与请求）：

```bash
CT_P3_KEY_FILE=/path/to/key python3 agent/a10/phase3/verify.py --base http://127.0.0.1:8766
# 或包装脚本：CT_P3_KEY_FILE=... bash agent/a10/phase3/verify.example.sh
```

逐项断言：`/health` 200、未认证 `/v1/models` 401、错误密钥 401、认证 `/v1/models` 200 且包含预期模型别名、`/v1/chat/completions` 200 且模型别名与预期内容匹配；失败非零退出，只输出上节所述固定字段/枚举 JSON（不回显响应文本、模型列表、答案或 URL）。

- 首轮部署实跑：`/health` 200；未认证 `/v1/models` 401；错误密钥 401；认证 `/v1/models` 200（`ct-candidate`，`max_model_len` 1024）；chat（`enable_thinking=false`）：「只回答一个数字：2+2等于几？」→ `4`（0.08 s）；「列出三个质数，用逗号分隔。」→ `2, 3, 5`（0.16 s）。版本指纹 `vllm-0.27.1-03ed973d`。
- CT-P3-FIX1 复测（2026-12-15T18:27:51Z，由当时的旧版 `verify.py` 生成，含模型标签/答案字段；当前脚本已改为只输出布尔与枚举）：health 200 → 未认证 401 → 错误密钥 401 → 认证 models 200 → chat 200（问题「只回答整数：17+24等于几？」，答案 `41`，0.065 s）；退出码 0，服务未重启、密钥未轮换。

离线测试：

```bash
python3 -m unittest discover -s agent/a10/phase3 -p 'test_*.py'
```

## 停止与密钥轮换

**旧版按裸 PID 停止的命令已作废并删除，不要再执行 `kill "$(cat .../server.pid)"` 或按进程名/匹配文本 kill。** 安全停止流程见 [停止工具](../phase5/stop_service.py)（默认只读；`--stop` 才显式以 Linux pidfd 发一次 SIGTERM；需以服务账户 uid 运行以核验监听 socket inode 归属、请求指标为空与 GPU 进程树；核验不通过非零退出且不发信号）。

说明：远程当前运行的 `serve.sh` 是阶段三早期版本，不含 `keyfile.py` 前置密钥校验；带校验的新版只在仓库模板 `serve.example.sh` 中，下次部署才采用。当前实例与服务未改动，见 [最终交接说明](../../HANDOVER.md)。

停止进程不等于关机；不关闭实例。**删除密钥文件本身不会轮换正在运行服务的密钥**：轮换需先停进程，删除或替换密钥文件（保持 0600，符合上述校验），重新启动后旧密钥才会失效；再用 `verify.py` 确认旧密钥被拒、新密钥可用。

## 限制与未做

- 只验证了单卡单并发、短上下文（1024）、合成短问答；未测长上下文、并发、吞吐或回答质量。
- 思考模式仅在请求里通过 `enable_thinking=false` 关闭；未配置 reasoning parser 或工具协议。
- 未接入 CycleTwin 客户端，默认离线路径（`CT_ENABLE_MODEL=0`）未改；未训练；不宣称科研验证，也不代表已评估中英文文献问答。
- 复用系统预装 vLLM/torch 运行时，未做独立虚拟环境（避免重复安装）；隔离依靠专用目录与 `nobody` 账户。
- 模型文件经 ModelScope 镜像获取（hf-mirror 大文件 502），完整性以与 HF LFS SHA-256 一致为准。
