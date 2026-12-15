# CycleTwin 本地研究助手

独立入口，适合单人、可信 Linux 机器。每轮独立，历史只保留在页面内。基础模式提供原文摘录、记录概览、匿名统计与核查草稿。它不判断工程安全，也不验证因果关系。

## 从仓库根目录运行

使用 Python 3.12 和现代浏览器。安装脚本需要包源，原有视频测试和工作流另需 ffmpeg、ffprobe。

```sh
export CT_VENV="$HOME/.local/share/cycletwin-agent/venv"
sh agent/install.sh
sh agent/run.sh --demo
```

打开 http://127.0.0.1:8765/ ，点击「文献检索」再发送，应看到合成笔记 PDF 第 2 页。试用「核查草稿」，展开每一步查看 JSON。切换「风险评估」应显示未实现。用 Ctrl+C 退出，可用 `--port 8766` 换端口。

演示在临时目录生成两页 PDF，使用仓库的合成道路和骑行样本，忽略外部数据及模型配置。服务只绑定 IPv4 回环地址，无账户隔离，不要转发端口或在多人共用主机上开放。单进程串行处理，适合小样本。页面不提供上传或索引写入功能。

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
- 默认 CT_ENABLE_MODEL=0。仅在获准发送问题时设为 1，服务端配置 CT_BASE_URL（含 /v1，HTTPS 或本机 HTTP）、CT_MODEL、CT_TIMEOUT（秒，至多 120）及环境密钥 CT_API_KEY。自动模式会向 /chat/completions 发送本轮问题和意图枚举，不附加文献、历史或工具数据。手选任务跳过模型。密钥不发给页面。不要在问题中粘贴私件。

### 批量导入与失败处理

每个本地文字 PDF 限 16 MiB（含），仅适合可信小样本。限制针对输入字节，不能限制解压后的内存消耗。按参数顺序每份输出一行 JSON，input_index 从 1 起算。成功行含文件名，日志需私下保存。超限返回 error / too_large，损坏、不支持、读取或索引失败返回 error / import_failed。错误行省略文件名、路径、原文及底层异常。请按序号检查原文件。失败后继续导入下一份，未写完的修订不可见。

退出码 0 表示无文件错误（包括 unchanged 和无可提取文字的 no_text_needs_ocr），1 表示至少一份失败，2 表示参数、配置或索引会话错误。批次不整体回滚。无文字的有效 PDF 也会替换同名旧版本。

## 架构与接口

文字 PDF 由 pypdf 按页提取，每段最多 340 字符，重叠 60。页号从 1 起算，指 PDF 文件页序，start 是该页提取文本从 0 起算的字符偏移。no_text_pages 列出空白或无可提取文字的页，全空返回 no_text_needs_ocr。无 OCR，不处理加密文件。多栏、公式及字体映射需人工对照原页。

同一文件名代表一份资料，SHA-256 相同跳过，同名替换先写入新向量，再原子切换活动清单，最后删除旧向量。查询只查活动版本。不同目录同名也会替换，改名会新增，删除原文件不会同步删索引。异常中断可能留下不可查的孤立向量。编码规格、维数、分段版本与 BGE 权重目录内容摘要隔离集合，切换后需重新导入。

本地 Qdrant 余弦检索最多三段。测试替身将中文单字、双字和英文数字词哈希到 4096 维，并要求存在相同双字或词，无法可靠理解同义词。BGE 适配器只取稠密向量。相似度过滤值只用于候选筛选，未校准。问答返回候选页和直接摘录，命中不代表原文支持问题中的假设。

采用显式状态机，固定的无环计划便于检查每一步权限与终止条件，无需引入图运行时。先按指定任务、可选 Router 或关键词分类，再生成至多四步的白名单计划，执行后按事件生成摘要。模型仅能选择意图，失败退回文献检索。文献只作文本展示，不能改变计划。自动分类可能有误，可手动选择。

服务端 agent.model.TextCompletion 协议定义 complete(CompletionRequest) → str。Compatible 接收严格的 system、prompt 文本和正整数 max_tokens，向 OpenAI-compatible Chat Completions 请求非流式文本。HTTP 或连接失败向调用方抛出 httpx 异常，响应缺少有效文本时抛出 ValueError。classify_with 可注入协议替身。运行中的助手仅将此接口用于意图分类，页面不提供通用生成入口，问答继续显示带页码的候选原文。

同源 GET /status 提供可选 ID 与能力信息。POST /ask 要求同源 Origin 和 application/json，请求上限 8192 字节，问题 1–500 字符。示例请求如下。

```json
{"question":"汇总越线率","dataset":"demo","intent":"cycling"}
```

intent 默认 auto，dataset 可省。响应含 intent、routing、plan、events、answer、status。每项事件由服务端记录 tool、status、data。HTTP 400 表示无效输入，403 表示来源或类型不符。HTTP 200 仍需检查各事件，顶层状态只对应最终步骤。

| 意图 | 范围 |
| --- | --- |
| knowledge | 返回片段 ID、文件名、页序、偏移、原文、文件摘要和分数 |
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

仅安装主项目测试依赖时，缺少 qdrant-client 将跳过助手测试。完整基础测试使用合成 PDF、实际本地 Qdrant、词项向量及注入的模型响应。真实 BGE-M3 检索质量、模型服务、复杂版面、长期索引维护及完整联合测试尚待验证。Qwen3-14B-AWQ 仅为后续候选。此入口不包含部署、训练、仿真或正式科研验证。
