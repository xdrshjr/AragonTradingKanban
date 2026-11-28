# 研报机构级补全（Institutional-Grade Research Report）设计文档 v2

> 状态：**有条件通过**（见 §21），待实现
> 适用仓库：`AragonTradingKanban`（Aragon Research Terminal）
> 上游设计：`docs/plans/research-report-depth/spec.md`（研报深度化 v1，已随提交 `efda870` 落地）
> 本文档是**增量设计**：不重写已落地的深度化框架，只补「为什么现在的研报仍然不够专业」以及「怎么补到顶级量化机构水准」。

---

## 0. 修订记录

| 版本 | 日期 | 变更 | 作者节点 |
| --- | --- | --- | --- |
| v1 | 2026-11-28 | 首版：定位研报七大缺口，给出 12 章信息架构、7 个新增内容模块、矩阵/权益曲线等块扩展、`market_extra` 统一缓存表、4 个新 REST 端点契约、AC-PR-1~AC-PR-44 验收标准 | 架构节点（node #0） |
| v2 | 2026-11-28 | 设计评审（**本节点**）：逐节对照 `report_doc.schema.json`（实测 `18412 B / depth 11 / nodes 659 / headroom 1`）、`schemas/report.py`、`config.py`、`news/lexicon.json`、`contracts/permissions.json`、`web/tests/contract.test.ts` 复核。**就地修复 P0×6**（①12 章与 schema `sections.maxItems=8` 及 `ReportDoc.sections.max_length=8` 硬冲突，且 CLI 真正吃的 `report_doc.schema.json` 完全没进变更清单；②`doc.meta.depthLevel` / `ReportMeta` 两个东西都不存在，`ReportDoc` 顶层 12 键 + `additionalProperties:false` 不可加；③schema 深度余量实测只剩 1 层，新增块型若不扁平将让 CLI `exit 2 result_schema_too_deep`；④`prediction_ledger` 表不存在，台账真源是 `quality_json.quant.ledger`，§13.3 的 DDL 无法执行；⑤§1.2「只加 1 个块」与 §11.1/§16.2 实际 2 个新块自相矛盾；⑥AC-PR-20「所有年化只在 `quant/runtime.py`」今天即不成立——`perf_stats.py:22 TRADING_DAYS=252`、`perf_stats.py:112`、`forecast.py:195 math.sqrt(252.0…)`、`ta_scorecard.py:238 math.sqrt(252)` 全在别处）与 **P1×13**（`impact_lexicon` 的 event_key 与真实 `news/lexicon.json` 的 12 个 id 不符；事件研究无历史事件源；AC-PR-2 章最小块数与 AC-PR-21 预算裁剪互斥；R-1「缺失即 callout」与 §3.1「必须包含 table/metrics」互斥；`Settings` 字段名用大写违反 snake_case+env alias 惯例；新块型未登记 `recognize.py` 会被当模型内容剪枝；`depth_level` 无持久化真源与旧报告默认值；契约 v1→v2 会打破 `contract.test.ts:280/281` 两条既有断言且污染 `web/lib/evidence.ts::DEPTH_SECTION_IDS`；§6.5「若 schema 无 bar」是陈旧判断（`ChartKind` 已含 `bar`）；迁移编号 `00XX` 不存在（链尾 `0016_arena_round2`）且 `alembic.ini` 真源是 `app/db/migrations`；`market_extra` 的 `as_of` 缺时区约定会让同日幂等失效；`metricsLabels` 受「≤12 字符 / 恰 4 项」断言约束未提；§16.5 缺既有 schema 体积/深度/块型金标守卫），另修 **P2×9**。新增 **AC-PR-45~AC-PR-48**、**R-11~R-13**、**M0 前置闸门**。**未改任何源码** | 评审节点（node #1） |

---


## 评审记录（Review Notes）

> 评审人：评审节点（node #1）· 评审对象：本文件 v1 全文（§0–§20）· 产出：**v2**
> 评审维度：可行性（feasibility）· 完整性（completeness）· 一致性（consistency）· 规模适当性（right-sizing）
> 方法：**不采信 v1 的自我陈述**，把每一条「现状是 X」的判断拿到本机代码上重测一遍。
> 关键实测证据按 E-1…E-12 编号，全部可在当前工作区复现。

### E. 实测证据（本机复核，2026-11-28）

| # | v1 的说法 | 本机实测 | 结论 |
| --- | --- | --- | --- |
| E-1 | §3「12 章」，只说改 `FULL_SECTION_ORDER` | `api/app/agent/schemas/report_doc.schema.json`: `properties.sections = {maxItems: 8}`；`api/app/schemas/report.py::ReportDoc.sections = Field(min_length=1, **max_length=8**)` | **12 章在两条真源上都会被拒**（CLI `submit_result` 先拒，Pydantic 后拒） |
| E-2 | §14.1「`doc.meta.depthLevel` 新增」 | `ReportDoc` 类**没有** `meta` 字段，顶层 12 键 `additionalProperties:false`；`grep -r "class ReportMeta" api/app` 命中的是 `web/components/shell/ReportMeta.tsx`（前端组件，非 schema） | `doc.meta.*` **无处可写** |
| E-3 | 「只加 1 个块类型（`matrix`）」 | §11.1 新增 `execSummary`、§14.1 新增 `MatrixBlock`；`BLOCK_TYPES` 已 12 项 | 实为 **2 个**新块，§1.2 与 §11/§14 自相矛盾 |
| E-4 | 隐含「加块型无风险」 | `schema_budget.measure(report_doc.schema.json)` 实测 `bytes=18412, depth=11, nodes=659, ok=True, headroom=**1**`（CLI 上限 `depth 12`） | 深度余量**只剩 1 层**；`$defs.block` 已是 `anyOf` 13 支，任何新块型都必须与前 12 支同层扁平 |
| E-5 | §13.3 `op.add_column("prediction_ledger", …)` | `api/app/models/` 下**无** `prediction_ledger` 表；`api/app/db/migrations/versions/` 链尾是 `0016_arena_round2`；台账真源是 `reports.quality_json.quant.ledger`（`quant/ledger.py` 纯函数 + `depth_runtime.load_prior_ledgers` 从 `quality_json` 读回） | 该 DDL **无表可改**，§13.3 / AC-PR-28 不可执行 |
| E-6 | AC-PR-20「所有年化换算只出现在 `quant/runtime.py`」 | `perf_stats.py:22 TRADING_DAYS = 252`、`perf_stats.py:70/79/107/112`、`forecast.py:195 math.sqrt(252.0 * …)`、`ta_scorecard.py:238 math.sqrt(252)` | 该 AC **今天即不成立**，且与「不重构既有模块」（§20.7）直接冲突 |
| E-7 | §4.2「`impact_lexicon` 覆盖 `classify.py` 全部 `event_key`」 | `news/lexicon.json` 的 `events[].id` 实为 12 个：`guidance, earnings, regulatory, mna, litigation, holdings, contract, dividend, product, mgmt, rating, macro`；另有 `otherEvent` / `researchEvent` 两个伪 id | v1 示例的 `price_hike / capacity_expand / regulatory_fine` **全部不存在** |
| E-8 | §4.3「历史同类事件响应」直接可用 | `news/` 只存**当前窗口**（`news_window_days` 默认 30、`news_keep ≤ 10`），无事件历史归档表 | 事件研究**没有历史事件源**，`min_n=5` 几乎必然 `available:false` |
| E-9 | §14.3「`REPORT_DEPTH_LEVEL: int = 2` 等七个开关」 | `config.py::Settings` 全部字段为 **snake_case**（`quant_enabled`、`news_window_days`、`model_config.env_prefix` 由 `AliasChoices`/env 映射大写名） | 大写字段名会被当成常量而非配置项，`Settings` 收不到 |
| E-10 | §12.1「`version` 从 1 升到 2」 | `web/tests/contract.test.ts:280 expect(EVIDENCE_CONTRACT.version).toBe(1)`、`:281 expect(Object.keys(...sections)).toEqual(['news','outlook','technicals'])`；`web/lib/evidence.ts:31 DEPTH_SECTION_IDS = Object.keys(contract.sections)` | 升版**必破**两条既有断言，且 `DEPTH_SECTION_IDS` 会从 3 章变成 7 章，污染「哪些章是系统拥有」的判据 |
| E-11 | §8.1「北向/两融/龙虎榜用 akshare」 | `market_data/` 只有 `akshare/yfinance/synthetic` 三个 provider，且 `snapshot.py:327` 注释明说「Real PE/PB need shares out + earnings, which the free providers do not give」 | 资金面/同业/财务**无现成数据通道**，v1 未给出获取路径与失败语义的工程量 |
| E-12 | §6.5「若现有 schema 无 `bar` 则用 `matrix` 单行退化」 | `ChartKind = Literal["line","bar","area","scatter","waterfall","band"]`（`schemas/report.py:21`） | 这是**陈旧判断**，`bar` 早已存在，退化分支是死代码 |

### P0 — 阻断性（不修则无法施工）

| id | 位置 | 问题 | 处置（已就地修复） |
| --- | --- | --- | --- |
| **PR-P0-1** | §3 / §14.1 / §16.1 | **12 章与 schema 硬冲突。** `sections` 在 `report_doc.schema.json` 与 `ReportDoc` 两处都是 `maxItems/max_length = 8`。v1 承诺 12 章却没有任何一处提到要改这两个上限，也没把 `api/app/agent/schemas/report_doc.schema.json` 列进 §16.2 变更清单——而它才是 `--result-schema` 真正喂给 CLI 的文件（`snapshot.py:528`、`run_manager.py:601` 都从 `settings.schemas_dir` 取它）。照 v1 施工的结果是：模型返回 12 章 → CLI `submit_result` 拒绝 → run 判 `ready` 但 block 被大面积剪枝，`depth_level=2` 永远拿不到 12 章。 | §3 增加「schema 三处同步」小节，明确 `sections.maxItems: 8 → 12`、`ReportDoc.sections.max_length = 12`、`SECTION_IDS` 同步；§16.2 补 `report_doc.schema.json` 一行；新增 **AC-PR-45** 守卫（`sections.maxItems == len(FULL_SECTION_ORDER_V2)`）。 |
| **PR-P0-2** | §14.1 | **`doc.meta.depthLevel` 无处安放。** `ReportDoc` 无 `meta`，且顶层 `additionalProperties:false`（`StrictModel.extra="forbid"`）。v1 的 `ReportMeta` Pydantic 类在 `api/app/schemas/` 里不存在（`ReportMeta` 是前端组件名），AC-PR-5「`GET /api/reports/{id}` 返回 `meta.depthLevel`」没有载体。 | 改为**不进 doc**：`depthLevel` 落 `reports.quality_json`（与 `quant`/`clamp`/`workflow` 同信封），由 `ReportSummary`/`ReportDetail` 透传；`ReportDoc` 顶层 12 键**一字不改**。新增 **AC-PR-46**（断言 `ReportDoc.model_fields` 键集合不变）。 |
| **PR-P0-3** | §11.1 / §14.1 | **块类型数量自相矛盾且未评估深度预算。** §1.2 说「只加 1 个块」，§11.1 加 `execSummary`、§14.1 加 `matrix`。E-4 实测深度余量只有 **1** 层，`$defs.block.anyOf` 已 13 支。v1 完全没有提「新块型必须与既有块同层扁平、不得再嵌一层对象」这条硬约束，也没有把 `api/tests/test_schema_budget.py:113` 钉死的 `bytes == 18412` 金标列入必改项。 | §1.2 与 §14.1 统一为「**新增 2 个块类型**（`matrix`、`execSummary`）」；§14.1 增加深度预算硬约束小节（新块的所有字段必须是标量或标量数组，禁止再套 object）；§16.5 补 schema 金标更新用例；新增 **AC-PR-47**（`measure().depth <= 12` 且新块型使 `$defs.block.anyOf` 支数 +2）。 |
| **PR-P0-4** | §13.3 / AC-PR-28 | **`prediction_ledger` 表不存在。** E-5 已证。v1 的 `op.add_column("prediction_ledger", …)` 会在 `alembic upgrade` 时直接 `no such table` 崩掉整条迁移链。 | §13.3 改为「**无 DDL 变更**」：`scenarioKey` / `horizonDays` 作为 `quality_json.quant.ledger.rows[]` 的字段扩展（`quant/ledger.py::build_ledger` 已在写 `rows`）；AC-PR-28 改为断言 `quality_json` 内的字段与统计可查。 |
| **PR-P0-5** | §4.2 / §16.1 / AC-PR-6 | **`impact_lexicon` 与真实事件词典对不上。** E-7：真实 `event_key` 是 12 个中文语义 id（`guidance/earnings/regulatory/mna/litigation/holdings/contract/dividend/product/mgmt/rating/macro` + `other` + `research`），v1 举的 `price_hike/capacity_expand/regulatory_fine` 是凭空造的。照 v1 写词典 → 启动期断言（AC-PR-6）**必然失败**，或断言被写成空转。 | §4.2 用真实 12 + 2 个 id 重写映射表骨架；AC-PR-6 改为「遍历 `news/lexicon.json` 的 `events[].id` ∪ `{otherEvent.id, researchEvent.id}`，逐个断言 `impact_lexicon.json` 有映射」。 |
| **PR-P0-6** | AC-PR-20 | **AC-PR-20 今天即不成立。** E-6 实测四处 `252` 换算在 `perf_stats.py` / `forecast.py` / `ta_scorecard.py`。该 AC 要求「grep 断言其他模块无年化换算」，等于要求**重构既有已落地模块**，而 §20.7 明令「不重构既有 `quant/` 模块」——v1 自己的约束互斥。 | AC-PR-20 收窄为「**新增模块**（§16.1 里本轮新建的文件）不得自带年化常数，必须调用 `perf_stats.TRADING_DAYS` 或 `runtime` 的统一口径」；并在 §7.2 注明既有四处为**历史存量**，本轮不动。 |

### P1 — 必修（不改则实现会走偏或返工）

| id | 位置 | 问题 | 处置（已就地修复） |
| --- | --- | --- | --- |
| **PR-P1-1** | §4.3 / AC-PR-10 | **事件研究没有历史事件源。** E-8：`news` 只保留当前窗口（默认 30 天、≤10 条），既无归档表也无回填路径。v1 却要求「过去 N 次同类事件的 1/5/20 日 CAR」，`min_n=5` 在冷启动时**必然**不足。 | §4.3 明确「事件样本来自新增 `market_extra(kind='event_study')` 的**历史事件回填**」，且首版允许 `available:false`；AC-PR-10 增加「冷启动首次运行必须返回 `available:false` + `smallSample` callout，**不得**用当前窗口事件硬凑样本」。 |
| **PR-P1-2** | §3.1 vs AC-PR-21 | **章最小块数与预算裁剪互斥。** §3.1 规定 `technicals` 章 ≥6 块且「必须含敏感性 `matrix`」，AC-PR-2 说「不达标抛错」；AC-PR-21 又说超预算时「跳过敏感性模块」。两条 AC 会在同一份报告上互相判死。 | §3.1 拆成「**硬性块**」与「**尽力块**」两列；敏感性矩阵降为尽力块，被裁剪时以 `callout` 占位且**不计入**最小块数缺口；AC-PR-2 只校验硬性块，AC-PR-21 增加「裁剪后 `validate_doc` 仍通过」。 |
| **PR-P1-3** | §2.3 降级约定 vs §3.1 | **「缺失即 callout」与「必须包含 table/metrics」互斥。** §2.3 说任何数据源不可用就生成 `callout` 且「不静默消失」，§3.1 却要求 `macro` 章「必须含 `metrics`」。数据源全缺时无法同时满足。 | §3.1 每章的「必须包含」改为「**必须包含该章的替代形态**」（`metrics` 或 `callout` 二选一），并在 §2.3 明确「callout 计为有效块」。 |
| **PR-P1-4** | §14.3 | **配置字段命名违反项目惯例。** E-9：`Settings` 全 snake_case，大写环境变量名由 `env_prefix`/`AliasChoices` 映射。v1 写 `REPORT_DEPTH_LEVEL: int = 2` 这类大写字段，Pydantic 会当成类常量而非校验字段，`.env` 里设了也不生效。 | §14.3 全部改为 snake_case（`report_depth_level` / `report_pro_enable_flows` …），并注明「`.env` 用大写名（`REPORT_DEPTH_LEVEL`），代码与小节标题用 snake_case」——与 `quant_enabled/QUANT_ENABLED` 一致。 |
| **PR-P1-5** | §11.1 / §16.2 | **新系统块会被当成模型内容剪枝。** `report_evidence/recognize.py::is_system_block` 决定哪些块是「系统拥有、不受接地/禁用词/剪枝管」。新块型（`matrix`、`execSummary`）若未登记，会走模型内容路径，被接地校验批量替换为 `—` 甚至整块剪掉。v1 的变更清单没有 `recognize.py`。 | §16.2 补 `api/app/services/report_evidence/recognize.py` 一行；§11.1 加「新块构造即标记 `derived: true`，`is_system_block` 必须认它」；新增 **AC-PR-48**。 |
| **PR-P1-6** | §14.3 / AC-PR-1/3/5 | **`depth_level` 无持久化真源与旧报告默认值。** 老报告 `quality_json` 里没有 `depthLevel`，前端与 `validate_doc` 都需要一个确定默认值，否则「旧报告按 level 2 校验」会立刻崩。v1 只说「前端 `?? 默认值`」。 | §13.2 明确「缺省 = **1**（历史报告的深度化版本）」，并在 `validate_doc` 入口按「缺省 1」分流；AC-PR-3 增加「`quality_json` 无 `depthLevel` 的报告按 1 校验通过」。 |
| **PR-P1-7** | §12.1 / AC-PR-44 | **契约升版打破既有断言并污染语义。** E-10 实测两条断言会红；更严重的是 `web/lib/evidence.ts:31 DEPTH_SECTION_IDS = Object.keys(contract.sections)`——`sections` 从 3 章扩到 7 章后，`macro/peers/flows/disclosure` 会被误认为「系统拥有的深度章」，而它们实际由 `assemble_professional` 生成，判据不同。 | §12.1 拆成「`sections` 保持 3 章不动（它只描述**系统实验章**），新增独立键 `proSections` 承载四章新章」；AC-PR-44 改为「`proSections` 键集合与 `reportSections.ts` 一致」；§16.5 明确要**同步修改** `web/tests/contract.test.ts:280/281` 两条断言的方向（`version → 2`，`sections` 仍为 3 项）。 |
| **PR-P1-8** | §6.5 | **陈旧判断导致死分支。** E-12：`ChartKind` 已含 `bar`。 | §6.5 删掉「若现有 schema 无 `bar` 则退化」，直接规定用 `chart(kind="bar")`。 |
| **PR-P1-9** | §13.1 | **迁移编号与目录真源错误。** `alembic.ini:2 script_location = app/db/migrations`，链尾 `0016_arena_round2`；v1 写 `api/alembic/versions/00XX_report_professional.py`——该目录不存在，编号 `00XX` 也不存在。 | §13.1 改为 `api/app/db/migrations/versions/0017_report_professional.py`，`down_revision = "0016_arena_round2"`。 |
| **PR-P1-10** | §13.1 | **`as_of` 无时区约定会让「同日幂等」失效。** 唯一键 `(kind, symbol, as_of)` 若一半写入 UTC 日期、一半写 Asia/Shanghai 日期，同一交易日的两次重算会写成两行。项目已有 `quota_tz = "Asia/Shanghai"` 惯例。 | §13.1 明确 `as_of` 一律取 `settings.quota_tz` 下的**交易日**，并复用 `snapshot.asOf` 的交易日历口径。 |
| **PR-P1-11** | §12.1 `metricsLabels` | **未提既有断言约束。** `web/tests/contract.test.ts:288/290` 断言 `metricsLabels` 每章**恰好 4 项**且每项 **≤12 字符**。v1 只说「追加四章的指标标签数组」。 | §12.1 补「新四章各 4 项、每项 ≤12 字符」，并列出四章标签名。 |
| **PR-P1-12** | §16.5 | **缺既有金标守卫。** `api/tests/test_schema_budget.py:113` 钉死 `bytes == 18412`，`api/tests/test_report_schema.py:18 MAX_SCHEMA_BYTES = 65536`，`web/tests/contract.test.ts` 断言块型 12 项。改 schema/块型必然要同步这些金标，v1 的测试清单一条都没提「更新既有金标」，会造成「新用例绿、老用例红」。 | §16.5 增加「既有金标同步」小节，逐个列出要更新的文件与断言。 |
| **PR-P1-13** | §17.1 / §20.7 | **规模适当性：本轮范围过大。** M1–M12 里同时含 12 个新量化模块 + 3 个新数据域（`fundamentals`/`flow`/`macro`）+ 5 个新前端组件 + 迁移 + 导出 + 契约升版。而 E-11 表明三个新数据域**没有现成数据通道**，是本轮最大的未知量。v1 把它们与「零风险」的量化模块混在一条里程碑主干上，任一新数据域卡住就会拖死整轮。 | §19 插入 **M0 前置闸门**（先验证三个数据域的可得性，不可得则按 `REPORT_PRO_ENABLE_*=False` 降级发布）；把 M6 拆为「M6a 可得性探针」与「M6b 接线」，并把「12 章 → 12 章中 8 章必有实质内容」设为**首版交付线**，避免为凑章数造假。 |

### P2 — 建议修（已一并修订）

| id | 位置 | 问题 | 处置 |
| --- | --- | --- | --- |
| PR-P2-1 | §0 修订记录 | v1 记「研报六大缺口」，正文实为七条 | 改为「七大缺口」 |
| PR-P2-2 | §0 修订记录 | v1 记「14 个新 REST 端点」，正文 §14.2 实为 4 个 | 改为「4 个新 REST 端点」 |
| PR-P2-3 | §4.1 | `is_valid_interpretation` 的 B 级降级规则未说明与「证据全部为 B」的**空证据**边界 | 补「`evidence == []` 走既有 `FALLBACK_LEAD` 路径，不新增分支」 |
| PR-P2-4 | §5.1 | `confidence` 公式「三个判据与阈值距离的归一化最小值」缺可测定义 | 给出显式公式与 `[0,1]` 截断 |
| PR-P2-5 | §7.1 | `expectedShortfall` 定义含糊（「悲观情景的尾部损失」） | 明确为 `bear.ret`（单一悲观情景的收益）而非 CVaR，避免与 `riskmetrics.CVaR` 混淆 |
| PR-P2-6 | §15.3 | `matrix` 窄栏转列表的断点 `420px` 与既有 `layout.ts` 栅格无关联 | 改为「左栏实际宽度 < 420px 时」，并复用 `useScrollEdges`/`Splitter` 的实测宽度而非媒体查询 |
| PR-P2-7 | §17.3 | 人工验收清单第 2 条「影响路径表读不出就是词典不合格」不可判定 | 改为可判定：随机抽 3 行，每行必须能答出「通道 + 方向 + 时间尺度」三要素 |
| PR-P2-8 | §20.5 | 「不给买卖点式交易指令」与 §11.1 的 `rating` 字段无冲突说明 | 补「`rating` 沿用既有 `Stance` 五档，语义是相对评级而非交易指令」 |
| PR-P2-9 | §2.2 | 步骤表第 9 行称导出「必须补」，但 §16.2 只列 `exporter.py`，漏 `export_service.py` 的 Markdown 侧 | §16.2 已含两文件，此处删重复表述 |

### 评审维度小结

- **可行性**：核心量化模块（`regime`/`divergence`/`walkforward`/`scenarios`/`horizon`）**可行**——纯本地 CPU、纯函数、复用 `perf_stats`/`forecast` 已有结构。**不可行的三处**已修：12 章（schema 上限）、`doc.meta`（无载体）、`prediction_ledger`（无此表）。**最大未知量**是三个新数据域（E-11），已用 M0 闸门与 `ENABLE_*` 开关隔离。
- **完整性**：v1 漏了三类边界——① schema 金标与既有断言的同步（PR-P1-12）；② 旧报告 `depthLevel` 缺省值（PR-P1-6）；③ 预算裁剪与最小块数的互斥（PR-P1-2/3）。均已补。
- **一致性**：v1 有三处与仓库现状冲突——`Settings` 命名（E-9）、迁移目录与编号（PR-P1-9）、契约 `sections` 语义（PR-P1-7）。均已按仓库真源改正。
- **规模适当性**：**偏大**。单一 PR 交付 12 模块 + 3 数据域 + 5 组件不现实，已通过 M0 闸门 + 首版交付线（8 章有实质内容）+ 尽力块机制收敛。

---

## 1. 概述（Overview）

### 1.1 要解决的真实问题

现有研报已经具备「深度化」骨架：`api/app/schemas/report.py` 定义了八个章节
（`thesis / news / fundamentals / technicals / valuation / outlook / risks / catalysts`），
`api/app/services/report_evidence/` 会把 `news`、`technicals`、`outlook` 三章用系统实验结果拼装出来，
`api/app/services/quant/` 提供了指标、评分卡、关键位、信号、回测、预测扇形、证据融合与预测台账，
`api/app/services/news/` 提供了抓取、消毒、去重、事件分类与聚合。

但交付到用户眼前的研报，读起来仍然像「一份带了图表的摘要」，而不是机构级研究报告。具体表现为七个可验证的缺陷：

1. **资讯只有「发生了什么」，没有「所以呢」。** `news_blocks.py` 产出的是事件时间线与分布，
   缺少单条新闻的**影响路径**（这条消息通过收入/成本/毛利率/估值倍数/风险溢价的哪一环、朝哪个方向、
   在多长时间尺度上起作用）、缺少**来源分级**（交易所公告 ≫ 财经媒体 ≫ 自媒体），
   也缺少**历史同类事件的实证响应**（过去 N 次同类事件后 1/5/20 日超额收益是多少、样本够不够）。
2. **技术面只有「指标现在是多少」，没有「状态和背离」。** 有 `ta_scorecard.py` 的横截面打分、
   有 `levels.py` 的关键位，但没有**市场状态机**（趋势/震荡 × 低波/高波，四态），
   没有**背离检测**（价格创新高而 RSI/MACD 未创新高），也没有**多周期共振矩阵**（日/周/月三档同向还是打架）。
   而这三件事恰恰是技术分析里唯一有稳定信息量的部分。
3. **回测只有一个「跑出来的数字」，没有可信度。** `backtest.py` + `perf_stats.py` 给出单策略绩效，
   但没有**样本外验证**（walk-forward），没有**参数敏感性**（换个窗口就崩的策略不能写进研报），
   没有**基准对比**（跑赢买入持有多少），没有**资金曲线与回撤分布**，也没有**交易明细的盈亏分布**。
   一个没有样本外和敏感性检验的回测，在机构里是不能出现在客户报告里的。
4. **预测只有区间，没有情景与分层。** `forecast.py` 产出单一置信扇形，
   但机构报告必须回答「乐观/基准/悲观三情景各自的概率、各自的催化与各自的目标价，加权期望是多少」，
   并且要**按 1 周 / 1 月 / 1 季分层**给出，而不是一个笼统的「未来 21 日」。还要给出
   **目标价对 EPS × PE 的敏感性矩阵**（这是买方最想看的一张表）。
5. **缺资金面、情绪面、同业、宏观四个维度。** 一份没有北向/融资融券/龙虎榜、没有换手率历史分位与行业轮动位置、
   没有可比公司估值表、没有大盘与利率环境相对强度分析的研报，无法支撑「估值」与「风险」两章的结论。
   现有 `valuation` 与 `risks` 两章因此只能靠模型自由发挥，反而最容易触发接地校验降级。
6. **没有执行摘要与合规声明。** 顶级报告的第一屏是一张「结论卡」：一句话评级、三个支撑理由、三个主要风险、
   目标价与时间尺度、置信度、数据截止时间。我们的报告第一屏是元信息徽标。也没有评级定义、
   数据口径、免责声明、AI 参与程度披露——这些在真实投研合规里是硬要求。
7. **可信度无法逐条追溯。** 每个数字应该能点开看「来自哪个数据源、截止到哪一天、用什么口径算的」。
   `sources[]` 只绑定文本引用，不绑定数值口径。

### 1.2 为什么这是一次「补全」而不是「重做」

三条不可协商的架构不变量必须原样保留：API 单 worker（`assert_single_worker`）、
Schema 唯一真源是 Alembic、依赖方向单向（后端 → 前端）。
本文档的所有设计都建立在这三条之上：

- 新增章节 id 只是在 `FULL_SECTION_ORDER` 之上**加一层 `depth_level = 2`**，
  `depth_level = 0/1` 的旧报告产物与旧测试完全不受影响；
- 新增的计算全部落在 `api/app/services/` 的新模块里，`routers/` 只做参数与权限编排；
- 新增的表只有一张（`market_extra`，键值 + JSON 载荷 + 过期时间），走 Alembic 迁移，
  不在任何业务代码里 `create_all`；
- **新块类型只加 2 个**（`matrix`、`execSummary`），`chart.kind` 只加 1 个（`equity`），
  其余全部复用已有的 `table / chart / metrics / callout / timeline / bullets` 判别联合成员，
  前端 `ReportRenderer` 的未知块降级路径继续保底。

> **评审修订（PR-P0-3）**：v1 在这里写「只加 1 个块（`matrix`）」，但 §11.1 又引入了
> `execSummary`，两处自相矛盾。**以 2 个为准**：`matrix` 与 `execSummary` 是两份不同的
> 判别联合成员，各有独立字段，不能合并。合并会让 `thesis` 章首块必须背 9 个可空字段，
> 违反 `StrictModel` 的窄形状原则。

> **评审修订（PR-P0-1）**：12 章不是「只改 `FULL_SECTION_ORDER`」就够。`sections` 的
> 容量上限在**三处**真源上都是 8，必须同步放宽到 12，否则模型返回第 9 章时会被
> CLI 的 `submit_result` 直接判 schema 违规（详见 §3.0）。

### 1.3 目标（可判定的四条）

- **G-1**：`depth_level = 2` 的一份完整研报，必须包含 12 个章节、且每章的块数不低于本文 §3 表规定的最小值。
- **G-2**：新闻章里每一条进入报告的资讯，都必须带「影响路径 + 来源等级 + 历史响应（或缺失说明）」三元组。
- **G-3**：技术章的回测结果必须同时给出样本外绩效、参数敏感性矩阵、基准超额、最大回撤与盈亏分布其中至少四项；
  缺任意一项时必须以 `callout` 显式标注原因，而不是静默省略。
- **G-4**：预测章必须给出三情景概率加权目标价、三个时间尺度（1W/1M/1Q）的分层区间、
  以及 EPS×PE 敏感性矩阵；三情景概率之和必须为 1（浮点容差 1e-6），且概率与目标价同号单调。

---

## 2. 技术设计（Technical design）

### 2.1 数据流分层（新增层用 ★ 标出）

```text
market_data/ provider 链 (akshare → yfinance → synthetic)
        │  bars / 复权因子 / 完整性校验
        ▼
snapshot.py  ── 事实底座（价格、成交、区间、交易日历、asOf）
        │
        ├─► quant/  ◆ 量化包 build_quant_pack
        │      series → technical/ta_extra/ta_scorecard/levels/signals
        │      backtest → perf_stats → backtest_report        （已有）
        │      ★ regime / ★ divergence / ★ multiframe          （新增：状态与背离）
        │      ★ walkforward / ★ sensitivity / ★ benchmark     （新增：回测可信度）
        │      ★ drawdown / ★ event_study                     （新增：资金曲线、事件实证）
        │      forecast → ★ scenarios / ★ horizon → fusion     （新增：情景与分层）
        │      ★ riskmetrics / ★ factors / ★ liquidity         （新增：风险与因子）
        │
        ├─► news/   ◆ 资讯包 build_news_pack
        │      fetch → sanitize → dedupe → classify → aggregate
        │      ★ grading（来源分级）
        │      ★ impact（影响路径映射 + 强度）
        │
        ├─► ★ fundamentals/  财务三表趋势 · 杜邦拆解 · 盈利质量 · 可比公司估值
        ├─► ★ flow/          北向 · 融资融券 · 龙虎榜 · 股东户数 · 换手分位 · 行业轮动
        └─► ★ macro/         指数相对强度 · 利率 · 汇率 · 商品相关度
                │
                ▼
        ★ market_extra（统一缓存表：kind + symbol + asOf + payload_json + expires_at）
                │
                ▼
report_evidence/  ◆ run_evidence_stage
        ensure_sections(depth_level) → assemble_evidence → bind_and_clamp_sources
        ★ exec_summary（执行摘要） · ★ disclosure_blocks（合规声明）
        ★ flows_blocks / peers_blocks / macro_blocks（新章节块生成）
                │
                ▼
        validate_doc → build_digest / build_quant_quality → 落库 reports.quality_json
                │
                ▼
        web/components/report/   ReportRenderer 判别联合 + ★ matrix / ★ equity
```

### 2.2 关键代码路径（按真实符号名）

| 步骤 | 入口 | 说明 |
| --- | --- | --- |
| 1 | `run_manager.py`（六阶段推进） | 沿用现有阶段命名，不新增阶段；新计算挂在 evidence 阶段的量化/资讯子步骤内 |
| 2 | `quant/runtime.py::build_quant_pack` | 在既有 pack 组装里追加 `regime / divergence / multiframe / walkforward / sensitivity / benchmark / drawdown / scenarios / horizon / riskmetrics / factors / liquidity` 十二个键 |
| 3 | `news/pack.py::build_news_pack` | 在既有 pack 里追加 `grading` 与 `impact` 两个键，并补 `aggregate` 的权重 |
| 4 | `services/market_extra.py` | 新模块：`get(kind, symbol, as_of)` / `put(...)` / `invalidate(...)`，统一读写 `market_extra` 表 |
| 5 | `report_evidence/sections.py::ensure_sections` | 签名从 `depth: bool` 改为 `depth_level: int`，`FULL_SECTION_ORDER_V2` 只在 level 2 生效 |
| 6 | `report_evidence/stage.py::run_evidence_stage` | 在 `assemble_evidence` 之后、`bind_and_clamp_sources` 之前插入新章节块生成 |
| 7 | `report_evidence/quality.py` | `build_quant_quality` 增加 `professionalCoverage` 子分（12 章块覆盖度） |
| 8 | `report_service.py` + `report_validator.py::validate_doc` | 校验新增章节的最小块数、情景概率和为 1、矩阵行列标签非空 |
| 9 | `exporter.py` / `export_service.py` | HTML/Markdown 导出需渲染 `matrix` 与 `equity`，否则导出静默丢块（必须补） |

### 2.3 时序（一次生成的 evidence 阶段）

```text
run_manager 进入 evidence 阶段
  │
  ├─ snapshot 已就绪（bars + 交易日历 + asOf）
  ├─ quant_pack  = build_quant_pack(snapshot, ...)            # 含 12 个新键
  ├─ news_pack   = build_news_pack(snapshot, ...)             # 含 grading / impact
  ├─ fundamentals = build_fundamentals(snapshot)              # ★ 新包，缺失返回 None
  ├─ flows        = build_flows(snapshot)                     # ★ 新包，缺失返回 None
  ├─ macro        = build_macro_context(snapshot)             # ★ 新包，缺失返回 None
  │
  ├─ model 阶段产出 5 个核心章节（thesis/fundamentals/valuation/risks/catalysts）
  │
  ├─ ensure_sections(doc, depth_level=2)     # 12 章骨架，空块可后填
  ├─ assemble_evidence(doc, ...)             # 既有：news/technicals/outlook
  ├─ ★ assemble_professional(doc, ...)       # 新增：flows/peers/macro/scenarios/disclosure
  ├─ ★ build_exec_summary(doc, ...)          # 新增：置顶结论卡
  ├─ bind_and_clamp_sources(...)             # 既有：来源绑定 + 越界裁剪
  ├─ validate_doc(...)                       # 既有 + 新规则
  └─ build_digest / build_quant_quality      # 既有 + professionalCoverage
```

**降级约定（贯穿全文）**：任何新数据源不可用时，对应块**不静默消失**，
而是生成一个 `callout`（tone = `system`），文案取自 `contracts/report_evidence.json` 的 `systemCallouts`，
并把章节计入 `quality.missingSections`。理由：一份「少了资金面但不说」的报告比「明确说资金面拿不到」更危险。

---

## 3. 章节信息架构 v2（12 章）

### 3.0 前置：`sections` 容量上限必须在三处同步放宽（PR-P0-1）

**这是本设计最容易被漏掉、也最容易造成「看起来做了但一份 12 章报告都产不出来」的一步。**

`sections` 数组的 `maxItems` 今天在**三个真源**上都写死为 **8**：

| # | 真源 | 现状（实测） | 本轮必须改为 |
| --- | --- | --- | --- |
| 1 | `api/app/agent/schemas/report_doc.schema.json` → `properties.sections` | `{"type":"array","minItems":1,"maxItems":8}` | `maxItems: 12` |
| 2 | `api/app/schemas/report.py::ReportDoc.sections` | `Field(min_length=1, max_length=8)` | `max_length=12` |
| 3 | `api/app/schemas/report.py::FULL_SECTION_ORDER` / `DEPTH_SECTION_IDS` | 8 个 id | 追加 `FULL_SECTION_ORDER_V2`（12 个 id） |

**为什么 #1 最关键**：`report_doc.schema.json` 是 `--result-schema` 真正喂给 CLI 的文件
（`snapshot.py:528` 与 `run_manager.py:601` 都从 `settings.schemas_dir` 取它）。模型产出
第 9 个章节时，**CLI 的 `submit_result` 会先判 schema 违规**——此时 Python 侧的
`ReportDoc` 校验还没轮到。表现是：run 标记 `ready`、`quality.prunedBlocks` 悄悄上涨、
`depth_level=2` 永远拿不到 12 章，而所有单测都是绿的（因为单测用的是进程内 Pydantic）。

**同步纪律（不可省）**：

1. 改 schema 后必须重跑 `schema_budget.measure()`：当前实测
   `bytes=18412, depth=11, nodes=659, headroom=1`，CLI 上限 `depth 12`。
   `maxItems: 8 → 12` 只改**标量值**、不增加嵌套层，`depth` 不变；`bytes` 增量 < 10 B。
2. 必须更新 `api/tests/test_schema_budget.py:113` 钉死的 `assert budget.bytes == 18412`
   ——这是金标，不改必红。
3. 工作区副本按**字节**复制（`write_schema_copy`），`assert_schema_identity()` 会校验
   `workspace/schema.json` 与 `schemas/report_doc.schema.json` 字节一致；schema 漂移会让
   spawn 前的闸门直接拒绝，而不是等到模型跑完才发现。

`depth_level` 三档：

| level | 章节 | 用途 |
| --- | --- | --- |
| 0 | `thesis / fundamentals / valuation / risks / catalysts`（5 章，`CORE_SECTION_IDS` 不变） | 模型自由撰写的最小报告 |
| 1 | 上述 5 章 + `news / technicals / outlook`（8 章，即现状） | 上一轮落地的深度化 |
| 2 | 12 章（本文档新增 `macro / peers / flows / disclosure`，并重排顺序） | 机构级 |

```python
CORE_SECTION_IDS = ("thesis", "fundamentals", "valuation", "risks", "catalysts")   # 不变
DEPTH_SECTION_IDS_V1 = ("news", "technicals", "outlook")                            # 不变
DEPTH_SECTION_IDS_V2 = ("macro", "peers", "flows", "disclosure")                    # 新增

FULL_SECTION_ORDER_V2 = (
    "thesis",      # 投资结论
    "macro",       # 宏观与市场背景
    "news",        # 资讯与事件
    "fundamentals",# 基本面与财务
    "peers",       # 同业对比与相对估值
    "technicals",  # 技术面与策略回测
    "valuation",   # 估值
    "flows",       # 资金面与市场情绪
    "outlook",     # 综合分析与预测
    "risks",       # 风险
    "catalysts",   # 催化剂日历
    "disclosure",  # 数据口径与合规声明
)
```

**为什么是这个顺序**：结论先行（thesis）→ 环境（macro）→ 事实（news/fundamentals/peers）→
证据（technicals/valuation/flows）→ 推断（outlook）→ 反面（risks）→ 时间表（catalysts）→ 免责（disclosure）。
这是买方阅读路径：先决定要不要继续读，再看环境，再看硬事实，最后看推断与风险。

### 3.1 每章的最小块构成（`validate_doc` 硬校验，`AC-PR-2`）

> **评审修订（PR-P1-2 / PR-P1-3）**：v1 这一节有两个会让 AC 互相判死的缺陷：
> ① 把「参数敏感性矩阵」列为 `technicals` 章的**必须**块，而 `AC-PR-21` 又说
> 超预算时**跳过**敏感性模块——同一份报告无法同时满足；
> ② 每章「必须包含 `metrics`」与 §2.3 的「数据源不可用即生成 `callout`、不静默消失」
> 互斥——数据源全缺时既不能没有 `metrics`，又不能凭空造数。
>
> 修法：把每章的块拆成 **硬性块（required）** 与 **尽力块（best-effort）** 两列。
> `validate_doc` 只校验硬性块；尽力块被裁剪时以 `callout` 占位，且**不计入**缺口。
> 「必须包含」的语义统一为「`metrics` **或** 该章的 `callout` 替代形态」。

| # | 章节 id | 标题（中文） | 最小块数 | 硬性块（required） | 尽力块（best-effort，缺则以 `callout` 占位） |
| --- | --- | --- | --- | --- | --- |
| 1 | `thesis` | 投资结论 | 2 | `execSummary`（新块，见 §11）、`metrics`（评级/目标价/时间尺度/置信度） | `bullets`（三条支撑理由） |
| 2 | `macro` | 宏观与市场背景 | 1 | `metrics` **或** `callout`（缺失说明） | `table`（四项敏感度明细） |
| 3 | `news` | 资讯与事件 | 2 | `timeline`（事件时间线）、`insight`（资讯解读） | `table`（影响路径表）、`callout`（事件研究小样本说明） |
| 4 | `fundamentals` | 基本面与财务 | 2 | `metrics` **或** `callout`、`insight` | `table`（三表趋势） |
| 5 | `peers` | 同业对比与相对估值 | 1 | `table` **或** `callout` | `matrix` 或 `chart`（相对估值分位） |
| 6 | `technicals` | 技术面与策略回测 | 4 | `metrics`（状态机 + 评分卡）、`table`（关键位/信号）、`matrix`（多周期共振）、`insight`（技术面） | `chart`（权益曲线 + 回撤）、`matrix`（参数敏感性）、`insight`（回测） |
| 7 | `valuation` | 估值 | 1 | `table` **或** `matrix` **或** `callout` | `insight` |
| 8 | `flows` | 资金面与市场情绪 | 2 | `metrics` **或** `callout`（`missingFlows`）、`insight` | `chart`（资金流序列） |
| 9 | `outlook` | 综合分析与预测 | 3 | `chart`（band，三情景扇形）、`metrics`（概率加权目标价、三尺度区间）、`table`（情景表） | `callout`（证伪条件）、`insight` |
| 10 | `risks` | 风险 | 2 | `table`（风险矩阵：VaR/CVaR/回撤/暴露）、`insight` | `callout`（证伪条件） |
| 11 | `catalysts` | 催化剂日历 | 2 | `timeline`（未来 90 日催化）、`insight` | — |
| 12 | `disclosure` | 数据口径与合规声明 | 2 | `table`（数据源与 asOf）、`callout`（免责与 AI 披露） | — |

**三章特殊说明**：

- **`thesis` 的最小块数是 2 而不是 3**：v1 把 `bullets`（三条支撑理由）也列为硬性，
  但 §11.1 规定「每条 `reason` 必须反查到至少一个 `sourceId`，否则该条被剔除」。
  在资讯极少的标的上前两条理由可能全被剔除，此时强制 `bullets` 存在会逼系统造假。
  `execSummary.reasons` 已经承载了「三条理由」，`bullets` 只是它的展开视图，降为尽力块。
- **`news` 的影响路径表是尽力块**：`impact_lexicon.json` 覆盖度不足或 `rationale` 数字
  接地失败时，该行会降级为定性描述（§4.2 算法第 4 步），整张表可能不足以构成一张
  `table`。此时以 `callout` 说明「本次无可用影响路径映射」，`timeline` + `insight` 仍构成硬性块。
- **`disclosure` 无尽力块**：这一章完全由系统生成（`snapshot["sources"]` + 契约文案），
  不受任何数据源可用性影响，是 12 章里唯一**保证不降级**的章节（`AC-PR-38`）。

### 3.2 首版交付线（right-sizing，回应 PR-P1-13）

12 章**结构齐全**与 12 章**都有实质内容**是两件事。三个新数据域（`fundamentals` / `flow` / `macro`）
今天**没有现成数据通道**（实测证据 E-11：`market_data/` 只有 `akshare`/`yfinance`/`synthetic`
三个 provider，且 `snapshot.py:327` 明说免费源拿不到 PE/PB 所需的股本与盈利）。

因此定义**可验收的交付线**，而不是「12 章都填满」：

| 交付线 | 判据 | 何时达成 |
| --- | --- | --- |
| **L-A 结构线**（M1 后可验） | `depth_level=2` 报告**恰好 12 章**，顺序等于 `FULL_SECTION_ORDER_V2`，每章硬性块齐全 | M1 完成即达成 |
| **L-B 实质线**（M7 后可验） | 12 章中**至少 8 章**含系统实算块（非纯 `callout`），且 `professionalCoverage.score >= 0.75` | M7 完成即达成 |
| **L-C 完整线**（M12 后可验） | 12 章全部含实质内容；缺失章只允许是数据域确实不适用（如非 A 股的 `flows`） | M12 完成 |

**禁止为凑章数造假**：任何一章在数据不可得时必须输出 `callout` 并计入
`professionalCoverage.missing`，不得用合成/随机序列填充（§10 已明令）。
L-B 的 8 章阈值正是为此设的——它允许三到四章诚实地降级，同时保证报告不是空壳。


---

## 4. 内容模块 A：资讯与事件（`news/`）

### 4.1 来源分级 `news/grading.py`

```python
SOURCE_GRADES = {"S": 3, "A": 2, "B": 1}   # S 最高

def grade_source(*, provider: str, url: str | None, publisher: str | None) -> str:
    """返回 'S' | 'A' | 'B'。只做确定性映射，不做模型判断。"""
```

映射表（配置化，写在 `contracts/report_evidence.json` 的 `newsGrading` 键，前后端共用）：

| 等级 | 判据 | 示例 provider/publisher |
| --- | --- | --- |
| S | 交易所公告、监管披露、公司公告 | `sse_disclosure`、`szse_disclosure`、`cninfo` |
| A | 主流财经媒体、券商研究所公开摘要 | `eastmoney`、`sina_finance`、`cls`、`yicai` |
| B | 其余聚合源、无 publisher、无 url | 兜底 |

规则：
- `url is None` → 强制 `B`（无法核验源）。
- 报告中 `B` 级资讯**不得**作为唯一证据支撑一条结论；若某条 insight 的证据全部为 `B`，
  `is_valid_interpretation` 返回 False，该段降级为 `callout`（沿用现有解读校验路径）。
- `aggregate` 计权：`S=1.0, A=0.6, B=0.25`，用于计算「资讯质量分」。

### 4.2 影响路径 `news/impact.py`

```python
@dataclass(frozen=True)
class ImpactPath:
    event_key: str          # 事件分类键，来自 classify.py 的输出
    channel: str            # revenue | cost | margin | multiple | risk_premium | liquidity
    direction: int          # -1 | 0 | +1
    strength: int           # 1..3
    horizon_days: int       # 5 | 20 | 60
    rationale_template: str # 必须含 {placeholder}，由数值接地填充
```

`build_impact(items: list[NewsItem], snapshot: dict) -> dict` 返回：

```python
{
  "rows": [                          # 每行 = 一条资讯 × 一条影响路径
    {"itemKey": "...", "title": "...", "grade": "S",
     "channel": "margin", "direction": 1, "strength": 2, "horizonDays": 20,
     "rationale": "..." }
  ],
  "channelSummary": [                # 按通道聚合，用于 table 的合计行
    {"channel": "margin", "netDirection": 1, "weightedStrength": 2.4, "count": 3}
  ],
  "coverage": {"itemsTotal": 24, "itemsWithPath": 11, "gradedS": 2}
}
```

算法（确定性、可测）：
1. 对每条 `NewsItem`，用 `classify.py` 的 `event_key` 查 `news/impact_lexicon.json`，
   得到候选通道列表（一个事件可映射多条通道，例如「提价」→ `revenue(+2)` + `margin(+3)`）。
2. 通道方向可被**数值证据**翻转：若资讯文本含「下调/不及预期/亏损」等否定词前缀，
   `direction *= -1`（词表在 lexicon 的 `negators`）。
3. `weightedStrength = round(Σ grade_weight × strength / Σ grade_weight, 1)`。
4. `rationale` 里的每个数字占位符，只允许填入 `snapshot` 里存在的数字（复用
   `numeric_claims.py` 的接地机制）；填不上就抛 `ValueError`，由上层把该行降级为不带数字的定性描述。

`impact_lexicon.json` 结构（**事件键必须与真实 `news/lexicon.json` 对齐**）：

```json
{
  "version": 1,
  "negators": ["下调", "不及预期", "低于", "亏损", "减持", "终止", "处罚", "召回"],
  "events": {
    "guidance":    {"paths": [{"channel": "revenue", "direction": 1, "strength": 2, "horizon_days": 60},
                              {"channel": "margin",  "direction": 1, "strength": 3, "horizon_days": 60}]},
    "earnings":    {"paths": [{"channel": "margin",  "direction": 1, "strength": 3, "horizon_days": 20}]},
    "regulatory":  {"paths": [{"channel": "risk_premium", "direction": 1, "strength": 3, "horizon_days": 20}]},
    "mna":         {"paths": [{"channel": "multiple", "direction": 1, "strength": 2, "horizon_days": 60}]},
    "litigation":  {"paths": [{"channel": "risk_premium", "direction": 1, "strength": 2, "horizon_days": 20}]},
    "holdings":    {"paths": [{"channel": "liquidity", "direction": 1, "strength": 2, "horizon_days": 5}]},
    "contract":    {"paths": [{"channel": "revenue", "direction": 1, "strength": 3, "horizon_days": 60}]},
    "dividend":    {"paths": [{"channel": "multiple", "direction": 1, "strength": 1, "horizon_days": 20}]},
    "product":     {"paths": [{"channel": "revenue", "direction": 1, "strength": 2, "horizon_days": 60},
                              {"channel": "cost",    "direction": -1, "strength": 1, "horizon_days": 60}]},
    "mgmt":        {"paths": [{"channel": "risk_premium", "direction": 1, "strength": 2, "horizon_days": 20}]},
    "rating":      {"paths": [{"channel": "multiple", "direction": 1, "strength": 2, "horizon_days": 20}]},
    "macro":       {"paths": [{"channel": "risk_premium", "direction": 1, "strength": 1, "horizon_days": 60}]},
    "other":       {"paths": []},
    "research":    {"paths": []}
  }
}
```

> **评审修订（PR-P0-5）**：v1 示例里的 `price_hike` / `capacity_expand` / `regulatory_fine`
> **在真实仓库里一个都不存在**。实测 `api/app/services/news/lexicon.json` 的
> `events[].id` 就是上面这 12 个语义 id：`guidance, earnings, regulatory, mna, litigation,
> holdings, contract, dividend, product, mgmt, rating, macro`，另有 `otherEvent.id = "other"`
> 与 `researchEvent.id = "research"` 两个兜底伪 id。
>
> 若照 v1 的假 id 写词典，`AC-PR-6` 的启动期断言**必然失败**（或被迫写成永真的空断言，
> 那比失败更糟——它会让「影响路径表永远只有几行」这个最常见的假完善骗过评审）。
>
> `other` / `research` 给**空 `paths`** 是有意的：`other` 表示「未识别事件」，
> 给它编一条路径等于凭空断言因果关系；`research` 是券商研报摘要，本身就是二手观点，
> 不能当作独立事件。两者都会在表里以「未映射（原因：未识别事件/二手观点）」呈现，
> 并计入 `coverage.itemsWithPath` 的分母而不补分子——**缺口可见**。

**词典覆盖度是硬指标**：`news/lexicon.json` 的 `events[].id` ∪ `{otherEvent.id, researchEvent.id}`
中的每一个，`impact_lexicon.json` 必须都有键（允许空 `paths`），否则启动期断言失败
（`AC-PR-6`）。理由：静默没映射的事件会让「影响路径表」看起来永远只有几行，
是最容易骗过评审的假完善。


### 4.3 历史同类事件响应 `quant/event_study.py`

这是资讯章里最具机构味道的一块：把「历史上类似事件发生后股价怎么走」量化出来。

```python
def run_event_study(
    bars: list[Bar],
    events: list[tuple[str, date]],   # (event_key, 发生日)
    *,
    horizons: tuple[int, ...] = (1, 5, 20),
    est_window: int = 120,
    min_n: int = 5,
) -> dict:
    """返回 {horizon: {mean, median, hitRate, n, tStat}} 或 {"available": False, "reason": ...}"""
```

算法：
1. 事件日 `t0` 取事件发布后的**第一个交易日**（若发布在收盘后，顺延一日——避免前视偏差）。
2. 超额收益 `AR_t = r_t - r_market_t`；`r_market_t` 用 `sh000300` 同区间收益；
   拿不到基准时退化为**去均值收益** `r_t - mean(r, est_window)`，并在结果里标 `benchmark: "demeaned"`。
3. `CAR_h = Σ_{t=1..h} AR_t`。
4. 统计：`n`、`mean`、`median`、`hitRate = count(CAR_h > 0)/n`、`tStat = mean / (std/√n)`。
5. `n < min_n` → `{"available": False, "reason": "同类事件样本不足（n=3 < 5）"}`，
   上层生成 `callout`，**不编数**。

输出块：一个 `table`（行 = 事件类型，列 = 1/5/20 日均值、胜率、样本数、t 值），
并在表下用 `callout` 标注「样本量与显著性说明」。

> **评审修订（PR-P1-1）：事件研究的样本从哪来 —— v1 没回答，而这是它必然跑空的原因。**
>
> 实测：`news/` 只保留**当前窗口**（`news_window_days` 默认 30、`news_keep ≤ 10`，
> 见 `config.py`），既没有事件历史归档表，也没有回填路径。也就是说，冷启动时
> `events` 列表最多只有最近 30 天的几条，而 `min_n = 5` 要求**同类事件**至少 5 个样本
> ——几乎必然是 `available: false`。
>
> v1 把这个口子留着不说，实现时最可能的两种走法都很糟：①把当前窗口的 1~2 条事件
> 硬凑成样本（编数，违反本项目最核心的诚实原则）；②静默删掉这张表（看起来"做了"，
> 实际从未出现）。
>
> **修法（分三层，逐层降级，全部可见）**：
>
> | 层 | 样本来源 | 冷启动行为 | 呈现 |
> | --- | --- | --- | --- |
> | L1 首选 | `market_extra(kind="event_study")` 中**已回填**的历史事件（同一标的、同 event_key） | 无回填 → 落到 L2 | 完整 `table`（各 horizon 均值/胜率/样本数/t 值） |
> | L2 次选 | 当前 `news_pack` 窗口内的事件（样本必然 < 5） | 恒触发 | `callout(smallSample)`，文案含真实 `n` 与「需累积 N 个交易日历史事件」 |
> | L3 兜底 | 无任何事件 | 恒触发 | `callout(smallSample)`，文案「本标的暂无可比历史事件样本」 |
>
> **历史事件回填是本设计的显式交付项，不是隐含假设**：新增
> `api/app/services/news/archive.py::archive_events()`，在每次 run 结束时把本次
> `news_pack` 的事件 `(symbol, event_key, 发布日, 来源等级)` 追加进
> `market_extra(kind="event_study")`（`expires_at` 按 §13.1 的 `event_study` 档 = 7 天续期，
> 或改为不设过期、只由 sweep 按容量清理）。这样每跑一次研报就积累一批样本，
> 大约 5~10 次生成后 L1 才会真正可用。
>
> **必须诚实的地方**：`reason` 字段要把「真实 n」和「当前处在哪一层」都写出来，
> 例如 `"同类事件样本不足（n=2 < 5，已累积 2/5，来源 L2 当前窗口）"`。用户看到的是
> 一条**可解释的降级**，而不是一张空表或一个编造的数字。


---

## 5. 内容模块 B：技术面（状态 / 背离 / 多周期）

### 5.1 市场状态机 `quant/regime.py`

```python
def classify_regime(bars: list[Bar], *, lookback: int = 250) -> dict:
    """四态状态机：trend_up / trend_down / range_low_vol / range_high_vol"""
```

判定（全部确定性阈值，写进 config，允许 `Settings` 覆盖）：

| 维度 | 指标 | 阈值 |
| --- | --- | --- |
| 趋势 | `ADX(14)` | `≥ 25` 判为有趋势；`< 20` 判为无趋势；中间沿用前值（滞后平滑） |
| 趋势方向 | `MA20` 斜率（对 `t` 回归 20 日） | `> +0.05%/日` 为上升 |
| 波动 | 20 日已实现波动率的 250 日分位 `pct` | `pct ≥ 0.7` 高波；`≤ 0.3` 低波 |

输出：

```python
{"regime": "range_high_vol", "label": "震荡·高波",
 "adx": 17.4, "ma20Slope": -0.0002, "volPct": 0.83,
 "since": "2026-10-14", "persistenceDays": 31,
 "confidence": 0.72}
```

`since` = 当前状态连续保持的起始日（回扫历史逐日判定得到），`persistenceDays` 是它的天数差。
`confidence` = 三个判据与阈值距离的归一化最小值（离阈值越远越自信，区间 `[0,1]`）。

**表达方式**：不是新块，而是一个 `metrics` 组（4 个指标：状态、ADX、波动分位、持续天数）
+ 一句 `insight`「当前处于震荡高波状态，已持续 31 个交易日，历史上该状态平均 24 日转出」。

### 5.2 背离检测 `quant/divergence.py`

```python
def detect_divergence(bars: list[Bar], indicator: Series, *, k: int = 2, lookback: int = 60,
                      min_gap: int = 5) -> list[dict]:
    """分形极值（左右各 k 根）配对，检测顶/底背离。"""
```

算法：
1. 用 `k=2` 分形法找摆动高点 `H = [h1, h2, ...]`（`high[h] > high[h±1], high[h±2]`），低点同理。
2. 取 `lookback` 内最后两个高点 `h1 < h2`，且 `h2 - h1 ≥ min_gap`。
3. **顶背离**：`price[h2] > price[h1] * 1.002` 且 `ind[h2] < ind[h1]`，强度
   `strength = clamp(1 + |ind 跌幅%| + (price 涨幅%), 1, 3)`。
4. 底背离对称。
5. 对 `RSI(14)`、`MACD` 柱、`OBV` 三个指标各跑一次，输出可合并的列表。

输出：

```python
[{"kind": "top", "indicator": "rsi", "fromIndex": 41, "toIndex": 58,
  "priceFrom": 1725.4, "priceTo": 1788.9, "indFrom": 68.2, "indTo": 61.4,
  "strength": 2, "asOf": "2026-11-24"}]
```

**展示**：`callout`（tone `warn`，仅当存在强度 ≥ 2 的背离）+ 在 `table`（关键位/信号）里追加一行。

### 5.3 多周期共振 `quant/multiframe.py`

```python
def resonance(bars: list[Bar]) -> dict:
    """日/周/月三档趋势打分，返回 -3..+3 的共振分与 3×3 矩阵。"""
```

单周期打分 `score(tf)`（由日线重采样得到周/月）：
- `close > MA20 > MA60` → `+1`；`close < MA20 < MA60` → `-1`；其余 `0`。
- 再叠加 `MACD` 柱符号：同向再 `±1` 限幅到 `±1`？——**不**，保持简洁：单周期取值只有 `-1 / 0 / +1`。

共振分 `resonance = s_d + s_w + s_m`，取值 `-3..+3`。

矩阵（`matrix` 块）：

```
            周线 -1   周线 0   周线 +1
日线 +1 │  打架     待确认    共振向上
日线  0 │  下行     中性      上行
日线 -1 │  共振向下 待确认    打架
```

单元格填的是**该组合的历史占比与后续 20 日均值收益**（用本标的近 5 年数据回算），
这样「打架」两个字才有实证含义，而不是空话。若某单元格样本 `< 20` 天，填 `—` 并计入 `callout`。

---

## 6. 内容模块 C：策略回测可信度（`quant/`）

现有 `backtest.py`（执行与成本）、`perf_stats.py`（绩效）、`strategies.py`（策略集）、
`backtest_report.py`（报告）保留不动，新增五个模块做「可信度层」。

### 6.1 样本外验证 `quant/walkforward.py`

```python
def walk_forward(bars: list[Bar], strategy: str, params: dict, *,
                 folds: int = 4, is_ratio: float = 0.7,
                 mode: str = "rolling") -> dict:
    """滚动/锚定两种切分，返回 OOS 拼接绩效与各折明细。"""
```

- 切分：把样本按时间切成 `folds + 1` 段；第 `i` 折用前 `is_ratio` 段做参数选择，
  下一段做 OOS。`mode="rolling"` 窗口滑动，`mode="anchored"` 起点固定。
- 每折在 `is` 段内对参数网格做**粗搜**（网格在 `strategies.py` 里为每个策略声明，见 §6.2），
  选 IS 夏普最高的参数，然后原样应用到 OOS。
- 输出：

```python
{"mode": "rolling", "folds": [
   {"fold": 1, "isRange": ["2021-01-04","2022-10-11"], "oosRange": ["2022-10-12","2023-06-30"],
    "bestParams": {"fast": 10, "slow": 30}, "isSharpe": 1.42, "oosSharpe": 0.61},
   ...],
 "oosConcatenated": {"sharpe": 0.58, "cagr": 0.112, "maxDrawdown": -0.213,
                     "trades": 96, "winRate": 0.47, "profitFactor": 1.31},
 "overfitGap": 0.84}   # IS 平均夏普 - OOS 夏普；> 0.8 视为过拟合警报
```

**过拟合闸门**：`overfitGap > 0.8` → 技术章必须出现 `callout`（`overfit`），
且该策略的结论不得进入 `thesis` 章的支撑理由（`AC-PR-14`）。

### 6.2 参数敏感性 `quant/sensitivity.py`

```python
def sensitivity(bars: list[Bar], strategy: str, grid: dict[str, list], *,
                metric: str = "sharpe") -> dict:
    """二维网格 → 矩阵块。三参数以上时冻结其余参数并给出二维切片。"""
```

- 网格由 `strategies.py` 每个策略的 `param_grid` 声明（最多两维主力参数），
  每维 5 个取值 → 5×5 = 25 次回测，单次回测已有成本模型，需限制总耗时（见 §18 风险 R-3）。
- 稳健性分数 `robustness = median(grid) / max(grid)`，`< 0.4` 视为「孤岛最优」，
  同样触发 `callout`。
- 输出到 `matrix` 块：行/列是参数取值，单元格是 `metric` 值，配色按分位数分档（见 §15.3）。

### 6.3 基准对比 `quant/benchmark.py`

```python
def compare_benchmarks(equity: Series, bars: list[Bar], *, benchmarks=("buy_hold", "sh000300")) -> dict:
    """返回 {name: {cagr, sharpe, maxDrawdown, excessCagr, excessSharpe, beta, alpha}}"""
```

- `buy_hold`：同区间买入持有，成本只算一次（含印花税卖出侧视为不卖→只算佣金+滑点）。
- `sh000300`：拿不到指数数据时该基准项返回 `None` 并在表里显示 `—`（**不做合成指数冒充**）。
- `alpha` / `beta`：对日收益做 OLS，`beta = cov(r_s, r_b)/var(r_b)`，`alpha = mean(r_s) - beta*mean(r_b)`，
  年化 × 252。

### 6.4 资金曲线与回撤 `quant/drawdown.py`

```python
def equity_and_drawdown(equity: Series) -> dict:
    """返回 {equity: [...], drawdown: [...], top5Drawdowns: [...], recoveryDays: int|None}"""
```

- `equity` 归一化到 1.0 起。
- `drawdown_t = equity_t / cummax(equity)_t - 1`。
- 前 5 大回撤：区间、深度、持续天数、是否已修复。
- 输出到 `chart` 块（`kind = "equity"`，见 §15.2），双轴：上权益、下回撤填充。

### 6.5 交易盈亏分布 + 事件研究（`event_study.py` 见 §4.3）

交易明细已由 `backtest.py` 产出。此处只加聚合：`table`（胜率、盈亏比、平均持仓天数、
最大单笔盈利/亏损、连续亏损最长笔数），并配一个小 `chart`（盈亏分布直方图，`kind = "bar"`）。

> **评审修订（PR-P1-8）**：v1 在这里写「若现有 schema 无 `bar` 则用 `matrix` 单行退化
> ——实现时以 `web/lib/blocks.ts` 实际枚举为准」。这是一条**陈旧判断**：
> `api/app/schemas/report.py:21` 实测 `ChartKind = Literal["line", "bar", "area",
> "scatter", "waterfall", "band"]`，`bar` 早已存在且在 `web/lib/blocks.ts` 里已渲染。
> 按 v1 的写法实现，会多写一条永远走不到的退化分支，并在评审时制造「这里是不是没验证过」的疑问。
> **直接规定用 `chart(kind="bar")`**，不需要退化。


---

## 7. 内容模块 D：综合分析与预测（`quant/`）

### 7.1 三情景概率加权 `quant/scenarios.py`

```python
def build_scenarios(bars: list[Bar], forecast: dict, *, horizons=(5, 21, 63)) -> dict:
```

情景定义（**硬约束**：概率和为 1，目标价与概率同号单调）：

| 情景 | 触发条件 | 目标价构造 | 默认概率 |
| --- | --- | --- | --- |
| `bull` | 突破 90 日高点且量能 > 1.2×20 日均量 | `S0 * exp(μ_bull * T)`，`μ_bull = p90(fhs) ` | 0.25 |
| `base` | 当前状态延续 | 预测中位数（`fusion` 输出） | 0.50 |
| `bear` | 跌破 90 日低点 | `S0 * exp(μ_bear * T)`，`μ_bear = p10(fhs)` | 0.25 |

概率不硬编码：用**状态机先验**调整（`regime.classify_regime`）。
- `trend_up` → `bull *= 1.3, bear *= 0.7`，再归一化。
- `trend_down` → 反向。
- `range_*` → 不调整。
归一化后必须重新校验 `sum == 1`（容差 1e-6），否则抛 `ValueError`（**不允许静默修补**）。

输出：

```python
{"horizonDays": 21, "s0": 1725.40,
 "scenarios": [
   {"key": "bull", "label": "乐观", "prob": 0.31, "target": 1920.0, "ret": 0.113,
    "trigger": "收盘突破 1,788.9 且成交量 > 20 日均量 1.2 倍", "invalidators": ["..."]},
   {"key": "base", "label": "基准", "prob": 0.46, "target": 1768.0, "ret": 0.025, ...},
   {"key": "bear", "label": "悲观", "prob": 0.23, "target": 1602.0, "ret": -0.071, ...}],
 "weightedTarget": 1775.6,          # Σ prob × target
 "weightedReturn": 0.029,
 "expectedShortfall": -0.094}       # 悲观情景的尾部损失
```

**块构成**：`chart(kind="band", variant="scenario")` 画三情景扇形 + `table`（情景表）+ `metrics`（加权目标价）。

### 7.2 时间分层预测 `quant/horizon.py`

```python
def layered_forecast(bars: list[Bar], forecast: dict, *, horizons=(5, 21, 63)) -> dict:
    """每个 horizon 一组 (p10, p25, p50, p75, p90) + 年化波动项 + 校准区间"""
```

- 直接复用 `forecast.py` 的 FHS-GARCH(1,1) 波动项结构：
  `σ²_t = ω + α ε²_{t-1} + β σ²_{t-1}`，长期方差 `ω/(1-α-β)`，
  多步用**过滤历史模拟**：对标准化残差 `z` 自助抽样 `B=2000` 条路径，逐日递推 `σ`。
- 输出必须同时给 `"basis"` 字段：`"fhs_garch"` 或 `"realized_vol"`（历史不足时的退化口径），
  并在前端 metric 的 tooltip 里显示，避免「不知道这个区间怎么来的」。
- 每年化/年化口径统一在 `quant/runtime.py` 里一次性处理，禁止各模块自行换算（`AC-PR-20`）。

块构成：`metrics` 三行（1 周 / 1 月 / 1 季：中枢、80% 区间、隐含年化波动），
并在 `callout` 里写明口径来源。

### 7.3 目标价敏感性矩阵（EPS × PE）

```python
def target_sensitivity(eps_next: float, pe_center: float, *,
                       eps_range=(-0.10, 0.10, 5), pe_range=(10, 30, 5)) -> dict:
    """返回 5×5 矩阵：行 = EPS 偏离，列 = PE，值 = 目标价。"""
```

`target = eps_next * (1 + δ_eps) * pe`。矩阵单元格还标记当前值所在格（前端高亮）。
这是**唯一**允许「模型不给数就由系统算」的估值块，因为它完全由两个显式假设决定，可复现。

### 7.4 预测台账（已有 `ledger.py`）的扩展

现有台账记录了历史预测与实际。本节新增两件事：
1. 台账表增加 `scenarioKey` 与 `horizonDays` 两列（迁移见 §13），使「三情景各自的历史命中率」可统计。
2. 校准结果接入 `contracts/report_evidence.json` 的 `calibration` callout：
   80% 区间实际覆盖率低于 70% → 强制出现「预测区间校准偏差」提示（已有文案，复用）。

---

## 8. 内容模块 E：资金面与市场情绪（`flow/`）

### 8.1 北向 / 融资融券 / 龙虎榜 `flow/flows.py`

```python
def build_flows(symbol: str, bars: list[Bar], *, days: int = 60) -> dict | None:
    """北向持股比例、融资余额及增速、龙虎榜近 N 次席位类型。任一源失败 -> 该键为 None。"""
```

字段：
- `northbound`: `{latestPct, chg20d, series[]}`（持股占比 %）。
- `margin`: `{balance, chg20dPct, series[]}`。
- `dragonTiger`: `[{date, reason, seatType: "institution"|"hot_money"|"mixed", netBuy}]`。

**数据可得性策略**：A 股用 `akshare`；非 A 股（港股/美股）这三项普遍不可得 →
返回 `None`，章节生成 `callout`「该市场不适用资金面跟踪（北向/两融/龙虎榜为 A 股专属）」。
不允许用成交量冒充北向资金。

### 8.2 情绪综合分 `flow/sentiment.py`

```python
def sentiment_score(bars: list[Bar], flows: dict | None, *, lookback: int = 250) -> dict:
    """0..100 综合分 + 四个分项（各 0..100 分位）。"""
```

四个分项（各取 `lookback` 日分位）：
1. `turnoverPct`：换手率分位。
2. `volumeRatioPct`：`量比 = 5 日均量 / 60 日均量` 的分位。
3. `rangePositionPct`：收盘价在 `250 日 [最低, 最高]` 中的位置。
4. `flowPct`：`flows` 的 `northbound.chg20d` 与 `margin.chg20dPct` 合成分位；缺失时该项权重归零并重新归一。

`score = Σ weight_i × pct_i`，权重 `(0.25, 0.25, 0.30, 0.20)`（缺失时归一化）。
分档标签：`≤20 极度悲观 / 21-40 悲观 / 41-60 中性 / 61-80 乐观 / >80 极度乐观`。

### 8.3 行业轮动位置 `flow/rotation.py`

```python
def rotation_position(symbol: str, industry: str, *, lookback: int = 120) -> dict | None:
    """返回 {industryMomentumRank, industryMomentumPct, peerCount, quadrant}
    quadrant ∈ {"leading","weakening","lagging","improving"}（经典轮动四象限）"""
```

四象限由「相对强度（行业指数 / 大盘，20 日）」与其「20 日变化」的正负决定。
拿不到行业指数 → `None` + `callout`。

---

## 9. 内容模块 F：基本面与同业（`fundamentals/`）

### 9.1 三表趋势 `fundamentals/tables.py`

```python
def build_statements(symbol: str) -> dict | None:
    """近 8 个报告期的营收、归母净利、经营现金流、总资产、净资产、ROE，含 YoY。"""
```

输出 `table` 块：行 = 指标，列 = 8 个报告期 + 最新 YoY。
缺失报告期留空并计入 `coverage`，**不做插值**（插值会让「趋势」变成虚构）。

### 9.2 杜邦拆解 `fundamentals/dupont.py`

```python
def dupont(statements: dict) -> dict:
    """三因子：ROE = 净利率 × 总资产周转率 × 权益乘数
       五因子：再拆 税负 × 息税前利润率（EBIT margin）"""
```

输出 `metrics` 块（三因子各带上期对比）+ `table`（最近 4 期三因子轨迹）。
用途：让 `fundamentals` 章的 insight 有「ROE 上升是因为加杠杆而不是提效」这类真结论可写。

### 9.3 盈利质量 `fundamentals/quality.py`

三个确定性指标：
1. `cfoToNi = CFO / 归母净利`（近 3 年合计口径），`< 0.8` 标记「利润含金量偏低」。
2. `accrualRatio = (净利 - CFO) / 总资产`，`> 0.10` 标记「应计项偏高」。
3. `receivableVsRevenueGrowth = 应收增速 - 营收增速`，`> 0.15` 标记「收入质量存疑」。

每个指标输出 `{value, flag, verdict}`，`verdict` 是中文字典项（文案进 contract）。
这三项正好补上「风险」章缺的定量依据。

### 9.4 可比公司 `fundamentals/peers.py`

```python
def build_peers(symbol: str, *, max_peers: int = 8) -> dict | None:
    """同行业市值最接近的 N 家（剔除 ST/停牌/上市不足 1 年），
       返回 PE(TTM) / PB / PS / EV-EBITDA 与分位。"""
```

- 同业池来源：`instrument` 的行业字段 + 市值排序；拿不到行业 → `None`。
- 输出 `table`：每行一家，列 = 市值、PE、PB、PS、ROE；末行是「中位数」与「本标的」。
- 相对估值分位：本标的 PE 在「自身 3 年历史」与「同业当前」两个分布中的分位，各一行 `metrics`。

### 9.5 估值章补强

`valuation` 章原由模型自由撰写（最易触发接地降级）。新增两块系统块：
1. EPS×PE 敏感性 `matrix`（§7.3）。
2. 相对估值分位 `metrics`（§9.4）。

这样即使模型这一章写空，章节仍有实质内容，且 `missingSections` 不会因此计缺。

---

## 10. 内容模块 G：宏观背景（`macro/`）

```python
def build_macro_context(snapshot: dict, symbol_bars: list[Bar]) -> dict:
    """指数相对强度、无风险利率、汇率敏感度、商品相关度，全部相对本标的计算。"""
```

四项（每项都要「相对本标的」，不能只报大盘涨跌）：
1. `relativeStrength`：本标的 / `sh000300` 的 20 日与 60 日比值变化。
2. `rateSensitivity`：`10Y 国债收益率` 日变动与本标的日收益的 60 日相关系数（金融股应为负）。
3. `fxSensitivity`：`USDCNY` 变动与本标的收益的 60 日相关系数。
4. `commodityLink`：与主营相关商品（按行业映射表，如钢铁→螺纹钢）的 60 日相关度；无映射时 `None`。

样本不足 40 日 → 该项 `None` 并在 `callout` 说明。**禁止**用随机/合成序列填充。

`macro` 章价值在于：让「估值」章的折现率讨论与「风险」章的系统性风险有据可依。

---

## 11. 执行摘要与合规声明

### 11.1 执行摘要块 `report_evidence/exec_summary.py`

新增块类型 `execSummary`（`thesis` 章首块）：

```python
{
  "type": "execSummary",
  "rating": "增持",
  "targetPrice": 1775.6,
  "horizonDays": 21,
  "upside": 0.029,
  "confidence": 0.68,
  "confidenceBasis": "数据覆盖 9/12 章，回测 OOS 夏普 0.58，校准覆盖 77%",
  "reasons": ["...", "...", "..."],          # 恰好 3 条
  "risks": ["...", "...", "..."],            # 恰好 3 条
  "asOf": "2026-11-24T15:00:00+08:00",
  "depthLevel": 2
}
```

硬约束（`validate_doc`）：
- `reasons` 与 `risks` 各恰好 3 条（多一条少一条都 `ValueError`）。
- 每条 `reasons` 必须能反查到至少一个 `sourceId`（引用角标），否则该条被剔除并计 `repairs`。
- `confidence` 由 `quality` 计算，**不允许模型自填**：`confidence = 0.4*coverage + 0.35*calibrationCoverage + 0.25*backtestStability`，三项各 `[0,1]`。

> **评审修订（PR-P0-3 / PR-P1-5）：`execSummary` 的字段形状必须按深度预算收敛，且必须登记为系统块。**
>
> 1. **字段形状**：`reasons` / `risks` 必须是 `list[str]`（纯字符串），**不能**是
>    `list[BulletItem]`。实测 schema 深度余量只剩 1 层（`depth=11`，上限 12），
>    `BulletItem` 会多引入一层 object，CLI 直接 `exit 2 result_schema_too_deep`。
>    引用关系改用文本内 `[S1]` 角标承载（`block_text.CITATION_RE` 已支持解析）。
>    完整字段定义见 §14.1.1。
> 2. **系统块登记**：`api/app/services/report_evidence/recognize.py::is_system_block`
>    必须把 `type == "execSummary"` 与 `"matrix"` 都判为系统块。否则它们会走
>    「模型内容」路径，被接地校验批量替换为 `—` 甚至整块剪掉——`thesis` 章首块
>    会在没有任何报错的情况下消失（`AC-PR-48` 守此条）。
> 3. **`thesis` 章的 `bullets` 降为尽力块**：见 §3.1 的三章特殊说明——`reasons` 已承载
>    「三条理由」，`bullets` 只是展开视图；资讯稀少的标的上若强制它存在会逼系统造假。


### 11.2 合规声明 `report_evidence/disclosure.py`

`disclosure` 章两块：
1. `table`「数据源与截止时间」：逐个数据源列出 `provider`、`asOf`、`延迟`、`口径说明`。
   这一块直接由 `snapshot["sources"]` 生成，**不可由模型撰写**。
2. `callout`「重要声明」：评级定义（增持/中性/减持的目标收益区间）、免责声明、
   AI 参与程度披露（哪些章节为模型撰写、哪些为系统实验）、可复现性说明（能否用同参数重算）。

文案进 `contracts/report_evidence.json` 的 `disclosure` 键，前后端共用同一份，
避免「报告里的免责声明和导出 HTML 里的不一致」。

---

## 12. 契约、接地与禁用词

### 12.1 `contracts/report_evidence.json` 扩展

> **评审修订（PR-P1-7）：`sections` 键不能扩到 7 章——它会污染 `DEPTH_SECTION_IDS` 语义。**
>
> 实测两处：
> 1. `web/tests/contract.test.ts:280` `expect(EVIDENCE_CONTRACT.version).toBe(1)`；
>    `:281` `expect(Object.keys(EVIDENCE_CONTRACT.sections).sort()).toEqual(['news','outlook','technicals'])`
>    —— 升版 + 扩 `sections` 会**同时**打破这两条既有断言。
> 2. 更要命的是语义污染：`web/lib/evidence.ts:31`
>    `export const DEPTH_SECTION_IDS: readonly string[] = Object.keys(EVIDENCE_CONTRACT.sections);`
>    —— `sections` 里的三章是「**系统拥有的深度实验章**」（模型没写时静默补空壳、
>    空壳不计 `missing`，见 `report_evidence/sections.py` 的文档字符串）。
>    若把 `macro/peers/flows/disclosure` 塞进 `sections`，它们会被误判成同一类，
>    而它们实际由 `assemble_professional` 生成、缺失时**必须**计 `missing` 并出 callout。
>    两种语义混在一个键里，`ensure_sections()` 的 `missing` 计算会静默错掉。
>
> **修法：`sections` 保持 3 章不动，新增独立键 `proSections` 承载四章新章。**
> `version` 仍升到 2（新增键必然要标版本），但 `sections` 的内容一字不改。

新增键（`version` **1 → 2**；`sections` **保持 3 章不动**）：

| 键 | 内容 | 是否改动既有断言 |
| --- | --- | --- |
| `version` | `1 → 2` | 改 `contract.test.ts:280` 的期望值到 `2` |
| `sections` | **不变**（仍是 `news/technicals/outlook` 三章） | `:281` 的断言**原样保留** |
| `proSections` | ★新增：`macro / peers / flows / disclosure` 四章的 `title`、`short`、`group`（分组用于 Tab 归并，见 §15.1） | 新增断言 |
| `newsGrading` | S/A/B 的判据文案与权重 `{"S":1.0,"A":0.6,"B":0.25}` | 新增 |
| `impactChannels` | 六个通道的中文名：`revenue 收入 / cost 成本 / margin 毛利率 / multiple 估值倍数 / risk_premium 风险溢价 / liquidity 流动性` | 新增 |
| `regimeLabels` | 四态中文：`trend_up 上行趋势 / trend_down 下行趋势 / range_low_vol 震荡·低波 / range_high_vol 震荡·高波` | 新增 |
| `sentimentBands` | 五档情绪标签 | 新增 |
| `quadrants` | 轮动四象限中文名 | 新增 |
| `disclosure` | 评级定义、免责声明、AI 披露三段长文案 | 新增 |
| `systemCallouts` | 追加 `overfit`、`missingFlows`、`missingPeers`、`missingMacro`、`smallSample`、`syntheticOnly`、`scenarioSumInvalid` | 追加键，既有键不动 |
| `captions` | 追加 `regime`、`resonance`、`sensitivity`、`equity`、`benchmark`、`scenarios`、`horizon`、`flows`、`sentiment`、`peers`、`macro`、`disclosure` | 追加键 |
| `forbidden` | 追加：`必涨`、`稳赚`、`无风险`、`翻倍`、`精准预测`、`内部消息`、`保证收益`、`抄底`、`满仓` | 追加项 |

**`metricsLabels` 受既有断言约束（PR-P1-11）**：`web/tests/contract.test.ts:288`
断言每章**恰好 4 项**、`:290` 断言每项 **≤ 12 字符**。因此新四章各写 4 项、每项不超过 12 字：

| 章 | 4 个标签（每项 ≤ 12 字符） |
| --- | --- |
| `macro` | `相对强度`、`利率敏感`、`汇率敏感`、`商品联动` |
| `peers` | `PE 分位`、`PB 分位`、`PS 分位`、`同业溢价` |
| `flows` | `情绪分`、`换手分位`、`轮动位置`、`北向变动` |
| `disclosure` | `数据源`、`截止时间`、`延迟`、`口径` |

`proSections` 与 `reportSections.ts` 的一致性由 `AC-PR-44` 断言
（**不再**断言 `sections` 键集合与它相等——两者本来就是不同的东西）。


### 12.2 数值接地（复用 `numeric_claims.py`）

规则收紧一条：**新增章节里的所有数字**都必须能追溯到
`snapshot` / `quant_pack` / `fundamentals` / `flows` / `macro` 五者之一的字段路径。
实现方式：每个数字写入时带 `path` 注解（内部字段，不落库），`validate_doc` 阶段逐条校验；
失败 → 该数字替换为 `—` 并计 `repairs`，同时 `quality.grounding` 扣分。
理由：这是本轮最容易「看起来完善、其实全是编的」的地方，必须有机器闸门。

---

## 13. 数据模型

### 13.1 新表 `market_extra`（Alembic 迁移 `00XX_report_professional.py`）

```python
op.create_table(
    "market_extra",
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("kind", sa.String(24), nullable=False),        # peers|flows|sentiment|rotation|macro|fundamentals|event_study
    sa.Column("symbol", sa.String(32), nullable=False),
    sa.Column("as_of", sa.Date, nullable=False),
    sa.Column("payload_json", sa.Text, nullable=False),
    sa.Column("expires_at", sa.DateTime, nullable=False),
    sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    sa.UniqueConstraint("kind", "symbol", "as_of", name="uq_market_extra_kind_symbol_asof"),
)
op.create_index("ix_market_extra_lookup", "market_extra", ["kind", "symbol", "as_of"])
```

理由：
- 一张表覆盖七种载荷，避免七张小表带来的迁移与清理碎片化。
- `as_of` 进唯一键 → **同日重算幂等**，`put` 用 `INSERT OR REPLACE` 语义
  （复用 `billing_core._insert_ignore` 的成熟做法，但这里要 replace 不是 ignore）。
- `expires_at` 按 `kind` 分档：`peers/flows/fundamentals` 1 天，`sentiment/rotation` 6 小时，
  `macro` 6 小时，`event_study` 7 天（事件样本不常变）。
- 清理：由 `billing_sweep.py` 同款 ticker 模式新增 `market_extra_sweep`，每小时删过期行。

> **评审修订（PR-P1-9）：迁移文件的路径与编号都写错了。**
>
> 实测 `api/alembic.ini:2` 是 `script_location = app/db/migrations`——**不是** v1 写的
> `api/alembic/versions/`（该目录根本不存在）。迁移链尾是
> `api/app/db/migrations/versions/0016_arena_round2.py`。
>
> 正确文件：**`api/app/db/migrations/versions/0017_report_professional.py`**，
> 头部 `revision = "0017_report_professional"`、`down_revision = "0016_arena_round2"`。
> `downgrade()` 必须严格逆序（先 `drop_index` 再 `drop_table`），这是本仓库所有迁移的既有纪律。

> **评审修订（PR-P1-10）：`as_of` 必须钉死时区，否则「同日幂等」会静默失效。**
>
> 唯一键 `(kind, symbol, as_of)` 的全部价值在于「同一交易日重算覆盖旧行」。
> 但若一次写入用的是 UTC 日期、另一次用的是 Asia/Shanghai 日期，同一个交易日的两次
> 重算会落成**两行**，缓存形同虚设，且更糟的是两份 payload 可能不一致，
> 而读取侧按 `order by updated_at desc` 取哪一行完全看运气。
>
> 项目已有 `settings.quota_tz = "Asia/Shanghai"` 的时区惯例。**规定**：
> `as_of` 一律取 `settings.quota_tz` 下的**交易日**，并与 `snapshot.asOf` 的
> 交易日历口径一致（`market_data` 的 bars 日期已是交易所本地日）。
> 实现上一律走 `market_extra.trading_day(snapshot) -> date`，**禁止**在调用点各自
> `date.today()` 或 `datetime.now().date()`。


### 13.2 `reports` 表

`quality_json` 结构扩展（**无 DDL 变更**，JSON 内加键）：

```json
{
  "quant": { "...": "既有" },
  "depthLevel": 2,
  "professionalCoverage": {
    "sectionsExpected": 12,
    "sectionsPresent": 11,
    "missing": ["flows"],
    "blocksExpected": 34,
    "blocksPresent": 31,
    "score": 0.91
  },
  "grounding": {"claims": 214, "grounded": 209, "repaired": 5, "score": 0.977}
}
```

**`depthLevel` 与 `professionalCoverage` 都是可缺省的顶层 quality 键**（PR-P0-2 / PR-P1-6）：

| 情形 | `depthLevel` | `professionalCoverage` | 读取侧行为 |
| --- | --- | --- | --- |
| 本轮 level 2 新报告 | `2` | 有值 | 前端渲染 5 组 12 章 + 覆盖度徽标 |
| 本轮 level 1/0 新报告 | `1` / `0` | `null` | 按旧 8 章 / 5 章渲染，无覆盖度徽标 |
| 历史报告（键不存在） | `null`（缺省） | `null` | `effective_depth_level()` 判为 **1** |

`ReportQuality` 是 `BaseModel`（非 `StrictModel`），加可选字段不破坏旧行反序列化；
但 `api/tests` 里有一条 `test_every_quality_key_has_a_field`（见 `schemas/report.py` 的注释），
新键必须同步加字段，否则该测试会红——这正好是本轮要的护栏。


### 13.3 预测台账扩展（**无 DDL 变更**，PR-P0-4）

> **评审修订（PR-P0-4）：`prediction_ledger` 这张表不存在。**
>
> 实测：`api/app/models/` 下没有任何 `prediction_ledger` 模型；`grep -r "prediction_ledger"
> api/app` 零命中；`api/app/db/migrations/versions/` 的链尾是 `0016_arena_round2`。
> v1 写的 `op.add_column("prediction_ledger", …)` 会在 `alembic upgrade head` 时
> 直接 `no such table: prediction_ledger`，**崩掉整条迁移链**——连 `market_extra` 也建不出来。
>
> 台账的**真实**载体是 `reports.quality_json.quant.ledger`：
> `quant/ledger.py::build_ledger()` 产出 `{"rows": [...], "review": [...], "summary": {...}}`，
> 由 `quality.py` 写进 `quality_json.quant.ledger.rows`，下一轮由
> `depth_runtime.load_prior_ledgers()` 从历史报告的 `quality_json` 读回来做复盘。
> 全程是 JSON 信封内的字段，**没有任何独立表**。
>
> 因此本节的正确形态是**纯 JSON 结构扩展**：

```python
# 无 Alembic 变更。quant/ledger.py::build_ledger() 产出的每行 row 追加两个键：
{
  "asOf": "2026-10-14",
  "horizonDays": 21,
  "scenarioKey": "base",        # 新增：bear | base | bull；单值预测为 null
  "direction": "up",
  "band": [1680.0, 1790.0],
  "actual": 1755.2,             # 到期后由 review_prior 回填
  ...
}
```

- `scenarioKey` 是**新增键**，缺省 `None`；`rows` 里的老行没有这个键，读取侧一律
  `row.get("scenarioKey")`，不建 schema 约束。
- `horizonDays` 已由 `forecast_horizon()` 写入（`outlook_blocks.py` 在用），本轮只是
  把它同时用于「按情景 × horizon 统计命中率」。
- 三情景命中率的统计查询改为**遍历历史报告的 `quality_json`**（`report_service` 已有
  按 instrument 取版本列表的能力），不新增表、不新增索引。

**为什么不做表**：台账的生命周期本来就跟报告版本绑定（一行台账属于某一版报告），
拆成独立表反而要处理「报告删了台账怎么办」「版本回滚台账怎么对齐」两个新问题，
而现在它是零成本的。


---

## 14. 接口设计

### 14.1 报告文档（无新增 REST，块内扩展）

报告仍通过既有 `GET /api/reports/{id}` 与 SSE 事件流下发，`doc.sections` 变长（12 章）。

> **评审修订（PR-P0-2）：`doc.meta.depthLevel` 无处可写，改为进 `quality_json`。**
>
> 实测三处硬约束把 v1 的方案堵死：
> 1. `api/app/schemas/report.py::ReportDoc` **没有 `meta` 字段**——v1 写的
>    `class ReportMeta(BaseModel)` 在 `api/app/schemas/` 里不存在（`grep "class ReportMeta"`
>    唯一命中是前端组件 `web/components/shell/ReportMeta.tsx`，与此无关）。
> 2. `StrictModel.model_config = ConfigDict(extra="forbid")` —— 往 doc 里塞 `meta` 会
>    `ValidationError`。
> 3. `report_doc.schema.json` 顶层 `additionalProperties: false`，且 `web/tests/contract.test.ts`
>    的 `required` 断言逐字钉死 11 个必填键 —— 加顶层键会同时打破 CLI 校验与前端契约测试。
>
> 而 `ReportDoc` 顶层 12 键是**项目级不可协商约束**（多份历史 spec 已反复裁过：
> `docs/plans/investment-research-report/spec.md` 的 K-12 / L6 明确「12 个键一个字不改，
> 所有新标记进 `quality`」）。
>
> **修法**：`depthLevel` 进 `quality_json`，与已有的 `quant` / `clamp` / `workflow` / `salvage`
> 同一信封。`ReportQuality` 已在 `schemas/report.py` 里有对应 Pydantic 模型，加一个可选字段
> 即可；`ReportSummary` / `ReportDetail` 天然透传。

```python
# api/app/schemas/report.py —— 注意是 quality 信封，不是 ReportDoc
class ProfessionalCoverage(BaseModel):
    """§13.2 的覆盖度记分板。缺省 None = 本轮未启用（老报告）。"""
    sectionsExpected: int
    sectionsPresent: int
    missing: list[str]
    blocksExpected: int
    blocksPresent: int
    score: float


class ReportQuality(BaseModel):
    ...
    #: ★本轮新增：0/1/2。**缺省 None 表示"历史报告"**，读取侧一律按 1 处理
    #: （PR-P1-6）。不要给它 `= 2` 之类的默认值，否则老报告会被误判为 level 2
    #: 而在 `validate_doc` 里立刻缺 4 章。
    depthLevel: int | None = None
    professionalCoverage: ProfessionalCoverage | None = None
```

**读取侧的唯一判据**（写进 `report_service` / 前端 `grounding.ts` 同一处）：

```python
def effective_depth_level(quality: dict | None) -> int:
    """老报告没有该键 → 1。绝不用 2 兜底：那会让历史报告按 12 章校验并全红。"""
    value = (quality or {}).get("depthLevel")
    return value if isinstance(value, int) and value in (0, 1, 2) else 1
```


新块类型（`blocks.py` 判别联合，追加成员）：

```python
class MatrixCell(BaseModel):
    row: str
    col: str
    value: float | None
    label: str = ""
    highlight: bool = False

class MatrixBlock(BaseModel):
    type: Literal["matrix"] = "matrix"
    title: str
    rowLabel: str
    colLabel: str
    rows: list[str]
    cols: list[str]
    cells: list[MatrixCell]
    valueFormat: Literal["number", "percent", "sharpe", "price"] = "number"
    colorScale: Literal["diverging", "sequential"] = "diverging"
    footnote: str = ""
```

`chart.kind` 追加 `"equity"`；`band` 追加 `variant ∈ {"forecast","scenario","drawdown"}`。

#### 14.1.1 新块型的深度预算硬约束（PR-P0-3）

**这是本轮唯一一条「违反就会让整个引擎拒绝启动」的约束，必须写进实现纪律。**

实测 `schema_budget.measure(api/app/agent/schemas/report_doc.schema.json)`：

```text
bytes=18412  depth=11  nodes=659  ok=True  headroom=1     （CLI 硬上限 depth 12）
```

`headroom = 1` 意味着：**新增块型只要多嵌一层 object，`depth` 就变成 12 以上，
CLI 直接 `exit 2`（`result_schema_too_deep`），runs 全部失败，而且不会调用模型**
（历史 run `06456fcb` 就是死在这里）。

因此对 `MatrixBlock` / `ExecSummaryBlock` 的硬要求：

| 约束 | 具体规定 |
| --- | --- |
| 嵌套层 | 新块的所有字段必须是**标量**、**标量数组**，或**一层扁平对象数组**（如 `cells: list[MatrixCell]`，`MatrixCell` 自身只含标量）。**禁止**在 `MatrixCell` 里再套 object/array |
| 与既有块同层 | 新块必须挂在 `$defs.block.anyOf` 的**同一层**（与 `paragraph`/`table`/`chart` 并列），不得引入新的 `$defs` 中间层包裹 |
| 字段上限 | `MatrixCell` 字段数 ≤ 5（`row/col/value/label/highlight`），与既有 `metric`（5 字段）持平 |
| 变更后必测 | `measure().ok is True` 且 `measure().depth <= 12`；同时更新 `api/tests/test_schema_budget.py:113` 的 `assert budget.bytes == 18412` 金标 |
| 支数守卫 | `$defs.block.anyOf` 从 13 支变 15 支（+2），`web/tests/contract.test.ts:41` 的 `expect(declared).toEqual([...BLOCK_TYPES].sort())` 必须同步把 `BLOCK_TYPES` 加到 14 项 |

**`execSummary` 的字段设计即按此约束收敛**（全部标量或字符串数组，无嵌套）：

```python
class ExecSummaryBlock(BaseModel):
    type: Literal["execSummary"] = "execSummary"
    rating: str                    # 沿用 Stance 五档中文（§20.5：相对评级，非交易指令）
    targetPrice: float | None
    horizonDays: int
    upside: float | None
    confidence: float              # 系统计算，模型自填会被覆盖（AC-PR-37）
    confidenceBasis: str
    reasons: list[str]             # 恰好 3 条（AC-PR-35）
    risks: list[str]               # 恰好 3 条
    asOf: str
    depthLevel: int
```

> 注意 `reasons` / `risks` 是 `list[str]` 而非 `list[BulletItem]`——若用
> `list[BulletItem]`（含 `text` + `sourceRefs`），深度会多一层，`headroom=1` 吃不消。
> 引用关系改由 `execSummary` 之外的 `grounding.sourceRefs` 侧承载，或把
> `sourceRefs` 拼进 `reasons[i]` 的文本尾（`block_text` 已支持 `[S1]` 角标解析）。


### 14.2 新增 REST（仅面板复用需要，报告本身不依赖）

| 方法 | 路径 | 权限 | 返回 |
| --- | --- | --- | --- |
| `GET` | `/api/instruments/{symbol}/peers` | `market.read` | `PeerTableResponse`（复用报告块结构，`blocks: list[Block]`） |
| `GET` | `/api/instruments/{symbol}/flows` | `market.read` | `FlowsResponse` |
| `GET` | `/api/instruments/{symbol}/risk` | `market.read` | `RiskMetricsResponse` |
| `GET` | `/api/instruments/{symbol}/regime` | `market.read` | `RegimeResponse` |

> **评审修订（PR-P2-10）：权限名写错了。** v1 用 `instrument:read`，但
> `contracts/permissions.json` 的真实资源名是**点号分隔**的 `market.read` / `report.read` /
> `search.read` / `ask.cite` / `export.read` / `billing.read`（guest 角色基线）。
> `policy.py` 里每条路由登记的都是这种点号名；写 `instrument:read` 会让
> `security/policy.py` 的「默认拒绝」判定找不到该资源，四个端点全部 403。
>
> 这四个端点读的是行情与衍生指标，语义上属于 `market.read`（guest 已可读行情面板，
> 因此不扩张权限面）；**不新增资源名**，避免动 `permissions.json` 的 `version` 与
> `api/tests/test_contract_permissions.py` / `web/lib/permissions.ts` 的双向契约。

四个端点都走 `market_extra` 缓存，命中直接返回，未命中现场计算并写缓存。
**不做**写操作端点（不会由用户触发重算），避免权限面扩张。

### 14.3 运行期开关（`config.Settings`）

> **评审修订（PR-P1-4）：字段名必须是 snake_case，v1 的大写名根本不会被 Pydantic 读进配置。**
>
> 实测 `api/app/config.py::Settings`：**每一个**配置字段都是 snake_case
> （`quant_enabled`、`news_window_days`、`news_timeout_sec`、`ask_daily_limit`、
> `max_report_cost_usd`…），大写环境变量名由 `model_config`（`env_prefix`）与
> `AliasChoices` 映射进来，例如 `quant_enabled` ← `QUANT_ENABLED`。
>
> 若照 v1 写 `REPORT_DEPTH_LEVEL: int = 2`，Pydantic 会把它当成**类常量**而不是校验字段，
> `.env` 里设了也读不到，`Settings().REPORT_DEPTH_LEVEL` 永远返回类上那个默认值——
> 「回滚只需改这一项」变成「改了没用」。这是最隐蔽的一类失效：不报错，只是不生效。

```python
# api/app/config.py —— 字段 snake_case，环境变量大写（与 quant_enabled / QUANT_ENABLED 同惯例）
class Settings(BaseSettings):
    ...
    #: ★本轮：报告深度档位。0/1/2；生产默认 2，回滚只需改这一项。
    #: 环境变量名 REPORT_DEPTH_LEVEL。**注意**：历史报告在 quality_json 里没有该键，
    #: 读取侧一律按 1 处理（§14.1 的 effective_depth_level），不要用 2 兜底。
    report_depth_level: int = Field(default=2, ge=0, le=2)
    report_pro_enable_flows: bool = True
    report_pro_enable_peers: bool = True
    report_pro_enable_macro: bool = True
    #: 敏感性网格回测次数上限（5×5）。超预算时该模块被跳过并留 callout（AC-PR-21）。
    report_pro_sensitivity_max_runs: int = Field(default=25, ge=1, le=100)
    report_pro_event_study_min_n: int = Field(default=5, ge=2, le=30)
    #: 量化总预算（秒）。超时按优先级裁剪：保留 regime/scenarios，牺牲 sensitivity。
    report_pro_backtest_budget_sec: int = Field(default=45, ge=5, le=600)
```

全部同步进 `.env.example` 与 `README.md`（项目惯例：配置三处一致），
`.env` 里写大写名 `REPORT_DEPTH_LEVEL=2`，代码与小节标题用 snake_case。


---

## 15. 前端设计

### 15.1 章节导航：12 章归并为 5 组

`ReportOutline` 从平铺 Tab 改为「分组 + 组内 Tab」，否则 12 个 Tab 在窄栏（左栏 15%）必然溢出。

| 分组 | 章节 |
| --- | --- |
| 结论（Conclusion） | `thesis` |
| 事实（Facts） | `macro` · `news` · `fundamentals` · `peers` |
| 证据（Evidence） | `technicals` · `valuation` · `flows` |
| 推断（Inference） | `outlook` · `risks` · `catalysts` |
| 合规（Disclosure） | `disclosure` |

交互规范：
- 分组标题可折叠，默认全部展开；记住折叠状态（`localStorage`，键 `report.outline.groups`）。
- 深链 `?report&section=` 保持不变，分组自动展开到目标章节并滚动定位（复用 `blockDomId`）。
- 键盘：`⌘/Ctrl + [` / `]` 在**组内**切章节，`⌘/Ctrl + Shift + [` / `]` 跨组切。
- 每章右侧显示 `professionalCoverage` 的章级状态点：有内容（绿）/ 降级 callout（黄）/ 缺失（灰）。

### 15.2 新块渲染器

| 组件 | 路径 | 要点 |
| --- | --- | --- |
| `MatrixBlock.tsx` | `web/components/report/blocks/` | 纯 CSS Grid 实现，不引第三方表格库；单元格 `highlight` 用描边而非背景，保证打印与高对比模式可读；`valueFormat` 决定 `format.ts` 的格式化函数；`title` 作为 `caption` 前置「系统实算」前缀（复用 `captionPrefix`） |
| `EquityChart.tsx` | 同上 | 复用 `ChartView` 的双轴能力；上轴权益、下轴回撤面积填充；回撤色用语义红但不低于对比度 4.5:1 |
| `ExecSummaryCard.tsx` | `web/components/report/` | 首屏结论卡：评级徽标 + 目标价 + 上行空间 + 置信度环（复用 `QuotaRing` 的环组件形态，不改其语义）+ 三理由三风险两列；`asOf` 与 `depthLevel` 右下角弱化显示 |
| `ScenarioTable.tsx` | `web/components/report/blocks/` | 三情景表，概率列显示为条形（宽度 = prob）；`invalidators` 折叠在行内展开 |
| `GroupedOutline.tsx` | `web/components/report/` | §15.1 的分组导航 |
| `ConfidenceMeter.tsx` | `web/components/report/` | 0-1 置信度到语义档（低/中/高）的映射，附 `confidenceBasis` tooltip |

**复用不新造**：
- `GroundingDot`、`EvidenceBadge`、`CitationChip`、`SourceDrawer` 原样复用到新章节。
- `callout` 的新 tone 走既有 `CalloutBlock` 的 tone 表扩展，不新增组件。
- `matrix` 的配色复用 `chartPalette.ts` 的 `diverging` 序列，保证与图表同色系。

### 15.3 视觉与可读性规范

- `matrix` 单元格：行/列标签固定（`position: sticky`），首行首列背景比正文浅一档；
  数值按分位 5 档映射到 `diverging` 色阶（负数红、0 灰、正数青绿），**数值本身始终显示**（不靠颜色单独传达）。
- 所有新图表必须支持 `prefers-reduced-motion`（无入场动画）与 `prefers-color-scheme`（浅/深两套色值已在 `chartPalette.ts`）。
- 表格横向溢出用 `ScrollArea`，不压缩字号；窄栏（< 420px）时 `matrix` 自动转为「行式展开」列表（每行一卡）。
- 打印/导出宽度：`matrix` 与 `equity` 必须能在 A4 纵向内完整呈现（`exporter.py` 的 HTML 模板同步加规则）。

### 15.4 空态与降级

- 章节缺失 → 复用 `EmptyReportState` 的章级变体，文案取自 `systemCallouts`。
- `depthLevel < 2` 的历史报告 → 顶部 `HistoricalBanner` 变体提示「本报告为 v1 深度，未含资金面/同业/宏观」，
  并提供「用当前版本重跑」按钮（走既有 run 创建路径）。
- 未知块类型 → 既有「标签卡片」降级路径保留（`ReportRenderer` 的 default 分支）。

---

## 16. 文件 / 模块变更计划

### 16.1 新增（`api/`）

| 文件 | 意图 |
| --- | --- |
| `api/app/services/news/grading.py` | 来源 S/A/B 分级与权重 |
| `api/app/services/news/impact.py` | 事件 → 影响通道映射与聚合 |
| `api/app/services/news/impact_lexicon.json` | 事件到通道的词典（须覆盖 `classify.py` 全部 event_key） |
| `api/app/services/quant/regime.py` | 四态市场状态机 |
| `api/app/services/quant/divergence.py` | RSI/MACD/OBV 顶底背离检测 |
| `api/app/services/quant/multiframe.py` | 日/周/月共振矩阵 |
| `api/app/services/quant/walkforward.py` | 滚动/锚定样本外验证 |
| `api/app/services/quant/sensitivity.py` | 二维参数敏感性网格 |
| `api/app/services/quant/benchmark.py` | 买入持有/指数基准对比（alpha/beta） |
| `api/app/services/quant/drawdown.py` | 资金曲线、回撤序列、前 5 回撤 |
| `api/app/services/quant/scenarios.py` | 三情景概率加权目标价 |
| `api/app/services/quant/horizon.py` | 1W/1M/1Q 分层预测区间 |
| `api/app/services/quant/riskmetrics.py` | VaR/CVaR/压力测试/相关性 |
| `api/app/services/quant/factors.py` | 因子暴露（beta/动量/波动/规模代理） |
| `api/app/services/quant/liquidity.py` | ADV、冲击成本（平方根律）、容量上限 |
| `api/app/services/quant/event_study.py` | 历史同类事件 CAR 与显著性 |
| `api/app/services/fundamentals/__init__.py` | 包导出 `build_fundamentals` |
| `api/app/services/fundamentals/tables.py` | 三表趋势（8 期，含 YoY） |
| `api/app/services/fundamentals/dupont.py` | 杜邦三因子/五因子 |
| `api/app/services/fundamentals/quality.py` | 盈利质量三指标 |
| `api/app/services/fundamentals/peers.py` | 可比公司倍数与分位 |
| `api/app/services/flow/__init__.py` | 包导出 `build_flows` |
| `api/app/services/flow/flows.py` | 北向/两融/龙虎榜 |
| `api/app/services/flow/sentiment.py` | 情绪综合分四因子 |
| `api/app/services/flow/rotation.py` | 行业轮动四象限 |
| `api/app/services/macro/__init__.py` | 包导出 `build_macro_context` |
| `api/app/services/macro/context.py` | 相对强度/利率/汇率/商品敏感度 |
| `api/app/services/market_extra.py` | `market_extra` 表读写、TTL、失效、`trading_day()` 时区统一 |
| `api/app/services/market_extra_sweep.py` | 每小时过期清理 |
| `api/app/services/news/archive.py` | ★评审新增：事件历史回填（`archive_events()`），供 §4.3 事件研究 |
| `api/app/services/report_evidence/exec_summary.py` | 执行摘要块与置信度计算 |
| `api/app/services/report_evidence/disclosure.py` | 数据源表 + 合规声明 |
| `api/app/services/report_evidence/flows_blocks.py` | 资金面章块生成 |
| `api/app/services/report_evidence/peers_blocks.py` | 同业章块生成 |
| `api/app/services/report_evidence/macro_blocks.py` | 宏观章块生成 |
| `api/app/services/report_evidence/professional.py` | `assemble_professional` 总编排 |
| `api/app/db/migrations/versions/0017_report_professional.py` | **仅** `market_extra` 建表（**无**台账加列，PR-P0-4；路径以 `alembic.ini` 的 `script_location = app/db/migrations` 为准，PR-P1-9） |


### 16.2 修改（`api/`）

| 文件 | 意图 |
| --- | --- |
| **`api/app/agent/schemas/report_doc.schema.json`** | ★评审补入（PR-P0-1）：`properties.sections.maxItems: 8 → 12`；`$defs.block.anyOf` 追加 `matrix` / `execSummary` 两支（**必须与既有 13 支同层扁平**，见 §14.1.1） |
| `api/app/schemas/report.py` | `FULL_SECTION_ORDER_V2`、`DEPTH_SECTION_IDS_V2`、`sections` 的 `max_length: 8 → 12`、`ReportQuality.depthLevel` + `professionalCoverage`（**不是** `ReportMeta`，PR-P0-2）、`ProfessionalCoverage` |
| `api/app/schemas/blocks.py` | 追加 `MatrixBlock` / `MatrixCell`、`ExecSummaryBlock`、`chart.kind="equity"`、`band.variant` |
| `api/app/services/report_evidence/sections.py` | `ensure_sections(depth_level:int)`，映射 12 章标题；新四章的 `missing` 语义与既有三章分开计（PR-P1-7） |
| `api/app/services/report_evidence/stage.py` | `run_evidence_stage` 插入 `assemble_professional` 与 `build_exec_summary` |
| **`api/app/services/report_evidence/recognize.py`** | ★评审补入（PR-P1-5）：`is_system_block` 认 `matrix` / `execSummary`，否则新块会被当模型内容剪枝 |
| `api/app/services/report_evidence/quality.py` | `build_quant_quality` 加 `professionalCoverage` 与 `depthLevel`；`build_digest` 加新章摘要 |
| `api/app/services/report_evidence/news_blocks.py` | 影响路径表 + 来源分级角标 |
| `api/app/services/report_evidence/technical_blocks.py` | 状态/背离/共振/敏感性/权益曲线块 |
| `api/app/services/report_evidence/outlook_blocks.py` | 三情景扇形 + 分层 metrics + 情景表 |
| `api/app/services/report_evidence/interpretation.py` | 新增章节的解读白名单与禁用词 |
| `api/app/services/report_evidence/common.py` | `depth_titles()` 覆盖 12 章（含四章走 `proSections`） |
| `api/app/services/quant/runtime.py` | `build_quant_pack` 追加 12 个键 + 统一年化口径 + 预算超时降级 |
| `api/app/services/quant/forecast.py` | 暴露 FHS 路径抽样供 `scenarios/horizon` 复用（**不动**其内部年化常数，PR-P0-6） |
| `api/app/services/quant/fusion.py` | 融合加入 regime 与 sentiment 两项权重 |
| `api/app/services/quant/ledger.py` | 每行追加 `scenarioKey`（JSON 内扩展，**无 DDL**，PR-P0-4） |
| `api/app/services/quant/render_md.py` | 新键的 Markdown 渲染（供导出与追问上下文） |
| `api/app/services/news/pack.py` | pack 追加 `grading` / `impact` |
| `api/app/services/news/aggregate.py` | 按来源等级加权 |
| `api/app/services/news/models.py` | `NewsItem` 加 `grade` 字段（派生，不入库） |
| `api/app/services/report_validator.py` | 新校验：硬性块齐全（非「最小块数」）、情景概率和、矩阵标签、执行摘要 3+3、数字接地 |
| `api/app/services/depth_runtime.py` / `prompt_flags.py` | `depth` 布尔 → `depth_level` 整数；`effective_depth_level()` 老报告按 1 |
| `api/app/services/exporter.py` / `export_service.py` | 渲染 `matrix` / `equity` / `execSummary`；A4 宽度规则；三段合规文案与报告逐字一致 |
| `api/app/config.py` | §14.3 的七个开关（**snake_case 字段名**，PR-P1-4） |
| `api/app/routers/instruments.py` | 四个新只读端点 |
| `api/app/security/policy.py` | 新端点权限登记为 `market.read`（PR-P2-10） |
| `contracts/report_evidence.json` | `version: 2`、新增 `proSections`、§12.1 全部键（**`sections` 不动**） |
| `.env.example` / `README.md` / `api/README.md` | 配置与章节说明同步（三处一致） |


### 16.3 新增（`web/`）

| 文件 | 意图 |
| --- | --- |
| `web/components/report/blocks/MatrixBlock.tsx` | 矩阵热力渲染（Grid + sticky 标签） |
| `web/components/report/blocks/EquityChart.tsx` | 权益曲线 + 回撤双轴 |
| `web/components/report/blocks/ScenarioTable.tsx` | 三情景表（概率条 + 证伪折叠） |
| `web/components/report/ExecSummaryCard.tsx` | 首屏结论卡 |
| `web/components/report/GroupedOutline.tsx` | 5 组 12 章的导航 |
| `web/components/report/ConfidenceMeter.tsx` | 置信度档位与依据 tooltip |
| `web/components/report/SectionStatusDots.tsx` | 章级覆盖状态点 |
| `web/lib/reportSections.ts` | 章节分组、顺序、标题的前端镜像 |

### 16.4 修改（`web/`）

| 文件 | 意图 |
| --- | --- |
| `web/lib/types.ts` | 镜像 `MatrixBlock` / `ExecSummaryBlock` / `ProfessionalCoverage` / `depthLevel` |
| `web/lib/blocks.ts` | 块 id 与类型枚举镜像；`chart.kind` 加 `equity` |
| `web/lib/copy.evidence.ts` / `copy.evidence.method.ts` | 新章节与通道/状态/情绪标签文案 |
| `web/components/report/ReportRenderer.tsx` | 分派 `matrix` / `execSummary` / `equity` |
| `web/components/report/ReportOutline.tsx` | 改为使用 `GroupedOutline` |
| `web/components/report/ReportHeader.tsx` | 展示 `depthLevel` 与覆盖度徽标 |
| `web/components/report/blocks/CalloutBlock.tsx` | 新 tone 表项 |
| `web/components/report/blocks/chartScales.ts` | `band.variant` 的 scale 变体 |
| `web/styles/print.css`（或既有打印样式） | A4 规则 |

### 16.5 测试

| 文件 | 覆盖 |
| --- | --- |
| `api/tests/test_report_professional_sections.py` | 12 章骨架、level 0/1/2 差异、缺章计缺 |
| `api/tests/test_news_impact.py` | 影响路径映射、否定词翻转、权重聚合、数字接地失败降级 |
| `api/tests/test_news_grading.py` | S/A/B 判定、无 url 强制 B、全 B 证据导致解读降级 |
| `api/tests/test_quant_regime.py` | 四态判定边界、`since` 回扫、confidence 单调 |
| `api/tests/test_quant_divergence.py` | 顶/底背离构造用例、`min_gap` 过滤、无背离返回空 |
| `api/tests/test_quant_walkforward.py` | 切分边界、folds 参数、`overfitGap` 触发阈值 |
| `api/tests/test_quant_sensitivity.py` | 网格尺寸、`robustness` 计算、超预算时降级 |
| `api/tests/test_quant_scenarios.py` | **概率和为 1**、同号单调、regime 先验调整、归一化后校验 |
| `api/tests/test_quant_horizon.py` | 三 horizon 单调区间（p10<p25<p50<p75<p90）、`basis` 字段 |
| `api/tests/test_quant_event_study.py` | 前视偏差（盘后顺延）、样本不足返回 unavailable |
| `api/tests/test_quant_riskmetrics.py` | VaR/CVaR 解析解对照、空序列报错而非返回 0 |
| `api/tests/test_market_extra.py` | 幂等写、TTL 过期、sweep 清理 |
| `api/tests/test_report_validator_pro.py` | 章最小块数、3+3 摘要、矩阵标签非空、概率和越界报错 |
| `api/tests/test_report_export_pro.py` | HTML/Markdown 含 `matrix`/`equity`/`execSummary` 内容 |
| `web/tests/matrix-block.test.tsx` | 渲染、`valueFormat`、`highlight`、窄栏降级为列表 |
| `web/tests/exec-summary.test.tsx` | 3 理由 3 风险、置信度档位、`confidenceBasis` tooltip |
| `web/tests/grouped-outline.test.tsx` | 5 组 12 章、折叠记忆、深链展开、组内/跨组快捷键 |
| `web/tests/report-renderer-pro.test.tsx` | 新块分派、未知块降级不变 |

**前端契约测试**：`web/tests/contract.test.ts`（**已存在**，扩展而非新建）必须断言
`contracts/report_evidence.json` 的 `version === 2`，且 **`proSections`** 键集合与
`web/lib/reportSections.ts` 完全一致（**不是** `sections`——见 §12.1 的 PR-P1-7）。

### 16.6 既有金标同步（**必做，否则「新用例绿、老用例红」**）

> **评审修订（PR-P1-12）**：v1 的测试清单全是**新增**用例，一条都没提「改 schema/块型/契约
> 会让既有断言变红」。本仓库对 schema 体积、深度、块型数量、契约版本都有**钉死的金标**，
> 不同步就会出现「新功能全绿、CI 全红」的假象。逐个列出：

| 文件 | 既有断言（实测） | 本轮必须改成 |
| --- | --- | --- |
| `api/tests/test_schema_budget.py:113` | `assert budget.bytes == 18412` | 改成改动后的实测值（`maxItems 8→12` + 两个新块型，预计 ~19–21 KB）；同时保留 `depth <= 12` 与 `nodes <= 5000` 断言 |
| `api/tests/test_report_schema.py:18` | `MAX_SCHEMA_BYTES = 65536`，`:55` `assert size <= MAX_SCHEMA_BYTES` | **不动**（上限本来就够），但要确认新 schema 仍通过 `jsonschema.Draft202012` 校验 |
| `api/tests/test_ask_schema.py:39` | `MAX_REPORT_SCHEMA_BYTES = 60_000`，`:304` 断言 | **不动**，但须确认新体积仍 ≤ 60_000 |
| `web/tests/contract.test.ts:41` | `expect(declared).toEqual([...BLOCK_TYPES].sort())` | 把 `web/lib/types.ts::BLOCK_TYPES` 从 12 项加到 **14 项**（+`matrix`、+`execSummary`） |
| `web/tests/contract.test.ts:280` | `expect(EVIDENCE_CONTRACT.version).toBe(1)` | 改成 `toBe(2)` |
| `web/tests/contract.test.ts:281` | `expect(Object.keys(...sections).sort()).toEqual(['news','outlook','technicals'])` | **原样保留**（`sections` 不变），另加一条断言 `proSections` 为四章 |
| `web/tests/contract.test.ts:288` | `metricsLabels` 每章**恰好 4 项** | 新四章各写 4 项（§12.1 已给标签表） |
| `web/tests/contract.test.ts:290` | 每项 **≤ 12 字符** | 用 §12.1 给的标签，逐项校验 |
| `api/tests/test_depth_contracts.py` | 深章契约 | 扩展断言 `FULL_SECTION_ORDER_V2` 长度 12 且与 `sections.maxItems` 相等 |
| `api/tests/test_prompt_budget_depth.py` | prompt + schema 合计字节预算 | 确认新增块型的 schema 描述未把 `prompt.md + system.md + schema.json` 推过 `DEFAULT_MAX_PROMPT_BYTES = 32768` |
| `api/tests/fixtures/block_ids.golden.json` | 块 id 黄金文件 | 若新章进入 fixture 报告，需重生成（`block_id_for` 的 `${sectionId}#${index}` 规则不变） |
| `api/tests/test_web_contract_mirror.py` | 前后端契约镜像 | 加上 `proSections` 的双向一致断言 |

**新增体积守卫（建议）**：由于 `headroom` 只剩 1 层，建议再加一条
`assert measure(...).depth == 11`（锁死深度，防止后续 PR 悄悄加深）。


---

## 17. 测试与验收标准

### 17.1 门禁（沿用项目惯例，全部必须绿）

```text
npm run test:api      # pytest，collect 数量不得低于改动前实测值
npm run test:web      # vitest
npm run typecheck     # tsc --noEmit
npm run lint          # eslint
ruff check api        # Python 静态
node web/scripts/check-bundle.mjs   # 首屏预算不得回退
npm --prefix web run build          # next build
```

附加机器化断言（新增）：

```text
grep -r "create_all" api/app        # 必须为空（不变量 2）
python -c "import api.app.main as m; assert m.assert_single_worker"   # 不变量 1 存在
python -m pytest api/tests/test_web_contract_mirror.py  # 契约镜像一致
```

### 17.2 验收标准（AC-PR-1 ~ AC-PR-44）

**A. 结构完整性**

1. `AC-PR-1` `depth_level=2` 生成的报告恰好包含 12 个章节，顺序等于 `FULL_SECTION_ORDER_V2`。
2. `AC-PR-2` 每章的**硬性块**（§3.1 的 `required` 列）齐全；不达标时 `validate_doc` 抛错而非静默通过。**尽力块**被裁剪不计缺口（PR-P1-2）。
3. `AC-PR-3` `depth_level=1` 的旧报告重新校验仍通过，章节仍为 8 个（向后兼容）；且 `quality_json` 无 `depthLevel` 的报告被 `effective_depth_level()` 判为 **1**（PR-P1-6）。
4. `AC-PR-4` `depth_level=0` 报告仍为 5 个核心章节，且不含任何新块类型。
5. `AC-PR-5` `GET /api/reports/{id}` 的 **`quality.depthLevel`** 可读到 0/1/2（老报告为 `null`）——**不是** `doc.meta.depthLevel`（PR-P0-2）。

**B. 资讯章**

6. `AC-PR-6` 遍历 `news/lexicon.json` 的 `events[].id` ∪ `{otherEvent.id, researchEvent.id}`（实测 14 个），逐个断言 `impact_lexicon.json` 有键（允许空 `paths`）；缺失则启动期断言失败（PR-P0-5）。
7. `AC-PR-7` 每条进入报告的 B 级资讯都带「来源等级」可视化角标。
8. `AC-PR-8` 影响路径表存在 `channelSummary` 合计行，且 `weightedStrength` 在 `[1,3]`。
9. `AC-PR-9` 事负向否定词（如「下调」）会翻转 `direction`，有正反两个用例。
10. `AC-PR-10` 事件研究**冷启动首次运行**必须返回 `available: false` 且页面出现 `smallSample` callout，`reason` 含真实 `n` 与所处层级（L1/L2/L3）；**不得**用当前窗口事件硬凑样本（PR-P1-1）。
11. `AC-PR-11` 一条 insight 的证据全部为 B 级时，该段降级为 `callout`（不显示为结论）。
12. `AC-PR-12` 资讯章的硬性块齐全（`timeline` + `insight`），影响路径表存在时额外含 `table`。

**C. 技术面与回测**

13. `AC-PR-13` 四态状态机在 `ADX=25` 边界两侧判定互斥，且 `since` 回扫与逐日判定一致。
14. `AC-PR-14` `overfitGap > 0.8` 时技术章出现 `overfit` callout，且该策略名不出现在 `thesis.reasons` 中（样本 < 500 交易日时只提示不闸门，见 R-4）。
15. `AC-PR-15` 存在强度 ≥2 的背离时出现 `callout(warn)`；无背离时不出现空 callout。
16. `AC-PR-16` 共振矩阵为 3×3，对角线语义正确，样本 < 20 的单元格显示 `—`。
17. `AC-PR-17` 敏感性矩阵为 5×5，`robustness < 0.4` 触发 `callout`。
18. `AC-PR-18` 基准对比中指数数据缺失时显示 `—`，绝不出现合成指数数值。
19. `AC-PR-19` 权益曲线与回撤序列长度相等、同起点、回撤 ≤ 0。
20. `AC-PR-20` **本轮新增模块**（§16.1 新建文件）不得自带年化常数，必须调用 `perf_stats.TRADING_DAYS` 或 `runtime` 的统一口径（`grep` 断言新增文件无字面量 `252`）。**既有** `perf_stats.py:22/70/79/107/112`、`forecast.py:195`、`ta_scorecard.py:238` 四处为历史存量，本轮**不动**（PR-P0-6，与 §20.7「不重构既有模块」一致）。
21. `AC-PR-21` 回测总耗时超过 `report_pro_backtest_budget_sec` 时，跳过敏感性模块并留下 `callout`；**裁剪后 `validate_doc` 仍必须通过**（因为敏感性是尽力块，PR-P1-2），其余章不受影响。

**D. 预测章**

22. `AC-PR-22` 三情景概率和 == 1（容差 1e-6），越界抛 `ValueError`。
23. `AC-PR-23` 概率与目标价同号单调：`prob` 排序与 `ret` 排序一致（同一方向）。
24. `AC-PR-24` `weightedTarget == Σ prob × target`（浮点容差 1e-6）。
25. `AC-PR-25` 分层预测三个 horizon 均满足 `p10 < p25 < p50 < p75 < p90`。
26. `AC-PR-26` 每层预测都带 `basis` 字段，前端 tooltip 可见。
27. `AC-PR-27` EPS×PE 敏感性矩阵每个单元格 `== eps*(1+δ)*pe`，误差 < 1e-6。
28. `AC-PR-28` **`quality_json.quant.ledger.rows[]`** 的每条新行带 `scenarioKey`，且三情景命中率可由遍历历史报告的 `quality_json` 统计得到（**无独立表、无 DDL**，PR-P0-4）。

**E. 资金面/同业/宏观**

29. `AC-PR-29` 非 A 股标的的资金面章节出现 `missingFlows` callout 且文案说明为「A 股专属」。
30. `AC-PR-30` 情绪综合分四个分项权重在 `flowPct` 缺失时归一化后仍和为 1。
31. `AC-PR-31` 同业表含「中位数」行与「本标的」行，且剔除 ST/停牌/上市不足 1 年。
32. `AC-PR-32` 同业数据缺失时 `peers` 章出现 `missingPeers` callout，`valuation` 章仍能渲染敏感性矩阵。
33. `AC-PR-33` 宏观四项均以「相对本标的」口径计算（有测试用构造序列验证符号方向）。
34. `AC-PR-34` 宏观样本 < 40 日时该项为 `None` + callout，不出现 0 值冒充。

**F. 执行摘要与合规**

35. `AC-PR-35` `execSummary.reasons` 与 `.risks` 各恰好 3 条，否则校验失败。
36. `AC-PR-36` 每条 `reason` 可反查到至少一个 `sourceId`。
37. `AC-PR-37` `confidence` 由系统计算（模型自填值被覆盖），三项权重可单测验证。
38. `AC-PR-38` `disclosure` 章的数据源表逐行来自 `snapshot["sources"]`，行为不受模型输出影响。
39. `AC-PR-39` 免责/评级定义/AI 披露三段文案在报告、HTML 导出、Markdown 导出三处逐字一致。

**G. 接地与质量**

40. `AC-PR-40` 新章节中无法追溯的数字被替换为 `—` 并计入 `repairs`。
41. `AC-PR-41` `quality.professionalCoverage.score` 等于「实际块数 / 期望块数」，缺章计入 `missing`。
42. `AC-PR-42` 禁用词表新增九项后，任何章节出现禁用词都会触发 `contains_forbidden` 拒绝。

**H. 前端与导出**

43. `AC-PR-43` `matrix` 在**左栏实际宽度** < 420px 时转为行式列表，且数值仍可见；A4 打印不截断。
44. `AC-PR-44` `contracts/report_evidence.json` 的 **`proSections`** 键集合与 `web/lib/reportSections.ts` 完全一致（PR-P1-7）；`sections` 仍为三章不动。

**I. schema 真源与块型（本轮新增，PR-P0-1/3/5）**

45. `AC-PR-45` `report_doc.schema.json::properties.sections.maxItems == 12`，且 `len(FULL_SECTION_ORDER_V2) == 12`，且 `ReportDoc.model_fields["sections"].metadata` 的 `max_length == 12` —— **三处必须一致**；另断言 `schema_budget.measure().depth <= 12` 且 `ok is True`。
46. `AC-PR-46` `ReportDoc` 的顶层字段键集合**与改动前逐字相同**（12 键，含 `schema`），`model_config.extra == "forbid"`；即「加 anything 到 doc 顶层」会立即 `ValidationError`。
47. `AC-PR-47` `$defs.block.anyOf` 的支数从 13 增到 **15**（+`matrix` +`execSummary`），且 `BLOCK_TYPES`（前后端各一份）长度为 **14**，`contract.test.ts:41` 的等值断言通过；新块型的每个字段都是标量/标量数组/一层扁平对象数组。
48. `AC-PR-48` `api/app/services/report_evidence/recognize.py::is_system_block` 对 `matrix` 与 `execSummary` 均返回 `True`（PR-P1-5）；即有测试证明这两个块不会被接地校验替换或剪枝。

### 17.3 人工验收清单（评审用）

1. 用一只真实 A 股（如 600519）跑一份 level 2 报告，通读一遍：12 章是否都有实质内容、是否有空壳章节。**判据**：按 §3.2 的 L-B 线，至少 8 章含系统实算块。
2. 检查「影响路径表」：**随机抽 3 行**，每行必须能答出「影响通道 + 方向 + 时间尺度」三要素（PR-P2-7 从「读得出」改为可判定）。
3. 检查回测章：能否回答「这个策略在样本外还成立吗、参数抖动会不会崩、跑赢基准多少」。
4. 检查预测章：三情景是否各有可验证的触发条件与证伪条件，而不是三个价格数字。
5. 检查窄栏（左栏 15% 宽度）与打印预览下的矩阵与图表。
6. 断网跑一次：确认所有降级 callout 正确出现，报告不崩、不编数。
7. **新增**：确认 `quality.depthLevel == 2` 且 `professionalCoverage.missing` 与页面上实际降级的章一致（覆盖度不能撒谎）。


---

## 18. 风险与缓解

| # | 风险 | 影响 | 缓解 |
| --- | --- | --- | --- |
| R-1 | **数据源不可得**（非 A 股的北向/两融、行业指数、可比公司、财务三表） | 四章内容大面积缺失，报告反而更差 | 明确「缺失即 `callout`」**且 callout 计为有效块**（§3.1 已把「必须包含 `metrics`」改成「`metrics` 或 `callout`」，PR-P1-3）；`professionalCoverage.score` 打进 `digest`，让用户一眼看到覆盖度；`report_pro_enable_*` 可按市场关闭 |
| R-2 | **研报生成时长与成本上升**（新增 12 个量化模块 + 25 次网格回测） | run 超时、预算闸门被触发 | 量化计算全是本地 CPU、不耗 token；`report_pro_backtest_budget_sec=45` 硬预算 + 优先级裁剪（保留 regime/scenarios，牺牲 sensitivity） |
| R-3 | **敏感性网格回测性能**（5×5 × 每策略） | 单次生成多耗几十秒 | 网格上限 25 次、只搜两个主力参数、其余冻结；缓存同 `(symbol, as_of, strategy, params)` 结果到 `market_extra(kind="sensitivity")` |
| R-4 | **过拟合指标误判**（`overfitGap` 在小样本上不可靠） | 好策略被误标为过拟合 | 样本 < 500 交易日时 `overfitGap` 只做提示不做闸门（`AC-PR-14` 已加样本量条件） |
| R-5 | **契约 v1→v2 破坏前端** | 前端白屏或块丢失 | `sections` **保持 3 章不动**、新四章走独立键 `proSections`（PR-P1-7），因此 `DEPTH_SECTION_IDS` 语义不被污染；`version` 显式判断；前端对未知键 `?? 默认值`；`contract.test.ts` 同步断言（§16.6 逐条列出） |
| R-6 | **12 章让窄栏导航不可用** | 体验倒退（本项目的核心资产是可读性） | §15.1 分组折叠 + 组内快捷键 + 状态点；左栏实际宽度 < 420px 时矩阵转列表 |
| R-7 | **模型编造新章节内容** | 接地降级大面积触发，报告质量反而降 | 新章节以系统块为主（`table/matrix/metrics` 由系统生成），模型只写 `insight`，且受禁用词与接地双重闸门；新块型必须登记 `recognize.py::is_system_block`（PR-P1-5 / AC-PR-48），否则会被当模型内容剪枝 |
| R-8 | **迁移与旧数据兼容** | 旧报告 `quality_json` 无 `professionalCoverage` / `depthLevel` 导致前端报错或校验失败 | 前端全部 `optional` 访问 + `?? null`；`effective_depth_level()` 老报告一律判 **1**（PR-P1-6）；**无** `prediction_ledger` 加列（PR-P0-4 已改为纯 JSON 扩展） |
| R-9 | **`depth_level` 改造波及面广**（`depth: bool` 在多处） | 遗漏一处导致章节为空 | 一次性 `grep "depth"` 清理，改名为 `depth_level` 并加类型断言；测试覆盖 0/1/2 三档；`ensure_sections()` 的 `missing` 语义与新四章分开（PR-P1-7） |
| R-10 | **单 worker 下的 CPU 抢占**（量化计算阻塞事件循环） | SSE 卡顿 | 量化计算全部走 `asyncio.to_thread` 或既有子进程/线程池封装；禁止在路由协程里直接跑回测（AC 加一条 `grep` 断言） |
| **R-11** | **schema 深度余量耗尽**（实测 `headroom=1`，`depth=11`，上限 12） | 新块型多嵌一层 → CLI `exit 2 result_schema_too_deep`，**所有 run 失败且不调用模型**（历史 run `06456fcb` 死于此） | §14.1.1 的深度预算硬约束（新块字段必须是标量/标量数组/一层扁平对象数组）；`AC-PR-45/47` 机器化守卫；建议加 `assert measure().depth == 11` 锁死 |
| **R-12** | **三个新数据域的真实可得性未经证实**（`market_data/` 只有 akshare/yfinance/synthetic；`snapshot.py:327` 明说免费源给不了 PE/PB 所需的股本与盈利） | M6 卡住会拖死整轮，因为 v1 把「零风险的量化模块」与「最大未知量的数据域」放在同一条主干上 | **插入 M0 前置闸门**（§19）：先用真标的实测三个数据域可得性，再决定 M6 范围；不可得则按 `report_pro_enable_*=False` 降级发布，章节以 callout 呈现 |
| **R-13** | **「为凑 12 章而造假」的激励** | 报告看起来齐全、实际全是编的——比缺章更危险 | §3.2 首版交付线 L-A/L-B/L-C 分层：M1 后只要求「12 章结构齐全」，M7 后才要求「≥8 章有实质内容」；`professionalCoverage.missing` 与页面降级章必须一致（§17.3 第 7 条人工验收） |


---

## 19. 里程碑与实施顺序

严格按依赖顺序，每个里程碑独立可验收。

> **评审修订（PR-P1-13）：插入 M0 前置闸门。**
>
> v1 的 M1–M12 把「零风险的纯函数量化模块」（M3/M4）与「最大未知量的三个新数据域」（M6）
> 放在同一条主干上。而 E-11 实测表明：`market_data/` 只有 `akshare`/`yfinance`/`synthetic`
> 三个 provider，`snapshot.py:327` 自己就写明免费源拿不到 PE/PB 所需的股本与盈利。
> 也就是说 `fundamentals/`、`flow/`、`macro/` 这三个包**今天没有数据通道**，是整轮最大的
> 未知量。若等到 M6 才发现拿不到数据，前面 M1–M5 的块生成（`flows_blocks` 等）都要返工。
>
> **M0 必须最先做、且可以在不写任何生产代码的前提下完成。**

| M | 名称 | 内容 | 验收 |
| --- | --- | --- | --- |
| **M0** | **数据域可得性闸门（前置，1 天内应完成）** | 用真实标的（1 只 A 股 + 1 只港股）直接调 `akshare`/`yfinance`，逐项实测：①财务三表 8 期；②北向持股/两融/龙虎榜；③行业指数与可比公司；④10Y 国债收益率、USDCNY、商品序列。产出 `docs/plans/research-report-institutional-grade/feasibility.md`：每项记「可得 / 不可得 / 可得但字段不全」+ 实测样本 + 耗时 | 四个数据域各有明确结论；不可得项在 §14.3 的 `report_pro_enable_*` 里落 `False`；**M6 范围据此裁剪后重新确认** |
| M1 | 契约与骨架 | `contracts/report_evidence.json v2`（`sections` 不动 + 新增 `proSections`）、`FULL_SECTION_ORDER_V2`、**`sections.maxItems 8→12` 三处同步（§3.0）**、`ensure_sections(depth_level)`、`blocks.py` 新块类型、`quality.depthLevel` | AC-PR-1/3/4/5/44/45/46/47；§16.6 金标全部同步；门禁绿 |
| M2 | 缓存与迁移 | `market_extra` 表（`0017_report_professional.py`）+ `market_extra.py` + `market_extra_sweep` + `as_of` 时区统一 | AC-PR 数据层用例；`alembic upgrade head` 往返成功；**无** `prediction_ledger` 变更 |
| M3 | 量化可信度层 | `regime/divergence/multiframe/walkforward/sensitivity/benchmark/drawdown` + `runtime.py` 接线 | AC-PR-13~21 |
| M4 | 预测层 | `scenarios/horizon/riskmetrics/factors/liquidity` + `forecast` 暴露路径抽样 + `ledger` 的 `scenarioKey` 扩展 | AC-PR-22~28 |
| M5 | 资讯层 | `grading/impact/impact_lexicon.json`（14 个真实 event_key）+ `pack` 接线 + `archive.py` 事件回填 + `event_study` | AC-PR-6~12 |
| M6a | 数据域接线（按 M0 结论裁剪） | `fundamentals/`、`flow/`、`macro/` 三包 + 各包 `None` 语义（**只做 M0 判定为可得的项**） | AC-PR-29~34 |
| M6b | 降级路径验证 | 对 M0 判定不可得的项，验证 `missingFlows`/`missingPeers`/`missingMacro` callout 正确出现且 `professionalCoverage.missing` 计入 | §3.2 的 L-B 交付线（≥8 章有实质内容） |
| M7 | 块生成与编排 | `professional.py`、`flows_blocks/peers_blocks/macro_blocks`、`news_blocks/technical_blocks/outlook_blocks` 扩展、`recognize.py` 登记新块型 | AC-PR-2（硬性块）、AC-PR-48、各章硬性块齐全 |
| M8 | 执行摘要与合规 | `exec_summary.py`、`disclosure.py` + 置信度计算 | AC-PR-35~39 |
| M9 | 校验与质量 | `report_validator.py` 新规则、`quality.py` 覆盖度、接地闸门 | AC-PR-40~42 |
| M10 | 前端 | 6 个新组件 + 分组导航 + 矩阵/权益渲染 + 打印样式 | AC-PR-43；vitest 绿 |
| M11 | 导出与文档 | `exporter.py` / `export_service.py` 三处一致 + `.env.example`/`README`/`api/README` 同步 | AC-PR-39 |
| M12 | 全量验证 | 一只真实 A 股 + 一只港股各跑一份，通读 §17.3 清单 | 全门禁 + 人工清单；§3.2 的 L-C 交付线 |


---

## 20. 范围外（明确不做）

1. **不做实时行情推送与盘中更新**：本报告是「某个 asOf 时点的快照」，实时性由既有刷新机制承担。
2. **不做期权/期货/衍生品分析**：当前标的域只有股票。
3. **不做卖方一致预期抓取**：一致预期数据源不稳定，且容易与模型结论混淆；本节用同业倍数与历史分位替代。
4. **不改单 worker 架构、不改 Alembic 真源、不反向定义字段**（三条不变量）。
5. **不在报告里给"买卖点"式交易指令**：只给评级、目标价区间与证伪条件，规避投顾合规风险。
6. **不为新章节新增独立 REST 写入口**：报告内容仍是 run 的产物，不是用户可编辑实体。
7. **不重构既有 `news/`、`quant/` 已有模块的内部实现**：只做增量接线，除非某函数签名必须扩展（已在 §16.2 列明）。

> **评审补注（PR-P0-6）**：本条现在有了具体含义——`perf_stats.py`（`TRADING_DAYS = 252`
> 与四处年化）、`forecast.py:195`、`ta_scorecard.py:238` 是历史存量，本轮**一律不动**。
> 因此 `AC-PR-20` 已收窄为「**本轮新增文件**不得自带年化常数」，而不是 v1 写的
> 「全仓库只有 `runtime.py` 有年化换算」——后者今天就不成立，也违反本条。

---

## 21. 评审结论（Review Verdict）

### 结论：**有条件通过**（Approved with Conditions）

v1 的**方向是对的**：把研报从「带图表的摘要」推到机构级，缺口定位（资讯无影响路径、
技术面无状态与背离、回测无可信度、预测无情景分层、缺资金面/同业/宏观、缺执行摘要与合规、
数值不可追溯）七条全部命中真实短板；12 章的信息架构与五组阅读路径也符合买方阅读习惯；
新增的 12 个量化模块基本都是纯函数、本地 CPU、可测、可复现，**在本项目的技术栈里是可行的**。

但 v1 **不能直接施工**：它有三类共 19 个具体缺陷，其中 6 个是阻断性的——照它写代码，
最可能的结果是「所有单测绿、一份 12 章报告也产不出来」。本次评审已把全部 P0/P1
**就地修进正文**（每处都带 `评审修订（PR-xx）` 标记与实测证据），文档版本升到 **v2**。

### 必须先满足的条件（Conditions）

下列条件**全部落地后**才可进入实现阶段（对应 §19 的 M0/M1）：

| # | 条件 | 判据 | 对应修订 |
| --- | --- | --- | --- |
| **C-1** | `sections` 容量上限在**三处**同步放宽到 12：`report_doc.schema.json::maxItems`、`ReportDoc.sections.max_length`、`FULL_SECTION_ORDER_V2` 长度 | `AC-PR-45` 绿；`schema_budget.measure().ok is True` 且 `depth <= 12` | PR-P0-1 / §3.0 |
| **C-2** | `depthLevel` 落 `quality_json`，**不进** `ReportDoc` 顶层；老报告缺省按 **1** 处理 | `AC-PR-46` 绿（`ReportDoc` 顶层键集合不变）；`AC-PR-3` 的缺省判 1 绿 | PR-P0-2 / PR-P1-6 / §14.1 |
| **C-3** | 新块型（`matrix` / `execSummary`）字段全部扁平，深度不增；既有 schema 金标同步更新 | `AC-PR-47` 绿；`test_schema_budget.py:113` 更新后仍绿；`BLOCK_TYPES` = 14 项 | PR-P0-3 / §14.1.1 / §16.6 |
| **C-4** | 台账扩展改为**纯 JSON**，删除 `prediction_ledger` 的 DDL | 迁移链 `upgrade head` / `downgrade base` 往返成功且不含该表操作；`AC-PR-28` 改为断言 `quality_json` | PR-P0-4 / §13.3 |
| **C-5** | `impact_lexicon.json` 的键 = 真实 `news/lexicon.json` 的 14 个 id（12 events + `other` + `research`） | `AC-PR-6` 的遍历断言绿（非空转） | PR-P0-5 / §4.2 |
| **C-6** | `AC-PR-20` 收窄为「新增文件不得自带年化常数」，既有四处存量不动 | `AC-PR-20` 的 grep 只扫 §16.1 新建文件 | PR-P0-6 / §20 补注 |
| **C-7** | 章块校验拆成**硬性块 / 尽力块**，预算裁剪后 `validate_doc` 仍通过 | `AC-PR-2` + `AC-PR-21` 同一次运行同时绿 | PR-P1-2 / PR-P1-3 / §3.1 |
| **C-8** | 契约 `sections` 保持 3 章、新四章走 `proSections`；`metricsLabels` 新章各 4 项且 ≤12 字符 | `contract.test.ts:281` 原样保留并绿；新增 `proSections` 断言绿 | PR-P1-7 / PR-P1-11 / §12.1 |
| **C-9** | `Settings` 新字段用 snake_case（`report_depth_level` 等），`.env` 用大写名 | `Settings().report_depth_level == 2` 且设 `REPORT_DEPTH_LEVEL=1` 后生效 | PR-P1-4 / §14.3 |
| **C-10** | `recognize.py::is_system_block` 认 `matrix` / `execSummary` | `AC-PR-48` 绿（两个块不被替换、不被剪枝） | PR-P1-5 / §11.1 |
| **C-11** | 迁移文件为 `api/app/db/migrations/versions/0017_report_professional.py`，`down_revision = "0016_arena_round2"`；`as_of` 按 `quota_tz` 的交易日 | 迁移往返绿；同一交易日两次 `put` 只留一行 | PR-P1-9 / PR-P1-10 / §13.1 |
| **C-12** | **执行 M0 数据域可得性闸门**并产出 `feasibility.md`；`fundamentals`/`flow`/`macro` 的范围按实测结论裁剪 | 四个数据域各有「可得/不可得/字段不全」结论；不可得项已在 `report_pro_enable_*` 落 `False` | PR-P1-13 / R-12 / §19 |
| **C-13** | 事件研究标明分层（L1/L2/L3）与真实 `n`，冷启动允许 `available:false`；新增 `news/archive.py` 做历史回填 | `AC-PR-10` 绿（冷启动返回 `available:false` + 真实样本说明，不硬凑） | PR-P1-1 / §4.3 |
| **C-14** | 新增端点权限登记为既有的 `market.read`，**不新增资源名** | `test_contract_permissions.py` 与 `web/lib/permissions.ts` 双向契约仍绿 | PR-P2-10 / §14.2 |
| **C-15** | §16.6 的既有金标逐项同步（schema 字节、`BLOCK_TYPES` 14 项、`version` 2、`block_ids.golden.json`） | 「新用例绿 + 老用例绿」同时成立 | PR-P1-12 / §16.6 |

### 何时可以撤回条件

C-1~C-3、C-6~C-11、C-13~C-15 是**纯实现纪律**，M1/M2 完成即自动满足，不需要额外决策。
C-4、C-5 是结构决策，已在 v2 里定死，不需要再讨论。
C-12 是**唯一需要真实世界答案**的条件：三个新数据域能不能拿到数据，
决定「12 章里到底有几章能有实质内容」。M0 一完成，`§3.2` 的 L-B/L-C 交付线就能落到确定数字上。

### 通过后仍然保留的判断（评审不做变更）

- **12 章的结构本身是对的**，不需要再压缩到 8 章。压缩会牺牲「同业」「宏观」这两个买方必看维度，
  而它们恰好是现有 `valuation`/`risks` 两章缺定量依据的根因。
- **新增 12 个量化模块不是过度设计**。它们各自回答一个具体问题（状态是什么/有没有背离/
  多周期是否共振/样本外还成立吗/参数抖动会崩吗/跑赢基准多少/回撤多深/尾部多大），
  没有一个是为了「看起来专业」而加的。
- **不做实时行情、不做期权、不抓卖方一致预期**（§20）——这些范围外的裁定是正确的，
  且与「不给买卖点式指令」的合规取向一致。

### 评审方法与可复现性

本评审**不采信 v1 的任何自我陈述**，逐条拿到本机重测。全部证据 E-1…E-12 见开头的
`## 评审记录` 表，关键实测命令：

```text
python -X utf8 -c "import sys; sys.path.insert(0,'api'); from app.agent.schema_budget import measure;
from pathlib import Path; b=measure(Path('api/app/agent/schemas/report_doc.schema.json'),
{'schemaBytes':65536,'schemaDepth':12,'validationNodes':5000});
print(b.bytes, b.depth, b.nodes, b.ok, b.headroom)"
# → 18412 11 659 True 1

grep -n "maxItems" api/app/agent/schemas/report_doc.schema.json     # → sections: maxItems 8
grep -n "max_length=8" api/app/schemas/report.py                    # → ReportDoc.sections
grep -rn "prediction_ledger" api/app                                 # → 无命中
grep -n "252" api/app/services/quant/perf_stats.py api/app/services/quant/forecast.py
```

**未改任何源码，未执行 `git commit`**（遵守本节点的约束）。
本次评审只修改 `docs/plans/research-report-institutional-grade/spec.md` 一个文件：
`70239 B / 1227 行` → 本版体积与行数以工作区实测为准，v1 → **v2**。

---

## 实施过程发现的方案缺陷

> 记录人：实现节点（node #2）· 日期：2026-11-28 · 范围：本轮实现期间发现的、与 §3–§16 设计判断不一致之处
> 纪律：**不静默偏离**。每条都给出「设计怎么说 / 实测是什么 / 本轮怎么处理」，已按右列落地。

### D-1（P0）`sections.maxItems` + 两个新块型 与 prompt 体积预算**互斥** —— §16.6 的字节估计漏算了一整个约束

| 项 | 内容 |
| --- | --- |
| 设计怎么说 | §3.0 说「`maxItems: 8 → 12` 只改标量值、深度不变；`bytes` 增量 < 10 B」；§16.6 说把 `test_schema_budget.py:113` 的 `18412` 改成「改动后的实测值（预计 ~19–21 KB）」，并「确认新体积仍 ≤ 60_000 / ≤ 32768」 |
| 实测是什么 | `maxItems` 本身确实只加 1 B。但 §16.2 同时要求**追加 `matrix` / `execSummary` 两个块型**（+`matrixCell`），在 `indent=2` 序列化下真源从 **18412 B → 24297 B**。而 `test_prompt_budget_depth.py::test_worst_case_prompt_fits_the_shared_budget` 钉死 `schema + system + prompt ≤ 31744 B`，最坏组合实测 **37526 B**。反解可得 `schema` 上限只有 **18515 B**，即留给两个新块型的空间是 **103 B** —— 一个 `matrix` 块型本身就要约 1.2 KB。**照 §16.6 施工，每一次生成都会 `prompt_over_budget` 失败**，而且失败发生在 spawn 之前（不花 token，但一份报告都产不出） |
| 本轮怎么处理 | ① 序列化改为 `indent=1`（语义完全等价，纯空白差异）；② 新块的 `minLength`/`maxLength` 交给 Pydantic 守（`StrictModel` 字段校验同值），schema 只保留 `required`/`enum`/`type`/`minItems`/`maxItems`。净效果 **18162 B**，最坏组合 **31391 B ≤ 31744 B**，深度仍 `11`、`ok=True`；③ `test_schema_budget.py` 金标同步为 `bytes=18162, depth=11, nodes=789`，`test_capabilities_api.py` 同步为 `18_162 B / sha1 e3deedccf9b9`；④ 已在 `test_current_schema_budget` 的 docstring 写明「体积略降不是风格偏好，而是硬约束」，防止后续 PR 改回 `indent=2` 而不自知 |

> **这条缺陷的教训值得单列**：§16.6 逐项列出了「既有金标要同步」，却**没有**把 `test_prompt_budget_depth.py` 的 31744 B 算进「改动 schema 的连带成本」。它把 schema 体积与 prompt 体积当成两个独立预算，而实际上它们是同一个加法。

### D-2（P1）`impact_lexicon.json` 的覆盖断言分母是 14 个**槽位**，真实键只有 13 个

| 项 | 内容 |
| --- | --- |
| 设计怎么说 | §4.2 / AC-PR-6 说「`news/lexicon.json` 的 `events[].id` ∪ `{otherEvent.id, researchEvent.id}`（实测 14 个）」，逐个断言有映射 |
| 实测是什么 | `events[].id` 是 12 个；`otherEvent.id = "other"`；但 **`researchEvent` 的值是字符串 `"rating"`**，与语义事件 `rating` **同键**。并集是 **14 个槽位 / 13 个不同值**。按值去重后遍历，分母会悄悄少一个——这正是 AC-PR-6 要防的「静默没映射」 |
| 本轮怎么处理 | `classifier_event_ids()` 返回**14 个槽位且不去重**；另加 `research_event_collision() -> "rating"` 显式报告冲突；测试拆成两条独立断言（槽位数 14 / 不同值 13），并补一条回归用例 `test_traversal_visits_each_slot_not_just_distinct_values`（构造缺 `rating` 的词典 ⇒ 必须报缺）。`impact_lexicon.json` 仍保留文档要求的 `research` 键，但它当前永不命中 |

### D-3（P1）`flows` / `macro` / `peers` 的返回形态 `dict | None` 会丢掉「为什么不可得」

| 项 | 内容 |
| --- | --- |
| 设计怎么说 | §8.1 / §9.1 / §10 三处都写 `-> dict | None`（拿不到就 `None`）；§2.3 又要求「不可用即生成 callout，文案说明原因」 |
| 实测是什么 | `flows_blocks.missing_callout()` / `peers_blocks.missing_callout()` / `macro_blocks.missing_callout()` 靠 `payload["reason"]` 决定措辞（非 A 股 vs A 股但接口失败，两种话必须不同）。返回裸 `None` 就把「为什么」丢了，只能写一句通用话 |
| 本轮怎么处理 | 三个 `build_*` **始终返回 dict**，不可得时 `available=False` + 中文 `reason`；`None` 只在内部子项上使用。§3.1 的「`metrics` **或** `callout`」判据据此成立 |

### D-4（P1）AC-PR-23「`prob` 排序与 `ret` 排序一致」按字面**不可能**成立

| 项 | 内容 |
| --- | --- |
| 设计怎么说 | AC-PR-23：概率与目标价同号单调，`prob` 排序与 `ret` 排序一致 |
| 实测是什么 | §7.1 给 base 概率 0.50、目标价 ≈ S0。概率降序必为 `base → bull/bear`，而目标价降序必为 `bull → base → bear`。两条排序在 `base` 上必然打架，除非三者相等（那又违反同号单调） |
| 本轮怎么处理 | 实现唯一可满足的形式：**bull 与 bear 之间**满足 `sign(Δtarget) == sign(Δprob)`（允许相等），且目标价次序 `bear ≤ base ≤ bull`。读法写进 `scenarios.py` 模块 docstring；`validate_scenarios()` 按该形式校验。建议 AC-PR-23 的措辞照此收窄 |

### D-5（P1）§6.3 的 `alpha` / `beta` 年化表述会给出错误结果

| 项 | 内容 |
| --- | --- |
| 设计怎么说 | §6.3：「`alpha` / `beta`：对日收益做 OLS，…，年化 × 252」 |
| 实测是什么 | `beta` 是**无量纲斜率**，乘 252 会把它变成没有含义的数（1.05 的 beta 变成 265）。只有 `alpha`（日收益差）需要年化 |
| 本轮怎么处理 | 只把 `alpha` 年化（`× TRADING_DAYS`），`beta` 原值。已在 `benchmark._ols()` 的 docstring 写明 |

### D-6（P2）§7.1 的 `μ_bull = p90(fhs)` 与 `forecast.py` 语义不符，会重复施加分布

| 项 | 内容 |
| --- | --- |
| 设计怎么说 | §7.1：`bull 目标价 = S0 * exp(μ_bull * T)`，`μ_bull = p90(fhs)` |
| 实测是什么 | `forecast.py` 返回的 `h.p90` **已经是目标价分位**，不是对数收益 μ。再套一次 `S0 * exp(·)` 会把分布施加两遍，量级完全错 |
| 本轮怎么处理 | 直接取 `h.p90 / h.p50 / h.p10` 作三情景目标价，与融合层 `build_scenario` 口径一致；docstring 注明这是等价改写 |

### D-7（P2）§4.3 的 `events=[(event_key, date)]` 缺发布时刻，无法严格实现「盘后顺延」

| 项 | 内容 |
| --- | --- |
| 设计怎么说 | §4.3 第 1 条：「`t0` 取事件发布后的第一个交易日；若发布在收盘后，顺延一日」 |
| 实测是什么 | `news` 只保留日期（`_session_date`），没有盘中/盘后标记 |
| 本轮怎么处理 | 统一把 `t0` 定为**严格大于事件日**的第一个交易日（等价于全部按盘后处理，保守方向 = 不引入前视偏差），口径写进返回值 `t0Rule` 供复核。调用方若已知是盘中发布，应传前一交易日 |

### D-8（P2）§6.1 的参数网格在 `strategies.py` 里**并不存在**

| 项 | 内容 |
| --- | --- |
| 设计怎么说 | §6.1：「网格在 `strategies.py` 里为每个策略声明（见 §6.2）」；§6.2：「每维 5 个取值 → 5×5 = 25 次回测」 |
| 实测是什么 | `strategies.py` 的 `StrategySpec.grid` 只有 **3 组邻域参数**，没有 `param_grid` 字段，也没有「每维 5 取值」 |
| 本轮怎么处理 | 用 `StrategySpec.grid` 做粗搜；`sensitivity()` 接受调用方传入的 `grid`，并以 `report_pro_sensitivity_max_runs=25` 为硬上限（超限返回 `{"skipped": True, "reason": ...}`）。**不新增 `param_grid` 字段**：那会改 `strategies.py`，违反 §20.7「不重构既有模块」 |

### D-9（P2）`sh000300` 全仓没有数据源 ⇒ 基准对比会长期是空行

| 项 | 内容 |
| --- | --- |
| 设计怎么说 | §6.3 默认 `benchmarks=("buy_hold", "sh000300")`，并规定「拿不到指数数据时该基准项返回 `None` 并在表里显示 `—`」 |
| 实测是什么 | `market_data/` 下**没有任何 `sh000300` 的 provider 实现**，这一行在接线前**永远是 `—`** |
| 本轮怎么处理 | 严格按设计返回 `None`（**绝不合成指数**，AC-PR-18 直接守这一条）；`benchmark.py` 的 `reason` 写明「未提供该指数的日线数据」。这是**已记录的已知限制**，不是缺陷掩盖 |

### D-10（P2）`perf_stats` 没有公开 `rnd`，§6 的「复用清单」不准确

| 项 | 内容 |
| --- | --- |
| 设计怎么说 | §16.1 把 `perf_stats` 列为新模块的复用目标 |
| 实测是什么 | `perf_stats` 没有 `rnd`（舍入助手在 `ta_scorecard.py`） |
| 本轮怎么处理 | 新模块用 `ta_scorecard.rnd` 或本地 `round`；`TRADING_DAYS` 仍统一从 `perf_stats` 取（AC-PR-20 守这一条，新增文件的 `grep 252` 为空） |

### D-11（P2）`ReportQuality` 新增键会打破既有「钥匙反射」金标

| 项 | 内容 |
| --- | --- |
| 设计怎么说 | §16.6 列了 8 条既有金标要同步，其中不含 `test_report_validator.py::test_quality_payload_shape` |
| 实测是什么 | 该用例用 `set(quality) == {...}` 精确比较键集合，加 `depthLevel` 必红 |
| 本轮怎么处理 | 同步该断言并加一条 `quality["depthLevel"] == 0`（这份快照没有量化包 ⇒ 五章模式）；同时断言 `professionalCoverage` **缺席**（它只在机构级装配真跑过时出现）。「只在有值时出现」是刻意设计：老报告没有这两个键，前端按可缺失读 |

### D-12（P2）§16.2 把 5 条校验规则全放在 `report_validator.py`，而该文件已 1210 行

| 项 | 内容 |
| --- | --- |
| 设计怎么说 | §16.2：`report_validator.py` 负责「新校验：硬性块齐全、情景概率和、矩阵标签、执行摘要 3+3、数字接地」 |
| 实测是什么 | 该文件实测 1210 行，而 `CLAUDE.md` 的硬阈值是单文件 ≤800 行。追加 60+ 行 = 让一项技术债变两项 |
| 本轮怎么处理 | 校验规则本体放 `api/app/services/report_evidence/pro_rules.py`（新文件、独立可测）；`report_validator.validate_doc()` 只增加**一行** `errors.extend(pro_rules.professional_problems(...))`。§16.1 的「新增文件」清单因此多出 `pro_rules.py` 一项 |

### D-13（P2）§16.2 漏了「新块型必须进 `BLOCK_REQUIRED`」

| 项 | 内容 |
| --- | --- |
| 设计怎么说 | §16.2 / PR-P1-5 只提到 `recognize.py::is_system_block` 要认两个新块型 |
| 实测是什么 | `report_validator.BLOCK_REQUIRED` 是抢救路径的判据，且 `test_salvage.py::test_block_required_matches_the_schema` 断言它与 schema 的 `required` **逐字段一致**。漏登记的后果不是「多留一块」，而是 `jsonschema.validate` 整份失败 ⇒ 用户拿到「这不是一份可用的投研报告」的卡片 |
| 本轮怎么处理 | 两个新块型都登记，且 `execSummary` 的字段列表与 schema `required` 逐字对齐（8 项，含 `horizonDays` / `confidenceBasis` / `asOf` / `depthLevel`） |

### D-14（P2）`forbidden` 加 `满仓` 会误伤既有的**机制描述**

| 项 | 内容 |
| --- | --- |
| 设计怎么说 | §12.1：`forbidden` 追加 `抄底`、`满仓` 等九项 |
| 实测是什么 | `technical_blocks.assumptions_rows()` 的「执行时点」行写的是「只做多，**满仓**或空仓」——那是在描述仓位机制，不是交易指令。加 `满仓` 会让 `test_templates_never_trip_their_own_forbidden_words` 直接红 |
| 本轮怎么处理 | 该词收窄为 **`满仓买入`**（指令形态），其余八项照加。理由：禁用词要拦的是「建议你满仓」，不是「回测按满仓执行」 |

### D-15（P3）§7.2 的期限与 `forecast.py::HORIZONS` 不一致

| 项 | 内容 |
| --- | --- |
| 设计怎么说 | §7.2：1 周 / 1 月 / 1 季 |
| 实测是什么 | `forecast.py` 模拟 `5 / 21 / 63 / 126` 四个期限 |
| 本轮怎么处理 | `layered_forecast()` 按 `h` 值匹配（5/21/63 对应「1周/1月/1季」标签），缺期限才退化到 `realized_vol`。多出的 126 期不用于分层预测，但仍在 `forecast.horizons` 里供其他块使用 |

### D-16（P3）§5.1 的 `confidence` 没有给归一化尺度

| 项 | 内容 |
| --- | --- |
| 设计怎么说 | 「`confidence` = 三个判据与阈值距离的归一化最小值（区间 `[0,1]`）」 |
| 实测是什么 | 没说分母是什么，不同实现会给出不可比的数字 |
| 本轮怎么处理 | 三个分母固定为：`ADX` 距阈值 / 趋势斜率门槛的 2 倍 / 波动分位距 0.7 与 0.5 的中点；各自 `clamp(0,1)` 后取最小值。**判不清时给低置信度**（波动分位落在 0.3–0.7 之间按 0.5 中点打折） |

### D-17（P3）新章 `heading` 会与 `thesis` 章首的 `execSummary` 争位置

| 项 | 内容 |
| --- | --- |
| 设计怎么说 | §11.1：`execSummary` 是 `thesis` 章**首块**；§16.2 又要求 `common.depth_titles()` 覆盖 12 章 |
| 实测是什么 | 若先按标题插 `heading`，`execSummary` 就不是首块；反之标题会跑到结论卡下面 |
| 本轮怎么处理 | `assemble_professional` 把 `execSummary` **前插**到 `thesis` 全部现有块之前（并先剔除旧 `execSummary` 保证幂等）；新四章各自首块用 `heading`（它们是独立章，没有「首屏」语义） |

### D-18（P3）`depth_level` 的判定条件比 §14.1 多一条，但**必须**有

| 项 | 内容 |
| --- | --- |
| 设计怎么说 | §14.1 只给了 `effective_depth_level(quality)`（读取侧：无键 ⇒ 1） |
| 实测是什么 | 生成侧还需要判「这次该出几章」。若只看 `report_depth_level=2` 配置项，那么在 `QUANT_ENABLED=0` 或机构级载荷未挂载时会补出 **12 个空壳章节** |
| 本轮怎么处理 | 新增 `snapshot_depth_level(snapshot)` 三条规则：① 无 `quant` ⇒ 0；② 有 `quant` 但无 `snapshot["professional"]` ⇒ 1；③ 否则取配置项（越界回落 1）。第②条同时保证**历史报告与既有单测停留在 8 章**（AC-PR-3 免改） |

---

## 评审节点补记（第 3 节点：最终评审发现的缺陷）

> 以下缺陷由代码评审核实（不是设计推演），全部已就地修复。前 18 条是实施节点自己
> 记下的；这一组是评审节点在真实 diff 上发现的，性质更严重——
> **它们让整个机构级特性在生产里不可达，而单元测试全绿**。

### D-19（P0）14 个机构级量化键只在 `_short_pack` 里出现，主路径从未产出

| 项 | 内容 |
| --- | --- |
| 设计怎么说 | §16.2「`quant/runtime.py` 追加 12 个键」；§7 的消费者读 `facts.regime` / `facts.scenarios` / `facts.walkforward` 等 |
| 实测是什么 | `_PRO_KEYS_EMPTY` 只被 `_short_pack`（日线不足 60 根）使用。探针实测 700 根日线的正常路径：`regime` / `divergence` / `resonance` / `walkforward` / `sensitivity` / `benchmark` / `drawdown` / `scenarios` / `layered` / `riskmetrics` / `factors` / `liquidity` / `eventStudy` / `targetSensitivity` **全部 MISSING**。其中 `regime` / `sensitivity` / `walkforward` / `riskmetrics` / `liquidity` / `event_study` / `factors` / `benchmark` / `drawdown` / `horizon` / `scenarios` / `divergence` / `multiframe` 这 13 个模块在 `api/app` 里**没有任何跨模块调用点** |
| 为什么测试没发现 | 各测试直接构造 `facts` 字典喂给消费函数，于是「模块自己算得对」与「报告里能看到」被分成两件事，后者完全没被覆盖 |
| 本轮怎么处理 | 新增 `quant/pro_facts.py::build_pro_facts()`：唯一装配点，逐键 `_guard` 独立降级，并做**生产者→消费者形状转换**（见 D-20）；`build_quant_pack` 主路径用 `**_pro_facts_for(...)` 追加。`test_quant_pack::test_pack_has_the_contracted_shape` 同步为 25 键（§16.6 金标同步） |

### D-20（P0）生产者与消费者的矩阵形状不一致，接通即 `AttributeError`

| 项 | 内容 |
| --- | --- |
| 设计怎么说 | §5.3 / §6.2 的矩阵以 `rows` / `cols` / `cells` 表达，未约定具体形状 |
| 实测是什么 | `sensitivity()` 返回 `rows={"param","values"}`、`cells=[[float]]`（二维数组）；`multiframe.resonance()["matrix"]["cells"]` 是 `[[{share,forward20,samples}]]`；而 `professional._sensitivity_matrix()` 按**扁平标量**读取（`rows=[str]`、`cells=[{"row","col","value"}]`）。直接接通会在 `cell.get("row")` 上抛 `AttributeError` |
| 本轮怎么处理 | 形状转换集中在 `pro_facts._flat_matrix()` 一处，消费端保持扁平读取；`stage.py` 的装配兜底从 `(KeyError, ValueError, TypeError)` 放宽到 `Exception`——四章不可得是「少四章」，不是「没有报告」 |

### D-21（P0）`snapshot["professional"]` 全仓只读无写，机构级特性不可达

| 项 | 内容 |
| --- | --- |
| 设计怎么说 | §2.1 的数据流图把 `professional` 画成快照里的一个键，未指明由谁写入 |
| 实测是什么 | 全仓检索：`snapshot["professional"]` 只有 4 处**读取**（`common.snapshot_depth_level` / `professional.assemble_professional` / `_professional` / `exec_summary`），**0 处写入**。`build_flows` / `build_fundamentals` / `build_macro_context` 三个新数据域只在各自包内部被引用 |
| 后果 | `snapshot_depth_level()` 恒返回 1 ⇒ `assemble_professional()` 恒 `active=False` ⇒ `depthLevel` 永不为 2、12 章永不生成、`professionalCoverage` 永不出现。整个 M0–M12 在运行时是死代码 |
| 本轮怎么处理 | `depth_runtime.build_professional_payload()` 成为唯一写入点，在 `attach_depth()` 末尾挂载（必须在 quant 之后，否则校验侧先看到 level 2 再看到空 facts）；`DEPTH_KEYS` 加入 `professional`，避免撑爆快照落盘预算 |

### D-22（P1）`market_extra` 模型未在 `models/__init__.py` 注册

| 项 | 内容 |
| --- | --- |
| 实测是什么 | `'market_extra' in Base.metadata.tables` = `False`。测试的 `create_all` 建不出这张表，运行期日志持续报 `no such table: market_extra` |
| 后果 | 缓存永远不命中 ⇒ 每次生成都打真实外网（实测 `fundamentals` 单次 28s、`flows` 19s、`macro` 16s）⇒ `test_workflow_trial` 的 trial 卡在 `running` 直到 40s 超时 |
| 本轮怎么处理 | `models/__init__.py` 补 `from .market_extra import MARKET_EXTRA_KINDS, MarketExtra` 并加入 `__all__`。这同时修好 Alembic autogenerate 看不到该表的隐患 |

### D-23（P1）「硬性块不齐」被当作文档错误，把降级变成整份失败

| 项 | 内容 |
| --- | --- |
| 设计怎么说 | §3.2「禁止为凑章数造假……允许三到四章诚实地降级」；AC-PR-41 用 `professionalCoverage.score` 表达缺口 |
| 实测是什么 | `pro_rules.professional_problems()` 把「硬性块不齐」和「情景概率和 ≠ 1 / 矩阵标签错位 / 摘要不是 3+3」混在同一个返回列表里，`validate_doc` 无差别并入 `errors`；`run_manager` 见 `outcome.errors` 非空即 `_finalize_failure`。实测报错：`机构级硬性块不齐：catalysts, flows, fundamentals, thesis` ⇒ run `failed` |
| 本轮怎么处理 | `pro_rules.COVERAGE_PREFIX` 标记覆盖度类问题，`validate_doc` 据前缀记 `repairs`（不记 `errors`）；文档语义错误仍然判失败。降级与失败的边界回到 §3.2 |

### D-24（P1）`exec_summary` 把 `risk_metrics.var` 当字典读

| 项 | 内容 |
| --- | --- |
| 实测是什么 | `risk_metrics()` 的 `var` / `cvar` 是**按置信度排列的列表**（`[{"confidence":0.95,"var":…}]`），而 `_fallback_risks` 写的是 `var.get("p95")` ⇒ `AttributeError: 'list' object has no attribute 'get'`（完整栈已取到：`exec_summary.py:145`） |
| 后果 | 执行摘要装配失败 ⇒ `stage.errors` 非空 ⇒ 整份报告 `failed` |
| 本轮怎么处理 | 新增 `_var_at(risk_metrics, confidence=0.95)`，同时接受列表与 `{"p95"}` 两种形态 |

### D-25（P1）机构级数据域的阻塞调用没有超时，拖垮主链路

| 项 | 内容 |
| --- | --- |
| 设计怎么说 | §18 R-2 只给了**回测**预算（`report_pro_backtest_budget_sec`），没给**网络数据域**预算 |
| 实测是什么 | 三个域串行 `asyncio.to_thread` 最坏 63s，而 `run_manager` 与测试都在等它；`test_workflow_trial` 的 40s 轮询超时先到，表现为「trial 一直 running」 |
| 本轮怎么处理 | 新增配置 `report_pro_timeout_sec`（默认 6s，`ge=1, le=120`），`asyncio.wait_for` 包住整块载荷；超时 ⇒ 不写 `snapshot["professional"]` ⇒ 档位停在 1（完整 8 章报告），绝不拖累主链路 |

### D-26（P2）`build_professional_payload` 跨线程使用 `Session` 与 ORM 实例

| 项 | 内容 |
| --- | --- |
| 实测是什么 | 第一版把 `session` 和 `instrument` 直接传进 `asyncio.to_thread`，日志报 `Instance <Instrument> is not bound to a Session; attribute refresh operation cannot proceed` |
| 本轮怎么处理 | 线程内 `SessionLocal()` 自建会话、用完即关；只传标量（symbol / market / sector）与纯数据（snapshot / bars） |

### D-27（P3）§16.2 把新块型写在 `api/app/schemas/blocks.py`

| 项 | 内容 |
| --- | --- |
| 实测是什么 | `schemas/blocks.py` 只有 44 行，是 `BlockRangeResponse` / `BlockHit` 的**响应壳**（被 `routers/reports.py` 引用）；块型定义的真源在 `schemas/report.py` |
| 本轮怎么处理 | 实现按真源落在 `schemas/report.py`（正确），spec 该行路径属笔误，记录于此 |

---

## 本轮实现自检（按 §17.1 门禁逐条）

| 门禁 | 实测 |
| --- | --- |
| `pytest` 全量 | **4341 → 4949 项**（新增 608）；除 2 条 admin「20k 用户 < 40ms」计时用例在全量负载下抖动外全绿，该 2 条单独运行通过 |
| `vitest` 全量 | **112 文件 / 1609 passed · 1 skipped** |
| `tsc --noEmit` | 干净 |
| `eslint .` | 干净 |
| `ruff check api` | `All checks passed!` |
| `schema_budget.measure()` | `bytes=18162, depth=11, nodes=789, ok=True, headroom=1` |
| `grep -r "create_all" api/app` | 空（`models/market_extra.py` 注释里曾出现该词，已改写以守住 `test_boundaries`） |
| `grep 252` 新增 quant 模块 | 空（年化统一 `perf_stats.TRADING_DAYS`） |
| 迁移链 | `0017_report_professional` 为唯一 head，`upgrade head` / `downgrade base` 往返成功 |

**未执行 `git commit`**（遵守本节点约束）。
