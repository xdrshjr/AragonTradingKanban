# 投研报告章节导航布局混乱（横向页签条）— 诊断分析

- 日期：2026-12-18
- 范围：`/[symbol]` 工作台右栏「投研报告」面板（`.report-panel` / `.report-top` / 正文容器）
- 结论级别：已复现、已定位到具体组件与 CSS 规则
- 本节点只做诊断，**不写修复代码**（仅新增只读探针 `web/scripts/probe-report-section-tabs.mjs` 与截图）
- 产物路径：`docs/diagnoses/report-section-tabs-layout/analysis.md`

---

## 1. 问题描述

用户反馈（原文）：

> 项目现在在打开之后，这样的一个进行具体标题的查看，这个页面看起来太丑了，就是尤其是很多这个图标，还有这个样式布局的排布，它现在都是混乱的，尤其是右边的这个具体的标的内容显示
> 上面我能看到横向排布的多个页签，什么包括全部、核心论点、宏观与市场背景，什么乱七八糟各种各样的页签。但是这个排布然后这样排不合理，也不好看。它应该是在右侧下方的这个面板的左边，这个容器的左边，然后有竖向的这样的分章节的菜单，然后让用户去选择的这种形式。不要以这种页签的方式去显示多个章节，太丑了

把用户的「丑 / 乱」拆成可核对的症状（对应用户截图
`.agentmesh/attachments/paste-1797585052080.png`，3042×1624，右侧为报告栏）：

| 编号 | 症状 | 截图 / 实测 |
| --- | --- | --- |
| S1 | 报告正文**上方**横排一长串章节页签（全部 / 核心论点 / 宏观与市场背景 / 资讯与舆情 / 基本面 / 同业对比与相对估值 / 技术面与回测 / 估值与相对位置 / 资金面与市场情绪 / 综…），排不下就出现**横向滚动条** | 截图可见横向滚动条被截断在「综…」；`probe-report-section-tabs.mjs` 实测 12 章标题合计宽度 ~1100px（评审复测 1106px，见 §3.5），而 1533 视口下可用 tablist 只有 ~720px（溢出 ~386px） |
| S2 | 页签条与右侧「目录」图标按钮（`ListTree`）并列；加上上方信息芯片 + 操作区的一排图标（导出、分享、追问、定时、生成等），页头区域控件语汇和视觉层级混杂 | 截图顶部两行：元信息芯片行 + 操作图标行，再往下是页签条；`.report-top` 实测在 1440/1533 视口高 112px，其中页签条占 34px |
| S3 | 章节导航被放在**页头**内，正文容器里没有目录位置——用户期望的「右侧面板左边、容器左边的竖向分章节菜单」在默认视图里**完全不存在** | `ReportHeader.tsx:89` 把 `<SectionNavigation />` 放在 `<header>` 里；`ReportPanel.tsx:385-389` 的默认正文只是单栏 `article`（`max-w-[820px]`） |
| S4 | 仓库其实已经有「竖向大纲」设计（`GroupedOutline` 5 组 12 章），但只在 `view=full` 的 `ReadingView` 里出现，而且报告容器宽度 < 900px 时被 `display: none` 隐藏；默认视图 `view=tabs` 根本用不到它 | `ReadingView.tsx:386-393`；`globals.css:803 / 853-855`；`WorkspaceClient.tsx:134` 默认 `initialView = 'tabs'` |
| S5 | 三种章节导航同时存在、彼此不知情：① 顶部横向页签；② 顶部「目录」图标按钮弹出的平铺列表；③ 全文视图的左侧分组大纲——用户看到的是重复与混乱 | ① `ReportHeader.tsx:348-377`；② `ReportHeader.tsx:380-411`；③ `ReadingView.tsx:386-393` + `GroupedOutline.tsx` |

> 本报告与既有 `docs/diagnoses/report-header-toolbar-overflow/analysis.md` 的关系：
> 上一轮修的是**页头工具带**（信息条 / 操作条对齐与换行）；它刻意保留了章节页签条
> （该报告 §3.6 甚至提到「页签被横向切掉」只是作为影响面列出）。
> 本轮用户抱怨的核心正是**留在页头的横向章节页签这一形态本身**，以及正文没有左侧竖向菜单。

---

## 2. 复现步骤

无需 Python、数据库或网络：e2e 的 fake API 已足够（8 章 fixture 可复现窄栏溢出）；
12 章机构级报告可按下面「12 章复现」在真实报告上复核。

### 2.1 起环境（Windows / cmd）

```bat
:: 终端 1 —— fake API（零依赖）
cd /d M:\takoAI\AragonTradingKanban\web
set "FAKE_API_PORT=8010"
node tests/e2e/fixtures/fake-api.mjs

:: 终端 2 —— 前端（注意 NODE_ENV，见下方环境陷阱）
cd /d M:\takoAI\AragonTradingKanban\web
set "NODE_ENV=development"
set "NEXT_PUBLIC_API_BASE=http://127.0.0.1:8010"
set "INTERNAL_API_BASE=http://127.0.0.1:8010"
set "AGENT_MODE=mock"
npx next dev --port 3010
```

浏览器打开 `http://127.0.0.1:3010/CN:600519.SH`。

### 2.2 看到问题

1. **默认视图就是 `view=tabs`（章节页签模式）**
   - 在页头（`.report-top`）下方能看到一条横向排列的 `role="tablist"`：
     `全部 / 核心逻辑 / 资讯与舆情 / 基本面 / 技术面与回测 / 估值 / 综合研判与预测 / 风险 / 催化剂与跟踪项`
     （`web/tests/e2e/fixtures/depth-sections.mjs` 的 8 章 fixture，共 9 个页签）。
2. **窄栏下页签被裁切**
   - 把浏览器窗口缩到约 620×800（报告栏 564px）：
     页签条横向溢出 93px，「催化剂与跟踪项」整项不可见。
   - 缩到 520×800（报告栏 464px）：横向溢出 185px，
     「综合研判与预测 / 风险 / 催化剂与跟踪项」3 项不可见。
3. **12 章生产报告（用户截图里的形态）在任何常见宽度都放不下**
   - 生产截图页签为 12 章：核心论点 / 宏观与市场背景 / 资讯与舆情 / 基本面 /
     同业对比与相对估值 / 技术面与回测 / 估值与相对位置 / 资金面与市场情绪 /
     综合研判与预测 / 风险 / 催化剂与跟踪项 / 数据口径与合规声明（加「全部」共 13 项）。
   - 实测（`probe-report-section-tabs.mjs` 同款 DOM 字形/内距测量）这 13 项合计宽约 **1106px**；
     1533×813 视口下报告栏 780px、tablist 可用宽度 **720px** → 溢出约 **386px**（截图里的滚动条 + 「综…」裁切）；
     1440×900（报告栏 732px、tablist 672px）溢出约 **434px**；
     即使 1920×1080（报告栏 977px、tablist 917px）仍溢出约 **189px**。
4. **用户想要的竖向菜单在哪里**
   - 打开 `http://127.0.0.1:3010/CN:600519.SH?view=full` 切到全文视图，仍看不到左侧大纲：
     1440×900 视口下报告栏 732px < 900px 容器断点，`.report-outline` 被 `display: none`
     （`probe` 实测 `outlineDisplay: "none"`、`outlineItemCount: 8` 但宽高均为 0）。
   - 只有把报告栏拖到 ≥900px（约 ≥1765px 视口）全文视图才出现 176px 左侧大纲。

### 2.3 自动化复现（本节点留下，只读）

```bat
cd /d M:\takoAI\AragonTradingKanban\web
:: 前置：fake API 8010 + next 3010 已起（见 2.1）
node scripts/probe-report-section-tabs.mjs
```

输出汇总（本次实测，9 个页签的 fake 8 章报告）：

| 视口 | 报告栏 | 页签数 | 完全可见 | tablist 横向溢出 | 页签条高 | 页头高 |
| --- | --- | --- | --- | --- | --- | --- |
| 1533×813 | 780px | 9 | 9 | 0px | 34px | 112px |
| 1440×900 | 732px | 9 | 9 | 0px | 34px | 112px |
| 1920×1080 | 977px | 9 | 9 | 0px | 34px | 112px |
| 900×800 | 844px | 9 | 9 | 0px | 34px | 112px |
| 620×800 | 564px | 9 | **8** | **93px** | 34px | 144px |
| 520×800 | 464px | 9 | **6** | **185px** | 34px | 164.8px |

截图落在 `docs/diagnoses/report-section-tabs-layout/shots/`
（`report-*.png`、`top-*.png`、`full-1440.png`）。

### 2.4 环境陷阱（本机踩到的，记下来）

- 本机 `:3000` 端口被另一个项目（`M:\takoAI\Ecliptrix` 的 next server）占用，且该进程不服务本仓库路由，
  所以必须用 **3010**（`playwright.config.ts` 的约定），不要复用 3000。
- 本机 shell 可能带 `NODE_ENV=production`：此时 `npx next dev` 会把 middleware 编译成生产产物并在
  首次请求抛错/整站 500。必须显式 `set "NODE_ENV=development"`。
- `set VAR=value` 在 cmd 里尾部会留空格，表现为 URL 带空格解析失败；一律用 `set "VAR=value"`。
- 探针脚本 import `playwright` 必须放在 `web/scripts/` 下运行（`web/node_modules` 才解析得到）；
  在仓库根 `.run/` 下运行会 `ERR_MODULE_NOT_FOUND: Cannot find package 'playwright'`。

---

## 3. 根因分析

### 3.1 根因一句话

**章节导航的形态与位置在代码里被写死为「页头里的横向 tablist」**：
`ReportHeader.tsx` 的 `SectionNavigation` 把 `detail.doc.sections` 全部章节平铺成
`role="tablist"` + `overflow-x-auto` 的单行按钮条，并把它渲染在 `<header>` 内；
默认正文 `ReportPanel` 是单栏 `article`，**容器布局里没有给左侧竖向导航留任何列**。
仓库已有的竖向分组大纲（`GroupedOutline` / `ReadingView`）只在 `view=full` 且报告栏 ≥900px 时出现，
普通笔记本宽度和默认视图都看不到。

### 3.2 证据链（源码 + 实测）

| # | 证据 | 位置 | 证明什么 |
| --- | --- | --- | --- |
| 1 | `<SectionNavigation {...props} />` 直接写在 `<header className="border-b ...">` 里 | `web/components/report/ReportHeader.tsx:89` | 章节导航是**页头**的一部分，而不是正文容器的一部分 |
| 2 | `SectionNavigation` 返回 `.report-tabs` → `<div role="tablist" ... className="flex min-w-0 items-center gap-0.5 overflow-x-auto">` | `web/components/report/ReportHeader.tsx:295-414`（重点 `:348-356`） | 所有章节被排成**单行横向**容器，放不下靠 `overflow-x-auto` 横向滚动 |
| 3 | 页签按 `['all', ...sections.map(...)]` 平铺全部章节，每个 `SectionTab` 是 `role="tab"` | `web/components/report/ReportHeader.tsx:357-376`、`:465-510` | 12 章就是 13 个平铺页签，没有任何分组/折叠/竖排 |
| 4 | 页签条右侧还有一个 `ListTree` 图标按钮打开一份平铺 `<nav>` 目录（`showToc`） | `web/components/report/ReportHeader.tsx:380-411` | 第二套章节导航 + 一个额外图标入口，与页签条语义重复 |
| 5 | 默认视图是 `view=tabs`，不是带大纲的 `full` | `web/components/shell/WorkspaceClient.tsx:134`（`initialView = 'tabs'`）；`ReportPanel.tsx:368-384` 只有 `view === 'full' && summary` 才走 `ReadingView` | 用户打开报告默认看到的就是横向页签 |
| 6 | 默认视图正文是单栏 `article className="mx-auto max-w-[820px] px-5 py-4"` | `web/components/report/ReportPanel.tsx:385-389` | 容器里没有左侧导航列；要放竖向菜单必须改正文的两栏布局 |
| 7 | 竖向分组大纲只存在于 `ReadingView`：`<ReportOutline ... className="report-outline sticky top-2 max-h-[calc(100vh-96px)] w-[176px] shrink-0 overflow-y-auto" />` | `web/components/report/ReadingView.tsx:386-393` | 仓库已有现成的竖向菜单视觉与交互模式，但只在全文视图出现 |
| 8 | `.report-outline { display: none; }`，仅 `@container report (min-width: 900px)` 才 `display: block` | `web/app/globals.css:803`、`:849-855` | 常见笔记本宽度（如 1440 视口报告栏 732px）连全文视图的竖向大纲都被隐藏 |
| 9 | 代码注释自己写明：「为什么不是 12 个平铺 Tab：…12 个中文标题一定溢出；而『横向滚动找第 9 个 Tab』是所有导航范式里最差的一种。」 | `web/components/report/GroupedOutline.tsx:19-22` | 仓库设计者已判定平铺横向页签是最差的导航范式，但默认视图仍在使用它（自相矛盾的根因证据） |
| 10 | 实测 9 个页签（8 章 fixture）：564px 容器溢出 93px 隐藏 1 章；464px 溢出 185px 隐藏 3 章 | `probe-report-section-tabs.mjs` 输出（见 §2.3） | 横向页签在窄栏下直接裁掉章节，用户找不到后面的章节 |
| 11 | 按用户截图的 12 章标题在页面同款字体/内距下量得 13 项合计 ~1106px；1533 视口 tablist 可用 ~720px（溢出 ~386px），1440 视口 ~672px（溢出 ~434px），1920 视口 ~917px（溢出 ~189px） | DOM 量字（同 §2.3 环境；评审复测见 §3.5） | 12 章报告**在任何常见宽度**都放不下横向页签条——不是某个窄视口特例，是结构性不成立 |
| 12 | 用户截图 | `.agentmesh/attachments/paste-1797585052080.png` | 可见横向滚动条 + 「综…」截断；页面上方是芯片/图标工具条、页签条、右侧目录图标，视觉层级混乱 |

### 3.3 为什么「看起来丑 / 乱」的次级来源（同一根因的伴生缺陷）

1. **信息密度被堆在页头**：`.report-top` 内依次是
   - `ReportMetadata` 的 7~8 枚 Badge / Tag / 徽标 / 流程芯片（`ReportHeader.tsx:94-153`）
   - `ReportActions` 的 6~8 个图标/按钮（版本、定时、diff、导出、分享、追问、生成按钮+流程芯片）（`ReportHeader.tsx:208-292`）
   - 再加横向章节页签条（`:348-390`）与目录按钮
   在 1440/1533 视口下页头实测高 112px（`probe-report-section-tabs.mjs`），
   用户截图里还被 2 行信息 + 2 行操作 + 页签条切成多层，视觉上没有「先看正文」的主次。
2. **横向滚动条本身很刺眼**：`overflow-x-auto` 配合全站 `*::-webkit-scrollbar { height: 10px }`
   （`globals.css:237-262`）在页签条下方画出一条横向滚动条（截图可见），
   页签条 `.report-tabs` 高 34px；同时还有 `useScrollEdges` 的左右渐隐遮罩
   （`ReportHeader.tsx:378-379`），滚动条 + 渐隐 + 截断文字造成多重视觉噪声。
3. **ARIA tab 语义与「只显示当前章节」实现不一致（伴生可访问性问题）**：
   - 每个 `SectionTab` 的 `aria-controls` 指向 `report-section-${id}`（`ReportHeader.tsx:367-372`、`462-472`），
     但默认正文只在 `activeSection !== 'all'` 时渲染一个 `role="tabpanel"`，且其 id 是
     `report-section-${activeSection}`（`ReportPanel.tsx:434-438`）；
   - 非激活 tab 的 `aria-controls` 目标**不存在**；「全部」的 `aria-controls="report-section-all"`
     也永远没有对应元素（`ReportPanel.tsx:436` 在 `activeSection === 'all'` 时 `id={undefined}`）。
   - 这是横向 tablist 形态固有的一个问题（所有章节的 `aria-controls` 要指向各自面板，
     但实现为单面板按需替换），后续若保留 tab 语义必须一起修。
4. **键盘左右键依赖横向滚动**：`handleTabKeyDown` 只接 `ArrowLeft/Right/Home/End`
   （`ReportHeader.tsx:310-345`），切章后还调用 `scrollIntoView({ inline: 'center', block: 'nearest' })`
   （`ReportHeader.tsx:302-308`）横向滚页签条；换成左侧竖向菜单后应为 `ArrowUp/ArrowDown`。

### 3.4 为什么既有测试没有拦住

- `web/tests/report-tabs-depth.test.tsx:26-98` 把「全部 + 各章是横向 tablist / ArrowRight/ArrowLeft
  切章 / scrollIntoView inline:center」写成了期望行为——它守的是 tablist 的实现细节，
  不是「导航必须竖向 / 不能横向滚动」。
- `web/tests/e2e/workspace.spec.ts:267-275` 断言 `.report-tabs [role="tab"]` 的 Home/ArrowRight 焦点行为；
  `:309-334` 用 `getByRole('tab', { name: '估值' })` 断言切章后布局保持。
- `web/tests/report-digest.test.tsx:72-82`、`web/tests/review-regressions.test.tsx:124-148`
  都通过 `getByRole('tab', { name: ... })` 和 `getByRole('tabpanel')` 驱动章节切换。
- 外观 e2e `appearance.spec.ts` 只量 `.report-meta` / `.report-actions` 的对齐/圆角/高度，
  不检查章节页签条的形态；它甚至把 `report-tabs` 当作测量参照
  （`web/scripts/probe-kline-panel-parity.mjs:66`）。
- 结果：所有测试全绿，用户看到的仍是横向溢出页签条。

### 3.5 评审补充证据与数学校正（评审节点本轮实测复测）

复测环境同 §2.1 / 2.3（fake API 8010 + next dev 3010，默认无持久化布局），复测脚本只读、测完已删除；
以下全部数据来自**当前工作树**（`ReportHeader.tsx` / `ReportPanel.tsx` / `globals.css` 与 §2 所述一致，未改动过报告组件）。

| # | 复测项 | 结果 | 对正文的修正 |
| --- | --- | --- | --- |
| R1 | 报告栏实宽（`computeWidths(viewport, DEFAULT_LAYOUT)` 实测，`AppShell.tsx:309` + `layout.ts:88-127`） | 1920→977 / 1600→814 / 1533→**780** / 1440→732 / 1400→712 / 1366→695 / 1280→646 / 1100→**899** / 1024→**823** / 960→**759** / 900→844 / 620→564 / 520→464 px | 原文 1533 写 825、1600 写 850 是旧值；正确为 780 / 814。而且面板宽度**不随视口单调**：视口 <1280 时 K 线栏折叠（`layout.ts:99-102`），报告栏反而变宽（1100→899、1024→823、960→759 都 > 1280→646）。断点必须用**容器查询**（`.report-panel` 已是 `container: report / inline-size`），不能按视口 |
| R2 | 12 章 +「全部」13 项按 `.report-tabs [role="tab"]` 的 computed 字体 / 内距 / 间距量宽 | **1106px** | 原文 1052px 偏低 54px |
| R3 | 溢出量 = 1106 − tablist 可用宽 | 1533→**386px**（可用 720）、1440→**434px**（可用 672）、1920→**189px**（可用 917） | 原文 287 / 135 已按 R1/R2 重算（§1 S1、§2.2、§3.2 #11、§4 均已改） |
| R4 | 默认 `view=tabs`、`activeSection='all'` 下 `aria-controls` 悬空数 | `[role="tabpanel"]` 数量 **0**，**9/9 个 tab 的 `aria-controls` 全部指向不存在的 id**；切到某章后仅激活项 1 个有效、其余 8 个仍悬空 | §3.3-3 原句「非激活 tab 悬空」低估范围（把「全部」也算漏了），已补正 |
| R5 | `?view=full`（768×900）下的页头 | 页头**仍然**渲染 9 个横向章节页签 + 「目录」按钮，`.report-outline` 为 `display:none`，`document.activeElement` 的可访问名是「目录」 | `<SectionNavigation />`（`ReportHeader.tsx:89`）**不受 `view` 控制**：横向页签条在两种阅读视图都存在，重复导航是三套而非两套；同时证实全文视图的焦点契约依赖「目录」按钮（`ReadingView.tsx:213-215`） |
| R6 | 1440 默认布局下把分隔条拖 +230px 后报告栏宽 | 732 → **~504px**（`dragKline` 后 `computeWidths`） | 按 `<720px` 隐藏 rail 的方案，`workspace.spec.ts:309-334` 在拖拽后仍 `expect(chapter).toHaveAttribute('aria-selected','true')`，此时 `role="tab"` 项已不在 DOM（抽屉未打开）→ 必须同步改该断言（以 `#report-section-valuation` 验状态）或让该用例先断言再拖拽 |
| R7 | 全文视图「目录」按钮的 e2e 依赖 | `workspace.spec.ts:181-200` 在 320×568、844×390、720×450 三档（报告栏 **264 / 788 / 664px**）断言 `button[name='目录']` 被聚焦、点击后存在 `navigation[name='目录']` | 方案 A 原文「宽容器下删除目录按钮」会在 844（面板 788 ≥ 720 但 < 900）与 720（664 < 720）两档破坏既有 e2e；`目录` 按钮**不能**随 `SectionNavigation` 一起删 |

两个「备选解释」的反证（供 §评审结论 2 引用）：

- **E1（短标签能不能让横向页签放得下）**：用 `sectionShortTitle` 把 13 项压到约 557px < 720，**确实能放下**。
  但①仍违背用户明确否定的「横向页签」形态；②违反既有合同 `report-tabs-depth.test.tsx:32-39`
  （可见文案 == 完整标题，只有一份文本）；③没有解决位置（页头而非正文左侧）。
  ⇒ 不构成替代方案。它只说明：**溢出不是根因的唯一表现，形态与位置才是；溢出只是放大器**。
- **E2（默认直接切 `view=full`）**：`ReadingView` 在面板 <900px 时 `.report-outline` 仍 `display:none`
  （`globals.css:803/853-855`），1440 视口面板 732 < 900，切过去依旧没有竖向导航；且会改默认
  阅读语义与 e2e（`.report-top` tabpanel 断言）。归入方案 B 的后续阶段。

---

## 4. 影响面

| 维度 | 影响 |
| --- | --- |
| 用户 | 所有在 `/[symbol]` 阅读报告的人；报告栏是阅读报告的唯一入口；新生成的机构级 12 章报告（`depthLevel=2`，`FULL_SECTION_ORDER_V2`，`api/app/schemas/report.py:714-727`）全部命中 |
| 章节数 | 5 章（old）+ 3 深章（8 章）+ 4 新章（12 章）；章数越多越拥挤：8 章 fixture 在 ≤564px 容器即隐藏章节，12 章报告即使 1920 视口也溢出 ~189px |
| 常见宽度 | 1440/1533/1600/1920 视口：报告栏约 732 / 780 / 814 / 977px；12 章横向页签条在所有这些宽度都溢出（~434 / ~386 / ~352 / ~189px） |
| 交互 | 章节点选、键盘 ←/→/Home/End、`?section=`/`?block=` 深链、研判条维度 chip 跳转（`jumpToDimension` → `jumpToBlock` → `setActiveSection`）、trust badge 样本跳转均依赖 `activeSection` 状态与非显式 tab id；重构时必须保持这些入口可达 |
| 可访问性 | 被裁掉的页签需要横向滚动才能找到（无可见滚动提示时有渐隐遮罩，但键盘焦点依赖横向 scrollIntoView）；非激活 tab 的 `aria-controls` 指向不存在的元素（§3.3-3）；页签与目录按钮、竖向大纲三套导航并存造成读屏/键盘路径混乱 |
| 移动端 / 窄栏 | `@container report (max-width: 519px)` 下页头 165px 高且页签条横向滚动；手机上要在一条横向滚动条里找 12 章，几乎不可用 |
| 机器化预算 | 本诊断不引入新依赖、不改组件；若按推荐方案 A 把竖向导航移入正文，需重跑 `npm --prefix web run bundle`（`check-bundle.mjs` 守 250KB 首屏预算与 `LAZY_PANELS`：`ReportOutline` / `ReadingView` 不得进首屏）与 `npm run test:web` / `npm run test:e2e` |

不受影响：API / 数据模型（章节顺序来自 `FULL_SECTION_ORDER_V2` 与 `doc.sections` 顺序，不需要改后端）、
报告渲染器 `ReportRenderer`（12 种块）、K 线面板、三栏比例真源 `web/lib/layout.ts`、生成流程与 SSE。

---

## 5. 候选修复

> 目标：把「页头横向页签条」改成「正文容器左侧的竖向分章节菜单」，同时去掉第三个重复入口
> （目录图标）在宽容器下的冗余；窄容器需要可退化的入口而不是横向滚动。

| 方案 | 做法 | 侵入性 | 风险 | 工作量 |
| --- | --- | --- | --- | --- |
| **A. 正文内左侧竖向章节菜单（推荐）** | 删除页头的横向 `SectionNavigation`（`ReportHeader.tsx:89`）；在 `ReportPanel` 正文区（`:367`）改为「左 `aside` 竖向导航 + 右 `article`」两栏；菜单沿用 `activeSection` 过滤语义与现有 id/键位契约但改为垂直：`role="tablist" aria-orientation="vertical"`，`ArrowUp/Down/Home/End`；10 章以上（或 12 章）可按 `SECTION_GROUPS` 分组标题呈现；容器宽度不足（例如 `<720px`）时把菜单收进「章节」按钮的 popover/drawer，仍不用横向滚动 | 中：改 `ReportPanel.tsx`、`ReportHeader.tsx`、`globals.css`，新增约一个 `SectionRail` 组件；约 4 个源码文件 + 5 个测试文件 | 中：需同步改 5 个测试文件与 e2e 选择器；`aria-controls` 单面板语义需修（§3.3-3）；两栏下正文宽度变窄（732px 面板 − 200px 导航 = ~500px 正文），需要设置 `max-w` 与断点；首屏预算要验 | 1–2 天 |
| **B. 统一使用全文视图的分组大纲（连续滚动 + 左侧 sticky 大纲）** | 把默认 `tabs` 视图改成类似 `ReadingView` 的连续长文：所有章节同时在右侧正文，左侧固定 `GroupedOutline`（5 组 12 章）随滚动高亮，点章节滚动定位；`章节 / 全文` 合并或移除 | 高：交互语义从「只看一章（tabpanel 过滤）」变为「滚动定位」；影响 `ReportPanel` 状态、深链、`jumpToBlock`、ReadingView 焦点策略、`GroupedOutline` 懒加载边界；`ReportOutline` 必须移出懒加载（与 `LAZY_PANELS` 冲突）或常驻首屏 | 高：`ReadingView.tsx:210-219` 拿 `.report-outline` 的 `display` 判窄廊焦点目标；`workspace.spec.ts` 断言 `.report-top` 高度与 tabpanel；`report-tabs-depth.test.tsx` 整个文件需要重写；`?section=` 深链与 `activeSection` 过滤逻辑要重构 | 3–5 天 |
| **C. 保留横向页签，改为自动换行 / 折叠到「更多」菜单** | `.report-tabs [role="tablist"]` 允许 `flex-wrap: wrap`，超出时把后面的页签收进 `⋯`/下拉；仍位于页头 | 低：改 `ReportHeader.tsx` + `globals.css` + 少量测试 | 低-中：不满足用户「左侧竖向分章节菜单」的明确要求；自动换行会让页头变高（840px 宽 12 章约 2 行、窄栏 3~4 行），与 `.report-top` 高度/滚动预算（`workspace.spec.ts:195` `height ≤ panel*0.55`）冲突；「更多」下拉仍是第二套导航 | 0.5 天 |
| **D. 纯下拉/命令面板选择章节** | 删除页签，改为一个 `章节：核心逻辑 ▾` 的 `select`/popover；选择后过滤正文 | 低 | 低-中：省空间但看不到章节全貌与章节间关系，不符合「竖向菜单」；仍需处理 `?section=` 深链高亮 | 0.5 天 |

### 关键取舍（为什么不是直接选 B）

1. **用户要的是「竖向分章节菜单」，不是「重做阅读模式」。**
   方案 A 直接满足位置（正文容器左侧）+ 形态（竖向）+ 去除横向滚动条，
   且保留现有 `activeSection` 过滤（点章节只显示该章）行为，风险最小。
2. **B 的改动会扩散到全文视图/焦点/懒加载边界，且属于产品语义变更**：
   `ReadingView.tsx:210-219` 以 `.report-outline` 的 `display` 决定进入全文时焦点给目录按钮还是大纲首项
   （`globals.css:849-852` 的注释专门写明该断点不能跟着降，否则 e2e 红）。
   它应是 A 之后的独立阶段（若未来决定把「章节 / 全文」合并为连续文档），不应与本修复捆绑。
3. **C/D 不满足核心诉求**，只能作为 A 的窄容器降级分支。

---

## 6. 推荐修复

> ⚠ 本节是诊断节点的原提案；**最终实施边界以文末《评审结论》为准**（A′ 修订版，修正了 3 处落点缺陷：保留目录按钮、窄容器下 rail 隐藏的处理、禁止静态引入 GroupedOutline）。

**推荐方案 A：把章节导航从页头横向页签条，改为正文容器左侧的竖向章节菜单（窄容器退化为「章节」抽屉/popover）。**

### 6.1 具体落点（供修复节点实施，本节点不写 fix 代码）

1. **移除页头横向页签**
   - `web/components/report/ReportHeader.tsx:89` 删掉 `<SectionNavigation {...props} />`；
   - 删除/重写 `SectionNavigation`（`:295-414`）与横向 `SectionTab`（`:465-510`）；
   - `ReportHeader.tsx:380-411` 的「目录」`IconButton`（`ListTree`）在宽容器下删除
     （竖向菜单已承担导航，去掉重复图标入口）；窄容器下保留/改名为「章节」抽屉触发按钮。
   - `ReadingModeSwitch`（`:421-463`）如果两视图仍保留则不动；「章节/全文」是阅读模式切换，不是章节页签。
2. **正文改为两栏**
   - `web/components/report/ReportPanel.tsx:367` 的滚动容器内，新增
     `<div className="report-body-layout">`：左侧 `<aside className="report-section-rail">`（竖向菜单），
     右侧为现有 `<article ...>`（`:385-503`）；
   - 保持 `article` 的深链锚点 `id="report-body"`、`data-print="full"`、`tabIndex={-1}` 与
     现有 `visibleSections` 过滤逻辑（`:203-206`）不变；
   - 现有「正文头」（`doc.headline` / `summary` / `MetricGrid` / `ReportDigest`，`:391-432`）
     放在 `article` 内不动；若希望竖向菜单与正文头顶部对齐，可将 `aside` 与整个 `article` 同级。
3. **竖向菜单实现（推荐复用现有「分组」数据）**
   - 复用 `web/lib/reportSections.ts` 的 `SECTION_GROUPS` / `sectionGroupOf` / `sectionShortTitle`
     与 `GroupedOutline.tsx:74-93` 的 `buildGroups()` 分组逻辑（5 组：结论/事实/证据/推断/合规），
     但**不要**引入 `GroupedOutline` 的 `onNavigate` 滚动语义（本视图仍是 tabpanel 过滤）；
   - 视觉：宽约 180–200px、`position: sticky; top: 8px`、`max-height: calc(100% - 16px)` + 纵向滚动；
     分组标题用 10px `text-tertiary`；每项用短标签（`sectionShortTitle(section.id) ?? section.title`），
     `title` 给完整标题；激活项 `aria-current`/`aria-selected` + 左侧/背景高亮；去掉横向滚动条；
   - 交互/ARIA：
     - 若沿用 tab 语义：`<div role="tablist" aria-orientation="vertical" aria-label={copy.report.tabs}>`
       每项 `role="tab"`，保留 `id="report-tab-${id}"` 与 `tabIndex` roving 规则
       （只有一个 `tabIndex=0`）、`aria-controls`；
     - 键盘：`ArrowUp`/`ArrowDown`/`Home`/`End`（替换现有 `:310-345` 的 Left/Right），
       选项切换后焦点跟随；`Escape` 归还焦点（若作为抽屉打开时）；
     - **同时修复 §3.3-3 的 `aria-controls` 不一致**：给渲染的 `tabpanel` 始终提供 id
       （含 `all`），或让 `aria-controls` 只在对应面板存在时输出；
     - 保留 `data-testid`/`data-outline-item` 等现有测试钩子（如需保留 `ReportOutline` 兼容，
       可把 `data-outline-item` 放在竖排菜单按钮上，避免 `ReadingView` 的 `outlineItems()` 失效）。
   - 若需要保留「目录」入口做窄容器降级：复用现有 `showToc` 的 `nav`（`ReportHeader.tsx:391-411`）
     或改为 `aria-label="章节"` 的抽屉；为「章节」按钮保留 `tocButtonRef` 焦点归还契约
     （`ReadingView.tsx:74`、`:210-219` 引用它）。
4. **CSS 规则**
   - `web/app/globals.css:750` 的 `.report-panel { container: report / inline-size; }` 保留；
   - 删除/改写 `.report-tabs` 段（`:802`、`:827`、`:893` 的横向页签 padding / prefers-reduced-motion 规则）；
   - `.report-outline` 的显隐断点（`:803`、`:849-855`）仍服务于 `ReadingView`（若要统一，另行评估）；
   - 新增 `.report-body-layout`（`display: flex` / `grid`）、`.report-section-rail`（sticky、宽 ~200px、
     `overflow-y: auto`）、宽容器（`@container report (min-width: 720px)`）显示；
     `@container report (max-width: 719px)` 隐藏 rail、显示窄容器「章节」按钮/抽屉；
   - `@media print` 的隐藏列表（`:912-921`）补上竖向菜单（打印不应出现导航按钮/图标）。
5. **响应式退化（必须，不出现横向滚动条）**
   - 报告容器 ≥720px：显示左侧竖向章节菜单（正文 `article` 右侧，`max-width` 可保持 820px，但需在 732px 容器时
     测正文宽度是否可读，可把 rail 宽收窄或允许正文 `max-width: 100%`）；
   - 报告容器 <720px：rail 隐藏，页头保留/改造一个「章节」按钮（以前 `目录` 图标，带 `aria-expanded`），
     点击后打开竖向列表的浮层/抽屉（或使用 `ReportPopover` 的 `data-inline` 形态）；
     不再使用 `overflow-x-auto` 的横向页签条。
6. **测试与探针更新（必须同步，不可只改 CSS）**
   - `web/tests/report-tabs-depth.test.tsx:26-98`：把「全部 + 八章页签」断言改为竖向菜单项；
     ⌨️ `End/Home/ArrowDown` 取代 `ArrowRight`；`scrollIntoView` 断言改为 `block: 'nearest'`
     或不再调用（竖向容器用 `scrollIntoView({ block: 'nearest' })`）；
   - `web/tests/review-regressions.test.tsx:124-148`：ArrowRight 改 ArrowDown；保留
     `getByRole('tabpanel')` 的 `report-section-thesis` 断言；
   - `web/tests/report-digest.test.tsx:72-82`：点 chip 后断言 `getByRole('tab', { name: '技术面与回测' })`
     的选中态（若角色仍为 tab）；
   - `web/tests/e2e/workspace.spec.ts:267-275`（`.report-tabs [role="tab"]`）、
     `:309-334`（`getByRole('tab', { name: '估值' })`）、`:368-383`（`getByRole('tab', { name: '综合研判与预测' })`）
     更新为竖向菜单选择器；
   - `web/scripts/probe-kline-panel-parity.mjs:66`（`.report-tabs [role="tab"]`）更新；
   - `web/scripts/probe-report-header*.mjs` 中 `.report-tabs` 的读取改为跳过/改为新选择器；
   - 新增一条回归守卫：报告容器宽度 464/564/732/780/977/1200 下 `document.querySelector('.report-tabs') === null`
     （或 `.report-tabs` 不再有横向 `overflow-x:auto`），且 `document.body.scrollWidth - innerWidth <= 1`，
     以及 12 章菜单所有项都可垂直滚动触达（无 `display:none` 章节项）。
7. **不变量检查**
   - 不改 `ReportRenderer` / 后端 / 章节顺序真源；
   - 保持 `web/lib/layout.ts` 三栏（15/34/51）与 `REPORT_MIN_PX=460` 不变；
   - `npm --prefix web run typecheck` / `npm run lint` / `npm run test:web` / `npm run test:e2e` / `npm run bundle`
     全部通过（`bundle` 的 `250KB` 首屏门槛与 `LAZY_PANELS` 不能因竖直菜单静态 import 而破）。

### 6.2 验收判据（机器可验证）

| 判据 | 断言 |
| --- | --- |
| 形态 | 报告面板 `.report-panel` 内不存在横向章节 tablist（原 `.report-tabs` 被移除）；章节导航位于正文容器左侧，与 `article` 同高起点 |
| 位置 | `aside` 的 `right <= article.left` 且垂直排列（导航项 `y` 递增、`x` 相同） |
| 无横向滚动 | 464/564/732/780/977/1200px 报告栏下 `.report-panel` 与 `document.body` 均 `scrollWidth - clientWidth <= 1` |
| 12 章可发现 | 生产/12 章文档下菜单可见 12 章 + 全部（或全部可滚动触达），无章节被裁切 |
| 选中联动 | 点击菜单某章 → `role="tabpanel"` 的 `id` 为 `report-section-<id>` 且内容只含该章；`aria-selected` 正确；深链 `?section=outlook` 直接选中对应项 |
| 键盘 | 焦点在竖向菜单时 `ArrowDown/ArrowUp/Home/End` 可切换并随焦点移动；无正 `tabIndex`；只有一个 `tabIndex=0` |
| 窄容器退化 | `<720px` 报告栏下不出现横向滚动，导航入口为「章节」按钮/抽屉且可键盘打开/关闭、焦点归还 |
| 图标噪声 | 宽容器下页头不再有重复的「目录」`ListTree` 图标（竖向菜单承担导航）；`读取模式` 切换保留。（评审修正：不删 DOM/契约，改用容器查询 `display:none` 隐藏——见《评审结论》§3 第 1 条） |
| 既有回归 | `report-tabs-depth` / `review-regressions` / `report-digest` / `e2e/workspace` 更新后全绿；`check-bundle` 首屏预算通过 |

---

## 7. 附件

- 诊断探针（只读）：
  - `web/scripts/probe-report-section-tabs.mjs` — 量 `.report-tabs` / tablist 溢出、可见页签、页头高度、
    正文滚动区；输出汇总表并截图
- 截图：`docs/diagnoses/report-section-tabs-layout/shots/`
  - `report-1533.png` / `report-1440.png` / `report-1920.png` / `report-900.png` / `report-620.png` / `report-520.png`
  - `top-*.png`（`.report-top` 局部）
  - `full-1440.png`（`?view=full` 下 1440 视口仍看不到左侧大纲）
- 用户原始截图：`.agentmesh/attachments/paste-1797585052080.png`

---

## 8. 遗留 / 不在本诊断范围

1. 页头工具带（信息芯片与操作图标）的视觉语汇统一，已在既有
   `docs/diagnoses/report-header-toolbar-overflow/analysis.md` 中处理（A′ 六步）；本诊断只指出
   其与横向页签条一起造成「页头杂乱」的叠加效应。
2. 12 章生产标题与前端镜像 `SECTION_TITLES` 的字面差异（如生产显示「核心论点」「估值与相对位置」，
   前端镜像 `web/lib/reportSections.ts:73-91` 写「核心逻辑」「估值」）：本修复优先直接消费
   `doc.sections[].title`（后端真源），不在此节点扩范围处理镜像文案。
3. 方案 B（统一章节/全文为连续滚动 + 分组大纲）如后续要做，需单独评估 `ReadingView` 焦点、
   懒加载边界与 e2e 重写，不在本轮。

---

## 评审结论

### 1. 根因证据审计

- **引用的代码确实在失败路径上执行**（逐条复核，全部成立）：
  - `ReportHeader.tsx:89` 的 `<SectionNavigation />` 在**两个阅读视图都无条件渲染**（§3.5 R5 实测）；
  - `ReportHeader.tsx:348-356` 的 `role="tablist"` 带 `overflow-x-auto`，`357-376` 把 `['all', ...sections]` 全量平铺；
  - `ReportPanel.tsx:367-389` 的默认正文是单栏 `article`（`mx-auto max-w-[820px]`），容器里没有左列；
  - `WorkspaceClient.tsx:134` / `page.tsx:229` 默认 `view='tabs'`；
  - `globals.css:803 / 853-855` 在容器 <900px 时隐藏 `.report-outline`（1440 视口面板 732 < 900，所以全文视图也看不到大纲）。
- **证据确实解释观察到的症状**：12 章完整标题 1106px，在所有常见面板宽（732 / 780 / 814 / 977px）下都大于
  tablist 可用宽（672 / 720 / ~754 / 917px），溢出 189–434px；`overflow-x-auto` 产生横向滚动条 + 裁字，
  与用户截图的「横排一长串页签 + 底部滚动条 + 综…截断」一致。默认 `all` 态正文其实全都渲染，
  所以内容不缺——缺的是「第一眼可读的章节导航」；这正是用户抱怨的「丑 / 乱 / 应该有竖向菜单」。
- **漏掉的反例 / 边界已在 §3.5 补引**：R4（`aria-controls` 9/9 悬空）、R5（全文视图也有横向页签条）、
  R6（拖拽后 rail 会进窄容器模式，打断 `workspace.spec.ts:309-334`）、R7（「目录」按钮被 `ReadingView`
  与 e2e 的窄栏焦点契约绑定，不能随 SectionNavigation 删）、R1（面板宽非单调，断点只能用容器查询）。
  E1 / E2 两个备选解释已排除。

### 2. 候选修复审计

| 方案 | 边界覆盖审查 | 是否最小 | 新回归风险 | 结论 |
| --- | --- | --- | --- | --- |
| **A**（正文左侧竖向菜单） | 覆盖位置 / 形态 / 键盘 / 窄容器退化 / ARIA；但原文有 3 处落点缺陷：**①** 删「目录」按钮会破 844/720 两档 e2e（R7）；**②** `<720px` 收进抽屉会让拖拽后的选中项从 DOM 消失（R6）；**③** 复用 `GroupedOutline` 的 `buildGroups` 若静态 import，会把 5.0KB gzip 的 `GroupedOutline` 及其依赖拖进首屏，并可能与 `ReportOutline` 的懒加载 chunk 共享文件 → `check-bundle.mjs` 的 `LAZY_PANELS` / `MUST_BE_LOADABLE` 判红 | **是**（改 2 个组件 + 1 个新小组件 + CSS，不改数据与渲染器） | 可控；按下面 7 条边界实施即可 | **采纳（修订版 A′）** |
| **B**（默认改连续滚动 + 分组大纲） | 改动交互语义（过滤→滚动定位）、`ReadingView` 焦点、`LAZY_PANELS`、深链，e2e 需重写；时间 3–5 天 | 否 | 高 | **拒绝**（应作为 A′ 之后的独立阶段，不捆绑） |
| **C**（换行 / 「更多」折叠） | 不满足竖向菜单；12 章折 2–4 行会顶破 `workspace.spec.ts:195` 的 `.report-top ≤ panel*0.55` 高度预算 | 否 | 中 | **拒绝** |
| **D**（纯下拉选择） | 看不到章节全貌；不满足竖向菜单 | 否 | 低 | **拒绝为主方案**，仅作为窄容器降级的形态（并入现有「目录」/「章节」按钮，不另造新入口） |

### 3. 最终推荐修复（唯一）

**推荐并采纳方案 A′：删除页头的横向章节页签条，在正文容器左侧新增竖向章节菜单
（`role="tablist" aria-orientation="vertical"`，键盘 `ArrowUp / ArrowDown / Home / End`），
报告栏 <720px 时不显示该菜单、由页头保留的「目录」入口承担；同时最小化修掉 `aria-controls` 悬空。**

理由（一句话）：A′ 是**唯一同时满足用户「正文容器左边、竖向分章节菜单」明确要求、且不改变
`activeSection` 过滤语义与数据真源**的最小改动；修正掉原文的三处落点缺陷后，全部既有门禁可保留。

实施边界（供实施节点照做，逐条都有机器判据）：

1. **页头（`web/components/report/ReportHeader.tsx`）**
   - 删 `<SectionNavigation {...props} />`（`:89`）、横向 `SectionTab`（`:465-510`）、横向 keydown（`:313-344`）
     与 `useScrollEdges` 引用（`TableBlock.tsx` 仍在用，只删 ReportHeader 的 import）。
   - **保留**「目录」按钮（`label={copy.report.toc}`，`tocButtonRef`）及其 `showToc` 平铺 `<nav>`：
     它是 `ReadingView.tsx:213-215`（<900 时焦点落点）与 `workspace.spec.ts:181-200`（320/844/720 三档）的契约。
     用 `@container report (min-width: 900px) { .report-toc-button { display: none } }` 在宽容器隐藏
     （与 `.report-outline` 同断点）；若还要去掉 720–899 在 tabs 视图的重复图标：给 `.report-panel` 加
     `data-view={view}`，在 `@container (min-width: 720px)` 下对 `[data-view='tabs']` 隐藏该按钮，
     `full` 视图仍按 900px 断点 —— 两种视图各自只留一套导航。
2. **新建 `web/components/report/SectionRail.tsx`**（建议 ≤80 行）
   - props：`sections: Section[]`、`activeSection: string`、`onNavigate: (id: string) => void`。
   - 结构：`<nav aria-label={copy.report.tabs}><div role="tablist" aria-orientation="vertical" aria-label={copy.report.tabs}>`；
     每项 `<button role="tab" id={`report-tab-${id}`} aria-selected tabIndex={active ? 0 : -1} aria-controls={active ? `report-section-${id}` : undefined}>`，
     第一项「全部」+ `sections.map(...)`。
   - 文本只渲染**一份**完整 `section.title`（`title={section.title}` 兜底，过长允许换行/`truncate`）；
     **不要**换成 `sectionShortTitle`（守 `report-tabs-depth.test.tsx:32-39` 的「可见文案 == 完整标题」合同）。
   - 键盘：`ArrowUp/ArrowDown` 循环（或到头停）、`Home/End`，`preventDefault` 后 `onNavigate(next)` 并把焦点移到 `#report-tab-${next}`；
     不含 `j/k`（它们已是全局切标的 `HOTKEYS`）。
   - 「滚动到可见」改用 `scrollIntoView({ block: 'nearest' })`（竖向），不再 `inline: 'center'`。
   - 分组为可选：需要 5 组时只用 `@/lib/reportSections` 的 `SECTION_GROUPS` 在本文件内写 ~15 行分组函数，
     **禁止**静态 `import { GroupedOutline / buildGroups } from './GroupedOutline'`（见第 5 条）。
3. **正文两栏（`web/components/report/ReportPanel.tsx`）**
   - `:367` 的滚动容器内加 `.report-body-layout`：左 `<SectionRail data-print="hide" … />` + 右原 `<article id="report-body" …>`。
   - `article` 去掉 `mx-auto`、加 `min-w-0 flex-1`（否则 flex 下 `mx-auto` 会在左列旁留空隙）；
     `headline / summary / MetricGrid / ReportDigest` 仍留在 article 内（用户说的「右侧下方具体的标的内容显示」）。
   - `visibleSections`、`jumpToBlock`、`jumpToDimension`、深链 `useEffect`、`#report-body` / `data-block-id` 一律不动。
4. **`aria-controls` 最小修法（`ReportPanel.tsx:434-438`）**
   - 内容块 `id` 恒为 `report-section-${activeSection}`（`all` 态也要有 id），`role="tabpanel"` 仍只在非 `all` 态输出；
   - tab 侧 `aria-controls` 仅在 `active` 时输出（非激活项没有对应面板在 DOM，输出必悬空）。
   - 效果：任意时刻激活项都有真实目标（0 悬空），且 `review-regressions.test.tsx:147/203/209` 的
     `report-section-thesis` 断言保持。
5. **CSS（`web/app/globals.css`）与首屏预算**
   - 删/改 `.report-tabs`（`:802`、`:827`、`:893`）；新增：
     ```css
     .report-section-rail { display: none; }
     .report-body-layout { display: block; }
     @container report (min-width: 720px) {
       .report-body-layout { display: flex; align-items: flex-start; gap: 12px; }
       .report-section-rail {
         display: block; position: sticky; top: 8px; width: 176px; flex: none;
         max-height: calc(100vh - 96px); overflow-y: auto;
       }
     }
     ```
     `<720px` 时 rail 不渲染（`display:none`），由页头「目录」按钮的 `<nav>`（或改名为「章节」）承担；
     `@media print` 用 `[data-print='hide']` 隐藏 rail；`prefers-reduced-motion` 条目的选择器改为 `.report-section-rail [role='tab']`。
   - **不动** `.report-outline` 的 900px 断点（`globals.css:849-855` 注释写明它是 `ReadingView` 焦点判据）。
   - `SectionRail` 只依赖 `@/lib/reportSections`（该模块已在首屏被 `ReportHeader` 引用）；
     若复用分组逻辑，把纯函数 `buildGroups` 迁到 `web/lib/reportSections.ts`、`GroupedOutline.tsx` 改从 lib 导入
     （`grouped-outline.test.tsx:5` 的 import 同步改或由 GroupedOutline re-export）。
   - **必跑**：`npm --prefix web run typecheck`、`npm run lint`、`npm run test:web`、`npm run test:e2e`，
     以及 `npm --prefix web run build` + `node web/scripts/check-bundle.mjs`（250 kB 首屏预算 +
     `LAZY_PANELS`/`MUST_BE_LOADABLE`：`ReportOutline` / `ReadingView` 必须仍在 async chunk）。
6. **测试与探针同步（不可只改 CSS）**
   - `web/tests/report-tabs-depth.test.tsx`：`tabs()` 改查 `.report-section-rail [role="tab"]`；
     `ArrowRight`→`ArrowDown`；`scrollIntoView` 断言改 `{ block: 'nearest' }`；
     a11y 契约的「每个 tab 都有 aria-controls」改为「激活 tab 的 aria-controls 指向真实存在的 id」。
   - `web/tests/review-regressions.test.tsx:138-147, 202`：`ArrowRight`→`ArrowDown`；
     `getByRole('tablist')` 改带名查询（真实 App 里阅读模式切换也是一个 `tablist`，两套并存）。
   - `web/tests/report-digest.test.tsx:77-81`：角色仍是 `tab`、名字不变，无需改。
   - `web/tests/e2e/workspace.spec.ts`：`:270` `.report-tabs`→`.report-section-rail`；
     `:309-334` 拖拽 +230px 后报告栏 732→~504px、rail 隐藏（R6）→ 改为在拖拽**前**断言
     `aria-selected`、在拖拽**后**以 `#report-section-valuation`（或打开「目录」后）校验状态；
     `:373` 名字不变，建议显式 `getByRole('tablist', { name: '章节' })`。
   - 探针：`probe-kline-panel-parity.mjs:66` 改新选择器（旧选择器变 null 已有守卫，不会抛）；
     `probe-report-header.mjs:35/93`、`probe-report-header-narrow.mjs:42` 均有 null 守卫，跑一遍确认不抛。
   - 新增守卫：报告栏 464/564/732/780/977/1200px 下 `.report-tabs` 不存在；
     `≥720px` 时 `.report-section-rail` 可见且各项 `y` 递增、`x` 相同（`aside.right <= article.left`）；
     任意状态 `aria-controls` 无悬空；`document.body` 无横向溢出。

### 4. 明确不做的事

- 不改 `ReportRenderer`、后端 schema 与 `FULL_SECTION_ORDER_V2`、`web/lib/layout.ts` 的 15/34/51 比例与 `REPORT_MIN_PX=460`。
- 不把默认 `view` 从 `tabs` 改成 `full`（方案 B 属产品语义变更，另立阶段）。
- 不改 `ReadingView` / `GroupedOutline` 的行为与 900px 断点；不改 `SECTION_TITLES` 文案镜像。



---

## 实施过程发现的方案缺陷

实施节点（2026-12-18）按《评审结论》方案 A′ 落地，过程中发现并已按下列修正处理：

1. **全文视图（`view=full`）不渲染竖向菜单**：评审结论 §3 第 3 条写「正文两栏加 `SectionRail`」于 `ReportPanel.tsx:367` 滚动容器内，但该容器在 `view=full` 时走的是 `ReadingView`（自带 900px 断点的分组大纲）。实现改为只在默认（tabs）正文分支的两栏里放 `SectionRail`，全文视图保持原样（不动 `ReadingView` / `GroupedOutline`）。
   连带：`web/tests/e2e/workspace.spec.ts:267` 的「全文章节快捷键」用例在 `?view=full` 下不再有章节菜单可查（原选择器是页头的 `.report-tabs`）。改为在默认视图断言 `.report-section-rail [role="tab"]` 的 Home / ArrowDown 焦点行为；全文视图的大纲快捷键由 `reading-view.test.tsx` / `grouped-outline.test.tsx` 继续覆盖。

2. **`@container report (min-width: 900px)` 也要隐藏「目录」按钮**：评审结论只写了 `min-width: 720px` 下对 tabs 视图隐藏（`[data-view='tabs']`）。但 `view=full` 在 844/720 两档既有 e2e（`workspace.spec.ts:181-200`）要求「目录」按钮可见并可聚焦；900px 以上全文视图本就有分组大纲了。实现补了一条 `@container report (min-width: 900px) { .report-toc-button { display: none } }`（与 `.report-outline` 同断点），两种视图各自只在「没有别的导航入口」时露出目录按钮。

3. **`report-tabs-depth.test.tsx` 的「渐隐遮罩」用例删除**：`useScrollEdges` 的左右渐隐遮罩随横向页签条一起消失，该用例守的 DOM 不再存在，已删除（不是放宽断言）。同时 a11y 契约改为「激活项 aria-controls 指向真实存在的 id、非激活项不输出」，并在每条带 `aria-controls` 的 tab 上运行一遍悬空检查。

4. **「拖拽后 `aria-selected`」e2e 断言**：按评审 R6，改在拖拽**前**断言 `chapter` 选中，拖拽**后**用 `#report-section-valuation` 可见性证明章节状态保持（rail 隐藏后 tab 不在可访问树）。

5. **`npm --prefix web run bundle` 在改动前后都超预算**（实测改前 258.8 kB / 编辑器 230.9 kB，改后 259.3 kB / 230.9 kB，预算 250 / 230）：是存量超支，不是本次改动引入（`SectionRail` 只引用已在首屏的 `@/lib/reportSections`，未引入 `GroupedOutline`，11 个 `LAZY_PANELS` 全部通过）。本节点未动预算，留待单独的预算治理任务。

6. **`workspace.spec.ts` 两条与本修复无关的既有失败**：`landing page renders and can resolve a symbol`（跳转到 `/600519.SH` 而非 `/CN:600519.SH`）与 `dragging the splitter persists across reloads`（reload 后 separator 216 不 > 216）在改动前即存在（同一服务器、未触碰相关路径），未纳入本次 diff。

---

## 评审与提交记录（终评节点 · 2026-12-18）

评审对象：实施节点留在工作树的 diff（`git status` 的 8 个已改文件 + 3 个新增项）。复跑环境：Windows 10.0.26300；fake API 8010 + `NODE_ENV=development` 的 `next dev --port 3010`。

### 1. 逐条复核：改的是根因，不是症状

| 条目 | 结论 | 评审独立核对 |
| --- | --- | --- |
| 页头横向页签条删除 | ✅ 真去根因 | `ReportHeader.tsx` 的 `SectionNavigation` / `SectionTab` / 横向 keydown / `useScrollEdges` import 全部删除，改为 `ReportToc`（仅「目录」按钮 + 其 `<nav>`）。全仓 `grep report-tabs` 只剩新增的 `probe-report-section-tabs.mjs` 反证断言与 `report-tabs-depth.test.tsx:34` 的 `toBeNull()`，无残留调用 |
| 竖向章节菜单落点 | ✅ 在正文容器左侧 | `ReportPanel.tsx:389-394` 在 tabs 分支里用 `.report-body-layout` 包住 `SectionRail` 与 `article#report-body`；实测 1533/1440/1920/900 四档 rail 可见（width 176）且 `rail.right <= article.left`（probe 输出 `railLeftOfArticle=true`），菜单项 y 递增、x 相同 |
| 窄容器退化 | ✅ 不留横向滚动 | `<720px`（620/520 视口 → 报告栏 564/464）rail `display:none`，页头「目录」按钮可见；页面与面板横向溢出均为 0 |
| `aria-controls` 悬空 | ✅ 0 悬空 | `ReportPanel.tsx:448` 面板 `id` 恒为 `report-section-${activeSection}`（含 `all`）；`SectionRail.tsx:110` 只在激活项输出 `aria-controls`。probe 六档 `danglingAriaControls=0` |
| 键盘与焦点契约 | ✅ 保留 | `SectionRail.tsx:46-78` 的 ↑/↓/Home/End、焦点跟随、`scrollIntoView({block:'nearest'})`；`report-tabs-depth.test.tsx` / `review-regressions.test.tsx` 改后全绿（含新加的 ArrowUp 回退断言） |
| 不改的东西没被波 | ✅ | `ReadingView.tsx` / `GroupedOutline.tsx` 零改动；`.report-outline` 的 900px 断点未动；`layout.ts` 三栏比例未动；`Article` 的 `id="report-body"` / `data-print="full"` / `tabIndex={-1}` 保留 |

### 2. 评审发现并当场修复的问题（2 处）

| 文件 | 问题 | 修法 |
| --- | --- | --- |
| `web/components/report/ReportHeader.tsx` + `web/app/globals.css` | **目录面板悬留（新增回归）**：窄容器点开「目录」后把窗口拉宽，`.report-toc-button` 被容器查询隐藏，但 `showToc` 的 `<nav>` 没有同类选择器，仍留在页头 —— 宽容器里又出现一份重复的分章导航（正是本修复要消灭的东西） | 给 `<nav>` 加 `report-toc-panel` 类，并在两条容器查询里与按钮一起 `display: none`（tabs 视图 ≥720px、两种视图 ≥900px）；窄容器行为不变 |
| `web/components/report/ReportHeader.tsx` | 删除 `SectionTab` 后在函数间留下无空行紧贴 `/**`（格式不一致）；`git diff --check` 报 `new blank line at EOF` | 规整空行与行尾；`git diff --check` 现已零告警 |

另：`web/lib/useScrollEdges.ts` 的顶部注释仍写「章节 Tab 条、宽表」，`globals.css:902` 仍写「章节 Tab 的短标签」，均已同步为「宽表」/删除过期半句（纯注释，无行为变化）。

### 3. 复跑结果（同一台机器，本轮实测）

- `npm --prefix web run typecheck` → 退出 0；`npm --prefix web run lint` → 退出 0。
- 报告域 vitest 7 文件 116 用例 → **116 passed**；全量 vitest 142/143 文件通过，唯一失败 `auth-flow.test.tsx` 的登录用例在本轮改动路径之外，单独复跑通过（首跑受并行负载影响偶发）。
- 探针 `node scripts/probe-report-section-tabs.mjs`（修复后）：六档 `.report-tabs=false`、1533/1440/1920/900 rail 可见且 `railLeftOfArticle=true`、620/520 rail 隐藏且 `tocButtonVisible=true`、六档 `danglingAriaControls=0`、页面横向溢出 0。
- e2e（`NODE_ENV=development`）：`workspace.spec.ts` 18 passed / 2 failed；`appearance.spec.ts` 21 passed / 1 failed。3 条失败均为本改动之前就存在的先行失败（`landing page /600519.SH`、`splitter` reload、`appearance.spec.ts:430` 的 `blob:` 导出 URL 断言，见 `kline-panel-style-parity/analysis.md §12.3` 同口径记录），本次 diff 未触及其路径。

### 4. 提交范围

暂存且仅暂存：`web/app/globals.css`、`web/components/report/ReportHeader.tsx`、`web/components/report/ReportPanel.tsx`、`web/components/report/SectionRail.tsx`（新）、`web/lib/useScrollEdges.ts`、`web/scripts/probe-kline-panel-parity.mjs`、`web/scripts/probe-report-section-tabs.mjs`（新）、`web/tests/e2e/workspace.spec.ts`、`web/tests/report-tabs-depth.test.tsx`、`web/tests/review-regressions.test.tsx`、`docs/diagnoses/report-section-tabs-layout/`（分析文档与截图）。不含任何 `dist/`、`test-results/`、日志或临时文件。
