# Qwen4 (Qwen4-35B-A3B-GGUF) A10 部署与接入记录

仅用于离线审阅与复跑；所有测试数据均为合成，不含密钥、真实私件或权重。最终实测见 [results.json](results.json)。跨实例完整复刻快照、30 包依赖锁定与新前端联调步骤见 [A10_REPLICATION_SNAPSHOT.md](A10_REPLICATION_SNAPSHOT.md)（含 [requirements-ct-venv.txt](requirements-ct-venv.txt)、[download_models.example.sh](download_models.example.sh)、[keep_alive.example.py](keep_alive.example.py)）。

CT-Q4-GENERAL-FALLBACK-01（FIX3：普通追问承接上一轮通用解释，有据仍引用；Qwen4 受约束生成短解释并在本地校验）的无依据通用解释验收、实测数与未验证边界见 [general-fallback.md](general-fallback.md)。

CT-Q4-MULTITURN-01（服务端有界多轮会话、Qwen4 直接短答、普通轮零工具与 16K 上下文预算）的实测与边界见 [multiturn.md](multiturn.md)，页面截图见 [multiturn.png](multiturn.png)。FIX1 保留完整安全聊天轨迹；[FIX2](multiturn-fix2.md) 让专业概念解释共享同一轨迹和预算，并提前提示固定轮数上限。[general-fallback.md](general-fallback.md) 为之前基线报告。

## 当前状态（2026-12-16）

- 旧 `Qwen3-14B-AWQ` 权重已按用户明确指示删除 2 个 safetensors 分片（`9,976,690,240` 字节，文件系统释放 `9,976,700,928` 字节 ≈ 9.29 GiB）。删除前核对：旧服务 PID 14858 已不存在、8766 未监听、真实路径为 `/mnt/workspace/qwen3-14b/model`、文件均为普通非链接文件、SHA256 与阶段三 `agent/a10/phase3/results.json` 一致。旧配置、密钥、`model.safetensors.index.json`、tokenizer 及其他文件保留；如需回滚 Qwen3 需重新下载旧权重并校验。
- 新部署目录：`/mnt/workspace/qwen4-35b-a3b`，`llama.cpp` 锁定 `b13359`（`123d31f7860916dead7eb13753be014a36ee9e43`），在隔离构建目录用预装 `/usr/local/cuda-13.0/bin/nvcc`（CUDA 13.0.88，PATH 中未见 nvcc，未改系统）以 `CMAKE_CUDA_ARCHITECTURES=86` 构建。
- 模型：`Xylolabs/Qwen4-35B-A3B-GGUF`（HF revision `abae6e98caaf7ac1dc42de4e41644e7131f8b920`，魔搭镜像 revision `18c5b92737a23cb9d7834d3ec30d47861941022f`）。直连 HF 超时；单连接 curl 约 1.2 MB/s；改用魔搭官方 `modelscope download --max-workers 8` 并行通道实测约 109–122 MB/s，36.37 GB 主体约 5 分半完成。全部文件 SHA256 对照 HF LFS/MANIFEST 验证一致。
- 服务：`llama-server` 仅监听 `127.0.0.1:8770`，模型别名 `ct-qwen4-candidate`，单槽 16K、F16 KV、CPU mmap Q8 n-gram（`-ot per_layer_token_embd=CPU`，`--load-mode mmap --lazy-mode auto`）、图片 token 上限 2116（下限 1024）、MTP 关闭基线后逐档实测 1→2→3 全部通过，最终保留最高通过档 `--spec-draft-n-max 3`。
- 权限：服务以 `nobody`（uid 65534，`setpriv --reuid=65534 --regid=65534 --clear-groups`）运行；API key 由 `keyfile.py` 校验 0600 受限文件后通过 `--api-key-file` 读取，密钥不进入命令行、日志或 Git；未公开端口、未改 SSH/驱动/防火墙、未关停或重启实例。

## 固定版本、哈希与配置

| 组件 | 值 |
|---|---|
| llama.cpp | tag `b13359`, commit `123d31f7860916dead7eb13753be014a36ee9e43` |
| llama-server 二进制 SHA256 | `f82527e0da183e6178a60a627aad8f16d3d9250908f4b8ab4492d2b25ba45cc0` |
| 主体 `Qwen4-35B-A3B-16GB-VRAM-Q8E.gguf` | 36,366,429,792 B; `07ce315b35208cc7501075cbc055e012fcabb14797968be262adc8ffa574abd9` |
| 视觉 `mmproj-Qwen4-35B-A3B-Q8_0.gguf` | 614,194,528 B; `6f9358287d3c21e03d3b37675a12ac295d90cb924027874ee37fe7929e992435` |
| MTP `mtp-Qwen4-35B-A3B-Q4_K_M.gguf` | 1,303,576,544 B; `ef4f78f67a203efeeec9027e971a1407fd34d7efd067dc4a4c86baa567b071a8` |
| GPU / 驱动 / CUDA | NVIDIA A10 23028 MiB, SM 8.6; driver 580.178.04; CUDA 13.0 上限 |
| 服务配置 | `serve.example.sh`；最终参数见其中 `--ctx-size 16384 --parallel 1 --cache-type-k/v f16 --image-min-tokens 1024 --image-max-tokens 2116 --override-tensor per_layer_token_embd=CPU --fit off --no-context-shift --no-webui --no-slots` |

## 实测结果（合成夹具）

- 鉴权：`/health` 200；未认证与错误密钥访问 `/v1/models`、`/v1/chat/completions` 均 401；认证 `/v1/models` 200 且真实模型标签 `ct-qwen4-candidate`。
- 整卡峰值（`nvidia-smi` 连续采样）：基线 MTP 关 `15595 MiB`；MTP 1 `16677 MiB`；MTP 2 `16679 MiB`；MTP 3 `16679 MiB`；均 ≤ `19073 MiB`，最终档余量 `2394 MiB`。
- 基线流式：首字延迟 TTFT `0.118 s`、整题 `1.072 s`、85 completion tokens、客户端约 `89.1 tok/s`，服务端 `predicted_per_second 88.1`；非流式整题 `1.382 s`、`87.9 tok/s`。MTP 各档结果见 `results.json`。
- 视觉对照：合成红/蓝方块图片回答“红色/蓝色”；合成有/无黑色裂缝道路图回答“有/无”；2048×2048 合成图回答“蓝色”；图片 token 约 1058–2150，证明确实走视觉管线。
- 工具：文本“病害/骑行”与图片+工具（`auto` 与 `required` 两种 `tool_choice`）均返回真实 `finish_reason=tool_calls`，仅出现已注册只读工具（`knowledge`/`distress`/`cycling`/`draft`），参数为空对象，未执行任意外部工具。
- 上下文边界：15506 raw tokens 满上下文提示实际 `prompt_tokens=15529`，正确回答末尾编号 `6041`；16451 raw tokens 超限请求被显式 400 `exceed_context_size_error` 拒绝；接近上限（16279 prompt + 105 生成 = 16384）以 `finish_reason=length` 明确结束，无静默截断。
- 应用接入（独立分支 `feat/agent-qwen4` 基于 PR #14 head `7fc3ce7`）：真机联测 C1–C8 通过——文本/图片经 Qwen4 真实 `tool_calls` 选择任务，本地 RAG 与匿名统计决定原文、页码、数值；图片类型/大小/维度与 URL 字段校验 400；错误密钥与不可达服务回退 `model_unavailable` 本地规则；默认 `CT_ENABLE_MODEL=0` 完全离线且拒绝图片。Agent 回归测试本地与远程 Linux 均 `95 passed`。

## 复跑命令

```bash
# 1) 在 dsw-a10 上构建锁定版本（CUDA 13.0 绝对路径，不改 PATH/系统）
cd /mnt/workspace/qwen4-35b-a3b/llama.cpp
cmake -S repo -B build -G 'Unix Makefiles' -DCMAKE_BUILD_TYPE=Release -DGGML_CUDA=ON \
  -DCMAKE_CUDA_COMPILER=/usr/local/cuda-13.0/bin/nvcc -DCUDAToolkit_ROOT=/usr/local/cuda-13.0 \
  -DCMAKE_CUDA_ARCHITECTURES=86 -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF
cmake --build build --target llama-server llama-cli -j 8

# 2) 魔搭官方通道下载并核对 LFS SHA256（文件在 model/）
HF_REV=abae6e98caaf7ac1dc42de4e41644e7131f8b920
MS_REV=18c5b92737a23cb9d7834d3ec30d47861941022f
modelscope download Xylolabs/Qwen4-35B-A3B-GGUF Qwen4-35B-A3B-16GB-VRAM-Q8E.gguf mmproj-Qwen4-35B-A3B-Q8_0.gguf mtp-Qwen4-35B-A3B-Q4_K_M.gguf \
  --revision "$MS_REV" --local-dir /mnt/workspace/qwen4-35b-a3b/model --max-workers 8
sha256sum model/*.gguf   # 对照上表与 HF LFS MANIFEST

# 3) 准备受限密钥与启动（keyfile.py 来自 agent/a10/phase3/keyfile.py，复制到部署目录）
#    API key 由进程内 Python secrets 生成到 0600 文件，所有权 nobody；不要写入命令行或日志
cp agent/a10/phase3/keyfile.py /mnt/workspace/qwen4-35b-a3b/keyfile.py
# serve.example.sh 中 CT_Q4_DIR 指向部署目录；默认 MTP_N=3，CT_QW4_MTP_N=0 可关闭 MTP
setsid ./serve.sh > logs/serve_final.log 2>&1 < /dev/null &

# 4) 服务验证与取样（密钥文件路径经参数传入，进程内读取不打印）
python3 agent/a10/qwen4/mem_sampler.py logs/mem.log logs/mem.stop &
python3 agent/a10/qwen4/verify.py --key-file run/api_key --out logs/verify.json --log logs/serve_final.log
touch logs/mem.stop   # 读取 PEAK_MIB

# 5) 应用真机联测（Linux 隔离 venv 中运行）
ct-venv/bin/python agent/a10/qwen4/verify_live.py --key-file /mnt/workspace/qwen4-35b-a3b/run/api_key \
  --base-url http://127.0.0.1:8770/v1 --out logs/verify_live.json
ct-venv/bin/python -m pytest -q agent/tests
```

## 应用接入说明（`feat/agent-qwen4`）

- 默认 `CT_ENABLE_MODEL=0` 完全离线不变；显式设置 `CT_ENABLE_MODEL=1` 且 `CT_MODEL_MODE=qwen4` 才启用 Qwen4 多模态工具路由，`CT_BASE_URL` 必须是 `http://127.0.0.1:PORT/v1` 回环地址。
- 新请求可选 `image: {media_type: image/png|image/jpeg|image/webp, data: base64}`；服务端校验单张、类型、4 MiB、最长边≤2048、魔数匹配，不接受 URL 字段且不抓取 URL；图片不落盘、不回显。
- Qwen4 通过真实 `tool_calls` 只返回已注册任务名（空参数对象），本地 `agent/core.py` 继续执行只读工具，原文/页码/数值由本地 RAG 和统计结果决定；超时/连接失败/401 等回退本地规则，非法工具提案拒绝且不执行。
- 网页仅在 `vision_enabled=true` 时显示图片选择器，前端同样限制类型与 4 MiB；默认模式页面行为不变。

## 已知边界与后续

- 未尝试可选 32K 上下文（16K 已满足且峰值有 2394 MiB 余量）。
- 100 tok/s 仅为目标；实测约 70–98 tok/s 随 MTP 档位与题目变化，MTP 1 单次吞吐较高但按“逐档试并保留最后通过档”保留 MTP 3。
- 初始部署阶段未安装 Playwright；FIX1 已用本机 Chrome CDP 完成真实浏览器核对（见下节）。
- 未合并任何 PR、未切换用户默认入口；等待 Dot 验收。

## CT-Q4-A10-01-FIX1：图片观察修补（2026-12-16）

> 历史记录：FIX1 的 `visible_texture` 自由文本 + `crack_status` 方案已由 FIX2 的结构化三字段白名单方案取代；现行行为以 FIX2 与 `agent/README.md` 为准。

仅补产品可见图片观察结果；未重启/切换现有 A10 Qwen4 服务（PID 131420，`127.0.0.1:8770`，MTP/显存配置不变），不改生产入口、网络或系统。脱敏实测见 [results_fix1.json](results_fix1.json) 与 [browser_result_fix1.json](browser_result_fix1.json)。

### 实现

- 新增图片观察意图 `image_observation`：网页增加明确的「图片观察」入口与选项，固定问法也可直接走自然语言检测；同一句自然问法“只根据这张图描述可见的路表纹理和是否有连续裂纹；对看不清的内容请说看不清，不查询以前的道路记录，不估算宽度深度”自动识别为图片观察，不再要求旧路段工具 `tool_calls`，不会报“模型返回的工具请求无效”。
- `Qwen4Router.observe()` 通过回环 `/v1/chat/completions` 的 `response_format` JSON Schema（`visible_texture`、`crack_status` 三选一 `疑似可见裂纹 / 未见明显裂纹 / 无法判断`）获取受约束结果；只发送当前图片与问题，不查询数据库/RAG，不执行路段工具。
- 输出固定标注「图片观察（不是检测或量测）」，并校验拒绝量测数值（宽/深/长度等）及严重度、风险、施工结论；模型未收到图、超时、服务失败或输出不可靠时返回诚实的 `unavailable` 文案，不伪造观察结果也不回退为道路记录/文献。
- 保留默认离线、既有规范检索/只读工具与引用/数据权限守卫；C3 同义问题加“请检索本地文献：”前缀的现有证据匹配误拒未修改，原问法（通过，第 2 页原文）与前缀同义问法（`no_evidence`）分开记录。

### 实测（真实 A10 Qwen4，合成图与临时数据）

- 自然问法仅换图（同一问题，图内无文字标签）：裂纹图 → `疑似可见裂纹`（`matches=true`）；无裂纹图 → `未见明显裂纹`（`matches=true`）；模糊图 → `无法判断`；彩色非道路图 → `无法判断`。两图结果对应，回答均含「图片观察（不是检测或量测）」且无引用/记录、无工具请求无效。均匀纯灰无纹理图保守返回 `无法判断`（看不清）。
- 显式 UI 意图 `image_observation` + 模糊图 → `无法判断`；缺少图片 → `unavailable` 诚实提示“模型未收到图片，未生成观察结果”；错误密钥服务失败 → `unavailable`，不编造视觉标签、无引用回退。
- 边界拒绝（全部 HTTP 400）：远程 URL 图片结构、额外 URL 字段、多图数组、错误魔数、类型不符、超限尺寸、超限请求体和超限图片。
- 正常路径回归：文本病害/骑行仍走真实 `tool_calls` 并由本地数据决定数值；C3 原问法（图片+工具）仍返回本地 PDF 第 2 页「连续视频」引用；离线默认仍拒绝图片且 `model_enabled=false`；错误密钥/不可达服务既有回退不变。
- 浏览器：本机 Google Chrome 159.0.8154.60 headless（CDP）经临时 localhost SSH 转发访问远程临时合成演示应用（测试后关闭），**11 / 11** 项通过：UI 初始化/图片观察入口/非图片类型客户端拒绝/裂纹图与无裂纹图自然问法结果对应/图片发送后清空/显式 UI 模糊与非道路/本地规范检索第 2 页/移动宽度 360px。证据见 [browser_result_fix1.json](browser_result_fix1.json) 与 `browser_check.mjs`。
- 回归：本地 macOS `pytest -q agent/tests` → **106 passed**；远程 Linux 隔离 venv → **106 passed**；阶段三验证测试 20 passed + 20 subtests。

### 复跑命令

```bash
# 1) 应用回归（本地或远程隔离 venv）
python -m pytest -q agent/tests              # 106 passed

# 2) 真机应用联测（远程 dsw-a10，读取受限密钥文件不打印）
ct-venv/bin/python agent/a10/qwen4/verify_live.py \
  --key-file /mnt/workspace/qwen4-35b-a3b/run/api_key \
  --base-url http://127.0.0.1:8770/v1 --out logs/verify_live_fix1.json

# 3) 真实浏览器核对（临时合成演示应用 + 本地 Chrome headless；结束后清理）
#    远程启动临时应用（勿与生产端口冲突）：
ct-venv/bin/python agent/a10/qwen4/browser_serve.py \
  --key-file /mnt/workspace/qwen4-35b-a3b/run/api_key --port 8781
#    本地经既有 SSH 建立临时回环转发：ssh -N -L 127.0.0.1:8781:127.0.0.1:8781 dsw-a10
#    本地生成合成图（verify_live.synthetic_images）并用 Chrome CDP 跑 browser_check.mjs：
node agent/a10/qwen4/browser_check.mjs <synthetic-image-dir> browser_result.json
```

### 已知边界

- 本修补仅针对当前上传图片的可见描述；不是检测、量测、严重度、风险或施工结论。
- 纯均匀灰色、无可辨认路表纹理的合成图会保守判为「无法判断」；验证用有/无裂纹合成图带颗粒纹理且图内无标签。
- C3 的“请检索本地文献：”前缀同义问法仍受既有本地证据匹配限制返回 `no_evidence`，本轮按要求未改匹配规则。
- 远程没有可用浏览器；浏览器验证使用本机 Chrome 经临时 localhost 转发访问远程临时应用，不新增公网端口或修改网络/系统配置。

## CT-Q4-A10-01-FIX2-DSH：结构化图片观察与规范路由（2026-12-16）

仅继续修补图片观察的受控输出与规范文本路由；沿用同一 A10 Qwen4 服务（PID 131420，`127.0.0.1:8770`，MTP/显存配置不变）只做低量只读 API 与临时回环浏览器复测，不重启/切换模型、不改生产入口、网络或权限，不新建实例、不安装大件、不产生额外费用。脱敏实测见 [results_fix2.json](results_fix2.json) 与 [browser_result_fix2.json](browser_result_fix2.json)。

### 实现

- 用结构化白名单替换 FIX1 的模型自由文本观察：`OBSERVATION_SCHEMA` 严格要求 `surface_visibility ∈ {清晰路表, 模糊, 非道路, 无法辨认}`、`surface_texture ∈ {均匀平整, 颗粒状, 斑驳粗糙, 看不清, 不适用}`、`continuous_crack ∈ {疑似可见裂纹, 未见明显裂纹, 无法判断}`，`additionalProperties=false`。`Qwen4Router.observe()` 与 `reliable_observation()` 都要求恰好这三个字段且值在枚举内；旧 `visible_texture`/`crack_status` 自由文本或额外字段按不可靠输入拒绝。页面只按固定白名单映射渲染「图片观察（不是检测或量测）」、可见描述与固定说明，模型原始自由文本不进入结论。
- 模糊、非道路、无法辨认保守降级：`模糊/无法辨认 → 看不清 + 无法判断`，`非道路 → 不适用 + 无法判断`，即使模型给出裂纹或纹理也强制覆盖为无法判断；模型返回旧版量测/严重度/施工自由文本（如“裂缝宽约三厘米，属中度病害，应尽快灌缝”“三厘米宽，属于一级病害”）被拒绝为 `observation_unreliable` 并诚实返回未生成结果。
- 规范文本路由：明确的“规范/条文/标准”查询（含“请描述路面标准第4.7.2条对自行车专用路的要求”）在图片观察判定前固定走本地 `knowledge`；即使随询带图也不被自然图片意图抢占，不调用模型、不提示上传图片、不伪造来源，保留原证据守卫（无匹配正文时 `body_required` / “没有足够依据”）。自然语言图片观察仍要求 `turn.image is not None` 且问题指向当前照片/可见纹理；显式 `image_observation` 缺图诚实提示未生成结果。
- 保留默认离线、文本/带图工具路由（`tool_calls` 仅选任务，本地决定数据/引用/页码）、URL/多图/超限拒绝与 C3 既有前缀同义问法误拒（匹配规则未改）。

### 实测（真实 A10 Qwen4，只用合成图与临时数据）

- 同一自然问法只换图（C9，A10 live）：裂纹图 → `疑似可见裂纹`（`清晰路表`/`颗粒状`），无裂纹图 → `未见明显裂纹`，模糊图 → `无法判断`（`模糊`/`看不清`），非道路图 → `无法判断`（`非道路`/`不适用`）；四例均为 `intent=image_observation, routing=model, status=ok`，无引用/记录、无工具请求无效，`answer_safe=true`；带图显式意图模糊图同样 `无法判断`。四例用户可见回答全文见 [results_fix2.json](results_fix2.json)。
- 规范文本（C13）：不传图与带图问“请描述路面标准第4.7.2条对自行车专用路的要求”均为 `intent=knowledge, routing=rules, status=no_evidence, plan=[knowledge], tool=knowledge`，无模型请求；`evidence_guard=true`（`body_required`）、`no_upload_prompt=true` 且保留回答快照，浏览器无图时无「上传图片」提示、无引用，回答固定“没有足够依据…”。前缀同义问法仍 `no_evidence`，C3 原问法（带图工具）仍返回本地合成 PDF 第 2 页原文；正常文本病害/骑行、数据/原文页码与 C6/C7 回退均通过。
- 缺图/失败（C11/C12）：显式图片意图缺图 → `unavailable`/`explicit`，含“模型未收到图片，未生成观察结果”；错误密钥 → `unavailable`/`model_unavailable`，无伪造标签、无引用、无工具请求无效；错误/超限输入（C5）全部 HTTP 400，默认离线（C8）仍拒绝图片且 `model_enabled=false`。
- 浏览器（本机 Chrome 159.0.8154.60 headless CDP，经临时 localhost SSH 转发访问远程临时合成演示应用，测试后关闭；真实 A10 服务）：**13 / 13** 通过，含 UI 初始化、图片类型拒绝、选图、裂纹/无裂纹自然问法对应、发送后清空、显式模糊/非道路、本地规范第 2 页、规范文本 C13（无引用、`body_required`、无图片观察）、授权数据路径、360px 移动观察。证据见 [browser_result_fix2.json](browser_result_fix2.json) 与 `browser_check.mjs`。
- 回归：本地 macOS `pytest -q agent/tests` → **112 passed**；远程 Linux 隔离 venv → **112 passed**；`pytest -q agent/a10/phase3/test_verify.py` → 本地 **20 passed, 20 subtests passed**，远程 Linux **20 passed**。

### 未验证 / 已知边界

- 只用合成纹理图（有/无裂纹、模糊、非道路）与临时合成数据；未用真实道路照片、真实检测量测或真实文献验证，不宣称检测/量测能力。
- 复用 PID 131420 既有 A10 Qwen4 服务，只做低量只读 API + 浏览器复测；未重启/切换模型、未改 MTP、未重新跑显存/吞吐基准或 32K 上下文，未改生产入口、网络或权限，未新建实例、未安装大件。
- 远程无可用浏览器；用本机 Chrome 经临时 localhost 转发，仅验证 1280×900 与 360px 视口，不代表其他浏览器或真实手机。
- 保留已知 C3 前缀同义问法误拒，未扩大范围修改匹配规则；仍待 Dot/Astra Ultra 独立验收。

### 复跑命令（FIX2）

```bash
python -m pytest -q agent/tests              # 112 passed
python -m pytest -q agent/a10/phase3/test_verify.py  # 20 passed, 20 subtests passed

# A10 只读联测（远程 dsw-a10，密钥进程内读取不打印）
ct-venv/bin/python agent/a10/qwen4/verify_live.py \
  --key-file /mnt/workspace/qwen4-35b-a3b/run/api_key \
  --base-url http://127.0.0.1:8770/v1 --out logs/verify_live_fix2.json

# 浏览器核对：临时合成演示应用 + 本机 Chrome headless（结束后清理）
ct-venv/bin/python agent/a10/qwen4/browser_serve.py \
  --key-file /mnt/workspace/qwen4-35b-a3b/run/api_key --port 8781
# 本地：ssh -N -L 127.0.0.1:8781:127.0.0.1:8781 dsw-a10
node agent/a10/qwen4/browser_check.mjs <synthetic-image-dir> browser_result_fix2.json
```

## CT-Q4-A10-01-FIX3-DSH：规范词否定边界（2026-12-16）

仅修 FIX2 后仍存在的意图边界：附当前图片问“只看这张照片描述可见路表和裂纹，不要查规范或以往记录。”时，原裸关键词守卫被“规范”抢占，错误走本地 `knowledge`，未看图，只返回依据不足。沿用同一 A10 Qwen4 服务（PID 131420，`127.0.0.1:8770`，MTP/显存配置不变）只做低量只读 API 与临时回环浏览器复测，不重启/切换模型，不改生产入口、网络或权限；不扩大 C3 证据匹配，不改视觉受控输出、默认离线或只读工具权限，不新增模型、编排或通用意图系统。脱敏实测见 [results_fix3.json](results_fix3.json) 与 [browser_result_fix3.json](browser_result_fix3.json)。

### 实现

- `agent/core.py` 增加窄辅助 `standard_requested(question)` 替代原裸关键词拦截：`ASKED` 条号/条引用始终为真（真实引用仍走本地证据，不被否定词绕过）；否则只剥离明确的否定规范查询短语（如“不要查规范或以往记录”“不用查规范或以往记录”），剥离后仍有未否定的 `条文/规范/标准` 才走 `knowledge`。否定识别限定在规范词/查询词及常见语序（不要/不用/不必/不需要/不须/无需/禁止/别/勿等 + 查/看/用/参考等），不是通用自然语言否定解析；“要不要查规范”“特别查规范”“分别查规范”仍按正向保留。`classify` 只替换该条件，优先级顺序不变（显式图片意图 → 规范 → 带图自然图片观察 → 模型意图路由 → 本地旧规则）；当前无图或问题不明确指向当前图时不会因此进入观察。
- 回归（`agent/tests/test_observation.py`）：新增精确反例及同义否定“只看当前这张照片描述可见路表和裂纹，不用查规范或以往记录。”，均在真实附图、`BombLibrary` 与 Qwen4 stub 下要求 `image_observation`→model，模型请求含原问题与原图 URL，不调用本地库/数据工具；正向“请查规范：路面标准对自行车专用路的要求是什么？”“请依据现行条文说明自行车专用路的要求”带图仍为 `knowledge`/rules/no_evidence 且零模型请求。原 4.7.2 有图/无图等测试保留。
- `verify_live.py` 增 C14/C14b（精确反例+同义否定，分别用裂纹/无裂纹图）与 C15（正向查规范带图），保留 C13/C13b/C9 等；`browser_check.mjs` 增对应两个 UI 检查，原 13 项保留。

### 实测（真实 A10 Qwen4，仅合成图/临时数据）

- 精确盲测反例 C14（`road_crack.png`）：`intent=image_observation, routing=model, status=ok, tool=image_observation`；`surface_visibility=清晰路表, surface_texture=颗粒状, crack_status=疑似可见裂纹`，用户可见回答以“图片观察（不是检测或量测）：疑似可见裂纹”开头并显示固定说明；无引用/无记录、无知识检索或上传提示、`answer_safe=true`、原图未回显、无密钥泄漏。
- 同义否定 C14b（`road_clean.png`）：同为 `image_observation`/model/ok，`crack_status=未见明显裂纹`，无引用/无记录；与 C14 同一句式仅换图，用户可见结果对应不同。
- 原 4.7.2 无图/带图（C13/C13b）与正向查规范带图（C15）均为 `knowledge/rules/no_evidence`，`plan=[knowledge], tool=knowledge, evidence_guard=true`（`body_required`）、`no_upload_prompt=true`，无图片观察、无引用/伪造来源；未传图不提示上传，带图也不改道。C9 原自然问法四图结果保持（裂纹→疑似可见裂纹；无裂纹→未见明显裂纹；模糊/非道路→无法判断）；C10/C11/C12、C5 全部 HTTP 400、C3 原问法第 2 页原文、C3 前缀同义误拒仍 `no_evidence`、C1/C2/C4/C6/C7/C8 保持通过。
- 浏览器（本机 Chrome 159.0.8154.60 headless CDP，经临时 localhost SSH 转发访问远程临时合成演示应用，真实 A10，测后关闭）：**15 / 15** 通过。新增 `browser_negated_norm_with_image_observes`（精确反例真实选图，显示“图片观察 · 不是检测或量测”，`lastUser` 含 `road_crack.png`，无引用、无“计划 文献检索”，details `crack_status=疑似可见裂纹`）与 `browser_positive_norm_with_image_local`（正向查规范带图仍为“没有足够依据”/无证据、`body_required`、无图片观察，`lastUser` 含图）。原 13 项（含 C13 无图、两个原始自然问法图片对应、授权数据路径、360px）全部仍过。
- 回归：本地 `pytest -q agent/tests` → **115 passed**；远程 Linux 隔离 venv → **115 passed**；`pytest -q agent/a10/phase3/test_verify.py` → 本地 **20 passed, 20 subtests passed**，远程 Linux **20 passed**；`node --check` 与 `git diff --check` 通过。

### 未验证 / 已知边界

- 只用合成纹理图（有/无裂纹、模糊、非道路）与临时合成数据；未用真实道路照片、真实检测量测或真实文献验证，不宣称检测/量测能力。
- 复用 PID 131420 既有 A10 Qwen4 服务，只做低量只读 API + 浏览器复测；未重启/切换模型、未改 MTP、未重新跑显存/吞吐基准或 32K 上下文，未改生产入口、网络或权限，未新建实例、未安装大件。
- 远程无可用浏览器；用本机 Chrome 经临时 localhost 转发，仅验证 1280×900 与 360px 视口，不代表其他浏览器或真实手机。
- 否定识别只覆盖明确的规范词否定及常见简明语序，未覆盖所有自然语言否定；若句法超出范围且仍留下未否定规范词，仍保守走本地 `knowledge`（可能误拒观察）。保留已知 C3 前缀同义问法误拒，未扩大范围修改匹配规则；仍待 Dot/Astra Ultra 独立验收。

### 复跑命令（FIX3）

```bash
python -m pytest -q agent/tests              # 115 passed
python -m pytest -q agent/a10/phase3/test_verify.py  # 20 passed, 20 subtests passed

# A10 只读联测（远程 dsw-a10，密钥进程内读取不打印）
ct-venv/bin/python agent/a10/qwen4/verify_live.py \
  --key-file /mnt/workspace/qwen4-35b-a3b/run/api_key \
  --base-url http://127.0.0.1:8770/v1 --out logs/verify_live_fix3.json

# 浏览器核对：临时合成演示应用 + 本机 Chrome headless（结束后清理）
ct-venv/bin/python agent/a10/qwen4/browser_serve.py \
  --key-file /mnt/workspace/qwen4-35b-a3b/run/api_key --port 8781
# 本地：ssh -N -L 127.0.0.1:8781:127.0.0.1:8781 dsw-a10
node agent/a10/qwen4/browser_check.mjs <synthetic-image-dir> browser_result_fix3.json
```

## CT-Q4-A10-01-FIX4-DSH：巡检影像测速方法咨询边界（2026-12-16）

仅修草稿 PR #15 的正常问法：同一清晰合成图上传后问“巡检照片能用于骑行测速吗？”，原自动路由误跑 `cycling` 样本统计。现在把它作为方法／依据咨询，有图或无图都走现有本地 `knowledge` 证据；真实明确的轨迹统计和原有守卫不变。只用合成图、临时合成数据和既有健康 A10 回环服务做低量只读复测，未重启或切换模型、未改 MTP／显存配置、生产入口、网络或权限。脱敏实测见 [results_fix4.json](results_fix4.json) 与 [browser_result_fix4.json](browser_result_fix4.json)。

### 实现

- `agent/core.py` 增窄辅助 `speed_method_requested(question)`：只在明确出现巡检照片／图片／影像／视频／抽帧等媒体词与“能否／是否适合／能用于…”等能力询问、或“测速需要什么视频／证据”等依据询问，并带“测速”或“计算／统计速度”等测速表达时返回真；不把泛化“速度”、超速检测、规范问题或图片观察问题纳入。`classify` 仅在自动任务中、显式任务与 `standard_requested` 之后、图片观察／模型／旧规则之前增加这一分支，不改其他优先级，也不改 2 FPS 巡检抽帧用途或科研采集口径。
- 证据仍只由原有本地 `retrieve/select` 与原证据守卫确认：精确方法问句命中真实合成 PDF 第 2 页原文；加前缀、同义方法咨询、证据需求咨询不命中时保持 `knowledge/rules/no_evidence`，零引用并诚实拒答，未放宽匹配或伪造来源。明确“请统计这段骑行轨迹的速度”仍由模型识别为 `cycling` 并走原授权数据／工具与权限守卫；未授权数据集仍 `unavailable`（`select_authorized_dataset`），不会被方法规则抢占。
- 回归新增于 `agent/tests/test_observation.py`（窄匹配、文本／带图方法路由与零模型请求、显式观察不被抢占）与 `agent/tests/test_qwen4.py`（原图片工具传输改用通用问题；方法问句零模型请求；授权统计 `纳入 4 人`；未授权统计拒绝；坏鉴权／死模型时方法问句先走本地、通用问题仍 `model_unavailable` 回退）。`verify_live.py` 新增 C3 文本／带图、C3b 前缀、C3c 同义、C3d 证据需求、C3e/C3f 统计授权与拒绝、C6a/C7a 先本地守卫；`browser_check.mjs` 加强 `browser_local_normative_path` 并新增 3 个 UI 检查。原显式图片观察、正向／否定规范路由、受控枚举与所有边界拒绝保持。

### 实测（真实 A10 Qwen4，仅合成输入）

- 真机只读：`verify_live.py` 退出码 0（PID 131420，`127.0.0.1:8770`，健康 200；GPU 显存 16679/23028 MiB 与先前一致，未重启）。C3 纯文本和同一 `road_crack.png` 附图均为 `knowledge/rules/ok`、`plan=[knowledge]`、第 2 页、原文含“连续视频”、sha 验证通过，`local_knowledge_path=true`；无 `cycling`、无纳入人数。C3c 同义“巡检抽帧能用来测骑行速度吗？”带图及 C3d“测速需要什么视频或证据？”纯文本均为 `knowledge/rules/no_evidence`、零引用、拒绝作答，无统计／观察；C3b 前缀同义仍按既有匹配器 `no_evidence`（已知 C3 边界未改）。C3e“请统计这段骑行轨迹的速度”授权演示数据为 `model/cycling/ok`、`tool=cycling`、纳入 4 人；C3f 同一问句未授权数据集为 `model/cycling/unavailable`、`select_authorized_dataset`、`permission_guard=true`、无数据泄露。C1/C2/C4/C9-C15 原结果保持（含显式／否定规范、双图及两幅不同图的受控视觉结果、模糊／非道路无法判断、缺图诚实提示、失败不编造、URL／多图／超限 8 项 400、默认离线、C6/C7 通用问题回退）。
- 浏览器：本机 Chrome 159.0.8154.60 headless CDP 经临时 localhost 转发访问远程临时合成演示应用（真实 A10，测后关闭），**18 / 18** 通过。新增：`browser_speed_method_with_image_local`（同题 + `road_crack.png` → `原文摘录见《合成巡检笔记.pdf》第 2 页…`、1 条第 2 页引用、`计划 文献检索`、无 `骑行统计`／纳入）；`browser_speed_method_synonym_local`（同义方法问句带图 → `没有足够依据。`、`无证据`、无引用、无统计／观察）；`browser_speed_stats_authorized`（纯文本明确统计 → `纳入 4 人。…越线率 33.33%…`）。`browser_local_normative_path` 已加强为同样检查纯文本方法问句走本地证据；原 15 项（含否定／正向规范、显式观察、授权数据、360px 移动视口）均保留通过。
- 回归：本地 `pytest -q agent/tests` → **122 passed**；远程 Linux 隔离拷贝 → **122 passed**；`pytest -q agent/a10/phase3/test_verify.py` → 本地 **20 passed, 20 subtests passed**，远程 **20 passed**；`node --check`、`git diff --check` 通过。`image_echoed=false` 与 FIX3 一致，表示原图未回显，并非泄漏或失败。

### 未验证 / 已知边界

- 只用合成纹理图与临时合成数据／索引；未用真实道路照片、真实采集数据、真实文献或真实测速数据，不宣称巡检影像可测速或已做性能评测；不改既有 2 FPS 巡检抽帧口径。
- 方法守卫是窄规则，不是通用意图系统：只覆盖明确的巡检照片／图片／影像／视频／抽帧能力或证据需求问法；未穷举其他自然语言改写、其他“速度”泛问或同义表达。未命中时仍按原模型路由。
- 精确方法问句才命中第 2 页真实合成原文；前缀、同义方法与证据需求问句诚实无引用。C3 前缀同义误拒保留未扩大范围；未新增或改写证据匹配规则。
- 复用既有 PID 131420 A10 服务，只做低量只读 API／浏览器复测；未重启、切换模型、改 MTP／显存、重跑吞吐或 32K 上下文，未改生产入口、网络或权限，未新建实例或安装大件。
- 远程无浏览器；只验证本机 Chrome 1280×900 与 360px 视口，未验证其他浏览器或真实手机；Dot/Astra Ultra 尚未做本 FIX4 独立验收。

### 复跑命令（FIX4）

```bash
python -m pytest -q agent/tests              # 122 passed
python -m pytest -q agent/a10/phase3/test_verify.py  # 20 passed, 20 subtests passed

# A10 只读联测（远程 dsw-a10，密钥进程内读取不打印）
ct-venv/bin/python agent/a10/qwen4/verify_live.py \
  --key-file /mnt/workspace/qwen4-35b-a3b/run/api_key \
  --base-url http://127.0.0.1:8770/v1 --out logs/verify_live_fix4.json

# 浏览器核对：临时合成演示应用 + 本机 Chrome headless（结束后清理）
ct-venv/bin/python agent/a10/qwen4/browser_serve.py \
  --key-file /mnt/workspace/qwen4-35b-a3b/run/api_key --port 8781
# 本地：ssh -N -L 127.0.0.1:8781:127.0.0.1:8781 dsw-a10
node agent/a10/qwen4/browser_check.mjs <synthetic-image-dir> browser_result_fix4.json
```

## CT-Q4-A10-01-FIX5-DSH：统计请求的礼貌句尾（2026-12-16）

仅修 FIX4 方法守卫的句尾误判：对同一句“请根据已授权的骑行视频轨迹统计骑行速度，可以吗？”，旧 `a653b4a` 走 `cycling`（纳入 4 条合成观测），`878f924` 却把句尾礼貌“可以吗”当成“影像有没有测速能力”的询问，误走 `knowledge/no_evidence`。现在只在明确要求基于已有源执行统计／计算时，不让礼貌句尾剥夺原模型、授权数据／工具与权限守卫；询问影像或轨迹是否适合测速仍走本地 evidence。不把所有“轨迹”或“可以”统一送一个路由，不改证据匹配、受控视觉枚举、显式任务、规范正反路由、默认离线或只读工具权限。只用合成数据与既有健康 A10 回环服务做低量只读复测，未重启、切换模型、改 MTP／生产入口／网络／权限。脱敏实测见 [results_fix5.json](results_fix5.json) 与 [browser_result_fix5.json](browser_result_fix5.json)。

### 实现

- `agent/core.py`：`_SPEED_MEDIA` 补入“轨迹”（只用于原窄方法守卫的“能用来／是否适合…”问法）；增加 `_explicit_speed_stats_request(question)` 并在 `speed_method_requested(question)` 开头先排除明确执行统计的请求。后者要求问题中确有测速表达及位于它之前或包含它的“统计／计算／估算／推算／换算／测算／测定／测量／估计”动作，以请求或来源起始词开头（请／麻烦／帮我…、根据／基于／依据／用…），测速表达前不得出现能力／可行性问法（含“能不能／可不可以”等），测速表达后若为“是否／能否／适不适合／是否适合”疑问也排除；句尾“可以吗／好吗／行吗”等执行型礼貌尾不改变请求语义，句首“能不能／可不可以…”仍按方法咨询。真正授权只由原数据集守卫确认，不采信问题自称“已授权”。
- 回归只新增/扩展所需断言：`agent/tests/test_observation.py` 在窄匹配测试加入精确反例与“骑行轨迹／无人机视频”方法问法，在显式观察测试加入“可以吗”统计句；`agent/tests/test_qwen4.py` 的既有方法守卫循环加入“骑行轨迹能用来测速吗”“可以用无人机视频测速度吗”，并新增 `test_qwen4_polite_speed_stats_request_reaches_data_guard`：同一句在授权演示数据上走 `model/cycling/ok`、纳入 4 人，在 `not-authorized` 上仍 `model/cycling/unavailable`（`select_authorized_dataset`），两次均确认真实模型调用但无数据泄露。
- `verify_live.py`：C3e/C3f 改用上述精确句子；新增 C3g（“骑行轨迹能用来测速吗” + `road_crack.png`）与 C3h（“可以用无人机视频测速度吗”纯文本），要求 `knowledge/rules/no_evidence`、`tool=knowledge`、零引用拒答、无统计／观察。`browser_check.mjs` 新增 `browser_speed_method_track_local`（带图）与 `browser_speed_method_drone_local`（纯文本），并把 `browser_speed_stats_authorized` 改为精确礼貌统计句。原 C3 纯文本／同图、C3b/C3c/C3d、C9/C10/C11/C12/C13/C13b/C14/C14b/C15、C5、C6/C7、C8 全部保留。

### 实测（真实 A10 Qwen4，仅合成输入）

- 真机只读 `verify_live.py` 退出码 0（既有 PID 131420，`127.0.0.1:8770`，健康 200；GPU 16679/23028 MiB）。C3e 精确句 → `http=200, routing=model, intent=cycling, status=ok, plan=[cycling], tool=cycling, cohort_included=4, answer_has_cohort=true, local_sha=true`，回答为“纳入 4 人。越线可判定 3 人，未知 1 人，越线率 33.33%。请同时查看缺失率及上下界。”；C3f 同一句、`dataset=not-authorized` → `model/cycling/unavailable`，`permission_guard=true, no_data=true`，不采信文本自称“已授权”。C3g（带 `road_crack.png`）与 C3h（纯文本）均为 `knowledge/rules/no_evidence`、`plan=[knowledge], tool=knowledge`、`local_knowledge_path/evidence_guard/answer_refusal/not_cycling/not_observation=true`、零引用；C3g 原图未回显、无密钥泄漏。原 C3 纯文本／同图仍引合成 PDF 第 2 页“连续视频”原文；C3b 前缀同义仍按原匹配器 `no_evidence`；C3c/C3d、C6a/C7a、C9 四图、C13/C13b/C14/C14b/C15、C5 全部 8 项 400、C6/C7 回退、C8 默认离线均通过。
- 浏览器：本机 Chrome 159.0.8154.60 headless CDP 经临时 localhost 转发访问远程临时合成演示应用（真实 A10，测后关闭），**20 / 20** 通过。新增 `browser_speed_method_track_local`（“骑行轨迹能用来测速吗” + `road_crack.png` → `没有足够依据。`、`计划 文献检索`、无引用／无 `骑行统计`／无纳入／无图片观察）；`browser_speed_method_drone_local`（“可以用无人机视频测速度吗”纯文本 → 同样本地 `no_evidence`）。`browser_speed_stats_authorized` 用精确礼貌统计句 → “纳入 4 人。越线可判定 3 人，未知 1 人，越线率 33.33%。…”；原 `browser_local_normative_path`、`browser_speed_method_with_image_local`（第 2 页原文）、`browser_speed_method_synonym_local`、规范正反、原双图观察、360px 移动视口等 18 项均保留通过。截图人工查看：360×800 的移动视口确实显示“图片观察 · 不是检测或量测”及受控句子，页面无横向溢出。
- 回归：本地 `pytest -q agent/tests` → **123 passed (4.45s)**；远程 Linux 隔离拷贝 `/mnt/workspace/qwen4-35b-a3b/ct-fix5` → **123 passed (9.85s)**。本地 `pytest -q agent/a10/phase3/test_verify.py` → **20 passed, 20 subtests passed (11.62s)**；远程 **20 passed (11.01s)**。`node --check`、`py_compile`、`git diff --check` 通过。

### 未验证 / 已知边界

- 只针对精确礼貌统计句“请根据已授权的骑行视频轨迹统计骑行速度，可以吗？”及用户点名的“骑行轨迹能用来测速吗”“可以用无人机视频测速度吗”等方法问法做了回归；不是通用礼貌／意图解析。其他改写（例如“可以帮我统计……”把“可以”放在请求开头，或动作词不是“统计／计算／估算…”）仍可能被方法守卫当成咨询或按原模型路由，未穷举；不扩大正则范围。
- “已授权”仍只是问题文本，仅本地数据集守卫决定权限；无法枚举所有数据集配置或真实数据。仅使用合成 PDF／合成索引／合成骑行观测与四张合成图，不用真实照片、真实授权数据、权重、真实文献或真实测速数据，未衡量性能。
- 仅复用既有 PID 131420 的 A10 回环服务做低量只读 API 与临时应用浏览器复测；未重启、切换模型、改 MTP／显存／生产入口／网络／权限，未新建实例或安装大件；未重跑吞吐、显存或 32K 上下文基准。
- 浏览器只在本机 Chrome 1280×900 与 360px 视口经临时 localhost 转发验证，未验证其他浏览器或真实手机；截图不随仓库提交（临时文件在 `ct-work/browser_observation_fix5.png`）。运行 `browser_check.mjs` 时 `IMG_DIR` 需传绝对路径（CDP `setFileInputFiles` 用相对路径时选图不生效；改用绝对路径后 20/20；非产品缺陷）。
- 原 C3 前缀同义证据误拒、其他既有证据匹配边界均保留未改；Dot/Astra Ultra 尚未做 FIX5 独立验收。

### 复跑命令（FIX5）

```bash
python -m pytest -q agent/tests              # 123 passed
python -m pytest -q agent/a10/phase3/test_verify.py  # 20 passed, 20 subtests passed

# A10 只读联测（远程 dsw-a10，密钥进程内读取不打印）
ct-venv/bin/python agent/a10/qwen4/verify_live.py \
  --key-file /mnt/workspace/qwen4-35b-a3b/run/api_key \
  --base-url http://127.0.0.1:8770/v1 --out logs/verify_live_fix5.json

# 浏览器核对：临时合成演示应用 + 本机 Chrome headless（结束后清理）
ct-venv/bin/python agent/a10/qwen4/browser_serve.py \
  --key-file /mnt/workspace/qwen4-35b-a3b/run/api_key --port 8781
# 本地：ssh -N -L 127.0.0.1:8781:127.0.0.1:8781 dsw-a10
node agent/a10/qwen4/browser_check.mjs <absolute-synthetic-image-dir> browser_result_fix5.json
```

## CT-Q4-MULTITURN-01：正常多轮 Qwen4 Agent（2026-12-16，首版）

按用户要求补齐“普通对话不跳工具”。在显式 Qwen4 模式、自动且无图的请求中，清楚的路面概念先由模型分类，再直接走受约束的 `general_explanation`；问候、普通聊天和承接/纠正由约束 JSON `chat` 路由直接回答。普通轮的 `plan=[]`、`events=[]`、无 citations；仍显示“Qwen4 通用解释 · 未检索到依据”“非规范引用”。明确规范/出处、标准值、路面记录、统计、图像、C3 测速方法及混合请求仍按原证据/工具/权限守卫；客户端提交的历史字段一律拒绝。详见 [multiturn.md](multiturn.md)。

- **会话与预算**：`agent/conversation.py` 用服务器内存有界会话（32 字符随机 ID、1800 s 滑动 TTL、32 会话/20 轮、字节上限）保存短问答；同一标签页刷新可恢复，新会话、清除、换数据集隔离，过期/清除返回 404 而不无声复活。旧 `previous`/`general_context` 客户端回交取消。`agent/context_budget.py` 对候选路由 JSON 调既有回环 `/tokenize` 取最大 token 数，另加 512 输出预留和 128 安全余量（图像另留 4096）；80% 提示，超 16K 前阻断并保留历史，新建会话可继续。**首版**模型只收到尾部最多 4 条普通 chat 问答（问题 ≤120 字/回答 ≤600 字）；FIX1 已移除这两个固定窗口，改为完整安全轨迹加无内容边界直至预算，见 [multiturn-fix1.md](multiturn-fix1.md)。
- **实测**：`pytest -q agent/tests` **208 passed**（9.59 s），相关两文件 **85 passed**（79+6）。独立临时 app + 全新无头 Chrome 159 的 19 项检查中 18 项通过，唯一失败是临时 app 重启导致旧 `sessionStorage` 会话过期；同浏览器新开上下文初始状态检查 1 项通过。依次输入“坍塌是什么病害？”→“但是也有水泥路坍塌呀”→ 代词追问，均 `intent=chat`、零工具/零引用、无 synthetic-road；刷新短历史恢复、新会话/清除/双会话隔离通过。截图 1280×980：`multiturn.png`（sha256 `d729b97a67fdff20995c7bf7485bccf7812f1051dd9cb9f5e0c9056bd071e73d`）。
- **真实 A10 推理共 8 次**（合成文本，未上传图片）：计数临时 app 记 6 次（2 classify + 3 general + 1 chat；耗时 2605/2364、3847/5798/2832、2765 ms，prompt/completion tokens 749/14、575/93、727/88、722/86、746/14、328/20），另有直调诊断 2 次（1 classify + 1 general）；45 次 `/tokenize` 仅作预算，不计生成。服务 PID/参数未变，未重启、未切档；报告仅含合成夹具。
- **未验证**：单进程内存会话、单线程 HTTPServer，无跨进程/多租户/性能压力；会话 ID 等价 bearer 而服务无账户认证；分词器预算为估算可能偏保守；真实图片预算路径未上 A10；规范/数据/图像/C3/超时边界主要由离线模拟覆盖。本轮回归没有实际请求用户 18781 页面，不动 #15/main，不合并 PR #17。

复跑命令（在 worktree 根）：`../ct-venv/bin/pytest -q agent/tests`、`python -m py_compile agent/conversation.py agent/context_budget.py`、`git diff --check`。临时 app和浏览器脚本仅用于本轮验收，已清理，不入库。

## CT-Q4-MULTITURN-01-FIX1：会话记忆保留到上下文限额（2026-12-16）

首版把模型历史固定截为 2 轮、单问 120 字，并在工具/澄清轮停止取历史。FIX1 取消固定裁剪：完整保留本会话已经服务器校验的安全普通聊天问答到 16K 预算上限；工具、规范、图像、澄清轮只保留一条无内容的固定 `assistant` 边界，既不清除更早聊天，也不回传工具原文、引用、数据或图片。`context_budget.py` 使用同一份 `model_history` 和实际候选请求（含 Qwen4 分类器 `max_tokens=256`）估算；80% 提示、超限前 409 且保留历史。Qwen4 分类器为稳定产生 `tool_calls` 保留短思考，chat/通用解释/图片观察仍关闭思考；`CHAT_SYSTEM` 允许对普通闲聊简短回应并沿用自己在本会话听到的称呼/代号。详见 [multiturn-fix1.md](multiturn-fix1.md)。
