# CycleTwin 养护优先等级判定规则 · V0 试点冻结版

**状态：V0 试点冻结版（离线合成 CLI 已落地，不改动既有核心模块）。** 保留前期文献溯源核验的全部数值阈值不变，补充 5 项试点治理修订。全部行为指标均为工程优先次序代理判据，**不换算为事故概率或碰撞风险值**；单目影像不推算病害深度。

## 相对初版草稿的 5 项冻结修订

1. **A、B 并列展示，不强行合成单一等级**：主视图（`primary_parallel_view`）并列输出**轨道 A（几何初评）**与**轨道 B（骑行行为与机动车暴露评估）**。自由流轨迹不足时保留轨道 A 的几何初评，轨道 B 输出 **`HOLD`（暂不定级）**。同时在看数据前事前写清增量融合规则 **M1 vs M2**（见下文第 4 节）。
2. **现场记录与编码规程**：按病害点统计，每名骑行者在同一点位只算一次（必填唯一匿名 `rider_pass_id`，重复直接拒绝），以上游自由流表现作基线。**跨裂缝不算越线**；越线必须明确记录所跨的机非边界（`CrossingBoundary`）。`crossing` 严格四值分记：`yes`（看清且越线）、`no`（看清未越线）、`unknown`（被遮挡看不清）、`not_applicable`（没有可跨边界；不计入 `unknown`，不触发缺证 `HOLD`）。
3. **30 条仅作试点门槛，并执行 `stop_push` / `slowdown` 逐条一致性核对**：`N_min = 30` 不是统计可靠保证；`0/30` 越线的精确单侧 95% 置信上界（Hanley & Lippman-Hand, 1983）为 **9.50%**，**不能代表实际越线率低于 5%**。每项指标必报 `reported_fraction`（`发生人数/可判定人数`）、`unknown` 与 `not_applicable`。逐条核对：
   - 编码为 `distress_stop / distress_push / distress_stop_and_push` 但实测相对减速 `< 15%` 的矛盾记录直接拒绝；
   - `response == "unknown"` 且实测相对减速 `< 15%`（已确认没减速）的记录，同时判定 `slowdown = no` 与 **`stop_push = no`**，绝不在最坏情形中翻转成病害停推。
4. **几何误差跨档默认 `HOLD`，并计入道路总宽测量误差**：`evaluate_method_a` 默认开启 `hold_on_geometry_error = True` 与 `road_width_measured = True`。将道路总宽误差 $\Delta_W = \varepsilon_{\text{road}}$（若来自精确设计图纸可显式设 `road_width_measured = False`）与最大连续净宽自由段端点误差 $\Delta_c$ 合成二维误差盒 $(c', W')$；若最好/最坏角点跨档，默认直接输出 **`HOLD`（暂不定级）**。
5. **受控对照锁定相同机动车暴露条件**：`evaluate_controlled_comparison` 强制将**完全同一份 `ExposureInput` 及计算区间 `[E_min, E_max]`** 同时传给 **M1（几何＋同样车速车流）** 与 **M2（几何＋同样车速车流＋骑行行为）**，隔离“加上骑行行为”带来的纯边际变化，杜绝混入车速车流差异。

---

## 1. 运行方式（离线合成验证）

在仓库根目录执行：

```sh
.venv/bin/python priority_grading_v0.py examples/priority-grading-v0-synthetic.json
.venv/bin/python -m pytest -q tests/test_priority_grading_v0.py
```

CLI 为只读入口，拒绝非合成来源、重复 JSON 键、非法数值、重复 `rider_pass_id`、边界与 `crossing` 矛盾记录及末级符号链接，按 `candidate_id` 排序并以 `sort_keys=True` 输出确定性 JSON。

---

## 2. 冻结数值阈值总表（精确 `Fraction` 有理口径）

| 模块 | 参数名 | 冻结值 | 判定口径 | 主要依据（详见前期文献审计） |
| :--- | :--- | :--- | :--- | :--- |
| Step 0 几何闸门 | `allowed_grades` / $\varepsilon_{\max}$ | `{"A","B"}` / `0.10 m`（A 级建议 `0.05 m`） | 拒 C 级；$\max(\varepsilon_{\text{road}},\varepsilon_d)>0.10$ 判 `HOLD` | `contracts.py`、`docs/p0-02.md`、Małek (2023) |
| Step 0 行为闸门 | $N_{\min}$ / `missing_warn` | `30` 条 / `0.10` | $N<30$ 判 `HOLD`（仅试点门槛）；缺失 `>10%` 警示不改分母 | Hanley & Lippman-Hand (1983)、`pilot_stats.py`、`inventory.md` |
| Step 0 暴露样本 | $M_{\min}$ / $T_{\min}$ | `20` 辆 / `900 s` | 非硬隔离路段不足时对应子指标标 `unknown`（`[1,3]`） | ITE 测速样本量公式、HCM 15 min 窗、`inventory.md` |
| 方法 A（净宽） | $W_{\text{crit}}$ / $W_{\text{comf}}$ | `1.50 m` / `2.00 m` | 有侵占：$c<1.50$ 高；$1.50 \le c < 2.00$ 中 | GB/T 51439—2021、DB11/ 1761—2020、DB11/T 1116—2024、CJJ 37—2012、CROW、LTN 1/20、Mekuria (2012) |
| 方法 A（损失率） | $\rho_{\text{med}}$ / $\rho_{\text{high}}$ | `0.25` / `0.50` | 有侵占：$\rho \ge 0.50$ 高；$0.25 \le \rho < 0.50$ 中 | Mekuria 短板原则、DB11/T 1116 通行能力、CJJ 36—2016、Chang (2022) |
| 方法 B（个体） | $\delta_d$ / $\delta_v$ | `0.25 m` / `0.15` | `|offset_m| >= 0.25`；相对减速 `>= 0.15` 或停推 | `pilot_stats.py`、DB11/ 1761、Schmidt (2024)、Bronuela-Ambrocio (2025)、Lee (2020) |
| 方法 B（越线） | $r_{\text{cross}}$ | `0` / `0.05` | $c=0$: `=0`；$c=1$: `(0, 0.05)`；$c=2$: `>=0.05` | `pilot_stats.py` 5% 红线、Bronuela-Ambrocio (2025)、Myhrmann (2021) |
| 方法 B（停推） | $r_{\text{sp}}$ | `0.05` / `0.15` | $p=0$: `<0.05`；$p=1$: `[0.05,0.15)`；$p=2$: `>=0.15` | Bronuela-Ambrocio (2025) 急停 0%、85 分位通行底线 |
| 方法 B（横移） | $r_{\text{off}}$ | `0.25` / `0.50` | $o=0$: `<0.25`；$o=1$: `[0.25,0.50)`；$o=2$: `>=0.50` | Wu et al. (2015)、Bronuela-Ambrocio (2025) |
| 方法 B（减速） | $r_{\text{slow}}$ | `0.15` / `0.30` | $s=0$: `<0.15`；$s=1$: `[0.15,0.30)`；$s=2$: `>=0.30` | Kaths (2023)、Lee (2020)、Bronuela-Ambrocio (2025) |
| 暴露 E1–E3 | $V_{85}$ / $Q_{\text{lane}}$ | `30 / 40 km/h`、`150 / 300 veh/h/lane` | 硬隔离锁 E1；其余取 $\max(e_V, e_Q)$ | DB11/ 1761 §6.4.1、GB 55011 §3.4.6、CJJ 37 表 3.2.1、FHWA BSG/SBL、HCM 折算 |
| 同档排序权重 | `(cross, off, slow)` | `(0.50, 0.20, 0.30)` | 显式可配置安全导向默认权重 | Chang (2022)、Schneck & Gaspay (2024)、FHWA BSG |

> 可选深度 `depth_m`：主判定模型不要求病害深度；仅当存在独立实测并附 `depth_measurement_id` 时附加坑槽参考提示（`<0.025 m` / `0.025–0.050 m` / `>0.050 m`）。

---

## 3. 核心数学公式

### 3.1 方法 A：二维几何误差盒 $(c', W')$

设 $W = \text{exact}(R.\text{width})$，自由段最大净宽 $c$，损失率 $\rho = 1 - c/W$。当存在侵占（`occupied_m` 非空且 $c < W$）时，分段短板函数 $g_A(c; W) \in \{1\text{ (LOW)}, 2\text{ (MEDIUM)}, 3\text{ (HIGH)}\}$：

- $g_A = 3$ 若 $c < \frac{3}{2}$ 或 $\rho \ge \frac{1}{2}$；
- $g_A = 2$ 若非高档且（$c < 2$ 或 $\rho \ge \frac{1}{4}$）；
- $g_A = 1$ 若 $c \ge 2$ 且 $\rho < \frac{1}{4}$；无侵占直接取 $1$。

记 $\Delta_W = \varepsilon_{\text{road}}$（`road_width_measured=True`）或 $0$。对每个自由段 $i$（名义宽度 $c_i$），左、右端点若贴道路边则各计 $\Delta_W$，贴病害边则各计 $\varepsilon_d = \max_j \varepsilon_j$；该段误差 $e_i$ 是两端贡献之和。最宽自由段在误差范围内可能换成另一段，因此分别取所有自由段下界、上界的最大值：

- $c_{\min}=\max_i\max(0,c_i-e_i)$，$c_{\max}=\max_i(c_i+e_i)$。整体区间可以不对称；`c_interval_m` 为判级使用的范围，`delta_c_m` 仅汇总两侧偏差的较大值。无侵占仍单独处理；完全占满时保留 $[0,2\varepsilon_d]$ 的原有约定。
- 最坏角点：$G_{A,\max} = g_A(c_{\min};\;W+\Delta_W)$。
- 最好角点：若 $c_{\max} \ge W-\Delta_W$ 则 $G_{A,\min}=1$，否则 $G_{A,\min} = g_A(c_{\max};\;W-\Delta_W)$。
- 若 $G_{A,\min} < G_{A,\max}$，默认输出 **`HOLD`**（暂不定级）。

### 3.2 方法 B：零否定纯正单调合成算子与耦合不确定盒

对四项指标极端敏感性区间 $[L_k, U_k] = [y_k/N,\; (y_k + u_k)/N]$（无边界站点越线锁定 $[0, 0]$）及外部暴露区间 $[E_{\min}, E_{\max}]$：

$$M(c,p,o,s) = \mathbb{I}[\max(c,p,o,s) \ge 1], \qquad H(c,p,o,s,e) = \mathbb{I}\bigl[(p \ge 2) \lor (c \ge 2) \lor (c \ge 1 \land e \ge 3) \lor (\max(o,s) \ge 2 \land e \ge 2)\bigr]$$
$$\Phi(c,p,o,s; e) = 1 + M(c,p,o,s) + H(c,p,o,s,e) \in \{1, 2, 3\}$$

经逐条核对后仍严格满足 $I_{\text{sp}} \le I_{\text{slow}}$，且盒角点 $(L, E_{\min})$、$(U, E_{\max})$ 均属于联合可行域，因此：

$$G_{B,\min} = \Phi(L; E_{\min}), \qquad G_{B,\max} = \Phi(U; E_{\max})$$

当且仅当 $G_{B,\min} = G_{B,\max}$ 时定级，否则输出 **`HOLD`** 并报告真正导致跨档的实质敏感维。

---

## 4. 事前冻结的受控增量融合规则（M1 vs M2，共用相同暴露 $e$）

为在论文中回答“在几何基础上加上骑行行为后会怎样”，并排除机动车车速车流差异干扰，两套方案**必须共用完全相同的暴露 $e$**：

- **M1（几何＋同样机动车暴露基线）**：
  $$\Psi_{A+E}(a, e) = \begin{cases} 1, & a = 1 \\ 3, & (a = 3 \land e \ge 2) \lor (a = 2 \land e = 3) \\ 2, & \text{其他} \end{cases}$$
- **M2（几何＋同样机动车暴露＋骑行行为融合）**：
  $$\Psi_{\text{fused}}(m_1, g_b) = \max(g_b,\; m_1 - 1), \quad m_1 = \Psi_{A+E}(a, e),\; g_b = \Phi(c,p,o,s; e)$$
  含义：上行风险以实测危险骑行行为为准；下行回调最多 1 档，保留预防性养护底线。
- 任一前置输入未过闸门或上下界跨档时，**M2 输出 `HOLD`**，绝不静默退回 M1 或 A。

---

## 5. 局限与声明

- 仅用显式 `source: "synthetic"` 数据测试软件契约与规则完备性，不代表实拍结论。
- 现场实施前须由教师核对本 V0 冻结版及对应 Git 提交号；见数据后衍生的新分析须另标探索性。
