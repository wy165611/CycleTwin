# CycleTwin 本地研究助手

使用整个系统时，在仓库根目录执行 `sh run.sh --demo`，打开 [研究工作台](http://127.0.0.1:8765/)，从“Agent 研究助手”进入同源的 `/agent`。左上角可返回此前模块。下述 `sh agent/run.sh` 仍然只启动独立助手，首页直接显示对话界面。两种启动方式默认使用同一端口，任选其一即可。

[最终交接与验收](HANDOVER.md) · [第二阶段验收与打包命令](ACCEPTANCE.md) · [真实 PDF 基准](benchmark/README.md) · [六类合成输入](fixtures/README.md) · [A10 离线模板](a10/README.md) · [阶段四真机联测](a10/phase4/README.md)

独立入口，适合单人、可信 Linux 机器。服务端内存会话按 ID 保存有界短问答，并支持复用最近一次成功任务；同一标签页刷新可从存活会话恢复，进程重启即清空。基础模式提供原文摘录、记录概览、匿名统计与核查草稿。它不判断工程安全，也不验证因果关系。

## 从仓库根目录运行

使用 Python 3.12 和现代浏览器。安装脚本需要包源，原有视频测试和工作流另需 ffmpeg、ffprobe。

```sh
export CT_VENV="$HOME/.local/share/cycletwin-agent/venv"
sh agent/install.sh
sh agent/run.sh --demo
```

打开 http://127.0.0.1:8765/ ，点击「文献检索」再发送，应看到合成笔记 PDF 第 2 页。试用「核查草稿」，展开每一步查看 JSON。切换「风险评估」应显示未实现。用 Ctrl+C 退出，可用 `--port 8766` 换端口。

演示在临时目录生成两页 PDF，使用仓库的合成道路和骑行样本，忽略外部数据及模型环境变量。服务只绑定 IPv4 回环地址，无账户隔离，不要转发端口或在多人共用主机上开放。单进程串行处理，适合小样本。页面不提供上传或索引写入功能。

## 在本机联测模拟服务

先按上节安装并停止旧演示。两个终端都从仓库根目录运行，使用同一 CT_VENV。第一个终端启动无权重的规则服务，只监听 127.0.0.1，不访问外部网络。

```sh
"$CT_VENV/bin/python" -m agent.mock --port 8767 --delay 1.5
```

第二个终端显式选择模拟端口。省略 --mock-port 即恢复离线演示。此参数只允许配合 --demo，不能指定主机。

```sh
sh agent/run.sh --demo --mock-port 8767 --mock-timeout 2
```

在页面保持「自动识别」，输入“巡检照片”，再输入“再查一次”。同一会话内由服务端记录最近一次成功工具的问题、任务名和数据集 ID；“再查一次”或“重复上次”只在同数据集时重放到该任务，不重新选择工具。新会话、清空对话、换数据集或过期后不沿用上次任务；无历史时按普通问题处理。明确指定任务也不请求模型。服务端会话默认 30 分钟滑动 TTL，同一标签页刷新可恢复短问答；进程重启后旧会话为空。

“合成演示”标识资料来源。“模拟 · 待请求”仅表示配置已加载，实际请求后才显示最近一次路由结果。成功仅表示提议合法，各工具完成情况需分别查看。模型响应不能提供数据集、参数、引用或结果。自动模式只接受一次白名单函数提议，arguments 必须解析为空对象。应用按原计划执行至多四步，原文仅由本地检索提供，工具数据不会回传模型。

| 自动模式输入 | 预期 |
| --- | --- |
| 巡检照片报告 | 检索、病害、骑行统计、核查草稿，逐项可展开 |
| /slow | 等待 --delay 秒。将 --mock-timeout 改为 0.2 可触发读超时 |
| /down | HTTP 503，与超时一样回退至本地检索 |
| /bad、/unknown、/args、/many | 响应结构错误、未知工具、夹带路径、多个提议，均拒绝且没有工具事件 |

取消按钮只中止浏览器等待。服务端仍可能执行到完成或超时，后续请求可能排队。页面不会把取消显示成工具成功。未实现推理中断。

模拟端点 POST /v1/chat/completions 仅覆盖联测用子集，model 为 ct-mock，输入最多 64 KiB、16 条 messages。普通对话回显带“模拟”标记的文本。传入历史后问“上一句”会复述前一条用户消息。服务不存储会话。stream=true 输出 SSE 增量与 [DONE]。协议测试单独验证 tool_calls 及 tool_call_id 对应的合成响应。页面对模拟服务使用非流式请求；模拟路由只接受白名单工具，不提供 Qwen4 的直接 `chat` 文本路由。模拟服务未实现认证，仅供单机合成测试。

## 导入本地资料

将 `agent/config.example.sh` 复制到仓库外的私有目录，限制读写权限。只导入获授权、可信、已脱敏的小文件。PDF 文件名和记录 ID 会显示在结果中。索引含原文，不要提交、共享或放在同步目录。

```sh
umask 077
. "$HOME/.config/cycletwin-agent.sh"  # 已编辑的私有副本
"$CT_VENV/bin/python" -m agent.rag "$HOME/papers/sample.pdf"
sh agent/run.sh
```

- 论文、标准和规范共用此命令，可同时传多个文件。先停止服务再导入，Qdrant 本地目录独占。可只配 CT_INDEX 启动空库，未提供资料时不会回填演示内容。
- CT_DATA_ROOT 为操作者控制的绝对目录，父目录也应可信。CT_DATASETS 是逗号分隔的授权 ID，首字符为 ASCII 字母或数字，后续可含下划线和连字符，最长 48 字符。例如 ID 为 sample 时只读根目录下的 sample.road.json 与 sample.pilot.jsonl。两者可分别缺省。每份最多 16 MiB，拒绝链接及非常规文件。
- 道路文件遵循 [断面输入示例](../examples/central.json)，用 sections.Request 校验。统计文件遵循 [合成 JSONL 示例](../examples/pilot-synthetic.jsonl)。人工记录需单独配置 CT_PARAMS，JSON 对象包含 offset_m（米）、slowdown、crossing_rate、missing_warn（三项均用比例）。仅合成输入可省略参数采用原模块演示值。
- 默认使用无模型词项向量。若已有可信 BGE-M3 本地 SentenceTransformer 导出（含 modules.json），可在隔离环境安装 CPU 版 PyTorch 和 sentence-transformers 并设置 CT_BGE_DIR。导入与查询必须使用相同配置。离线加载、禁远程代码、只用 CPU，不自动下载权重。真实权重与可选依赖组合待验证。
- 默认 CT_ENABLE_MODEL=0。仅在获准发送问题时设为 1，服务端配置 CT_BASE_URL（含 /v1，HTTPS 或本机 HTTP）、CT_MODEL、CT_TIMEOUT（秒，至多 120）及环境密钥 CT_API_KEY；URL 与超时在启动时校验，非法配置拒绝启动。在非 Qwen4 的 `intent` 路径中，自动模式会向 /chat/completions 发送本轮问题（最多 240 字符）和意图枚举（max_tokens 24、temperature 0），不附加文献、历史或工具数据；不发送 tools/tool_choice，不宣称原生工具调用。该 `intent` 路径显式发送 chat_template_kwargs.enable_thinking=false 关闭思考；显式 Qwen4 分类器为稳定得到 `tool_calls` 保留短思考（`max_tokens=256`），`chat`、通用解释与图片观察仍关闭思考。手选任务跳过模型。模型只返回意图枚举文本，连接失败、超时、非枚举或空文本均回退为本地规则（model_unavailable 后走文献检索）；证据与工具策略仍由本地确定性代码决定；未启用 Qwen4 通用解释时，无证据固定返回“没有足够依据”，不由模型编造答案。密钥不发给页面。不要在问题中粘贴私件。
- 显式 Qwen4 多模态路由（`CT_ENABLE_MODEL=1` 且 `CT_MODEL_MODE=qwen4`，默认仍为 `intent` 且离线不变）：`CT_BASE_URL` 必须为固定回环 `http://127.0.0.1:PORT/v1`（部署示例 `http://127.0.0.1:8770/v1`、模型标签 `ct-qwen4-candidate`）。自动模式向模型发送当前问题、少量最近普通 chat 历史与可选单张图片；可通过真实 `tool_calls` 从已注册只读任务中选择一个（参数为空对象），或返回受约束的 `chat` 路由进入直接聊天。模型不能提供原文、页码、数值或数据集，仍由本地 `agent/core.py` 执行只读工具与 RAG/统计。网页仅在服务报告 `vision_enabled=true` 时显示图片选择器，限制单张 PNG/JPEG/WebP、≤4 MiB、最长边≤2048 px；后端复核魔数、类型、大小与尺寸，拒绝 URL 字段且不抓取任意 URL；图片不落盘不回显。服务超时/连接失败/401 等回退本地规则（`model_unavailable`），非法工具提案拒绝且不执行。显式选定任务时跳过模型（不接受图片）。
- 图片观察（仅 Qwen4 显式模式）：网页「图片观察」入口或自然语言“只根据这张图描述可见的路表纹理和是否有连续裂纹；对看不清的内容请说看不清，不查询以前的道路记录，不估算宽度深度”在确实上传当前图片时走独立受约束 JSON Schema 观察路由，直接标注「图片观察（不是检测或量测）」。模型只能返回结构化白名单字段：`surface_visibility`（清晰路表／模糊／非道路／无法辨认）、`surface_texture`（均匀平整／颗粒状／斑驳粗糙／看不清／不适用）、`continuous_crack`（疑似可见裂纹／未见明显裂纹／无法判断）；页面仅按固定映射渲染，不展示模型自由文本。模糊、非道路、无法辨认一律保守降为「无法判断」；额外/旧字段、自由文本、未量测尺寸、严重度、风险或施工内容均按不可靠输入拒绝，显式模式缺图、无模型、超时/服务失败或输出不可靠时诚实说明未生成结果。不查询本地 RAG/道路记录、不执行数据工具，不回退为数据库/RAG 冒充图片观察。明确的规范/条文/标准文本查询（例如“请描述路面标准第4.7.2条对自行车专用路的要求”）优先走现有本地规范检索与原证据守卫，即使随询携带图片也不被图片观察抢占；未传图时不提示上传图片，也不伪造来源。用户明确排除查规范（例如“不要查规范或以往记录”）且明确只看当前这张照片、当前确有图时，否定表述中的规范词不抢占图片观察；真实条号引用或未否定的规范/条文/标准请求仍优先本地证据。巡检照片、抽帧或视频能否／是否适合用于骑行测速、测速需要什么视频或证据的方法／依据咨询，有图或无图都优先走现有本地 evidence（不改 2 FPS 巡检抽帧用途）；明确要求计算或统计这段骑行轨迹速度仍走原授权数据／工具及权限守卫，缺授权仍拒绝。明确基于已有源执行统计／计算的请求（如“请根据已授权的骑行视频轨迹统计骑行速度，可以吗？”）中的礼貌句尾“可以吗”不改变执行语义，仍走原模型、授权数据／工具及权限守卫；数据集是否授权只由本地守卫确认，不采信问题自称“已授权”。

- Qwen4 多轮会话与直接问答（CT-Q4-MULTITURN-01，仅 Qwen4 显式模式）：自动、无图请求中，问候、普通聊天、明确的路面概念及承接/纠正直接由 Qwen4 回答。清晰概念走受约束的 `general_explanation`（仍标「Qwen4 通用解释 · 未检索到依据」「非规范引用」，`plan`/`events` 为空、零引用）；其他普通问答由严格 schema 的 `chat` 路由返回短文。普通问答不调用知识、道路、统计等应用工具；明确规范/出处/标准值、施工与养护等级/风险、实际轨迹/测速方法证据、授权数据查询、图像或混合请求仍走原证据/工具/权限守卫。客户端提交的 `previous`/`general_context`/`history` 会被拒绝；上下文只来自服务端会话，并作为不可信文本。内容守卫仍沿用 FIX3：数值/来源归因/施工建议/规范等级风险/控制字符等越界输出保持原拒答；模型超时、离线或含糊时也不生成假答案。
- 会话（`agent/conversation.py`）：`POST /session` 创建不可猜 ID（32 字符），`GET /session/<id>` 取回有界短记录，`POST /session/clear` 清除并创建新 ID。默认 TTL 1800 秒（滑动续期）、最多 32 个会话、每会话 20 轮、250,000 字节、总量 4,000,000 字节，进程内 `RLock`；进程重启即丢失。页面用 `sessionStorage` 记住当前 ID，同标签页刷新可恢复；新会话/清除/换数据集隔离历史、`last_tool` 与上下文。只存短问题/答案摘要、标签和工具名/状态；不存引用原文、工具数据、图片或完整工具输出。模型历史按服务器端校验后的会话顺序生成：普通 `chat` 问句与回答原文保留（不再按固定 2 轮/120 字截断）；工具、规范、图像、澄清轮只放一条无内容的固定 `assistant` 边界标记，不阻断更早普通聊天，也不发送其引用、工具输出、图片或数据。是否可发送本轮由 16K 预算按同一份准备历史/当前问题/模板/工具/输出余量实测或保守估算，不静默滑窗。
- 16K 上下文预算（`agent/context_budget.py`）：窗口 16384；服务端用既有 Qwen4 `/tokenize` 对候选路由 JSON（含系统提示、工具、模板、服务端历史）取最大值估算，加 512 输出预留、128 安全余量，有图再加 4096 预留；无分词器时用 UTF-8 字节上界并明确是保守估算。80% 起 UI 提示“上下文接近上限…”但仍放行；超限在调模型前返回 409 `context_limit`，保留旧历史、不自动截断或清空，新建会话可继续。过期/清除的会话 ID 返回 404 `session_expired`，不会无声复活。详见 [Qwen4 多轮会话记录](a10/qwen4/multiturn.md)（FIX1 见 [multiturn-fix1.md](a10/qwen4/multiturn-fix1.md)）。

### 批量导入与失败处理

每个本地文字 PDF 限 16 MiB（含），仅适合可信小样本。限制针对输入字节，不能限制解压后的内存消耗。按参数顺序每份输出一行 JSON，input_index 从 1 起算。成功行含文件名，日志需私下保存。超限返回 error / too_large，损坏、不支持、读取或索引失败返回 error / import_failed。错误行省略文件名、路径、原文及底层异常。请按序号检查原文件。失败后继续导入下一份，未写完的修订不可见。

退出码 0 表示无文件错误（包括 unchanged 和无可提取文字的 no_text_needs_ocr），1 表示至少一份失败，2 表示参数、配置或索引会话错误。批次不整体回滚。无文字的有效 PDF 也会替换同名旧版本。

## 架构与接口

文字 PDF 由 pypdf 按页提取，每段最多 340 字符，重叠 60。页号从 1 起算，指 PDF 文件页序，start 是该页提取文本从 0 起算的字符偏移。no_text_pages 列出空白或无可提取文字的页，全空返回 no_text_needs_ocr。无 OCR，不处理加密文件。多栏、公式及字体映射需人工对照原页。

同一文件名代表一份资料，SHA-256 相同跳过，同名替换先写入新向量，再原子切换活动清单，最后删除旧向量。查询只查活动版本。不同目录同名也会替换，改名会新增，删除原文件不会同步删索引。异常中断可能留下不可查的孤立向量。编码规格、维数、分段版本与 BGE 权重目录内容摘要隔离集合，切换后需重新导入。

本地 Qdrant 余弦检索最多三段。测试替身将中文单字、双字和英文数字词哈希到 4096 维，并要求存在相同双字或词，无法可靠理解同义词。BGE 适配器只取稠密向量。相似度过滤值只用于候选筛选，未校准。问答另做[原文证据检查](benchmark/EVIDENCE.md)，证据不足不展示候选引用。

采用显式状态机，固定的无环计划便于检查每一步权限与终止条件，无需引入图运行时。先按指定任务、可选 Router 或关键词分类，再生成至多四步的白名单计划，执行后按事件生成摘要。模型仅能选择意图，连接失败退回文献检索，模拟服务的非法工具提议直接拒绝。文献只作文本展示，不能改变计划。自动分类可能有误，可手动选择。

服务端 agent.model.TextCompletion 协议定义 complete(CompletionRequest) → str。Compatible 接收严格的 system、prompt 文本和正整数 max_tokens（均为有限长度，prompt 上限 256 字符），向 OpenAI-compatible Chat Completions 请求非流式文本；构造时校验 URL（HTTPS 或回环 HTTP，禁止凭据、查询和片段）。可选 disable_thinking 仅在请求体附加 chat_template_kwargs.enable_thinking=false，不改变协议或工具能力。HTTP 或连接失败向调用方抛出 httpx 异常，响应缺少有效文本时抛出 ValueError。`classify_with` 可注入协议替身，并对问题按 240 字符截断。TextCompletion 的 intent 路径仍只用于意图分类；显式 Qwen4 的结构化 `chat`、通用解释和图片观察是单独约束路由，页面不提供任意自由文本生成入口。

同源 GET /status 提供可选 ID 与能力信息。POST /ask 要求同源 Origin 和 application/json，请求上限 8192 字节，问题 1–500 字符。示例请求如下。

```json
{"question":"汇总越线率","dataset":"demo","intent":"cycling"}
```

intent 默认 auto，dataset 可省；`/ask` 可带 `session_id`。`POST /session` 新建、`GET /session/<id>` 取回短历史、`POST /session/clear` 清除并返回新 ID。响应含 intent、routing、plan、events、answer、status，以及 `session_id` 和 `context`（used_tokens、limit_tokens、near_full、allowed、source、message）；会话响应还带短消息与 `turn_count`。HTTP 400 表示无效输入（含伪造历史字段），403 表示来源或类型不符，404 `session_expired` 表示已清除/过期/伪造 ID，409 表示 `context_limit` 或 `session_limit`；服务端不因错误自动清空旧会话。每项事件由服务端记录 tool、status、data。HTTP 200 仍需检查各事件，顶层状态只对应最终步骤。

| 意图 | 范围 |
| --- | --- |
| knowledge | 返回文件名、页序、偏移、短原文、文件摘要及条号或片段定位信息。没有足够依据时 citations 为空 |
| distress | 所选道路文件全量计数及前 50 条记录，不按问句过滤，不估严重度 |
| cycling | 调用 pilot_stats.observations 和 aggregate，返回原统计及输入摘要 |
| draft | 依次检索、查道路、统计、汇总可用证据，方括号对应事件序号。缺项见各步状态 |
| risk、simulation、optimization | 保留 (Context, Turn) → Result 接口，返回 not_implemented 和空数据 |

ok 表示该步完成，unavailable 表示缺少授权输入或参数，no_evidence 表示无可用证据，error 表示执行或校验失败。工具不接受文件路径、命令、网址或模型生成的参数。

## 复测与待办

```sh
"$CT_VENV/bin/pytest" -q agent/tests/test_core.py agent/tests/test_rag.py
"$CT_VENV/bin/pytest" -q
"$CT_VENV/bin/python" workflow.py --demo
"$CT_VENV/bin/python" pilot_stats.py examples/pilot-synthetic.jsonl
"$CT_VENV/bin/python" sections.py examples/central.json
git diff --check
```

### 本地联测复跑

下列 pytest 自行启动临时回环端口。浏览器脚本单独运行，要求上面的两个服务按示例端口启动，测试机预装 Playwright Python 1.62.0 与 Chromium。可用 CT_CHROMIUM 指定已有可执行文件。脚本不安装浏览器或权重。

```sh
"$CT_VENV/bin/pytest" -q agent/tests/test_mock.py
python agent/browser_check.py
```

第二阶段首批 Linux 合成回归实测全量 183 通过、0 失败、0 跳过，含 24 个独立 Agent 场景（15 个任务组合、6 个故障恢复、上下文边界、显式绕过模型、步数上限）及 3 个 HTTP 协议测试。另行通过 Chromium 1280 和 360 像素两组检查，包括真实响应与页面 JSON 对照、页码原文、草稿、跨页隔离、清空、加载、取消、断线重试。浏览器检查不计入 pytest。未测手机真机、真实论文基准、真实模型、GPU 或部署。

仅安装主项目测试依赖时，缺少 qdrant-client 将跳过助手测试。完整基础测试使用合成 PDF、实际本地 Qdrant、词项向量及注入的模型响应。真实 BGE-M3 检索质量、真实模型服务、复杂版面和长期索引维护尚待验证。Qwen3-14B-AWQ 仅为后续候选。此入口不包含部署、训练、仿真或正式科研验证。
