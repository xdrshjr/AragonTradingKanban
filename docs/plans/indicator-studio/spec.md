# 多视角指标体系（Indicator Studio）设计规格

设计版本 **v4** · 版本链：v1（初稿）→ v2（迭代 1 评审）→ v3（迭代 2 设计，§12–§21）→ **v4（本次评审）**
交付对象：多副图渲染、报告拼装器、提示词与 mock 维护者
状态：已评审 → **有条件通过**（条件见文末「评审结论（迭代 2：v3 → v4）」）· 语言：中文 · 归属节点：方案设计评审（**本节点不写实现代码**）

> **版本标注说明**：任务模板要求「评审后标注 v2」。本文档已有 v1→v2 的评审历史（迭代 1，见下一节），再标 v2 会与 §1–§11 的版本声明和 §12 的「spec v3」标题正面冲突，也让「哪一版才是被评审过的」失去可追溯性。故按单调递增标注 **v4**——它就是「第 2 次评审后的版本」，与模板「bump 一次」的语义完全一致。

*迭代 1 修订说明（v1 → v2，保留存档）*：v1 的 6 项 P0 全部在正文就地改正，并补齐 11 项 P1。v1 中不可实现的三处（报告 `S3` 源 id 与既有财务来源撞车、报告 `chart` 块使用了不存在的字段、指标显示名自带阿拉伯数字导致报告数字门禁必然失败）是那次修订的主因。

---

## 评审记录（迭代 1：v1 → v2）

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

## 评审记录（迭代 2：v3 → v4）

评审方法：把 §12–§21 里每一条「现状事实」拿到工作树逐字复核，凡标注行号者均已打开原文件核对。核对清单：
`web/components/chart/{ChartPane,ChartController,ChartInteraction,IndicatorStudioPanel,PricePanel,MarketSignalSeries}.tsx`
（注：`ChartInteraction` 实际是 `.tsx`）、`web/lib/{indicatorStudio,chartDataset,chartPreferences,chartExport,types}.ts`、
`web/app/globals.css`、`api/app/services/{indicator_studio,report_indicator_studio,market_signals}.py`、
`api/app/schemas/bars.py`、以及 `scripts/` 与 `contracts/` 的实际存在性。

**总体判断**：v3 的问题不在方向。§13 的 G1–G8 八条差距，除 G1 的归因、G4 的枚举外基本成立，「三副图并看 + 报告跨组取证」也确实是把产品承诺做实的关键。问题出在**两处数学/语义写反**（会让报告与图表互相打脸，是本设计里代价最高的一类错误）、**一处重复发明既有引擎**（会让主副图横轴在缩放后错位，同时把工作量凭空放大三倍）、以及**一批照抄会撞车的细节**。以下 P0 是「照做会做出错产品」而非「实现会多花时间」。

### P0（阻断实现，已在本版正文改正）

| 编号 | 位置 | 问题 | 证据 | 处置 |
| --- | --- | --- | --- | --- |
| P0-1 | §15.1 | **`trend` 阈值算错 100 倍。** 原文写「`\|Δ分位\| ≤ 1/120`（≈0.83，即 `pct` 的最小步长）」，两个数字自相矛盾：`1/120 ≈ 0.0083`，而 0.83 是 `100/120`。分位的量纲是 0–100（§3.3 `100 × count / len(fin)`），单步是 `100 / len(fin)`。取 1/120 会让 `flat` 几乎永不成立。 | spec §3.3 `pct` 定义（`100 × count(...) / len(fin)`）；实测 `percentile_of` 输出同为 0–100 量纲（`api/app/services/indicator_studio.py::percentile_of`） | 阈值改为冻结常量 `TREND_EPSILON = 100 / PERCENTILE_BARS`（≈0.833），要求写成表达式而非小数；并写明「若照原文取 1/120，`R16` 的抖动抑制完全失效」 |
| P0-2 | §15.4 | **交叉印证把背离的符号读反。** §3.3 定义 `divergence20 = pct(ret20) − pct(cmf20)`，并明确「`> +40` 为『价格强、资金弱』的顶背离候选」。§15.4 却写「同为正 → 风险偏好与资金面同向偏强」。照此生成的报告会把**资金撤离**说成**资金偏强**，与图上背离线的方向正好相反。 | spec §3.3 `divergence20` 行（「`> +40` 为『价格强、资金弱』的顶背离候选，`< −40` 为底背离候选」） | 重写四态判据：以 `sentimentSpread`（风险偏好）与 `divergence20`（价量一致性）**组合**解读，明写「`divergence20` 为正＝价强量弱，为负＝价弱量强」，并禁止「同为正＝资金面强」这类措辞 |
| P0-3 | §14.1 / §14.4 | **重复发明既有绘制引擎，且横轴会与主图错位。** v3 计划新建 `StudioPane.tsx` 用 `x = index/(n-1)` 自绘画布，但主图的缩放平移走 `setViewport / zoom / fit` 的 `Range` 视口——一旦缩放，副图仍按全量 `indices` 铺满宽度，主副图立刻错位，§14.4 的「共用同一横轴刻度」与 `A13` 都不可能成立。而引擎层其实已经具备三槽位能力，`G1` 只成立于 React 挂载层。 | `ChartController.ts`：`PaneName` 含 `oscillator2/3`（L26）、`SLOT_PANES`（L31）、按 `containers[name]` 逐槽建 pane（L151、L215–218）、`addCustomSeries(new MarketSignalSeries())`（L368、L382）、`marketSignalRange`（L343）、`paneMinHeight`（L806）、`capturePanes`（L84）；`ChartPane.tsx` 已声明五个 pane 名（L8）。`PricePanel.tsx` 全文确无 `oscillator2/3` 挂载点（仅 L386 定义、L447 使用 `PanelCharts`） | §14.1 由「三层新建」改为「两层：接既有引擎 + 一个纯呈现模型」；§14.4 明令副图走 `addCustomSeries` 与同一 `Range` 视口，**禁止自算 `index/(n-1)`**；`StudioPane.tsx` / `paneLink.ts` 从 §18 清单移除，改为改造 `PricePanel` 传入 `containers` |
| P0-4 | §14.5 / §16.3 | **联动 API 重复，制造第二套光标真源。** v3 新增 `paneLink` 的 `PaneLink{cursor, range, setCursor(from)}` 与 `setExternalCursor / onCursorChange`，但 `ChartControllerApi` 已有 `setSelection(index, origin)`、`ControllerOptions.onSelection`、以及 `private selectFrame`（rAF 合并）。`origin` 本身就是回声抑制键。两套真源互相驱动，正是 `R12` 想避免的自激来源。 | `ChartController.ts` L63（`onSelection`）、L72–73（`setSelection(index, origin: ChartSelection['origin'])`）、L126（`selectFrame`）、L100–107（`slotsEqual`） | §14.5 改为「复用 `setSelection` + `origin` 回声抑制 + `selectFrame` 帧合并」；§16.3 只保留真正缺失的 `setDomain` / `setReferences` 两个方法，另两个删掉并注明既有对应物 |

### P1（必须改，已在本版正文改正）

| 编号 | 位置 | 问题 | 证据 | 处置 |
| --- | --- | --- | --- | --- |
| P1-1 | §18 | **文件名不存在。** 清单写 `web/components/chart/ChartInteraction.ts`，实际文件是 `ChartInteraction.tsx`（234 行）。照清单新建 `.ts` 会与既有 `.tsx` 并存，打包器按扩展名解析可能命中空壳。 | `os.listdir('web/components/chart')` 实列：`ChartInteraction.tsx` 存在，无 `.ts` | 改为 `.tsx`，并在 §13 证据与 §18 两处统一 |
| P1-2 | §15.3 | **五列表把「分位」挤掉了。** 现表是 指标/当期/上一期/**分位**（`COLUMNS` 四列），改成 指标/分组/当期/上一期/状态 后，报告里再也不出现分位。而分位是 §3.3 与 `R1` 里「处在历史什么水位」的唯一出口，`A16` 还要用表格逐项核对分位。 | `report_indicator_studio.py` L28–31（`COLUMNS` 含 `("percentile","分位")`）；`_percentile_text`（L143–147） | 改**六列**：指标 / 分组 / 当期 / 上一期 / 状态 / 分位（`TableBlock.columns` 上限 10，合法），并同步改 `COLUMNS` |
| P1-3 | §15.2 | **跨组判据用子串匹配可被蒙过。** 短名「波动率」（`atrPercent20`）是「波动率分位」（`volatilityPercentile`）的真前缀，一条只提了「波动率分位」的文案会同时命中两项，于是同一句话就能"证明"跨了两个指标。 | §3.3 对外短名清单（15 项里有「波动率」与「波动率分位」同现）；`_valid_analysis` 用 `name in body` 子串判定（L220–221） | 增补判定规则：命中计数按**最长优先、且每个短名只归属一次**，短名先按长度降序匹配，命中后从候选中移除；并加一条 `test_callout_prefix_collision_counts_once` |
| P1-4 | §15.1 / §17.2 | **`group` 联合类型多出一个永不出现的成员。** v3 写 `'风险与情绪' \| '量价与趋势' \| '经典振荡'`，但 15 项 studio 观测无一属「经典振荡」（`macd/rsi14/kdjK` 是 `dataset.indicators` 的经典三件，不是 studio 观测）。 | `web/lib/indicatorStudio.ts` L103：`STUDIO_GROUPS = ['风险与情绪', '量价与趋势']`；`indicator_studio.py` L45–46 只有 `_GROUP_RISK` / `_GROUP_TREND` | 删掉「经典振荡」成员，并注明这三项不参与快照观测；同时说明若将来要纳入需另立目录，不得在快照里塞假分组 |
| P1-5 | §14.2 | **高度由两处同时决定。** CSS 提 `grid-template-rows: 3fr 2fr 2fr`，而 pane 内高由 `ChartController.paneMinHeight`（L806）与引擎 pane stretch 决定，既有 `globals.css` 还有 `.chart-pane-canvas{height:…}` 与 `.chart-expanded` 覆盖。三处同时写高度必然互相覆盖。 | `ChartController.ts` L806（`paneMinHeight`）、L759（`order = ['main','volume',...SLOT_PANES]`）；`globals.css` L611（现有 `.chart-studio-panels` flex 容器）、L613–614（固定像素）、L641 | 明确「CSS 只给外层网格与 `min-height`，pane 内高由 controller 统一设置」，且 `data-filled` 必须与 `slotPanes()`（L232）的有效槽位数逐一相等；旧 `.chart-studio-panels` flex 容器同批移除 |
| P1-6 | §13 | **两处证据行号漂移。** `pngCapture` 实际在 L244（非 L240）；`ChartPane` 的 `name` 在 L8（L9 是 `label`）。评审记录的价值全在「可复核」，行号错会让实现者找不到位置。 | `grep -n capturePanes PricePanel.tsx` → L244；`ChartPane.tsx` L8 = `name:`、L9 = `label:` | 就地改为 L244 / L8，并在本节声明「凡行号以本表为准」 |
| P1-7 | §16.1 | **`barsUsed` 的回落算式不成立。** 「`definition.needed` 与 `series` 首个非空位置之差」在 `range` 裁切后无意义——`series` 此时已是可见切片，减出来的不是「参与计算的根数」。而快照里 `barsUsed` 本就存在。 | `indicator_studio.py` L574（`"barsUsed": len(window)`）；§16 的 series 随 `range` 裁切 | 冻结唯一含义：**未裁切时参与计算的根数**（= 快照 `len(window)`）；前端只用它做「需要 N 根」文案，**不做任何减法**；旧服务不返回时回落为 `series.*.length` 与文案「根数未知」 |
| P1-8 | §19.5 A14 | **判据不可观测。** 「三副图重绘次数合计 ≤ 3」在引擎里没有计数出口（无 `redrawCount`），实现者只能造假计数器。 | `ChartController.ts` 无重绘计数成员；只有 `selectFrame / rangeFrame / layoutFrame` 三个 rAF 句柄 | A14 改为可断言形式：一次 `setSelection` 后 `pendingSelection` 被同帧消费一次、三 pane 的 `selection` 完全一致、且 `selectFrame` 未产生第二次回调 |
| P1-9 | §18 | **清单缺 `web/lib/types.ts`。** REST 侧新增可选 `barsUsed`，按 `CLAUDE.md` 不变量 3（前端镜像后端，永远改后端真源再同步前端）必须同步类型镜像；漏掉就会出现「后端有、前端类型没有」。 | `CLAUDE.md` 架构不变量 3；`web/lib/types.ts` L161（`StudioUnit`）、L169（`unit: StudioUnit`） | §18 增补 `web/lib/types.ts` 修改行，意图写「`IndicatorStudio` 补可选 `barsUsed`」 |

### P2（建议，已就近修文或保留）

| 编号 | 位置 | 问题 | 处置 |
| --- | --- | --- | --- |
| P2-1 | §14.2 | 新增 `.chart-panes` 网格后，旧 `.chart-studio-panels`（`globals.css` L611）不删会留下两套容器 | 并入 P1-5 处置，明确「同批移除旧 flex 容器」 |
| P2-2 | §6.2 | `unit: '%' \| '倍' \| ''` 仍留在正文，读者可能照它实现 | §6.2 就地标注「已作废，见 §17.1」，避免两处真源 |
| P2-3 | §21 待确认 1 | 「三副图是否允许同一指标重复挂两槽」留给产品拍板，但重复挂载不产生新信息却白占高度 | 已就地定为**禁止**，并给出去重判据（同一 `PanelKey` 只允许占一个槽位） |
| P2-4 | §19.5 A18 | 「新增 pytest ≥ 8、vitest ≥ 10」与 `A12` 的累计口径混在一起，易被读成总数 | 就地写明「本轮新增」与「总数不低于改动前」是两个独立判据 |
| P2-5 | §19.4 A13 | A13 要求「行比 3:2:2」，而 §14.2 规定窄屏改等分，两条判据在 375px 下互相矛盾 | A13 就地限定「仅在 ≥ 481px 成立」，窄屏归 A17 |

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
  unit: StudioUnit;   // 早期草案的 '%' | '倍' | '' 已作废，四值枚举以代码为真源（见 §17.1）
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

### 迭代 2 实施补充（落地 v4 §18 时发现，I-5–I-7）

v4 的 §18 清单整体可施工，但有三处与工作树不符，照抄会改错文件或产出无意义列。
均按「就地修正 + 记录」处理，§18 原文未改动以保持可核对性。

| 编号 | 位置 | 方案原文 | 实际 | 处置 |
| --- | --- | --- | --- | --- |
| I-5 | §18 `PricePanel.tsx` / §13 G1 | 「`PanelCharts` 挂载 `.chart-panes` 网格与实际 `ChartPane`」 | 三个副图宿主不在 `PricePanel`：`PanelCharts` 只挂 `<CandleChart>` 与读数区，真正的三槽位 DOM 在 `CandleChart.tsx::ChartPanes`（`native.slot1..slot3` 就是交给 `ChartController.containers` 的那三个元素）。在 `PricePanel` 里再建一套 `ChartPane` 会与控制器已绑定的容器并存，出现两份画布宿主 | `.chart-panes` 网格、`data-filled`、`data-pane-slot` 与趋势箭头落在 `CandleChart.tsx`；`PricePanel` 保持传参与导出职责。§18 清单因此多出一行 `CandleChart.tsx`（修改） |
| I-6 | §18 `chartExport.ts` | 「CSV 追加 `group` / `trend` 两列」 | 既有 CSV 是**逐根 K 线一行**、列是「指标名」；而 `group` / `trend` 是**逐项指标**的属性（15 项各一个值）。按原文追加会得到 15 个重复的常量列，且每根 K 线都抄一遍同一分组 | 新增 `encodeStudioObservationsCsv()`：一行一项指标，列即报告六列表头（指标/分组/当期/上一期/状态/分位），与报告表逐项对齐；既有逐根 CSV 一列不改，`A18` 的「CSV 含 group 与 trend」由该函数满足 |
| I-7 | §16.3 `setDomain` | 「固定轴域，忽略数据范围」 | 若把推送的域接在 `paneRange` 的「无有效值 → `null`」**之后**，整段全空或短历史的副图会丢掉固定刻度——恰好丢在最需要它的时候（`A15` 的 short_history 空态） | 推送域先于任何数据判断返回。该缺陷由 `web/tests/chartCursor.test.ts` 的 `setDomain` 用例抓出（全空序列下 provider 返回 `null`），已修 |

连带说明（不改口径）：

- `web/app/globals.css` 原有 29 处 CRLF 与其余 LF 混排；`.gitattributes` 已钉死
  `* text=auto eol=lf`，本次一并规范为 LF（仓库要求的状态，非无关改动）。
- `TREND_EPSILON` 在前端为 `100 / 120`、后端为 `100 / PERCENTILE_BARS`：两处都是
  **表达式**而非小数，避免 P0-1 的 100 倍量纲笔误再次出现。


---

# 迭代 2 设计（spec v3）：让三副图真正并看，让报告真正交叉印证

版本 **v3** · 迭代 2/2 · 交付对象：多副图渲染、报告拼装器、提示词与 mock 维护者
状态：**待实现** · 语言：中文 · 归属节点：方案设计（**本节点不写实现代码**）
本文为 `docs/plans/indicator-studio/spec.md` 的追加章节（§12–§21），与 §1–§11 并存。§1–§11 的数学定义、契约增量方式与评审结论**继续有效**；本版只更正两处已与代码漂移的口径（§17.1 单位枚举、§17.2 `trend` 字段），并补齐迭代 1 交付后**实测未达成**的部分。

---

## 12. 概述：这一轮到底补什么

迭代 1 交付了三样东西：15 项指标的纯函数真源（`api/app/services/indicator_studio.py`，22,463 B）、三槽位偏好模型（`web/lib/chartPreferences.ts`，277 行，`version: 3`）、以及报告的三个内容块（`api/app/services/report_indicator_studio.py`，281 行，`TITLE` / `CAPTION` / `CHART_TITLE` 齐备）。**数据层是通的，可视层没通。** 审计后的事实是：三个副图位里只有第一个位是"能画的"，第二、第三位在 `IndicatorStudioPanel.tsx`（161 行）里只渲染成一张**文字读数卡**——短名、当期读数、分位条、清除按钮，没有画布、没有坐标轴、没有参考线。用户把它描述成"最近开发了一部分，但不完善，没有达到预期"，指的正是这件事：切到槽位 2、3 得到的不是一条能横向比对的线，而是一行数字。

因此本轮的目标不是"再加几个指标"（9 条新增线已满足并超过"至少 5 种"的要求），而是把**并列比较**这件产品承诺做实。要做到"结合 K 线从多个角度分析标的"，必须同时成立三件事：其一，三条不同视角的线**同屏、同时间轴、同固定刻度**，用户的眼睛能在垂直方向直接比高低；其二，十字线移动时三个副图的光标**同步**，读数区给出同一根 K 线的三组值，而不是让用户切换三次、靠记忆拼图；其三，报告里写下的判断必须能**在图上找到对应的线**，且报告要说出"哪些视角互相印证、哪些互相矛盾"——这正是"Agent 生成投研报告时也要生成对应内容"的实质。

报告侧当前的问题同样是"有块无判断"。拼装器已能产出 callout + 走势图 + 15 行表，但 callout 只要求"点名至少两项指标"，而两项可以同属"风险与情绪"，等于用同一个视角说了两遍，没有产生任何新信息；表格四列（指标 / 当期 / 上一期 / 分位）也无法回答"这项是在升还是在降"。本轮把 callout 的判据升级为**跨组取证**（风险与情绪组与量价与趋势组各至少一项），把表格升级为五列并加入**分组与变化方向**，再由快照回传结构化的 `group` / `trend` 字段，使 UI 与报告共用同一判据——这是"同一口径、两处消费"原则在内容层的延伸。

一句话：v2 让 15 条线**存在**，v3 让它们**能被比较**，并让报告**说出比较的结果**。

---

## 13. 差距核实（逐条附证据，全部来自当前工作树）

| 编号 | 差距 | 证据（文件与位置） | 用户可见后果 |
| --- | --- | --- | --- |
| G1 | **槽位 2 / 3 没有画布。** | `web/components/chart/PricePanel.tsx`（512 行）中 `PanelCharts`（L386）只挂载 `IndicatorStudioPanel`（L45 动态导入，`ssr: false`）；全文检索无 `oscillator2` / `oscillator3` 任何挂载点。`web/components/chart/ChartPane.tsx`（30 行）L8 已声明 `name: 'main' \| 'volume' \| 'oscillator' \| 'oscillator2' \| 'oscillator3'`，但只有 `main` / `volume` / `oscillator` 被实际使用——宿主齐全，无人调用。 | 选到第二个、第三个副图时"没有线"，只有一行数字。 |
| G2 | **3:2:2 高度比未落地。** | `web/app/globals.css` L613–614：`.chart-studio-slot[data-height='3'] { min-height: 96px }`、`[data-height='2'] { min-height: 64px }`。这是**固定像素**而非比例网格，且 `data-height` 由组件常量写死，不随槽位填充度变化。 | 三图并看时高度失衡、窄屏被挤压。 |
| G3 | **固定轴与参考线没有渲染出口。** | 规格 §4.5 要求"固定轴 + 参考线（恐慌/情绪 50，差值 0，波动率分位/尾部风险 80，趋势强度 25 与 50）"；`IndicatorStudioPanel.tsx` 只有 `PercentileBar`（L76）与 `chart-studio-bar/-fill/-mark` 三件套（`globals.css` L621–624），**没有任何轴域绘制或参考线代码**。 | 线的"高低"失去绝对意义，无法与阈值对照。 |
| G4 | **单位枚举与代码漂移。** | 规格 §6.2 写 `unit: '%' \| '倍' \| ''`；`web/lib/indicatorStudio.ts`（232 行）实际为 `'index' \| 'percent' \| 'multiple' \| 'ratio'`，并由 `studioSuffix()` 映射到 `%` / `倍` / 空串。 | 照规格实现会与现有代码冲突；错用 `'%'` 会让读数后缀丢失。 |
| G5 | **预热不足只有一句文本。** | `IndicatorStudioPanel.tsx` L146 的 `chart-studio-hint` 只输出提示串；无画布骨架、无"需要 N 根 / 当前 N 根"的可视占位。 | 新股/次新股看到空白槽，误以为功能坏了。 |
| G6 | **报告 callout 可同组重复。** | `report_indicator_studio.py::_analysis` / `_comparison` 只比较"点名数 ≥ 2"，未约束组别。 | "两个角度"实际是同一角度的复述，报告没有新信息。 |
| G7 | **观测缺 `group` / `trend` 结构化字段。** | `_comparison` 产出的是**文本**（升/降描述），未把方向作为字段回传；前端与报告因此各算一遍。 | UI 说"上升"、表格说"略降"的口径分裂风险。 |
| G8 | **PNG 导出不含新画布。** | `PricePanel.tsx::pngCapture`（L244）调用 `handle.capturePanes()`；`web/lib/chartExport.ts`（232 行）`paneCaption`（L145）只生成副图**标题文本**。 | 导出的图仍是主图，用户无法把"多视角对比"带走。 |

**已确认无需返工**（本轮不改）：15 项目录与权重、`pct` 单一实现与 `MIN_BARS = 190`、`S15` 来源绑定（`report_market_signals.py` L75–90 的 `_free_source_slots` 已把 `S15` 并入保护集合，L79–81）、报告三块的真实 `ChartBlock` 形状、无数据库迁移。

**但要更正一处归因（P0-3）**：三槽位并非「宿主齐全、无人调用」的空缺——`ChartController` 已经具备全部能力：`PaneName` 含 `oscillator2/3`（L26）、`SLOT_PANES`（L31）、按 `containers[name]` 逐槽建 pane（L151、L215–218）、`addCustomSeries(new MarketSignalSeries())`（L368、L382）、`marketSignalRange`（L343）、`paneMinHeight`（L806）、`capturePanes`（L84）。`G1` 只成立于 **React 挂载层**；引擎层是「已备好、无人接」。因此本轮的正确动作是**接上既有引擎**（`PricePanel` 传 `containers` + `IndicatorStudioPanel` 改为图例与空态），不是另建一套自绘画布——后者会同时丢掉缩放联动与 PNG 捕获（见 §14.4 修订）。凡本文件行号以本节与上面两张评审表为准。

---

## 14. 技术设计：多副图渲染与联动

### 14.1 两层结构：接既有引擎 + 一个纯呈现模型（P0-3）

**v3 原方案是三层新建（`studioPaneModel` → `StudioPane` → `paneLink`），作废。** 理由是引擎层不需要重建：`ChartController` 已按 `SLOT_PANES = ['oscillator','oscillator2','oscillator3']`（L31）管理三个副图槽位，按 `containers[name]` 建 pane（L151、L215–218），用 `addCustomSeries(new MarketSignalSeries())`（L368、L382）画分段折线，并已有 `capturePanes`（L84）与 `paneMinHeight`（L806）。重建一套自绘画布只会同时丢掉缩放联动、PNG 捕获与主题刷新这三项已经具备的能力。

```
web/lib/studioPaneModel.ts   纯函数：数据集 + 槽位键 + 可见下标 → 呈现模型
        │  (无 DOM、无 canvas、**不做坐标映射**，只决定刻度/参考线/空态/图注)
        ▼
ChartController（既有）        画布：addCustomSeries 分段路径 + setDomain 固定轴 + setReferences 参考线
        │                     联动：setSelection(index, origin) 已有 origin 回声抑制 + selectFrame 帧合并
        ▼
StudioLegend（新，纯展示）     图例 / 读数 / 分位条 / 空态文案，不持有 canvas
```

`studioPaneModel` 不自行取数、不自行算指标——它只把 `indicatorStudio.series` 搬成呈现参数。这条边界保证「图上画的数字」与「报告写的数字」同源，同时把**唯一**的横轴真源留给引擎的 `Range` 视口。
> 反例（必须避免）：若 `studioPaneModel` 自己算 `x = index/(n-1)`，副图就只认得「全量序列」，而主图认的是「当前视口」。用户一缩放，两边立刻错位，`A13` 的「横轴刻度与主图对齐」永远不可能通过。

### 14.2 布局：从固定像素改成比例网格

`PricePanel` 的 `PanelCharts` 改为挂载一个网格容器，槽位按填充度决定行数与比例：

```tsx
<div className="chart-panes" data-filled={filledCount}>
  {filled.map(({ panel, position }) => (
    <ChartPane
      ref={paneRefs[position]}
      name={position === 0 ? 'oscillator' : position === 1 ? 'oscillator2' : 'oscillator3'}
      label={paneLabel}
    />
  ))}
</div>
```

对应 CSS（替换 `globals.css` L613–614 的固定像素方案）：

```css
.chart-panes { display: grid; gap: 4px; }
.chart-panes[data-filled='1'] { grid-template-rows: minmax(96px, 1fr); }
.chart-panes[data-filled='2'] { grid-template-rows: 3fr 2fr; }
.chart-panes[data-filled='3'] { grid-template-rows: 3fr 2fr 2fr; }
```

要求：**空槽位不占行**（不是占位后隐藏），因此 `data-filled` 必须由 `activePanels(preferences)` 的有效项数驱动；扩展开启时（`.chart-expanded`，`globals.css` L641）比例不变、只放大容器高度。窄屏（≤ 480px）改为 `grid-template-rows: repeat(n, minmax(72px, 1fr))`，等分而非 3:2:2——小屏上比例带来的信息密度差异小于可读性损失。

**高度归属必须唯一（P1-5）**：pane 的真实内高由 `ChartController.paneMinHeight`（L806）与引擎内部 pane 拉伸决定，容器上的 `grid-template-rows` 只分配**外层盒子**；两者不得同时写死像素，否则既有的 `.chart-pane-canvas { height: … }`（`globals.css` L641 一线）与引擎布局会互相覆盖。实现约定：

1. CSS 只给外层网格与 `min-height`，**不写 pane 内高**；
2. 副图拉伸由 controller 统一设置，`paneMinHeight` 是唯一像素来源；
3. `data-filled` 的取值必须与 `slotPanes()`（`ChartController.ts` L232）的有效槽位数逐一相等，任一不一致即视为错位并抛 `ChartContractError`；
4. 同批移除旧的 `.chart-studio-panels` flex 容器（`globals.css` L611），避免两套容器并存（P2-1）。

### 14.3 绘制模型（`buildStudioPaneModel` 的精确输出）

```ts
export type EmptyReason = 'no_data' | 'short_history' | 'null_series' | null;

export interface StudioPaneModel {
  key: PanelKey;
  label: string;            // 完整显示名（可含窗口数字）
  short: string;            // 零阿拉伯数字的短名
  unitSuffix: string;       // '%' | '倍' | ''，由 studioSuffix(unit) 给出
  domain: [number, number]; // 固定轴域
  references: { value: number; label: string }[];
  ticks: number[];          // 5 条水平刻度（含两端）
  points: (number | null)[]; // 与 indices 等长；null = 缺口
  caption: string;          // 「区间位置｜区间位置：52.3，分位 61」
  emptyReason: EmptyReason;
  needed: number;           // definition.needed
  barsUsed: number;         // 实际根数
}
```

规则（每条都可断言）：

1. **轴域只由目录决定**，不由数据决定：9 条新增线取 `definition.min/max`（`panicIndex`/`sentimentIndex`/`volatilityPercentile`/`tailRisk25`/`rangePosition20`/`adx14` → `[0,100]`；`sentimentSpread`/`divergence20` → `[-100,100]`）。**复用六项沿用 v1 旧轴域**（`drawdown60` 仍 `[-100,0]`、`cmf20` 仍 `[-1,1]`、`efficiency10` 仍 `[0,1]`），不改旧契约。
2. **`ticks` 恒为 5 个**，等分 `domain`，两端必含；标签按 `unitSuffix` 格式化。
3. **参考线来自目录的 `reference`**，另加 `adx14` 的第二条 50（目录只存主参考线 25，第二值在此补充，写入注释说明来源）。
4. **`points` 与 `indices` 严格等长**，长度不符即返回 `null`（交由调用方抛 `ChartContractError`），绝不截断对齐。
5. **`emptyReason` 判定顺序**：无数据集 → `no_data`；`barsUsed < needed`（仅复合线）→ `short_history`；整段全 `null` → `null_series`；否则 `null`。
6. **`caption` 复用 `formatStudio` 的单一定点规则**（1 位小数、负零归零），不新写格式化。

### 14.4 分段绘制（缺口不连）

沿用 v1 已验证的做法（`MarketSignalSeries.ts`，57 行，自定义 series 而非原生折线）：按 `null` 切段，段内连 path，孤点画 2px 圆点，段间断开。**禁止任何插值**（`R4` 已记录后果：把缺口画成连续线等于撒谎）。

**横轴归属（P0-3，正文本条 v3 原文作废）**：副图的 series **必须**交给既有引擎——`ChartController.addSeries` → `pane.chart.addCustomSeries(new MarketSignalSeries())`（L356、L368、L382），由同一 chart 实例的 `Range` 视口决定横轴。**禁止在副图侧自算 `index / (n - 1)`**：主图的缩放平移走 `setViewport / zoom / fit` 的 `Range`，副图若按全量 `indices` 铺满宽度，用户一缩放就会主副错位，`A13` 的刻度对齐与 `A14` 的联动都无从谈起。缺口分段仍由 `MarketSignalSeries` 负责（57 行，已为 v1 验证）。

### 14.5 联动：一个下标，四处消费

**不新增 `paneLink`（P0-4，正文本条 v3 原文作废）。** 引擎里已经有一个光标真源，再加一个就是两个真源互相驱动：

- `ChartControllerApi.setSelection(index, origin: ChartSelection['origin'])`（L72–73）——一个下标、所有 pane 消费；
- `ControllerOptions.onSelection(selection)`（L63）——向 React 层回报，替代自造的 `onCursorChange`；
- `origin` 字段——**就是**回声抑制键（谁发起的就带谁），不需要另建 `from: string`；
- `private selectFrame`（L126）——已经是 `requestAnimationFrame` 帧合并，17ms 内多次移动只派发一次。

因此联动只做两件事：`ChartInteraction` 把指针换算成逻辑下标后调 `setSelection(index, 'oscillator2')`；读数字面订阅 `onSelection`，与主图共用同一 `ChartDataset` 下标。
- **键盘等价**：`ArrowLeft` / `ArrowRight` 平移 cursor 一格，`Home` / `End` 到两端——a11y 要求，也是截图测试的确定性入口。
- **滚轮/缩放**：`setRange` 广播后三副图同步；主图缩放已由 `ChartController`（853 行，`ChartInteraction`）处理，副图只跟随、不反向驱动。

### 14.6 空态与短历史

`emptyReason === 'short_history'` 时渲染骨架：4 条水平虚线网格 + 居中提示「需要 {{needed}} 根，当前 {{barsUsed}} 根」，**不画任何伪造片段**。`null_series` 时提示「当前区间该指标无有效读数」。两者都保留图例与轴刻度——用户需要知道"这里本该有线"，而不是看到一个被抹平的空白。

### 14.7 资源与泄漏

- 每个 `StudioPane` 卸载或 `panel` 变更时显式 `dispose()`：解绑 `pointermove` / `keydown` / `rAF`、清空路径缓存。
- **参考线与网格画在同一 canvas 的同一次 clear→draw 周期内**，不新建图层，从机制上消灭"图层泄漏"这一类缺陷（这也是不做 DOM 叠加线的理由）。
- 暴露只读 `seriesCount` / `layerCount` 供测试断言归零。

### 14.8 性能预算

单副图绘制为一次 `O(n)` 扫描 + 一次 path 提交，三副图合计 `O(3n)`；4000 根时上界约 1.2 万次坐标变换，实测应远低于 8ms/帧。`indices` 已由数据集裁好，副图**不重复过滤**。首屏预算不变：`IndicatorStudioPanel` 已是动态导入（`PricePanel.tsx` L45），新增 `StudioPane` 随其一起进同一个异步 chunk。

---

## 15. 报告侧：从"有一张表"到"有判断"

### 15.1 快照回传结构化判据

`studio_observations` 的每项在既有字段（`key/label/short/unit/current/previous/percentile/reason/currentText/previousText`）之外，**新增两个字段**：

- `group: '风险与情绪' | '量价与趋势'`（复用前端分组，唯一真源在目录；`web/lib/indicatorStudio.ts` L103 的 `STUDIO_GROUPS` 只有这两个值，`indicator_studio.py` L45–46 也只有 `_GROUP_RISK` / `_GROUP_TREND`）。**不得加入「经典振荡」（P1-4）**：`macd` / `rsi14` / `kdjK` 是 `dataset.indicators` 的经典振荡三件，不属于 15 项 studio 观测；给它一个永不出现的枚举成员，只会诱导实现者在快照里塞假分组。
- `trend: 'rising' | 'falling' | 'flat'`，判定规则冻结：**阈值是 `TREND_EPSILON = 100 / PERCENTILE_BARS`（≈ 0.833）**，`|Δ分位| ≤ TREND_EPSILON` → `flat`；否则按符号。**有 `current` 无 `percentile` 时按原始值相对变化判定，`previous` 为空则 `trend` 为 `null`。**

  > **口径更正（P0-1）**：v3 原文写「`|Δ分位| ≤ 1/120`（≈0.83）」，两个数字差 100 倍。分位的量纲是 0–100（§3.3 `100 × count / len(fin)`），单步 = `100 / len(fin)`，`len(fin) ≥ 96` 时约 0.83–1.04；而 `1/120 ≈ 0.0083`。若照原文取 1/120，`flat` 几乎永不成立，同一指标的每次微小抖动都会翻转成「上升 / 下降」，`R16` 的抖动抑制完全失效。实现必须写成 `100 / PERCENTILE_BARS` 的表达式，不得硬写小数。

这一条同时消灭 G7：UI 的上升箭头与报告的"上升"措辞读同一个字段。

### 15.2 callout：跨组取证

`_analysis` 的判据在既有 `_valid_analysis`（`set(block) == {type,tone,title,text}`、`tone=="insight"`、`len ≤ 400`、无阿拉伯数字、以 `[S15]` 结尾）之上**再加一条**：

> 点名的指标必须覆盖**至少两个不同分组**，即「风险与情绪」与「量价与趋势」各至少命中一项；`available` 中若某组为空，则该条自动降级为"覆盖所有非空组"（不允许因缺组而恒判失败）。

**短名匹配必须最长优先且只计一次（P1-3）**：短名集合里同时存在「波动率」（`atrPercent20`）与「波动率分位」（`volatilityPercentile`），后者真包含前者。若沿用 `name in body` 的朴素子串判定，一条只提了「波动率分位」的文案会同时命中两项——等于用一句话伪造了跨组取证。冻结实现：候选短名按长度**降序**匹配，命中后即从候选集移除，每个短名在一段文案里最多贡献一次；`_valid_analysis` 与前端箭头共用同一函数。

不满足即视为格式错误 → 走既有降级路径（保留事实表、补规则说明、`analysisFallback = true`）。**块数不增加**，仍为 callout + chart + table 三块，符合 `A10` 的报告块数增量 ≤ 3。

### 15.3 表格：五列 + 分组 + 方向

| 列 | 取值 | 说明 |
| --- | --- | --- |
| 指标 | `short` | 零阿拉伯数字 |
| 分组 | `group` | 风险与情绪 / 量价与趋势 |
| 当期 | `currentText` | 含单位 |
| 上一期 | `previousText` | 含单位，空则 `—` |
| 状态 | `trend` → 「上升 / 下降 / 持平 / —」 | 与 UI 箭头同源 |
| 分位 | `percentile` | 保留（P1-2），见下 |

**必须是六列而不是五列（P1-2）**：v3 原文把「分位」列换成「状态」，等于让报告里再也不出现分位。而分位是 §3.3 与 `R1` 里「当前读数在近半年算什么水位」的**唯一**出口，`A16` 又要用表格逐项核对分位——删掉这一列，报告就只剩「升/降」这种相对判断，恰恰丢掉了用户要的「多角度」。`TableBlock.columns` 允许 1–10 项，六列合法；`COLUMNS` 同步改为 `(("label","指标"),("group","分组"),("current","当期"),("previous","上一期"),("trend","状态"),("percentile","分位"))`。

15 行不变（`rows` 1–80 合法），`caption` 仍以「指标全景｜」开头且 ≤ 200 字，行值与表注带 `[S15]`。

### 15.4 交叉印证（本轮产品增量）

提示词新增一句**可执行要求**：解读中必须说明两个指数是**同向印证**还是**相互矛盾**，判据固定为 `sentimentSpread` 与 `divergence20` 的符号：

**先固定两条线的语义（P0-2）**：`sentimentSpread = sentimentIndex − panicIndex`，正值＝风险偏好占优；`divergence20 = pct(ret20) − pct(cmf20)`，按 §3.3 的原始定义，**正号＝「价格强、资金弱」，负号＝「价格弱、资金强」**。两条线的符号含义**不同质**，不能一起读成「都偏强」。冻结四态：

- `sentimentSpread > 0` 且 `divergence20 ≤ 0` → 「风险偏好占优，且价量同向、资金未见撤离」；
- `sentimentSpread > 0` 且 `divergence20 > 0` → 「风险偏好占优，但价格强于资金，量能未跟上」；
- `sentimentSpread ≤ 0` 且 `divergence20 > 0` → 「避险占优，且资金弱于价格，双重承压」；
- `sentimentSpread ≤ 0` 且 `divergence20 ≤ 0` → 「避险占优，但资金仍在价格之上，跌势缺乏量能确认」。

**严禁**出现「同为正 → 资金面偏强」这类措辞：它把背离线的正号读反了，等于让报告说出与图上方向相反的结论——这是本设计里代价最高的一类错误（`R1`/`R6` 的底线是「报告与图表能互相核对」，不是「互相打脸」）。四态措辞模板化、不含数字，故不触发数字门禁；`mock_runner` 按同一选择器生成，保证示例模式也能演示 `A16` 的核对流程。

措辞模板化、不含数字，故不触发数字门禁。`mock_runner` 依冻结观测生成同形句子，保证示例模式也能演示 A4 的核对流程。

### 15.5 降级三态（不变，明确边界）

全缺 → `warn` + 说明表，`analysisFallback = false`；有数据但模型漏写/不合规 → `warn` + 规则说明，`true`；正常 → `insight`，`false`。异常类型契约不变：拼装器只允许抛 `ValueError` / `KeyError` / `TypeError`。

---

## 16. 接口设计

### 16.1 REST（仅一处可选增量）

`GET /api/v1/instruments/{instrument_id}/bars?profile=chart&…` 的 `chart.indicatorStudio` **字段集合与 15 条序列不变**（迭代 1 已上线，`version = "indicator-studio/v1"`）。本轮只新增一个**可选**字段：

```text
chart.indicatorStudio.barsUsed : number | undefined
```

**`barsUsed` 的含义必须唯一（P1-7）**：它等于**未裁切时参与计算的根数**，与快照里的 `barsUsed` 同义（`indicator_studio.py` L574 的 `len(window)`）。`range` 裁切后 `series` 只是可见切片，因此**任何用 `series` 反推 `barsUsed` 的减法都是错的**（v3 原文写的「`needed` 与首个非空位置之差」即属此类）。

用途：前端在 `short_history` 空态里显示「当前 N 根」，无需二次请求。旧客户端忽略即可；旧服务不返回时前端回落为 `series.*.length` 并把文案降级为「根数未知」，**不做减法、不猜**。**不新增错误码**，破损仍由 `ChartContractError` 承载。

### 16.2 前端内部契约（新增，均为纯函数/上下文）

```ts
// web/lib/studioPaneModel.ts
export type EmptyReason = 'no_data' | 'short_history' | 'null_series' | null;
export interface StudioPaneModel { /* 见 §14.3 */ }
export function buildStudioPaneModel(
  chart: ChartDetails,
  key: PanelKey,
  indices: number[],
): StudioPaneModel | null;

export function paneReferenceLines(key: PanelKey): { value: number; label: string }[];

// 注意：**没有** paneLink 模块（P0-4）。光标联动复用既有
// ChartControllerApi.setSelection(index, origin) 与 ControllerOptions.onSelection，
// 回声抑制靠 origin、帧合并靠 selectFrame —— 不另建第二套光标真源。
```

### 16.3 `ChartControllerApi` 增量（**两个**方法，全部可缺省实现）

只新增**两个**方法（P0-4，v3 原文的四个里有两个是重复发明）：

```ts
setDomain(domain: [number, number]): void;       // 固定轴域，忽略数据范围
setReferences(refs: { value: number; label: string }[]): void;  // 参考线
```

被删掉的两个及其既有对应物：

| v3 提议 | 既有能力 | 结论 |
| --- | --- | --- |
| `setExternalCursor(index)` | `setSelection(index, origin)`（L72–73），`origin` 自带来源标记 | 删除，直接调 `setSelection` |
| `onCursorChange(cb)` | `ControllerOptions.onSelection(selection)`（L63） | 删除，用既有回调；解绑问题本就不存在（由 React 侧 effect 管理） |

`setDomain` / `setReferences` 是真正缺的能力：现在副图轴域由 `marketSignalRange`（L343）按数据自适应，参考线只有 `MarketSignalSeries` 内部的零轴。两者都必须并入同一次 `clear → draw` 周期（`R14`：不新建图层）。

### 16.4 CLI

`scripts/recompute-studio.py`（3,885 B）增加 `--with-group` 开关：输出表追加 `group` / `trend` 两列，便于线下核对报告表。默认行为不变，仅标准库 + 项目内模块，不新增依赖。

---

## 17. 数据模型

### 17.1 口径更正：单位枚举以代码为真源

§6.2 的 `unit: '%' | '倍' | ''` **作废**，改为与 `web/lib/indicatorStudio.ts` 一致的：

```ts
export type StudioUnit = 'index' | 'percent' | 'multiple' | 'ratio';
```

`studioSuffix(unit)` 映射：`percent → '%'`、`multiple → '倍'`、`index / ratio → ''`。理由：单位既是**量纲**也是**显示后缀**，把两者压成一个字符串会让"无量纲但有后缀"的项（如相对成交量）无处表达；代码里的四值枚举已经把这层区分表达清楚，规格应当服从实现而非反之。

### 17.2 观测形状（快照，增量两个字段）

```text
observations: { <key>: {
  label, short, unit,                        # 既有（unit 用 §17.1 四值枚举）
  current, previous, percentile, reason,     # 既有
  currentText, previousText,                 # 既有
  group,                                     # 新增：'风险与情绪' | '量价与趋势' | '经典振荡'
  trend,                                     # 新增：'rising' | 'falling' | 'flat' | null
} }
```

体积上限仍为 `indicatorStudio` 序列化 **≤ 24 KB**（`test_report_indicator_studio.py` 自设断言，`schema_budget` 不覆盖 snapshot）。两个新字段的增量约 `15 × ~40 B ≈ 0.6 KB`，在预算内；超限降级顺序不变（先砍 `series`，再退化为纯 `observations`），且**降级不得删观测项**。

### 17.3 前端偏好（不变）

`version: 3`、`panels` 三槽位、`oscillator` 作为 `panels[0]` 的派生只读值、`aragon.chart.v2` → v3 的显式迁移映射、`LEGACY_OSCILLATOR` / `PANEL_TO_OSCILLATOR` 双向表——全部维持迭代 1 实现，本轮**只读不改**。

### 17.4 数据库

**仍无 Alembic 迁移。** 新增的 `group` / `trend` 是目录与两期读数的纯派生量，冻结在 `snapshot.json` 与 `ReportDoc` 内容块中。不要为性能把它们写进表——`R2`（缓存与行情代际不一致）仍然是最难排查的线上问题类型。

---

## 18. 文件与模块变更清单

| 文件 | 动作 | 意图（一句话） |
| --- | --- | --- |
| `web/lib/studioPaneModel.ts` | **新增** | 纯函数：目录 + 数据 + 下标 → 呈现模型（固定轴域、参考线、5 刻度、空态原因、图注）。**不做坐标映射**（P0-3） |
| ~~`web/components/chart/paneLink.ts`~~ | **不新增**（P0-4） | 联动直接复用 `setSelection` + `origin` 回声抑制 + `selectFrame` 帧合并；另建一套即第二套光标真源 |
| ~~`web/components/chart/StudioPane.tsx`~~ | **不新增**（P0-3） | 画布由既有 `ChartPane` + `ChartController.addCustomSeries` 承担；只新增纯展示的副图图例/空态子组件 |
| `web/components/chart/PricePanel.tsx` | 修改 | `PanelCharts` 挂载 `.chart-panes` 网格与实际 `ChartPane`；`pngCapture` 纳入新增画布 |
| `web/components/chart/ChartPane.tsx` | 修改 | 允许 `label` 为 ReactNode（图例需含读数与迷你条），导出稳定的 `data-pane-slot` |
| `web/components/chart/ChartController.ts` | 修改 | 实现 §16.3 **两个**方法（`setDomain` / `setReferences`）；副图 series 走既有 `addSeries` 通道 |
| `web/components/chart/ChartInteraction.tsx` | 修改 | 指针事件换算逻辑下标并交给 `setSelection(index, origin)`；键盘 ←/→/Home/End（P1-1：文件名是 `.tsx`，不是 `.ts`） |
| `web/components/chart/IndicatorStudioPanel.tsx` | 修改 | 拆除"只有读数卡"的实现，改为委托 `StudioPane`；保留分位条作为图例的一部分 |
| `web/components/chart/ChartReadout.tsx` | 修改 | 三槽位读数行共用同一 cursor，附 `trend` 箭头与分位条 |
| `web/lib/chartExport.ts` | 修改 | CSV 追加 `group` / `trend` 两列；PNG 逐副图标题与单位，纳入多画布捕获 |
| `web/app/globals.css` | 修改 | 新增 `.chart-panes` 比例网格（替换 L613–614 固定像素）；副图图例、轴刻度、空态骨架样式；窄屏等分 |
| `web/lib/chartDataset.ts` | 修改 | `validateIndicatorStudio` 增加 `barsUsed` 可选校验；`PANEL_KEYS` 白名单不变 |
| `web/lib/indicatorStudio.ts` | 修改 | 目录项补 `group` 导出与 `trend` 阈值常量；`studioSuffix` 与 §17.1 对齐（不改既有映射行为） |
| `api/app/services/indicator_studio.py` | 修改 | `studio_observations` 输出 `group` / `trend`；`STUDIO` 目录项加 `group`；`TREND_EPSILON = 1/PERCENTILE_BARS` |
| `api/app/services/report_indicator_studio.py` | 修改 | 表改五列；`_analysis` 增加跨组取证判据；新增交叉印证措辞选择器 |
| `api/app/agent/prompts/research_task.md.j2` | 修改 | `has_indicator_studio` 段增加"必须覆盖两个分组"与"同向印证/相互矛盾"要求，仍以 `[{{ studio_source_id }}]` 结尾 |
| `api/app/agent/mock_runner.py` | 修改 | 依冻结观测生成含分组与交叉印证的示例解读，保留示例警示 |
| `api/app/schemas/bars.py` | 修改 | `IndicatorStudioOut` 增加可选 `barsUsed: int \| None` |
| `api/tests/test_indicator_studio_trend.py` | **新增** | `trend` 阈值与 `group` 归属断言 |
| `api/tests/test_report_indicator_studio.py` | 修改 | 跨组取证、五列表、`group`/`trend` 回传、体积仍 ≤ 24 KB |
| `web/tests/studioPaneModel.test.ts` | **新增** | 固定轴、参考线、5 刻度、长度不符返回 `null`、空态优先级 |
| `web/tests/chartCursor.test.ts` | **新增** | 复用 `setSelection` 后的 origin 回声抑制、`selectFrame` 单帧合并、键盘平移（不再测自造 `paneLink`） |
| `web/tests/studioPane.test.tsx` | **新增** | 三副图渲染、`data-filled` 行数、缺口断开、空态骨架、`seriesCount` 归零 |
| `scripts/recompute-studio.py` | 修改 | `--with-group` 追加两列 |
| `contracts/indicator-studio.fixture.json` | 修改 | 目录项补 `group`；新增 `trend` 三态样例与 `barsUsed` |
| `web/lib/types.ts` | 修改 | `IndicatorStudio` 补可选 `barsUsed`（P1-9，`CLAUDE.md` 不变量 3：前端镜像后端） |
| `docs/plans/indicator-studio/screenshots/` | 新增目录 | A13–A18 视觉验收截图落点 |

> 边界：本节点**只写本文件**。以上清单是实现节点的施工图，不代表本节点已改动其中任何一行。

---

## 19. 测试与验收

### 19.1 后端（`api/tests/`）

| 用例 | 断言 |
| --- | --- |
| `test_observation_carries_group_and_trend` | 15 项均带 `group`；`trend ∈ {rising, falling, flat, None}` |
| `test_trend_flat_within_percentile_step` | `|Δ分位| ≤ 100 / PERCENTILE_BARS`（≈0.833）→ `flat`；略大于该步长 → 不再 `flat`。**断言直接引用 `TREND_EPSILON` 常量**，禁止在测试里硬写小数（P0-1） |
| `test_trend_null_without_previous` | `previous` 为空 → `trend is None`，不猜方向 |
| `test_callout_requires_cross_group` | 只点名同组两项 → 判为格式错误，走降级；跨组两项 → 通过 |
| `test_callout_allows_single_group_when_other_empty` | 另一组 `current` 全空时，单组即可通过（不恒失败） |
| `test_table_has_six_columns_and_15_rows` | 表头顺序固定为 指标/分组/当期/上一期/状态/**分位**，15 行（P1-2：分位列不得删） |
| `test_snapshot_studio_still_within_24kb` | 加入两个新字段后序列化仍 ≤ 24 KB |
| `test_studio_source_still_s15` | `sourceId == "S15"`，`S3` 仍为财务摘要，未被触碰 |

### 19.2 前端（`web/tests/`）

| 用例 | 断言 |
| --- | --- |
| `studioPaneModel`：固定轴不被数据撑开 | 极值远超轴域时 `domain` 不变，点被裁剪而非缩放 |
| `studioPaneModel`：参考线 | 恐慌/情绪含 50；差值含 0；波动率分位/尾部风险含 80；趋势强度含 25 与 50 |
| `studioPaneModel`：刻度恒 5 个 | 两端等于 `domain` 端点 |
| `studioPane`：三副图 | 三个槽位均有 canvas；`data-filled='3'`；行比 3:2:2 |
| `studioPane`：缺口 | `null` 两侧不连线（path 段数 = 连续段数） |
| `studioPane`：空态 | `short_history` 渲染「需要 N 根，当前 M 根」，且无伪造点 |
| `studioPane`：无泄漏 | 切换/卸载后 `seriesCount === 0 && layerCount === 0` |
| 联动（复用既有 API） | 在 slot 1 调 `setSelection(i, 'oscillator2')` → slot 0/2 的 `selection` 同步；`origin` 相等时不回环 |
| 键盘 | `ArrowRight` 使 cursor +1，`End` 到末位（键盘入口落在 `ChartInteraction.tsx`） |
| `chartExport`：五列 | CSV 表头含 `group` / `trend`，`null` 留空 |

### 19.3 门禁

```text
npm run test:api      # pytest 用例数不得低于改动前
npm run test:web      # vitest 全绿
npm run typecheck     # tsc --noEmit
npm run lint          # eslint
ruff check api        # 干净
npm run ci            # 含 check-bundle 首屏预算
```

### 19.4 人工验收（截图入 `docs/plans/indicator-studio/screenshots/`）

- **A13 三图并看**：同屏挂 恐慌指数 / 情绪指数 / 情绪恐慌差，三者轴分别固定 `[0,100] / [0,100] / [-100,100]`，高度 3:2:2，横轴刻度与主图对齐。
- **A14 联动**：鼠标在主图移动，三副图光标同步；读数区同一根 K 线给出三组值 + 分位条 + 方向箭头。
- **A15 缺口与短历史**：次新股显示「需要 190 根，当前 N 根」骨架；中段缺口断开而非插值。
- **A16 报告核对**：报告 callout 点名跨组两项，表格五列数字与图表读数逐项一致（同标的、同日、同复权）；「同向印证 / 相互矛盾」句子能在图上验证（差值符号与背离符号）。
- **A17 窄屏**：375×667 下副图等分、单位不换行、图例折行不溢出。
- **A18 导出**：PNG 含三个副图与各自标题；CSV 含 `group` / `trend` 两列。

### 19.5 可量化判据（续 `A8`–`A12`）

| 编号 | 判据 |
| --- | --- |
| A13 | 三副图同时挂载时 canvas 数 = 3，`data-filled === '3'`，可机器断言。**仅在 ≥ 481px 成立**；≤ 480px 走等分，归 A17（P2-5） |
| A14 | 一次 `setSelection` 后：`pendingSelection` 被同帧消费恰好一次、三 pane 的 `selection` 完全一致、`selectFrame` 不再产生第二次回调（P1-8：改用可观测状态，不依赖不存在的重绘计数器） |
| A15 | `short_history` 空态中**伪造点数为 0**（`points.every(p => p === null)`） |
| A16 | callout 跨组判据可单测；同组两项必失败、跨组必通过 |
| A17 | 报告块数增量仍 ≤ 3；snapshot ≤ 24 KB |
| A18 | **本轮新增** pytest ≥ 8、vitest ≥ 10；另有一条独立判据：`pytest --collect-only` 与 vitest 的**总数**不低于改动前（P2-4：两条口径不得混读） |

---

## 20. 风险与缓解（续 `R1`–`R10`）

| 编号 | 风险 | 影响 | 缓解 |
| --- | --- | --- | --- |
| R11 | 三画布与主图的横轴映射不一致 | 同一根 K 线在三图上位置错位，读数对不上 | 横轴**只有**引擎的 `Range` 视口一个真源：副图 series 走 `addCustomSeries`，与主图共用同一 chart 实例；**禁止副图自算 `index/(n-1)`**（P0-3）；`A13` 以刻度对齐验收 |
| R12 | 光标广播自激 | 帧率骤降、光标抖动 | 复用既有 `setSelection(index, origin)` 的 `origin` 回声抑制 + `selectFrame` 帧合并；`A14` 断言同帧只消费一次、三 pane 选择一致 |
| R13 | 固定轴把极端值裁掉 | 用户以为数据缺失 | 超出轴域的点裁剪但**保留图例极值提示**（"最高 104.2，超出轴域"），不静默丢 |
| R14 | 监听器/图层泄漏 | 长时间使用后卡顿 | 光标回调统一走既有 `onSelection`（React 侧 effect 负责解绑，天然无泄漏）；`setDomain`/`setReferences` 与网格同 canvas 同一次 clear→draw；测试断言 `seriesCount/layerCount` 归零 |
| R15 | 跨组取证判据过严 | 报告长期落 `degraded` | 缺组时自动放宽为"覆盖所有非空组"；只在两组均非空时强制跨组 |
| R16 | `trend` 阈值取错量纲造成"抖动翻转" | 同一指标反复显示升降 | 阈值等于分位最小步长 `TREND_EPSILON = 100 / PERCENTILE_BARS`（≈0.833，**不是 1/120**，见 P0-1），天然抑制亚步长抖动；`flat` 明确显示为「持平」而非留空 |
| R17 | 六列表在窄屏挤压 | 数字换行、表不可读 | 表在窄屏改为横向滚动容器，列宽 `min-width` 固定；A17 覆盖 |
| R18 | 新增纯函数被误当成"又一套指标算法" | 未来有人在此重算指标导致漂移 | `studioPaneModel` 只做**呈现映射**，禁止任何指标计算；文件头注释写明"不计算指标，只搬 `indicatorStudio.series`" |

---

## 21. 待确认项与实现顺序

### 待确认（不阻塞实现，但影响 A13–A18 的人工标准）

1. 三副图是否允许**同一指标重复**挂在两个槽位。**已定为禁止（P2-3）**：同一 `PanelKey` 只允许占一个槽位，判据写在 `activePanels`/`reconcilePreferences` 里，重复时后写的那一项置 `null` 并提示；理由是重复挂载不产生新信息却白占高度。
2. `trend` 的 `flat` 阈值取 `100 / PERCENTILE_BARS`（≈0.833，与分位分辨率同源）。**原写 `1/120` 是量纲笔误，已由 P0-1 更正**；若产品想更钝，只能上调该常量，不得回到 `1/120`。
3. 交叉印证的措辞模板由后端固定，还是交给模型自由表达（本设计固定模板 + 模型可加一句解释）。
4. 窄屏是否彻底改为等分（本设计选是），还是保留 3:2:2 但允许纵向滚动。
5. PNG 导出是否包含整套三图（本设计选是），或只导出用户聚焦的槽位。

### 实现顺序（逐条可验收）

1. `studioPaneModel.ts` + 单测（纯呈现模型，无 DOM、无 canvas，可独立绿）。**不新建 `paneLink`**（P0-4）。
2. `ChartController` 两个方法（`setDomain` / `setReferences`）+ `ChartInteraction.tsx` 键盘/指针换算接 `setSelection`。
3. `PricePanel` 传 `containers` + `globals.css` 比例网格（先单副图，再三副图）。**不新建 `StudioPane.tsx`**（P0-3）。
4. `PricePanel` 挂载与 `IndicatorStudioPanel` 改造；空态与泄漏断言。
5. `indicator_studio.py` 的 `group` / `trend` + 快照回传 + `barsUsed` 契约。
6. `report_indicator_studio.py` 五列表与跨组取证 + 提示词 + mock。
7. `chartExport` 五列与多画布 PNG + 全量门禁 + A13–A18 截图。

**完成定义**：`npm run ci` 全绿；A13–A18 六项人工验收各有一张截图；报告 callout 在示例模式下能稳定产出跨组解读；三副图光标联动无回环。

---

## 评审结论（迭代 2：v3 → v4）

**结论：有条件通过（Conditionally Approved）。**

v3 的方向是对的：它准确指出「迭代 1 交付了数据层、没交付可视层」，并把这一轮的靶心定在**并列比较**上——
三图同屏、同固定刻度、同一光标，报告说出「哪些视角互相印证、哪些互相矛盾」。这确实是用户那句
「结合 K 线从多个角度了解标的」的实质，也是把「最近开发了一部分但不完善」补完的正确路径。

但 v3 有四处会让实现者做出**错误产品**而不是仅仅多花时间，因此必须在动代码前改掉：

1. **`trend` 阈值差 100 倍**（P0-1）：`1/120` 与它自己注的「≈0.83」不是同一个数。照原文实现，`flat` 永不成立，
   每次微小抖动都会翻转成升/降，用户看到的是一条不停跳的箭头——比没有方向更糟。
2. **背离符号读反**（P0-2）：`divergence20` 的正号在 §3.3 是「价格强、资金弱」，§15.4 却读成「资金面偏强」。
   这会让报告在图上明明显示资金撤离时写下「资金偏强」，直接违背本设计「图表与报告能互相核对」的立项理由。
3. **重复发明绘制引擎**（P0-3）：`ChartController` 早已具备三槽位、分段折线、`capturePanes`、`paneMinHeight`；
   另建 `StudioPane` 自绘画布不仅丢掉缩放联动与 PNG 捕获，还会让主副图横轴在缩放后错位——`A13` 因此永远过不了。
4. **重复发明联动 API**（P0-4）：`setSelection(index, origin)` + `onSelection` + `selectFrame` 已经实现了
   「一个下标、多处消费 + 回声抑制 + 帧合并」；再加一套 `paneLink` 就是两个光标真源互相驱动，正是 `R12` 要防的自激。

本版（v4）已就地修复全部 **4 项 P0** 与 **9 项 P1**，并处理 **5 项 P2**。正文与本节口径一致，**剩余无 P0 / P1 未决项**。

### 通过条件（实现时必须遵守，缺一即视为偏离设计）

1. **`TREND_EPSILON = 100 / PERCENTILE_BARS`**（≈0.833），写成表达式；不得出现 `1/120` 这个阈值。
2. **`divergence20` 的正号只能读成「价格强、资金弱」**；「同为正＝资金偏强」这类措辞在提示词、mock 与报告中一律禁止。
3. **三副图必须接既有引擎**：`PricePanel` 传 `containers`，series 走 `addCustomSeries(new MarketSignalSeries())`；
   **禁止在副图侧自算 `index/(n-1)`**，横轴真源只有引擎的 `Range` 视口。
4. **联动只用 `setSelection(index, origin)` + `onSelection`**；不新增 `paneLink`，不新增 `setExternalCursor` / `onCursorChange`。
5. **`group` 只有两个取值**（风险与情绪 / 量价与趋势）；`macd/rsi14/kdjK` 不是 studio 观测，不得给它们编 group。
6. **报告表是六列**，必须保留「分位」；`COLUMNS` 同步改，`TableBlock` 六列合法。
7. **短名匹配最长优先且只计一次**，否则「波动率分位」一个词就能伪造跨组取证。
8. **`barsUsed` 只有一种含义**（未裁切时参与计算的根数），前端不做减法、不反推。
9. **文件名以工作树为准**：`ChartInteraction.tsx`（不是 `.ts`）；新增前端类型必须同步 `web/lib/types.ts`。
10. **高度归属唯一**：CSS 只给外层网格，pane 内高只由 `paneMinHeight` 决定；`data-filled` 必须与 `slotPanes()` 相等。

### 已确认可行的部分（无需返工）

- **产品方向**：三副图并看 + 固定轴 + 光标联动 + 报告跨组取证，是「多角度分析」的最短可信路径；`A13`–`A18` 六条人工验收
  与 `A8`–`A12` 五条量化判据覆盖到位，`A15`（伪造点为 0）、`A16`（跨组可单测）尤其实用。
- **引擎复用面**：`ChartPane` 已声明五个 pane 名（L8），`ChartController` 已有 `SLOT_PANES`（L31）、按容器建 pane（L215–218）、
  `addCustomSeries`（L368/382）、`capturePanes`（L84）、`paneMinHeight`（L806）——本轮是「接线」而不是「造引擎」，工作量比 v3 估计的小。
- **偏好模型**：`version: 3`、三槽位、`oscillator` 作为 `panels[0]` 的派生只读值、v2/v3 双键读取（`chartPreferences.ts` L175–185）
  已按迭代 1 的结论落地，本轮只读不改，`§17.3` 判断正确。
- **单位枚举更正**：`§17.1` 以代码四值枚举为真源（`web/lib/types.ts` L161）是对的，「规格服从实现」在这里是正确的取舍。
- **不做数据库迁移**：`group` / `trend` 是目录与两期读数的纯派生量，符合 `CLAUDE.md` 不变量 2，判断正确。
- **`S15` 来源**：`_free_source_slots` 已把 `S15` 并入保护集合（`report_market_signals.py` L75–90），不再有被误摘的风险。

### 评审未覆盖的事项（移交下游）

- **产品口径 5 项**（§21）：`trend` 阈值、交叉印证措辞由后端固定还是模型自由发挥、窄屏是否彻底等分、PNG 是否含全套三图。
  本评审已把「同一指标禁止重复挂槽」定案，其余四项不阻塞实现，但会改动 `A13`/`A17`/`A18` 的人工标准。
- **视觉验收（A13–A18）**：本节点是文档评审，**未做任何截图核对**；`docs/plans/indicator-studio/screenshots/` 目前不存在，
  色彩、参考线样式、窄屏表现属实现节点的截图验收范围。
- **`A9` 性能基线**：仓库仍无压测脚本，按 §8.6 的声明「补齐前不作门禁」，本轮不改变该结论。
- **既有基线失败**：`api/tests/test_quant_pack.py::test_real_technical_module_integrates_end_to_end_within_budget`（`quant.json`
  超 48 KB）与 `api/tests/test_admin_api.py::test_overview_is_fast_on_20k_users` 在本次改动前即失败，与多视角指标无关，
  属既有基线问题，需另行处理。
