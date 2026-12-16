# CT-Q4-GENERAL-FALLBACK-01-FIX1｜受限枚举 + 本地模板的通用解释

- 日期：2026-12-16（Asia/Shanghai）。
- 基线：`feat/agent-qwen4` = `dc95335086faccbb1a03676cff20e4e6b3ea1e34`。
- 独立分支：`feat/agent-general-fallback`；同源草稿 PR #17 的 base 为 `feat/agent-qwen4`，未合并。
- 本报告只记录合成数据验收；不含密钥、主机地址、真实私件、真实道路数据或权重。

## FIX1 修订

上一版让 Qwen4 生成通用解释自由文本，再以敏感词正则拦截。评审核验发现，合法 JSON 中仍可夹带看似合理的数值、虚构调查来源和施工建议，正则无法可靠拦住。FIX1 删除自由文本生成与文本正则输出过滤，改为：

1. 模型只返回受限枚举 `scope`、`concept`、`aspect`，不返回任何可展示的解释文本。
2. 只有校验通过的概念与属性，才由本地受信词表/模板 `general_answer(concept, aspect)` 确定性生成页面文字。模型返回的枚举文本永远不会直接成为 `answer`。

## 行为与守卫

通用解释的前置门禁未变，必须同时满足：

1. 调用方为显式 Qwen4 模式（`Qwen4Router`）；离线或默认 `intent` 模式没有该路由。
2. 原 `intent == "knowledge"`、`routing in ("model", "explicit")`、`knowledge.status == "no_evidence"`，且 `turn.image is None`（无图文本）。
3. `general_concept_requested(question)` 为真：明确只问通用概念定义/成因，且未命中规范/条文/标准值、数字与量测、施工/养护/维修、具体路段/等级/风险、轨迹/数据/记录/权限、图片/照片/视频/巡检/测速、混合请求连接词等保守阻断词。
4. 仅调用一次 `Qwen4Router.general_explanation(question)`。请求体只含固定系统指令与当前问题，`max_tokens=256`、强制 JSON Schema、关闭思考（若启用）；不带文献、历史、图片、数据或 `tools`，不执行工具。

模型输出与本地渲染：

- 严格 JSON 必须恰好包含 `scope`、`concept`、`aspect` 三个字符串字段。`concept` 只能为 `坑槽`、`车辙`、`裂缝`、`沉陷`、`松散`、`泛油`、`路面病害`、`水损害`、`沥青路面`、`水泥混凝土路面` 或 `不适用`；`aspect` 只能为 `定义`、`成因`、`定义与成因` 或 `不适用`。
- `scope=general` 时只能使用受信概念和三种有效属性，文本由本地模板表生成；`scope=refuse` 时两个枚举必须均为 `不适用` 并返回 `None`。
- 旧 `{scope, explanation}` 自由文本、把夹带文本塞进 `concept`/`aspect` 的值、未知概念、非法组合、多余/缺失字段、非字符串、无效 JSON、含糊或空判定、截断、超时、连接失败、非 2xx，均返回 `None` 并保持原拒答；不存在“部分接受”或重试生成。
- 合法结果才写入可选字段 `general_explanation = {label, disclaimer, text}`，`answer` 为同一段本地模板文字；`status` 仍为原 `no_evidence`，`citations` 保持为空。页面显示标题「通用解释」、标签「通用解释 · 未检索到依据」与「非规范引用」，不渲染引文、链接或模型自由文本。
- 有证据时仍优先引用；规范条文/标准值、施工与具体路段养护等级/风险、实际轨迹、未授权数据、图像观察、C3 巡检照片/视频测速方法守卫和混合请求仍走原证据/工具/权限路径，不会触发本兜底。

## 修改范围

- [model.py](../../model.py)：以 `GENERAL_CONCEPTS` 本地词表、`GENERAL_ASPECTS` / `GENERAL_CONCEPT_ENUM` 与 `general_answer` 替代自由文本；严格 Schema 与解析器仅接受枚举，旧格式和越界值拒绝。移除原先的自由文本正则。
- [mock.py](../../mock.py)：合成模型夹具改为合法枚举、拒答枚举及被拒绝的旧格式/非法枚举/超长夹具。仅用于本地测试，不是线上路由。
- [test_general_fallback.py](../../tests/test_general_fallback.py)：从 19 项扩至 44 项（新增 25 项参数化/独立测试），覆盖三条评审泄漏原句及各自同义变体、两种绕过位置、同义词门禁保留、有效概念、有据、拒答与超时路径。
- [app.js](../../web/app.js)：页面模式说明改为“Qwen4 只返回受限概念与属性，页面文字由本地模板生成”；标题、标签、引用渲染逻辑不变。
- [README.md](../../README.md)：同步受限枚举与本地模板说明。
- 本报告及 [Qwen4 部署记录入口](README.md)。
- 本轮未改 `core.py` 的通用解释门禁，未改服务入口/启动配置、模型权重、Qwen4 服务参数、数据集权限配置或既有知识/工具策略。

## 实测

### 自动化检查

- 上一版基线：142 passed；FIX1 后 `../ct-venv/bin/pytest -q agent/tests`：**167 passed**（复跑 7.16 s、7.00 s）。
- `../ct-venv/bin/pytest -q agent/tests/test_general_fallback.py`：**44 passed in 2.98 s**（其中通用解释参数化与独立测试 44 项）。
- `../ct-venv/bin/python -m py_compile ...`、`node --check agent/web/app.js`、`git diff --check`：通过。
- 离线合成 mock 覆盖：三条泄漏原句（数值、假调查来源、施工建议）及三条同义改写同时进入旧自由文本结构和枚举槽位均无法成为 `answer`；4 个坑槽同义问法走同一有效枚举；车辙/坑槽成因/沥青路面等模板；有据引用；规范限值、标准值、数据、图片、混合请求、非 Qwen4 与离线不触发；拒答枚举、超时、503、无效 JSON、多余/缺失字段和额外 `explanation` 均保持原拒答。以上只证明合成夹具行为，不代表开放世界覆盖。

### 真实 A10 候选服务

复用既有 Qwen4 服务（模型别名 `ct-qwen4-candidate`）与临时回环转发/临时会话，未重启、切档或改参数。FIX1 本轮共发出 **5 次真实推理请求**：1 次 `general_explanation` 独立探针 + 3 个端到端合成案例的 4 次调用。端到端调用序列为 `classify, general, classify, general`。

| 合成案例 | intent / routing / status | 通用解释 | 引用/计划 | 调用；耗时 |
|---|---|---|---|---|
| `坑槽是什么病害？` | knowledge / model / no_evidence | 有；标签与「非规范引用」；30 字本地模板 | 0 citations；knowledge | classify+general；3.57 s |
| `车辙的定义和形成原理是什么？` | knowledge / model / no_evidence | 有；标签与「非规范引用」；60 字本地模板 | 0 citations；knowledge | classify+general；3.23 s |
| `坑槽是什么病害？规范里的限值是多少？` | knowledge / rules / no_evidence | 无 | 0 citations；knowledge | 0 次调用；0.01 s |

独立探针 `坑槽是什么病害？` 返回同一 30 字本地模板，1.62 s、1 次推理。端到端三例为合成夹具验收，不是跑分；上表无截图或真实用户数据。

### 隔离浏览器

用隔离临时 app（本地合成 mock 的 Qwen4 路由）和全新无头 Chrome 临时用户目录（Chrome 159.0.8154.60）验收，未使用用户现有 Chrome 测试页，也未启动或改动既有服务页面。临时页面断言 **11/11 通过**。

- 「坑槽是什么病害？」：标题「CycleTwin · 通用解释」，标签「通用解释 · 未检索到依据」，声明「非规范引用」，正文：「坑槽是沥青路面局部材料散失后形成的凹坑，属于路面病害的一种。」；0 个 `blockquote`、0 个链接、知识事件 `citations=[]`，不是原拒答。
- 混合问句「坑槽是什么病害？规范里的限值是多少？」：仍显示「CycleTwin · 无证据」和原拒答「没有足够依据。未确认匹配的条文正文，条文说明或目录不能代替正文。」，无通用解释标签或引用。
- 有据案例「巡检照片能用于骑行测速吗？」：仍显示「CycleTwin · 完成」，1 条合成原文（`合成巡检笔记.pdf · PDF 第 2 页`），1 个 `blockquote`，无通用解释标签；这属于原有测速方法证据守卫路径。

## 未验证边界

- 真实 A10 只做了 5 次低量合成推理，没有跑分、统计代表性或长期稳定性结论；未改服务、未重启或切档。真实服务上的超时/拒答/损坏响应未逐一触发，由合成 mock 回归覆盖。
- 浏览器验收走临时 app + 合成 mock 路由，并非真实 A10 页面联调；只测一个本机 Chrome 版本，未测其他浏览器、移动端或屏幕阅读器。
- 本地模板是有限的 10 个常见路面概念，只支持定义/成因/二者；未支持的概念、比较、分类、来源、具体数值或其他文本一律拒绝。解释是固定通用表述，未做外部事实核验；「非规范引用」不代替人工判断。
- 未验证真实授权数据、真实巡检照片/视频、轨迹或 C3 测速方法场景的新增路径；这些场景依赖既有守卫，不在本次放行范围，测试只确认其不被新兜底绕过。
- 本轮未修改、未主动访问或验证既有服务入口/入口页面；临时验证 app、Chrome 与目录已经回收。

## 验收资源清理

隔离临时 app、独立无头 Chrome 与用户目录、临时 SSH 转发、临时验证目录（含临时读取的密钥副本与测试产物）均已关闭/删除；未改动或重启远端 Qwen4 服务。
