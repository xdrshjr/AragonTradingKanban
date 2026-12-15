# 研报分析深度与预测可信度增强（report-analytical-depth）

> 版本：**v2** ｜ 迭代：2/2 ｜ 节点：#1（设计评审）
> 上级文档：`docs/plans/research-report-institutional-grade/spec.md`（上一轮已交付，commit `f2eb4df`）
> 本文档**只做设计**，不含实现代码，不改动 `docs/plans/` 之外的任何文件。
> v2 变更：新增 `## 评审记录`（24 条 concern）与 `## 评审结论`；就地修复全部 P0（R-1~R-8）与 P1（R-9~R-20）。

---

## 评审记录（Review Notes）

> 评审人：senior reviewer ｜ 版本：v2 ｜ 评审对象：本文件 v1
> 评审维度：可行性（feasibility）／完整性（completeness）／一致性（consistency）／right-sizing。
> 每条 concern 的「依据」都是本轮在代码里实测到的行级事实，不是对 v1 自述的转述。凡 v1 的前提被实测推翻，直接在正文就地改掉，并在下方「修复落点」列给出章节。

### 一、实测依据（Evidence）

| 编号 | 实测事实 | 复核方式 |
|---|---|---|
| E-1 | `snapshot.py::_derive_valuation()`：`pe = None`（L333），`if latest and latest.revenue and latest.net_profit and last:` 分支体内仍是 `pe = None`（L335-L338），随后 `if pe is not None and len(closes) > 30:`（L340）**永假**，`percentile` 恒 `None` | 读 `snapshot.py` L319-L350 |
| E-2 | `forecast.py::_origin_hits()` 返回 `tuple[bool, bool]`，元素为 `inside80` 与 `inside50`；`CALIB_LEVELS = (80, 50)`；`calibrate()` **已经同时汇总** `cover80` 与 `cover50` | 读 `forecast.py` L263-L301、L40 |
| E-3 | `schema_budget.DEFAULT_MAX_PROMPT_BYTES = 32_768`；`report_doc.schema.json` 实测 `bytes=18162 / depth=11 / nodes=789`，**headroom = 14_606 B（44%）** | 调用 `schema_budget.measure(Path("api/app/agent/schemas/report_doc.schema.json"))` |
| E-4 | `ledger.py::_review_row()` 产出的字段只有 `version / originDate / h / horizonDays / scenarioKey / label / p5 / p50 / p95 / actual / bucket / hit50 / hit90 / dueDate` —— **没有任何预测概率**；`freeze_rows()` 也只冻结 `q = {p5,p25,p50,p75,p95}` | 读 `ledger.py` L31-L52、L77-L92 |
| E-5 | `schemas/report.py` 判别联合仍为 **14** 个块类；`ChartKind = Literal["line","bar","area","scatter","waterfall","band","equity"]`；`ChartPayload.kind: ChartKind`，而 `ChartBlock.type` 恒为 `"chart"` | 读 `report.py` L715-L722 |
| E-6 | 行数：`report_validator.py` **1258**、`numeric_claims.py` **1538**、`exporter.py` **780**、`snapshot.py` 591、`professional.py` 385、`outlook_blocks.py` 339、`technical_blocks.py` 266、`news_blocks.py` 134、`stage.py` 143 | 逐文件计行 |
| E-7 | `config.Settings` 的字段是 **snake_case**（`report_pro_enable_flows`、`report_pro_sensitivity_max_runs` 等），大写 `REPORT_DEPTH_LEVEL` 只是 `.env` 里的环境变量名 | 读 `config.py` L173-L190 |
| E-8 | `exporter.py` 对图表按 `kind` 做显式 `if/elif` 分派，未知 kind 落 `"Degraded rendering for chart kinds we cannot draw in pure Python."`；全文不含 `calibration` | 读 `exporter.py` 中 `kind` 相关行 |
| E-9 | `numeric_claims.py::derived_values()` 是一份**有限且不搜索**的命名派生量目录；`grounding_report()` 把未登记的派生量判成"缺口"（进分母）。新的百分数（ECE/Brier/覆盖率）若不加任何处理，会被判成编造 | 读 `numeric_claims.py`（`derived_values` / `grounding_report`） |
| E-10 | `web/lib/chartPalette.ts` 全站唯一；`web/lib/types.ts` 2487 行 | 读 web 目录结构 |
| E-11 | `event_study.run_event_study(bars, events, *, horizons, est_window, min_n, market_bars=None, layer="L2")` —— **超额收益靠 `market_bars` 去均值**，不传则只能是绝对收益 | 读 `event_study.py` 函数签名 |
| E-12 | `news/archive.py`：`MAX_EVENTS = 600`，但 `LOOKBACK_DAYS = 7`，且 `market_extra` 的 `event_study` 档 TTL 为 **7 天**；归档只保留「每标的一行、回看 7 天」的滚动窗口 | 读 `archive.py` L40-L46、`market_extra.py` TTL 段 |
| E-13 | `ledger.py`：`MAX_REVIEW_ROWS = 10`、`MIN_SUMMARY_ROWS = 4`；`review_prior()` 末尾是 `return reviewed[:MAX_REVIEW_ROWS]` —— **复盘样本被硬截断到 10 条** | 读 `ledger.py` L13-L14、L116 |
| E-14 | `professional.py::coverage_payload()` 的 `missing` 是 `sorted(set(outcome.missing) & set(DEPTH_SECTION_IDS_V2))` —— 只保留"章节 id"，任意模块名会被**过滤掉** | 读 `professional.py` L333-L360 |
| E-15 | `sensitivity.py::_metric()` 只把每次回测折算成一个 `sharpe` 数字，`run.returns` 用完即弃；`sensitivity()` 的返回里**没有任何收益序列** | 读 `sensitivity.py` L42-L51、L163-L178 |
| E-16 | `sensitivity()` 在网格越界或超预算时返回 `{"skipped": True, "reason": ...}`，**不是** `available=True` 的退化形态 | 读 `sensitivity.py` L134-L146 |
| E-17 | `scenarios.py` 的情景行只有 `prob` 一个概率字段（bear / base / bull 各一行），顶层有 `weightedReturn` / `weightedTarget`；**不存在 `prob_down`** | 读 `scenarios.py` 键名集合 |
| E-18 | `quant/` 目录下不存在 `robustness` / `calibration` / `forecast_eval` / `cost_elasticity` 模块；`brier|reliab|deflated|pbo|ece` 在 `api/app` 内无实现 | 列目录 + 关键词检索 |
| E-19 | `costs.cost_model(market)` 返回 frozen dataclass `CostModel(commission_bp, stamp_buy_bp, stamp_sell_bp, slippage_bp)`；`backtest.run_backtest(series, targets, cost, None, 1)` 接受成本模型作为入参 → 成本缩放可构造新 `CostModel` 实现，无需改回测内核 | 读 `costs.py`、`sensitivity.py` 调用点 |
| E-20 | `stage.py::_assemble()` 的调用顺序是 `assemble_market_signals` → `assemble_evidence` → `assemble_professional`，**三个入参只有 `doc` / `snapshot` / `repairs`，没有 session**；`ledger.py` 的模块 docstring 明确"本包不碰 DB" | 读 `stage.py` L76-L136、`ledger.py` L1-L5 |
| E-21 | `fusion.py::valuation_dim()` 要求 `pePercentile3y` 与 `peTtm` **同时**非空（`if percentile is None or pe is None or pe <= 0` 直接判"数据不足"），而 `peTtm` 恒 `None` → 估值维度**从未参与**融合评分，而其权重是 `WEIGHTS["valuation"] = 0.15` | 读 `fusion.py` L112-L125 |

### 二、Concern 清单

#### P0（阻断，必须修复 —— 已全部就地修复）

| 编号 | 维度 | Concern | 依据 | 修复落点 |
|---|---|---|---|---|
| R-1 | 完整性 | **G-1 修不彻底**：v1 只修 `_derive_valuation()` 的 `pe` 死分支，但下游 `fusion.py::valuation_dim()` 同样要求 `peTtm` 非空。即便补上 `relative_position`，估值维度仍然是 0% 参与度的死维度，融合分（占权重 0.15）永远拿不到它。v1 的 §5.2 变更清单**未列 `quant/fusion.py`** | E-21 | §4.8 补「下游消费者」小节；§5.2 增加 `quant/fusion.py` |
| R-2 | 可行性 | **G-4 前提失实，方案重复造轮子**：v1 §1/§2 称 `_origin_hits()` 只支持"单层 80% 判定"，实际它已返回 `(inside80, inside50)`，`calibrate()` 也已同时输出 `cover80` / `cover50`。缺的只是 95% 层。v1 却要新写 `forecast_eval.py::evaluate_intervals()` 全量重算三层 —— 这会引入**第二套 RNG 调用路径**，恰恰撞穿 v1 自己在 §10 立的"禁止第二套 RNG"红线 | E-2 | §4.4 改为"扩展 `CALIB_LEVELS` 到 (50,80,95)"；`forecast_eval.py` 降级为只做**误差与方向**指标 |
| R-3 | 可行性 | **G-2 的"历史事件源"不存在**：v1 §4.1 的算法是"在 `news/archive.py` 的既有归档中检索同 `event_key` 的历史事件"，并要求 `MIN_SAMPLES = 5`。但归档是 `LOOKBACK_DAYS = 7` 天、`event_study` TTL 也是 **7 天**的滚动窗口 —— 任意单一时点上，同一 `event_key` 在 7 天内凑出 5 个样本几乎不可能，该功能上线即恒为"样本不足"，等于没做 | E-12 | §4.1 改为「从价格序列自建事件样本」为主路径，归档只做增量补强；并给出 `MIN_SAMPLES` 与可达样本量的定量说明 |
| R-4 | 可行性 | **G-3 的多分类 Brier 无数据来源**：v1 §4.4 要求"三情景概率 vs 实际落点，多分类 Brier"，但复盘行里只有分位数与 `bucket`，**没有任何预测概率**；`freeze_rows()` 也不冻结 `prob`。v1 §12 的 E-4 只把这条列为"待评审需先核对"，正文并未解决 | E-4 | §4.4 明确两条路：① 立即可算的是**区间覆盖率校准**（数据已有）；② 情景 Brier 必须先把 `prob` 写进 `freeze_rows` 的 JSON 子键，且对老报告显式 `available=False` |
| R-5 | 可行性 | **校准样本被硬截断到 10 条**：`review_prior()` 返回 `reviewed[:MAX_REVIEW_ROWS]`（`MAX_REVIEW_ROWS = 10`）。v1 的 `MIN_REVIEWS = 8` 几乎等于上限，而 5 分箱 ECE 在 n≤10 时每箱平均 2 个样本 —— 算出来的 ECE 是噪声，不是校准。v1 的 AC-D-5/AC-D-6 用合成数据必然通过，却掩盖了生产路径永远出不了有意义的 ECE | E-13 | §4.4 增加"先解除 10 条截断"的前置项，并按 n 调整分箱数（`bins = clamp(floor(n/20), 2, 5)`） |
| R-6 | 可行性 | **G-5 的 PBO 没有数据来源**：v1 §4.2 要用 CSCV 算 PBO，需要**每个参数组的收益序列**；而 `sensitivity._metric()` 只保留折算后的 `sharpe`，`run.returns` 用完即弃。按 v1 的输入（`backtest, strategies`）根本算不出 PBO。此外重跑回测会与既有 `report_pro_backtest_budget_sec = 45s` 的总预算冲突，v1 未提 | E-15 | §4.2 明确"`sensitivity` 可选返回序列（`return_series=True`）或在 robustness 内限量重跑"，并给出预算分配 |
| R-7 | 一致性 | **AC-D-12 依赖的字段根本记不住新模块**：v1 §3.2 说把新模块可用性并入 `coverage_payload()`，AC-D-12 要求在 `coverage.missing` 记一条。但该字段是 `set(outcome.missing) & set(DEPTH_SECTION_IDS_V2)`，任何非章节 id 的模块名会被**静默过滤**，AC-D-12 不可能通过 | E-14 | §3.2 改为新增独立字段 `modulesMissing`（与 `missing` 并列），不动 `missing` 的既有语义 |
| R-8 | 一致性 | **§7 与 §5.3/AC-D-14 自相矛盾**：§7 声明新事实用"非 Pydantic、不跨进程"的 TypedDict 表达，只存在于内存；而 §5.3 + §9 + AC-D-14 又要求前端六个渲染器渲染 `available` / `reason` / ECE。事实若从不进文档，前端无从渲染。v1 全文没有写"每条事实落到哪个既有块字段"，"零新增块类"与"六个新渲染器"之间缺一座桥 | E-5 | §6.1 增补「事实 → 既有块的编码映射表」，把不可得态统一落到 `CalloutBlock`，把数值落到 `TableBlock`/`MetricsBlock`/`ChartPayload` |

#### P1（严重，必须修复 —— 已全部就地修复）

| 编号 | 维度 | Concern | 依据 | 修复落点 |
|---|---|---|---|---|
| R-9 | 一致性 | §6.2 把 `REPORT_CALIBRATION` / `REPORT_MIN_REVIEWS` 当作 `config.Settings` 的开关名列成一张表，与仓库惯例相反：`Settings` 字段一律 snake_case，大写只出现在 `.env` | E-7 | §6.2 表头改为「字段（snake_case）／环境变量，并补齐具体字段名 |
| R-10 | 一致性 | §0 与 §10 把"零新增块类"的必要性挂在"字节预算已很紧（上一轮 D-1 重演）"上。实测 headroom = **14_606 B（44%）**，"很紧"不成立。结论（零新增块类）可以保留，但**理由必须换成真实成本**：前端六个渲染器、导出分派、校验链、以及 `E-9` 的接地闸门。用假前提支撑架构决策，下一个节点会照着假前提做取舍 | E-3 | §0 重写约束理由；§10 风险表同步 |
| R-11 | 完整性 | §5.2/§5.3 变更清单**漏了 `api/app/services/exporter.py`**。新增 `ChartKind` 值在导出侧会落到"cannot draw in pure Python"的降级分支 —— PDF/Markdown 导出的研报会静默丢掉校准图与成本弹性图，而这条链路上没有任何测试会报警 | E-8 | §5.2/§5.3 增加 `exporter.py`；§8.2 增加导出侧 AC |
| R-12 | 一致性 | §5.2 要把"三类软失败校验"写进 `report_validator.py`，而该文件**已 1258 行**（`CLAUDE.md` 阈值 800）。上一轮正是因为"该文件已超 800 行"才把证据装配拆成 `stage.py`（`stage.py` 的模块 docstring 写明了这一点）。在同一个文件上继续加代码，重复了上一轮刚纠正过的做法 | E-6 | §5.2 改为新建 `report_evidence/soft_checks.py`，`report_validator.py` 只加一次调用 |
| R-13 | right-sizing | AC-D-16 要求"单文件 ≤ 800 行"，但被改动/被引用的 `report_validator.py`（1258）与 `numeric_claims.py`（1538）**改动前就已越界**，该 AC 对它们不可达，等于给一个必然失败的验收项 | E-6 | AC-D-16 改为"新增文件 ≤ 800 行；被改文件改动后行数不得增加" |
| R-14 | 完整性 | AC-D-2 的判据 `grep -c "^class .*Block("` 会误匹配非联合成员；且枚举扩展的真正落点是 `ChartKind` / `ChartPayload.kind`，不是 `ChartBlock.kind`（`ChartBlock.type` 恒为 `"chart"`）。按 v1 的写法，实施者会改错位置 | E-5 | AC-D-2 改为对 `ChartKind` 的精确断言；§6.1 表同步更正字段路径 |
| R-15 | 完整性 | §4.5 的判定规则写"`prob_down >= 0.5`"，但 `scenarios.py` 的情景行只有 `prob`（bear/base/bull 各一行），**不存在 `prob_down`**。规则无法直接实现 | E-17 | §4.5 改写为"bear 行的 `prob`"，并给出 `weightedReturn` 符号判定 |
| R-16 | 完整性 | AC-D-13 要求标出"盈亏平衡成本倍数"，但 §4.3 只跑 `[0.5x,1x,2x,3x]` 四档。盈亏平衡点通常落在档位之间，四点网格**无法判定**；v1 未给插值或扩展方法 | E-19 | §4.3 增加"命中零点后再用二分补 2~3 次回测收敛到 ±0.05x" |
| R-17 | 一致性 | §4.7 要求"把种子写入报告"以支撑复现。但 `make_seed(symbol, last_date, version, paths, salt)` 是**输入的确定性函数**，且写入种子需要新增文档字段，与"零新增块类/字段"冲突 | E-3 | §4.7 改为"记录种子输入并复算"，不新增字段 |
| R-18 | 一致性 | §3.3 把新模块挂在 evidence 阶段，但 `stage.py` 的三个入口只有 `doc`/`snapshot`/`repairs`，**没有 session**；`ledger.py` 也明确"本包不碰 DB"。v1 未指定 `prior_ledgers`（复盘数据）从哪里进入，实施者极易在 evidence 阶段引入 DB 访问，破坏既有的"纯函数"分层 | E-20 | §3.2 增加"数据入口约定"：新模块只读 `snapshot`，复盘序列由接线层预先放进 `snapshot` |
| R-19 | 可行性 | §4.1 说 `impact_history` 调用 `event_study` 算"超额收益"，但 `run_event_study` 的 `market_bars` 默认为 `None` —— 不传基准就只能是绝对收益，"超额"二字在文案上即失真 | E-11 | §4.1 明确必须传 `market_bars`（指数或同业篮子），否则文案降级为"绝对收益" |
| R-20 | 完整性 | §3.3 时序图把 `build_news_pack` / `build_quant_pack` 画成 evidence 阶段内的步骤。实际它们由 `depth_runtime` 侧在 evidence 之前构建完成，evidence 阶段只拿到 `snapshot`。时序图与实际调用层级不符，会误导实施顺序 | E-20 | §3.3 重画为"接线层（已发生） → evidence 阶段（新增步骤）"两段 |

#### P2（建议，记录不阻断）

| 编号 | Concern | 依据 | 处理 |
|---|---|---|---|
| R-21 | `REPORT_MIN_REVIEWS=8` 与既有 `MIN_SUMMARY_ROWS=4`、`CALIB_MIN_ORIGINS=12` 三个门槛口径不一，读者会困惑"到底几个样本才算数" | E-13 / E-2 | 保持 8 但加一句"与 `MIN_SUMMARY_ROWS` 的分工"；不强行统一 |
| R-22 | AC-D-7 只覆盖"网格 < 5 组"，未覆盖 `sensitivity()` 返回 `{"skipped": True}` 的常态（超预算即 skipped） | E-16 | §8.2 由 AC-D-19 补 |
| R-23 | §8.2 的验收只覆盖后端字段，未覆盖"导出/前端"两侧联合表现 | E-8 | 由 AC-D-17/AC-D-18 补 |
| R-24 | 新块文案会原样透传 `reason`（可能含 provider 名、异常文本），未经 `news/sanitize.clean_text` 一类截断与清洗 | E-9 | §6.1 加"`reason` 必须过 sanitize 且 ≤ 120 字" |

### 三、评审方法说明

- **只读代码，不跑测试**：本轮约束是"只改 `spec.md`"，因此所有依据均来自源码阅读与一次只读的 `schema_budget.measure()` 调用，未修改、未提交任何源码。
- **凡实测推翻 v1 前提的，一律改正文而非只写批注**：R-2（G-4 前提）、R-3（归档窗口）、R-4（Brier 无数据）、R-5（样本截断）、R-6（PBO 无序列）、R-7（coverage 过滤）、R-10（预算松紧）都属于"v1 的事实陈述错误"，只在评审记录里标注会让下一个节点照着错的做，所以正文同步改写。
- **保留 v1 的正确的部分**："不伪造数字，只标注不可得"这条原则、独立降级、零新增章节 —— 三项均被实测证实有价值，v2 原样保留并强化。

## 0. 本文档与上一轮的分工

上一轮（`research-report-institutional-grade`）解决的是**结构问题**：把研报从「几段话」变成 12 章的机构级信息架构，并补齐了资讯、基本面、资金面、宏观四个数据域，以及量化可信度的七个模块。

本轮解决的是**深度问题**：结构齐了，但每一章「说得不够透、不够准、不敢被检验」。用户原话是三个缺口——缺新闻分析与对应分析、缺技术指标与策略回测、缺综合分析与细致预测——外加「让研报更专业」。

因此本轮**不新增章节、不新增块类型**，只在既有 12 章内部把每一章的分析密度、可验证性与自洽性做上去。本轮的全部新增表达力都通过**复用既有块类型的新 `kind` 值**获得。

> **★评审修正 R-10（约束理由重写）**：v1 把这条约束的必要性挂在「字节预算已经紧到会重演上一轮 D-1」上。实测不成立：`schema_budget.measure("api/app/agent/schemas/report_doc.schema.json")` 结果为 `bytes=18162 / depth=11 / nodes=789`，上限 `DEFAULT_MAX_PROMPT_BYTES = 32_768`，**余量 14_606 B（44%）**。结论（零新增块类）**保留**，但真实理由换成下面三条可核对的成本，而不是一个被实测否定的假前提——用假前提支撑架构决策，下一个节点会照着假前提做取舍：
>
> 1. **前端成本**：每新增一个块类，`web/components/report/ReportRenderer.tsx` 的分派、`web/lib/types.ts`（已 2487 行）的镜像、以及导出侧都要各加一条分支；而本轮要新增的六种可视化全部可以映射到既有的 `chart` / `table` / `metrics` / `callout` 四种载体。
> 2. **导出成本**：`exporter.py` 对图表 kind 是显式 `if/elif` 分派，未知 kind 会落到「cannot draw in pure Python」的降级分支（见 R-11）。新增**块类**要在导出侧补一整套渲染；新增**kind 值**只需在既有的 `line/bar/area` 分支上多认一个名字。
> 3. **接地成本**：`numeric_claims.grounding_report()` 会把未登记的派生数字判成「编造」（R-9/E-9）。块类越多，需要登记进 `derived_values()` 目录的数字路径越多。
>
> 字节预算仍然是**验收项**（AC-D-1），只是它已不是瓶颈；真正的瓶颈是上面三条。

---

## 1. 概述（Overview）

当前的研报已经能在 `depth_level=2` 下产出 12 章齐全的结构化文档（`aragon.research.report/v1`，块类型见 `api/app/schemas/report.py`：`ParagraphBlock` / `HeadingBlock` / `BulletsBlock` / `CalloutBlock` / `MetricsBlock` / `TableBlock` / `ChartBlock` / `QuoteBlock` / `TimelineBlock` / `ComparablesBlock` / `ScenarioBlock` / `DividerBlock` / `MatrixBlock` / `ExecSummaryBlock`，共 14 个判别联合成员；章节顺序由 `FULL_SECTION_ORDER_V2` 固化：thesis → macro → news → fundamentals → peers → technicals → valuation → flows → outlook → risks → catalysts → disclosure）。问题不在于「有没有这一章」，而在于「这一章经不经得起追问」。举例：读者看完 `outlook` 章的三情景概率后，无法回答「你这套概率历史上准不准」；看完 `technicals` 章的回测净值曲线后，无法回答「这是不是参数搜索挑出来的幸存者」；看完 `news` 章的影响路径后，无法回答「这条路径是模板套出来的，还是这只股票历史上真这么反应过」。

这正是本轮要补的三件事，各自对应一个可判定的失败模式。第一，**资讯分析目前是模板化推理**：`news/impact.py` 通过 `load_impact_lexicon()` 载入 `impact_lexicon.json`，用 `_render_template()` 把 `ImpactPath` 的槽位渲染成句子，并用 `assert_lexicon_covers_classifier()` 保证词表覆盖 `classify.py` 的事件 id。这套机制保证了「每条资讯都有影响路径，且数字经过 `_finite()` 接地」，但保证不了「路径是这只股票的经验事实」——`quant/event_study.py` 虽然存在，却没有与 `news` 的 `event_key` 全量对接，读者看到的是「降息 → 利好成长股」这类普适逻辑，而非「本股在近 5 次同类事件中 T+5 平均超额 +3.2%、胜率 4/5」。

第二，**回测可信度停在「有指标」而非「经检验」**。`quant/` 下 `walkforward` / `sensitivity` / `benchmark` / `drawdown` / `perf_stats` / `strategies` 齐备，`backtest_report.py` 也能出资金曲线。但这套组合缺三个机构评审必问项：多重检验校正下的**有效 Sharpe**（试了 N 组参数后，最好的那组有多少是噪声）、**过拟合概率 PBO**（样本内最优在样本外掉队的概率）、以及**成本弹性**（`costs.py` 有成本模型，但报告里没有「手续费翻倍后策略是否还成立」的表格）。缺了这三项，回测数字在专业读者眼里是不可信的。

第三，**预测只有点估计与区间，没有校准闭环**。`quant/forecast.py` 用 GARCH 状态 + 蒙特卡洛出扇形（`fit_state` / `simulate` / `_fan_facts`），`quant/horizon.py` 做时间分层，`quant/scenarios.py` 做三情景，`quant/ledger.py` 用 `freeze_rows` 冻结预测、`review_prior` 事后复盘、`scenario_hit_rates` 给命中率。链条是通的，但终点只到「命中率」——命中率不是校准。一个每期都喊「80% 概率上涨」的模型，牛市里命中率可以有 80%，却毫无信息量。缺的是 Brier 分数、可靠性曲线、以及 50/80/95 三层区间的覆盖率分层检验。`forecast.py::calibrate` 目前只通过 `_origin_hits()` 返回 `tuple[bool, bool]` 做单一 80% 区间的覆盖判定，粒度不足以支撑「细致可信的预测」这一目标。

此外还有一类用户没提、但专业读者一定会问的问题：**这份研报自己跟自己对得上吗**。`report_evidence/exec_summary.py` 写的结论、`outlook_blocks.py` 写的方向、`professional.py::scenario_summary_text` 写的概率、`_verdict_line()` 写的裁决，是四条独立生成的文本流水线。它们之间没有任何自动一致性校验，出现「执行摘要说『偏多』而三情景里下跌概率 0.62」这种自相矛盾，今天不会被任何门禁拦住。

本轮的目标因此可以概括为：**让研报的每一个分析结论，都带一个可复算的可信度标签，并且全文互不矛盾。**

---

## 2. 本轮要解决的具体缺口（含实测依据）

下表每一行都是本轮探查时在代码里确认过的，不是推测。

| 编号 | 缺口 | 实测依据 | 严重度 |
|---|---|---|---|
| G-1 | 估值章长期无相对估值分位 | `snapshot.py::_derive_valuation()` 中 `pe` 在所有分支下**恒为 `None`**（`if latest and ...: pe = None`，注释自述「Not a true PE」），导致紧随其后的 `if pe is not None and len(closes) > 30:` 分支**不可达**，`percentile` 永远为 `None`。**★评审补充（R-1）**：下游 `quant/fusion.py::valuation_dim()` 同样要求 `peTtm` 非空，于是估值这一维（权重 0.15）**从未参与过融合评分** —— 只修 `snapshot.py` 不动消费者，等于修了一半 | P0 |
| G-2 | 资讯影响路径非个体化 | `news/impact.py` 全流程为 `ImpactPath` → `_render_template` → `_summarise`，`event_key` 只用于选模板；`event_study.py` 未在 `impact` 侧被按 `event_key` 批量调用。**★评审补充（R-3）**：`news/archive.py` 的 `LOOKBACK_DAYS = 7`、`market_extra` 的 `event_study` TTL 也是 7 天 —— 「从归档里检索历史同类事件」这个数据源本身**只存活 7 天**，撑不起 5 个同类样本 | P0 |
| G-3 | 概率无校准指标 | `quant/ledger.py` 仅暴露 `summarize` / `scenario_hit_rates`，全仓 `grep -riE "brier\|reliab"` 在 `api/app` 下无命中。**★评审补充（R-4/R-5）**：复盘行里**没有任何预测概率**（只有分位数与 `bucket`），且 `review_prior()` 末尾 `reviewed[:MAX_REVIEW_ROWS]` 把样本硬截断到 **10 条** —— 多分类 Brier 当前无数据可算，ECE 在 n≤10 时是噪声 | P0 |
| G-4 | 区间覆盖率检验只有单层 | **★评审更正（R-2，v1 表述失实）**：`forecast.py::_origin_hits()` 返回 `tuple[bool, bool]`，两层分别是 `inside80` 与 `inside50`；`CALIB_LEVELS = (80, 50)`，`calibrate()` **已经**同时产出 `cover80` 与 `cover50`。真正缺的只有 **95% 一层**，以及方向命中率与幅度误差。v1 说「只汇总 80% 一层」不准确，据此新写一个全量重算的 `forecast_eval` 会引入第二套 RNG 路径 | P1 |
| G-5 | 回测缺过拟合诊断 | `quant/` 目录下无 `robustness` / `deflated` / `pbo` 相关模块；`walkforward` 与 `sensitivity` 各自独立，未交叉。**★评审补充（R-6）**：`sensitivity._metric()` 用完即弃 `run.returns`，只留下折算后的 `sharpe` —— 想算 PBO **手上没有收益序列** | P0 |
| G-6 | 成本敏感性未进报告 | `costs.py` 存在成本模型（frozen dataclass，可直接构造缩放后的新实例），但 `report_evidence/` 下无任何成本弹性块生成 | P1 |
| G-7 | 无跨章自洽审计 | `exec_summary.py` / `outlook_blocks.py` / `professional.py::scenario_summary_text` / `_verdict_line` 四条文本线互不校验 | P0 |
| G-8 | 无复现清单 | 报告不含数据快照标识 / 参数集，`forecast.make_seed()` 的种子只存在进程内。**★评审更正（R-17）**：种子是 `(symbol, last_date, version, paths, salt)` 的确定性函数，**无需写进报告**即可复算，只要记录输入 | P1 |

G-1 值得单独说明：它不是「功能没做」，而是「代码写了但永远走不到」。这类死分支比缺失更危险，因为它会让读者以为系统做过估值分位判断。本轮必须先修正它的语义，再决定是补数据还是显式标注不可得。

---

## 3. 技术设计（Technical design）

### 3.1 数据流分层（★ 为本轮新增）

```
market_data provider 链
        │
        ▼
snapshot.py  ──────────────────────────────── 事实底座（唯一真源，不改语义）
        │
        ├─► news/  pack ──► classify ──► grading ──► impact（模板路径）
        │                                              │
        │                                    ★ impact_history.py
        │                                    （按 event_key 接 event_study）
        │                                              │
        ├─► quant/  series ─► technical ─► strategies ─► backtest
        │                                              │
        │                                     ★ robustness.py
        │                                     ★ cost_elasticity.py
        │                                              │
        ├─► quant/  forecast ─► scenarios ─► horizon ─► ledger
        │                                              │
        │                                     ★ calibration.py
        │                                     ★ forecast_eval.py
        │                                              │
        ▼                                              ▼
   report_evidence/  assemble_evidence
        │
        ├─► professional.py  assemble_professional（既有）
        ├─► ★ consistency.py   跨章自洽审计
        ├─► ★ evidence_strength.py  结论可信度分级
        └─► ★ manifest.py      复现清单
        │
        ▼
   report_validator.py  ──►  document（aragon.research.report/v1）
```

### 3.2 关键代码路径（按真实符号名）

1. `api/app/services/report_evidence/stage.py::run_evidence_stage()` 是唯一装配入口，本轮所有新模块都在此之后、`assemble_professional()` 之前或之内被调用。

   > **★评审补充 R-18（数据入口约定，必须遵守）**：`_assemble()` 的三个入口只有 `doc` / `snapshot` / `repairs`，**没有 `session`**；`quant/ledger.py` 的模块 docstring 也明确写着「纯函数：上期 ledger 由接线层从 `reports.quality_json` 读出后传入（本包不碰 DB）」。因此：
   >
   > - 本轮所有 ★ 新模块**一律只读 `snapshot`**，签名里不出现 `Session`、不 import `db.session`、不发网络请求。
   > - 校准所需的**复盘序列**（`ledger.review`）由接线层（`depth_runtime` / `report_service` 一侧）预先放进 `snapshot["quant"]["ledger"]`，evidence 阶段只做纯计算。
   > - 这条不是风格洁癖：在 evidence 阶段开 DB 会让「组装降级」变成「整份报告等 IO」，也会破坏上一轮刚建立的「组装阶段零 IO」分层。
2. `professional.py::assemble_professional()` 已经是「把量化产物安装进 12 章」的既有枢纽，通过 `_install_professional_sections()` 与 `_prepend_exec_summary()` 改写 `doc["sections"]`。本轮新增的块沿用同一安装模式，**不新开第二个安装器**。
3. `professional.py::coverage_payload()` 产出 `professionalCoverage`（含 `score` 与 `missing`）。

   > **★评审修正 R-7（不要往 `missing` 里塞模块名）**：实测 `missing = sorted(set(outcome.missing) & set(DEPTH_SECTION_IDS_V2))` —— 它是「章节 id 集合的交集」，任何模块名都会被**静默过滤**，于是 AC-D-12 要求的「`coverage.missing` 记一条」永远不可能成立。v2 改为**并列新增一个字段**，不动 `missing` 的既有语义：
   >
   > ```python
   > {
   >   "sectionsExpected": ..., "sectionsPresent": ...,
   >   "missing": [...],            # 保持原样：只放章节 id
   >   "blocksExpected": ..., "blocksPresent": ..., "score": ...,
   >   "modulesExpected": 6,        # ★新增：本轮 6 个增强模块
   >   "modulesAvailable": int,     # ★新增：实际产出可用数据的模块数
   >   "modulesMissing": [          # ★新增：模块名 + reason，前端原样展示
   >       {"module": "calibration", "reason": "样本不足（n=3 < 8）"},
   >   ],
   > }
   > ```
   >
   > 前端新增字段全部可选（`?`），旧报告没有它们时不渲染，不需要数据迁移。
4. `report_validator.py` 增加三类**软失败**校验（自洽、校准、复现），失败时降级为 `callout` 而非整份失败——这一点直接继承上一轮 D-23 的教训（「硬性块不齐」被当作文档错误，把降级变成整份失败）。

   > **★评审修正 R-12（不要继续撑大 1258 行的文件）**：`report_validator.py` 实测 **1258 行**，早已越过 `CLAUDE.md` 的 800 行阈值；上一轮正是为此把证据装配整段抽成 `stage.py`（其 docstring 写着「该文件已超 800 行，本次净增行数 ≤ 0」）。v2 改为：新建 `report_evidence/soft_checks.py` 承载三类软校验，`report_validator.py` 只增加**一次**调用（净增 ≤ 5 行），与本轮「不加剧既有技术债」的原则一致。

### 3.3 时序（★ 为新增步骤）

> **★评审更正 R-20（v1 的时序图与实际调用层级不符）**：v1 把 `build_news_pack` / `build_quant_pack` 画成 evidence 阶段内的步骤。实际它们由接线层（`depth_runtime` / `report_service`）在 evidence **之前**就已构建完成，`snapshot` 进来时这些产物已经是静态字典；`stage.run_evidence_stage()` 拿不到、也不该再调它们。因此拆成两段：

**第 1 段 · 接线层（既有，本轮不改，只说明产物已就绪）**

```
snapshot 构建 → build_news_pack → build_quant_pack（series/technical/backtest/
forecast/scenarios/ledger）→ 汇成 snapshot 传入 evidence 阶段
```

**第 2 段 · evidence 阶段内（本轮新增步骤全部落在这里，纯函数、零 IO）**

```
1. assemble_market_signals（既有）
2. assemble_evidence（既有）
3. ★ build_impact_history(snapshot)          # G-2，读 snapshot 内已归档事件 + bars
4. ★ build_robustness(snapshot)              # G-5，读 sensitivity 网格 + 收益序列
5. ★ build_cost_elasticity(snapshot)         # G-6，构造缩放后的 CostModel 重跑
6. ★ build_calibration(snapshot)             # G-3 / G-4，读 snapshot["quant"]["ledger"]
7. assemble_professional（既有，扩展安装新块）
8. ★ audit_consistency(doc)                  # G-7
9. ★ grade_evidence_strength(doc, snapshot)  # 可信度分级
10. ★ build_manifest(snapshot)               # G-8
11. validate_doc（既有 + `soft_checks.py` 三类软失败）
```

每一步都必须**可单独失败而不阻断**：任一 ★ 模块抛异常或返回不可用，`coverage_payload().modulesMissing` 记一条（**不是** `missing`，见 R-7），该章的对应块降级为一条说明性 `CalloutBlock`，其余照常输出。这条规则是本轮的硬约束，写在 AC-D-12 里。

---

## 4. 缺口逐一设计

### 4.1 G-2：资讯影响路径个体化（`news/impact_history.py`）

**目标**：把「降息 → 利好成长股」升级为「本股在近 N 次同类事件中 T+1/T+5/T+20 的实际超额收益分布」。

> **★评审修正 R-3（数据来源必须换掉，否则功能上线即恒为「样本不足」）**
>
> v1 的做法是「在 `news/archive.py` 的既有归档中检索同 `event_key` 的历史事件」，要求凑够 `MIN_SAMPLES = 5`。实测这条路走不通：
>
> - `archive.py` 的 `LOOKBACK_DAYS = 7`，`_load_window()` 只读最近 7 天并每天一个新行；
> - `market_extra` 的 `event_study` 档 TTL 是 **7 天**，更早的行读回来就是 `None`；
> - 归档粒度是「每个标的一行、只回看 7 天」，`MAX_EVENTS = 600` 在时间维度上形同虚设。
>
> 结果：任意单一时点上，**同一 `event_key` 在 7 天内几乎不可能凑出 5 个样本**。按 v1 的实现，这个模块对绝大多数标的永远是「样本不足（N=0）」，等于花一整个模块的代价换来一块永远不出现的表格。
>
> **v2 改为「主路径自建 + 归档增量补强」：**
>
> 1. **主路径（可立即落地）**：从 `snapshot` 已有的日线序列出发，用 `news/classify.py::classify_event()` 对历史资讯标题做批量分类（或直接使用归档里已带上 `eventKey` 的条目），得到 `[(event_key, date)]` 事件列表；再把这些事件喂给 `event_study.run_event_study()`。样本量随「历史资讯可回看长度」增长，而不是随 7 天窗口。
> 2. **归档补强（增量）**：`archive.py` 的归档条目仍参与合并，但只作为**新增样本**，不作为唯一来源。
> 3. **门槛不变**：`MIN_SAMPLES = 5` 依旧，达不到就不给数字。
>
> **★评审修正 R-19（「超额」二字必须有基准）**：`run_event_study(bars, events, *, horizons, est_window, min_n, market_bars=None, layer="L2")` —— `market_bars` 是**去均值基准**，默认 `None` 时算出来的是**绝对收益**，不是超额收益。因此：
>
> - 必须显式传入 `market_bars`（指数或同业篮子，`snapshot` 里已有 `peers` 与指数序列可用）；
> - **取不到基准时，文案必须降级为「绝对收益」，不允许沿用「超额」二字**。这是本轮「不伪造」原则在措辞层面的延伸：数字没错，但标签错了同样误导。

**做法**：新增 `build_impact_history(snapshot: Mapping[str, Any], *, event_study_fn=None) -> dict[str, Any]`。输出按 `event_key` 聚合：

```python
{
  "by_event": {
     "<event_key>": {
        "samples": int,            # 历史样本数
        "windows": {"t1": {...}, "t5": {...}, "t20": {...}},
        "hit_rate": float | None,  # 同向概率
        "median_abnormal": float | None,
        "insufficient": bool,      # samples < MIN_SAMPLES 时为 True
     }
  },
  "min_samples": int,
  "coverage": {"matched": int, "total": int},
}
```

**关键约束**：`MIN_SAMPLES = 5`。样本不足时**不产出数字**，只产出「样本不足（N=X）」的定性说明。这是本轮反复出现的同一原则：宁可标注不可得，也不合成一个看起来专业的数字。`impact_history` 必须复用 `news/impact.py::_finite()` 的接地习惯，所有进入文本的数字都经过有限性校验。

### 4.2 G-5：回测过拟合诊断（`quant/robustness.py`）

**目标**：回答「这个 Sharpe 有多少是试出来的」。

**三个输出**：

1. **有效 Sharpe（Deflated Sharpe Ratio）**。输入 `walkforward` 的样本外收益序列与 `sensitivity` 的试参次数 `N`，用多重检验校正把观测 Sharpe 折算为「在 N 次独立尝试下的期望最大值」之上的置信度。`N` 必须来自 `sensitivity` 的**实际网格规模**，不允许硬编码。
2. **PBO（Probability of Backtest Overfitting）**。用组合对称交叉验证（CSCV）：把样本切成 S 块，枚举训练/测试组合，统计「训练集最优在测试集中位数以下」的频率。
3. **参数稳定性图**。`sensitivity` 已有网格结果，把它投影成「参数 → 绩效」的热力矩阵，复用既有 `MatrixBlock`。

**失败降级**：`samples` 或网格规模不足时（例如策略只跑过 1 组参数），返回 `{"available": False, "reason": "..."}`，前端显示「未做多重检验（试参组数不足）」。**不伪造 PBO。**

> **★评审修正 R-6（PBO 需要收益序列，而 v1 的输入拿不到）**
>
> CSCV 的本质是「跨参数组的收益路径两两比较」，它必须有**每个参数组的逐期收益序列**。实测 `sensitivity.py::_metric()` 只把 `run.returns` 折算成一个 `sharpe` 数字就丢弃，`sensitivity()` 返回的 `cells` 是 `[[float]]` —— 按 v1 声明的输入（`backtest, strategies`）**算不出 PBO**。三条可选路径，v2 指定第 2 条为主：
>
> 1. 给 `sensitivity()` 加 `return_series=True`，把每个格子的 `run.returns` 一起返回。最省算力，但会让 `sensitivity()` 的载荷从「25 个浮点」涨到「25 条千级长度序列」，内存与 JSON 传输都不划算。
> 2. **【选定】在 `robustness.py` 内部限量重跑**：沿用 `sensitivity` 已经验证过的网格定义（`rows × cols`，每维 ≤ `DIM_LIMIT = 5`），用 `run_backtest` 重跑并保留 `returns`。**上限 25 次回测**，与 `DEFAULT_MAX_RUNS = 25` 一致，不越权改变既有预算语义。
> 3. 不做 PBO，只报 DSR + 参数稳定性矩阵。
>
> **预算约束（v1 缺失）**：既有 `report_pro_backtest_budget_sec = 45`（总秒数），而 `sensitivity` 本身已可能吃满 25 次回测。因此 `build_robustness()` 必须在**剩余预算**内工作：
>
> - 先读该标的已完成的回测次数；若 `sensitivity` 已是 `skipped` 或剩余预算 < 预估的 25 次回测耗时，则直接返回 `available=False, reason="回测预算不足（剩余 Xs）"`；
> - 不做「为了算 PBO 而挤掉主回测」的取舍 —— 报告的主线永远是策略本身的绩效，诊断是附加项。
>
> **★评审补充 R-22（`skipped` 形态不是 `available` 形态）**：`sensitivity()` 超预算或维度越界时返回的是 `{"skipped": True, "reason": ...}`，**没有** `available` 键。`robustness` 读它时必须同时处理三种输入形态 —— `skipped=True` / `available=True` / 键缺失 —— 否则 `KeyError` 会让整个证据阶段降级。三种形态都必须落到 `available=False + reason`，且 `reason` 要保留原始文案。

### 4.3 G-6：成本弹性（`quant/cost_elasticity.py`）

**做法**：以 `costs.py` 现有成本模型为基准，按 `[0.5x, 1x, 2x, 3x]` 四档缩放，各跑一次同一策略，输出「手续费/滑点倍数 → 年化收益 / Sharpe / 最大回撤」表。用既有 `TableBlock` 承载。这一项成本最低、说服力最高——它把「策略能不能实盘」变成一张任何人都能读的表。

**实现要点（实测依据 E-19）**：`CostModel` 是 `frozen=True, slots=True` 的 dataclass，字段为 `commission_bp / stamp_buy_bp / stamp_sell_bp / slippage_bp`。缩放只需构造新实例（`dataclasses.replace` 或直接重建），**不必改回测内核**：

```python
scaled = CostModel(
    market=base.market,
    commission_bp=base.commission_bp * k,
    stamp_buy_bp=base.stamp_buy_bp * k,
    stamp_sell_bp=base.stamp_sell_bp * k,
    slippage_bp=base.slippage_bp * k,
)
```

> **★评审补充 R-16（四档网格判定不了盈亏平衡点）**
>
> AC-D-13 要求「标出盈亏平衡成本倍数」，但四档 `[0.5, 1, 2, 3]` 只能给出**区间**：若策略在 `1x` 为正、`2x` 为负，盈亏平衡点落在 `(1, 2)` 之间，四点网格无法定位到具体倍数，只能写「介于 1x 与 2x」。这等于把一个可量化的结论降级成模糊描述。
>
> v2 补一条**低成本收敛**：先跑四档定位符号变化所在的区间，**再在区间内二分 2~3 次**（每次一次回测，总计 ≤ 3 次额外回测），收敛到 ±0.05x。总计 ≤ 7 次回测，可控且能给出「盈亏平衡成本倍数 ≈ 1.35x」这种可读结论。
>
> 三种边界情形必须显式处理，不能静默：
>
> | 情形 | 输出 |
> |---|---|
> | `3x` 仍为正 | 「在 3x 成本下策略仍成立，盈亏平衡点 > 3x（未继续上探）」 |
> | `0.5x` 已为负 | 「即使成本减半策略也不成立，问题不在成本」 |
> | 指标非单调（正负来回跳） | 「成本弹性非单调，不给盈亏平衡点」，并附四档原值 |
>
> 第三种是真实存在的（成本上升会改变换手路径），若强行二分会给出一个**假的**平衡点 —— 违反「不伪造」原则。

### 4.4 G-3 / G-4：预测校准（`quant/calibration.py`、`quant/forecast_eval.py`）

> **★评审修正 R-2（G-4 的前提失实，方案会自我打脸）**
>
> v1 称 `forecast.py::calibrate()` 「目前只判 80% 一层」。实测不是：`_origin_hits()` 返回 `tuple[bool, bool]`，两个元素是 `inside80 = P10..P90` 与 `inside50 = P25..P75`；`CALIB_LEVELS = (80, 50)`，`calibrate()` 已经同时产出 `cover80` 与 `cover50`。**真正缺的只有 95% 一层。**
>
> 这个误判的后果不是"表述不准"，而是**方案设计错误**：v1 因此要求新写 `forecast_eval.py::evaluate_intervals(closes, origins, levels=(0.5,0.8,0.95))` 从零重算三层。这会引入**第二条 RNG 调用路径** —— 而 v1 自己在 §10 立的红线是「禁止第二套 RNG」。同一个文档里，一边禁止第二套随机路径，一边设计一个必然产生第二套随机路径的模块。
>
> **v2 改为最小扩展**：`_origin_hits()` 增加第三个返回值 `inside95`（`P2.5..P97.5`），`CALIB_LEVELS` 改为 `(95, 80, 50)`。三层的种子全部来自同一次 `make_seed(..., salt=str(origin))` 循环，**随机路径唯一**。改动量：一个函数的返回元组 + 一个常量 + `calibrate()` 里多两行汇总。
>
> `quant/forecast_eval.py` 因此**降级职责**：不再负责覆盖率（那是 `forecast.py` 的事），只做两件 `forecast.py` 不该做的事 —— 方向命中率与幅度误差（MAE / MAPE），因为这两项需要 `closes` 与预测中位数的对照，而 `calibrate()` 的定位是"区间覆盖自检"。

**校准（G-3）**。输入是 `ledger.py::review_prior()` 产出的复盘序列（既有），新增：

- `brier_score(pairs)`：三情景概率 vs 实际落点，多分类 Brier。
- `reliability_curve(pairs, bins)`：预测概率分箱 vs 实际频率，产出 `{bins: [{pred, actual, n}], ece: float}`。ECE（期望校准误差）作为单一标量。
- `log_loss(pairs)`。

> **★评审修正 R-4（多分类 Brier 当前无数据可算，必须先补数据面）**
>
> v1 要求「三情景概率 vs 实际落点」。实测 `ledger.py::_review_row()` 产出的字段是 `version / originDate / h / horizonDays / scenarioKey / label / p5 / p50 / p95 / actual / bucket / hit50 / hit90 / dueDate` —— **没有任何预测概率**；`freeze_rows()` 冻结的也只有 `q = {p5, p25, p50, p75, p95}`。没有 `prob` 就没有概率对，Brier 与 ECE 都无从谈起。v1 只在 §12 的 E-4 里把它列为"待核对"，正文却直接假定数据存在。
>
> **v2 拆成两个层级，按数据可得性分别交付：**
>
> | 层级 | 指标 | 数据现状 | 交付方式 |
> |---|---|---|---|
> | **L1（立即可做）** | 区间覆盖率校准（95/80/50 三层）、方向命中率、MAE/MAPE | 数据**已有**：`_review_row()` 的 `p5/p25/p50/p75/p95` + `actual` 足以判定每层是否命中 | 本期实现，**不依赖任何新增字段** |
> | **L2（前瞻）** | 多分类 Brier、log loss、概率可靠性曲线 | 需要**预测概率**；`freeze_rows()` 当前不冻结 `prob` | 本期**先补冻结**：在 `freeze_rows()` 的行内追加 `"prob": round(row["prob"], 4)`（列内 JSON 子键，无 DDL 变更）。**但对已有的老报告（行内无 `prob`）必须返回 `available=False, reason="历史台账未记录预测概率（本期起开始记录）"`，绝不用分位数反推一个假概率** |
>
> 用分位数反推概率是这里最容易犯的错：从 P25/P75 能反推"落在区间内的概率是 50%"，但那正是**预测器自己声明的名义概率**，用它去算 Brier 等于拿答案验证答案，Brier 会恒等于理论值 —— 一个永远完美的指标。这条必须写死禁止。

**区间分层（G-4）**。`forecast.py::calibrate()` 扩展为三层（见上方 R-2）。`quant/forecast_eval.py` 只负责：方向命中率（预测中位数方向 vs 实际方向）与幅度误差（MAE / MAPE）。它复用 `forecast.py` 已算好的分位数，**不产生新的随机路径**。

**样本门槛（R-5 修正）**：`MIN_REVIEWS = 8`。低于此数一律输出「样本不足，暂不给出校准结论」。但 v1 遗漏了一个致命前提：

> **★评审修正 R-5（`MIN_REVIEWS = 8` 与 10 条硬截断正面冲突）**
>
> `ledger.py` 里 `MAX_REVIEW_ROWS = 10`，`review_prior()` 的最后一行是 `return reviewed[:MAX_REVIEW_ROWS]` —— **复盘样本在生产路径上永远不超过 10 条**（且这 10 条是「按到期日倒序」的前 10 条，不是按需筛选）。
>
> 于是 v1 的 `MIN_REVIEWS = 8` 几乎等于可用上限，而 `reliability_curve(pairs, bins=5)` 在 n≤10 时每箱平均 **2 个样本**。这不叫校准曲线，这叫噪声曲线 —— 画出来比不画更误导专业读者。
>
> **v2 必须同时做三件事，缺一条这个功能就是假交付：**
>
> 1. **解除截断（仅限校准用途）**：`review_prior()` 增加 `limit` 参数，校准侧传 `limit=None` 取全量；`summarize()` / `scenario_hit_rates()` 维持既有的 10 条上限不变 —— 它们服务于"给读者看最近几条"，语义不同。
> 2. **分箱数随样本自适应**：`bins = min(5, max(2, len(pairs) // 20))`。n=8~39 时 2 箱，n≥100 才 5 箱。**箱数少但每箱有样本，远胜箱数多但每箱 2 个样本。**
> 3. **样本门槛按指标分别设**：覆盖率（每层一个布尔值，样本效率高）可用 `MIN_REVIEWS = 8`；ECE / Brier（需要分箱）提高到 `MIN_REVIEWS_CALIBRATED = 30`。两个门槛并列写出，并在前端标注「距下一档还差 N 个样本」。
>
> 这条修正直接决定 AC-D-5 / AC-D-6 的意义：**v1 的这两条 AC 用合成数据必然通过，却完全掩盖了生产路径永远出不了有意义的 ECE。** v2 为此新增 AC-D-20（见 §8.2），要求用「n=40 的合成序列走完整 `review_prior → calibration` 链路」验证，而不是直接喂 `pairs` 给 `brier_score`。
>
> 顺带说明：门槛会直接导致新部署实例在头几周看不到校准曲线。这是**正确行为**，不是缺陷 —— 但要靠文案讲清楚（见 §9 的第 2 条「不可得态优先设计」）。

### 4.5 G-7：跨章自洽审计（`report_evidence/consistency.py`）

**目标**：让研报自己跟自己对得上。

`audit_consistency(doc) -> list[Finding]`，抽取四条独立文本线的方向性主张并比对：

| 抽取源 | 抽取物 | 符号 |
|---|---|---|
| 执行摘要 | 方向词（偏多/中性/偏空）与目标价 | `exec_summary.py` 块内 |
| 三情景 | 上涨/震荡/下跌概率 | `scenarios.py` 产物 |
| 展望 | 主方向与置信度 | `outlook_blocks.py` |
| 裁决行 | 一句话结论 | `professional.py::_verdict_line()` |

**判定规则**（阈值全部显式、可调）：

> **★评审修正 R-15（`prob_down` 不存在，规则无法实现）**：实测 `scenarios.py` 的情景行只有 `prob` 一个概率字段，按 `bear` / `base` / `bull` 各一行；顶层有 `weightedReturn` / `weightedTarget`，**不存在 `prob_down`**。v1 直接把 `prob_down` 写进判定规则，实施者会造一个假字段或猜错语义。v2 用真实存在的字段重写：

| 编号 | 判定（可实现的版本） | 严重度 |
|---|---|---|
| C-1 | 执行摘要方向为「偏多」，而 `scenarios.bear.prob >= 0.5` → `EXEC_VS_SCENARIO` | P0 |
| C-2 | 执行摘要给出的目标价落在 `scenarios.base.target` 与 `scenarios.bull.target` 构成的区间**之外** → `TARGET_OUT_OF_RANGE` | P0 |
| C-3 | 裁决行方向与 `scenarios.weightedReturn` 符号相反（且 \|weightedReturn\| > 1% 以免噪声） → `VERDICT_VS_SCENARIO` | P0 |
| C-4 | 展望置信度标为「高」，而校准 ECE > 0.10 或覆盖率偏离名义值 > 15pp → `CONFIDENCE_VS_CALIBRATION` | P1 |
| C-5 | `scenarios` 的 `prob` 之和偏离 1.0 超过 0.02，或任一 `prob` 落在 `[0,1]` 之外 → `SCENARIO_PROB_INVALID` | P0 |
| C-6 | 执行摘要方向与 `fusion` 的 `lean`（`LEAN_THRESHOLD = 0.6`）符号相反 → `EXEC_VS_FUSION` | P1 |

- 校准不可得（`available=False`）时 **C-4 跳过，不判为"通过"**：无数据不是合格，要单独记一条 `info`「置信度未与校准对照（校准数据不可得）」。

产出块：`CalloutBlock(severity="warn")`，只在**存在**矛盾时出现；无矛盾时产出一条「已通过 N 项一致性检查」的 `info` 级 callout。后者是刻意的：让读者看得见系统**确实检查过**，而不只是没报错。

> **★评审补充 R-24（一致的边界情形）**：抽取方向词时**不要用正则硬匹配自然语言**。执行摘要与裁决行的文本由 `exec_summary.py::build_exec_summary()` 与 `professional.py::_verdict_line()` 生成 —— 这两个函数可以直接**返回结构化的方向枚举**（`"bullish" / "neutral" / "bearish"`），由 `consistency.py` 消费，避免"文本里出现'不偏多'却被判成偏多"这类否定失配。文本只用于展示，判定一律走枚举。若抽取失败（枚举缺失），降级为 `info` 级「一致性检查未执行」，**不判通过**。

### 4.6 结论可信度分级（`report_evidence/evidence_strength.py`）

每条量化结论标注 `strength ∈ {strong, moderate, weak, anecdotal}`，依据三要素：样本量、跨源一致性（是否有第二个独立数据域支持）、以及历史校准表现。产出为既有 `MetricsBlock` 的一组指标 + 一个 `CalloutBlock`。前端用统一的强度色阶渲染（见 §9.1）。

> **★评审补充 R-25（分级规则必须可复算，否则又变成一个拍脑袋的标签）**：v1 只说"依据三要素"，没给判定方式，实施者会写出一套无法被测试的启发式。v2 给出可判定的打分规则：
>
> | 要素 | 取值 | 计分 |
> |---|---|---|
> | 样本量 | 事件样本 / 复盘样本是否达门槛 | 达标 +1，未达标 0 |
> | 跨源一致性 | 是否有第二个数据域同向支持（如技术面与基本面同向） | 同向 +1，反向 −1，无第二源 0 |
> | 历史校准 | 该结论所在域的覆盖率是否接近名义值（±10pp 内） | 通过 +1，偏离 −1，不可得 0 |
>
> `score = sum(parts)`；任一样本量未达标时 `score = min(sum(parts), 1)`（最高封顶 `moderate`，
> 避免零样本靠跨源一致性与校准拿到 strong）。
> `score >= 2 → strong`；`1 → moderate`；`0 → weak`；`<= -1 → anecdotal`。
> 样本门槛取配置真值：`eventStudy.minN` / `calibration.minSamples` 缺位或 ≤ 0 时回退
> `report_pro_event_study_min_n`（默认 5）与 `report_min_reviews`（默认 8），不出现 `n=0 < 0`。
>
> **`anecdotal` 的语义是"样本不足，仅供参考"，因此它必须附带具体缺口**（例如「事件样本 n=2 < 5」），不能只是一个灰标签。这一点与 §9 第 2 条「不可得态优先设计」同源。

### 4.7 G-8：复现清单（`report_evidence/manifest.py`）

产出 `TableBlock`：数据快照的 `asOf`、来源 provider 名、`depth_level`、参数字典（`report_*` 实际生效值）、`n_paths`、`make_seed` 的**输入四元组** `(symbol, last_date, version, paths)`、生成耗时。

> **★评审修正 R-17（种子不必写进报告）**
>
> v1 说「`seed`（来自 `forecast.make_seed()`，需把种子写入报告）」。实测 `make_seed(symbol, last_date, version, paths, salt="")` 是**这五个输入的确定性函数** —— 记录输入即可完整复算，把 `int` 写进报告是冗余的，而且会给「零新增字段」的约束多开一个口子。
>
> v2 改为：清单里记录 **`make_seed` 的输入**（`symbol` / `last_date` / `version` / `paths`，以及校准侧的 `salt` 规则「按 origin 序号」），任何人拿这五项重算即得同一 seed，进而复算同一份量化块。**不新增任何文档字段**。
>
> 同时明确「可复现」的边界，避免 AC 过度承诺：可复现的是**给定同一份 `snapshot` 的量化产物**，不是「重新抓一遍行情还能得到同样的数字」—— 后者由数据源决定，不在本系统控制内。这条边界必须写进 AC-D-10。

### 4.8 G-1：估值分位死分支修正

`snapshot.py::_derive_valuation()` 的 `pe` 恒为 `None`，导致 `percentile` 不可达。本轮**不伪造 PE**（原则不变），而是两步修正：

1. 把不可达分支改成显式早返回，去掉死代码，避免后续维护者误以为存在估值分位逻辑；
2. 改用**可知的相对位置**替代真 PE 分位：以「当前收盘价在近 3 年区间中的分位」+「营收/净利同比在历史期中的分位」两个真实可算的量，组成「相对位置」指标，并在文案中明确写「非 PE 分位，原因：自由数据源不提供股数与盈利的一致口径」。字段名用 `relative_position`，绝不叫 `pe_percentile`。

> **★评审修正 R-1（下游消费者不一起改，等于只修了一半）**
>
> `quant/fusion.py::valuation_dim()` 的实现是：
>
> ```python
> percentile, pe = _num(valuation.get("pePercentile3y")), _num(valuation.get("peTtm"))
> if percentile is None or pe is None or pe <= 0:
>     return _dim("valuation", None, "数据不足：无可用的估值分位")
> ```
>
> `peTtm` 恒 `None` → 这个维度**永远返回 `None`**，而它在 `WEIGHTS` 里占 **0.15**。也就是说：估值这一维从上线起就没有参与过融合评分，报告里的"证据融合"表一直缺这一行，读者看到的权重要么被重归一化而无人知晓，要么就是 15% 的权重凭空蒸发。
>
> **v2 要求三处一起改，缺任何一处都只是"看起来修好了"：**
>
> 1. `snapshot.py::_derive_valuation()`：删死分支，产出 `relative_position = {"pricePct3y": float|None, "growthPct": float|None, "note": "非PE分位…"}`；
> 2. `quant/fusion.py::valuation_dim()`：改为**优先用真 PE 分位，退而用 `relative_position`**——`peTtm` 可得时保持现有逻辑不变（未来接入付费数据源即自动生效）；不可得但有 `relative_position.pricePct3y` 时，用价格分位给出**弱化版**结论（文案必须写明「基于价格位置而非估值分位」，且该维度在融合表里标 `proxy` 标记，让读者知道它是代理量）；
> 3. `fusion.py` 的 `LEAN` 汇总处：若某维度为 `proxy`，其权重按比例分摊给其余维度，**而不是让 0.15 的权重静默消失**。
>
> 第 3 点是本轮最容易漏的：即使估值维度产出了数字，如果它是代理量却仍按 0.15 全额计权，融合分会过度依赖一个代理指标。代理量的正确处理是「参与但不主导」。

---

## 5. 文件 / 模块变更计划

### 5.1 新增（`api/app/services/`）

| 文件 | 意图 | 预估行数 |
|---|---|---|
| `news/impact_history.py` | 按 `event_key` 把历史同类事件响应接到资讯影响路径上（G-2，见 R-3 的来源修正） | ~180 |
| `quant/robustness.py` | 有效 Sharpe、PBO、参数稳定性矩阵（G-5，见 R-6 的序列来源） | ~260 |
| `quant/cost_elasticity.py` | 成本/滑点档位弹性的绩效表 + 二分收敛（G-6，见 R-16） | ~200 |
| `quant/calibration.py` | 区间覆盖率汇总、ECE、Brier、log loss（G-3，见 R-4 的 L1/L2 分层） | ~220 |
| `quant/forecast_eval.py` | 方向命中率 + MAE/MAPE（G-4，见 R-2：**不再负责覆盖率**） | ~120 |
| `report_evidence/consistency.py` | 六条判定式的跨章自洽审计（G-7，见 R-15） | ~240 |
| `report_evidence/evidence_strength.py` | 结论可信度分级（§4.6，见 R-25 的打分表） | ~150 |
| `report_evidence/manifest.py` | 复现清单块（G-8，见 R-17：记输入不记种子） | ~110 |
| **`report_evidence/soft_checks.py`** | **★新增（R-12）**：三类软失败校验（自洽/校准/复现），从 `report_validator.py`（1258 行）里剥离出来 | ~160 |

> 全部新增文件都必须 ≤ 800 行、单函数 ≤ 50 行、圈复杂度 ≤ 10（AC-D-16）。粗估合计 ~1640 行，**没有一个文件接近阈值**，这正是"拆模块而不是堆进 `report_validator.py`"的直接收益。

### 5.2 修改（`api/`）

| 文件 | 改动 |
|---|---|
| `services/snapshot.py` | `_derive_valuation()` 去死分支，新增 `relative_position`（G-1） |
| **`services/quant/fusion.py`** | **★评审新增（R-1）**：`valuation_dim()` 接受 `relative_position` 作为代理量并打 `proxy` 标记；`LEAN` 汇总时对 `proxy` 维度按比例降权。不改这一处，G-1 等于只修一半 |
| `services/quant/forecast.py` | **★评审新增（R-2/R-5）**：`_origin_hits()` 增加 `inside95`；`CALIB_LEVELS` → `(95, 80, 50)` |
| `services/quant/ledger.py` | **★评审新增（R-4/R-5）**：`freeze_rows()` 行内追加 `prob` 子键；`review_prior()` 增加 `limit` 参数（校准侧传 `None` 取全量）；`MAX_REVIEW_ROWS` 语义保持不动 |
| `services/report_evidence/stage.py` | 按 §3.3 第 2 段插入 6 个新步骤，每步独立 try/降级；**只读 `snapshot`，不接 `session`**（R-18） |
| `services/report_evidence/professional.py` | 新块统一经 `_install_professional_sections()` 安装；`coverage_payload()` **并列新增** `modulesExpected / modulesAvailable / modulesMissing`（R-7） |
| `services/report_evidence/news_blocks.py` | `build_news_section()` 增加「历史同类事件响应」表 |
| `services/report_evidence/technical_blocks.py` | 增加稳健性摘要、成本弹性表 |
| `services/report_evidence/outlook_blocks.py` | 增加校准曲线、分层覆盖率、路径树 |
| `services/report_evidence/quality.py` | `build_quant_quality()` 并入校准与稳健性两维 |
| `services/report_evidence/exec_summary.py` | **★评审新增（R-24）**：返回值同时给出结构化方向枚举，供 `consistency.py` 消费 |
| `services/report_evidence/common.py` | 复用既有 `CalloutBlock` 构造器；如需新增 `reason` 截断，加在此处而非各调用点 |
| `schemas/report.py` | **只改枚举，不加块类**：`ChartPayload.kind: ChartKind` 增加 `"calibration"` / `"reliability"` / `"elasticity"` / `"coverage"`。**注意不是 `ChartBlock.kind`** —— `ChartBlock.type` 恒为 `"chart"`，改错位置等于没改（R-14） |
| **`services/exporter.py`** | **★评审新增（R-11）**：为新 `ChartKind` 增加渲染分支（或显式归入 `line`/`bar` 的既有分支），否则 PDF/Markdown 导出会静默降级为「cannot draw in pure Python」，而现有测试不会报警 |
| `services/report_validator.py` | **净增 ≤ 5 行**：只加一次 `soft_checks.run_all()` 调用（R-12） |
| `services/numeric_claims.py` | **★评审新增（R-9）**：把 ECE / Brier / 覆盖率登记进 `derived_values()` 目录，否则这些百分数会被 `grounding_report()` 判成「编造」，直接拉低接地率 |
| `config.py` | 新增 5 个 `report_*` snake_case 字段（见 §6.2） |
| `agent/schema_budget.py` | 无需改代码；作为 AC-D-1 的度量工具被调用 |

### 5.3 新增 / 修改（`web/`）

| 文件 | 改动 |
|---|---|
| `components/report/blocks/CalibrationCurve.tsx` | 可靠性曲线（预测 vs 实际），含对角参考线与 ECE 标尺 |
| `components/report/blocks/CostElasticity.tsx` | 成本倍数 → 绩效表，含「盈亏平衡成本倍数」高亮行 |
| `components/report/blocks/RobustnessMeter.tsx` | 有效 Sharpe 与 PBO 的双读数卡 |
| `components/report/blocks/IntervalCoverage.tsx` | 50/80/95 三层的名义 vs 实际覆盖条形对比 |
| `components/report/blocks/ConsistencyPanel.tsx` | 一致性审计结果（通过/矛盾清单） |
| `components/report/blocks/StrengthMeter.tsx` | 结论可信度四级色阶（全站唯一实现） |
| `components/report/ReportRenderer.tsx` | 注册新 `kind` 的分派（**`chart` 块内按 `chart.kind` 二级分派**，不是新增块类型分支，R-14） |
| `lib/types.ts` | 镜像后端新字段（**后端先行**）；`professionalCoverage` 的 `modulesMissing?` 等新字段全部可选 |
| `lib/blocks.ts` | 块 id 镜像同步 |
| `lib/chartPalette.ts` | **不改**：新增配色一律复用既有色板（§9 第 5 条） |

> **★评审补充（R-11 的前端侧）**：六个渲染器都必须走**动态导入 / 既有 `<Suspense>` 路径**，不得进首屏 bundle。判据是 `web/scripts/check-bundle.mjs`（AC-D-15）。此外每个渲染器都要实现**空态**（`available=False`）：显示 `reason` 原文 + 门槛值，禁止空白、禁止 `--`、禁止 0 占位（AC-D-14）。

### 5.4 测试

| 文件 | 覆盖 |
|---|---|
| `api/tests/test_impact_history.py` | 样本不足时不产出数字（且文案无百分数）；样本充足时数值与 `event_study` 一致；**无基准时文案降级为「绝对收益」**（R-19） |
| `api/tests/test_robustness.py` | 已知答案的合成序列上 DSR/PBO 的数值正确性；网格不足时 `available=False`；**`sensitivity` 返回 `skipped` 时不抛 `KeyError`**（R-22） |
| `api/tests/test_calibration.py` | 完美校准的合成数据 → Brier≈0、ECE≈0；系统性高估 → ECE 单调上升；**n=8~29 时 ECE 必须先返回不可得**（`MIN_REVIEWS_CALIBRATED=30`，R-5） |
| `api/tests/test_forecast_eval.py` | 方向命中率与 MAE/MAPE 在合成路径上的收敛性（**不再测覆盖率**，覆盖率归 `forecast.py`，R-2） |
| `api/tests/test_forecast_calibrate_levels.py` | **★新增（R-2）**：`_origin_hits()` 返回三元组；`CALIB_LEVELS == (95, 80, 50)`；三层的 seed 来自同一次 `make_seed` 循环 |
| `api/tests/test_consistency.py` | 六条判定式各一条正例 + 反例；**`bear.prob=0.62` + 摘要偏多 → 必报 `EXEC_VS_SCENARIO` P0**（R-15） |
| `api/tests/test_manifest.py` | 同一份 `snapshot` + 同一种子输入 → 量化块逐字段相等（R-17 的边界：不承诺重新抓数后一致） |
| `api/tests/test_valuation_relative.py` | `pe` 恒 `None` 下 `relative_position` 仍可算；无不可达分支；**`fusion.valuation_dim()` 在只有 `relative_position` 时返回带 `proxy` 标记的结论而非 `None`**（R-1） |
| `api/tests/test_ledger_prob.py` | **★新增（R-4）**：`freeze_rows()` 写入 `prob` 子键；老行（无 `prob`）走 `available=False` 且 `reason` 非空 |
| `api/tests/test_soft_checks.py` | **★新增（R-12）**：三类软失败各自降级为 callout，整份文档仍生成 12 章 |
| `api/tests/test_exporter_new_kinds.py` | **★新增（R-11）**：四个新 `ChartKind` 在导出时不落「cannot draw」降级分支 |
| `web/tests/report-depth.test.tsx` | 六个新渲染器在空态/正常态下的快照；空态必须出现 `reason` 原文（AC-D-14） |

---

## 6. 接口设计

**本轮不新增任何 REST 端点。** 全部表达力通过 `aragon.research.report/v1` 文档内的既有块类型承载，前端无需新的数据获取路径（真实理由见 §0 的 R-10 修正，不是字节预算）。

### 6.1 事实 → 既有块的编码映射（零新增块类）

> **★评审修正 R-8（v1 在此处自相矛盾）**
>
> v1 §7 声明新事实用「非 Pydantic、不跨进程」的 TypedDict 表达、只存在内存里；而 §5.3 又要六个前端渲染器渲染 `available` / `reason` / ECE。**事实若从不进文档，前端无从渲染。** v1 全文没有一句话说明「每条事实最终落在哪个既有块的哪个字段」，"零新增块类"与"六个新渲染器"之间缺一座桥。
>
> v2 补上这座桥。原则：**TypedDict 是模块间的内存 DTO，块是它落进文档的唯一出口**，两者字段一一对应，不允许只存在于内存。

| 事实 | 落进文档的载体 | 具体字段 |
|---|---|---|
| 区间覆盖率（95/80/50 三层） | `ChartBlock`（`chart.kind="coverage"`）+ `TableBlock` | 图：`series` 两层（名义 vs 实际），`unit="%"`；表：`level / nominal / actual / samples` |
| 可靠性曲线 + ECE | `ChartBlock`（`chart.kind="reliability"`）+ `MetricsBlock` | 图：`series` 两层（预测 vs 实际）+ `note` 写 ECE；指标组：`ECE / Brier / LOGLOSS / N` |
| 稳健性（DSR / PBO / 试参组数） | `MetricsBlock` + `MatrixBlock` | 指标组：`DSR / PBO / TRIALS`；矩阵：`sensitivity.cells` 原样投影 |
| 成本弹性（含盈亏平衡倍数） | `TableBlock` | `factor / cagr / sharpe / maxDd` 四行 + `caption` 写盈亏平衡倍数 |
| 历史同类事件响应 | `TableBlock` | `eventKey / samples / t1 / t5 / t20 / hitRate` |
| 一致性审计结果 | `CalloutBlock` | `tone ∈ {info, warn, insight}` |
| 结论可信度 | `MetricsBlock` + `CalloutBlock` | 指标组：四级计数；callout 在 `gaps` 非空时列出具体缺口 |
| 复现清单 | `TableBlock` | `key / value` 两列 |
| **任一模块不可得** | `CalloutBlock` | `tone="info"`，文本 = `reason` + 门槛值（须过 sanitize，≤120 字，R-24） |

> **★评审修正 R-14（扩展点写错了字段）**：v1 写「`ChartBlock.kind` 新增枚举值」。实测 `ChartBlock` 只有 `type: Literal["chart"]` 与 `chart: ChartPayload` 两个字段，**`kind` 在 `ChartPayload` 上**，类型为 `ChartKind = Literal["line","bar","area","scatter","waterfall","band","equity"]`，要扩展的是它。同理 `CalloutBlock` 的色调字段名是 **`tone`**（`Literal["info","warn","insight"]`），不是 `severity`（后者是 `Severity = Literal["low","medium","high"]`，语义完全不同）。
>
> 字节代价：`ChartKind` 追加 4 个枚举值约 **+70 B**，远低于 400 B 目标（AC-D-1）；何况 headroom 有 14_606 B。

### 6.2 运行期开关（`config.Settings` 字段）

> **★评审修正 R-9（命名与仓库惯例相反）**：`config.Settings` 的字段一律 **snake_case**（实测：`report_depth_level` / `report_pro_enable_flows` / `report_pro_sensitivity_max_runs` / `report_pro_event_study_min_n` / `report_pro_backtest_budget_sec` / `report_pro_timeout_sec`），大写只是 `.env` 里的环境变量名。v1 把 `REPORT_CALIBRATION` 这类大写名当成字段名列成表格，实施者会写出 `settings.REPORT_CALIBRATION` 这种不存在的东西。

| 字段（`settings.*`） | 环境变量 | 默认 | 作用 |
|---|---|---|---|
| `report_enable_calibration` | `REPORT_ENABLE_CALIBRATION` | `True` | 关闭后不产出校准块（旧实例可关掉噪声） |
| `report_enable_robustness` | `REPORT_ENABLE_ROBUSTNESS` | `True` | 关闭后不产出稳健性块 |
| `report_enable_consistency` | `REPORT_ENABLE_CONSISTENCY` | `True` | 关闭后不做自洽审计 |
| `report_min_reviews` | `REPORT_MIN_REVIEWS` | `8` | **覆盖率**样本门槛（L1） |
| `report_min_reviews_calibrated` | `REPORT_MIN_REVIEWS_CALIBRATED` | `30` | **ECE / Brier** 分箱门槛（L2，R-5） |

> **★评审补充（参数去重）**：v1 还要新增 `REPORT_MIN_EVENT_SAMPLES=5`，但仓库里已有 `report_pro_event_study_min_n = 5`（`Field(default=5, ge=2, le=30)`）。同一语义两个参数迟早分叉。v2 **直接复用** `report_pro_event_study_min_n`，不新增同义字段。
>
> 新增的数值字段一律沿用既有 `Field(..., ge=, le=)` 约束风格，不允许裸 `int`。

---

## 7. 数据模型

**本轮无 DDL 变更、无 Alembic 迁移。** 这是刻意的：上一轮已经确认预测台账可以「无 DDL 变更」扩展（其 §13.3），本轮的校准所需字段全部来自既有复盘序列的 JSON 负载，新增内容只存在于**列内 JSON 的子键**中。

新增的运行时形态（TypedDict，非 Pydantic schema，因为不跨进程、不进 CLI 校验）：

> **★评审补充 R-8（TypedDict 与块出口必须一一对应）**：TypedDict 是模块间的内存 DTO，**不是交付物**。每条 `...Facts` 的每个对外字段都必须在 §6.1 的映射表里有对应的块字段，否则前端永远看不到它。v2 补齐了三处漏掉的形态（`ImpactHistoryFacts` / `ManifestFacts` / `StrengthFacts`），并给 `CalibrationFacts` 补上 R-5 引入的 `level`（区分 L1/L2 两个门槛与两种可得性）。

```python
class CalibrationFacts(TypedDict):
    available: bool
    reason: str | None          # available=False 时必填，且非空
    level: str                  # "L1"=覆盖率 / "L2"=分箱校准（R-5：两层可分别不可得）
    brier: float | None         # 仅 L2 可得时非空
    ece: float | None           # 仅 L2 可得时非空
    log_loss: float | None
    bins: list["ReliabilityBin"]  # bins 数 = min(5, max(2, n // 20))，R-5
    intervals: list["IntervalCoverage"]
    samples: int
    min_samples: int            # 供前端显示「距门槛还差 N 个」

class ReliabilityBin(TypedDict):
    predicted: float
    actual: float
    count: int                  # 每箱样本数必须 > 0；为 0 的箱不出现在列表里

class RobustnessFacts(TypedDict):
    available: bool
    reason: str | None
    deflated_sharpe: float | None
    sharpe_raw: float | None
    pbo: float | None
    trials: int                 # 来自 sensitivity 的实际网格规模（rows × cols）
    grid: list[dict]            # 参数 → 绩效，供 MatrixBlock

class IntervalCoverage(TypedDict):
    level: float                # 0.95 / 0.80 / 0.50
    nominal: float
    actual: float
    samples: int
    direction_hit: float | None  # 方向命中率（forecast_eval，R-2）
    mae: float | None
    mape: float | None

class ImpactHistoryFacts(TypedDict):      # ★新增，R-3
    by_event: dict[str, "EventResponse"]
    min_samples: int
    matched: int
    total: int

class EventResponse(TypedDict):
    samples: int
    windows: dict[str, dict]           # {"t1": {...}, "t5": {...}, "t20": {...}}
    hit_rate: float | None
    median_abnormal: float | None
    insufficient: bool                 # samples < min_samples
    basis: str                         # "excess"（有 market_bars）/ "absolute"（无基准，R-19）

class ConsistencyFinding(TypedDict):
    code: str                   # EXEC_VS_SCENARIO / TARGET_OUT_OF_RANGE / ...
    severity: str               # P0 / P1 —— 内部级别，落块时映射到 tone，R-14
    detail: str

class StrengthFacts(TypedDict):           # ★新增，R-25
    level: str                  # strong / moderate / weak / anecdotal
    score: int
    gap: str | None             # gaps 非空时给出具体缺口，例如「事件样本 n=2 < 5」

class ManifestFacts(TypedDict):           # ★新增，R-17
    as_of: str
    providers: list[str]
    depth_level: int
    params: dict[str, Any]      # 实际生效的 report_* 值
    n_paths: int
    seed_inputs: dict[str, Any] # symbol / last_date / version / paths / salt 规则
    elapsed_ms: int
```

> **★评审补充 R-24（`reason` 必须经清洗）**：`reason` 会原样进用户可见的 callout，其中可能含 provider 名、异常类型、内部路径。所有 `reason` 在落块前必须过既有的 `news/sanitize.py::clean_text()` 一类清洗，并截断到 **≤ 120 字**。未清洗的异常文本进报告，既泄露内部细节，也会破坏排版。

所有 `available=False` 的形态都必须带 `reason`，并且前端必须把 `reason` 原样展示给读者（清洗后）。这条是「不伪造」原则的最后一道防线。

---

## 8. 测试与验收标准

### 8.1 门禁（沿用项目惯例，全部必须绿）

```text
npm run test:api        # pytest
npm run test:web        # vitest
npm run lint            # eslint
npm run typecheck       # tsc --noEmit
npm run ci              # 完整门禁
```

判据沿用 `CLAUDE.md`：`pytest --collect-only` 的实测数量**不得低于**改动前。

### 8.2 验收标准

> **★评审说明**：v1 的 AC-D-1/2/12/16 有四条基于错误前提（字节预算"很紧"、`ChartBlock.kind`、`coverage.missing`、800 行对已超限文件不可达），会产出**必然失败或必然通过但无意义**的验收项。v2 逐条改写并新增 AC-D-17~AC-D-22 覆盖评审发现的新风险面。

| 编号 | 标准 |
|---|---|
| AC-D-1 | `schema_budget.measure()` 实测 `report_doc.schema.json` 字节增量 < 400，且 `bytes` < `DEFAULT_MAX_PROMPT_BYTES`（32_768）。**基线：18162 B**（实测，headroom 14_606 B） |
| AC-D-2 | `report.py` 的块类数量仍为 **14**（按 `^class (\w+Block)\(` 精确计数）；且 `ChartKind` 新增 4 个值后仍只出现在 `ChartPayload.kind`，`ChartBlock` 结构未变（R-14） |
| AC-D-3 | 事件响应样本 < `min_samples` 时，产出文本中**不出现任何百分数**，只出现「样本不足（n=X < Y）」 |
| AC-D-4 | 覆盖率样本 < `report_min_reviews`(8) 时 `CalibrationFacts.available == False` 且 `reason` 非空 |
| AC-D-5 | L2 层用 n≥40 的合成完美校准数据（**走完整 `review_prior → calibration` 链路**）Brier < 0.02、\|ECE\| < 0.02（R-5：不再直接喂 `pairs`） |
| AC-D-6 | 合成系统性高估数据 ECE > 0.15，且可靠性曲线位于对角线上方 |
| AC-D-7 | 参数网格 < 5 组时 `RobustnessFacts.available == False`，不产出 PBO 数字 |
| AC-D-8 | `scenarios.bear.prob >= 0.5` 且执行摘要方向为「偏多」时，必触发 `EXEC_VS_SCENARIO` P0（R-15：用真实字段名） |
| AC-D-9 | 无矛盾时仍产出一条 `tone="info"` 的「已通过 N 项一致性检查」callout；任一项因数据不可得而跳过时，该条**不计入"通过"**，另记一条 info |
| AC-D-10 | 同一份 `snapshot` + 同一 `seed_inputs` 复算的量化块与首次生成逐字段相等。**明确不含**「重新抓取行情后仍相等」（R-17 的边界） |
| AC-D-11 | `_derive_valuation()` 不存在不可达分支；`pe` 为 `None` 时 `relative_position` 仍产出；**且 `fusion.valuation_dim()` 在只有 `relative_position` 时返回带 `proxy` 标记的结论，而不是 `None`**（R-1） |
| AC-D-12 | 任一 ★ 模块抛异常时，报告仍完整生成 12 章，仅该块降级为说明性 callout，**`coverage.modulesMissing` 记一条 `{module, reason}`**（R-7：不是 `coverage.missing`） |
| AC-D-13 | 成本弹性表含 4 档倍数，且给出盈亏平衡倍数或三种边界情形之一的明确文案（R-16） |
| AC-D-14 | 前端 6 个新渲染器在空态（`available=False`）下均展示 `reason` 原文，不显示空白、`--` 或占位数字 |
| AC-D-15 | 首屏 bundle 预算仍满足 `check-bundle.mjs` 断言 |
| AC-D-16 | **改写（R-13）**：所有**新增**文件 ≤ 800 行、单函数 ≤ 50 行、圈复杂度 ≤ 10；所有**被修改**的文件改动后行数**不得增加**（`report_validator.py` 与 `numeric_claims.py` 改动前已越界，对它们只能用"不加剧"判据） |
| AC-D-17 | **★新增（R-11）**：`exporter.py` 对 `calibration` / `reliability` / `coverage` / `elasticity` 四个新 `ChartKind` 均有渲染路径，导出产物中不出现「cannot draw in pure Python」的降级文案 |
| AC-D-18 | **★新增（R-9）**：`numeric_claims.grounding_report()` 在含新块的文档上，`ECE` / `Brier` / 覆盖率等衍生数字**不落入 `factMissing`**（即已登记进 `derived_values()` 目录） |
| AC-D-19 | **★新增（R-22）**：`sensitivity()` 返回 `{"skipped": True}` 时，`build_robustness()` 返回 `available=False` 且 `reason` 保留原文，**不抛 `KeyError`** |
| AC-D-20 | **★新增（R-5）**：`bins` 数量满足 `min(5, max(2, n // 20))`；n=8~29 时 ECE/Brier 必须 `available=False`，`reason` 含「需 30 份复盘，当前 X 份」 |
| AC-D-21 | **★新增（R-18）**：本轮所有 ★ 新模块的模块级 import 中**不出现** `db.session` / `SessionLocal`；`stage.py` 的签名不变（仍无 `session` 参数） |
| AC-D-22 | **★新增（R-24）**：所有进块文本（含 `reason`）长度 ≤ 120 字，且不含未清洗的异常类名或文件路径 |

### 8.3 人工验收

用一只 A 股与一只美股各生成一份 `depth_level=2` 研报，逐项确认：

1. 校准曲线有样本时是否合理；无样本时是否老实说「样本不足，需 30 份，当前 X 份」；
2. 成本弹性表是否出现明确的盈亏平衡倍数（或三种边界之一的明确文案）；
3. 一致性审计是否真的会拦住人为制造的矛盾（把 `bear.prob` 手动改成 0.62 再看）；
4. **导出的 PDF / Markdown 里，四个新图表是否真的画出来了**（R-11 的实机确认，单测无法覆盖渲染观感）；
5. 估值章是否出现「基于价格位置，非 PE 分位」这类声明，且融合表里该维度带 `proxy` 标记（R-1）。

> 第 4、5 条是 v1 漏掉的：v1 的人工验收清单只覆盖后端数值，而 R-11（导出降级）与 R-1（代理量标注）恰好都只在**人眼**这一层才看得出来。

---

## 9. 视觉与交互设计

专业感不来自更多图表，来自**每个数字都自带诚实度**。因此六个新渲染器共享一套视觉语法：

1. **强度色阶全站唯一实现**（`StrengthMeter.tsx`）：strong 用主色实心，moderate 用 60% 透明，weak 用描边，anecdotal 用虚线描边并附「样本不足」标记。同一语义在报告任何位置都不许换颜色。
2. **不可得态优先设计**：`available=False` 时渲染的是「为什么不可得」的一句话 + 门槛值，而非空白。读者应当感到系统**知道**自己缺什么。
3. **名义 vs 实际的双轨对比**：覆盖率与校准曲线一律双轨呈现，让「偏离」成为视觉主体。单轨曲线容易被读成「看起来还行」。
4. **参考线不可省**：可靠性曲线必须有 45° 对角线，覆盖率必须有一条 100% 名义线。没有参考线的图不构成判断。
5. **不新增颜色**：全部复用既有 `chartPalette.ts`，避免报告内出现两套语义色。

> **★评审补充（R-25 / R-5 的视觉落地）**：v1 的五条原则都对，但缺两条与新增门槛直接相关的规则：
>
> 6. **门槛可见**：任何因样本不足而不可得的模块，文案必须写成「需 30 份复盘，当前 7 份（还差 23 份）」，而不是「样本不足」。前者让读者知道**离可用还有多远**，后者只让人怀疑功能坏了。
> 7. **代理量必须显式标注**：`relative_position` 派生的估值结论，展示时带 `proxy` 徽标 + 一句话原因；`anecdotal` 强度必须并列显示具体缺口。**不允许用颜色或图形暗示一个没有数据支撑的确定性。**

---

## 10. 风险与缓解

| 风险 | 影响 | 缓解 |
|---|---|---|
| 新块撑爆 prompt 字节预算 | 生成直接失败 | AC-D-1 机器化断言；零新增块类；枚举扩展 ~70 B。**注：实测 headroom 14_606 B，非当前瓶颈（R-10）** |
| 校准在早期实例上永远「样本不足」，被误读为功能未上线 | 用户困惑 | 双门槛（`report_min_reviews=8` / `report_min_reviews_calibrated=30`）+ 文案写「需 N 份，当前 X 份」（R-5） |
| 复盘样本被 `MAX_REVIEW_ROWS=10` 截断，校准永远只有噪声 | 功能形似上线、实无意义 | `review_prior(limit=None)` 供校准取全量；分箱数随 n 自适应（R-5） |
| PBO 无收益序列，且重跑会吃掉回测预算 | 模块不可实现或拖慢主链路 | 限量重跑 ≤ 25 次；剩余预算不足即 `available=False`（R-6） |
| 归档只存活 7 天，事件样本凑不齐 | 功能上线即恒为「样本不足」 | 改为从历史序列自建样本为主路径，归档只做增量补强（R-3） |
| 新 `ChartKind` 在导出侧静默降级 | 导出的研报少两张图，无测试报警 | `exporter.py` 补分支 + AC-D-17（R-11） |
| 新百分数被判成「编造」，拉低接地率 | 报告质量门禁误报 | 登记进 `derived_values()` 目录 + AC-D-18（R-9） |
| 继续往 1258 行的 `report_validator.py` 加代码 | 重复上一轮刚纠正的技术债 | 新建 `soft_checks.py`，主文件净增 ≤ 5 行 + AC-D-16（R-12） |
| 一致性审计误报，把合理分歧判为矛盾 | 噪声 | 阈值显式可调；P0 才阻断式提示，P1 只记录；用结构化枚举而非正则抽词（R-24） |
| `relative_position` 被误读为 PE 分位 | 误导专业读者 | 字段名 + 文案 + `proxy` 徽标三重声明（R-1） |
| 代理量按 0.15 全额计权，融合分过度依赖它 | 结论失真 | `proxy` 维度按比例降权（R-1 第 3 点） |
| 新增 6 个渲染器拖累首屏 | 预算告警 | 全部走既有 `<Suspense>`/动态导入；`check-bundle.mjs` 把关 |
| 校准与主预测用了不同随机路径导致结论不一致 | 不可复现 | 三层共用一次 `make_seed` 循环，禁止第二套 RNG（R-2） |
| CSCV 组合数随样本增长爆炸 | evidence 阶段变慢 | 组合数上限截断，超限降级 `available=False` 并说明 |

---

## 11. 里程碑与实施顺序

| 里程碑 | 交付 | 验收 |
|---|---|---|
| M1 | `snapshot.py` 死分支修正 + `relative_position` + **`fusion.py` 代理量消费**（R-1） | AC-D-11 |
| M2 | `news/impact_history.py`（自建样本主路径，R-3）+ news 章接入 | AC-D-3 |
| M3 | `quant/robustness.py`（限量重跑取序列，R-6）+ `cost_elasticity.py`（二分收敛，R-16）+ technicals 章接入 | AC-D-7 / AC-D-13 / AC-D-19 |
| M4 | `forecast.py` 三层扩展（R-2）+ `ledger.py` 的 `prob`/`limit`（R-4/R-5）+ `quant/calibration.py` + `forecast_eval.py` | AC-D-4/5/6/20 |
| M5 | `consistency.py` + `evidence_strength.py` + `manifest.py` + `soft_checks.py`（R-12） | AC-D-8/9/10 |
| M6 | 六个前端渲染器 + 强度色阶 + **导出分支**（R-11） | AC-D-14/15/17 |
| M7 | 全门禁 + 双市场人工验收（§8.3） | AC-D-1/2/12/16/18/21/22 |

依赖关系（★v2 修正）：M1 与 M2–M4 之间有一处**非硬但真实的耦合** —— `evidence_strength` 的三要素之一是"该结论所在域的校准表现"，若 M1 未完成、`relative_position` 缺席，这一要素在估值域恒为 0，于是估值结论会被恒定判为 `weak`。因此建议 M1 先合并，再让 M4/M5 收尾：

- M1 无依赖；
- M2 / M3 相互独立，可与 M1 并行；
- M4 建议在 M1 之后（理由见上，非硬依赖）；
- M5 依赖 M2–M4 的产物字段；M6 依赖 M5 的最终形态；M7 最后。

---

## 12. 评审前提核对结果（v1 的 E-1~E-4 复核）

v1 在本节列出四处"评审需重点核对"的前提。本轮已逐条实测完毕，**其中两条被推翻**（这正是 v2 存在的理由）。结果如下：

| v1 提出 | v1 的说法 | 实测结果 | 结论 |
|---|---|---|---|
| E-1 | `_derive_valuation()` 的 `pe` 恒 `None`、`percentile` 不可达 | **成立**。L333 `pe = None`，L335-338 分支体内仍为 `None`，L340 的判断永假。但 v1 **漏了**下游 `fusion.valuation_dim()` 同样被 `peTtm` 卡死 | ✅ 前提成立，但范围要扩大（R-1） |
| E-2 | `_origin_hits()` 只支持单层 80% 判定 | **不成立**。它返回 `(inside80, inside50)`，`CALIB_LEVELS=(80,50)`，`calibrate()` 已产出 `cover80` 与 `cover50` | ❌ 前提错误，方案已改写（R-2） |
| E-3 | `DEFAULT_MAX_PROMPT_BYTES` 仍为 32768，"headroom 已很紧" | **数值成立，紧不成立**。上限 32_768，实测 `bytes=18162`，**headroom 14_606 B（44%）** | ⚠️ 数字对、判断错（R-10） |
| E-4 | 复盘序列字段是否够算多分类 Brier | **不够**。复盘行无任何预测概率，且样本被 `MAX_REVIEW_ROWS=10` 硬截断 | ❌ 前提缺失，已拆成 L1/L2 双层（R-4/R-5） |

> 这张表的作用是让下一个实施节点不必重新验证一遍，也能看清**哪些结论基于实测、哪些被推翻**。评审记录（文首）里的 E-1~E-21 是完整证据清单。

---

## 13. 范围外（明确不做）

1. 不新增章节、不新增块类、不改 `FULL_SECTION_ORDER_V2`。
2. 不引入新的数据源采购，不引入付费行情。
3. 不伪造 PE/PB 或任何自由数据源不提供的指标；**也不用分位数反推概率**（R-4）。
4. 不改 API 单 worker 不变量，不改 Alembic 单一真源。
5. 不做实时推送式研报更新。
6. 不做策略的实盘接入或信号下发。
7. 不在本轮引入机器学习模型（校准与稳健性是统计学工具，不是模型）。
8. **不改 `archive.py` 的 `LOOKBACK_DAYS` / TTL 设定**（R-3 的选择是从序列自建样本，而不是延长归档寿命——后者会改变 `market_extra` 的存储语义，属于另一件事）。
9. **不为 PBO 修改回测预算语义**（`report_pro_backtest_budget_sec` 保持 45s，R-6 的取舍是在预算内降级）。

---

## 评审结论（Review Verdict）

### 结论：**有条件通过**

本文档 v1 的**方向正确、原则坚实、结构完整**：它准确抓住了研报"结构齐但深度不足"的真问题，提出的"不伪造数字、只标注不可得"与"独立降级"两条原则，经代码实测完全站得住，v2 原样保留并进一步强化。八个缺口 G-1~G-8 全部真实存在，没有一个是凭空想象的需求。

但 v1 **不能直接进入实施**，原因是它在六处关键前提上做了未经核实的假定，而这些假定会直接改变实施方案的形态：

1. G-4 的前提陈述与代码不符（`calibrate()` 已产出两层），据此设计的 `forecast_eval` 会引入第二套 RNG，撞穿 v1 自己立的红线；
2. G-2 依赖的归档数据只存活 7 天，按 v1 实现则功能上线即恒为"样本不足"；
3. G-3 要求的多分类 Brier 在现有台账里没有预测概率可算，且样本被硬截断到 10 条；
4. G-5 的 PBO 缺少收益序列，且未考虑与既有回测预算的冲突；
5. AC-D-12 依赖的 `coverage.missing` 会把模块名静默过滤，该验收项不可能通过；
6. 字节预算"已很紧"的判断被实测否定（headroom 44%），用假前提支撑架构决策会误导下游。

以上六项已全部在正文就地改写（不是只加批注），并补齐了 v1 缺失的三座桥：事实→块编码映射（§6.1）、数据入口约定（§3.2）、TypedDict 与块字段的一一对应（§7）。

### 放行条件（全部满足方可进入实施）

| 编号 | 条件 | 对应 concern | 验证方式 |
|---|---|---|---|
| CO-1 | `fusion.py::valuation_dim()` 与 `snapshot.py::_derive_valuation()` **同批改动**，代理量带 `proxy` 标记并按比例降权 | R-1 | AC-D-11 + 人工验收第 5 条 |
| CO-2 | `forecast.py` 的三层扩展**复用同一次 `make_seed` 循环**；`forecast_eval.py` 不重算覆盖率 | R-2 | `test_forecast_calibrate_levels.py` |
| CO-3 | `impact_history` 的事件样本**来自历史序列自建**，不依赖 7 天归档；无基准时文案降级为"绝对收益" | R-3 / R-19 | AC-D-3 + `test_impact_history.py` |
| CO-4 | `freeze_rows()` 写入 `prob`；`review_prior()` 支持 `limit=None`；分箱数随 n 自适应；ECE/Brier 用 `report_min_reviews_calibrated=30` 门槛 | R-4 / R-5 | AC-D-20 + `test_ledger_prob.py` |
| CO-5 | `robustness` 的收益序列来自**限量重跑（≤25 次）**，剩余预算不足即降级；正确处理 `skipped` 形态 | R-6 / R-22 | AC-D-19 |
| CO-6 | `coverage_payload()` **并列新增** `modulesMissing`，不动 `missing` 语义 | R-7 | AC-D-12 |
| CO-7 | `exporter.py` 为新 `ChartKind` 补渲染分支，导出侧不出现降级文案 | R-11 | AC-D-17 + 人工验收第 4 条 |
| CO-8 | 软校验放进新建的 `soft_checks.py`，`report_validator.py` 净增 ≤ 5 行 | R-12 | AC-D-16 |
| CO-9 | 新增百分数登记进 `numeric_claims.derived_values()`，接地率不因此下降 | R-9 | AC-D-18 |
| CO-10 | 所有 ★ 新模块只读 `snapshot`，不 import DB | R-18 | AC-D-21 |

### 复审要求

实施节点合入前，请按以下三条自查，任一不满足即视为未完成：

1. **门槛可见性**：任取一份新生成的报告，找出所有 `available=False` 的块，确认每个都写出了"需 N，当前 X"级别的具体缺口（§9 第 6 条）。
2. **不伪造的边界**：确认没有一处用分位数反推概率、没有一处把"无数据"渲染成 0 或 `--`、没有一处把代理量当成真指标。
3. **可复现**：用 `manifest` 里的 `seed_inputs` 重算一次，量化块逐字段相等。

### 评审人签署

- 评审范围：`docs/plans/report-analytical-depth/spec.md` v1 全文（13 节）逐节核对
- 实测依据：21 条（E-1~E-21），全部来自源码阅读与一次只读的 `schema_budget.measure()` 调用
- 修改文件：**仅 `docs/plans/report-analytical-depth/spec.md`**（版本 v1 → v2）
- 未执行：`git commit`；未改动任何源码

---

## 实施过程发现的方案缺陷（Issues Found During Implementation）

> 本节由实施节点在落码过程中补齐。每一条都是**方案本身写错或写漏**、而不是实现难度问题；
> 处理方式遵循任务约束：不静默偏离，先记录再按修正后的方案实现。

| 编号 | 缺陷 | 实测依据 | 修正 | 影响 |
|---|---|---|---|---|
| I-1 | §5.1 的 `news/impact_history.py` 与 §4.1 的签名 `build_impact_history(snapshot, *, event_study_fn=None)` 自相矛盾：正文声明要「按 `event_key` 接 `event_study`」，但 `quant` 与 `news` 是**并列数据域**，`test_depth_contracts` 明令两者不得互相 import | `pytest tests/test_depth_contracts.py` 报 `impact_history.py: ..quant.event_study` 与 `runtime.py: ..news` | 按 §4.1 的签名实现：`event_study_fn` 由**中立接线层注入**。实现位置选 `depth_runtime.attach_depth()`（它本来就同时依赖两个域），`quant/runtime` 只留空占位 | 无功能损失；跨域不变量得以保留 |
| I-2 | §5.1 声明新增 `calibration.py` 并把结果「并入 `coverage_payload()`」，但未说明它落到 `facts` 的**哪个键**。若沿用既有键 `facts["calibration"]` 会覆盖 `forecast.calibrate()` 的滚动自检输出 | `render_md._calibration_part` 读 `cal["status"]` 时抛 `KeyError: 'status'`，整条 markdown 渲染失败 | **并列新增** `facts["calibrationDepth"]`，既有 `calibration` 语义不动 | 与 R-7「并列新增而非改写既有字段」同一原则；`render_md` / `quality` 零改动 |
| I-3 | §4.4 的 L2 要求「三情景概率 vs 实际落点」的多分类 Brier，但 R-4 只补了 `prob` 的冻结，没定义**基准情景如何判定兑现**：`base` 行的中枢≈起点价，冻结分位里没有方向判据 | 实施时无法为 `base` 行构造 `(prob, outcome)` 而不造假样本 | L2 只用**方向性情景**（`bull` = 实际收在 `p50` 之上、`bear` = 之下），`base` 不进概率对 | 样本量略减（约 2/3），但避免了「用假设验证假设」 |
| I-4 | §6.1 要求覆盖率落进 `ChartBlock(chart.kind="coverage")` 且「`level` 三层 95/80/50」，但台账只冻结 `p5/p95`（90%）与 `p25/p75`（50%），**没有 80% 与 95% 的分位** | 读 `ledger.QUANTILE_KEYS` = `p5,p25,p50,p75,p95` | L1 覆盖率诚实按 **90% / 50%** 两层交付（`COVERAGE_LAYERS`），95/80 三层归 `forecast.py::calibrate` 的滚动自检（那里才有完整分位） | 台账侧不虚报无法判定的层；三层校验仍在报告中，只是来自另一条链路 |
| I-5 | §4.2 要求 PBO 用「`sensitivity` 的网格结果」，但 `sensitivity()` 只返回折算后的 `sharpe`，网格里**没有收益序列**；R-6 选了「限量重跑」，却没说明重跑的边界 | 读 `sensitivity._metric()`：`run.returns` 用完即弃 | 在 `sensitivity.py` 公开 `grid_trials()`（与 `sensitivity()` 同一套参数顺序与预算判定），诊断模块复用它重跑，上限 `MAX_TRIALS = 25` | 不复制参数顺序表；预算语义与既有 `DEFAULT_MAX_RUNS` 一致 |
| I-6 | §5.2 只提到改动 `exporter.py` 的 `ChartKind` 分派，但 `quant_json` 有 **48 KB 硬预算**（`test_quant_pack`），而新事实若把 `sensitivity` 矩阵复制一份进 `robustness`，会直接顶穿 | 实测 `quant_json` 50,408 B > 49,152 B | `robustness` 不存稳定性矩阵（消费方直接读 `facts["sensitivity"]`）；并删去 4 处无消费方的字段（`expectedMaxSharpe` / `minTrials` / `directionSamples` / `points[].positive`，后者改为由 `cagr > 0` 派生） | 实测回落到 49,133 B；预算继续是验收项 |
| I-7 | §4.5 的 C-2 依赖「执行摘要给出的目标价」，但执行摘要块的构造器在看到缺少目标价时返回 `None`（整块不出现），此时 C-2 无输入 | `exec_summary.build_exec_summary()` 在 `target is None` 时 `return None` | C-2 在无目标价时记进 `skipped` 而**不**计入 `passed`，并在 `passed` 里不出现 | 与「无数据不是合格」一致；避免把「没检查」算成「通过」 |
| I-8 | §4.6 的 `evidence_strength` 三要素里，「历史校准」一项未说明数据不可得时如何计分，而 R-25 的打分表把「不可得」记为 0 —— 与「不达标 0 分」同分，读者无法区分 | 实施时两者都落到 `score` 的同一档 | 保留 0 分（口径与 R-25 一致），但把缺口写进 `gaps[]`，`anecdotal` 时必附具体缺口说明 | 分级可复算；「缺数据」与「数据差」在文案层可区分 |

### 对下游节点的提示

1. **不要**把 `calibrationDepth` 与 `calibration` 合并：前者是复盘台账推出的 L1/L2 校准，
   后者是滚动起点自检，两者的 `samples` 语义不同。
2. `impactHistory` 只在 `depth_runtime` 计算；`quant/runtime` 里该键恒为 `None` 是**设计如此**，
   不是漏接线。
3. 新增四个 `ChartKind` 后，`exporter.py` 与 `ChartBlock.tsx` 都必须能画；任何一处漏掉都会
   表现为「报告页面有图、导出没有」——这是最难被发现的降级。
