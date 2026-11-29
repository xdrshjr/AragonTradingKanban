# 多视角指标体系（Indicator Studio）设计规格

设计版本 **v2**（v1 评审后修订）· 交付对象：行情图表、后端指标计算、报告生成流程与提示词维护者
状态：已评审 → **有条件通过**（条件见文末「评审结论」）· 语言：中文 · 归属节点：方案设计（不含实现代码）

修订说明：v1 的 6 项 P0 全部在正文就地改正，并补齐 11 项 P1。v1 中**不可实现**的三处（报告 `S3` 源 id 与既有财务来源撞车、报告 `chart` 块使用了不存在的字段、指标显示名自带阿拉伯数字导致报告数字门禁必然失败）是本次修订的主因。

---

## 评审记录

评审方法：逐节对照 `CLAUDE.md` 的三条架构不变量与代码现状，把 spec 中每一条「现状事实」拿到源文件复核（`api/app/schemas/bars.py`、`api/app/schemas/report.py`、`api/app/services/{chart_history,market_signals,report_market_signals,snapshot,block_text}.py`、`api/app/services/report_evidence/{stage,sources}.py`、`api/app/services/report_validator.py`、`api/app/agent/{mock_runner,schema_budget}.py`、`web/lib/{chartPreferences,chartDataset,marketSignals}.ts`、`web/components/chart/PricePanel.tsx`）。凡标「证据」的行均为实际行号，可逐条核对。

### P0（阻断实现，已在本版正文改正）

| 编号 | 位置 | 问题 | 证据 | 处置 |
| --- | --- | --- | --- | --- |
| P0-1 | §4.3 / §4.4 / §5.2 | **`sourceId = "S3"` 与既有财务来源撞车。** 快照的 `sources` 已固定用 `S3` 表示「财务摘要」，而新指标想再占 `S3`，`bind_studio_source` 会与 `bind_market_source` 的同 id 唯一性校验互相踩踏；提示词里硬编码 `[S3]` 会让模型引到财务来源上。 | `api/app/services/snapshot.py:74-82`（`SourceRef("S3", …财务摘要…)`）；`report_evidence/sources.py:16`（`PROTECTED = frozenset({"S2","S4"})`），S5–S14 已被资讯占用 | 新增冻结常量 `STUDIO_SOURCE_ID = "S15"`；报告正文一律引用 `[S15]`；`_free_source_slots` 的保护集合并入 `S15`；模板通过变量 `studio_source_id` 渲染，不再写字面量 |
| P0-2 | §4.4 第 4 点 | **报告 `chart` 块字段不存在。** spec 写 `type="chart"` + `chartType="line"` + 「图注以『多视角指标走势｜』开头」，但 `ChartBlock` 只有 `{type, chart: ChartPayload}`，`ChartPayload` 是 `{kind, title, xAxis, series, unit, note, variant}`，**没有 `chartType`，也没有 `caption`**；凭空写这两个字段会被 `extra="forbid"` 直接拒收。 | `api/app/schemas/report.py:111-137`（`ChartAxis`/`ChartSeries`/`ChartPayload`/`ChartBlock` 全字段） | 改写为真实形状：`chart.kind="line"`、`chart.title` 以「多视角指标走势｜」开头（保留位改按 `title` 前缀识别）、`chart.xAxis={type:"category", labels:[...]}`、`chart.series` 三条、`chart.note` 带来源与 `[S15]`；序列数 1–6、每序列 ≤200 点、`note` ≤300 字的硬上限一并写入 |
| P0-3 | §3.3 / §4.4 第 3 点 | **显示名自带阿拉伯数字，数字门禁必然判死。** 报告 callout 要求「不得包含阿拉伯数字」，而默认显示名是「尾部风险25」「趋势强度（ADX14）」「区间位置20」。模型只要照抄指标名，`re.search(r"\d", body)` 就命中，`_valid_analysis` 恒定返回 False → 报告永远落到 `degraded`。 | `api/app/services/report_market_signals.py:138-146`（`_valid_analysis` 的数字门禁与 `label.split("（")[0]` 取名） | 目录新增 `short` 字段：对外短名**一律零阿拉伯数字**（「尾部风险」「趋势强度」「区间位置」「波动率分位」…）；窗口与版本号只出现在 `definition.needed`、表注与图注，不进入短名 |
| P0-4 | §3.3 / §3.4 / §8.1 | **分位定义与自家用例互斥。** §3.3 把分母定义为「窗内有限值个数」且「有限值不足 `w` 返回 `null`」，§8.1 却要求「窗内含 3 个 `null` 但有限值达 120」，而 120 根窗里放 3 个 `null` 后最多只有 117 个有限值——该用例不可能成立，实现者无法同时满足两段。 | spec 原文 §3.3 `pct` 伪码 vs §8.1 `test_pct_ignores_nulls_in_count` | 重写为唯一口径：窗口恒为**恰好 120 根**；分母 = 窗内有限值个数；有限值占比 `< 80%`（即 `< 96` 根）才返回 `null`；`MIN_BARS` 由 179 推导而来并保留到 190；用例改为「117/120 有限值 → 分母 117，结果与逐点手算一致」 |
| P0-5 | §4.4 / §4.6 | **报告管线顺序与代码相反，且缺开关会让整段成为死代码。** ① 代码里 `model_evidence_document(doc)` 在**装配之前**取值、`bind_and_clamp_sources`（含 `bind_market_source`）在**装配之后**执行，spec 的管线图把两者画反，实现者会改错位置并破坏评分副本契约；② `run_evidence_stage` 的入口闸门是 `if not (has_signals or has_depth): return result`，`has_signals/has_depth` 由 `report_validator` 两处调用点分别计算——spec 从未要求新增 `has_studio` 并贯通这两处，照 v1 实现则拼装器永不执行。 | `api/app/services/report_evidence/stage.py:120-136`（闸门与 `model_evidence_document` 位置）；`stage.py:47-48`（`bind_market_source` 在 `bind_and_clamp_sources` 内，装配后调用）；`api/app/services/report_validator.py:691-704`、`1031-1041`（两处调用点） | 管线图改为真实时序「评分副本 → 三条装配 → 来源绑定 → 裁切」；显式要求 `has_studio` 贯通 `report_validator` 两处调用点、`run_evidence_stage` 与 `bind_and_clamp_sources` 签名；闸门改为 `has_signals or has_depth or has_studio`；并说明正因为评分副本先取，新块天然不进评分，无需改 `model_evidence_document` |
| P0-6 | §4.3 / R5 | **「`schema_budget` 对快照体积有硬断言」不成立。** 该模块量的是 `schema.json` 的字节/深度/节点数与 `prompt+system+schema` 的合计字节，`snapshot.json` 根本不在其量程内；照 v1 写，快照膨胀既不会被拦住，也不会报错。 | `api/app/agent/schema_budget.py:132-160`（`measure` 只管 schema 文件）、`224-249`（`prompt_total_bytes` / `assert_prompt_budget` 只累加三份文本） | R5 改写为「新增独立断言」：`api/tests/test_report_indicator_studio.py` 内对 `snapshot["indicatorStudio"]` 序列化长度设上限（24 KB），超限先砍 `series` 再降级为纯观测；删除对 `schema_budget` 的错误归因 |

### P1（必须改，已在本版正文改正）

| 编号 | 位置 | 问题 | 证据 | 处置 |
| --- | --- | --- | --- | --- |
| P1-1 | §2 / §4.3 | 「`bars.csv` 现有 61 行复算能力」与事实相反：写入的是 `bundle.bars` **全量**（近 3 年约 750 行），提示词也明说「近 3 年」；只有 `build_market_snapshot` 取末 61 根。 | `api/app/services/snapshot.py:584-585`（`write_bars_csv(..., bundle.bars)`）、`:407-427`（逐行写全量）、`:137`（`build_market_snapshot(rows[-61:])`）；`research_task.md.j2:17` | §4.3 改为「`bars.csv` 维持全量近 3 年不变，`studio_observations` 只吃末 200 根内存切片，不改变任何落盘口径」 |
| P1-2 | §3.2 `adx14` | Wilder 平滑的**种子口径未定义**（首值用求和还是均值、后续递推系数），且「首个位置 27」无法从公式推出，金标夹具因此不可复现。 | spec 原文只有「各做 14 期 Wilder 平滑」 | 补冻结定义：种子 = 前 14 期简单和，后续 `s. = s.₋₁ − s.₋₁/14 + x`；DX 首值在 14，ADX 首值在 27（14+13），与「首个位置 27」自洽 |
| P1-3 | §3.2 `tailLoss25` | 除以同期平均波动，**全零收益序列会除零**，而原文未给该分支，只说值域 `[1,+∞)`。 | spec 原文 §3.2 第 5 行 | 明确「分母为 0 或非有限 → 该根 `null`」，并在 §8.1 增补 `test_tail_ratio_flat_series_is_null` |
| P1-4 | §4.5 / §6.2 | 偏好迁移缺**存储键与旧值映射表**：现行键是 `aragon.chart.v2`，且 `oscillator` 还允许 `atr`（既非 `MarketSignalKey` 也无 studio 键），`version != 2` 时直接 `return defaults()`，不读旧键就等于老用户偏好全丢。 | `web/lib/chartPreferences.ts:16`（`oscillator` 含 `'atr'`）、`:33`（`STORAGE_KEY='aragon.chart.v2'`）、`:82-83`（版本不符即回落默认） | 新增 `aragon.chart.v3` 键并**显式读 v2 键做迁移**；给出 `macd/rsi/kdj/atr/none/6 项信号 → panels[0]` 的完整映射（`atr` 无对应项 → `null`）；`oscillator` 字段在 v3 保留为 `panels[0]` 的派生只读值，保证 `PricePanel` 的旧降级分支与既有测试不破 |
| P1-5 | §4.5 / §8.4 | 复用六项的**格式化精度与 v1 不一致**：`format_signal` 对 `ratio` 用 3 位、其余 2 位；v1 spec 把全部 15 项统一成 1 位小数，同一指标在 `marketSignals` 与 `indicatorStudio` 两处会显示不同数字，直接违反 R9。 | `api/app/services/market_signals.py:119-130`（2/3 位规则与负零处理） | 明确分层：复用六项**必须原样调用 `format_signal`**；仅 9 条新键走 `format_studio`（1 位小数）；契约夹具断言两处字符串逐字相等 |
| P1-6 | §4.2 | 对齐口径含糊：`check_signal_alignment` 的 `self.stats` 是**按 `range` 裁切后的可见行**，而计算发生在全量 `completed` 上；v1 只说「长度等于桶数」，实现者容易在未裁切的容器上校验。 | `chart_history.py:161-192`（在 `completed` 上算）、`:262-269`（`indices` 裁切后才组装）、`schemas/bars.py:145-157`（校验跑在 `self.stats` 上） | §4.2 改写为「在 `completed` 上算 → 补残桶 `null` → 与 `selected_signals` 同一 `indices` 切片 → 与 `stats` 同长度校验」 |
| P1-7 | §4.4 第 6/7 点 | 降级三态与 `bind_market_source` 的既有约束没对齐：后者在 `S2` 候选数 ≠ 1 时**直接抛错**，且 `_free_source_slots` 有 `raise` 分支；studio 若共用这条路径，异常类型必须落进 `stage.py` 捕获的 `(KeyError, ValueError, TypeError)`，否则一次装配失败会连带整份报告失败。 | `report_market_signals.py:75-88`、`:90-99`；`stage.py:84-88`（只捕三类异常） | 补「异常类型契约」：studio 拼装器只允许抛 `ValueError`/`KeyError`/`TypeError`；其余异常必须在拼装器内收敛为 `degraded`，并在 §8.3 增补 `test_studio_binder_never_escapes_stage_guard` |
| P1-8 | §4.4 第 3 点 | 「点至少 2 项复合指数」与 `_valid_analysis` 的实际判据不同：后者要求 `set(block) == {type,tone,title,text}`、`tone == "insight"`、`len ≤ 400`、以 `[S…]` 结尾、名字命中数 `≥ min(2, len(names))`。按 v1 描述实现会写出对不齐的校验。 | `report_market_signals.py:138-146` | 改为「直接复用 `_valid_analysis` 的同一组判据」，并明确 `available` 只取 `current is not None` 的项 |
| P1-9 | §8.5 / A9 | 「由既有压测脚本记录于 `chart-performance-*.json`」指不到脚本：`scripts/` 下无压测入口，只有历史产物 json。 | `dir scripts` 实列；`docs/plans/professional-kline-workbench/chart-performance-*.json` 为产物 | A9 改为「在既有 `docs/plans/professional-kline-workbench/chart-performance-*.json` 同格式下**新增**一份 studio 产物，测量脚本随验收节点补充；未补脚本前该判据只作参考、不作门禁」 |
| P1-10 | §4.4 第 1 点 / §8.3 | 保留位识别只按「标题 / 表注 / 图注」描述，未处理 `assemble_market_signals` 已有的「示例模式」首块偏移规则；mock 报告若插在警示块之前，会破坏 A6 的「示例标注不丢」。 | `report_market_signals.py:182-185`（`offset` 跳过 `tone=warn` 且标题为示例警示的首块） | 三条块的插入偏移**直接复用同一 `offset` 规则**；mock 侧同步生成同形三块 |
| P1-11 | §8.1 金标说明 | **金标夹具自相矛盾**：v1 写「用固定 20 根合成行情逐点比对 15 条序列」，但 9 条复合/分位线需要 `MIN_BARS = 190` 根才有值，20 根输入下它们恒为 `null`——该金标永远无法「比对 15 条序列」，实现者只能删断言或造假数据。 | spec 原文 §8.1 末句 vs §3.3 `MIN_BARS` 推导 | 拆成两段：主夹具 **240 根**合成行情比对 15 条序列的末 60 点；另附 **20 根**子夹具只比对 9 条非复合序列，用于快速定位公式错 |

### P2（建议，已就近修文或在下方保留）

| 编号 | 位置 | 问题 | 处置 |
| --- | --- | --- | --- |
| P2-1 | §7 | `docs/plans/indicator-studio/acceptance.md` 被列为「本节点产出」，越过了本节点的交付边界 | 改为「由验收节点产出，本规格不承诺内容」 |
| P2-2 | §5.3 / §7 | `scripts/recompute-studio.py` 命名与既有连字符风格一致（`backfill-report-sha1.py`、`library-bench.py`），无问题；但缺「无依赖、只用标准库」的约束 | 补一句「仅标准库 + 项目内模块，不新增依赖」 |
| P2-3 | §6.1 | 「无迁移」结论正确（纯派生量），但未说明为何不缓存，容易被后续实现者"优化"成写库 | 已保留理由并加粗「不要为性能把指标写进表」 |
| P2-4 | §3.4 | 「分位与复合指数展示 1 位小数」未说明 `pct` 的分辨率（1/120 ≈ 0.833）是否够 | 补「1/120 的最小步长决定 1 位小数已无信息损失」 |
| P2-5 | §8.6 A8 | 「≥9 条新增可选线」表述可再收紧为可断言形式 | 保留原判据，补「15 项目录中 `origin != 'market-signals/v1'` 的条目数 = 9」 |
| P2-6 | §10 | 待确认项 5 条均属产品口径，不影响本规格可实现性 | 保留，移交产品决策 |

---

## 0. 一句话结论

把工作台左侧 K 线图从「六条量价代理的单一副图」升级为**多视角指标体系**：15 条可同屏对比的统计线、3 个并列副图位、统一的分位刻度、以及一套与报告生成流程同源的多视角解读（callout + 全景表 + 走势图块）。图表看到的数字，报告里能逐项核对；报告写下的判断，图表里能找到对应的线。

---

## 1. 概述

用户要求「给项目左侧的 K 线图添加一些不同的技术指标的统计线图，比如恐慌指数统计 / 情绪指数 / 等等，至少 5 种」，并且「Agent 生成投研报告的时候，也要生成对应的部分的内容」。也就是说，这不是一个纯前端图表需求，而是一个**跨三层的口径需求**：同一条指标，图表要画得出来、读数要说得清楚、报告要引得动、事后要能离线复算。

现状并不空白。仓库里已经有一版实现：`api/app/services/market_signals.py`（`VERSION = "market-signals/v1"`）定义了六个标的自身的量价代理（`downside20 / psy12 / drawdown60 / cmf20 / relativeVolume20 / efficiency10`），经 `chart_history._compute_period_data` 挂在 `ChartDetailsOut.marketSignals` 上返回，前端 `web/lib/marketSignals.ts` 与 `web/components/chart/MarketSignalSeries.ts` 负责渲染，报告侧由 `api/app/services/report_market_signals.py::assemble_market_signals` 拼装一段 callout 与一张六行表。这条链路是通的，但只做到了「一个指标、一个副图位、一段文字」，离用户说的「从多个角度去了解分析标的」还差三件事：

1. **视角不够**。六条线都是原始量价的一阶统计量，没有归一到统一刻度的复合指数（恐慌 / 情绪），没有历史分位（当前读数在最近半年里算高还是低），没有波动率状态、区间位置、趋势强度、尾部风险、量价背离这些真正回答「现在处于什么状态」的视角。
2. **不能并看**。`ChartPreferences.oscillator` 是单一枚举，一次只能看一条副图。要判断「恐慌抬升但情绪没塌」这种组合状态，用户只能反复切换，靠记忆比对。
3. **报告没跟上**。`research_task.md.j2` 里只有一句 `{% if has_market_signals %}` 指令，产出一段 `insight` callout；没有全景读数表、没有走势图块、没有分位解释，也没有「哪些视角互相印证、哪些互相矛盾」的结构化要求。用户要的「对应部分的内容」基本没落地。

本设计在**不破坏既有 v1 契约**的前提下做增量：新增 `indicator-studio/v1` 扩展对象，**十五项**指标目录（六项复用 + 五项新原始序列 + 六项复合与分位，其中 `ret20` / `tailLoss25` 只作原料、不进目录，故对外恰为 15 条序列）、复合指数定义、分位口径、多副图交互、报告拼装器与验收判据全部写死到可以逐行实现的程度。所有指标仍只依赖**已排序的 OHLCV 历史**，不引入期权、舆情或资金流供应商——对 A 股 / 港股 / 美股三地都可离线复算，这是当前项目「示例模式也能完整演示」的底线。

> 命名口径说明：VIX 是 SPX 期权隐含波动率，本项目没有期权数据，因此**不使用「VIX」字样**，统一称「恐慌指数（标的量价代理）」，并在图例、读数、报告表注里明确标注「代理」二字，避免给出不实的信息层级。

---

## 2. 现状事实与差距清单

以下均来自当前仓库代码，是实现时必须尊重的既成事实。

| 位置 | 现状 | 本设计的影响 |
| --- | --- | --- |
| `api/app/services/market_signals.py` | `SignalDefinition(label, unit, required)` + `SIGNALS` 六项 + `compute_market_signals(rows)` + `format_signal(key, value)` + `build_market_snapshot(rows, source, market)`；窗口不足返回 `None`，每窗独立求和以保证追加历史与末段加载结果一致 | 新模块复用其纯函数风格与 `None` 语义，不修改其输出 |
| `api/app/services/chart_indicators.py` | `chart_rsi(closes, period)`、`kdj(rows)`、`compute_chart_indicator_bundle(rows)` 产出 19 列 `IndicatorsOut` | 新指标**不改**这 19 列；ADX 等新序列走独立扩展对象 |
| `api/app/services/chart_history.py` | `CALCULATION_DAYS` 约十年预热、`_periods` 做日/周/月聚合与首残桶排除、`_chart_details` 组装 `ChartDetailsOut`、`load_chart_bars` 单入口 + 写前校验 | 新序列必须在同一份 `rows[excluded:]` 上计算，下标与既有 19 列严格对齐 |
| `api/app/schemas/bars.py` | `MarketSignalSeriesOut` / `MarketSignalsOut` / `ChartDetailsOut.check_signal_alignment` 已有长度与首残桶断言 | 新增 `IndicatorStudioOut` 与 `check_studio_alignment`，与前者并列 |
| `web/lib/types.ts` | `MarketSignalKey` 联合类型、`marketSignals?: MarketSignals \| null` | 新增 `StudioKey` 与 `indicatorStudio?`，旧字段原样保留 |
| `web/lib/chartDataset.ts` | `INDICATOR_KEYS`、`ChartContractError`、`validateMarketSignals(chart, count)`、`buildChartDataset` | 新增 `validateIndicatorStudio`，破损即抛 `ChartContractError`，禁止把错位数据画成线 |
| `web/lib/chartPreferences.ts` | `ChartPreferences` 的 `version: 2`，`oscillator` 为单值枚举，`STORAGE_KEY` 持久化 | 升级为 `version: 3` 的 `panels` 三槽位，旧值无损迁移 |
| `web/components/chart/PricePanel.tsx` | `hasMarketSignals` 探测能力，旧服务时把 `oscillator` 回退为 `macd` | 改为按槽位探测，缺扩展时禁用而非静默清空 |
| `api/app/services/report_market_signals.py` | `TITLE/CAPTION/FALLBACK/COLUMNS/REASONS`、`assemble_market_signals(doc, snapshot, repairs) -> bool`、`bind_market_source`、`model_evidence_document` | 新拼装器沿用同一套「保留块 + 幂等替换 + `degraded`」范式，不与之竞争标题 |
| `api/app/services/report_evidence/stage.py` | **执行顺序是** `model_evidence_document`(L124) → `_assemble`→`assemble_market_signals`(L86) → `bind_and_clamp_sources`→`bind_market_source`(L48)；入口闸门为 `if not (has_signals or has_depth): return`(L122) | 新拼装器插在 `assemble_market_signals` 之后、来源绑定之前；闸门并入 `has_studio`（见评审 P0-5） |
| `api/app/services/report_evidence/sections.py` | `SECTION_TITLES` 固定 5/8/12 章，`ensure_sections` 按 `depth_level` 补齐 | 新内容**不新开章节**，注入既有 `thesis`（核心逻辑），避免破坏章节判据 |
| `api/app/agent/prompts/research_task.md.j2` | L69-72 只有 `has_market_signals` 一段指令 | 并列增加 `has_indicator_studio` 段，措辞与前者同构 |

**差距结论**：①无复合指数；②无历史分位刻度；③单副图位；④无并列对比与差值带；⑤报告只有一段 callout；⑥无 mock 与工作流节点对齐；⑦无离线复算夹具与契约样例。

---

## 3. 指标目录与精确定义

统一记号：下标从 0 起，`t` 为当期；`C/H/L/V` 为收盘、最高、最低、成交量；闭区间含两端；`r[i] = 100 × (C[i]/C[i-1] − 1)`（百分数）。

### 3.1 复用（既有六项，定义不变）

`downside20`、`psy12`、`drawdown60`、`cmf20`、`relativeVolume20`、`efficiency10` 完全沿用 `market_signals.py` 的公式与首个可用位置（由其 `SIGNALS[*].required` 减一得：20 / 12 / 59 / 19 / 20 / 10）。本设计**不重新定义**它们，只在新的目录里以 `origin: "market-signals/v1"` 引用，保证图表两处读数一致。

> **显示文本必须同源（P1-5）**：这六项的显示字符串一律调用既有 `format_signal(key, value)`，不得另写格式化函数。`format_signal` 对 `unit == "ratio"` 用 3 位小数、其余用 2 位，并已处理负零。若新目录改用统一的 1 位小数，同一指标会在 `chart.marketSignals` 与 `chart.indicatorStudio` 两处显示不同数字，直接违反 R9；因此只有下面 9 条新键走 `format_studio`（1 位小数）。

### 3.2 新增原始序列（5 条，其中 2 条仅作原料）

| 键与短名 | 公式与首个可用位置 | 取值域与含义 |
| --- | --- | --- |
| `rangePosition20` 区间位置 | `100 × (C[t] − min(L[t−19..t])) / (max(H[t−19..t]) − min(L[t−19..t]))`，首个位置 19 | `[0,100]`。区间跨度为 0 时取 50（不许除零）。回答「收盘落在近期高低区间的哪一档」。 |
| `atrPercent20` 波动率 | `TR[i] = max(H[i]−L[i], \|H[i]−C[i−1]\|, \|L[i]−C[i−1]\|)`；`atr = mean(TR[t−19..t])`；`atrPercent20 = 100 × atr / C[t]`，首个位置 20 | `[0,+∞)`。单位 %。与价格同尺度可比，是波动率分位的原料。 |
| `adx14` 趋势强度 | 见下方「Wilder 冻结口径」。首个位置 **27** | `[0,100]`。回答「这波是趋势还是震荡」，与 `efficiency10`（更短、更锐）互补。 |
| `ret20` 区间收益 | `100 × (C[t]/C[t−20] − 1)`，首个位置 20 | 有符号 %。**仅作原料**（背离与复合），不进对外目录、不单独成副图。 |
| `tailLoss25` 尾部损失 | 取最近 25 个收益中的 5 个最负值，`mean(\|r\|)` 得 `tailAbs`；再除以同期 `mean(\|r\|)` 得 `tailRatio`，首个位置 25 | `[1,+∞)`。**仅作原料**，用于生成 `tailRisk25`。分母（同期平均绝对收益）为 0 或非有限 → 该根 `null`，不许除零。 |

**Wilder 冻结算子（P1-2，唯一实现）**：设输入序列 `x[0..]`、周期 `n = 14`。

```
sm(x)[i] = null                                 当 i < n
sm(x)[n] = sum(x[0..n-1])                       种子为前 n 项的简单和（非均值）
sm(x)[i] = sm(x)[i-1] − sm(x)[i-1]/n + x[i]     当 i > n
```

即 Wilder 的「先求和、后递推衰减」形式；种子用**和**而非均值，后续每步先减去 `1/n` 份额再加当期。由此：`+DM/−DM/TR` 首值在 14，`+DI/−DI` 首值在 14，`DX` 首值在 14，`ADX = sm(DX)[…]` 首值在 `14 + 13 = 27`，与「首个位置 27」自洽。`sm(TR) == 0` 时 `+DI/−DI` 记 `null`；`+DI + −DI == 0` 时 `DX` 记 0（而非 `null`，等价于「无趋势」）。

### 3.3 复合与分位（6 条对外线，全部 0–100 或 −100–100）

先定义经验分位（唯一实现，全部复合共用）。**这是本规格中分位口径的唯一真源，任何实现不得另立第二套**：

```
pct(x, series, t) =                     # 窗口恒为恰好 PERCENTILE_BARS = 120 根
    let lo = t − PERCENTILE_BARS + 1
    if lo < 0: return null
    let win = series[lo .. t]           # 恰好 120 个元素，元素可为 null
    let fin = [v ∈ win : v 是有限值]
    if len(fin) < ceil(0.8 × PERCENTILE_BARS): return null      # < 96 根 → 整项 null
    return 100 × count(v ∈ fin : v ≤ x) / len(fin)              # 分母 = 有限值个数
```

三条硬性约定（P0-4，v1 自相矛盾之处已在此统一）：

1. **窗口长度恒为 120 根**，不因 `null` 而伸缩；`t < 119` 直接 `null`。
2. **分母是窗内有限值个数 `len(fin)`**，不是常数 120。窗内 3 个 `null` 时 `len(fin) = 117`，结果按 117 计——这正是 §8.1 `test_pct_ignores_nulls_in_count` 要验的行为。
3. **容忍度门限**：`len(fin) < 96`（即有限值占比低于 80%）时整项 `null`，不做外插、不回填。该门限取整为 `ceil(0.8 × 120) = 96`。

由此可推导 `MIN_BARS`：最长原料链是 `drawdown60`（首值 59）+ 120 根窗 → 第 179 根起分位可用；再留 11 根缓冲得 `MIN_BARS = 190`（见 §3.4）。该推导写进代码注释，避免后续有人改窗长却漏改 `MIN_BARS`。

该定义无前视：全部数据在 `t` 及以前。`pct` 的 `x` 本身必须有限，否则返回 `null`。

| 键与短名 | 公式 | 取值域与参考线 |
| --- | --- | --- |
| `panicIndex` 恐慌指数 | `0.40×pct(downside20) + 0.30×pct(\|drawdown60\|) + 0.30×pct(atrPercent20)` | `[0,100]`，参考线 50。越高表示近期跌幅贡献、回撤深度与波动抬升同时偏极端。 |
| `sentimentIndex` 情绪指数 | `0.30×pct(psy12) + 0.25×pct(cmf20) + 0.25×pct(efficiency10) + 0.20×pct(relativeVolume20)` | `[0,100]`，参考线 50。越高表示上涨频率、收盘强度、趋势效率与量能同时偏强。 |
| `sentimentSpread` 情绪−恐慌 | `sentimentIndex − panicIndex` | `[−100,100]`，参考线 0。正值＝风险偏好占优；负值＝避险占优。这是「组合状态」的唯一数值出口。 |
| `volatilityPercentile` 波动率分位 | `pct(atrPercent20)` | `[0,100]`，参考线 80（高波动阈值）。回答「现在的波动在近半年算什么水位」。 |
| `tailRisk25` 尾部风险 | `pct(tailRatio)` | `[0,100]`，参考线 80。越高表示近期最差几根相对平均波动更极端。 |
| `divergence20` 量价背离 | `pct(ret20) − pct(cmf20)` | `[−100,100]`，参考线 0。`> +40` 为「价格强、资金弱」的顶背离候选，`< −40` 为底背离候选；符号只有相对意义。 |

**加权复合的缺项规则**：任一被加项为 `null` 时，该根复合值也为 `null`（不做权重再归一化）。理由：再归一化会让「只有一项可用」的日子产出一个看似完整的指数，比空值更危险。

**对外短名必须零阿拉伯数字（P0-3）**：目录项同时携带 `label`（完整显示名，可含窗口，如「尾部风险（25 根）」）与 `short`（对外短名）。`short` 一律不含 `0-9`：恐慌指数、情绪指数、情绪恐慌差、波动率分位、尾部风险、量价背离、区间位置、趋势强度、波动率、下行压力、上涨占比、距近期高点、量价压力、相对成交量、趋势效率。报告正文的「点名 ≥ 2 项指标」与数字门禁都基于 `short` / `label` 去括号后的结果，若名字自带数字，`_valid_analysis` 的 `re.search(r"\d", body)` 必然命中，报告会永久落到 `degraded`。

复合权重是**冻结常量**（`STUDIO_WEIGHTS_VERSION = "indicator-studio/v1"`），并在响应里回显，任何调整必须升版本号，禁止在线自适应。

### 3.4 空值、预热与舍入约定

- **预热总需求**：`MIN_BARS = 190`，由 §3.3 推导而来（`drawdown60` 首值 59 + 窗 120 → 179，再留 11 根缓冲到 190）。实现里必须写成 `MIN_BARS = DRAWDOWN_FIRST + PERCENTILE_BARS + 11` 这类可推导表达式，不得硬写魔数。`len(rows) < 190` 时复合线全部为 `null`，原始线按各自首个位置照常给出——不允许一条线缺数据就整体空白。
- **单项失败隔离**：任一原料在某根为非有限（含除零、溢出），仅该项当根为 `null`，其余正常。`pct` 遇到 `null` 按 §3.3 的「分母 = 有限值个数」处理，只要有限值 ≥ 96 就照算，不把整窗作废。
- **非法输入**：负量、`H < L`、非有限原始价 → 沿用 `series_validation` 的既有无效行情错误路径，不在指标层静默修补。
- **不年化、不缩放**：所有 % 就是单周期 %，与 v1 口径一致。
- **舍入**：后端一律输出**原始有限浮点数**，内部不累积显示舍入误差。显示层用十进制最近舍入、中点远离零、负零显示为 0（与 `format_signal` 一致）。精度分层：复用六项走 `format_signal`（`ratio` 3 位 / 其余 2 位）；9 条新键走 `format_studio`（**1 位小数**）。`pct` 的最小步长为 `1/120 ≈ 0.83`，所以 1 位小数已无信息损失。


---

## 4. 技术设计

### 4.1 一条计算真源，三个消费方

新增纯函数模块 `api/app/services/indicator_studio.py`：

```python
VERSION = "indicator-studio/v1"
PERCENTILE_BARS = 120                    # §3.3 的分位窗，唯一真源
PERCENTILE_MIN_FINITE = ceil(0.8 * PERCENTILE_BARS)   # = 96，占比门限
DRAWDOWN_FIRST = 59                      # drawdown60 的首个可用位置
MIN_BARS = DRAWDOWN_FIRST + PERCENTILE_BARS + 11      # = 190，含 11 根缓冲
STUDIO_SOURCE_ID = "S15"                 # 报告来源 id，见 §4.4 与评审记录 P0-1
STUDIO: dict[str, StudioDefinition]      # 15 项目录，顺序即展示顺序
compute_indicator_studio(rows: list[BarRow]) -> dict[str, list[float | None]]
     # 返回 15 条与输入等长的序列，末项即当期
studio_observations(rows, source, market) -> dict[str, Any]
     # 冻结当期/上一期 + 分位 + reason，供报告快照
format_studio(key, value) -> str | None  # 9 条新键：1 位小数；复用六项走 format_signal
```

- 只接受已排序、已规范化的 `BarRow` 列表，不加载数据、不读写缓存、不联网。
- 与 `market_signals.py` 的关系：**组合而非继承**。`compute_indicator_studio` 内部调用 `compute_market_signals(rows)` 取六条原料，自己算另外七条（`rangePosition20` / `atrPercent20` / `adx14` / `ret20` / `tailLoss25` + 由其派生的复合），避免两处公式漂移。复用六项的序列**直接取自** `compute_market_signals` 的返回，不再重算、不再重排。
- **`MIN_BARS` 必须写成可推导表达式**（上例），不得硬写 `190` 魔数；改窗长或改原料时必须同步，因为 §3.3 的分位可用位置由它推导。
- 复杂度：`pct` 的朴素实现是 O(w) 每根，总 O(n·w·13)；`n ≤ 4000`、`w = 120` 时上界约 600 万次比较，实测远低于 50 ms，**不引入前缀和／单调队列等复杂度**——可读性与「每窗独立计数」的可复算性更重要（与 `_trailing_sum` 的取径一致）。
- 内存：15 条等长 `list[float | None]`，4000 根 ≈ 15×4000×(8B + 指针)，可忽略。

### 4.2 图表入口（`profile=chart`）

**先纠正一处 v1 的对齐口径（P1-6）**：`_compute_period_data` 实际拿到的是**全量十年日线**经 `_periods` 聚合后的完整桶序列（`rows`），随后 `completed = rows[excluded:]` 才是计算输入；按 `range` 的可见裁切发生在 `_response` 的 `indices`，**不在计算阶段**。`check_signal_alignment` 断言的 `self.stats` 是裁切后的可见行。因此新序列必须走与 `signals` 完全相同的两段路径，才能与 `stats` 对齐：

1. 在 `completed`（`rows[excluded:]`）上调 `compute_indicator_studio`，得到与 `completed` 等长的 15 条序列。
2. 若 `excluded == 1`，向每条序列 `insert(0, None)` 补首残桶，与既有 `bundle` / `signals` 的补空写法**逐字同构**。
3. 在 `_response` 里用**同一个 `indices`** 切片（`selected_studio = {k: [v[i] for i in indices] ...}`），与 `selected_signals`、`IndicatorsOut` 的 19 列保持同源同长。
4. 组装 `IndicatorStudioOut`，挂到 `ChartDetailsOut.indicatorStudio`。
5. 交由 `check_studio_alignment` 断言：长度等于 `self.stats`、首残桶（`leadingPartial` 行）全空、`len(completed) < MIN_BARS` 时 6 条复合线全空。断言位置与既有 `check_signal_alignment` 一致（`ChartDetailsOut` 的 `model_validator(mode="after")`）。
6. `write_history` 在 `load_chart_bars` 末尾、`_response` 之后执行——**先验后写**天然成立，坏响应在 `_response` 构造时即抛错，不会走到落缓存。

周线与月线：先按 `_periods` 聚合 OHLCV，再对聚合结果套用同一套公式。此时 `MIN_BARS = 190` 意味着周线需要约 3.7 年、月线约 16 年历史；不足时复合线为空并在读数区说明「需要 190 根，当前 N 根」，这是正确行为，不做跨周期拼接。

### 4.3 报告入口

`snapshot.build_snapshot` 已加载近三年日线（`_load_daily_history`）。取**最后 200 根内存切片**（≥ `MIN_BARS`）调 `studio_observations`，写入 `snapshot["indicatorStudio"]`：

- 版本、来源、**`sourceId = "S15"`（不是 S3，见 §4.4）**、两期交易日、`timeframe="1d"`、`requestedAdjust="qfq"`、`effectiveAdjust`（复用 `effective_adjust`）。
- `observations`：15 项，每项 `key / label / short / unit / current / previous / percentile / reason / currentText / previousText`。
- `series`：仅三条（`panicIndex / sentimentIndex / sentimentSpread`）各 60 点，供报告图表块使用——**不保存完整序列**。
- `weights`：冻结权重表回显，供事后复核。
- `barsUsed`：实际参与计算的根数，供 UI 说明「需要 N 根」。

**体积上限由独立断言守（P0-6）**：`schema_budget` 只量 `schema.json` 与 `prompt+system+schema` 的字节数，**不会**约束 `snapshot.json`。因此本设计新增一条自己的断言，放在 `api/tests/test_report_indicator_studio.py`：`len(json.dumps(snapshot["indicatorStudio"])) ≤ 24 KB`。超限时的降级顺序是**先砍 `series`，再退化为纯 `observations`**，并记录 `repairs`；绝不为了塞下体积而删观测项。

**落盘口径不变（P1-1）**：`bars.csv` 现在写的是 `bundle.bars` 全量（近 3 年约 750 行），并非 61 行；提示词也明说「近 3 年」。本设计**不改这个口径**——只把末 200 根用于内存计算，`write_bars_csv` 的入参与列数保持现状。

`write_snapshot_files` 通过 `_has_indicator_studio(snapshot)` 计算模板标记并传给 `render_prompt`。

### 4.4 报告拼装管线（严格顺序，与 `stage.py` 实际控制流一致）

**v1 把这条管线画反了（P0-5），以下是代码里的真实时序**：

```
run_evidence_stage(doc, snapshot, repairs, schema, clamp_node, *, mock,
                   has_signals, has_depth, has_studio)          # ← 新增 has_studio
  result.scoring_doc = None if mock else model_evidence_document(doc)   # ① 评分副本先取
  _assemble(...)
      assemble_market_signals(doc, snapshot, repairs)              # ② 既有装配
      assemble_indicator_studio(doc, snapshot, repairs)            # ② 新增装配
      assemble_evidence / assemble_professional                    # ② 既有装配
  bind_and_clamp_sources(...)                                     # ③ 来源绑定（含 S2/S15）
      bind_market_source(...) / bind_studio_source(...)
      clamp_node(sources) / _clamp_sections(...)                   # ④ 裁切
```

要点：

- **评分副本在装配之前取**。这是既有契约：`model_evidence_document` 会剔除系统块（`_automatic_block` 视图），让评分只看模型自己写的内容。新块天然不进评分，**不需要、也不允许**改 `model_evidence_document` 去认识 studio 块——否则会和 `report_market_signals._automatic_block` 竞争，产生第二份「什么算系统块」的定义。
- **入口闸门必须加 `has_studio`**。现状是 `if not (has_signals or has_depth): return result`，且 `has_signals` / `has_depth` 由 `report_validator` 的**两处调用点**分别计算（`validate_doc` 与另一处 replay/校验路径）。只改 `stage.py` 而不贯通这两处，`assemble_indicator_studio` 永不执行——这是 v1 最隐蔽的死代码风险。
- **签名扩展**：`run_evidence_stage` 与 `bind_and_clamp_sources` 各加一个仅关键字参数 `has_studio`，默认 `False`，保证既有调用点与测试不破。
- **异常类型契约（P1-7）**：`_assemble` 只捕获 `(KeyError, ValueError, TypeError)`。因此 `assemble_indicator_studio` / `bind_studio_source` **只允许抛这三类**；其余意外必须在拼装器内部收敛为 `degraded = True`。一次 studio 装配失败只能让三块缺失，绝不能让整份报告失败。

`assemble_indicator_studio(doc, snapshot, repairs)` 的职责，与既有拼装器同构但内容更宽：

1. **识别保留位**：`thesis` 节内标题精确等于「多视角指标」的 `insight` callout；表注（`caption`）以「指标全景｜」开头的 `table`；**`chart.title` 以「多视角指标走势｜」开头的 `chart`**（注意：是 `chart.title`，不是不存在的「图注」字段，见第 4 点）。
2. **幂等替换**：先删全部保留位候选（含模型重复产出的多份），再按 **callout → chart → table** 固定顺序插入（先读结论、再看形态、最后核对数字）。
3. **callout 规则**：直接复用 `report_market_signals._valid_analysis` 的**同一组判据**（P1-8）——`set(block) == {type, tone, title, text}`、`tone == "insight"`、`len(text) ≤ 400`、以 `[S15]` 结尾、正文无阿拉伯数字、点名的指标数 ≥ `min(2, len(available))`；`available` 只取 `current is not None` 的项，名字比对用 `short`（去括号后的短名，已保证零数字）。
4. **chart 块（按真实 schema，P0-2）**：

   ```python
   {
     "type": "chart",
     "chart": {
       "kind": "line",
       "title": "多视角指标走势｜恐慌指数 · 情绪指数 · 情绪恐慌差",   # ≤120 字
       "xAxis": {"type": "category", "labels": [交易日字符串 …]},   # ≤200 项
       "series": [{"name": "恐慌指数", "data": [...]}, …],           # 1–6 条，每条 ≤200 点
       "unit": "分位",                                             # ≤16 字
       "note": "近 60 个交易日，日线，实际复权 qfq，来源 <source> [S15]",  # ≤300 字
     },
   }
   ```

   `ChartBlock` 只有 `{type, chart}`；`ChartPayload` 只有 `{kind, title, xAxis, series, unit, note, variant}`——**没有 `chartType`，也没有 `caption`**，且 `extra="forbid"`。缺值写 `null`（`ChartSeries.data` 允许 `float | None`）。
5. **table 块**：15 行 × 4 列（`指标 / 当期 / 上一期 / 分位`），`columns` 1–10 项、`rows` 1–80 行（15 行合法），行值逐项取 `currentText / previousText / percentile`，`caption` ≤ 200 字且以「指标全景｜」开头，行值与表注均带 `[S15]`。
6. **缺值与降级三态**：
   - 全部 15 项 `current` 皆空 → `warn` callout「本次行情不足以计算多视角指标」+ 一张说明表，`analysisFallback = false`（不是模型的问题，不并入 `degraded`）。
   - 有可用项但模型漏写／不合规 → 保留事实表，规则补写 `warn`「自动汇总；本次未获得完整的模型解读」并列出升/降/持平项，`analysisFallback = true` → 并入既有 `degraded` 分支。
   - 正常 → `insight` callout，`analysisFallback = false`。
7. **S15 来源（P0-1）**：`sourceId` 用 **`S15`**，不是 `S3`。理由：`S3` 已被 `_build_sources` 固定给「财务摘要」，`S4`/`S5…S14` 已被技术包与资讯占用。`bind_studio_source` 以冻结快照构造唯一 `S15` 写入 `doc.sources`；满额时优先腾出无引用条目并 `repairs.append`；无空位且全被引用时抛 `ValueError` 走既有结构错误路径，绝不制造悬空引用。`bind_market_source::_free_source_slots` 的保护集合需并入 `S15`，否则 S15 可能被当成「未引用来源」摘掉。

**插入偏移复用既有规则（P1-10）**：三条块插在 `thesis` 开头；若首块是「示例模式」警示 `callout(warn)`，插到它**之后**——直接复用 `assemble_market_signals` 已用的那个 `offset` 判据（首块 `type == "callout"` 且 `tone == "warn"` 且标题为示例警示），不要另写一套。插完再让既有 `clamp_node` 处理每节 40 块上限。

### 4.5 前端多副图

- **槽位模型**：`ChartPreferences.panels: [PanelKey | null, PanelKey | null, PanelKey | null]`，最多 3 个并列副图，高度比 3:2:2（首个为主副图）。空槽位不占高度。
- **选择器**：`ChartSettings` 由单选组改为「三槽位 + 分组列表」。分组固定为「风险与情绪」（`panicIndex / sentimentIndex / sentimentSpread / volatilityPercentile / tailRisk25 / downside20 / drawdown60`）、「量价与趋势」（`cmf20 / relativeVolume20 / efficiency10 / adx14 / rangePosition20 / divergence20`）、「经典振荡」（`macd / rsi14 / kdjK`）。每行显示名称、窗口、一句含义、以及「当前读数 + 分位」的迷你条。
- **渲染**：所有线统一走 `MarketSignalSeries` 同族的自定义 series（4.2 的原生折线会跨空点连连），按 `time` 的连续性分段画 path，孤点画点。每个槽位**最多一个** series + 一组参考线，切换/销毁时显式移除，杜绝图层泄漏。
- **轴域**：0–100 类固定 `[0,100]`；`sentimentSpread` / `divergence20` 固定 `[−100,100]`；`rangePosition20` 固定 `[0,100]`；`volatilityPercentile` / `tailRisk25` 固定 `[0,100]`；`adx14` 固定 `[0,100]`。固定轴是本设计的核心体验决策——**线的高低要能横向比较**，不能让每根线自己缩放到满屏。
- **参考线**：`panicIndex`/`sentimentIndex` 画 50；`sentimentSpread`/`divergence20` 画 0；`volatilityPercentile`/`tailRisk25` 画 80；`adx14` 画 25 与 50。细虚线，颜色取主题对比色。
- **读数联动**：十字线、`ChartReadout`、`ChartDataTable` 共用 `ChartDataset` 下标；读数区新增「分位条」（0–100 横条 + 当期刻线），这是「从多个角度理解」最直接的可视化。
- **旧服务降级**：`indicatorStudio` 缺失 → 禁用新槽位选项并提示「当前行情服务未提供多视角指标」，保留 `oscillator` 旧路径可用；有对象但格式破损 → 抛 `ChartContractError` 走重试 UI。
- **偏好迁移（P1-4，必须显式读旧键）**：现行键是 `aragon.chart.v2`，且 `oscillator` 还允许
  `atr`（既非 `StudioKey` 也无对应线）；而 `loadChartPreferences` 在 `version != 2` 时
  **直接 `return defaults()`，不会去读旧版本的键**。因此迁移必须写在读取路径里，不能只承诺「升版本」：

  ```
  STORAGE_KEY_V3 = 'aragon.chart.v3'
  STORAGE_KEY_V2 = 'aragon.chart.v2'          # 迁移源，只读一次
  LEGACY_KEY_V1  = 'aragon.indicators.v1'     # 更旧的布尔开关，保留既有迁移链

  load():
    1. 读 v3：version === 3 → 走校验
    2. 读 v2：version === 2 → migrateV2ToV3() → 写回 v3 → 返回（不回删 v2，留作回滚）
    3. 读 v1 布尔开关 → 既有迁移链 → 产出 v3
    4. 全空 / 损坏 → defaults()
  ```

  `migrateV2ToV3` 的完整映射（旧 `oscillator` 单值 → `panels[0]`，其余槽位 `null`）：

  | v2 `oscillator` | v3 `panels` | 说明 |
  | --- | --- | --- |
  | `macd` / `rsi` / `kdj` | `['macd' \| 'rsi14' \| 'kdjK', null, null]` | 经典振荡三件，改名为新键 |
  | `atr` | `[null, null, null]` | 新目录无 ATR 线（`atrPercent20` 是**波动率百分比**，语义不同），**不硬凑**，回落空槽 |
  | `none` | `[null, null, null]` | 原本就没开副图 |
  | 六项 `MarketSignalKey` | `[<同名>, null, null]` | 键名不变，无损 |

  `oscillator` 字段在 v3 中**保留为 `panels[0]` 的派生只读值**（`rsi14`→`rsi`、`kdjK`→`kdj`
  反向映射；`panels[0]` 为 `null` 时写 `'none'`）。理由：`PricePanel` 的旧降级分支与既有 web
  测试都读这个字段，删掉会连带打挂既有用例——这是「向后兼容优先于字段整洁」的刻意取舍，
  需在代码注释里写明理由。
- **读取白名单**：`panels` 每项必须命中 `PANEL_KEYS`，否则该项置 `null`（不整份回落）；
  `panels` 长度恒为 3，超长截断、缺失补 `null`。

### 4.6 顺序图（生成一次报告）

```
browser ──POST /runs──▶ runs router ──▶ run_manager
                                         │ stage: snapshot
                                         ├─ build_snapshot() ──▶ snapshot["indicatorStudio"]
                                         │      （15 项观测 + 3×60 点序列 + weights）
                                         │ stage: prompt
                                         ├─ write_snapshot_files() ──▶ 模板标记 has_indicator_studio
                                         ├─ render_prompt() ──▶ research_task.md.j2（studio_source_id 变量）
                                         │ stage: agent
                                         ├─ aragon exec …（模型只写定性解读，不写数字，结尾 [S15]）
                                         │ stage: evidence（validate_doc → run_evidence_stage）
                                         ├─ ① scoring_doc = model_evidence_document(doc)
                                         │      先取评分副本（既有契约，决定新块不进评分）
                                         ├─ ② assemble_market_signals / assemble_indicator_studio
                                         ├─ ③ bind_and_clamp_sources → bind_market_source / bind_studio_source
                                         ├─ ④ clamp_node（sources 与各节 blocks）
                                         └─ 持久化 ReportDoc
browser ◀──SSE 进度──┘
```

顺序图的三个要点必须与 §4.4 逐字一致：**评分副本先取**、**装配在绑定之前**、**绑定在裁切之前**。
v1 把 ① 画在最后、③ 画在最前，属明确错误。
browser ──POST /runs──▶ runs router ──▶ run_manager
                                          │ stage: snapshot
                                          ├─ build_snapshot() ──▶ snapshot["indicatorStudio"]（15 项观测 + 3×60 点）
                                          │ stage: prompt
                                          ├─ write_snapshot_files() ──▶ 模板标记 has_indicator_studio
                                          ├─ render_prompt() ──▶ research_task.md.j2
                                          │ stage: agent
                                          ├─ aragon exec …（模型只写定性解读，不写数字）
                                          │ stage: evidence
                                          ├─ bind_studio_source() → assemble_indicator_studio()
                                          └─ validate_doc() → 持久化 ReportDoc
browser ◀──SSE 进度──┘
```

---

## 5. 接口设计

### 5.1 图表 REST（增量，向后兼容）

```
GET /api/v1/instruments/{instrument_id}/bars
    ?profile=chart&timeframe=1d|w1|m1&range=m1|m3|m6|y1|y3|y5&adjust=none|qfq|hfq&force=0|1
```

响应中与 `chart`、`indicators` 并列新增：

```text
chart.indicatorStudio
  version        = "indicator-studio/v1"
  weightsVersion = "indicator-studio/v1"
  definitions    : Array<{ key, label, short, unit, group, min, max, reference, origin, needed }>
                   # short = 对外短名，保证不含任何阿拉伯数字（§3.3 P0-3）
  series.panicIndex           : Array<number|null>   # 长度 === bars.length
  series.sentimentIndex       : Array<number|null>
  series.sentimentSpread      : Array<number|null>
  series.volatilityPercentile : Array<number|null>
  series.tailRisk25           : Array<number|null>
  series.divergence20         : Array<number|null>
  series.rangePosition20      : Array<number|null>
  series.adx14                : Array<number|null>
  series.atrPercent20         : Array<number|null>
  series.downside20 / psy12 / drawdown60 / cmf20 / relativeVolume20 / efficiency10
                              : Array<number|null>   # 与 chart.marketSignals 同值，供统一目录消费
```

- 15 条序列全部随行情一次返回；切换副图**不额外发请求**。
- 空行情 → 15 个空数组；缺扩展 → 字段整体缺省（旧服务）。
- 类型校验：拒绝布尔与 `NaN`/`Infinity`；0–100 类允许 1e−12 边界浮点误差；`atrPercent20` 只校验非负。
- 首残桶必须全 `null`，由 `check_studio_alignment` 断言。

错误：沿用既有 `ChartContractError`（前端）与既有行情错误码（后端），**不新增错误码**——本扩展是纯派生数据，没有独立的失败模式。

### 5.2 报告快照（`snapshot.json` 增量）

```text
indicatorStudio
  version, weightsVersion, source, sourceId="S15"          # 不是 S3，见 §4.4 第 7 点
  sessionDate, previousSessionDate            # 交易所本地日期
  timeframe="1d", requestedAdjust="qfq", effectiveAdjust
  barsUsed                                     # 实际参与计算的根数
  weights: { panicIndex: [...], sentimentIndex: [...], sentimentSpread: [...] }
  observations: { <key>: { label, short, unit, current, previous, percentile,
                           currentText, previousText, reason } }
  series: { panicIndex: [{t, v}...60], sentimentIndex: [...], sentimentSpread: [...] }

体积上限：整个 indicatorStudio 对象序列化 ≤ 24 KB，由
api/tests/test_report_indicator_studio.py 内自设断言守护——schema_budget 只量
schema.json 与 prompt+system+schema 的字节数，不覆盖 snapshot.json（P0-6）。
超限降级顺序：先砍 series，再退化为纯 observations，并记录 repairs。
```

`reason ∈ no_bars | short_history | undefined_input | null`，优先级同上，只描述 `current`。显示字符串在快照内一次性生成（含单位），供表格复制与数字核对，避免前端二次舍入。

### 5.3 导出

- **CSV**：在既有列后追加 9 个新键的原值 + `studioVersion`；`null` 留空；不改变既有列顺序。
- **PNG**：副图标题附中文短名与单位，继承来源与合成水印。
- **HTML / Markdown**：直接读存储的 callout / chart / table，打开旧报告不请求新行情。

### 5.4 CLI / 内部

无新增命令行。复算走 `scripts/` 既有 Python 运维脚本模式（新增 `recompute-studio.py`，读 `bars.csv` 末 200 行复算两期，用于线下核对）。

---

## 6. 数据模型

### 6.1 数据库

**无 Alembic 迁移**。所有指标是行情行的纯派生量：图表侧随请求即时计算，报告侧冻结进 `snapshot.json`（工作区文件）与既有 `ReportDoc` 内容块。不新增表、不新增列、不写指标缓存——与 v1 决策一致，理由是避免「缓存与行情代际不一致」这一类最难排查的线上问题。

### 6.2 内存形状（TypeScript 镜像）

```ts
export type StudioKey =
  | 'panicIndex' | 'sentimentIndex' | 'sentimentSpread'
  | 'volatilityPercentile' | 'tailRisk25' | 'divergence20'
  | 'rangePosition20' | 'adx14' | 'atrPercent20'
  | 'downside20' | 'psy12' | 'drawdown60'
  | 'cmf20' | 'relativeVolume20' | 'efficiency10';

export interface StudioDefinition {
  key: StudioKey;
  label: string;   // 完整显示名，可含窗口数字，如「尾部风险（25 根）」
  short: string;   // 对外短名，保证不含 0-9；报告 callout 与数字门禁都用它
  unit: '%' | '倍' | '';
  group: '风险与情绪' | '量价与趋势'; min: number; max: number;
  reference?: number; origin: 'market-signals/v1' | 'indicator-studio/v1'; needed: number;
}

export interface IndicatorStudio {
  version: 'indicator-studio/v1'; weightsVersion: string;
  definitions: StudioDefinition[];
  series: Record<StudioKey, (number | null)[]>;
}
```

`ChartDataset.chart: ChartDetails` 增加 `indicatorStudio?: IndicatorStudio | null`；`chart.marketSignals` 保留（两处同值，前端可任选，但**目录只取 `indicatorStudio.definitions`**，避免两份漂移）。

### 6.3 契约与夹具

- `contracts/indicator-studio.fixture.json`：新增，含 15 键的顺序、`label`/`short`、单位、取值域、参考线、`needed`
  与三条金标序列（20 根合成行情）。**必须断言复用六项的 `currentText` 与
  `contracts/market-signals.fixture.json` 的同键值逐字相等**（P1-5 / R9）。
- `api/tests/fixtures/indicator_studio_gold.json`：新增，公式金标（含预热边界、全平、除零、
  `MIN_BARS-1`、`adx14` 首值 27、分位窗 117/120 有限值四个边界）。
- `contracts/chart-indicators.fixture.json`、`contracts/market-signals.fixture.json`：**不改**。

---

## 7. 文件与模块变更清单

| 文件 | 动作 | 意图 |
| --- | --- | --- |
| `api/app/services/indicator_studio.py` | 新增 | `VERSION` / `MIN_BARS` / `STUDIO` 目录 / `pct` / `compute_indicator_studio` / `studio_observations` / `format_studio` |
| `api/app/schemas/bars.py` | 修改 | 新增 `IndicatorStudioSeriesOut` / `IndicatorStudioOut` 与 `ChartDetailsOut.check_studio_alignment` |
| `api/app/services/chart_history.py` | 修改 | `_compute_period_data` 计算并补齐残桶；`_chart_details` 挂 `indicatorStudio` |
| `api/app/services/snapshot.py` | 修改 | 末 200 根算 `studio_observations`，写 `snapshot["indicatorStudio"]`，`_has_indicator_studio` 传模板标记 |
| `api/app/services/report_indicator_studio.py` | 新增 | `TITLE`/`CAPTION`/`CHART_TITLE`/`STUDIO_SOURCE_ID="S15"`、`bind_studio_source`、`assemble_indicator_studio`。**不新增 `model_studio_evidence_document`**——评分副本已在装配前取好（P0-5） |
| `api/app/services/report_evidence/stage.py` | 修改 | `_assemble` 内插入 `assemble_indicator_studio`；`bind_and_clamp_sources` 内插入 `bind_studio_source`；两函数各加仅关键字参数 `has_studio=False`；闸门改为三个开关的或 |
| `api/app/agent/prompts/research_task.md.j2` | 修改 | 增加 `has_indicator_studio` 段：定性解读、点名至少两项短名、不写数字、结尾引用 `[{{ studio_source_id }}]`（渲染值 S15，**不得写字面量 S3**） |
| `api/app/agent/mock_runner.py` | 修改 | 依冻结观测生成同形示例解读（点明当前升降，保留「示例」警示） |
| `api/app/services/report_validator.py` | 修改 | **贯通 `has_studio`**：`validate_doc` 与回放校验两处调用点都要计算并传入，否则拼装器永不执行（P0-5） |
| `api/app/services/workflow_builtin.py` | 修改 | 技术面节点 successCriteria 增加「引用多视角指标」；论点节点接收该观察 |
| `web/lib/types.ts` | 修改 | 镜像 `StudioKey` / `StudioDefinition` / `IndicatorStudio` |
| `web/lib/indicatorStudio.ts` | 新增 | 15 项目录（含复用六项）、分组、轴域、参考线、格式器、分位条刻度、`panelHeight` |
| `web/lib/chartDataset.ts` | 修改 | `validateIndicatorStudio` + `buildChartDataset` 映射 + `PANEL_KEYS` 白名单 |
| `web/lib/chartPreferences.ts` | 修改 | `version: 3`、`panels` 三槽位、v2 无损迁移、读取白名单 |
| `web/components/chart/IndicatorStudioPanel.tsx` | 新增 | 三副图位管理器：创建/替换/销毁 series 与参考线、轴域、联动 |
| `web/components/chart/ChartSettings.tsx` | 修改 | 槽位选择 + 分组列表 + 能力禁用与旧服务提示 |
| `web/components/chart/IndicatorToggles.tsx` | 修改 | 展示当前三槽位并可一键清空/恢复默认 |
| `web/components/chart/PricePanel.tsx` | 修改 | 按槽位探测能力、传递有效选择、导出副图标题、挂载面板 |
| `web/components/chart/ChartReadout.tsx` | 修改 | 增加「分位条」与多槽位读数行 |
| `web/components/chart/ChartDataTable.tsx` | 修改 | 追加 9 列（原值），表头可折叠 |
| `web/lib/chartExport.ts` | 修改 | CSV 追加列 + 版本号；PNG 副图标题 |
| `web/lib/chartPalette.ts` | 修改 | 三槽位配色（主/次/对比）与参考线色 |
| `contracts/indicator-studio.fixture.json` | 新增 | 跨端契约样例（15 项定义 + 3 条金标序列） |
| `api/tests/fixtures/indicator_studio_gold.json` | 新增 | 公式与边界金标 |
| `api/tests/test_indicator_studio.py` | 新增 | 公式、分位、空值、`MIN_BARS`、无前视 |
| `api/tests/test_chart_indicator_studio_api.py` | 新增 | `profile=chart` 契约、长度对齐、首残桶、周月线聚合 |
| `api/tests/test_report_indicator_studio.py` | 新增 | 拼装幂等、S15 绑定、降级三态、`clamp_node` 后顺序、snapshot 体积自设断言（≤24 KB） |
| `api/tests/test_prompt_indicator_studio.py` | 新增 | 模板标记渲染与缺省不渲染 |
| `web/tests/indicatorStudio.test.ts` | 新增 | 目录、格式器、轴域、分位、缺值原因 |
| `web/tests/chartPreferences.v3.test.ts` | 新增 | v2→v3 迁移、未知值回落、槽位上限 3 |
| `web/tests/IndicatorStudioPanel.test.tsx` | 新增 | 三槽位渲染、切换销毁、旧服务禁用 |
| `scripts/recompute-studio.py` | 新增 | 由 `bars.csv` 末 200 行离线复算两期；仅用标准库 + 项目内模块，不新增依赖 |
| `docs/plans/indicator-studio/acceptance.md` | 由验收节点产出 | 本规格只约定其存在与位置，不承诺内容（P2-1） |

---

## 8. 测试与验收

### 8.1 后端单测（`api/tests/`）

| 用例 | 断言 |
| --- | --- |
| `test_range_position_flat_span_is_neutral` | `H == L` 连续 20 根 → `rangePosition20 == 50`，不抛异常 |
| `test_pct_requires_full_window` | `t < PERCENTILE_BARS − 1`（第 118 根）→ `null`；第 119 根起有值 |
| `test_pct_ignores_nulls_in_count` | 窗内 120 根含 3 个 `null` → `len(fin) = 117`，分母按 117 计，结果与逐点手算一致 |
| `test_pct_below_finite_floor_is_null` | 窗内有限值 95 个（< 96）→ `null`；96 个 → 有值 |
| `test_panic_index_weights_sum_to_one` | 断言 `0.40+0.30+0.30 == 1.0`（浮点容差 1e−12），防止后续改权重未归一 |
| `test_composite_null_before_min_bars` | 189 根 → 6 条复合线全 `null`，9 条原始线按 `needed` 给出 |
| `test_no_lookahead` | 把末根之外的未来数据追加后再算，前 `n` 个值逐点相等 |
| `test_appending_history_matches_tail_load` | 全量计算末 200 项 == 仅载入末 200 根的计算结果（沿用 v1 的舍入一致性判据） |
| `test_adx14_first_valid_at_27` | 索引 26 为 `null`，27 为有限值 |
| `test_divergence_sign` | 构造「价涨、CMF 走弱」序列 → `divergence20 > 0` |
| `test_weekly_aggregation_uses_aggregated_bars` | 周线输入为聚合后的 OHLCV，公式在此之上套用 |
| `test_tail_ratio_flat_series_is_null` | 全零收益 → `tailRatio` 分母为 0 → 该根 `null`，不抛异常 |

金标分两段（**v1 用 20 根比 15 条序列是不可实现的**，复合线需要 `MIN_BARS`）：

- `indicator_studio_gold.json` 用固定 **240 根**合成行情，逐点比对 15 条序列的**末 60 个点**（容差 1e−9）；
- 同文件内附一段 **20 根**子夹具，只比对 9 条非复合序列（3 条新原始 + 6 条复用），用于快速定位公式错。

### 8.2 契约测试

- `profile=chart` 响应满足 `IndicatorStudioOut`；**15 条长度 == `len(chart.stats)`**（等价于 `len(bars)`，但断言锚点必须是 `stats`，因为它才是 `check_studio_alignment` 的比较对象）；首残桶全空；`version` 为字面量。
- 周线 / 月线 / 三种复权 × 六个区间：无 500、无长度错位。
- 空行情：15 个空数组。
- 移除 `indicatorStudio`（模拟旧服务）：响应仍通过旧契约校验。

### 8.3 报告测试

- **幂等**：同一 `(doc, snapshot)` 连跑两次，块数、块序与文本完全一致。
- **保留位识别**：标题「多视角指标」重复两次 → 只保留一条，记录修补，`status ≤ degraded`。
- **数字门禁**：callout 含阿拉伯数字 → 判为格式错误，保留表、补规则说明。
- **S15 绑定**：40 项来源满额且缺 S15 → 腾出无引用条目并记录；全被引用 → 抛 `ValueError` 走结构错误路径，不产生悬空引用；`S3`（财务摘要）**保持不被 studio 触碰**。
- **三态**：全缺 → `warn` 且 `analysisFallback=false`；有数据但模型漏写 → `warn` 且 `true`；正常 → `insight` 且 `false`。
- **图表块**：`chart.kind == "line"`、`chart.title` 以「多视角指标走势｜」开头、3 条序列、每条 60 点、缺值为 `null`、`chart.note` 以 `[S15]` 结尾；**整块能通过 `ChartBlock` 校验**（`extra="forbid"`，多一个字段即失败）。
- **mock 一致**：`AGENT_MODE=mock` 生成的报告含同形三块，顶部示例警示不丢。

### 8.4 前端测试（`web/tests/`）

- 目录 15 项键序稳定；`formatStudio` 的 % / 倍 / 无量纲精度（1 位小数）与负零。
- 轴域：固定轴不被数据撑开；参考线位置正确。
- 三槽位：切换只替换对应槽位 series；清空槽位不残留图层（`seriesCount` 归零）。
- 旧服务：`indicatorStudio` 缺省 → 新选项禁用 + 提示文案，`oscillator` 旧路径可继续用。
- 破损：长度错位 → `ChartContractError`，不渲染。
- 偏好：v2 `{oscillator:'psy12'}` → v3 `panels:['psy12',null,null]`；非法值回落 `macd`。

### 8.5 门禁与人工验收

```text
npm run test:api      # pytest 用例数不得低于改动前（CLAUDE.md 判据）
npm run test:web      # vitest 全绿
npm run typecheck     # tsc --noEmit 干净
npm run lint          # eslint 干净
node api 侧的 ruff check 干净
npm run ci            # 完整门禁（含 check-bundle 首屏预算）
```

人工核对（截图入 `docs/plans/indicator-studio/screenshots/`）：

- A1 任一标的默认视图显示主副图（MACD），可再挂两个副图，三条线与主图同一十字线联动。
- A2 恐慌指数 + 情绪指数 + 差值带同屏时，三者的轴都是固定 0–100 / −100–100，读数区显示分位条。
- A3 选到预热不足处显示「需要 190 根，当前 N 根」，中间空点保留竖线而不吸附邻近点。
- A4 报告 `thesis` 内依次出现「多视角指标」callout、走势图块、「指标全景｜」表；表中数字与图表读数一致（同标的、同日、同复权）。
- A5 打开 3 天前生成的旧报告，数字不随今日行情变化（冻结快照）。
- A6 `AGENT_MODE=mock` 下全流程可演示，三处「示例」标注齐全。
- A7 窄屏（375×667）副图不挤压、单位不换行。

### 8.6 可量化判据

| 编号 | 判据 |
| --- | --- |
| A8 | 目录中 `origin != 'market-signals/v1'` 的条目数 **恰好为 9**（3 条新原始 + 6 条复合），加上 6 条复用共 15 条；满足「至少 5 种」且有余量。可机器断言 |
| A9 | 单标的 `profile=chart` 端到端 P95 ≤ 80 ms（4000 根、15 条线）。**仓库当前没有压测脚本**（`scripts/` 下只有 ci/dev/pytest/seed 等），故本判据先作参考基线：在验收节点新增测量脚本，产物按 `docs/plans/professional-kline-workbench/chart-performance-*.json` 同格式落盘；脚本补齐前不作门禁 |
| A10 | 报告块数增量 ≤ 3；`snapshot["indicatorStudio"]` 序列化 ≤ 24 KB，由 `test_report_indicator_studio.py` 内的**自设断言**守护（`schema_budget` 不覆盖 snapshot，见 P0-6） |
| A11 | 首屏 JS 预算不超 `web/scripts/check-bundle.mjs` 现有阈值（新面板必须动态导入） |
| A12 | 新增 pytest ≥ 30 个、vitest ≥ 18 个，且总数不低于改动前 |

---

## 9. 风险与缓解

| 编号 | 风险 | 影响 | 缓解 |
| --- | --- | --- | --- |
| R1 | 复合权重被读成「科学结论」 | 用户过度解读指数的绝对水位 | 只称「代理」；正文明说权重固定且非最优估计；参考线只作水位提示；分位与原始线同时可见 |
| R2 | 分位窗 120 对短历史标的全空 | 新股 / 次新股看到空白 | 分区降级：原始线照常显示，复合线说明「需要 190 根，当前 N 根」，UI 不报错 |
| R3 | 单副图位改三槽位是一次真实重构 | 图表回归风险高 | 保留 `oscillator` 旧路径；新面板动态导入；三槽位默认只开一个；`ChartContractError` 兜底 |
| R4 | 4.2 原生折线跨空点相连 | 中间缺口被画成连续线，误导 | 统一走 `MarketSignalSeries` 自定义 series（已为 v1 验证的做法） |
| R5 | snapshot 体积增长 | `snapshot.json` 变大，模型上下文被挤占 | 只存 3×60 点；**自设断言**（≤24 KB，`schema_budget` 管不到 snapshot，见 P0-6）；超限先砍 `series`、再退化为纯观测，图块随 `series` 一起去掉 |
| R6 | 报告 callout 抄错数字 | 核验表与正文不一致 | 正文禁止阿拉伯数字；表值一律取快照；数字门禁只作用于模型段落 |
| R7 | S15 与 S2 挤占 40 项上限 | 表格引用落空 | `bind_studio_source` 先腾无引用条目；无空位抛 `ValueError` 走结构错误，不静默制造悬空引用；把 `S15` 并入 `_free_source_slots` 的保护集合 |
| R8 | 周 / 月线套用日线窗口 | 语义错位，读数不可比 | 文档与 UI 明确「窗口按根计」；图例显示「根」；报告只出日线 |
| R9 | 两处计算漂移（`marketSignals` 与 `indicatorStudio`） | 同一指标两处读数不同 | 新模块内部调用 `compute_market_signals` 取六项原值；**显示文本也走 `format_signal`**；契约夹具断言六项数值与 `currentText` 双双逐字相等 |
| R10 | 指数名称引发与真实 VIX 的混淆 | 信息失真 | 全链路禁用「VIX」字样；表注、图注、图例统一标注「代理」与数据来源 |

---

## 10. 待确认项（实现前需拍板）

1. **三槽位上限**：本设计定 3（高度 3:2:2）。若产品希望 4 槽，需同时重估首屏高度与窄屏表现。
2. **`tailRisk25` 的最差 5 / 25 比例**是否为最终口径（备选：最差 3 根，信噪更尖锐但更抖）。
3. **`divergence20` 的 ±40 阈值**只作参考线，是否需要在报告里升级为「顶/底背离」结论——本设计选择**不升级为结论**，只陈述为「价格强、资金弱」。
4. **分位窗 120 是否区分周/月线**（当前统一按根数，周线即 120 周 ≈ 2.3 年）。
5. **报告是否单独设「多视角指标」章节**：本设计选择注入 `thesis`，因 `ensure_sections` 的 5/8/12 章判据被多处测试锁定；若要独立章节，需同批改章节判据与历史报告兼容。

---

## 11. 实现顺序（供下游逐条落地）

1. `indicator_studio.py` + 金标夹具 + 单测（纯函数，无依赖，可独立验收）。
2. `schemas/bars.py` 扩展 + `chart_history` 挂载 + 契约测试。
3. `snapshot.py` 冻结 + 模板标记 + 提示词段 + mock。
4. `report_indicator_studio.py` + `stage.py` 接入 + 报告测试。
5. 前端目录 / 校验 / 偏好迁移（无 UI 变更也可先绿）。
6. `IndicatorStudioPanel` + 设置 + 读数分位条 + 导出。
7. 工作流内置节点对齐 + 全量门禁 + 截图验收。

---

## 评审结论

**结论：有条件通过（Conditionally Approved）。**

v1 的问题不在创意，而在**与既有代码的接口假设**：它描述了 15 个指标、3 个副图位和一条报告管线，方向正确、粒度足够，但其中 6 处会让实现者直接撞墙——两处是「引用了不存在的字段 / 已被占用的 id」，两处是「自家两段互相矛盾」，两处是「把既有控制流记反」。这些都不是实现细节，而是设计对现实的错误建模，因此必须在动代码之前改掉，否则实现节点会花大量时间在 debug 上，并可能为了「让测试过」而改坏既有 v1 契约。

本版（v2）已就地修复全部 6 项 P0 与 11 项 P1，正文与评审记录中的口径一致。**剩余无 P0 / P1 未决项。**

### 通过条件（实现时必须遵守，缺一即视为偏离设计）

1. **`STUDIO_SOURCE_ID = "S15"`**，全链路禁用 `S3` 表示指标来源；模板用变量渲染，禁止硬编码。
2. **报告 `chart` 块只写 `ChartBlock` 真实字段**（`chart.kind/title/xAxis/series/unit/note`），任何 `chartType`、`caption` 之类的自造字段一出现即被 `extra="forbid"` 拒收。
3. **目录必须带 `short`**，且 `short` 与 `label` 去括号后的部分都不含阿拉伯数字；否则 `_valid_analysis` 的数字门禁会让报告永久 `degraded`。
4. **`pct` 只有一个实现**：窗恒 120 根、分母为窗内有限值个数、有限值 < 96 才 `null`。分位门限、`MIN_BARS` 与金标夹具三处必须同源。
5. **`has_studio` 必须贯通 `report_validator` 的两处调用点 + `run_evidence_stage` + `bind_and_clamp_sources`**；否则新拼装器是死代码。
6. **不改 `model_evidence_document`**：评分副本在装配前已取，新块天然不进评分。给它加 studio 识别等于制造第二份「系统块」定义。
7. **studio 拼装器只允许抛 `ValueError` / `KeyError` / `TypeError`**，其余异常内部收敛为 `degraded`——三块缺失可以接受，整份报告失败不可以。
8. **前端 `oscillator` 字段保留为 `panels[0]` 的派生只读值**，并显式读 `aragon.chart.v2` 做迁移；直接删字段会打挂 `PricePanel` 旧降级分支与既有 web 用例。
9. **`bars.csv` 落盘口径不动**（全量近 3 年），末 200 根只在内存里用。
10. **体积门禁自己写**：`schema_budget` 不管 `snapshot.json`，24 KB 上限由报告测试自设断言守护。

### 已确认可行的部分（无需返工）

- **指标数学**：六项复用 + 3 条新原始 + 6 条复合，全部只依赖已排序 OHLCV，无外部数据源，A / H / 美股均可离线复算。Wilder 与分位口径在 v2 已冻结到可逐点复现。
- **契约增量方式**：`ChartDetailsOut.indicatorStudio` 可选字段 + 前端 `validateIndicatorStudio` 破损即抛错，与既有 `marketSignals` 的处理范式完全一致，不破坏旧响应。
- **无数据库迁移**：纯派生量的判断正确，符合 `CLAUDE.md` 第二条不变量（Schema 只有 Alembic 一个真源）。
- **不新开章节**：注入既有 `thesis` 是正确的取舍——`ensure_sections` 的 5/8/12 章判据被多处测试锁定，独立章节的收益远小于连带改判据的风险。
- **复用既有测试范式**：`check_studio_alignment` 对应 `check_signal_alignment`、`bind_studio_source` 对应 `bind_market_source`、`_free_source_slots` 的保护集合扩展——都是「照抄已验证结构」而非发明新机制，回归面可控。

### 评审未覆盖的事项（移交下游）

- **产品口径 5 项**（§10）：三槽位是否够、尾部风险 5/25 比例、背离 ±40 是否升级为结论、分位窗是否按周期区分、是否独立章节。这些不阻塞实现，但会影响 A1–A7 的人工验收标准，需产品在实现前拍板。
- **视觉验收**（A1–A7）：本节点为文档评审，**未做任何截图核对**；色彩、参考线样式、窄屏表现属实现节点的截图验收范围。
- **A9 性能基线**：仓库无现成压测脚本，脚本需在验收节点新增，补齐前该判据不作门禁。

---

## 实施过程发现的方案缺陷

实现节点逐条落地 §7 时，发现方案本身有四处与代码现实不符。已按「就地修正并记录」处理，正文相应段落**未改动**（改动会破坏评审结论的可核对性），以本节为准。

| 编号 | 位置 | 方案原文 | 实际 | 处置 |
| --- | --- | --- | --- | --- |
| I-1 | §3.2 `adx14` | Wilder 平滑后直接作为 ADX | `sm` 的种子是**和**而非均值，递推收敛到 `n × 均值`，直接输出实测 213–480，撞穿 `Percentage` 的 0–100 上界，`profile=chart` 直接 500 | 最后一步除以周期 `n`。这样 `+DI/−DI/DX` 首值仍在 14、ADX 首值仍在 27，与原判据自洽 |
| I-2 | §3.4 / §8.1 `MIN_BARS` | 不足 190 根时 6 条复合线为空 | `MIN_BARS` 只写进了目录的 `needed`，`compute_indicator_studio` 从未引用它，于是 189 根时复合线照常给出值（实测 `panicIndex` 首个非空位置 154） | 计算函数内显式短路：`len(rows) < MIN_BARS` ⇒ 6 条复合线整段置空 |
| I-3 | §4.3 `series` | 三条复合线各 60 点 | `_report_series` 用末 60 根的日期、却用 `0..59` 下标取整段序列的值，等于把**最前面** 60 个点（复合线在那里恒为空）当成末 60 点 | 取值偏移到同一窗口：`series[key][offset + index]`，`offset = len(rows) - len(tail)` |
| I-4 | §4.5 偏好迁移 | 升 v3 后读 v3 即完成迁移 | 既有调用点（`PricePanel` 旧降级分支与既有 web 用例）只改 `oscillator` 单值，不碰 `panels`；若读取路径只认槽位，则「显示 A、存储 B」 | 明确两条通道：`aragon.chart.v3` 以槽位为准；`aragon.chart.v2` 与 v1 迁移以单值 `oscillator` 为准，槽位由它派生。保存时 `reconcilePreferences()` 对齐两份表示 |

### 连带修正（不改方案口径，只改实现细节）

- **空点保留**：图块与 CSV 里的缺值一律写 `null`／留空，不插值；面板的绘图走 `MarketSignalSeries` 自定义 series，原生折线会跨空点相连。
- **数值不重复渲染**：`IndicatorStudioPanel` 只显示标签与分位条，精确读数留在 `ChartReadout`，避免同一数字同屏出现两次（这正是既有 `price-panel` 用例报 `Found multiple elements` 的原因）。
- **复用六项在旧服务上仍有数据**：`panelSeries()` 先取 `indicatorStudio.series`，缺失时回退 `marketSignals.series`。否则同一「相对成交量」在新旧服务上会一个有读数、一个空白。
- **固定轴只作用于新增九项**：复用六项沿用旧轴域（`drawdown60` 仍是 `[-100, 0]`），否则等于改了 v1 契约。

### 未解决项（移交下游，非本节点范围）

- `api/tests/test_quant_pack.py::test_real_technical_module_integrates_end_to_end_within_budget`（`quant.json` 49,238 B > 48 KB）与 `api/tests/test_admin_api.py::test_overview_is_fast_on_20k_users`（20k 用户概览耗时）在本次改动前即失败：`git diff --stat` 对 `api/app/services/quant/`、`api/services/admin_overview.py` 与两个测试文件均为空，本节点未触碰。属既有基线问题，需另行处理。
- **A9 性能基线**：仍未新增压测脚本（方案 §8.5 已声明「补齐前不作门禁」），本次未补。
