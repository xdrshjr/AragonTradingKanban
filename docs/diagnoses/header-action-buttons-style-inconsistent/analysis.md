# header 右侧按钮样式不统一 —— 诊断报告

- **slug**: `header-action-buttons-style-inconsistent`
- **严重度**: P3（视觉一致性；无功能阻断，但出现在**每一个页面的页头**，是产品可信度的第一印象）
- **结论**: 根因已定位并取证，**不是渲染偶发**，而是 header 右侧同时存在**两套互不相干的控件样式体系**。

---

## 1. 问题描述

用户报告：项目 header 右侧的相关按钮样式不统一。「用户」与「今日剩余」两个按钮的样式是对的，
但「调整颜色」按钮的样式不对，导致这一排看起来不齐。

**先把「调整颜色」对应到代码里的实体**（这是本次诊断的第一步，容易搞错）：

| 用户口语 | 实际实体 | 位置 | 可见文案 |
|---|---|---|---|
| 「今日剩余」 | `QuotaChip` | `web/components/auth/QuotaChip.tsx:33` | `今日剩余 2/3` |
| 「用户」 | `UserMenu` 的 `SignedInMenu` 触发器 | `web/components/auth/UserMenu.tsx:76-102` | 头像 + 用户名 + `⌄` |
| **「调整颜色」** | **`ThemeSelect`** | `web/components/ui/ThemeSelect.tsx:11-32` | 图标 + `深色 / 浅色 / 跟随系统` |

证据：全仓搜索 `调整颜色` **零命中**（`grep -rn "调整颜色" web api docs` 与
`git log --all -S"调整颜色"` 均为空），说明这是用户对那个控件的**口头称呼**而不是它的文案。
`ThemeSelect` 是这个 header 里**唯一**与"颜色/外观"有关的控件：

```tsx
// web/components/ui/ThemeSelect.tsx:15-31
return (
  <label className="theme-select" title={`${labels.label} · ${labels[theme]}`}>
    <Blend size={15} aria-hidden="true" />
    <select aria-label={labels.label} ...>
      {MODES.map((mode) => <option key={mode} value={mode}>{labels[mode]}</option>)}
    </select>
  </label>
);
```

它的 `aria-label` 与提示都来自 `copy.appearance`，取值是「外观 / 深色 / 浅色 / 跟随系统」
（`web/lib/copy.ts:9-14`）。用户把它记成"调整颜色"完全合理——它就是那个用来换配色的东西。

三者的**排布位置**（同一行，即用户看到的那一排）：

```tsx
// web/components/shell/AppShell.tsx:392-432
<div className="ml-auto flex max-w-full flex-wrap items-center gap-2">
  <Link href="/arena">…</Link>            {/* 纯文本链接 */}
  {features?.reportLibrary ? <Link href="/reports">…</Link> : null}
  <RunStatusBadge … />                    {/* 状态胶囊 */}
  <QuotaChip />                           {/* :420 —— 用户说"对"的 */}
  <ThemeSelect />                         {/* :421 —— 用户说"不对"的 */}
  <UserMenu />                            {/* :422 —— 用户说"对"的 */}
  {klineCollapsed ? <IconButton …>…</IconButton> : null}
</div>
```

---

## 2. 复现步骤

### 2.1 最短路径（看生产/本地真页面）

```bash
# 1) 起前端（Windows 下注意 NODE_ENV：本机 shell 里 NODE_ENV=production 会让 next dev 崩，
#    这是环境坑，与本次 bug 无关，但会让复现卡住，所以必须显式覆盖）
cd web
set NODE_ENV=development
npm run dev            # → http://localhost:3000
```

2) 打开 **`http://localhost:3000/pricing`**（游客态即可，该页 header 同时含文本链接 + 外观控件；
   已登录时还会多出「今日剩余」「用户」，对比更完整）。

3) 盯住 header 右侧的「外观」控件与它右边的「用户」/左边的「今日剩余」，观察四点差异：

| 观察点 | 外观（调整颜色） | 今日剩余 / 用户 |
|---|---|---|
| 高度 | 明显**更高**，上下各多凸出约 2px | 一排里最矮的一档 |
| 圆角 | **6px 圆角矩形** | **全圆角胶囊** |
| 底色 | 更深（`surface-1`） | 略浅（`surface-2`） |
| 字号 / 字重 | 13px / 400 | 11.5–12px / 500（今日剩余） |

### 2.2 机器复现（把差异量成数字，不靠肉眼）

```bash
# 仓库根目录。用项目自带的 playwright-core 与已安装的 chromium，
# 不需要 next build，也无需后端起来（只量 CSS）
node docs/diagnoses/header-action-buttons-style-inconsistent/probes/probe-header-buttons.mjs \
     http://localhost:3000/pricing
```

实测输出（`probe-header-buttons.mjs`，1440×900，深色主题）：

```json
{
  "name": "外观（调整颜色）", "tag": "label",
  "height": "32px", "borderRadius": "6px",
  "borderTopColor": "rgb(119, 129, 139)",   // = --border-control #77818b
  "backgroundColor": "rgb(18, 19, 22)",     // = --bg-surface-1  #121316
  "fontSize": "13px", "fontWeight": "400",
  "paddingLeft": "0px", "paddingRight": "0px",
  "box": "100x32"
}
```

同排对照（`/pricing` 游客态的「登录 / 注册」，以及已登录态的 `quota-chip` /
`user-menu-trigger`）：

```json
{ "text": "注册", "height": "28px", "borderRadius": "6px",
  "backgroundColor": "rgba(62, 207, 142, 0.12)", "fontSize": "12px", "fontWeight": "500" }

// QuotaChip.tsx:46 / UserMenu.tsx:85 —— 同一档：
{ "height": "28px", "borderRadius": "9999px",
  "backgroundColor": "rgb(23, 24, 28)",     // = --bg-surface-2 #17181c
  "fontSize": "11.5px", "fontWeight": "500" }
```

**差异是结构性的，不是像素抖动**：32 vs 28px 高度、`6px` vs `9999px` 圆角、
`surface-1` vs `surface-2` 底色、13px/400 vs 11.5px/500 字体。

### 2.3 零依赖最小复现

`docs/diagnoses/header-action-buttons-style-inconsistent/repro/header-buttons.html`
—— 单文件、无构建、无后端。令牌值逐字抄自 `web/app/globals.css:9-73`，
`.theme-select` 规则逐字抄自 `globals.css:179-199`，pill 规则由 Tailwind 类
`h-7 rounded-full border-[var(--border-strong)] bg-[var(--bg-surface-2)]` 反解：

```bash
node docs/diagnoses/header-action-buttons-style-inconsistent/probes/shot-repro.mjs \
     docs/diagnoses/header-action-buttons-style-inconsistent/repro/header-buttons.html \
     docs/diagnoses/header-action-buttons-style-inconsistent/repro/repro-current.png
```

量到的三个基线（`repro-current.png` 同时给出截图）：

```json
[
  { "sel": ".theme-select",  "height": "32px", "radius": "6px",      "bg": "rgb(18, 19, 22)", "fontSize": "13px",   "fontWeight": "400", "topInset": 11 },
  { "sel": ".quota-chip",    "height": "28px", "radius": "9999px",   "bg": "rgb(23, 24, 28)", "fontSize": "11.5px", "fontWeight": "500", "topInset": 13 },
  { "sel": ".user-trigger",  "height": "28px", "radius": "9999px",   "bg": "rgb(23, 24, 28)", "fontSize": "12px",   "fontWeight": "400", "topInset": 11 }
]
```

`topInset` 11 vs 13 就是肉眼看到的"这一个比旁边高出一截"：
`align-items: center` 让 32px 的控件在 28px 的一排里**上下各溢出 2px**，
行高被它顶起来，其余控件反而像是"陷下去"了。

---

## 3. 根本原因分析

### 3.1 直接原因：两套样式体系住在同一个 flex 行里

header 右侧这排控件由**两个时代、两种写法**拼成，它们之间没有任何共享原语：

**体系 A —— 手写 CSS 类（旧）**，只有 `ThemeSelect` 一个用户：

```css
/* web/app/globals.css:179-199 */
.theme-select {
  position: relative;
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  min-height: 32px;                       /* ← 32，不是 28 */
  border: 1px solid var(--border-control);
  border-radius: var(--radius-sm);        /* ← 6px，不是全圆角 */
  background: var(--bg-surface-1);        /* ← surface-1，不是 surface-2 */
  color: var(--text-secondary);
}
.theme-select:hover { background: var(--bg-hover); }
.theme-select svg { pointer-events: none; margin-inline: 7px 0; }
.theme-select select {
  align-self: stretch;
  cursor: pointer;
  background: transparent;
  padding: 0 4px;                         /* ← 没有统一的水平内距令牌 */
  font-size: 12px;
}
```

`font-size` 只写在 `select` 上，`<label>` 自身没有声明 → 它继承 `body` 的
`13px`（`globals.css:143`）。这就是量到 `label.fontSize === "13px"` 而
`select.fontSize === "12px"` 的原因：**同一个控件里存在两个字号**。
（`probe-borders.mjs` 实测为证：`label 13px / select 12px`。）

**体系 B —— Tailwind 内联令牌（新）**，`QuotaChip` 与 `UserMenu` 各写一遍：

```tsx
// web/components/auth/QuotaChip.tsx:45-50
const classes = cn(
  'inline-flex h-7 items-center gap-1.5 rounded-full border px-2.5 text-[11.5px] font-medium leading-none whitespace-nowrap',
  'transition-colors duration-[var(--dur-fast)] hover:brightness-110',
  TONES[tone],
  className,
);
```

```tsx
// web/components/auth/UserMenu.tsx:84-87
className={cn(
  'flex h-7 items-center gap-1.5 rounded-full border border-[var(--border-strong)] bg-[var(--bg-surface-2)] py-0.5 pl-0.5 pr-2 text-[12px]',
  'text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-surface-3)] hover:text-[var(--text-primary)]',
)}
```

`h-7` = 28px（`Button.tsx:34` 的 `size="sm"` 也是 `h-7`），`rounded-full` = 全圆角，
底色 `--bg-surface-2`。**B 体系内部是自洽的**，所以用户看着「今日剩余」和「用户」是对的；
A 体系是孤儿，所以它一眼就不对。

> 补充观察：`QuotaChip` 虽然走 Tailwind，但它的 `TONES.neutral` 写的是
> `border-[var(--border-strong)]`（`QuotaChip.tsx:18`），而 `UserMenu` 也写
> `--border-strong`（`UserMenu.tsx:85`）。两者**源码令牌相同**，实测描边却不同，
> 原因见 3.3 —— 这是本 bug 里唯一的"静默"部分。

### 3.2 为什么"没人发现"：没有任何共享原语，也没有守卫

- `web/components/ui/` 有 `Button / Badge / Input / Select …`，但**没有**一个
  "header 胶囊控件"原语。`QuotaChip`、`UserMenu` 触发器、`ThemeSelect`
  各自把 `h-7 / rounded-full / surface-2` 手写了一遍，改一处不会带动另外两处。
- `ThemeSelect` 是全站复用最多的控件之一（**11 处渲染点**）：
  `AppShell.tsx:421` · `AdminShell.tsx:157` · `AccountClient.tsx:634` · `AuthShell.tsx:59` ·
  `app/page.tsx:97` · `app/pricing/page.tsx:75` · `app/reports/page.tsx:67` ·
  `app/billing/page.tsx:51` · `app/billing/recharge/page.tsx:67` ·
  `app/billing/result/page.tsx:40` · `app/billing/checkout/[outTradeNo]/page.tsx:66`。
  它旁边**通常**是 `UserMenu`（例如 `AdminShell.tsx:157-158`、`AppShell.tsx:421-422`），
  所以"不齐"是全站可见的。
- 现有测试**不覆盖几何对等**：`web/tests/theme.test.tsx:131-140` 只测
  "控件存在 + 能改主题"，`web/tests/quota-chip.test.tsx` 只测文案与 `--warn` 类，
  `appearance.spec.ts` 里对 `.theme-select` 也只有 `getByRole('combobox', { name: '外观' })`
  的功能断言。**没有任何用例比较这三个控件的高度/圆角/底色。**

### 3.3 附带缺陷：`--border-strong` 的重定向只认表单元素

`globals.css:168-171` 有一条"强边框重定向到 control 色"的规则：

```css
:where(.group):has(> [data-input-field]:not([aria-invalid='true'])),
:where(button, select, textarea, input).border-\[var\(--border-strong\)\] {
  border-color: var(--border-control);
}
```

它把「带 `.border-[var(--border-strong)]` 类名的 **button/select/textarea/input**」
改写成 `--border-control`（深色主题 `#77818b`，可读性更强）。但选择器里**没有 `<a>`**。

于是同样一行 Tailwind 类，落在 `<button>` 和 `<a>` 上会得到两种描边：

```json
// probe-border-token.mjs：同一组 class，分别放在 <button> 与 <a> 上
{
  "asButton": { "border": "rgb(119, 129, 139)" },      // --border-control
  "asAnchor": { "border": "rgba(255, 255, 255, 0.12)" } // --border-strong（弱）
}
```

而 `QuotaChip` **会在这两种标签之间切换**：

```tsx
// web/components/auth/QuotaChip.tsx:61-70
{view.exhausted ? (
  <button type="button" aria-haspopup="dialog" onClick={() => openQuota(null)} {...props}>
) : (
  <Link href="/account" {...props}>
)}
```

**后果**：额度用完时 `QuotaChip` 从 `<a>` 变成 `<button>`，描边会从
`rgba(255,255,255,.12)` 悄悄跳到 `#77818b`。用户看到的是"这个按钮忽然变了个样子"，
而两次的源码类名**一模一样**——这类不会报错、没人会去查的视觉跳变，
正是"样式不统一"投诉的一部分。

> **【评审更正 §3.3｜2026-12-02】机制成立，但触发条件不成立。** 实测（方法见 §8.0）：
>
> - `QuotaChip` 的 tone 是 `exhausted ? 'danger' : low ? 'warn' : 'neutral'`（`QuotaChip.tsx:44`），
>   而 `border-[var(--border-strong)]` **只出现在 `TONES.neutral`**（`QuotaChip.tsx:18`）；
>   `<button>` 那一态（`view.exhausted === true`，`QuotaChip.tsx:62`）必然取 `danger`，
>   描边是 `--danger/40`，**根本不含 `--border-strong`**。两态的源码类名并不相同，
>   所以「额度用尽 → 描边从 `rgba(255,255,255,.12)` 跳到 `#77818b`」这条路径**不可达**。
> - 真实后果比原文写的更常见，只是换了位置：`TONES.neutral` 渲染成 `<a>`（`QuotaChip.tsx:67`），
>   重定向规则不命中 `<a>`，于是**常态下「今日剩余」的描边是 `rgba(255,255,255,.12)`，
>   紧挨着它的「用户」是 `#77818b`** —— 同一排、同一份令牌、**永远**不同（深色主题；
>   浅色主题里 `--border-strong` 与 `--border-control` 同为 `#78857b`，所以只在深色下可见）。
>   实测：`chipAnchor.border = rgba(255,255,255,0.12)` vs `userTrigger.border = rgb(119,129,139)`。
>
> 所以这条规则**该修**（全仓另有 9 处 `<a>` 并列可达点，见 §8.3），但**不要**再描述成
> 「额度耗尽时的跳变」：按那个描述去写回归用例，会写出一条**永不失败的空断言**
> ——报告 §6 的验收判据 5 正是如此。

### 3.4 根因一句话

> header 右侧缺少一个共享的"胶囊控件"原语，`ThemeSelect` 用的是更早期的手写
> `.theme-select` CSS（32px / 6px 圆角 / `surface-1` / 13px），与
> `QuotaChip`、`UserMenu` 的 Tailwind 胶囊（28px / 全圆角 / `surface-2` / 11.5–12px）
> 完全平行；再加上 `--border-strong → --border-control` 的重定向只作用于表单元素，
> 让"同源码不同渲染"变得可能。

---

## 4. 影响面

| 维度 | 影响 |
|---|---|
| **受影响功能** | 仅外观一致性，无功能失效、无 500、无数据问题 |
| **可见页面** | **11 个渲染点的页头**：工作台 `/[symbol]`、后台 `/admin`、账号 `/account`、登录/注册/找回、首页 `/`、`/pricing`、`/reports`、`/billing` 四个子页 |
| **受影响用户** | 全部（游客与登录用户都能看到页头；登录用户额外看到「今日剩余」与「用户」，对比更刺眼） |
| **主题** | 深色与浅色**都**不一致（令牌在 `[data-theme='light']` 里成对改写，`globals.css:75-105`），不是只在某一个主题下露馅 |
| **响应式** | ≤639px 时 `.theme-select` 被压成 32×32 图标态（`globals.css:201-205`），与 28px 的 pill 依旧不同高 |
| **附带** | 3.3 的 `<a>/<button>` 描边跳变只影响 `QuotaChip`，触发条件是"额度用尽"——低频但状态相关，用户会以为是 bug |
| **不受影响** | 无障碍（`aria-label`、键盘、`focus-within` 环都在）；SSR（纯 CSS，无 hydration 差异）；首屏体积（`.theme-select` 是静态 CSS，改动不增 chunk） |

**为什么值得修**：页头是每个页面的第一屏。同一排控件四种身高/圆角，读者第一反应是
"这个产品没打磨过"，它会稀释掉底下那些真正做得很细的部分（接地三态、证据角标、
A 股涨跌色口径）。成本极低（纯 CSS 令牌对齐），收益是**全站一次性**的。

---

## 5. 候选修复

### 方案 A —— 抽一个共享 `HeaderChip` 原语，三个控件全部迁移

在 `web/components/ui/` 新增 `HeaderChip`（`h-7 / rounded-full / surface-2 /
border-control / text-[11.5px] font-medium`），`QuotaChip`、`UserMenu` 触发器、
`ThemeSelect` 的外壳全部改用它；`.theme-select` 从 `globals.css` 退役。

### 方案 B（推荐）—— 只把 `.theme-select` 对齐到 pill 令牌，并修掉描边重定向

`globals.css` 里把 `.theme-select` 的四个值改成与 pill 同一套；
`QuotaChip.tsx:18` 的 `--border-strong` 显式改为 `--border-control`。

### 方案 C —— 只改 `.theme-select`，不动描边重定向

最小改动，只解决用户直接抱怨的那一个控件。

### 对比表

| 维度 | A：抽原语并全量迁移 | **B：对齐令牌（推荐）** | C：只改 `.theme-select` |
|---|---|---|---|
| 改动文件 | 新增 1 + 改 4（`ui/HeaderChip.tsx`、`ThemeSelect.tsx`、`QuotaChip.tsx`、`UserMenu.tsx`、`globals.css`） | 改 2（`globals.css`、`QuotaChip.tsx`） | 改 1（`globals.css`） |
| 改动行数 | ≈ 120 | ≈ 30 | ≈ 15 |
| 侵入性 | 高：`QuotaChip` 的告警三态（`TONES`）、`UserMenu` 的头像槽位都要重新适配原语 API | **低**：只改声明值，不改结构、不改 DOM | 最低 |
| 风险 | 中高：`QuotaChip` 有 4 个消费方（`GenerateButton`、`AccountClient`、`PlanBadge`、`Providers`），且 `quota-chip.test.tsx` 断言 `className` 含 `--warn` | **低**：`quota-chip.test.tsx:26-30` 断的是 `--warn/--danger`，与 `--border-*` 无关；`appearance.spec.ts` 只用 `getByRole` 功能断言 | 低，但**留下 3.3 的跳变** |
| 一次到位程度 | 最高：以后新控件天然一致 | 高：这一排立刻一致 | 中：只治了症状的一半 |
| 工作量 | 半天 + 回归 3 个测试文件 | **约 1 小时** | 约 20 分钟 |
| 回退成本 | 高（要还原 4 个文件） | 低（两个 diff hunk） | 最低 |

---

## 6. 推荐修复

**推荐方案 B**，理由：

1. **用户抱怨的正是"这一排不齐"**，而不是"缺少一个组件库原语"。B 用 ≈30 行
   把这一排的几何与配色一次对齐，收益/成本比最高；A 的额外收益（未来复用）
   在当前只有一个 header 行的前提下属于提前抽象。
2. **B 顺手修掉了 3.3 的静默跳变**。这个跳变 C 修不到，而它恰恰是"同源码
   不同渲染"的根源——不修它，下次谁再往 header 加一个 `<a>` 胶囊，同样的问题会
   以另一种形状回来。
3. **测试风险可控**：现有护栏断的是功能（`getByRole('combobox', { name: '外观' })`）
   与语气类（`--warn` / `--danger`），B 两者都不碰。

### 落地要点（供实施节点参考，本节点不写修复代码）

**① `web/app/globals.css:179-199` —— 把 `.theme-select` 对齐到 pill 令牌**

| 属性 | 现值 | 改为 | 依据 |
|---|---|---|---|
| `min-height` | `32px` | `28px` | `h-7`（`Button.tsx:34`） |
| `border-radius` | `var(--radius-sm)`（6px） | `999px` | `rounded-full`（`QuotaChip.tsx:46`） |
| `background` | `var(--bg-surface-1)` | `var(--bg-surface-2)` | `QuotaChip.tsx:18` 的 `TONES.neutral` |
| `border` | `1px solid var(--border-control)` | 保持 | 已是 pill 的有效值（见 3.3） |
| `font-size` | 未声明（继承 13px） | 在 `.theme-select` 上显式 `11.5px` | 与 `QuotaChip` 同档；同时消除 §3.1 的"一个控件两个字号的" |
| `font-weight` | 未声明（400） | `500` | `font-medium`（`QuotaChip.tsx:46`） |
| 水平内距 | `svg { margin-inline: 7px 0 }` + `select { padding: 0 4px }` | 收敛为 `padding-inline: 10px`，图标间距 `6px` | `px-2.5` + `gap-1.5` |
| `color` | `var(--text-secondary)` | 保持 | 三处一致 |

同时把 `@media (max-width: 639px)`（`globals.css:201-205`）里的 `32px / 32px`
改成 `28px / 28px`，否则窄屏又回到不一致。

> **【评审更正 §6①｜2026-12-02】这张表的值本身对，但作为实施指令它漏了四件事，照做会得到"没修好"或"修出新的不一致"。** 全部实测，方法见 §8.0：
>
> | 属性 | 现值 | 改为 | 备注 |
> |---|---|---|---|
> | `min-height` | `32px` | **`28px`（继续用 `min-height`，不要换成 `height`）** | ⚠️ 见下方 ①-1 |
> | 窄屏 `height` | `32px` | `28px` + **`padding-inline: 0`** | ⚠️ 见下方 ①-2 |
> | `:hover` 底色 | `var(--bg-hover)`（近透明） | **`var(--bg-surface-3)`** | ⚠️ 见下方 ①-3，原表缺这一行 |
> | 键盘聚焦的圆角 | `:focus-visible` 压成 `6px` | 需新增一条**无层**规则 | ⚠️ 见下方 ①-4 |
>
> **①-1 不要用 `height: 28px` 换掉 `min-height`。** `globals.css:185` 的 `min-height: 32px`
> 若仍在，任何 `height: 28px` 都会被它顶回 32。实测（同一份真实 CSS）：
> `min-height:28px` → `labelH 28 / selectH 26`；`height:28px` → **`labelH 32 / selectH 30`**。
> 窄屏那条 `globals.css:202` 恰好写的是 `height: 32px`——把它改成 `height: 28px`
> **不会**变矮，因为基础规则的 `min-height:32px` 仍然在管着。要么窄屏同时写
> `min-height: 28px`，要么基础规则必须落到 28。
>
> **①-2 窄屏必须把水平内距复位。** 宽屏新加的 `padding-inline: 10px` 会和
> `globals.css:202` 的 `width: 28px` 打架：两个 10px 内距 + 15px 宽的图标塞进 28px 盒，
> flex 会把 SVG 压扁。实测图标从 `15px` 变 **`6px`**（`svgW: 6`）——肉眼是一个被压成竖条的图标。
> 补上 `padding-inline: 0` 后回到 `28×28 / svg 15×15`。
>
> **①-3 `:hover` 也要对齐，表里没有这一行。** `.theme-select:hover { background: var(--bg-hover) }`
> （`globals.css:191`）是"在画布上加 3.5% 白"，而 pill 的 hover 是换成 `--bg-surface-3`。
> 实测 hover 态：外观 = `rgba(255,255,255,0.035)`，用户 = `rgb(30,32,37)`。
> 只改静止态的话，**鼠标一放上去这一排就又不一样了**。
>
> **①-4 聚焦态会被这次修复从"一致"变成"不一致"。** `globals.css:156-161` 有一条无层的
> `:focus-visible { border-radius: var(--radius-sm) }`，它命中被聚焦的元素本身：
>
> | | 今天 | 只改 `.theme-select` 静止态之后 |
> |---|---|---|
> | `QuotaChip`（`<a>`）键盘聚焦 | `6px` | `6px` |
> | `UserMenu` 触发器（`<button>`） | `6px` | `6px` |
> | `.theme-select`（焦点落在内部 `<select>`，`<label>` 不受影响） | `6px` | **`999px`** |
>
> 也就是说：今天三者在聚焦态**恰好都是圆角矩形**，改完变成"一个胶囊、两个圆角矩形"。
> 补救必须写成**无层**规则：`:where(a, button).rounded-full:focus-visible { border-radius: 9999px }`
> 放进 `globals.css`。**不能**用 Tailwind 的 `focus-visible:rounded-full`——它落在
> `@layer utilities` 里，会被上面那条无层 `:focus-visible` 压掉（实测仍为 `6px`）。

**② `web/components/auth/QuotaChip.tsx:18` —— 让描边不再取决于标签类型**

`TONES.neutral` 的 `border-[var(--border-strong)]` 改为 `border-[var(--border-control)]`。
这样 `<a>` 与 `<button>` 两态渲染一致，`globals.css:168-171` 那条重定向对
这个控件也就变成了无害的重复。

> **【评审更正 §6②｜2026-12-02】结论保留，理由要换。** 原句写的收益（"`<a>`/`<button>` 两态
> 渲染一致"）不存在——正如 §3.3 的更正要说明的，`<button>` 那一态取的是 `danger`，
> 本来就不含 `--border-strong`。这条修复真正修的是**现在这一刻的常态不一致**：
> `--border-strong` 落在 `<a>` 上不会走重定向，所以「今日剩余」是 `rgba(255,255,255,.12)`，
> 紧邻的「用户」是 `#77818b`（深色主题）。
>
> **顺带提醒影响面**：`--border-control` 在浅色主题里与 `--border-strong` 同为 `#78857b`
> （`globals.css:84-85`），所以这条差异**只在深色主题可见**。浅色主题下不要指望能复现出
> 图上的差别——这也意味着回归用例必须**显式声明 `data-theme="dark"`**，否则在浅色主题的
> 机器上它永远绿。
>
> **不建议顺手把 `a` 加进 `globals.css:169` 的选择器。** 全仓有 **9 处**`<a>`/`<Link>`
> 带着 `border-[var(--border-strong)]`（`error.tsx:36`、`WorkflowGuard.tsx:27`、
> `AccountClient.tsx:288`、`BillingResultClient.tsx:132`、`CheckoutClient.tsx:310`、
> `OrderTable.tsx:121`、`PricingClient.tsx:111`、`SourceDrawer.tsx:99`、
> `DefaultWorkflowCard.tsx:40`），其中 `PricingClient.tsx:111` 是**卡片**不是按钮。
> 加一个 `a` 会把这 9 处的描边一起改深，属于"为了修一排按钮而重刷全站边框"，
> 不在本次 bug 的范围内。**在 `QuotaChip` 上就地改令牌，影响面是 1 个控件。**

**③ 补一条能稳定复现的回归测试**（`CLAUDE.md` §七「修 bug 必须先写一个能稳定复现该 bug 的测试用例」）

- 单测层（jsdom 不解析 Tailwind，所以断**令牌**而不是几何）：
  新增 `web/tests/header-chips.test.tsx`，断言三个控件的 `className` /
  外层类名都含同一个高度令牌（`h-7`）与圆角令牌（`rounded-full`）。
- e2e 层（真几何，放进已有的 `web/tests/e2e/appearance.spec.ts`）：
  取 `.theme-select`、`[data-testid="quota-chip"]`、`[data-testid="user-menu-trigger"]`
  的 `getBoundingClientRect().height`，断言三者相等；并断言三者的
  `getComputedStyle().borderTopLeftRadius` 相等。
  这条正是现在**缺失**的守卫——本 bug 能在 11 个页面上长期存在，就是因为没人量过。

> **【评审更正 §6③｜2026-12-02】这条测试设计有两个坑，照抄会得到"看起来在守、其实守不住"的用例。**
>
> **坑 1：`/pricing` 上没有 `QuotaChip`。** 报告的验收判据 1 说"在 /pricing（已登录）上，三个控件的
> offsetHeight 相等"，但 `web/app/pricing/page.tsx:75-76` 只渲染 `<ThemeSelect />` 和 `<UserMenu />`，
> **没有 `QuotaChip`**。11 个渲染点里只有 **2 个**三者同在：`AppShell.tsx:420-422`（工作台 `/[symbol]`）
> 与 `AccountClient.tsx:633-635`（`/account`）。其余 9 个只有「外观 + 用户」，游客态下
> `UserMenu` 还会换成 `登录 / 注册` 两个按钮。**e2e 必须跑 `/[symbol]` 或 `/account`**，
> 否则 `getByTestId('quota-chip')` 直接超时，或者断言退化成"只有两个控件"。
>
> **坑 2：`rounded-[var(--radius-sm)]` 与 `rounded-full` 对 jsdom 都不可见。**
> `web/vitest.config.ts` 设了 `css: false`，单测里 `getComputedStyle` 拿不到 Tailwind 的效果，
> 所以单测**只能断类名**（报告这点说对了）。但断类名有一个更省事、更难写错的做法：
> 直接断 **`ThemeSelect` 的 `<label>` 与 `QuotaChip` 的根元素含同一组令牌字符串**，
> 并且**断 `globals.css` 不再是视觉规格的真源**——即断言源码文本里 `.theme-select` 块中
> **不再出现** `min-height: 32px` / `border-radius: var(--radius-sm)` / `var(--bg-surface-1)`。
> 这一条用 `readFileSync` 读 CSS 比渲染组件更稳，也不受 CSS 解析器缺席的影响。
>
> **推荐的两层守卫（替换原 §6③）：**
>
> ```ts
> // web/tests/header-chips.test.tsx —— 令牌层（jsdom，无 CSS）
> // 1) globals.css 的 .theme-select 只剩行为声明，视觉规格不在那里了
> const css = readFileSync('app/globals.css', 'utf8');
> const block = css.slice(css.indexOf('.theme-select {'), css.indexOf('}', css.indexOf('.theme-select {')));
> expect(block).not.toMatch(/min-height:\s*32px|border-radius:\s*var\(--radius-sm\)|--bg-surface-1/);
> // 2) 三个控件的根元素带同一组令牌
> //    ThemeSelect 的 label / QuotaChip 的 a|button / UserMenu 的 button
> ```
>
> ```ts
> // web/tests/e2e/appearance.spec.ts —— 几何层（真浏览器）
> // 跑 /CN:600519.SH（三个都在），并且**显式切到深色**：
> // 浅色主题下 --border-strong 与 --border-control 同值，描边那条断言会假绿。
> await appearance(page).selectOption('dark');
> const m = await page.evaluate(() => {
>   const pick = (s: string) => document.querySelector<HTMLElement>(s)!;
>   const read = (el: HTMLElement) => {
>     const cs = getComputedStyle(el);
>     return { h: el.getBoundingClientRect().height,
>              radius: cs.borderTopLeftRadius,
>              bg: cs.backgroundColor,
>              border: cs.borderTopColor };
>   };
>   return { theme: read(pick('.theme-select')),
>            quota: read(pick('[data-testid="quota-chip"]')),
>            user:  read(pick('[data-testid="user-menu-trigger"]')) };
> });
> expect(m.theme.h).toBe(28);
> expect(m.quota.h).toBe(28);
> expect(m.user.h).toBe(28);
> expect(m.theme.bg).toBe(m.quota.bg);
> expect(m.theme.border).toBe(m.user.border);   // ← 这条今天会红，修复后转绿
> expect(new Set([m.theme.radius, m.quota.radius, m.user.radius]).size).toBe(1);
> ```
>
> **额外的两条必须补**（原报告没有，但缺了它们这次修复会带进新问题）：
> - 聚焦态：`Tab` 到三个控件上，圆角集合仍然是同一个值（守 §6①-4 那条无层规则）。
> - hover 态：`hover` 三个控件，底色相等（守 §6①-3）。

### 验收判据

```text
1. 在 /CN:600519.SH（已登录、深色主题）上，三个控件的 offsetHeight 相等（均 28）
   ⚠️ 原判据写的是 /pricing，那页没有 QuotaChip（pricing/page.tsx:75-76），无法验证
2. 三个控件的 borderTopLeftRadius 相等（同为 9999px 解析值）
   ⚠️ 原文"均 >= 14px 或同为 9999px"在 28px 高的盒子上会把 14px 也放过，
      而 14px 正是"6px 圆角"与"全圆角"的中间态——改成唯一值断言
3. 三个控件的 backgroundColor 相等（--bg-surface-2 = #17181c）
4. ≤639px 视口下 .theme-select 为 28×28，且图标仍是 15×15（不被内距压扁）
5. 深色主题下三个控件的 borderTopColor 相等（= --border-control #77818b）
   ⚠️ 原文"额度耗尽前后不变"是不可达路径：<button> 那一态用 danger 类，
      不含 border-strong，这条断言永远不会失败。改为断言「今日剩余(<a>) 与 用户(<button>)
      此刻就相等」——这条今天红、修复后绿
6. 键盘聚焦三个控件后，三者圆角仍相等（守 :focus-visible 的圆角塌陷）
7. hover 三个控件后，三者底色仍相等（守 :hover 的 --bg-hover vs --bg-surface-3）
8. npm run test:web 全绿；pytest --collect-only 数量不低于改动前
```

---

## 7. 取证物清单

| 文件 | 作用 |
|---|---|
| `probes/_playwright.mjs` | 共享加载器：从脚本所在目录逐级上溯找 `web/node_modules/playwright-core`，再从绝对路径动态 `import`。这样脚本可以放在任意深度而不失效（见文末「脚本可移植性」） |
| `probes/probe-header-buttons.mjs` | 量真页面 `.theme-select` 的盒模型与全部计算样式，并导出同排邻居做对照 |
| `probes/probe-borders.mjs` | 逐个导出 header 内 `button / select / .theme-select` 的边框、底色、圆角、字号，用于证明"一个控件两个字号的" |
| `probes/probe-border-token.mjs` | 把**同一组 class** 分别贴到 `<button>` 与 `<a>`，证明 `globals.css:168-171` 的重定向漏掉了 `<a>` |
| `probes/shot-header.mjs` | 截 header 顶部带（`header-current.png`） |
| `probes/shot-repro.mjs` | 截最小复现页并打印三个控件的几何（`repro/repro-current.png`） |
| `repro/header-buttons.html` | 零依赖最小复现：单文件，令牌值与两边规则逐字抄自源码 |
| `header-current.png` | 真页面 header 截图（`/pricing`，1440×900，深色） |

### 脚本可移植性（为什么有 `_playwright.mjs`）

五个探针脚本一开始写在 `.run/`（gitignore 的本地临时目录）里，用的是

```js
import { chromium } from '../web/node_modules/playwright-core/index.mjs';
```

搬进 `docs/diagnoses/.../probes/` 后这条**必然断**：ESM 的相对 `import` 是相对
**脚本自身 URL** 解析的，不是相对 `process.cwd()`。从 `docs/diagnoses/<slug>/probes/`
出发，`../web/...` 指向 `docs/diagnoses/<slug>/web/`，那里没有 `node_modules`。
（表现是 `ERR_MODULE_NOT_FOUND`，而**不是**一个能自查的路径错误。）

所以改成 `_playwright.mjs` 里逐级上溯找 `web/node_modules/playwright-core`，
再用 `pathToFileURL` 从绝对路径动态 `import`。这样脚本放任何深度都能跑，
文档里给出的命令也就是**真的可以直接粘贴执行**的（已从仓库根目录逐条实跑验证）。

> 复现环境备忘：本机 shell 里 `NODE_ENV=production`，直接 `npm run dev` 会让
> `next dev` 以 `EvalError: Code generation from strings disallowed` +
> `Module parse failed: Unexpected character '@'`（`@import 'tailwindcss'`）崩在
> middleware 上并全站 500。复现前必须 `set NODE_ENV=development`。
> 这是**环境坑**，与本次 bug 无关。另外 `.run/` 在 `.gitignore:39`，所以临时脚本
> 不随仓库分发 —— 取证脚本必须放在 `docs/` 下才有意义。

---

## 8. 评审取证（2026-12-02）

### 8.0 方法（可原样复现，不依赖一次性脚本）

本节点只允许改 `analysis.md`，所以评审用的临时脚本**不进仓库**（写在 `.gitignore:39` 的
`.run/` 下，用完删除）。方法本身可在 10 分钟内重建：

1. **用已编译产物当级联环境。** `web/.next/static/css/app/layout.css`（mtime
   `2026-12-02T04:01:56Z`，晚于 `globals.css` 的 `2026-12-01T17:06:34Z`，故与源码一致）
   包含 Tailwind v4 全部 utilities **与** `globals.css` 的无层规则，比手抄一份小复现页可靠：
   `docs/diagnoses/.../repro/header-buttons.html` 里那几个类名是**反解**出来的，一旦
   源码改了它不会跟着变，而这份 CSS 会。
2. **把三个控件的真实类名逐字贴上去**（`ThemeSelect` 的 `<label>` / `QuotaChip.tsx:45-50`
   + `TONES.neutral` 且标签为 `<a>` / `UserMenu.tsx:84-87` 的 `<button>`），
   放在同一条 `display:flex; align-items:center; gap:8px` 的行里。
3. 用仓库里已有的 `web/node_modules/playwright-core`（chromium 已装）量
   `getComputedStyle` 与 `getBoundingClientRect`。**每次量 hover / 聚焦都要等满
   `--dur-fast`（120ms）**——第一版探针就是在 `transition-colors` 进行中读数，
   量到的是起始色，差点把"hover 不一致"误判成"一致"。
4. 本文所有数字来自同一轮运行：深色主题、1440×900、`data-theme="dark"`。

> 三个反复踩到的陷阱，记下来免得下一个人重犯：
> - **`file://` 下 `document.styleSheets[i].cssRules` 对 `<link>` 抛 `SecurityError`**，
>   看起来"删除规则成功"其实是空操作（返回空数组）。要改规则必须用 `--allow-file-access-from-files`
>   或改走 http。
> - **内联样式压过一切**，包括"层"实验。做级联对照时目标元素绝不能带 `style=`。
> - **`addStyleTag` 注入的规则与 `<link>` 同源同层，靠书写顺序取胜**；
>   Tailwind utilities 在 `@layer utilities` 里，而无层规则**永远**赢它（与顺序无关）。

### 8.1 已证实：报告这部分站得住

| 报告中的断言 | 实测 | 结论 |
|---|---|---|
| `.theme-select` = 32px / 6px / `surface-1` / 13px / 400 | `h 32`、`radius 6px`、`bg rgb(18,19,22)`=`#121316`、`font 13px/400` | ✅ 完全一致 |
| 同一控件里两个字号（label 13px vs select 12px） | label `13px`、inner `select 12px` | ✅ |
| `QuotaChip` = 28px / 全圆角 / `surface-2` / 11.5px / 500 | `h 28`、`radius 3.35544e+07px`、`bg rgb(23,24,28)`、`11.5px/500` | ✅ |
| `UserMenu` 触发器 = 28px / 全圆角 / 12px | `h 28`、全圆角、`12px/400` | ✅ |
| 32px 在 28px 一排里上下各溢出 2px | (32−28)/2 = 2 | ✅ |
| 11 处渲染点 | 逐点核对为 11 处 | ✅ |
| ≤639px 压成 32×32 图标态 | 480px 视口实测 `32×32` | ✅ |
| 深/浅两个主题都不一致（几何） | 两主题高度/圆角同样不同 | ✅ |
| §3.1 补注：QuotaChip 与 UserMenu **源码令牌相同、实测描边却不同** | 见 §8.2-1 | ✅ **观察正确，但归因错了** |
| §6 B 方案"改 `globals.css` 而不加 Tailwind 类" | 见 §8.4 的级联层证据 | ✅ **方向正确且是唯一可行方向** |

### 8.2 需更正：四处证据链断裂

**1）§3.3 的触发条件不可达（观察对、故事错）。**

`QuotaChip.tsx:44` 的 tone 是三选一：`exhausted → danger`、`low → warn`、否则 `neutral`；
`border-[var(--border-strong)]` 只存在于 `TONES.neutral`（`:18`）。而 `<a>`→`<button>`
的切换条件正是 `view.exhausted`（`:62`）——那一刻 tone 必然是 `danger`，
用的是 `border-[var(--danger)]/40`，**根本不含 `--border-strong`**。
`quota-chip.test.tsx:41-46` 也印证了这一点（`remaining: 0` → `tagName === 'BUTTON'` 且
`className` 含 `--danger`）。所以"额度耗尽 → 描边跳到 `#77818b`"这条路径**不存在**。

真实情况是**常态就不同**，而且是报告自己在 §3.1 补注里已经量到的那件事：

| 控件 | 标签 | `borderTopColor`（深色） |
|---|---|---|
| `QuotaChip` neutral（「今日剩余」） | `<a>` | `rgba(255,255,255,0.12)` ← `--border-strong`，未走重定向 |
| `UserMenu` 触发器（「用户」） | `<button>` | `rgb(119,129,139)` ← `--border-control`，走了重定向 |

两者**源码令牌相同**，标签不同，所以**每一屏都不一样**，不需要等额度耗尽。
浅色主题下 `--border-strong` 与 `--border-control` 同为 `#78857b`（`globals.css:84-85`），
实测两者描边均为 `rgb(120,133,123)`，**所以这条只在深色主题可见**。

**2）验收判据 1 选错了页面：`/pricing` 上根本没有 `QuotaChip`。**

`web/app/pricing/page.tsx:75-76` 只有 `<ThemeSelect />` 与 `<UserMenu />`。
11 个渲染点里三者同排的只有 **2 处**：`AppShell.tsx:420-422`（工作台 `/[symbol]`，
这正是报告 §2.2 实际跑的那页）与 `AccountClient.tsx:633-635`（`/account`）。
照判据 1 去 `/pricing` 上找 `quota-chip` 只会超时。

**3）验收判据 5 是永不失败的空断言。** 由 §8.2-1：`<button>` 那一态不含 `--border-strong`，
"额度耗尽前后 `borderTopColor` 不变"**必然**成立（因为前后是两个不同的令牌族），
这条断言写出来永远是绿的，守不住任何东西。真正该断的是判据 5′：**深色主题下
「今日剩余」(`<a>`) 与「用户」(`<button>`) 此刻就相等**——这条今天红、修复后绿。

**4）判据 2 的容差把 bug 本身放过了。** "> = 14px，或同为 9999px"在 28px 高的盒子上
会把 `14px` 判为通过，而 `14px` 恰好是"6px 小圆角"与"全圆角"之间的任意中间态。
应改为**唯一值断言**（`new Set([...]).size === 1`）。

### 8.3 报告漏掉的回归风险：**修复会在游客态造出新的不一致**

这条是本节点最重要的发现。

`UserMenu` 的游客分支（`UserMenu.tsx:176-190`）不是胶囊，而是两个 **28px 高、6px 圆角**
的按钮：

```tsx
// signIn  : h-7 rounded-[var(--radius-sm)] px-2.5 text-[12px] font-medium
// signUp  : h-7 rounded-[var(--radius-sm)] border border-[var(--accent)]/30 ...
```

实测：两者都是 `h 28 / radius 6px / 12px`。

而 `ThemeSelect` **今天**就是 `6px` 圆角。也就是说**游客态这一排今天是"一致"的**
（`ThemeSelect` 6px + 登录 6px + 注册 6px，旁边只有 `RunStatusBadge` 是胶囊）。
报告"只把 `.theme-select` 改成胶囊"的 B 方案，会让游客态变成
**`ThemeSelect` 胶囊 + 登录/注册 6px 圆角**——把一处不一致换成另一处。

影响面不小：游客态覆盖 `/`、`/pricing`、`/reports`、`/billing/*` 这 5 个公开页
（`/login` / `/register` / `/recover` 走 `AuthShell`，只有 `ThemeSelect`，无对照物）。
**用户投诉的是登录态**（他说的"用户"按钮只在登录后出现），
但修复不能以游客态倒退为代价。

### 8.4 为什么必须是 B（改 `globals.css`），而不能是 A 的"加 Tailwind 类"

这一条给了 B 方案一个比"收益/成本比"更硬的理由——**A 的机械做法会静默失效**。

`globals.css` 的 `.theme-select { … }` 是**无层**（unlayered）作者样式，
Tailwind v4 的 `h-7 / rounded-full / bg-[…]` 全部在 `@layer utilities` 里。
CSS 级联层的规则是**无层作者样式优先于任何层**，与书写顺序无关。实测：

| 实验 | 结果 | 含义 |
|---|---|---|
| 无层写 `3px`、层内**后**写 `7px` | 计算值 **`3px`** | 无层赢，与顺序无关 |
| 层内写 `3px`、无层**后**写 `7px` | 计算值 **`7px`** | 无层赢 |
| 给 `<label>` 保留 `theme-select` 类**并**加上 pill 的全部 Tailwind 类 | `h 32 / radius 6px / bg #121316` | **CSS 按住不动，只有 font 变成 11.5/500** |
| 去掉 `theme-select` 类、只留 Tailwind 类 | `h 28 / 全圆角 / bg #17181c` | 类名生效 |

结论：**只要 `.theme-select` 里还留着 `min-height/border-radius/background`，往
`ThemeSelect.tsx` 上加任何 Tailwind 类都不会改变静止态外观**（表现是"改了代码没反应"，
比报错更难查）。所以修复必须落在 `globals.css` 的声明值上——报告选 B 是对的，
但理由应写成"这是级联层的硬约束"，而不是"怕提前抽象"。

### 8.5 §6① 的四个实施缺口（数值见 §6 的更正块，这里只放证据）

| 缺口 | 实测证据 |
|---|---|
| `height: 28px` 顶不过原有的 `min-height: 32px` | 只写 `height:28px` → `labelH 32`；改 `min-height:28px` → `labelH 28` |
| 窄屏只改 `@media` 里的 `32px→28px` 不够高 | 480px 视口：`w 28 / h 32`（`min-height:32px` 仍在管高度） |
| 宽屏新加的 `padding-inline:10px` 会压扁窄屏图标 | SVG 从 `15×15` → **`6×15`**（被 flex 压缩） |
| `:hover` 三方各走一套 | 外观 `rgba(255,255,255,0.035)`(=`--bg-hover`)、用户 `rgb(30,32,37)`(=`--bg-surface-3`)、今日剩余 `bg` 不变只加 `brightness(1.1)` |
| 聚焦态会被这次修复**反向破坏** | 今天三者聚焦均 `6px`；只改静止态后 → 外观 `999px`、另两个仍 `6px` |
| 聚焦补救只能用无层规则 | Tailwind `focus-visible:rounded-full`：仍 `6px`；无层 `:where(a,button).rounded-full:focus-visible{border-radius:9999px}`：`9999px` ✅ |

---

## 评审结论

### 最终推荐修复：方案 B″（4 个文件，约 40 行）

推荐 B 的**骨架**（改 `globals.css` 的声明值，而不是往组件上加 Tailwind 类），
但必须补上三处原方案遗漏、否则"修好一处、坏掉一处"的内容。命名为 B″ 以示区别。

**① `web/app/globals.css:179-205` —— `.theme-select` 对齐 pill 令牌**

```css
.theme-select {
  position: relative;
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  min-height: 28px;                              /* 保留 min-height，别换成 height */
  padding-inline: 10px;                          /* px-2.5 */
  border: 1px solid var(--border-control);
  border-radius: 999px;                          /* rounded-full */
  background: var(--bg-surface-2);
  color: var(--text-secondary);
  font-size: 11.5px;                             /* 与 QuotaChip 同档 */
  font-weight: 500;                              /* font-medium */
}
.theme-select:hover { background: var(--bg-surface-3); }   /* 不再是 --bg-hover */
.theme-select svg { pointer-events: none; margin-inline: 0 6px; }   /* gap-1.5 */
.theme-select select {
  align-self: stretch;
  cursor: pointer;
  background: transparent;
  padding: 0;
  font-size: inherit;                            /* 消灭"一个控件两个字号" */
  font-weight: inherit;
}
@media (max-width: 639px) {
  .theme-select {
    width: 28px; height: 28px; min-height: 28px;
    padding-inline: 0;                            /* 必须复位，否则图标被压成 6px 宽 */
  }
  .theme-select svg { margin: 0; }
  .theme-select select { position: absolute; inset: 0; width: 100%; opacity: 0; }
}
```

**② `web/app/globals.css`（`:157-161` 之后）—— 补一条**无层**聚焦规则**

```css
/* 胶囊控件聚焦时保持胶囊：上面的 :focus-visible 会把圆角压成 --radius-sm */
:where(a, button).rounded-full:focus-visible { border-radius: 9999px; }
```

**③ `web/components/auth/QuotaChip.tsx:18` —— 就地修掉常态描边不一致**

`TONES.neutral` 的 `border-[var(--border-strong)]` → `border-[var(--border-control)]`。

**④ `web/components/auth/UserMenu.tsx:179,187` —— 游客态跟上胶囊**

两个游客按钮的 `rounded-[var(--radius-sm)]` → `rounded-full`。
（高度本来就是 `h-7`，无需改。）

**⑤ 测试**：按 §6③ 的更正块落地（令牌层 + 几何层 + 聚焦 + hover）。

### 为什么是这一版，而不是别的

1. **它修的是真实存在的那条差异。** 报告把"不齐"归结为 32 vs 28 / 6px vs 全圆角
   —— 这部分对；但它给出的第二条因果（额度耗尽时描边跳变）不可达。
   而**真正每天都在发生**的是 `QuotaChip` 的 `<a>` 拿到 `--border-strong`、
   相邻 `<button>` 拿到 `--border-control`（§8.2-1）。③ 是 1 行、1 个控件、零结构改动，
   就能消掉它——这是全案性价比最高的一处。

2. **它没有制造新的不一致。** ④ 是原方案（A/B/C 三个都没有）遗漏的必要项：
   `ThemeSelect` 变胶囊后，游客态的「登录/注册」是仅剩的 6px 圆角（§8.3）。
   不加 ④，公开页会把"一处不齐"变成"另一处不齐"。

3. **它是唯一机械可行的路径。** A 的"给组件加 Tailwind 类"在 `.theme-select`
   的无层声明面前**静默失效**（§8.4 的实测表格）。要么改 CSS，要么先把
   `.theme-select` 的视觉声明删空——后者等于先做一遍 B。B″ 直接选前者。

4. **范围是 4 个文件、约 40 行，仍远小于 A（≈120 行 + 3 个测试文件）。**
   不抽 `HeaderChip` 原语：当前只有一条 header 行，`QuotaChip` 的告警三态
   （`TONES`）与 `UserMenu` 的头像槽位都要为原语重建 API，而收益要等下一个 header
   控件才兑现——这是提前抽象。

5. **不动 `globals.css:169` 的选择器去加 `a`。** 那会连带改掉全仓 9 处
   `<a>`/`<Link>` 的描边（其中 `PricingClient.tsx:111` 是卡片），属于借修按钮之名
   重刷全站边框。① 只碰 `.theme-select`，③ 只碰 `QuotaChip`，影响面各自可控。

### 残留风险（交给实施节点）

- **浅色主题没有视觉证据。** `--border-strong` 与 `--border-control` 在浅色下同值，
  ③ 的收益只体现在深色。e2e 若不断言 `data-theme="dark"`，会在浅色机器上假绿（§8.2-1）。
- **`.theme-select option` 的底色**（`globals.css:200`）仍是 `--bg-surface-1`，
  与新的 `--bg-surface-2` 控件底色不齐。原生下拉面板的着色在各平台差异大，
  本次不动，但它是同一个"两套令牌"根因的下一个落点。
- **`AuthShell`（`/login` 等）只有 `ThemeSelect`**，没有同排 pill 可对照，
  几何判据在那 3 个页面上测不出东西——不要把那 3 页写进几何断言。
- 本节点只审不修。以上 ①-⑤ 的具体代码由下一个节点落地，**落地后按 §6 的验收判据 1-8 复核**，
  其中判据 5、6、7 是新增的，必须一起进 CI，否则这次的修复会在下一次改动里悄悄退回去。

---

## 实施过程发现的方案缺陷

实施节点（2026-12-02）按评审结论的 B″ 落地时，实测发现两处**推荐值/判据本身不成立**。
两处都已按实测更正后实施，e2e 几何断言随之转绿。记在这里，因为 §6 的验收判据 2
与判据 7 照原样写会**永远红**——那不是代码没修好，是判据自己不可满足。

### 缺陷 1：`border-radius: 999px` 与 `rounded-full` 不同源（判据 2 永不通过）

评审 §6① 给的 `.theme-select` 值是 `border-radius: 999px`，理由是「`rounded-full`
的语义就是全圆角」。视觉上确实等价，但 **`getComputedStyle` 读出的计算值不是同一个数**：

```json
// 实测（web/node_modules/playwright-core，chromium，1440×900）
[
  { "decl": "border-radius: 999px",        "computed": "999px" },
  { "decl": "border-radius: 9999px",       "computed": "9999px" },
  { "decl": "border-radius: 2147483647px", "computed": "3.35544e+07px" }
]
```

Tailwind v4 把 `rounded-full` 编译成 `.rounded-full{border-radius:2147483647px}`
（`web/.next/static/css/app/layout.css`，逐字如此）。所以：

| 控件 | 声明 | 计算值 |
|---|---|---|
| `QuotaChip`（`rounded-full`） | `2147483647px` | `3.35544e+07px` |
| `UserMenu` 触发器（`rounded-full`） | `2147483647px` | `3.35544e+07px` |
| `.theme-select`（按原推荐值） | `999px` | **`999px`** |

判据 2 写的是「三者的 `borderTopLeftRadius` 相等（= 唯一值）」。三元组于是永远是
`{999px, 3.35544e+07px}` → `size === 2`，**这条断言在正确修复之后依然红**。
第一次跑 e2e 打到的就是它：

```text
Expected: 1
Received: 2
> 228 |   expect(new Set([theme.radius, quota.radius, user.radius]).size).toBe(1);
```

评审 §6①-4 那条无层聚焦规则同样中招——它写的是 `border-radius: 9999px`，
计算结果就是字面 `9999px`，成为第三个不同的值。

**实施采用的更正**：`.theme-select` 与无层聚焦规则都改用 **`2147483647px`**，
即与 `rounded-full` 的编译产物**逐字相同**。这不是"为了过测试而凑数"：
`.theme-select` 是无层样式，与 Tailwind 类是两套书写路径；两边值不同源，
将来任何人调 `--radius-*` 或升 Tailwind 版本，几何断言都会以"看起来像噪音"的方式红掉。
让无层声明复刻 utility 的编译值，是把"视觉等价"升级成"数值同源"。

> 副作用（可接受）：`2147483647px` 字面上不好看。已在 `globals.css` 就地加注释说明
> 它是 `rounded-full` 的编译结果，**不要把注释删掉换回 `999px`**。

### 缺陷 2：`QuotaChip` 的 hover 机制与另两个控件不同（判据 7 同样不可满足）

§6③ 的更正块要求补一条 hover 守卫：「`hover` 三个控件，底色相等（守 §6①-3）」。
但 §6① 的 ①-⑤ 修复清单里**没有任何一项**改 `QuotaChip` 的 hover，
而它压根不是靠改底色高亮的：

```tsx
// web/components/auth/QuotaChip.tsx:47（修复前）
'transition-colors duration-[var(--dur-fast)] hover:brightness-110',
```

`brightness-110` 是 **CSS 滤镜**，作用在整条绘制结果上，`backgroundColor` 一字不动。
另两个控件换的是底色（`--bg-surface-3`）。§8.5 其实已经量到这件事
（「今日剩余 `bg` 不变只加 `brightness(1.1)`」），但评审没有把它升级成修复项，
于是判据 7 在"只按 ①-⑤ 实施"的前提下**必然失败**。第二次跑 e2e 打到的就是它：

```text
> 265 |   expect(new Set(hovered).size).toBe(1);
Expected: 1
Received: 2
```

**实施采用的更正**：把 hover 从"全局 `brightness-110`"下移到 `TONES` 的每一档——
`neutral` 改成换 `--bg-surface-3`（与相邻 pill 同源），`warn` / `danger` 保留
`brightness-110`（告警态的高亮语义是对的，不该为了对齐而抹掉）。`QuotaChip.tsx:47`
只留过渡声明。

```tsx
const TONES = {
  neutral: 'border-[var(--border-control)] bg-[var(--bg-surface-2)] text-[var(--text-secondary)] hover:bg-[var(--bg-surface-3)]',
  warn: 'border-[var(--warn)]/40 bg-[var(--warn-weak)] text-[var(--warn)] hover:brightness-110',
  danger: 'border-[var(--danger)]/40 bg-[var(--danger-weak)] text-[var(--danger)] hover:brightness-110',
} as const;
```

判据 7 因此只在**中性态**成立：`warn` / `danger` 是刻意的例外——额度告警不该长得
像普通 chip 的 hover。把告警态也写进"三者底色必须相等"，等于要求它放弃自己的视觉语言。

### 落地结果（与 §6 验收判据的对照）

| 判据 | 结果 | 取证 |
|---|---|---|
| 1 · 高度均 28 | ✅ | `theme / quota / user` 均 `28` |
| 2 · 圆角唯一值 | ✅ **按缺陷 1 更正后** | 唯一值 `3.35544e+07px` |
| 3 · 底色相等 | ✅ | 三者 `rgb(23, 24, 28)` |
| 4 · 窄屏 28×28 + 图标 15×15 | ✅ | `28 / 28 / icon 15×15 / padding 0px` |
| 5′ · 深色下描边相等 | ✅ | 三者 `rgb(119, 129, 139)`（修复前 `quota` 为 `rgba(255,255,255,0.12)`） |
| 6 · 聚焦圆角仍相等 | ✅ | 三次聚焦后均未塌陷成 `6px` |
| 7 · hover 底色相等 | ✅ **按缺陷 2 更正后（仅中性态）** | 三者 `rgb(30, 32, 37)` |
| 8 · `npm run test:web` 全绿 | ✅ | 124 文件 / 1764 通过 + 2 跳过 |

两层守卫的落点：`web/tests/header-chips.test.tsx`（令牌层，9 条）与
`web/tests/e2e/appearance.spec.ts`（几何层，2 条）。令牌层那 9 条在修复前全红。
