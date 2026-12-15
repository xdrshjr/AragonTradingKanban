# 报告页同页指标口径自相矛盾（引擎状态 / 覆盖率 / 校准）根因分析

- **诊断对象**：生产 `https://aragontrading.online` 报告页（工作台 `/NVDA?report=4ea1775b45dd437e819adb660d685e8f` 等）
- **三个独立缺陷**（同一份报告、同一页面内可见）：
  - **Bug A**：顶栏「引擎已就绪」 vs 追问面板「深度追问暂停中（生成引擎未就绪…）」+「深度分析」按钮 disabled
  - **Bug B**：覆盖度徽标可见文本「覆盖 100%」 vs `title`「覆盖 12/12 章 · 缺：宏观与市场背景、同业对比与相对估值」，且 `professionalCoverage.missing`（2 项）与 `quality.missingSections`（4 项）不一致
  - **Bug C**：执行摘要置信度环 aria-label「置信度 82%（高）：证据覆盖 100.0%、区间校准 100.0%、样本外稳定 28.0%…」 vs 同页正文「预测校准：无已到期的复盘记录，暂不给出校准结论（距门槛还差 8 个样本）」「跨章一致性告警：置信度未与校准对照（校准数据不可得）」
- **一句话结论**：
  - **A**：前端把「引擎能力（`features.askDeep`）」和「当前账号权限（`ask.deep`）」**合成了一个布尔** `deepAvailable`，再把后者的缺失**说成**「生成引擎未就绪」；顶栏只看引擎，于是同页的话互相打脸。
  - **B**：`professionalCoverage` 的 `score` 是**「有槽位被任何块（含解释性 callout）占住」的块覆盖率**，不是「有实质内容的章覆盖率」；`sectionsPresent` 只数「章在不在」；而 `quality.missingSections` 来自**装配之前** `ensure_sections()` 对模型交付文档的缺章记录——两个 missing 根本不是同一个集合。
  - **C**：`confidence_parts()` 把**百分数**（`fusion.coverage=64.0`、`calibration.cover80=93.8`）塞进 `_ratio(x, ref)`（期望 0–1 比值、`ref=1.0 / 0.8`），**任何正值都被饱和成 1.0 →「100.0%」**；并且它读的是旧键 `facts.calibration`（滚动起点自检），从不看 `calibrationDepth.available`——同页说「校准数据不可得」的两处文案读的正是 `calibrationDepth`。
- **复现脚本**：`docs/diagnoses/report-metrics-inconsistent/repro.py`（本地只读，已跑通，见 §2.1）

---

## 1. 问题描述

三个症状都由**同一份报告 JSON 渲染的同一页面**同时展示（2026-12 生产实测，NVDA v16：`report_id=4ea1775b45dd437e819adb660d685e8f`）。

### 1.1 Bug A：顶栏「引擎已就绪」 vs 追问面板「生成引擎未就绪」

- 顶栏常驻绿色徽标 **「引擎已就绪」**（`copy.auth.engineReady`，`web/lib/copy.ts:739`），SSR HTML 实测出现 1 次（`.run/repro-nvda.html`，`span …引擎已就绪`）。
- 点击 `aria-label="追问"` 按钮后，AI 助手面板提示：

  > 深度追问暂停中（生成引擎未就绪，恢复后自动可用，期间不消耗每日额度）；「引用检索」仍然可用，它直接检索本报告原文，不调用模型

  文案定义在 `web/lib/copy.ts:494`（`copy.ask.deepUnavailable`）。同时「深度分析」按钮 `disabled=true`（`web/components/ask/AskComposer.tsx:133`），`title` 也是同一句（`AskComposer.tsx:134-137`）。
- 同一页面两个状态同时可见：**引擎就绪** ≠ **生成引擎未就绪**。
- 生产 `/api/v1/capabilities`（游客身份实测，见 §2.2）返回：
  `"agentMode":"real"`、`"features":{"askDeep":true,...}`，即**后端明确说引擎可用**。

### 1.2 Bug B：覆盖 100% vs 悬停「缺 2 章」；两处 missing 口径不一

- 报告头覆盖度徽标（`web/components/report/ReportHeader.tsx:184-205` `CoverageBadge`）：
  - 可见文本：**`覆盖 100%`**（`percent = Math.round((coverage.score ?? 0) * 100)`，`:190`）
  - `title`：**`覆盖 12/12 章 · 缺：宏观与市场背景、同业对比与相对估值`**（`:196-200`，取 `sectionsPresent/sectionsExpected` 与 `missing`）
- 该报告 `report.quality.professionalCoverage` 原文（生产实测）：

  ```json
  {"sectionsExpected":12,"sectionsPresent":12,"missing":["macro","peers"],
   "blocksExpected":24,"blocksPresent":24,"score":1.0}
  ```

  `quality.missingSections` 原文：`["macro","peers","flows","disclosure"]`（4 项）。
  ⇒ 缺 2 章（甚至 4 章）时同时宣布 100% 覆盖；接口两处 missing 列表项数 2 vs 4。
- 同一份报告里还有第三个数叫「覆盖」：综合研判/摘要里的 **「证据覆盖 64.0%」**（`quant.composite.coverage=64.0`），与头部徽标的「覆盖 100%」、执行摘要的「证据覆盖 100.0%」（见 C）三词同义不同物，进一步放大误读。

### 1.3 Bug C：头部「区间校准 100.0%」 vs 正文「校准数据不可得」

- `execSummary` 块（`sections[0].blocks[0]`）：`confidence=0.8225`，
  `confidenceBasis="证据覆盖 100.0%、区间校准 100.0%、样本外稳定 29.0%；权重 0.40/0.35/0.25"`。
  前端 `ConfidenceMeter`（`web/components/report/ConfidenceMeter.tsx:53`）把它渲染成 aria-label：
  「置信度 82%（高）：证据覆盖 100.0%、区间校准 100.0%、样本外稳定 28.0%；权重 0.40/0.35/0.25」（`高` 来自 `confidenceBand`，`:24-28`，0.7 以上为 high）。
- 同一份报告 `disclosure` 章的两条 callout：
  - `预测校准`：**「无已到期的复盘记录，暂不给出校准结论（距门槛还差 8 个样本）」**
    （源：`api/app/services/quant/calibration.py:201` 的 `_unavailable("无已到期的复盘记录，暂不给出校准结论", 0, min_reviews, "L1")`，经 `soft_checks.py:66-88` 渲染并补「距门槛还差 N 个样本」）
  - `跨章一致性告警`：**「置信度未与校准对照（校准数据不可得）」**
    （源：`api/app/services/report_evidence/consistency.py:165-175` `_check_confidence` 读到 `calibration.available` 为假时发出的 `info`）
- 同样地，头部说「证据覆盖 100.0%」，同页「证据覆盖 64.0%」（`fusion.coverage`）——这也是 C 的同一处单位错误。

---

## 2. 复现步骤

### 2.1 本地确定性复现（只读，不写库、不联网，约 1 秒）

```text
python docs/diagnoses/report-metrics-inconsistent/repro.py
```

脚本（`docs/diagnoses/report-metrics-inconsistent/repro.py`）会在本机 Python 下 import 仓库内真实模块，**复刻线上数据的形状**，实际输出（已运行）：

```text
Bug A：...
游客: 拥有 ask.deep=False → features.askDeep=False
    顶栏徽标 = 「引擎已就绪」 | 追问面板 = 「深度追问暂停中（生成引擎未就绪…）」
登录用户: 拥有 ask.deep=True → features.askDeep=True
    顶栏徽标 = 「引擎已就绪」 | 追问面板 = 「可用」

Bug B：...
professionalCoverage = {"sectionsExpected":12,"sectionsPresent":12,"missing":["macro","peers"],
  "blocksExpected":24,"blocksPresent":24,"score":1.0, ...}
flows 不可得时 build_flows_section 返回块类型： ['heading', 'callout']
  → _install_professional_sections 判缺条件（len==1 且 callout）结果： False
ensure_sections(level=2) 在装配前记录的 missingSections（线上值）= ['macro','peers','flows','disclosure']
两处 missing： professionalCoverage.missing = ['macro', 'peers']  vs quality.missingSections = ['macro','peers','flows','disclosure']

Bug C：...
snapshot 原始值： fusion.coverage=64.0(%), calibration.cover80=93.8(%), calibrationDepth.available=False
confidence_parts = {'coverage': 1.0, 'calibrationCoverage': 1.0, 'backtestStability': 0.29}
compute_confidence = 0.8225
confidence_basis  = 证据覆盖 100.0%、区间校准 100.0%、样本外稳定 29.0%；权重 0.40/0.35/0.25
```

### 2.2 生产取证（只读 HTTP，游客即可）

```text
curl -s -m 20 https://aragontrading.online/api/v1/capabilities
curl -s -m 30 "https://aragontrading.online/api/v1/reports/4ea1775b45dd437e819adb660d685e8f" -o .run/repro-nvda.json
curl -s -m 30 "https://aragontrading.online/api/v1/reports/1672399fc594457184276f4c88e9a232" -o .run/repro-sony.json
curl -s -m 30 "https://aragontrading.online/NVDA?report=4ea1775b45dd437e819adb660d685e8f" -o .run/repro-nvda.html
```

关键实测值（2026-12，本仓库当前 HEAD `36d8cd5` 对应版本）：

| 观察 | NVDA v16（`4ea1775b…`） | SONY v1（`1672399f…`） |
|---|---|---|
| `/capabilities`（游客） | `agentMode="real"`，`features.askDeep=true`，`aragon.canStructured=true`，`hasSubmitResult=false`（脱敏字段，见 §3.1） | 同左 |
| `professionalCoverage` | `sectionsExpected=12, sectionsPresent=12, missing=["macro","peers"], blocksExpected=24, blocksPresent=24, score=1.0` | 完全一致 |
| `quality.missingSections` | `["macro","peers","flows","disclosure"]` | 完全一致 |
| `execSummary.confidenceBasis` | `证据覆盖 100.0%、区间校准 100.0%、样本外稳定 29.0%；权重 0.40/0.35/0.25`（`confidence=0.8225`） | `证据覆盖 100.0%、区间校准 100.0%、样本外稳定 76.0%…`（`confidence=0.94`） |
| `quant.forecast.calibration`（旧键，滚动自检） | `{"h":21,"origins":48,"cover80":93.8,"cover50":60.4}` | `cover80=79.2` |
| `disclosure` 里的校准 callout | 「预测校准：无已到期的复盘记录,暂不给出校准结论（距门槛还差 8 个样本）」+「跨章一致性告警：置信度未与校准对照(校准数据不可得)」 | 同左 |
| SSR HTML | 含 `title="覆盖 12/12 章 · 缺：宏观与市场背景、同业对比与相对估值"`，同节点可见文本为 `覆盖 <!-- -->100<!-- -->%`；含「引擎已就绪」1 次 | — |

> 注：`/api/v1/capabilities` 对**游客**是脱敏响应（`redacted=true`），`aragon.hasSubmitResult` 等敏感字段被 `_redact()` 置空（`api/app/routers/capabilities.py:191-207`），但 `agentMode` 与 `features.askDeep` 是**真实值**；`features.askDeep=true` 在游客响应里也为 true，说明**引擎侧能力是通的**（`api/app/services/ask_service.py:566-574` 只衡量 `decide_mode=="real"` 且 `hasSubmitResult && canStructured`，不度量账号权限）。
> 另：`report 4ea1775b…` 的 `status` 现为 `superseded`（已被 v17 取代），但 `quality.professionalCoverage` / `missingSections` / `doc.sections[0].blocks[0]` 即上述原文，与缺陷报告一致。

### 2.3 UI 层验证（浏览器 DevTools，与缺陷报告同方法）

1. 以**未登录游客**打开 `https://aragontrading.online/NVDA?report=4ea1775b45dd437e819adb660d685e8f`。
2. 在控制台执行：

   ```js
   [...document.querySelectorAll('span')].filter(e => e.textContent.trim()==='引擎已就绪' && e.offsetParent).length
   // → 1（顶栏徽标可见）
   ```
3. 点击 `button[aria-label="追问"]`，再执行：

   ```js
   document.body.innerText.includes('深度追问暂停中（生成引擎未就绪')
   // → true
   [...document.querySelectorAll('button')].filter(b => b.textContent.includes('深度分析')).map(b => b.disabled)
   // → [true]
   ```
4. Bug B / C 在 SSR HTML 里即可读到（§2.2 的 `.run/repro-nvda.html`）：

   ```js
   // 覆盖度徽标的可见文本与 title 在同一 <span> 上：
   let b = [...document.querySelectorAll('span[title^="覆盖 "]')][0];
   [b.innerText, b.getAttribute('title')];        // ["覆盖 100%", "覆盖 12/12 章 · 缺：宏观与市场背景、同业对比与相对估值"]
   // 置信度环的 aria-label：
   document.querySelector('[data-testid="confidence-meter"]').getAttribute('aria-label')
   // "置信度 82%（高）：证据覆盖 100.0%、区间校准 100.0%、样本外稳定 29.0%；权重 0.40/0.35/0.25"
   // 同页正文同时含：
   document.body.innerText.includes('校准数据不可得')            // true
   document.body.innerText.includes('暂不给出校准结论')          // true
   ```

   > 注：页面在浏览器里执行了水合，`ConfidenceMeter` 的 `aria-label` 与 `title="覆盖 12/12…"` 的可见文本需在真实 DOM 里读取（SSR HTML 中置信度组件位于 water-fallback 之后的客户端区块；`覆盖 <!-- -->100<!-- -->%` 与 `title="覆盖 12/12 章…"` 在 SSR HTML 已可直接 grep 到，见上表）。

---

## 3. 根因分析

### 3.1 Bug A：`askDeep` 把「引擎能力」与「账号权限」混成一个布尔，文案只认布尔值

**代码链（从后到前）：**

1. 后端能力开关只衡量引擎，不管权限：
   `api/app/services/ask_service.py:566-574`

   ```python
   def ask_deep_available() -> bool:
       """`features.askDeep`: the engine must be able to submit a structured answer."""
       settings = get_settings()
       if decide_mode(settings) != "real":
           return False
       capability = check_aragon()
       return bool(capability.hasSubmitResult and capability.canStructured)
   ```

   `api/app/routers/capabilities.py:247`：`askDeep=ask_service.ask_deep_available()`。
   生产游客实测：`agentMode="real"`、`askDeep=true`（见 §2.2）。

2. 权限真源在 `contracts/permissions.json`：`ask.deep` 只属于 `user`（`:16`），**`guest` 没有**（`:5-12`）。
   `api/app/routers/asks.py:90-93` 对 `mode=deep` 且无 `ask.deep` 的游客直接 401（这是正确的服务端判定）。

3. 前端**把两个独立事实合成了一个布尔**：
   `web/components/shell/WorkspaceClient.tsx:193` `const canDeepAsk = useCan('ask.deep');`
   `web/components/shell/WorkspaceClient.tsx:820-822`：

   ```ts
   features={{
     // 深度追问要登录并走额度（`ask.deep`）；游客只剩零成本的引用式检索。
     askDeep: caps.features.askDeep === true && canDeepAsk,
   ```

   然后 `AppShell.tsx:486` `deepAvailable={features?.askDeep ?? false}` → `ReportPanel.tsx:511` → `ReportAssistant.tsx:22/67` → `AskPanel.tsx:150/167`。
   结论：**`deepAvailable=false` 有两种完全不同的原因，但到了面板只剩一个布尔**：
   - (a) 引擎确实不可用（`caps.features.askDeep === false`）→ 文案「生成引擎未就绪」**成立**；
   - (b) 引擎好得很，但**当前是游客**（`canDeepAsk=false`）→ 文案「生成引擎未就绪」**是假话**。

4. 面板无差别地渲染同一句：
   `web/components/ask/AskPanel.tsx:167-170`：

   ```tsx
   {!props.deepAvailable ? <p className="... text-[var(--warn)]">
     {copy.ask.deepUnavailable}
   </p> : null}
   ```

   `web/components/ask/AskComposer.tsx:133-137` 把「深度分析」按钮 `disabled` 并把 `copy.ask.deepUnavailable` 挂到 `title`。
   `copy.ask.deepUnavailable`（`web/lib/copy.ts:494`）逐字写着「生成引擎未就绪」。
   注意 `WorkspaceClient.tsx:821` 的注释自己都写了「游客只剩零成本的引用式检索」——**设计意图是权限差别，落地的文案却说的是引擎故障**。

5. 顶栏只表达引擎事实，与权限无关：
   `web/components/shell/RunStatusBadge.tsx:132-137`：

   ```tsx
   if (!canProbe) {   // 游客没有 engine.probe（contracts/permissions.json: guest 无此权限）
     return (
       <Badge tone="accent" icon={...}>
         {copy.auth.engineReady}   // 「引擎已就绪」
       </Badge>
     );
   }
   ```

   游客的 `canProbe=false` → 顶栏直接渲染「引擎已就绪」（`agentMode==='real'` 分支之前已过 `mock`/`unknown` 判断，`RunStatusBadge.tsx:106-130`）。这与 `agentMode="real"` 一致，**顶栏没撒谎**；撒谎的是把「游客没权限」表述成「生成引擎未就绪」的追问面板。

**归因**：`deepAvailable` 这一名称/布尔在生产里实际承载「capabilities 引擎能力 **AND** 账号 `ask.deep` 权限」两个不同语义；对应文案 (`copy.ask.deepUnavailable`) 只为第一种语义写。**Bug A 是前端把两个状态合并后的措辞错配，不是后端能力误报**。后端 `features.askDeep=true` 与顶栏一致。

**旁证（同一缺口的第二处后果）**：`api/app/errors.py:319-323` 里的 `AskDeepUnavailable.message` 也沿用「生成引擎未就绪」同一句；若引擎真不可用而用户点 deep 也会得到 409 的同一句话——但游客连 409 都到不了（`ask.deep` 401 在前，`asks.py:90-93`）。

---

### 3.2 Bug B：`professionalCoverage` 的 `score` / `sectionsPresent` / `missing` 与 `quality.missingSections` 是四套互不相同的口径

**B-1：`score = 1.0` 的来源 —— 块槽位被「解释性 callout」占满也算「覆盖」**

`api/app/services/report_evidence/professional.py:43-56`：

```python
EXPECTED_REQUIRED: dict[str, int] = {
    "thesis": 2, "macro": 1, "news": 2, "fundamentals": 2, "peers": 1,
    "technicals": 4, "valuation": 1, "flows": 2, "outlook": 3,
    "risks": 2, "catalysts": 2, "disclosure": 2,
}
```

`professional.py:444-476` `coverage_payload`：

```python
present[section_id] = len(blocks)                     # 455-456：数的是「块数」，不区分类型
...
blocks_present += min(present.get(section_id, 0), expected)   # 460-461
score = round(blocks_present / expected_total, 4)             # 462
missing = sorted(set(outcome.missing) & set(DEPTH_SECTION_IDS_V2))  # 463
return {
  "sectionsExpected": len(EXPECTED_REQUIRED),
  "sectionsPresent": len([sid for sid in EXPECTED_REQUIRED if present.get(sid)]),  # 466：只数「章存在」
  ...
}
```

线上 NVDA 的 `sections`（实测，`.run/repro-nvda.json`）：

| 章 | blocks | 内容 |
|---|---|---|
| `macro` | 1 | `[callout]`「宏观数据样本不足」——**本章只有一条解释性 callout** |
| `peers` | 1 | `[callout]`「同业可比公司数据不可得」——同上 |
| `flows` | 2 | `[heading, callout]`「该市场（US）不适用资金面跟踪」——**同样没有实质内容** |
| `disclosure` | 9 | heading / metrics / table / callout / table / 3 条软校验 callout / 复现清单 |

`macro`（期望 1 块）有 1 块 callout → `min(1,1)=1` 满分；`peers`（期望 1）同；`flows`（期望 2）有 heading+callout 共 2 块 → 满分；`disclosure` 9 块 ≥ 2 → 满分。12 章 24 槽位全部「占满」→ **`blocksPresent=24`、`score=1.0`**。
而 `missing` 由 `outcome.missing` 得出：`_install_professional_sections`（`professional.py:289-308`）的判缺条件是

```python
if not _replace_blocks(doc, section_id, blocks) or len(blocks) == 1 and blocks[0].get("type") == "callout":
    missing.append(section_id)                     # professional.py:303-304
```

- `macro_blocks.build_macro_section` 不可得时返回 `[missing_callout(...)]`（`macro_blocks.py:128-129`）→ 长度 1 且是 callout → **计入 missing**；
- `peers_blocks.build_peers_section` 不可得时返回 `[missing_callout(...)]`（`peers_blocks.py:120-121`）→ **计入 missing**；
- `flows_blocks.build_flows_section` 不可得时返回 **`[heading(...), missing_callout(...)]` 两个块**（`flows_blocks.py:178-179`）→ `len(blocks)==2`，**条件为假 → flows 不进 missing**（实测 `repro.py` 输出 `False`）。

于是得到线上这组「自相矛盾」：
- `score=1.0` → 前端 `Math.round(score*100)` = **「覆盖 100%」**（`ReportHeader.tsx:190,202`）；
- `sectionsPresent=12` 是「12 个章对象都存在」（`ensure_sections` 保底补了空壳），不是「12 章有内容」；
- `missing=["macro","peers"]` → `title` 渲染成 **「覆盖 12/12 章 · 缺：宏观与市场背景、同业对比与相对估值」**（`ReportHeader.tsx:196-200`）；
- `flows` 这个**同样只含解释性 callout** 的章在 `missing` 里缺席，但 `quality.missingSections` 里却有它（见 B-2）。

**B-2：`quality.missingSections` 是「装配之前」的缺章记录，与装配后的 `professionalCoverage.missing` 无关**

`api/app/services/report_validator.py`：

```python
# normalize_doc（装配之前）
missing = ensure_sections(doc, None if provisional else snapshot)   # :882
...
return doc, repairs, pruned, missing                                 # :919
...
# validate_doc
repaired, repairs, pruned, missing = normalize_doc(...)              # :970-972
...
stage = run_evidence_stage(...)     # 里面才跑 assemble_professional 把 macro/peers/flows/disclosure 装上 # :981-984
...
missing_sections=missing            # :1093 —— 仍是装配前那份
```

`api/app/services/report_evidence/sections.py:48-79` `ensure_sections` 在 `depth_level=2` 时：模型交付的八章文档（`thesis / fundamentals / valuation / risks / catalysts / news / technicals / outlook`）里不存在的 `macro / peers / flows / disclosure` 都在循环的 `if existing is None:` 分支被 `missing.append(section_id)`（`:69-73`，`DEPTH_SECTION_IDS` 只豁免 `news/technicals/outlook`）。实测 `repro.py`：

```text
ensure_sections(level=2) 在装配前记录的 missingSections（线上值）= ['macro', 'peers', 'flows', 'disclosure']
```

之后 `assemble_professional` 把四章都装上了（macro/peers/flows 是解释 callout，disclosure 是完整表），但 `missing` 这个列表**没有回改**，最终作为 `quality.missingSections` 落库。因此：

| 字段 | 线上值 | 实际语义 |
|---|---|---|
| `quality.missingSections` | `["macro","peers","flows","disclosure"]`（4） | **装配前**模型没写的章（八章模板的默认四项，恒如此）+ 核心五章缺失 |
| `professionalCoverage.missing` | `["macro","peers"]`（2） | **装配后**只含「返回 `[callout]` 单块」的降级章；flows 因多一个 heading 漏判，disclosure 永远不算缺 |

这同时解释了 `sectionsPresence` 的 12/12 与 `missing` 非空的并存：`sectionsPresent = len([sid for sid in EXPECTED_REQUIRED if present.get(sid)])`（`professional.py:466`）只判断「章对象是否存在」，而 `missing` 判断「有没有内容」。

**B-3：前端「只读不重算」的纪律反而把矛盾原样放大**
`web/components/report/ReportHeader.tsx:177-180` 注释明确「`score` 的定义是 `blocksPresent/blocksExpected`（后端），前端**不重算**」；于是 `score=1.0` 渲染为「覆盖 100%」，而同组件把 `missing` 放进 `title`，把 `sectionsPresent` 放进同一 title —— 三个数各取一处，矛盾被原样展示。
同一数据的第二个消费者 `web/components/report/SectionStatusDots.tsx:36-45,75-93` 用 `missing` 画黄点（degraded），与头部徽标的「100%」又构成同屏第二对矛盾。`web/lib/types.ts:600-604` 对 `ProfessionalCoverage` 的注释本身就写着「`missing` 与页面上实际降级的章**必须一致**——覆盖度不能撒谎」，而实现没兑现。

---

### 3.3 Bug C：`_ratio` 的百分数/比值单位错配 + 读旧校准键 + 完全不看 `calibrationDepth.available`

**C-1：核心错误——`confidence_parts` 把 0–100 的百分数当 0–1 比值喂给 `_ratio` 并饱和到 1.0**

`api/app/services/report_evidence/exec_summary.py:36-37, 48-53, 56-70`：

```python
CALIBRATION_REF = 0.8            # :37 注释：“80% 区间的名义覆盖率” —— 写成比值（0..1）

def _ratio(value: Any, ref: float) -> float:
    number = _finite(value)
    if number is None or ref <= 0: return 0.0
    return max(0.0, min(1.0, number / ref))        # :53

def confidence_parts(snapshot: dict[str, Any]) -> dict[str, float]:
    facts = quant_facts(snapshot)
    fusion = facts.get("fusion") or {}
    calibration = facts.get("calibration") or {}        # :60 ← 旧键，不是 calibrationDepth
    walkforward = facts.get("walkforward") or {}
    oos = walkforward.get("oosConcatenated") or {}
    coverage = _ratio(fusion.get("coverage"), 1.0)                # :63
    calibration_coverage = _ratio(calibration.get("cover80"), CALIBRATION_REF)   # :64
    stability = _ratio(oos.get("sharpe"), STABILITY_REF)          # :65
```

而生产数据的量纲恰好都是 **百分数**：
- `fusion.coverage`：`api/app/services/quant/fusion.py:234` `"coverage": round(coverage * 100.0, 1)` → NVDA 实测 **`64.0`**（不是 0.64）；
- `calibration.cover80`：`api/app/services/quant/forecast.py:307-311` `cover80 = _pct(...) = round(count/total * 100.0, 1)` → NVDA 实测 **`93.8`**，SONY 实测 **`79.2`**（不是 0.938 / 0.792）。

代入 `_ratio`：`64.0 / 1.0 = 64.0 → min(1.0, 64.0) = 1.0`；`93.8 / 0.8 = 117.25 → min(1.0, …) = 1.0`。
**只要覆盖率 > 1%，就必然饱和成 1.0（→ 100.0%）**。实测（`repro.py`，使用线上同值）：

```text
snapshot 原始值： fusion.coverage=64.0(%), calibration.cover80=93.8(%), calibrationDepth.available=False
confidence_parts = {'coverage': 1.0, 'calibrationCoverage': 1.0, 'backtestStability': 0.29}
compute_confidence = 0.8225
confidence_basis  = 证据覆盖 100.0%、区间校准 100.0%、样本外稳定 29.0%；权重 0.40/0.35/0.25
```

与生产 `execSummary` 的原文逐字一致（`confidence=0.8225`、`confidenceBasis="证据覆盖 100.0%、区间校准 100.0%、样本外稳定 29.0%；权重 0.40/0.35/0.25"`）。`confidence_basis` 的格式化在 `exec_summary.py:83-90`（直接 `parts[...] * 100`，没有再做“是否为百分数”的判断）。
`oos.sharpe` 是唯一的**比值量纲**（0.29 是夏普值，除以 `STABILITY_REF=1.0` 恰好正确），所以「样本外稳定 29.0%」是对的——同一个公式里两个输入单位不同，不是硬编码 100%。

**C-2：校准数据源的二义性——`exec_summary` 读旧 `calibration`，同页「不可得」的文案读新 `calibrationDepth`**

同一份 `quant.facts` 里有两个校准键（`api/app/services/quant/runtime.py:56-57, 176-182` 明确「并列，不覆盖」）：

| 键 | 产出者 | 线上值 |
|---|---|---|
| `facts.calibration`（旧，滚动起点自检） | `forecast.calibrate()`（`forecast.py:293-311`） | `{"status":"ok","h":21,"origins":48,"cover80":93.8,"cover50":60.4}` |
| `facts.calibrationDepth`（新，复盘台账校准） | `calibration.build_calibration()`（`calibration.py:174-235`） | `{"available":False,"reason":"无已到期的复盘记录，暂不给出校准结论","level":"L1","samples":0,"minSamples":8,...}` |

- `exec_summary.py:60` 只读前者，且**连 `status` 是否 `ok` 都不检查**（`forecast.calibrate` 不足样本时 `status="insufficient"`、`cover80=None`，`_ratio(None)` 会返回 0.0——「缺数据时碰巧不高的 0%」而不是「不可得」）；
- 同页两条「校准不可得」的文案读的是后者：
  - `soft_checks.py:66-88` `_calibration_blocks`：`calibration = facts.get("calibrationDepth")`；`if not calibration.get("available")` → 输出「无已到期的复盘记录，暂不给出校准结论（距门槛还差 8 个样本）」；
  - `consistency.py:152-162` `_calibration_facts` 优先 `calibrationDepth`，`_check_confidence` 在 `not calibration.get("available")` 时发 `CONFIDENCE_VS_CALIBRATION` info「置信度未与校准对照（校准数据不可得）」（`consistency.py:165-175`）。

所以同页三段文字分别来自：**头部的 `execSummary`（读旧键 + 饱和的 100%）**、**disclosure 的 `soft_checks`（读新键 + 正确说不可得）**、**一致性审计（读新键 + 正确说未对照）**。**全页面的校准可用性口径有三个来源，没有一个共享的「校准是否可得」判据。**

**C-3：为什么是 100.0% 而不是 93.8% / 79.2%**
即便把单位改对，`calibrationCoverage = min(1.0, 0.938 / 0.8)` 仍是 1.0；SONY 的 `79.2/100 / 0.8 = 0.99` 也是 99%。这里的 `CALIBRATION_REF=0.8` 是「满分参照」（80% 名义区间的实际覆盖达到 80% 即满分），**语义上不是「校准可用性」**。所以只要 `cover80` 存在，它天然容易饱和。C 的关键不是 93.8 vs 100 的数值，而是**在 `calibrationDepth.available=False`（新口径确实不可得）时仍把它算成满分权重 0.35**，这是「不可得被评为满分」。

**C-4：同处附带产出「证据覆盖 100.0%」vs 同页「证据覆盖 64.0%」**
`fusion.coverage=64.0` 被 `_ratio(64.0, 1.0)` 饱和，头部说「证据覆盖 100.0%」，而综合研判块（`outlook_blocks._metrics`）用同一 `fusion.coverage` 渲染「证据覆盖 64.0%」。这是 C-1 单位错配的第二个可见面，同一根因。

---

## 4. 影响面

| 缺陷 | 受影响对象 | 何时触发 | 实际影响 |
|---|---|---|---|
| **A** | 所有**游客**（以及任何没有 `ask.deep` 权限的主体）打开任意报告页并点「追问」 | `/capabilities.agentMode='real'`（正常生产态）且当前主体无 `ask.deep`。**游客每次都会命中**（`contracts/permissions.json:5-12` 无 `ask.deep`） | 用户被告知「生成引擎未就绪」，与顶栏「引擎已就绪」直接冲突；引导用户以为引擎坏了去重试/刷新；「深度分析」按钮禁用且无「登录后可用」的出路提示。同一页面同时存在两个互斥的引擎状态。 |
| **B** | 所有 `depthLevel=2`（12 章机构级）报告，**全部** | 模型按 8 章模板交付、装配引擎补齐四章（线上 NVDA / SONY 实测全部命中） | 覆盖度徽标（「覆盖 100%」）对**所有**缺章报告都在宣布 100%；悬停 title 却列出缺章；`professionalCoverage.missing`（2）与 `quality.missingSections`（4）可被 API 消费者/审计/导出同时读到并各取一方；`degradeReasons` 的 `missing_sections` 也由这份装配前的 `missing` 触发（`report_validator.py:771-772`），导致每份 12 章报告都被判「缺章」（与「100% 覆盖」形成第三层矛盾）。同页还有「证据覆盖 64.0%」的第三个数。 |
| **C** | 所有 generated 含量化包的机构级报告（线上 NVDA v16、SONY v1 均命中）；HTML/Markdown 导出同样读 `confidenceBasis`（`exporter.py:278, 733`） | `facts.calibration.cover80` 存在且 `calibrationDepth.available=false`（**当前生产全部如此**：无到期复盘记录，`calibration.py:201`） | 置信度被系统性高估：NVDA `0.8225`（头部「82% 高」）——按真实量纲与不可得置 0 重算应为 `0.4*0.64 + 0.35*0 + 0.25*0.29 = 0.3285`（「33% 低」）；SONY `0.94`（「高」）应为 `0.4*(100% 若 coverage 满) + 0 + 0.25*0.76 ≈ 0.59`（「中」）。读数不只「不好看」，它把「校准不可得」按满分计入 0.35 权重，且 `confidenceBasis` 被导出、被 `title`/`aria-description` 读屏播报（`ConfidenceMeter.tsx:53,60-62`），与同页「校准数据不可得」并排可见。 |
| **共同** | 报告可信度与「数据口径」承诺 | 同一页面 | 产品卖点是「每条结论可核对」；同一份报告同时出现 3 组互斥数字（引擎可用性、覆盖率、校准可用性），任何一条被截图外传都会直接击穿可信度。 |

---

## 5. 候选修法（对比）

> 按本节点约束：本节只给方案，**不写修复代码**；改动面/风险/工作量用于后续实施节点排期。三处缺陷相互独立，可分别落地。

### 5.1 Bug A —— 拆开「引擎能力」与「账号权限」，各自说人话

| # | 做法 | 涉及文件（估算） | 不变量/风险 | 工作量 |
|---|---|---|---|---|
| **A-1**（推荐） | 保留 `caps.features.askDeep` 为**引擎能力**（后端语义不变），前端不再把它和 `canDeepAsk` 相与后丢掉原因：`WorkspaceClient` 传递 `deepAvailable = caps.features.askDeep === true` 与 `deepEligible = canDeepAsk` 两个值（或 `deepUnavailableReason: 'engine' \| 'account'`）；`AskPanel`/`AskComposer` 按原因选择文案：引擎 → 现有 `copy.ask.deepUnavailable`；账号 → 新增 `copy.ask.deepGuest`（如「登录后可用的深度分析会调用模型并消耗每日额度；游客可用「引用检索」」）；游客的「深度分析」按钮可改为触发登录弹窗（`openAuth`）而不是禁用。顶栏不动。 | `WorkspaceClient.tsx`、`AppShell.tsx`、`ReportPanel.tsx`、`ReportAssistant.tsx`、`AskPanel.tsx`、`AskComposer.tsx`、`lib/copy.ts`、`lib/auth` 已有 `openAuth`、对应测试 | 低：纯前端与文案；不动 wire；不改后端能力判定。**需要沿 props 链（AppShell→ReportPanel→ReportAssistant→AskPanel）多传一个字段**，链路长但每处 1 行；现有 `permission-trimming` / `ask-panel` 测试需同步 | 2–4 h |
| **A-2** | 后端在 `/capabilities` 增加一个**按主体**的字段（例如 `features.askDeepForMe` 或 `ask` 下 `deep: { engine: bool, account: bool }`），前端单一数据源。 | `schemas/capabilities.py`、`routers/capabilities.py`、`lib/types.ts`、前端同上 | 中：改 wire 契约须同步 `web/lib/types.ts` 镜像与契约测试（`test_contract_permissions.py` 等）；老客户端不受影响 | 0.5–1 d |
| A-3 | 只改 `copy.ask.deepUnavailable` 文案为中性句（「当前账号不可用深度追问」） | `lib/copy.ts:494`、`errors.py:323` | 极低；但会把**引擎真不可用**时的诊断线索一并抹糊（原句能告诉用户是引擎原因），而且 A 的验收要求「状态徽标与面板可用性口径一致」仍不满足（顶栏说已就绪，面板仍说不可用）。**不推荐** | 15 min |

### 5.2 Bug B —— 统一「覆盖度」的单一判据与两处 missing

| # | 做法 | 涉及文件（估算） | 不变量/风险 | 工作量 |
|---|---|---|---|---|
| **B-1**（推荐） | ①**统一 missing 真源**：`depthLevel==2` 时以「装配后**有实质块**的章」为唯一判据——把 `_install_professional_sections` 的判缺条件从 `len(blocks)==1 and blocks[0].type=='callout'` 改为辅助函数 `_has_substantive_blocks(blocks)`（heading 不算实质块；只有 heading + callout / 只有 callout ⇒ 判缺），使 `flows` 也进入 `missing`；②`coverage_payload` 的 `score` / `sectionsPresent` 改为按**章节内容**而不是槽位存在计：`sectionsPresent` = 不在 `missing` 的章数；`score` 保持「块覆盖」定义但**把 `missing` 章的 blocksPresent 明确视为缺**（或把 score 重定义为 `1 - len(missing)/sectionsExpected`，并在 schema/前端文档同步）；③`quality.missingSections` 不再用装配前的 `ensure_sections` 结果，而是在装配后合成：`核心五章缺失（ensure_sections 中 CORE_SECTION_IDS） ∪ professionalCoverage.missing`（disclosure 因永不降级自然排除）；④前端 `CoverageBadge` 的可见文本与 `title` 同源（若 `percent>=100` 但 `missing` 非空，显示 `覆盖 ${sectionsPresent}/${sectionsExpected} 章` 或 `覆盖 100% · 2 章降级`，不再单说 100%）。 | `professional.py`、`report_validator.py`（`normalize_doc` 返回的 `missing` 语义、`validate_doc:1093`）、`ReportHeader.tsx`、`SectionStatusDots.tsx`、`lib/types.ts`（注释口径）、`api/tests/test_report_professional_sections.py`、`web/tests/grouped-outline.test.tsx` 等 | **中**：`_degrade_reasons` 的 `missing_sections` 与 `quality.missingSections` / `status` 判定都吃 `ensure_sections` 的 `missing`（`report_validator.py:771-772, 1063`）——一改会改变历史「degraded」判定，需要先确认「12 章报告的 status 是否应因 pro 章降级而 degraded」。`score` 定义变更会影响 `digest` / 导出 / 既有快照（**不回填历史**，仅新报告生效）。**这是本轮改动面最大的一处，但也是唯一能同时满足「徽标文本/title/JSON 三处一致」「两处 missing 口径统一」两条验收的方案。** | 1–2 d |
| **B-2** | 小步：只做「后端使 `score` 与 `missing` 自洽」这一半——`coverage_payload` 里对 `missing` 章把 `blocks_present` 扣掉（`blocks_present -= min(present.get(sid, 0), EXPECTED_REQUIRED[sid])`），并在 `sectionsPresent` 上排除 missing 章；`ReportHeader` 可见文本改成 `覆盖 ${sectionsPresent}/${sectionsExpected} 章`；`missingSections` 以 `professionalCoverage.missing` 为准（或前端不再展示 `missingSections`）。不动 `ensure_sections` 的核心语义。 | `professional.py`、`ReportHeader.tsx`、`report_validator.py`（只改 `quality.missingSections` 取值点） | 低–中：`score` 从 1.0 变 0.83（(24-2)/24）或按章数 10/12；`degradeReasons` 的 `missing_sections` 仍在（因为 `ensure_sections` 的 missing 还含四章）→「缺章」成因与 score 不一致的问题**只修一半**；但可以让本页三处（徽标、title、JSON）一致 | 0.5 d |
| B-3 | 只改前端：`CoverageBadge` 在 `missing.length>0` 时不显示 `score` 百分比，改显示 `sectionsPresent - missing.length / sectionsExpected` 与「降级 N 章」 | `ReportHeader.tsx` | 极低；但违反「前端不重算」注释与「接口两处 missing 口径统一」验收（API 仍返回 2 vs 4）。**只能作为止血，不算修复** | 1 h |

### 5.3 Bug C —— 修正量纲 + 校准可用性单一判据

| # | 做法 | 涉及文件（估算） | 不变量/风险 | 工作量 |
|---|---|---|---|---|
| **C-1**（推荐） | ①`confidence_parts()` 明确量纲：`coverage = _ratio(fusion.coverage / 100.0, 1.0)`、`cover80` 先 `/100.0` 再除 `CALIBRATION_REF`（或把 `CALIBRATION_REF` 改 80 并改注释），`sharpe` 保持原样；②校准**可用性**以 `calibrationDepth` 为准（`facts.get('calibrationDepth')` 为 dict 时为唯一判据；`not available` ⇒ `calibrationCoverage = 0.0` 并在文案里写「不可得（不计分）」而不是 `0.0%` 或 `100.0%`）；③`confidence_basis()` 对不可得项输出「区间校准 不可得（未计分）」，其余照旧；④可选但建议：`evidence` 的文案「证据覆盖」与 `fusion.coverage` 64.0% 对齐（修 C-1 的量纲后自然一致：`64.0 → 64.0%`）；⑤同步把 `confidence` 计算与 `confidenceBasis` 的测试补齐（当前全仓 **没有任何** `confidence_parts` / `confidence_basis` 的单测——见 §6 的验证结果）。 | `exec_summary.py`（仅此一处实现）＋新增 `api/tests/test_exec_summary_confidence.py`；导出侧读同一字段无需改 | **低–中**：`confidence` 数值会**显著下降**（NVDA 82%→33%，SONY 94%→59% 量级），已落库的 `execSummary` 不会回填（新报告生效）。需要产品确认：降为 0 的 0.35 权重是否该**按剩余两项归一化**（0.4/0.25 → 0.615/0.385）而不是保持 0（保持 0 更保守、更可解释：缺一项就是低置信）。`web/tests/exec-summary.test.tsx` 只测渲染形状，不受数值影响 | 3–6 h |
| C-2 | 只修单位（`/100`），**仍读旧 `calibration`**、仍忽略 `calibrationDepth.available` | `exec_summary.py:63-64` | 低；但 `cover80=93.8` 仍得到 `min(1, 0.938/0.8)=1.0` →**仍显示 100.0%**，且与同页「校准不可得」继续矛盾——**验收不过**。**不推荐单独用** | 30 min |
| C-3 | 改文案降级：在 `confidence_basis()` 前检查 `calibrationDepth.available`，不可得时把该段替换为「区间校准 不可得」，但公式与权重照旧（仍默认满分 0.35） | `exec_summary.py:83-90` | 极低；文字不再互相打脸，但**置信度 0.8225 仍建立在不可得的校准满分上**，是「文案诚实、数字不诚实」——读者按 82% 决策仍被误导。**不推荐** | 30 min |

---

## 6. 推荐修复（按缺陷，给实施节点）

### 6.1 推荐组合：**A-1 + B-1 + C-1**

**Bug A → A-1（拆两个原因，保留引擎能力与账号权限各自的事实）**
理由：
- 后端判定（`ask_deep_available()`）与权限（`contracts/permissions.json`）本身都正确，服务的 401 也是对的；错在前端的 `deepAvailable = engine && canDeepAsk` 把两种原因压成一个布尔并共用一句「生成引擎未就绪」。修法必须**保留引擎可用的事实**（顶栏「引擎已就绪」没错），只把面板的原因改成真实的那一个：
  - 引擎侧原因（`caps.features.askDeep !== true`）→ 现有 `copy.ask.deepUnavailable`（原文合法）；
  - 账号原因（`!canDeepAsk`）→ 新文案「登录后可使用深度分析（会调用 AI 并消耗每日额度）；游客可用「引用检索」」，并把游客的「深度分析」禁用换成「登录」入口（`openAuth` 已在 `WorkspaceClient.tsx:187`）。
- 满足验收：「顶栏徽标与追问面板的可用性口径一致，同一页面不得同时出现『引擎已就绪』与『生成引擎未就绪』」——当引擎 real 且账号无权限时，面板不再出现「生成引擎未就绪」，顶栏继续如实显示「引擎已就绪」。
- 不选 A-2：wire 契约变更代价大、与 A 的收益不成比例；A-3 不满足验收且抹掉诊断。

**Bug B → B-1（装配后单一真源）**
理由：
- 三条验收要求汇总为一句话：**同一个「覆盖」判据产出可见文本、title 与 JSON，且两处 missing 是同一个集合**。B-2/B-3 都只修其中一段（B-2 后 `degradeReasons` 仍由装配前 missing 触发；B-3 违反「前端不重算」且 API 仍自相矛盾）。
- 推荐具体口径：
  1. `_install_professional_sections` 的判缺：块列表中去掉 `heading` 后，若为空或仅剩 `callout`（tone=info 的 `missing_callout`）⇒ 该章进 `missing`（`flows` 从「漏判」变「判缺」）；
  2. `coverage_payload`：`sectionsPresent` = `len(EXPECTED_REQUIRED) - len(missing)`（不再数「章对象是否存在」）；`score` 分母不变，但 **`missing` 章的已占槽位不计入 `blocksPresent`**（缺章不靠解释 callout 拿满分）；`score` 与 `missing` 同源 → 「覆盖 100%」只会在 `missing==[]` 时出现；
  3. `quality.missingSections`（供 API/导出/降级成因）在装配后由 `professionalCoverage.missing` ∪ 核心五章缺失合成（装配成功补上的 pro 章不再算缺，`disclosure` 因从不降级不会出现）；`ensure_sections` 仍保留「补空壳」职责，但那段 `missing` 不再直接落 `missingSections`（`report_validator.py:882 -> 1093` 改为传递/重算，且决定是否继续触发 `missing_sections` 降级码需要一轮产品裁定，已在风险里列出）；
  4. `ReportHeader.tsx::CoverageBadge` 的可见文本与 `title` 取同一组数：`覆盖 ${sectionsPresent}/${sectionsExpected} 章`（若坚持百分比：`覆盖 ${percent}%` 仅在 `missing.length===0` 时出现，否则 `.warn` 色调并附「降级 N 章」）。
- 风险披露：`score` / `sectionsPresent` 的语义变化只影响新生成的报告（历史报告按「不回填」纪律不动）；需要同步改的单测：`api/tests/test_report_professional_sections.py`（`test_coverage_score_reflects_missing_sections` / `test_coverage_is_perfect_on_a_full_document`）、`web/tests/grouped-outline.test.tsx`。

**Bug C → C-1（量纲修正 + 以 `calibrationDepth.available` 为唯一校准可用性判据 + 不可得即不计分）**
理由：
- 只改单位（C-2）后 `cover80=93.8` 仍饱和到 100%，且与「校准不可得」文案继续同页冲突，**不能通过验收**「校准数据不可得时，置信度分解不得声称区间校准 100.0%；全页面的校准可用性口径只有一个」。
- 只改文案（C-3）让文字诚实但数字仍高估，是妥协而非修复。
- 推荐具体口径：
  1. `confidence_parts`：`coverage = _ratio(percent_to_ratio(fusion.get("coverage")), 1.0)`（把 `fusion.coverage` 的百分数 /100；或改 `fusion.py` 的 wire 暴露为比值——优先前端/消费侧修，避免历史 `quality` 形状变化）；`calibrationCoverage` 先取 `calibrationDepth`：`available is not True ⇒ 0.0`，`available` 时以其 `intervals` 中的名义 80% 层实际覆盖率（`level==80` 的 `actual/100`）或回退旧 `cover80/100` 计算；
  2. `confidence_basis`：不可得项输出「区间校准 不可得（未计分）」，可得分项仍以百分比显示；权重串保留 `0.40/0.35/0.25`；
  3. 一处「校准是否可得」判据：抽 `calibration_available(facts)` 供 `exec_summary` / `soft_checks` / `consistency` 三处共用（现在三处各读各的），从结构上关掉「口径只改了一处」的复发；
  4. 是否把不可得的 0.35 权重归一化到剩余两项：**建议不归一化（保持 0）**，因为「缺一项就得低分」与 `_ratio` 的「缺值 ⇒ 0（不猜，缺值就是不自信）」注释一致，且不需要新的分数标尺；归一化方案备选（会更激进地提高低覆盖报告）。
- 验收：生成一份 `calibrationDepth.available=false` 的测试快照，`confidence_basis` 不得出现「区间校准 100.0%」，且 aria-label / 导出 / disclosure 三处对校准的说法一致。

### 6.2 本轮验证结果（证据汇总，非修复后验证）

- `repro.py` 本地运行通过（见 §2.1 实际输出），三处症状各有一段独立输出。
- 生产只读实测：NVDA v16 与 SONY v1 的 `professionalCoverage`、`missingSections`、`execSummary.confidenceBasis`、`disclosure` 两条校准 callout 均与缺陷报告一致（§2.2 表）。
- 已确认测试盲区：全仓 `api/tests` 中 **无** `confidence_parts` / `confidence_basis` 的单测（grep 0 命中），也无覆盖「缺章时 score/sectionsPresent 与 missing 一致」的端到端断言；`web/tests` 只测渲染形状。建议实施节点按 CLAUDE.md「修 bug 必须先写能稳定复现该 bug 的测试」先补三组测试。

---

## 7. 附：关键代码引用索引

| 主题 | 位置 | 说明 |
|---|---|---|
| 顶栏「引擎已就绪」 | `web/components/shell/RunStatusBadge.tsx:132-137` | `!canProbe` 且 agentMode=real → 渲染 `copy.auth.engineReady` |
| 追问面板「生成引擎未就绪」 | `web/components/ask/AskPanel.tsx:167-170`；`web/components/ask/AskComposer.tsx:133-137` | 只看 `deepAvailable` 布尔 |
| 文案 | `web/lib/copy.ts:494`（`deepUnavailable`）、`:739`（`engineReady`） | — |
| 合成布尔 | `web/components/shell/WorkspaceClient.tsx:193, 820-822`；`AppShell.tsx:486`；`ReportPanel.tsx:511` | `askDeep = caps.features.askDeep === true && canDeepAsk` |
| 引擎侧能力判定 | `api/app/services/ask_service.py:566-574`；`api/app/routers/capabilities.py:247` | 只算引擎，不含权限 |
| 权限真源 | `contracts/permissions.json:5-12, 16` | `guest` 无 `ask.deep`；`user` 有 |
| 覆盖度徽标 | `web/components/report/ReportHeader.tsx:184-205` | `percent` 取 `score`；`title` 取 `sectionsPresent` + `missing` |
| 12 章期望块数 | `api/app/services/report_evidence/professional.py:43-56` | `EXPECTED_REQUIRED` |
| 覆盖度数据源 | `api/app/services/report_evidence/professional.py:444-476` | `present = len(blocks)`；`score = blocks_present/expected_total`；`missing = outcome.missing ∩ DEPTH_SECTION_IDS_V2` |
| 判缺条件 | `professional.py:303-304` | 仅 `len(blocks)==1 && callout` → 漏掉 `flows`（heading+callout） |
| flows 不可得块 | `api/app/services/report_evidence/flows_blocks.py:178-179` | `[heading, missing_callout]` |
| macro/peers 不可得块 | `macro_blocks.py:128-129`；`peers_blocks.py:120-121` | `[missing_callout]`（单块） |
| `ensure_sections` | `api/app/services/report_evidence/sections.py:48-79`（`:71-73`） | level 2 时缺的 v2 新章也进 `missing` |
| 装配前 missing 落库 | `api/app/services/report_validator.py:882, 970-984, 1093` | `ensure_sections` 在 `run_evidence_stage` 之前；`missing_sections=missing` |
| 降级成因 | `report_validator.py:766-776`（`_shape_reasons`） | `missing` 非空 → `missing_sections` |
| `confidence_parts` | `api/app/services/report_evidence/exec_summary.py:48-70`（`:60, :63, :64`） | `_ratio(fusion.coverage, 1.0)`、`_ratio(calibration.cover80, 0.8)` |
| `confidence_basis` | `exec_summary.py:83-90` | 直接 `parts*100` |
| `fusion.coverage` 是百分数 | `api/app/services/quant/fusion.py:234` | `round(coverage * 100.0, 1)` |
| `calibration.cover80` 是百分数 | `api/app/services/quant/forecast.py:141-142, 306-311` | `_pct(count,total)` → 0–100 |
| 新校准键 `calibrationDepth` | `api/app/services/quant/calibration.py:165-171, 174-235`（`:201`） | `available=False` + `reason`「无已到期的复盘记录，暂不给出校准结论」 |
| 校准不可得文案（正文） | `api/app/services/report_evidence/soft_checks.py:66-88` | 读 `calibrationDepth` |
| 置信度未与校准对照 | `api/app/services/report_evidence/consistency.py:152-175` | 读 `calibrationDepth` 优先 |
| 前端置信度环 aria-label | `web/components/report/ConfidenceMeter.tsx:45-63`（`:53`） | `置信度 {percent}%（{label}）：{basis}` |
| 导出同样携带 basis | `api/app/services/exporter.py:278, 733` | HTML / Markdown 都写 `confidenceBasis` |
| 类型与注释自述 | `web/lib/types.ts:600-604`；`api/app/schemas/report.py:495-508` | 「`missing` 与页面降级必须一致——覆盖度不能撒谎」 |

---

## 8. 交付物与共享黑板

- 本节点产出：
  - `docs/diagnoses/report-metrics-inconsistent/analysis.md`（本文）
  - `docs/diagnoses/report-metrics-inconsistent/repro.py`（本地只读复现脚本）
- 共享黑板 `plan / current`（已写入，version 85）：
  - `path="docs/diagnoses/report-metrics-inconsistent"`
  - `slug="report-metrics-inconsistent"`
  - `doc="analysis.md"`
  - `deliverable="docs/diagnoses/report-metrics-inconsistent/analysis.md"`
- 本节点**未写任何修复代码**（按任务约束），未执行 `git commit`。
- 生产取证临时文件（只读拷贝，位于 `.run/`，不影响仓库）：`.run/repro-nvda.json`、`.run/repro-sony.json`、`.run/repro-nvda.html`。
- 复审新增取证（评审节点，2026-12-15）：`.run/review-latest-nvda.json`、`.run/review-latest-sony.json`（见 §9）。

---

## 9. 评审补充证据（复审节点，2026-12-15）

> 本节是评审节点对根因链与候选修法的复核记录：只补证据、反例与订正，**不改任何代码**。

### 9.1 最新版生产复测（缺陷不是历史遗留——最新版仍复现）

只读 GET `/api/v1/instruments/US:NVDA/reports/latest` 与 `US:SONY/reports/latest`（2026-12-15）：

| 观察 | NVDA **v20**（`d2f39406121d4c6a82c34ae372481a2d`，2026-12-11 生成） | SONY **v2**（`26453f0ea4a34acebf3e7f7ca5b4e776`，2026-12-08 生成） |
|---|---|---|
| `status` / `degradeReasons` | `degraded` / `["grounding_below_threshold","missing_sections"]` | `degraded` / `["grounding_below_threshold","missing_sections"]` |
| `quality.professionalCoverage` | `{"sectionsExpected":12,"sectionsPresent":12,"missing":["macro","peers"],"blocksExpected":24,"blocksPresent":24,"score":1.0}` | 完全一致 |
| `quality.missingSections` | `["macro","peers","flows","disclosure"]` | 完全一致 |
| `execSummary.confidence` / `confidenceBasis` | `0.82` / `证据覆盖 100.0%、区间校准 100.0%、样本外稳定 28.0%；权重 0.40/0.35/0.25` | `0.93` / `…区间校准 100.0%、样本外稳定 72.0%…` |
| 文档里 macro / peers / flows 块型 | `[callout]` / `[callout]` / `[heading, callout]` | 同形 |
| `quant.composite.coverage` | `64.0` | `64.0` |
| `quant.forecast.calibration.cover80`（旧键） | `85.4` | `75.0` |
| disclosure 校准 callout | 「预测校准：无已到期的复盘记录,暂不给出校准结论（距门槛还差 8 个样本）」+「跨章一致性告警：置信度未与校准对照(校准数据不可得)」 | 同左 |

结论：
- §2.2 的「当前生产全部如此」成立，且**缺陷报告 DOM 里的「置信度 82%（高）…样本外稳定 28.0%」正是最新版 v20 的数值**（v16 是 `0.8225 / 29.0%`，两者都复现同一根因）。§1.3 把 v16 JSON 的 29.0% 与缺陷报告的 28.0% 并排引用，属**版本漂移**，不影响根因。
- `confidence=0.82` 可由公式反算自证：`0.4*1.0 + 0.35*1.0 + 0.25*0.28 = 0.82`（v20）；SONY `0.4+0.35+0.25*0.72 = 0.93`（v2）。即置信度分解确实执行了 §3.3 引用的 `exec_summary.py:63-64`。

### 9.2 新增边界缺陷：`exec_summary._finite` 不拒绝 NaN / ±inf，NaN 同样饱和成 100%

`exec_summary.py:42-46` 的 `_finite` **没有** `math.isfinite` 判断（对比 `common.py:112-115` 的 `_finite` 有）：

```python
def _finite(value: Any) -> float | None:      # exec_summary.py:42-46
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)                        # ← NaN / inf 原样返回
```

实测（本地只读）：

```text
exec_summary._finite(float('nan')) → nan
exec_summary._ratio(nan, 1.0)：max(0.0, min(1.0, nan)) → 1.0   （Python: min(1.0, nan)==1.0）
confidence_parts({fusion.coverage: nan, calibration.cover80: nan, walkforward 0.29})
  → {'coverage': 1.0, 'calibrationCoverage': 1.0, 'backtestStability': 0.29}
compute_confidence({'coverage': nan, ...}) → 1.0
```

生产快照在 `quant/runtime.py:68-76` 有 `_scrub` 会把 NaN 收敛为 `None`，**所以这是函数级（纯函数契约）边界而不是当前生产入口**；但 `confidence_parts` / `compute_confidence` 是对外导出的纯函数，候选修法 C-1 还要改 `_ratio` 的调用单位——若不在同一补丁里把 `_finite` 补成 `math.isfinite` 判断，任何绕过 `_scrub` 的调用方（测试、人工重算、未来新装配路径）仍会把 NaN 判成「满分 100%」。**C-1 的必做项里必须加上：`exec_summary._finite` 补 `math.isfinite` 检查（一行）。**

### 9.3 反例：`calibrationDepth.intervals` 没有 80% 层，C-1 的 `level==80` 分支恒为空

`api/app/services/quant/calibration.py:40-43`：

```python
COVERAGE_LAYERS = (
    ("p25", "p75", 50.0, "P25 至 P75"),
    ("p5", "p95", 90.0, "P5 至 P95"),
)
```

本地只读打印 `[row[2] for row in COVERAGE_LAYERS]` → `[50.0, 90.0]`，注释（`:38-39`）明确写着「台账层面能诚实声称的层只有 50% 与 90%；80%/95% 属于 `forecast.py` 的滚动自检」。

因此 §6.1 对 C-1 写的「`available` 时以其 `intervals` 中的名义 80% 层实际覆盖率（`level==80` 的 `actual/100`）」**一旦兑现就会永远取到 `None`**，与"缺值 ⇒ 0"的语义叠加后，校准从「假 100%」翻转成「永远 0%」——是新的回归。**修订**：`calibrationDepth` 只作**可用性闸门**；`available is not True` ⇒ 0 且文案「不可得（未计分）」；`available is True` 时用 `intervals` 中 `level==90` 的实际覆盖率（`actual/90` 归一）或回退旧 `cover80/100/0.8`，且该映射要写单测钉住（当前生产走不到 `available=True` 分支，更该测）。

### 9.4 反例：`coverage_payload.score` 的「硬性块」与 `pro_rules.REQUIRED_BLOCKS` 不是一回事

- `professional.py:447` 的 docstring 写「`score = 实际硬性块 / 期望硬性块`」，但 `:455-461` 数的是**任意块**（含 `paragraph` / `heading`）。
- 实测最新版 NVDA v20 文档：`pro_rules.missing_required_blocks(doc, 2)` → **`['fundamentals','risks','catalysts']`**（v16 同样结果）；这三章只有 `paragraph/chart/paragraph`、`paragraph/bullets`，按 `pro_rules.py:17-30` 的硬性块表确实不达标。同时 `professionalCoverage.score` 仍是 `1.0`。
- 这说明两件事：
  1. 「覆盖 100%」的根因除了「callout 占槽位」，还有「`paragraph` 也被算作块」这一层——`score` 的 docstring 与实现本身就不一致（`score = blocksPresent/blocksExpected` 的 AC-PR-41 定义按块数，而硬性块校验另在 `pro_rules`，两层从未对齐）。
  2. 这是**与三条验收无直接关系**的相邻口径裂缝：本次修复**不要**把 `pro_rules` 的硬性块表并进 `coverage_payload`（会放大改动面、改变 `professional_problems` 行为）；只把它作为已知遗留记入风险，留给后续独立的「覆盖度口径」任务。

### 9.5 口径细节：`coverage_payload.missing` 过滤 `DEPTH_SECTION_IDS_V2`，`thesis` 不在其中

`professional.py:463` 是 `sorted(set(outcome.missing) & set(DEPTH_SECTION_IDS_V2))`，而 `outcome.missing` 还会在 `thesis` 缺 `execSummary/metrics` 时含 `"thesis"`（`professional.py:341-349`），但它被过滤掉，不进 `professionalCoverage.missing`。因此**统一 `quality.missingSections` 时若只取 `core 缺失（ensure_sections）∪ professionalCoverage.missing`**，`thesis` 缺卡的信号会两边都不出现；实现时必须明确：
- 最小口径：`quality.missingSections = sorted( core_section_ids ∩ ensure_sections 前置 missing ∪ professionalCoverage.missing )`（`thesis` 缺卡保持现状不在两处出现，不新增回归）；
- 若要收口 `thesis` 缺卡，则需同步 `professionalCoverage.missing` 与 `test_coverage_score_reflects_missing_sections`（它断言 `set(coverage["missing"]) == set(outcome.missing) & set(DEPTH_SECTION_IDS_V2)`）——**不建议本轮做**。

### 9.6 数值订正（SONY 不受影响）

§4 写「SONY 0.94 应为 0.4*(100% 若 coverage 满)+0+0.25*0.76 ≈ 0.59（中）」——SONY 最新版 v2 的 `composite.coverage` 同样是 **64.0**，不是满覆盖；按真实量纲订正为 `0.4*0.64 + 0 + 0.25*0.72 = 0.436`（仍为「中」）。v20 NVDA 订正为 `0.4*0.64 + 0 + 0.25*0.28 = 0.326`（「低」）。结论（大幅高估、跨档）不变。

### 9.7 测试盲区复核（与 §6.2 一致，补精确清单）

- `api/tests` 225 个 `.py` 文件：**0 个**包含 `confidence_parts` / `confidence_basis` / `compute_confidence`（grep 实跑）。
- `web/tests` 156 个 ts/tsx：**0 个**断言 `deepUnavailable` / 「生成引擎未就绪」/ `CoverageBadge` / 「覆盖 100」（grep 实跑）；`web/tests/exec-summary.test.tsx` 只用自造 basis 字符串测渲染形状，不受数值变化影响。
- `api/tests/test_report_professional_sections.py` 的 `test_coverage_is_perfect_on_a_full_document` 用 `paragraph` 填满每章并断言 `score==1.0`——即按 §9.4 的语义，**这个测试本身把「paragraph 也算硬性块」钉死了**；B-1 若只排除 `missing` 章的块（保留 paragraph 计分），该测试仍绿，不需要改它。

---

## 评审结论

**最终推荐修复：A-1′ + B-1′ + C-1′（对 §6.1 推荐组合的修订版）。三个根因诊断全部成立，证据链经复核可用；但三处推荐修法各有一处必须修订的边界，否则会带进新回归。**

### 逐项评审意见

#### Bug A —— 根因成立，修法 A-1 方向正确，需补一个边界后采纳

- **证据核实**：`WorkspaceClient.tsx:193,820-822`（`askDeep = caps.features.askDeep === true && canDeepAsk`）、`AppShell.tsx:486`、`ReportPanel.tsx:511`、`ReportAssistant.tsx:22,67`、`AskPanel.tsx:48-51,167-170`、`AskComposer.tsx:133-137`、`RunStatusBadge.tsx:132-137` 均逐行核实；2026-12-15 复测 `/api/v1/capabilities` 游客响应仍是 `agentMode:"real"`、`features.askDeep:true`、`redacted:true`。**整条链在游客路径上确实被执行**。
- **A-1 的边界（评审补充，必做）**：`AskPanel` 把 `deepAvailable` 同时喂给 `useAskConversation`（`AskPanel.tsx:48-51` → `useAskConversation.ts:256,329`）与 `useAskStream`（`useAskStream.ts:540,619,739`），该布尔是**提交闸门**（不是文案开关）。如果照 A-1 字面把 `deepAvailable` 改成「仅引擎能力」而把权限另传一个字段，游客会变成可以选「深度分析」并被服务端 401。**修订为**：
  1. 把「生效闸门」保持为 `deepEffective = engineReady && deepEligible`，原样传给 `useAskConversation` / `useAskStream` / `AskModePicker.disabled` / `AskComposer`；行为零变化。
  2. 仅在 `AskPanel`/`AskComposer` 的**文案选择**处按原因分支：新增可选 prop `deepBlockedReason?: 'engine' | 'account'`（缺省 `'engine'` 保持向后兼容）：`'engine'` ⇒ 现有 `copy.ask.deepUnavailable`；`'account'` ⇒ 新 `copy.ask.deepGuest`（如「登录后可进行深度分析（会调用 AI 并消耗每日额度）；游客可用「引用检索」，它直接检索本报告原文」）。`WorkspaceClient` 由 `caps.features.askDeep` 与 `canDeepAsk` 派生该 reason（`!engine ? 'engine' : !canDeepAsk ? 'account' : undefined`），沿 `features` → `AppShell` → `ReportPanel` → `ReportAssistant` → `AskPanel` 各加 1 个可选字段。
  3. 「游客按钮改为触发登录弹窗（`openAuth`）」属于**额外 UI 改动**，非最小修复，建议作为后续小任务，不并入本轮（验收只要求口径一致，不禁用按钮的替代交互不是必要条件）。
  4. 其他模式自洽性检查：`agentMode='unknown'` 时顶栏显示「引擎状态检测中」、面板「未就绪」，不构成「已就绪 vs 未就绪」矛盾；`mock` 同理。无需处理。
- **不采纳 A-2 / A-3**：理由同 §5.1（wire 契约成本；A-3 抹掉引擎真故障的诊断且不满足验收）。

#### Bug B —— 根因成立（比原文更强），修法 B-1 需补 `flows` 判据细则与 `missingSections` 合成顺序后采纳

- **证据核实**：`professional.py:303-304`（判缺条件）、`flows_blocks.py:178-179`（heading+callout）、`macro_blocks.py:128-129` / `peers_blocks.py:120-121`（单 callout）、`professional.py:444-476`（`present = len(blocks)`、`score`、`sectionsPresent`、`missing` 过滤）、`sections.py:48-79`（`ensure_sections` 装配前 missing）、`report_validator.py:882,970,981,990,1093`（装配前 missing 直接落 `missing_sections`）；最新版 v20/v2 复测数值一致（§9.1）。
- **`flows` 判据**：原条件 `len(blocks)==1 and blocks[0].type=='callout'` 漏掉 `heading+callout`，与 §9.4 的实测一致。修订为辅助函数：**去掉 `heading` 后，若为空或仅剩 `callout` ⇒ 判缺**（`non_heading = [b for b in blocks if b.get("type") != "heading"]; degraded = not non_heading or (len(non_heading)==1 and non_heading[0].get("type")=="callout")`）。该谓词也覆盖 `macro`/`peers` 现有分支，语义不扩大（`macro` 可得时是 `heading+metrics+…`，不含此判定）。
- **`score` / `sectionsPresent`**：先算 `missing`（`DEPTH_SECTION_IDS_V2` 交集保持现状），再：
  - `sectionsPresent = len([sid for sid in EXPECTED_REQUIRED if sid not in missing])`（NVDA 线上 9）；
  - `blocks_present = sum(min(present.get(sid,0), expected) for sid, expected in EXPECTED_REQUIRED.items() if sid not in missing)`（缺章已占槽位不计分，NVDA 线上 `24-1-1-2=20`），`score = round(20/24, 4) = 0.8333`；
  - 这样「`missing` 非空 ⇒ `score < 1`」成为**结构性保证**，`覆盖 100%` 只在 `missing==[]` 出现（满足验收）；且 `test_coverage_is_perfect_on_a_full_document`（missing=[]）与 `test_coverage_caps_each_section_at_its_expected_count` 仍绿（§9.7）。
- **`quality.missingSections` 统一**：在 `validate_doc` 里 `coverage = professional_coverage_payload(...)` 之后合成
  `final_missing = sorted(core_pre_missing ∪ coverage.missing)`（`core_pre_missing = [s for s in 装配前 missing if s in CORE_SECTION_IDS]`），并让**同一个 `final_missing`** 进入 `ValidationOutcome.missing_sections`、`status` 判据（`:1063`）与 `_degrade_reasons(missing=...)`（`:1082`）。对 NVDA 线上结果：两处都变成 `['flows','macro','peers']`（3 项一致），与 §3.2 的「2 vs 4」问题闭环。
  - 副作用（须在变更说明中写明）：`coverage_gap` 会首次真实出现在 `degradeReasons`（score 0.833<1）；一份 12 章都有实质内容的完整报告不再因「装配前 ensure_sections 恒记 4 章」而被判 `missing_sections`（修掉一个**误报**的降级）。现有测试中无 depth=2 + `validate_doc` 的断言会因此变红（`test_depth_contracts` 用无 `professional` 的 `gold_snapshot` ⇒ level 1；`test_polarity_single_source` 只断言 `errors==[] && status!='failed'`）。
- **前端 `CoverageBadge`**：验收要求「可见文本、title 与 JSON 互相一致」；在 `score` 与 `sectionsPresent` 分母不同（83% vs 9/12）时仍可能被读成两个数。最终推荐：
  - 可见文本用**同一章节口径**：`覆盖 ${sectionsPresent}/${sectionsExpected} 章`（直接展示后端字段，不是前端重算）；
  - `title`：`覆盖 ${sectionsPresent}/${sectionsExpected} 章 · 块覆盖 ${percent}%（${blocksPresent}/${blocksExpected}）` + 缺章时 `· 缺：${missingTitles}`；
  - `tone` 由 `missing.length > 0 ? 'warn' : 'neutral'` 决定（不再按 percent 阈值）；
  - 若产品坚持保留百分比可见文本，则仅当 `missing.length === 0` 才显示 `覆盖 100%`，缺章时显示章节口径/降级 N 章。
- **不采纳 B-2 / B-3**：B-2 留下 `degradeReasons` 仍由装配前 missing 触发、两处 missing 仍不一致；B-3 违反「前端不重算」且 API 仍自相矛盾。
- **明确不做（相邻缺陷，另案）**：`pro_rules.missing_required_blocks` 的硬性块判定与 `coverage_payload` 的块计数并未对齐（§9.4，生产 fundamentals/risks/catalysts 被 `pro_rules` 判缺硬性块而 score=1.0）。收紧它会改变 `professional_problems` 与降级判定，超出本次三条验收，只记录风险。

#### Bug C —— 根因成立，修法 C-1 需按 §9.2/§9.3 修订后采纳

- **证据核实**：`exec_summary.py:36-37,42-53,56-70,83-90`；`fusion.py:234`（`coverage * 100.0`）；`forecast.py:141-142,306-311`（`_pct`）；`calibration.py:40-43,165-171,174-235`；`soft_checks.py:66-88`；`consistency.py:152-175`；`ConfidenceMeter.tsx:45-63`；`exporter.py:278,733`；2026-12-15 复测 v20/v2 数值与公式反算均对上（§9.1）。
- **C-1′ 必须做（修订后）**：
  1. `exec_summary._finite` 补 `math.isfinite`（§9.2 的 NaN → 1.0 反例）；`_ratio` 与 `compute_confidence` 同步拒绝 NaN/inf → 0（不猜）。
  2. 量纲修正：`coverage = _ratio(fusion.get("coverage"), 100.0)`（百分数 → 比值）；`sharpe` 保持 `_ratio(oos.get("sharpe"), STABILITY_REF=1.0)` 不再改。
  3. 校准可用性**唯一判据**：抽 `calibration_usable(facts)`（`isinstance(facts.get("calibrationDepth"), Mapping) and facts["calibrationDepth"].get("available") is True`），放 `report_evidence/common.py`（无依赖，`exec_summary`/`soft_checks`/`consistency` 皆可 import，不引入环）；`not usable ⇒ calibrationCoverage = 0.0`，文案写「区间校准 不可得（未计分）」。
  4. `usable is True` 的数值映射**不得用 `level==80`**（§9.3 反例：`COVERAGE_LAYERS` 只有 50/90 层）：用 `intervals` 中 `level==90` 层的 `actual/90` 归一，或回退旧 `cover80/100/0.8`；旧 `calibration` 仅在 `calibrationDepth` 缺位的旧路径作为回退，且仅 `status=="ok"` 时有值。该分支当前生产走不到（`available=False`），必须用单测覆盖。
  5. `confidence_basis(parts, *, calibration_available: bool = True)`：不可得时该段固定输出「区间校准 不可得（未计分）」，其余两项仍为百分比，权重串保持 `0.40/0.35/0.25`；`build_exec_summary` 一次性算好 `calibration_usable` 并同时传 `confidence_parts`/`confidence_basis`。
  6. **不归一化权重**（不可得的 0.35 保持 0）：与 `_ratio`「缺值 ⇒ 0（不猜）」的既有注释一致，且更保守；不新增评分标尺。
- **数值影响**（仅新报告生效，**不回填**历史）：NVDA v20 0.82 → 0.326（「低」）；SONY v2 0.93 → 0.436（「中」）（§9.6 订正）。`confidenceBasis` 修正后「证据覆盖 64.0%」与同页 `ReportDigest`（64%）、outlook 解读文（`证据覆盖 64.0%`）一致。
- **附带交互说明**：`consistency._check_confidence` 只在 `confidence >= 0.70` 时检查校准（`consistency.py:169`）；修正后多数报告跌破 0.70，该条「未与校准对照」info 会自然消失——**不是口径不一致，是条件分支**，无需改动。
- **不采纳 C-2 / C-3**：C-2 保留旧键与「校准不可得时仍显示 100.0%」（验收不过）；C-3 数字仍以不可得校准满分为 0.35 权重（文案诚实、数字不诚实）。

### 最终推荐补丁清单（最小改动，不做的明确列出）

**源码（按文件，仅列必要改动）**
1. `api/app/services/report_evidence/exec_summary.py`：`_finite` 补 `math.isfinite`；`confidence_parts` 量纲 `/100`（`fusion.coverage` 除 100、`cover80` 除 100 再除 0.8 或按名义层归一）；校准可用性以 `calibrationDepth.available` 为准（不可得 ⇒ 0）；`confidence_basis` 支持「不可得（未计分）」文案；`build_exec_summary` 传入可用性。
2. `api/app/services/report_evidence/common.py`：新增 `calibration_usable(facts)`（唯一判据，供三处共用）。
3. `api/app/services/report_evidence/professional.py`：`_install_professional_sections` 的判缺谓词改为「去 heading 后为空或仅 callout」（flows 入 missing）；`coverage_payload` 先算 missing 再计算 `sectionsPresent = 12 - 命中 missing 的期望章数` 与 `blocks_present` 排除 missing 章、`score = blocks_present/expected_total`。
4. `api/app/services/report_validator.py`：`coverage` 之后合成 `final_missing = sorted(core_pre_missing ∪ coverage.missing)`，并让 `missing_sections`、`status`、`_degrade_reasons` 三处用同一个 `final_missing`。
5. `web/components/shell/WorkspaceClient.tsx`：派生 `deepBlockedReason`（`'engine' | 'account' | undefined`），保留 `deepAvailable` 语义为「生效闸门」；`AppShell.tsx` / `ReportPanel.tsx` / `ReportAssistant.tsx` / `AskPanel.tsx` / `AskComposer.tsx` 各透传 1 个可选字段；`AskPanel.tsx:167-170` 与 `AskComposer.tsx:133-137` 按原因选文案；`web/lib/copy.ts` 新增 `copy.ask.deepGuest`。**不改** `RunStatusBadge`、不改 `errors.py::AskDeepUnavailable`、**不**把按钮改登录弹窗（后续项）。
6. `web/components/report/ReportHeader.tsx`：`CoverageBadge` 可见文本与 title 同源（章节口径 + 块覆盖% + 缺章列表），tone 按 `missing.length`。

**测试（新增，按 CLAUDE.md「先写复现 bug 的测试」）**
- `api/tests/test_exec_summary_confidence.py`：`fusion.coverage=64.0 ⇒ parts["coverage"]==0.64`；`calibrationDepth.available=False ⇒ calibrationCoverage==0.0` 且 `confidence_basis` 不含「区间校准 100.0%」、含「不可得」；NaN/±inf ⇒ 0（回归 §9.2）；`available=True` 用 90 层（不是 80）归一（回归 §9.3）；权重常量与 `compute_confidence` 公式。
- `api/tests/test_report_professional_sections.py`（扩展）：`flows=[heading,callout] ⇒ missing 含 flows`；`coverage_payload` 的 `score<1`、`blocksPresent` 不含 missing 章块、`sectionsPresent=12-len(missing)`；全完整 ⇒ `score==1.0` 与 `missing==[]`。
- `api/tests/test_report_validator_pro.py`（新增 depth=2 用例）：`validate_doc` 后 `quality.professionalCoverage.missing == quality.missingSections`；缺章 ⇒ `degradeReasons` 含 `missing_sections` 与 `coverage_gap`；全实质 12 章 ⇒ 不再出现 `missing_sections`。
- `web/tests`（新增）：`deepAvailable=false, deepBlockedReason='account'` 时面板只出现 `deepGuest` 文案、**不出现**「生成引擎未就绪」，`'engine'` 时仍显示原句；`CoverageBadge` 缺章时可见文本/title 均非「100%」且数字可互相复算。

**必须由下一节点知悉的边界/回归提醒**
- `degradeReasons` 将首次出现 `coverage_gap`（score<1 的真实反映）；完整 12 章报告可能从 `degraded` 变 `ready`（误报消除，属预期，需在 commit 信息与测试里写明）。
- 不回填历史报告（v16/v20 仍显示旧值属正常），验收应针对**新生成或测试夹具**报告。
- 相邻未修：`pro_rules` 硬性块表与 `coverage_payload` 的块计数未对齐（§9.4）；`coverage_payload.missing` 过滤掉 `thesis` 缺卡（§9.5）。二者不阻塞本次三条验收。

### 结论一句话

三处缺陷的根因链**成立且经生产最新版（NVDA v20 / SONY v2）复测确认**；最终推荐修法为 **A-1′（拆分原因但保留同一生效闸门）+ B-1′（去 heading 判缺 + missing 章不计分 + 装配后统一 missingSections + 徽标同源）+ C-1′（`_finite` 拒 NaN + 百分数量纲修正 + 以 `calibrationDepth.available` 为唯一校准可用性判据 + 不可得文案不称 100%）**，三项均为满足验收的最小改动；**不采纳** A-2/A-3、B-2/B-3、C-2/C-3。

---

## 实施过程发现的方案缺陷

> 实施节点（2026-12-15）按评审结论 A-1′ + B-1′ + C-1′ 落地。以下为实施中发现的与方案文字不同的**必做偏差**与需要下一节点知悉的事实。

### 1. A-1′：`copy.ts` 已 800/800 行，`deepGuest` 不能写进 `copy.ts`

- 方案原文（§评审结论 · Bug A 第 2 条）写「新增 `copy.ask.deepGuest`」。实测 `web/lib/copy.ts` 恰好 800 行（`split('\n').length`，含末尾换行），而 `web/tests/trust-percent.test.ts` 的 AC-SH-9 断言 `<= 800` 行——写进去立刻红。
- 实际做法：新建 `web/lib/copy.ask.ts` 导出 `askDeepBlockedCopy.account`（与仓库既有先例 `copy.arenaGuest.ts` 同一种处理），文案保持「登录后可使用深度分析（会调用 AI 并消耗每日额度）；游客可用「引用检索」，它直接检索本报告原文」。
- 其余按 A-1′：`WorkspaceClient` 派生 `askDeepBlockedReason`（`'engine' | 'account' | undefined`），`AppShell` → `ReportPanel` → `ReportAssistant` → `AskPanel`/`AskComposer` 各透传 1 个可选字段；`deepAvailable` 仍是**生效闸门**（同时喂 `useAskConversation`/`useAskStream`/`AskModePicker.disabled`），行为零变化；`'account'` 时 `AskPanel` 的提示句与 `AskModePicker` 的 `title` 都换成账号文案，`'engine'`（或未传）仍显示 `copy.ask.deepUnavailable`。未改 `RunStatusBadge`、未改后端 `errors.py`、未把按钮改登录弹窗（均为后续项）。

### 2. C-1′：`consistency._check_confidence` 的入参是「校准映射」而不是 `facts`

- `consistency.py::_check_confidence(confidence, calibration)` 只拿到校准子对象（`_calibration_facts(facts)` 已在它的上游做了 `calibrationDepth` 优先 / 旧 `calibration` 回退），没有 `facts` 可交给 `calibration_usable(facts)`。
- 实际做法：在调用点用 `calibration_usable({"calibrationDepth": calibration})` 判定（对账本地图 `available is True` 语义等价于原 `calibration.get("available")`），`soft_checks._calibration_blocks` 里则直接 `calibration_usable(facts)`。唯一判据函数仍在 `report_evidence/common.py`。
- 说明：`_calibration_facts` 的旧键回退行为**未改**（`test_consistency.py` 的 `_snapshot` 夹具给的是 `facts.calibration={"available":True,…}`，语义一致）；`confidence_parts` 的可用性判定**只**看 `calibrationDepth.available is True`，旧 `calibration.cover80` 只在可用时作为 `intervals` 缺 90% 层的数值回退（÷ 100 ÷ 0.8）。

### 3. B-1′：完整 12 章文档 `score` 可以是 0.875 而 `missing==[]`，`status=ready`

- 实测（本地 `validate_doc`，`professional` 全量可得）：`missing=[]`、`sectionsPresent=12`、`blocksPresent=21/24`、`score=0.875`、`status=ready`、`degradeReasons` 缺席。
- 这符合既有设计：`score < 1` 不是 `status` 分支的独立判据（`_degrade_reasons` 注释：`coverage_gap` 只作为附加成因），且前端 `CoverageBadge` 的 tone 已改为只看 `missing.length > 0`，不再用 `percent >= 90` 阈值——所以「92% 但全章齐」不会染黄。**可见文本已改为章节口径（`覆盖 9/12 章`），百分比只在 `title` 里与 `blocksPresent/blocksExpected` 并排出现**，因此 `score` 是块口径、`sectionsPresent` 是章口径这一点不再会被读成矛盾。

### 4. B-1′ 实施细节（与评审文字逐字对照）

- `professional._is_degraded_section(blocks)`：去 `heading` 后为空或仅剩 1 条 `callout` ⇒ 判缺（`flows` 现在进 `missing`；`macro`/`peers` 语义不变）。
- `coverage_payload`：先 `missing = sorted(set(outcome.missing) & set(DEPTH_SECTION_IDS_V2))`，再 `blocks_present` 跳过 `missing` 章、`sectionsPresent = len([sid for sid in EXPECTED_REQUIRED if sid not in missing])`。
- `report_validator.validate_doc`：`final_missing = sorted(set(core_missing) | set(coverage["missing"]))`（`core_missing = [s for s in 装配前missing if s in CORE_SECTION_IDS]`）；`status` 分支、`_degrade_reasons(missing=...)`、`ValidationOutcome.missing_sections` 三处全部改用 `final_missing`。`coverage is None`（level 0/1）时 `final_missing = missing`，原行为不变。
- 副作用与评审预判一致：线上形状的报告 `degradeReasons` 现在同时有 `missing_sections` 与 `coverage_gap`；12 章全实质的报告不再被 `ensure_sections` 装配前那 4 章误判 `missing_sections`（一个误报修复）。

### 5. 本地复跑结果（`python docs/diagnoses/report-metrics-inconsistent/repro.py`）

| 缺陷 | 修复前 | 修复后 |
|---|---|---|
| B（repro 手工 fixtxture：missing=[macro,peers]） | `sectionsPresent=12, blocksPresent=24, score=1.0` → 「覆盖 100%」+ title「缺：macro、peers」互斥 | `sectionsPresent=10, blocksPresent=22, score=0.9167`（徽标可见文本 `覆盖 10/12 章`，title `覆盖 10/12 章 · 块覆盖 92%（22/24）· 缺：…`） |
| C | `parts={'coverage':1.0,'calibrationCoverage':1.0,…}`、`confidence=0.8225`、basis 写「区间校准 100.0%」 | `parts={'coverage':0.64,'calibrationCoverage':0.0,'backtestStability':0.29}`、`confidence=0.3285`、basis 写「证据覆盖 64.0%、区间校准 0.0%、样本外稳定 29.0%…」；`build_exec_summary` 路径上为「区间校准 不可得（未计分）」 |
| A | repro 是纯文本模拟（不 import 前端），前端分支由单测钉住：`deepBlockedReason='account'` 时面板不再出现「生成引擎未就绪」 | 同左 |

> 注：`repro.py` 的 `part_b` 用 `ProfessionalOutcome(missing=["macro","peers"])` 手工构造（不经过 `_install_professional_sections`），所以它打印的 `flows` 判缺结论仍是旧叙述——这是脚本的固定输出文本，不影响验收；`flows` 现进入 `missing` 由新增单测 `test_flows_heading_plus_callout_counts_as_missing` 钉住。

### 6. 测试与验证补充说明

- 新增/扩展测试：`api/tests/test_exec_summary_confidence.py`（新，9 项）、`api/tests/test_report_professional_sections.py`（+3 项）、`api/tests/test_report_validator_pro.py`（+2 项端到端）、`web/tests/ask-panel.test.tsx`（+4 项）、`web/tests/report-coverage-badge.test.tsx`（新，2 项）。
- 全量 `api` pytest（`--ignore=tests/e2e`）跑出 8 个失败，经 **stash 掉本次 6 个后端文件后逐个复跑，同样失败**（`test_boundaries::test_agent_never_imports_services`、`test_capabilities_api::test_schema_bytes…`、`test_chart_indicator_studio_api`×2、`test_market_extra::test_sweep…`、`test_prompt_budget_depth::test_templates…`、`test_quant_pack::test_real_technical…`、`test_workflow_budget::test_worst_case…`）——均为既有问题，与本次修复无关。
- `npm --prefix web run test`：143 文件 / 1935 passed / 1 skipped；`npm --prefix web run typecheck`、`npm run lint`：通过；`node scripts/check-code-budget.mjs`：7 处超限均为既有台账项（无本次新增超限）。
