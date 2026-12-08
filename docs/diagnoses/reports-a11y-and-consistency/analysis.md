# 报告库与报告页：可访问名、死控件与口径矛盾 —— 根因分析

> 节点：Subtask #0（问题定位与分析）
> 范围：6 条缺陷（D1–D6），生产 `https://aragontrading.online`
> 结论定位依据：`CLAUDE.md`（三不变量 + Clean Code 阈值）、`.claude-index/index.md`（Feature Map）、
> 以及本文「证据索引」中逐条标注的 `path:line`。
> 本节点**不写修复代码**，只交付根因与候选方案。

---

## 0. 一页结论

| ID | 缺陷 | 判定性质 | 根因一句话 | 定位点 | 严重度 |
|---|---|---|---|---|---|
| D1 | 报告库行可访问名 60+ 字粘连 | **前端结构缺陷** | 可访问名挂在不可聚焦的 `div[role=option]` 上；真正被聚焦的 `<Link>` 没有名字，于是名字由它内部 7 段裸文本节点拼接而成 | `web/components/library/ReportLibraryRow.tsx:108-170` | P1（可用性） |
| D2 | 「归档 0」「星标 0」是死筛选，空态文案与事实相反 | **前端状态机缺陷** | 空态文案只按 `trash` / `q` 二分，未考虑 `starred`/`archived`；且空态没有任何「清除筛选」出口 | `web/components/library/ReportLibraryClient.tsx:341-346, 389-393` | P1（可用性） |
| D3 | 章节 Tab 出现「资讯与舆情资讯」 | **前端渲染 + CSS 契约缺陷** | 同一标题在 DOM 里渲染了两份（`.tab-full` + `.tab-short`），去重**完全依赖**一条 `@container` CSS；生产实测两段同时可见 | `web/components/report/ReportHeader.tsx:466-515`、`web/app/globals.css:883-887` | P2（观感/可信度） |
| D4 | `P 星标` 是死键 | **前端权限门 + 文案缺陷** | `canCurate === false`（游客恒真）时 `case 'p'` **静默 return**，而页脚仍无条件宣传 `P 星标` | `web/components/library/ReportLibraryClient.tsx:288-295`、`web/lib/copy.ts:362` | P1（付费漏斗） |
| D5 | 上行空间 / 置信度 / 时间窗三处互相矛盾 | **前端单位错误 + 后端派生口径分叉** | `+0.1%` 是 `pct()` 少乘 100（同一字段导出时后端乘了 100）；`82` 与 `2/5` 是两个不同字段；`21 天` 是 `or 21` 写死兜底，`六个月` 是模型自由文本 | `web/components/report/ExecSummaryCard.tsx:83`、`api/app/services/report_evidence/exec_summary.py:207-208` | **P0**（核心产出物自相矛盾） |
| D6 | 助手常驻「深度追问已关闭」，定价页却在卖它 | **能力门 + 商品声明不一致** | `askDeep` = `decide_mode()=="real"` ∧ `hasSubmitResult` ∧ `canStructured` ∧ 用户权限；定价页读的是套餐字段，两者从不同源 | `api/app/services/ask_service.py:566-574`、`web/components/shell/WorkspaceClient.tsx:822` | **P0**（付费权益未兑现） |

**跨缺陷前提（重要）**：生产跑的不是 HEAD。生产页脚实测为
`↑↓ 选择 · ↵ 打开 · P 星标 · E 导出 · Delete 归档 · / 搜索`，**没有 `L 分享`**；
而 HEAD 的 `web/lib/copy.ts:362` 已含 `L 分享`（引入于 commit `9d4916d`，2026-12-08）。
→ 生产构建早于 2026-12-08。因此**下游节点必须修 HEAD 里的判断，而不是假设代码里没有该逻辑**。

---

## 1. 复现环境与方法

- 生产站点：`https://aragontrading.online`（47.82.166.177）
- 浏览器：Chromium 158，视口 1744×935 @1.75dpr
- 身份：**未登录游客**（这一条决定了 D4、D6 的判定，见各自小节）
- 取证手段：`document.body.innerText`、`[role=tab]` / `[role=option]` 逐个导出可见文本与 `aria-label`、
  `document.activeElement`、截图字节比对
- 原始截图（审计方留存）：
  `C:/Users/jdqqj/ego/aragontrading-audit-20261201/shots/`

### 统一复现命令（可粘贴）

```text
1) 打开 https://aragontrading.online/reports
2) 在 DevTools Console 执行，导出每行的可访问名：
   [...document.querySelectorAll('[role="option"]')].map(el => ({
     name: el.getAttribute('aria-label'),
     linkName: el.querySelector('a')?.innerText,   // 真正被聚焦的元素没有名字
     sel: el.getAttribute('aria-selected'),
   }))
3) 点击 chip「归档 0」，再读 innerText → 出现「还没有生成的报告」
4) 点选任意一行，按 P；对照按 / 与 E
5) 打开 https://aragontrading.online/NVDA?report=<任一 reportId>
   [...document.querySelectorAll('[role="tab"]')].map(el => [el.innerText, el.getAttribute('aria-label')])
6) 同一视口读：页头徽标行 / 核心论点卡 / 正文首段
```

---

## 2. D1 —— 报告库行的可访问名被拼成 60+ 字无分隔串

### 2.1 复现

见 §1 第 2 步。生产实测三例（原样）：

```text
NVIDIA Corp.NVDA中性NVDA：强空技术面撞上缺失的估值锚，六个月 hold，目标 163.79 美元（+8.0%）v163 天前100%降级
NVIDIA Corp.NVDA观察本次生成未完成（result_schema_unsatisfied）v146 天前0%临时版
贵州茅台600519.SH中性茅台：Q3 单季营收重回 +3.0%、净利 +3.8%，但估值倍数全缺——修复确认而非重估v119 天前73%降级
```

### 2.2 根因（含证据）

**证据 A —— 名字挂错了元素。**
`ReportLibraryRow.tsx:117-128` 把 `aria-label` 放在外层容器上：

```tsx
<div
  role="option"
  aria-selected={selected}
  aria-label={label}          // ← :121  不可聚焦
  data-report-id={report.id}
```

而这个 `div` **没有 `tabIndex`**。真正可聚焦、且带
`focus-visible:ring`（`:134`）的是里面的 `<Link>`：

```tsx
<Link
  href={libraryHref(item.instrument.symbol, report.id)}
  onClick={() => onOpen?.(item)}
  className="... focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
>                                                            // ← :131-134，无 aria-label
```

`<Link>` 内依次是 7 段**彼此没有文本分隔符**的子节点（`:136-169`）：
标的名、`symbol`、stance 徽章、headline、`versionText`、`when`、`trust`、badge 列表。
它们之间的空隙只来自 flex 的 `gap`（`:137, :156`），**不产生任何字符**。

⇒ 键盘/Tab 落到 `<a>` 上时，AT 取「内容名」= 全部子文本的裸拼接。

**证据 B —— 粘连的可执行解释。**
`versionText` 为 `v16`（`:106`：`` `v${report.version}` ``），`when` 由
`web/lib/format.ts:91` 产出 `${n} 天前`。二者相邻且无分隔：
`v16` + `3 天前` → **`v163 天前`**。这正是审计看到的形态，也反证了
「名字来自子文本拼接」而不是「名字来自 `aria-label`」——`aria-label` 是
**逗号分隔**的（见证据 C），不可能产出 `v163` 这种粘连。

同理 `item.instrument.name`（`NVIDIA Corp.`）与 `symbol`（`NVDA`）相邻 →
`Corp.NVDA`。

**证据 C —— 存在两个不同的名字，互不相同且都没做语义拆分。**
`:108-115` 构造的 `label` 是：

```tsx
const label = [
  item.instrument.name || item.instrument.symbol,
  versionText,
  when,
  `可信 ${trust}`,
  ...(degraded ? [copy.report.degraded] : []),
  ...badges,
].join('，');
```

即使 AT 取到它，仍是一次性播报 5–7 个字段（`NVIDIA Corp.，v16，3 天前，可信 100%，降级`），
且**不含评级（stance）**，而 `:144-146` 的 stance 徽章恰恰是视觉上最醒目的语义。
读屏用户无法「只听评级」「跳过标题」。

### 2.3 影响面

- `/reports` 列表（`ReportLibraryClient.tsx:397` 的 `role="listbox"`）——产品主导航面，22 行全中。
- 同一行组件若被首页 `RecentReports` / 命令面板复用，缺陷同源扩散（`ReportLibraryRow` 的
  唯一实现，`web/tests/report-library.test.tsx:92` 的用例名即「一行就是一份报告」）。
- **不受影响**：卡片态 `LibraryFilters` 的 chip（自带可见文字）。

### 2.4 候选修法

| # | 做法 | Invasiveness | Risk | Effort |
|---|---|---|---|---|
| A | 给 `<Link>` 加 `aria-label`，用**带语义前缀 + 句号**拼接（`NVIDIA Corp.（NVDA）。评级 中性。v16，3 天前。可信度 100%。已降级`）；外层 `div` 去掉 `aria-label`（避免两个名字打架） | 1 个文件、约 15 行 | 低。不碰后端、不碰 schema | 0.5h |
| B | A + 把行内字段改成真正的语义单元：`<dl>` 或 `<span><span class="sr-only">评级</span>中性</span>`，并加 `aria-describedby` 指向 headline | 1 文件、约 40 行 | 中。改 DOM 结构，`report-library.test.tsx` 与 `permission-trimming.test.tsx` 的 `within(row).getByText(...)` 断言需同步 | 2h |
| C | 只改 `label` 数组的顺序/分隔符，不动机器可读名称挂载点 | 1 文件、3 行 | **无效**。焦点仍在 `<a>` 上，读屏取到的仍是子文本（证据 A/B 已证） | 无效 |

### 2.5 推荐：**A（本轮）→ B（后续）**

理由：
1. **A 直击证据 A/B 的因果链**——把名字从「不可聚焦的祖先」搬到「唯一可聚焦元素」，并显式分隔，
   同时补上被漏掉的 `stance`。这是让「键盘用户听到的第一句」变正确的最小闭包。
2. A 不触碰视觉 DOM 结构，因此 `getByText` 类断言全部继续通过（
   `web/tests/report-library.test.tsx:98-103` 断言的是可见文本，不是名字）。
3. B 才是终极解（让「只听评级」成为可能），但它要改 DOM，属独立迭代；A 不阻塞 B。

**必须补的回归用例**（当前零覆盖——`report-library.test.tsx:96` 只取 `role=option`，
从未断言 `<a>` 的 `accessibleName`）：
```ts
it('行的可访问名不粘连：不得匹配 /Corp\.|v\d+\d+ 天前/', ...)
it('可聚焦元素是可访问名持有者', ...)   // link.getAttribute('aria-label') 非空
```

---

## 3. D2 —— 「归档」「星标」是死筛选，空态文案与事实相反

### 3.1 复现

见 §1 第 3 步。点击前 `全部版本 22 / 星标 0 / 归档 0`，`共 22 份`，20 行；
点击 `归档 0` 后：`共 0 份`、`已加载 0 份报告`、正文 `还没有生成的报告 / 搜索任意标的，生成第一份报告`，
chips 仍写 `全部版本 22`，空态内**没有任何**「清除筛选」按钮。

### 3.2 根因（含证据）

**证据 A —— 空态文案只做二元判断，漏掉两个筛选态。**
`ReportLibraryClient.tsx:341-346`：

```tsx
const emptyCopy =
  scope === 'trash'
    ? { title: copy.library.emptyTrash, body: copy.library.emptyTrashBody }
    : q
      ? { title: copy.library.emptySearch, body: copy.library.emptySearchBody }
      : { title: copy.library.empty, body: copy.library.emptyBody };   // ← '还没有生成的报告'
```

`scope === 'archived'` 且 `q === ''` 时，**必然**落到最后一行。
`copy.library.empty = '还没有生成的报告'`（`web/lib/copy.ts:348`）说的是
「账号从未生成」，而真实语义是「本筛选无结果」——两件事被合并成一句。
`starred` 同路径。（`emptySearch` 那一支是对的，说明作者知道要区分，只是漏了两个 scope。）

**证据 B —— 计数已经明确告知是 0，却仍可点进必然为空的分支。**
`LibraryFilters.tsx:65-89` 无条件让 4 个 tab 都可点：

```tsx
const count = counts[tab];                       // :67
<button role="tab" aria-selected={active} onClick={() => onScopeChange(tab)} ...>  // :69-74
  {scopeLabel(tab)}
  {typeof count === 'number' ? <span ...>{count}</span> : null}                    // :84-86
```

`count === 0` 没有 `disabled`，也没有「为什么是 0」的提示。

**证据 C —— 计数与列表同源，所以「0 却看到 22」不是数据问题。**
`api/app/services/report_library.py:118-137` 的 `_scope_conditions()` 是**唯一**真源，
列表（`_base_statement`）与 `counts()`（`:234-247`，注释写明「五个 scope 共用」）都调它。
⇒ 服务端行为自洽；缺陷纯在前端展现与状态机。

**证据 D —— 空态没有任何恢复出口。**
`ReportLibraryClient.tsx:389-393`：

```tsx
<div className="mt-10 text-center">
  <p ...>{emptyCopy.title}</p>
  <p ...>{emptyCopy.body}</p>
</div>
```

只有两个 `<p>`。审计实测该状态下可见按钮仅有全局导航，无「清除筛选」。

### 3.3 影响面

`/reports` 的 4 个 tab 中 2 个（`starred`、`archived`），且**新账号首次必然命中**
（新用户 star/archived 都为 0）——第一印象就是「点得到、结果是错的」。
连带 D4：`P` 键失效使 `starred` 计数永远 0，两个缺陷互相放大。

### 3.4 候选修法

| # | 做法 | Invasiveness | Risk | Effort |
|---|---|---|---|---|
| A | 补 `emptyFiltered` 文案（`归档里还没有报告 / 清除筛选看全部 22 份`）+ 空态加「清除筛选」按钮（`writeUrl({scope:'all'})`）；`count===0` 的 chip 加 `disabled` 与 `title` | 2 文件（client + copy）、约 30 行 | 低。`disabled` 会让 `LibraryFilters` 的键盘 tablist 少两个可跳项，需同步 `permission-trimming.test.tsx:133` 的断言 | 1.5h |
| B | 只修文案，不加清除按钮，不禁用 chip | 1 文件、6 行 | 低 | 0.3h |
| C | 点 0 计数的 chip 时**不切 scope**，改为 toast 提示 | 1 文件 | 中。与「筛选器就是筛选器」的直觉冲突，且 URL 不再反映点击 | 1h |

### 3.5 推荐：**A**（其中 `disabled` 若与 tablist 键盘约定冲突，降级为「可点 + 正确文案 + 清除按钮」）

理由：B 只治了「文案说错」，没治「可预见的一次无意义跳转」与「无路可回」，而后者是本缺陷
一半的抱怨。A 的三个改动各自对一条子问题：
- 文案 → 不再与事实相反；
- 清除按钮 → 一键回到 `全部版本 22`；
- `disabled`（或 `aria-disabled` + 提示）→ 点之前就知道是 0。

**回归用例**：`emptyCopy` 需按 `scope` 四分支参数化，断言 `archived` 状态下
**不得**出现 `copy.library.empty`。

---

## 4. D3 —— 章节 Tab 可见文案重复后缀「资讯与舆情资讯」

### 4.1 复现

见 §1 第 5 步。生产实测（可见文本 vs `aria-label`）：

```text
资讯与舆情资讯      vs  资讯与舆情
技术面与回测技术    vs  技术面与回测
综合研判与预测研判  vs  综合研判与预测
```

其余 8 个 Tab 两者一致（`核心论点`、`基本面`、`数据口径与合规声明` …）。
可见文本 = `aria-label` + 冗余后缀，且后缀恰好是该章短名的尾字。

### 4.2 根因（含证据）

**证据 A —— 同一标题在 DOM 里渲染了两次。**
`ReportHeader.tsx:466-515` 的 `SectionTab`：

```tsx
aria-label={short && typeof children === 'string' ? children : undefined}   // :489
...
{short ? (
  <>
    <span aria-hidden="true" className="tab-full">{children}</span>          // :501 完整标题
    <span aria-hidden="true" className="tab-short">{short}</span>           // :502 短标签
  </>
) : (
  children
)}
```

`short` 来自 `:372` `short={sectionShortLabel(section.id)}`，
即 `contracts/report_evidence.json` 的 `sections.*.short`（`web/lib/evidence.ts:36-38`）。
只有**三个深度章**（news / technicals / outlook）在契约里有 `short`；
既有五章没有（`evidence.ts:35` 注释：「既有五章标题本就 ≤ 4 字，没有短标」）。

⇒ 这精确解释了「为什么只有 3 个中招」：其余 8 个 `short` 为 `null`，走 `:504` 的单文本分支。

**证据 B —— 去重**完全**交给一条 `@container` 规则。**
`web/app/globals.css:883-887`：

```css
.tab-short { display: none; }                        /* :883 默认藏短标签 */
@container report (max-width: 520px) {
  .tab-full { display: none; }
  .tab-short { display: inline; }
}
```

`:741` `.report-panel { container: report / inline-size; }` 提供容器。
也就是说：**「可见文案 == 正确文案」不是一个不变量，而是一条布局副作用**。
一旦容器查询不生效、CSS 未加载、打印媒体、或面板外层容器改名，
两段文本同时进入文本流 → `资讯与舆情` + `资讯` → 审计看到的形态。

**证据 C —— 生产实测 = 两段同时可见，即该副作用在生产未生效。**
审计以 `innerText` 取可见文本；`innerText` 会**排除** `display:none` 的节点。
既然拿到了 `资讯与舆情资讯`，`.tab-short` 在生产就是可见的。
结合 §0 的「生产构建早于 2026-12-08」，结论是：**生产部署的 CSS 与该规则不同步**，
而不是「代码里没有短标签逻辑」。

**证据 D —— 现有测试把脆弱结构当成了契约。**
`web/tests/report-tabs-depth.test.tsx` 断言的是：

```ts
expect(outlook.querySelector('.tab-full')).toHaveTextContent('综合研判与预测');
expect(outlook.querySelector('.tab-short')).toHaveTextContent('研判');
```

即「两段都存在且各是各的」。**没有任何用例断言「可见结果只有一份」**，
更没有断言 `innerText === aria-label`。所以这个缺陷在 CI 里永远绿。

### 4.3 影响面

- 报告页**每一份报告的每一屏**（章节导航是长报告的主要浏览方式）。
- 窄屏更早溢出：多出的后缀让 3 个 tab 变宽，`overflow-x-auto`（`:355`）更早出现滚动。
- 打印导出：`globals.css:907` 在 `@media print` 把 `.report-panel { container-type: normal }`，
  **容器查询在打印时必然失效** ⇒ 导出 PDF/打印稿上 3 个 tab 一定带重复后缀。这一条是**代码内可确证的**，不依赖生产构建。

### 4.4 候选修法

| # | 做法 | Invasiveness | Risk | Effort |
|---|---|---|---|---|
| A | 删掉 `.tab-short` 那一段与 `tab-full/tab-short` CSS，只渲染 `children`（完整标题），去掉 `aria-label`（名字即内容）；窄屏靠既有 `overflow-x-auto` + `table-fade` 渐隐 | 3 处（`ReportHeader.tsx:499-506`、`globals.css:883-887`、`report-tabs-depth.test.tsx`） | 低。可见文案与 `aria-label` **结构性恒等**，不可能再分叉；代价是极窄容器下标签不变短 | 1h |
| B | 保留双段，但改成互斥渲染：只在 JS 里算一次 `useContainerWidth`，二选一输出单一文本 | 2 文件、约 25 行 | 中。引入 JS 测量 → 首帧闪烁、SSR/CSR 不一致（本项目首屏是 RSC） | 2.5h |
| C | 保留双段，但把 `.tab-short` 从文本流里彻底移除，改用 `::after` + `content` 由 CSS 注入 | 1 文件 | 中。`::after` 内容不参与 `innerText`，但可读性/本地化变差，且 `content` 里的中文不可被 i18n | 2h |

### 4.5 推荐：**A**

理由：D3 的本质是「**同一个语义在 DOM 里有两份，靠 CSS 二选一**」。A 直接消灭这个二义性，
得到的是**结构性保证**而不是布局巧合——这才是「不再复发」。
B/C 都仍在「两份选一份」，只是换选择器，且各自引入 SSR/首帧 或 `content` 不可本地化的新风险。
同时 A 会让打印稿一并修好（证据 C 的代码内旁证）。

**必须补的用例**：把「两段都存在」改成「只有一份，且 == `aria-label`」：
```ts
expect(tab.innerText).toBe('综合研判与预测');   // 不是 toContain
```

---

## 5. D4 —— 页脚宣传的 `P 星标` 是死键

### 5.1 复现

见 §1 第 4 步。点选中行后连按两次 `P`：`星标` 计数 `0 → 0`，
`document.body.innerText.length` `1912 → 1912`，截图字节 `109561 → 109561`（逐字节相同）。
对照组：`/` 生效（焦点进搜索框）、`E` 生效（弹「当前套餐不含该功能」对话框）。
页脚原文（生产）：`↑↓ 选择 · ↵ 打开 · P 星标 · E 导出 · Delete 归档 · / 搜索`。

### 5.2 根因（含证据）

**证据 A —— 权限门把游客挡在门外，且是**静默**的。**
`ReportLibraryClient.tsx:288-295`：

```tsx
case 'p':
case 'P':
  // 置顶是全站可见旗标（RV-10）：只有 `canCurate` 的主体才响应；未知（旧后端）不收窄。
  if (current && current.report.canCurate !== false) {
    event.preventDefault();
    void toggleStar(current);
  }
  break;                                  // ← 不满足条件时：无 preventDefault、无 toast、无 return 提示
```

**证据 B —— 游客的 `canCurate` 恒为 `false`。**
`api/app/services/report_service.py:137`：

```python
canCurate=bool(principal is not None and principal.can("report.manage_any")),
```

`report.manage_any` 只授予 curator（`api/app/security/policy.py:113-114`：`body 含 pinned/setLatest
需 report.manage_any（RV-10）`）。审计全程**未登录** ⇒ `canCurate === false`
⇒ 证据 A 的条件不成立 ⇒ 什么也不发生。

**证据 C —— `E` 同样的门却会**说话**，`P` 不会。**
这就是审计「无法区分『我没选中』还是『功能坏了』」的直接来源：同页相邻两个快捷键，
一个给出可见反馈，一个给出绝对静默。`E` 的反馈由 `downloadExport` 的 403 分支
（`:217-220` → `FeatureUpsellDialog`）承担；`P` 没有任何等价物。

**证据 D —— 页脚文案是静态字符串，与能力无关。**
`web/lib/copy.ts:362`：

```ts
keys: '↑↓ 选择 · ↵ 打开 · P 星标 · L 分享 · E 导出 · Delete 归档 · / 搜索',
```

`ReportLibraryClient.tsx:499` 无条件渲染它。同一句里 `P`（需 `canCurate`）、
`Delete`（需 `canManage`，见 `:313`）、`L`/`E`（无门）**权限要求各不相同，却共用一句宣传语**。

> 注：生产构建早于 `L 分享` 的引入，所以生产页脚短一截——但 `P` 的静默门在 HEAD 与生产**都存在**，
> 缺陷与构建新旧无关。

### 5.3 影响面

- 所有 `canCurate === false` 的主体：**游客（全站默认身份）** + 被收回 curator 的普通用户。
- 连带 D2：`星标` 计数永远 0，使 `星标 0` 筛选看起来「从未被使用」而非「你无权使用」。
- 与 D6 同源：**产品向用户宣传了一个该身份做不到的动作，且不解释**——同一类付费/权限沟通缺陷。

### 5.4 候选修法

| # | 做法 | Invasiveness | Risk | Effort |
|---|---|---|---|---|
| A | `case 'p'` 在 `canCurate === false` 时 `notify.info(copy.errors.starRequiresAdmin)`（或复用既有 upsell 对话框），并 `event.preventDefault()`；页脚 `keys` 改成按能力拼装（无 `canCurate` 时不显示 `P 星标`，或显示 `P 星标（需管理员）`） | 2 文件、约 20 行 | 低。文案新增 1–2 条；不改 PATCH 语义 | 1h |
| B | 放开：允许用户给自己的报告置顶（后端 `PATCH` 对 `pinned` 不再要求 `manage_any`） | 后端 + 权限契约 + 审计 | **高**。`pinned` 是「全站可见旗标」（RV-10 明确设计为 curator-only），放开等于改产品定义，还会撞 `contracts/permissions.json` | 1–2 天 |
| C | 只从页脚删掉 `P 星标` | 1 文件、1 行 | 低，但**治标**：管理员仍会看到页脚没写的快捷键；且游客按 `P` 依旧静默 | 0.2h |

### 5.5 推荐：**A**

理由：
1. 缺陷的抱怨是「按了没反应，无法区分原因」——A 的第一半（给出可见反馈）正是唯一解；
   C 只让宣传语消失，静默行为仍在。
2. 第二半（页脚按能力拼装）消灭了「一句宣传语覆盖三种权限」的结构性错误，
   同一处改动顺带让 `Delete 归档` 的权限差异也能被表达。
3. **不要选 B**：`pinned` 的 curator-only 是 RV-10 的显式设计决定，
   把权限 bug 修成权限放开属于产品变更，必须由产品裁定，不在本缺陷范围。

**回归用例**：`permission-trimming.test.tsx` 已有 `canCurate={false}` 的行渲染用例（`:121-131`），
需要新增「按 `P` 时出现提示」的键盘用例（当前为零）。

---

## 6. D5 —— 上行空间 / 置信度 / 时间窗三处口径矛盾（P0）

### 6.1 复现

见 §1 第 6 步。同一 URL、同一视口：

| 位置 | 文本 | 组件:行 |
|---|---|---|
| 页头徽标行 | `中性` `信心 2/5` `目标 163.79` `+8.0%` | `ReportHeader.tsx:104-111` |
| 核心论点卡 | `中性` `目标价 163.79 / 21 天` `上行空间 +0.1%` `82` `置信度 高` | `ExecSummaryCard.tsx:41-92` |
| 正文首段 | `判级 hold（观望），六个月目标价 163.79 美元，对应现价 151.72 美元的 +8.0%` | `ReportPanel.tsx:404-409` |

三条冲突：`+8.0%` vs `+0.1%`；`2/5` vs `82` vs `高`；`六个月` vs `21 天`。
基准价两处都是 151.72、目标价两处都是 163.79 ⇒ `+0.1%` 算术上不成立。

### 6.2 根因（含证据）

#### (a) `+0.1%` = 前端百分数单位少乘 100

**证据 A1 —— 后端契约是 0–1 比例。**
`api/app/services/report_evidence/exec_summary.py:207`：

```python
upside = (target / last - 1.0) if target is not None else None
```

`163.79 / 151.72 - 1 = 0.0796`。原样写入块（`common.py:298-310` 的 `"upside": _finite(upside)`，无 `×100`）。
schema 侧 `api/app/schemas/report.py:233` 无百分比缩放。

**证据 A2 —— 页面唯一没乘 100 的就是这里。**
`ExecSummaryCard.tsx:83`：

```tsx
{pct(block.upside, 1)}          // ← 0.0796 → "+0.1%"
```

`web/lib/format.ts:19-23` 的 `pct()` **不做缩放**，只 `toFixed` + 补 `%`。
对照同仓其它调用点全部显式乘过 100：
`ArenaHealthPanel.tsx:63` `pct(health.degradedRatio * 100, 1, false)`、
`AgentDetailDrawer.tsx:106` `pct(agent.turnover * 100, 0, false)`、
`copy.arena.ts:296` `return pct(value * 100, digits, true)`。**只有 `:83` 漏了。**

**证据 A3 —— 同一份文档导出时后端乘了 100，所以 +8.0% 才是真值。**
`api/app/services/exporter.py:268`：

```python
upside_text = f"{float(upside) * 100:+.1f}%" if isinstance(upside, (int, float)) else "—"
```

⇒ **数据没错，只有 web 渲染层错。** 这是本缺陷里最硬的一条证据：
同一个字段在 HTML 导出里显示 `+8.0%`，在页面上显示 `+0.1%`。
（`exporter.py:731` 的 Markdown 分支同样 `* 100`。）

#### (b) `82` 与 `2/5` 是两个不同字段，不是同一字段的两种量纲

- `2/5` 来自 `doc.rating.conviction`：`ReportHeader.tsx:107`，schema `api/app/schemas/report.py:44` `Field(ge=1, le=5)`。
- `82` 来自 `execSummary.confidence`：`ExecSummaryCard.tsx:88` → `ConfidenceMeter.tsx:52` `Math.round(clamped * 100)`，
  schema `report.py:235` `Field(ge=0, le=1)`，由 `exec_summary.py:73-80` 的
  `0.4*coverage + 0.35*calibrationCoverage + 0.25*backtestStability` 算出（`:73-80`）。
- `高` 是 `confidenceBand()` 对同一 0–1 值的分档（`ConfidenceMeter.tsx:24-28`，阈值 0.4 / 0.7）。

⇒ 二者**口径不同且都自洽**，真正的问题是 UI 把它们并排展示却都用「信心/置信度」称呼，
读者必然理解为同一件事的两个答案。（`0.82` → `高`，`2/5` → 低，观感直接相反。）

#### (c) `21 天` 是写死兜底，`六个月` 是模型自由文本

**证据 C1 —— 兜底常量。**
`api/app/services/report_evidence/exec_summary.py:208`：

```python
horizon = int(((facts.get("scenarios") or {}).get("horizonDays")) or 21)
```

`or 21` 意味着「scenarios 缺失/为 0 时一律 21」。`21` 这个数在量化层是**交易日**语义
（`api/app/services/quant/scenarios.py` 的 `DEFAULT_HORIZON = 21`）。

**证据 C2 —— 六个月是模型写的字符串，另一条字段。**
`schema api/app/schemas/report.py:45` `rating.horizon: str, max_length=24`；
缺省兜底 `report_evidence/__init__.py:124-125` → `"6个月"`，校验器 `report_validator.py:910,1310` → `"6-12m"`。
它和 `execSummary.horizonDays` **没有一致性校验**：`report_validator.py:1209` 只校验
`"rating","horizonDays","confidence","confidenceBasis"` 这些键的**存在/范围**，不比较二者。

⇒ `21 天`（交易日，约 1 个月）与 `六个月` 是两条互不相通的路径写出来的，可以差 6 倍。
`+8.0%` 与 `+0.1%` 之所以「基准价相同却不同」，是因为 (a) 让同一份数据在页面上分叉；
反过来 (a) 一修，读者问题就会聚焦到 (c) 这个真实的跨字段矛盾。

#### (d) 正文首段是模型自由文本，前端不解剖

`ReportPanel.tsx:408` 直接 `{doc.summary}`。`api/app/services/numeric_claims.py` 只把 `summary`/`headline`
当作「待接地校验的数字来源」，**不做跨字段一致性校验**。所以「六个月 +8.0%」这句话
无论与卡片是否矛盾都会被原样渲染。

### 6.3 影响面

- **web 报告页**：核心论点卡（每份报告首屏必见）。
- **HTML / Markdown 导出**：导出侧是对的（乘了 100），于是**同一份报告在页面与导出里数字不同**——
  这比单点错误更伤可信度（产品卖点是「每条结论可核对」）。
- **分享卡 / 最近研报 / 报告库行**：若复用 `execSummary.upside` 或 `rating.upsidePct`，同源扩散。
- **投资者决策**：上行空间是研报里最直接被拿来算「买不买」的数。

### 6.4 候选修法

| # | 做法 | Invasiveness | Risk | Effort |
|---|---|---|---|---|
| A | `:83` 改 `pct(block.upside * 100, 1)`；新增 `web/lib/format.ts::upsidePercent(ratio)` 作为唯一实现，替换全部 `upside` 渲染点 | 1–2 文件、约 10 行 | **极低**。与 `exporter.py:268` 对齐，页面对导出立即一致 | 0.5h |
| B | A + 后端补派生字段 `execSummary.upsidePct`（0–100），前端只读百分比 | 后端 schema + 装配 + 前端 types 镜像 | 中。改 schema 需同步 `web/lib/types.ts` 与 JSON Schema，且老报告无该字段要兜底 | 3h |
| C | A + 在 `report_validator.py` 增加跨字段一致性校验（`rating.upsidePct` ≈ `execSummary.upside*100`；`horizonDays` 与 `rating.horizon` 换算后不得背离） | 校验器 + 测试 | 中高。校验失败如何处理（降级？重试？）需要产品裁定，可能让既有报告批量转 degraded | 1–2 天 |
| D | 只改文案，把「上行空间」改成「上行空间（比例）」 | 1 行 | **无效**，且引入新歧义 | 无效 |

### 6.5 推荐：**A（本轮唯一必修）→ C（后续）**

理由：
1. **A 是唯一有「同一字段正确值」作为铁证的修法**：`exporter.py:268` 已经证明正确输出是 `+8.0%`。
   A 就是让页面追上导出，`0.0796 * 100 = +8.0%`。零产品决策、零 schema 变更。
2. **置信度（b）本轮不改数据，只改文案**：把卡片上的 `82` 明确标成「证据充分度 82%」、
   页头 `信心 2/5` 保持「模型主观信心」，并在 tooltip 说明二者关系。改字段属产品决策。
   （若产品认为应统一，那是独立议题，涉及删除一个字段。）
3. **时间窗（c）留给 C**：`21 天` 与 `六个月` 是真实的跨字段矛盾，
   但「谁是权威」必须由产品定（`horizonDays` 是量化口径的交易日，`rating.horizon` 是面向读者的叙述）。
   在裁决前，A 已让 `+8.0%` 三处一致，读者第一眼看到的矛盾消失，不会误判为「数据错」。
4. 明确**不做** D：把单位错误变成文案免责，等于把 bug 说成设计。

**回归用例**（当前零覆盖）：
```ts
// ratio 0.0796 必须渲染为 +8.0%，而不是 +0.1%
it('上行空间按百分比渲染', () => expect(pct(0.0796 * 100, 1)).toBe('+8.0%'));
it('页面与导出同口径', ...)   // 断言 UI 文本 == exporter 的 upside_text
```

---

## 7. D6 —— 助手常驻「深度追问已关闭」，定价页却在卖「每日深度追问」（P0）

### 7.1 复现

见 §1 第 5 步，展开右上角 AI 助手。面板实测文本：

```text
AI 助手
NVIDIA Corp. · NVDA · 报告 v16
引用检索 / 深度分析 / 新话题
仅检索本报告原文；连续指代请使用深度分析
当前生成引擎不可用，深度追问已关闭；引用式检索仍可用
本报告有 1 处数字未能溯源到快照，深度回答以报告原文与来源清单为限
```

对照 `/pricing`：四档套餐**全部**把「每日深度追问」写进权益（10 / 50 / 200 / 不限量）。

### 7.2 根因（含证据）

**证据 A —— 文案唯一源。**
`web/lib/copy.ts:494`：`deepUnavailable: '当前生成引擎不可用，深度追问已关闭；引用式检索仍可用'`。
全仓仅此一处（`grep 当前生成引擎不可用` → 只命中 `copy.ts:494`）。
后端等价 409：`api/app/errors.py:310-319` `AskDeepUnavailable`（`code="ask_deep_unavailable"`）。

**证据 B —— 渲染点是 `deepAvailable === false` 的无条件展示。**
`web/components/ask/AskPanel.tsx:167-170`：

```tsx
{!props.deepAvailable ? <p className="... text-[var(--warn)]">
  {copy.ask.deepUnavailable}
</p> : null}
```

第二处：`AskComposer.tsx:133-137`（`mode==='deep' && !deepAvailable` 时禁用输入并把同句当 `title`）。

**证据 C —— `deepAvailable` 的两道门：能力 ∧ 权限。**
合流点 `web/components/shell/WorkspaceClient.tsx:822`：

```ts
askDeep: caps.features.askDeep === true && canDeepAsk,
```

- 能力门（后端）：`api/app/services/ask_service.py:566-574`
  ```python
  def ask_deep_available() -> bool:
      if decide_mode(settings) != "real":
          return False
      capability = check_aragon()
      return bool(capability.hasSubmitResult and capability.canStructured)
  ```
  出口 `api/app/routers/capabilities.py:247` `askDeep=ask_service.ask_deep_available()`；
  schema 默认 `False`（`api/app/schemas/capabilities.py:78`，且注释写明「needs `submit_result` + ajv」）。
- 权限门（前端）：`WorkspaceClient.tsx:193` `const canDeepAsk = useCan('ask.deep')`
  → `web/lib/permissions.ts`（游客取 `GUEST_PERMISSIONS`）。

传递链：`AppShell.tsx:486` → `ReportPanel.tsx:509`（`:130` 默认 `false`）→ `ReportAssistant.tsx` → `AskPanel`。
反向屏蔽另有 `useAskStream.ts:540-541, 619, 739`、`useAskConversation.ts:256, 329-333`
（点「深度分析」直接 `return`，**无提示**）。

**证据 D —— 定价页读的是**套餐字段**，与能力查询完全没有交集。**
`web/lib/copy.billing.ts:89, 98`（`每日深度追问`）+
`web/components/billing/PlanCards.tsx:32`：

```ts
`${copyBilling.plan.dailyDeepAsk} ${quotaLabel(plan.dailyDeepAskLimit)}`
```

`plan.dailyDeepAskLimit` 来自 `api/app/models/billing.py:87`，是**计费表字段**。
`PlanCompare.tsx:73-77`、`SubscriptionCard.tsx:124-126` 同源。
⇒ **没有任何一处把「套餐额度 > 0」与 `features.askDeep` 做一致性判断。**

**证据 E —— 免费的 `cite` 与付费的 `deep` 是两条路，`cite` 从不碰 CLI。**
`api/app/schemas/capabilities.py:62` 注释：「`ask` — the `cite` 档 never touches the CLI, so it is always available」。
所以「引用式检索仍可用」是准确的，关闭的确实只有 `deep`——
**但这句话同时也说明：定价页卖的正是被关掉的那一档。**

### 7.3 定性（两条都要，不可只取一条）

| 视角 | 判定 | 依据 |
|---|---|---|
| **运维/配置** | 生产引擎未达「real + 结构化提交」标准 | 证据 C：`decide_mode()!="real"` 或 `hasSubmitResult`/`canStructured` 为假。依赖键：`AGENT_MODE`、`ARAGON_BIN`、`ARAGON_API_KEY`、`ARAGON_REQUIRED_TOOLS`、以及 `aragon info --json` 的 `ajv`/`features.structured_result` |
| **产品/代码** | 定价页与助手**各自宣称能力**，从不同源，必然可矛盾 | 证据 D：一个是 `dailyDeepAskLimit`，一个是 `features.askDeep`；无一致性校验 |

⇒ 这是一条**双因缺陷**：能力确实关着（运维面），而**代码让「关着」与「在卖」可以共存**（代码面）。
只修运维，下次引擎再降级就复发；只修代码，付费用户仍然拿不到权益。**两面都要落。**

### 7.4 影响面

- **每一位访客**（提示在每份报告的助手里，游客也看得到）。
- **付费漏斗第一价值层**：在 `/pricing` 读到「每日深度追问 200」→ 进报告被告知已关闭。
- 已付费用户：权益未兑现（不退回额度、无恢复时间）。
- 其它入口同源：`AskPanel`、`ReportAssistant`、工作台「追问」按钮、移动端视口。

### 7.5 候选修法

| # | 做法 | Invasiveness | Risk | Effort |
|---|---|---|---|---|
| A | **运维**：把引擎调到 `decide_mode()=="real"`（`AGENT_MODE` 非 mock、`ARAGON_BIN` 可执行、API Key/CLI profile 就绪、`submit_result` 在 `ARAGON_REQUIRED_TOOLS`），使 `features.askDeep === true` | 仅 `.env` / systemd unit | 中。需真实引擎凭据与成本；`preflight` 缓存 60s 后生效 | 0.5–2h |
| B | **代码**：`AskPanel` 的提示改为三选一——`deepAvailable` → 不显示；能力有但**额度为 0** → 「今日深度追问额度已用完」；能力关 → 现有提示 **+ 预计恢复/联系支持**，并说明 cite 与 deep 的差别 | 1 文件 + copy | 低 | 1h |
| C | **代码**：定价页与套餐卡片读 `capabilities.features.askDeep`，能力关时把「每日深度追问」标注为「维护中（不扣额度）」并禁用购买入口 | `PlanCards` / `PlanCompare` / `pricing/page.tsx` + 一个 query | 中。改商品展示，需产品确认是否允许「关着卖」 | 3h |
| D | 只改提示文案（把「已关闭」说得更委婉） | 1 行 | 低，但**掩盖问题**：权益仍未兑现 | 0.2h |

### 7.6 推荐：**A + B 同轮，C 由产品裁决**

理由：
1. **A 是唯一能让「卖的东西真的存在」的动作**，也最便宜（配置不改代码）。
2. **B 是防复发的代码面**：把「能力关」时的沟通从一句冷提示变成**可执行的解释**
   （差别、恢复预期、额度是否退还），并把「额度用完」与「能力关」这两件完全不同的事分开——
   当前它们共用一句话，这本身就是第二个 bug。
3. **C 需要产品先回答一个问题**：能力降级期间是否允许继续售卖该权益？
   「允许 → 必须标注维护中且不扣额度」；「不允许 → 隐藏该权益并暂停购买」。
   代码不应替产品默认答案，所以列为待裁决项而非直接实施。
4. 明确**不做** D：文案软化不改变「付费权益未兑现」这一事实。

**回归用例**：
```ts
it('deepAvailable=false 时给出恢复预期与差别说明', ...)
it('额度耗尽 ≠ 能力关闭：两者文案不同', ...)     // 当前同句，零覆盖
it('features.askDeep=false 时定价页标注维护中', ...)  // 需 C 落地
```

---

## 8. 修复顺序与依赖

```text
D5-a（×100）   ← 独立、10 行、P0，先做（铁证、零决策风险）
D1-A          ← 独立，报告库可用性
D2-A          ← 独立，但改 LibraryFilters.chip 会不会影响 D4 的「按 P 无反馈」观感？不会
D4-A          ← 与 D2 共享「权限要说话」的结论；建议同轮做，文案可复用
D3-A          ← 独立，但改 report-tabs-depth.test.tsx，注意与 D5 的测试文件不冲突
D6-A（运维）+ D6-B（代码） ← P0，但 A 依赖生产凭据，可与上述并行
D5-C / D3-B / D6-C         ← 后续迭代，需产品裁决
```

**同文件冲突提示（给 Subtask #2）**：
- `web/lib/copy.ts` 会被 D2、D4、D6 同时改 → **串行改**，或一次性加完三段键。
- `web/components/library/ReportLibraryClient.tsx` 被 D2（emptyCopy/footer）与 D4（case 'p'）同时改。
- `web/components/report/ReportHeader.tsx` 只被 D3 改。

---

## 9. 证据索引（path:line 汇总）

| 结论 | 证据位置 | 关键内容 |
|---|---|---|
| 可访问名挂在不可聚焦容器上 | `web/components/library/ReportLibraryRow.tsx:117-128` | `div role="option" aria-label={label}`，无 `tabIndex` |
| 真正可聚焦元素没有名字 | 同上 `:131-134` | `<Link>` 有 `focus-visible:ring`，无 `aria-label` |
| 行内 7 段文本无分隔 | 同上 `:136-169` | 仅依赖 flex `gap` |
| `label` 是逗号拼接且漏 stance | 同上 `:108-115` | `.join('，')`，数组无评级项 |
| `v16` + `3 天前` 来源 | `web/lib/format.ts:91` | `` `${Math.floor(diff/day)} 天前` `` |
| 空态只按 trash/q 二分 | `web/components/library/ReportLibraryClient.tsx:341-346` | 无 `starred`/`archived` 分支 |
| 「还没有生成的报告」 | `web/lib/copy.ts:348-349` | 与「筛选无结果」混用 |
| chip 可点、计数 0 | `web/components/library/LibraryFilters.tsx:65-89` | 无 `disabled` |
| 空态无恢复按钮 | `web/components/library/ReportLibraryClient.tsx:389-393` | 仅两个 `<p>` |
| 计数与列表同源 | `api/app/services/report_library.py:118-137, 234-247` | `_scope_conditions()` 唯一真源 |
| Tab 双段渲染 | `web/components/report/ReportHeader.tsx:499-506` | `.tab-full` + `.tab-short`，均 `aria-hidden` |
| Tab 名字取自完整标题 | 同上 `:489` | `aria-label={children}` |
| 短标签只有 3 章有 | `web/lib/evidence.ts:35-38` | `sections.*.short`；既有五章为 `null` |
| 去重靠容器查询 | `web/app/globals.css:883-887` | `.tab-short{display:none}` + `@container report` |
| 打印时容器查询失效 | `web/app/globals.css:907` | `.report-panel { container-type: normal }` |
| 测试固化了双段结构 | `web/tests/report-tabs-depth.test.tsx` | 断言 `.tab-full` / `.tab-short` 各自内容 |
| `P` 键静默门 | `web/components/library/ReportLibraryClient.tsx:288-295` | `canCurate !== false` 才响应 |
| 游客 `canCurate=false` | `api/app/services/report_service.py:137` | `principal.can("report.manage_any")` |
| `pinned` 需 `manage_any` | `api/app/security/policy.py:113-114` | RV-10 |
| 页脚静态宣传语 | `web/lib/copy.ts:362` | 三种权限共用一句 |
| `P` 与 `E` 反馈不对称 | `web/components/library/ReportLibraryClient.tsx:210-226` | E 有 `FeatureUpsellDialog`，P 无 |
| `upside` 是 0–1 比例 | `api/app/services/report_evidence/exec_summary.py:207` | `target/last - 1.0` |
| 页面漏乘 100 | `web/components/report/ExecSummaryCard.tsx:83` | `pct(block.upside, 1)` |
| `pct()` 不缩放 | `web/lib/format.ts:19-23` | 仅 `toFixed` |
| 导出乘了 100（证明真值） | `api/app/services/exporter.py:268` | `float(upside) * 100:+.1f` |
| 同仓其它调用点都乘 100 | `web/components/admin/ArenaHealthPanel.tsx:63`、`web/components/arena/AgentDetailDrawer.tsx:106`、`web/lib/copy.arena.ts:296` | 对照 |
| `2/5` 字段 | `web/components/report/ReportHeader.tsx:107`；`api/app/schemas/report.py:44` | `conviction` 1..5 |
| `82` / `高` 字段 | `web/components/report/ExecSummaryCard.tsx:88`；`web/components/report/ConfidenceMeter.tsx:24-28, 52`；`api/app/schemas/report.py:235` | `confidence` 0..1 |
| 置信度公式 | `api/app/services/report_evidence/exec_summary.py:73-80` | `0.4c+0.35cal+0.25stab` |
| `21` 是写死兜底 | `api/app/services/report_evidence/exec_summary.py:208` | `... or 21` |
| `六个月` 是自由文本 | `api/app/schemas/report.py:45`；`report_evidence/__init__.py:124-125` | `rating.horizon` |
| 无跨字段一致性校验 | `api/app/services/report_validator.py:1209` | 只校验键与范围 |
| 正文原样渲染 | `web/components/report/ReportPanel.tsx:404-409` | `{doc.summary}` |
| 助手提示唯一源 | `web/lib/copy.ts:494` | `deepUnavailable` |
| 提示无条件展示 | `web/components/ask/AskPanel.tsx:167-170`；`AskComposer.tsx:133-137` | `!deepAvailable` |
| `askDeep` 能力门 | `api/app/services/ask_service.py:566-574` | `decide_mode()=="real"` ∧ `hasSubmitResult` ∧ `canStructured` |
| 能力出口与默认 | `api/app/routers/capabilities.py:247`；`api/app/schemas/capabilities.py:78` | `askDeep` 默认 `False` |
| 前端合流点 | `web/components/shell/WorkspaceClient.tsx:822` | `caps.features.askDeep === true && canDeepAsk` |
| `cite` 不碰 CLI | `api/app/schemas/capabilities.py:62` | 注释原文 |
| 定价读套餐字段 | `web/components/billing/PlanCards.tsx:32`；`api/app/models/billing.py:87` | `dailyDeepAskLimit` |
| 定价文案 | `web/lib/copy.billing.ts:89, 98` | 「每日深度追问」 |

---

## 10. 未验证项与已披露缺口

1. **生产实际部署的 commit 未知**（无法在本节点读取生产 `web-dist`）。
   间接证据：页脚缺 `L 分享` ⇒ 早于 `9d4916d`(2026-12-08)。这影响 D3 的「为何容器查询未生效」
   与 D4 的「生产页脚更短」，但**不影响两者的根因与修法**（HEAD 中两处逻辑都在）。
   → 建议 Subtask #2 落码前先确认生产构建版本，避免「修了已修的部分」。
2. **D5 的生产文档原文未取到**（`report 4ea1775b…` 的 `doc.rating` / `execSummary` 原始 JSON）。
   本文的 `+0.1%` 归因基于「同字段导出为 +8.0%」这一代码级铁证 + 数学一致性，
   属强推断，但**未直接读取该报告的 JSON**。
   → Subtask #2 可用 `GET /api/v1/reports/4ea1775b45dd437e819adb660d685e8f` 复核
   `rating.upsidePct` 与 `sections[].blocks[execSummary].upside` 是否均为 0.0796 / 8.0。
3. **D3 未在生产实测 `.tab-short` 的 computed style**（只由 `innerText` 反推其可见）。
4. **`Delete 归档` 未独立定性**（审计方测试序列被 `E` 的模态框干扰）。
   本报告不对它下结论；`ReportLibraryClient.tsx:311-317` 显示它同样受 `canManage !== false` 门控，
   **很可能与 D4 同型**（游客静默失效）。建议 Subtask #2 一并复核并按 D4-A 同样处理。
5. **D6 未在生产 `GET /api/v1/capabilities` 取证** `features.askDeep` 的真实值与
   `aragon.degradedReason`。这是判断「运维门」还是「权限门」的唯一直接证据
   （游客 `canDeepAsk` 也可能为假）。

---

## 11. 评审补强与更正（Subtask #1 逐行复核结果）

本节是评审节点对 §0–§10 的**逐条回归验证**结果。方法：把每条 `path:line` 重新打开、
逐字符比对引用代码，并对每条根因追问两个问题——「这段代码真的在失败路径上执行吗」、
「有没有能解释同一现象的第二条路径」。凡与原结论冲突的，一律**如实标记为更正**，
而不是迁就原文（下游 Subtask #2 只会照着本文落码，错误结论会被放大成错误修复）。

判定统计：**6 条缺陷的根因定位全部成立**（D1–D6 的主因与主修法无需推翻）；
**4 条支撑性论断被推翻或降级**（C1–C4），另有 4 条表述需要收窄（C5–C8）。

### 11.1 更正清单（必读）

| # | 被推翻/收窄的原文 | 实际证据 | 对落码的影响 |
|---|---|---|---|
| **C1** | §4.3「打印时 `container-type: normal` ⇒ 导出 PDF 上 3 个 tab **一定**带重复后缀」 | Tab 条本身带 `data-print="hide"`：`ReportHeader.tsx:348`；`globals.css:418-420` 在 `@media print` 内 `[data-print='hide'] { display: none !important; }` ⇒ 打印/导出时**整条 Tab 条不渲染** | 该理由**撤回**。D3-A 结论不变，但不得以「顺带修好打印稿」作为论据（见 E-print 旁证） |
| **C2** | §0/§4 把 D3 定性为可访问性缺陷（标题「读屏错误」） | 两个 span 均 `aria-hidden="true"`（`:501-502`），button 的 `aria-label={children}`（`:489`）⇒ 读屏听到的**就是正确文案**，重复后缀对 AT **不可见** | D3 是**纯视觉缺陷**（可见文案重复 / 宽度不齐 / 窄屏溢出），严重度由「a11y」降为「观感」。不得把 D1 型的「名字粘连」套到 D3 上 |
| **C3** | §6.1/§6.2(a)「头部 `+8.0%` 与卡片 `+0.1%` 是**同一字段**的两种量纲」 | 头部读的是**另一个字段**：`ReportHeader.tsx:109-111` → `doc.rating.upsidePct`（schema `report.py:47`，模型自填、已是 0–100、**无 bounds**）；卡片读的是 `execSummary.upside`（`exec_summary.py:207`，系统算的 0–1 比例） | 修法 A（×100）**仍然正确且必要**，但理由要换：不是「页面追上导出」，而是「`execSummary.upside` 是全站唯一的系统计算口径，必须以百分比呈现」。且修好后两处会**真的**可能分叉（模型常算错），必须配背离标注（见 §11.4） |
| **C4** | §7.6 理由 2 + 回归用例「额度耗尽 ≠ 能力关闭：两者文案不同（当前同句，零覆盖）」 | 额度耗尽**早有独立文案与独立弹层**：`AskPanel.tsx:184-211` 的 `QuotaNotice`，用 `copy.ask.quotaTitle`（`copy.ts:490`）＋`quotaBody`（`:491`）＋两个按钮；触发点 `useAskStream.ts:371`；用例 `web/tests/ask-panel.test.tsx:455-456` | **撤回**该项改动与那条用例。D6-B 的真实缺口只剩「能力关时无恢复预期/无差别说明」与「前后端两份近重复文案」，工作量显著小于原估 |

### 11.2 表述收窄（不影响修法，但影响验收）

- **C5 —— 「全仓仅此一处」不成立。** `copy.ts:494` 确是 `web/` 里唯一一处，但
  `api/app/errors.py:319` 还有一句后端版：
  `message = "当前生成引擎不可用，深度追问已关闭（引用式检索仍可用）"`
  （括号 vs 分号）。⇒ 是**两份真源**，收敛它们属于 D6-B 的一部分。
- **C6 —— 「禁用输入」不准确。** `AskComposer.tsx:133-137` 位于 `AskModePicker`（`:125`），
  `disabled` 落在**模式单选**上；真正的 `<textarea>`（`:59-85`）没有 `disabled`，
  提交由 `canSend`（`:41`）与 `useAskConversation.ts:256` / `useAskStream.ts:619` 强制回落 cite 拦住。
- **C7 —— 页脚不是「无条件」渲染。** `ReportLibraryClient.tsx:499` 的 `{copy.library.keys}`
  位于 `:494` 的 `scope === 'trash' ? … : (…)` 的 **else** 分支 ⇒ 它条件于 **scope**（回收站页不显示），
  但**不**条件于 `canCurate` / `canManage`。缺陷要点正在后者：条件给错了维度。
- **C8 —— `policy.py:113-114` 只是注解。** 那是策略表里的 `object_rule` 说明文本；
  真正的执行点是 `security/objects.py:75-78` `assert_can_set_curation_flags`，
  调用点 `routers/reports.py:250`、`services/report_service.py:609-610`。原文缺这一跳。

### 11.3 新增证据（补强原结论）

**E1（D1，文件自己承认要表达结论——强证据）**
`ReportLibraryRow.tsx:9` 的模块注释原文声称「aria-label 也把结论说出来」，
而 `:108-115` 构造的 `label` 数组里**只有** `可信 ${trust}`，没有 `stance`/评级项。
⇒ 这不是「有意省略」，而是**实现没做到自己声明的契约**，比「设计如此」好修也好辩护。

**E2（D1，窄屏下徽标根本不进可访问名）**
`:162` 徽标容器是 `className="hidden items-center gap-1 sm:flex"` ⇒ 视口 < 640px 时
`display:none`，既不入可访问名也不入 `innerText`。生产实测宽 1744px 所以看得到；
**同一份代码在手机上是另一种（更短的）名字**，修 D1 时必须用「按可见性条件拼接」
或干脆统一由纯函数生成，否则回归用例会随视口飘。

**E3（D3，「只有 3 个中招」的真实机制）**
`contracts/report_evidence.json` 的 `sections` **只有三个键**：
`news`→`资讯`、`technicals`→`技术`、`outlook`→`研判`。
其余五章标题根本不在这份契约里（`web/lib/evidence.ts:35` 注释：「既有五章标题本就 ≤ 4 字，没有短标」）。
⇒ 精确表述是「该契约只登记了三个章」，而不是「五个章有键但 short 为空」。
`proSections`（宏观/同业/资金/合规）是**另一个键**，`sectionShortLabel()` 按设计取不到。

**E4（D5，同一张卡片内部就不一致）**
`ConfidenceMeter.tsx:52` `const percent = Math.round(clamped * 100)` ⇒ 置信度**乘了** 100，
上行空间**没乘**。同一个 `<header>` 里两种缩放约定并存，这是比「跨组件不一致」更硬的旁证：
`:83` 漏乘不是「全站统一用比例」的约定，而是**孤例**。

**E5（D2，tablist 半实现——决定 `disabled` 可不可用）**
`LibraryFilters.tsx:64-89` 是 `role="tablist"` + 4 个**恒可聚焦**的 `<button role="tab">`，
没有 roving `tabIndex`，没有左右方向键处理 ⇒ ARIA tabs 模式本来就没实现。
⇒ §3.5 里「`disabled` 会与 tablist 键盘约定冲突」的顾虑**不成立**（没有约定可冲突）；
但仍建议用 `aria-disabled` + 保持可聚焦，理由换成「与既有实现反差最小、且读屏仍能听到计数」。

**E6（D2，分支优先级）**
`:341-346` 先判 `trash` 再判 `q`，而 `q` 与 `scope` 正交：
`?scope=starred&q=x` 无命中会落到 `emptySearch`（**正确**）；
`?scope=archived`（无 q）才落到 `empty`（**错误**）。⇒ 要参数化的是**四**分支
（trash / q / starred / archived），不是三分支。

**E-print 旁证（替代被撤回的 C1，用于说明 D3 的真实风险面）**
`globals.css:892` 的 `@media print` 块内另有一层兜底隐藏（`:909-915` 的
`.report-top > section`、`.report-outline`、`.report-top button:not([data-testid='trust-badge'])` 等）。
⇒ 打印路径已经被**有意**裁掉了页头控件，D3 在打印上不成立；真正会看到重复后缀的是
**屏幕**：任何使 `@container report` 不匹配或 `.tab-short` 规则未生效的渲染环境
（CSS 未加载/更高优先级覆盖/容器改名/不支持 `@container` 的旧内核），
以及 `display:none` 被写错时。**所以 D3-A（消灭双份 DOM）依然是唯一结构性解**，
只是论据从「打印必然坏」换成「可见文案的正确性目前是一条布局副作用，不是不变量」。

### 11.4 D5 的修正版因果链（替换 §6.2(a)）

```text
                    ┌─ rating.upsidePct ── 模型自填、0–100、无 schema bounds
文档里两个          │   → ReportHeader.tsx:109-111 原样 toFixed(1)  ← 生产显示 +8.0%
「上行空间」  ──────┤     （exporter.py:435 / :603 也用这个，同样不乘）
                    │
                    └─ execSummary.upside ── 系统算、0–1
                        = (target/last - 1)        exec_summary.py:207
                        → ExecSummaryCard.tsx:83 pct(block.upside, 1)  ← 生产显示 +0.1%
                        → exporter.py:268 f"{float(upside)*100:+.1f}%"  ← 导出 +8.0%
```

三点结论：
1. **`:83` 漏乘 100 是确定的 bug**，`exporter.py:268`（及 Markdown 分支 `:731`）是同一字段的
   正确输出，构成铁证。修法 A 不变。
2. **但「+8.0% vs +0.1%」之所以看起来像「同一字段两个量纲」，是巧合**：
   163.79/151.72-1 = 0.0796，而模型恰好也填了 8.0。两者数值一致掩盖了它们是两个字段。
   ⇒ 归因表述必须改，否则下游会以为「改完必然三处一致」。
3. **改完之后新风险**：模型填的 `rating.upsidePct` 与系统算的 `execSummary.upside*100`
   可能真的不同（模型算错是常态），而当前**没有任何一致性校验**：
   `report_evidence/consistency.py:240-254` 的六条规则里没有 upside 规则；
   `report_validator.py:1209` 只校验键存在。⇒ A 必须配一条「背离标注」，
   且**不得**让报告因此转 degraded（那会让既有 22 份历史报告批量变灰）。

**复用既有机制（这是本轮最省事的落点）**：仓库已经有「只标不改」的评级背离通道——
`report_evidence/quality.py:75` 写 `ratingConflict`，`schemas/report.py:489` 定义该字段，
`report_evidence/outlook_blocks.py:328` 渲染成 `warn` callout。
照 `test_report_evidence.py:244`「rating 不被改写，背离只标不改」的纪律扩一条
「target/upside 背离」子类即可，无需新 schema、无需改导出。

---

## 12. 评审结论

### 12.1 总判定

**根因定位：通过（6/6）。** 每条缺陷的「症状 → 代码路径 → 因果」链都能逐行复核，且都能
解释审计方实测到的现象。D1（名字挂在不可聚焦容器上、真正聚焦的 `<Link>` 无名字）、
D3（同一标题渲染两份、去重靠 `@container`）、D5（`pct()` 漏乘 100）、
D6（`features.askDeep` 与 `dailyDeepAskLimit` 零交集）这四条**证据等级最高**：
既有代码内断言，又有可交叉验证的第二来源（模块注释、导出器、`cite` 不用 CLI 的契约注释）。

**但本文不是可以直接照抄落码的稿子。** 有两条论断必须限定范围后才能进实施：
D3 的「打印必然坏」被 **C1 撤回**（Tab 条 `data-print="hide"`，打印时根本不渲染），
D6 的「额度耗尽与能力关闭共用一句文案」被 **C4 撤回**（`QuotaNotice` 早已分离）。
D5 的「同字段两个量纲」被 **C3 更正**为「两个字段碰巧同值」。

### 12.2 单一推荐修法（本轮唯一必须落地的一组）

**结论：按「D5-A → D1-A → D3-A → D2-A → D4-A → D6-A+B」六条落，
每条都是最小闭包，且都不改 schema、不改权限语义、不改产品定义。**

| 顺序 | 落点 | 最小改动 | 为什么是它（而不是更大的方案） |
|---|---|---|---|
| 1 | **D5-A** | `web/lib/format.ts` 新增 `percentFromRatio(ratio, digits)`（`pct(ratio * 100, digits)` 的唯一封装），`ExecSummaryCard.tsx:83` 改调它；`:69`/`:78` 的负值符号判断改判 `block.upside` 本身（勿用百分数） | 缺陷的**全部**可观测后果都来自 `:83` 一处漏乘。`exporter.py:268` 与 `:731` 已经定义了正确输出，改完页面与导出立即同口径。**不做** B（新增 `upsidePct` 派生字段）：那要改 schema、同步 `web/lib/types.ts`、给老报告兜底，收益为零 |
| 2 | **D1-A** | 把 `aria-label` 从 `ReportLibraryRow.tsx:118-128` 的 `div[role=option]` **移到** `:131-134` 的 `<Link>`，并用「带语义前缀」的拼接（`NVIDIA Corp.（NVDA）。评级 中性。v16，3 天前。可信度 100%。已降级`）；**补上 `stance`**（`:108-115` 的数组漏了它，见 E1）；标记 `:162` 徽标容器的视口依赖（见 E2） | 直接把名字从「不可聚焦的祖先」搬到「唯一可聚焦元素」，并消掉 `Corp.NVDA`/`v163` 的粘连来源。**不碰视觉 DOM**，故 `report-library.test.tsx:98-103` 的 `getByText` 断言全部继续通过。**不做** B（拆 `<dl>`/`sr-only` 语义单元）：那会改结构并连带改两个测试文件，是独立迭代 |
| 3 | **D3-A** | 删 `ReportHeader.tsx:499-506` 的双段分支（只渲染 `children`）、删 `:489` 的 `aria-label=…`（名字即内容）、删 `globals.css:883-887` 的 `tab-full/tab-short` 规则、把 `report-tabs-depth.test.tsx:34-36` 的「两段都在」改成「只有一份且 `innerText === aria-label`」 | 缺陷本质是「同一语义在 DOM 里两份、靠 CSS 二选一」。A 把它变成**不变量**；B（JS 量宽二选一）会引入首帧闪烁与 RSC/CSR 不一致，C（`::after` 注入）会让中文不可本地化。A 同时让「可见文案正确」不再依赖 `@container` 支持度（见 11.3 E-print 旁证） |
| 4 | **D2-A** | `ReportLibraryClient.tsx:341-346` 的 `emptyCopy` 参数化成**四**分支（`trash` / `q` / `starred` / `archived`，见 E6），新增 `copy.library.emptyStarred` 等两条；`:389-393` 空态加一个「清除筛选 · 看全部 N 份」按钮（`writeUrl({scope:'all', q:''})`）；`LibraryFilters.tsx:69-87` 对 `count === 0` 且**非当前**的 chip 加 `aria-disabled` + `title`（**不用** `disabled`，见 E5） | 三个子抱怨各需一处改动，缺一条就不闭环：文案（不再与事实相反）、按钮（有路可回）、可预知（点之前就知道是 0） |
| 5 | **D4-A** | `ReportLibraryClient.tsx:288-295` 的 `canCurate === false` 分支补 `event.preventDefault()` + `notify.info(...)`（`notify` 已在 `:36` 导入、`:150` 有用例）；页脚 `:499` 改为按能力拼装（无 `canCurate` 时不宣传 `P 星标`，或追加「需管理员」） | 抱怨原文是「按了没反应，无法区分原因」——只有「给出可见反馈」能解。**不做** B（放开 `pinned` 给普通用户）：`pinned` 是 curator-only 的 RV-10 显式设计（`security/objects.py:75-78` 执行），那是产品变更 |
| 6 | **D6-A + B** | A（运维）：把引擎调到 `decide_mode()=="real"` ∧ `hasSubmitResult` ∧ `canStructured`，使 `features.askDeep === true`。B（代码）：`copy.ts:494` 与 `api/app/errors.py:319` **两处近重复文案收敛成一份**（见 C5），并在能力关时补「引用检索 vs 深度追问的差别 + 恢复预期」；`AskComposer.tsx:133-137` 的 `title` 同步 | A 是唯一让「卖的东西真的存在」的动作，且最便宜（改配置不改代码）。B 的价值是**防复发**：能力下次再降级时不再是一句冷提示。C4 已证明「额度耗尽」无需新文案，B 的工作量比原文估计小得多。**C 不做**：能力降级期间是否允许继续售卖该权益是产品决策，代码不得替产品默认答案 |

### 12.3 明确不做（把 bug 说成设计的四条路）

1. **不做 D3-B/C**（JS 量宽 / `::after` 注入）：仍在「两份选一份」，只是换了选择器。
2. **不做 D5-D**（把「上行空间」改文案免责）：单位错误不能靠改称呼解决；`ConfidenceMeter.tsx:52`
   已证明同卡片内另一种量纲是乘了 100 的，孤例就是孤例。
3. **不做 D6-D**（把「已关闭」说得更委婉）：事实仍是付费权益未兑现。
4. **不做 D4-B**（放开 `canCurate`）：这是权限放开，不是缺陷修复，须产品裁定。

### 12.4 落码前必须补的回归用例（当前全部为零覆盖）

```ts
// D5 —— 铁证级：0.0796 必须渲染 +8.0%，不是 +0.1%
it('上行空间按百分比渲染', () => expect(percentFromRatio(0.0796, 1)).toBe('+8.0%'));
it('负上行空间带负号且不误用绝对值', () => expect(percentFromRatio(-0.0796, 1)).toBe('-8.0%'));

// D1 —— 名字的持有者必须是可聚焦元素，且不粘连
it('可聚焦元素是可访问名持有者', () => expect(link.getAttribute('aria-label')).toBeTruthy());
it('行的可访问名不粘连', () => expect(link.getAttribute('aria-label')).not.toMatch(/Corp\.\S|v\d+ ?\d+ ?天前/));
it('可访问名包含评级', async () => expect(link).toHaveAccessibleName(/中性|看多|看空/));

// D3 —— 只有一份文本，且与名字恒等
it('章节 Tab 可见文案唯一且等于可访问名', () => expect(tab.textContent).toBe('综合研判与预测'));

// D2 —— 空态文案按 scope 四分支
it('归档为空时不得说「还没有生成的报告」', ...);   // 断言不出现 copy.library.empty
it('空态提供清除筛选出口', ...);                    // 点它之后 scope 回到 all

// D4 —— 无权限时按键要说话
it('canCurate=false 时按 P 给出提示而非静默', ...);

// D6 —— 能力关与额度尽是两件事
it('features.askDeep=false 时提示含恢复预期与 cite/deep 差别', ...);
```

### 12.5 给 Subtask #2 的实施警示（三条，按风险排序）

1. **先确认生产构建版本，再决定改什么。** 生产早于 `9d4916d`(2026-12-08) 的旁证是页脚缺 `L 分享`
   （`copy.ts:362` 在 HEAD 已含）。D3 尤其要看：HEAD 里双段逻辑与 `@container` 规则
   **同属 commit `efda8707`(2026-11-27)**，若生产部署在此之后，则线上重复后缀说明的是
   **该条 CSS 在生产未生效**（而不是代码旧）。落码前请在浏览器里读一次
   `getComputedStyle(document.querySelector('.tab-short')).display`——这一条能省掉整轮返工。
2. **`web/lib/copy.ts` 会被 D2 / D4 / D6 同时改** ⇒ 一次性加完所有键再分头接线，否则必然冲突。
   同文件多改：`ReportLibraryClient.tsx`（D2 的 `emptyCopy`/空态 + D4 的 `case 'p'`/页脚）。
3. **D5 修完会暴露真实的跨字段背离，不要让报告因此转 degraded。** 复用既有的
   `ratingConflict`「只标不改」通道（`quality.py:75` → `schemas/report.py:489` →
   `outlook_blocks.py:328`），并把新规则加进 `report_evidence/consistency.py:240-254` 的规则表。
   直接改 `report_validator.py` 让它判失败，会让既有 22 份历史报告批量变 `degraded`。

### 12.6 本文档自身的已知缺口（不让下游误以为已闭环）

1. **生产 `GET /api/v1/capabilities` 未取证** ⇒ D6 到底落在「运维门」还是「权限门」未定。
   游客的 `canDeepAsk` 也可能为假（`contracts/permissions.json:16` 只有 `user` 有 `ask.deep`）。
   **这决定 D6-A 是否够用**，是本节最关键的未验证项。
2. **报告 `4ea1775b…` 的原始 JSON 未读取**（`rating.upsidePct` 与 `execSummary.upside` 的真实值）。
   11.4 的因果链是代码级推导 + 数值一致性推理，不是实测；但 `:83` 的漏乘本身已被代码确证。
3. **D3 未在生产实测 `.tab-short` 的 computed style**（只由 `innerText` 反推可见）。
   见 12.5 第 1 条。
4. **`Delete 归档` 仍未独立定性**（审计序列被 `E` 的模态框打断）。代码上它受
   `canManage !== false` 门控（`ReportLibraryClient.tsx:313`），与 D4 **同型**，
   建议随 D4-A 一并给反馈。

---

## 13. 实施过程发现的方案缺陷（Subtask #2）

本节记录落码时**实际撞到**、而 §11/§12 没有预见的三处问题。前两条改变了落点，
第三条只改变了归属文件；六条缺陷的推荐修法本身仍然成立。

### 13.1 `copy.ts` 已顶在 800 行硬阈值上 —— D2/D4 的新文案不能直接加进去（已改道）

**方案缺陷**：§12.2 的第 4/5 条把新增文案写在 `web/lib/copy.ts`（`emptyStarred`、
`starredRequiresAdmin` 等）。但 HEAD 的 `copy.ts` **恰好 800 行**，而
`web/tests/trust-percent.test.ts:167` 断言 `lines <= 800`（`CLAUDE.md` §二 阈值）。

**实测**：按 §12.2 加完 D2/D4 文案后该用例立刻红：`expected 834 to be less than or
equal to 800`。

**改道**：新增文案拆到独立领域模块 `web/lib/copy.libraryStates.ts`（与既有
`copy.libraryRecovery.ts` / `copy.share.ts` 完全同一种拆法：那一域自带「空态 + 无权限」
两族文案，语义上本就自成一域）。`copy.ts` 只保留 **1 行换 1 行**的 D6 文案替换，
行数维持 800。

> 给后续节点的纪律：`copy.ts` 已经没有任何空行余量，任何新增文案都必须进独立域。

### 13.2 D4-A 的页脚改动若照抄会制造「第二真源」（已改道）

**方案缺陷**：§12.2 第 5 条说「页脚改为按能力拼装」。最直白的实现是在
`ReportLibraryClient` 里重新拼一份键位列表，但那等于把 `copy.library.keys` 的
内容抄成第二份——两处必然漂（这正是 `library.ts:6-8` 明令禁止的模式）。

**改道**：`buildFooterKeys()` 以 `copy.library.keys` 为**基线字符串**，只做
`replace('P 星标', 'P 星标（需管理员）')` 这类「加注」。键位清单仍然只有一处真源，
能力差异只是一个后缀。

### 13.3 D4 的 `Delete 归档` 与 `P 星标` 是**同型**静默门（按 §12.6 第 4 条一并修）

§10 第 4 条与 §12.6 第 4 条都指出 `Delete` 未独立定性、但代码上受
`canManage !== false` 门控。实施时确认它与 `P` **完全同型**（同样静默 `break`），
因此按同一修法处理：无权限时给可见反馈，页脚给该项加注「仅本人可归档」。
两条文案 `archiveRequiresManage` / `starRequiresCurator` 各自独立，不互相借用。

### 13.4 D5 的夹具本身掩盖了缺陷（顺带更正测试夹具口径）

`web/tests/exec-summary.test.tsx:22` 与 `web/tests/report-renderer-pro.test.tsx:48`
的 `upside` 夹具写的是 `12.3`。按 schema（`report.py:232`）它是 0–1 比例，`12.3`
意味着 `+1230%`；更关键的是——**这个夹具恰好让「漏乘 100」在 CI 里看不出来**
（`12.3` 渲染成 `+12.3%`，与"已乘 100"的期望一致）。夹具已改为 `0.123`，
并新增三条断言（`percentFromRatio` 的正/负/零/缺值、卡片实际渲染 `+8.0%`）。

### 13.5 未做但已确认的事项

- **D6-A（运维）未执行**：需要生产引擎凭据（`AGENT_MODE` / `ARAGON_BIN` /
  `ARAGON_API_KEY`、`aragon info --json` 的 `ajv`），不在本节点权限与范围
  （`CLAUDE.md`「API_TOKEN 绝不能出现在前端」同理，凭据由运维持有）。
  **代码面 D6-B 已落地**：两处近重复文案收敛、补差别说明与恢复预期。
- **D6-C（定价页标注「维护中」）未做**：§12.2 已定为产品裁决项，代码不得替产品默认答案。
- **D5-C（跨字段背离校验）未做**：§11.4 建议复用 `ratingConflict`「只标不改」通道，
  属独立迭代；本轮 A 已让页面与导出同口径。
