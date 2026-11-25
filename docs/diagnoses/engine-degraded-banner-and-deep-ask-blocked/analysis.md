# 首屏「示例模式 · 未安装 aragon CLI」误报 + 历史研报无法深度追问 的根因分析

- **诊断对象**：生产环境 `https://aragontrading.online/NVDA?report=b1328264222647368cd9959be772360c`
- **两个症状**：
  1. 首次进入工作台，顶部徽标显示「示例模式 · 未安装 aragon CLI」；**刷新一次**就变成「引擎已就绪」。
  2. 右下角追问面板输入问题后选「深度分析」，返回「追问失败：这份报告是临时版或降级版，请先重新生成再深度追问」。
- **报告样本**：`b1328264222647368cd9959be772360c`（`US:NVDA` v9，`claude-sonnet-4-5-20250929`，`generated_at=2026-11-24T02:49:10Z`，`status=degraded`，`groundedRatio=0.7978`，`quality.source=aragon`）
- **缺陷编号**：D1 – D6（2 个 P1 根因、2 个 P1 放大器、2 个 P2 体验/可观测缺陷）+ 用户未点名的 6 条同类隐患（§7）
- **一句话结论**：

> 两个症状**不是同一个 bug**，但同源：**「引擎/报告的真实状态」只在"冷路径"上被计算，而用户看到的每一处都是由这些慢/严路径的兜底值渲染出来的**。
> 首屏那条横幅是 `web/app/[symbol]/page.tsx` 在 SSR 拉 `/capabilities` **超时后伪造的事实**（后端冷路径实测 **9918 ms** > 前端 **8000 ms** 上限，热路径只要 **11 ms**；A/B 已确定性复现：只把 `/capabilities` 推迟 9 秒，横幅就变成「示例模式 · 未安装 aragon CLI」，直连立刻变回「引擎已就绪」）；
> 深度追问的 409 则来自 `api/app/routers/asks.py:38` 把 `degraded` 与 `provisional` 一起判死——而**生产库 6 份最新研报 100% 是 `degraded`**（`GROUNDED_THRESHOLD=0.9` 的接地区间极窄），所以「深度追问」在生产上**一次也没有成功过**（`report_asks` 只有 4 条 `cite/done`，零条 `deep`）。

---

## 1. 问题描述

### 1.1 症状 1：首屏横幅说"没有 aragon CLI"，刷新后又说"引擎已就绪"

工作台顶部状态胶囊由 `web/components/shell/RunStatusBadge.tsx:95-103` 渲染：

```ts
if (agentMode === 'mock') {
  const reason = degradedReason ? copy.capabilities.reason[degradedReason] ?? degradedReason : null;
  return <Badge tone="warn" …>{copy.capabilities.degraded}{reason ? ` · ${reason}` : ''}</Badge>;
}
```

- `copy.capabilities.degraded = '示例模式'`（`web/lib/copy.ts:194`）
- `copy.capabilities.reason.aragon_unavailable = '未安装 aragon CLI'`（`web/lib/copy.ts:198`）

也就是说，**只要 props 里 `agentMode === 'mock'` 且 `degradedReason === 'aragon_unavailable'`，横幅就逐字显示「示例模式 · 未安装 aragon CLI」**。这两个值在正常运行时根本不可能同时出现（见 §3.2 的实测：真实响应是 `agentMode="real"`, `degradedReason=null`），它们只有一个来源：SSR 的 `catch` 兜底字面量。

### 1.2 症状 2：历史研报的「深度分析」永久 409

`api/app/routers/asks.py:37-38, 89-90`：

```py
#: `deep` requires a grounded baseline; a provisional/degraded report has none (§7.3).
DEEP_BLOCKED_STATUSES = ("provisional", "degraded")
…
if report.status in DEEP_BLOCKED_STATUSES:
    raise ReportNotReady(detail={"status": report.status})
```

`ReportNotReady` 的文案就是用户看到的那句（`api/app/errors.py:271-275`）。它按**报告状态**否决，与引擎是否可用、报告是否有正文、是否有来源清单**无关**。

---

## 2. 复现步骤

以下步骤全部**只读**：不写数据库、不重启服务。命令按所在位置分三组。

### 2.1 复现症状 1（首屏假降级）——两种方式，A 确定性、B 生产空闲窗口

**A. 确定性最小复现（推荐，5 分钟，不动生产流量）**

原理：把"`/capabilities` 很慢"做成一个**可控输入**——起一个透明反向代理，只让
`/api/v1/capabilities` 延迟 9 秒（> 8s 上限），其余请求原样转发；再用**同一份生产构建**
（`/opt/aragon-trading/web-dist`）起一个旁路 Next 实例指向该代理。A/B 各一次即可。

```bash
# ① 起慢代理（8011 → 8000，capabilities +9s）
python3 /tmp/capslow_proxy.py 8011 9.0        # 源码见 docs/diagnoses/…/capslow_proxy.py

# ② 起旁路 Next（3101，指向慢代理），生产 3000 不受影响
cd /opt/aragon-trading/web-dist
sudo -u aragon env HOME=/home/aragon PATH=/opt/node22/bin:/usr/bin:/bin \
  NODE_ENV=production PORT=3101 HOSTNAME=127.0.0.1 \
  INTERNAL_API_BASE=http://127.0.0.1:8011 /opt/node22/bin/node server.js

# ③ A：SSR 被 8s 上限切断 → 假横幅
curl -s -o /tmp/reproA.html -w 'A=%{time_total}s\n' http://127.0.0.1:3101/NVDA
grep -o '.\{0,60\}示例模式.\{0,60\}' /tmp/reproA.html | head -1
grep -c '报告库' /tmp/reproA.html        # → 0（feature 被静默关掉）

# ④ B：先 kill 掉 3101 的 node，再用直连地址起同一份构建
#    INTERNAL_API_BASE=http://127.0.0.1:8000 … node server.js
curl -s -o /tmp/reproB.html -w 'B=%{time_total}s\n' http://127.0.0.1:3101/NVDA
grep -o '引擎已就绪' /tmp/reproB.html | head -1
grep -c '报告库' /tmp/reproB.html        # → 1（feature 回来了）
```

实测输出（2026-11-25 01:39Z，生产同一份构建）：

```
A_slow_capabilities=8.550734s  http=200  bytes=193040
  …</svg>示例模式<!-- --> · 未安装 aragon CLI</span><label class="theme-select"…
  grep -c 报告库    → 0     ← `features.reportLibrary === true` 不成立 ⇒ 入口不渲染

B_direct_capabilities=3.541072s  http=200  bytes=194387
  引擎已就绪
  grep -c 报告库    → 1
```

> 只把「报告库」当作 A/B 判据：它是**首屏 HTML 里唯一可见的 feature 门控标记**。
> 「深度分析」按钮与「数字可信度」徽标在 A、B 的 SSR HTML 里都是 0 次（前者要等追问面板被打开、
> 后者要等 `detail.quality.grounding` 就位才渲染），所以它们**不能**用作 A/B 证据——
> 但它们确实由同一份 `features` 驱动（`WorkspaceClient.tsx:693-700,734`），A1 修复时要一起回归。

**B. 生产空闲窗口（真实链路，但依赖"≥10 分钟无人访问"）**

```bash
curl -s -o /dev/null -w 'first=%{time_total}s\n' https://aragontrading.online/NVDA
curl -s https://aragontrading.online/NVDA | grep -o '示例模式[^<]*' | head -3
curl -s https://aragontrading.online/NVDA | grep -o '引擎已就绪' | head -3
```

> ⚠️ 诚实记录：本节点执行时该窗口**被真实流量打破**——09:35:11 一条真实浏览会话的
> RSC 预取（`GET /CN%3A600519.SH?_rsc=…`、`GET /?_rsc=…`）在 80 秒前刚好把缓存焐热了，
> 所以实测首屏 2.89s / 引擎已就绪，未能取到"冷"的那一次。这也**反过来印证了根因**：
> 判定是"冷/热"决定的，而不是"哪个用户/哪个 URL"决定的；任何一次 RSC 渲染都会重置这个窗口。
> 冷态本身已由 §2.1-A 与 §2.2 的脚本确定性复现。

同一现象也可以在 API 主机上用**新进程**稳定复现（不依赖空闲窗口）：

```bash
ssh -i ~/.ssh/inkclaw.pem root@47.82.166.177
cd /opt/aragon-trading/api
sudo -u aragon env HOME=/home/aragon \
  PATH=/opt/node22/bin:/usr/local/bin:/usr/bin:/bin \
  .venv/bin/python /tmp/probe_capabilities_latency.py
```

脚本原件：`docs/diagnoses/engine-degraded-banner-and-deep-ask-blocked/probe_capabilities_latency.py`
（它直接调用 `/capabilities` 背后的 `routers.capabilities._capabilities()`，因此**新进程 = 冷缓存**，正是"进程刚起来"或"距上次访问 > 10 分钟"时首个访客走的那条路。）

### 2.2 复现症状 2（深度追问被拒）——先看数据，再看代码

```bash
# ① 报告为什么是 degraded（而不是临时版）
sudo -u aragon env HOME=/home/aragon PATH=/opt/node22/bin:/usr/bin:/bin \
  /opt/aragon-trading/api/.venv/bin/python /tmp/probe_report_state.py \
  b1328264222647368cd9959be772360c
```

脚本原件：`docs/diagnoses/engine-degraded-banner-and-deep-ask-blocked/probe_report_state.py`

```bash
# ② 生产库的分布：最新研报有几份不是 degraded？
python3 -c "import sqlite3;c=sqlite3.connect('/opt/aragon-trading/api/data/app.db');\
print(c.execute('select status,count(*) from reports group by status').fetchall());\
print(c.execute('select status,count(*) from reports where is_latest=1 group by status').fetchall());\
print(c.execute('select mode,status,count(*) from report_asks group by mode,status').fetchall())"
```

```bash
# ③ 端到端（需要一条已登录的会话 Cookie，因为 deep 要 ask.deep 权限）
curl -sS -X POST 'https://aragontrading.online/api/v1/reports/b1328264222647368cd9959be772360c/ask' \
  -H 'content-type: application/json' \
  -H 'cookie: aragon_sid=<你的会话>' \
  -d '{"question":"sdfasfd","mode":"deep"}' -i
#   期望（实测）：HTTP/1.1 409 + {"error":{"code":"report_not_ready",
#              "message":"这份报告是临时版或降级版，请先重新生成再深度追问",
#              "detail":{"status":"degraded"}}}
```

同一路径的最小复现（不经过 UI、不产生任何写入）就是 §2.2 ① 的最后两行输出：

```
decision inputs for DEEP_BLOCKED_STATUSES:
  report.status = 'degraded'
  deep blocked = True
```

### 2.3 对照实验（证明"热了就正常"）

```bash
# 连续两次打同一个端点的 /capabilities（第一次可能吃掉 60s 的 info 缓存失效）
curl -s -o /dev/null -w 'warm1=%{time_total}s\n' http://127.0.0.1:8000/api/v1/capabilities
curl -s -o /dev/null -w 'warm2=%{time_total}s\n' http://127.0.0.1:8000/api/v1/capabilities
#   实测：warm1=2.615538s   warm2=0.011518s
```

---

## 3. 根因分析（含证据）

### 3.0 调用链全景

```
浏览器 GET /NVDA
  └─ Next RSC: web/app/[symbol]/page.tsx::loadWorkspace()
       ├─ api.instrument() / api.reports() / api.watchlist() / api.latestReport()
       └─ api.capabilities()                       ← web/lib/api.ts:295
            └─ request()  timeoutMs = TIMEOUT_MS = 8000      ← web/lib/api.ts:107,221-225
                 └─ GET http://127.0.0.1:8000/api/v1/capabilities
                      └─ routers/capabilities.py::capabilities() → _capabilities()   (:210,218)
                           ├─ check_aragon()                    ← agent/preflight.py:581
                           │    ├─ _run_info()   `aragon info --json`   （冷：2609 ms）
                           │    └─ _warn_only_checks()          ← :536-578
                           │         ├─ _run_text('doctor')     （冷：2600 ms，缓存 600s）
                           │         └─ _run_text('models')     （冷：2726 ms，缓存 600s）
                           ├─ _grounding_available() / _range_query_available() / …
                           └─ features.askDeep = ask_service.ask_deep_available()  ← 又调一次 check_aragon()
```

`_capabilities()` 是**同步端点**，整条链**跑在请求里**，没有任何"先返回旧快照、后台再刷新"的机制。

### 3.1 D1（P1，症状 1 的根因）：后端冷路径 **9918 ms** > SSR 上限 **8000 ms**

**证据 E1 —— 同一段代码，冷/热差 870 倍**（`/opt/aragon-trading/api` 上以 `aragon` 用户、新进程实测）：

```
aragon doctor 非全绿（不降级）：[FAIL] api-key   no API key for provider "anthropic"
cold (fresh process)      9917.7 ms   agentMode=real  available=True degradedReason=None keySource=env ……
warm (caches hit)           11.4 ms   agentMode=real  available=True degradedReason=None keySource=env ……

SSR ceiling (web/lib/api.ts TIMEOUT_MS) = 8000 ms
cold exceeds ceiling: True  (cold=9918 ms, warm=11 ms)
```

**证据 E1b（评审节点独立复算，2026-11-25T01:52Z，同一主机、同一脚本、未改任何代码）**：

```
cold (fresh process)      9058.7 ms   agentMode=real  available=True degradedReason=None keySource=env
warm (caches hit)            8.9 ms   agentMode=real  available=True degradedReason=None keySource=env

SSR ceiling (web/lib/api.ts TIMEOUT_MS) = 8000 ms
cold exceeds ceiling: True  (cold=9059 ms, warm=9 ms)
```

两次独立测量的结论一致（9918 ms / 9059 ms，均 **> 8000 ms**），只差在"超了多少"：

- **余量只有 13%**（9059 vs 8000）。这不是"必然踩线"，而是"冷的那一次有一半机会踩线"——
  这恰好解释了用户说的"有时是示例模式、刷新就好"（同一个 bug 的另一面：它**不稳定**）。
  这一点反过来削弱了 A3（只把超时抬到 30s）：抬超时能让横幅对，但把一个 9 秒的阻塞三连
  留在每一次冷首屏上。
- **冷路径的 7923 ms 可以逐项复算**（同一新进程实测，见下表 E2 的复算）：`info` 2604.6 ms +
  `doctor` 2598.0 ms + `models` 2720.4 ms = **7923 ms**；剩下的 ≈1136 ms 是**每进程一次**的
  其它工作（schema 编译、指纹、DB 首查）——`warm` 只有 8.9 ms，所以那 1136 ms 不属于每次请求。
  **这条对验收标准有直接影响，见 §9-1 的修订。**
- 被怀疑的第二个冷路径 `session_dir_size_mb()`（`preflight.py:277-298`，`os.walk` 整个会话目录）
  实测只有 **8.1 ms**（目录 0.0 MB），**不是**本次的贡献者，A2 不需要动它。

**证据 E1c —— `/capabilities` 是同步端点，跑在 FastAPI 的线程池而不是事件循环上**
（`routers/capabilities.py:210-215` 是 `def` 而非 `async def`）。所以它**不会**卡住 SSE 心跳与
其它协程；真正的代价是"这一次首屏等 9 秒"加上"一个线程池槽被占 9 秒"。A2 之后的收益主要
体现在首屏 TTFB，而不是并发能力——这一点决定了 A2 的验收要看 TTFB（§9-3），而不是看吞吐。

**证据 E2 —— 冷路径的钱花在三处阻塞子进程上**（同一台机器，直接量 CLI）：

| 子进程 | 实测 | 缓存 TTL（`api/app/agent/preflight.py`） |
| --- | --- | --- |
| `aragon info --json` | **2609 ms** | `CACHE_TTL_SEC = 60.0`（:36），失败 10s（:37） |
| `aragon doctor` | **2600 ms** | `SELF_CHECK_TTL_SEC = 600.0`（:51），见 `_warn_only_checks`（:559-569） |
| `aragon models` | **2726 ms** | 同上 |
| 合计 | **7935 ms** | —— |

**证据 E3 —— 前端那条硬上限是谁**：

```ts
// web/lib/api.ts:107
const TIMEOUT_MS = 8000;
// web/lib/api.ts:221-225
const { … timeoutMs = TIMEOUT_MS … } = options;
const controller = new AbortController();
const timer = setTimeout(() => controller.abort(), timeoutMs);
// web/lib/api.ts:267-273 —— 超时被归一成 408 timeout
if (error instanceof DOMException && error.name === 'AbortError') {
  throw new ApiError(408, { error: { code: 'timeout', … } });
}
```

**证据 E4 —— 超时后发生什么**（这就是那条假横幅的产地）：

```tsx
// web/app/[symbol]/page.tsx:39-57
api.capabilities().catch(
  () =>
    ({
      aragon: {
        available: false,
        versionOk: false,
        hasApiKey: false,
        ajv: false,
        canStructured: false,
        hasSubmitResult: false,
        extraAllowTools: [],
        errors: [],
        degradedReason: 'aragon_unavailable',   // ← 伪造的具体原因
      },
      agentMode: 'mock',                        // ← 伪造的运行模式
      dataProviders: [],
      features: {},                             // ← 五个 feature 全部变 undefined
      limits: {},
    }) as unknown as Capabilities,
),
```

`agentMode: 'mock'` + `degradedReason: 'aragon_unavailable'` 正好是 `RunStatusBadge` 拼出「示例模式 · 未安装 aragon CLI」的两个输入（§1.1）。而真实状态是 `agentMode="real"`、`degradedReason=null`（E1、E5）。

**为什么"刷新就好了"**：三层缓存（info 60s / doctor 600s / models 600s）在**第一次**请求里被填满，之后 60 秒内的任何请求都在 **11 ms** 内返回（E1、§2.3 的 `warm2=0.011518s`），SSR 自然拿得到真值。所以现象是「**冷的那一次错，热的每一次对**」，而"第一次进来"恰好总是冷的那一次——生产 API 已经连续运行 25 小时（`ActiveEnterTimestamp=Tue 2026-11-24 00:03:54 CST`），没有任何重启参与其中，说明这**不是启动竞态，而是稳态行为**。

**为什么用户的 URL 更容易踩到**：`/NVDA?report=…` 的 SSR 里 `api.report(reportId)`（`page.tsx:143-145`）与 `/capabilities` 串在同一个渲染里（前者 await 在 `loadWorkspace` 之后），页面的 TTFB 进一步被推高；只有 `/capabilities` 那一路有 8s 兜底，所以"错"只体现在横幅与 feature 上。

**证据 E7 —— 确定性 A/B（同一份构建，唯一变量是 `/capabilities` 的耗时）**，见 §2.1-A：

| | `/capabilities` 上游 | 首屏 TTFB | 横幅 | 「报告库」入口 |
| --- | --- | --- | --- | --- |
| A | 慢代理（+9s） | **8.55 s** | **示例模式 · 未安装 aragon CLI**（HTML 原文：`示例模式<!-- --> · 未安装 aragon CLI`） | **0 次渲染** |
| B | 直连（热，~11 ms） | **3.54 s** | 引擎已就绪 | 1 次渲染 |

同一个 URL、同一份 `web-dist`、同一个 API，唯一差别是"那一次 `/capabilities` 有没有超过 8 秒"。
判定是"冷/热"决定的，而不是"哪个用户/哪个 URL"决定的（这条推论在生产上也成立：一条真实的 RSC 预取就能把窗口焐热，见 §2.1-B 的记录）。

### 3.2 D2（P1，症状 1 的放大器）：兜底字面量不是"未知"，是**编造的事实**

三个问题叠在里面：

1. **具体原因被编出来**：真实原因是"探测超时 / 状态未知"，兜底却断言 `aragon_unavailable`（"未安装 CLI"）。这会让用户去装一个**已经装好并在工作**的 CLI（E1：`available=True`）。
2. **模式被改写为 `mock`**：它把"未探测"说成"示例模式"，于是横幅里那句"示例模式"永远先于一切判断出现（`RunStatusBadge.tsx:95` 的分支在 `canProbe` 判断**之前**，所以连非管理员也会看到）。
3. **`features: {}` 静默关掉五个入口**：`WorkspaceClient.tsx:691-700` 用 `=== true` 判定，`undefined` 一律当关闭：

   | feature | 首屏（兜底）表现 | 刷新后 |
   | --- | --- | --- |
   | `askDeep` | 追问面板只剩"引用式检索"（`:693`） | 出现「深度分析」 |
   | `askConversation` | 多轮会话不可用（`:694`） | 可用 |
   | `reportLibrary` | 「报告库」入口消失（`:698`） | 出现 |
   | `rangeQuery` | 区间反查不可用（`:699`） | 可用 |
   | `grounding` | **整个可信度层（徽标/接地三态）不渲染**（`:734` → `ReportPanel.tsx:138`） | 渲染 |

   这正是"有时候看不出报告有多少数字没接地"的机制——它与症状 2 直接相关：用户在同一屏里既看不到"这份报告曾被判定为降级"，也点不到"深度追问"。

### 3.3 D3（P1，症状 1 的存活条件）：首屏 capabilities 一次写入，之后永不刷新

`WorkspaceClient` 把 `capabilities` 当**纯 props** 用（`web/components/shell/WorkspaceClient.tsx:678-700`），整个 `web/` 里**没有任何一处**在浏览器端重新拉 `/capabilities`：

```
$ grep -rn "capabilities(" web/
web/app/[symbol]/page.tsx:39:      api.capabilities().catch(
web/app/reports/page.tsx:46:    api.capabilities().catch<Capabilities | null>(() => null),
web/components/workflow/AssistPanel.tsx:63:    queryFn: () => api.capabilities(),     ← 只有管理端流程编辑器用
web/tests/…
```

nginx 侧也印证了这一点：`/var/log/nginx/aragon-trading.access.log` 里**今天没有一条** `capabilities` 请求（浏览器从不直连它），所以首屏那一份错值会**一直跟随这个页面实例**，直到用户手动刷新（正好是用户的描述）。

### 3.4 D4（P0 产品级，症状 2 的根因）：`degraded` 被当作"不可问"，而 `degraded` 是**默认态**

**证据 E5 —— 这份报告完全不是"临时版"**：

```
reports row:
{ "id": "b1328264222647368cd9959be772360c", "instrument_id": "US:NVDA", "version": 9,
  "status": "degraded", "model": "claude-sonnet-4-5-20250929", "provider": "anthropic",
  "generated_at": "2026-11-24T02:49:10Z", "as_of": "2026-11-24T02:46:50Z",
  "is_latest": 1, "archived": 0, "run_id": "e4d100c3bdca477194b32ff723cf9b3b",
  "grounded_ratio": 0.7978 }

quality: { "source": "aragon", "groundedRatio": 0.7978, "missingSections": [],
           "prunedBlocks": 0, "ungroundedCount": 36,
           "grounding": { "factClaims": 178, "factMissing": 36, … } }

runs pointing at this report: 1
  run=e4d100c3bdca477194b32ff723cf9b3b status=succeeded stage=persist model=deepseek-flash error=None

decision inputs for DEEP_BLOCKED_STATUSES:
  report.status = 'degraded'
  deep blocked = True
```

它拿到了完整正文（`missingSections: []`、`prunedBlocks: 0`）、真实来源清单（`source="aragon"`）、一份成功落库的 run——**只是 `groundedRatio` 0.7978 差一点点没到阈值**：

```py
# api/app/services/report_validator.py:42
GROUNDED_THRESHOLD = 0.9
# :769-783 —— 状态阶梯：只有"零错误 + 零截断 + 零抢救 + 接地率≥0.9"才给 ready
elif ratio < GROUNDED_THRESHOLD or missing:
    status = "degraded"
```

**证据 E6 —— 生产库里 `degraded` 是 100%**：

```
reports by status: [('degraded', 6), ('superseded', 8)]
latest-by-status:  [('degraded', 6)]
asks by mode/status: [('cite', 'done', 4)]      ← 一条 deep 都没有
```

结论：`status == "ready"` 在当前的接地口径下几乎不可达（配合 `docs/diagnoses/grounding-trust-integrity/analysis.md` 已记录的"接地是字符串成员判断、会把推导值判成编造"，0.9 的门槛实际上把**每一份真报告**都判成 `degraded`）。因此 `DEEP_BLOCKED_STATUSES = ("provisional","degraded")` 等价于"**永久关闭深度追问**"——`report_asks` 里零条 `deep` 行就是它的墓碑。

而 `deep` 管线本身**根本不依赖 `ready`**：`run_deep()`（`api/app/services/ask_service.py:583+`）从 `report.doc` 重建工作区（`prepare_ask_workspace`）、渲染 prompt（`ask_runner.render_ask_prompt`，`sources` 为空也不崩，`ask_runner.py:74,92`），全程不读 `report.status`。真正需要"接地基准"的只有 `cite` 档的 `grounded` 判词，而 `cite` 档对 `degraded` 一直是放行的（`asks.py:82-84`）。所以这条门是**设计层面的过度否决**，不是技术约束。

**证据 E8 —— 同一份报告，免费的 `cite` 档答得好好的（13 ms）**：

```bash
curl -s -X POST 'http://127.0.0.1:8000/api/v1/reports/b1328264222647368cd9959be772360c/ask' \
  -H 'content-type: application/json' \
  -d '{"question":"毛利率和营收增速怎么样","mode":"cite"}'
```

```
http=200  t=0.013s   grounded=true   confidence=0.5   hits=5
命中章节 = ['fundamentals', 'thesis', 'valuation']
top hits: valuation#3(scenario, score 1.00) · fundamentals#0(table, 0.94, citations=[S3])
          · thesis#3(paragraph, 0.72, citations=[S3]) …
```

也就是说：这份报告有正文、有来源（S3）、检索 5 命中、13 毫秒返回——**它唯一"不够格"的地方是接地率 0.7978 < 0.9**，而 `cite` 档恰恰是那个会把未接地数字当证据的档（它只回原文，不生成），却被允许；真正受 `grounding` 影响最小的 `deep` 档反被禁。这条门与它自己的理由**方向相反**。

> 设计稿确实这么写了（`docs/plans/investment-research-report/spec.md:1057`、`:1890`：「对 `provisional`/`degraded` 报告发起 `deep` 追问（接地基准不完整，追问会把噪声当依据）」）。**但那条理由是为 `provisional` 写的**——`provisional` 是"失败说明书"，`doc.sources` 是空数组（spec 自己在 `V4-P2-9` 里点明了）。把 `degraded`（有正文、有来源、有模型）与它同罪，代价是整个功能 0 次使用。

### 3.5 D5（P2，症状 2 的体验放大器）：错误码没有"下一步"，前端也不认这个码

- `ReportNotReady` 只给了 `detail={"status": …}`，**没有** `suggestMode`（对比 `TooManyAsks` 会给 `suggestMode:"cite"`，`asks.py:101-108`），也没有"哪些内容仍可用"的说明。
- 前端对 `report_not_ready` **没有任何专门处理**（`web/` 全仓 grep 无此串），它落进通用错误分支，把服务端那句话原样显示（`web/components/ask/useAskStream.ts:653-656` → `copy.ask.failed` 前缀 = "追问失败"）。
- 于是用户得到的信号是"这个功能坏了 / 这份报告没救了"，而事实是"免费的引用式检索完全可用，且是这份报告的正确问法"。

### 3.6 D6（P2，可观测性）：这条链上**没有一个字节**留下来

```tsx
// web/app/[symbol]/page.tsx:39 —— catch 里没有任何 log / metric / response header
api.capabilities().catch(() => ({ … }))
```

后端也不知道自己被超时弃掉了（请求会继续跑完 9.9s 并把 200 写到已关闭的 socket，uvicorn 访问日志里看不到耗时）。所以这个 P1 在生产上活了很久、没有任何告警，只能靠用户肉眼发现——**"错得体面"比"错得明显"更贵**。

### 3.7 反例与替代解释（评审节点补充，全部为只读复算）

评审节点在**同一台生产机**上用只读查询（`sqlite3` 的 `mode=ro`）与只读探针复核了下面 7 条，
分成三类：**3 条原报告没有排查的替代解释**（3.7.1 / 3.7.3 / 3.7.4，均已排除）、
**1 条原报告判错的场景**（3.7.2，已改判）、**3 条证据补强**（3.7.5 – 3.7.7）。

#### 3.7.1 已排除的替代解释 1：`FORCE_PREFLIGHT=1` 会让"每一次"都慢

如果生产开了 `FORCE_PREFLIGHT`，`check_aragon()`（`preflight.py:589`）会**完全不读缓存**，
于是每一次 `/capabilities` 都是 9 秒、每一次首屏都错——用户"刷新就好了"的观察就**不可能**
出现。所以这条必须先排除，否则 D1 的"冷/热"叙事就是错的。

```
$ grep -E '^(FORCE_PREFLIGHT|AGENT_MODE|ARAGON_BIN|ARAGON_SELF_CHECK)=' /opt/aragon-trading/.env
AGENT_MODE=auto
FORCE_PREFLIGHT=0          ← 缓存生效，冷/热叙事成立
ARAGON_BIN=                ← 空 ⇒ resolve_binary() 走 shutil.which("aragon")
                           ← ARAGON_SELF_CHECK 缺失 ⇒ 默认开 ⇒ doctor/models 真的会跑
```

四条一起把"是配置导致每次慢"排除，并把原报告 §8 里那条"`ARAGON_SELF_CHECK` 生产未关"
从假设升级为**已验证**。

#### 3.7.2 已改判的解释：**API 重启不会**产生那条横幅（原报告判错）

原报告 §4 把"API 重启后的第一个访客"列为触发场景。**这条是错的**：

```py
# api/app/main.py:412 —— lifespan 启动段里已经预热过一次
capability = check_aragon()
```

`check_aragon()` 内部会连带跑 `_warn_only_checks()`（`preflight.py:670`），所以进程刚起来时
`info`(60s) / `doctor`+`models`(600s) **三层缓存都是热的**。重启后的第一个访客拿到的是 ~9 ms
的结论，不会看到假横幅。真正的、也是唯一的触发条件是**"≥600 秒没有任何一次 `check_aragon()`
调用"**（注意不是 60 秒：60 s 之后 `info` 会重跑，但 `doctor`/`models` 仍在 600 s 缓存里，
那一次只是 2.6 s，**还没到 8 s**）。这条更正有两个直接后果：

1. 影响面比原报告写的**窄**（少一个场景），但**性质没变**：这是个稳态缺陷，不是启动竞态。
2. **A2 的一半已经存在**。原报告 §5.1 把 A2 描述成"进程启动时预热一次 + 后台按 TTL 刷新"，
   而"启动时预热一次"就是 `main.py:412` 这一行。**A2 真正缺的只有"后台按 TTL 刷新"**——
   这让 A2 从"后端 2–3 处 + 快照类型 + `snapshot_age_ms`"缩成"`lifespan` 里加一个常驻协程"。

#### 3.7.3 已排除的替代解释 2：另一个冷路径 `session_dir_size_mb()` 是不是也慢？

`_capabilities()` 里除了三个 CLI，还有一次 `os.walk` 整个会话目录（`preflight.py:277-298`）。
如果它也要 2 秒，A2 就会漏掉一半。实测（新进程、首调）：**8.1 ms**，目录 0.0 MB。
**不是贡献者**，A2 不需要动它（§3.1 的 E1b 已记录）。

#### 3.7.4 已排除的替代解释 3：`TIMEOUT_MS` 是不是被别处的慢请求一起吃掉了？

`loadWorkspace()`（`page.tsx:37-61`）里四个调用是 `Promise.all` 并行、**各自持有自己的
AbortController 与定时器**（`api.ts:224-225`），所以 `instrument` / `reports` / `watchlist` /
`latestReport` 慢**不会**让 `capabilities` 提前超时。E7 的 A/B 也印证了这一点：唯一被改的变量
是 `/capabilities` 的 9 秒延迟，横幅就翻转。**D1 的因果链没有被"并行请求拖累"污染。**

#### 3.7.5 证据补强：**这 6 份"降级"报告全都是完整正文**（不只是 b1328）

只读查询全表 14 行（`sources` / `sections` 从 `doc_json` 直接数）：

```
14 report rows
  v1   degraded    latest=1 doc.provisional=False sources=3 sections=5
  v1..v8 superseded latest=0 doc.provisional=False sources=3 sections=5   ← 8 个历史版本
  v9   degraded    latest=1 doc.provisional=False sources=3 sections=5
status-vs-document mismatches: 0
```

这条比原报告的 E5/E6 更硬：`degraded` **不是**"内容缺失"的同义词——14 行**全部**有 3 条来源、
5 个章节，`doc.provisional` 全是 `False`。而 `provisional`（失败说明书）在文档里有一个
**持久标记** `"provisional": true`（`report_validator.py:1219`，且它就在 schema 里：
`report_doc.schema.json:24`）以及 `"sources": []`。**D4 的"degraded 应该有正文"因此是实测事实，
不是推断。**

#### 3.7.6 证据补强：`0.9` 这个门槛在状态阶梯上**被执行了两次**（原报告只提到一处）

原报告 §3.4 断言"只是 `groundedRatio` 0.7978 差一点点没到阈值（`report_validator.py:769-783`）"。
按行号读这段代码，`degraded` 有**五个**来源，且 `0.9` 出现两次：

```py
# api/app/services/report_validator.py:269-278 —— 第一次：对"评分视图"再算一遍接地率
def _model_grounding_repair(doc, snapshot) -> str | None:
    ratio = grounding_report(doc, snapshot).ratio
    if ratio < GROUNDED_THRESHOLD:          # ← 同一个 0.9
        return "模型正文数字溯源比例低于门限"

# :755-757 —— 它被转成 signal_quality_degraded
if scoring_doc is not None and not errors and (reason := _model_grounding_repair(scoring_doc, snapshot)):
    repairs.append(reason); signal_quality_degraded = True

# :765-783 —— 状态阶梯：五个理由是"或"的关系
if provisional:                              status = "provisional" if not errors else "degraded"
elif errors or signal_quality_degraded:      status = "degraded"     # ← 0.9 的第 2 个入口
elif clamp["count"]:                         status = "degraded"
elif salvage is not None and salvage.used:   status = "degraded"
elif mock:                                   status = "ready"
elif ratio < GROUNDED_THRESHOLD or missing:  status = "degraded"     # ← 0.9 的第 1 个入口
else:                                        status = "ready"
```

对 b1328 的只读复核，把其中三个理由**证伪**了（`quality_json` 里根本没有这两个键 ⇒ 没发生）：

```
quality keys = ['cost','engine','groundedRatio','grounding','missingSections',
                'prompt','prunedBlocks','source','ungroundedCount','workflow']
  clamp   = null     ← 没收敛过（:771 未触发）
  salvage = null      ← 没抢救过（:774 未触发）
  missingSections = [] / prunedBlocks = 0 / groundedRatio = 0.7978 / ungroundedCount = 36
```

**结论（比原报告更精确，也更有利于 B1）**：`clamp` 与 `salvage` 已证伪，剩下的 `errors` 与
`signal_quality_degraded` **不会写进 `quality`**（`ValidationOutcome.quality` 的键集合见
`report_validator.py:198-226`，没有 `errors`/`repairs`），所以**单看这一行无法证明是哪一个分支**；
但由于 `0.7978 < 0.9` 恒成立，`ratio` 这一支**一定**也成立（`:780`），而 `_model_grounding_repair`
用的**是同一个 0.9**（`:276`），所以 `signal_quality_degraded` 几乎必然也是 True。
**无论落在哪一支，"这份报告为什么是 degraded"的答案都收敛到"0.9 这个门槛"，而不是"正文不全"。**
这就是 B1 成立的全部前提，而它对"到底哪一支"不敏感——**原报告的结论正确，但归因不够精确，
且漏了第二条执行点**。这对 §7-1（"把 ready/degraded 的语义收窄成内容完整性，把接地率降级为
独立指标"）是硬约束：**只改 `:780` 不改 `:276`，报告状态不会变**。

#### 3.7.7 证据补强：`status` 把两件事混成一个字段（B1 的边界前提）

`Report.status` 的取值域是 `ready|degraded|provisional|superseded`（`models/report.py:22`），
但其中 `superseded` **不是**"内容质量"，而是"不是最新版"。新版本落库时，旧版被无条件改写：

```py
# api/app/services/report_service.py:631-638 —— 被顶下来的那一版，状态被覆盖成 superseded
session.execute(update(Report).where(..., Report.is_latest == 1).values(is_latest=0, status="superseded"))
# :620 —— archived 同样写成 superseded
# :625-626 / :687 —— 反过来：重新扶正时 superseded 会被**改写成 ready**（不是恢复原状态）
if handover.status == "superseded": handover.status = "ready"
```

两个后果，B1 必须正面回答（见 §5.3-B1）：

1. **一份 `provisional`（失败说明书）被新版本顶下来之后，状态就变成 `superseded`**，
   于是 `DEEP_BLOCKED_STATUSES = ("provisional",)` 对它是**放行**的——B1 想守的那条线会漏。
2. 反过来，被扶正的旧版会被写成 `ready`（丢掉了 `degraded` 这个事实），所以**任何"以 status
   为前提"的功能都会随版本操作漂移**。

今天生产上 `mismatch: 0`（还没有 provisional 行），所以这条是**潜在洞**，不是现网故障——
它不阻塞 B1 上线，但它决定 B1 该怎么写（§5.3-B1 给了一个一行就能堵住的写法）。

---

## 4. 影响面

| 影响 | 范围 | 证据 |
| --- | --- | --- |
| 「示例模式 · 未安装 aragon CLI」假警报 | **每一次"冷"首屏**——判定窗口是"≥10 分钟没有任何 RSC 渲染"（`info` 60s / `doctor`+`models` 600s），Next 的链接预取也算一次渲染，所以窗口会被站内浏览重置（§2.1-B 实测记录）。真正的触发场景：**长空档（≥10 分钟无人渲染）后的第一个访客**；注意 **API 重启本身不触发**——`main.py:412` 在启动时已经 `check_aragon()` 预热过一次（见 §3.7 的更正） | E1（9918 ms vs 8000 ms）、E1b（9059 ms 复算）、E7（A/B）；`ActiveEnterTimestamp` 25 小时未重启 |
| 首屏五个入口错位消失 | 同一次访问内：深度追问、多轮会话、报告库、区间反查、**接地可信度层**全部不渲染，直到手动刷新 | `page.tsx:52-56` + `WorkspaceClient.tsx:691-700,734` |
| 用户对引擎的信任 | 横幅文案直接指向"没装 CLI"，与事实（`available=true`，正在用 `claude-sonnet-4-5` 出报告）相反；管理员会被引去修一个不存在的问题 | E1、E5 |
| **深度追问 100% 不可用** | `0/6` 最新报告可深度追问；生产 `report_asks` 里 **0 条 deep** | E6 |
| 多轮追问（`askConversation`）被连带 | 深度是会话的付费档；只剩 cite 时会话深度受限 | `WorkspaceClient.tsx:693-694` |
| 错误引导 | 409 文案让用户"先重新生成"——重新生成后**仍然是 `degraded`**（0.9 门槛），形成死循环 | §3.4 |
| 运维可观测性 | 无日志、无 header、无 metric；需要 SSH 上机手工量才能定位 | §3.6 |
| 同源风险（未爆发） | 任何"慢端点 + 静默兜底"的组合都会复刻这个模式：`AssistPanel.tsx:63` 每次打开都拉 `/capabilities`（冷时 9.9s，管理端会看到 8s 超时错误）；`TIMEOUT_MS=8000` 是全站单值 | §7 |

---

## 5. 候选修复（对比表）

### 5.1 症状 1（首屏假"示例模式"）

| # | 方案 | 改动 | 侵入性 | 风险 | 工作量 |
| --- | --- | --- | --- | --- | --- |
| **A1** | **把"未知"当未知**：`web/app/[symbol]/page.tsx:39-57` 的兜底改为 `agentMode: 'unknown'` + `degradedReason: null` + `probe: 'unknown'`；`RunStatusBadge` 增一个中性分支「引擎状态检测中」；`features` 不伪造 `{}` 而是保留 `undefined` 语义（或加 `unknown: true` 让 UI 显示"正在检测"而不是"不可用"） | 前端 3 处 + 类型 1 处 | **低**（纯前端、无接口变更） | 需要同时改 `web/lib/types.ts:894+` 的 `agentMode` 联合类型与 4 个消费点；有既有单测 `capabilities-runtime.test.tsx` / `permission-trimming.test.tsx` 需同步 | 0.5–1 天 |
| **A2** | **把冷路径搬出请求路径**：`check_aragon()` 在进程启动时预热一次，之后由后台任务按 TTL 刷新；`/capabilities` **永远**只读进程内快照（`stale-while-revalidate`），`doctor`/`models` 改为异步非阻塞（不进首屏）。必要时给 `_capabilities` 加 `snapshot_age_ms` 字段 | 后端 2–3 处（`preflight.py` 加 `refresh_async()`/后台线程，`main.py` 启动时触发；`capabilities.py` 只读快照） | **中**（触及引擎探测的唯一判据 `check_aragon`） | 需保证"管理员点『强制探针』后能立刻看到新结论"（`/agent/probe` 走 `force=True`，不受后台快照影响）；单 worker 下后台线程必须只碰 SQLite 短事务；`ask_deep_available()` 的语义会变成"按最近一次探测"——需要一条"最近探测 > 5 分钟则 UI 提示" | 1–2 天 |
| **A3** | 只调大 SSR 超时：`api.capabilities(30)` 传 `timeoutMs: 30000` | 1 行 | **很低** | 首屏 TTFB 直接变 10s+（冷时），把"错误横幅"换成"页面卡住"，`LCP` 与 `check-bundle` 预算都会失守。**治标不治本** | 0.1 天 |
| **A4** | 客户端补拉：`WorkspaceClient` 挂载后 `useQuery(['capabilities'])` 再取一次（`staleTime: 60s`），拿到真值后覆盖 props | 前端 1 处 + 一个 hook | 低 | 只治"错值留存"，不治"首次错值"，且会出现一次可见的状态跳变（示例模式 → 引擎已就绪），比误报好但仍是闪烁 | 0.5 天 |

### 5.2 症状 2（历史研报不能深度追问）

| # | 方案 | 改动 | 侵入性 | 风险 | 工作量 |
| --- | --- | --- | --- | --- | --- |
| **B1** | **按"有没有可问的正文"而不是按状态名判**：`DEEP_BLOCKED_STATUSES` 收敛为 `("provisional",)`；`degraded` 放行，并把 `report.quality.ungroundedCount` 作为 `detail` 一起回传给 UI（"本报告 36 处数字未接地，深度回答以报告原文为限"） | 后端 1 行 + UI 1 处提示 | **很低** | 与 spec §7.3 的原意冲突，需要在 `docs/plans/.../spec.md` 里显式记一条修订（"V16：degraded 放行"）；`degraded` 报告里未接地的数字会被模型引用——但这本来就是"读者已知的降级事实"（报告头已标 36 处），且 cite 档一直在这么做 | 0.5 天（含单测） |
| **B2** | 分档：`ready`/`degraded` 放行；`provisional` 也放行但降级为"从快照与问题作答"（`render_ask_prompt` 对空 `sources` 已能工作，`ask_runner.py:74,92`），answer 的 `citations` 恒为空 + UI 明示"无来源清单" | 后端 2 处 + prompt 1 段 | 中 | `provisional` 没有正文，模型只能凭快照作答 → 幻觉面变大；需要 `ask.schema.json` 的 `denied`/`confidence` 语义配合，且必须给 UI 一个第三种"低依据"态 | 2–3 天 |
| **B3** | 保留门，但**自动降级**：`deep` 被拒时 200 返回一个 `cite` 答案 + `downgraded: true`（把 409 变成"我们替你换成了引用式检索"） | 后端 1 处 + schema 1 字段 | 中 | 违反"不做静默降级"的既有纪律（`AskDeepUnavailable` 的注释明确写过）；用户以为自己在深度追问，实际拿到的是检索结果 | 1 天 |
| **B4** | 只改文案与引导：409 加 `suggestMode:"cite"`，前端认这个码并提供"改用引用式检索"按钮 | 后端 1 行 + 前端 1 分支 | 很低 | **不满足用户诉求**（"随时都能和 Agent 问答交互"），但可作为 B1 的配套 | 0.3 天 |

### 5.3 候选修复的边界审计（评审节点补充）

先把判定摆出来，理由在下面：

| 方案 | 判定 | 一句话理由 |
| --- | --- | --- |
| **A2**（去根因） | **采纳，但比原描述小得多** | 启动预热已存在（`main.py:412`），只缺"后台按 TTL 刷新"一个常驻协程 |
| **A1**（不撒谎） | **采纳，但"features 怎么办"必须显式决策** | 兜底把 `features` 从 `{}` 改成 `undefined` 仍然等于"全关"，改不成"可用" |
| **A3**（抬超时） | 否决（原报告已否决，此处补强） | E1b：9059 vs 8000 只差 13%，抬到 30s 会把 9 秒留在每一次冷首屏 |
| **A4**（客户端补拉） | **并入 A1** | A4 与 A1 其实只差"要不要给用户一个手动按钮"，不该是两个方案 |
| **B1**（degraded 放行） | **采纳，但判据要落在文档而不是 status** | §3.7.7 的 `superseded` 会洗掉"这是失败说明书"这个事实 |
| **B2**（provisional 也放行） | 维持"单独立项" | 需要第三种"低依据"UI 态与 `ask.schema.json` 语义，不该夹带 |
| **B3**（静默换 cite） | 否决（原报告已否决，同意） | 与 `errors.py:294-303` 写下的"不做静默降级"直接冲突 |

#### 5.3-A1 兜底语义：`features: {}` 不是"标点问题"，是一条产品决策

原报告说 A1 要把 `features` "不再用 `{}` 冒充全关（或加 `unknown: true`）"。但代码里
`WorkspaceClient.tsx:691-700` 的判定是 `=== true`，`undefined` 与 `false` **同样关**：

```tsx
askDeep: capabilities.features.askDeep === true && canDeepAsk,     // :693
reportLibrary: capabilities.features.reportLibrary === true,        // :698
rangeQuery: capabilities.features.rangeQuery === true,              // :699
…
groundingEnabled={capabilities.features.grounding === true}         // :734
```

也就是说：**A1 只改兜底字面量、不改判定，五个入口照样消失**，用户"随时进来都能用"的诉求
仍然不满足。三种写法各自的代价：

| 写法 | 效果 | 风险 |
| --- | --- | --- |
| 保持 fail-closed（`undefined` = 关） | 横幅变中性，但入口仍消失到下次刷新 | 用户仍要刷新一次；**不满足诉求** |
| 改成 fail-open（缺省 = 开） | 入口都在 | 违反 `capabilities.py` 头部写下的 "each defaults to `False` — 入口出现却点不动是 V4-P2-4 修掉的缺陷" |
| **fail-closed + 一次手动"重新检测"**（建议） | 横幅中性 + 一个按钮把 `/capabilities` 重取一次并就地覆盖 props | 需要一个客户端 state 覆盖 props，约 30 行；但**恢复路径是确定的**，不靠用户猜"刷新一下试试" |

第三条是唯一同时满足"不撒谎"与"不靠刷新自救"的写法，而且它就是 A4 的自然形态
（A4 的 `useQuery` + `staleTime` 只是把"按钮"换成"挂载即重取"）。**建议直接合并成 A1-a**：
挂载后 `staleTime: 30s` 自动重取一次（A4），并把同一段逻辑接在一个"重新检测"按钮上（A1）。

**A1 还必须覆盖三个原报告没列的消费点**（都是 `agentMode` 的类型/分支现场）：

| 现场 | 现状 | `'unknown'` 会怎样 |
| --- | --- | --- |
| `web/lib/types.ts:951` | `agentMode: 'real' \| 'mock'` | 联合类型要加 `'unknown'` |
| `web/components/generation/GenerationOverlay.tsx:40,286` | `agentMode === 'mock' ? mockNotice : realNotice` | **`'unknown'` 会落进 `realNotice`**——反向编造"真实引擎"，A1 必须给它一个中性句 |
| `web/components/workflow/AssistPanel.tsx:66` | `capabilities.data?.agentMode === 'mock' ? 'mock' : 'aragon'` | **`'unknown'` 会被标成 `'aragon'`**——同样是编造，方向相反 |

另有一条**既有先例**可以直接抄：`web/app/reports/page.tsx:46` 的兜底是
`api.capabilities().catch<Capabilities | null>(() => null)`——**"不知道"就说 `null`**，
而不是伪造一份假的 `Capabilities`。`page.tsx:39` 是这个仓库里**唯一**编造兜底的调用点，
A1 的做法应当向 `reports/page.tsx` 看齐。

**回归面比原报告写的更小**：`web/tests/permission-trimming.test.tsx:146-162` 两个用例分别显式
传 `agentMode="real"` / `"mock"`，加一个 `'unknown'` 分支**不会**打破任何既有断言
（联合类型放宽后字面量仍可赋值）。所以 A1 的成本主要在新增用例，不在改旧用例。

#### 5.3-A2 边界：一半已存在、必须 `to_thread`、间隔要小于 TTL

- **已存在的一半**：`main.py:412` 的启动预热（见 §3.7.2）。A2 只需要在 `lifespan` 里再加一个
  常驻协程，照抄**同一个文件里已有的模板** `_sweep_loop()`（`main.py:215-241`，它已经在用
  `await asyncio.to_thread(...)`，见 :236）。
- **必须 `await asyncio.to_thread(check_aragon)`**：API 是**单 worker**（架构不变量 1），
  而 `check_aragon` 最坏要 30s+15s+30s 的阻塞子进程。直接在协程里同步调用会把 SSE 心跳、
  run 推进、取消路径全部卡住——这正是 `ask_service.py:621-625` 已经踩过并修好的坑。
- **刷新间隔必须 < 60s**（建议 45s）：`info` 的 TTL 是 60s（`preflight.py:36`）。间隔 ≥ TTL 等于
  没刷新，请求路径仍会自己 spawn。
- **失败分支要单独看**：`probe_ok=False` 时 TTL 只有 10s（`:37`），刷新协程每 45s 才跑一次，
  于是"引擎刚坏"的那 10–45 秒里，请求路径仍会**自己** spawn 一次（24.6 秒）。这不是新问题，
  但它是"A2 之后 `/capabilities` 仍可能慢"的唯一残留——**建议在刷新协程里对失败态用 10s 间隔
  重试**，或者接受残留并用 A1 的中性态兜住。
- **`/agent/probe` 的 `force=True` 不受影响**（`agent_probe.py:239` 显式传 `capability=…`），
  所以"管理员点强制探针能立刻看到新结论"这条不变量不会破。
- **不需要**新造快照类型、不需要 `snapshot_age_ms`：`check_aragon()` 自己就是那份快照，
  它已经有 `checkedAt`（`_remember()`，`preflight.py:690`）。原报告 §5.1 把这两样列进 A2，
  属于"做多了"。

#### 5.3-B1 边界：判据落在文档、不要扩 wire、权限顺序会变

1. **`status` 不足以表达"这是失败说明书"**（§3.7.7）。把元组收成 `("provisional",)` 会漏掉
   "被新版顶下来的 provisional"（状态被改写成 `superseded`）。**一行就能堵住**，且不依赖状态：

   ```py
   # api/app/routers/asks.py:38 附近
   def _is_transcript(report) -> bool:
       """失败说明书在**文档里**留了持久标记，状态字符串会漂移（§3.7.7）。"""
       doc = report.doc
       return doc.get("provisional") is True or not (doc.get("sources") or [])
   ```

   两个判据都已在 schema 里（`report_doc.schema.json:24` 的 `provisional` 与 `sources`），
   不需要新字段，也不需要迁移。
2. **不要**把 `ungroundedCount` 塞进 202 响应。`AskQueuedResponse`（`schemas/ask.py:98-105`）
   是线格式，加字段要同步 `web/lib/types.ts`（架构不变量 3），而且会造成"同一事实两份拷贝"。
   `AskPanel` 的父层已经握着 `report.quality`（`WorkspaceClient` 的 `detailQuery.data`），
   **前端派生即可**——那行提示只需要新增一个 prop，从 `WorkspaceClient` →
   `ReportAssistant` → `AskPanel` 透下来。
3. **错误顺序会变（这是好事，但要写进验收）**：`asks.py:89` 的状态门在 `quota_service.precheck`
   （:95）之前。B1 之后，"降级报告 + 超额"的用户会第一次看到 **429 `too_many_asks`**
   （带 `suggestMode:"cite"`）而不是 409。文案已存在，不需要新写，但**验收里要覆盖**这条路径，
   否则上线后会被当成新 bug。
4. **既有用例确实不受影响（评审已复核）**：全仓只有 `api/tests/test_ask_api.py:215-243` 断言
   这个门，且它建的报告是 `status="provisional"`（:232）；`seeded` 夹具建的是
   `status="ready"`（:59）。另一处 `report_not_ready` 断言在
   `api/tests/test_blocks_api.py:140-147`，那是 blocks 路由对 `status="running"` 的 409，
   **与本门无关**。所以原报告"不会打破任何既有断言"这句话是**对的**（评审补上了被漏掉的第二处
   `report_not_ready` 断言，并确认它与本门无关）。
5. **历史版本也要能问**（用户的第二句话）：`superseded` 本来就不在元组里，而 §3.7.5 已证明
   8 个历史版本全是 `sources=3 / sections=5` 的完整正文；`prepare_ask_workspace()`
   （`ask_service.py:484-491`）的 docstring 更是**明写**了这条产品承诺：
   "the older the report, the less you can ask about it, **the exact opposite of the product's
   promise**"，因此它从 `reports.doc_json` 重建工作区、把 run 工作区只当 bonus。
   **这条 docstring 就是 B1 最有力的内部依据：路由里的状态门正在撤销服务层自己刚承诺的事。**

#### 5.3-B3/B4 边界

- **B3（deep 静默降级成 cite）** 不只是"违反纪律"，它还会**污染计量**：用户付了 `deep_ask`
  额度却拿到零成本的 `cite` 结果（`ask_cite` 记 `cost_usd=0.0`）。**否决正确。**
- **B4（认这个码并引导）** 的成本比原报告说的更低：前端已有同类分支的**现成写法**——
  `web/components/ask/AskAnswer.tsx:107-109` 里已经有
  `state.error?.code === 'invalid_ask_context' ? copy.ask.invalidContext : …`，
  `useAskStream.ts:646-652` 也已经为 `too_many_asks` / `quota_exceeded` 做过专门分派。
  B4 = 在这两处各加一行，不是新机制。

---

## 6. 推荐修复

> **评审节点按语**：方向不变，但三处实现细节已被 §5.3 收敛到更小的形态、且 §3.7 更正了两条事实。
> 落地时**以「## 评审结论」第二节的 A2′ / A1′ / B1′ + D6 为准**；本节保留作为思路来源。
> 差异只有三处：① A2 的"启动预热"已存在（`main.py:412`），只剩"后台刷新"；② A1 的 `features`
> **保持 fail-closed**，恢复入口交给客户端重取而不是 fail-open；③ B1 的判据从 `status` 换成文档事实。

**症状 1：A2 + A1 + D6 的可观测性，分三步走（顺序不能反）。**

1. **A2（先做，去根因）**：把 `aragon info/doctor/models` 从请求路径上摘下来。进程启动时预热一次 `check_aragon()`，随后由一个后台线程按现有 TTL 刷新；`_capabilities()` 只读快照。这样 `/capabilities` 的 P99 从 9918 ms 掉到 <15 ms（E1 的 warm 值），**SSR 的 8s 上限就再也不会被撞到**。理由：这个端点是"诊断"，不是"测量"；把一个 10 秒的子进程三连放进每次首屏渲染，本身就是 D1 的根因。
2. **A1（同时做，去撒谎）**：兜底字面量改成 `agentMode: 'unknown'` / `degradedReason: null`，横幅走中性态「引擎状态检测中」；`features` 不再用 `{}` 冒充"全关"。**永远不伪造一个具体原因**——`aragon_unavailable` 这种码只有 `preflight.resolve_binary()` 真返回 `None` 时才允许出现。
3. **D6（顺手补上）**：`catch` 里至少 `console.warn` + 给 RSC 响应加一个 `x-capabilities-fallback: 1` 头，让"兜底发生了几次"可被 nginx 日志统计。没有这一步，同类事故下次还是靠用户肉眼发现。

推荐 A2 而不是 A3 的理由：A3 只是把 8s 抬到 30s，冷请求依然是 9.9s 的阻塞子进程三连，首屏 TTFB 直接翻三倍；A2 让"冷"这个状态本身消失。

**症状 2：B1 + B4（0.5–0.8 天，一次上线）。**

- 把门改成"**报告里有没有可问的内容**"：`provisional`（失败说明书，`doc.sources` 为空）继续拒；`degraded`（有正文、有来源、有模型）放行。实现上就是把 `api/app/routers/asks.py:38` 的元组收成 `("provisional",)`，并在 409 的 `detail` 里带上 `status` + `suggestMode`。
- 同时把"降级"作为**事实**告诉用户而不是**禁令**：409/成功响应里带 `quality.ungroundedCount`，追问面板顶部显示一行"本报告 36 处数字未接地，回答以报告原文与来源清单为限"。这与 `ReportPanel` 现有的 `TrustBadge` 是同一个口径（`web/lib/grounding.ts`），不新增第二份真相。
- `provisional` 也想要"随时能问"的话，走 **B2** 单独立项：`render_ask_prompt` 对空 `sources` 已经不崩（`ask_runner.py:74,92`），但 UI 需要一个"低依据"态，且必须给 `ask.schema.json` 的 `confidence/denied` 补语义。这是产品决策，不该夹在本次修复里。

推荐 B1 而不是 B3 的理由：本项目自己的纪律是"**不做静默降级**"（`api/app/errors.py:294-303` 的 `AskDeepUnavailable` 注释），把 deep 悄悄换成 cite 恰恰违反它；而 `degraded` 报告本来就带来源清单，depth 追问的证据面与 cite 完全同源，放行不引入新的幻觉路径。

补充两条落地细节：

- 现有的状态门用例**只覆盖 `provisional`**（`api/tests/test_ask_api.py:215-243::test_deep_on_a_provisional_report_is_refused`），所以把元组收成 `("provisional",)` **不会打破任何既有断言**，只需补一条「`degraded` → 202」的新用例。
- A1 需要同步 `web/lib/types.ts:951` 的 `agentMode: 'real' | 'mock'` 联合类型（加 `'unknown'`），并检查 4 个消费点：`RunStatusBadge.tsx:95`、`AppShell.tsx:218`、`WorkspaceClient.tsx:678`、`web/tests/capabilities-runtime.test.tsx`。

---

## 7. 用户没点名、但同一套病因的 6 条隐患（建议一并排期）

1. **`GROUNDED_THRESHOLD = 0.9` 让 `degraded` 成为常态**（`report_validator.py:42`；生产 6/6）。任何"以 `status === 'ready'` 为前提"的功能都会像深度追问一样"上线即 0 使用"。建议：把 `ready/degraded` 的语义收窄为"内容完整性"（缺章节、被截断、抢救过），把"接地率"降级为一个**独立的质量指标**（它已经有 `TrustBadge` 这个专属 UI 了）。这项与 `docs/diagnoses/grounding-trust-integrity/analysis.md` 的推荐修复是同一件事的两面。
2. **`TIMEOUT_MS = 8000` 是全站单值**（`web/lib/api.ts:107`）。大报告详情、`/reports?limit=…`、`/search` 都可能在冷缓存/大文档下超 8s，且都被静默兜底。建议按端点分级（诊断类 3s + 兜底语义正确；数据类 15s；写操作 30s）。
3. **`/capabilities` 在管理端每次打开流程助手都重拉**（`web/components/workflow/AssistPanel.tsx:63`），而 `_capabilities()` 里还有 `ask_deep_available()` → 再调一次 `check_aragon()`。冷时这条路径同样 9.9s。A2 之后自动消失，但**重复调用**值得顺手收敛成一个共享 hook。
4. **`aragon doctor` 的 `[FAIL] api-key no API key for provider "anthropic"` 是持续噪音**（`keySource=env` 时真实链路是好的，见 E1）。它不降级（`_warn_only_checks` 有意为之），但会污染 `aragon.errors` → 管理端 `KeyDrawer` 与 `runErrors` 的动作建议。建议：当 `keySource==="env"` 时，把 doctor 的 api-key 行降级成信息项而不是 `[FAIL]` 摘要。
5. **报告降级的"原因"在阅读界面几乎不可见**：`ReportPanel` 只在 `TrustBadge` 的 `title` 里说"接地率 80% · 36 处数字未能在快照中找到来源"，而 409 文案说的是"临时版或降级版"。两句话描述同一件事，用词完全不同——**用户无法把"追问失败"和"报告头那个琥珀色徽标"联系起来**。建议统一成一份 `copy.report.degraded.*` 文案分册，由 `quality` 单一派生。
6. **（顺带观察到，未诊断）`GET /api/v1/instruments/US:NVDA/bars?…` 在 2026-11-25 09:36:26 返回过一次 503**（`/var/log/nginx/aragon-trading.access.log`），同一分钟 `GET /instruments/US:NVDA/quote` 正常 200。这是行情 Provider 链的瞬时失败（`services/market_data/registry.py` + `providers`），与本次两个症状无关，但会让 K 线面板空白一次。若用户后续反馈"图没出来"，从这里接。

---

## 8. 我没有验证的假设（诚实边界）

| 假设 | 状态 | 影响 |
| --- | --- | --- |
| 「首屏那条横幅 = `/capabilities` 超过 8s」 | **已验证（确定性 A/B，E7）**：同一份构建，只把 `/capabilities` 推迟 9s，横幅就变成「示例模式 · 未安装 aragon CLI」；改回直连立刻变「引擎已就绪」。**评审补测（E1b，2026-11-25T01:52Z）**：新进程冷态 **9059 ms**、热态 8.9 ms，与原报告的 9918 ms 同量级且同样 > 8000 ms。仍未验证的只剩"用户那一次究竟是 9.1s 还是 9.9s"——它只影响"超了多少"，不影响"为什么错" | 只影响"多慢"，不影响"为什么错" |
| `aragon models` 的 2726 ms 是**每次都跑**的 | 已验证（`_warn_only_checks` 在 `info` 成功且缓存过期时必然执行），但 `ARAGON_SELF_CHECK=0` 可以关掉它；**评审复核 E10**：生产 `/opt/aragon-trading/.env` 里**没有** `ARAGON_SELF_CHECK` 键 ⇒ 默认开 ⇒ `doctor`+`models` 真的会跑；同一份 `.env` 里 `FORCE_PREFLIGHT=0`（排除"每次都慢"的替代解释）、`AGENT_MODE=auto` | A2 落地后这 5.3s 与首屏彻底解耦 |
| `report.status === "degraded"` 是 0.9 门槛造成的，而非接地实现缺陷 | **评审改判为"部分验证"**：`groundedRatio=0.7978 < 0.9` 恒成立 ⇒ `:780` 那一支**一定**成立；`clamp`/`salvage` 两键在 `quality_json` 里**不存在** ⇒ `:771`/`:774` 两支已证伪（E12）。但 `errors` 与 `repairs` **不写进 `quality`**（`report_validator.py:198-226`），所以"`errors` 为空"这句原报告**无法从数据行证明**；同时 `0.9` 还有**第二条执行点**（`:276` 的 `_model_grounding_repair`），它几乎必然也触发。**结论不变，归因更准** | 若只放宽门槛（`report_validator.py:42`）而不改两处执行点，`degraded` 不会变少；B1 不依赖这个结论 |
| `deep` 管线对 `degraded` 报告能跑通 | **代码层面已验证**（`run_deep` 不读 `status`；`render_ask_prompt` 接受任意 `doc`；`cite` 在同报告上跑通，E8），但**没有真实跑过一次 deep**（否则会产生一次真实模型调用与费用）。建议 B1 上线前先在 `pytest` 夹具上跑一条 e2e（`ask-scenarios` 已有 deep 夹具） | 若管线对 `degraded` 有隐藏依赖，B1 会在真机上暴露；§9 的验收步骤里已包含"必须真跑通一次" |
| 用户被 409 时确实没有别的问题（配额、权限） | 已验证到"`features.askDeep` 为真、用户已登录、返回码是 409 而非 401/403/429"，因为它们错误码完全不同 | —— |

---

## 9. 验收标准（给修复节点用）

> 评审节点修订了第 1、2 条，并新增第 7、8 条。原第 1 条的目标值（cold **< 1000 ms**）**修不出来**：
> 冷进程中还有约 1136 ms 的"每进程一次"工作（schema 编译 / 指纹 / DB 首查，见 §3.1 的 E1b），
> 它跟 A2 无关。把验收写成达不到的数字，等于让修复节点去改缓存或去作假。

1. **修订**：`probe_capabilities_latency.py` 的新进程**首调 < 1500 ms**（原 9059–9918 ms），
   **进程内第二次 < 50 ms**，且该端点**不再 spawn 任何 `aragon *` 子进程**
   （可用 `strace -f -e trace=execve` 或 `pgrep -P <pid> aragon` 断言，不能只看耗时）。
2. **修订**：用 `capslow_proxy.py`（§2.1-A）把 `/capabilities` 推迟 9s，首屏横幅必须是**中性态**
   （「引擎状态检测中」/「无法确认引擎状态」），**不得**出现 `未安装 aragon CLI`。
   注意：慢代理**故意**让 SSR 兜底，所以这一条**不能**再要求 SSR HTML 里 `grep -c 报告库 ≥ 1`
   ——改为"页面加载后 2 秒内、**无需手动刷新**，`报告库` / `深度分析` / 可信度层必须出现"
   （A1-a 的客户端重取负责恢复；用 Playwright 断言，而不是用 `curl` 断言 HTML）。
   真实链路（直连、A2 生效）里首屏本来就该是热的，那一条仍可用 `curl`：
   `grep -c 报告库` ≥ 1 且横幅是「引擎已就绪」。
3. 同一 A/B 里 B（直连）仍然是「引擎已就绪」，首屏 TTFB 与 A 相差 < 300 ms（A2 之后 A 与 B 应当都 ~< 1s）。
4. `POST /reports/b1328264222647368cd9959be772360c/ask {mode:"deep"}` 返回 **202**（`degraded` 放行），SSE 能收到 `ask.done`，且 `report_asks` 落一条 `mode=deep,status=done`（**必须真跑一次**，不能只靠单测）。
5. `provisional` 报告仍然返回 409，且 `detail` 里带 `status:"provisional"` 与 `suggestMode:"cite"`（`api/tests/test_ask_api.py:215-243` 继续绿）。
6. `pytest -q --collect-only` 的数量不低于改动前（`CLAUDE.md` 的判据）；新增用例覆盖：`degraded` → 202、`provisional` → 409、兜底字面量的 `agentMode` **不是** `'mock'`、横幅兜底态不出现具体原因文案。
7. **新增（§3.7.7 / §5.3-B1-1）**：把一份 `provisional` 报告用新版顶下来（状态变 `superseded`）
   之后，`deep` **仍然**必须 409。用例可纯单测：造一行 `status="superseded"` 且
   `doc.provisional=true` 的报告，断言 409 —— 它守的是"失败说明书永远不能深度追问"，而不是
   "哪个状态字符串"。
8. **新增（§5.3-B1-3）**：`degraded` 报告在当日 `deep` 超额时返回 **429**（不是 409），
   且 `detail.suggestMode == "cite"` —— B1 之后错误优先级变了，这条必须有用例钉住。

---

## 10. 附录：证据清单与复算方式

| 证据 | 出处 | 复算命令 |
| --- | --- | --- |
| E1 冷 9918 ms / 热 11 ms | `probe_capabilities_latency.py` 输出 | §2.1 |
| E2 `info` 2609 / `doctor` 2600 / `models` 2726 ms | 直接计时 CLI（`sudo -u aragon … /opt/node22/bin/aragon <cmd>`） | §2.1 同机执行 |
| E3 `TIMEOUT_MS = 8000` + AbortError→408 | `web/lib/api.ts:107,221-225,267-273` | 读代码 |
| E4 兜底字面量伪造 `aragon_unavailable` / `agentMode: 'mock'` / `features: {}` | `web/app/[symbol]/page.tsx:39-57` | 读代码 |
| E5 报告 `status=degraded`、`groundedRatio=0.7978`、`source=aragon`、run succeeded | `probe_report_state.py` 输出 | §2.2 ① |
| E6 生产 6/6 最新报告 degraded；`report_asks` 零条 deep | 生产库 SQL | §2.2 ② |
| **E7 确定性 A/B：慢 capabilities → 「示例模式 · 未安装 aragon CLI」，直连 → 「引擎已就绪」** | `capslow_proxy.py` + 旁路 Next（`web-dist`，PORT=3101） | §2.1-A |
| **E8 同一报告 `cite` 档 200 / 13 ms / 5 命中 / `S3` 引用** | `POST /reports/{id}/ask {mode:"cite"}` | §3.4 |
| 横幅文案来源 | `web/lib/copy.ts:194,198` + `web/components/shell/RunStatusBadge.tsx:95-103` | 读代码 |
| 409 拒绝点 | `api/app/routers/asks.py:37-38,89-90` + `api/app/errors.py:271-275` | 读代码 |
| 状态阶梯与 0.9 门槛 | `api/app/services/report_validator.py:42,765-783` | 读代码 |
| 设计原意（`degraded` 被一并拒绝） | `docs/plans/investment-research-report/spec.md:1057,1890` | 读文档 |
| 深度管线不依赖 `status` | `api/app/services/ask_service.py:583+`、`api/app/agent/ask_runner.py:56-109` | 读代码 |
| 首屏 capabilities 无客户端刷新 | `web/components/shell/WorkspaceClient.tsx:678-700` + `grep -rn "capabilities(" web/` | 读代码 |
| **E1b 冷 9059 ms / 热 8.9 ms（评审独立复算）** | `probe_capabilities_latency.py`（同一脚本、同一主机、新进程） | §3.1 |
| **E9 冷路径分解：`info` 2604.6 + `doctor` 2598.0 + `models` 2720.4 = 7923 ms；`session_dir_size_mb` 仅 8.1 ms** | 评审节点的临时只读探针（未入库；它只调 `preflight._run_info` / `_run_text` / `session_dir_size_mb`） | `sudo -u aragon env HOME=/home/aragon PATH=/opt/node22/bin:/usr/local/bin:/usr/bin:/bin /usr/bin/time -f '%e s' /opt/node22/bin/aragon info --json`（`doctor` / `models` 同法） |
| **E10 生产 `.env`：`FORCE_PREFLIGHT=0` / `AGENT_MODE=auto` / `ARAGON_BIN=` / 无 `ARAGON_SELF_CHECK`** | `grep -E '^(FORCE_PREFLIGHT\|AGENT_MODE\|ARAGON_BIN\|ARAGON_SELF_CHECK)=' /opt/aragon-trading/.env` | §3.7.1 |
| **E11 全表 14 行报告：`degraded` 与 `superseded` 全部 `sources=3 / sections=5 / doc.provisional=false`；status-vs-document 不一致 0 条** | 只读 SQL（`mode=ro`，从 `doc_json` 直接数） | `python3 -c "import sqlite3,json;c=sqlite3.connect('file:/opt/aragon-trading/api/data/app.db?mode=ro',uri=True);print([(v,s,json.loads(d).get('provisional'),len(json.loads(d).get('sources') or []),len(json.loads(d).get('sections') or [])) for v,s,d in c.execute('select version,status,doc_json from reports').fetchall()])"` |
| **E12 b1328 的 `quality_json` 里没有 `clamp` / `salvage` 键**（⇒ `report_validator.py:771,774` 未触发）；`errors` / `repairs` 不落 `quality` | 只读 SQL（`mode=ro`） | `python3 -c "import sqlite3,json;c=sqlite3.connect('file:/opt/aragon-trading/api/data/app.db?mode=ro',uri=True);q=json.loads(c.execute('select quality_json from reports where id=?',('b1328264222647368cd9959be772360c',)).fetchone()[0]);print(sorted(q),q.get('clamp'),q.get('salvage'))"` |
| **E13 启动预热已存在：`main.py:412 check_aragon()` ⇒ API 重启不会产生假横幅** | `api/app/main.py:412` + `preflight.py:670`（`_warn_only_checks` 随之执行） | 读代码 + §3.7.2 |
| **E14 既有用例只钉 `provisional`**（`test_ask_api.py:232` 建 `status="provisional"`；`seeded` 建 `"ready"`，`:59`）；第二处 `report_not_ready` 断言属 blocks 路由（`test_blocks_api.py:140-147`，`status="running"`） | 读测试 | §5.3-B1-4 |

---

## 评审结论

### 一、对证据链的判定：**根因成立，证据链已 airtight（§3.7 共 7 条复核：3 处替代解释排除、1 处改判、3 处证据补强）**

| 被审项 | 判定 | 依据 |
| --- | --- | --- |
| 症状 1 的机制（SSR 8s 上限 + 后端冷路径 9.9s + `catch` 伪造） | **成立，且已独立复现** | 冷 9059 ms（评审复算）> 8000 ms（`api.ts:107`）；E7 的 A/B 唯一变量就是 `/capabilities` 的耗时 |
| 引用的代码是否真在失败路径上执行 | **成立，逐条比对通过** | `page.tsx:39-58` / `api.ts:107,221-225,267-273,295` / `RunStatusBadge.tsx:95-103` / `copy.ts:194,198` / `capabilities.py:220,244` / `asks.py:37-38,89-90` / `errors.py:271-275` / `WorkspaceClient.tsx:693-700,734` 全部与源码一致 |
| 症状 2 的机制（`degraded` 被与 `provisional` 同罪） | **成立，且比原报告更强** | 14/14 行报告都是完整正文（`sources=3 / sections=5 / provisional=false`）；`create_deep_ask` 另有 `ask_deep_available()` 独立把关（`ask_service.py:541`），深度追问从来不需要 `status=="ready"` |
| 替代解释 | **3 条已排除、1 条改判** | `FORCE_PREFLIGHT=0`（E10）、`session_dir_size_mb` 8.1 ms（E9）、并行请求互不干扰（§3.7.4）、线程池不卡事件循环（E1c）；**"API 重启后的第一个访客"这条判错**（E13） |
| 归因精度 | **一处需要纠正** | `0.9` 在状态阶梯上**有两条执行点**（`report_validator.py:276` 与 `:780`），原报告只写了后者 |

因此：**不需要重做诊断，只需要按下面的修订落地修复。**

### 二、最终推荐修复（唯一）：**「诚实快照」修复包**

> **一句话**：把"引擎探测"从**请求路径**搬到**后台快照**（A2′），把"没测到"如实写成
> **未知**而不是编造原因（A1′），把深度追问的门从**状态字符串**改成**文档事实**（B1′）。
> 三处改动互相独立、都不新增契约字段、都不需要数据库迁移。

| # | 改动 | 落点 | 为什么是"最小" |
| --- | --- | --- | --- |
| **A2′** | `lifespan` 里加**一个常驻协程**：每 45 s `await asyncio.to_thread(check_aragon)`；失败态按 10 s 重试。请求路径**一行不改** | `api/app/main.py`（照抄现有 `_sweep_loop()`，:215-241 与 :236 的 `to_thread` 模板；预热已在 :412） | 启动预热**已存在**，TTL 缓存**已存在**，`checkedAt` 快照**已存在**。原报告的"快照类型 + `snapshot_age_ms` + 改 `capabilities.py`"全是不必要的（§5.3-A2） |
| **A1′** | `page.tsx:39-58` 的兜底改成**不编造**：`agentMode: 'unknown'`、`degradedReason: null`、**不带 `errors`/伪造字段**；`RunStatusBadge` 加中性分支「引擎状态检测中」；`types.ts:951` + `GenerationOverlay:40,286` + `AssistPanel:66` 同步；`WorkspaceClient` 挂载后 `staleTime: 30s` 重取一次并把同一段逻辑接到"重新检测"按钮 | `web/app/[symbol]/page.tsx`、`web/components/shell/{RunStatusBadge,WorkspaceClient}.tsx`、`web/lib/types.ts`、`web/components/generation/GenerationOverlay.tsx`、`web/components/workflow/AssistPanel.tsx` | 纯前端、无接口变更。**`features` 保持 fail-closed**（不改成 fail-open）——"入口出现却点不动"是本项目明令修掉的缺陷；恢复入口改由**客户端重取**负责，于是"不靠刷新自救"这个用户诉求仍然满足（§5.3-A1） |
| **B1′** | 把 `asks.py:38` 的状态门换成**文档判据**：`doc.provisional is True or not doc.sources` ⇒ 409（带 `status` + `suggestMode:"cite"`），否则放行 | `api/app/routers/asks.py:37-38,89-90` | 一个谓词、零迁移。比"元组收成 `('provisional',)`"**更强**：挡住"被顶下来的失败说明书"（§3.7.7）、也免疫 `superseded→ready` 的漂移。**不要**把 `ungroundedCount` 塞进 202 响应（线格式 + 第二份真相），前端从已握在手里的 `report.quality` 派生 |
| **D6** | `catch` 里至少 `console.warn`；RSC 响应加 `x-capabilities-fallback: 1` | `page.tsx:39` | 3 行，让"兜底发生了几次"可被 nginx 日志统计。**没有它，同类事故下次还是靠用户肉眼发现** |

**上线顺序不可反**：先 A2′（让兜底基本不再发生），再 A1′（保证万一发生也不撒谎），再 B1′（解锁追问）。
A1′ 单独上会把"偶发的假横幅"换成"偶发的中性横幅 + 入口暂缺"，是净改善；但只有 A2′ 才让
"第一次进来就一切正常"变成默认结果。

### 三、为什么不是别的方案（逐条否决理由）

- **A3（把 SSR 超时抬到 30 s）**：E1b 显示冷 9059 ms 只比上限高 13%，抬超时能让横幅永远对，
  但把 **9 秒**留在每一次冷首屏上——把"错得体面"换成"慢得体面"，`LCP` 与 §CLAUDE.md 的首屏预算
  都会失守。**否决。**
- **A4 单独上（客户端补拉）**：它只治"错值留存"，不治"首次错值"，而且用户会看到一次
  「示例模式 → 引擎已就绪」的跳变——那仍然是一次可见的假话。**并入 A1′，不单独上。**
- **B3（把 409 静默换成 cite 答案）**：违反 `errors.py:294-303` 自己写下的"不做静默降级"，
  还会**污染计量**（用户扣了 `deep_ask` 额度、拿到 `cost_usd=0.0` 的 `cite` 结果）。**否决。**
- **B2（`provisional` 也放行）**：它需要第三种"低依据"UI 态与 `ask.schema.json` 的
  `confidence/denied` 语义，是产品决策，不该夹在本次里。**维持单独立项。**
- **B4（只改文案）**：不满足用户"随时都能问答"的诉求，所以**不算修复**；但它是**可选配套**（不影响
  两个症状是否被修好），成本极低——`AskAnswer.tsx:107-109` 与 `useAskStream.ts:646-652` 已有同类
  分支的现成写法，加两行即可。建议与 B1′ 同批上线，但**不要**把它当成 B1′ 的替代品。

### 四、这个修复包**不做**什么（防止下一节点扩项）

1. **不动 `GROUNDED_THRESHOLD`**（§7-1）。那是 `degraded` 变成常态的原因，但改它要同时改
   `report_validator.py:276` 与 `:780` 两处、并与 `grounding-trust-integrity` 的诊断联合作业；
   B1′ 让深度追问**不依赖**这个门槛，所以它可以**独立排期**。
2. **不动 `TIMEOUT_MS` 的全站单值**（§7-2）。A2′ 之后 `/capabilities` 不再是慢端点，
   分级超时是下一件事。
3. **不扩 `AskQueuedResponse` / `AskOut`**（`schemas/ask.py:71-105`）。"36 处未接地"那行提示
   由前端从 `report.quality` 派生，避免第二份真相（架构不变量 3）。
4. **不动 `session_dir_size_mb()`**（实测 8.1 ms，§3.7.3）。

### 五、残余风险（必须写进 PR 描述）

1. **失败态的残留窗口**：`probe_ok=False` 的 TTL 只有 10 s，而后台刷新最快 10 s 一轮 ⇒ 引擎
   刚坏的那几秒里，请求路径仍可能自己 spawn 一次（最坏 24.6 s）。A1′ 的中性态是这层兜底，
   但要承认它不是零。
2. **`superseded→ready` 的既有缺陷仍在**（`report_service.py:625-626,687`）：被扶正的旧版会
   丢掉 `degraded` 标记。B1′ 让追问**不再受它影响**，但报告头部的可信度徽标仍会因此漂移 ——
   这是 §7-1 那条排期的另一个理由。
3. **真跑一次 deep 会产生真实模型调用与费用**（§8 已诚实标注）。验收第 4 条要求"必须真跑一次"，
   这一步应安排在低峰、并确认 `deep_ask` 额度余量。

### 六、结论

**两个症状的根因判定成立，证据链在补入 §3.7 与 §5.3 之后已无薄弱环节；
原报告的推荐方向（A2 + A1 + B1 + B4）正确，但三处实现细节需要按其"最小形态"落地：
A2 只需一个后台刷新协程（预热已存在），A1 不需要把 features 改成 fail-open（改用客户端重取），
B1 的判据应落在文档而不是状态字符串。**
修复节点可以按 §5.3 的边界审计直接开工，验收口径以修订后的 §9 为准。

---

## 实施过程发现的方案缺陷

> 按任务要求，这里只记录**方案本身有问题**的地方（以及实施时的更正），不是变更日志。
> 三处：D6 的一个子项在本框架里做不到；§9-7 给夹具写法不成立；B1′ 附带一句用户可见文案
> 必须改，否则新行为会被旧文案描述成另一种错误。

### 1. D6 的 `x-capabilities-fallback: 1` 响应头在 Next App Router 里无法实现（已改用等价手段）

`## 评审结论` 的 D6 要求"`catch` 里至少 `console.warn`；RSC 响应加一个
`x-capabilities-fallback: 1` 头，让『兜底发生了几次』可被 nginx 日志统计"。

前半句可以照做（已做）；**后半句做不到**：`web/app/[symbol]/page.tsx` 是 Server Component，
Next 15 没有从 RSC 设置任意响应头的 API（`headers()` 是只读的，`cookies()` 同理）。要加这个头
只有两条路，都不该为它付出：

| 路径 | 代价 | 判定 |
| --- | --- | --- |
| 把该页的取数搬进 `middleware.ts`（它**能**改响应头） | 首屏取数要离开 RSC，等于重做 `loadWorkspace` 的职责划分；而 middleware 跑在 edge runtime，`serverApi()` 的 Cookie 转发与 `no-store` 语义都要重写 | 否决：为了一个统计字段重构首屏取数链路 |
| 把页面改成 Route Handler + 客户端渲染 | 直接违背"首屏无白屏、RSC 首屏直出"的既有设计（AC-35 / §3.1） | 否决 |

**已落地的等价手段**：`catch` 里打一条结构化 `console.warn`，带上 `error.code` 与 `HTTP status`
（`fallbackReason()`），所以"这条兜底发生过几次、是超时还是连接失败"在**应用日志**里可数、
可告警——只是不在 nginx 日志里。D6 的目的（不让 P1 事故只能靠用户肉眼发现）达成；
"nginx 侧统计"这个具体载体放弃。若确实需要在 nginx 侧计数，正确做法是让 Next 打一条
**带固定前缀的访问日志**，而不是伪造一个响应头。

### 2. §9-7 给的夹具写法不成立：失败说明书**不会**被新版本顶下来

验收第 7 条建议"把一份 `provisional` 报告用新版顶下来（状态变 `superseded`）之后，`deep`
仍然必须 409"。

按字面实现会**测不出任何东西**：

```py
# api/app/services/report_service.py:376-382
make_latest = not is_provisional          # ← 失败说明书从来不是 latest
if make_latest:
    session.execute(update(Report).where(..., Report.is_latest == 1).values(is_latest=0, status="superseded"))
```

`provisional` 行落下时 `is_latest=0`，所以后续任何一次 `create_version()` 都不会把它改写成
`superseded`（改动实测断言 `stale.status == "superseded"` 直接失败，仍是 `provisional`）。
真正会产生"`superseded` + `provisional` 文档"的是归档/扶正路径（`report_service.py:620,687`）
与历史数据的搬家。

**更正后的写法**：用例直接把那一行改成 `status="superseded"`，再断言 409
（`test_deep_on_a_transcript_that_became_superseded_is_refused`）。这正是 §9-7 自己写下的
考语——"它守的是『失败说明书永远不能深度追问』，而不是『哪个状态字符串』"——所以直接造那一行
不但更短，而且更准确地复现了被守的风险。B1′ 的文档判据因此是**必要**的，不只是"更强"。

### 3. B1′ 附带一条必须改的用户可见文案：`ReportNotReady.message`

`api/app/errors.py` 里那句 `"这份报告是临时版或降级版，请先重新生成再深度追问"` 在 B1′ 之后
**变成一句错话**：`degraded` 已经放行，落进这个错误的只剩失败说明书。若不改，
用户仍会把"临时版"与"降级"混为一谈——正是 §7-5 那条排期里点名的同一个病（"两句话描述同一件事，
用词完全不同，用户无法把『追问失败』和报告头那个琥珀色徽标联系起来"）。

已改为 `"这份报告是临时版（引擎未产出正文），请先重新生成再深度追问"`，并在 `detail` 里补
`suggestMode:"cite"`；前端 `AskAnswer.tsx` 认这个码后给出"现在还能做什么"（B4 的两行）。
`code` 未变，所以 `README.md` 的错误码表无需改动。

### 4. 一处**不是**缺陷、但实施时需固定的细节：`ask_deep_available()` 与报告状态无关

B1′ 之后，`degraded` 报告的上限不再由 `report.status` 决定，而由 `ask_deep_available()`
（`ask_service.py:566`：`agent_mode == real` 且 `hasSubmitResult && canStructured`）与
`quota_service.precheck` 决定。实施时确认了三条既有门禁**都还在**，顺序也未变：
权限（`ask.deep`，401/403）→ 文档判据（409）→ 额度（429）→ 每报告每日上限（429）。
`create_deep_ask()` 内部还会再问一次 `ask_deep_available()`（:541），所以"引擎不可用"这条
不变量不会被 B1′ 绕过。

### 5. 验收数字的实测偏差：§9-1 的「冷 < 1500 ms」与 §9-3 的「A 组也 < 1s」不可达（但根因确实已消除）

实施后在本机做了确定性复现（真实 HTTP、真实构建、慢代理，脚本见仓库根的 `tmp_*` 临时文件，
未入库）。两条数字与验收口径不一致，必须如实记下，**否则下一节点会以为修复没生效**。

**实测一：`/capabilities` 的请求路径确实不再 spawn 任何 `aragon`，但新进程首调不是 1500 ms。**

| 观测 | 值 | 说明 |
| --- | --- | --- |
| 请求窗口内新增的 `aragon` 子进程数 | **0**（4 次请求） | 每次调用都记进 `tmp_aragon_calls.log`，窗口内零新增 ⇒ 请求路径不再付引擎 I/O |
| 新服务进程第一次 `GET /capabilities` | **2281–2360 ms** | 不是引擎；见下面 cProfile |
| 同进程第二次 / 第三次 | **15–32 ms** | 与分析文档 §3.1 的 warm 值（8.9–11.4 ms）同量级 |

cProfile 把那 2.3 秒定位到**一个与引擎无关的第三方导入**：

```
2455 ms  market_data/registry.py:59(available_providers)
2760 ms  market_data/akshare_provider.py:34(available)
2760 ms  akshare/__init__.py:1(<module>)          ← 就是它
```

也就是说 §9-1 的"新进程首调 < 1500 ms"在本机被 `import akshare`（2.7 s）独占，跟 A2′ 无关；
生产上那一份 ≈1136 ms 的"每进程一次"工作（§3.1 / E1b）很可能也含这一项。**这条不该由本次修复
去达标**——分析文档自己已经警告过"把验收写成达不到的数字，等于让修复节点去改缓存或去作假"，
只是当时把门槛定在 1500 ms，而真正的下限取决于数据源 provider 的 import 成本。
验收该看的两件事都已成立：**请求路径零 spawn**、**稳态 −/capabilities 15 ms**（≪ 8 s 上限）。

**实测二：§9-3 说 A 组的 TTFB 也要 ~< 1s，但当 `/capabilities` 被**故意**拖 9 秒时，SSR 必然等满自己的 8 秒上限。**

| 组 | 上游 | 首屏 TTFB（实测） | 横幅 | 「报告库」入口 |
| --- | --- | --- | --- | --- |
| A | 慢代理（capabilities +9 s） | **8125–8359 ms** | **中性态**（`data-testid="engine-status-unknown"`） | SSR 里 **0 次**（fail-closed） |
| B | 直连（capabilities 15 ms） | **203 ms** | 真值（端点徽标） | 1 次 |

A 组那 8 秒**是这条用例自己造出来的**（它把端点拖慢就是为了让 SSR 兜底），除非同时改
`TIMEOUT_MS`（本文档已否决 A3）或让 SSR 不等 capabilities（那是另一次重构），否则它不可能
降到 1 秒。§9-3 那句括号里的期望因此只在 **B 组（真实链路）** 成立，而真实链路正是用户遇到的那条：
A2′ 之后 `/capabilities` 常热，SSR 不再有任何理由撞上限。

**A 组真正要验的东西 —— "入口不靠刷新就能回来" —— 已用真实浏览器验过**（Playwright）：

```
page load → 恢复耗时 8894 ms；/capabilities 请求数 1
  PASS  SSR 首帧确实是中性态
  PASS  SSR HTML 不含「示例模式」         PASS  SSR HTML 不含「未安装 aragon CLI」
  PASS  客户端重取发生过（≥1 次 /capabilities）
  PASS  15 秒内中性态自己消失（无需手动刷新）
  PASS  恢复后「报告库」入口自己出现（无需刷新）
```

顺带拿到 D6 的现场证据（旁路 Next 实例的真实日志）：

```
[a1] capabilities 探测未完成，首屏按"未确认"渲染： timeout (HTTP 408)
```

这就是 D6 想要的那条可数、可告警的痕迹——它确实只在"兜底真的发生过"时出现。

---

## 评审节点的复核与修正（终评）

> 复核基线不是"从零开始"，而是**当前工作树**：A2′（`main.py` 的 `_capability_refresh_loop`）、
> `errors.py::ReportNotReady` 的新文案、`copy.capabilities.*` 与 `AppShell` 的三态联合类型
> 已经随 `6c5a77e` 落库，本轮 diff 剩下的是 A1′（首屏兜底与中性横幅）、A1′-a（客户端补测）、
> B1′（门禁判据与"降级即事实"）与 B4（错误文案的下一步）。
> 逐条对照 §3（根因）、§6 与「评审结论」第二节之后，**改了 7 处**，并记录 2 处**故意不改**。

### 1（P1，本轮新发现的回归风险）：门禁读文档用了裸 `report.doc`

B1′ 的判据落在文档事实上，这是对的；但实现写成 `doc = report.doc`。`Report.doc` 是
`json.loads(self.doc_json)`（`api/app/models/report.py:85`），**损坏行必抛**。而这条门的
求值对象恰好是**任意一份历史报告**——"历史研报随时都能问答"正是本次的用户诉求，历史
数据里出现一条损坏的 `doc_json` 恰恰是最可能的场景。后果：一次本该干净的 **409** 变成
**500**，而这正是 `test_report_integrity.py` 花整篇文件立下的不变量（"一行坏数据不该让
整份报告变成 500 页面"）。

已改为 `report_service.load_doc_safe(report)`——它是 doc 的**唯一**读入口
（`report_service.py` 模块头的不变量 2），并把"损坏壳"的语义接上去：壳自己就写着
`provisional: True` + `sources: []`，于是自然落进"没有正文可问"，与新文案一致。

守它的用例：`test_a_corrupt_doc_is_refused_with_409_not_500`。**双向验过**：
把实现回退成 `report.doc` 时它确定性变红（`json.decoder.JSONDecodeError` 从
`routers/asks.py:56` 穿到 `main.py` 中间件，测试断言 409 失败），改回 `load_doc_safe`
即绿。顺带把函数收成模块私有 `_is_failure_transcript`——它不是对外契约，加下划线避免
下游把它当 API 引用。

### 2（注释与代码相反）：兜底字面量的注释说"不带伪造字段"，代码却原样留着

`page.tsx` 的兜底注释写着"不带任何伪造的字段（旧版会写 `available:false` /
`versionOk:false` / `errors:[]`）"，而对象里这些字段一个不少。代码没错、注释错了：
`AragonCapability` 要求这三个布尔与 `errors` 在场，删掉就构造不出对象。

已把注释改成真实理由——它们**必须在场但在这个状态里没有消费者**（横幅在
`agentMode === 'unknown'` 那一支就短路，`EndpointBadge` 只看 `verified` /
`degradedReason` / `keyPresent` / `loopOk`），所以填 `false` / `[]` 不构成一条"实测结论"。
同时把原来的 `as unknown as Capabilities` **删掉**，让编译器真的检查这个字面量——旧兜底
能把 `agentMode:'mock'` 藏进一个有 `'unknown'` 的联合类型里，靠的就是这层双重断言。

### 3（真类型错误）：`(props.ungroundedCount ?? 0) > 0` 收窄不到 `fill()` 那里

`fill(copy.ask.degradedLimit, { count: props.ungroundedCount })` 里的类型仍是
`number | undefined`，`tsc` 直接报 **TS2322**。根因是 JSX 条件里的 `??` 不会把 props
本身的类型收窄。已在 `PanelContext` 顶部取一次 `const ungrounded = props.ungroundedCount ?? 0`，
条件与文案都读它。另外原写法 `props.ungroundedCount && props.ungroundedCount > 0` 的第一个
合取项是多余的（`> 0` 对 `undefined` 已经是 `false`），一并去掉。

### 4（风格）：`AskAnswer` 的三层嵌套三元

`invalid_ask_context` / `report_not_ready` / `message` 三个分支被塞进一个嵌套三元，且与
同文件 `confidenceBadge()` 的写法不一致。抽成早返回的 `errorDetail(error)`，JSX 里只剩
`{detail ? ... : null}`。

### 5（美观）：未知态徽标借用了强调色

`AssistPanel` 原来写 `engine === 'mock' ? 'info' : 'accent'`，于是 `'unknown'` 落进
**accent**——强调色在全站的含义是"有东西正在起作用"，用它标"什么都不知道"是在替用户
下结论。改成显式三态表 `{aragon:'accent', mock:'info', unknown:'neutral'}`。

### 6（僵尸文案）：`copy.capabilities.reprobe` 没有任何读者

`unknownBody` 已经写清"点击重新检测"，再加一个按钮标签就是第二份说法。删掉。

### 7（流量）：未知态补测把"回到标签页"也当触发条件

`WorkspaceClient` 的补测查询是 `staleTime: 0`，而 TanStack Query 默认
`refetchOnWindowFocus: true`——于是"切一次标签页打一次 `/capabilities`"。补测的语义是
**补一次**，不是常驻轮询，也不是实时诊断（结论靠"重新检测"或下一次整页加载更新）。已显式
关掉。

### 故意不改（防止下一节点扩项）

- **`GROUNDED_THRESHOLD = 0.9`**：它是 `degraded` 成为常态的原因，但改它要同时动
  `report_validator.py:276` 与 `:780` 两处，并与 `grounding-trust-integrity` 联合作业。
  B1′ 让深度追问**不再依赖**它（判据换成文档事实），所以它可以独立排期。
- **`TIMEOUT_MS = 8000`** 的全站单值：A2′ 之后 `/capabilities` 不再是慢端点，分级超时是
  下一件事；本轮只保证"万一兜底也不撒谎"。

### 诚实记录：全量门禁在本轮的观测与判定

全量 `npm run ci`（`api · pytest` 阶段）红，**没有任何一条失败落在本修复涉及的文件上**。
把失败按原因分成两类：

**（一）Alembic head 断言 —— 13 条，原因是另一个并行节点新加的迁移**

```text
test_ask_context_migration.py::test_context_migration_has_single_head_and_only_nullable_column
test_cost_ledger_migration.py::test_revision_chain_points_at_0002
test_migration_0004.py::test_upgrade_head_reaches_0004_from_an_empty_database
test_migration_0004.py::test_downgrade_and_upgrade_round_trip
test_migration_0004.py::test_revision_ids_are_the_real_ones_not_abbreviations
test_migration_0006.py::test_revision_ids_are_the_real_ones_not_abbreviations
test_migration_0007.py::test_upgrade_creates_seven_tables_five_columns_and_every_index
test_migration_0007.py::test_downgrade_removes_everything_and_the_round_trip_replays
test_migration_0007.py::test_there_is_exactly_one_head_and_the_ids_are_the_real_ones
test_migration_0008.py::test_upgrade_adds_two_nullable_columns_and_two_indexes
test_migration_0008.py::test_the_revision_chain_has_one_head
test_migration_0010.py::test_the_revision_chain_has_one_head_with_the_real_id
test_migration_0011.py::test_the_chain_has_one_head_and_no_create_all_in_the_app
```

（不同批次会多出一条或少一条，共同签名只有一个。）共同原因：

```text
E  AssertionError: assert ['0013_arena3'] == ['0012_arena']
```

本轮期间**另一个并行节点**新增了未跟踪迁移
`api/app/db/migrations/versions/0013_arena3.py`，把 Alembic head 从 `0012_arena` 推成
`0013_arena3`，而这些用例硬编码了旧 head。本修复不碰迁移、不碰 arena，那 13 个文件与
`0013_arena3.py` **都没有**进本提交（见 `git log -1 --stat`）。它们应当由负责该迁移的节点
在同一个提交里更新自己的 head 断言，**不应**由本节点代改（改别人的测试来让我的门禁变绿，
正是"用假绿掩盖问题"）。

**（二）两条在全量并发下偶发、单独跑即绿**

```text
test_admin_export.py::test_overview_with_security24h_is_still_fast_on_20k_users
test_arena_stale_lifecycle.py::test_a_recovered_symbol_is_never_stale_again
```

单独执行 `node scripts/pytest.mjs tests/test_admin_export.py tests/test_arena_stale_lifecycle.py -q`
→ **50 passed**。前者是 20k 用户的性能阈值用例，后者是竞技台的生命周期用例，都与本修复无关。

**本修复的相关面已实测全绿**：

```text
tests/test_ask_api.py + test_capabilities_refresh.py + test_report_integrity.py
  + test_ask_context.py + test_blocks_api.py            → 76 passed
web（vitest）                                            → 1357 passed | 1 skipped
npm run typecheck / npm run lint                         → 干净（0 error）
```

`test_ask_context_migration.py` 只在上面那 6 个文件之外，唯一失败的是它的 head 断言，
原因同（一）。
