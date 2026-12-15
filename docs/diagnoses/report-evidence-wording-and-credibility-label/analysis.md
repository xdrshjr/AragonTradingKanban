# 报告软校验 / 结论可信度文案：标点折叠与「样本不足 + 得分 1」矛盾

> 诊断节点产物 · 只读分析，不含修复代码
> 对应用户报告的问题：Bug A（软校验文案半角标点与黏连）、Bug B（结论可信度标签与得分/门槛矛盾）
> 复现脚本（gitignored，只读，不写库、不发网络请求）：
> - `.run/repro_evidence_copy.py`
> - `.run/repro_strength_block.py`

---

## 1. 问题描述

用户在 **NVDA / SONY 生产报告页**看到两类文案缺陷（页面 `body.innerText` 实测）：

**Bug A — 报告文末软校验 callout 混用半角标点 / 缺少分隔**

| 现场文案 | 问题 |
| --- | --- |
| `复现清单缺少 version, paths,本期无法完整复算量化产物` | 英文逗号 + 逗号后无空格，`paths,` 与「本期」直接黏在一起 |
| `无已到期的复盘记录,暂不给出校准结论（距门槛还差 8 个样本）` | 前半句是半角逗号，后半句括号却是全角 |
| `置信度未与校准对照(校准数据不可得)` | 全角括号被折成半角括号 |

报告其余部分（正文、章节、表格）都是中文全角标点，读者一眼能看出这三条「系统说明」像是临时工拼进去的。

**Bug B — 结论可信度块的标签、得分、门槛互相打架**

报告「核心论点」章末尾的结论可信度块（`MetricsBlock` + `CalloutBlock`）：

```text
指标卡：结论可信度 = 样本不足    可信度得分 = 1
提示：  样本缺口:事件样本 n=0 < 0;复盘样本 n=0 < 8,相关结论仅供参考
```

三处矛盾：

1. **门槛是 0，却仍判「0 < 0 不达标」**：`事件样本 n=0 < 0` 对一个读者来说毫无意义——要么门槛填 0 就不该判不达标，要么这里显示的就是真实门槛（5）；
2. **得分 1 却标「样本不足」**：`evidence_strength.py` 模块文档给出的映射是「`score >= 2 → strong`；`1 → moderate`；`0 → weak`」，但实际因 `sample_ok=False` 一票否决成 `anecdotal`（「样本不足」）；
3. **文案使用半角冒号、分号、逗号**：`样本缺口:` / `;` / `,`。

证据（生产快照，本机只读文件）：

- `api/workspace/runs/f6a5051a082a4bc2bf63ef9ac0c65ed7/quant.json`：
  - `facts.eventStudy == null`
  - `facts.calibrationDepth = {"available": false, "reason": "无已到期的复盘记录，暂不给出校准结论", "samples": 0, "minSamples": 8}`
  - `inputs = {"symbol": "600519.SH", "name": "贵州茅台", "bars": 719, "lastBar": "2026-11-20", "adjust": "qfq", "source": "akshare"}`（**没有 `version`，也没有 `paths`**）

---

## 2. 复现步骤

### 2.1 一键复现（已实测，逐字命中生产文案）

```text
cd M:/takoAI/AragonTradingKanban
python .run/repro_evidence_copy.py
```

实测输出（原样摘录，UTF-8）：

```text
========================================================================
Bug A-1: 复现清单 callout 的标点（soft_checks._repro_blocks）
========================================================================
  原文: 复现清单缺少 version, paths,本期无法完整复算量化产物
  NFKC: 复现清单缺少 version, paths,本期无法完整复算量化产物
========================================================================
Bug A-2: 校准 callout（soft_checks._calibration_blocks）
========================================================================
  原文: 无已到期的复盘记录,暂不给出校准结论（距门槛还差 8 个样本）
  NFKC: 无已到期的复盘记录,暂不给出校准结论(距门槛还差 8 个样本)
========================================================================
Bug A-3: 置信度未与校准对照（consistency._check_confidence）
========================================================================
  原文: 置信度未与校准对照(校准数据不可得)
  NFKC: 置信度未与校准对照(校准数据不可得)
========================================================================
Bug B: 结论可信度分级（evidence_strength.grade_evidence_strength）
========================================================================
  score      : 1
  grade      : anecdotal
  gradeText  : 样本不足
  gaps       : ['事件样本 n=0 < 0', '复盘样本 n=0 < 8']
  parts      : {'samples': 0, 'alignment': 1, 'calibration': 0}
========================================================================
Bug B-1: eventStudy 的 minN 来自哪里？
========================================================================
  _PRO_KEYS_EMPTY['eventStudy'] = None
  event_study.DEFAULT_MIN_N    = 5
  settings.report_pro_event_study_min_n = 5
========================================================================
Bug B-2: 旧 calibration 形状（无常量 samples/minSamples）时同病
========================================================================
  {'available': True, 'grade': 'anecdotal', 'score': 1, 'gaps': ['事件样本 n=0 < 0', '复盘样本 n=0 < 0'], ... 'gradeText': '样本不足', 'reason': None}
========================================================================
Bug B-3: 当 eventStudy 带 minN 时，门槛才非 0
========================================================================
  {'available': True, 'grade': 'anecdotal', 'score': 1, 'gaps': ['事件样本 n=2 < 5', '复盘样本 n=0 < 8'], ...}
```

> 三个 Bug A 片段与生产页面逐字一致；Bug B 的 `score=1 / grade=anecdotal / 事件样本 n=0 < 0` 也逐字一致。
> B-2 还额外暴露一个同源隐患：当 `calibrationDepth` 缺位、回退到旧 `calibration`（滚动自检）形状时，
> **复盘样本也会变成 `n=0 < 0`**（原因见 §3.1）。

### 2.2 复现「指标卡 + callout」完整注入路径

```text
cd M:/takoAI/AragonTradingKanban
python .run/repro_strength_block.py
```

实测输出（`professional._augment_strength` 真实注入路径）：

```json
{
  "type": "metrics",
  "items": [
    {"label": "结论可信度", "value": "样本不足", "polarity": "neutral"},
    {"label": "可信度得分", "value": "1", "polarity": "neutral"}
  ]
}
{
  "type": "callout",
  "tone": "info",
  "title": "结论可信度",
  "text": "样本缺口:事件样本 n=0 < 0;复盘样本 n=0 < 8,相关结论仅供参考"
}
```

### 2.3 对照：现有测试基线（均绿，未覆盖本缺陷）

```text
cd M:/takoAI/AragonTradingKanban/api
python -m pytest tests/test_soft_checks.py tests/test_polarity_single_source.py tests/test_quant_event_study.py -q
# 42 passed
```

现有断言只查子串（`test_soft_checks.py:49` 查「还差 5 个样本」、`:56` 查 `lastBar`），**没有任何**
对全角标点、门槛数值、标签与得分一致性的断言；`grade_evidence_strength` 在 `api/tests` 里
除 `test_polarity_single_source.py:139-150` 的打桩替换外**没有任何直接测试**。

---

## 3. 根因分析

### 3.1 Bug A 根因：`sanitize_reason` 把自有中文文案送进了「为第三方新闻设计的 NFKC 清洗」

调用链：

```text
soft_checks._repro_blocks / _calibration_blocks
consistency._findings
professional._augment_strength
        │
        ▼
common.sanitize_reason(value, limit=120)            api/app/services/report_evidence/common.py:325-335
        │  只走 news/sanitize.clean_text
        ▼
news.sanitize.clean_text → normalize_text          api/app/services/news/sanitize.py:68-69, 40-46
        │  unicodedata.normalize("NFKC", ...)       api/app/services/news/sanitize.py:42
        ▼
NFKC 全角折叠： ，→,   ；→;   ：→:   （→(   ）→)
```

`normalize_text` 是资讯清洗模块，NFKC 对第三方文本的**去重 / 检索**是必要的（`news/dedupe.py:19`、
`search_index.py:86` 也走 NFKC）。但 `sanitize_reason` 被用来包装**我们自己写的中文固定文案**
（`soft_checks`、`consistency`、`professional`、`technical_blocks`），NFKC 顺手把全角标点
全部折成 ASCII：

| 源头（全角） | 经过 `sanitize_reason` 后（半角） |
| --- | --- |
| `calibration.py:201` `无已到期的复盘记录，暂不给出校准结论` | `无已到期的复盘记录,暂不给出校准结论` |
| `consistency.py:174` `置信度未与校准对照（校准数据不可得）` | `置信度未与校准对照(校准数据不可得)` |
| `professional.py:406` `样本缺口：{'；'.join(gaps)}，相关结论仅供参考` | `样本缺口:事件样本 n=0 < 0;复盘样本 n=0 < 8,相关结论仅供参考` |

**对原始 Bug 报告的一处归因修正**：报告称「`consistency.py:174` 写死半角括号」——**源码里并不是半角**。
实测该行字符码位为 `0xFF08 / 0xFF09`（全角括号）：

```text
$ python -c "from pathlib import Path; s=Path('api/app/services/report_evidence/consistency.py').read_text(encoding='utf-8').splitlines()[173]; print([(c,hex(ord(c))) for c in s if ord(c)>127 or c in '(),;:'])"
# 输出含 ('（', '0xff08'), ('）', '0xff09')
```

因此真正让半角落入页面的不是 `consistency.py` 的源文案，而是 **`common.sanitize_reason` 里的 NFKC**。
只改 `consistency.py` 的文案没有意义（它本来就是全角），必须从清洗层修。

**再叠加 `soft_checks.py:108` 的拼接问题**：

```python
# api/app/services/report_evidence/soft_checks.py:108
sanitize_reason(f"复现清单缺少 {', '.join(missing)}，本期无法完整复算量化产物"),
```

- 用英文 `", "` 连接中文句子里的缺失项（`version` / `paths`）；
- 原本紧跟其后的全角 `，` 又被 NFKC 折成 `,` → `paths,本期` 直接黏连。
- 另外 `soft_checks.py:83-88` 不是整句进 `sanitize_reason`：先 `sanitize_reason(reason)`（折成半角）再在
  `:87` 追加未清洗的全角 `（距门槛还差 {need - samples} 个样本）` → **同一句里半角逗号 + 全角括号**，
  正是现场 `无已到期的复盘记录,暂不给出校准结论（距门槛还差 8 个样本）`。

**附带发现（为什么这条复现清单 callout 在每份报告里都出现）**：

`soft_checks.REQUIRED_REPRO_KEYS = ("symbol", "lastBar", "version", "paths")`（`soft_checks.py:39`），
但 `quant/runtime.py:79-90` 的 `_inputs()` 返回的字典只有
`symbol / name / bars / lastBar / adjust / source`——**从不写 `version` 和 `paths`**。
所以 `_missing_repro`（`soft_checks.py:91-95`）在任何真实运行里都会返回 `["version", "paths"]`，
这条 callout 每份报告必然出现；`manifest.py:22` 的 `SEED_INPUTS` 同样拿不到 `version/paths`，清单表里对应两行显示 `—`。
这是本条文案缺陷的「触发入口」，本节点只记录根因，不在此处改数据形状（属另外的修复面）。

### 3.2 Bug B 根因 ①：事件门槛与样本量读的是一个「生产永远是 null」的字段

`evidence_strength.grade_evidence_strength` 的取值：

```python
# api/app/services/report_evidence/evidence_strength.py:103-110
event_study = facts.get("eventStudy") if isinstance(facts.get("eventStudy"), Mapping) else {}

event_samples = _finite(event_study.get("events"))
event_need = _finite(event_study.get("minN"))
review_samples = _finite(calibration.get("samples"))
review_need = _finite(calibration.get("minSamples"))
event_ok = _sample_score(event_samples, event_need) == 1
review_ok = _sample_score(review_samples, review_need) == 1
```

而生产路径里 **`facts["eventStudy"]` 恒为 `None`**：

1. `quant/runtime.py:252-269` 的 `_pro_facts_for` 调用 `build_pro_facts(bars=..., snapshot=..., forecast=..., equity=..., max_sensitivity_runs=..., budget_sec=...)`
   ——**没有传 `events`**（`build_pro_facts` 的形参 `events` 默认 `None`，`pro_facts.py:250-258`）；
2. `pro_facts.py:306` 是 `"eventStudy": _event_study(bar_list, events or [])`；
3. `pro_facts.py:215-217`：`def _event_study(...): if not events: return None`；
4. `quant/runtime.py:49` 的 `_PRO_KEYS_EMPTY["eventStudy"] = None`（短历史 / 异常兜底也是 `None`）；
5. 全仓 `grep build_pro_facts` 只有 `runtime.py:260` 这一个调用点（其余在测试里）。

实证：生产快照 `api/workspace/runs/f6a5051a082a4bc2bf63ef9ac0c65ed7/quant.json` 的
`facts.eventStudy` 就是 `null`。于是 `event_study == {}` ⇒ `event_samples = None`、
`event_need = None`，`_sample_score`（`evidence_strength.py:35-39`）对 `None` 返回 `0`，
`event_ok = False`，最终在 `:120` 拼出：

```python
gaps.append(f"事件样本 n={int(event_samples or 0)} < {int(event_need or 0)}")
#                                  0                0        → "事件样本 n=0 < 0"
```

真正的配置门槛 `report_pro_event_study_min_n` 在 `api/app/config.py:198`（默认 `5`，范围 2–30），
模块默认 `event_study.DEFAULT_MIN_N = 5`（`event_study.py:27`），**但 `evidence_strength` 从不读配置也不读模块默认**；
它只读 `eventStudy.minN`，而该字段只有在 `run_event_study` 真跑过时才存在
（`event_study.py:188-193` 的 `base = {..., "minN": min_n, "events": len(events), ...}`）。
同理 `depth_runtime.py:305-326` 已经算了真实的 `facts["impactHistory"]`（`minSamples` 来自同一个配置），
但 `evidence_strength` 也没读它。

**同一个坑的第二个分支（旧快照，见复现 B-2）**：`review_need` 读 `calibration.get("minSamples")`。
`calibrationDepth` 形状有 `minSamples`（`calibration.py:165-171` 的 `_unavailable` 必带）；
但 `evidence_strength.py:100-102` 在 `calibrationDepth` 缺位时会回退到滚动自检的 `facts["calibration"]`，
而 `forecast.calibrate` 的返回形状只有 `{status, h, origins, levels, cover95, ...}`（`forecast.py:302-311`），
**没有 `samples` 也没有 `minSamples`** ⇒ `review_need = None` ⇒ 也会拼出 `复盘样本 n=0 < 0`。
配置真源 `report_min_reviews = 8`（`config.py:213`）同样没被读取。

### 3.3 Bug B 根因 ②：得分与标签来自两套互不相同的判定规则

```python
# api/app/services/report_evidence/evidence_strength.py:112-123
parts = {
    "samples": int(event_ok) + int(review_ok),
    "alignment": _alignment_score(tech, fusion),
    "calibration": _calibration_score(calibration),
}
score = sum(parts.values())
...
grade = _grade(score, event_ok and review_ok)
```

```python
# api/app/services/report_evidence/evidence_strength.py:69-74
def _grade(score: int, sample_ok: bool) -> str:
    if not sample_ok or score <= -1:
        return "anecdotal"
    if score >= 2:
        return "strong"
    return "moderate" if score == 1 else "weak"
```

现场 `parts = {'samples': 0, 'alignment': 1, 'calibration': 0}` ⇒ `score = 1`。
**如果只看分数，`1 → moderate`（模块文档 `evidence_strength.py:11` 的映射也是这么写的）；**
但 `_grade` 的第二个参数 `sample_ok = event_ok and review_ok = False` 一票否决，直接返回 `anecdotal`。
而 `professional._augment_strength`（`professional.py:395-398`）把两个字段并排展示：

- `结论可信度` ← `gradeText` = `GRADE_TEXT["anecdotal"]` = `样本不足`（`evidence_strength.py:26`）
- `可信度得分` ← `score` = `1`

页面没有解释「得分 1 被样本门槛一票否决」，读者只能看到「样本不足 + 得分 1」的自相矛盾。
（模块 docstring `:11` 与 spec `docs/plans/report-analytical-depth/spec.md:443` 同时写了
「`1 → moderate`」和「`<= -1` 或任一样本量未达标 → `anecdotal`」两条规则——这是**规则本身的二义性**，
代码按后半句执行，文案表按前半句可读，两者没有共同真源。）

### 3.4 Bug B 根因 ③：文案的半角冒号/分号/逗号来自同一处 NFKC

`professional.py:406` 源文案是：

```python
sanitize_reason(f"样本缺口：{'；'.join(gaps)}，相关结论仅供参考")
#                    ↑ 全角冒号     ↑ 全角分号          ↑ 全角逗号
```

经过 `sanitize_reason` → NFKC 后变成现场看到的
`样本缺口:事件样本 n=0 < 0;复盘样本 n=0 < 8,相关结论仅供参考`。
即 Bug B 的第 3 点与 Bug A 是**同一个根因**（`common.py:325-335` 的 NFKC 折叠），不是各自写错标点。

---

## 4. 影响面

| 缺陷 | 触发条件 | 波及范围 |
| --- | --- | --- |
| Bug A（半角标点 / 黏连） | 任何带 `quant` 快照的报告都会走 `soft_checks.apply_to_doc`（`report_validator.py:994`） | **所有成功生成的深度报告**（中文正文全角标点，但文末三条软校验 callout 是半角） |
| Bug A-复现清单 callout 每期必出 | `_inputs()` 从不输出 `version`/`paths`（`runtime.py:79-90`） | **每一份量化报告**（NVDA、SONY 等线上样本全部命中）；复现清单表 `version/paths` 行永远 `—` |
| Bug A-置信度未与校准对照 | 结论置信度 ≥ `HIGH_CONFIDENCE` 且校准不可得时（`consistency.py:169-175`） | 深度报告一致性审计 callout |
| Bug B 事件样本 `n=0 < 0` | `facts.eventStudy` 为 `None`（当前生产唯一形态，见 §3.2） | **所有深度报告**的「结论可信度」块 |
| Bug B 复盘样本 `n=0 < 0` | `calibrationDepth` 缺位而回退到旧 `calibration` 形状（旧快照 / 校准开关关闭 / 短历史） | 旧快照兼容路径 / 短历史标的 |
| Bug B 得分 1 与「样本不足」并排 | `parts` 合计为 1 且任一样本未达标（例如 `alignment=+1, samples=0`） | 常见情形（以生产快照为例） |
| 下游影响 | 这些 callout 位于报告 `disclosure` 章与 `thesis` 章，是读者最后与最先看到的系统说明；「系统自己算的说明文字有半角标点」「门槛 0 却判不达标」直接损害「每条结论可核对」的产品可信度卖点 | 所有阅读报告的终端用户；导出 HTML/Markdown（`block_text` 直接拼接块文本）也会带出同一句半角文案 |

**不受影响**：行情面板 K 线、图表、追问、工作流、竞技台等不消费 `report_evidence` 文案的模块。

---

## 5. 候选修复方案

### 5.1 Bug A 候选（标点 + 拼接）

| 编号 | 方案 | 改动面 | 风险 | 工作量 | 是否推荐 |
| --- | --- | --- | --- | --- | --- |
| A1 | **给 `sanitize_reason` 增加「不折宽度」通道**：`news/sanitize.normalize_text/clean_text` 增加可选参数 `fold_width: bool = True`（默认保持新闻去重路径原样），`report_evidence.common.sanitize_reason` 走 `fold_width=False`；同时把 `soft_checks.py:108` 的 `', '.join(missing)` 改为 `'、'.join(missing)`（中文顿号） | `sql` 无关；3 个文件：`news/sanitize.py`、`report_evidence/common.py`、`report_evidence/soft_checks.py` | 低。仅新增关键字参数、默认值不变，新闻清洗/去重/检索不受影响；`sanitize_reason` 仍做控制字符/零宽/URL/标签清洗与 120 字截断 | ~30 行代码 + 单测 | ★推荐 |
| A2 | 在 `sanitize_reason` 输出后再做「ASCII 标点 → 全角」回补（正则按中文邻接判断） | 1 个文件 `common.py` | 中。需处理 `n=2 < 5`、英文缩写、小数、`%` 等边界；误伤英文/代码段的风险高；且与 `clean_text` 已有 NFKC 形成来回折返的补丁层 | ~40 行 + 大量边界测试 | 否 |
| A3 | 只改三处文案（`consistency.py` 保持全角、`soft_checks.py` 不用英文逗号、`professional.py` 拼 gap 时避开 sanitize） | `soft_checks.py`、`professional.py` 共 3 行 | 低但**治标不治本**：只要句子仍过 `sanitize_reason`，NFKC 仍把所有全角标点折半（现场 Bug B 的冒号/分号就是证据），未来新增文案必复发 | 极小 | 否（仅可作为 A1 的附带） |

### 5.2 Bug B 候选（门槛真实值 + 标签/得分一致）

| 编号 | 方案 | 改动面 | 风险 | 工作量 | 是否推荐 |
| --- | --- | --- | --- | --- | --- |
| B1-A | **门槛回退到配置真源**：`evidence_strength` 读 `report_pro_event_study_min_n`（缺失时回退 `event_study.DEFAULT_MIN_N=5` / `impact_history.MIN_SAMPLES`）作为事件门槛；读 `report_min_reviews`（默认 8）作为复盘门槛；`event_samples` 在 `eventStudy` 缺位时回退读取 `facts.impactHistory`（或按 0 计），并保证 `need` 永不为 0 / 不出现 `n=0 < 0` | 1 个文件 `evidence_strength.py`（+ 可选 `common` 帮助函数） | 低。不新增字段、不改 schema；仅给缺失字段补真默认值。与 `technical_blocks`/`professional` 已用的「配置读不到→模块默认」惯例一致（`runtime.py:120-149`、`depth_runtime.py:338-343`） | ~20 行 + 单测 | ★推荐 |
| B1-B | 修接线：给 `build_pro_facts` 传 `events`（来自 `snapshot["news"]`），让 `eventStudy` 真正产出 `events/minN` | `quant/runtime.py:252-269`、`depth_runtime.py:305-341` | 中。`quant` 与 `news` 是并列数据域，`test_depth_contracts` 明确禁止 `quant` import `news`；需要跨层注入回调，改动跨域边界；且即便产出，也是与 `impactHistory` 重复计算 | ~60 行 + 契约测试 | 可选（与 B1-A 不冲突但非最小） |
| B1-C | `evidence_strength` 改为读真正存在的 `impactHistory`（其 `minSamples` 来自配置、`byEvent[*].samples` 是真实事件样本数） | `evidence_strength.py` + 可能改 `impactHistory` 聚合口径 | 中。`impactHistory` 是「按事件类型」聚合，取哪一项当「事件样本」需要产品口径确认（是 max 还是总事件数），且它依赖 `news` 事件清单，无事件时仍为 0/缺位 | ~25 行 + 口径对齐 | 可作为 B1-A 的后续增强 |
| B2-A | **单一真源 `score → grade`**：`_grade` 只按分数分档（`>=2 strong / 1 moderate / 0 weak / <=-1 anecdotal`），删掉 `sample_ok` 一票否决；样本未达标已通过 `parts.samples=0` 计分体现；为避免「0 样本却靠 alignment+calibration 拿到 strong」的假强，在样本未达标时对总分**封顶 1**（最高只能到「中」）；「样本缺口」仍由 `professional.py:402-407` 的 callout 展示（它只看 `gaps` 非空，与 `grade` 无关） | `evidence_strength.py` + spec §4.6 文字同步 | 中低。改变分级口径，需要同步更新模块文档 `:11` 与 `docs/plans/report-analytical-depth/spec.md:443` 的评分表，避免「文档说 1→moderate、代码说 anecdotal」再次分裂；`gaps` 文案保留 | ~15 行 + 单测 | ★推荐 |
| B2-B | 保留 `sample_ok` 一票否决，但把展示的 `score` 同步为 anecdotal 区间（如 `score = min(score, -1)` 或 `score = None` 显示 `—`），新增 `rawScore` 供诊断 | `evidence_strength.py` | 低代码量；但**不满足验收**显式要求「得分 1 时不显示样本不足」，且会丢失「原始得分 1」这一信息；治标 | ~10 行 | 否 |
| B2-C | 把「样本不足」从 `grade` 剥离，作为独立徽标/标志，`grade` 由 `score` 决定 | `evidence_strength.py` + `professional.py` + 可能前端 | 中高。要改展示契约（metrics/callout 形状、前端 `StrengthMeter`），牵涉 `web/tests/report-depth.test.tsx:135` 现有断言「anecdotal 必须附带具体缺口」 | ~40 行跨前后端 | 否（迭代可做） |

> Bug B 的第三点（半角冒号/分号/逗号）由 **A1 的 NFKC 方案一次性覆盖**，不单列方案。

---

## 6. 推荐修复（含理由）

**推荐组合：A1 + B1-A + B2-A**（均为最小改动、单一真源；本节点不落地代码，交由实施节点执行）。

### 6.1 推荐 A1：给 `sanitize_reason` 一条「保留全角」的清洗通道，并改掉英文逗号拼接

1. `api/app/services/news/sanitize.py` 的 `normalize_text(value, *, fold_width: bool = True)` /
   `clean_text(value, limit, *, fold_width: bool = True)`：仅当 `fold_width=True` 时执行
   `unicodedata.normalize("NFKC", ...)`（第 42 行）；其余步骤（`_INVISIBLE`、控制字符、标签、实体、空白折叠、
   URL 删除、截断）保持不变。默认值 `True` → 新闻去重/检索路径行为零变化。
2. `api/app/services/report_evidence/common.py:325-335` 的 `sanitize_reason` 改调
   `clean_text(value, limit, fold_width=False)`（或给 `sanitize_reason` 加参数、调用点默认不折宽度），
   并在 docstring 写明「报告说明文案是自有中文，不能做 NFKC 宽度折叠，否则全角标点被折成半角」。
3. `api/app/services/report_evidence/soft_checks.py:108`：`', '.join(missing)` → `'、'.join(missing)`，
   文案变为 `复现清单缺少 version、paths，本期无法完整复算量化产物`（全角逗号 + 顿号分隔）。
4. 回归锚点（建议实施时新增单测）：
   - 调用 `soft_checks._repro_blocks` 后，callout 文本**包含** `、` 与全角 `，`，**不包含** `paths,` / `path,本`；
   - 调用 `professional._augment_strength` 后，callout 文本包含全角 `：`、`；`、`，`，不含半角 `:` / `;` / `,`（数字表达式 `n=0 < 5` 的 `=` `<` 是数学符号，保持 ASCII 正确，测试只断言标点 `:;，`）；
   - `news/sanitize.clean_text` 默认行为不变（现有 `test_news_sanitize.py:34` 的 NFKC 断言继续通过）。

**理由**：三处半角/黏连都是同一根因（NFKC）的不同症状，只有在清洗层区分「第三方文本（需要 NFKC）」与
「自有中文文案（不能折宽度）」，才能一次覆盖 `soft_checks` / `consistency` / `professional` 全部现有与未来文案；
A3 那种逐条改文案会在下一个新句子复发。改动仅新增可选参数，风险最低。
> 顺带记录（不作为本节点修复）：`quant/runtime.py:79-90` 的 `_inputs()` 没有 `version`/`paths`，
> 导致复现清单 callout 每期必出、清单表对应两行为 `—`。这不是文案缺陷本身，但建议实施节点在
> 验证「callout 是否还出现」时不要误把它当成文案没修好——如需消除该 callout，应另开任务补齐 `_inputs` 的 `version`/`paths`。

### 6.2 推荐 B1-A：门槛取配置真值，缺位不再回退为 0

在 `evidence_strength.py` 的 `grade_evidence_strength` 中：

- 事件门槛：`event_need = _finite(event_study.get("minN"))`，为 `None` 时回退
  `get_settings().report_pro_event_study_min_n`（`config.py:198`，默认 5），配置不可读回退
  `event_study.DEFAULT_MIN_N`（`event_study.py:27`）；
- 复盘门槛：`review_need = _finite(calibration.get("minSamples"))`，为 `None` 时回退
  `get_settings().report_min_reviews`（`config.py:213`，默认 8），再回退 `calibration_mod.MIN_REVIEWS`（`calibration.py:28`）；
- 事件样本量：`event_samples = _finite(event_study.get("events"))`；`eventStudy` 缺位时可按 0 计
  （显示 `事件样本 n=0 < 5` 是有意义的缺口），若后续采纳 B1-C 再读 `impactHistory`；
- 防御「need 为 None/0」：只有 `need` 为正数且 `have < need` 时才写缺口句；`have`/`need` 缺失时
  用配置默认值而不是 `int(None or 0)`，杜绝 `n=0 < 0`。

单测锚点：构造 `eventStudy=None` + `calibrationDepth={samples:0, minSamples:8}` 的快照，
断言 `gaps == ['事件样本 n=0 < 5', '复盘样本 n=0 < 8']`（不再是 `n=0 < 0`）；
再构造 `calibration` 旧形状（无 samples/minSamples），断言 `复盘样本 n=0 < 8`。

**理由**：生产 `eventStudy` 恒为 `None`（§3.2 五步证据链），读配置真值是唯一不依赖跨域接线、
又能立即让读者看懂「门槛是多少」的最小修改；同时覆盖旧 `calibration` 形状的同类 `0 < 0`。
B1-B（接线 `events`）会打破 `quant`/`news` 数据域隔离并有重复计算，收益只是「让已配置的门槛出现在事件研究块」，
可留作后续独立任务。

### 6.3 推荐 B2-A：分数与标签单一真源，样本未达标时封顶「中」

1. `_grade(score)` 去掉 `sample_ok` 参数（或保留参数但对展示分先封顶后再走纯分数映射）：
   - `score >= 2 → strong`；`score == 1 → moderate`；`score == 0 → weak`；`score <= -1 → anecdotal`；
   - 在计算完 `raw = sum(parts.values())` 后：若 `not (event_ok and review_ok)`，则
     `score = min(raw, 1)`（样本未达标最高只能到「中」，避免「零样本靠 alignment+calibration 拿 strong」）；
   - 返回的 `score` 就是这个封顶后的分数 → 现场 `score=1` → `grade=moderate` → 页面显示
     「结论可信度：中」「可信度得分：1」，**不再显示「样本不足」**；
   - 「样本缺口：事件样本 n=0 < 5；复盘样本 n=0 < 8，相关结论仅供参考」callout 继续由
     `professional.py:402-407` 在 `gaps` 非空时输出（该分支不判断 `grade`，所以不受影响）。
2. 同步更新 `evidence_strength.py:11` 的模块 docstring 与 `docs/plans/report-analytical-depth/spec.md:443`
   的评分表（把「或任一样本量未达标 → anecdotal」改为「样本未达标时总分封顶 1（最高 moderate），
   `<= -1` 才标 anecdotal/样本不足」），消除规则二义性。
3. 单测锚点：`parts={samples:0, alignment:1, calibration:0}` 的快照 ⇒ `score==1` 且
   `grade==moderate` 且 `gradeText!="样本不足"` 且 `gaps` 仍含 `事件样本 n=0 < 5`；
   再验证 `raw>=2` 但样本不达标时 `score==1`、`grade=="moderate"`。

**理由**：验收明确要求「可信度得分与标签一致（得分 1 时按 evidence_strength 规则不显示『样本不足』）」；
B2-A 让「得分」与「标签」由同一张分数表派生（单一真源），从结构上不可能再出现同一行显示矛盾；
封顶规则让分级仍然单调可复算，且保留了 `gaps` 里「样本缺口…仅供参考」对读者的提醒。
B2-B 只是把得分改掉，不满足验收措辞；B2-C 跨前后端且破坏现有前端断言，成本与收益不成比例。

### 6.4 预期修复后的现场文本（用于验收对照）

- 复现清单 callout：`复现清单缺少 version、paths，本期无法完整复算量化产物`
- 校准 callout：`无已到期的复盘记录，暂不给出校准结论（距门槛还差 8 个样本）`
- 一致性说明：`置信度未与校准对照（校准数据不可得）`
- 可信度块：`结论可信度 = 中`、`可信度得分 = 1`、callout `样本缺口：事件样本 n=0 < 5；复盘样本 n=0 < 8，相关结论仅供参考`

### 6.5 验证命令（实施节点用）

```text
cd M:/takoAI/AragonTradingKanban/api
python -m pytest tests/test_soft_checks.py tests/test_polarity_single_source.py tests/test_quant_event_study.py tests/test_news_sanitize.py -q
cd M:/takoAI/AragonTradingKanban
python .run/repro_evidence_copy.py
python .run/repro_strength_block.py
```

判据：`repro_evidence_copy.py` 中 Bug A-1/A-2/A-3 三段输出不再含半角 `,;:()` 拼接、
`Bug B` 的 `score` 为 1 时 `gradeText` 不再是「样本不足」、`gaps` 中事件门槛为 `5`（不是 `0`）；
`repro_strength_block.py` 的 callout 文本全部使用中文全角标点。

---

## 7. 评审补证与更正（review 节点追加）

> 本节由评审节点追加，逐条在本机重跑验证；未改动任何源码。
> 结论先行：**根因链条成立**；但原分析遗漏 1 条 A1 的防御回归（7.3）和 1 条
> B1-A/B1-C 的数据路径事实（7.2-⑤），最终推荐见文末 `## 评审结论`。

### 7.1 证实「被指控的代码确实在失败路径上」

| 环节 | 实测证据 | 判定 |
| --- | --- | --- |
| 软校验由校验器真实调用 | `report_validator.py:994` 在 `not provisional` 时调用 `soft_checks.apply_to_doc` → `run_all` 依次进 `_consistency_blocks` / `_calibration_blocks` / `_repro_blocks` | ✅ 成立 |
| 一致性说明经过 NFKC | `consistency.py:50-51` `_findings` 对 `text` 调 `sanitize_reason`；实测 `_check_confidence(0.9, {"available": False})` 的 note 文本为 `置信度未与校准对照(校准数据不可得)`；源文案 `consistency.py:174` 的括号码位实测 `0xFF08 / 0xFF09`（全角） | ✅ 成立，原报告归因正确 |
| 可信度块由生产装配路径注入 | `stage.py:115` → `professional.assemble_professional` → `professional.py:339` `_augment_strength` → `evidence_strength.grade_evidence_strength`；以生产同形快照实跑输出 `结论可信度=样本不足 / 可信度得分=1 / 样本缺口:事件样本 n=0 < 0;…` | ✅ 成立 |
| 复现清单 callout 由真实入口产生 | 直接调用 `soft_checks._repro_blocks` 输出 `复现清单缺少 version, paths,本期无法完整复算量化产物`（逐字一致） | ✅ 成立 |
| `sanitize_reason` 还有两处同根因出口（原分析仅在括号里带到，未给出实测） | `technical_blocks.py:298` 实测 `sanitize_reason("观测序列口径：样本外拼接；DSR …")` → `观测序列口径:样本外拼接;DSR …`；`technical_blocks.py:332` 实测 `在 2x 成本下策略仍成立,盈亏平衡点 > 2x(未继续上探)`。**若只改 soft_checks / consistency / professional 三处，这两处仍半角** | ✅ 补证：A1 必须改清洗层而非逐条文案 |
| 前端不做二次标点变换 | 全仓 `web` 除 ask 输入（`useAskConversation.ts` / `AskComposer.tsx`）与密码（`passwordPolicy.ts`）外无 `normalize('NFKC')`；报告页文本直接来自后端块 | ✅ 排除前端成因 |

### 7.2 评审补充证据（影响方案取舍）

1. **同一份报告里门槛自相矛盾**：用生产快照 `f6a5051a…` 跑
   `report_evidence.manifest.build_manifest(snapshot)`，复现清单表实际产出三行：
   `事件样本门槛 = 5`、`覆盖率样本门槛 = 8`、`分箱校准门槛 = 30`
   （`manifest.py:27-34` 的 `REPORT_KEYS` 读同一份 `config.Settings`）。
   读者在同一份报告的免责章表格里看到「事件样本门槛 5」，在论点章 callout 里看到
   「事件样本 n=0 < 0」——这比「门槛是 0」更直接地证明这里是读错了字段，而不是产品本意。
2. **`evidence_strength.py` 完全不读配置**：全文件 import 只有 `math / Mapping / Any`
   （`evidence_strength.py:19-21`），没有 `get_settings`；而配置真源就在
   `config.py:198`（`report_pro_event_study_min_n` 默认 5）与 `config.py:213`
   （`report_min_reviews` 默认 8）。`common.py:91-96` / `manifest.py:45-48` /
   `professional.py:99-104` 都已有「config 不可读→模块默认」的惯例，补这一处不引入新范式。
3. **旧 `calibration` 形状还缺 `available` 键**：`forecast.calibrate` 返回
   `{status, h, origins, levels, cover95/80/50, verdict, text}`（`forecast.py:302-311`），
   既无 `samples/minSamples` 也无 `available`；所以 `calibrationDepth` 缺位时
   `_calibration_score`（`evidence_strength.py:53-66`）因 `not calibration.get("available")`
   恒返回 0。该分支在旧快照里不仅门槛是 0，连「历史校准」计分也不生效——修复时不要误以为
   只补门槛就把旧快照分支全修好了；本次只要求消除 `n=0 < 0`，不扩大口径。
4. **B2-A 穷举验证（36 组合：事件/复盘是否达标 × 一致性 −1/0/+1 × 校准 −1/0/+1）**：
   - 规则变更后 22/36 组合的标签与旧实现不同：旧 `anecdotal` → 新 `weak`（0 分）或
     `moderate`（封顶 1）；无 `moderate → anecdotal` 这类反向变化；
   - **不变量 1**：新规则下 `anecdotal` 必伴随 `gaps` 非空（36 组合里 0 个反例）——
     `anecdotal` 只剩 `score <= -1` 一条路，而样本达标时最小值是 `2 + (-1) + (-1) = 0`，
     不可能拿到 ≤ −1，所以凡是 `anecdotal` 必然样本未达标、`gaps` 非空。模块 docstring
     `:13` 的「anecdotal 必须附带具体缺口」仍然成立；
   - **不变量 2**：新规则下 `score == 1` 与 `gradeText == 样本不足` 不可能同时出现（已证）；
   - **边界提示**：封顶时 `score = min(raw, 1)` 与 `parts` 的原始和不再相等
     （实测 36 组合中有 5 个 `raw=2/3 → score=1` 的样例）。全仓没有任何消费者读
     `parts`（grep 仅 `evidence_strength.py` 自身），风险低；但必须在 docstring 与
     spec 里把公式写成「`score = sum(parts)`；任一样本量未达标时 `score = min(sum(parts), 1)`」，
     否则「可复算」读不成立。
5. **`impactHistory` 不能当事件样本的兜底来源（B1-C 今天不可用）**：
   - `depth_runtime.py:264` 写 `quant_json` 早于 `:276` 的 `_attach_impact_history`，
     所以落盘 `quant.json` **从来不含** `impactHistory`（生产快照复核：29 个 facts 键里无
     `impactHistory`）；
   - 更关键的是事件清单取不到：`impact_history._event_list`（`impact_history.py:47-54`）
     只认 `eventKey` / `event_key`，而生产 `news.json` 的 `events` 是聚合分布行
     `{id, label, count, avgSentiment}`（`aggregate.py:87-90`，无 `eventKey`），
     `items` 里是 `eventId`（`pack.py:86`，也无 `eventKey`）→ 对生产 `news.json` 实测
     `len(_event_list({"news": news})) == 0`，`build_impact_history` 返回
     `available=False, minSamples=5`。**所以 B1-A 里 `event_samples` 绝不回退到
     `impactHistory`，按 0 计**；若以后要做 B1-C，须先另修 `eventKey/eventId` 口径，
     属独立任务。

### 7.3 评审新增边界 E-1（A1 必须一并处理的防御回归）

NFKC 在 `news/sanitize.normalize_text` 里不只是折宽度标点，还兼着「把全角尖括号折成
ASCII 后交给 `_TAG` 删除」的标签清洗作用：

```text
今天:   clean_text("＜script＞alert(1)＜/script＞提示", 120)
        → NFKC → "<script>alert(1)</script>提示" → _TAG 删除 → "alert(1)提示"（实测）
若仅 fold_width=False 且正则不动:
        → _TAG 匹配不到全角尖括号 → "＜script＞alert(1)＜/script＞提示"（实测残留）
```

这不是 XSS（报告渲染是 React 文本节点、`exporter._esc` 对 HTML 转义），但违反了
`news/sanitize` 的「去标签」契约（`test_news_sanitize.py:41` 只测了 ASCII 与实体编码）。
**A1 因此必须同时做**：把 `_TAG` / `_BLOCK_TAG`（`news/sanitize.py:27-28`）改成宽度不敏感
（如 `[<\uFF1C][^>\uFF1E]{0,400}[>\uFF1E]`），实测改后 `fold_width=False` 下
`＜script＞…` 仍被剥成 `alert(1)提示`，与今天输出一致。

### 7.4 对原文的两处小更正

- 第 102 行「**复盘样本也会变成 `n=0 < 0`**（原因见 §3.1）」：该分支的原因实际在
  §3.2 第二段（旧 `calibration` 形状无 `samples/minSamples`），不是 §3.1 的标点。
- §5.2 表 B1-A 的改动面写「+ 可选 common 帮助函数」与 `event_samples`「回退读取
  `facts.impactHistory`（或按 0 计）」→ 按 7.2-⑤ 定死为**按 0 计，不读 impactHistory**。
- §5.2 表 B2-A 的 spec 同步只提了 §4.6：还需同步 `docs/plans/report-analytical-depth/spec.md:585`
  （「callout 列 anecdotal 的具体缺口」→ 实际 callout 在 `gaps` 非空时出现，修复后
  moderate/weak 也可能带缺口提示）。

---

## 评审结论

### 最终推荐修复（唯一）

**A1′（保留全角清洗通道 + 标签正则宽度不敏感） + B1-A′（门槛取配置真值，样本按 0，不读 impactHistory）
+ B2-A′（分数/标签单一真源，样本未达标封顶 1）**，由下一个实施节点只改代码与对应单测
（spec 文字同步作为同批改动的附属）。

#### A1′：清洗层区分「第三方文本」与「自有中文文案」

1. `api/app/services/news/sanitize.py`
   - `normalize_text(value, *, fold_width: bool = True)`：仅 `fold_width=True` 时执行
     `unicodedata.normalize("NFKC", ...)`（第 42 行），其余步骤不动；
   - `clean_text(value, limit, *, fold_width: bool = True)` 透传；
   - **同时**（7.3 的 E-1）把 `_TAG` / `_BLOCK_TAG` 改为同时识别 `＜ ＞` 全角尖括号，
     保证 `fold_width=False` 时去标签强度不降低。
   - 默认 `True` ⇒ 新闻、去重、检索、注入探测全部零变化（`test_news_sanitize.py:35` 仍绿）。
2. `api/app/services/report_evidence/common.py:325-335` 的 `sanitize_reason` 改调
   `clean_text(value, limit, fold_width=False)`，并在 docstring 写明原因。
3. `api/app/services/report_evidence/soft_checks.py:108`：`', '.join(missing)` → `'、'.join(missing)`。
   （否则 A1′ 后只是把 `,` 保留成半角 ASCII，仍是 `version, paths，`。）
4. `consistency.py:174` **无需改**（本来就是全角，原分析已证明）；这一点必须写进实施说明，
   防止实施者按原始 bug 报告去改一处本来正确的行。

#### B1-A′：门槛取配置真源，杜绝 `n=0 < 0`

在 `evidence_strength.py::grade_evidence_strength`：

- `event_need` / `review_need` 取 `eventStudy.minN` / `calibration.minSamples`，为 `None`
  或 ≤ 0 时依次回退：`get_settings().report_pro_event_study_min_n`（默认 5）→
  `quant.event_study.DEFAULT_MIN_N`（惰性 import）；`get_settings().report_min_reviews`（默认 8）
  → `quant.calibration.MIN_REVIEWS`；
- `event_samples` / `review_samples` 缺失按 0 计；**不读 `impactHistory`**（7.2-⑤）；
- 写缺口句前守卫 `need > 0`；不再出现 `int(None or 0)` 把门槛打成 0；
- 新增回归单测：① 生产同形快照（`eventStudy=None`、`calibrationDepth{samples:0,minSamples:8}`）
  → `gaps == ["事件样本 n=0 < 5", "复盘样本 n=0 < 8"]`；② `calibrationDepth=None` 回退旧
  `calibration` 形状 → `复盘样本 n=0 < 8`；③ `eventStudy={"events":2,"minN":5}` → `事件样本 n=2 < 5`；
  ④ 门槛被配置成非法 `0/None` 时不产生 `n=0 < 0`（回退 5/8）。

#### B2-A′：分数→标签单一真源，样本未达标封顶 1

1. `evidence_strength.py`：
   - `raw = sum(parts.values())`；`sample_ok = event_ok and review_ok`；
   - `score = raw if sample_ok else min(raw, 1)`；
   - `grade = _grade(score)`，`_grade(score)` 纯函数：`<= -1 → anecdotal`、`>= 2 → strong`、
     `1 → moderate`、其余 `weak`（删掉 `sample_ok` 参数）；
   - 返回的 `score` 为封顶后分数；`parts` 仍保留原始三项（并在 docstring 写明公式，
     说明封顶时 `score != sum(parts)` 是设计而非 bug）；
   - `gaps` 生成逻辑不变，`professional.py:402-407` 的 callout 不变。
2. 同步文字：`evidence_strength.py:11` 的映射与 `docs/plans/report-analytical-depth/spec.md:443`
   改为「样本未达标时 `score = min(sum(parts), 1)`（最高 moderate），`<= -1` 才 anecdotal」；
   `spec.md:585` 的「callout 列 anecdotal 的具体缺口」改为「`gaps` 非空时列出具体缺口」。
3. 新增单测（含生产同形快照与 7.2-④ 的边界）：
   - `parts={samples:0, alignment:1, calibration:0}` ⇒ `score==1`、`grade=="moderate"`、
     `gradeText != "样本不足"`、`gaps` 仍含 `事件样本 n=0 < 5`；
   - `raw=2/3` 且样本未达标 ⇒ `score==1`、`grade=="moderate"`（封顶）；
   - `raw<=-1` ⇒ `grade=="anecdotal"` 且 `gaps` 非空（不变量）；
   - `_grade(2)=="strong"`、`_grade(1)=="moderate"`、`_grade(0)=="weak"`、`_grade(-1)=="anecdotal"`。

### 为什么这是最小且唯一的修复

- **证据链已闭合**：三条线上文案都在本机逐字复现；调用链
  `report_validator:994 → soft_checks/professional → sanitize_reason → news.sanitize NFKC`
  与 `_augment_strength → grade_evidence_strength` 均经实跑核实；前端无二次变换；
  同一报告的复现清单表写着门槛 5/8，与 callout 的 `0 < 0` 自相矛盾。
- **A1′ 是最小根因修复**：三处半角与黏连是同一个 NFKC 造成的，逐条改文案（A3）会在下一句复发，
  且 `technical_blocks.py:298/332` 已证明还有第四、第五处；A2 回补 ASCII→全角会误伤
  `n=0 < 5`、英文缩写与小数。A1′ 仅新增关键字参数、默认值不变，新闻/检索零变化；
  加上 E-1 的正则加固后不降低清洗强度。A1′ 还让 `sanitize_reason` 的「洗第三方异常文本」
  职能不受影响。
- **B1-A′ 是满足「门槛真实」的最小改法**：B1-B（把 `events` 接到 `build_pro_facts`）要打破
  `quant`/`news` 互不 import 的契约（`test_depth_contracts.py:214-225` 守着）并重复计算；
  B1-C 按 7.2-⑤ 今天拿不到事件清单；B1-A′ 只让一个文件读到已有配置，不新增字段不改 schema。
- **B2-A′ 是唯一同时满足验收与文档一致性的方案**：B2-B 把得分改小/置空，违反
  「得分 1 时不显示样本不足」且丢信息；B2-C 跨前后端并破坏
  `web/tests/report-depth.test.tsx:135` 的既有断言；B2-A′ 让 `score` 与 `gradeText`
  由同一张表同一次计算派生，`anecdotal ⇒ gaps 非空` 的契约经 36 组合穷举仍成立，
  且现有测试无一直接断言旧分级（仅 `test_polarity_single_source.py` 打桩），回归面可控。
- **验证判据**（实施节点按此验收）：
  1. `python .run/repro_evidence_copy.py`：Bug A-1 → `复现清单缺少 version、paths，本期无法完整复算量化产物`；
     A-2 → `无已到期的复盘记录，暂不给出校准结论（距门槛还差 8 个样本）`；A-3 → 全角括号；
     B → `score=1, grade=moderate, gradeText=中, gaps=['事件样本 n=0 < 5','复盘样本 n=0 < 8']`；
     B-2 旧形状 → `复盘样本 n=0 < 8`；
  2. `python .run/repro_strength_block.py`：指标卡 `结论可信度=中`、`可信度得分=1`，
     callout `样本缺口：事件样本 n=0 < 5；复盘样本 n=0 < 8，相关结论仅供参考`（全角）；
  3. `api` 侧 `pytest tests/test_soft_checks.py tests/test_polarity_single_source.py
     tests/test_quant_event_study.py tests/test_news_sanitize.py tests/test_depth_contracts.py tests/test_manifest.py -q`
     全绿；新增 A1′/B1-A′/B2-A′ 单测；
  4. `web` 侧 `test_report_evidence` 相关与 `report-depth.test.tsx` 不回归；无需改前端。
- **残余风险（已评估，可接受）**：
  - B2-A′ 后 0 样本但 `alignment+calibration=+1` 的报告会显示「结论可信度=中」、紧邻 callout
    仍写「样本缺口…仅供参考」；这是验收要求的必然结果（「得分 1 时按规则不显示样本不足」），
    `gaps` 提醒保留。
  - 新缺口句里的数字 5 可能出现在快照数字语料之外（`numeric_claims` 溯源计数会纳入 callout
    里的数字）；生产快照实测语料含 0/5/8、新旧文案均 `fact_claims=4, fact_missing=0`，
    实施后需跑一次 `validate_doc` 确认 `groundedRatio` 不降。
  - 旧 `calibration` 形状仍无 `available`（7.2-③），`_calibration_score` 恒 0 的问题本次不扩大
    修复面，留待独立任务。

