# 实施者 F（前端）交接说明

> 范围：`web/**`（M84 前端基础 + M86 研判一览条）。以下是**与后端 / 主线对表**所需的约定，以及实施中发现的 spec 偏差。

## 1. 前端对后端产物的读法（后端 E 必须对齐，否则前端降级为普通块）

| 约定 | 前端怎么判 | 对后端的要求 |
| --- | --- | --- |
| 系统事实表 | `table.caption` 以契约 `captionPrefix`（`系统计算｜`）开头，且所在章节 ∈ news / technicals / outlook（块 id 前缀） | caption 一律以 `captions.*` 开头；前端显示时去掉前缀并挂「系统计算 · 可复现」角标 |
| 系统指标卡 | 章节 ∈ 三个深度章，且**所有** `label` 都在 `metricsLabels[section]` 白名单里 | 指标卡 label 用契约原文 |
| 系统图表 | 深度章内的 `chart` 一律视为系统图；`kind=band` 在任何章都视为系统图 | **三个深度章里模型不得写 chart**（模型只写 callout / heading / bullets / scenario.assumptions），否则会被误挂角标 |
| 增强单元格 | 仅在系统事实表里：列 `key=score` 或 label 为「评分」（及 ≤4 字以「评分」结尾）→ 发散条；`key=grade` 或 label「判级」→ A/B/C/D 徽标（单元格以字母开头，可带「（样本外失效）」后缀）；`key=bucket` 或 label「落点」→ 五档刻度尺（`<P5` / `P5-P25` / `P25-P75` / `P75-P95` / `>P95`，兼容 en-dash） | 评分单元格是带符号 ASCII 数字（`+1.00` / `-0.50`），不要写「数据不足」以外的文字；落点单元格用 impl-contract §4.6 的 bucket 字面量 |
| band 图 | 6 条系列按**名称**取色：`历史收盘 / P5 / P25 / P50 / P75 / P95`；`null` 段不画；衔接点只要 P50 与历史收盘同值，其余分位缺省时前端自动收拢到该点 | 与 spec §4.4 一致即可 |
| 研判一览条 | 读 `quality.quant.digest`：`{score, label?, coverage(百分数), dispersion, band80:{p10,p90,text?}, dims:[{id,label,score|null,direction?,available?,section?,reason?}]}`；维度 `id` 取 `fundamentals / valuation / technicals / strategy / news`，点击后优先定位到 `technicals→评分卡`、`strategy→策略绩效`、`news→事件分布` 系统表，找不到则只切章节 | digest 全字段可缺省；`score=null` 或 `available=false` 画虚线框并显示 `reason` |
| 自动汇总提示 | `quality.quant.interpretation` 里值为 `fallback` 的个数，写入可信度抽屉：「N 处为自动汇总」 | 键值按 spec §4.5（`model` / `fallback`） |
| 工作流契约 | `contracts/workflow.json` 的 `sections[].optional === true` ⇒ 编辑器对该章节显示「可选（缺省按默认协议完成）」而不是「未被任何步骤覆盖」 | 已按 W2 落地的契约（version 2）读取并通过测试 |

## 2. 与 spec 的偏差 / 发现

1. **角标的识别对「模型写的图表」是粗粒度的**（见上表第 3 行）。spec §12.3 只说“事实块”，图表没有 caption 前缀可认，所以按“深度章内的图即系统图”判定。如果后端希望模型也能在这三章里画图，需要给系统图加 `title`/`note` 前缀（前端已兼容 `系统计算｜` 前缀）。
2. **柱状图零基线只在“数据跨零”时启用**（spec §12.4 原文）；全为正数的柱状图沿用原有“截断域 + 自底部长出”的画法，未改动以免回归既有报告。折线 / 面积图新增“`null` 断开成多段”（原实现会把 `null` 两侧连成一条线，违背“不插值”）。
3. **方法说明文案放在独立文件 `lib/copy.evidence.method.ts`**（spec 写 `copy.evidence.ts`）：`copyEvidence` 被首屏的角标引用，把整段方法文案放进去会让它们进首屏 chunk（实测 +1.4 kB gz）；拆出后只有懒加载的 `MethodSheet` 引用。
4. **研判一览条挂在文章正文顶部（摘要 / 关键指标之下），不挂在 sticky 的 `.report-top` 里**：`.report-top` 有 55% 高度上限，再加一条会挤占窄屏阅读空间。
5. e2e 夹具：`tests/e2e/fixtures/depth-sections.mjs` 把 **v2 起**的样例报告升级为八章（v1 保持五章，守住老报告兼容）；`quality.quant` 同样 v2 起才有。
6. `web/tests/e2e/workspace.spec.ts` 新增“研判 Tab：扇形图 / 情景表 / 一览条”用例；**本机未能跑通**：Playwright 的 `webServer`（`next dev` 中间件）报 `EvalError: Code generation from strings disallowed for this context`，180 s 超时，与本次改动无关（dev 模式 edge middleware 的 devtool eval 与本机 Node 环境冲突），故 e2e 未验证，单测（vitest）已覆盖同一路径。
7. 无需增补 `api/tests/fixtures/block_ids.golden.json`：块 id 规则不变（`sectionId#index`），新章节沿用；`blocks.test.ts` 新增用例只断言本地规则。

## 3. 实测

- `npx vitest run`：92 个文件、1359+ 用例全绿（新增：evidence / band-chart / table-evidence / report-tabs-depth / report-digest 五个文件，另在 contract / blocks / grounding / workflow.contract 追加用例）。
- `npx tsc --noEmit`、`npx eslint .` 干净。
- `npm run build` + `node scripts/check-bundle.mjs`：`/[symbol]` 首屏 **238.7 kB gzip ≤ 245 kB**；`BandChart` / `ReportDigest` / `MethodSheet` 及方法说明文案均不在首屏 chunk。
