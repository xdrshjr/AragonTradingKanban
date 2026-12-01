# K 线面板（左栏）与研报面板（右栏）样式不统一 + 拖拽缩窄后被遮挡 — 诊断分析

- 日期：2026-12-01
- 范围：`/[symbol]` 工作台左栏 K 线面板（`.chart-workbench`）与右栏投研报告面板（`.report-panel`）
- 结论级别：已复现，两处根因分别定位到具体 CSS 规则与组件结构，均带实测数字
- 本节点不写修复代码，仅给候选方案与推荐

---

## 1. 问题描述

用户打开某个标的的研报界面后提出三条（原文）：

1. **样式统一**：左侧 K 线图容器的背景色、上方按钮样式，与右侧研报展示区域的背景色与按钮样式不统一；
   需要把左侧调成与右侧同一套样式与规格。
2. **交互优化**：用户拖拽中线缩小左侧 K 线容器时，对应的样式调整需要正常显示，而不是像现在这样直接被遮挡。
3. **其他完善**：用户没考虑到的情况，由实施方补齐。

把「不统一」与「被遮挡」各拆成可测量的条目，其余都是观感后果：

| 编号 | 症状 | 归属 | 实测证据（§3） |
| --- | --- | --- | --- |
| S1 | 左栏底色是**画布色**，右栏是**一级面**色：亮色 `#fbfaf7` vs `#ffffff`，暗色 `#0b0c0e` vs `#121316` | 底色层 | §3.1 |
| S2 | 左栏按钮 40×40 / 4px 圆角 / 11px 字号 / `border-subtle`；右栏 28px 高 / 6px 圆角 / 12px 字号 / `border-control` | 控件令牌 | §3.2 |
| S3 | 左栏的分段控件源码写的是 `h-6`（24px），实际渲染 40px——被一条**无层级（unlayered）**的触摸热区规则撑大，整组 44px 高 | 令牌被覆盖 | §3.3 |
| S4 | 左栏自绘 `border-right` 1px + 分隔条 1px ＝ **2px 双线**；右栏没有左边框 | 分隔线 | §3.4 |
| S5 | 读数区 `height: clamp(180px,24dvh,240px)` 是**固定块高**，而 3 列布局下内容 232px ⇒ **静默裁掉 44px**，屏幕上是一行被切一半 | 容纳 | §3.5 |
| S6 | 上一条在 hover 到早期缺数柱时恶化成内容 412px（裁 224px），因为指标行从 46px 涨到 181.8px | 容纳 | §3.6 |
| S7 | 窄栏展开「更多」时工具栏 57px → 307px，把主图 y 从 484.6 推到 **734.6**（视口高 786，主图底 978 已在视口外） | 容纳 | §3.7 |

用户截图 `.agentmesh/attachments/paste-1796121695362.png`（2226×1179 物理像素 ≈ 1484×786 CSS 视口）正是 S1 + S2 + S5 的现场：
左栏底色偏米白、按钮是 40px 大块；读数区在「涨跌幅 / 振幅 / 成交量」这一行被横切成两半，
「成交额」整项看不见，且没有任何滚动提示。

---

## 2. 复现步骤

不需要 Python、不需要数据库、不需要网络、不需要 `aragon` —— e2e 的 fake API 已足够，
它读的是 `api/tests/fixtures/sample_report.json`（单一真源），确定性输出。

### 2.1 起环境（三步，缺一不可）

```bat
:: 终端 1 —— fake API（零依赖 node:http）
cd web
set "FAKE_API_PORT=8010"
node tests/e2e/fixtures/fake-api.mjs

:: 终端 2 —— 前端（生产构建，见下方「环境陷阱」）
cd web
set "NEXT_PUBLIC_API_BASE=http://127.0.0.1:8010"
set "INTERNAL_API_BASE=http://127.0.0.1:8010"
set "AGENT_MODE=mock"
npx next start --port 3010

:: 终端 3 —— 诊断探针（本节点新增，只读、不改被测代码）
cd web
set "PROBE_SHOTS=../docs/diagnoses/kline-panel-style-parity/shots"
node scripts/probe-kline-panel-parity.mjs
```

浏览器打开 `http://127.0.0.1:3010/CN:600519.SH` 与探针结果对照，数字应逐项吻合。

### 2.2 看到 S1 / S2（样式不统一）—— 任意宽度都成立

1. 打开工作台，视线落在左栏 K 线与右栏报告的交界处；
2. 左栏整片底色比右栏**暗一档**（暗色主题）或**偏米白**（亮色主题）；
3. 左栏「日 / 周 / 月」「指标」「更多」是 40px 的大方块，右栏「章节|全文」「v2 最新」「下载 / 追问」是 28px 的细条；
   同一屏里两种控件语言并存，左栏明显「更粗、更笨」。

### 2.3 看到 S5（读数区被切一半）—— 一次性复现

1. 视口高度 ≤ 800px（笔记本默认即是，或把浏览器缩放调到 110%）；
2. 左栏宽度落在 **380–560px**（默认 1484px 视口下它是 504px，命中）；
3. 看读数区（「最新周期 2026-02-10 / 开 / 高 / 低 / 收 …」那一块）：
   最后一行文字被横向切掉一半，`.chart-readout` 内部可滚但**没有可见滚动条**（`offsetWidth - clientWidth = 0`）。

### 2.4 看到 S7（拖拽缩窄后主图被挡住）—— 用户描述的第二条

1. 抓住「调整 K 线与报告宽度」分隔条，往右拖到左栏最窄（≈380px）；
2. 点工具栏右上角的**「更多」**；
3. 结果：工具栏从 57px 长到 307px，主图整体下移 **250px**，主图底边跑到 978px（视口 786px）——
   K 线「消失」了，用户看到的就是「直接被遮挡」。

### 2.5 按比例复现（与断点无关的等价手法）

分辨率与缩放只是把栏宽推进 380–560px 区间的不同手法，效果等价：

| 手法 | K 线栏落到 | 读数区 |
| --- | --- | --- |
| 1484×786（用户截图视口）默认比例 | 504 px | 裁 44 px |
| 1440×760 默认比例 | 490 px | 裁 51 px |
| 1280×860 默认比例 | 432 px | 裁 27 px |
| 浏览器缩放到 125%（1533×813 CSS 视口） | 521 px | 裁约 37 px |
| 1920 宽屏默认比例 | 652.8 px | 5 列，**不裁** |

也就是说：**只有把左栏拖到 560px 以上（或够宽的屏）才不出问题**；笔记本上默认就命中。

### 环境陷阱（本节点实际踩到的，记下来省下一次）

- `web/next.config.ts:7` 打开了 `output: 'standalone'`，所以 `npx next start` 会打印
  `⚠ "next start" does not work with "output: standalone" configuration`。
  本仓库里它**实际仍可用**（本报告全部数字都是这样跑出来的），但更稳的路径是
  `node .next/standalone/server.js`（需自行把 `.next/static` 与 `public` 拷进去）。
- **`npx next dev` 在本机（Node 22.18 / Windows）起不来**：middleware 编译后抛
  `EvalError: Code generation from strings disallowed for this context`（`web/.next/server/middleware.js`），
  180 秒后 Playwright 的 `webServer` 超时。因此 e2e 与探针**必须在生产构建下跑**：
  `npx next build` 之后 `E2E_PRODUCTION=1 npx playwright test`。
  这不是本缺陷的一部分，但会让人误以为「改了没生效」。

---

## 3. 根因分析

### 3.1 S1：左栏是唯一使用 `--bg-canvas` 的面板

整个工作台外壳（顶栏、标列表、研报面板）都用 `--bg-surface-1`（一级面），只有 K 线面板用 `--bg-canvas`（画布）：

```css
/* web/app/globals.css:485-491 */
.chart-workbench {
  container-type: inline-size;
  display: flex; flex-direction: column; height: 100%; min-width: 0;
  overflow: hidden; background: var(--bg-canvas);   /* ← 全站唯一 */
  color: var(--text-secondary); font-size: 11px;
  border-right: 1px solid var(--border-subtle);
}
```

对照右栏（`web/components/report/ReportPanel.tsx:331`）：

```tsx
className="report-panel relative flex h-full min-w-0 flex-col overflow-hidden bg-[var(--bg-surface-1)]"
```

与左栏标列表（`web/components/shell/SymbolRail.tsx:139`）：

```tsx
className="flex h-full min-w-0 flex-col border-r border-[var(--border-subtle)] bg-[var(--bg-surface-1)]"
```

探针实测（`probe-kline-panel-parity.mjs`，1484×786）：

| 主题 | K 线面板 | 读数区 | 研报面板 |
| --- | --- | --- | --- |
| light | `rgb(251, 250, 247)` = `#fbfaf7` | 同左 | `rgb(255, 255, 255)` = `#ffffff` |
| dark | `rgb(11, 12, 14)` = `#0b0c0e` | 同左 | `rgb(18, 19, 22)` = `#121316` |

结论：`--bg-canvas` 的语义是「页面底板」（`body` 用它，`globals.css:140`），
一级面才代表「一块面板」。K 线面板自认为是底板，于是它看起来像**不属于这个外壳**，
这也是用户在截图里感到「左边是另一个界面」的直接原因。

### 3.2 S2：两栏各有一套按钮令牌，且左栏那套被放大了一档

左栏（`web/app/globals.css:516-522`）：

```css
.chart-tool-button {
  display: inline-flex; align-items: center; justify-content: center;
  min-height: 40px; padding: 3px 7px; border-radius: 4px;
  border: 1px solid var(--border-subtle); cursor: pointer;
  background: var(--bg-surface-1); color: var(--text-secondary);
  white-space: nowrap; font-size: 11px;
}
```

右栏（`web/app/globals.css:728` + `web/components/ui/Button.tsx:33-36`）：

```css
.report-actions button { min-height: 28px; white-space: nowrap; }
```

```ts
const SIZES: Record<ButtonSize, string> = {
  sm: 'h-7 px-2.5 text-[12px] gap-1.5 rounded-[var(--radius-sm)]',   // 28px / 12px / 6px
  ...
```

探针实测（同一屏、同一主题、同一次渲染）：

| 令牌 | 左栏（K 线） | 右栏（研报） | 差异 |
| --- | --- | --- | --- |
| 高度 | 40 px | 28 px（`reportButton`）/ 26.4 px（`reportTab`） | +12 px |
| 圆角 | 4 px | 6 px | 半径语言不同 |
| 字号 | 11 px | 12 px | 左小右大，反向 |
| 边框色 | `--border-subtle`（`rgba(255,255,255,.06)`） | `--border-control`（亮 `#78857b` / 暗 `rgb(119,129,139)`） | 左几乎看不见，右清晰 |
| `min-width` | 40 px（见 §3.3） | 无 | 单字按钮被撑成方块 |

也就是说：**左栏的控件一律比右栏更高、更宽（40×40 vs 28 高）、边框更淡、字更小**，
两种体系并排时人眼会判定「左边不是一个界面」——这正是用户的原话。
注意左栏并不是「更精致」：它同时**更大**（40 > 28）又**更弱**（边框几乎不可见、字更小），
所以既不像工具按钮、也不像信息芯片，是三种形态里最难读的一种。

### 3.3 S3：一条无层级规则把分段控件从 24px 撑成 40px

```css
/* web/app/globals.css:497-499 */
.chart-workbench button, .chart-toolbar summary, .chart-settings button {
  min-height: 40px; min-width: 40px;
}
```

而分段控件（`web/components/ui/Tabs.tsx:101-107`）自己声明的是 24px：

```tsx
size === 'sm' ? 'h-6 px-2 text-[11.5px]' : 'h-7 px-2.5 text-[12.5px]',
active ? 'bg-[var(--bg-surface-3)] text-[var(--text-primary)]' : '...',
```

`h-6` 属于 Tailwind 的 `@layer utilities`，而上面那条写在**未分层**的普通 CSS 里。
按 CSS 级联层规则，**未分层规则优先于任何 `@layer`**，于是 `min-height: 40px` 覆盖了 `height: 24px`：

> **评审更正（机制，见 §9.1.2）**：这条归因不成立，但结论不变。
> 实测把同一条 `min-height: 40px` **分别**写进 `@layer utilities` 与未分层，两者算出的
> `height` **都是 40px** —— 真正生效的是 CSS 基本规则「`min-height` 会压过更小的 `height`」，
> 与级联层无关。这不改变 S3 的结论，却改变了修法推演：**不要**去调层顺序，
> 只能撤掉 / 收窄那条 blanket `min-height`（§9.3 的 A-3′）。

| 元素 | 源码声明 | 实测渲染 |
| --- | --- | --- |
| `Segmented` 单个段（日 / 周 / 月） | `h-6` = 24px，`rounded-[5px]`，`text-[11.5px]` | **40 × 40**，圆角 5px |
| `Segmented` 外壳（`[role=group]`） | `p-px` 包一层 | **44 × 126** |
| `.chart-studio-clear`（副图清除 `×`） | `font-size: 13px; padding: 2px 4px`（`globals.css:636`） | **40 × 40** |

同一条规则也解释了为什么左栏**没有一处**能出现 28px 的紧凑控件：
只要它是 `.chart-workbench` 里的 `<button>` 或 `<summary>`，最小就是 40px。

> 这条规则的来历是正确的（`docs/plans/professional-kline-workbench/spec.md:150`：
> 「所有触控按钮热区至少 40 px，图标视觉尺寸可小于热区」）。
> **缺陷不在 40px 这个数字，而在于它被写成「几何尺寸」而不是「热区」**——
> spec 明说「视觉尺寸可小于热区」，实现却让视觉尺寸＝热区。

### 3.4 S4：接缝处画了两条线

`AppShell.tsx` 给 K 线栏插了一条 1px 分隔条（`web/components/shell/AppShell.tsx:463-476`）：

```tsx
{!klineCollapsed && widths.kline > 0 && activeInstrument ? (
  <>
    <div data-print="hide" ref={setDesktopTarget} style={{ width: widths.kline }} className="min-w-0 shrink-0 max-[1280px]:hidden" />
    <Splitter className="max-[1280px]:hidden print:hidden" label={copy.a11y.dragChart} ... />
  </>
) : null}
```

而 `.chart-workbench` 自己还画了 `border-right: 1px solid var(--border-subtle)`（`globals.css:490`）。
探针实测几何：

```
chartRight = 728.4  →  Splitter [728.4, 729.4)  →  reportLeft = 729.4
```

即**两条 1px 的线紧挨着**（`border-subtle` + 分隔条 `border-subtle`），接缝 2px；
右栏一侧没有左边框，所以这条 2px 只在左栏一侧「加粗」。标列表同理
（`SymbolRail.tsx:139` 的 `border-r` + `AppShell.tsx:452-461` 的分隔条）。
底色不一致时这条双线不明显，一旦按 §6 把底色统一，它会变成**唯一可见**的分隔，2px 就偏粗了。

### 3.5 S5：读数区是「固定块高」，而列数是容器驱动的三档

```css
/* web/app/globals.css:544-547 */
.chart-readout { padding: 7px 10px; position: sticky; top: 0; z-index: 4;
  background: var(--bg-canvas); height: clamp(180px, 24dvh, 240px);
  flex-shrink: 0; overflow: auto;
  border-bottom: 1px solid var(--border-subtle); }
```

列数三档（`globals.css:551-553` / `669-674`）：

```css
.chart-readout-grid { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); ... }

@container (max-width: 560px) {
  .chart-readout-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }
}
@container (max-width: 340px) {
  .chart-readout-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
```

于是同一份 10 项读数（开/高/低/收/前收/涨跌/涨跌幅/振幅/成交量/成交额）在不同栏宽下需要不同行数。
因为 `.chart-workbench` 自己就是容器（`globals.css:486` 的 `container-type: inline-size`），
**只要栏宽 ≤560px 就切到 3 列**，10 项要 4 行、网格从 69px 涨到 142.9px，而块高还是 `24dvh`：

| 场景（探针实测，均为未拖拽的默认比例，末行除外） | 栏宽 | 列数 | 网格高 | 内容总高 | 块高 | 裁切 |
| --- | --- | --- | --- | --- | --- | --- |
| 1600×900 | 544 | 3 | 142.9 | 232 | 216.0 | **17 px** |
| 1484×786（用户截图视口） | 504 | 3 | 142.9 | 232 | 188.6 | **44 px** |
| 1440×760（矮屏笔记本） | 490 | 3 | 142.9 | 232 | 182.4 | **51 px** |
| 1280×860 | 432 | 3 | 142.9 | 232 | 206.4 | **27 px** |
| 1484×786，分隔条按 `End` 拖到最宽 | 801 | 5 | 69.0 | 179 | 188.6 | **0 px** |

一句话：**裁切与栏宽无关，与「是否 ≤560px」有关**——只有把左栏拖到 560px 以上（或 1920 宽屏下默认 652.8px）
才会出现 5 列、内容才装得下。1366 / 1440 / 1484 / 1533 这些主流笔记本默认就落在 3 列区间，**默认即受损**。

被裁的不是「留白」，是**一整行文字的下半截**——探针逐行量出底边超出容器：

```
读数区：css 高度 188.625px，内容 232px ⇒ 裁掉 44px（3 列；heading 16 / grid 142.9 / 指标行 46.2）
  ⚠ 被裁的行底边超出容器：[36.5]px
```

这与用户截图里「涨跌幅 / 振幅 / 成交量」一行被横切、下面「成交额」整项消失完全对应。

**为什么它没有滚动条提示**：`overflow: auto` 生效，但全站滚动条被改成 thin + 透明轨道、
且此环境下 `offsetWidth - clientWidth = 0`（无占位），视觉上完全看不出「下面还有内容」。

### 3.6 S6：「固定块高」本身是为了压住另一个问题（I-03），不是随手写的

`docs/plans/professional-kline-workbench/spec.md:1086-1096` 记录了 I-03：

> hover 从最新周期移到早期缺数据的柱时，历史不足文字与状态按钮使**主图 canvas 从 y=345.69 移到 y=392.29**
> （下移 46.60px）……修订：读数使用仅随视口变化的固定块高度 `clamp(180px,24dvh,240px)`

探针复算这条不变量的**真实变化量**（1484×786）：

```
hover 到早期缺数柱：
  heading 16 → 40 px，指标行 46.2 → 181.8 px，hint [] → [16]，内容总高 232 → 412 px
```

结论有两条，缺一不可：

1. 固定块高**确实**把 canvas 位移压到了 0（这是它的功劳，不能直接删）；
2. 但它把 412−188.6 = **224px 的内容藏进了不可见区域**——
   「主图不跳」是用「读数不完整」换来的。这是当前的隐性债，也是用户「样式调整不正常显示」的另一半。

因此任何修复都必须**同时**满足：
（a）块高不随 hover 变（I-03）；（b）380–560px 下内容完整可见（本缺陷 S5）。
只满足其中一条的改法都会被另一条打回去（§6 的候选方案要按这把尺子筛）。

### 3.7 S7：窄栏下的「更多」是**在流内**展开的 `<details>`

```tsx
/* web/components/chart/ChartToolbar.tsx:205-212 */
{isWide ? <div className="chart-toolbar-actions">
  <ToolControls {...props} /><ViewControls {...props} />
  <LocateControl {...props} /><MoreControls {...props} />
</div> : <details className="chart-toolbar-more">
  <summary className="chart-tool-button">更多</summary>
  <div className="chart-toolbar-actions">
    <WindowControls {...props} /><ToolControls {...props} />
    <ViewControls {...props} /><LocateControl {...props} />
    <MoreControls {...props} />
  </div>
</details>}
```

`isWide` 的判据是**容器宽度 ≥ 560px**（`ChartToolbar.tsx:183`），
而 40px 的触摸尺寸（§3.3）让 4 组控件在窄栏里要折成 4 行（加上首行共 5 行）：

```
工具栏：more-closed 高 57px → more-open 高 307px（max-height 353.7px，未触发自滚）
主图 y：484.6 → 734.6（下移 250px）；主图高 243.7 ⇒ 底边 978.3 > 视口 786
```

也就是说：主图**不是被浮层盖住，而是被推到了视口外**。
`.chart-toolbar` 上那条 `max-height: 45dvh; overflow-y: auto`（`globals.css:506-508`）
在 786px 视口下是 353.7px，比 307px 还大，**所以连自滚都不会触发**——
它既没有把主图保住，也没有给自己留退路。这条 max-height 是按「让工具栏可滚」写的，
但真正的场景（窄栏 + 展开）里它是失效的。

### 3.8 为什么现有测试没拦住

- `web/tests/e2e/appearance.spec.ts:302-341` 量的是**对比度**（label / value / pressed / 日期边框 / 线），
  不量两栏令牌是否同源，也不量读数是否被裁；
- `web/tests/e2e/chart.spec.ts:171-183` 用 `.chart-readout` 的 `clientHeight` 算滚动位置，
  **恰好依赖「读数区可滚」**这个事实，却没有断言「内容不被静默裁掉」；
- `web/tests/e2e/appearance.spec.ts:153-248`（报告页头重排）只覆盖右栏，左栏没有对等断言；
- 没有任何断言覆盖 `.chart-readout` 的 `scrollHeight == clientHeight`，
  也没有断言「工具栏展开前后主图 y 不变」。

即：**缺陷活在测试的盲区里**——现有断言守的是「没有更坏」，不是「按规格好看」。

---

## 4. 影响面

| 面 | 是否受影响 | 说明 |
| --- | --- | --- |
| 所有 `/[symbol]` 工作台用户 | 是，**100% 可见** | 左栏底色与按钮是首屏一进来就看见的 |
| 窄栏 / 笔记本 / 125% 缩放 | 是，**读数被裁** | 栏宽落在 380–560px 即命中（默认 1484 视口下 504px，命中） |
| 桌面宽屏 ≥1280px 且栏宽 >560px | 部分 | 读数不裁，但底色与按钮仍不统一 |
| `?view=full` 全文阅读 / 重新生成 / 追问 | 否 | 右栏内部逻辑，未触碰 |
| 移动端 <1280px | 否（但相关） | K 线转抽屉，抽屉容器用 `--bg-canvas`（`AppShell.tsx:517`），与面板同病 |
| 触摸设备（`≥40px` 热区） | 反向影响 | 修 S2/S3 时若直接改小尺寸，会破坏 spec §4.1 的 40px 热区 |
| 导出 PNG / CSV | 是（配色） | `PricePanel.tsx:265` 的 `background` 取 `--bg-canvas`，底色改动会连带改变导出图底色（需一并复核） |
| 报告导出 HTML / MD | 否 | 走后端 `api/app/services/exporter.py`，不读这两栏的样式 |
| 后端 / 契约 / 数据库 | 否 | 纯前端样式与容纳模型 |

---

## 5. 候选方案

### 方案 A：把左栏并入右栏的令牌体系（视觉统一，最小侵入）

1. `.chart-workbench` 的底色 `var(--bg-canvas)` → `var(--bg-surface-1)`（`globals.css:488`），
   与 `.report-panel` 同源；同时把读数区底色从 `--bg-canvas` 改为透明（继承面板），
   并在 `.chart-readout` 只保留 `border-bottom`，去掉「这一块也是画布色」的第二层底。

   > **评审更正（见 §9.1.2）**：这里第二句「改为透明」**不可行**，必须改成「改为 `var(--bg-surface-1)`」。
   > 依据：`.chart-readout` 是 `.chart-scroll-body` 里的 `position: sticky; top: 0`（`globals.css:544-547`），
   > 滚动时它就盖在主图上；透明底会让 K 线直接透到读数文字背后
   > （实测截图 `shots-review/readout-sticky-transparent.png` vs `readout-sticky-opaque.png`）。
   > 读数区必须保持**不透明**，只是把画布色换成面板色。
2. `.chart-tool-button` 换成与 `.report-actions button` 同一套令牌：
   28px 高 / 6px 圆角 / 12px 字号 / `--border-control` 边框。
3. 把 blanket 40px 规则（`globals.css:497-499`）从「几何尺寸」改为「热区」：
   `.chart-tool-button { min-height: 28px }` + `::after { position:absolute; inset:-6px }`（或
   `::before` 透明扩张），**热区仍是 40×40**，视觉是 28px；
   并把它从「所有 button」收窄到只作用于 `.chart-tool-button`，让 `Segmented` 恢复 `h-6`（24px）、
   `.chart-studio-clear` 恢复 13px 的 `×`。

### 方案 B：只统一底色（最小工作量）

只做 A-1，不碰按钮与热区。底色一致了，「左栏不像本界面」消失；
但用户原话里的「按钮样式不统一」没解决，S3 的 40×40 分段控件也还在。

### 方案 C：重排「容纳模型」（解决被遮挡）

1. **读数区**：`height` 改成按列数的两档，并且**优先压内容、其次抬块高**：
   - 5 列（>560px）：内容 179px，沿用 `clamp(180px,24dvh,240px)`（现状已够，不动）；
   - 3 列（≤560px）：内容 232px。两条路——
     （i）只抬块高到 `clamp(232px,30dvh,264px)`：最小改动，但主图白白少 44px；
     （ii）先把内容压到约 191px（heading 16 + grid 143 + 指标行**单行** 18 + 内边距 14），
     再用 `clamp(200px,26dvh,240px)`：推荐这条，因为主图才是这一栏的主角。
   - 内容侧的压缩点：指标行（`.chart-readout-indicators`，hover 时 46.2 → 181.8px）改**固定单行 + 溢出省略**；
     历史不足的 hint 从「占流的一行」改成「叠加在 heading 右侧的小字」。
   - 无论走哪条，块高都必须**只随视口与列数变，不随 hover 变**（守住 I-03）。
2. **「更多」浮层化**：把 `<details>` 在流内展开（`ChartToolbar.tsx:205-212`）改成浮层，
   复用仓库已有的定位件 `web/components/report/ReportPopover.tsx`（floating-ui + `flip` / `shift` / `size`，
   已有焦点陷阱与 Esc 处理），展开时**不再推动主图**。
3. **去掉失效的 `max-height: 45dvh`**（`globals.css:508`）：浮层化之后工具栏不再需要自己滚；
   留在原地只会继续制造「要么自滚、要么顶掉主图」的二选一。

### 对比表

| 维度 | 方案 A（令牌统一） | 方案 B（只改底色） | 方案 C（容纳模型） |
| --- | --- | --- | --- |
| 解决用户第 1 条（样式统一） | ✅ 底色 + 按钮 + 热区 | ⚠️ 只解决底色 | ❌ |
| 解决用户第 2 条（拖拽被遮挡） | ❌ | ❌ | ✅ 读数与工具栏两条都解 |
| 守住 spec §4.1 的 40px 热区 | ✅ 用伪元素扩张 | ✅（未改） | ✅（未改） |
| 守住 I-03（canvas y 不随 hover 变） | ✅（未触碰块高） | ✅ | ⚠️ 必须用「按列数常量 + 内容压缩」实现，不能用内容自适应 |
| 改动文件数 | 2（`globals.css`、可能 `ChartToolbar.tsx`） | 1（`globals.css`） | 3–4（`globals.css`、`ChartToolbar.tsx`、`ChartReadout.tsx`，可能新增 `ChartPopover`） |
| 侵入性 | 中 | 极小 | 中–高 |
| 回归风险 | 低–中（对比度断言、导出 PNG 底色） | 低 | 中（chart.spec 的读数滚动断言、I-03 的 bbox 断言） |
| 工作量 | 中（约 60 行 CSS + 3 处组件） | 小（1 行） | 中–高（浮层要重做定位与键盘） |
| 可独立发布 | ✅ | ✅ | ✅ |

---

## 6. 推荐

**A + C 分两阶段落地，先 A 后 C。** 理由：

1. 用户两条诉求分别落在「视觉层」与「容纳层」，两类根因无重叠（§3.1–3.4 vs §3.5–3.7），
   合并成一个改动会让任何一条回归都定位不到原因；
2. A 只动颜色与令牌，能在「不改任何布局算法」的前提下消掉 S1/S2/S3/S4，
   并且把 C 的前置条件（底色统一后 2px 双线才显形）顺手暴露出来；
3. C 必须同时满足 I-03 与 S5/S7，是最容易被「顺手改成内容自适应」而踩雷的一块，
   值得单独一轮 + 独立断言。

### 落地顺序

| 阶段 | 动作 | 断言（机器化） |
| --- | --- | --- |
| A-1 | 左栏底色 → `--bg-surface-1`；读数区底色改继承 | `getComputedStyle('.chart-workbench').backgroundColor === getComputedStyle('.report-panel').backgroundColor`（亮/暗各一次） |
| A-2 | `.chart-tool-button` 令牌对齐右栏 | 左栏按钮 `height === 28`、`borderRadius === '6px'`、`fontSize === '12px'`，且边框解析后颜色 === `--border-control` 的计算值（亮色 `#78857b`） |
| A-3 | 40px 热区改伪元素，收窄 blanket 规则 | `Segmented` 单段 `height === 24` 且命中区 ≥40；`.chart-studio-clear` `height < 20` 且命中区 ≥40 |
| A-4 | 去掉左栏 `border-right`（分隔线只由 Splitter 提供） | `.chart-workbench` 的 `borderRightWidth === '0px'`，且接缝 `reportLeft - chartRight === 1`（只剩分隔条） |
| C-1 | 读数区块高按列数两档 + 内容压缩 | `380 ≤ 栏宽 ≤ 560`、`786` 高视口下 `.chart-readout` 的 `scrollHeight - clientHeight === 0` |
| C-2 | hover 早期缺数柱前后 canvas y 不变 | `Math.abs(canvasYAfter - canvasYBefore) ≤ 1`（沿用 `chart.spec.ts` 既有口径） |
| C-3 | 「更多」浮层化 | 展开前后 `canvasY` 差值 `=== 0`，且浮层 `[data-chart-popover]` 完整可见（`boundingBox` 在视口内） |
| C-4 | 窄栏 380px 下浮层不遮住 `更多` 触发器 | 浮层关闭后焦点回到 `summary`（沿用 `ReportPopover` 的焦点归还口径） |

> **评审更正（§9.1.2 / §9.3）**：上表 A-3 与 C-3 的断言各有一处会导致实现失败或断言失效：
>
> - **A-3**：「命中区 ≥40」只在**触控**（`pointer: coarse`）下成立。桌面鼠标端若也铺伪元素热区，
>   隔离夹具实测（28×24 按钮 + `::after{inset:-6px}`）：重叠区间归 **DOM 靠后的那个控件**，
>   `gap: 5px` 时前一个按钮丢 1px、`gap-px` 时丢 5px（≈18% 宽度）；且伪热区只有 **36px 高**，
>   仍不到 spec 的 40px。断言必须拆成两条：粗指针模拟下 ≥40，桌面 ≥24，且**不要**用伪元素。
> - **A-3**：`.chart-studio-clear` 是 `<button>`，同时命中 `globals.css:497` 的 `.chart-workbench button`
>   （特异性 (0,1,1)）。复位规则若用 `:where(button, summary)`（(0,1,0)）会被反向压过——
>   实测按钮高变成内容高 21.2px 而非 28px；必须用同形选择器写在后出现的 `@media` 里。
> - **C-3**：断言里的 `[data-chart-popover]` 目前**不存在**（全仓只有 `ReportPopover` 的
>   `[data-report-popover]`，`globals.css:738-754`）；要么新增该属性，要么改用实现里实际输出的选择器。
>   另外 `globals.css:533` 的 `.chart-toolbar-more[open] { padding-bottom: 3px }` 会在「已浮层化」之后
>   继续把主图推动 3px（实测 Δ=3），必须一并归零才能断言 `=== 0`。

### 建议一并做掉的「其他完善」（用户第 3 条）

| 编号 | 项 | 证据 | 建议 |
| --- | --- | --- | --- |
| O1 | 读数区内部可滚但**无滚动提示** | `offsetWidth - clientWidth = 0`，被裁 44px 无任何视觉引导 | 不要靠滚动条表达「还有内容」：按 C-1 直接让内容装得下 |
| O2 | hover 早期柱时读数内容 232 → 412px | §3.6 | 指标行固定单行 + hint 不占流，把最坏情况压回预算 |
| O3 | `.chart-notice` 用 `--bg-surface-1`、`.chart-footer` 透明、面板用 `--bg-canvas` | `globals.css:541-542`、`582-586`，探针 `backgrounds.notice/footer` | 统一后三者同源（面板 surface-1，分块之间只用 1px 边框分隔） |
| O4 | 移动端 K 线抽屉容器用 `--bg-canvas` | `AppShell.tsx:517` | 与 A-1 同批改成 `--bg-surface-1`，否则「抽屉里又是另一个世界」 |
| O5 | `KLINE_MIN = 320` 导出后**无人使用**，真正生效的是 `KLINE_MIN_PX = 380` | `web/lib/layout.ts:20-21`（全仓仅此处出现 `KLINE_MIN`），`116-123` 用 `KLINE_MIN_PX` | 删除死常量，或把它接进 `computeWidths` 的借用逻辑；双源会把下一个改比例的人带偏 |
| O6 | 导出 PNG 的底色取 `--bg-canvas` | `PricePanel.tsx:265` | A-1 之后导出图底色会变；需在同批更新 `web/tests/e2e/appearance.spec.ts:416-419` 的期望值（`background: 0xfbfaf7 / 0x0b0c0e`），否则「导出图与屏幕不一致」这条 e2e 会直接变红（**不是** `chartExport` 内部断言，评审已核对） |
| O7 | `.chart-toolbar` 的 `max-height:45dvh + overflow-y:auto` 在窄栏展开时**从不触发**（307 < 353.7） | §3.7 | C-3 之后删除；保留等于留了一个「只在极端高度才生效」的隐藏分支 |
| O8 | 左栏 header 内边距 `10px 12px 8px`，右栏 `.report-toolbar` `8px / 8px 12px` | `globals.css:493`、`694-700` | 统一到同一套 8px 栅格，避免「上沿差 2px」这种只能靠肉眼发现的分歧 |
| O9 | **右栏自己在空态也用画布色**：无报告时的 `<section aria-label="投研报告">` 是 `bg-[var(--bg-canvas)]`（`ReportPanel.tsx:313-325`），只有有报告时才切到 `bg-[var(--bg-surface-1)]`（:331） | §9.1.3；评审实测：注入 `/reports` 空响应时该 section 仍为 `rgb(18,19,22)`（走的是有报告分支），代码路径上首屏/生成中的空态会落在 `--bg-canvas` | 与 A-1 同批把空态换成 `--bg-surface-1`，否则「左栏统一了、右栏空态又回到画布色」，同屏仍有第三种底色 |
| O10 | `.chart-readout` 还有第三个分支：`@media (max-height: 600px) { .chart-readout { position: static } }`（`globals.css:675-677`） | §9.1.3 | 改块高/底色时必须一并回归这一档（此时 sticky 关闭，透明底才无害；但按 A-1′ 改成不透明后两档行为一致，反而更简单） |

### 不推荐（明确否决）

- **直接把 blanket 规则改成 `min-height: 28px`**：视觉立刻统一，但触摸热区从 40 掉到 28，
  与 `spec.md:150` 冲突，且窄栏里按钮会重新回到「难点中」的老问题。
- **把读数区改成 `height: auto`（内容自适应）**：直接违反 I-03，
  hover 早期柱时主图会下移 224px——比现在的缺陷更严重（框选起点会落到读数区）。
- **给读数区加「更多」展开按钮**：读数只该读，不该有第二层交互；
  且这类展开会再次引入「块高随状态变」的问题。

### 遗留未解（不阻塞本节点，交实施节点决策）

1. 3 列布局下 10 项读数本身就偏多。是「压成 2 行」还是「3 列但减少 2 项（成交额/振幅）走 title」，
   属于信息取舍，需要产品口径，本节点不擅自决定。
2. C-3 的浮层化是否复用 `ReportPopover`（跨 `report/` 与 `chart/` 目录共用组件）
   会动到「一个组件属于哪个域」的划分，需要评审确认。

---

## 7. 附件

### 7.1 探针（可复算，随仓库保留）

- `web/scripts/probe-kline-panel-parity.mjs` —— 本报告全部数字的来源。
  量：两栏底色、5 类控件令牌、读数区裁切像素与逐行底边、工具栏行数与高度、拖拽四档、hover 早期柱的变化量。
  用法见脚本头部注释与 §2.1。

### 7.2 截图（`docs/diagnoses/kline-panel-style-parity/shots/`）

| 文件 | 内容 |
| --- | --- |
| `light-1484x786-initial.png` | 用户视口下的亮色现状：米白底、40px 方块按钮、读数区被切行 |
| `dark-1484x786-initial.png` | 同上，暗色 |
| `light-1280x860-initial.png` / `dark-1280x860-initial.png` | 1280×860 默认比例：栏宽 432px，被裁 27px |
| `drag-504.png` / `drag-470.png` / `drag-420.png` / `drag-381.png` | 拖拽四档：裁切量全程不变（44px），说明与「拖到多窄」无关、只与列数有关 |
| `more-open.png` | 窄栏展开「更多」：工具栏 307px，主图被推到 y=734.6 |
| `early-bar.png` | hover 到早期缺数柱：读数内容 412px vs 块高 188.6px |

### 7.3 关键数字速查

```
底色      chart=#fbfaf7/#0b0c0e   report=#ffffff/#121316
按钮      chart 40px/4px/11px/subtle   report 28px/6px/12px/control
分段控件  声明 24px → 实际 40px（被 unlayered min-height 覆盖），组高 44px
读数区    块高 188.6px vs 内容 232px（3 列）→ 裁 44px；5 列时内容 179px（720 高视口块高 180）→ 裁 0
hover变化 读数内容 232 → 412px（指标行 46.2 → 181.8）
更多展开  工具栏 57 → 307px，主图 y 484.6 → 734.6（+250px）
接缝      border-right 1px + splitter 1px = 2px
```

---

## 8. 一句话结论

**左栏自成一个令牌体系（画布底色 + 40px 几何热区 + 4px 圆角），而它的「读数区固定块高」
又是为压住 I-03 的 canvas 位移而设、并且只在 5 列布局下成立。**
两条根因叠加，就得到了用户看到的「左边不像同一个界面」+「拖窄之后内容被切、主图被顶走」。
推荐先做方案 A（令牌统一，1 个 CSS 文件为主），再做方案 C（按列数的块高常量 + 「更多」浮层化），
两阶段各自带机器化断言，互不掩盖回归。

---

## 评审结论

> 本节由评审节点追加。作者：senior reviewer。日期：2026-12-01。
> 评审对象：§1–§8 的根因证据、候选方案与推荐。
> 评审方式：**逐条回源码核对 + 独立复算**（不采信原报告数字），复算入口
> `web/scripts/probe-kline-panel-parity-review.mjs`（新增，只读，随仓库保留），
> 结论截图为 `docs/diagnoses/kline-panel-style-parity/shots-review/`。
> 结论一句话：**原报告的「现象—根因」链条成立且可复算；但有 1 条机制归因错误、1 条修法不可行（读数区透明底）、
> 2 条断言写错（`[data-chart-popover]`、`canvasY === 0` 忽略 3px）、2 条取值/引用不可信（伪热区 40px、`chartExport` 位置），
> 另有 5 处漏掉的反例。修正后仍按「A′ + C′ 分两阶段」，且 A′ 是必须做的最小集。**

### 9.0 复核方法与可复算入口

```bat
:: 终端 1（fixture，零依赖）
cd web
set "FAKE_API_PORT=8010"
node tests/e2e/fixtures/fake-api.mjs

:: 终端 2（生产构建；dev 在本机起不来，见 §2 环境陷阱）
cd web
set "NEXT_PUBLIC_API_BASE=http://127.0.0.1:8010"
set "INTERNAL_API_BASE=http://127.0.0.1:8010"
set "AGENT_MODE=mock"
npx next start --port 3010

:: 终端 3（评审复核：复算 + 注入候选修复 CSS 量效果）
cd web
set "PROBE_SHOTS=../docs/diagnoses/kline-panel-style-parity/shots-review"
node scripts/probe-kline-panel-parity-review.mjs
```

评审自己跑了两遍原探针（`probe-kline-panel-parity.mjs`，两轮数字完全一致）与六轮注入实验。
**原报告 §3.5 / §3.6 / §3.7 的每一个关键数字都被我独立复现**（见 §9.6 对照表），
所以「现象与量级」不需要再争；争的是**因果解释**与**修法边界**。

### 9.1 根因证据审计

#### 9.1.1 成立且逐字核对无误的部分

| 原报告断言 | 评审核对（源码 = 行号实测） | 判定 |
| --- | --- | --- |
| S1 左栏是唯一用 `--bg-canvas` 的面板 | `globals.css:488` `background: var(--bg-canvas)`；`ReportPanel.tsx:331` `bg-[var(--bg-surface-1)]`；`SymbolRail.tsx:139` 同 | ✅ 成立（但有反例，见 9.1.3-O9） |
| S2 按钮令牌两套（40/4/11/subtle vs 28/6/12/control） | `globals.css:516-522`、`:728`、`Button.tsx:33-37`、`VersionSwitcher.tsx:98-102`；探针实测 40×40/4px/11px/`rgba(255,255,255,.06)` vs 28/6px/12px/`rgb(119,129,139)` | ✅ 成立 |
| S3 分段控件源码 `h-6` 被撑成 40，整组 44 | `Tabs.tsx:103` `h-6`；`globals.css:497-499` blanket；实测单段 40×40、组 44×126 | ✅ 成立（**机制归因错**，见 9.1.2-①） |
| S4 接缝 2px 双线 | 实测 `chartRight=728.4`、splitter `x=728.4 w=1`、`reportLeft=729.4`、`chartBorderRight=1px`、右栏无左边框 | ✅ 成立 |
| S5 读数区固定块高 ⇒ 3 列静默裁 44px | 实测 188/232/裁 44、逐行底边超出 36.5px；视口表 1600×900(544px,17) / 1440×760(489.6,51) / 1280×860(432,27) / 1533×813(521.2,38) / 1920×1080(652.8,5 列,0) 全部复现 | ✅ 成立 |
| S6 固定块高是为守 I-03 | `spec.md:1086-1096` 原文核对无误；实测 hover 早期柱时块高恒 188 而内容 232→301，canvas y **Δ0** | ✅ 成立（报告说「412 / 指标行 181.8」是**键盘走到最早一根**才出现的极端值，见 9.6 注①） |
| S7 「更多」在流内展开把主图顶走 | `ChartToolbar.tsx:205-212`；实测**拖到 381px 后**展开：工具栏 57→307px、canvas y 484.6→734.6（+250）、底边 978.3 > 视口 786、`max-height` 353.7 未触发 | ✅ 成立（逐像素一致）。注：默认 504px 栏宽下展开是 57→255px、Δ198，方向相同但幅度小一档 |
| 现有测试没拦住 | `chart.spec.ts:170-183` 用 `readout.clientHeight` 算滚动量但不断言不裁；`appearance.spec.ts:302-341` 只量对比度；`appearance.spec.ts:153-248` 只覆盖右栏；全仓无 `scrollHeight == clientHeight` 断言 | ✅ 成立 |
| O5 `KLINE_MIN` 死常量 | `layout.ts:20` 定义，全仓仅 `KLINE_MIN_PX`（:116-117）被使用 | ✅ 成立 |

#### 9.1.2 必须更正的 4 处（会误导实施节点）

**① §3.3 的机制归因错误（结论对、解释错）。**
原报告称「`h-6` 在 `@layer utilities`，未分层规则优先，于是 `min-height` 覆盖 `height`」。
实测把**同一条** `min-height: 40px` 分别写进 `@layer utilities` 与未分层，两者算出的 `height`
**都是 40px**：

```
写入 @layer utilities 的 min-height:40px → height = 40px
未分层的 min-height:40px               → height = 40px
```

真正生效的是 CSS 基本规则「`min-height` 会压过更小的 `height`」，与级联层无关。
**为什么必须改**：按错误机制去修，人会去调 `@layer` 顺序或给 `h-6` 加 `!important`，两条都无效；
正确做法只有一个——撤掉/收窄 `globals.css:497-499` 这条 blanket 规则（§9.3 的 A-3′）。

**② §5 方案 A-1 的「读数区底色改透明」不可行。**
`.chart-readout` 是 `.chart-scroll-body` 内的 `position: sticky; top: 0`（`globals.css:544-547`，
另有 `@media (max-height:600px)` 的 `position: static` 分支 `:675-677`）。透明底会让下方的 K 线
直接透到读数文字背后——实测截图：

```
shots-review/readout-sticky-transparent.png  ← 蜡烛图穿过「开/高/低/收」数字
shots-review/readout-sticky-opaque.png       ← 正确：不透明面板色
```

**修法**：读数区改成 `background: var(--bg-surface-1)`（同面板），只保留 `border-bottom`；
不要删底色。

**③ §5 A-3 的「伪元素补热区」两个数字都不成立（还会制造抢点击）。**
用隔离夹具实测（两个 28×24 按钮 + `::after { inset: -6px }`，逐点 `elementFromPoint`）：

```
gap 1px：A.right−3 命中「B」，A.right−8 命中「A」，间隙中点命中「B」
gap 5px：A.right−3 命中「A」，             间隙中点命中「B」
伪热区高度 = 24 + 12 = 36px（不是 40px）
```

两条结论：
1. **重叠区间归 DOM 顺序靠后的那个控件**——它吞掉整段间隙，并反过来盖住前一个控件的右缘
   （gap 1px 时，前一个 28px 宽的段要丢掉 5px ≈ 18% 的宽度给它）。工具条 `gap: 5px`
   （`globals.css:510`）只丢 1px，可忽略；分段控件 `gap-px`（`Tabs.tsx:87`）丢 5px，属真实误点。
2. **36px 仍达不到 spec 的 40px**（`spec.md:150`）：`-6px` 只对 28px 高的按钮成立，
   对 24px 高的分段段只有 36px；要 40px 得 `-8px`，那会把上面的抢占放大到 7px。

spec 要求的是「**触控**按钮热区至少 40px」，并不要求鼠标端 40px。
**修法**：用指针能力查询分档——`@media (pointer: coarse)` 保留 40px，`@media (pointer: fine)` 复位，
再由 `.chart-workbench .chart-tool-button` 设 28px。实测该写法得到
按钮 28px/6px/12px/`rgb(119,129,139)`、分段 24px、副图清除 `×` 17px（满足 A-3 的 `<20`），
且不引入任何伪元素重叠。

**④ §6 的两条断言会直接失效。**
- `[data-chart-popover]` **全仓不存在**（只有 `ReportPopover` 的 `[data-report-popover]`，
  `globals.css:738-754`）。C-3 断言必须先由实现新增该属性，否则选择器永远为空 → 断言恒真/恒假。
- `globals.css:533` 的 `.chart-toolbar-more[open] { padding-bottom: 3px }` 会在浮层化之后
  继续推动主图 **3px**（实测 Δ=3）。不把它归零，C-3 的 `canvasY 差值 === 0` 一定失败。
- A-3 断言的「命中区 ≥40」必须写在**粗指针模拟**里；桌面端应断言 ≥24（见 ③）。
- O6 指向「`chartExport` 的断言」是错的：真正会红的既有断言是
  `web/tests/e2e/appearance.spec.ts:416-419`（`background: 0xfbfaf7 / 0x0b0c0e`）。
  A-1 改底色后必须同批更新这里，否则 `图表切换外观后保留画布…PNG 使用当前文字与涨跌色` 直接失败。

#### 9.1.3 原报告漏掉的反例与分支（都是「同一屏还有第三种样子」的来源）

| 编号 | 漏项 | 源码 | 影响 |
| --- | --- | --- | --- |
| E-1 | **右栏空态自己也在用画布色** | `ReportPanel.tsx:313-325`：`!doc \|\| !detail` 时是 `bg-[var(--bg-canvas)]`，仅 `:331` 有报告才切 `--bg-surface-1` | 首屏/生成中的空态 ⇒ 左右都是画布色、顶栏是面板色，「三种底色同屏」。只改左栏会让这个组合更刺眼（O9） |
| E-2 | 读数区第三个分支 | `globals.css:675-677` `@media (max-height:600px) { .chart-readout { position: static } }` | 改块高/底色后必须回归短屏；这是唯一「透明底无害」的分支，不统一就会在 600px 高窗口里表现不同（O10） |
| E-3 | 边框取色陷阱 | `globals.css:168-171`：`(button \| select \| textarea \| input).border-[var(--border-strong)]` 被重定向到 `--border-control` | 右栏按钮写的是 `border-[var(--border-strong)]` **类**，实际解析成 `--border-control`（实测 `rgb(119,129,139)`）。若在 `.chart-tool-button` 里写原生 `border: 1px solid var(--border-strong)`，得到的是 `rgba(255,255,255,.12)`——**A-2 断言（等比 `--border-control`）会失败**。必须显式写 `var(--border-control)` |
| E-4 | 左栏基字号 | `globals.css:489` `font-size: 11px` | 「统一字号」若改面板基字号（11→12），读数内容从 232 涨到 242，**反而把裁切从 0 变成 7px**（评审第六轮踩到）。A-2 只能改按钮自身字号 |
| E-5 | 空态/抽屉的底色 | `AppShell.tsx:517` 抽屉、`ReportPanel.tsx:315` 空态 | A-1 若只改 `.chart-workbench`，抽屉里仍是画布色（原报告 O4 已提，但未与 E-1 一起看） |

### 9.2 候选修复审计

**方案 A（令牌统一）**
- 覆盖边界：亮/暗两主题都成立（实测亮色 `--border-control = #78857b`，暗色 `rgb(119,129,139)`，
  两栏取到同值）。
- **最小性**：A-1（底色）+ A-2（按钮令牌）+ A-4（去 `border-right`）是解决用户第 1 条诉求的最小集；
  A-3（热区改造）虽在同一文件，但它是**独立风险源**（见 9.1.2-③），建议单独提交、单独断言。
- **会引入的回归**（都不致命，但必须先改断言，否则「修完更红」）：
  1. `appearance.spec.ts:416-419` PNG 底色期望值（必红，见 9.1.2-④）；
  2. 若同时改面板基字号：读数裁切复活（见 E-4）；
  3. 对比度：实测 A-1 之后 `label/value/active/dateBorder/line` = 暗色 `6.71/16/9.31/4.69/9.17`、
     亮色 `6.18/15.45/7.58/3.86/6.53`，**全部仍满足** `appearance.spec.ts:408-412` 的 4.5/3 阈值，
     所以这一项不是风险（原报告担心的方向是对的，但实测是安全的）。

**方案 B（只改底色）**
- 只解决 S1。用户原话第 1 条含「按钮样式」，只做 B 等于半交付；但作为「A 的第一阶段落点」是合理的。

**方案 C（容纳模型）**
- C-1「块高按列数两档」方向正确，但**报告给的取值不够**：实测默认偏好下 3 列需要
  232px（内容），报告建议的 `clamp(200px,26dvh,240px)` 在 786px 高视口只有 204px
  ⇒ 仍裁 28px；要 `max(236px, 30dvh)` 才归零（实测 235/235、裁 0）。
- C-1 的「内容压缩」不能只写在 CSS 层：最坏情况（早期缺数柱）内容 301px 来自 8 项指标每条
  都带「— 历史不足（需要 20 根，已有 10 根）」长文案（`ChartReadout.tsx:303-310`），
  要真正压下去得改 JSX 文案或换成 `title` 承载。**这属于第二阶段**，不是「顺手」。
- C-3 浮层化方向正确，但**不能复用 `ReportPopover` 到 `chart/` 域**：`ReportPopover` 是
  `createPortal(... , document.body)` + floating-ui（`ReportPopover.tsx:6,54,132`），
  而左栏场景不需要 portal——实测 `.chart-workbench` 是 `overflow:hidden` + `container-type: inline-size`，
  `position: fixed` 的子元素**不会被裁**（实测命中），`position: absolute` 越界部分会被裁。
  结论：用**面板内的 `position: absolute` 浮层**、宽度 `min(360px, calc(100% - 12px))` 即可，
  既满足「不推动主图」，也不引入跨域依赖与 portal 层级问题（实测浮层 `[362,722]×[188,393]`
  完全在栏内与视口内）。
- C-1 的**代价**原报告没算：抬块高不会压扁主图（主图是 `height: clamp(240px,31dvh,460px)`，
  `globals.css:568`，实测恒为 243.7px），但会让整条左栏更依赖 `.chart-scroll-body` 的外层滚动
  （实测外层溢出从 278px 涨到 333px）。这不违反 spec §4.1 的 240px 下限（实测主图仍 243.7px），
  但要在验收里明说「读数变高 = 图表起始位置下移」。

### 9.3 最终推荐修复（单一方案，按序落地）

**结论：采用「A′ + C′ 两阶段」，A′ 先落地并单独发布；C′ 紧随其后。以下 CSS 是我本轮实测通过的收敛版**
（注入到当前生产构建后：按钮 28px/6px/12px/`rgb(119,129,139)`、分段 24px、清除 `×` 17px、
3 列 `235/235` 裁 0、2 列 `313/313` 裁 0、5 列 `239/239` 裁 0、「更多」展开 Δ0、I-03 Δ0）：

**阶段 A′（视觉统一，必须做的最小集，约 25 行 CSS + 1 处 e2e 期望值）**

```css
/* A-1′ 面板底色同源；读数区保持**不透明**（sticky 会盖图表），只换色不删色 */
.chart-workbench { background: var(--bg-surface-1); border-right: 0; }   /* 替代 globals.css:488/490 */
.chart-readout   { background: var(--bg-surface-1); }                    /* 替代 :545 的 --bg-canvas */

/* A-2′ 令牌对齐右栏：28px / 6px / 12px / border-control（**不能**用 border-strong，见 E-3） */
.chart-workbench .chart-tool-button {
  min-height: 28px; padding: 0 10px; font-size: 12px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-control);
}

/* A-3′ 40px 热区只属于触控；鼠标端复位到右栏令牌。必须用**同形选择器** + 后出现的 @media
   （(0,1,1) 的 :where 写法会被 globals.css:497 反压，实测按钮变成 21.2px） */
@media (pointer: coarse) {
  .chart-workbench button, .chart-toolbar summary, .chart-settings button {
    min-height: 40px; min-width: 40px;
  }
}
@media (pointer: fine) {
  .chart-workbench button, .chart-toolbar summary, .chart-settings button {
    min-height: 0; min-width: 0;
  }
}
```

配套两处非 CSS 改动（同批进行）：
1. `ReportPanel.tsx:315` 空态 `bg-[var(--bg-canvas)]` → `bg-[var(--bg-surface-1)]`（E-1/O9）；
2. `AppShell.tsx:517` 抽屉 `bg-[var(--bg-canvas)]` → `bg-[var(--bg-surface-1)]`（O4）；
3. `web/tests/e2e/appearance.spec.ts:416-419` 的 PNG 底色期望值同步更新（否则该 e2e 必红）。

**阶段 C′（容纳模型，解决用户第 2 条）**

```css
/* C-1′ 块高按列数取常量：仍只随视口/列数变，绝不随 hover 变（守 I-03） */
@container (max-width: 560px) { .chart-readout { height: max(236px, 30dvh); } }
@container (max-width: 340px) { .chart-readout { height: max(312px, 40dvh); } }

/* C-3′ 「更多」浮层化：不再在流内推动主图，也不需要 portal */
.chart-toolbar { max-height: none; overflow: visible; }        /* 删掉 :508 的失效 45dvh */
.chart-toolbar-more[open] { padding-bottom: 0; }               /* 归零 :533 的 3px */
.chart-toolbar-more > .chart-toolbar-actions {
  position: absolute; top: calc(100% - 2px); right: 6px;
  width: min(360px, calc(100% - 12px)); max-height: 62dvh; overflow: auto;
  padding: 8px; border: 1px solid var(--border-control);
  border-radius: var(--radius-sm); background: var(--bg-surface-2);
  box-shadow: var(--shadow-pop); z-index: 20;
}
```

**为什么不把「透明读数区」「伪元素热区」「改面板基字号」「调 @layer」放进推荐**：
这四条我都实测反了，见 §9.1.2 与 §9.4。

**机器化断言（按本方案实测值写死，可直接抄进 e2e）**

| 编号 | 断言 | 实测值（本轮） |
| --- | --- | --- |
| AC-1 | 亮/暗下 `getComputedStyle('.chart-workbench').backgroundColor === getComputedStyle('.report-panel').backgroundColor` | `rgb(18,19,22)` / `rgb(255,255,255)` ✅ |
| AC-2 | `.chart-tool-button` 的 `height === 28`、`borderTopLeftRadius === '6px'`、`fontSize === '12px'`、`borderTopColor === computed('--border-control')` | 28 / 6px / 12px / `rgb(119,129,139)` ✅ |
| AC-3 | `Segmented` 单段 `height === 24`（桌面）；粗指针模拟下 `height === 40` | 24（fine）/ 40（coarse 规则命中） ✅ |
| AC-4 | `.chart-studio-clear` `height < 20` | 17px ✅ |
| AC-5 | `.chart-workbench` 的 `borderRightWidth === '0px'`，且 `reportLeft - chartRight === 1` | 0px / 1px ✅ |
| AC-6 | `1484×786`、栏宽 380–560：`.chart-readout` 的 `scrollHeight - clientHeight === 0` | 235−235=0 ✅（全指标打开时 255−235=20，见 §9.5） |
| AC-7 | hover 早期缺数柱前后 `abs(canvasYAfter − canvasYBefore) ≤ 1` | Δ0 ✅（沿用 `chart.spec.ts:497` 口径） |
| AC-8 | 点开「更多」前后 `canvasY` 差值 `=== 0`，浮层 `boundingBox` 完整在栏内且在视口内 | Δ0；`[362,722]×[184,410]` ✅ |
| AC-9 | 对比度：`label/value/active ≥ 4.5`、`dateBorder/line ≥ 3`（亮暗各一次） | 暗 `6.71/16/9.31/4.69/9.17`、亮 `6.18/15.45/7.58/3.86/6.53` ✅ |

**必须一并实跑的既有用例**（评审已确认它们会受影响，不是「顺手跑一下」）：
`appearance.spec.ts:382`（PNG 底色期望要改）、`appearance.spec.ts:302-341`（对比度，实测安全）、
`chart.spec.ts:161-190`（依赖 `.chart-scroll-body` 的滚动量，读数变高后几何会变）、
`chart.spec.ts:480-528`（Shift 框选 + `canvasY` 位移 ≤1 的既有口径）。

### 9.4 明确否决（都有实测反证）

| 否决项 | 实测反证 |
| --- | --- |
| 读数区 `height: auto`（内容自适应） | hover 早期柱时 canvas y **Δ +69.2px**（另一次量到 −303.8 / −260 的滚动联动），比现状缺陷更严重；违反 I-03 |
| 读数区 `background: transparent` | 截图 K 线穿透读数文字（9.1.2-②） |
| 伪元素补 40px 热区（桌面） | 隔离夹具实测：重叠区间归 DOM 靠后控件（`gap-px` 时前一个丢 5px ≈18% 宽度），且 24px 按钮 + `-6px` 只有 **36px 高**，仍不到 spec 的 40px（9.1.2-③） |
| 把 blanket `min-height: 40px` 直接改 28px | 触控热区从 40 掉到 28，违反 `spec.md:150`；本方案用指针媒体查询两全 |
| 调 `@layer` 顺序 / 给 `h-6` 加 `!important` | 机制不成立（层级不是原因），做法无效（9.1.2-①） |
| 改 `.chart-workbench { font-size: 12px }`「统一字号」 | 读数内容 232→242，3 列裁切从 0 变 7px（E-4） |
| 复用 `ReportPopover` 到左栏 | 它是 portal + fixed（跨域依赖 + 层级风险），而左栏用面板内 absolute 即可（9.2-C） |
| 给读数区加「更多/展开」 | 引入第二层交互与「块高随状态变」，再次踩 I-03 |

### 9.5 残余风险与遗留决策（诚实边界）

1. **最坏情况仍未完全装下**：3 列 + 全部指标打开时内容 255px vs 块高 235px（裁 20px）；
   hover 到早期缺数柱时内容 289px（键盘走到最早一根 301px，裁 54–66px；全指标打开后可达 369px / 裁 126px）。要彻底归零必须压缩
   `ChartReadout.tsx:303-310` 的「历史不足」长文案（改 `title` 承载或缩短），这是**信息取舍**，
   属于原报告「遗留未解」第 1 条，评审同意不由实施节点擅自决定。
   **但必须写进验收口径**：AC-6 只保证「默认偏好 + 3 列不裁」；不写清这一点，实施节点会以为修完了。
2. **抬块高的代价**：主图高度不受影响（`globals.css:568` 的 `clamp(240px,31dvh,460px)`，
   实测恒 243.7px，仍满足 spec §4.1 的 240px 下限），但左栏外层滚动量从 278px 涨到 333px，
   「图表起始位置下移 47px」。这是可接受的交换（读数不再被切），但要写进发布说明。
3. **触控路径未被本轮覆盖**：视口 <1280px 时 K 线在抽屉里（`AppShell.tsx:516-518`），
   抽屉默认关闭，探针拿不到面板 ⇒ A-3′ 的 `pointer: coarse` 分支与抽屉底色需要**单独**一条
   粗指针 + 打开抽屉的 e2e，本轮只验证了「媒体查询命中」（`coarse=true / fine=false`），
   没有验证渲染结果。
4. **`KLINE_MIN` 死常量**（O5）与 `O8` 的内边距差 2px 属「其他完善」，不影响本缺陷闭环，
   建议放到 A′ 的同一 PR 里一并清理，但不要为它扩大改动面。

### 9.6 复算对照表（评审实测 vs 原报告）

| 指标 | 原报告 | 评审实测 | 结论 |
| --- | --- | --- | --- |
| 左栏/右栏底色（暗） | `#0b0c0e` / `#121316` | `rgb(11,12,14)` / `rgb(18,19,22)` | 一致 |
| 左栏/右栏底色（亮） | `#fbfaf7` / `#ffffff` | `rgb(251,250,247)` / `rgb(255,255,255)` | 一致 |
| 左栏按钮 | 40×40 / 4px / 11px / subtle | h40 w40 / 4px / 11px / `rgba(255,255,255,.06)` | 一致 |
| 右栏按钮 | 28 / 6px / 12px / control | h28 / 6px / 12px / `rgb(119,129,139)` | 一致 |
| 分段控件 | 声明 24 → 实 40，组 44 | 单段 40×40、组 44×126、`h-6` 声明可查 | 一致（机制见 9.1.2-①） |
| 读数区（1484×786） | 188.6 / 232 / 裁 44 | 188 / 232 / 裁 44，行超出 36.5 | 一致 |
| 视口表 1600×900 / 1280×860 | 裁 17 / 27 | 裁 17 / 27 | 一致 |
| 视口表 1440×760 | 裁 51 | 裁 51 | 一致 |
| 5 列（1920 默认 / 1484 拖到 801） | 不裁 | 239/239 裁 0；801px 时 188/188 裁 0 | 一致 |
| hover 早期柱（最坏） | 指标行 181.8、内容 412 | 键盘走到最早一根：heading 40、指标 91.4、内容 301；再极端时可达 412 | 一致（报告取的是上界）① |
| 「更多」展开（381px 栏宽） | 57→307、+250、max-h 353.7 | 57→307、+250.0、353.7 未触发 | 逐像素一致 |
| 「更多」展开（504px 栏宽） | 未给 | 57→255、Δ198（差异仅因换行行数不同） | 同向、幅度随栏宽 |
| 接缝 | 1+1 = 2px | chartRight 728.4 / splitter 1px / reportLeft 729.4 | 一致 |
| 探针脚本 | 10 张截图 | 10 张齐全，重跑数字稳定 | 一致 |

① 原报告 §3.6 的 412px 是「全部指标 + 走到最早一根」的上界；默认偏好下同一路径实测 301px。
这不影响结论（两者都远超 188px 块高），但实施节点写断言时应取**自己实测**的那一档，别照抄 412。

### 9.7 最终裁决

- **根因证据**：链条成立，S1–S7 全部可复算；但有 1 条机制归因错误（级联层，§9.1.2-①）、
  1 条修法不可行（读数区透明底，§9.1.2-②）、2 条断言写错（`[data-chart-popover]`、
  `canvasY === 0` 未计入 `padding-bottom: 3px`，§9.1.2-④）、2 条取值/引用不可信
  （伪热区 40px 实际 36px 且抢点击、O6 的断言位置指向 `chartExport` 而非 `appearance.spec.ts:416`），
  另有 5 处反例（§9.1.3 E-1…E-5）。全部已在 §9.1.2 / §9.1.3 就地更正，实施节点请**以本节为准**。
- **推荐修复（唯一）**：**A′（底色 + 28/6/12 令牌 + 指针分档热区 + 去 border-right，
  含空态与抽屉底色、PNG 期望值）先落地；C′（读数块高按列数常量 + 「更多」浮层化）紧随其后。**
  两阶段各自独立可发布、各自带 §9.3 的机器化断言。
- **必须承认的边界**：C′ 只解决「默认偏好下 3 列不裁」；最坏情况（早期缺数柱、全指标）
  仍需压缩读数文案，这是产品取舍，不在本次修复的保证范围内。

### 9.8 本次评审新增的证据文件

| 文件 | 用途 |
| --- | --- |
| `web/scripts/probe-kline-panel-parity-review.mjs` | 评审复核入口：机制复核（`min-height` vs `height`）、A′/C′ 注入前后的全部数字、伪热区隔离夹具、亮暗对比度。只读。 |
| `shots-review/review-before.png` / `review-after-A.png` / `review-after-C-*.png` | 注入 A′、C′ 前后的左栏对照（含「更多」浮层与早期缺数柱两态） |
| `shots-review/readout-sticky-transparent.png` / `readout-sticky-opaque.png` | **A-1「透明底」不可行**的直接证据：滚动后 K 线穿透读数文字 vs 正确的不透明面板色 |
| `shots-review/review-more-open.png` / `review-drag-380.png` | 现状「更多」在流内展开顶走主图 / 拖到 380px 后仍裁 44px |
| `shots-review/review-c1i.png` / `review-c1ii.png` / `review-max-indicators.png` / `review-drawer-330.png` | C-1 的两种取值与两个边界（全指标、2 列）对比 |
| `shots-review/fix-final-after.png` / `fix-final-more.png` | §9.3 收敛版 CSS 生效后的最终形态 |

> 这些文件都是**新增的只读证据**，没有改动任何被测源码或测试；`analysis.md` 是本节点唯一被修改的文档。

---

## 实施记录（A′ + C′ 已落地）

> 本节由实施节点追加。日期：2026-12-01。按 §9.7 的裁决执行：**只做 A′ + C′**，
> 未引入 A′/C′ 之外的清理（O5 的 `KLINE_MIN` 死常量、O8 的 2px 内边距差均按「不扩大改动面」保留）。

### 10.1 改了什么（6 个文件，无新文件、无新依赖）

| 文件 | 改动 | 对应条目 |
| --- | --- | --- |
| `web/app/globals.css` | `.chart-workbench` 底色 `--bg-canvas` → `--bg-surface-1`、删 `border-right`；`.chart-tool-button` 改 28px/6px/12px/`--border-control`；blanket 40px 收进 `@media (pointer: coarse/fine)`；`.chart-readout` 底色改面板色；`@container (max-width: 560px/340px)` 里按列数给块高；`.chart-toolbar` 删 `max-height:45dvh`；`.chart-toolbar-more[open]` 的 3px 归零 + 面板内 absolute 浮层 | A-1′ A-2′ A-3′ A-4′ C-1′ C-3′ O7 |
| `web/components/report/ReportPanel.tsx` | 空态 `bg-[var(--bg-canvas)]` → `bg-[var(--bg-surface-1)]` | E-1/O9 |
| `web/components/shell/AppShell.tsx` | K 线抽屉底色同上 | O4/E-5 |
| `web/components/chart/PricePanel.tsx` | `pngCapture` 的 `background` 取 `--bg-surface-1` | O6 |
| `web/tests/e2e/appearance.spec.ts` | PNG 底色期望 `0xfbfaf7/0x0b0c0e` → `0xffffff/0x121316`；新增 3 条断言用例（两栏同源、最窄栏宽不裁、粗指针 40px） | §9.1.2-④ |
| `web/tests/e2e/chart.spec.ts` | 新增 1 条用例（「更多」浮层化 Δ0 + I-03 块高不变） | AC-7/AC-8 |

### 10.2 复算对照（`probe-kline-panel-parity.mjs`，同一台机器、生产构建）

| 指标 | 修复前 | 修复后 |
| --- | --- | --- |
| 左/右栏底色（暗） | `rgb(11,12,14)` / `rgb(18,19,22)` | **`rgb(18,19,22)` / `rgb(18,19,22)`** |
| 左/右栏底色（亮） | `rgb(251,250,247)` / `rgb(255,255,255)` | **`rgb(255,255,255)` / `rgb(255,255,255)`** |
| 工具栏按钮 | 40×40 / 4px / 11px / `rgba(255,255,255,.06)` | **28×46 / 6px / 12px / `rgb(119,129,139)`（=右栏）** |
| 分段控件单段 | 40（声明 24 被压） | **24**；组高 44 → 28 |
| 副图清除 `×` | 40×40 | **17×16.9** |
| 接缝 | `border-right 1px` + 分隔条 1px = 2px | **`borderRightWidth 0px`，`reportLeft - chartRight = 1`** |
| 读数区（504px/3 列） | 188.6 / 232 ⇒ **裁 44**，行超出 36.5 | **235 / 235 ⇒ 裁 0** |
| 读数区（432px/3 列，1280×860） | 206.4 / 232 ⇒ **裁 27** | **257 / 257 ⇒ 裁 0** |
| 拖到 504 / 470 / 420 / 380px | 每一档都裁 44 | **每一档裁 0** |
| 「更多」展开（381px 栏宽） | 57 → 307px，主图 y +250 | **41 → 41px，主图 y Δ0**；浮层 `[362,722]×[184,410]`（在栏内且在 786 视口内） |
| hover 早期缺数柱 | 内容 232 → 412（块高恒 188） | 内容 235 → 400，**块高恒 236、主图 y Δ0** |
| 主图高度（786 视口） | 243.7px | **243.7px**（≥ spec §4.1 的 240 下限） |

### 10.3 用例结果（`E2E_PRODUCTION=1 npx playwright test`，同一台机器）

- **修复前全量**：`96 tests` → **87 passed / 3 failed / 6 skipped**。
- **修复后全量**：`100 tests`（+4 条新断言）→ **91 passed / 3 failed / 6 skipped**。
- 失败的 3 条**逐条相同**，且已用 `git stash` 在**未改动的工作树上重建生产构建后复跑确认先行失败**：
  1. `appearance.spec.ts:250`「临时版、降级版…导出绑定所选版本」——下载 URL 是 `blob:` 而非 `/reports/<id>/export`；
  2. `chart.spec.ts:253`「六项副图…」——断言要 `region[name="趋势效率"]`，实际 aria-label 是
     `趋势效率（无量纲）`（`web/lib/indicatorStudio.ts:229` 生成，`exact: true` 永不匹配）；
  3. `ask.spec.ts:88`「圆形入口与工具栏共享面板…」——仅在全量串跑时复现（单跑、以及与 `appearance` 组合跑均通过），
     基线全量同样失败。
- 其余相关套件：`npm run typecheck` / `npm run lint` / `npm --prefix web run test`（vitest **1739 passed / 1 skipped**）全绿。

### 10.4 仍未解决（与 §9.5 一致，不属本次保证范围）

1. **最坏情况仍会裁**：3 列 + 全部指标打开时内容 255px vs 块高 235px（裁 20px）；hover 到最早一根时内容 400px（裁 164px）。
   要归零必须压缩 `ChartReadout.tsx:303-310` 的「历史不足」长文案，是产品取舍。
2. **极矮横屏档被放大**（见 §11.2）：568×320 抽屉高 241px 时读数 236px 基本占满，主图 y=532 在视口外（修复前 180px / y≈476，
   同样在视口外）。不是新缺陷，但严重度 +56px。
3. `KLINE_MIN` 死常量（O5）、header 内边距 2px 差（O8）：按「不扩大改动面」保留原样。

---

## 实施过程发现的方案缺陷

> 以下 4 条是**照抄 §9.3 的 CSS / 断言会直接失败或回归**的地方，实施时已就地修正，请评审复核。

### 11.1 `@media (pointer: coarse)` 缺一条同形覆盖：工具按钮的触控热区会掉到 28px（**会违反 spec §4.1**）

§9.3 的 A-2′ 写的是 `.chart-workbench .chart-tool-button { min-height: 28px; … }`（特异性 (0,2,0)），
A-3′ 的粗指针分支只写了 `.chart-workbench button, .chart-toolbar summary, .chart-settings button { min-height: 40px }`（(0,1,1)）。
按 CSS 特异性，**A-2′ 会在触控设备上反压 A-3′**，`.chart-tool-button` 仍是 28px —— 也就是「为了鼠标端统一，把触控热区从 40 掉到 28」，
正是 §9.4 明确否决过的那个后果，只是从 blanket 规则换成了特异性陷阱。

**实施修正**：粗指针分支补一条同形规则
```css
@media (pointer: coarse) {
  .chart-workbench .chart-tool-button { min-height: 40px; min-width: 40px; }
}
```
实测（`isMobile + hasTouch` 的 1280×860 上下文）：工具按钮 40、分段单段 40；桌面端仍是 28 / 24。
已固化成 `appearance.spec.ts`「粗指针下 K 线按钮保留 40px 触控热区」。

### 11.2 C-1′ 的绝对下限没有短屏出口：≤600px 高视口下读数吃掉整个抽屉

§9.3 给的是 `@container (max-width:560px){ height: max(236px,30dvh) }` / `(max-width:340px){ height: max(312px,40dvh) }`，
两个 `max()` 的**下限是常量**，所以视口越矮、读数占比越大。实测 568×320（既有 `chart.spec` 的横屏档）：
读数 236px / K 线抽屉 241px，主图 y=532 完全在视口外；修复前同档是 180px / y≈476（同样在视口外，靠外层滚动才能看到图表）。

结论：**不是新缺陷，但与 E-2/O10 的「必须回归短屏」相冲** —— 抬块高把该档的可用图表高度又拿走 56px。
本次按「最小改动」**未实现**短屏封顶；若要收口，最小改法是在既有 `@media (max-height: 600px)` 分支（`globals.css` 原 675-677，已含
`position: static`）里追加 `height: min(236px, 55dvh)`，代价是那一档读数重新可滚。**需产品口径**。

### 11.3 AC-7 的「沿用 `chart.spec.ts:497` 口径」不完整：直接比 `boundingBox().y` 会量到滚动位移

那条既有口径成立的前提是它**先把 `.chart-scroll-body` 的 `scrollTop` 归零**（`chart.spec.ts:481`）再前后各量一次。
新用例走的是键盘 `Home`（走到最早一根），`Home` 会让 `.chart-scroll-body` 自己滚动，实测 `boundingBox().y` 位移 **285px**
—— 纯滚动位移，布局没动，断言会误判成「I-03 回归」。

**实施修正**：用「视口 y + `scrollTop`」还原**布局位置**再比较（Δ0），块高则直接比 `clientHeight`（236 → 236）。
两栏的「内容变长了」用 `scrollHeight` 变大旁证，避免断言退化成恒真。

### 11.4 AC-8 的浮层断言需要点名真实选择器，`[data-chart-popover]` 依然不存在

§9.1.2-④ 已指出该属性全仓不存在，但没说替代写法。实施时用实现自带的
`details.chart-toolbar-more > .chart-toolbar-actions` 定位浮层，断言其 `boundingBox` 同时满足
「在 `.chart-workbench` 左右界内」与「底边 ≤ 视口高」——实测 `[362,722]×[184,410]`（栏 `[224,728]`、视口 786）。
未新增 `data-*` 属性（避免为一句话的断言加一个纯测试用途的钩子）。

---

## 评审与提交记录

> 本节由评审节点追加。日期：2026-12-01。评审对象：实施节点在 §10 / §11 的 diff（`git status` 里的 6 个文件）。
> 复跑环境：Windows 10.0.26300；`npx next build`（构建前设 `NEXT_PUBLIC_API_BASE=INTERNAL_API_BASE=http://127.0.0.1:8010`）
> + `E2E_PRODUCTION=1 PW_REQUIRED=1 npx playwright test`。

### 12.1 逐条复核：改的是根因，不是症状

| 条目 | 结论 | 评审独立核对 |
| --- | --- | --- |
| A-1′ 底色同源 | ✅ 真去根因 | 若只换面板色而图表自己还画旧色，就会出现「面板新色 + 画布旧色」的第二层双底。核对 `ChartController.ts:176` 把图表 `background` 设为 `transparent`，且 `git grep bg-canvas` 在 `web/` 源码里已无 chart 域引用（只剩 body / admin / workflow / report 域），所以面板色就是图表底 |
| A-2′ 按钮令牌 | ✅ 与右栏同源 | 右栏两处取值：`Button` sm `h-7 px-2.5 text-[12px] rounded-[var(--radius-sm)]`、`VersionSwitcher.tsx:100-102` 为 `--bg-surface-1` + `border-[var(--border-strong)]`（经 `globals.css:168` 重定向成 `--border-control`）。左栏显式写 `--border-control` 正确，绕开了 E-3 的取色陷阱 |
| A-3′ 指针分档（含 §11.1 同形覆盖） | ✅ 触控未降级 | 粗指针分支同时覆盖 `.chart-workbench button` 与 `.chart-workbench .chart-tool-button`，触控热区仍是 40px；细指针 28 / 24 / 17 与右栏一致，且无伪元素抢点击 |
| A-4′ 接缝 | ✅ | `border-right` 归零，接缝只剩 Splitter 的 1px |
| A-1 的四处非 CSS 配套（读数区不透明底、右栏空态、抽屉、PNG 底色） | ✅ | 读数区只换色不删色（§9.1.2-② 的反例没被复现）；PNG 期望值同步，导出图与屏幕同底 |
| C-1′ 块高常量 | ✅ 守 I-03 | 块高只由 `@container` 的列数与 `dvh` 决定，不含任何 hover 状态；§11.3 的「视口 y + scrollTop 还原布局位置」写法正确 |
| C-3′ 「更多」浮层化 | ✅ 机制成立 | 本次评审补的一条核对：浮层 `z-index: 20` 高于 `.chart-readout` 的 `4`，而 `.chart-workbench` 因 `container-type: inline-size` 自带布局隔离、形成独立叠层，因此浮层不会被 sticky 读数压住（§9.3 没点名这条，但它是「浮层完整可见」的前提） |

### 12.2 评审改了 3 处（都在测试与死代码，未动已验收的 CSS 口径）

| 文件 | 问题 | 修法 |
| --- | --- | --- |
| `web/tests/e2e/appearance.spec.ts` | AC-4 写成 `expect(clearHeight).toBeLessThan(20)`，而 `clearHeight` 为 `null` 时 `null < 20` 恒真 → 元素缺失也能通过的**空断言** | 先 `expect(...).not.toBeNull()` 再比较（本轮实跑证明该 `×` 确实存在，断言不再是空转） |
| `web/tests/e2e/chart.spec.ts` | 浮层底边对着硬编码 `786` 断言，视口一改就静默失效 | 改 `page.viewportSize()!.height` |
| `web/lib/layout.ts` | O5 死常量 `KLINE_MIN = 320`：全仓零引用，真正生效的是 `KLINE_MIN_PX = 380`，双源会把下一个改比例的人带偏 | 删除该常量，并在 `KLINE_MIN_PX` 上写明「380 是唯一真源」。§9.5-4 本就建议放进 A′ 的同一 PR，一行删除不扩大改动面 |

另：AC-3 的分段控件选择器 `.chart-toolbar [role="group"] > button` 依赖 DOM 顺序，保留但补了注释——它命中
`ChartToolbar.tsx:192` 的「K 线周期」Segmented（源码 `h-6`），不是工具按钮；没有为一句话的断言新增 `data-*` 钩子。

### 12.3 复跑结果（同一台机器，本轮实测）

- `npm --prefix web run typecheck` → 退出 0；`npm --prefix web run lint` → 退出 0；
  `npm --prefix web run test` → 122 files / **1739 passed / 1 skipped**。
- 生产构建 + 全量 e2e：`100 tests` → **92 passed / 2 failed / 6 skipped**（4.0 分钟）。
  **4 条新增断言全部通过**（含 §12.2 收紧后的 AC-4）。
- 2 条失败与 §10.3 记录的先行失败**同源、与本次改动无关**，逐条静态核对：
  1. `appearance.spec.ts:250` 仍期望 `download.url()` 含 `/reports/<id>/export`，而实现的导出走
     `URL.createObjectURL`（`web/lib/download.ts:107`）→ `blob:`；
  2. `chart.spec.ts:253` 用 `exact: true` 找 `趋势效率`，实现生成的 aria-label 是
     `趋势效率（无量纲）`（`web/lib/indicatorStudio.ts:229`）。

  §10.3 记的第 3 条（`ask.spec.ts:88`）本轮通过，与实施节点「仅全量串跑偶发」的判断一致；
  这也是本轮 92/2 与实施记录 91/3 的唯一差额。
- **构建姿势的坑（本轮踩到并排除）**：`E2E_PRODUCTION=1` 用的是生产构建，`NEXT_PUBLIC_API_BASE` 会被
  **内联进 bundle**。不设它直接 `next build`，bundle 里写的是默认 `http://127.0.0.1:8000`，fake API 的
  8010 收不到请求，全量 e2e 会掉到 `63 passed / 31 failed`（管理员页、行情、区间反查成片失败）。
  按 `docs/plans/report-layout-and-appearance/spec.md:156` 的口径重建后恢复 92/2。属构建姿势，不是代码问题。

### 12.4 有意不做的（诚实边界，留给产品口径）

1. **§11.2 的短屏封顶**：在 `@media (max-height: 600px)` 里加 `min(236px, 55dvh)` 会连带 5 列档
   （`clamp(180px,24dvh,240px)`）一起抬到 236px —— 这是「读数可滚」与「主图进视口」的取舍，两个方向
   不该由评审替产品定。维持现状，已在本文件留档。
2. **§10.4-1 的最坏情况**（全指标 + 早期缺数柱）仍会裁：要归零得改 `ChartReadout.tsx:303-310` 的
   「历史不足」文案，属信息取舍。
3. **O8 的 header 2px 内边距差**：肉眼级栅格统一，按 §9.5-4「不为它扩大改动面」保留。
4. **细指针下的细分控件**：撤掉 blanket 之后 `.chart-slot-chip` 一类回到内容高（约 22–24px），
   比 40px 更贴近右栏，但已低于 WCAG 2.5.8 的 24px 建议值。若要点名收口，应在该类上加
   `min-height: 24px`——注意它与 AC-4 的「`×` < 20px」直接冲突，需要单列一条 AC 才能加。

### 12.5 提交

`fix: K 线面板并入研报面板的令牌体系，窄栏「更多」改浮层、读数块高按列数取常量`
—— 暂存清单 = 6 个修复文件 + `web/lib/layout.ts`（死常量清理）+ 本文件 + 两份探测脚本与截图证据。
构建产物（`web/.next/`、`web/test-results/`、`web/playwright-report/`）不入暂存；
e2e 跑完自动重写的 `docs/plans/**/screenshots/` 与 `chart-performance-production.json`
已用 `git checkout --` 还原到 HEAD —— 那是跑用例的副产物，不是这次修复的交付物。


