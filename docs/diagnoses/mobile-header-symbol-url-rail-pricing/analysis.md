# 落地页/顶栏/标的栏/定价页 五处缺陷 —— 定位与分析

> 状态：诊断完成（本节点不写修复代码）
> 复现环境：生产 `https://aragontrading.online` + 本仓库 `M:\takoAI\AragonTradingKanban`
> 证据时间：2026-12-08（UTC 04:07–04:11 实测）

---

## 0. 摘要（先给结论）

五个缺陷**不是同一个根因**，而是四类结构性问题在界面上的五处冒头：

| # | 症状 | 真正的原因 | 层级 |
|---|---|---|---|
| 1 | 移动端顶栏没有「注册」 | 一个 Tailwind 类 `hidden … sm:block`，**不是没渲染**（SSR HTML 里有这个按钮） | 样式类 |
| 2 | 同一标的两种 URL | 四处跳转各取 `instrument.id` 或 `instrument.symbol`，没有唯一真源 | 缺少规范 href 函数 |
| 3 | 顶栏导航在四个页面各不相同 | 四个页面各手写一份 header，没有共享导航组件 | 组件缺失 |
| 4 | 「平台精选」长期 `— —` | 冷启动 quote 实测 5.2–6.7s，逼近客户端 8s 上限；且 `loading` 从未被传入，`—` 同时表示"加载中"与"无数据" | 超时预算 + 三态缺失 |
| 5 | 定价页同卡重复 + 「四档可选」互斥 | 配额有两个真源（结构化字段 + `features` 散文），`display_features()` 只过滤 `cap:` 不过滤散文；`purchasable=false` 的免费版渲染成「当前默认」按钮 | 双真源 + 文案 |

**对原报告的一处重要更正**（会改变修复成本，见 §1.1）：审计结论写"确实未渲染"，实测**是渲染了但被 CSS 隐藏**。修复因此从"新增移动端入口"降级为"删掉一个断点类"，两者工作量差一个数量级。

---

## 1. 问题描述

### 1.1 缺陷 1：移动端（390px）落地页顶栏没有「注册」

- 390×844 下顶栏可见项：`Aragon Research Terminal`、`定价`、`竞技台`、`报告库`、`登录`，无 `注册`。
- 1744px 下同一页面：`定价`、`竞技台`、`报告库`、`登录`、`注册`，且 `注册` 是唯一描边高亮按钮。
- **实测更正**：`注册` 按钮**存在于服务端产出的 HTML 中**（见 §3.1 证据），带类
  `hidden h-7 rounded-full border … sm:block`。390px < Tailwind `sm`(640px) ⇒ `display:none`。
  所以它不是"未渲染"，而是"渲染后被断点类隐藏"。

后果：新用户首屏只能看到 `登录`，注册要多一跳（登录页 → 页面底部二级链接 `还没有账号？ 注册`）。

### 1.2 缺陷 2：同一标的暴露两种 URL

- 落地页搜索 `茅台` + Enter → `https://aragontrading.online/CN%3A600519.SH`
- 同页「最近标的」贵州茅台 → `href="/600519.SH"`
- 两者渲染同一份报告（`document.title` 一致）。

即：`/CN%3A600519.SH`（内部复合主键百分号编码后当路径）与 `/600519.SH`（人读 symbol）并存。

### 1.3 缺陷 3：顶栏导航在不同页面不一致

| 页面 | 顶栏导航项 |
|---|---|
| `/` | `定价` `竞技台` `报告库` `登录` `注册` |
| `/{symbol}`（工作台） | `竞技台` `报告库` `登录` `注册` — **缺 `定价`** |
| `/reports` | `回到首页` `登录` `注册` — **缺 `定价`/`竞技台`/`报告库`** |
| `/pricing` | `订阅中心` `返回` `登录` `注册` — 又是另一套 |

**实测更正**：`/reports` 的缺项不是 CSS 隐藏——SSR HTML 的 `<header>` 里**只有一个锚点** `回到首页`（§3.3）。

### 1.4 缺陷 4：左栏「平台精选」长期 `— —`

- 报告页左栏 `平台精选` 三项（贵州茅台 / 宁德时代 / Apple Inc.）价格与涨跌幅均为 `—`；
  同栏 `最近` 的 `NVIDIA Corp. NVDA` 有真实读数 `138.81` / `▼ 7.8%`。
- 另一次加载同一栏三项**又有**真实价格（`1,532.88 ▲ 1.3%` 等）⇒ 这是一个**时序**问题，不是永久无数据。
- 落地页「最近标的」三行**完全没有价格位**（不是 `—`，是没这一列）。

### 1.5 缺陷 5：定价页同卡重复 + 自述互斥 + 口径不一

- 基础版卡 6 条权益里，`每日报告 20`/`每日深度追问 50` 与 `每日 20 次研究报告`/`每日 50 次深度追问` 是同义两条。
- 高级版 7 行只表达「每日 100 / 周期额外 50」两条。
- 页头 `四档可选，随时升降级`，免费版卡底部却是 `当前默认`（非按钮）。
- 卡片区叫 `每日深度追问`，对照表叫 `每日追问`。

---

## 2. 复现步骤

### 2.0 通用准备

```bash
# 任意位置，Windows cmd.exe 可直接跑
curl -s -m 40 "https://aragontrading.online/" -o landing.html
curl -s -m 40 "https://aragontrading.online/reports" -o reports.html
```

### 2.1 缺陷 1（移动端注册入口）

**A. 无浏览器版（最快，直接判定根因）**

```bash
python -c "import re;h=open('landing.html',encoding='utf-8').read();i=h.find('<header');print(re.sub(r'><','>\n<',h[i:i+3000]))"
```

期望（缺陷存在时）：能看到 `<button …>注册</button>`，其 `class` 含 `hidden` 与 `sm:block`。

**B. 浏览器版（判定"是否可见"）**

1. 打开 https://aragontrading.online/
2. DevTools → 设备模拟 → 自定义 `390×844`、DPR 2、mobile
3. 控制台执行：
   ```js
   [...document.querySelector('header').querySelectorAll('a,button')]
     .filter(e => e.offsetParent !== null)      // 只取真正可见的
     .map(e => e.textContent.trim())
   ```
   期望：`["AragonResearch Terminal","定价","竞技台","报告库","登录"]`，无 `注册`。
4. 把视口拉宽到 ≥640px 重跑，`注册` 出现 ⇒ 证明是断点类而非数据/权限问题。
5. 再执行 `document.documentElement.scrollWidth === window.innerWidth` ⇒ `true`（无横向溢出，排除裁切）。

### 2.2 缺陷 2（两种 URL）

1. 打开 `/`，在 `aria-label="搜索标的"` 的输入框输入 `茅台`，回车。
2. 读地址栏：`https://aragontrading.online/CN%3A600519.SH`。
3. 返回 `/`，在「最近标的」区块右键贵州茅台 → 复制链接：`/600519.SH`。
4. 命令行对照：
   ```bash
   curl -s -m 30 "https://aragontrading.online/api/v1/instruments/600519.SH/quote"
   curl -s -m 30 "https://aragontrading.online/api/v1/instruments/CN%3A600519.SH/quote"
   ```
   两者都返回 `"instrumentId":"CN:600519.SH"` ⇒ 上游把两种写法归一到同一个主键，
   所以差异**只在前端跳转**，不在后端。

### 2.3 缺陷 3（顶栏不一致）

```bash
python -c "import re
for f in ['landing.html','reports.html']:
    h=open(f,encoding='utf-8').read(); i=h.find('<header')
    seg=h[i:h.find('</header>',i)]
    print(f, re.findall(r'<a [^>]*href=\"([^\"]+)\"[^>]*>(.*?)</a>', seg))"
```

期望（缺陷存在时）：
- `landing.html` → `[('/pricing','定价'), ('/arena','竞技台'), ('/reports','报告库'), ('/','…')]`
- `reports.html` → **只有** `('/', '回到首页')`，没有任何导航项。

工作台页（`/{symbol}`）需登录或无痕也可复现：打开 `/600519.SH`，读 header 可见项，`定价` 缺失。

### 2.4 缺陷 4（左栏 `— —`）

1. 打开 `https://aragontrading.online/NVDA`（或 `/600519.SH`）。
2. 等 4–5 秒，读左栏 `平台精选` 三行文本。
3. 计时复现（关键）：清掉行情缓存后立刻加载，或直接量接口冷启动耗时：
   ```bash
   python -c "import time,urllib.request
   for s in ['AAPL','300750.SZ','600519.SH']:
       t=time.time()
       d=urllib.request.urlopen('https://aragontrading.online/api/v1/instruments/%s/quote'%s,timeout=40).read()
       print(s,'%.2fs'%(time.time()-t),'cached' in d.decode() and 'cached":true' in d.decode())"
   ```
   实测（2026-12-08）：`AAPL 5.22s (cached=false)`、`300750.SZ 6.73s`、命中缓存时 `<0.5s`。
4. 落地页「最近标的」：打开 `/`，看该区块三行 —— 只有 `名称 + symbol + →`，没有价格列。

### 2.5 缺陷 5（定价页）

1. 打开 https://aragontrading.online/pricing
2. 读基础版卡片文本：同时出现 `每日报告 20` 与 `每日 20 次研究报告`。
3. 读页头副标题 `四档可选，随时升降级`；读免费版卡底部：`当前默认`（`<button disabled>`），其余三档 `立即订阅`。
4. 读下方「套餐对照」表头：`每日报告 / 每日追问`（卡片区是 `每日深度追问`）。

---

## 3. 根因分析（逐条附证据）

### 3.1 缺陷 1：单个断点类把注册按钮藏了

**代码**：`web/components/auth/UserMenu.tsx:183-190`

```tsx
<button
  type="button"
  onClick={() => openAuth('register', { type: 'generic' })}
  style={ACCENT_TEXT}
  className="hidden h-7 rounded-full border border-[var(--accent)]/30 bg-[var(--accent-weak)] px-2.5 text-[12px] font-medium text-[var(--accent)] transition-colors hover:bg-[var(--accent)]/20 sm:block"
>
  {copy.auth.signUp}
</button>
```

`hidden` 无条件 `display:none`，`sm:block` 只在 `min-width:640px` 覆盖它。

**证据（生产 SSR HTML，`landing.html`）**：

```html
<div class="flex items-center gap-1" data-print="hide">
  <button type="button" class="h-7 rounded-full px-2.5 …">登录</button>
  <button type="button" style="color:var(--accent)"
          class="hidden h-7 rounded-full border border-[var(--accent)]/30 bg-[var(--accent-weak)] px-2.5 text-[12px] font-medium text-[var(--accent)] transition-colors hover:bg-[var(--accent)]/20 sm:block">注册</button>
</div>
```

⇒ **按钮在 DOM 里**，`登录` 无 `hidden`、`注册` 有。断点类就是全部原因。

**为什么桌面端是对的**：同一组件、同一份 HTML，只是视口 ≥640px 让 `sm:block` 生效。
所以这是"一个 class 造成的两端相反决策"，不是两套代码。

**排除项**（避免误修）：

- 不是权限问题：`useCan` 不参与游客分支（`UserMenu.tsx:173-192` 只判 `isGuest`）。
- 不是数据问题：SSR 已渲染文字 `注册`。
- 不是布局溢出：实测 `scrollWidth === innerWidth`。
- 顺带确认：`web/app/reports/page.tsx`、`web/app/pricing/page.tsx`、`web/components/shell/AppShell.tsx`
  都复用同一个 `UserMenu`，所以**修这一处，四个页面同时修好**。

### 3.2 缺陷 2：缺少规范 href 的唯一真源

四处跳转，两种取值：

| 调用点 | 代码 | 产出 |
|---|---|---|
| 落地页搜索 | `web/components/shell/LandingSearch.tsx:19-24` `router.push(\`/${encodeURIComponent(instrument.id)}\`)` | `/CN%3A600519.SH` |
| 落地页「最近标的」 | `web/app/page.tsx:139` `` href={`/${encodeURIComponent(entry.instrument.symbol)}`} `` | `/600519.SH` |
| 左栏点击 | `web/components/shell/WorkspaceClient.tsx:430-436` `router.push(\`/${encodeURIComponent(instrumentId)}\`)`，`instrumentId` 来自 `RailItem.instrument.id` | `/CN%3A600519.SH` |
| 报告库行 | `web/lib/library.ts:86-88` `libraryHref(symbol, reportId)` | `/600519.SH?report=…` |

**证据**：搜索用的是 `instrument.id`。生产 quote 响应里 `"instrumentId":"CN:600519.SH"`、
`"instrumentId":"US:AAPL"`、`"instrumentId":"US:NVDA"` ⇒ 主键形态是 `市场:symbol`，
百分号编码后 `:` → `%3A`，于是得到 `/CN%3A600519.SH`。

**后端两种都收，所以 bug 只能在前端**：`api/app/routers/instruments.py:35-43`

```python
def _load(db: Session, instrument_id: str) -> Instrument:
    row = db.get(Instrument, instrument_id)
    if row is None:
        # Accept a bare symbol too, so links stay readable: /instruments/600519.SH/bars
        row = db.execute(select(Instrument).where(Instrument.symbol == instrument_id.upper())).scalar_one_or_none()
```

实测（§2.2 第 4 步）两种写法返回同一 `instrumentId`，验证了这条兜底确实生效。
路由侧同理：`web/lib/instrumentResolution.ts:38-46` 先 `decodeURIComponent`，再 `api.instrument(id)`。

**结论**：`symbol` 才是可读、可分享、可手输的那一形；`id` 是内部复合键。
唯一正确的规范形是 `symbol`，而现在只有两处用对了。

**放大效应（为什么值得修）**：`/CN%3A600519.SH` 与 `/600519.SH` 在 Next 里是**两条不同的路由
记录**，因此缓存键、`generateMetadata`、分享预览、后续任何按 path 的统计都会把同一标的拆成两条。

### 3.3 缺陷 3：四个页面各手写一份 header，没有共享导航

| 页面 | 位置 | 导航集合 |
|---|---|---|
| `/` | `web/app/page.tsx:70-100` | `/pricing` `/arena` `/reports` + ThemeSelect + UserMenu |
| `/{symbol}` | `web/components/shell/AppShell.tsx:392-432` | `/arena` `:396-401`、`/reports` `:402-409` + RunStatus + Quota + Theme + UserMenu —— **无 `/pricing`** |
| `/reports` | `web/app/reports/page.tsx:53-70` | 只有 `/`（`copy.library.backHome`） + Theme + UserMenu |
| `/pricing` | `web/app/pricing/page.tsx:53-78` | `/billing`、`/` + Theme + UserMenu |

**证据（生产 SSR HTML，`reports.html`）**：

```html
<header class="mb-3 flex flex-wrap items-baseline justify-between gap-3">
  <div><h1 …>报告库</h1><p …>…</p></div>
  <div class="flex flex-wrap items-center gap-3">
    <a … href="/">回到首页</a>
    <label class="theme-select">…</label>
    <div class="flex items-center gap-1" data-print="hide"><button>登录</button><button class="hidden … sm:block">注册</button></div>
  </div>
</header>
```

`<header>` 内**只有一个 `<a>`**，`定价`/`竞技台`/`报告库` 三项在字节层面就不存在 ⇒ 代码层缺失，非 CSS。

**为什么三处外观一致却项集不同**：`BrandMark`、`ThemeSelect`、`UserMenu` 都是共享组件，
唯独**导航项是每个页面字面写死的 `<Link>` 列表**。这就是"看起来同一个组件、实际不是"的成因。

`AppShell` 缺 `定价` 的原因可以定位到一句注释的取舍：`AppShell.tsx:393` 只写了
"报告库 `features.reportLibrary === false` 时不渲染"，从来没把 `/pricing` 放进来过。

### 3.4 缺陷 4：三态缺失 + 冷启动超出客户端预算

三个独立成因叠加，缺一不会出现"长期 `— —`"：

**(a) `—` 同时承担"加载中"和"无数据"**

`web/components/shell/SymbolRail.tsx:331-345`：

```tsx
<span className="num block text-[11.5px] text-[var(--text-primary)]">
  {item.last === null || item.last === undefined ? '—' : num(item.last, 2)}
</span>
…
<span className={cn('num block text-[10px]', tone)}>{deltaArrow(change)}</span>
```

两个格式化函数对 `null` 都返回同一个字符：
`web/lib/format.ts:10-13` `num()` → `'—'`；`web/lib/format.ts:126-131` `deltaArrow()` → `'—'`。
界面无法区分"网络还没回来"和"这个标的没行情"。

**(b) 骨架态存在但从未被启用**

`SymbolRail` 有 `loading?: boolean`（`SymbolRail.tsx:51`）与骨架分支（`:206-211`），
但**全仓没有任何调用点传它**：`AppShell.tsx:438-449` 的 `<SymbolRail …>` 没有 `loading=`。
`useRailQuotes` 也不暴露 `isLoading`（`web/lib/useRailQuotes.ts:63-100` 只返回 `RailItem[]`）。
⇒ 加载中与无数据在同一像素上，骨架是死代码路径。

**(c) 冷启动耗时逼近 8s 上限**

- 客户端超时：`web/lib/api.ts:108` `const TIMEOUT_MS = 8000;`
- 实测冷启动单次 quote：`AAPL 5.22s`、`300750.SZ 6.73s`（均为 `cached:false`，走 yfinance 实时链路），
  命中缓存后 `<0.5s`。
- 并发扇出：`useRailQuotes.ts:68-71` 一次为最多 12 个标的并发 `api.quote()`，
  `retry: 1`（`:77`）⇒ 失败还要再来一轮。

于是三只精选标的的行情**经常整体落在 8s 之外**，被 `AbortController` 打断：

`web/lib/api.ts:225-227`
```ts
const controller = new AbortController();
const timer = setTimeout(() => controller.abort(), timeoutMs);
```

且失败**不会清空旧值、也不会报错**——`useRailQuotes.ts:88-97` 在拿不到 quote 时
`return item`（原样返回，`last` 仍是 `undefined`）；`loadRailQuotes` 里 `catch { return [id, null] }`
（`:29-31`）把异常吞成 `null`。所以"超时"这个事实在 UI 上完全没有痕迹。

**为什么"另一次加载又有价格"**：第二次访问命中了 `market_data/cache.py` 里的报价缓存
（实测 `"cached":true` 时 <0.5s），于是同一栏时好时坏。这解释了审计里"另一次有真实价格"的观察。

**(d) 落地页「最近标的」根本没有价格列（独立成因）**

`web/app/page.tsx:136-156` 每行只渲染 `name`、`symbol`、`ArrowRight`。数据源也没有价格：
`web/lib/types.ts` 的 `WatchlistEntry` 只有 `instrument / sortOrder / pinned / addedAt`。
这一支是 RSC 首屏，**不发起任何 quote 请求**（`loadHome` 只取 `/reports` 与 `/watchlist`，
`web/app/page.tsx:30-43`）。所以它是结构性缺列，不是加载失败。

### 3.5 缺陷 5：配额双真源 + `purchasable` 的文案错位 + 名词漂移

**(a) 同一配额被两个真源各说一遍**

`web/components/billing/PlanCards.tsx:29-40`（结构化字段拼出来的那一条）：

```tsx
function planBullets(plan: BillingPlan): string[] {
  const bullets = [
    `${copyBilling.plan.dailyReport} ${quotaLabel(plan.dailyReportLimit)}`,
    `${copyBilling.plan.dailyDeepAsk} ${quotaLabel(plan.dailyDeepAskLimit)}`,
  ];
  if (plan.periodGrantReport > 0 || plan.periodGrantDeepAsk > 0) {
    bullets.push(`${copyBilling.plan.periodGrant}：报告 … / 追问 …`);
  }
  return bullets;
}
```

`web/components/billing/PlanCards.tsx:118-131` 把 `planBullets(plan)` 与 `plan.features` **都**渲染，
于是后端散文里的同一句话又出现一次。

后端确实是同义散文：`api/app/services/billing_plans.py:98-103`

```python
features=(
    "每日 20 次研究报告",     # ← 与 daily_report_limit=20 同义
    "每日 50 次深度追问",     # ← 与 daily_deep_ask_limit=50 同义
    "导出 HTML / Markdown",
    "cap:export",
),
```

`api/app/services/billing_plans.py:115-122`（高级版）三条同上，另加
`period_grant_report=50` / `period_grant_deep_ask=100` 对应的"每周期额外赠送…"。

**过滤层只挡机读记号，不挡重复散文**：`api/app/services/billing_entitlements.py:51-75`
的 `display_features()` 只做一件事 —— 丢掉 `cap:` 开头的项：

```python
return tuple(item for item in features or () if not str(item).strip().startswith(CAP_PREFIX))
```

出口在 `api/app/routers/billing.py:90-94`。所以 `cap:export` 被正确藏了（那是上一个已修复的缺陷
`pricing-capability-token-leak` 的成果），但**语义重复的散文原样上屏** —— 那次修复有意只解决
"机读记号泄漏"，没有触碰"同一句话两个真源"。

**(b) 「四档可选」与「当前默认」互斥**

页头文案：`web/lib/copy.billing.ts:38` `pricingSubtitle: '四档可选，随时升降级；不自动续费，到期前会提醒。'`

免费版不可购买是**服务端判定**：`api/app/routers/billing.py:95`
```python
purchasable=price > 0 and plan.id != billing_plans.FREE_PLAN_ID,
```

前端把 `purchasable === false` 渲染成禁用按钮，且**只对 `free` 特判文案**：
`web/components/billing/PlanCards.tsx:148-153`
```tsx
<Button variant="ghost" block disabled>
  {plan.id === 'free' ? copyBilling.plan.defaultPlan : copyBilling.plan.notPurchasable}
</Button>
```

`defaultPlan = '当前默认'`（`web/lib/copy.billing.ts:72`）。
所以"四档可选"这句广告语与"四档里有一档不是可选项、且它还是默认项"直接冲突 —— 文案没错、
控件没错，**两者描述的是两个不同事实，却写在同一屏上**。

**(c) 同一指标两个名字**

`web/lib/copy.billing.ts:80-81`（卡片区）
```ts
dailyReport: '每日报告',
dailyDeepAsk: '每日深度追问',
```
`web/lib/copy.billing.ts:88-89`（对照表表头）
```ts
dailyReport: '每日报告',
dailyDeepAsk: '每日追问',
```

`web/components/billing/PlanCompare.tsx:63-77` 用的是 `header.dailyDeepAsk`（`= 每日追问`），
`PlanCards` 用的是 `plan.dailyDeepAsk`（`= 每日深度追问`）。同一页两个词指同一额度。

---

## 4. 影响面

### 4.1 受影响功能与用户

| 缺陷 | 直接受影响 | 严重度 | 说明 |
|---|---|---|---|
| 1 移动端无注册 | 全部移动端游客（首访主力） | **P1** | 漏斗第一环；且桌面/移动转化决策相反 |
| 2 两种 URL | 分享/收藏/引用、收藏夹、SEO、缓存 | **P1** | 对外接口被破坏，且不可读不可手输 |
| 3 顶栏项集不同 | 全部登录前/后用户 | **P2** | 越深的页面越少项，`定价` 在报告页消失最伤比价 |
| 4 左栏 `— —` | 每个报告页首屏 | **P2** | 看起来"平台没有行情数据"，且无法判断要不要等 |
| 5 定价页重复/互斥 | 所有付费决策者 | **P2** | 行数差被误读为功能差；名词不一引发额度质疑 |

### 4.2 不受影响（明确划界，避免过度修改）

- 后端行情能力：三种标的 quote 全部 200（`600519.SH` / `300750.SZ` / `AAPL` 实测均有 `last`），
  **不是数据源缺失**，不要动 provider 链。
- 标注库解析：`_load` 两种 key 都接受，**不需要改路由**。
- 免费版的不可购买性：这是产品定价语义（`billing.py:95`），**不应改判定**，只改文案呈现。
- 左栏分组与排序：`orderRailEntries`（`web/lib/library.ts:185-201`）逻辑正确，与本缺陷无关。

### 4.3 连带风险点（修复时必须同步检查）

- 缺陷 1 的类名改动会影响 `/`、`/{symbol}`、`/reports`、`/pricing` **四个页面**（共用 `UserMenu`）。
  已有测试直接断言该类名：`web/tests/header-chips.test.tsx:122-135`（断言游客两个按钮都是胶囊、
  且不含 `hover:bg-[var(--bg-hover)]`）——改类必须让它继续绿。
- 缺陷 2 若改规范形，`web/tests/` 下凡断言 `href` 的用例都要同步（`library.ts` 的 `libraryHref`
  已被固定为 symbol，方向一致，风险低）。
- 缺陷 4 若传 `loading` 给 `SymbolRail`，现有 `web/tests/rail-quotes.test.tsx`、
  `web/tests/symbol-rail-generated.test.tsx`、`web/tests/permission-trimming.test.tsx:76`
  都会渲染该组件，`loading` 缺省必须保持 `false`（现状）。
- 缺陷 5 若在展示层去重，必须**不能**改 `admin_billing.py::_plan_row` 的出口
  （`api/app/routers/admin_billing.py:94` 有明确警告：后台要拿原始 `features` 整体 PATCH 回写，
  过滤会永久抹掉 `cap:` 记号）。

---

## 5. 候选修复方案（对比）

### 5.1 缺陷 1

| 方案 | 做法 | 侵入性 | 风险 | 工作量 |
|---|---|---|---|---|
| **A（推荐）** | 删掉 `UserMenu.tsx:187` 的 `hidden … sm:block`，注册在移动端常显 | 1 行 | 极低；390px 下顶栏已能容纳（实测无溢出） | 5 分钟 |
| B | 移动端只显示图标化「注册」 | 新图标 + a11y 文案 | 低，但引入新的可视语言 | 半天 |
| C | 移动端加汉堡菜单收纳导航+注册 | 新组件 | 中；超出本 bug 范围，且与缺陷 3 的方案重叠 | 1–2 天 |

### 5.2 缺陷 2

| 方案 | 做法 | 侵入性 | 风险 | 工作量 |
|---|---|---|---|---|
| **A（推荐）** | 在 `web/lib/library.ts` 新增 `instrumentHref(instrument)`（优先 `symbol`），把 4 处跳转全部改为调用它 | 1 个函数 + 4 处替换 | 低；`libraryHref` 已是 symbol 口径，方向一致 | 1 小时 |
| B | A + 在 `[symbol]/page.tsx` 里对"解析到但形不符"的请求 `redirect()` 到规范形 | + 一次 RSS 判定分支 | 中；`redirect` 在 Suspense 内会变软跳转，且要小心 `instrumentResolution` 的 `missing/failed` 三分 | 半天 |
| C | 后端加 `/canonical/{id}` 或让 `Instrument` 自带 `path` 字段 | 改 schema + 前后端同步 | 高；违反"后端→前端单向"的低成本路径 | 1–2 天 |

### 5.3 缺陷 3

| 方案 | 做法 | 侵入性 | 风险 | 工作量 |
|---|---|---|---|---|
| **A（推荐）** | 抽 `web/components/shell/SiteNav.tsx`：一份 `NAV_ITEMS`（定价/竞技台/报告库）+ 可选的 `trailing` 插槽，四个页面统一使用 | 新组件 + 4 处替换 | 中低；`/reports`、`/pricing` 现有的是"页内标题栏"而非全局栏，需要保留标题、只统一导航项 | 半天 |
| B | 只在 `AppShell` 补一个 `定价` 链接 | 1 行 | 极低，但**只修好了 3 个页面里的 1 个**，`/reports` 仍是断头 | 5 分钟 |
| C | 把导航放进根 `layout.tsx` 常驻 | 1 处 | 中高；会改变 `/admin`、`/login`、`/blocked/wechat` 的版面（那些页面刻意无全局导航） | 1–2 天 |

### 5.4 缺陷 4

| 方案 | 做法 | 侵入性 | 风险 | 工作量 |
|---|---|---|---|---|
| **A（推荐）** | ① `useRailQuotes` 暴露 `isLoading`/`failedIds` 三态；② `AppShell` 把 `loading` 传入 `SymbolRail`（骨架）；③ 单行失败渲染"重试/不可用"而不是 `—` 冒充 | 2 个文件 + 3 个状态位 | 中低；需保住"缺一个不该清空全栏"（`useRailQuotes.ts:29-31` 的既有语义） | 半天 |
| **B** | A + 降低扇出、按可见性分批取、把 quote 的 `timeoutMs` 单独放宽 | 参数 + 调度 | 中；`api.ts` 的 8s 是全局值，按方法覆盖需要谨慎（`request` 已支持 `timeoutMs`，`api.ts:222`） | 1 天 |
| C | 左栏改走服务端 RSC 预取首屏报价 | 改 `[symbol]/page.tsx` + 多次 fetch | 中高；`report_library.py:5-6` 记着 ★E-126 的首屏请求数预算（≤14 次） | 1–2 天 |
| D（附加，独立） | 落地页「最近标的」补价格列（客户端取 quote） | `app/page.tsx` + 新客户端组件 | 中；落地页是 RSC 首屏，加请求要守预算 | 半天 |

> 说明：D 与 A/B/C 是**两个不同缺陷**（一个是时序三态，一个是缺列），推荐分开落地，不要混进一次提交。

> ⚠️ **评审更正（见文末 `## 评审结论` §2.1）**：本表 A 的落地方式「② `AppShell` 把 `loading`
> 传入 `SymbolRail`」**已作废**。`SymbolRail.tsx:206` 的骨架是整栏替换，而 `retry: 1` +
> `staleTime` 会让每次重取都重进加载态 ⇒ 会把"局部缺数"换成"整栏闪断"。
> 最终修法：`RailItem` 增一个 `quoteState?: 'loading' | 'failed' | 'live'` 字段，由
> `useRailQuotes` 按 `data[id] === undefined / null / 有值` 赋值，`SymbolRail` 按它逐行渲染三态。
> 目标与分级（A 优先、D 独立提交）不变，只换实现落点。

### 5.5 缺陷 5

| 方案 | 做法 | 侵入性 | 风险 | 工作量 |
|---|---|---|---|---|
| **A（推荐）** | 展示层去重：在 `display_features()` 的消费侧（或新增 `marketing_features()`）过滤"与 `dailyReportLimit`/`dailyDeepAskLimit`/`periodGrant*` 同义的散文"；同时改 `pricingSubtitle` 与卡底文案；统一 `column.dailyDeepAsk` | 2 个前端/服务端小函数 + 3 条文案 | 低；**不碰库、不碰 `admin_billing`** | 半天 |
| B | 改 `BUILTIN_PLANS` 种子（删掉重复散文） | 需新增 Alembic 迁移（schema 唯一真源是迁移，CLAUDE.md 不变量 2） | 中；库已被管理员改过，迁移只对新环境有效，老环境仍是旧数据 ⇒ **单靠 B 修不好生产** | 1 天 |
| C | A + B（展示层兜底 + 种子清理迁移） | 上面两者之和 | 中；最彻底，但本次范围内收益/成本比不如 A | 1.5 天 |

---

## 6. 推荐方案（结论）

### 6.1 逐条推荐

| 缺陷 | 采纳 | 一句话理由 |
|---|---|---|
| 1 | **5.1-A** | 根因就是一个断点类；一行改动同时修好四个页面，且已有测试能守住视觉一致性 |
| 2 | **5.2-A** | `symbol` 已是 `libraryHref` 的既有口径，加一个共用函数即可让唯一性成立；不必动后端 |
| 3 | **5.3-A** | 项集不一致的根因是"四份手写列表"，只补一个链接会把同一 bug 留三份 |
| 4 | **5.4-A + 5.4-D 分两次提交** | 三态缺失是可访问性缺陷（无法判断要不要等），必须让 `—` 不再兼任两义；落地页缺列是另一个缺陷 |
| 5 | **5.5-A** | 生产库的重复散文是既成事实，改种子修不了线上；展示层去重立刻生效且不碰后台回写路径 |

### 6.2 为什么这些是"最小且正确"，而不是"最省事"

- **缺陷 1 不做移动端专用入口**：`UserMenu` 已经被四个页面共用，加第二套入口会立刻产生
  "两个注册按钮"的分叉，正是缺陷 3 的病根形态。修类名是唯一不新增分叉的做法。
- **缺陷 2 不加后端端点**：后端已经两种 key 都收（`instruments.py:35-43`），问题 100% 在前端取值。
  加端点等于给一个不存在的问题加复杂度，还违反 `CLAUDE.md` 的"后端→前端单向"最小路径。
- **缺陷 3 不只是补 `定价`**：如果只补 `AppShell`，`/reports` 仍然只剩 `回到首页`，
  审计里的第 2 条抱怨（"跨模块跳转完全断掉"）一条也没修好。
- **缺陷 4 不先调超时**：把 8s 调大只会让"看起来在加载"更久，而 `—` 仍然两义。
  先让三态可分（骨架 / 破折号 / 失败），再谈预算，顺序不能反。
- **缺陷 5 不改购买判定**：免费版不可购买是产品语义（`billing.py:95`），
  该改的是"用一句和控件相反的话描述它"，不是让免费版变成可买。

### 6.3 建议的落地顺序（依赖关系）

1. 缺陷 1（一行、独立、可立刻验证）
2. 缺陷 2（一个函数 + 4 处调用）
3. 缺陷 3（新组件，依赖 1 已把 `UserMenu` 稳定下来）
4. 缺陷 5（纯文案 + 展示层过滤，与前三无耦合）
5. 缺陷 4-A（三态），再 4-D（落地页补列）

前四项互不冲突，可并行；第 5 项最后做，因为它要改 `SymbolRail` 的渲染分支，与缺陷 3 的
header 改动同文件树不同文件，合并时只需注意 `AppShell.tsx` 会被 3 和 4 同时触碰
（建议 3 先合、4 再合，避免同一 `SymbolRail` 调用点两次冲突）。

### 6.4 每条的验收判据（供实施节点直接使用）

| 缺陷 | 判据 |
|---|---|
| 1 | 390px 下 `header` 内可见项包含 `注册`；≥640px 仍为描边主 CTA；`web/tests/header-chips.test.tsx` 全绿 |
| 2 | 搜索 `茅台` 后地址栏为 `/600519.SH`（无 `%3A`）；落地页「最近标的」与左栏点击产出同一形态；新增单测断言 `instrumentHref({id:'CN:600519.SH',symbol:'600519.SH'}) === '/600519.SH'` |
| 3 | `/`、`/{symbol}`、`/reports`、`/pricing` 四页 `header` 内可见项都含 `定价`、`竞技台`、`报告库`；新增快照/断言测试覆盖四页 |
| 4 | 冷启动时精选三行显示骨架而非 `—`；行情失败时显示明确的"不可用/重试"而非 `—`；`num(null)` 不再被当作"加载中"的唯一表现 |
| 5 | 基础版卡片内「每日 20 次研究报告」与「每日报告 20」不同时出现；页头文案与免费版卡底控件语义一致；卡片区与对照表使用同一名词 |

---

## 7. 附：本次诊断的证据清单

| 编号 | 证据 | 位置 |
|---|---|---|
| E1 | 注册按钮在 SSR HTML 中、带 `hidden … sm:block` | `landing.html`（curl 实测），`web/components/auth/UserMenu.tsx:187` |
| E2 | 搜索跳转用 `instrument.id` | `web/components/shell/LandingSearch.tsx:21` |
| E3 | 「最近标的」用 `symbol` | `web/app/page.tsx:139` |
| E4 | 左栏点击用 `id` | `web/components/shell/WorkspaceClient.tsx:433` |
| E5 | 后端两种 key 都接受 | `api/app/routers/instruments.py:35-43` |
| E6 | 生产 `instrumentId` 为 `CN:600519.SH` / `US:AAPL` | `curl /api/v1/instruments/*/quote` 实测 |
| E7 | `/reports` 的 `<header>` 只有一个锚点 | `reports.html`（curl 实测） |
| E8 | 四页各手写导航 | `web/app/page.tsx:70-100`、`AppShell.tsx:392-432`、`reports/page.tsx:53-70`、`pricing/page.tsx:53-78` |
| E9 | `—` 由 `num()` / `deltaArrow()` 对 `null` 产出 | `web/lib/format.ts:10-13`、`:126-131` |
| E10 | 骨架态存在但 `loading` 从未传入 | `SymbolRail.tsx:51,206-211`；`AppShell.tsx:438-449` |
| E11 | 客户端 8s 超时 | `web/lib/api.ts:108`、`:225-227` |
| E12 | 冷启动 quote 实测 5.22s / 6.73s，命中缓存 <0.5s | §2.4 计时脚本 |
| E13 | 报价失败被吞成 `null`、旧值原样返回 | `web/lib/useRailQuotes.ts:29-31`、`:88-97` |
| E14 | 落地页最近标的无价格列、`WatchlistEntry` 无价格字段 | `web/app/page.tsx:136-156`、`web/lib/types.ts` |
| E15 | 配额双真源 | `PlanCards.tsx:29-40,118-131` + `billing_plans.py:98-103,115-122` |
| E16 | `display_features()` 只过滤 `cap:` | `api/app/services/billing_entitlements.py:51-75`、`routers/billing.py:90-94` |
| E17 | `purchasable` 由服务端定，免费版恒 false | `api/app/routers/billing.py:95`、`PlanCards.tsx:148-153` |
| E18 | 「四档可选」与「当前默认」两处方 | `web/lib/copy.billing.ts:38`、`:72` |
| E19 | 名词漂移（卡片 vs 对照表） | `web/lib/copy.billing.ts:80-81` vs `:88-89`；`PlanCompare.tsx:63-77` |

---

## 评审结论

> 评审对象：本文件 `## 3 根因分析` ～ `## 6 推荐方案`。
> 评审方式：逐条把引用打回源码复核（`UserMenu` / `LandingSearch` / `CommandPalette` / `WorkspaceClient` /
> `AppShell` / `SymbolRail` / `format` / `useRailQuotes` / `api` / `PlanCards` / `billing_plans` /
> `billing_entitlements` / `billing.py`），并用本目录 `landing.html`、`reports.html` 与
> 生产 `/api/v1/billing/plans` 实测数据交叉验证。
> 结论一句话：**五条的根因定位全部成立，但推荐方案里有三条的"最小改动"表述不成立**（缺陷 2 漏调用点、
> 缺陷 3 少算页面、缺陷 4 会把新回归做成修复），下面逐条给出最终裁定与替换后的具体修法。

### 一、quote 复核结论（引用是否真的在失败路径上）

| 缺陷 | 关键引用 | 复核结果 |
|---|---|---|
| 1 | `web/components/auth/UserMenu.tsx:187` 的 `hidden … sm:block` | **成立**。同文件 `:176-182` 的 `登录` 无 `hidden`，`:183-190` 的 `注册` 有，二者同父容器（`:175`）。SSR 实测一致（见下） |
| 1 | "四个页面共用 `UserMenu`，修一处全好" | **成立**。`app/page.tsx:98`、`app/reports/page.tsx:68`、`app/pricing/page.tsx:76`、`AppShell.tsx:422` |
| 2 | `LandingSearch.tsx:21` 用 `instrument.id` | **成立**（实测该行即 `router.push(\`/${encodeURIComponent(instrument.id)}\`)`） |
| 2 | `app/page.tsx:139` 用 `symbol` | **成立** |
| 2 | `WorkspaceClient.tsx:433` 用 `id` | **成立**：`selectInstrument(instrumentId)` 来自 `AppShell.tsx:443 onSelect={onSelectInstrument}` → `WorkspaceClient.tsx:795 onSelectInstrument={selectInstrument}`，而 `SymbolRail.tsx:303` 传的是 `item.instrument.id`。**整条链都是 id** |
| 2 | `instruments.py:35-43` 两种 key 都收 | **成立**，且比原稿更宽：`GET /instruments?ids=` 也做了同样宽容（`instruments.py:61-74`，`or_(Instrument.id.in_(), Instrument.symbol.in_(upper))`） |
| 3 | `reports.html` 的 `<header>` 只有一个锚点 | **成立**（复跑见下） |
| 4 | `SymbolRail.tsx:333` 与 `format.ts:11/:128` 对 `null` 都出 `—` | **成立** |
| 4 | `SymbolRail` 的 `loading` 全仓无调用点 | **成立**：`grep loading=` 在 `AppShell.tsx` 只命中 `:623 loading={compare.loading}`（另一个组件） |
| 4 | `api.ts:108` 8s / `:225-227` AbortController / `useRailQuotes.ts:77 retry:1` | **成立**（`MAX_QUOTE_TARGETS = 12` 在 `:11`，切片在 `:68-71`） |
| 5 | `PlanCards.tsx:118-131` 同时渲染 `planBullets` 与 `plan.features` | **成立**（`:119` 与 `:125` 两个 `.map`） |
| 5 | `display_features()` 只滤 `cap:` | **成立**（`billing_entitlements.py:71-75` 仅 `startswith(CAP_PREFIX)`） |
| 5 | `billing.py:95` 决定 `purchasable` | **成立** |

**复跑实测（本次评审重做，替代原稿的浏览器描述）**

```text
landing.html  <header> 锚点 : [('/', 'AragonResearch Termi'), ('/pricing','定价'),
                              ('/arena','竞技台'), ('/reports','报告库')]
              <header> 按钮 : ['登录', '注册']          ← 注册在 DOM 里
              hidden 类    : [brandSuffix 的 sm:inline, 注册按钮的 … sm:block]
reports.html  <header> 锚点 : [('/', '回到首页')]        ← 只有 1 个，字节层缺失
              <header> 按钮 : ['登录', '注册']
              hidden 类    : [注册按钮的 … sm:block]
```

production `/api/v1/billing/plans`（2026-12-08 实名拉取）：

```text
free   purchasable=False  daily=3/10     grant=0/0
       features=['每日 3 次研究报告','每日 10 次深度追问','完整三栏工作台','报告库与版本对比']
basic  purchasable=True   daily=20/50    grant=0/0
       features=['每日 20 次研究报告','每日 50 次深度追问','报告库与版本对比','导出 HTML / Markdown']
pro    purchasable=True   daily=100/200  grant=50/100
       features=['每日 100 次研究报告','每日 200 次深度追问','每周期额外赠送 50 次报告',
                 '每周期额外赠送 100 次追问','每用户并发 2 个生成','导出 HTML / Markdown']
```

### 二、三条必须修正的裁定

#### 2.1 缺陷 4 的推荐方案（5.4-A）会把"新回归"做成修复 —— 必须换

原稿写「② `AppShell` 把 `loading` 传入 `SymbolRail`（骨架）」。**这一条不能照做**，两条硬证据：

1. `SymbolRail.tsx:206` 的骨架分支是 **整栏替换**：
   ```tsx
   {loading ? ( <div …>{6 × <Skeleton/>}</div> ) : filtered.length === 0 ? … : …}
   ```
   而 `useRailQuotes` 的 `retry: 1` 与 `staleTime: 60_000` 意味着**每次后台重取**都会重新进入
   `isLoading`。结果是：现在还能正常显示 `NVIDIA Corp. 138.81 ▼7.8%` 的那一栏，在修复后会
   在每次重取时**整栏变骨架**——把一个"局部缺数"的缺陷换成"整栏闪断"的缺陷。
2. 原稿写「① `useRailQuotes` 暴露 `isLoading`/`failedIds` 三态」。这会把返回值从
   `RailItem[]` 改成对象，直接破坏既有契约：`web/tests/rail-quotes.test.tsx:111` 就是
   `const rows = useRailQuotes(items, …); rows.map(…)`，另有三处测试直接渲染 `SymbolRail`
   （`rail-quotes.test.tsx:277/307`、`symbol-rail-generated.test.tsx:115`、
   `permission-trimming.test.tsx:76`、`review-regressions.test.tsx:305`）。

**而真正的最小改动不需要动签名**——`useRailQuotes` 里"三种状态"本来就已在数据里可分辨：

```ts
// useRailQuotes.ts:28-31  失败 → null
try { return [id, await api.quote(id)] as const; }
catch { return [id, null] as const; }
// useRailQuotes.ts:90-91
const quote = data?.[item.instrument.id];
if (!quote) return item;          // data 未回来 → quote === undefined ；失败 → quote === null
```

所以 `undefined` = 尚未返回、`null` = 已失败、有值 = 有行情，**三态齐备且零新增请求**。
最终修法见 §三。

#### 2.2 缺陷 2 的"四处跳转"清单不全 —— 会漏修

`grep -rn "encodeURIComponent"` 显示产生 `/{id}` 形态的前端出口有 **3 个**，原稿只列了 2 个：

| # | 产出点 | 形态 | 原稿 |
|---|---|---|---|
| 1 | `LandingSearch.tsx:21`（搜索框回车） | `/CN%3A600519.SH` | ✅ 已列 |
| 2 | `LandingSearch.tsx:56`（**落地页命令面板** `onSelectInstrument`） | 同上 | ❌ **漏** |
| 3 | `WorkspaceClient.tsx:433`（左栏 / 命令面板，经 `CommandPalette.tsx:103 onSelectInstrument(instrument.id)`） | 同上 | ✅ 已列（但未指出命令面板同源） |

反向核对：用对的一侧比原稿列的更多且都正确 —— `library.ts:86-88`、`ActiveRunsStrip.tsx:28`、
`RecentReports.tsx:106`、`WorkspaceClient.tsx:874` 全部取 `symbol`。
**即：`symbol` 已是事实上的多数口径，缺陷 2 的修法只需要把这 3 个出口补齐**，原稿的
「1 个函数 + 4 处替换」应为「1 个函数 + 3 处替换（其中 1 处此前漏计）」。

#### 2.3 缺陷 3 的"四个页面"少算了四个 —— SiteNav 的边界必须写明

`findstr /S /C:"<header"` 实测，`web/app` 下带自写 header 的页面是 **8 个**，不是 4 个：

```text
app/page.tsx:70                       ← 审计的 4 个
app/[symbol] → AppShell.tsx:433        ← 审计的 4 个
app/reports/page.tsx:53                ← 审计的 4 个
app/pricing/page.tsx:53                ← 审计的 4 个
app/arena/page.tsx                     ← 完全无 header（只有 EmptyArenaState）
app/billing/page.tsx:29                ← 第 5 套
app/billing/recharge/page.tsx:39       ← 第 6 套
app/billing/result/page.tsx:35         ← 第 7 套
app/billing/checkout/[outTradeNo]/page.tsx:50 ← 第 8 套
```

原稿「四个页面各手写一份」的描述对**症状**是准确的（审计只看了 3 个 URL），但对**根因**
——"手写列表没有共享组件"——是低估的。这不改变推荐方案（5.3-A 仍对），但必须补两条：
① 本次范围**明确锁在审计的 4 个公开页**，billing 四页同类问题记为后续（同一组件再接入），
否则"最小且正确"这句话不成立；② `SiteNav` 必须带 `reportLibrary?: boolean` 能力门 ——
`AppShell.tsx:402` 现在是 `features?.reportLibrary ? <Link href="/reports"> : null`，
抽成共享组件时若丢掉这个判据，会在关掉报告库能力的部署上重新制造死链（正是 U1 修过的缺陷）。

### 三、最终推荐修复（每缺陷一条，可直接实施）

| 缺陷 | 最终推荐 | 与原稿的差异 | 一句话理由 |
|---|---|---|---|
| 1 | 删 `UserMenu.tsx:187` 的 `hidden ` 与 ` sm:block` 两个 token，其余类不动 | 同 A，但**验收判据必须加"390px 仍单行"** | 根因就是一个断点类；`注册` 是 `:176-182` 的兄弟节点，删掉后两端同时成立 |
| 2 | 新增 `instrumentHref(instrument: Pick<Instrument,'id'\|'symbol'>)` 到 `web/lib/library.ts`，改 **3 处**：`LandingSearch.tsx:21`、`LandingSearch.tsx:56`、`WorkspaceClient.tsx:433` | 原稿 4 处 → **3 处**；且 `WorkspaceClient` **不要改 `SymbolRail.onSelect` 的签名**，用 `baseRailItems` 建 `Map<id, symbol>` 就地换形 | `symbol` 唯一（`models/instrument.py:20 unique=True`）且后端两条读路都收（`instruments.py:39`、`:61-74`）；不改 `SymbolRail` 属性契约就不会牵动 5 个测试文件 |
| 3 | 抽 `SiteNav`（`NAV_ITEMS` = 定价/竞技台/报告库 + `reportLibrary?: boolean` + `trailing` 槽），本次只接审计的 4 页 | 原稿 A 的落地范围收窄，且**新增能力门要求** | 项集不一致的根因是四份手写列表；只补 `AppShell` 会把同一 bug 留三份 |
| 4-A | `RailItem` 增加 `quoteState?: 'loading' \| 'failed' \| 'live'`，由 `useRailQuotes` 按 `data[id] === undefined / null / 有值` 赋值；`SymbolRail.tsx:332-334` 按该字段渲染 骨架占位 / `—`(带 `title`) / 价格 | **替换**原稿的"传 `loading` + 改返回签名" | `SymbolRail.tsx:206` 的 `loading` 是整栏替换，会造新回归；三态在既有数据里已可判，**零新增请求、零签名变更、不动 `AppShell`** |
| 4-D | 落地页「最近标的」补价格列（新客户端小组件，走现有 `api.quote`） | 同原稿，仍**独立提交** | 与 4-A 是两个缺陷：一个是表现，一个是缺列 |
| 5 | **只在 `PlanCards` 渲染层去重**：新增纯函数 `marketingFeatures(plan)` 丢掉与 `dailyReportLimit`/`dailyDeepAskLimit`/`periodGrant*` 同义的散文；改 `pricingSubtitle`、免费版卡底文案、`column.dailyDeepAsk` 三条文案 | 原稿 A 还要动后端展示出口 → **收窄为纯前端** | 审计投诉的只有定价卡片；`display_features()` 同时是 `/billing/me` 的出口（`billing.py:117`），在共享出口上加语义过滤是超出必要的风险 |

**逐条理由与边界（为什么这是最小且正确，而非最省事）**

- **缺陷 1**：`hidden` 无条件 `display:none`，`sm:block` 在 ≥640px 覆盖它——两者必须成对删除，
  只删 `hidden` 会让桌面端失去断点语义（无害但留下僵尸 token）。**原稿的"实测无溢出"不成立于修复后**：
  它测的是 `注册` 被隐藏的现状。而且该 header 是 `flex-wrap`（`app/page.tsx:70`），
  真正的风险是**换行**而不是横向溢出，`scrollWidth === innerWidth` 这条判据永远抓不到它。
  验收必须补：390px 下 `header` 的 `getBoundingClientRect().height` 仍为单行高度，
  失败时的最小回退是给注册按钮加 `px-2`（不要删任何导航项，那会把缺陷 1 修成缺陷 3）。
- **缺陷 2**：把 `symbol` 定为唯一规范形有三条支撑——① 表级唯一约束
  （`models/instrument.py:20`），② 后端 `_load` 的 `symbol == instrument_id.upper()`
  兜底（`instruments.py:39`），③ `&ids=` 批量读路的同款兜底（`:61-74`）。
  故 `/600519.SH` 在整条服务端读路径上都成立，**不需要**任何后端改动。
  **不改 `SymbolRail.onSelect` 签名**是关键取舍：`SymbolRail.tsx:303` 传的是 `id`，
  把它改成传 `instrument` 要同步 5 个测试文件的 props，而 `WorkspaceClient` 手里已有
  `baseRailItems`（`:349-363`），一次 `Map` 查找即可换形——**风险面从 6 个文件降到 1 个**。
  **残留（明确接受）**：历史分享出去的 `/CN%3A…` 仍可访问且不会重定向到规范形，
  同一标的仍存在两条可达 URL。原稿的 B（`redirect()`）会把改动扩散到
  `instrumentResolution` 的 `missing/failed` 三分与 `Suspense` 边界，本次不做；
  该项记为"已知残留"，理由是**新增链接全部规范**已能止血，而重定向属于独立的规范化工程。
- **缺陷 3**：`SiteNav` 的形参形状必须能表达"这一页有没有报告库"，
  否则 `AppShell.tsx:402` 的失败关闭语义会在抽取时丢失。
  `/reports`、`/pricing` 的 header 是**页内标题栏**（`h1 + 副标题`），
  所以 `SiteNav` 只能是 `trailing` 槽里的一个片段，**不能**替代整个 header。
- **缺陷 4-A**：`quoteState` 落在 `RailItem` 上是唯一同时满足三个约束的位置——
  ① 不破坏 `useRailQuotes → RailItem[]` 契约（`rail-quotes.test.tsx:111` 直接 `.map`）；
  ② 缺省 `undefined` 时行为与现在逐像素相同（4 个测试文件渲染 `SymbolRail` 不受影响）；
  ③ 逐行判别，"缺一个不该清空全栏"（`useRailQuotes.ts:30` 的既有语义）得以保留。
  **本次不改 `TIMEOUT_MS`（`api.ts:108`）**：把 8s 调大只会让"看起来在加载"更久，
  而三态一旦可分，"等多久"就不再是正确性问题。顺序不能反。
  旁证（原稿未引）：冷启动慢是**代码里已记录的事实**，不是本次实测的偶发——
  `app/[symbol]/page.tsx:124` 与 `instrumentResolution.ts` 都写着
  「API 冷启动实测 6208–9918 ms，超过 `api.ts` 的 8000 ms 上限」。
- **缺陷 5**：收窄为纯前端有三条理由——① 审计只投诉定价卡片，`/billing/me` 未投诉；
  ② `display_features()` 的 docstring 明确警告"管理台不能调用本函数"
  （`billing_entitlements.py:61-63`），说明该出口已被多方依赖，加语义过滤会扩大影响面；
  ③ 生产实测（见 §一）证明**库里的 `features` 与 `BUILTIN_PLANS` 的种子已不一致**
  （生产 basic 含 `报告库与版本对比`，种子不含；生产 pro 含 `每周期额外赠送…` 两条，
  种子是 `每用户并发 2 个生成`），所以**改种子/加迁移修不了线上**——这一点原稿只从
  原则论证，现在有实测数据支撑（新增 E20）。
  去重规则不要写成"匹配中文散文"，要写成**"该行的数字与某个结构化配额相等则丢弃"**，
  这样管理员以后把文案改成"每天可出 20 份"也仍然命得中；
  纯函数必须有单测（`billing-components.test.tsx` 现有 3 个 `features` 夹具可直接复用）。
  **注意免费版同样重复**：生产 free 的 `每日 3 次研究报告` 与 `planBullets` 的 `每日报告 3`
  是一句话两遍，而免费版正是"当前默认"那张卡——两处问题叠在同一张卡上。

### 四、实施顺序（按风险，不按缺陷编号）

1. **缺陷 5**（纯文案 + 纯前端纯函数，零运行时风险）
2. **缺陷 1**（两个 class token，独立可验）
3. **缺陷 2**（1 个函数 + 3 处替换，不动 `SymbolRail` 契约）
4. **缺陷 3**（新组件，依赖 1 已把 `UserMenu` 稳定；只在 4 个公开页接入）
5. **缺陷 4-A**（`quoteState` 单字段，不动签名）→ 再 **4-D**（落地页补列，独立提交）

**不可合并项**：4-A 与 4-D 必须两次提交（表现 vs 缺列）；缺陷 5 的"去重"与
"文案"可以合并（同一屏、同一验收）；缺陷 1 不能与缺陷 3 合并——前者改 `UserMenu` 内部、
后者改导航项集，合并后 390px 的换行判据两个变量同时动，无法归因。

**合并冲突面**（原稿说"3 与 4 都会触碰 `AppShell.tsx`"）：按本结论的 4-A，
`AppShell.tsx` **完全不被 4-A 触碰**（不需要传 `loading`），该冲突消失；
唯一交叉点是 `WorkspaceClient.tsx`——2 改 `:433`、4-A 改其消费的 `useRailQuotes.ts`，
两个 hunk 不重叠。

### 五、评审补证（原稿缺失、本次新增的引用）

| 编号 | 证据 | 位置 |
|---|---|---|
| E20 | 生产套餐 `features` 已与 `BUILTIN_PLANS` 种子不一致 ⇒ 改种子/迁移修不了线上 | `curl /api/v1/billing/plans` 实测（见 §一）；对照 `billing_plans.py:74/88-123` |
| E21 | 冷启动慢是代码内已记录的事实（6208–9918 ms > 8s 上限），非偶发 | `app/[symbol]/page.tsx:124`、`instrumentResolution.ts` 顶部注释、`api.ts:108` |
| E22 | `SymbolRail` 的 `loading` 是**整栏替换**骨架 ⇒ 传它会造"整栏闪断"新回归 | `SymbolRail.tsx:206-211` |
| E23 | 三态在既有数据里已可分辨：`undefined`=未返回、`null`=失败 | `useRailQuotes.ts:28-31`、`:90-91` |
| E24 | `useRailQuotes` 返回 `RailItem[]` 被测试直接 `.map` ⇒ 改签名即破坏契约 | `rail-quotes.test.tsx:111`；另 `:277/:307`、`symbol-rail-generated.test.tsx:115`、`permission-trimming.test.tsx:76`、`review-regressions.test.tsx:305` |
| E25 | `symbol` 表级唯一 ⇒ 规范形合法 | `api/app/models/instrument.py:20` |
| E26 | 落地页命令面板是第 3 个 id 出口 | `LandingSearch.tsx:56`、`CommandPalette.tsx:103`、`AppShell.tsx:563` |
| E27 | `web/app` 下自写 header 共 8 处（billing 族 4 处 + `/arena` 无 header） | `findstr /S /C:"<header"` 实测（见 §2.3） |
| E28 | `reportLibrary` 能力门必须随 `SiteNav` 迁移，否则重造死链 | `AppShell.tsx:402`、`:576-580` |

### 六、最终裁定

**按 §三 表格实施；`## 6 推荐方案` 中原有的 5 条推荐，缺陷 1、3、5 维持（5 收窄为纯前端），
缺陷 2 由「4 处替换」改为「3 处替换 + 不改 `SymbolRail` 契约」，
缺陷 4 的「传 `loading` 给 `SymbolRail`」整条作废，改为 `RailItem.quoteState` 单字段三态。**
其余判断（不动后端行情、不动路由、不改 `purchasable` 判定、不改 `admin_billing` 出口、
缺陷 4 先三态后补列并分两次提交）全部维持。

---

## 实施过程发现的方案缺陷

> 本节由实施节点追加。逐条记录「按分析报告原样实施会出什么问题」，以及实际采用的修法。
> 编号 P-1 起，与上面的缺陷编号无关。

### P-1（缺陷 4-A）评审裁定的 `quoteState` 只覆盖选中行，漏掉审计现场那一栏

**原方案**：`RailItem` 增 `quoteState`，由 `useRailQuotes` 按 `data[id] === undefined /
null / 有值` 赋值，`SymbolRail.tsx` 逐行渲染三态。

**照做后的问题**：`useRailQuotes` 的 `map` 有两个分支——**选中行**走 `selectedRow()`，
其余行走的是一个"拿不到 quote 就 `return item`"的早返回。原方案只描述了赋值规则，没说清
两个分支都要赋值。若只改 `selectedRow`，那么：

- 审计里「平台精选三项长期 `— —`」的那三行**恰恰不是选中行**（选中的是右栏打开的那个标的）；
- 它们会保持 `quoteState === undefined` ⇒ 渲染分支落回旧行为 ⇒ **本缺陷一点没修**。

**实际修法**：两个分支都必须赋值。非选中行按 `quotes.data === undefined → 'loading'`、
`这一只是 null → 'failed'`、有值 `→ 'live'` 判定。这条判据依赖 `loadRailQuotes` 的既有
语义（`catch { return [id, null] }`），零新增请求。

**教训**：三态的赋值点必须与**渲染点一一对应**。只在一处赋值，而渲染点在两处，就会出现
"看起来修了、审计现象没变"的假修复 —— 与评审 §2.1 否掉原方案的理由（假修复）同型。

### P-2（缺陷 4-A）选中行的 `quoteState` 不能在 `quote === undefined` 时提前返回

**原方案的隐含写法**（也是我第一次的实现）：为了标 `loading`/`failed`，对
`quote === undefined` 与 `=== null` 各写一个早返回，原样 `{ ...item, quoteState }` 返回。

**照做后的问题**：这**绕过**了 `selectedRow()` 原有的"取不到就清空旧值"语义，于是
`rail-quotes.test.tsx:223` 的既有用例当场变红：

```text
首次失败且quote缺失时清除旧item价格、涨幅与口径
Expected element to have text content: —
Received: 999.00
```

它守的是"选中行不展示陈旧价格"。早返回把 `last: 999` 原样带出，等于用修复引入回归。

**实际修法**：不早返回。保留原有的四字段赋值（`last / changePct / source / adjust` 都
以图表或报价为准、取不到即清空），只把 `quoteState` 用三元挂上去：

```ts
quoteState: quote === undefined ? 'loading' : quote === null ? 'failed' : 'live'
```

**教训**：新增状态位应该是**附加**在既有赋值之上，而不是另开一条返回路径。凡"为了加字段
而提前 return"，都要先问它绕过了哪条既有语义。

### P-3（缺陷 2）`instrumentHref` 的入参不能只要求 `Pick<Instrument,'id'|'symbol'>`

**原方案**：`instrumentHref(instrument: Pick<Instrument, 'id' | 'symbol'>)`。

**照做后的问题**：三个调用点里有两个**手里没有 instrument 对象**，只有 id：

- `LandingSearch.tsx:56` 的 `onSelectInstrument={(instrumentId) => …}`（`CommandPalette`
  的回调契约只给 id）；
- `WorkspaceClient.tsx` 的 `selectInstrument(instrumentId)`（`SymbolRail.onSelect` 只给 id）。

对着这个签名，这两处只能写成 `instrumentHref({ id, symbol: undefined as never })`
之类的伪对象，类型上说得过去、语义上是骗编译器。

**实际修法**：签名放宽为 `{ id: string; symbol?: string | null }`，并新增内部纯函数
`symbolFromInstrumentId()`：有 `symbol` 用 `symbol`，没有就按 `市场:symbol` 从 id 派生
（无 `:` 时原样返回，避免切坏裸 symbol）。这样：

- `WorkspaceClient` 仍按评审要求**不改 `SymbolRail.onSelect` 契约**，用 `baseRailItems`
  建 `Map<id, symbol>` 就地换形（有表就查表，表里没有才派生）；
- `LandingSearch` 两处直接 `instrumentHref({ id })`，不需要伪对象。

**残留（明确接受）**：派生规则是"截掉第一个冒号之前的部分"。当前主键恒为
`市场:symbol` 两段式（`CN:600519.SH` / `US:AAPL`），所以成立；若将来出现三段式主键
（例如 `US:XNAS:AAPL`），这条兜底会退化 —— 但它只在"只有 id"的调用点生效，有
`symbol` 时永远优先用 `symbol`。

### P-4（缺陷 3）`SiteNav` 需要一个新的 a11y 文案键，且两页的 header 不能整体替换

**原方案**：「抽 `SiteNav.tsx`：一份 `NAV_ITEMS` + 可选 `trailing` 插槽，四个页面统一使用」。

**照做后的问题**：

1. `/reports`、`/pricing` 的 `<header>` 是**页内标题栏**（`h1` + 副标题），整块替换会把
   标题挤掉。原方案已提到这点，但"可选 `trailing` 插槽"这个形状会诱导调用方把
   `ThemeSelect` / `UserMenu` 也塞进来，从而再造一份顺序不同的列表。
2. `<nav>` 需要一个可朗读的名字。仓库既有 `copy.a11y.railNav` / `reportNav`，但没有
   `siteNav`；不补这个键就只能写死中文串，违反"文案集中管理"的既有约定。

**实际修法**：

- `SiteNav` 只产出**导航项**（定价 / 竞技台 / 报告库），不接管主题与账号入口；三个公开页
  把它插在原来手写链接的位置，`/reports` 与 `/pricing` 的「回到首页 / 订阅中心 / 返回」
  这些**页内**动作原样保留（它们不是全局导航）。
- 新增 `copy.a11y.siteNav = '站点导航'`。
- 能力门用 `reportLibrary?: boolean`，缺省 `true`；`AppShell` 显式传
  `features?.reportLibrary === true`（**失败关闭**，与 U1 的判据同形）。

**顺带发现的文档偏差**：评审 §2.3 记 `AppShell` 的报告库判据在 `:402`，实际实施时该行
在 `SiteNav` 抽取后消失 —— 判据并未丢失，只是搬到了 `SiteNav` 的入参上，并由
`web/tests/site-nav.test.tsx` 用一条正则把它钉住。

### P-5（缺陷 5）`marketingFeatures()` 不能只当成"再过滤一遍 `cap:`"

**原方案**：「新增纯函数 `marketingFeatures(plan)` 丢掉与 `dailyReportLimit` /
`dailyDeepAskLimit` / `periodGrant*` 同义的散文」。

**实施时才明确的两条边界**（否则会误伤或漏掉）：

1. **必须保留 `cap:` 过滤**。`isDisplayFeature()` 是上一个缺陷
   （`pricing-capability-token-leak`）留下的第二道护栏，新函数若只做"同义去重"而不再
   丢 `cap:`，会让机读记号重新上屏 —— 那是把一个已修复缺陷修回来。
2. **去重判据必须是"这行的数字命中本卡某个配额"**，不能是"这行里出现数字"。反例已在
   生产数据里：高级版有 `每用户并发 2 个生成`，而 `pro` 的配额是 `100 / 200 / 50 / 100`
   —— 2 不命中任何配额，所以它必须留下。若写成"有数字就丢"，这条合法卖点会被吃掉。

**实际修法**：`structuredQuotas()` 只收集 `> 0` 的配额（`0` = 不提供、`-1` = 不限量，
都不会以数字形态出现在散文里），`marketingFeatures()` 依次做 `cap:` 过滤 → 空白/重复
过滤 → 数字命中过滤，并保持原有顺序。四条断言分别覆盖：同义丢弃、无关保留、纯函数不
改入参、免费版那句「每日 3 次研究报告」也只出现一次。

**一处与预期不同的观察**：免费版的重复是**"结构化 `每日报告 3`" vs "散文 `每日 3 次研究报告`"**，
两者文案形态不同（一个有空格、一个没有），靠字符串比较必然漏 —— 按数字命中才可靠。

### P-6（缺陷 4-A，**终审新增**）三态必须按“本批真的发过请求”设闸，否则批外行被伪造为 failed

**原实现**：`useRailQuotes` 的非选中行一律写
`quoteState: data === undefined ? 'loading' : 'failed'`。

**漏掉的边界**：`ids` 只取前 `MAX_QUOTE_TARGETS`（12）只，`loadRailQuotes` 也只查这 12 只。
于是第 13 行起在 `data` 里**永远是 `undefined`**：请求在路上时渲染骨架，请求回来后 `data`
不再是 `undefined`，被判成 **`failed`**，界面上还挂出「行情暂时取不到（可能超时），稍后会自动
重试」的 title —— **而这一行从未被请求过**。

这比修复前的 `—` 更糟：旧行为只是信息不足，新行为是**主动给出一条假的失败原因**。缺陷 4 的
核心诉求是「让用户能判断要不要等」，而这里会教用户对一只本来有行情的标的白等或白失望。

**实际修法**（已并入本次提交）：`useRailQuotes` 增 `requestedIds = new Set(ids)`，三态只对
批内行赋值；`selectedRow()` 增 `requested` 形参，批外的选中行同样不标三态（回落旧行为）。
批外行保留修复前的 `—`，与「上限之外的标的留待下次取」的既有语义一致。

**回归护栏**：`rail-quotes.test.tsx` 新增 `缺陷 4-A：批外行的三态（不得虚构 loading / failed）`
—— 13 行标的下断言第 13 行 `quoteState` 为空，且该 id 从未出现在 `api.quote` 的调用记录里。
该用例先在旧实现上**变红**（实测 `expected '' to be 'failed'`）才动源码，符合 CLAUDE.md §七
「修 bug 必须先写一个能稳定复现该 bug 的测试用例」。

**顺带修正**：`SymbolRail.tsx` 涨跌幅那一行把 `className` 与 `title` 压在同一行，达 139 列，
超过仓库 `.prettierrc` 的 `printWidth: 118`，已折成多行属性（无行为变化）。
