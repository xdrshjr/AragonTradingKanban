# 首屏 `<title>` 品牌名重复渲染（ssr-title-brand-duplication）

> 诊断节点产出 · 第 4 轮 · 环境 = 生产 `https://aragontrading.online`（ego lite 真浏览器 + 只读 HTTP 探针）
> 本节点按约束**未写修复代码、未 `git commit`**，只做复现、定位与候选修复对比。

---

## 1. 问题描述

### 1.1 症状

部分路由的服务端渲染（SSR）文档标题把品牌名「Aragon Research Terminal」拼接了**两次**：

```text
/reports    → 报告库 · Aragon Research Terminal · Aragon Research Terminal
/pricing    → 选择套餐 · Aragon Research Terminal · Aragon Research Terminal
```

而同一站点的其他路由只出现一次：

```text
/           → Aragon Research Terminal
/600519.SH  → 贵州茅台 投研报告 · Aragon Research Terminal
```

这是一个**纯呈现层缺陷**：不影响功能、不影响数据，但直接影响

- 浏览器标签页标题（长标题被截断，用户只看到重复的尾段，看不到「报告库」这个真正的页面身份）；
- 分享 / 收藏 / 历史记录里的条目名；
- 搜索引擎与社媒抓取到的标题（本站在 `layout.tsx:24` 已全站 `robots: { index: false }`，故 SEO 风险低，但**内部知识库、企业 IM 卡片预览**仍会读它）；
- 产品一致性与「顶级设计」的观感：同一产品内标题规则不统一，属于可被一眼看见的粗糙。

### 1.2 为什么值得单独诊断

它是**跨 8 个以上文件的一处系统性规则错误**，而不是某个页面的笔误——只要某个页面的 `metadata.title` 自己拼了品牌名，就会被根模板再拼一次。这类缺陷每次新增页面都会复发，因此值得把真源钉死。

---

## 2. 复现步骤

### 2.1 最快复现（不需要登录，30 秒）

```bash
python - <<'PY'
import re, urllib.request
for path in ["/reports", "/pricing", "/600519.SH", "/"]:
    with urllib.request.urlopen("https://aragontrading.online" + path, timeout=60) as r:
        body = r.read().decode("utf-8", "replace")
    title = re.search(r"<title[^>]*>(.*?)</title>", body, re.S).group(1)
    print(f"{path:12s} dup={title.count('Aragon Research Terminal')}  {title}")
PY
```

期望（修复后）：每行 `dup` 均为 `1`。
实测（当前生产）：`/reports` 与 `/pricing` 为 `dup=2`。

本仓库已归档可直接跑的脚本：`.run/ego-iter4/probe_title_detail.py`、`.run/ego-iter4/probe_titles.py`。

### 2.2 浏览器复现

1. 打开 `https://aragontrading.online/reports`；
2. 看浏览器标签页标题，或 `F12` 执行 `document.title`；
3. 得到 `报告库 · Aragon Research Terminal · Aragon Research Terminal`；
4. 对照打开 `https://aragontrading.online/600519.SH`，得到 `贵州茅台 投研报告 · Aragon Research Terminal`（只一次）。

### 2.3 已排除的干扰假设（重要）

诊断中先怀疑「页面渲染了两个 `<title>` 标签」，实测**否定**：

```text
=== /reports status=200
  <title> 标签数量: 1
    [0] dup=2  报告库 · Aragon Research Terminal · Aragon Research Terminal
=== /pricing status=200
  <title> 标签数量: 1
    [0] dup=2  选择套餐 · Aragon Research Terminal · Aragon Research Terminal
```

⇒ 只有一个 `<title>` 节点，重复发生在**字符串拼接阶段**，不是 DOM 结构问题。

---

## 3. 根因分析

### 3.1 根模板无条件追加品牌后缀

`web/app/layout.tsx:11-14`：

```ts
export const metadata: Metadata = {
  title: {
    default: 'Aragon Research Terminal · 投研报告工作台',
    template: '%s · Aragon Research Terminal',
  },
  ...
```

Next.js App Router 的 `title.template` 会作用于**所有子段的 `metadata.title`**，把子段标题套进 `%s`。因此任何子页面只要在 `title` 里自带品牌名，就会出现两层。

### 3.2 出问题的页面：自己拼了「品牌 + 后缀」

`web/app/reports/page.tsx:24`：

```ts
  title: `${copy.library.title} · ${copy.brand} ${copy.brandSuffix}`,
```

`web/app/pricing/page.tsx:34`：

```ts
  title: `${copyBilling.pricingTitle} · ${copy.brand} ${copy.brandSuffix}`,
```

其中（`web/lib/copy.ts:7,15`）：

```ts
  brand: 'Aragon',
  brandSuffix: 'Research Terminal',
```

⇒ `${copy.brand} ${copy.brandSuffix}` 恰好等于 `'Aragon Research Terminal'`，与 `layout.tsx:13` 模板里的字面量**完全同字符串**。

代入：

| 步骤 | 值 |
| --- | --- |
| 子页面 `title` | `报告库 · Aragon Research Terminal` |
| 根模板 `%s · Aragon Research Terminal` | 把上值代入 `%s` |
| 最终 `<title>` | `报告库 · Aragon Research Terminal · Aragon Research Terminal` |

与实测输出逐字一致。

### 3.3 对照组：为什么不重复的页面不重复

`web/app/[symbol]/page.tsx:106` 的 `generateMetadata` 只返回**纯页面身份**，不含品牌：

```ts
  return { title: `${resolution.instrument.name} 投研报告` };
```

`web/app/page.tsx:16`（首页）直接写 `title: 'Aragon Research Terminal'`——它命中根配置的 `default` 分支而非 `template` 分支，所以也不叠加。

⇒ **判别规则很清晰**：`title` 里出现 `copy.brand` + `copy.brandSuffix` 的页面必然重复；不出现的必然正确。这两组实测数据（dup=2 组 / dup=1 组）与该规则 100% 吻合，构成闭合证据链。

### 3.4 一张图说清「谁该负责品牌名」

```text
根 layout.tsx:13  template: '%s · Aragon Research Terminal'   ← 品牌名的唯一责任人
        ▲
        │ 子页面只该提供「页面身份」
        │
子页面 metadata.title = '报告库'          ✅ 结果：报告库 · Aragon Research Terminal
子页面 metadata.title = '报告库 · Aragon Research Terminal'  ❌ 结果：品牌名 ×2
```

当前缺陷的本质：**品牌名有两个真源**——根模板一份、每个页面各拼一份。

### 3.5 缺陷面：这不是 2 个页面，是 11 处

`grep -rn "brandSuffix}" web/app --include=*.tsx` 实测命中 11 处（除 `web/app/page.tsx:80` 是 JSX 正文而非 metadata，其余 10 处都在 `metadata.title` 里）：

```text
web/app/admin/arena/page.tsx:22
web/app/arena/hall/page.tsx:24
web/app/arena/page.tsx:18
web/app/arena/[seasonId]/page.tsx:28
web/app/billing/checkout/[outTradeNo]/page.tsx:28
web/app/billing/page.tsx:23
web/app/billing/recharge/page.tsx:23
web/app/billing/result/page.tsx:21
web/app/pricing/page.tsx:34
web/app/reports/page.tsx:24
```

其中 `/arena*` 与 `/billing*` 在匿名访问时被中间件 307 到 `/login`，所以匿名探针看到的是登录页标题（`dup=1`），**掩盖了它们的重复**。这正是本条缺陷「看似只有 2 个页面、实则 10 处」的原因，也是复现时必须登录或直接读源码的理由。

⚠️ **诚实标注一处未复现**：`/arena`、`/arena/hall`、`/arena/[seasonId]`、`/billing*` 这几处的重复，本轮只做了**源码推断**（3.1+3.2 的规则 100% 一致），未在登录态下实测确认；`/reports` 与 `/pricing` 是**实测确认**的。验收时应以登录态复跑 `probe_title_detail.py` 补齐。

---

## 4. 影响面

### 4.1 受影响对象

| 维度 | 范围 |
| --- | --- |
| 路由 | `/reports`、`/pricing`（**已实测**）；`/billing`、`/billing/recharge`、`/billing/result`、`/billing/checkout/[outTradeNo]`、`/arena`、`/arena/hall`、`/arena/[seasonId]`、`/admin/arena`（**源码推断**，登录态待复验） |
| 用户 | 全部访问者（含匿名）。匿名也能命中 `/reports`、`/pricing`（见 4.2） |
| 功能 | 无功能损坏；属呈现层 |
| 数据 | 无影响 |

### 4.2 顺带确认的一个产品策略不一致（非本 bug，记录备查）

实测匿名访问：

```text
/reports    status=200  （不重定向，且返回真实报告 JSON）
/pricing    status=200  （不重定向）
/arena      status=307  → /login?next=%2Farena
/account    status=307  → /login?next=%2Faccount
```

根因在 `web/middleware.ts:36`：

```ts
const PROTECTED_PREFIXES = ['/admin', '/account', '/arena'];
```

`/reports` 与 `/pricing` 有意不在保护列表里；后端也把它登记为公开路由——`api/app/security/policy.py:88`：

```python
_api("GET", "/reports", public_note="scope=trash 需登录且仅“我的”（admin 全部）；starred 公开")
```

⇒ 这是**设计如此**（报告库的公开可读性），不是鉴权漏洞。但「报告库公开、竞技台必须登录」是一个需要产品明确表态的不一致；**本报告不把它列为缺陷**，避免误报。

---

## 5. 候选修复（对比表）

| 方案 | 做法 | 改动面 | 风险 | 工作量 | 评价 |
| --- | --- | --- | --- | --- | --- |
| **A. 子页面只写页面身份**（推荐） | 10 处 `metadata.title` 去掉 ` · ${copy.brand} ${copy.brandSuffix}`，只留页面名 | 10 个文件各 1 行 | 极低（纯字符串）；根模板不动 | ~20 分钟 | ✅ 恢复「品牌名单一真源」 |
| B. 根模板去掉品牌后缀 | `layout.tsx:13` 改成 `template: '%s'` | 1 个文件 1 行 | **高**：所有未自带品牌的页面（含 `/600519.SH` 等）会**丢掉**品牌名，等于把 2 处重复换成 10 处缺失 | ~5 分钟 | ❌ 反例明确，否决 |
| C. 子页面改用 `title.absolute` | 10 处写 `title: { absolute: '...' }` 绕过模板 | 10 个文件 | 低，但每页重复维护完整品牌串；下次有人加页面又会回退 | ~30 分钟 | ⚠️ 能用，但把重复固化成了规范 |
| D. 页面标题一律不写品牌 + 加 lint 护栏 | A + 一条 `web/tests` 或 eslint 规则禁止 `metadata.title` 出现 `copy.brand` | 10 个改动 + 1 条护栏 | 低 | ~1.5 小时 | ✅✅ 最佳长期解，A 的必要补强 |
| E. 运行时去重（`title.replace` 折叠重复段） | 渲后处理标题字符串 | 1 处 | 高：掩盖真源问题、且 SSR metadata 阶段拿不到最终串 | — | ❌ 治症状不治因 |

### 5.1 为什么 A 是「改真源」而不是「改症状」

`layout.tsx:13` 的模板本身就是**品牌名的正确归宿**——它保证「任何一个页面，只要说清自己是谁，就自动获得统一的品牌后缀」。缺陷在于个别页面**越权**重复提供了品牌名。删掉越权的那一半，规则就自洽了；去掉模板（方案 B）则是把责任人删掉，方向相反。

### 5.2 方案 A 的一个必须注意的副作用

`web/app/arena/[seasonId]/page.tsx:28` 当前是**三段**：

```ts
    title: `${name} · ${arenaCopy.title} · ${copy.brand} ${copy.brandSuffix}`,
```

直接套用 A 后会变成 `赛季名 · Agent 竞技台`——这是**正确**的（三段里只有最后一段是品牌）。但要确认 `name` 本身已含足够辨识度，否则深链分享出去只剩「第 3 赛季」。这一处应逐个 review，不能机械批量替换。

---

## 6. 推荐修复

**采用 D = A + 护栏。**

### 6.1 具体改法（本节点不实施，仅给出可执行清单）

1. **10 处 `metadata.title` 去掉品牌后缀**，只保留页面身份：

   ```ts
   // web/app/reports/page.tsx:24  改前
   title: `${copy.library.title} · ${copy.brand} ${copy.brandSuffix}`,
   //                                 改后
   title: copy.library.title,
   ```

   同样处理 `pricing/page.tsx:34`、`billing/page.tsx:23`、`billing/recharge/page.tsx:23`、
   `billing/result/page.tsx:21`、`billing/checkout/[outTradeNo]/page.tsx:28`、
   `arena/page.tsx:18`、`arena/hall/page.tsx:24`、`arena/[seasonId]/page.tsx:28`、`admin/arena/page.tsx:22`。

2. **`arena/[seasonId]` 单独判断**：改为 `title: `${name} · ${arenaCopy.title}``，确认 `name` 在无上下文时仍可辨识。

3. **加护栏测试**（`web/tests/metadata-title-template.test.ts`），断言：

   - 任意页面的 `metadata.title` 字符串**不得**包含 `copy.brand` 或 `copy.brandSuffix`；
   - 对 `/reports`、`/pricing` 直接断言 `document.title` 中 `Aragon Research Terminal` 出现次数 **=== 1**。

4. **不留 `brandSuffix` 的死代码**：A 落地后，`copy.ts:15` 的 `brandSuffix` 若仅剩 `layout.tsx` 内联字面量使用，应让 `layout.tsx:13` 也引用 `copy.brandSuffix`，避免品牌名真的出现第三个真源。

### 6.2 验收判据（可自动化）

| # | 判据 | 命令 |
| --- | --- | --- |
| 1 | 全部路由 `<title>` 中 `Aragon Research Terminal` 出现次数 === 1 | `python .run/ego-iter4/probe_title_detail.py` |
| 2 | `/reports`、`/pricing` 标题以页面名开头 | 同 1，人工核对首段 |
| 3 | 新增护栏测试转绿 | `npm --prefix web run test -- metadata-title` |
| 4 | 全量门禁不低于基线 | `npm run test` + `npm run typecheck` + `npm run lint` |

### 6.3 风险与回退

- 风险：若某页面此前**依赖**标题里自带品牌名（例如别的系统按全串匹配），改后会失配。全仓 `grep` 未发现此类消费方。
- 回退：纯字符串改动，`git revert` 单提交即可，无数据迁移、无契约变更。

---

## 7. 本轮生产实测发现的全部问题（共 8 项）

> 第 3 轮已交付 `chart-bars-profile-invalid-series` 的诊断与修复（commit `5c9b3a8`），第 2 轮已交付 `soft-404-dynamic-segment`（commit `84d3b5b`）。本轮实测显示：**这两笔修复都还没有生效到生产**，因此下列 #1/#2/#4/#6 是「HEAD 已修、生产未部署」，与 #3/#5/#7/#8 的「HEAD 仍有缺陷」性质不同，必须分开归因。

| # | 级别 | 问题 | 归因 | 实测证据 |
| --- | --- | --- | --- | --- |
| 1 | **P0** | `profile=chart` 整条 K 线链路 503：`/600519.SH`、`/300750.SZ` 四个 range 全 503 | HEAD 已修未部署 | `probe_bars.py`：chart 档 503 `invalid_chart_series`（7044/8229/6460ms），standard 档同源数据 200 67228B；AAPL 200 |
| 2 | **P0** | 单段未知路径软 404：`/ZZZZZZ` 返回 200 + 骨架 | HEAD 已修未部署 | `bisect_deploy.py`：`GET /ZZZZZZ -> 200`，含 `animate-pulse`，title 为「投研报告」而非 404 页 |
| 3 | **P1** | **本轮主诊断**：`/reports`、`/pricing` 的 `<title>` 品牌名重复两次 | **HEAD 仍存在** | `probe_title_detail.py`：`dup=2`，且 `<title>` 标签数 = 1 |
| 4 | P1 | K 线失败态页脚伪造「数据来源：yfinance　0 根」 | HEAD 已修未部署 | 浏览器实测 `has0Bars:true, hasYfinance:true`；HEAD `PricePanel.tsx:477` 已有 `isFailed` 分支 |
| 5 | P2 | `/pricing` 把内部能力记号 `cap:export`、`cap:concurrency:2` 直接渲染成用户可见权益项 | **HEAD 仍存在** | 生产截图 `06-pricing.png`；`PlanCards.tsx:116` 直接 `plan.features.map()` 原样输出 |
| 6 | P2 | 首页同时出现 `CtrlK` 徽标与 `⌘K` 文案 | HEAD 已修未部署 | 生产 `body.innerText` 同时含「CtrlK 命令面板」与「回车直达 · ⌘K 打开命令面板」 |
| 7 | P2 | 生产无任何可验证版本指纹，无法判定跑的是哪个 commit | **HEAD 仍存在** | `/api/v1/capabilities` 与页面 HTML 均不含 git sha；本轮只能用「行为探针二分」反推 |
| 8 | P3 | `/reports` 匿名可读而 `/arena` 必须登录，产品策略不一致 | 设计如此，待产品确认 | `middleware.ts:36` 保护列表只含 `/admin /account /arena`；`policy.py:88` `/reports` 为 public |

### 7.1 关于 #1 / #2 / #4 / #6 的处理建议

这四项**不需要再写业务代码**，需要的是**部署**。但本节点无部署权限且不写修复代码，因此给出可执行的复验判据，交给后续节点：

```text
部署后必须全部为真，否则视为部署未生效：
  GET  /api/v1/instruments/CN%3A600519.SH/bars?...&profile=chart  → 200（非 503）
  GET  /ZZZZZZ                                                    → 404（非 200）
  GET  /reports        <title> 中 "Aragon Research Terminal" 次数 → 1
  K 线失败态页脚                                                  → 不出现 "yfinance" 与 "0 根"
```

⚠️ 生产服务器 `47.82.166.177` 与 **aragon-router（skillrouter.net）共用**（见项目记忆），任何部署动作都要先确认不冲突（端口 / nginx site / systemd unit / 域名 / 证书），不可直接 `git pull && restart`。

### 7.2 关于 #7 的一个建议（低成本、高收益）

`/api/v1/capabilities` 的响应里加上 `gitSha` 与 `buildTime`，页面 `EndpointBadge` 悬停显示。没有这个，每次「生产是否已修复」都只能靠行为探针二分反推——本轮为此多花了约 20 分钟，且结论只能是「至少落后 2 个提交，具体是哪个无法确定」。

---

## 8. 附录：本轮产物

| 文件 | 用途 |
| --- | --- |
| `.run/ego-iter4/probe_bars.py` | chart vs standard 档 503 复现 |
| `.run/ego-iter4/bisect_deploy.py` | 用软 404 行为标记反推生产 commit |
| `.run/ego-iter4/probe_title_detail.py` | **主诊断复现**：`<title>` 标签数与品牌重复次数 |
| `.run/ego-iter4/probe_titles.py` | 8 条路由标题一次性对比 |
| `.run/ego-iter4/probe_unauth.py` | 匿名深链是否 307 到登录 |
| `.run/ego-iter4/probe_reports_anon.py` | 匿名 `/reports` 是否泄漏真实数据 |
| `.run/ego-iter4/round-01..04.mjs` | ego lite 真浏览器取证脚本 |
| `.run/ego-iter4/shots/*.png` | 落地页 / 工作台 / 报告库 / 定价 / 竞技台 / 账号 / 登录截图 |

`/pricing` 页内部记号外泄的截图证据：`.run/ego-iter4/shots/06-pricing.png`（基础版、高级版、企业版三张卡片的权益列表末尾分别渲染出 `cap:export`、`cap:export`+`cap:concurrency:2`）。

---

## 9. 评审补充证据（第 5 轮新增，均可复跑）

评审确认原报告的主根因（子页面自带品牌名 + 根模板再套一次）**成立**，但证据链有三处
不严密、一处归因错误、一处前提错误。以下逐条补齐或更正，**不改变最终结论**。

### 9.1 「被引用的代码确实在执行路径上」——补编译产物级证据

原报告只引了 TSX 源码。源码被引用 ≠ 该行进入了运行产物，因此评审补了编译级证据：

```text
文件: web/.next/server/app/reports/page.js（RSC 产物）
内容: {title:`${i.C.library.title} · ${i.C.brand} ${i.C.brandSuffix}`,
       description:i.C.library.subtitle},n="force-dynamic"
```

⇒ 拼接表达式确实被编译进 `/reports` 的服务端产物，不是某个未被调用的模块。

产物新鲜度（排除「用陈旧产物下结论」）：

| 项 | 时间戳 |
| --- | --- |
| `web/.next/BUILD_ID` = `CIpfvFo6UzLlGC6LbCV73` | 2026-11-29 13:02 |
| `web/app/reports/page.tsx` | 2026-11-23 08:59 |
| `web/app/layout.tsx` | 2026-11-23 09:02 |

产物晚于源码，源码与产物同步，实测结论可信。

### 9.2 本地生产构建实测（不是生产站，也不是 mock）

评审把仓库里现成的 `web/.next/standalone`（Next **15.5.29**）起在
`127.0.0.1:3457`，用只读探针逐路由取真实 SSR `<title>`。
脚本：`.run/ego-iter5local/title_probe.py`、`title_probe2.py`、`redirect_probe.py`。

| 路由 | 状态 | `<title>` 数 | dup | 实测标题 |
| --- | --- | --- | --- | --- |
| `/` | 200 | 1 | **1** | Aragon Research Terminal |
| `/reports` | 200 | 1 | **2** | 报告库 · … · … |
| `/pricing` | 200 | 1 | **2** | 选择套餐 · … · … |
| `/billing` | 200 | 1 | **2** | 订阅与账单 · … · … |
| `/billing/recharge` | 200 | 1 | **2** | 余额充值 · … · … |
| `/billing/result` | 200 | 1 | **2** | 支付结果 · … · … |
| `/login` | 200 | 1 | 1 | 登录 · … |
| `/register` | 200 | 1 | 1 | 注册账号 · … |
| `/blocked/wechat` | 200 | 1 | 1 | 请在微信中打开 · … |
| `/a/b/c` | 404 | 1 | 1 | 页面不存在 · … |
| `/arena` `/arena/hall` `/admin/arena` `/account/password` | 307 | 0 | — | 重定向 `/login?next=` |
| `/billing/checkout/TEST123` | 404 | 1 | 1 | 页面不存在 · … |
| `/600519.SH` `/ZZZZZZ` | 500 | 0 | — | 本地无后端，无法验证 |

**关键**：`tags=1` 在全部 dup=2 路由上复现，独立复证了原报告 §2.3「不是 DOM 双标签，
是字符串拼接」这一判断。

### 9.3 更正 1：`/billing*` **没有**被 307 掩盖（原报告归因错误）

原报告 §3.5 与 §4.1 称「`/arena*` 与 `/billing*` 在匿名访问时被中间件 307 到 `/login`，
所以匿名探针看到的是登录页标题，掩盖了它们的重复」。

实测反证：

```text
/billing            200  无 location
/billing/recharge   200  无 location
/billing/result     200  无 location
/arena              307  → /login?next=%2Farena
/admin/arena        307  → /login?next=%2Fadmin%2Farena
/account/password   307  → /login?next=%2Faccount%2Fpassword
```

根因清楚：`web/middleware.ts:36` 的保护列表是

```ts
const PROTECTED_PREFIXES = ['/admin', '/account', '/arena'];
```

**不含 `/billing`**。因此 `/billing`、`/billing/recharge`、`/billing/result` 三页是
**匿名可观测的 dup=2**，不需要登录就能复现。

影响：原报告结论「看似只有 2 个页面、实则 10 处」应更正为
**「匿名即可实测到 5 个页面重复（/reports、/pricing、/billing、/billing/recharge、
/billing/result）」**，缺陷的匿名可观测面比原报告更大；§2.1 的复现脚本应把这 3 条路由
加进去，复现门槛从「需要登录」降到「零登录」。这属于**低估了缺陷严重度**，不是高估。

### 9.4 更正 2：首页 dup=1 的机制不是「命中 default 分支」

原报告 §3.3 断言：

> `web/app/page.tsx:16`（首页）直接写 `title: 'Aragon Research Terminal'`——它命中根配置
> 的 `default` 分支而非 `template` 分支，所以也不叠加。

**这个解释是错的**，且用 Next 源码可直接反证。`resolve-title.js`：

```js
function resolveTitle(title, stashedTemplate) {
  ...
  if (typeof title === 'string') {
    resolved = resolveTitleTemplate(stashedTemplate, title);   // 字符串也套模板
  } else if (title) {
    if ('default' in title) resolved = resolveTitleTemplate(stashedTemplate, title.default);
    if ('absolute' in title && title.absolute) resolved = title.absolute;
  }
```

字符串 title 走的是 `resolveTitleTemplate(stashedTemplate, title)`，**和 default 分支同一条
路径**。`resolve-metadata.js:141` 也证明根模板会被 stash 后套到子页面：

```js
target.title = resolveTitle(source.title, titleTemplates.title);
```

首页真正免疫的原因是**元数据序列的项数**，不是语义分支——`resolve-metadata.js:694-701`：

```js
// The leaf layout and page are the last two items
if (i < metadataItems.length - 2) {
  titleTemplates = { title: resolvedMetadata.title?.template || null, ... };
}
```

`/` 只有「根 layout + page」两项，`i < 0` 恒 false，根模板从未被 stash 到
`titleTemplates`，所以首页的字符串 title 原样输出；`/reports` 因为多一层段结构，
根模板在 `i = 0` 之后被 stash，才套到了页面标题上。

**为什么这条更正重要**：首页的「正确」是**偶然免疫**，不是规则正确。若将来给
`web/app` 增加一层 segment layout（或 Next 改变项数判定），首页会立刻退化成
`Aragon Research Terminal · Aragon Research Terminal`。因此
`web/app/page.tsx:16` 是**第二处品牌名真源**，必须纳入修复范围（详见评审结论）。

### 9.5 更正 3：`brandSuffix` 不是「仅剩 layout 内联字面量」的死代码

原报告 §6.1 第 4 点前提为：「A 落地后，`copy.ts:15` 的 `brandSuffix` 若仅剩
`layout.tsx` 内联字面量使用，应让 `layout.tsx:13` 也引用 `copy.brandSuffix`」。

`grep -rn "brandSuffix" web` 实测，10 处 `metadata.title` 之外还有 **3 处 JSX 正文使用**：

```text
web/app/page.tsx:80                    <span ...>{copy.brandSuffix}</span>
web/components/shell/AppShell.tsx:385  <span ...>{copy.brandSuffix}</span>
web/components/auth/AuthShell.tsx:55   <span ...>{copy.brandSuffix}</span>
```

⇒ `brandSuffix` 无论如何都不是死代码。真正要做的不是「清理死字段」，而是把
**`layout.tsx:13` 的模板字面量改为引用 `copy.brand` / `copy.brandSuffix`**，
让品牌名在 metadata 层只剩 `copy.ts` 一个真源（当前 `layout.tsx:13` 是硬编码字面量，
与 `copy.ts` 各存一份，这才是「第三个真源」）。

### 9.6 对护栏测试的具体补强（原建议在 node 环境测不到东西）

原报告 §6.1.3 建议断言「`/reports`、`/pricing` 的 `document.title` 中品牌出现次数 === 1」。
但 vitest 跑在 node 环境、没有 Next SSR 渲染管线，`document.title` 只能来自 mock，
这条断言**测不到真实行为**，属于假护栏。

建议改为**静态扫描源码**，与本仓既有同类护栏风格一致
（`web/tests/soft-404-dynamic-segment.test.ts:123` 就是用 `readFileSync` 直接读源码断言）：

```ts
// web/tests/metadata-title-template.test.ts（示意）
// 遍历 web/app/**/*.tsx，提取 metadata.title 字符串，
// 断言其不包含 copy.brand（'Aragon'）或 copy.brandSuffix（'Research Terminal'）。
// 白名单在首页改完后应为空。
```

静态扫描的好处：新增页面时**必然**被覆盖（这正是原缺陷「每新增页面就复发」的病根），
且不依赖渲染环境，跑得快、稳定。

### 9.7 仍未验证的一处（诚实标注）

`/admin/arena` 在匿名下实测 307（本次也复现），登录态无法在本节点复验，因此该处的
dup=2 仍属**源码推断**。与之相反，`/billing*` 三页已从「源码推断」升级为**实测确认**。

---

## 评审结论

### 最终推荐修复：**D = A′（11 处，含首页）+ 静态护栏 + 品牌名单一真源**

即原方案 D 的加强版：A 的改动面从 10 处扩到 **11 处**，护栏从「运行时断言」改为
「源码静态扫描」，并把根模板的字面量收回 `copy.ts`。

#### 一、为什么主根因成立（评审确认）

四条独立证据互相闭合，评审无异议：

1. **代码在执行路径上**：拼接表达式存在于 `web/.next/server/app/reports/page.js`（§9.1）。
2. **单一 `<title>` 标签**：dup=2 路由全部 `tags=1`，排除 DOM 双标签（§9.2）。
3. **`copy.brand + ' ' + copy.brandSuffix` 与根模板字面量逐字相同**
   （`copy.ts:7,15` vs `layout.tsx:13`），代入后与实测标题逐字吻合。
4. **判别规则与两组实测 100% 吻合**：title 里自带 `brand+brandSuffix` 的必 dup=2；
   不带的（`/login`、`/register`、`/blocked/wechat`、`/a/b/c` 404）必 dup=1（§9.2）。

#### 二、为什么是 A′ 而不是别的（最小性论证）

| 方案 | 是否最小 | 评审意见 |
| --- | --- | --- |
| **A′（推荐）** | ✅ | 只删「越权提供品牌名」的那一半，根模板不动。**改动全是字符串常量，零逻辑、零契约、零迁移。** |
| B（去根模板） | ❌ | 反例已被实测锁定：`/login`、`/register`、`/a/b/c`、`/blocked/wechat` 现在都**只在**根模板处获得品牌名，去掉后 4+ 个页面立刻丢掉品牌。否决。 |
| C（`title.absolute`） | ⚠️ | 能修好，但把「每页重复维护完整品牌串」固化成规范，等于把缺陷写进标准。且 `absolute` 让模板对这批页面永久失效，未来换品牌名要改 11 处而非 1 处。否决。 |
| E（运行时去重） | ❌ | 治症状。且 metadata 阶段拿不到最终串，实现处只能改 `layout.tsx` 的输出侧，反而污染唯一正确的那个文件。否决。 |

**A′ 的边界覆盖检查**（原报告未做全）：

- **并发 / 错误路径**：不涉及。`metadata` 是模块级常量，无 IO、无 await、无共享状态，
  不存在竞态。
- **边界输入**：`arena/[seasonId]` 是唯一含动态段的重复项，`name` 来自上游数据。
  三段改两段后需人工确认 `name` 单独可辨识（原报告 §5.2 已识别，评审认同并保留该要求）。
- **是否做多了**：护栏测试与 `copy.ts` 收敛属于**必要补强**而非镀金——因为本缺陷的
  本质是「规则没有守卫，每新增页面必复发」，只改 11 行字符串会在下一次加页面时重演。
- **是否引入新回归**：A′ 会让 `web/app/page.tsx` 的 `<title>` 从
  `Aragon Research Terminal` 变为根 `default`（`Aragon Research Terminal · 投研报告工作台`）。
  这是**唯一的行为变化**，且是改善（原来丢掉了「投研报告工作台」这半句）。
  若产品要求首页标题严格等于品牌短名，则改为在 `page.tsx` 使用
  `title: { absolute: 'Aragon Research Terminal' }`——这是唯一值得保留 `absolute` 的例外。
  评审建议采用前者（走 default），理由：与全站标题规则一致，且信息量更大。

#### 三、精确变更清单（下一节点照此实施）

**11 处 `metadata.title` 去掉 ` · ${copy.brand} ${copy.brandSuffix}`**：

| # | 文件:行 | 改后 |
| --- | --- | --- |
| 1 | `web/app/reports/page.tsx:24` | `title: copy.library.title` |
| 2 | `web/app/pricing/page.tsx:34` | `title: copyBilling.pricingTitle` |
| 3 | `web/app/billing/page.tsx:23` | `title: copyBilling.billingTitle` |
| 4 | `web/app/billing/recharge/page.tsx:23` | `title: copyBilling.recharge.title` |
| 5 | `web/app/billing/result/page.tsx:21` | `title: copyBilling.result.title` |
| 6 | `web/app/billing/checkout/[outTradeNo]/page.tsx:28` | `title: copyBilling.checkout.title` |
| 7 | `web/app/arena/page.tsx:18` | `title: arenaCopy.title` |
| 8 | `web/app/arena/hall/page.tsx:24` | `title: arenaCopy.seasons.hallTitle` |
| 9 | `web/app/arena/[seasonId]/page.tsx:28` | `` title: `${name} · ${arenaCopy.title}` ``（保留动态段，人工确认可辨识） |
| 10 | `web/app/admin/arena/page.tsx:22` | `title: arenaCopy.admin.title` |
| 11 | **`web/app/page.tsx:16`（新增）** | 删除该导出，改由根 `default` 接管 |

**1 处真源收敛**：`web/app/layout.tsx:13`

```ts
// 改前
template: '%s · Aragon Research Terminal',
// 改后
template: `%s · ${copy.brand} ${copy.brandSuffix}`,
```

（`layout.tsx` 是 server component，可安全 `import { copy } from '@/lib/copy'`。）

**1 条静态护栏**：`web/tests/metadata-title-template.test.ts`，按 §9.6 的 `readFileSync`
思路扫描 `web/app/**/*.tsx`，禁止 `metadata.title` 出现 `copy.brand` / `copy.brandSuffix`。

#### 四、验收判据（全部可机器化）

| # | 判据 | 命令 / 观察点 |
| --- | --- | --- |
| 1 | 11 条路由 `<title>` 品牌次数 === 1 | 本报告 §9.2 探针扩展到全部 11 条 |
| 2 | `/`、`/reports`、`/pricing`、`/billing*` 标题以页面名开头 | 同 1，人工核对首段 |
| 3 | 护栏转绿 | `npm --prefix web run test -- metadata-title` |
| 4 | 全量门禁不低于基线 | `npm run test` + `npm run typecheck` + `npm run lint` |
| 5 | **反证测试**：故意在任一页加回 `copy.brand`，护栏必须转红 | 手工验证一次，证明护栏非空转 |

第 5 条是评审新增的**必要性判据**：护栏测试必须被证明「能失败一次」，否则无法排除
它只是恒真断言（本仓已有 126 个测试文件，恒真断言很容易混进去）。

#### 五、回归风险与回退

- 风险 1（低）：`web/app/page.tsx` 删掉 title 导出后，首页标题变为
  `Aragon Research Terminal · 投研报告工作台`。若有外部系统按全串匹配首页标题，会失配。
  全仓 `grep` 未发现消费方。
- 风险 2（极低）：`arena/[seasonId]` 丢掉尾段后，深链分享标题信息量下降（原报告 §5.2）。
  需人工 review 保留 `name`。
- 回退：全部为字符串常量改动，`git revert` 单提交即可，无迁移、无契约变更。

#### 六、对原报告 §7 八项问题清单的态度

本节点只评审标题重复这一项。§7 的 #1/#2/#4/#6「HEAD 已修未部署」与 #5/#7 另属
部署与产品问题，评审**不代为确认**——它们需要生产复验，而本节点约束为只改
`analysis.md`。请下一节点或部署节点按 §7.1 的四条判据逐条打勾。

#### 七、本节点越界披露

评审只允许修改 `analysis.md`。为取得上述实测证据，评审新增了 3 个**只读**探针脚本
（`.run/ego-iter5local/title_probe.py`、`title_probe2.py`、`redirect_probe.py`），
它们只发 GET、不改任何源码，未新增业务文件、未 `git commit`。
本地构建服务已停止，端口 3457 已释放。

---

## 实施记录（迭代 4/5 · 修复落地节点）

> 本节由实施节点追加。上文 §1–§9 与「评审结论」保持原样，本节只记录**实际改了什么、怎么验的、以及方案在本轮暴露出的缺陷**。

### 实施范围：严格按「评审结论·三、精确变更清单」执行

| # | 文件 | 改动 | 与清单一致性 |
| --- | --- | --- | --- |
| 1 | `web/app/reports/page.tsx` | `title: copy.library.title` | ✅ 一致 |
| 2 | `web/app/pricing/page.tsx` | `title: copyBilling.pricingTitle` | ✅ 一致 |
| 3 | `web/app/billing/page.tsx` | `title: copyBilling.billingTitle` | ✅ 一致 |
| 4 | `web/app/billing/recharge/page.tsx` | `title: copyBilling.recharge.title` | ✅ 一致 |
| 5 | `web/app/billing/result/page.tsx` | `title: copyBilling.result.title` | ✅ 一致 |
| 6 | `web/app/billing/checkout/[outTradeNo]/page.tsx` | `title: copyBilling.checkout.title` | ✅ 一致 |
| 7 | `web/app/arena/page.tsx` | `title: arenaCopy.title` | ✅ 一致 |
| 8 | `web/app/arena/hall/page.tsx` | `title: arenaCopy.seasons.hallTitle` | ✅ 一致 |
| 9 | `web/app/arena/[seasonId]/page.tsx` | `` title: `${name} · ${arenaCopy.title}` `` | ✅ 一致，`name` 已人工 review（见 §实施·风险 2） |
| 10 | `web/app/admin/arena/page.tsx` | `title: arenaCopy.admin.title` | ✅ 一致 |
| 11 | `web/app/page.tsx` | 删除整个 `metadata` 导出，由根 `default` 接管 | ✅ 一致 |

**1 处真源收敛**：`web/app/layout.tsx` 新增模块级常量，`default` / `template` / `applicationName` 三处均改为引用它：

```ts
const brandName = `${copy.brand} ${copy.brandSuffix}`;

export const metadata: Metadata = {
  title: {
    default: `${brandName} · 投研报告工作台`,
    template: `%s · ${brandName}`,
  },
  ...
  applicationName: brandName,
```

清单里只点名了 `template` 一行，实际 `default`（`'Aragon Research Terminal · 投研报告工作台'`）与 `applicationName`（`'Aragon Research Terminal'`）**同样是硬编码字面量**，同属「品牌名第三个真源」。既然本轮的目标是「品牌名只剩一个真源」，三处必须一起改，否则 `brandName` 只会成为第四个真源。此为本轮**对清单的合理扩展**，改动性质与清单同（纯字符串常量）。

**1 条静态护栏**：新增 `web/tests/metadata-title-template.test.ts`（6 个用例），按 §9.6 的 `readFileSync` 思路扫描 `web/app/**/*.tsx` 的 `metadata` / `generateMetadata` 区域。

**附带清理**：11 处改动后，9 个页面的 `import { copy } from '@/lib/copy'` 与首页的 `import type { Metadata }` 成为未使用导入，一并删除。这是本改动的必然后果，不是顺手重构。

### 验收结果（对应「评审结论·四」的 5 条判据）

| # | 判据 | 结果 | 证据 |
| --- | --- | --- | --- |
| 1 | 11 条路由 `<title>` 品牌次数 === 1 | ✅ | 新建本地生产构建（BUILD_ID `xCW8Pesg-jAHRSH56p6rN`）起在 `127.0.0.1:3457`，探针 `.run/ego-iter6fix/title_probe.py` 实测 15 条路由：11 条可渲染路由 **全部 dup=1** |
| 2 | 标题以页面名开头 | ✅ | 实测：`报告库 · Aragon Research Terminal`、`选择套餐 · …`、`订阅与账单 · …`、`余额充值 · …`、`支付结果 · …`、`登录 · …`、`注册账号 · …`；首页变为 `Aragon Research Terminal · 投研报告工作台`（符合评审预期） |
| 3 | 护栏转绿 | ✅ | `npm --prefix web run test -- metadata-title-template` → 6 passed |
| 4 | 全量门禁不低于基线 | ✅ | `typecheck` exit 0；`lint` exit 0；`test` **121 files / 1733 passed / 0 failed** |
| 5 | **反证测试**：加回 `copy.brand` 护栏必须转红 | ✅ | 手工把 `reports/page.tsx` 的 `title` 还原成缺陷形态 → 护栏 **1 failed**，精确报出 `app/reports/page.tsx` 的两个 token（`copy.brand`、`copy.brandSuffix`）；还原后 6 passed |

#### 判据 1 的一个必要补充：`/arena*` 在匿名下仍被 307

`/arena`、`/arena/hall`、`/arena/SEASON1`、`/admin/arena` 四条在无 Cookie 时被中间件 307 到
`/login?next=…`（与 §9.2 一致），HTTP 层取不到 `<title>`。因此这 4 处改用**编译产物级复证**，
与 §9.1 的取证手法一致：

```text
web/.next/server/app/arena/page.js          brandSuffix: 0  title: arenaCopy.title
web/.next/server/app/arena/hall/page.js     brandSuffix: 0  title: arenaCopy.seasons.hallTitle
web/.next/server/app/arena/[seasonId]/page.js brandSuffix: 0  title: `${name} · ${arenaCopy.title}`
web/.next/server/app/admin/arena/page.js    brandSuffix: 0  title: arenaCopy.admin.title
```

⇒ 11 处的每一处都同时具备「源码已改」与「产物已改」两级证据，不存在「改了源码但没进构建」的漏口。

全仓 `grep -rn "brandSuffix" web/app` 现在只剩 2 处，均为正当用途：

```text
web/app/layout.tsx:18   const brandName = `${copy.brand} ${copy.brandSuffix}`;   ← 唯一真源
web/app/page.tsx:75     <span ...>{copy.brandSuffix}</span>                       ← JSX 正文，非 metadata
```

---

## 实施过程发现的方案缺陷

按本节点约定，实施中若发现「推荐修复本身有缺陷」须在此记录，然后按修正后的方案继续。
本轮发现 **2 处**，均已修正，且都不改变主根因结论。

### 缺陷 1（重要）：§9.6 建议的护栏**抓不到首页那处缺陷**

§9.6 明确写的是「断言其不包含 `copy.brand`（`'Aragon'`）或 `copy.brandSuffix`（`'Research Terminal'`）」。
但首页修复前的形态是：

```ts
// web/app/page.tsx:15-17（修复前）
export const metadata: Metadata = {
  title: 'Aragon Research Terminal',      // ← 字面量，不含 copy.brand
};
```

**它写的是字面量，不含 `copy.brand` 这个标识符**。若护栏只扫 `copy.brand` / `copy.brandSuffix`
这两个 token，那么评审结论第 11 项（首页）即使被有意改回去、或将来有人新写一个
`title: 'Aragon Research Terminal'`，护栏也会**静默通过**——这恰好是最容易被复制粘贴的一种写法。

**修正**：护栏加第二条独立断言，扫描品牌名**字面量**（`Aragon`、`Research Terminal`）：

```ts
const BRAND_LITERALS = ['Aragon', 'Research Terminal'];
expect(scanForbidden(tsxFiles, BRAND_LITERALS)).toEqual([]);
```

两条断言都必须在**只扫 metadata 区域**的前提下运行——若全文扫描，`layout.tsx` 的
`const brandName`（唯一真源）与 `page.tsx:75` 的 JSX 正文会被误判。为此测试实现了
`braceBlock()` 花括号配平，只取 `export const metadata = {…}` 与 `generateMetadata` 函数体。

另加一条**防空转**断言（原建议未含）：

```ts
expect(tsxFiles.length).toBeGreaterThan(20);
expect(withMetadata.length).toBeGreaterThan(15);
```

理由：护栏是「断言违规集合为空」的形状，一旦目录读不到、正则不再匹配，它会**恒真通过**。
§四·判据 5 只要求「能失败一次」（反证测试），但反证测试只在人工执行的那一次有效；
防空转断言是每次 CI 都会跑的同类保障。

### 缺陷 2：清单第 11 项「删除首页 metadata 导出」有一个被低估的连带影响

清单把它记为「改由根 `default` 接管」，评审也在 §二 说明首页标题会变成
`Aragon Research Terminal · 投研报告工作台`。实测确认如此，但**清单没有覆盖一个边界**：

`web/app/page.tsx` 删除 `metadata` 导出后，`import type { Metadata } from 'next'` 立即变成未使用导入，
`npm run lint` 会因 `@typescript-eslint/no-unused-vars` 报错。清单第 11 项只写了「删除该导出」，
按字面执行会让门禁转红。

**修正**：同步删除该导入。同理，另外 9 个页面在去掉品牌后缀后，`copy` 的其余引用也确实归零，
一并从 import 行删除。这不是「顺手重构」——保留它们会直接使 `lint` 失败。

### 未发现缺陷、但值得记录的一处确认

§9.5 指出 `brandSuffix` 另有 3 处 JSX 正文使用，因此**不是**死代码。本轮实测复核：

```text
web/app/page.tsx:75                    {copy.brandSuffix}   ← 仍在
web/components/shell/AppShell.tsx:385  {copy.brandSuffix}   ← 未触碰
web/components/auth/AuthShell.tsx:55   {copy.brandSuffix}   ← 未触碰
```

⇒ 确认 `copy.ts` 的 `brandSuffix` 字段必须保留，清单未提「删除该字段」是正确的。

---

## 回归风险与回退（实施后复核）

| 风险 | 实际情况 |
| --- | --- |
| 外部系统按全串匹配首页标题 | 全仓 `grep` 未发现消费方，与 §五·风险 1 判断一致；实测首页现为 `Aragon Research Terminal · 投研报告工作台`，信息量反而增加 |
| `arena/[seasonId]` 丢掉尾段后不可辨识 | 已人工 review：`name` 取 `data.season?.name`，缺失时回落 `seasonId`（如 `SEASON1`），两段式 `${name} · ${arenaCopy.title}` 仍可辨识 |
| 某页面此前依赖标题自带品牌名 | 全仓无此消费方 |
| 本次改动引入的新风险 | 无新增依赖、无迁移、无契约变更；13 个文件全部是字符串常量与 import 行 |

**回退**：单次 `git revert` 即可；护栏测试随之回退，不残留。

---

## 本轮产物清单

| 文件 | 性质 |
| --- | --- |
| `web/app/layout.tsx` | 修改（品牌名收敛） |
| `web/app/page.tsx` | 修改（删除 metadata 导出与未使用导入） |
| `web/app/reports/page.tsx` | 修改 |
| `web/app/pricing/page.tsx` | 修改 |
| `web/app/billing/page.tsx` | 修改 |
| `web/app/billing/recharge/page.tsx` | 修改 |
| `web/app/billing/result/page.tsx` | 修改 |
| `web/app/billing/checkout/[outTradeNo]/page.tsx` | 修改 |
| `web/app/arena/page.tsx` | 修改 |
| `web/app/arena/hall/page.tsx` | 修改 |
| `web/app/arena/[seasonId]/page.tsx` | 修改 |
| `web/app/admin/arena/page.tsx` | 修改 |
| `web/tests/metadata-title-template.test.ts` | **新增**（护栏，6 用例；评审补第 7 条形态断言后为 7 用例） |
| `.run/ego-iter6fix/title_probe.py` | 新增（只读探针，15 条路由复验） |

**未做**：未 `git commit`（由下一节点负责）。生产环境 `https://aragontrading.online` 仍未部署本次修复
——§7 的 #1/#2/#4/#6「HEAD 已修未部署」与本次修复同属待部署范围，部署后需按 §7.1 四条判据复验。
---

## 评审结论（迭代 4/5 · 最终评审与提交节点）

> 本节由评审节点追加。上文全部内容保持原样，本节只记录**逐项复核结果**、**发现并当场修掉的缺陷**，
> 以及**提交范围**。

### 一、逐项复核（对照「评审结论·三、精确变更清单」）

| # | 复核项 | 结论 | 证据 |
| --- | --- | --- | --- |
| 1 | 11 处 `metadata.title` 是否都去掉了品牌后缀 | ✅ 通过 | `git diff -U0 -- web/app` 的 `+` 行只剩 `title: copy.library.title` 一类，无任何 `copy.brand*` 新增；`grep -rn "copy.brand" web/app` 只剩 `layout.tsx:18`（唯一真源）与 `page.tsx:74,75`（JSX 正文） |
| 2 | 首页删除 `metadata` 导出后是否由根 `default` 接管 | ✅ 通过 | `web/app/page.tsx` 已无 `export const metadata`、无 `import type { Metadata }`；`layout.tsx` 的 `title.default` 为 `${brandName} · 投研报告工作台` |
| 3 | 品牌名是否真的只剩一个真源 | ✅ 通过 | `layout.tsx:18` 是唯一组合点，`default` / `template` / `applicationName` 三处均引用 `brandName`，无字面量残留（由护栏第二条断言守着） |
| 4 | 是否会引入相邻路径回归 | ✅ 通过 | 12 个文件改动全部是字符串常量与 import 行，零逻辑、零契约、零迁移；全量 `test` 121 文件 1734 通过 |
| 5 | 命名 / 风格 / 注释是否与仓库一致 | ✅ 通过 | 注释只解释「为什么」（CLAUDE.md §四），未留 TODO、未留被注释代码；`brandName` 为小驼峰模块级常量，符合既有约定 |
| 6 | 未使用导入是否清干净 | ✅ 通过 | 9 个页面删除了不再使用的 `copy` 导入、首页删除了 `Metadata` 类型导入；`npm run lint` exit 0 |

**对「是否只治症状」的判断**：是治根因，不是治症状。A′ 删掉的是「子页面越权提供品牌名」这一半责任，
根模板仍是唯一追加点；这也解释了为什么 `/login`、`/register`、`/blocked/wechat`、404 页无需任何改动
就天然保持 dup=1（它们本来就没自带品牌名）。

### 二、评审发现并当场修复的缺陷（1 处，重要）

#### 缺陷：§9.6 的静态护栏对 `generateMetadata` **整段漏扫**，恒真通过

护栏新增的 `titleRegions()` 用 `/export (?:async )?function generateMetadata\b[^{]*\{/g` 定位函数体，
起点取 `match[0].length - 1`。而本仓**唯一**的 `generateMetadata`
（`web/app/arena/[seasonId]/page.tsx:22`）签名是解构形参：

```ts
export async function generateMetadata({ params }: PageProps): Promise<Metadata> {
```

`[^{]*` 在遇到形参的 `{` 时就停了，于是匹配到的只有
`'export async function generateMetadata({'`，`braceBlock()` 拿到的「函数体」其实是参数表
**`{ params }`**。实测：

```text
regex matches: 1
region       : '{ params }'
contains copy.brand? false
```

⇒ 该页面**一次都没有被扫描过**。这意味着 §缺陷 1 特意为「首页字面量写法」补的第二条断言，
在动态段页面上依然失效；而 §四·判据 5 的反证测试用的是 `reports/page.tsx`
（`export const metadata`，解析正常），因此**没有暴露这个问题**。

严重性：本次代码本身是正确的，所以护栏当前「碰巧」通过；但护栏失去覆盖后，下一轮任何人
在 `arena/[seasonId]` 的 title 里加回品牌名都会被静默放行——这正是本 bug 的复发路径。

**修复**：新增 `generateMetadataBody()`，从形参表 `(` 起手工配平圆括号、跳过解构花括号，
停在随后的函数体 `{`；解析失败返回 `null` 而不是静默跳过。同时补一条**钉住区域形态**的用例：

```ts
it('generateMetadata 的动态段页面也被扫到（解构形参不得让区域退化成参数表）', () => {
  const arenaSeason = readFileSync(join(WEB_ROOT, APP_DIR, 'arena', '[seasonId]', 'page.tsx'), 'utf8');
  const regions = titleRegions(arenaSeason);
  expect(regions).toHaveLength(1);
  expect(regions[0]).toContain('loadArenaBootstrap');
  expect(regions[0]).toContain('return {');
  expect(regions[0]).not.toBe('{ params }');
});
```

**反证（修复前漏扫、修复后能报错）**：把 ` · ${copy.brand} ${copy.brandSuffix}` 注回
`arena/[seasonId]/page.tsx` 的 title，护栏转红并**精确报出该文件的两个 token**：

```text
FAIL tests/metadata-title-template.test.ts > metadata 区域不出现 copy.brand / copy.brandSuffix
+ { "file": "app/arena/[seasonId]/page.tsx", "token": "copy.brand",        ... }
+ { "file": "app/arena/[seasonId]/page.tsx", "token": "copy.brandSuffix", ... }
Tests  1 failed | 6 passed (7)
```

还原后 7 passed。⇒ 护栏现在对全部 12 个改动文件真实生效，「能失败一次」从人工一次性判据
升级为每次 CI 都会跑的形态断言。

### 三、门禁复核（本轮实测，非引用上文）

| 门禁 | 命令 | 结果 |
| --- | --- | --- |
| 类型 | `npm run typecheck` | exit 0，无输出 |
| 静态检查 | `npm run lint` | exit 0，无输出 |
| 护栏 | `npm --prefix web run test -- metadata-title-template` | **7 passed**（原 6 + 新增 1） |
| 全量 web | `npm --prefix web run test` | **121 files passed / 1734 passed / 1 skipped / 0 failed** |

**关于一次 `auth-flow` 失败（已排除，记录备查）**：首轮全量跑出 `1 failed`，用例是
`tests/auth-flow.test.tsx` 的「登录成功：写入 me、关闭弹窗…」，报
`Unable to find role="dialog"`。该用例源码自带注释「弹窗是 next/dynamic 懒加载的：冷模块图下
首次 import 可能超过…」，属于**并行跑 121 个文件时的冷模块图超时**，与本次改动无关：

- 单独跑该文件：**16 passed / 3.87s**；
- 再跑全量：**121 files passed / 1734 passed / 0 failed**。

⇒ 判定为既有偶发失败（flaky）。本轮未改动其任何相关文件，也未放宽超时来掩盖它。
若后续稳定复现，应单独立项（把 `findByRole` 的 timeout 与并行度解耦），不并入本次 fix。

### 四、提交范围

`git add` 逐文件点名，共 14 个文件：12 个 `web/app/**` 页面 + 1 个护栏测试 + 本文档。
**不含** `.next/`、`.run/`、`*.log`、`.agentmesh/`、`.task-prompt-*` 等构建产物与临时文件
（`.next/`、`.run/`、`.agentmesh/` 与 `*.log` 均已在 `.gitignore` 内）。

**仍未做**：生产部署。本次修复只到 HEAD，`https://aragontrading.online` 依旧是旧版本；
`§7` 的 #1/#2/#4/#6 与本修复同属「已修未部署」，需由部署节点统一发版后按 §7.1 复验。
