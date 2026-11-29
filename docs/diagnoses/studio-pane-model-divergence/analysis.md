# 三副图「呈现模型」与「渲染真源」双实现分歧：同根同槽给出互斥读数

- **诊断对象**：`indicator-studio` 三副图（HEAD `6389ec0` / `f460798` 落地，spec `docs/plans/indicator-studio/spec.md` §14.3–§14.6）
- **一句话结论**：

  > 同一个副图槽位、同一根 K 线，存在**两份互不相同的答案**：渲染真源 `IndicatorStudioPanel.readSlot`
  > 与呈现模型 `studioPaneModel.buildStudioPaneModel` 各自定义「分位窗口 / 参考线 / 空态 / 数据源」，
  > 两者只共用了 `indicatorStudio.ts` 的纯函数，**没有共用调用约定**。
  > 呈现模型在生产上只被消费 `domain` / `references` 两个字段（`web/components/chart/CandleChart.tsx:168-169`），
  > 其余 10 个字段（`caption` / `points` / `ticks` / `emptyReason` / `unitSuffix` …）**零消费者**〔评审修订：接口共 12 个字段而非 11，见 §7.2〕，
  > 于是「矛盾」既无法在 UI 上被用户看见，也无法被产品行为证伪——只有 `web/tests/studioPaneModel.test.ts` 把它固化成了事实。

- **缺陷编号**：D1（P1，用户可见）+ D2/D3/D4/D5（P2，契约与链路）
  〔评审修订：D1 的生产可达性与严重度需下调，且方向应为「模型前视」而非「面板缺失」；
  见 §7.1–§7.2，冲突处以评审结论为准〕
- **性质说明（诚实前置）**：本轮**没有**可复现的「线上看到错数字」症状。D1 的可见后果是**分位条与方向箭头静默缺失**；
  D2–D5 是**潜伏缺陷**，一旦按 spec §14.3 把 `caption` / `ticks` / `emptyReason` 真正接入渲染，会立刻自相矛盾。
  这一点在 §5 的风险列里明确标注，不做夸大。

---

## 1. 问题描述

三副图（`indicator-studio`）在落地时引入了两个模块，二者都自称「呈现层的唯一真源」：

| 模块 | 自述定位（原文引用） |
|---|---|
| `web/lib/studioPaneModel.ts:8-17` | 「副图的**呈现模型**：纯函数，无 DOM、无 canvas。」「这里也**不做坐标映射**」 |
| `web/components/chart/IndicatorStudioPanel.tsx:40-45` | 「从数据集里取出一个槽位要显示的读数。」 |

`studioPaneModel.ts:11-14` 明确写着「指标算法只有两个真源：后端 `api/app/services/indicator_studio.py`
与前端目录 `indicatorStudio.ts`」——**但它没有约束「分位窗口」这一层语义**。而分位窗口恰恰是两处实现分歧的起点：

- 面板（用户真正看到的）：`IndicatorStudioPanel.tsx:75`
  ```ts
  const percentile = studioPercentile(values.slice(0, index + 1), value);
  ```
  注释（`:73-74`）写明「窗口必须**截至该根**：后端 `percentile_of` 取 `series[i-119 .. i]`」。

- 呈现模型（caption 用的）：`web/lib/studioPaneModel.ts:167`
  ```ts
  caption: buildCaption(definition, definition?.short ?? key,
    definition?.label ?? key, value, studioPercentile(series, value)),
  ```
  传入的是**整条序列**，`studioPercentile` 的第二参数默认 `window = 120`，
  于是在 `indicatorStudio.ts:216` 取到的是 `series.slice(series.length - window)`，即**全序列末 120 根**。

同一份注释里的口径（「截至该根」）与模型的实现（「全序列末 120 根」）**直接冲突**，
而 `studioPercentile` 的文档注释（`indicatorStudio.ts:206-209`）只说「与后端 `percentile_of` 同口径」，
没有说明「调用方必须自己先切片」——这就是契约缺口。

### 1.1 用户可见的后果（D1 的真实症状）

`indicatorStudio.ts:213`：

```ts
if (value === null || !Number.isFinite(value) || series.length < window) {
  return null;
}
```

面板传进来的是 `values.slice(0, index + 1)`，长度为 `index + 1`。
因此只要光标停在**前 119 根**（`index < 119`），`series.length < 120` 恒成立 → **分位恒为 `null`**：

- `IndicatorStudioPanel.tsx:183-187` 的「N 分位」徽标不渲染；
- `IndicatorStudioPanel.tsx:176-182` 的方向箭头也不渲染（其 `trend` 依赖 `percentile`，见 `:82-86`）；
- `IndicatorStudioPanel.tsx:197` 的 `PercentileBar` 退化成 `chart-studio-bar--empty` 空条。

同时在**同一时刻**、**同一根**，`buildStudioPaneModel` 会给出一个非空分位（因为它看的是全序列末 120 根）。
短期区间（约 3 个月内，≈63 根）与新股上市初期，用户看到的是「一副图有读数、却没有分位与方向」的残缺视图。
⚠️ **评审修订**：上述两句在**生产上不成立**——唯一调用点传的是 `indices = []`，`value` 恒为 `null`，分位也恒为 `null`（见 §7.1）。该现象只在传入非空 `indices` 时出现。

---

## 2. 复现步骤

### 2.1 本地最小复现（确定性，5 秒，不动生产）

一次性脚手架已写好并在本机实跑通过：
`docs/diagnoses/studio-pane-model-divergence/repro_studio_divergence.test.ts`
（**本节点不写修复代码**；该文件是复现脚手架，非修复，诊断归档后可删除）。
⚠️ 评审修订：原文写作 `web/tests/_repro_studio_divergence.test.ts`，该路径**不存在**；
且 `web/vitest.config.ts` 的 `include` 只收集 `tests/**`，归档后需先复制再跑，见 §7.5。

```bash
python -c "import shutil; shutil.copy('docs/diagnoses/studio-pane-model-divergence/repro_studio_divergence.test.ts','web/tests/repro_studio_divergence.test.ts')"
cd web
npx vitest run tests/repro_studio_divergence.test.ts --reporter=verbose
```

实测输出（2026-11-29，`vitest v2.1.9`，jsdom）：

```text
 RUN  v2.1.9 M:/takoAI/AragonTradingKanban/web

 ✓ tests/repro_studio_divergence.test.ts (4 tests) 5ms

 Test Files  1 passed (1)
      Tests  4 passed (4)
   Duration  2.00s
```

四个用例分别钉住 D1 / D1b / D2 / D4，全部通过，即上述分歧**已被断言确证**：

| 用例 | 构造 | 断言 | 结论 |
|---|---|---|---|
| `D1 分位窗口不同源` | `RAMP[i] = i`（0..239），光标 `CURSOR = 200` | 面板 `asOf === 100`；模型 `fromModel ≈ 67.5`；`model.caption` 含「分位 68」 | 同一根，面板说 100 分位、模型说 68 分位 |
| `D1b 早期光标` | `CURSOR = 50` | `studioPercentile(RAMP.slice(0,51), …) === null`；`model.caption` 含「分位 0」 | 面板无分位，模型照报「分位 0」 |
| `D2 rsi14 参考线冲突` | `paneReferenceLines('rsi14')` | 值为 `[30, 70]`；`50` 不在其中 | 模型与面板（`50`）互斥 |
| `D4 健康序列被判空态` | `barsUsed = 240`，`indices = []` | `emptyReason === 'null_series'`，`caption` 含「当前区间无有效读数」 | 序列健康却报“整段全空” |

### 2.2 生产环境对照（只读，验证 D1 的可见症状）

`/capabilities` 已确认 `features` 与引擎正常（`agentMode: "real"`，warm 1.3s）。
在生产上验证「短期区间无分位」只需观察：打开任一标的、把区间切到「3M」（≈63 根），
展开副图 → 「N 分位」徽标与方向箭头都不出现；切到「2Y」（≈480 根）后光标移到末端 → 两者出现。
**根因与用户身份、URL 无关，只与「光标距序列首端的根数是否 ≥ 120」有关。**

### 2.3 纯静态复现（不跑测试也能确认，30 秒）

```bash
# ① 模型侧：整条序列进 studioPercentile（窗口默认 120，取末 120 根）
python -c "import pathlib;print(''.join(pathlib.Path('web/lib/studioPaneModel.ts').read_text(encoding='utf-8').splitlines(True)[163:168]))"
# ② 面板侧：slice(0, index + 1) —— 截至该根
python -c "import pathlib;print(''.join(pathlib.Path('web/components/chart/IndicatorStudioPanel.tsx').read_text(encoding='utf-8').splitlines(True)[72:76]))"
```

两段输出并排即见分歧。

---

## 3. 根因分析（含证据）

### 3.1 根本原因：呈现层存在两套平行实现，共享函数但不共享调用约定

`web/lib/studioPaneModel.ts:11-17` 的架构意图是正确的——「指标算法只有两个真源」。
问题在于**「怎么喂这两个真源」被复制了两遍**：

| 语义 | 呈现模型（`studioPaneModel.ts`） | 渲染真源（`IndicatorStudioPanel.tsx`） | 是否一致 |
|---|---|---|---|
| 分位窗口 | `studioPercentile(series, value)` → 末 120 根（`:167`） | `studioPercentile(values.slice(0, index+1), value)` → 截至该根（`:75`） | ❌ **D1** |
| `rsi14` 参考线 | `[30, 70]`（`:51`） | `50`（`:61`） | ❌ **D2** |
| `macd` / `kdjK` 参考线 | `0`（`:50`）/ `[20, 80]`（`:52`） | `null` / `null`（`:61`，仅 `rsi14` 给值） | ❌ **D2** |
| 数据源 | 仅 `isStudioKey(key)` 才取序列（`:142-143`） | 经典三件走 `dataset.indicators`（`:52-53`） | ❌ **D5** |
| 空态 | `points.every(...)` 判「整段全空」（`:114`） | `barsUsed < needed` 判短历史（`:162-163`） | ❌ **D4** |

**证据 A（D1，代码引用）**

`web/lib/studioPaneModel.ts:166-167`：

```ts
  caption: buildCaption(definition, definition?.short ?? key,
    definition?.label ?? key, value, studioPercentile(series, value)),
```

`web/components/chart/IndicatorStudioPanel.tsx:73-75`（注意注释自己写明了口径）：

```ts
  // 窗口必须**截至该根**：后端 `percentile_of` 取 `series[i-119 .. i]`，而
  // `studioPercentile` 默认取全序列末 120 根。混用会让分位与方向不同源。
  const percentile = studioPercentile(values.slice(0, index + 1), value);
```

这条注释**精确描述了本缺陷**，但只保护了面板一侧，模型侧（`:167`）仍然混用。

**证据 B（D1，实测数值）**

`RAMP[i] = i`，光标 `CURSOR = 200`：

- 面板窗口 = 下标 `81..200`（120 根），`200` 是窗内最大值 → `100 分位`；
- 模型窗口 = 下标 `120..239`（120 根），`200` 是窗内第 81 小 → `100 × 81/120 = 67.5` → caption「分位 68」。

同一根、同一指标、同一函数，**差 32 个分位点**。断言见 §2.1 表格第 1 行。

**证据 C（D2，参考线互斥）**

`web/lib/studioPaneModel.ts:48-53`：

```ts
/** 经典振荡三件的参考线；它们没有目录项，因此轴域随可见区间自适应。 */
const CLASSIC_REFERENCES: Record<string, PaneReference[]> = {
  macd: [{ value: 0, label: '零轴' }],
  rsi14: [{ value: 30, label: '超卖' }, { value: 70, label: '超买' }],
  kdjK: [{ value: 20, label: '超卖' }, { value: 80, label: '超买' }],
};
```

`web/components/chart/IndicatorStudioPanel.tsx:61`：

```ts
        reference: key === 'rsi14' ? 50 : null,
```

模型给 `rsi14` 两条线 `30/70`（超卖/超买），面板给一条 `50`，且 `macd` 在模型有零轴线、在面板为 `null`。
`paneReferenceLines('rsi14')` 与面板的 `50` **没有交集**（断言见 §2.1 表格第 3 行）。

`rsi14` 的 50 是「中轴」而非「超买超卖」，二者语义不同——不是标注差异，是**两套指标定义**。

**证据 D（D4，空态误判）**

`web/lib/studioPaneModel.ts:107-115`：

```ts
/** 空态判定优先级固定：无数据 → 历史不足 → 整段全空（spec §14.3 规则 5）。 */
function detectEmpty(
  hasSeries: boolean, barsUsed: number, needed: number,
  points: (number | null)[],
): EmptyReason {
  if (!hasSeries) return 'no_data';
  if (barsUsed < needed) return 'short_history';
  return points.every(point => point === null) ? 'null_series' : null;
}
```

`points` 由 `indices` 映射而来（`:149-150`）。当调用方传 `indices = []` 时 `points = []`，
而 **`[].every(...) === true`**（Node 实测：`[].every(p=>p===null) = true`），
于是 `emptyReason` 恒为 `'null_series'`、`caption` 恒为「当前区间无有效读数」——**与序列是否健康完全无关**。

而唯一的生产调用点恰好永远传 `[]`：`web/components/chart/CandleChart.tsx:167`

```ts
        const model = panel !== null && isStudioKey(panel)
          && !isReusedKey(dataset.chart, panel)
          ? buildStudioPaneModel(dataset.chart, panel, []) : null;
```

即：**生产上 `emptyReason` 与 `caption` 100% 是「整段全空 / 当前区间无有效读数」**，是恒定常量，不携带任何信息。

**证据 E（D3，模型 90% 无人消费）**

`CandleChart.tsx:160-171` 是 `buildStudioPaneModel` 在生产上的**唯一**调用点，而它只用两个字段：

```ts
      controller.setDomain(model ? model.domain : null, slot);
      controller.setReferences(model ? model.references : [], slot);
```

对全仓 `web/**` 检索 `caption` / `unitSuffix` / `points` / `ticks` / `emptyReason` 的消费者，
除 `web/lib/studioPaneModel.ts` 自身与 `web/tests/` 外**无任何命中**：

```text
web/lib/studioPaneModel.ts:33:  unitSuffix: string;
web/lib/studioPaneModel.ts:41:  caption: string;
web/lib/studioPaneModel.ts:161:    unitSuffix: definition ? studioSuffix(definition.unit) : '',
web/lib/studioPaneModel.ts:166:    caption: buildCaption(...)
web/components/chart/CandleChart.tsx:24:import { buildStudioPaneModel } from '@/lib/studioPaneModel';
web/components/chart/CandleChart.tsx:167:        ? buildStudioPaneModel(dataset.chart, panel, []) : null;
```

`StudioPaneModel` 接口（`:26-46`）共 **12** 个字段，生产只消费 2 个（`domain`、`references`），
**其余 10 个字段是死代码**〔评审修订：原写「11 / 9」，实测为 12 / 10，见 §7.2〕。这解释了为什么 D1/D2/D4 至今没有变成线上事故：
矛盾被写进模型，但模型的可观测部分被丢掉了；而 `web/tests/studioPaneModel.test.ts`
（`buildStudioPaneModel` 的 12 处断言，含 `:142-143` 断言 caption 含「分位」）反而把**错误口径**固化成了“正确”。

**证据 F（D5，经典三件恒判 no_data）**

`studioPaneModel.ts:142-143`：

```ts
  const series: (number | null)[] = isStudioKey(key)
    ? panelSeries(chart, studio, key) : [];
```

`macd` / `rsi14` / `kdjK` 不是 studio key → `series = []` → `hasSeries = false` → `detectEmpty` 立即返回 `'no_data'`。
但面板对同一槽位读的是 `dataset.indicators[key]`（`IndicatorStudioPanel.tsx:52-53`），**有完整读数**。
即经典三件的 `emptyReason` 永远撒谎。

### 3.2 为什么共享函数还不够（设计层面的根因）

`indicatorStudio.ts:206-209` 的 `studioPercentile` 签名把「窗口选择」做成了**可选参数**：

```ts
export function studioPercentile(
  series: (number | null)[], value: number | null, window = 120,
): number | null {
```

注释（`:206-209`）说「与后端 `percentile_of` 同口径」，但真正的口径是**两层**：
「窗口长度 120」+「窗口终点 = 该根」。函数只固化了前者，后者交给调用方，
而两个调用方各自做错/做对的概率是 50%。`IndicatorStudioPanel.tsx:73-74` 那条注释就是在给这个缺口打补丁。

**这是「可选参数承载必需语义」的典型后果**：默认值让错误调用**静默成功**，而不是编译期报错。

---

## 4. 影响面

| 缺陷 | 严重度 | 用户可见？ | 影响面 |
|---|---|---|---|
| D1 分位窗口不同源 | ~~P1~~ **P2**〔评审修订，见 §7.2〕 | ⚠️ 生产不可达 | 序列前 119 根内（≈短期区间 / 新股），三副图的「N 分位」徽标、方向箭头、分位条**全部缺失**；同时对同一根，`caption`（若接入）与面板差最多 100 个分位点 |
| D2 参考线互斥 | P2 | ⚠️ 潜伏 | `rsi14` 的 30/70 vs 50、`macd` 的零轴、`kdjK` 的 20/80 —— 模型与面板对「超买超卖」的定义不同；一旦接入 `references` 之外的呈现（PNG 导出、报告图注），同一指标会出现两种画法 |
| D3 模型 10/12 字段无消费者 | P2 | ❌ 否 | 死代码 + 测试固化错误口径；后续任何按 spec §14.3 接入 `caption` / `ticks` 的改动都会**静默引入线上矛盾** |
| D4 空态恒为 null_series | P2 | ⚠️ 潜伏 | `indices = []` 使 `[].every()` 恒真；生产调用点永远传 `[]`，`emptyReason` 是常量 |
| D5 经典三件恒 no_data | P2 | ⚠️ 潜伏 | `macd`/`rsi14`/`kdjK` 槽位即使有完整读数，模型仍报「无数据」 |

**受影响的用户路径**：工作台 `/[symbol]` → K 线面板 → 开启任一副图 → 十字光标停在前 119 根内。
**不受影响**：主图 K 线与六项量价指标（走 `marketSignals`，不经过本模型）；报告渲染（走 `api/app/services/report_indicator_studio.py`，是独立真源）。

**架构不变量检查**：本缺陷**不违反** `CLAUDE.md` 的三条不变量（单 worker / Alembic 唯一真源 / 依赖方向后端→前端）——
它是纯前端呈现层的双实现，未触碰 schema 与依赖方向。

---

## 5. 候选修复方案

| # | 方案 | 做法 | 侵入性 | 风险 | 工作量 |
|---|---|---|---|---|---|
| **A** | **单一真源：面板复用模型** | 删除 `IndicatorStudioPanel.readSlot`（`:46-93`），改调 `buildStudioPaneModel(dataset.chart, panel, [cursor])`，并从模型取 `value/text/percentile/trend/reference`；同时修 D1/D2/D4/D5 的口径 | 中（改 1 个组件 + 1 个 lib） | 中：`readSlot` 有 4 个调用点（`:157`）且返回 12 字段，替换需逐字段映射；`short` 骨架判定（`:161-163`）要一并迁移 | 1.5–2 天 |
| **B** | **修函数签名，让错误调用无法编译** | 把 `studioPercentile` 的 `window` 可选参数改为必需，并新增 `studioPercentileAsOf(series, index)`；模型与面板都改调 `AsOf`，`window` 常量下沉为模块私有 | 低（改 1 个 lib + 2 处调用） | 低：纯函数签名收紧，编译器会揪出所有调用点；不引入运行时行为变化 | 0.5 天 |
| **C** | **最小止血：只修 D1 + 补齐空态守卫** | 模型改 `studioPercentile(series.slice(0, lastIndex + 1), value)`；`detectEmpty` 增加 `points.length === 0` 前置返回 `null`；`indices = []` 调用点改为传真实下标 | 低 | 低，但**不解决** D2/D5 的双定义问题，两套实现仍然并存，下次改动会再分叉 | 0.5 天 |

**注**：三案都不触碰后端（`api/app/services/indicator_studio.py` 是另一真源且行为正确），
不存在 schema 迁移，`create_all` 不变量不受影响。

---

## 6. 推荐修复

**推荐 B + C 组合，作为第一步；把 A 列为后续收敛项。**

理由：

1. **B 是从根上消灭「静默错误调用」**。D1 的成因不是哪位作者写错，而是
   `studioPercentile(series, value, window = 120)` 这个签名让「窗口终点」这一**必需语义**可以缺席。
   `IndicatorStudioPanel.tsx:73-74` 的注释证明作者已经知道这个坑，却只能靠注释提醒——
   把语义编码进类型（新增 `studioPercentileAsOf(series, index)`，同时把 `window` 从可选改为必需），
   下一次任何人误用都会**编译失败**，而不是算出一个错的数。这符合 `CLAUDE.md` §五「错误显式传播」
   与 §六「一个函数只做一件事」。

2. **C 立即止住用户可见的 D1 症状**：分位/方向在序列前 119 根缺失，与「稳健、可靠」的产品要求冲突。
   修法是让两侧都走「截至该根」，`series.length < window` 的守卫含义也随之从
   「序列太短」正确收敛为「该根之前的样本不足」。

3. **A 是终局但不是第一步**。`StudioPaneModel` 12 个字段里 10 个无消费者（证据 E），
   说明这个抽象**还没有经过使用检验**。此刻把面板整体迁移到它，等于把未经检验的抽象升格为唯一真源——
   D2（`rsi14` 30/70 vs 50）与 D5（经典三件 no_data）会**一起被固化**。
   正确顺序是：先用 B 统一口径、用 C 补齐空态，等 `caption`/`ticks`/`emptyReason` 真正接入 UI 并被
   `web/tests/studioPaneModel.test.ts` 之外的产品行为验证过，再删除平行实现（A）。

4. **必须同步修的测试口径**：`web/tests/studioPaneModel.test.ts:142-143` 断言 `caption` 含「分位」，
   但它构造的序列与光标不约束窗口，因此**测不出** D1。B/C 落地时要补一条
   「同一根上 `buildStudioPaneModel(...).caption` 的分位与 `readSlot(...).percentile` 逐位相等」的**交叉断言**——
   这才是防止两套实现再次分叉的护栏（`CLAUDE.md` §七「被发现的回归 bug 要变成未来的护栏」）。

**风险与回退**：B 为纯前端类型收紧，回退即还原签名；C 的 `detectEmpty` 守卫为新增早返回，
不改变已有分支语义。两者都不涉及数据写入，可独立发布。

---

## 附：本轮证据清单

| 编号 | 类型 | 位置 |
|---|---|---|
| 证据 A | 代码引用 | `web/lib/studioPaneModel.ts:166-167`；`web/components/chart/IndicatorStudioPanel.tsx:73-75` |
| 证据 B | 实测数值 | `docs/diagnoses/studio-pane-model-divergence/repro_studio_divergence.test.ts` 用例 `D1`（100 vs 67.5）；需先复制进 `web/tests/` 才能被 vitest 收集 |
| 证据 C | 代码引用 | `web/lib/studioPaneModel.ts:48-53`；`web/components/chart/IndicatorStudioPanel.tsx:61` |
| 证据 D | 代码 + 运行时 | `web/lib/studioPaneModel.ts:107-115`；`web/components/chart/CandleChart.tsx:167`；Node 实测 `[].every(...) === true` |
| 证据 E | 全仓检索 | 仅 `studioPaneModel.ts:24/167` 与 `CandleChart.tsx:24/167` 命中，`caption`/`unitSuffix` 无组件消费者 |
| 证据 F | 代码引用 | `web/lib/studioPaneModel.ts:142-143`；`web/components/chart/IndicatorStudioPanel.tsx:52-53` |
| 复现 | 实跑 | 先复制到 `web/tests/repro_studio_divergence.test.ts`，再 `npx vitest run tests/repro_studio_divergence.test.ts` → **4 passed**（见 §7.5） |

---

## 评审结论

本节由评审节点追加（只读审计，未改任何源码）。审计结论：**核心机制成立，但方向判反、可达性判错、修复推荐不是最小改动。**
下面每条都给出可核对的 `path:line`，凡与本报告前文冲突者，以本节为准。

### 评审 1 · 证据可执行性：三处「生产不可达」，报告未标

判定标准只有一个：**被引用的代码，是否真的在失败路径上执行过。**

| 引用 | 在生产上是否真的执行出该值 | 评审判定 |
|---|---|---|
| `web/lib/studioPaneModel.ts:167`（`studioPercentile(series, value)`） | **否**。生产唯一调用点 `web/components/chart/CandleChart.tsx:167` 传 `indices = []` → `studioPaneModel.ts:154` `lastIndex = null` → `:155-156` `value = null` → `indicatorStudio.ts:213` 首个条件 `value === null` **立即返回 `null`** | 该行**从未在生产上产出过非空分位** |
| `web/lib/studioPaneModel.ts:49-53`（`CLASSIC_REFERENCES`） | **否**。`CandleChart.tsx:165-167` 先用 `isStudioKey(panel)` 过滤；`macd`/`rsi14`/`kdjK` 不在目录内（`indicatorStudio.ts:33` 的 `STUDIO_KEYS` 由 `STATIC_DEFINITIONS` 派生，仅 15 个目录项），故模型对它们恒为 `null`，`paneReferenceLines` 的经典分支**不可达** | D2 / D5 的模型侧是**死分支** |
| `web/lib/studioPaneModel.ts:114`（`points.every(...)`） | **是**，但无效。`indices = []` → `points = []` → `[].every(...) === true`（Node 实测已复核）→ `emptyReason = 'null_series'`。然而 `emptyReason` 全仓**无消费者**（证据 E 成立） | 值算出来了，但**没人读** |

**由此推翻报告 §1.1 与 §4 的一处关键论断。** §1.1 写道：

> 同时在**同一时刻**、**同一根**，`buildStudioPaneModel` 会给出一个非空分位（因为它看的是全序列末 120 根）。

**这在生产上不成立。** 只有当调用方传入非空且落在末根之前的 `indices` 时才会出现；生产传的是 `[]`。
报告用测试里直接构造 `indices=[200]` 的结果去描述生产行为，属于**把测试路径当成生产路径**。

### 评审 2 · 方向判反：panel 是正确的一侧，模型才是错的

这是本节最重要的一条。报告把「分位/方向在序列前 119 根缺失」写成用户可见缺陷（D1，P1），
并把 panel 当作偏离的一方。对照后端权威实现，结论**恰好相反**：

`api/app/services/indicator_studio.py:383-385`

```python
low = index - PERCENTILE_BARS + 1      # PERCENTILE_BARS = 120（:27）
if low < 0 or index >= len(series):
    return None
```

即后端在 `index < 119` 时**本来就返回 `None`**——前 119 根没有分位是**权威口径的既定行为**，不是缺陷。

而 panel 的 `values.slice(0, index + 1)` 长度恰为 `index + 1`，经 `studioPercentile` 的
`series.length < window` 守卫后，**与后端 `low < 0` 的边界逐位一致**：`index ≥ 119` 才有值。
两处 `0.8` 门槛也一致（后端 `PERCENTILE_MIN_FINITE = ceil(0.8*120) = 96` `:29`，前端 `indicatorStudio.ts:219` 同为 `ceil(0.8*window)`）。

反过来，`studioPaneModel.ts:167` 传整条序列取「末 120 根」，在光标**不是末根**时，窗口覆盖
`[n-120, n-1]`，其中 `index+1 .. n-1` 全是**该根之后**的数据 —— 这不是「窗口选得不一样」的中性分歧，
而是**前视泄漏（look-ahead bias）**：用未来数据给当期打分。

**因此 D1 的正确表述是：panel 与后端同源且正确，`studioPaneModel` 前视泄漏；而不是「panel 缺读数」。**
报告 §1.1 把「徽标不渲染」列为待修症状是危险的——真正修法**不是**让前 119 根显示分位（那会让前端与后端
不一致、并伪造信息），而是让模型在同样位置也返回 `null`。

数值复核（独立复算，非引用测试文件）：`RAMP[i]=i`、`CURSOR=200` → as-of `100`、整序列 `67.5`；
`CURSOR=50` → as-of `null`、整序列 `0`。报告 §2.1 表格的两个数字正确，但**其归因方向错误**。

### 评审 3 · 被漏掉的调用点：全仓 8 处生产调用，只有 1 处错

报告只列了 2 处调用点（面板、模型），据此论证「两个调用方各自做对的概率是 50%」。
实际全仓 `studioPercentile(` 的生产调用共 **8 处**＋1 个死函数：

| 位置 | 传入窗口 | 是否正确 |
|---|---|---|
| `web/components/chart/IndicatorStudioPanel.tsx:75`, `:85` | `values.slice(0, index+1)` / `slice(0, index)` | ✅ 正确（as-of） |
| `web/components/chart/ChartReadout.tsx:254`, `:261` | 同上 | ✅ 正确 |
| `web/components/chart/CandleChart.tsx:189`, `:190` | 同上 | ✅ 正确 |
| `web/lib/chartExport.ts:79`, `:81` | 整条序列，但取的是**末根**（`:75-76` `series.at(-1)`） | ✅ 正确（末根时 as-of ≡ 整序列） |
| `web/lib/indicatorStudio.ts:202`（`studioLatest`） | 整条序列，取末根 | ✅ 正确，且**无生产消费者**（仅 `web/tests/indicatorStudio.test.ts:14,224,229`） |
| **`web/lib/studioPaneModel.ts:167`** | 整条序列，但 `value` 是**任意光标根** | ❌ **唯一错误**，且生产不可达（评审 1） |

这条证据直接削弱报告推荐 **B** 的理由：所谓「可选参数让错误调用静默成功」在经验上是
**7 处已正确、1 处（且不可达）错误**，而不是 50% 概率。B 要改 8 处调用 + 12 条显式依赖 `window` 形参的断言
（`web/tests/indicatorStudio.test.ts:216-218` 的 `studioPercentile(series, 5, 10)` 等），
为 1 处缺陷重写全员签名，**属于超出最小修复的工作量**。

顺带补一个报告没提的系统性事实：`studioLatest`（`indicatorStudio.ts:191-204`）是**第四处**分位计算入口。
它证明「调用约定被复制多份」确实存在，但也同样证明这些副本是死码——该收的是副本，不是重写签名。

### 评审 4 · 字段计数错误（内联已修正）

报告称「接口共 **11** 个字段，生产只消费 2 个，其余 **9** 个是死代码」。
实测 `StudioPaneModel`（`studioPaneModel.ts:26-46`）为 **12** 个字段：
`key / label / short / unitSuffix / domain / references / ticks / points / caption / emptyReason / needed / barsUsed`。
生产只消费 `domain`、`references`（`CandleChart.tsx:168-169`），**死字段 10 个**。

更强的版本：`domain` 与 `references` 对经典三件同样不可达（评审 1 第 2 行），
故「模型 12 个字段在生产上真正生效的路径只有 studio key 的两条」。D3 的严重度应据此重述。

### 评审 5 · 复现脚手架路径失效（证据不可再现）

报告 §2.1 与「附：本轮证据清单」引用的是：

```text
web/tests/_repro_studio_divergence.test.ts      ← 该路径不存在
```

实际归档位置是 `docs/diagnoses/studio-pane-model-divergence/repro_studio_divergence.test.ts`，
`web/tests` 下无任何 `*repro*` 文件（已核）。更关键的是 `web/vitest.config.ts` 的
`include: ['tests/**/*.test.{ts,tsx}']` **只收集 `web/tests`**，归档到 `docs/` 之后默认 runner 不会收集它。
因此 §2.1 引用的那段 `4 passed` 输出**在当前仓库无法复现**。

可执行替代（在仓库根目录）：

```text
python -c "import shutil; shutil.copy('docs/diagnoses/studio-pane-model-divergence/repro_studio_divergence.test.ts','web/tests/repro_studio_divergence.test.ts')"
cd web
npx vitest run tests/repro_studio_divergence.test.ts --reporter=verbose
```

注意用例 `D1` 与 `D1b` 断言的是**模型在传 `indices` 时的行为**，它证明「两处口径不同」成立，
但**不能**用来证明「生产上出现了错数字」——这两件事必须在文档里分开写。

### 评审 6 · 候选修复的边界审计

| 边界 | 审计结果 |
|---|---|
| **并发 / 生命周期** | `useStudioPaneOverrides` 在 `useEffect` 内按 `panels` 闭包遍历（`CandleChart.tsx:160-171`，依赖 `[controller, dataset, panels]`）。修 D1 不改依赖，无新增写入竞态。✅ |
| **错误路径（真实回归风险）** | `buildStudioPaneModel` 用返回 `null` 表示「下标越界」（`:145-148`），由调用方抛 `ChartContractError`。若把 `indices` 从 `[]` 改成整段可见区间，会**从「静默空态」变成抛错**。必须只传当前根（`[cursor]`）或做越界过滤。报告未提此风险。⚠️ |
| **守卫语义漂移** | 若按 C 写成 `slice(0, lastIndex+1)`，`series.length < window` 会正确地收敛为「该根之前样本不足」，与后端 `low < 0` 一致。✅ 这条报告判断正确。 |
| **`null` 缺口** | 前后端 `0.8` 门槛一致（`indicator_studio.py:29` / `indicatorStudio.ts:219`）。✅ |
| **`indices = []` 的空态** | 仅加 `points.length === 0 → null` 会把「未给观察区间」与「无数据」混为一谈。应区分并在注释写明「无观察区间 ≠ 无数据」。⚠️ |

**报告漏掉的三个新回归风险：**

1. **顺序耦合（最危险）**：先修 D4（把 `indices` 换成真实下标），而 D1 尚未修，则 `value` 从 `null` 变为真实值、
   分位仍取整条序列 → **立刻激活前视泄漏**，把潜伏缺陷变成线上错数字。D1 与 D4 必须同一次提交。
2. **把死分支升格为真源**：方案 A 会让 `CLASSIC_REFERENCES`（`rsi14: 30/70`）随 `references` 一起成为唯一真源。
   但 spec §14.3 规则 3 明确「参考线取自目录的 `reference`，仅 `adx14` 的第二条 50 由目录外补入」——
   `rsi14` 的 30/70 **没有 spec 授权**。A 会把一个无授权的定义固化成产品行为。
3. **D5 修不好**：`buildStudioPaneModel(chart, …)` 的入参里**没有** `dataset.indicators`，
   经典三件永远是 `series = []`（`:142-143`）。「传入真实 `indices`」无法修复 D5，只能改签名或删分支。

### 评审 7 · 最终推荐修复（唯一）

> **推荐：C′ ——「按该根切片 + 只传当前根 + 空区间守卫」三件事作**一次原子提交**，
> 并顺手删除模型侧的经典三件死分支。B 降级为后续可选项，A 明确推迟。**

三步（同一次提交）：

1. `web/lib/studioPaneModel.ts:167` 改为按该根切片：
   ```ts
   studioPercentile(
     series.slice(0, lastIndex === null ? 0 : lastIndex + 1), value)
   ```
   `lastIndex === null` 时长度为 0，仍返回 `null`，**不改变现有生产输出**（仍为 `null`），只修正口径。
2. `web/components/chart/CandleChart.tsx:167` 的 `[]` 改为只传当前根（`[cursor]`），并让
   `detectEmpty`（`studioPaneModel.ts:108-115`）增加早返回 `if (!points.length) return null;`。
   ①与②必须同一提交，否则触发新回归风险 1。
3. 删除 `studioPaneModel.ts:49-53` 的 `CLASSIC_REFERENCES` 与 `:142-143` 的经典分支，
   让 `paneReferenceLines` 对非 studio key 返回 `[]`。经典三件的呈现**唯一归属 `IndicatorStudioPanel.readSlot`**
   （它已读 `dataset.indicators`，见 `IndicatorStudioPanel.tsx:52-53`），从而消灭 D2 与 D5，而无需给模型新增数据源。
4. 在 `web/tests/studioPaneModel.test.ts` 增加**交叉断言**：同一根上
   `buildStudioPaneModel(...).caption` 的分位数值 === `readSlot(...).percentile`。
   （`readSlot` 目前未导出，测试可改为断言 caption 在 `lastIndex < 119` 时**不含**「分位」，在 `>= 119` 时含。）

**为什么这是最小且正确的修复：**

- **最小**：1 行口径 + 1 行调用点 + 1 个 guard + 删除 2 段死码；不动另外 7 处本就正确的调用点，
  不动 `studioPercentile` 的签名，也就不会牵连 `indicatorStudio.test.ts:216-218` 那三条断言。
- **方向正确**：把模型对齐到后端权威口径（`indicator_studio.py:383-385` 的 as-of 语义），panel 保持不动。
  报告把 panel 当待修一侧是反的。
- **消除前视泄漏**：这是比「两处读数不同」严重得多的问题——用未来 K 线给当期打分。
- **不固化死分支**：删除而非迁移经典三件，避免把无 spec 授权的 `rsi14: 30/70` 升格为真源。
- **有护栏**：交叉断言把「同一根分位必须相等」变成未来护栏（`CLAUDE.md` §七「被发现的回归 bug 要变成未来的护栏」）。
- **可回退**：三步纯前端、无数据写入、无 schema 变更；回退即还原 3 处并恢复 1 段常量。
  `CLAUDE.md` 三条架构不变量（单 worker / Alembic 唯一真源 / 后端→前端依赖方向）均不受影响。

**为什么不选 B 作为第一步**：8 处调用点里 7 处已正确，为 1 处不可达的缺陷重写签名并改 12 条断言，
工作量与回归面不成比例。只有当**第二次**出现同类误用时，才值得把 `window` 收为模块私有并引入
`studioPercentileAsOf(series, index)`；届时 7 处调用会自然收敛。

**为什么不选 A（现在）**：见评审 6 的新回归风险 2 与 3——会连同 `rsi14` 30/70 与经典三件 `no_data` 一起固化为唯一真源。

**未决问题（需产品决策，不应由实现者默默选择）**：`rsi14` 的参考线最终用 `50`（单中轴，与本项目
`panicIndex`/`sentimentIndex` 的 `reference=50.0` 惯例一致）还是 `30/70`（教科书超买超卖）。
C′ 的删除方案让这个决策暂时不发生（经典三件参考线归 panel 硬编码 `50`），若将来要加 30/70，
应走「先改 spec、再改 panel」的正序，不要从死分支里复活。

---

## 实施过程发现的方案缺陷

本节由实施节点追加。C′ 已按 §评审 7 落地并通过全部门禁，但下面三条是**评审结论本身**的缺陷或与仓库现状的偏差，
均已按修正后的做法实施，冲突处以本节为准。凡未列出的部分，评审结论成立。

### 实施发现 1 · `readout.reference` 是死字段：评审「面板硬编码 50」的前提不成立

§评审 7 第 3 步的理由写着「经典三件的呈现唯一归属 `IndicatorStudioPanel.readSlot`（`rsi14` 取 50 中轴）」，
§评审 6 的未决问题也据此展开。**但 `SlotReadout.reference` 在生产上没有任何消费者**：

```text
grep -r "readout\.reference" web/   → 无匹配
web/components/chart/IndicatorStudioPanel.tsx:87:  reference: definition.reference ?? null,
```

`readSlot` 把 `reference` 算出来、写进结构体，然后**从未被渲染**。因此 D2 的真实分歧不是「模型 30/70 vs 面板 50」，
而是**两份 `30/70` 与一份无人读取的 `50`**：

| 定义 | 位置 | 是否驱动渲染 |
|---|---|---|
| `CLASSIC_REFERENCES` | `studioPaneModel.ts:49-53`（已删） | 仅经 `references` → `controller.setReferences`，且经典键被 `isStudioKey` 过滤而不可达 |
| `levels` 表 | `ChartController.ts:430-432` `{rsi14:[30,70], kdjK:[20,80], macd:[0]}` | **是**，这是用户真正看到的那一组 |
| `readSlot().reference` | `IndicatorStudioPanel.tsx:61,87` | **否**，无消费者 |

**影响**：C′ 第 3 步删除 `CLASSIC_REFERENCES` 是正确的（死码、且无 spec 授权），但它**没有**消除 D2 的可见分歧，
因为第三份副本 `ChartController.levels` 才是渲染真源，而它与「面板 50」的对照关系本身是虚构的。
**未做**：`ChartController.levels` 不在 C′ 声明的改动面内（约束「不改无关代码」），且它现在是经典三件的**唯一**参考线来源，
删掉会让 `rsi14` 副图彻底失去超买超卖刻度。修 D2 的正确做法是先定 spec（见本节未决问题），再改 `levels`。
据此更正 §评审 6「未决问题」的表述：决策点在 `ChartController.ts:431`，不在 `IndicatorStudioPanel`。

### 实施发现 2 · `detectEmpty` 守卫修好了 `emptyReason`，却没修 `caption`（漏改）

§评审 7 第 2 步只要求 `detectEmpty` 增加 `if (!points.length) return null;`。实施后 `emptyReason` 确实不再谎报，
但**同一份谎话仍从 `caption` 输出**：`buildCaption` 在 `value === null` 时无条件返回
`「{short}｜当前区间无有效读数」`（`studioPaneModel.ts:127`）。这正是 §评审 6 警告的
「无观察区间 ≠ 无数据」——评审给出了原则，却没有把它落实到第二个输出通道。

实证：补完守卫后跑归档脚手架，`emptyReason` 断言通过、`caption` 断言仍失败。

```text
× D4 未给观察区间不再谎报 null_series
  expected '恐慌指数｜当前区间无有效读数' not to contain '当前区间无有效读数'
```

**修正**：`buildCaption` 增加 `hasObservation` 形参（默认 `true`，保持既有调用语义不变），
`indices.length === 0` 时返回 `「{short}｜未给观察区间」`。这是 C′ 第 2 步的必要补全，不是新功能。

### 实施发现 3 · 「只传 `[cursor]`」会把轴域重推绑到十字线上（§评审 6 资源约束漏项）

§评审 7 第 2 步字面要求把 `CandleChart.tsx:167` 的 `[]` 改成 `[cursor]`。但该调用点在
`useStudioPaneOverrides` 的 `useEffect` 内，其作用是推 `setDomain` / `setReferences`——
**轴域与参考线是槽位级量，与光标无关**。把 `cursor` 写进依赖数组，等于每次移动十字线都重推
`setDomain` → `repaintSlots()` → `scheduleLayout()`，而紧邻的注释正写着该 effect 存在的目的就是
「不要反复触发重绘（spec §14.7 资源约束）」。§评审 6 的边界审计只检查了「并发 / 生命周期」与「错误路径」，
没有覆盖「把光标引入依赖」这一项。

**修正**：传**末根** `rootIndex = [dataset.bars.length - 1]`（用 `useMemo` 只依赖 `bars.length`），
而非 `[cursor]`。三点理由：

1. 满足评审的真实意图——「真实下标而非 `[]`」，从而让 `emptyReason` 有意义；
2. 不新增任何重绘：依赖仍是「数据集 + 偏好」，十字线移动不触发；
3. 规避 §评审 6 自己列出的错误路径风险——末根恒在界内，长度与 `studio` 序列一致（`chartDataset.ts:235`
   校验 `values.length === count`），不会因越界让 `buildStudioPaneModel` 返回 `null` 而**丢掉固定轴域**
   （`setDomain(null)` 会 `slotDomains.delete`，固定轴退回自适应，属于可见回归）。

副作用：`caption` 的观察区间因此是末根，`emptyReason` 同理。这与它的实际消费者（无）一致，
且比「随光标变化的槽位级空态」更符合语义——空态描述的是「这条线有没有数据」，不是「光标这根有没有值」。

### 实施结果与验证

改动面（4 个文件，均为 C′ 声明范围）：

| 文件 | 改动 |
|---|---|
| `web/lib/studioPaneModel.ts` | 分位按 `windowEnd` 切片；`detectEmpty` 空区间守卫；`buildCaption` 区分「未给区间」；删 `CLASSIC_REFERENCES`；`paneReferenceLines` 对经典键返回 `[]` |
| `web/components/chart/CandleChart.tsx` | 调用点 `[]` → `rootIndex`（末根），并 `useMemo` 固定身份 |
| `web/tests/studioPaneModel.test.ts` | 新增 4 条回归护栏（D1 同源、D1b 无分位、D4 空区间、经典键无参考线） |
| `docs/diagnoses/studio-pane-model-divergence/repro_studio_divergence.test.ts` | 脚手架由「断言缺陷」改为「断言修复后口径」，4 条全绿 |

验证（实测）：

```text
npx vitest run tests/studioPaneModel.test.ts   → 17 passed
npm --prefix web run typecheck                  → exit 0
npm --prefix web run lint                       → exit 0
npm --prefix web run test                       → 119 files, 1711 passed | 1 skipped
```

用例数由改动前基线 1609 增至 1711，满足 `CLAUDE.md`「实测数量不得低于改动前」。
复现脚手架在修复前 4 条全绿（= 缺陷存在），修复后按新口径 4 条全绿（= 缺陷消失）。

**未变的既有行为**：`domain` / `ticks` 的算法未动；`studioPercentile` 签名未动（8 处调用中 7 处本就正确，
故未采纳方案 B）；后端 `indicator_studio.py` 未动；无 schema 变更，三条架构不变量均未触碰。
