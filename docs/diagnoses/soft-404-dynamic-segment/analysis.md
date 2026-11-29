# 软 404：动态段路由的未知标的返回 HTTP 200 + 骨架屏

> 诊断节点产物 · 本轮迭代 2/5 · 生产环境 `https://aragontrading.online` 只读实测
> 脚手架：`docs/diagnoses/soft-404-dynamic-segment/probes/`（5 个只读探针，均只发 GET，不带凭证）
> 本节点**不写修复代码**，只给出根因、证据与候选修复对比。

---

## 1. 问题描述

`https://aragontrading.online/<任意单段路径>` 只要它不是真实标的，就返回 **HTTP 200**
并渲染一屏三栏骨架，而不是 404。多段未知路径（`/a/b/c`、`/reports/does-not-exist`）
却正确返回 404。同一站点上「单段 200 / 多段 404」的分裂，是本次定位的抓手。

实测（`probes/probe_soft404.py`）：

```
/definitely-not-a-page   status=200  25807B  title=投研报告 · Aragon Research Terminal  h1=<无>
                         骨架锚点=['animate-pulse']  404 锚点=['404','notFound','找不到']
/ZZZZZZ                  status=200  25762B  title=投研报告 · Aragon Research Terminal  h1=<无>
                         骨架锚点=['animate-pulse']  404 锚点=['404','notFound','找不到']
/a/b/c                   status=404  11742B  title=Aragon Research Terminal · 投研报告工作台 h1=404
                         骨架锚点=[]                404 锚点=['404','notFound']
/reports/does-not-exist  status=404  11755B  title=Aragon Research Terminal · 投研报告工作台 h1=404
```

两个细节直接指向根因：

1. **200 响应的正文里同时存在骨架锚点与 404 锚点**。这说明同一份响应被分两次刷出：
   先是 `loading.tsx` 的骨架，后是 `notFound.tsx` 的 404 文案。状态码在第一次刷出时
   就已经定死为 200，之后再也改不了。
2. **200 响应的 `<title>` 是「投研报告」，而真正的 404 页是「Aragon Research Terminal
   · 投研报告工作台」**。前者是 `generateMetadata` 的兜底标题，后者是根布局标题，
   说明软 404 走的是动态段页面的 metadata，不是「路由未匹配」那条路径。

本轮在生产环境共发现 6 项问题，本文件以软 404 为主线（P1），其余 5 项列在 §6
（其中 HSTS 缺失同为 P1）。

---

## 2. 复现步骤

全部为只读 GET，不需要登录，不写入任何数据。

### 2.1 最短复现（浏览器）

1. 打开 `https://aragontrading.online/ZZZZZZ`。
2. 观察：页面先出三栏骨架，随后替换成「404 找不到该标的」文案。
3. 按 `F12` → Network，选中这条文档请求：**Status Code 是 200**，不是 404。
4. 对照 `https://aragontrading.online/a/b/c`：**Status Code 是 404**。
   两者用户看到的东西几乎一样，状态码却不一样。

### 2.2 命令行复现（可复制粘贴，跨平台）

```bash
# 单段未知路径 —— 期望 404，实际 200
curl -s -o /dev/null -w '%{http_code}\n' https://aragontrading.online/ZZZZZZ

# 多段未知路径 —— 实际 404（对照组）
curl -s -o /dev/null -w '%{http_code}\n' https://aragontrading.online/a/b/c

# 正文里同时出现骨架与 404 标记（证明分两次刷出）
curl -s https://aragontrading.online/ZZZZZZ | grep -c 'animate-pulse'
curl -s https://aragontrading.online/ZZZZZZ | grep -c 'notFound'
```

期望：第一行 `404`。实际：第一行 `200`；第二行 `404`；后两条 grep 均 `>=1`。

### 2.3 一键复跑（本文件自带的探针）

```bash
cd M:/takoAI/AragonTradingKanban
python docs/diagnoses/soft-404-dynamic-segment/probes/probe_soft404.py
```

### 2.4 本地（脱离生产）复现

```bash
npm --prefix web run build
npm --prefix web run start          # 127.0.0.1:3000
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3000/ZZZZZZ
```

本地同样得到 200，说明不需要生产数据就能复现 —— 这是**代码缺陷**，不是环境问题。

---

## 3. 根因分析

### 3.1 定位过程

| 步骤 | 做法 | 结果 |
| --- | --- | --- |
| 1 | 对比单段与多段未知路径 | 单段 200 / 多段 404 —— 差异在「路由是否被动态段匹配」 |
| 2 | 把 200 正文拆开看锚点与**字节偏移** | `<title>`@1797 < `animate-pulse`@3913 < `notFound` 定义@10511 ⇒ 流式分块刷出，且 metadata 结算早于骨架（评审补测，见 §9.1） |
| 3 | 找骨架的来源 | `web/app/[symbol]/loading.tsx` 存在，`animate-pulse` 出自它的 `Skeleton` |
| 4 | 找 404 的来源 | `web/app/[symbol]/page.tsx:163` 的 `notFound()` |
| 5 | 比较标题 | 200 响应带 `generateMetadata` 兜底标题 ⇒ 已进入页面渲染，非路由未匹配 |

第 2 步是全案的钥匙：**同一份响应里两种 UI 都在**，这只可能发生在流式响应里。
Next.js 的 App Router 一旦存在 `loading.tsx`，路由就变成可流式渲染；首个 chunk
（骨架）刷出时 HTTP 头已经随 200 提交，此后 `notFound()` 只能替换渲染子树，
**再也无法把状态行改成 404**。多段路径没有对应的动态路由，走的是「路由未匹配」，
在渲染开始之前就定了 404，所以状态码是对的。

### 3.2 代码证据

**证据 1 —— 404 由页面内 `notFound()` 触发（发生在渲染中途）**

`web/app/[symbol]/page.tsx:162-163`：

```tsx
const workspace = await loadWorkspace(symbol);
if (!workspace) notFound();
```

**证据 2 —— `notFound()` 的前提是一次网络往返，因此必然晚于首个 chunk**

`web/app/[symbol]/page.tsx:60-75`：

```tsx
async function loadWorkspace(symbol: string) {
  const instrumentId = decodeURIComponent(symbol);
  const api = await serverApi();
  let instrument: Instrument | null = null;
  try {
    const response = await api.instrument(instrumentId);
    instrument = response.items[0] ?? null;
  } catch (error) {
    if (error instanceof ApiError && error.isNotFound) return null;
    instrument = null;              // 冷 API 不该把页面变成 500
  }
  if (!instrument) return null;     // ← 未知标的走这里
  ...
```

`await api.instrument(...)` 是一个真实 HTTP 请求（生产实测 TTFB ≈ 390 ms，见 §5.4），
而 `loading.tsx` 的骨架在这之前就已经刷给浏览器了。

**证据 3 —— 骨架边界确实存在**

`web/app/[symbol]/loading.tsx:1-4`：

```tsx
import { Skeleton } from '@/components/ui/Skeleton';

/** Three-column skeleton with the exact proportions, so hydration does not shift (§6.3). */
export default function WorkspaceLoading() {
```

`web/app/[symbol]/loading.tsx:17` 渲染 `Array.from({ length: 8 })` 的骨架条目，
其 `Skeleton` 组件带 `animate-pulse` —— 与生产 200 响应里的骨架锚点逐字对应。

**证据 4 —— 404 文案组件本身是对的，问题不在它**

`web/app/[symbol]/not-found.tsx:5-13`：

```tsx
export default function WorkspaceNotFound() {
  return (
    <main className="flex min-h-dvh items-center justify-center p-6">
      ...
      <p className="mono ...">404</p>
```

**★评审更正（2026-11-29 实测）**：上面这段组件的**源码**无误，但「它渲染出 404 字面量、
这就是 200 正文里 grep 到的标记」这个**归因是错的**，必须改正，否则会把人引向"SSR 已经
输出了 404 文案"的误读。实测 `/ZZZZZZ` 的 200 正文：

| 探针量 | 实测值 | 含义 |
| --- | --- | --- |
| `<title>` 首次偏移 | **1797** | metadata 已结算 |
| `animate-pulse` 首次偏移 | **3913** | 骨架已刷出 |
| `flex min-h-dvh items-center justify-center p-6`（本组件 `:7` 的 class） | **10511** | 出现位置在 **RSC flight payload** 的 `"notFound":[[...]]` **节点定义**里，不是渲染后的 HTML 子树 |
| 渲染态 `>404</p>` | **-1（不存在）** | 404 UI **没有**出现在 SSR HTML 正文 |
| Next 内置 `404: This page could not be found.` | 22983（同在 flight 内） | 路由树 notFound 槽位的**定义**，同样未渲染 |

也就是说：正文里被 grep 到的 `404` / `notFound` 是 **flight 内联的 notFound 组件定义
（`children":"404"`）**，不是渲染产物；真正的 404 界面是后续 RSC 补丁在客户端合入的。
这**不削弱**根因结论，反而把它钉得更死：三个锚点按 1797 → 3913 → 10511 **严格递增**，
证明「metadata 先结算 → 骨架次刷出 → 404 最后"只能"作为补丁追加」，与"状态码在 3913
那一刻已提交为 200"完全一致。

组件本身确实是对的（源码 `[symbol]/not-found.tsx:5-23` 逐行核对无异议，文案取自
`web/lib/copy.ts:261-263`：「找不到这个标的」）。问题不在它，而在**它被抛出得太晚**。

**证据 5 —— `generateMetadata` 不抛 `notFound()`，所以标题停在兜底值**

`web/app/[symbol]/page.tsx:102-113`：

```tsx
export async function generateMetadata({ params }) {
  const { symbol } = await params;
  try {
    const api = await serverApi();
    const response = await api.instrument(decodeURIComponent(symbol));
    const instrument = response.items[0];
    if (instrument) return { title: `${instrument.name} 投研报告` };
  } catch {
    /* fall through to the generic title */
  }
  return { title: '投研报告' };     // ← 生产 200 响应里的标题
}
```

这解释了为什么软 404 的 `<title>` 是「投研报告」而不是 404 页的「…投研报告工作台」：
**metadata 解析阶段已经知道标的不存在，却只降级了标题，没有改状态码**。
这也是修复的入口（见 §4 方案 B）。

**证据 6 —— 该动态段被 `force-dynamic` 打开，进一步确认它走的是「真渲染」而非静态 404**

`web/app/[symbol]/page.tsx:18`：`export const dynamic = 'force-dynamic';`

### 3.3 结论

根因是**两个独立正确的东西组合出的错误**：

- `web/app/[symbol]/loading.tsx` 让路由可流式渲染；
- `web/app/[symbol]/page.tsx:162-163` 在**流开始之后**才通过一次网络往返得知「标的不存在」
  并调用 `notFound()`。

状态码在骨架刷出时就已提交为 200，`notFound()` 只能改变后续子树。多段未知路径没有
该动态路由，状态码在渲染前定死，因此正确。这与生产观测完全吻合，不是推测。

---

## 4. 影响面

| 受影响对象 | 具体影响 | 严重度 |
| --- | --- | --- |
| **搜索引擎 / 抓取器** | 任意单段 URL 都被当成 200 的有效页面，无限爬取路径可生成无限「页面」，索引膨胀、抓取预算被浪费，且这些页面内容为空骨架 | **高（这是本 bug 真正的痛处）** |
| **用户拼错 URL / 分享失效链接** | 看到的是骨架 → 404 文案，中间有可见闪烁；地址栏仍保留错误路径，浏览器历史里留下一条「成功」记录 | 中 |
| **可观测性 / 告警** | 监控与访问日志把软 404 记成 200，`4xx 率` 指标对这类错误完全失效，站点无法从指标上发现坏链 | 中 |
| **CDN / 反向代理缓存策略** | 200 是可缓存语义，而 404 不可缓存；若将来放开页面 `Cache-Control`（当前为 `no-store`，见 §6.2），无效路径会被缓存并放大 | 中（潜在） |
| **前端埋点 / 404 转化** | 404 事件无法按状态码统计，只能靠前端路由判断，口径与后端不一致 | 低 |
| 已登录用户的正常使用 | 真实标的路径不受影响，功能无回归 | 无 |

受影响路由范围：所有单段动态路由，即 `web/app/[symbol]/page.tsx` 及其 `loading.tsx`
（`web/app/arena/loading.tsx` 是静态段，不受本机制影响）。

---

## 5. 候选修复（对比表）

| 方案 | 做法 | 侵入性 | 风险 | 工作量 | 是否根治状态码 |
| --- | --- | --- | --- | --- | --- |
| **A. 删掉 `[symbol]/loading.tsx`** | 去掉流式骨架边界，`notFound()` 在首个 chunk 之前发生，状态码恢复 404 | 小：删 1 个文件 | 中：失去首屏三栏骨架，`/symbol` 首屏出现白屏窗口，CLS 可能回升（该文件注释明写「so hydration does not shift」） | 0.2 天 | ✅ 是 |
| **B. 在 `generateMetadata` 里 `notFound()`** | metadata 在流开始**之前**解析；把「标的解析」前移到这里，未命中即 `notFound()`，状态码与标题同时正确。用 React `cache()` 让页面与 metadata 共享同一次 `api.instrument()`，避免双请求 | 小：改 1 个函数 + 1 处包裹 | 低：仅一处提前判定；若 `cache()` 未生效会多一次 instrument 往返（当前生产该路由已并发 4 个请求，增量可接受） | 0.3 天 | ✅ 是 |
| **C. middleware 里判定并 404** | 边缘层直接返回 404 | 中 | **不可行**：`web/middleware.ts:28-30` 明令「禁止在这个文件里发起任何网络请求」，且有测试 `web/tests/middleware-wechat.test.ts` 盯着 | — | ❌ 不符项目硬约束 |
| **D. 接受软 404，补 `noindex`** | 在 404 UI 上输出 `<meta name="robots" content="noindex">` | 小 | 低，但**只缓解 SEO，状态码依旧 200**；监控口径仍然失效 | 0.1 天 | ➖ 否（缓解） |
| **E. 改为 `/symbols/[symbol]` 前缀 + 静态段兜底** | 给动态段加固定前缀，让非法路径落到「路由未匹配」 | 大：全站链接、深链、`safeNext`、分享链接全部改 | 高：破坏既有 URL 契约 | 2 天+ | ✅ 是（但代价过高） |

**方案 A 与 B 的关系**：A 治的是「边界存在与否」，B 治的是「判定时刻」。B 保留骨架、
同时把标题这个次生缺陷一并修好，因此更贴合「稳健、可靠、顶级」的目标。

---

## 6. 推荐修复

### 6.1 主线（软 404）

**推荐 B**：把标的解析前移到 `generateMetadata`，未命中即 `notFound()`；页面侧复用
同一次查询（React `cache()`），并保留 `web/app/[symbol]/loading.tsx`。

理由：

1. **它修的是根因的那一半**。根因是「判定晚于流开始」，B 直接把判定挪到流开始之前，
   而不是牺牲骨架去回避。A 虽然也能得到 404，但代价是本文件注释里明确守护的
   「首屏不抖动」被放弃，属于用体验换正确性。
2. **顺带修掉标题缺陷**。§3.2 证据 5 显示 metadata 阶段早已知道标的不存在却只降级标题，
   B 让同一处判定同时产出 404 状态与正确标题，不留第二处相似逻辑。
3. **不碰项目硬约束**。C 违反了 middleware「禁止网络请求」的自我约束，
   E 破坏了 URL 契约；B 只在既有函数内调整顺序。
4. **可测试**。这是纯函数级的时序改动，可用一条集成断言守住：
   「`GET /<不存在的单段路径>` 必须返回 404，且响应正文不含 `animate-pulse`」。

配套护栏（修复轮执行）：把「未知单段路径返回 404」写成一条 web 侧集成/e2e 断言，
把这次踩的坑变成未来的护栏（对齐 `CLAUDE.md:112`「修 bug 必须先写一个能稳定复现该 bug
的测试用例」）。若选 B 需要额外注意 `cache()` 的作用域仅限单次请求，不能跨请求复用
（否则会把 A 用户的 `Capabilities` 交给 B 用户，违反 `web/app/[symbol]/page.tsx:62-63`
已记录的 RV-6 纪律）。

### 6.2 同轮发现的其余 5 项（按优先级）

| # | 问题 | 生产证据 | 建议 |
| --- | --- | --- | --- |
| **P1** | **全站缺 `Strict-Transport-Security`** | `/`、`/login`、`/reports` 三页实测均无该头；`http://` 仅 301 到 https，无 HSTS 则首次明文请求仍有被降级/剥离的窗口。TLS 侧本身正常（TLSv1.3、`TLS_AES_256_GCM_SHA384`、证书含 apex+www、到期 2027-02-15） | 在 nginx `aragon-trading.conf` 加 `add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;`。先上短 `max-age`（如 300）验证，再拉满一年 |
| **P2** | **apex 与 www 双站并存，无唯一化** | `www.aragontrading.online/` 返回 200、80584B、**无 `Location`**，与 apex 正文逐字节同长；两域名都在证书 SAN 里 | 二选一 301：保留 apex，www → 301 apex（或反之）。否则重复内容 + `aragon_sid` Cookie 作用域分裂到两个主机 |
| **P3** | **尾斜杠重定向码不一致（307 vs 308）** | `/api/v1/health/` → `307`（跳绝对 URL），`/reports/` → `308`，`/login/` → `308` | 页面侧统一 308（永久）；API 侧若保留 307 需在文档里写明理由，否则 POST 语义与缓存语义会分叉 |
| **P2** | **未知路径的 404 页标题错误** | `/a/b/c` 返回 `<title>Aragon Research Terminal · 投研报告工作台</title>`，与工作台页同标题 | 给根级 `not-found.tsx` 独立 metadata（当前仓库只有 `web/app/[symbol]/not-found.tsx`，**根级缺失**，见 `dir web/app` 无该文件）；与 §6.1 的 B 一并落地 |
| **P3** | **首屏未启用 Brotli** | 请求 `Accept-Encoding: br, gzip` 只回 `gzip`：`/` 80584B→23412B、`/reports` 143073B→30903B | 现状可用（gzip 已开、静态资源 `max-age=31536000, immutable` 且带内容指纹，共 24 个资源全部正确）；若要进一步降字节，需给 nginx 装 brotli 模块 —— 属优化项，非缺陷 |

补充（记录、不建议本轮动）：全站无 `Content-Security-Policy`，`web/next.config.ts:25-26`
已写明「现有页面有内联 bootstrap 脚本，收紧 CSP 是另一项独立的工作」——这是**已知且
有据的取舍**，不是遗漏，修复轮不要顺手加一个会打断主题防闪烁脚本的 CSP。

---

## 7. 证据附录（本轮抓取的关键数字）

| 观测 | 数值 | 来源探针 |
| --- | --- | --- |
| `GET /` | 200 / 883 ms / 80584B（identity）→ 23412B（gzip） | `probe_surface.py` |
| `GET /reports` | 200 / 1149 ms / 143073B → 30903B | `probe_surface.py` |
| `GET /api/v1/health` | 200 / 365–406 ms（热）／**6208 ms（冷）** | `probe_latency.py` |
| TLS 握手 | 684–794 ms（每次新建连接，未复用会话） | `probe_latency.py` |
| 静态资源 | 24 个 `/_next/static` 全部 `public, max-age=31536000, immutable` + gzip | `probe_origin_tls.py` |
| 安全头 | 有 `X-Content-Type-Options`/`X-Frame-Options`/`Referrer-Policy`；**缺** HSTS/CSP/`Permissions-Policy`/COOP/COEP | `probe_surface.py` |
| 页面 `Cache-Control` | 全部 `private, no-cache, no-store, max-age=0, must-revalidate` | `probe_surface.py` |
| `/reports` SSR 壳 | 无 `page=` / `cursor` 分页标记，`__next_f.push` 片段 8 个（`limit: 20`，见 `web/app/reports/page.tsx:44`） | `probe_reports_rows.py` |

> 探针脚本一律以 UTF-8 写出，Windows `cmd.exe` 控制台按本地代码页回显中文会出现乱码；
> 上表数值取自脚本解出的原始值，不受回显影响。

## 8. 与既有诊断的关系

- 本轮不重复已归档的 4 份诊断（`chart-price-integrity`、`grounding-trust-integrity`、
  `provider-chain-divergence`、`engine-degraded-banner-and-deep-ask-blocked`）与
  `studio-pane-model-divergence`（本轮迭代 1 主题）。
- §7 的「冷路径 6208 ms」为既有黑板项 **F-1** 追加了一条新证据（此前记录 9918 ms），
  与 `web/lib/api.ts:108` 的 `TIMEOUT_MS = 8000` 叠加后仍是首屏兜底横幅的触发源，
  修复该问题属独立议题，本文件不展开。

---

## 9. 评审补测与反例审计（2026-11-29）

> 本节由评审节点追加。所有数值均为本轮对生产 `https://aragontrading.online` 的**只读** GET
> 实测（`urllib` / `http.client`，不带凭证），并逐行核对了被引用的源码。

### 9.1 决定性补测：metadata 的结算时刻早于骨架刷出

原报告 §3.1 第 2 步只说了「骨架锚点与 404 锚点同时存在」，据此推断是流式分块。这个推断
方向对，但**缺少能把方案 B 证成的关键量**：metadata 到底是在骨架之前还是之后结算。
本轮补测（`GET /ZZZZZZ`，200 / 24604B）：

| 探针量 | 首次字节偏移 | 说明 |
| --- | --- | --- |
| `<title>投研报告…</title>` | **1797** | `generateMetadata` 的产物 |
| `animate-pulse`（骨架） | **3913** | `[symbol]/loading.tsx` 的产物 |
| flight 内 `flex min-h-dvh … p-6`（`not-found.tsx:7`） | **10511** | 404 组件的**定义**，非渲染产物 |
| Next 内置 `404: This page could not be found.` | **22983** | 路由树 notFound 槽位定义 |

HTTP 状态行必须在**第一个字节**写出之前决定；而 metadata 的产物出现在首字节之后的 1797、
骨架在 3913。三点严格递增 ⇒ **metadata 结算时状态行尚未提交**，在 metadata 阶段抛
`notFound()` 完全有能力把状态定成 404。这是方案 B 成立性的硬证据，原报告是靠框架知识
推断的，本轮补齐。

同一次实测还确认了路由匹配关系：`/ZZZZZZ` **确实匹配** `[symbol]` 动态段（骨架能刷出
本身就是证据），所以它不是「路由未匹配」那条路径 —— 原报告 §1 的判断成立。

### 9.2 原报告需更正的表述

- **证据 4 的归因错误**（已在 §3.2 就地更正）：200 正文里的 `404`/`notFound` 来自
  flight 内联的**组件定义**，不是 SSR 渲染出的 404 文案；渲染态 `>404</p>` 实测为
  `-1`（不存在）。结论不受影响，但原措辞会让人误读成「SSR 已输出 404 文案」。
- §3.1 第 2 步已按字节偏移重写，补上「metadata 早于骨架」这一层。

### 9.3 原报告遗漏的反例与边界（修复轮必须处理）

#### 反例 1（P2，原报告低估）：多段未知路径的 404 正文是**英文内置页**

实测 `/a/b/c`：`status=404`、`title=「Aragon Research Terminal · 投研报告工作台」`、
`>404</h1>` **存在**、`This page could not be found` **存在**、
`找不到这个标的` **不存在**。

即：状态码对了，但用户看到的是 Next 内置英文 404，不是 `web/lib/copy.ts:261-263` 的
中文文案。原报告 §6.2 只记成「标题错误」，低估了严重度 —— 真正缺的是**根级
`web/app/not-found.tsx`**（本轮 `list_dir web/app` 实测确认该文件不存在，只有
`[symbol]/not-found.tsx`）。方案 B 只改 metadata 不会让这条自动好转。

#### 反例 2（回归风险最高）：B 若「未命中即 notFound()」，会把后端故障变成**真标的硬 404**

`web/app/[symbol]/page.tsx:66-75` 目前把三种情况**归一**到同一个 `return null`：

| 情形 | 现状走向 | 应当的语义 |
| --- | --- | --- |
| 404（`ApiError.isNotFound`） | `return null` → `notFound()` | 404 ✅ |
| 超时 / 5xx / 网络错误 | `instrument = null` → `notFound()` | **不应 404**（应 error 或降级） |
| 200 但 `items` 为空 | `null` → `notFound()` | 404 ✅ |

`web/lib/api.ts:85-87` 的 `isNotFound` 只判 `status === 404`。而黑板 F-1 已记录冷路径
6208–9918 ms > `web/lib/api.ts:108` 的 `TIMEOUT_MS = 8000`。因此**真实标的在 API 冷启动
窗口内必然超时**。若 B 在 metadata 里按「拿不到 instrument → `notFound()`」实现，一个真实
标的会被永久 404 —— 从「软 404 一个假标的」升级成「硬 404 一个真标的」，比原 bug 更严重。

B 的判定必须三分：仅 `ApiError.isNotFound`（或确定语义的 200+空 items）才 `notFound()`；
其余错误必须继续抛给 `error.tsx` 或降级渲染。

#### 反例 3（会让修复**静默失效**）：`notFound()` 放进现有 `try/catch` 会被吞掉

`web/app/[symbol]/page.tsx:102-113` 的 `generateMetadata` 整体包在
`try { … } catch { /* fall through to the generic title */ }` 里。而 `notFound()` 的
实现是**抛出一个特殊错误**（`NEXT_HTTP_ERROR_FALLBACK;404`）。于是：

```tsx
try { …; if (!instrument) notFound(); } catch { /* 吞掉 */ }
```

会被这个 catch 捕获并吞掉：状态码仍是 200、标题仍走兜底，**看起来「改过了」却完全没生效，
且不报任何错**。修复必须把 `notFound()` 移到 try/catch **之外**，或在 catch 内
`if (isNotFoundError(error)) throw error;` 重新抛出。

#### 边界 4：`decodeURIComponent` 的 URIError

`page.tsx:61` 与 `:106` 都对 `symbol` 调用 `decodeURIComponent`，畸形 `%` 序列会抛
URIError。实测上游已挡：`GET /100%ZZ` → **400**（166B，无骨架）；而合法解码的
`GET /100%25`（=`100%`）→ **200 + 骨架**，说明软 404 同样覆盖这类输入。生产不会 500，
但 B 的前移判定仍需抗 URIError：catch 内必须区分「URI 非法」与「标的不存在」，不可一律
`notFound()`。

#### 边界 5：`cache()` 的正确写法与双请求代价

`web/lib/serverApi.ts:3` 使用 `next/headers` 的 `cookies()`，故 `serverApi()` 必须逐请求
构造，报告引用的 RV-6 纪律成立。原报告未写的两点：

1. `cache()` 必须在**模块顶层**包裹一次；若在函数体内现场 `cache(fn)` 每次新建，等于没缓存。
2. 双请求的代价要量化：`page.tsx:77-91` 已有 4 个并发上游调用，metadata 再插一次
   `api.instrument` 会叠加到冷路径 TTFB。`cache()` 的目的就是让页面**复用** metadata 那一次，
   须用测试钉住「只发一次」。

### 9.4 候选修复的边界覆盖复核

| 方案 | 原报告判断 | 评审复核 |
| --- | --- | --- |
| A 删 `loading.tsx` | ✅ 根治，代价是丢骨架 | **成立**。补证：`list_dir web/app` 显示根级无 `loading.tsx`，该路由的流式边界**只有** `[symbol]/loading.tsx`，删它必然生效 |
| B metadata 内 `notFound()` | ✅ 根治、风险低 | **方向成立且已实测支持**（§9.1）；但「风险低」被低估 —— 不先修 §9.3 反例 2、3，会分别造成「真标的硬 404」与「修复静默失效」 |
| C middleware | ❌ 违反硬约束 | **成立**，`web/middleware.ts:28-30` 原文确实禁止网络请求 |
| D `noindex` | ➖ 缓解 | **成立**，且不解决监控口径 |
| E `/symbols/[symbol]` | ✅ 但代价过高 | **成立**，且会破坏 `safeNext` / 深链契约 |

---

## 评审结论

### 最终推荐修复

**B（修正版）：把标的解析前移到 `generateMetadata`，未命中即 `notFound()`；页面侧用
模块级 `cache()` 复用同一次 `api.instrument()`；保留 `[symbol]/loading.tsx`。**

单一推荐，不选 A / C / D / E。理由按重要性排序：

1. **它把判定搬到「状态行还没被决定」的那一刻，且这一点已被实测钉死，不再是推断。**
   §9.1：`<title>`@1797 < 骨架@3913 < notFound 定义@10511。HTTP 状态必须在首字节前决定，
   metadata 产物出现在骨架之前 ⇒ 在 metadata 抛 `notFound()` 时状态尚未提交，能拿到真 404。
   A 也能拿到 404，但靠删掉流式边界，代价是 `loading.tsx:3` 明写要守护的「首屏不抖动」。
2. **它是唯一能同时修好标题的那一个。** §3.2 证据 5 显示 metadata 阶段已知道标的不存在却
   只降级标题；B 让同一处判定同时产出 404 与正确标题，不留两套相似逻辑。
3. **它不碰任何硬约束**：C 违反 `web/middleware.ts:28-30`，E 破坏 URL 契约。
4. **改动面最小且可被测试钉住**：一个函数内的时序调整 + 一处 `cache()` 包裹。

### B 的通过前提（缺一不予通过）

1. **禁止把「拿不到 instrument」一律当 404。** 只有 `ApiError.isNotFound`
   （`web/lib/api.ts:85-87`）或确定语义的「200 + 空 items」才 `notFound()`；超时 / 5xx /
   网络错误必须继续向上抛或降级。否则真实标的在 API 冷启动（F-1：6208–9918 ms >
   8000 ms 上限）时被硬 404，形成比原 bug 更严重的回归。
2. **`notFound()` 必须避开 `page.tsx:102-113` 现有 `try/catch` 的吞噬**，否则修复静默失效。
3. **`cache()` 在模块顶层包裹**，并有断言守住「一次渲染只一次 `api.instrument`」。
4. **同批修好根级 404 页**：新增 `web/app/not-found.tsx`，复用 `web/lib/copy.ts:261-263`
   中文文案。实测 `/a/b/c` 当前是 Next 内置英文页，这是本轮新增的 P2 缺陷。

### 验收判据（修复轮）

1. `GET /<不存在的单段路径>` → **404**，正文**不含** `animate-pulse`；
2. `GET /<真实标的>` → **200**（冷启动窗口内同样不得 404）；
3. `GET /a/b/c` → 404，且正文含中文「找不到这个标的」，不是英文默认页；
4. 一次页面渲染只发生 **1 次** `api.instrument`；
5. 以上落为自动化断言（对齐 `CLAUDE.md:112`）。

### 评审据实标注

- P1「缺 HSTS」本轮二次确认为真（`GET /` 响应头无 `strict-transport-security`）。
- P3 尾斜杠、P3 Brotli 沿用原报告数据，本轮未复测。
- 原报告 §5 表格中「该路由已并发 4 个请求」来自 `page.tsx:77-91` 的代码事实，非生产计时，
  作为量级参考可以，作为性能结论不足。

---

## 实施过程发现的方案缺陷（2026-11-29，修复轮）

> 本节由修复节点追加，按任务要求记录「推荐修复本身有缺陷」的证据与改走的方式。全部结论都来自
> **本地生产构建实测**：`npm --prefix web run build` → `next start --port 3001`，
> `INTERNAL_API_BASE=https://aragontrading.online`（只读 GET，不带凭证），
> 与生产同源判定逻辑，避免「本地 API 未起 → 走到故障分支」的误测。

### 缺陷 1（致命）：方案 B 的**核心论证不成立** —— metadata 内 `notFound()` 单独用，拿不到 404

§9.1 的推导是「`<title>`@1797 < 骨架@3913 ⇒ metadata 结算时状态行尚未提交 ⇒ B 可行」。
修复轮按 B 原样实现后实测：

| 构建（均含 B 的 metadata 判定 + 模块级 `cache()`） | `GET /ZZZZZZ` | 骨架 `animate-pulse` |
| --- | --- | --- |
| **保留** `web/app/[symbol]/loading.tsx` | **200** | 首处偏移 **3481**，仍被刷出 |
| **删除** `web/app/[symbol]/loading.tsx`（同一份判定代码） | **404** ✅ | 0 |

`notFound()` 确实被调用了 —— 证据是同一份 200 响应里 `<title>` 退化成根布局默认值
「Aragon Research Terminal · 投研报告工作台」、`NEXT_HTTP_ERROR_FALLBACK` 出现 4 次、
渲染态 `>404</p>` 为 0。也就是说**判定发生了，但状态码没变**。

结论：字节偏移只能证明「metadata 产物出现在首字节之后」，**证明不了状态行此刻未提交**。
Next 15 在存在路由级流式边界时会把骨架先刷出去（并已把 200 写进状态行），此后无论判定放在
`generateMetadata` 还是页面里，都只能替换子树。**流式边界的有无，才是状态码的必要条件**，
这一点与方案 A 的原判断一致 —— 评审把「判定时刻」和「边界存在」拆成两个独立因子，是错的：
在本路由上它们是同一个因子。

### 缺陷 2：B 的「顺带修好标题」也不会自动成立

即便按缺陷 1 修正后状态码已正确，单段 404 的 `<title>` 仍是根布局默认值 —— 因为
`web/app/[symbol]/not-found.tsx` **原本没有 `metadata` 导出**。B 声称「同一处判定同时产出
404 与正确标题」，但 `generateMetadata` 一旦抛 `notFound()`，它返回的 title 就被丢弃了，
标题改由 not-found 组件决定。修复轮为它补上了 `metadata`，否则这条理由落空。

### 缺陷 3：`decodeURIComponent` 的 URIError 必须归入「不存在」而不是「故障」

评审边界 4 只要求「抗 URIError」，但没说归到哪一类。若归入「故障」，`/100%25` 这类合法解码
路径之外的畸形输入会被抛成 500 —— 与「畸形路径应 404」的常识相反。修复轮把 URIError 归入
`missing`，并加了断言（`resolveInstrument('100%ZZ')` → `{kind:'missing'}` 且不发请求）。

### 改走的方式：B″（= B 的判定前移 + A 的边界去掉 + 骨架搬进页面内 `<Suspense>`）

单一改动同时满足三条硬要求，且**不牺牲 `loading.tsx:3` 明写要守护的「首屏不抖动」**：

1. **判定前移**（B 的实质）：`web/lib/instrumentResolution.ts` 模块顶层 `cache()` 包裹
   `api.instrument()`，`generateMetadata` 与页面共享同一次往返（一次渲染只 1 次请求）。
2. **去掉路由级流式边界**（A 的必要部分）：删除 `web/app/[symbol]/loading.tsx`。
   这是状态码能变成 404 的**唯一**前提，实测反证见缺陷 1。
3. **骨架不丢，改为页面内 `Suspense` fallback**：新增 `web/app/[symbol]/WorkspaceSkeleton.tsx`
   （骨架逐行原样搬迁，比例不变），由 `page.tsx` 在 `notFound()` **之后**挂载。
   判定已通过才流式刷骨架，因此既不影响状态码，也不产生布局抖动。
4. **三分判定**（评审反例 2，照做）：只有 `ApiError.isNotFound` 或「200 + 空 items」才
   `notFound()`；超时 / 5xx / 网络错误 `throw` 给 `app/error.tsx`，绝不把真实标的打成硬 404。
5. **`notFound()` 不在 `try/catch` 内**（评审反例 3，照做）：`generateMetadata` 已无 `try`，
   并有结构断言守着。
6. **同批修好根级 404 页**（评审前提 4，照做）：新增 `web/app/not-found.tsx`，复用
   `web/lib/copy.ts:261-263` 中文文案。

### 修复后的实测（本地生产构建，上游指向生产只读 API）

| 判据 | 期望 | 实测 |
| --- | --- | --- |
| `GET /ZZZZZZ` | 404，正文无 `animate-pulse` | **404**，`animate-pulse`=**0** ✅ |
| `GET /600519.SH`（真实标的） | 200（冷启动窗口内也不得 404） | **200** / 168595B，标题「贵州茅台 投研报告」 ✅ |
| `GET /a/b/c` | 404 且含中文文案 | **404**，含「找不到这个标的」，英文默认页 0 次，标题「页面不存在」 ✅ |
| `GET /ZZZZZZ` 标题 | 不是根布局默认标题 | 「页面不存在 · Aragon Research Terminal」 ✅ |
| 一次渲染只 1 次 `api.instrument` | 断言守住 | `web/tests/soft-404-dynamic-segment.test.ts` 结构断言 ✅ |

护栏：`web/tests/soft-404-dynamic-segment.test.ts`（13 条），其中一条**专门盯住**
「路由级 `loading.tsx` 不得再出现」以及「`notFound()` 的调用点必须早于 `<Suspense>`」，
把这次踩的坑变成未来的护栏（对齐 `CLAUDE.md:112`）。
