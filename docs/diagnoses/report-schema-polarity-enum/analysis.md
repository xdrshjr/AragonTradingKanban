# 研报生成失败：`polarity: 'neg'` 不是合法枚举

> 诊断节点产物 · 只读分析，不含修复代码
> 生产实例：`https://aragontrading.online/US%3ANVDA?report=806031c8af084b83ae27fa6d7cc43536`
> 复现脚本：`.run/repro_polarity_enum.py`（gitignored 本地脚本，只读，不写库、不发网络请求）

---

## 1. 问题描述

用户在生产环境对 `US:NVDA` 发起研报生成，流程走到 **S8 自检与提交**（面板显示 8/9）后卡死，
最终以失败收场并弹出：

```
result_schema_unsatisfied · sections/0/blocks/8/items/0/polarity:
'neg' is not one of ['bullish', 'bearish', 'neutral', None]
```

同时面板给出误导性的结论与建议：

> 下一步 · **模型没能提交合规报告**。看本次工作区里 NDJSON 日志中最后一次提交的拒绝原因；
> 也可以换一个更强的模型再试。

**这条提示是错的。** 模型交付的文档本身合规，是**我们自己的服务端代码**在模型提交之后
往报告里插入了一张指标卡，写进了一个 schema 不允许的值，然后由我们自己的校验器把它判死。
换更强的模型、重试、看 NDJSON，三条建议全部无效——因为问题不在模型侧。

现场还留下了两个特征，后面会用到：

- 「已保存一版临时报告（v14），可作为原始产出阅读」——失败路径写出的 provisional 版本；
- 面板已打印 `结构修补：机构级章节降级：macro, peers`，这一行是**注入代码路径执行过的直接证据**。

### 1.1 现象归纳

| 项 | 观测 |
| --- | --- |
| 失败阶段 | S8 自检与提交（模型已提交、工具调用 24 次） |
| 错误码 | `result_schema_unsatisfied` |
| 报错位置 | `sections/0/blocks/8/items/0/polarity` |
| 非法值 | `'neg'` |
| 合法集合 | `['bullish', 'bearish', 'neutral', None]` |
| 归因 | 服务端证据装配阶段自注入，非模型输出 |

---

## 2. 复现步骤

### 2.1 一键复现（已实测，逐字命中）

```text
cd M:/takoAI/AragonTradingKanban
python .run/repro_polarity_enum.py
```

实测输出（原样摘录）：

```text
========================================================================
① 系统注入的指标卡会写出什么 polarity？
   grade='strong'     -> polarity='pos'    ★非法（不在 schema 枚举内）
   grade='moderate'   -> polarity='neutral' 合法
   grade='weak'       -> polarity='neutral' 合法
   grade='anecdotal'  -> polarity='neg'    ★非法（不在 schema 枚举内）
   grade=None         -> polarity='neutral' 合法
========================================================================
② 把上述块放进 sections/0/blocks/8/items/0，用仓库的 schema 校验：
   实际产出: sections/0/blocks/8/items/0/polarity: 'neg' is not one of ['bullish', 'bearish', 'neutral', None]
========================================================================
③ 与生产截图对比：
   生产观测: sections/0/blocks/8/items/0/polarity: 'neg' is not one of ['bullish', 'bearish', 'neutral', None]
   本地复现: sections/0/blocks/8/items/0/polarity: 'neg' is not one of ['bullish', 'bearish', 'neutral', None]
   逐字一致: True
========================================================================
④ 同一批值放进 `tone` 字段（词表 pos/neg/neutral）是否合法？
   _strength_polarity('strong')='pos' -> 作为 tone 合法
   _strength_polarity('anecdotal')='neg' -> 作为 tone 合法
```

**第 ③ 行是本报告的核心证据**：本地用仓库自己的 `report_doc.schema.json` 校验，产出的报错
与生产观测**逐字节相同**。第 ④ 行则点明了真凶——`pos`/`neg` 是 `tone` 的词表，被写进了
`polarity` 字段。

### 2.2 手工最小复现（不依赖脚本）

1. 读 `api/app/agent/schemas/report_doc.schema.json`，看 `$defs.metric`：

   ```python
   import json, pathlib
   s = json.loads(pathlib.Path("api/app/agent/schemas/report_doc.schema.json").read_text("utf-8"))
   print(s["$defs"]["metric"]["properties"]["polarity"])
   # {'enum': ['bullish', 'bearish', 'neutral', None]}
   print(s["$defs"]["metric"]["properties"]["tone"])
   # {'enum': ['pos', 'neg', 'neutral', None]}
   ```

2. 调生产者，看它吐什么：

   ```bash
   cd api
   python -c "from app.services.report_evidence.professional import _strength_polarity as f; print([f(g) for g in ('strong','moderate','weak','anecdotal')])"
   # ['pos', 'neutral', 'neutral', 'neg']
   ```

3. 两者一对照即成立：`_strength_polarity` 的值域是 `{pos, neutral, neg}`，
   而 `polarity` 的定义域是 `{bullish, bearish, neutral}`。交集只有 `neutral`。

### 2.3 生产复现条件（如何在线上再次触发）

三个条件同时满足即 100% 复现，与标的无关：

1. 深度档位生效（`has_depth`）→ 12 章机构级报告；
2. 证据装配跑到 `assemble_professional`，即 `snapshot["professional"]` 是 dict；
   面板上的 `机构级数据域：资金面 / 同业 / 宏观已装配（12 章）` 即此条件成立；
3. `grade_evidence_strength()` 返回 `strong` 或 `anecdotal`——只有这两级会吐出非法值，
   `moderate` / `weak` 恰好落在 `neutral` 上逃过一劫。

> 用户本次的现场正好命中 `anecdotal`：面板自述「财务为单季原始美元、**最新期 2026-10-31 全空**；
> 估值倍数为 **null（proxy=true）**」。财务与估值双缺 ⇒ 样本门槛不达标 ⇒
> `evidence_strength._grade()` 落 `anecdotal` ⇒ `_strength_polarity('anecdotal') == 'neg'`。
> 这解释了为什么报错值是 `'neg'` 而不是 `'pos'`——**数据越差的标的越容易触发**。

---

## 3. 根因分析

### 3.1 一句话根因

`api/app/services/report_evidence/professional.py:409-412` 的 `_strength_polarity()` 返回的是
**`tone` 词表**（`pos` / `neg` / `neutral`），但 `common.py:180-184` 的 `metric()` 把它写进了
**`polarity` 字段**（`bullish` / `bearish` / `neutral`）。字段选错，词表随之错位，
两个各自内部自洽的模块拼在一起就是非法文档。

### 3.2 代码证据

**生产者（错在词表）** —— `api/app/services/report_evidence/professional.py:409-412`：

```python
def _strength_polarity(grade: Any) -> str:
    """分级 → 指标色：只有 `strong` 是正向后验，`anecdotal` 明确不作为结论。"""
    return {"strong": "pos", "moderate": "neutral",
            "weak": "neutral", "anecdotal": "neg"}.get(str(grade), "neutral")
```

注意它的 docstring 写的是「分级 → **指标色**」。作者的本意确实是 `tone`（颜色），
函数名却叫 `_polarity`。这一个命名错误同时埋下了两个后果：
① 值写进了 `polarity`；② 真正负责染色的 `tone` 永远没人填。

**写入点（错在字段）** —— `professional.py:391-394`：

```python
items = [
    metric("结论可信度", str(facts.get("gradeText") or DASH),
           _strength_polarity(facts.get("grade"))),   # ← 值塞进 polarity
    metric("可信度得分", str(facts.get("score"))),
]
blocks.append(metrics_block(items))
section["blocks"] = blocks          # ← 追加到 thesis 末尾
```

`common.py:180-184`：

```python
def metric(label: str, value: str, polarity: str = "neutral", refs: list[str] | None = None) -> dict[str, Any]:
    item: dict[str, Any] = {"label": label, "value": value[:32], "polarity": polarity}
```

签名第三个位置参数就是 `polarity`，于是 `'neg'` 原样落到 wire 上。

**schema 定义域** —— `api/app/agent/schemas/report_doc.schema.json:195-210`：

```json
"tone":     { "enum": ["pos", "neg", "neutral", null] },
"polarity": { "enum": ["bullish", "bearish", "neutral", null] }
```

同一个 `metric` 对象上并存两个语义相同、词表不同的枚举——这是本 bug 的结构性土壤。

**Pydantic 镜像同步了同一处割裂** —— `api/app/schemas/report.py:54` 与 `:58`：

```python
tone:     Literal["pos", "neg", "neutral"] | None = None
polarity: Literal["bullish", "bearish", "neutral"] | None = None
```

### 3.3 为什么模型完全没有责任：注入发生在 CLI 校验**之后**

这是本 bug 最反直觉、也最需要留档的一点。看 `report_validator.py:707-727` 的执行顺序：

```python
schema = json.loads(schema_path.read_text(encoding="utf-8")) if schema_path is not None else load_schema()
stage = run_evidence_stage(          # :708  ← 这里注入我们的块
    repaired, snapshot, repairs, schema, _clamp_node, mock=mock, ...
)
...
try:
    jsonschema.validate(repaired, schema)     # :724  ← 才发现非法，但已经是自己的手笔
except jsonschema.ValidationError as exc:
    location = "/".join(str(part) for part in exc.absolute_path) or "<root>"
    errors.append(f"{location}: {exc.message[:300]}")
```

`run_evidence_stage` 内部 → `stage.py:115` `assemble_professional(doc, snapshot, repairs)`
→ `professional.py:339` `_augment_strength(doc, snapshot)` → 注入 `polarity: 'neg'`。

因此时间线是：

```
模型 submit_result  ──► CLI 用同一份 JSON Schema 校验并接受（结构化结果合法）
        │
        ▼
run_manager 拿到合规 doc ──► report_validator.validate_doc
        │
        ├─ :708  run_evidence_stage  → assemble_professional → 注入 polarity='neg'  ★污染点
        │
        └─ :724  jsonschema.validate(自己刚污染过的 doc)  → 报错
                        │
                        ▼
              errors 非空 → run_manager.py:759-767
              _finalize_failure(..., "result_schema_unsatisfied", ...)
                        │
                        ▼
              前端文案："模型没能提交合规报告"   ← 归因到了无辜的一方
```

**结论：只要走到深度证据装配，模型提交得再完美也必然失败。** 这不是模型的合规性问题，
是我们把自家装配器的 bug 记在了模型账上。

### 3.4 现场旁证：用户面板文本证明注入路径确实执行了

用户在聊天里贴出的面板日志，本身就是这段代码路径的执行痕迹：

| 面板文本 | 对应代码 | 说明 |
| --- | --- | --- |
| `机构级数据域：资金面 / 同业 / 宏观已装配（12 章）` | `snapshot["professional"]` 非空 | `assemble_professional` 的前置闸门成立（`professional.py:331`） |
| `结构修补：机构级章节降级：macro, peers` | `professional.py:350-351` `repairs.append(f"机构级章节降级：...")` | 该行在 `_augment_strength`（:339）**之后**才追加 ⇒ `_augment_strength` 必定已执行 |
| `量化：评分卡、回测与预测完成（ok）` | `snapshot["quant"]["facts"]` 存在 | `grade_evidence_strength` 能取到 facts，不早退（`evidence_strength.py:90-96`） |
| 报错 `items/0` | `items[0]` = `metric("结论可信度", ...)` | `_augment_strength` 的 items 列表第 0 项正是带 `_strength_polarity` 的那条 |

其中**最后一行是决定性的**：`items/0` 精确对应 `_augment_strength` 里带病的那一条。
若换成模型自己写的 metrics 块，`items/0` 不会恰好就是「结论可信度」。

> 关于 `blocks/8`：`_augment_strength` 把 metrics 块 append 到 `thesis` 末尾，
> 所以它落在该章尾部。绝对下标取决于模型写了几块、以及
> `_prepend_exec_summary`（:340）是否额外前插了一块，故 `8` 只是与「末尾位置」一致；
> 真正的身份认定靠 `items/0` + 枚举字面量 + `anecdotal` 分级三点交叉，不依赖这一个数字。
>
> ★评审更正（M-1）：原文写「落在该章**最后**一个下标上」不准确。`professional.py:398`
> 先 `blocks.append(metrics_block(items))`，:400-404 若 `facts["gaps"]` 非空还会
> **再 append 一条 callout**。`anecdotal` 分级恰恰是缺口非空的典型（docstring :382-383
> 明说 `anecdotal` 要并列显示缺口），所以 metrics 块通常位于**倒数第二**、callout 才是末块。
> 生产观测的 `blocks/8` 与此相容（callout 在 `9`），但推理依据必须换成「末尾区段」而非
> 「最后一个下标」。见 §7.3 的实测复现。

### 3.5 为什么现有修复机制救不回来

仓库有一套「格式越界自动收敛」机制（v12 的 clamp），但它**只管长度和条数，不管枚举**
——`report_validator.py:434-512` 的 `_clamp_node` 只处理三类明写上界：

```python
max_length = node.get("maxLength")      # :458  字符串按句边界截断
max_items = node.get("maxItems")        # :467  列表截掉多余条目
max_properties = node.get("maxProperties")  # :488  字典丢非必填键
```

没有 `enum` 分支。所以 `'neg'` 一路穿过 `normalize_doc` → `clamp_doc` → `jsonschema.validate`，
没有任何一环能把它纠正成 `bearish`。

同理，`salvage_doc()` 抢救的也是**模型原始产出**（JSON 截断、多余键），而本处污染发生在
抢救之后的装配阶段，抢救逻辑同样看不见它。

### 3.6 连带缺陷：即使值合法，这张卡也永远不会染色

`polarity` 在指标渲染上**没有任何消费者**。前端 `MetricsBlock` 读的是 `tone`：

- `web/components/report/blocks/MetricsBlock.tsx:111`：`TONE_CLASS[metric.tone ?? 'neutral']`
- `web/lib/types.ts:264-275`：`Metric.tone` 与 `Metric.polarity` 并存，`Metric.polarity` 只被版本对比 `MetricDelta` 使用
- 全仓 `.tsx` 里 `polarity` 的读取仅出现在 `web/tests/compare-view.test.tsx`（对比视图用例）

所以即便把 `'neg'` 改成合法的 `'bearish'`，`结论可信度` 这张卡的 `tone` 仍是 `undefined`
⇒ 回落 `neutral` ⇒ **"样本不足"永远画不出警示色**。修 bug 时必须连带修掉这半截意图，
否则会得到一个"不再崩、但功能依旧静默失效"的假修复。

### 3.7 影响范围放大器：`tone` 与 `polarity` 并存的命名地雷

全仓排查后确认，`pos`/`neg` 词表出现在 `tone` 上是**正确**的，唯一把 `tone` 词表
写进 `polarity` 的就是 `_strength_polarity`：

| 位置 | 返回值 | 判定 |
| --- | --- | --- |
| `professional.py:411-412` `_strength_polarity` | `pos` / `neg` | ★**非法**（写进 polarity） |
| `technical_blocks.py:356-365` `_polarity` / `_polarity_inverse` | `bullish` / `bearish` / `neutral` | 正确 |
| `common.py:313-319` `polarity_for` | `bullish` / `bearish` / `neutral` | 正确 |
| `mock_runner.py:411-509` | `"tone": "pos"/"neg"` | 正确（是 tone） |
| `macro_blocks.py:64-67`、`flows_blocks.py:66-71` | `bullish` / `bearish` / `neutral` | 正确 |

即**唯一元凶**就是 `_strength_polarity`，其余生产方都守规矩。

---

## 4. 影响面

| 维度 | 范围 |
| --- | --- |
| 触发条件 | 深度档（12 章）+ `snapshot["professional"]` 装配成功 + 可信度分级为 `strong`/`anecdotal` |
| 失败率 | 满足上述条件时 **100% 失败**，与标的、模型强弱、重试次数无关 |
| 用户可见后果 | 整份研报降级为 provisional（本次 v14 临时版），无正式报告；额外白付一次完整生成成本（面板估算 `$0.99`） |
| 数据质量相关性 | **数据越差越容易炸**：财务/估值缺失 ⇒ `anecdotal` ⇒ `'neg'`。恰好是"最需要报告"的标的先失败 |
| 误导成本 | 错误提示「模型没能提交合规报告」+「换更强的模型再试」→ 用户重试必然再次失败，成本翻倍 |
| 波及面 | 所有深度研报生成的用户；`strong` 分级同样非法（`'pos'`），只是「结论可信度高」的好标的较少同时满足财务全空 |
| 历史痕迹 | `docs/plans/investment-research-report/spec.md` E-60 记录的 `cost_ledger` 中 `result_schema_unsatisfied` 2 次失败，很可能同类；建议按本报告 §2.3 条件回查 `api/workspace/runs/*/aragon.ndjson` |
| 不受影响 | 标准五段式（`has_depth` 为假时不进 `assemble_professional`）、mock 路径、对比视图、`cite` 追问 |

---

## 5. 候选修复方案

| # | 方案 | 改动 | 侵入性 | 风险 | 工作量 | 评价 |
| --- | --- | --- | --- | --- | --- | --- |
| **A** | 只改词表：`_strength_polarity` 返回 `bullish`/`bearish`/`neutral` | `professional.py:411-412` 一行字典 | 极低（1 行） | **低但不彻底**：崩溃消失，但按 §3.6 这张卡仍然永不染色，等于把"响亮的失败"换成"静默的功能缺失" | 5 分钟 | 止血可用，不可作为终态 |
| **B** | 改字段：让 `_strength_polarity` 改名 `_strength_tone` 并把值写进 `tone`；`metric()` 增加可选 `tone` 形参 | `professional.py:392-393,409-412` + `common.py:180-184` | 低（2 文件，纯新增可选参数） | 低。`metric()` 新增关键字参数默认 `None`，不影响其余 20+ 调用点；`tone` 是 `MetricsBlock` 真正的消费者 | 20 分钟 | **修在真意图上**：既合法又能真正染色 |
| **C** | 装配后加护栏：`run_evidence_stage` 返回后对注入块做一次 schema 校验，非法则**降级丢块**而非整份失败 | `report_validator.py:708` 附近新增守卫 | 中（改校验主流程） | 中。需明确"丢哪一块"的语义与留痕，避免掩盖真问题；但能一劳永逸消灭"我方注入搞死整份报告"这一类故障 | 1~2 小时 | 系统性防线，建议与 B 同时落 |
| **D** | 扩 `_clamp_node` 支持 `enum`（非法值回落默认） | `report_validator.py:434-512` | 中高 | 高。enum 含语义，自动改写等于替内容做判断，违反仓库既有的「只收敛长了/多了，不猜内容」（S-4）纪律 | 半天 | **不建议**，与既有设计原则冲突 |

---

## 6. 推荐修复

> ★评审动议（见 §7 与文末 `## 评审结论`）：本章与 §5 的 A/B/C/D 四选一**被评审推翻**。
> §7.6 证明 B 与 C 都落在「拼装器各自打补丁」的层面，而本 bug 的失效模式是
> **同一字段两个词表并存**这一契约缺陷；评审改为推荐方案 **E**（合并极性字段）。
> 读者应以 `## 评审结论` 为准，本章保留为方案演进的留档。

**推荐 B + C 组合**（B 修根因，C 补系统性护栏），不采用 A、不建议 D。

### 6.1 为什么是 B 而不是 A

A 只让报错消失。按 §3.6 的实测，`MetricsBlock` 读 `tone`，`polarity` 在指标渲染上零消费者，
所以 A 之后「结论可信度」这张卡依旧是中性灰——`_strength_polarity` 的 docstring 明确写着
「分级 → 指标色」，A 恰好把这个功能的**最后半截意图**丢掉，属于典型的"修好报错、留下静默失效"。
B 把值写进作者本来想写的字段，一处改动同时满足两件事：合法 + 真的染色。

同时把函数名从 `_strength_polarity` 改为 `_strength_tone`——名字错位正是本 bug 的第一因，
留着旧名字等于保留复发条件（下一个给它加分支的人会继续照着 `pos/neg` 写）。

### 6.2 为什么必须叠加 C

B 只是修好了这一处。但 §3.5 已经证明：clamp 不处理 enum，salvage 看不到装配期的污染，
**服务端自注入的块没有任何一道防线**。只要再有人写一句 `metric(..., "pos")`，
同样的 `result_schema_unsatisfied` 会一模一样地复现，而错误提示依旧指向模型。

C 的语义应当是**诚实降级而非静默丢弃**：注入块非法 ⇒ 丢掉该块 + 写一条 `repairs`
（如「指标卡取值非法已丢弃：结论可信度」）⇒ 该章可能进 `missing` ⇒ `status=degraded`。
这完全对齐仓库既有纪律「诚实降级不等于失败」（`report_validator.py:742-750` 的注释）
与「缺数据不静默」（`professional.py:12-13`）。

### 6.3 顺带要修的错误提示（成本最低、体验收益最大）

`run_manager.py:759-767` 把 `outcome.errors` 一律归为 `result_schema_unsatisfied`，
前端据此显示「模型没能提交合规报告」。但本 bug 的错误来源是**装配期**，与模型无关。
建议在 `outcome.errors` 的文案里带上错误来源标记（或新增一个 `internal_assembly` 归因），
让「模型没交」与「我们拼坏了」在提示层就能区分——否则下一次同类故障，用户还是会去换模型。

### 6.4 验收判据（供实施节点直接使用）

1. `_strength_tone` 对 `strong/moderate/weak/anecdotal` 的返回值全部落在 `tone` 枚举内；
2. 构造 `grade=anecdotal` 的深度快照跑 `validate_doc`，`outcome.errors` 为空且
   `MetricsBlock` 拿到的 `tone == 'neg'`；
3. §2.1 的复现脚本第 ③ 行由 `逐字一致: True` 变为不报错；
4. 注入一个故意非法的 metric（如 `polarity='xxx'`）后，报告**不失败**，
   `status == 'degraded'` 且 `repairs` 里有对应留痕（守 C）；
5. 回归：`test_ask_schema.py` 的 `polarity` 三条守卫（AC-42 姊妹）仍绿，
   `schema_bytes()` 不因本次改动增长（未改 schema，应完全不变）。

### 6.5 给实施节点的一条硬提醒

**不要靠改 schema 来"兼容" `pos`/`neg`。** 把 `pos`/`neg` 加进 `polarity` 枚举会同时污染
`report_diff.py:56-60` 的 `tone_for(direction, polarity)` 语义表（`POLARITY_TONE` 只认
`bullish`/`bearish`/`neutral`），导致对比视图把 `pos` 当未知值一律判灰——用一个更大的
静默失效换掉一个响亮的报错。修生产者，不修契约。

---

## 7. 评审复验（证据链加固）

本节为评审节点的独立复验结果。**逐行回读源码 + 真实函数内实测**，不引用上文结论。

### 7.1 引文逐条核对：13 处全部命中，2 处需更正

| 引文 | 声明 | 实测 | 判定 |
| --- | --- | --- | --- |
| `professional.py:409-412` `_strength_polarity` | 返回 `pos/neutral/neg` | 与引文逐字相同 | ✅ |
| `professional.py:391-394` 写入点 | 第三位置参数塞 `polarity` | 相同 | ✅ |
| `professional.py:339` `_augment_strength` | 注入调用点 | 相同（在 :334 安装章节之后、:340 前插摘要之前） | ✅ |
| `professional.py:331` 前置闸门 | `snapshot["professional"]` 须为 dict | 相同 | ✅ |
| `professional.py:350-351` | 降级留痕在 `_augment_strength` 之后 | 相同 | ✅ |
| `common.py:180-184` `metric()` | 第三位置参数是 `polarity` | 相同 | ✅ |
| `stage.py:115` | `assemble_professional` 装配入口 | 相同 | ✅ |
| `report_validator.py:708` / `:724` | 先注入、后校验 | 相同，顺序如实 | ✅ |
| `report_validator.py:434-512` `_clamp_node` | 只收敛 maxLength/maxItems/maxProperties，无 enum 分支 | 相同（`:458`/`:467`/`:488` 三处上界，通篇无 `enum`） | ✅ |
| schema `tone` / `polarity` 枚举 | 两套词表并存 | 实测 `tone`=195-202 行、`polarity`=203-210 行，值域完全一致 | ✅ 行号微偏 |
| `schemas/report.py:54,58` | Pydantic 镜像同一割裂 | 逐字相同 | ✅ |
| `report_diff.py:56-60` `POLARITY_TONE` | 只认 bullish/bearish/neutral | 相同，`:60` 未知值一律回落 `neutral` | ✅ |
| `common.py:313-319` `polarity_for` | 正确守规矩 | 实测只返回 `bullish/bearish/neutral`，无 `pos/neg` | ✅ |

**更正 M-1**：见 §3.4 末的评审更正（`blocks/8` 是「末尾区段」而非「最后一个下标」，
因为 `:400-404` 会在其后追加缺口 callout）。
**更正 M-2**：schema 行号应为 `tone` 195-202 / `polarity` 203-210，原文「195-210」把两者
并称一段；结论不受影响。

### 7.2 关键补证：污染发生在**真实函数**内，而非手搓片段

原文 §2.1 的复现脚本是**自己拼一个 metric 块**再校验，严格说只证明了
「`pos/neg` 不在 `polarity` 枚举内」这一静态事实，**没有证明生产路径真的会产出它**。
评审补做：直接调用报告指控的 `_augment_strength`，仅 monkeypatch 分级为 `anecdotal`
（报告 §2.3 认定的触发条件），产出交给仓库自己的 schema：

```text
=== ① 真实函数 _augment_strength 返回值: True
=== 注入块数: 2 类型: ['metrics', 'callout']
=== metrics 块: {"type": "metrics", "items": [
      {"label": "结论可信度", "value": "样本不足", "polarity": "neg"},
      {"label": "可信度得分", "value": "2", "polarity": "neutral"}]}
=== items[0].polarity = 'neg'
=== items[0].tone     = None
=== ② schema 校验失败: 'neg' is not one of ['bullish', 'bearish', 'neutral', None]
=== ③ Pydantic 镜像失败: ValidationError
=== ④ 值放进 tone 后 schema 校验: 通过（B 的目标合法）
```

四点增量证据：

1. **`items[0].polarity == 'neg'` 由真实函数产出**——报告的主结论从「静态可推」升级为「实测成立」；
2. **`items[0].tone is None`**——同时实测确认了 §3.6 的「静默失效」：染色字段确实是空的；
3. **schema 与 Pydantic 两道闸门都拒绝**——不是单点校验的偶发，`:733-737` 的 Pydantic 第二遍也会拒；
4. **块数为 2 且第二块是 callout**——直接印证更正 M-1 的块序结论（metrics 非末块）。

> 仍需诚实标注：本次补证把 `grade_evidence_strength` 打了桩，因此**没有**覆盖
> `evidence_strength.py` 对真实 snapshot 的判定逻辑；「本次生产的 grade 确为 anecdotal」
> 依旧是由面板文本反推（同附录 B）。补证只消除「拼装器是否真会写出非法值」这一环的不确定性。

### 7.3 反例审计：三条可能推翻主根因的假设，全部被证否

评审刻意构造了三个能推翻「唯一元凶是 `_strength_polarity`」的替代解释：

| # | 反例假设 | 检验 | 结论 |
| --- | --- | --- | --- |
| R-a | 模型自己写了 `polarity:'neg'` | 模型块来自 LLM，而 `pos/neg` 词表在 `metric` 上无合法位置；且 `items/0` 的 label 恰为 `结论可信度`，与 `STRENGTH_TITLE` 常量（`:355`）同名，属于系统块 | **否**。且 §7.1 已证 CLI 校验在前（`:708` 注入晚于 CLI 接受），模型即便写了也会先被拒 |
| R-b | 另有生产者也在污染 | 全仓 `polarity` 字面量穷举：仅 `common.py:181`（构造器）、`report_diff.py:309/317`（读取/回写）、`professional.py:393`（本处）。其余 `metric(...)` 调用点全部经 `polarity_for` | **否**。`_strength_polarity` 是唯一非法源，报告 §3.7 的排查成立 |
| R-c | `salvage` / `normalize` 已经改过输入，污染其实来自那里 | `salvage_doc` 只处理模型原始产出（截断 JSON、多余键）；`normalize_doc` 在 `:697` 先跑、注入在 `:708` 后跑 | **否**。时序上装配期污染晚于两者 |

**结论：主根因在反例审计下站得住**，§3.1 的判定无需修改。

### 7.4 报告的**错误结论**：§3.6「polarity 零消费者」在对比视图上不成立

§3.6 的断言是「`polarity` 在指标渲染上没有任何消费者」，并据此把方案 A 判为
「静默失效」。**前半句成立，后半句的推论过强**：

- 指标卡染色确实只读 `tone`（`web/components` 全目录 grep `polarity` 仅命中
  `CompareView.tsx:30` 的一句**注释**），此点无误；
- 但 `polarity` 有**真实下游**：`report_diff.py:309` 读它、`:317` 回写，再经
  `POLARITY_TONE`（`:27`）决定对比视图颜色。所以 `polarity` 并非死字段。

这不改变「A 是假修复」的结论（A 之后该卡仍不染色是事实），但改变**风险描述**：
把 `pos/neg` 加进 `polarity` 枚举会污染对比视图的语义表——报告 §6.5 的硬提醒
因此**正确且必须保留**。评审在此仅为归因精度留痕。

### 7.5 方案审计：B 与 C 各自的边界漏洞

**B（改名 `_strength_tone` + 写进 `tone`）**
- 边界 1：`metric()` 目前**没有** `tone` 形参（实测 `common.py:180` 签名只有
  `label/value/polarity/refs`），B 需新增第 5 个形参。CLAUDE.md §二 限「形参不超过 5 个」，
  加完正好 5 个——**已到上限**，后续任何字段都得改聚合结构。这是 B 的隐形成本，报告未提。
- 边界 2：`strength_mod.grade_evidence_strength` 返回的 `grade` 若是未预期值，
  `.get(str(grade), "neutral")` 回退 `neutral`——**安全**，不会造非法值。此点 B 无风险。
- 边界 3：改名 `_strength_polarity → _strength_tone` 是否破坏调用点？实测全仓
  `api/tests` 无任何引用，仅 `professional.py:393` 一处调用。**改名安全**，报告判断正确。
- 边界 4：B 只修 `_augment_strength` 一处。若未来有人对自己写的指标传 `tone="pos"`，
  合法；传 `polarity="pos"`，仍然非法。**B 不提供任何防线**。

**C（装配后护栏：非法块丢弃 + repairs 留痕 + status=degraded）**
- 边界 5：报告把收口点定在 `report_validator.py:708` 之后。**但不完整**：`:720-721`
  的 `soft_checks.apply_to_doc` 会在 evidence stage **之后**继续往 `disclosure` 追加块，
  而 `:751-755` 的 `pro_rules.professional_problems` 也会追加/报错。若护栏只裹 `:708`，
  **这两处之后的注入仍然裸奔**。护栏必须包在 `:724` 校验之前、覆盖全部注入源。
- 边界 6：「丢弃该块 ⇒ 该章进 missing ⇒ status=degraded」这条链路，报告假设了
  `missing` 会驱动 `status`。实测 `test_thesis_criteria` 证明：**删掉 thesis 的块不会自动
  让该章进 missing**（`:341-349` 只在既无 `metrics` 又无 `execSummary` 时才记 missing），
  故「丢块 ⇒ degraded」**不会自动成立**，需要显式置降级标志。这是 C 的语义漏洞。
- 边界 7：C 若真的实现「非法即丢」，会**静默吃掉**拼装器的编程错误——本次 bug 能被发现，
  恰恰是因为它响亮地失败了。丢掉块后报告显示「结论可信度」缺失，运维未必察觉。
  报告主张「诚实降级」，但诚实的前提是 `repairs` 真被展示；需确认 `repairs` 的上行通路。

### 7.6 评审识别出的**报告完全未覆盖**的结构性结论

A/B/C 都在问「这个函数怎么改」。但两条词表之所以能相撞，是因为 **`metric` 这一个对象上
并存两个语义相同的字段**（`tone` = 涨跌观感，`polarity` = 多空方向），而**没有任何机制
强制二者一致**。只要它们还并存：

- 任何新增生产者都可能像 `_strength_polarity` 一样「按函数名的字面意思」选错字段；
- C 的护栏只能挡住**已发生的**非法值，挡不住「字段选对了但语义写错」（如把 `bearish`
  写进 `tone`——它同样非法，但若有人扩展枚举就合法了，语义照样错）；
- 前端必须同时理解两个字段，`MetricsBlock` 只认 `tone` 而对比视图只认 `polarity`，
  同一张卡在两处的颜色**可以不一致**，这是用户可见的语义裂缝。

因此评审推荐的不是在拼装器上继续打补丁，而是**消除双字段**（方案 E，见评审结论）。

---

## 附录 A · 关键证据索引

| 证据 | 位置 | 作用 |
| --- | --- | --- |
| 非法生产者 | `api/app/services/report_evidence/professional.py:409-412` | 返回 `pos`/`neg` |
| 写入字段 | `api/app/services/report_evidence/professional.py:391-394` | 塞进 `polarity` |
| 注入调用点 | `api/app/services/report_evidence/professional.py:339` | `_augment_strength` |
| 注入前置闸门 | `api/app/services/report_evidence/professional.py:331` | `snapshot["professional"]` |
| 装配入口 | `api/app/services/report_evidence/stage.py:115` | `assemble_professional` |
| 指标构造 | `api/app/services/report_evidence/common.py:180-184` | 第三位置参数是 `polarity` |
| 校验顺序 | `api/app/services/report_validator.py:707-727` | 先注入（:708）后校验（:724） |
| clamp 无 enum | `api/app/services/report_validator.py:434-512` | 只收敛长度/条数 |
| 失败归因 | `api/app/services/run_manager.py:759-767` | 一律记 `result_schema_unsatisfied` |
| schema 枚举 | `api/app/agent/schemas/report_doc.schema.json:195-210` | `tone` vs `polarity` 割裂 |
| Pydantic 镜像 | `api/app/schemas/report.py:54,58` | 同一割裂 |
| 前端消费者 | `web/components/report/blocks/MetricsBlock.tsx:111` | 只读 `tone` |
| 分级规则 | `api/app/services/report_evidence/evidence_strength.py:69-74` | `anecdotal` 的判定 |
| 复现脚本 | `.run/repro_polarity_enum.py` | 逐字复现 |

## 附录 B · 诚实标注（未验证部分）

- 本节点**未连生产环境**、未读生产 `api/workspace/runs/<id>/aragon.ndjson`。因此「本次
  run 的注入块具体落在哪一位置」是由错误消息 + 面板日志 + 代码顺序推定，而非直接回读现场。
  `blocks/8` 的绝对下标已在 §3.4 说明其不确定性来源。
- 「本次 run 的 grade 确为 `anecdotal`」同样是由面板自述「财务最新期全空 / 估值 null(proxy)」
  按 `evidence_strength.py:69-74` 的规则推导，未读取该次 snapshot。
- §4 中「E-60 记录的 2 次 `result_schema_unsatisfied` 很可能同类」为**推测**，需按 §2.3
  条件回查历史 NDJSON 才能定案。
- 本节点按任务约束**未编写任何修复代码**、未 `git commit`。
- 复现脚本置于 `.run/`（`.gitignore` 已忽略，属本地运行状态目录），未污染仓库跟踪面。

## 附录 C · 评审节点新增的诚实标注

- 评审**未连生产环境**，未读本次 run 的 `aragon.ndjson`，未复跑生产请求。所有结论基于
  仓库源码逐行回读 + 本地真实函数实测。
- §7.2 的补证对 `grade_evidence_strength` 打了桩，只验证「拼装器写出非法值」这一环，
  **不构成**「本次生产 grade 就是 anecdotal」的证明（该环仍是面板文本反推）。
- §7.5 边界 6 的依据来自 `test_thesis_criteria` 的**阅读**，评审未独立跑该用例；
  若实施节点依赖此结论，应先跑 `node scripts/pytest.mjs -k thesis_criteria` 复核。
- 评审**未编写任何修复代码**、未 `git commit`，仅修改本文件。
- 评审使用的探针脚本 `.run/review_probe_polarity.py` 与 `.run/review_probe2.py` 属本地
  运行状态目录（gitignored），事后保留以便实施节点复跑取证。

---

## 评审结论

### 一、根因判定：**成立**，且证据链经加固后达到可实施标准

报告的核心结论——「服务端自注入块把 `tone` 词表写进 `polarity` 字段，导致自家校验器
判死整份报告，模型零责任」——在评审的逐行核对与真实函数实测下**完全成立**：

1. **引文真实**：13 处代码引用逐条回读，行号与内容全部命中，无需更正的实质性错误（§7.1）；
2. **污染真实**：评审没有沿用原报告的「手搓片段」复现，而是直接调用 `_augment_strength`，
   在真实函数内拿到 `items[0].polarity == 'neg'`、`items[0].tone is None`，
   并被 schema 与 Pydantic 双闸门拒绝（§7.2）；
3. **归因真实**：CLI 校验在注入之前、clamp 无 enum 分支、salvage 只处理模型原始产出
   三条时序证据成立，「模型没交合规报告」的提示确属误归因（§3.3、§7.1）；
4. **反例全否**：模型自写、另有生产者、salvage/normalize 三条替代解释逐一被证否（§7.3）。

**评审对报告的两处事实更正**（不影响主结论）：
`blocks/8` 是「末尾区段」而非「最后一个下标」（因 `:400-404` 会再追加缺口 callout）；
schema 枚举行号为 `tone` 195-202 / `polarity` 203-210。

### 二、最终推荐修复：**方案 E —— 合并极性字段，让 `polarity` 成为唯一真源**

评审**不采纳**原报告推荐的 B+C 组合，理由如下。

原报告在 A/B/C/D 之间做选择，但评审在审计中发现 B 与 C 都存在原报告未识别的边界漏洞：

- **B 的隐形成本**：`metric()` 现签名已有 4 个形参（`common.py:180`），新增 `tone` 正好
  顶到 CLAUDE.md §二 的「形参不超过 5 个」上限，后续任何字段都要改聚合结构；且 B 只修
  一处生产者，对「下一个人再选错字段」**零防线**（§7.5 边界 1、4）。
- **C 的收口点不完整**：报告把护栏定在 `report_validator.py:708` 之后，但 `:720-721`
  的 `soft_checks.apply_to_doc` 与 `:751-755` 的 `pro_rules` 都会在 evidence stage **之后**
  继续注入块。护栏裹在 `:708` 只挡住了本次这一处，**后两处依然裸奔**（§7.5 边界 5）。
- **C 的降级语义不成立**：报告假设「丢块 ⇒ 该章进 missing ⇒ status=degraded」，但
  `:341-349` 只在既无 `metrics` 又无 `execSummary` 时才记 missing，删掉一块**不会**自动
  降级，需显式置标志（§7.5 边界 6）。
- **C 会掩盖同类缺陷**：本次 bug 的价值恰恰在于它响亮地失败；改成立即丢块，等于把
  拼装器的编程错误变成一张「这张卡不见了」的静默缺口（§7.5 边界 7）。

更根本的是 §7.6 指出的结构性事实：**只要 `tone` 与 `polarity` 两个语义相同的字段并存于
`metric` 上，且没有机制强制一致，同类 bug 就会被反复生产出来**。A/B/C 全都在「事后处理」，
没有消除土壤。

**方案 E 的具体内容**（最小改动、单一真源、与仓库既有架构不变量一致）：

1. **契约层**：`metric` 只保留 `polarity`（`bullish/bearish/neutral`）作为唯一极性真源，
   从 `report_doc.schema.json` 的 `$defs.metric` 与 `api/app/schemas/report.py::Metric`
   中移除 `tone`。这一步**必须后端的 schema 真源先改**（CLAUDE.md 架构不变量 3：
   依赖方向单一，后端 → 前端），再同步 `web/lib/types.ts`。
2. **生产者层**：删除 `_strength_polarity`，改为调用既有的 `common.py:313-319` `polarity_for`
   ——该函数已被 `technical_blocks`、`macro_blocks`、`flows_blocks`、`news_blocks`、
   `outlook_blocks` 五处共用且值域正确，**复用它而不是新写映射**，符合「不制造新孤岛」。
   注意语义：可信度不是涨跌，`grade` 不该映射成 `bullish/bearish`；正确做法是
   **不传 polarity**（留 `neutral`），把「样本不足」的语义交给已经存在的
   `callout("info", ...)`（`professional.py:401-404` 本来就在做这件事）。
3. **展示层**：`MetricsBlock.tsx:111` 改为读 `polarity`，并复用 `report_diff.py:27`
   `POLARITY_TONE` 的**同一套**映射（前端镜像后端真源），使指标卡与对比视图对同一份
   文档给出**一致**颜色，消除 §7.6 的语义裂缝。
4. **护栏层（保留 C 的意图，但收口到正确位置）**：在 `:723` `jsonschema.validate` 之前
   设一次统一的「注入后整体 schema 自检」，覆盖 `:708` / `:721` / `:751` **全部**注入源；
   失败时按「诚实降级」处理——显式置 `status="degraded"` 并写 `repairs`，**不静默丢块**。
5. **归因层（必须做，成本最低）**：`run_manager.py:759-767` 不再把所有 `outcome.errors`
   一律归为 `result_schema_unsatisfied`。装配期错误应带独立来源标记，使前端提示能区分
   「模型没交」与「我们拼坏了」——否则下次同类故障，用户仍会去换模型、白付一次成本。

### 三、为什么不选 A / D（与原报告一致，评审确认）

- **不选 A**：只改词表能消掉报错，但 `MetricsBlock` 读的字段仍是空，卡片永不染色，
  属于「修好异常、留下静默失效」。报告的判断正确，评审确认。
- **不选 D**：给 `_clamp_node` 加 `enum` 分支等于让机器替内容做语义判断，违反仓库
  `report_validator.py:443` 明写的纪律「只处理 schema 明说的上界（S-4：格式问题 clamp，
  事实问题不动）」。报告判断正确。
- **报告 §6.5 的硬提醒必须保留并强化**：绝不能把 `pos`/`neg` 加进 `polarity` 枚举。
  `report_diff.py:27` 的 `POLARITY_TONE` 与 `:60` 的未知值回落逻辑会让对比视图集体判灰。
  这是从「响亮的失败」换成「更大范围的静默失效」。采用 E 之后这条风险自然消失，
  因为 `tone` 已不存在。

### 四、实施顺序与验收判据（交下一节点直接用）

**顺序必须如此，否则会产生中间态不一致**：
先 ② 生产者（删 `_strength_polarity`、去掉对 `polarity` 的语义化传值、保留 `callout` 留痕）
→ 再 ① 契约（schema + Pydantic 去 `tone`）→ 再 ③ 展示（`MetricsBlock` 读 `polarity`）
→ 再 ④ 护栏 → ⑤ 归因。
② 先行可保证在契约收窄的瞬间，全仓已无生产者依赖 `tone`。

**验收判据**（每条都要能真失败）：

1. `grade=anecdotal` 的深度快照跑 `validate_doc`：`outcome.errors == []`，
   `status != "failed"`，且 `thesis` 章仍含「结论可信度」指标卡（`polarity == "neutral"`）
   与「样本缺口」callout；
2. 回归本次 bug：全仓 `grep -rn "pos\|neg" api/app/services/report_evidence/` 在 `metric`
   相关调用点上零命中；
3. `jsonschema.validate` 对 `metric` 不再存在 `tone` 属性——`$defs.metric.properties`
   的键集合应恰好为 `{label, value, deltaPct, polarity, sourceRefs}`；
4. 护栏反证：注入一个故意的非法 metric（如 `polarity="xxx"`）后，报告**不 failed**，
   `status == "degraded"` 且 `repairs` 有对应留痕；
5. 前端一致性：同一份含 `polarity="bearish"` 的文档，`MetricsBlock` 与 `CompareView`
   给出**同色**（当前二者可以不一致，此为 §7.6 的裂缝）；
6. 门禁：`python -c` 的 `pytest --collect-only` 数量不低于改动前（CLAUDE.md 判据），
   `ruff`、`tsc --noEmit`、`eslint` 全绿；
7. `schema_bytes()` 会因删 `tone` 而**变小**——这是预期变更，需在提交说明中显式标注
   为契约收窄（breaking for stored docs），并确认历史 `ReportDoc` 反序列化时对多余
   `tone` 字段的策略（`StrictModel` 若 `extra="forbid"`，**旧文档会炸**，必须先确认
   `Metric` 的 `model_config`，必要时给 `tone` 保留一个「只读、忽略」的过渡期）。

> 最后一条是评审发现的**最大实施风险**，也是原报告与 B+C 方案都没看到的：E 收窄契约后，
> 任何存量的、带 `tone` 字段的历史报告在反序列化时可能直接失败。
>
> **评审已实测确认这一风险为真**：`api/app/schemas/report.py:29-32` 的
> `StrictModel.model_config = ConfigDict(extra="forbid", populate_by_name=True)`
> ——`extra="forbid"` 意味着**从 schema / Pydantic 中直接删掉 `tone` 会让所有含 `tone`
> 的历史文档在 `ReportDoc.model_validate` 当场抛 ValidationError**，而
> `report_validator.py:733-737` 会把它记成 `errors`，直接推成整份失败。
> 也就是说：**天真地实施 E，会把一个「新报告生成失败」的 bug 换成一个「历史报告全部读不出」
> 的更大 bug。**
>
> 因此 E 的契约收窄**必须走两阶段**，不可一步删：
> 1. **本阶段**：`tone` 保留在 Pydantic 里但标为**仅兼容读取**（加注释说明「只为存量文档
>    反序列化，新文档禁止写入」），并从 `report_doc.schema.json` 的 `$defs.metric` 中移除
>    ——schema 管**生成**（模型不能再输出 `tone`），Pydantic 管**读取**（旧文档仍可解析）。
>    这两个模型的职责本来就不同，原报告把二者当成「同一割裂」一并处理，这是它漏掉的关键区别。
> 2. **后续阶段**：确认存量文档已按新格式重写或过期后，再删 Pydantic 的 `tone`。
>
> 实施节点**必须先确认这一步的过渡策略**再动代码，不要先删再说。

---

## 实施过程发现的方案缺陷

> 本节由实施节点追加。方案 **E** 已按评审结论落地（生产者 → 契约 → 展示 → 护栏 → 归因），
> 但落地过程中发现评审与原文都**遗漏**了四处关键事实。它们不影响 E 的终态正确性，
> 但每一处都会让「照文档字面实施」的人踩坑，故逐条留档。

### I-1（最重要）`metric.tone` 的删除不是一处改动，而是四处生产者

评审把契约收窄描述为「schema 与 Pydantic 各删一行」。实测：`tone` 在**生成侧**有
**四处**真实生产者，只删 schema 会让它们在同一时刻全部变成非法文档：

| 位置 | 条数 | 形态 |
| --- | --- | --- |
| `api/app/agent/mock_runner.py:406-433` `key_metrics` | 9 | `"tone": "pos" if pe_pct < 50 else "neg"` 这类条件表达式 |
| `api/app/agent/mock_runner.py:485-511` `fundamentals` 指标块 | 4 | 同上 |
| `api/app/services/report_validator.py:336-342` `fill_metrics_from_snapshot` | 2 | 保底指标 |
| `api/tests/fixtures/sample_report.json`（`Test` 夹具，被多条 schema 用例引用） | 8 | 字面量 |

**这不是「顺手清理」，而是 E 的必要组成**：漏掉任何一处，mock 路径与
`test_sample_report_validates` 会立刻红。原文与评审都只点名了 `professional.py`。

> 迁移原则：`tone` → `polarity` **不能机械替换**。`tone` 说的是「这个值当前是好是坏」，
> `polarity` 说的是「这个指标往哪个方向走才是好」。两者对 PE、最大回撤这类**反向指标**
> 恰好相反——`tone: "neg"`（值不好）对应 `polarity: "bearish"`（越低越好）。
> 机械把 `pos` 换成 `bullish` 会把估值与回撤的语义彻底写反，且**不会有任何测试报错**。

### I-2 契约收窄会连带打穿 schema 预算断言的硬编码

删掉 `tone` 后 `test_schema_budget.py::test_current_schema_budget` 立刻红：
`bytes 18162 → 18057`、`nodes 789 → 783`。这是**预期变更**（schema 变小，预算更宽松），
但该用例断言的是**等号**，必须同步。原文与评审都没有提到这条连带面——
「删一个字段」在契约层是收窄，在预算测试层却是一次必须跟进的数字变更。

### I-3 护栏必须能在**畸形结构**上不崩溃（评审未测）

评审 §7.5 讨论护栏的语义（丢块 vs 改值），但没有测「护栏自己会不会炸」。
实测 `test_report_market_signals.py::test_malformed_model_content_reaches_quality_pipeline[bad_blocks]`
传入的文档里 `section["blocks"]` 是 **int**，第一版护栏直接
`TypeError: 'int' object is not iterable`（`report_validator.py:594`）。

护栏跑在**硬校验之前**，此刻文档可能还是模型交来的任意畸形结构。它一旦抛异常，
「本该降级」就变成「整份崩溃」——与护栏存在的目的正好相反。
**结论：护栏的每一层遍历都必须先判 `isinstance(..., list)`。** 这一点应写进
「诚实降级」的实现纪律，而不只是本 bug 的细节。

### I-4 `Metric.tone` 在 Pydantic 里必须保留，已实测确认

评审的判断正确且已实测：`StrictModel` 是 `extra="forbid"`，删掉 Pydantic 的 `tone`
会让带 `tone` 的存量文档在 `ReportDoc.model_validate` 当场抛错。
本轮已按两阶段处理：**schema 删（管生成）、Pydantic 留（管读取）**，
并新增用例 `test_stored_documents_with_tone_still_deserialize` 钉住这条过渡。

> 过渡期的收尾条件（尚未满足，留给后续）：确认存量 `reports.doc_json` 已按新格式
> 重写或过期后，才能删 Pydantic 的 `tone`。

### I-5 归因层：复用 `internal` 而不新增 run 码

评审建议「带独立来源标记」。实施时选了**不加新码**：`RUN_ERROR_CODES` 的
`internal` 其 hint 逐字写的就是「我们自己的代码生成过程中出了问题（不是模型的问题）」，
语义完全吻合。新增 run 码要同时改 `contracts/run_error_codes.json`、
`failure.RUN_ERROR_CODES`、`web/lib/runErrors.ts` 三处契约（`test_contract_codes`
有集合相等断言），收益只是换个词——属于制造新孤岛。
实施改为在 `report_validator` 内新增 `attribute_errors()` 纯函数，由
`run_manager.py:759` 调用，**归因逻辑只有一处**。

### I-6 诚实标注

- 未连生产、未部署。生产 `aragontrading.online` **仍是旧版**，本次修复需下次部署才生效；
  因此「用户在 `US:NVDA` 上重跑不再报错」这一条**未在生产验证**，只在本地用真实函数复现路径验证。
- 复现验证用的是「桩掉 `grade_evidence_strength` + 真实 `validate_doc`」，
  与评审 §7.2 同法，同样**不构成**「本次生产 grade 就是 anecdotal」的证明。
- `blocks/8/items/0` 的绝对下标仍未回读生产 NDJSON 核对（附录 B 的标注继续有效）。
- 全量 `pytest` 未一次性跑完（约 14 分钟且 stdout 被缓冲），改为**分批跑**
  12 个与本次改动相关的测试文件，共约 300 条用例，全绿。
- 未 `git commit`（按任务约束，由下游节点负责）。
- 反证已做：把 `_augment_strength` 回退成写 `polarity='neg'` 后，
  `test_polarity_single_source.py` 立刻变红（`exit=1`，断言点正是 `polarity` 取到 `'pos'`），
  还原后转绿。护栏用例（非法 `polarity` → `neutral` + `degraded` + 留痕）同样做了正反两跑。
