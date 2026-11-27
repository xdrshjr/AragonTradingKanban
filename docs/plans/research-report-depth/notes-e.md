# 实施者 E 笔记（M78 基础 + M82 拼装与校验）

## 1. 给前端（F）的字段表

### 1.1 `ReportQuality.quant`（后端 `schemas/report.py::QuantQuality`，已进响应模型）

经 `GET /reports/{id}` 的 `report.quality.quant` 到达前端；**五章模式 / 老报告没有这个键**，一律 `(q.quant ?? null)`。

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `version` | `string` | `"quant/v1"` |
| `status` | `"ok" \| "partial" \| "unavailable"` | 资讯缺位 / 回测历史不足 ⇒ `partial` |
| `computedMs` | `number \| null` | 诊断用，可能缺省 |
| `inputs` | `{bars, lastBar, adjust, source}` | 冻结的输入口径（K 线联动用 `adjust` / `lastBar` 对账） |
| `news` | `{source, demo, fetched, kept, flagged, fusion} \| null` | |
| `backtest` | `{strategies, trials, minBars, grade} \| null` | `grade ∈ robust/mixed/weak`；历史不足时缺省 |
| `forecast` | `{paths, seed, horizons:number[], calibration:{h,origins,cover80,cover50}} \| null` | |
| `composite` | `{score, coverage, dispersion, stanceLean} \| null` | `coverage` 为百分数（85.0） |
| `interpretation` | `Record<"news"\|"technicals"\|"backtest"\|"outlook"\|"falsifiers"\|"scenario", "model"\|"fallback"\|"none">` | `none` = 该块在本次不适用（如无资讯） |
| `ratingConflict` | `{kind:"direction"\|"conviction"\|"target", stance, lean, score} \| null` | |
| `digest` | 见 1.2 | ≤ 1 KB |
| `levels` | `{kind:"support"\|"resistance", price, basis, touches, distPct}[]`（≤6） | |
| `ledger` | `{originDate, originPrice, h, q:{p5,p25,p50,p75,p95}}[]`（4 行） | |

### 1.2 `quant.digest`（研判一览条，前端不重算）

```jsonc
{ "score": 0.81, "lean": "buy|hold|sell|watch", "coverage": 85.0, "dispersion": 0.48, "suggestedConviction": 2,
  "dims": [ {"id":"fundamentals|valuation|technicals|strategy|news", "label":"基本面", "score":1.2|null,
             "available":true, "direction":"偏多|中性|偏空|数据不足"} ],      // 固定 5 项，顺序同上
  "interval": "1,589.89–1,862.09",   // 3 月 P10–P90（en dash，2 位小数）；无预测时 null
  "intervalText": "3月80%区间（中性漂移）" }
```

维度 chip → 章节跳转：`fundamentals→fundamentals`、`valuation→valuation`、`technicals→technicals`、`strategy→technicals`、`news→news`；整体 → `outlook`。

### 1.3 系统块如何识别（`web/lib/evidence.ts` 应同口径）

- `table`：`caption` 以 `contract.captionPrefix`（`系统计算｜`）开头；
- **`chart`：`chart.title` 同样以 `系统计算｜` 开头**（spec §4.1 只写了 table，实现把 chart 也纳入，便于角标；`band` 图标题 `系统计算｜价格扇形图`）；
- `metrics`：label 序列等于 `contract.metricsLabels[章节id]`；
- 模型写的解读块：`callout`，`tone=insight`，`title` ∈ `contract.interpretations.*.title`（无“系统计算”角标）；
- 系统 callout：`title` ∈ `contract.systemCallouts` 的值（`warn`/`info`），含新增的 `quantUnavailable`、`shortHistory`；
- 系统小标题（`contract.systemHeadings`：要点时间线 / 近期信号 / 策略回测）与证伪条件 heading。

### 1.4 `band` 图数据形态（实际落盘，与 spec §4.4 一致并补充）

`series` 固定 6 条：`历史收盘`、`P5`、`P25`、`P50`、`P75`、`P95`；`labels` = 历史日期（`MM-DD`，最后一根是 T+0）+ 未来 `T+5…T+126`。**衔接点（最后一根历史 K）上 P5…P95 全部取最后收盘**（带在此处收拢），历史段其余 `P*` 为 `null`，未来段 `历史收盘` 为 `null`。`note` 带“中性漂移，不含方向观点；中位数是分布中心，不是目标价”。

### 1.5 新增章节与 keyMetrics

- 章节 id：`news` / `technicals` / `outlook`，顺序见 `FULL_SECTION_ORDER`；标题读契约 `sections.*.title`，短标签 `short`。
- `keyMetrics` 末尾（有空位才加，≤12）追加 `综合评分`、`3月80%区间`、`技术信号`，`sourceRefs=["S4"]`。
- `scenario` 只在 `outlook` 出现；紧随其后的 `paragraph` 以 `分位情景｜` 开头（概率加权情景价说明，**不是目标价**）。
- `rating.targetPrice / upsidePct` 引擎不改写。

## 2. 实施中对 spec / contract 的补充与偏离

| # | 内容 | 处理 |
| --- | --- | --- |
| E-1 | spec §4.1 只规定 table 以 `captionPrefix` 识别；chart / timeline / metrics 也是系统块，幂等拼装需要识别它们 | chart 以 `title` 前缀识别；metrics 以固定 label 序列识别；timeline / bullets 以“系统小标题 + 紧随块”成对识别。契约新增 `systemHeadings` / `scenarioNotePrefix` / `systemCallouts.{quantUnavailable,shortHistory}` |
| E-2 | `callout` 没有 `sourceRefs` 字段，解读块的来源只能写在文本结尾 `[S4]` | 合规判据按“结尾引用”实现，与量价解读一致 |
| E-3 | 回退文案再次进入拼装时不能冒充模型原文 | 回退文案统一以“自动汇总；本次未获得完整的模型解读。”起头，`is_valid_interpretation` 对该前缀恒判不合规 ⇒ 幂等且 `fallback` 状态稳定 |
| E-4 | `3月80%区间` 指标卡 spec 样例是整数（`1,590–1,870`），但接地要求与 facts 同精度 | 实现用 2 位小数（`1,589.89–1,862.09`，≤32 字符）；区间分隔用 en dash，避免被读成负号 |
| E-5 | 校准表“理论覆盖 80%/50%”里的 80 / 50 不在快照语料里（接地缺口） | 文案写“理论值约八成 / 约五成”，不出现裸数字 |
| E-6 | `无风险利率` 命中契约禁语 `无风险` | 假设表改写为“未扣除资金利率” |
| E-7 | `ensure_sections` 在八章模式下仍丢弃模型多写的章节（沿用原行为） | 与 spec §10.3 一致 |
| E-8 | `quality.quant.interpretation` 取值多了 `none`（该块不适用：无资讯 / 历史不足 / 量化异常） | `none` 不降级；前端质量抽屉只列 `fallback` |
| E-9 | 量化整体异常时模型自拟的 `scenario` 与“证伪条件”无从核对 | 不保留（其余普通块保留） |
| E-10 | `ReportSummary.quality` 在 `report_service.to_summary` 里是手工组装的，新键 `quant` 需显式透传 | 已加 `quant=quality_payload.get("quant")`（其余 cost/prompt/clamp/workflow 现状如何，本次未动） |
| E-11 | 日线 < 60 根的判据 | 以 `quant.inputs.bars < 60` 或缺 `tech`（技术面）/ `forecast|fusion|scenario`（综合研判）为准，任一成立该章仅放 `callout(info)「历史不足，技术面与预测未计算」` |

## 3. 文件清单

后端新增：`app/services/report_evidence/{__init__,common,interpretation,recognize,sections,sources,quality,news_blocks,technical_blocks,outlook_blocks,stage}.py`、`app/services/exporter_band.py`、`app/agent/mock_depth.py`。
后端修改：`schemas/report.py`、`report_validator.py`（1249 → 约 1211 行，净减）、`report_market_signals.py`、`numeric_claims.py`（`NON_FACT_KEYS`）、`report_service.py`（透传 `quant`）、`exporter.py`、`agent/mock_runner.py`、`agent/schema_budget.py`（仅注释）、`agent/schemas/report_doc.schema.json`（+`"band"`，18392 → 18412 B，sha1 `71714ac42819`，nodes 659）。
契约：`contracts/report_evidence.json`（新增 `systemHeadings`、`scenarioNotePrefix`、两个 `systemCallouts`）。
测试：`tests/quant_gold.py`（金标快照构造器）、`tests/fixtures/quant_snapshot_gold.json`、`test_report_evidence.py`、`test_report_evidence_grounding.py`、`test_depth_contracts.py`；同步更新 `test_schema_budget.py` / `test_capabilities_api.py` / `test_ask_schema.py` 的字节与 sha1。
