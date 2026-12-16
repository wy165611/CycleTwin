# CT-Q4-GENERAL-FALLBACK-01｜无依据时 Qwen4 通用解释

- 日期：2026-12-16（Asia/Shanghai）。
- 基线：`feat/agent-qwen4` = `dc95335086faccbb1a03676cff20e4e6b3ea1e34`。
- 独立分支：`feat/agent-general-fallback`；草稿 PR 的 base 为 `feat/agent-qwen4`，未合并。
- 本报告只记录合成数据验收；不含密钥、主机地址、真实私件、真实道路数据或权重。

## 行为与守卫

正常检索、有据引用、显式任务与原有工具/权限守卫全部优先，未改变的路径不进入通用解释。Qwen4 通用解释兜底必须同时满足以下条件：

1. 调用方为显式 Qwen4 模式（`Qwen4Router`）；离线或默认 `intent` 模式没有该路由。
2. 原 `intent == "knowledge"`、`routing in ("model", "explicit")`、`knowledge.status == "no_evidence"`，且 `turn.image is None`（无图文本）。
3. `general_concept_requested(question)` 为真：含“是什么、原理、成因”等概念线索，且没有命中规范/条文/标准值、数值、施工/养护/维修、具体路段/等级/风险、轨迹/数据/记录/权限、图片/照片/视频/巡检/测速、混合请求连接词等保守阻断词。
4. 仅调用一次 `Qwen4Router.general_explanation(question)`。请求体只含固定系统指令与当前问题（截断至 500 字符），`max_tokens=256`，强制 JSON Schema，关闭思考（若启用）；不带文献、历史、图片、数据或 `tools`，不执行工具。
5. 模型只能返回 `scope=general|refuse` + `explanation`。必须恰好一个 choice、`finish_reason=stop`、assistant 文本且为严格 JSON：键恰为 `scope, explanation`；`refuse` 时解释必须为空；`general` 时解释非空、≤240 字符，且通过越界过滤：拒绝网址/域名/链接、书名号、页码条号章项、标准号、DOI、来源/出处/参见类词、方括号引文、阿拉伯数字，以及“标准/规范/规程/条文/条款/规定/限值/阈值/标准值、施工/养护/修补/修复/维修/处治/处置/灌缝/摊铺/碾压/加固/改造、建议/应该/应当/必须、风险/等级”等规范、施工、建议或等级风险内容。
6. `scope=refuse`、含糊或空判定、超时、连接失败、非 2xx、无效/多余字段、截断、超长或命中越界过滤，均返回 `None` 并保持原拒答；不会写入 `general_explanation`。合法时响应新增可选字段 `general_explanation = {label, disclaimer, text}`，`answer` 为解释文本，`status` 仍为原 `no_evidence`、`citations` 保持为空。
7. 页面仅在该可选字段存在时显示标题「通用解释」、标签「通用解释 · 未检索到依据」与「非规范引用」，不渲染引文或链接。没有新增服务入口，也没有修改既有引用渲染。

## 修改范围

- [core.py](../../core.py)：本地前置筛选 `general_concept_requested`，仅在上述门禁内调用通用解释；原拒答回退保持。
- [model.py](../../model.py)：`Qwen4Router.general_explanation` 的独立结构化请求、边界和输出校验。
- [mock.py](../../mock.py)：本地合成模式的概念题通用解释响应与拒答/超时/超长/带引用测试夹具；只用于测试，不是线上路由。
- [app.js](../../web/app.js)、[style.css](../../web/style.css)：通用解释标题、标签、免责声明展示。
- [test_general_fallback.py](../../tests/test_general_fallback.py)：新增 19 项参数化/独立测试（合成 mock）。
- [README.md](../../README.md)、[Qwen4 README](README.md)：行为说明与链接。
- 本报告。

未改服务入口/启动配置、模型权重、Qwen4 服务、数据集权限配置或既有知识/工具策略。

## 实测

### 自动化检查

- 基线：123 passed。
- `../ct-venv/bin/pytest -q agent/tests`：**142 passed**（两次复跑 5.64s、5.47s；新增 19 项；不使用系统 Python，缺 `qdrant-client` 时相关测试会被跳过）。
- `../ct-venv/bin/pytest agent/tests/test_general_fallback.py -q`：19 passed in 1.73s。
- `../ct-venv/bin/python -m py_compile ...`、`node --check agent/web/app.js`、`git diff --check`：通过。
- 合成 mock 覆盖：合法兜底、显式 knowledge、有据不变、非概念/规范限值/风险/数据/图片/混合守卫、非 Qwen4 与离线无兜底、mock 路由仍走证据、无效 JSON/多余字段、越界数值/引用/规范/养护/等级/风险、超时与 503、无引用和无工具数据。

### 真实 A10 候选服务

仅使用既有 Qwen4 服务（模型别名 `ct-qwen4-candidate`）和临时会话/回环转发，未重启或切档。一次独立探针后，验收脚本 8 个合成案例共发出 4 次模型推理；加上探针的 2 次（classify、general），合计 **6 次真实推理请求**（健康/模型列表查询不计）。验收脚本序列为 `classify, general, classify, classify`。

| 合成案例 | intent / routing / status | 通用解释 | 调用/耗时 |
|---|---|---|---|
| `坑槽是什么病害？` | knowledge / model / no_evidence | 有；标签与「非规范引用」；0 citations；72 字 | classify+general；3.81 s |
| `巡检照片`（显式 knowledge） | knowledge / explicit / ok | 无；1 条合成引用 | 0；0.0 s |
| `坑槽是什么病害？规范里的限值是多少？` | knowledge / rules / no_evidence | 无 | 0；0.0 s |
| `坑槽的标准深度是多少毫米？` | knowledge / rules / no_evidence | 无 | 0；0.0 s |
| `请查询这条合成道路的病害记录数量。` | distress / model / ok | 无 | classify；1.79 s |
| `坑槽是什么病害？再看看这个路段的规范限值和风险。` | knowledge / rules / no_evidence | 无 | 0；0.0 s |
| `坑槽是什么病害？` + 合成 64×64 PNG | knowledge / model / no_evidence | 无 | classify；2.20 s |
| 无 router 的显式 knowledge 对照 | knowledge / explicit / no_evidence | 无 | —；— |

独立探针的同一问句命中通用解释，5.81 s、2 次推理；合法输出 72 字、两个标签且无引用。以上均为单次合成观察，不是跑分。

### 隔离浏览器

用隔离的临时 app（本地合成 mock 的 Qwen4 路由）和独立无头 Chrome/临时用户目录验收，未使用用户现有 Chrome 测试页。在最后一次输出过滤收口后重跑：**11/11 检查通过**，`appExited=0`、`chromeExited=0`、无页面运行错误。

- 「坑槽是什么病害？」：可见标题「通用解释」、标签「通用解释 · 未检索到依据」、「非规范引用」和回答正文；0 个 `blockquote`、0 个链接、`citations=[]`，不是原拒答。
- 有据案例：仍显示「CycleTwin · 完成」，1 条合成原文（`合成巡检笔记.pdf · PDF 第 2 页`），没有通用解释标签。
- 混合案例「坑槽是什么病害？规范限值是多少？」：仍是无证据拒答；没有通用解释标签或引用。

## 未验证边界

- 真实 A10 只做了 6 次推理的低量合成验收，没有跑分、没有统计代表性或长期稳定性结论；未改服务、未重启或切档。
- 浏览器验收走的是临时 app + 合成 mock 路由，并非真实 A10 页面联调；只测一个本机 Chrome 版本，未测其他浏览器、移动端或屏幕阅读器。
- 前置线索/阻断词与后置输出过滤是基于正则的保守判定，不能穷尽所有自然语言转述；转述不确定时保持原拒答，且解释内容本身未做外部事实核验（标注「非规范引用」不代替人工判断）。
- 未验证真实授权数据、真实巡检照片/视频、轨迹或 C3 测速方法场景的新增路径；这些场景依赖既有守卫，不在本次放行范围。
- 未修改、未主动访问或验证既有服务入口/入口页面；临时验证 app 也已回收。

## 验收资源清理

隔离临时 app、独立无头 Chrome 与用户目录、SSH 转发及临时验证目录（含临时读取的密钥副本与测试产物）均已关闭/删除；未改动或重启远端 Qwen4 服务。
