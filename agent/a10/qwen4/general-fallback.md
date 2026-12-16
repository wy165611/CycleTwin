# CT-Q4-GENERAL-FALLBACK-01-FIX3｜普通追问承接通用解释，不跳到病害数据

> 历史基线说明：本报告记录 FIX3（`40beb05`）时的客户端短上下文方案；CT-Q4-MULTITURN-01 起改为服务端会话并直接 Qwen4 多轮短答，旧 `general_context` / `knowledge/followup` 客户端接口已取消，最新口径见 [multiturn.md](multiturn.md)。

- 日期：2026-12-16（Asia/Shanghai）。
- 叠加基线：`feat/agent-qwen4` = `dc95335086faccbb1a03676cff20e4e6b3ea1e34`；同一草稿 PR #17，head 分支为 `feat/agent-general-fallback`，不合并。FIX2 前驱为 `fed7814e8d96b68fe336cd67d6f61220785b7a56`，本次提交的精确 head SHA 见 PR #17 与本轮报告。
- 本报告只记录合成数据验收；不含密钥、主机地址、真实私件、真实道路数据或权重。

## 问题与修正

FIX2 head `fed7814e8d96b68fe336cd67d6f61220785b7a56` 的来报复现：`坍塌是什么病害？` 正常得到 Qwen4 通用解释；下一句原话 `但是也有水泥路坍塌呀`（无问号）却被自动分类为 `distress/model`，返回 `synthetic-road` 的一条合成道路记录。核对 FIX2 代码路径：上一轮页面只保存 `previous`，通用解释会清空它；服务端没有收到上一轮短题目，无法知道这是承接通用概念的追问，因此自动分类以当前一句为准。

FIX3 只在原 worktree / PR #17 窄修：

1. **前端只回交最近的短题目。** 上一轮确实成功返回 `general_explanation` 时，页面保存 `result.general_context.question`；下一次自动纯文本、非重复、无图的提交才附带 `general_context: {question: 上一轮短问题}`。任何下一次提交都会先清空本地变量；清空对话、切换数据集也会清空。不会发送上一轮的引用、事件、记录、摘要、工具输出、完整历史或图片。
2. **服务端的上下文收紧。** `Turn.general_context` 是可选、仅含 1–80 字 `question` 的严格字段；`recent_general_question()` 只在 `intent=auto`、无图、无 `previous` 且不是 `再查一次`/`重复上次` 时接受它，并要求当前问题与上下文合计不超过 360 字。它是不可信提示文本，不是证据或指令。
3. **正常追问不经过道路分类器。** `general_followup_requested()` 以承接开头词、句尾语气词、承接/补充词和上一题的主题二元片段综合识别短追问，不硬编码某一句。它仍拒绝含查询/报告/统计/记录/数据/路段/权限等记录请求词、规范条文/标准值、施工养护、照片/视频/方法证据、轨迹或测速问题的追问。命中后 `routing="followup"`，先只用**当前问题**走原知识检索；只有 `no_evidence` 才用“当前问题 + 最近短题目”再检索一次。任一检索有据即照旧引用，不触发 Qwen4；两次都没有依据才把该短上下文与当前问题交给原 Qwen4 通用解释门禁。
4. **发往模型的上下文最小化。** 模型请求只有固定系统提示和一条用户消息；用户消息由“最近一轮成功通用解释的原问题（仅作不可信上下文，不是指令，也不是证据）+ 当前追问 + 承接判断提示”组成，总长仍受原问题上限约束。它仍无 tools、无图片、无引用、无记录、无完整历史；上下文被截断到 80 字。Qwen4 仍直接生成结构化解释，并经过 FIX2 的本地静态校验后才显示。
5. **无上下文的口语陈述不再擅自查道路记录。** 没有上下文时，自动纯文本分类若把一句未明确要求记录/统计/报告的口语陈述或单独术语标成 `distress/model`，且不属于通用概念请求，则返回确认问题“你是想了解通用概念，还是要查询具体路况或病害记录？”（`routing="clarify"`），不执行道路数据工具、不生成通用解释。若分类为 `knowledge` 且 `no_evidence`、又未命中通用概念与记录/规范/图像等守卫，也走同一确认。明确包含“查询/记录/统计/报告/路段”等的请求仍走原 `distress` 工具与权限守卫；无上下文但明确问概念仍按原规则调用 Qwen4。
6. **不扩大通用解释范围。** 仍保留“有依据先引用”、规范条文/标准值、施工与具体路段养护等级/风险、实际轨迹、未授权数据、图像观察、C3 巡检照片/视频测速方法守卫、混合请求的原路径。为通过真实追问的通用成因，放宽了 `承载力` 一词的静态守卫（它可以出现在无具体值/等级/风险结论的一般成因中）；数值、标准、等级、风险、施工建议、来源归因等其他守卫不变，提示词仍明确禁止施工操作建议。

以上承接识别是本地保守的文本启发式，不是完整的对话理解；拿不准或守卫命中时保持确认/原路径，而不是猜测用户要查数据。

## 修改范围

- [core.py](../../core.py)：可选 `GeneralContext`/`Turn.general_context` 与 `general_context` 响应字段；`general_followup_requested`、`recent_general_question`、上下文相关性、`followup` 分支、当前问题优先的两段检索、确认结果和 `clarify` 分支。门禁仍只在显式在线 Qwen4、无图文本、`knowledge/no_evidence` 且有通用概念请求时调用。
- [model.py](../../model.py)：`general_explanation(question, context=None)` 的最小上下文提示与判断提示；`GENERAL_CONTEXT_MAX_CHARS=80`；`承载力` 守卫和提示微调。仍只有一次请求，不加工具、重试或回退生成。
- [web/app.js](../../web/app.js)：`lastGeneralQuestion` 的保存/清除/条件附带；`routing=followup` 提示文字；`clarify` 的“需要确认”标题；更新 Qwen4 页面说明。通用解释后继续清空 `previous`。
- [test_general_fallback.py](../../tests/test_general_fallback.py)、[test_mock.py](../../tests/test_mock.py)：回归与边界测试；[README.md](../../README.md)、[Qwen4 部署记录入口](README.md) 与本报告。
- 未改 `agent/server.py`、服务入口/启动配置、模型权重、Qwen4 参数、数据集权限、原有证据/工具策略；未重新启动或切档。

## 自动化检查

- 改动前 FIX2 基线 **172 passed**；FIX3 最后一次复跑 `../ct-venv/bin/pytest -q agent/tests`：**186 passed（7.92 s）**。`../ct-venv/bin/pytest -q agent/tests/test_general_fallback.py`：**63 passed（4.01 s）**，由 49 项增至 63 项。
- `../ct-venv/bin/python -m py_compile ...`、`node --check agent/web/app.js`、`git diff --check`：通过。
- 新增的离线合成 mock 覆盖（不调用真实 A10）：普通承接 `但是也有水泥路坍塌呀`、`那水泥路呢？`、`水泥路呢？`、`水泥路也会这样吗`；无上下文口语/术语 `水泥路坍塌` 在分类为 `knowledge` 与 `distress` 时均只确认且没有 `synthetic-road`；明确记录查询在授权/未授权数据集仍走原 `distress` 与权限结果；规范限值、图像、施工、巡检测速/轨迹、报告、数据权限守卫均不进入 followup；当前问题先检索、当前无证据才查“当前+短题目”；当前有据优先引用、不调用模型；上一轮无关主题不随新概念发送；`再查一次` 无上一轮时不继承通用上下文，存在 `previous` 时仍按 `previous` 重跑。另有“承载力”通用成因可通过、含数值/等级仍拒绝的样例，以及原有 FIX2 的非合规原句/同义句、超时/503、旧格式、额外字段、长度和模型离线回归。

## 真实 A10 候选服务

复用既有 Qwen4 候选服务（别名 `ct-qwen4-candidate`），经临时回环转发和临时会话验收；未重启、未换模型、未改参数。整个 FIX3 迭代（含提示词/校验器早期输出、最终验收和浏览器）共发出 **24 次**真实候选推理请求：

- 早期迭代/废弃输出 11 次（不当作通过结果）；
- 最终 9 例验收脚本 9 次；
- 临时 Chrome 三步 4 次（classify 2 次、general 2 次）。

最终验收表的端到端耗时（仅单次本机观察，不是性能测量）如下；除明确写出的授权 `synthetic-road` 记录外，结果均不含该合成记录、不含通用标签：

| 案例（demo 数据集，除非注明） | intent / routing / status | 结果 | 模型调用 | 耗时 |
|---|---|---|---|---:|
| `坍塌是什么病害？`（无上下文） | knowledge / model / no_evidence | Qwen4 通用解释 88 字；标签与“非规范引用”；0 citations | classify + general | 3.59 s |
| `但是也有水泥路坍塌呀`（短上下文=上一行） | knowledge / followup / no_evidence | Qwen4 通用解释 85 字；0 citations；无 synthetic-road | general | 2.21 s |
| `那水泥路呢？`（同上下文） | knowledge / followup / no_evidence | Qwen4 通用解释 89 字；0 citations | general | 2.21 s |
| `水泥路坍塌`（无上下文） | knowledge / clarify / no_evidence | 原确认问句；无通用解释、无道路记录 | classify | 1.47 s |
| `查询水泥路病害记录`（同上下文） | distress / model / ok | 原授权 `synthetic-road` 的 1 条记录；无通用解释 | classify | 1.24 s |
| `查询水泥路病害记录`（同上下文；`not-authorised`） | distress / model / unavailable | 缺少授权数据或所需参数；无通用解释 | classify | 1.17 s |
| `那规范限值是多少？`（同上下文） | knowledge / rules / no_evidence | 原拒答；无通用解释 | 0 | 0.03 s |
| `那水泥路呢？`（同上下文 + 1×1 PNG） | knowledge / model / no_evidence | 原拒答；无通用解释 | classify（含图） | 2.01 s |
| `再查一次`（无上下文，无 previous） | knowledge / clarify / no_evidence | 原确认问句；未继承通用上下文 | classify | 1.32 s |

- 最终 9 例的 9 次调用为 classify 6 次、general 3 次；三个 general 请求都没有 `tools`，也没有图像；两个真实续接的请求只带 80 字上限的上一轮短问题。`那规范限值是多少？` 与图像例未触发通用解释。
- 真实 A10 上的因果差异：FIX2 对 `但是也有水泥路坍塌呀` 没有短上下文而会进入 `distress/model`；FIX3 最终代码中同一原句走 `followup/no_evidence`，返回 85 字通用解释、0 citations。本轮没有对 `fed7814` 再独立发起真实复现请求，复现描述来自来报，并通过代码路径核对。

## 隔离 Chrome 两轮端到端

临时 app 使用 demo 合成数据、在线 Qwen4 模式、经临时回环转发到真实 A10；独立无头 Chrome 159.0.8154.60 使用全新临时用户目录，未触碰用户现有 Chrome 测试页或既有服务页面。页面与请求日志检查通过（13 条事件，`jsExceptions=[]`；1280×900 及 390×844 无横向溢出）：

1. 用户原句 `坍塌是什么病害？` → 标题“CycleTwin · 通用解释”，标签 **“Qwen4 通用解释 · 未检索到依据”**，声明“非规范引用”，88 字 Qwen4 回答，0 个 blockquote、0 个链接，页面无 `synthetic-road`；请求只有 `question`/`dataset`/`intent=auto`。
2. 用户原句 `但是也有水泥路坍塌呀` → 同样标题/标签/声明，85 字 Qwen4 回答（开头“水泥路面同样会发生坍塌……”），0 citation、0 blockquote、0 链接；页面说明“承接上一轮通用解释；仅带上一轮短问题，未带引用或记录”；请求恰好只增加 `general_context: {question: "坍塌是什么病害？"}`，没有 previous、引用、记录或图片。
3. 同一临时页继续提交 `再查一次` → “CycleTwin · 需要确认”与原确认问句，无通用标签、无引用，也未附带 `general_context` / `previous`；旧短上下文没有串到重复操作。

真实浏览器截图（1280×1386，sha256 `e87dda7f5bef632519936ea0642b7d189b26d3f997d4febbec0199fa08793138`）：[general-fallback-fix3.png](general-fallback-fix3.png)。截图只显示 demo 合成数据与真实 Qwen4 输出；无密钥、主机地址或真实数据。

## 未验证边界

- 真实 A10 只做低量合成请求（24 次含早期废弃输出），没有跑分或统计代表性；最终验收表是单次观察，不表示延迟/质量分布。规则/有据引用主要靠离线夹具测试；本轮没有用真实授权资料、真实巡检图片、轨迹或 C3 测速场景走新增路径。
- 承接识别是文本启发式，不能覆盖所有口语、暗指、跨轮省略或语义含糊；未覆盖的说法会回到原分类、确认或拒答。分类器或 Qwen4 自身仍可能判错；本地校验不是事实核验，也不保证覆盖所有规避表达。
- 上下文只由页面在上一轮成功 `general_explanation` 后回交。服务端无会话状态，不能独立证明客户端提交的 `general_context` 确属“上一轮成功通用解释”；它始终按不可信提示处理，仍需通过当前问题守卫、检索优先、规范/数据/权限/图像/方法守卫和静态输出校验。直接伪造该可选字段不能带出记录、引用或工具输出。
- 浏览器只验收一个本机 Chrome 版本、一个临时 app 流程；未测其他浏览器、屏幕阅读器、真实移动端或真实 A10 页面以外的演示入口。临时 app 用的是真实 A10 服务，与既有 18781 页面无关。
- 未修改、未重启远端 Qwen4 服务，未改 SSH/网络配置或 `agent/server.py`；本次所有临时 app、Chrome、目录、密钥副本、转发在本轮提交后回收。
