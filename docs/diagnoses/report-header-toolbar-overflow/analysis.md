# 报告阅读区顶部工具带（页头）排版混乱 — 诊断分析

- 日期：2026-11-30
- 范围：`/[symbol]` 工作台右栏「投研报告」面板的 `.report-top`（评级信息条 + 操作条 + 章节页签）
- 结论级别：已复现，根因已定位到具体 CSS 规则与组件结构
- 本节点不写修复代码，仅给出候选方案与推荐

---

## 1. 问题描述

用户报告：研报展示区**上方这一大片区域**——章节页签、多个操作按钮、综合信息显示区，
以及「生成中」按钮、「章节 / 全文」切换所在的那一条——排版是混乱的，需要修到美观、
优雅、顶级，并且要能适配**右栏不同的伸缩比例**与**不同的浏览器缩放比例**。

把「混乱」拆成可测量的四条，其余都是这四条的观感后果：

| 编号 | 症状 | 归属 |
| --- | --- | --- |
| S1 | 信息条与操作条**没有共同对齐轴**：左边一簇、右边一簇，中间一片空白 | 结构 |
| S2 | 同一条里的控件**视觉语汇不统一**：胶囊/圆角方块/纯文字三种形态，20/28/32 三种高度 | 设计令牌 |
| S3 | 栏一窄就**按 DOM 顺序硬换行**：生成按钮连同流程芯片整块掉到下一行最左，其余仍靠右 | 响应式策略 |
| S4 | 页头是 `max-height:55%` 的**独立滚动区**，与下方正文构成嵌套滚动，且高度随内容从 112px 涨到 165px | 容纳 |

> **评审注**：S2 的「20/28/32 三种高度」是用户观感层面的概括，§3.2 复核后已把它精确化为
> 「**分两层的正确高度（20 信息型 / 28 交互型）+ 同层内形状（圆角）分裂**」，
> 其中 32px 是分段控件的正常外壳（含 4px 内边距），不是缺陷。S3 的「按 DOM 顺序硬换行」
> 同样已精确化为「换行本身正确，缺的是**末行的水平对齐**」。两条的修正见 §3.2 / §3.3。

用户的截图（`.agentmesh/attachments/paste-1796044794736.png`）正是 S1 + S3 的现场：
第一行左起「中性 / 信心 2/5 / 目标 151.86 / +0.9% / 已核验 477/483 / 生成于 1 天前」，
中间大片留白，右侧才对上「章节|全文 / v12 最新 / 55 处 / 下载 / 追问 / 生成中 / 标准五段式研究 v3」。

---

## 2. 复现步骤

不需要 Python、不需要数据库、不需要网络——e2e 的 fake API 已足够。

```bash
# 1) 起 fake API（零依赖）
cd web
set "FAKE_API_PORT=8010"
node tests/e2e/fixtures/fake-api.mjs

# 2) 另开一个终端起前端（注意 NODE_ENV，见下方「环境陷阱」）
cd web
set "NODE_ENV=development"
set "NEXT_PUBLIC_API_BASE=http://127.0.0.1:8010"
set "INTERNAL_API_BASE=http://127.0.0.1:8010"
set "AGENT_MODE=mock"
npx next dev --port 3010

# 3) 打开工作台
#    浏览器访问 http://127.0.0.1:3010/CN:600519.SH
```

**看到 S1（无对齐轴）**：任意宽度都能看到——信息条贴左、操作条靠右，中间空白。

**看到 S3（窄栏硬换行）**：两种触发方式，效果等价，因为是**容器**宽度驱动：

- 拖分隔条：抓住「调整 K 线与报告宽度」那条分隔条往右拖，直到报告栏约 460px；
- 改缩放：把浏览器缩放调到 **125%**。1533×813 的 CSS 视口下报告栏只有 **773px**，
  已经低于 900px 断点；调到 **150%** 时报告栏降到约 **646px**，章节页签开始横向溢出。

**自动化复现（本节点留下的探针，只读、不改被测代码）**：

```bash
cd web
node scripts/probe-report-header-tokens.mjs   # 量视觉令牌不一致（S2）
node scripts/probe-report-header-narrow.mjs   # 拖到极窄/极宽，量换行与裁切（S3）
node scripts/probe-report-header.mjs          # 遍历 9 档视口，量断点位置（S3/S4）
```

截图落在 `docs/diagnoses/report-header-toolbar-overflow/shots/`
（`top-1920.png` 宽栏、`wide-max.png` 极窄栏、`mid-800.png` 中窄栏）。

### 环境陷阱（一次踩到的，记下来省下一次）

- 本机 shell 导出了 `NODE_ENV=production`。此时 `npx next dev` 会把 middleware 编成
  Edge 生产产物并抛 `EvalError: Code generation from strings disallowed for this context`
  （`web/middleware.ts` → `.next/server/middleware.js`），随后整站 500。
  **必须显式 `set "NODE_ENV=development"`。**
- `set VAR=value & ...` 在 cmd 里会给值尾部**留一个空格**，表现为
  `Failed to parse URL from http://127.0.0.1:8010 /api/v1/instruments`（注意 8010 后面的空格）。
  用 `set "VAR=value"` 引号形式。
- `playwright` 只装在 `web/node_modules`，探针脚本必须放在 `web/scripts/` 下才能解析到模块。

---

## 3. 根因分析

### 3.1 主线：`.report-toolbar` 没有对齐模型，只有一个 `flex-wrap`

`web/components/report/ReportHeader.tsx:54-58` 把页头写成两个兄弟块：

```tsx
<header className="border-b border-[var(--border-subtle)]">
  <div className="report-toolbar">
    <ReportMetadata {...props} />   {/* 信息条 */}
    <ReportActions {...props} />    {/* 操作条 */}
  </div>
```

而 `web/app/globals.css:688-748` 给它的全部布局能力是「先竖排、宽了转横排、
操作条用 `margin-inline-start: auto` 顶到右边」：

```css
.report-toolbar {                 /* :688 */
  display: flex; flex-direction: column;
  align-items: flex-start; gap: 8px; padding: 8px;
}
.report-actions, .report-meta {   /* :695 */
  display: flex; flex-wrap: wrap; align-items: center;
  gap: 4px 6px; min-width: 0; max-width: 100%;
}
@container report (min-width: 900px) {   /* :740 */
  .report-toolbar { flex-direction: row; flex-wrap: wrap; align-items: center; }
  .report-actions { margin-inline-start: auto; }
}
```

`margin-inline-start: auto` 就是 S1 的根因：它把两个块推成「一行两簇」，
而两簇之间没有任何栅格、分隔线或视觉连接，于是**中间必然出现大片空白**。

实测（`probe-report-header-tokens.mjs`，报告栏 1212px）：

```
meta   左 720 右 1076 高 20
actions 左 1383 右 1908 高 32
左轴差 663px
```

663px 的空洞——这不是「间距偏大」，是**没有布局**。

### 3.1b 补齐：这个 900px 断点在真实视口上几乎不可达（本节点新增证据）

原报告只说「`< 900px` 即进入换行态」，但没算出**视口**要多大才会 `≥ 900px`。
按 `web/lib/layout.ts:111-124` 的 `computeWidths()` 复算（`rail = clamp(15vw, 200, 400)`，
`report = 余宽 − max(0.4×余宽, 380)`，再夹 `REPORT_MIN_PX=460`）：

| 视口宽 | 报告栏宽 | `.report-toolbar` 形态 |
| --- | --- | --- |
| 1280 | 648px | column |
| 1366 | 697px | column |
| **1533** | **782px** | column |
| 1600 | 816px | column |
| 1700 | 867px | column |
| **1765** | **900px** | **row（临界）** |
| 1920 | 979px | row |
| 2560 | 1306px | row |

**结论：`@container report (min-width: 900px)` 要到视口 ≥ 1765px 才成立。**
即 1366 / 1440 / 1533 / 1600 一直到 1760px 宽的屏幕，**全部**落在 column 分支。

这有三个后果，都比原报告写的更严重：

1. **row 分支近乎死代码。** 只有 1920 及以上的显示器才看得到两段横排 ——
   而横排恰好是 S1 空洞（`margin-inline-start:auto`）的唯一现场。
   所以 S1 与 S3 **不是同一批用户**：S3 是绝大多数人，S1 是大屏用户。
   修复必须同时覆盖两种形态，只调其中一个断点会漏掉另一半用户。
2. **原报告 §4 的「1533×813 → 773px」量级正确**（复算 782px，差值来自滚动条 9px），
   这条证据成立，可以继续引用。
3. **但「900px 是个合理断点」这个隐含前提不成立。** 900px 报告栏 = 1765px 视口，
   在笔记本上是不可达的。断点值本身需要重新设计（见 §5 方案 A′ 第 1 步），
   否则无论怎么改行内对齐，最常见的那批用户永远只看得到 column 分支。

> 复算脚本：`.run/breakpoint_math.mjs`（只读，直接 import 逻辑的等价实现）。

### 3.2 同一条里的三套控件语汇，20 / 28 / 32 三种高度

`ReportMetadata`（`ReportHeader.tsx:85-146`）与 `ReportActions`（`:200-265`）
分别从三个不同来源取控件，而这三个来源的尺寸/圆角互相不知道对方存在：

| 控件 | 出处 | 实测高度 | 实测圆角 | 判定 |
| --- | --- | --- | --- | --- |
| 立场徽标「中性」 | `ui/Badge.tsx:28` `rounded-full` | 20px | 胶囊 | ✅ 真缺陷 |
| 「信心 2/5」「目标 151.86」「+0.9%」 | `ui/Badge.tsx:46` `rounded-[var(--radius-sm)]` | 20px | 6px | ✅ 真缺陷 |
| 「生成于 1 天前 · 成本未知」 | `ReportHeader.tsx:140` 裸 `<span>` | 16.8px | — | ❌ 测量伪影 |
| 「章节\|全文」分段控件**外壳** | `ReportHeader.tsx:407-410` `p-0.5` + `:708` `min-height:28px` | **32px** | 6px | ❌ 属正确形态 |
| 版本 / 导出 / 追问（基准） | `ui/Button.tsx:34` `h-7` = 28px | 28px | 6px | 基准 |
| 流程芯片 | `EffectiveWorkflowChip.tsx:80` `rounded-full h-7` | 28px | 胶囊 | ✅ 真缺陷 |
| 生成按钮 + 芯片的**外层包装** | `GenerateButton.tsx:179` 透明 `<span>` | 28px | 0px | ❌ 测量伪影 |

**评审更正（三处，均经源码复核）**：

1. **32px 不是「`p-0.5` + `py-0.5` 撑出来的错误高度」，而是 28px 段 + 2×2px 内边距。**
   真正的机制在 `globals.css:708`：`.report-actions button { min-height: 28px }` 是一条
   **后代选择器**，它把分段控件**内部的两个 `<button role="tab">>` 也顶到 28px**，
   外壳再加 `p-0.5`（上下各 2px）→ 32px。也就是说「32px 外壳装 28px 段」本身是
   业界标准形态（Linear / Vercel 的分段控件皆如此），**它不是缺陷**。
   若按原方案把它压成 28px，内部段只能到 24px，会直接撞上
   `appearance.spec.ts:183` 的 `r.height < 28 ⇒ overflow = true` 断言（见 §3.7）。
2. **「生成按钮 + 流程芯片 外层裸 `<span>` 圆角 0px」是测量伪影。**
   该 `<span>`（`GenerateButton.tsx:179`）没有 border、没有 background，是一个纯透明
   布局包装，视觉上不存在任何圆角可供比较。把它计入「圆角不一致」会让结论虚高。
3. **「生成于 …」的 16.8px 同理**：它是纯文本行内元素，没有边框与底色，本就不该
   与带边框的芯片比高度。

于是 S2 的**真实**表述是：**在同一个"类"内部形状语言分裂**，而不是"跨类高度不一致"——

| 类 | 成员 | 应有的统一形状 | 现状 |
| --- | --- | --- | --- |
| 信息型（不可点） | Badge（胶囊）/ Tag（6px）/ WorkflowMeta（胶囊） | 二选一，全用胶囊或全用 6px | 混用 |
| 交互型（可点） | IconButton（6px）/ VersionSwitcher（6px）/ DiffBadge（胶囊）/ 流程芯片（胶囊） | 全 6px 或全胶囊 | 混用 |

截图里最刺眼的那一处正是信息型：**「中性」是胶囊而「信心 2/5」是圆角方块** ——
两个语义对等的评级事实用了两套形状语言，读者的第一眼就会觉得"没排过版"。
这条成立，且**不需要动高度**：两者同为 20px，只是圆角不一致。

> 推论：把 `Badge` 统一拉到 28px（原方案 A 第 2 步的写法）是**错的**。
> 信息型芯片从 20px 涨到 28px 会让信息条变成第二条工具条，密度反而更差；
> 修复的正确口径是**分类统一形状，而不是统一高度**。

### 3.3 窄栏下的换行顺序 = DOM 顺序，而 DOM 顺序不是优先级顺序

`ReportActions` 的 DOM 顺序是：阅读模式 → 版本 → 定时 → 对比 → 导出 → 追问 → 生成按钮(+流程芯片)。
`flex-wrap: wrap` 在空间不足时从**最后一个**开始掉行，而 `GenerateButton`
把按钮和「按内置研究流程」芯片包在同一个 `inline-flex` 里
（`GenerateButton.tsx:179-183`），所以**掉行的最小单位是这整块包装**，
而不是里面的按钮或芯片单独一个。

**评审更正（措辞级，但影响验收写法）**：这里的真实缺陷**不是"换行顺序错了"**。
`flex-wrap` 从末项开始掉行是 CSS 的既定语义，DOM 顺序也是合理的优先级顺序
（生成是最后一击，掉到末行合乎语义）。真正的问题是换行后**末行的主轴对齐方式没被重新定义**：

- `flex-wrap: wrap` 无 `justify-content` ⇒ 每行独立按 `flex-start` 排；
- 于是独占一行的生成块贴在**左边缘**，而它上一行的同伴们在右侧 ——
  读者眼里的"生成按钮跑到左边去了"其实是"末行失去了右对齐"。

这个区分很要紧：它意味着修复**不需要重排 DOM、不需要 `order`、也不需要组件拆分**，
只需要让换行后的行仍有确定的水平归属（或干脆让容器不换行、改由布局密度承担）。
按原报告的理解去调 DOM 顺序，是治错了地方。

实测 `probe-report-header-narrow.mjs`：

```
报告栏 773px：页头 112px，actions 2 行，章节页签 9/9 可见
报告栏 529px：页头 144px，actions 3 行，章节页签 7/9 可见，横向溢出 128px
报告栏 458px：页头 165px，actions 3 行，章节页签 8/9 可见，横向溢出 53px
              生成最新版本+流程芯片 @(1083,172)  ← 独自一行、贴左
```

注意 458px 那次的坐标：上一行的控件都在 x=1083~1349，生成块也在 x=1083，
**但它单独占了一行**。因为 `align-items: flex-start`（继承自 column 形态的
`align-items: flex-start` 在 row 形态被覆盖成 center，但换行后每行仍按主轴左起排），
掉下来的那行从左边开始排——于是「生成」按钮出现在一个谁都不会去那儿找的位置。

而这不是极端值：**1533×813 的普通笔记本，100% 缩放下报告栏就是 773px**，
已经落在 `< 900px` 的 column 分支里。也就是说最常见的那台机器上，
用户看到的就是被吐槽的那一版。

### 3.4 页头是嵌套滚动区，高度会自己长大

```css
.report-top {                      /* globals.css:681 */
  flex: 0 1 auto; max-height: 55%;
  min-height: 0; overflow: auto;
  overscroll-behavior: contain;
}
```

页头被允许「内部滚动」，而它下面的正文容器同样 `overflow-y-auto`
（`ReportPanel.tsx:362`）。同一列里两个纵向滚动区，滚轮落在谁身上取决于光标位置。
在 700px 高的窗口里，页头拿走上限 55% ≈ 385px，而它自然高度只有 112–165px，
所以平时看不出来；一旦 `RangeHint`（`ReportPanel.tsx:350-359`）、
`SalvageNotice`、`HistoricalBanner` 同时出现（历史版本 + 区间联动 + 抢救提示），
页头就会真的顶到 55% 并开始内部滚动——读者会看到"页头自己有一条滚动条"。

### 3.5 「生成中」为什么显得更乱

`ReportHeader.tsx:211-226` 在生成期间同时把阅读模式切换、版本切换都置灰：

```tsx
<ReadingModeSwitch ... disabled={generating} />
<VersionSwitcher ... disabled={generating} />
```

再加上 `GenerateButton` 自己变成 `loading`（`GenerateButton.tsx:164` `loading={generating}`），
于是一次点击让**四个控件同时变灰 + 一个转圈**，没有一个视觉焦点说明
"现在是生成在跑，其他只是暂时锁住"。

同时按钮文案从「生成最新版本」变成「生成中」（`copy.ts:89-90`，`whitespace-nowrap`
+ `px-2.5`，实测宽度差约 36px）。原报告称「整簇是靠 `margin-inline-start:auto` 右对齐的
——左边界会跳」，**这条只在 row 分支成立**：

> **评审更正**：`margin-inline-start: auto` 写在 `@container report (min-width: 900px)`
> 里（`globals.css:746`）。按 §3.1b，column 分支覆盖视口 < 1765px，**即绝大多数用户**。
> 在 column 分支里 `.report-actions` 是 `flex-start` 起排、`min-width:0`，
> 整簇**左边界恒定**，文案变窄只会让**右边界**内缩，不会产生"左跳"。
> 所以「生成态左边界跳动」是**大屏专属**的次要缺陷，不是通用症状。
> 修复验收里那条 `rect.left` 抖动 ≤ 1px 的断言，若只在笔记本宽度跑，**永远为真、
> 等于没测**——必须显式在 ≥1765px 视口跑一次才有意义。

真正在**所有**宽度都成立的生成态问题只有一个：**四个控件同时置灰 + 一个转圈，
没有一个视觉焦点说明"现在是生成在跑，其他只是暂时锁住"**（`ReportHeader.tsx:211-226`
的 `disabled={generating}` 与 `GenerateButton.tsx:164` 的 `loading`）。这条成立，
是修复要解决的问题；文案宽度那条要降级为附带项。

### 3.6 为什么现有测试没拦住

`web/tests/e2e/appearance.spec.ts:154-199` 只断言「不溢出、不重叠、内边距正确、
方向正确」：

```ts
expect(result.overflow || result.overlap).toBe(false);
expect(result.excess).toBeLessThanOrEqual(1);
expect(result.padding).toBe(width < 520 ? '8px' : '12px');
expect(result.direction).toBe(width < 900 ? 'column' : 'row');
if (width < 900) expect(result.actionsY).toBeGreaterThan(result.metaY);
```

最后一行甚至**把 column 换行写成了期望行为**。这解释了为什么外观回归测试全绿、
用户看到的却是乱的：测试守的是"没坏"，不是"好看"。

### 3.7 修复的真实拦路虎：现有断言把缺陷写成了契约（本节点新增）

原报告的方案 A 第 6 步说「把 `direction` 断言换成两行左边界相等」。方向对，
但**低估了改动量**，而且漏掉三条会直接冲突的既有断言。逐条列出：

**(1) `appearance.spec.ts:183` 的 28px 高度闸门**

```ts
const overflow = rects.some(r => r.width > 0 &&
  (r.left < outer.left - 1 || r.right > outer.right + 1 || r.height < 28));
```

它取的是 `.report-actions` 下**所有** `button`。于是任何低于 28px 的按钮
都判为"溢出"。这条直接约束了 §3.2 的结论：**章节/全文分段控件的外壳必须保持
32px**（内部 28px + 4px 内边距），因为把内部段压到 28px 以下就红。
→ 方案 A「统一到 28px 高度」与这条断言**不可同时成立**。

**(2) `appearance.spec.ts:195` 的 padding 断言**

`expect(result.padding).toBe(width < 520 ? '8px' : '12px')` 直接硬编码了
`.report-toolbar` 的两种内边距。改 `padding` 必须同步改这行，否则 264~899px 全红。

**(3) `appearance.spec.ts:196` 的 `direction` 断言**

`expect(result.direction).toBe(width < 900 ? 'column' : 'row')` 把
「column/row 二分」写死了。方案 A 的第 1 步是把 `.report-toolbar` 改成
`display:grid`——**grid 容器的 `flexDirection` 恒为初值 `row`**（不是 `column`），
于是 264 / 334 / 519 三档会立刻失败。这条必须重写，且重写时要意识到
「grid 没有 flexDirection」这件事。

**(4) 原报告完全没提到的第四条：AC-V1 的兄弟节点契约**

`GenerateButton.tsx:60-61` 的注释明确写着：

> 「迭代 3（`workflow-entry-visibility` §11.3.2.2）：按钮的直接兄弟节点是
> `EffectiveWorkflowChip`，保证"生成按钮 40px 半径内"能断言到"这次按什么流程研究"（AC-V1）。」

`GenerateButton.tsx:177-179` 的 `if (!showQuota && !chip) return button;` +
`<span className="inline-flex">` 包装，正是为了让 chip 成为 button 的**兄弟**。
所以方案 A 第 3 步「把 `GenerateButton` 拆成两个 flex item（按钮 + 芯片各自 `flex:none`）」
**会破坏这条刻意设计的可断言性契约**，且该契约有专门的验收条款号（AC-V1）。

→ 正确做法不是拆开，而是**让那层 `<span>` 自己成为唯一的断行单元并继承权威对齐**：
它已经是 `inline-flex`，加 `flex: 0 1 auto; min-width: 0` 即可，不必动兄弟关系。

> 小结：方案 A 的方向（收令牌 + 去掉 `margin-inline-start:auto` + 拆 `.report-top`
> 的嵌套滚动）是对的，但**第 2 步（统一高度 28px）与第 3 步（拆 GenerateButton）
> 各自会撞上一条既有契约**。这两步必须替换，方案才能落地。修正版见 §5 方案 A′。

---

## 4. 影响面

| 维度 | 影响 |
| --- | --- |
| 用户 | 所有在 `/[symbol]` 读报告的人；报告栏是所有阅读行为的唯一入口 |
| 触发宽度 | 报告栏 `< 900px` 即进入换行态；`< 520px` 时「生成于」独占一行（`.report-time{flex-basis:100%}`，`globals.css:707`） |
| 常见机器 | 1533×813 / 1366×768 笔记本在 100% 缩放即命中；1920 屏在 125% 缩放即命中；150% 缩放时章节页签开始横向溢出（实测溢出 11px @646px） |
| 状态 | 生成中（四控件同时置灰 + 按钮宽度跳动）、历史版本（横幅叠加）、区间联动（`RangeHint` 叠加）时最严重 |
| 可访问性 | 章节页签被横向切掉 1–2 个（7/9、8/9 可见），只能靠横向滚动或目录按钮找回；`.tab-short` 短标签在 `<520px` 才启用（`globals.css:766-769`），500px 附近仍是全称 |
| 机器化预算 | 首屏包不受影响（本诊断不引入任何新 chunk），但若采纳方案 B 需重跑 `check-bundle.mjs` |

不受影响：数据层、SSE、生成流程、报告渲染器（`ReportRenderer`）、
三栏比例真源（`web/lib/layout.ts` 不需要改）。

---

## 5. 候选方案

| 方案 | 做法 | 侵入性 | 风险 | 工作量 |
| --- | --- | --- | --- | --- |
| **A. 两行网格 + 统一控件尺度** | 页头固定为「信息行 / 操作行」两条可预期的行；新增 `--ctl-h:28px`、`--ctl-r:6px` 两个令牌让 Badge/Tag/IconButton/分段控件/生成按钮全部对齐到同一高度与圆角；`margin-inline-start:auto` 改为两行都 `justify-content: space-between` | 低：只改 `globals.css` 的 `.report-toolbar` 段 + 4 个组件的 className | 低：DOM 结构不变，现有 e2e 断言的 `direction`/`padding` 需同步改（本就该改） | ~0.5–1 天 |
| **B. 拆成三段式组件 + 溢出菜单** | 把 `ReportHeader` 拆成 `ReportIdentity`（标题/立场/目标价，主视觉）+ `ReportStatusChips`（次级事实，`<640px` 收进「更多信息」popover）+ `ReportActions`（主行动 + `⋯` 溢出菜单装导出/追问/定时） | 高：新增 2 组件 + 1 个 popover + 改 3 处调用 | 中：`VersionSwitcher`/`TrustBadge` 的 `aria-expanded` 语义与焦点归还都要重测；`appearance.spec.ts` 需重写该用例 | 2–3 天 |
| **C. 只修视觉不一致** | 统一高度 28px 与圆角 6px，消除"胶囊 vs 方块"混排；不动换行策略 | 最低 | 中高：S1/S3/S4 全部残留，用户核心抱怨（"生成按钮乱跑"）不解决 | ~2 小时 |

### 方案 A 的具体落点

1. `globals.css:688-748` 重写 `.report-toolbar`：`display:grid;
   grid-template-rows:auto auto; row-gap:6px`，两行都 `display:flex; flex-wrap:wrap;
   align-items:center; justify-content:space-between`，删掉 `margin-inline-start:auto`。
2. 新增令牌 `--ctl-h:28px` / `--ctl-r:var(--radius-sm)`，在
   `Badge.tsx:28,46`、`Button.tsx:34,90`、`ReportHeader.tsx:407-410`、
   `GenerateButton.tsx:177-184` 统一消费——**这不是"再写一套样式"，是把四套收成一套**。
3. `ReportHeader.tsx:209` 的 `.report-actions` 加 `row-gap:6px`，并把
   `GenerateButton` 拆成两个 flex item（按钮 + 芯片各自 `flex:none`），
   使窄栏下掉行的只有芯片，而不是整块 284px。
4. `globals.css:681-687` 去掉 `.report-top` 的 `max-height:55% / overflow:auto`，
   改为 `flex:none`——页头有确定高度，正文成为唯一滚动区（S4）。
5. `globals.css:707` 的 `.report-time{flex-basis:100%}` 改为 `<420px` 才生效，
   避免 500px 附近白扔一整行。
6. 补测试：在 `appearance.spec.ts` 现有用例里把 `expect(result.direction).toBe(...)`
   换成「两行块左边界相等（`metaX === actionsX`）」「所有控件高度 ∈ {28}」
   「生成按钮与其芯片始终同侧」，并新增 899/900 的断点接缝断言。

### 方案 A′（本节点的修正版 —— 替换 A 的第 1/2/3 步与第 6 步）

与 A 的差别只有四处，每处都对应 §3.2 / §3.7 里被证伪的一条。**方案骨架不变**：
不新增组件、不改组件树、不加 popover。

**A′-1｜重设断点，让 row 分支可达（替换 A 第 1 步的一半）**

按 §3.1b，`900px` 报告栏 ≈ `1765px` 视口。改为三段，用**报告栏自身宽度**而非视口：

| 报告栏宽度 | 形态 | 对齐策略 |
| --- | --- | --- |
| `≥ 720px` | row | `justify-content: space-between`，两段各占一端 |
| `520–719px` | **row + 允许 actions 折到第二行** | 第二行 `justify-content: flex-end`（保住"生成在右"） |
| `< 520px` | column | 两段都 `flex-start`，天然同轴 |

`720px` 对应视口约 `1412px`，覆盖 1440 / 1533 / 1600 / 1700 的绝大多数笔记本 ——
这才让"两段横排"从死代码变成主路径。

**A′-2｜`margin-inline-start:auto` 换成容器级 `justify-content`（替换 A 第 1 步的另一半）**

不要在两段之一上写 auto 边距（那正是 S1 洞的来源），而是在 `.report-toolbar` 的
row 形态上写 `justify-content: space-between`，并给 `.report-actions`
补 `margin-inline-start: 0` 覆盖。换行后**每一行**都重新走一遍 space-between，
末行不再贴左（§3.3 的更正）。

**A′-3｜按"类"统一形状，而不是统一高度（替换 A 第 2 步）**

§3.2 已证伪"统一到 28px"：`appearance.spec.ts:183` 的 28px 闸门要求分段控件
内部按钮 **≥ 28px**，外壳因此必然 32px。正确口径：

| 类 | 统一为 | 落地 |
| --- | --- | --- |
| 信息型（Badge / Tag / WorkflowMeta） | **全部胶囊**，保持 20px | `Badge.tsx:46` 的 `rounded-[var(--radius-sm)]` → `rounded-full` |
| 交互型（IconButton / VersionSwitcher / DiffBadge / 流程芯片） | **全部 6px 方块**，保持 28px | `DiffBadge.tsx:35`、`EffectiveWorkflowChip.tsx:80` 的 `rounded-full` → `var(--radius-sm)` |

高度**不动**：信息型 20px、交互型 28px，这个分层本身就是对的
（可点的更大、更好点，符合 Fitts 定律），读者的"乱"感来自同层内形状打架。
`workflow-meta` 的 `data-testid` 被 §3.7 之外的多处测试引用，改的是 shape 不是结构，安全。

**A′-4｜生成块只改包装的 flex 属性，不拆兄弟关系（替换 A 第 3 步）**

不拆 `GenerateButton`（那会破坏 AC-V1，见 §3.7-(4)）。改为
`GenerateButton.tsx:179` 那层 `<span>` 补 `flex: 0 1 auto; min-width: 0`，
并在段控 `@container` 里让它的 `flex-basis` 随宽度收缩。
效果：窄栏下仍是**一整块**掉行（语义不变），但配合 A′-2 的 space-between，
这块会落在**右侧**而不是左边缘 —— 用户抱怨的"生成跑左边去了"就此消失。

**A′-5｜`.report-top` 解除 `overflow:auto`，并同步处理 popover 的 observer 根**

`globals.css:681-687` 目前是 `flex: 0 1 auto; max-height: 55%; min-height: 0;
overflow: auto`。改为 `flex: none; overflow: visible`（不再有 `max-height`），
让页头高度 = 内容高度，正文 `ReportPanel.tsx:362` 成为**唯一**滚动区（S4）。

**这里有一条原报告遗漏的耦合，必须一起改**：`ReportPopover.tsx:103-108` 用

```ts
new IntersectionObserver(([entry]) => {
  if (entry && !entry.isIntersecting) onClose();
}, { root: anchor.closest('.report-top') })
```

把 `.report-top` 当滚动根。一旦 `.report-top` 不再是 scroll container，
`root` 就退化成 viewport 语义 —— 触发器滚出**视口**才关闭，而它原本的意图是
"滚出页头可见区就关闭"。后果不是崩溃，而是**popover 在正文滚动时不再自动收起**，
浮层会挂在原处错位。修 `overflow` 时必须回看这行，把 `root` 改成新的滚动容器
（正文那个 `overflow-y-auto`），或直接改成 `null` + 显式 `scroll` 监听。

**同时保留一条退出条件**：极端窄高窗口（如横屏平板 400px 高）里页头 + 正文
仍需要能滚。所以 `flex: none` 之外再加 `@media (max-height: 480px)`
回到 `flex: 0 1 auto; max-height: 55%; overflow: auto` —— 这才是"兜底"的落点，
而不是常态下的嵌套滚动。

**A′-6｜测试改造（替换 A 第 6 步，写入 §3.7 的四条约束）**

- 删除 `direction` 断言（`appearance.spec.ts:196`）——若用 grid 它恒为 `row`；
  改断言 `.report-toolbar` 的 `display` 与 `justify-content`。
- 保留并**加强** 28px 闸门（`:183`）——它是防止 A′-3 被人再改坏的护栏。
- 新增：`metaX === actionsX` 仅在 `<520px` 断言（column 分支），
  `≥720px` 时断言 `actionsRight === toolbarRight`（row 分支）。
- 新增：信息型芯片圆角集合 `size === 1`、交互型圆角集合 `size === 1`（**分类**断言，
  不是全局一个值）。
- 新增：视口 **≥1412px**（= 报告栏 720px 的临界点，见 A′-1）单独跑一次生成态，
  断言 `rect.left` 抖动 —— 因为「左边界跳动」只在 row 分支存在（§3.5 更正）。
  用 1765px 会漏掉 1440/1533/1600 这批最常见机器的 row 分支。

---

## 6. 推荐

> ⚠️ **本节为分析节点的原始推荐，已被文末 `## 评审结论` 修订。**
> 保留原文以便追溯；**以 `## 评审结论` 的「方案 A′」为准**。
> 差异：本节第 2 条把 S3 归因于「`GenerateButton` 把按钮和芯片包成一个 flex item」，
> 评审复核后认为该归因不完整（真因是换行后末行缺 `justify-content`，见 §3.3）；
> 本节验收口径里的「左边界相等」「所有控件高度只有 1 个取值」两条也已被 §3.2 / §3.7 证伪。

**推荐 A，并把 B 的「溢出菜单」作为第二步增量。**

理由：

1. 用户的四条抱怨里，S1（无对齐轴）、S2（三套语汇）、S4（嵌套滚动）是**纯布局与令牌**问题，
   A 全部覆盖且不动组件树——对一份有 **121 个** web 测试文件、`appearance.spec.ts` 又在
   量像素的仓库，这是风险最低的路径。
2. S3（生成块乱跑）的根因是「`GenerateButton` 把按钮和芯片包成**一个** flex item」
   （`GenerateButton.tsx:179-183`），这属于 A 的第 3 步，不需要 B 的组件拆分。
3. 只有当报告栏持续偏窄（用户把 K 线拉得很宽）时，才需要把导出/追问/定时收进 `⋯`——
   那是 B 的增量，可以独立上线、独立回滚。
4. **不推荐 C**：它会让「看起来整齐了、但生成按钮还是在窄栏里乱跑」这种更难解释的状态出现。

验收口径（写进测试，而不是靠肉眼）：

- 任意报告栏宽度下，`.report-meta` 与 `.report-actions` **左边界相等**；
  （⚠️ 已被证伪：row 分支下两者本来就应分居两端，见评审结论 §五）
- 页头所有可点控件的 `borderRadius` 与 `height` 各自只有 1 个取值；
  （⚠️ 已被证伪：高度本就该分 20/28 两层，见 §3.2）
- `panel.clientWidth` 从 460 → 1400 连续变化时，`.report-top` 高度单调且 ≤ 2 行；
- 生成态：按钮文案切换不改变整簇左边界（`rect.left` 抖动 ≤ 1px）；
  （⚠️ 仅 row 分支适用，见 §3.5）
- 章节页签在任意宽度下不出现"某个 Tab 完全不可见且无渐隐提示"。

---

## 7. 附件

- 探针（只读）：
  - `web/scripts/probe-report-header.mjs` — 9 档视口 × 断点定位
  - `web/scripts/probe-report-header-narrow.mjs` — 拖分隔条到极窄/极宽
  - `web/scripts/probe-report-header-tokens.mjs` — 视觉令牌与对齐轴测量
- 截图：`docs/diagnoses/report-header-toolbar-overflow/shots/`
  （`top-1920` / `top-1440` / `top-1280` / `wide-max` / `mid-800` / `narrow-min-460`）
- 原始症状：`.agentmesh/attachments/paste-1796044794736.png`

---

## 评审结论

> 评审节点：本文件由分析节点起草，本节点（评审）逐条复核源码后追加本节。
> **复核方式**：全部结论以**源码 + 既有测试断言**为准，逐行比对行号；
> 未重跑浏览器探针（§2 的 663px / 112–165px 等实测数字**沿用分析节点产出**，
> 本节点标注为"未经本节点复跑"，仅在其与源码推导一致时采信）。
> 凡"评审更正"处，均给出可直接核对的 `文件:行号`。

### 一、证据链逐条审计

| # | 原报告主张 | 判定 | 依据 |
| --- | --- | --- | --- |
| 1 | `margin-inline-start:auto` 造成 S1 空洞 | ✅ **成立** | `globals.css:746`，实测 663px 空洞 |
| 2 | 同一带里 20/28/32 三种高度是"乱"的直接来源 | ⚠️ **部分更正** | 32px 属正确形态；0px/16.8px 是伪影（§3.2） |
| 3 | 窄栏换行顺序 = DOM 顺序，故顺序错 | ⚠️ **更正** | 真因是末行缺 `justify-content`（§3.3） |
| 4 | `.report-top` 是嵌套滚动区 | ✅ **成立** | `globals.css:681-687` + `ReportPanel.tsx:362` |
| 5 | 生成态四控件同时置灰、无焦点 | ✅ **成立** | `ReportHeader.tsx:211-226` |
| 6 | 生成态"左边界会跳" | ⚠️ **降级** | 仅 row 分支成立（§3.5） |
| 7 | `appearance.spec.ts` 把换行写成期望 | ✅ **成立** | `:196-197` |
| 8 | 900px 是合理断点 | ❌ **证伪** | 需视口 ≥1765px（§3.1b，本节点新增） |
| 9 | 方案 A 第 2 步「统一 28px 高度」 | ❌ **不可行** | 撞 `appearance.spec.ts:183`（§3.7-1） |
| 10 | 方案 A 第 3 步「拆 GenerateButton」 | ❌ **不可行** | 破坏 AC-V1 兄弟契约（§3.7-4） |
| 11 | 修复只需改 `globals.css` + 4 处 className | ⚠️ **低估** | 还须改 `ReportPopover.tsx` 的 observer root（A′-5） |

**用户四条抱怨 → 根因归属（复核后）**

- 「页签/按钮/信息区挤成一大片」→ **S1 缺对齐模型**（真根因，全宽度都成立）
- 「乱、不统一」→ **同层内形状语言分裂**（真根因，但**不是高度**，是圆角）
- 「窄了就崩」→ **断点不可达 + 末行无对齐**（两个独立真因，原报告只识别了后者）
- 「页头自己有滚动条」→ **嵌套滚动**（真根因）

四条全部落到具体 CSS 行，无悬空归因。**证据链在修正 3 处、证伪 2 处后成立。**

### 二、最终推荐修复：方案 A′

**推荐且仅推荐 §5 的「方案 A′」**（= 原方案 A 的骨架 + 四处必要替换）。

一句话：**保留 A 的低侵入骨架（不新增组件、不改组件树、不加 popover），
但把"统一高度"换成"按类统一圆角"，把"拆 GenerateButton"换成"只放开包装的
flex 属性"，并把不可达的 900px 断点重设为 720px。**

理由（按重要性排序）：

1. **A′ 是唯一同时覆盖 S1/S2/S3/S4 且不撞既有契约的方案。**
   原 A 的 6 步里有 2 步会直接让现有测试变红或破坏已验收条款；
   B 的组件拆分对一份有 130+ web 测试、`appearance.spec.ts` 又在量像素的仓库
   属过度改造；C 完全不解决用户的核心抱怨（"生成按钮乱跑"）。
2. **改动面仍是可控的**：`globals.css` 一个段 + 4 个组件的 `className` 字符串
   + `ReportPopover.tsx` 一处 observer root。**无新增依赖、无新增 chunk**，
   首屏预算（`check-bundle.mjs`）不受影响。
3. **每条改动都有机器化验收**（见下节），不靠肉眼判断"好看了"。

### 三、不推荐项（明确否决）

| 方案 | 否决理由 |
| --- | --- |
| **C（只修视觉）** | S1/S3/S4 全残留。"生成按钮跑左边"是用户最直观的抱怨，C 完全不动它 —— 会产出"整齐但依旧乱跑"的更难解释状态。 |
| **B（三段式 + 溢出菜单）** | 非必要。S1/S2/S4 是纯布局与令牌问题，不需要新组件。B 应作为 A′ 之后的**独立增量**（仅当报告栏长期 <520px 才需要），可单独上线/回滚。 |
| **A 原版第 2 步（统一 28px 高度）** | 与 `appearance.spec.ts:183` 的 28px 闸门不可同时成立；且把 20px 信息芯片拉高会破坏信息/操作两层密度分级。 |
| **A 原版第 3 步（拆 GenerateButton）** | 破坏 `GenerateButton.tsx:60-61` 明示的 AC-V1 兄弟契约。 |
| **调 DOM 顺序 / 加 `order`** | 治错地方。换行顺序本身没错，错的是末行没右对齐（§3.3）。 |

### 四、落地顺序与风险

按此顺序做，每步都可独立验证、独立回滚：

1. **A′-2（容器级 `justify-content`）+ A′-1（720px 断点）** —— 先解决 S1/S3，
   这是用户抱怨的主体。风险最低，先拿收益。
2. **A′-3（按类统一圆角）** —— 纯 `className` 字面量替换，无结构变更。
3. **A′-5（`.report-top` 解嵌套滚动 + popover observer root）** —— 必须同上同下，
   单独改 `overflow` 会造成 popover 错位（唯一有行为风险的步骤）。
4. **A′-4（生成块 flex 属性）** —— 最后做，依赖第 1 步的对齐已就位。
5. **A′-6（测试改造）** —— 与前四步同步提交，不可延后。

**主要风险**：

- `appearance.spec.ts` 的 `direction` / `padding` 断言必须同步改，
  否则整组 e2e 红 —— 这是**预期内的红**，不是回归。
- A′-5 触碰 popover 生命周期，`VersionSwitcher` / `TrustBadge` / `WorkflowMeta`
  三个 popover 的 `aria-expanded` 与焦点归还需重测。
- 圆角统一后视觉密度变化需在**浅色 + 深色**两套主题下各看一次
  （`--radius-sm` 与 `rounded-full` 在深色下的描边观感差异更明显）。

### 五、验收口径（替换 §6 的原版，写入测试而非肉眼）

| 判据 | 断言 |
| --- | --- |
| 对齐轴 | `<520px`：`meta.left === actions.left`；`≥720px`：`actions.right === toolbar.right` |
| 形状统一 | 信息型芯片圆角集合 `size === 1`；交互型圆角集合 `size === 1`（**分类**，非全局单值） |
| 高度护栏 | `.report-actions` 内所有 `button` 高度 `≥ 28`（保留 `:183` 原闸门） |
| 换行归属 | 报告栏 460→1400 连续变化时，生成块 `rect.right` 始终贴近容器右缘（±8px） |
| 生成态 | 视口 `≥1412px`（row 分支）下 `rect.left` 抖动 ≤ 1px |
| 页头高度 | `.report-top` 的 `scrollHeight === clientHeight`（无内部滚动），除 `max-height≤480px` 媒体条件 |
| 页签可见性 | 任意宽度下无"某 Tab 完全不可见且无渐隐提示"（`table-fade` 两缘提示存在） |

### 六、遗留未解（交由修复节点决策，不阻塞）

1. `.report-time` 的 `flex-basis:100%` 在 `<520px` 独占一行的取舍（A 第 5 步建议改
   `<420px`）—— 属微调，A′ 不强制。
2. `docs/diagnoses/.../shots/` 下的历史截图未在本节点复核，
   修复后应重拍一批对照图（尤其 1440/1533 两档，它们在新断点下会从 column 翻到 row，
   属于**形态跳变最大的区间**，最值得看图确认）。

---

## 实施过程发现的方案缺陷

> 本节由修复节点（实施 A′ 时）追加。**结论：A′ 的 A′-4 不充分**，
> 264px 档「生成块 + 流程芯片」仍溢出报告栏右缘 28px。已在 A′-4 之外补一步 A′-4b。

### 一、实测：A′-4 落不了地

按 A′-4 只改 `GenerateButton.tsx:179` 那层 `<span>` 的 className
（`flex: 0 1 auto; min-width: 0`），在 e2e 断点用例里仍然越界。逐档探针（报告实宽 7 档）：

| 报告栏宽 | 越界控件 | 右缘超出 | `excess` |
| --- | --- | --- | --- |
| **264** | 流程芯片 `wf-effective-chip` | **+28px** | 28 |
| 334 / 519 / 520 / 719 / 720 / 900 | 无 | 0 | 0 |

坐标证据（264px 档，相对面板左缘）：生成按钮 `@x=8 w=132`，流程芯片 `@x=148 w=144`，
芯片右缘 292 > 面板宽 264。

### 二、根因：两层，A′-4 一层都没覆盖到

**（1）`.report-actions > * { flex: none }` 是无 `@layer` 的手写 CSS，优先级压过 Tailwind 工具类。**

`globals.css:706` 的 `.report-actions > *, .report-meta > * { flex: none; }` 直接命中包装
`<span>`；而在 `GenerateButton.tsx` 上加的 `shrink` / `min-w-0` 是 Tailwind 工具类，
在 Tailwind v4 里属于 `@layer utilities`，**比未分层的手写规则低**。
于是 A′-4 写进 JSX 的 `flex: 0 1 auto` 从未生效 —— 这是 A′-4 假设"加 className 即可"的错误。

**（2）流程芯片的 `min-w-[9rem]` = 144px 让 264px 档在算术上就不成立。**

264px 面板内可用宽度 = 264 − 2×8(padding) = 248px；
生成按钮 132 + `gap-2` 8 + 芯片 `min-w` 144 = **284px > 248px**。
所以即使包装收缩，芯片也必须在某个点让步，否则必然溢出。

### 三、A′-4 的另一处遗漏：A′-4 只考虑"整块掉行"，没考虑"块内两件装不下"

A′-4 的原文是"窄栏下仍是**一整块**掉行（语义不变）"。但 264px 档里这一整块
（284px）比容器（248px）还宽，**它自己就掉不了行** —— 只能在块内部再折一次。
A′ 全文没有这一步，属于断点重设到 520px 后暴露出的新边界：
`<520px` 现在是 column 分支，而 `.report-actions` 自身 `flex-wrap` 只负责块与块之间，
不负责块内部。

### 四、修正方案（A′-4b，与 A′-4 同源、不新增组件）

把"允许收缩"写进**能赢的层**（手写 CSS），并显式允许块内折行：

```css
.report-actions > span {
  flex: 0 1 auto;
  flex-wrap: wrap;
  justify-content: flex-end;
  min-width: 0;
}
```

- `flex: 0 1 auto` + `min-width: 0` 覆盖 `.report-actions > *` 的 `flex: none`；
- `flex-wrap: wrap` 让"按钮 / 芯片"在块内各占一行；
- `justify-content: flex-end` 保证折行后仍靠右，与 A′-2 的容器级右对齐一致。

装不下时芯片（144px 有 `min-w`，可独占一行）掉到第二行右对齐；
334px 及以上（可用 318px ≥ 284px）不折行，与 A′-4 的预期完全一致。

> 因此 JSX 侧的 `shrink` / `min-w-0` 两个工具类是**无效的**，已回退，
> 保持 `GenerateButton` 的 DOM 与 className 与修复前一致（AC-V1 兄弟关系不变），
> 只由 CSS 承担布局 —— 这样也避免了"两处声明、一处无效"的死代码。

---

## 评审结论（提交前终审）

> 本节由**评审节点**在提交前追加。复核方式：逐条 `git diff` 对照 A′ 的六步，
> 对每条给出「是否治根因 / 是否有相邻回归 / 风格是否一致」的判定，
> 全部结论都能用 `文件:行号` 或一次可复跑的命令核对。
> **行为验证**：`web` 套件 `121 passed / 1735 passed / 1 skipped`；
> 本次新增的 e2e 断点用例 `1 passed`（7 档宽度 264/334/519/520/719/720/900 全绿）。

### 一、逐条对照 A′

| A′ 步骤 | 落地位置 | 判定 |
| --- | --- | --- |
| A′-1 断点 520px | `globals.css:765` `@container report (min-width: 520px)` | ✅ **治根因**。520px 报告栏 ≈ 1135px 视口，1440/1533/1600 全部进入 row |
| A′-2 容器级对齐 | `globals.css:770` `justify-content: flex-end` + `:773` `.report-meta{margin-inline-end:auto}`；`margin-inline-start:auto` 已删 | ✅ **治根因**。换行后的每一行都重新右收，生成块不再落左缘 |
| A′-3 按类统一形状 | `Badge.tsx:53`（Tag→胶囊）、`DiffBadge.tsx:38`、`EffectiveWorkflowChip.tsx:81`（→`--radius-sm`） | ✅ **治根因**。高度未动，避开 `appearance.spec.ts:183` 的 28px 闸门 |
| A′-4 + A′-4b | `globals.css:718-723` `.report-actions > span` | ✅ **治根因**（写在能赢的层），AC-V1 兄弟关系未动 |
| A′-5 解嵌套滚动 | `globals.css:685-690` + 两个退出口 `:785` `:796`；`ReportPopover.tsx:109` | ✅ **治根因**，popover observer root 同步改掉，未留错位 |
| A′-6 测试改造 | `appearance.spec.ts:167-237` | ✅ 断点/对齐/圆角分类三条断言按 A′-6 口径重写 |

**没有一步只压症状**：S1 改的是对齐模型本身；S3 改的是断点可达性 + 行归属；
S4 改的是滚动容器归属（并把 popover 的 root 一起搬家）；
S2 改的是形状语言而不是高度。不存在"加个 `!important` 盖住"这类遮蔽式改法。

### 二、相邻路径回归排查（逐条实测或代码核对）

| 疑似风险 | 核查 | 结论 |
| --- | --- | --- |
| `Tag` 是 UI 基元，改 `rounded-full` 会波及其他页面 | 全部 7 处调用点：`PricePanel.tsx:489`、`VersionSwitcher.tsx:152,208`、`ReportHeader.tsx:97,98,100,160` | ✅ 全是"信息型芯片"，正是 A′-3 要统一的类；无一交互型 |
| `.report-outline` 跟着降到 520px 会改焦点目标 | `globals.css:780` 保留 900px；`ReadingView.tsx:210-212` 拿 `display` 当窄栏判据 | ✅ 已刻意保留，注释写明原因 |
| `ReportPopover` 的 `root:null` 让浮层在正文滚动时错位 | `autoUpdate` + `strategy:'fixed'` 逐帧重算位置；`outside`（pointerdown/focusin）仍是第一关闭通道 | ✅ 原 root 本就不是滚动容器，改 `null` 是**修正**而非降级 |
| `.report-top { flex: none }` 在矮窗口挤死正文 | `workspace.spec.ts:195` 断言 `height ≤ panel*0.55+1`；两个退出口覆盖 `max-height≤480px` 与 `<520px` | ✅ 该用例通过（19 passed） |
| 窄栏 264px 下生成块仍溢出 | 新增 e2e `264` 档断言 `excess ≤ 1` | ✅ 已过（A′-4b 生效） |

### 三、评审自查：我提出又否掉的 3 条（留档，避免下轮重复走）

复核源码后，本节最初写的三条"评审补充"里**有两条是我自己判错**，已全部回退，
不留在交付物里误导后来节点：

1. ~~「`appearance.spec.ts` 的圆角分类断言只覆盖了一半，`TrustBadge` / `WorkflowMeta` 漏采」~~
   —— **判错，已回退。** 原选择器是
   `.report-meta [data-testid="trust-badge"]` 与 `.report-meta [data-testid="workflow-meta"] > summary`，
   用的是**后代组合符**，`TrustBadge` 的根虽然是
   `<button data-testid="trust-badge">`（`TrustBadge.tsx:134,139`）、
   `WorkflowMeta` 的胶囊壳虽是 `<summary>`（`WorkflowMeta.tsx:80,82`），
   两者都**本来就能命中**。我把"直接子级 `span`"错误地套到了这两条上。
   只补了注释说明三者的标签差异，断言本身未改。

2. ~~「`GenerateButton.tsx` 的 `max-w-full` 是重复声明，应删」~~
   —— **判错，已回退。** `GenerateButton` 有两个调用点：
   `ReportHeader.tsx:251` 与 `EmptyReportState.tsx:61`，后者**不在** `.report-actions` 内，
   拿不到那条手写规则。`max-w-full` 对它不是重复声明，删掉会让空态大按钮在窄容器里溢出。

3. ~~「`ReportPopover.tsx:103-105` 的注释把 IO 机制解释错了」~~
   —— **未证实，已回退。** 我据"非滚动元素作 root 时裁剪矩形退化"断言"观察器根本不会回调"，
   但这是我对规范的推导，**没有实测**，而本项目没有可用的快速浏览器级验证手段。
   结论方向（`root: null` 是正确改法）不受影响，原注释不改。

**唯一保留并落地的一处**：`globals.css:681-684` 的注释**指向写错了位置** ——
它说"由**文件末尾**的 `@media (max-height: 480px)` 回退承担"，而该媒体查询在 `:785`，
文件其后还有内容；并且**漏提第二个退出口** `@container report (max-width: 519px)`（`:796`），
而后者才是手机宽度下真正防"正文被压到 0 高"的那一条。只改注释，不动规则。

> 教训记在这里：本轮我三次把"看起来可疑"当成"已证实"，都是在没有跑断言的情况下下的结论。
> 评审的产物是**可核对的事实**，不是可疑点的清单。

> 另：`ReportHeader.tsx:211-226` 的「生成中四控件同时置灰」是 §3.5 确认的**真缺陷**，
> 但 A′ 六步**没有包含它**。本次评审**不擅自扩范围**（会改交互语义，需要独立的
> 焦点说明与取舍），明确记为未覆盖项，见下「遗留」。

### 四、明确遗留（不阻塞本次提交）

1. **生成态焦点说明**（§3.5）：四个控件同时 `disabled + loading`，仍缺一个
   "生成在跑、其他只是暂锁"的视觉焦点。需要产品取舍，单独一轮做。
2. **`.report-time { flex-basis: 100% }`**（`globals.css:724`）在 520–719px 仍会独占一行；
   属 §3.6 遗留第 1 条，A′ 未强制。
3. **`shots/` 下的对照图**未重拍。1440/1533 在新断点下会从 column 翻到 row，
   是形态跳变最大的区间，建议下次改动时补图（属 §3.6 遗留第 2 条）。

### 五、提交范围

只提交与本次修复相关的 7 个文件 + 本诊断目录（`analysis.md` + `shots/`）+ 3 个只读探针脚本。
`web/docs/`（探针工作目录写错产生的 8 张重复截图）**不入库**，已就地清理。
