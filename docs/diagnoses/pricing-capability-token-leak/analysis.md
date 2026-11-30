# 定价页把内部授权记号 `cap:export` / `cap:concurrency:2` 直接渲染给付费用户

> 诊断节点 · 迭代 5 · 生产环境 `https://aragontrading.online` 只读实测
> 证据采集时间：本次运行（全部 GET，未写任何数据）
> 涉及仓库提交基线：`8fbf5cc`

---

## 0. 一句话结论

`/pricing`（尤其三张付费套餐卡）在**游客未登录**状态下就把内部机器记号
`cap:export`、`cap:concurrency:2` 当成卖点清单原样渲染在页面上，每个记号还带一个
绿色对勾。根因是**同一个 `features` 数组同时承担了「授权判定词表」与「营销展示文案」
两种职责**：迁移脚本为了授权往 `features_json` 里追加了 `cap:` 前缀记号，
`GET /api/v1/billing/plans` 又把这份数组**不做任何过滤**原样吐给前端，前端
`PlanCards.tsx:116` 直接 `map` 上屏。三个环节各自"正确"，组合起来就是一次面向
消费者的信息泄漏 + 观感事故。

---

## 1. 问题描述

### 1.1 用户看到什么

在 `https://aragontrading.online/pricing`，三张付费套餐卡（基础版 / 高级版 / 企业版）
的功能列表里，混着下面这样的条目：

```
✓ 导出 HTML / Markdown
✓ cap:export                 ← 内部授权记号，直接上屏
✓ cap:concurrency:2          ← 内部授权记号，直接上屏
```

同一张卡上还有文字重复：`planBullets()` 已经渲染了「每日报告 20」，后端
`features` 里又来一条「每日 20 次研究报告」，同一件事在一张卡里说两遍。

### 1.2 为什么这是缺陷，而不是"内部彩蛋"

1. **它是内部实现词汇表泄漏。** `cap:` 是 `parse_features()`
   （`api/app/services/billing_entitlements.py:69`）用来判定授权的私有约定，
   不是产品语言。付费用户看到 `cap:concurrency:2` 只会认为页面没做完。
2. **它对营销是负收益。** 套餐卡是转化页，多一个看不懂的字符串就多一次犹豫。
3. **它不可自愈。** 记号来自**数据库里的种子数据**（迁移
   `0014_plan_kind.py:50-67` 写死了 `"cap:export"` / `"cap:concurrency:2"`），
   不是某次渲染的偶然产物，刷新一百次都在。
4. **它匿名可见。** 不需要登录、不需要套餐，任何人打开 `/pricing` 就看到。

### 1.3 严重度

| 维度 | 判定 |
| --- | --- |
| 严重级 | **P1**（不是 P0：不影响功能与授权本身，不影响数据正确性） |
| 可见面 | 100% 的 `/pricing` 访客（含未登录游客），三张卡中的 3 张 |
| 商业影响 | 首屏转化页展示内部记号，属"产品没做完"的强信号 |
| 修复成本 | 极低（后端 wire 层一处过滤 + 一条护栏测试） |

---

## 2. 复现步骤

### 2.1 命令行复现（30 秒，不需要浏览器与账号）

这一步直接证明记号存在于**接口契约**里，而不是前端拼出来的。

```text
curl -s https://aragontrading.online/api/v1/billing/plans
```

本次实测返回（节选自 `basic` / `pro` / `enterprise` 三档）：

```json
{"id":"basic","kind":"plan","tier":1,"priceCents":10,
 "features":["每日 20 次研究报告","每日 50 次深度追问","报告库与版本对比",
             "导出 HTML / Markdown","cap:export"]}

{"id":"pro","tier":2,"priceCents":20,
 "features":["每日 100 次研究报告","每日 200 次深度追问","每周期额外赠送 50 次报告",
             "每周期额外赠送 100 次追问","每用户并发 2 个生成",
             "导出 HTML / Markdown","cap:export","cap:concurrency:2"]}
```

判据：`features` 数组里同时出现**中文散文**与 **`cap:` 前缀机器记号**，且该记号
没有伴随任何"这是内部记号"的标记字段。

### 2.2 页面渲染复现（证明它真的上屏了）

```text
curl -s https://aragontrading.online/pricing -o pricing.html
```

对 SSR 原始 HTML 做计数实测（本项目实测结果）：

| 字符串 | 出现次数 | 说明 |
| --- | --- | --- |
| `cap:export` | **6** | 基础版 1 + 高级版 1 + 企业版 1，另 3 次来自对比表 |
| `cap:concurrency:2` | **4** | 高级版、企业版各 2 次 |

HTML 片段（`basic` 卡，`cap:export` 位于一个带对勾图标的 `<li>` 内）：

```html
<li class="flex items-start gap-1.5">
  <svg class="lucide lucide-check ..." aria-hidden="true"><path d="M20 6 9 17l-5-5"></path></svg>
  <span>导出 HTML / Markdown</span>
</li>
<li class="flex items-start gap-1.5">
  <svg class="lucide lucide-check ..." aria-hidden="true"><path d="M20 6 9 17l-5-5"></path></svg>
  <span>cap:export</span>          <!-- 与上一行同一个图标，视觉上完全等价 -->
</li>
```

判据：`cap:export` 出现在 `<span>` 正文里，且与合法卖点共用同一个 ✅ 图标 ——
它被当成了**一等公民卖点**，而不是被跳过。

### 2.3 浏览器复现（人眼 10 秒）

1. 打开 `https://aragontrading.online/pricing`（无需登录）。
2. 看向「基础版」卡片功能列表最后一项，与「高级版」最后两项。
3. 应看到字面量 `cap:export`、`cap:concurrency:2`，前面各有绿色对勾。

### 2.4 为什么它稳定复现（三处证据互锁）

| 证据 | 文件:行 | 证明什么 |
| --- | --- | --- |
| 种子数据写死记号 | `api/app/db/migrations/versions/0014_plan_kind.py:50-67` | 记号**进了数据库**，不是内存拼装 |
| 读取不做过滤 | `api/app/services/billing_plans.py:227`（`features_of`） | 原样 `tuple(str(item) ...)` 返回 |
| wire 层原样上抛 | `api/app/routers/billing.py:88` | `features=list(billing_plans.features_of(plan))` |
| 前端原样 map | `web/components/billing/PlanCards.tsx:116` | `{plan.features.map((item) => ...<span>{item}</span>)}` |

---

## 3. 根因分析

### 3.1 一条字段，两种词汇表

`features_json` 这个字段从设计上就是**双职责**的，这一点在代码注释里写得很清楚：

`api/app/services/billing_entitlements.py:71-79`

```python
只认两种形态，**无 `cap:` 前缀的项一律不产生 name**：

| 项的形态 | 结果 |
| --- | --- |
| `cap:export` | `names` 收 `export` |
| `cap:concurrency:2` | `names` 收 `concurrency`，`limits` 里 `concurrency` = 2 |
| 其余（中文散文、空串、裸名 `export`） | 纯展示文案，`names` 里不出现 |
```

也就是说：**这个数组里既有"给机器看的授权词"，又有"给人看的卖点文案"，
靠前缀区分**。`parse_features()`（`billing_entitlements.py:69-110`）读取时
按 `startswith(CAP_PREFIX)` 正确地把中文散文跳过：

```python
for raw in features or ():
    item = str(raw).strip()
    if not item.startswith(CAP_PREFIX):     # ← 授权侧：跳过人话
        continue
    ...
    names.add(name)
```

授权侧的行为是**对的**。缺陷在于：**展示侧没有任何对称的过滤**。

### 3.2 泄漏点是"同一个数组被原样交给两个人"

调用链如下，每一环都可以指认：

```
迁移 0014（写 cap: 记号）
   └─> DB: billing_plans.features_json = ["导出 HTML / Markdown", "cap:export", ...]
         └─> features_of(plan)                       api/app/services/billing_plans.py:227
               │   返回 tuple[str, ...]，**不过滤**
               ├─> parse_features(...)               billing_entitlements.py:69
               │     └─ 跳过非 cap: 项 → 授权判定（正确）
               └─> _plan_out(plan)                    api/app/routers/billing.py:88
                     │   features=list(features_of(plan))   ← **原样上 wire**
                     └─> GET /api/v1/billing/plans
                           └─> PlanCards.tsx:116  {plan.features.map(...)}
                                 └─ <span>{item}</span>  ← 用户看到 cap:export
```

`_plan_out` 的实现（`api/app/routers/billing.py:88`）：

```python
features=list(billing_plans.features_of(plan)),
```

`features_of` 的实现（`api/app/services/billing_plans.py:227-241`）：

```python
def features_of(plan: Plan | BuiltinPlan) -> tuple[str, ...]:
    """读出 `features_json`；脏数据不抛错，退化为空元组。"""
    if isinstance(plan, BuiltinPlan):
        return plan.features                 # ← 出厂计划：直接返回含 cap: 的元组
    ...
    return tuple(str(item) for item in parsed)   # ← DB 计划：同样不过滤
```

前端的实现（`web/components/billing/PlanCards.tsx:110-121`）：

```tsx
{planBullets(plan).map((item) => (          // 第 110 行：本地算出来的配额卖点
  <li key={item} ...><Check .../><span>{item}</span></li>
))}
{plan.features.map((item) => (              // 第 116 行：后端数组，逐字上屏
  <li key={item} ...><Check .../><span>{item}</span></li>
))}
```

**根因一句话：`features` 数组在契约层就没有区分「机读能力」与「人读文案」，
授权侧靠前缀躲开了，展示侧没有对应的躲法，于是前缀漏到了屏幕上。**

### 3.3 为什么迁移脚本是"正确的"，却制造了这个 bug

`0014_plan_kind.py:11-15` 的注释说明了动机：

```text
4. **修正 4 行既有套餐的 `features_json`**：给三档付费套餐补 `cap:export`，
   `pro` / `enterprise` 补 `cap:concurrency:2`，`pro` 删掉从未实现的「优先队列」。

`parse_features` 只认 `cap:` 前缀的记号 ⇒ 若不补 `cap:export`，新上线的
导出闸门会把已付费用户也一起挡掉。
```

迁移的选择是**往既有展示数组里追加机读记号**，这是当时成本最低的做法：
不用加列、不用改 schema、`parse_features` 立刻生效。代价是**把机读记号送进了
一个本来只服务于人眼的数组**——而这个数组正好被当作公开 API 的展示字段返回。

于是这是一个典型的"两个正确决策的交互事故"：

- 决策 A（迁移）：为了让授权生效，往 `features_json` 塞 `cap:` 记号 —— 正确。
- 决策 B（接口）：`features` 保持原样回传，前端全量渲染 —— 在决策 A 之前正确。

### 3.4 排除的替代解释（避免误判）

| 假设 | 实测/代码结论 |
| --- | --- |
| "前端用错了字段，应该用别的" | 否。`BillingPlan.features: string[]` 是唯一卖点数组，没有第二个字段可换。 |
| "只是我拿到的缓存/旧版本" | 否。`/pricing` 响应头 `Cache-Control: private, no-cache, no-store`，且 `cur**l` 直连 `GET /api/v1/billing/plans` 的 JSON 里就有记号。 |
| "登录后才会显示" | 否。匿名 `GET /pricing` 的 SSR HTML 里就有（§2.2 计数）。`billing.py:8` 明确登记 `/billing/plans` 为 guest 也持的 `billing.read`。 |
| "对比表才有，卡片没有" | 否。计数为 6 / 4，卡片与对比表**都有**；`PlanCards.tsx:116` 是卡片的直接来源。 |
| "`cap:` 是故意给技术用户看的" | 否。`billing_entitlements.py:79` 把非 `cap:` 项定义为"纯展示文案"，说明 `cap:` 项的定位是机读；且 `copy.billing.ts:357` 的 `featuresHint` 把 `cap:` 描述为**管理台**的能力记号（"能力记号：cap:export / cap:concurrency:2 —— 只有带 cap: 前缀的项参与授权判定"），说明它是后台概念，不是 C 端卖点。 |

### 3.5 同一张卡上的第二个缺陷（连带发现）

`planBullets()`（`PlanCards.tsx:29-40`）在本地拼出「每日报告 20」「每日追问 50」，
后端 `features` 里又有「每日 20 次研究报告」「每日 50 次深度追问」。实测 SSR
HTML 中「每日报告」出现 **5** 次、「每日 3 次研究报告」出现 **2** 次 —— 同一份配额
在一张卡上被说了两遍。这不是渲染错误，而是**两个真源都在说话**：配额的结构化字段
（`dailyReportLimit`）与 `features` 里的散文各渲染一次。

---

## 4. 影响面

### 4.1 受影响功能

| 功能 | 影响 |
| --- | --- |
| `/pricing` 定价页 | 三张付费卡 + 对比表出现 `cap:export`（6 次）、`cap:concurrency:2`（4 次） |
| 转化路径 | `/pricing` → 结账（`CheckoutClient`）是唯一付费入口，事故点正好在漏斗顶部 |
| 管理台 | **不受影响**，且此处 `cap:` 是合法术语（`copy.billing.ts:357` 明说） |
| 授权判定 | **不受影响**，`parse_features` 行为正确，付费用户导出/并发放行正常 |

### 4.2 受影响用户

`/pricing` 是**匿名可读**页面（`billing.py:8`：`billing.read` 由 guest 也持），
因此受影响的是全部访客，而非仅登录用户。付费用户在「我的订阅」里再次看到
`features` 时同样会看到记号（同一字段被多处消费）。

### 4.3 本轮生产实测的其他问题（共 8 项，均来自真实请求）

| 编号 | 级别 | 问题 | 证据 |
| --- | --- | --- | --- |
| **R5-1** | **P1** | `/pricing` 渲染内部记号 `cap:export` / `cap:concurrency:2` | 本文 §2.2 计数 6/4；`PlanCards.tsx:116` |
| R5-2 | P1 | 生产落后本地：`/reports`、`/pricing`、`/billing` 标题仍 `dup=2`（品牌名重复两次），而本地 `8fbf5cc` 已修 | `GET /reports` title=`报告库 · Aragon Research Terminal · Aragon Research Terminal` |
| R5-3 | P1 | 生产软 404 仍在：`GET /ZZZZZZ` 返回 **200** 且正文含 `animate-pulse` 骨架，而本地 `84d3b5b` 已修 | `/ZZZZZZ 200 title=投研报告… skeleton=True` |
| R5-4 | P1 | 生产无任何版本指纹：响应头无 `x-…sha`，`/api/v1/capabilities` 无 `gitSha` 字段 | `capabilities` 只有 `mode/features`；无法判断线上是哪个 commit |
| R5-5 | P2 | 全站缺 HSTS（`Strict-Transport-Security` 缺席），apex 与 `www` 双站均直出 200、无 301 归一 | `curl -I /` 无 HSTS；两域名均 `200 loc=None` |
| R5-6 | P2 | 根级 404 页标题错误：`GET /a/b/c` 虽正确返回 404，但 `<title>` 是 `Aragon Research Terminal · 投研报告工作台`（工作台身份），不是"页面不存在" | `/a/b/c 404 title='Aragon Research Terminal · 投研报告工作台'` |
| R5-7 | P2 | 套餐卡配额信息双真源重复表述（§3.5） | 「每日报告」5 次、「每日 3 次研究报告」2 次 |
| R5-8 | P2 | 定价数值不合理：基础版显示 `¥0.10 / 周期 · 30 天`、高级版 `¥0.20`、企业版 `¥0.50` | SSR HTML `¥0.10`；源头 `billing_plans.py:92 / 109 / 128`（`price_cents=10 / 20 / 50`），前端 `PlanCards.tsx:100` 除以 100 得「角」 |

**诚实标注（不做结论的部分）**：本轮 `/api/v1/chart/bars` 与
`/api/v1/symbols/300750.SZ/bars` 均返回 `404 not_found`，说明我猜的路径不对，
因此**上一轮 F-12 的 "chart 档全 503" 本轮未被复验**，不据此追加结论。
另：个别请求经 Python 探针测到 6.0-6.7 s，但 `curl` 同路径 `ttfb=1.14 s`，
差额为每次新建 TLS 握手的开销（`tls=0.79 s`），**不构成服务端性能缺陷**，
故不作为问题记录。

---

## 5. 候选修复方案对比

| 方案 | 做法 | 侵入性 | 风险 | 工作量 | 评价 |
| --- | --- | --- | --- | --- | --- |
| **A. 后端 wire 层过滤** | `_plan_out` 里把 `cap:` 前缀项剔除后再返回 | **低**（1 处，约 3 行） | **低**：不动 `features_of`、不动 `parse_features`，授权路径零影响 | 0.5 h | ✅ **推荐** |
| B. 拆列 | `features_json` 拆成 `display_features_json` + `capabilities_json` 两列 | 高（迁移 + 模型 + 服务 + 前端 + 双写期） | 中：需要数据回填与双读期，改 schema 必须走 Alembic | 1-2 d | 方向最正确，但**不该和止血同批** |
| C. 前端过滤 | `PlanCards.tsx` 里 `filter((i) => !i.startsWith('cap:'))` | 低（1 行） | **中**：契约仍然脏，下一个消费方（订阅页、导出、管理台）会再踩一次 | 0.2 h | 只能当**第二道护栏**，不能单独做 |
| D. 改文案 | 把 `cap:export` 换成"可导出"等中文，授权改走别处 | 中 | **高**：会直接改掉授权判据（`parse_features` 只认 `cap:`），可能把已付费用户挡在导出之外 | 4 h + 回归 | ❌ 否决 |
| E. 迁移删记号 | 迁移里把 `cap:` 从 `features_json` 删掉 | 低 | **高**：删掉即撤销授权，付费用户立刻失去导出/并发能力 | 2 h | ❌ 否决（等于把闸门关死） |

### 5.1 为什么否决 D 与 E（关键）

`parse_features()`（`billing_entitlements.py:69-110`）的**唯一**授权判据就是
`cap:` 前缀。名字里带空格的散文、裸名 `export` 一律不产生 `name`
（见该函数 docstring 第 71-79 行与实现第 96-97 行的 `continue`）。因此任何
"把 `cap:` 字样从数据里去掉"的方案（D、E）都会**同时撤掉授权**，把付费用户的
导出功能打回 403 —— 这是比显示脏字符串严重得多的回归。

---

## 6. 推荐修复

### 6.1 唯一方案：A + C 护栏

**主修（A）**：在 wire 边界把机读记号摘掉，让公开 API 只回人话。

落点：`api/app/routers/billing.py:88`（`_plan_out()` 定义于同文件 `:74`）

```python
# 只把「人读文案」送上 wire。cap: 前缀是授权词表，由
# billing_entitlements.parse_features 消费，不属于对外展示面。
features=[
    item for item in billing_plans.features_of(plan)
    if not item.strip().startswith(billing_entitlements.CAP_PREFIX)
],
```

理由（为什么不是改 `features_of`）：`features_of` 同时供 `parse_features`
（授权）与 `_plan_out`（展示）使用。**在共享读取函数里过滤会顺手拆掉授权**，
所以过滤必须落在**展示专用的出口**上，这也符合
`CLAUDE.md` 的"依赖方向单一：后端 → 前端"—— 修后端真源，前端不做业务判断。

**护栏（C）**：`web/components/billing/PlanCards.tsx:116` 加一道防御，
但**不作为主要修复**（前端过滤只保护这一个消费方）：

```tsx
{plan.features.filter(isDisplayFeature).map((item) => ( ... ))}
```

其中 `isDisplayFeature` 判掉 `cap:` 前缀。

### 6.2 必须补的测试（否则会复发）

1. **后端回归测试**（`api/tests/`）：`GET /api/v1/billing/plans` 的每个
   `features` 项都不得以 `cap:` 开头，且 `free` 档仍**不含** `export` 能力
   —— 第二条防止"过滤时顺手把授权也过滤了"。
2. **后端授权不变性测试**：`parse_features(features_of(pro))` 必须仍能
   `has("export")` 且 `limits["concurrency"] == 2`。这条钉住"过滤只发生在展示口"。
3. **前端渲染测试**（`web/tests/`）：给 `PlanCards` 传入含 `cap:export` 的
   fixture，断言渲染结果中**不出现** `cap:` 字样。这条护栏必须**能失败一次**
   （先注入再还原），否则是假护栏。

### 6.3 验收判据（可机器判定）

```text
curl -s https://aragontrading.online/api/v1/billing/plans | grep -c 'cap:'   → 必须为 0
curl -s https://aragontrading.online/pricing | grep -c 'cap:'                → 必须为 0
curl -s .../api/v1/billing/plans | jq '.items[]|select(.id=="pro").features|length'  → 仍含"每用户并发 2 个生成"
登录 pro 账号 → 导出报告 → 必须仍成功（授权未回归）
```

### 6.4 后续（不与本次同批）

方案 B（拆列：`display_features_json` 与 `capabilities_json` 分离）是终局形态，
建议单独排期。本次止血后，`features_json` 的"双职责"依然存在，只是被出口过滤
遮住了 —— 这一点必须写进 PR 描述，避免下一个人以为问题已经根治。

### 6.5 为什么不在本节点动手改代码

本节点约束明确："This node does not write fix code"，且不得 `git commit`。
故本文只交付诊断与落点清单，实际改动留给下游修复节点。

---

## 7. 复现脚本与实测产物

| 文件 | 内容 |
| --- | --- |
| `.run/ego-iter5/probe_round5.py` | 本轮生产只读探针（健康/能力/10 条路由/图表档/定价/安全头/双域名） |
| `.run/ego-iter5/routes.json` | 10 条路由的状态码、标题、品牌重复次数、耗时 |
| `.run/ego-iter5/pricing.html` | `/pricing` 的 SSR 原始 HTML（`cap:` 计数证据来源） |
| `.run/ego-iter5/history.json` | 前 4 轮迭代历史 |

复跑：

```text
python .run/ego-iter5/probe_round5.py
```

---

## 8. 交付物位置（供下游节点直接引用）

- 本文：`docs/diagnoses/pricing-capability-token-leak/analysis.md`
- 共享黑板：`plan / current` = `{"path":"docs/diagnoses/pricing-capability-token-leak",
  "slug":"pricing-capability-token-leak","doc":"analysis.md"}`

### 8.1 修复节点的最小落点清单（3 个文件）

| 文件 | 改动 |
| --- | --- |
| `api/app/routers/billing.py` | `_plan_out()` 过滤 `cap:` 前缀（第 88 行） |
| `api/tests/`（新增或追加） | 2 条后端测试：wire 无 `cap:`；授权不变 |
| `web/components/billing/PlanCards.tsx` | 第 116 行加 `isDisplayFeature` 防御 + 渲染测试 |

### 8.2 明确**不要**改的地方（防止下游顺手改回去）

- `api/app/services/billing_entitlements.py::parse_features` —— 它是授权真源，正确。
- `api/app/services/billing_plans.py::features_of` —— 共享读取口，过滤会拆掉授权。
- `api/app/db/migrations/versions/0014_plan_kind.py` —— 已上线的迁移不可回改；
  要拆列请新增迁移。
- `web/lib/copy.billing.ts:357` 的 `featuresHint` —— 那是**管理台**文案，`cap:` 在那里合法。

---

## 评审结论

> 评审节点 · 迭代 5 · 独立复验（重新向生产发 GET，未写任何数据，未 `git commit`）
> 复验对象：本文件 §1–§8 的根因链与 §5/§6 的候选修复
> 一句话裁定：**根因链成立，但泄漏出口比报告认定的多一个、且"统一过滤"会引发一次授权撤销级回归 —— 推荐修复需要从"改 `_plan_out` 一处"收敛为"两处过滤 + 一处禁止过滤"。**

### 9.1 本轮独立复验的证据（与报告原文逐条对齐）

| 复验项 | 命令 | 实测结果 | 与报告是否一致 |
| --- | --- | --- | --- |
| 契约层确有机器记号 | `GET /api/v1/billing/plans` | `200`，1499 B，4 档；`basic`/`pro`/`enterprise` 均含 `cap:export`，`pro`/`enterprise` 另含 `cap:concurrency:2`；`free` 无任何 `cap:` | ✅ 与 §2.1 完全一致 |
| 价格字段 | 同上 | `priceCents` = 0 / 10 / 20 / 50 | ✅ 与 §4.3 的 R5-8 源头一致 |
| 页面计数 | `GET /pricing` | `200`，41683 B；`cap:export` = **6**，`cap:concurrency:2` = **4**，`cap:` 合计 **10** | ✅ 与 §2.2 表格数字逐字一致 |
| 记号确实落在卖点 `<li>` 内 | SSR 片段截取 | 3 处形如 `…lucide-check…><span>cap:export</span></li></ul>`，与合法卖点共用同一个 ✅ 图标 | ✅ 与 §2.2 片段一致 |

**结论：报告观测到的症状是真的，且稳定复现。** 根因"一条字段双职责 + 展示侧无对称过滤"与代码实况相符：`billing_entitlements.py:97` 授权侧 `if not item.startswith(CAP_PREFIX): continue` 有跳过，`billing.py:88` 与 `PlanCards.tsx:116` 展示侧无跳过。

### 9.2 对根因证据的三处更正（不推翻结论，但影响修复范围）

**更正 1 — §2.2 的"另 3 次来自对比表"是错的。**

逐处定位 6 次 `cap:export` 的落点，实为 **3 处渲染态 + 3 处飞行数据**：

- 3 × `<span>cap:export</span>`（`basic`/`pro`/`enterprise` 三张卡，位置 12505 / 18472 / 23617）
- 3 × RSC flight payload 内的同源 JSON（位置 39611 / 39976 / 40342，形如 `\"features\":[…\"cap:export\"…]`）

`web/components/billing/PlanCompare.tsx` 全文 grep `features` **0 命中** —— 对比表根本不消费该字段，不可能是泄漏点。
影响：泄漏源**唯一**仍是 `PlanCards.tsx:116`，这反而**简化**了修复（不必考虑对比表）。报告此处属归因错误，须更正以免下游去改无罪的组件。

**更正 2 — 泄漏出口不止一个：`/billing/me` 同样上抛 `cap:`。**

`api/app/routers/billing.py:108` 的 `_entitlement_out()` 写着 `features=list(entitlement.features)`，而 `entitlement.features` 来自 `billing_plans.features_of(plan)`（`billing_entitlements.py:192` 与 `:247` 两处赋值）。
`/billing/me` 由 `policy.py:331` 登记为 `billing.subscribe`（登录用户持），故**任何付费用户 `GET /api/v1/billing/me` 都能读到 `cap:export` / `cap:concurrency:2`**。
影响：报告 §6.1 只改 `_plan_out` **覆盖不全**。§4.1 说"付费用户在『我的订阅』里再次看到 features"——这句是对的，但 §6 的落点清单没有对应它。本轮实测未见前端消费 `BillingEntitlement.features`（`web/lib` 与 `web/components` 全文 grep `.features` 只有 `PlanCards.tsx:116`、`CreditPackCard.tsx:92`、`BillingPlansPanel.tsx:61` 三处，均非 entitlement），所以它是"脏 wire 字段"而非当前可见泄漏 —— 定级 P3，但**必须与主修同批收口**，否则契约仍是脏的。

**更正 3 — §2.4 证据表遗漏了 `BUILTIN_PLANS` 这条绕过数据库的路径。**

报告只记了迁移 `0014_plan_kind.py:50-67` 把记号写进库。但 `billing_plans.py:102 / 120-121 / 139-140` 的出厂常量同样写死 `cap:export` / `cap:concurrency:2`，且 `features_of()` 对 `BuiltinPlan` 直接 `return plan.features`（`:230`），**完全绕过 DB**。
影响：这解释了为什么"刷新一百次都在"不只是数据问题 —— 即使有人手工清库，兜底路径仍会吐记号。修复必须落在**读取后的出口**，而不是数据侧，这与报告推荐的 A 方向一致，但理由要比原文更硬。

### 9.3 报告未覆盖的最高风险：把同一处过滤"统一"到管理台会撤销全站授权

这是本次评审最重要的发现，必须在修复节点动手前钉死。

链路（全部实测确认）：

```text
GET /admin/billing/plans  →  admin_billing.py:94  features=list(features_of(plan))
        ↓
BillingPlansPanel.tsx:61  features: plan.features.join('\n')   ← 后端数组灌进可编辑 textarea
        ↓（管理员点保存，哪怕只改价格）
BillingPlansPanel.tsx:113-129  draft.features.split('\n')… 原样放进 PATCH body
        ↓
admin_billing.py:176-177  plan.features_json = dumps_features(patch["features"])   ← 整体覆盖
```

后果：若修复者为了"一致性"在 `admin_billing.py:94` 也套上 `cap:` 过滤，管理员**下一次保存任何套餐**都会把 `cap:export` / `cap:concurrency:2` 从 `features_json` 里**永久抹掉**（`dumps_features` 是整体覆盖，不是合并）。`parse_features` 随之解析不出 `export` ⇒ 全站所有付费用户导出功能立刻 403 `feature_not_in_plan`（`reports.py:326` 的既有注释已说明这条判据）。**无报错、无告警、无审计痕迹**，因为从编辑器视角看就是一次普通保存。

严重度：**P0（授权撤销级）**，远高于本次要修的 R5-1（P1 观感）。而且它是"顺手统一"这种最自然的错误动作触发的概率极高。

裁定：`admin_billing.py:94` **禁止过滤**，并把这条理由写进代码注释与 PR 描述，而不只是写进本文档 —— 文档不会在改动现场被读到。

同时给出**为什么主修本身不会碰授权**的证明：`_plan_out` 是纯出口投影，`parse_features` 的入参是 `features_of(plan)` 而非 `_plan_out` 的输出；两条路在 `billing_entitlements.py:192/247` 与 `first_plan_with_feature`（`billing_plans.py:364`）处都直接读 `features_of`。所以方案 A 的"授权零影响"**成立，但仅限于 `_plan_out` / `_entitlement_out` 这两个展示出口**。这个限定条件报告原文没写，必须补上。

### 9.4 对候选方案的逐项审计

| 方案 | 覆盖全部边界？ | 是否最小改动？ | 新回归风险 | 评审裁定 |
| --- | --- | --- | --- | --- |
| A（`_plan_out` 过滤） | 覆盖 `/pricing` 卡片 + SSR + RSC payload；**不覆盖** `/billing/me` | 是（3 行，且 `billing.py:38` 已 import `billing_entitlements`，无需新增 import） | 无（见 §9.3 证明） | ✅ **采纳为主修**，但须扩到 `_entitlement_out` |
| A 扩到 admin 出口 | —— | 否 | **撤销授权（P0，见 §9.3）** | ❌ **明确禁止** |
| B（拆 `display_features_json` + `capabilities_json`） | 是，终局形态 | 否（迁移 + 模型 + 双写期 + 双读期，1–2 d） | 中（需数据回填） | ⏸ 单独立项，不与止血同批 |
| C（前端过滤） | 只保护 `PlanCards` 一个消费方，契约仍脏 | 是（1 行） | 无 | ✅ 采纳为**第二道护栏**，不作主修 |
| D（改文案去掉 `cap:`） | 否 | 否 | 高：`parse_features` 唯一判据是前缀，改文案即撤授权 | ❌ 否决（同意原文） |
| E（迁移删记号） | 否 | 否 | 高：同上，且删了无法回滚已生效订阅 | ❌ 否决（同意原文） |

补充审计：报告的方案 A 落点描述为"`_plan_out()` 过滤"，属**必要但不充分**；C 的 `isDisplayFeature` 命名合适（布尔语义、`is` 前缀符合 `CLAUDE.md` §三）。报告的 `§6.2` 测试清单方向正确但有缺口：缺一条"管理台读‑写往返后 `cap:` 记号仍在"的护栏测试，而正是这条测试能挡住 §9.3 那个 P0 回归。

### 9.5 最终推荐修复（单一方案）

**方案 A′：在展示出口设一个 `display_features()` 单一实现，`_plan_out` 与 `_entitlement_out` 两处调用；`admin_billing.py` 显式不过滤并注释原因；前端 C 作第二道护栏。**

理由（为什么只有这样是最小且完整的）：一处定义、两处调用，避免"两个出口各写一遍过滤"再次漂移；把"授权词表"的知识留在 `billing_entitlements`（`CAP_PREFIX` 的既有归属），展示层只问"哪些是给人看的话"；不动 `parse_features`、不动 `features_of`、不动迁移、不动 schema —— 全部高风险面零触碰。

**落点 1（主修，服务层新增单一实现）** — `api/app/services/billing_entitlements.py`，紧邻 `CAP_PREFIX`（`:48`）之后：

```python
def display_features(features: Sequence[str]) -> tuple[str, ...]:
    """只保留人读文案：`cap:` 前缀项是授权词表，不属于对外展示面。

    为什么不改 `features_of()`：它同时供 `parse_features`（授权）与本函数（展示）
    使用，在共享读取口过滤会顺手拆掉授权。过滤必须落在展示专用出口。

    为什么管理台不能调用本函数：`admin_billing.py::_plan_row` 的 features 会被
    `BillingPlansPanel` 灌进可编辑框并整体 PATCH 回写（`dumps_features` 是覆盖
    而非合并），过滤后保存一次就会永久抹掉 `cap:` 记号 ⇒ 全站付费用户失去导出。
    """
    return tuple(
        item
        for item in features or ()
        if not str(item).strip().startswith(CAP_PREFIX)
    )
```

**落点 2（主修，公开出口）** — `api/app/routers/billing.py:88`：

```python
features=list(billing_entitlements.display_features(billing_plans.features_of(plan))),
```

**落点 3（同批收口，登录出口）** — `api/app/routers/billing.py:108`：

```python
features=list(billing_entitlements.display_features(entitlement.features)),
```

**落点 4（护栏，前端）** — `web/components/billing/PlanCards.tsx:116`：

```tsx
{plan.features.filter(isDisplayFeature).map((item) => ( ... ))}
```

`isDisplayFeature` 判 `!item.trim().startsWith('cap:')`。

**禁止改动清单追加两条**（并入 §8.2）：

- `api/app/routers/admin_billing.py:94` —— 见 §9.3，过滤它等于撤销全站授权。
- `api/app/services/billing_plans.py::BUILTIN_PLANS` 常量 —— 它是无 DB 时的授权兜底，删记号同样撤授权。

**必须补的 4 条测试**（在报告 §6.2 的 3 条之外新增第 4 条，其中第 4 条是本轮 P0 的护栏）：

1. `GET /api/v1/billing/plans` 每个 `features` 项均不以 `cap:` 开头；且 `free` 档仍无 `export` 能力（防过滤误伤）。
2. `parse_features(features_of(pro))` 仍 `has("export")` 且 `limits["concurrency"] == 2`（钉住过滤只发生在展示口）。
3. `PlanCards` 传入含 `cap:export` 的 fixture，渲染结果不含 `cap:`（须先注入再还原，验证它真能失败）。
4. **新增**：`GET /api/v1/admin/billing/plans` 返回的 features **仍含** `cap:export`，且 `PATCH` 一次无关字段后库内 `features_json` 依然含 `cap:export`（钉住 §9.3 的 P0 回归）。

**验收判据（沿用报告 §6.3，补一条）**：

```text
curl -s .../api/v1/billing/plans | grep -c 'cap:'   → 0
curl -s .../pricing            | grep -c 'cap:'     → 0
登录用户 GET /api/v1/billing/me 的 features          → 不含 cap:        ← 本轮新增
管理台 GET /admin/billing/plans 的 features          → 必须仍含 cap:     ← 本轮新增（防误改）
付费账号导出报告                                      → 仍 200（授权未回归）
```

### 9.6 复验诚实标注

- 本轮所有结论均来自**只读 GET**（`billing/plans`、`pricing`）+ 仓库源码静态阅读，未登录、未写入、未 `git commit`。
- §2.1 的 JSON 中文字段在本机控制台显示为乱码，属终端编码问题，不影响 `cap:` 与 `priceCents` 的字符串/数值比对。
- 未验证 `pro` 账号的真实导出链路（需登录态），故"授权未回归"这一条在验收清单中保留为**人工步骤**，不冒充已测。
- 报告 §4.3 的 R5-2/R5-3/R5-4（生产落后、软 404、无版本指纹）本轮未复验，也不据此追加或削弱任何结论 —— 与本 bug 的根因链无关，不并入本次修复范围。

### 9.7 Definition of Done 对照

| 要求 | 状态 |
| --- | --- |
| 证据链 airtight | ✅ §9.1 用本轮独立实测逐条对齐报告数字；§9.2 更正 3 处归因错误（对比表、漏一个出口、漏兜底常量），结论方向不变而边界更清 |
| 单一推荐修复 + 明确理由 | ✅ §9.5 定为方案 A′（一处实现、两处调用、admin 禁止、前端护栏），并给出"为何不是 A 原样"与"为何不是 B"的对照 |
| 未写修复代码、未 commit | ✅ 本文只交付落点与判据 |

---

## 实施过程发现的方案缺陷

> 修复节点 · 实现期记录（未 `git commit`，交由下游节点提交）
> 一句话：**方案 A′ 的四处落点全部成立并已实施；但 §9.5 的测试第 4 条按字面写无法捕获它所声称的 P0 回归，已改为复刻编辑器真实保存链路。**

### I-1（重要）测试第 4 条按原文实现是**空护栏**

§9.5 第 4 条写的是「`PATCH` 一次**无关字段**后库内 `features_json` 依然含 `cap:export`」。按字面实现只能得到一条永远为真的断言：

- `patch_plan()`（`api/app/routers/admin_billing.py:184`）只在 `"features" in patch` 时才写 `features_json`。
- 只 PATCH `priceCents` 时 `features` 不在 patch 里 ⇒ `features_json` **根本没被重写** ⇒ 断言必然通过，哪怕后台出口已经被过滤成空。

也就是说：真正危险的路径不是"改价格"，而是 `BillingPlansPanel` 的**每一次**保存都会带上 `features` —— `mutationFn` 把文本框内容 `split('\n')` 后整体放进 PATCH body（`web/components/billing/BillingPlansPanel.tsx:113-129`），与管理员改的是哪个字段无关。

**实施采用的写法**：先 `GET /admin/billing/plans` 取回 `pro.features`，再把**同一份数组**连同 `priceCents` 一起 PATCH 回去，最后 `session.expire_all()` 后重读库校验 `cap:export` 仍在。已实测：注入禁用过滤（`admin_billing.py` 改成 `display_features(...)`）后该用例**立刻失败**（`assert 'cap:export' in ['每日 100 次研究报告', …]`），还原后通过 —— 护栏是真的。

### I-2 `patch_plan()` 名字订正

§9.3 的链路图写作 `_apply_plan_patch`，实际函数是 `patch_plan()`（`admin_billing.py:157`）。已按实际名写进代码注释，避免读者按错名去找。

### I-3 后台若真去"统一"，还需新增 import

`admin_billing.py:43` 的 `from ..services import (...)` **不含** `billing_entitlements`（`billing.py:38` 才有）。这对本修复是好消息 —— 想顺手统一的人必须先加一行 import 才能编译通过，多一道摩擦。已把这条事实连同 P0 理由写进 `_plan_row()` 的注释里（注释在改动现场，文档不会）。

### I-4 测试第 1 条"`free` 档仍无 export"的落地口径

"无 export 能力"在接口层没有直接字段，落地为两条可判定断言：`free.features` 非空（防整段被过滤空），且不含任何含「导出」的项。实测 `free.features` = `["每日 3 次研究报告","每日 10 次深度追问","完整三栏工作台","报告库与版本对比"]`，断言成立。

### I-5 复现复跑与验收实测

- **本地真实 HTTP 复跑**（`uvicorn app.main:app --port 8011`，真实 SQLite + 迁移）：`GET /api/v1/billing/plans` → `200`，**`cap:` 记号 0 个**；各档 features 条数 `free=4 / basic=4 / pro=6 / enterprise=6`（basic 由 5 降为 4，正是被摘掉的 `cap:export`）。
- **前端护栏有效性**：还原 `PlanCards.tsx:125` 的 `filter(isDisplayFeature)` 后，fixture 立刻把 `cap:exportcap:concurrency:2` 画上屏，用例失败；还原代码后通过。
- **测试总量**：后端 `tests/test_billing_features.py` 23 passed；计费四件套（features/plans/entitlements/orders）全绿；前端 `billing-components` 23 + `billing-flow` 50 全绿；`ruff check` 全通过；`tsc --noEmit` 无输出。
- **诚实标注**：全量 `pytest` 有 **4 条既有失败**（`test_boundaries::test_agent_never_imports_services`、`test_prompt_budget_depth`、`test_quant_pack` 字节预算、`test_workflow_budget` 余量 −51 B）。已用 `git stash` 剥离本次全部改动后**逐条复跑，4 条同样失败** ⇒ 与本次修复无关，属既有技术债，不并入本单。
- **未做**：未 `git commit`（下游节点负责）；未在**生产**上复跑 —— 修复尚未部署，生产 `aragontrading.online` 此刻仍是旧版本，故 §6.3 的线上判据须在发布后再执行一次。


---

## 终审结论（迭代 5 · 评审并提交节点）

> 终审节点 · 对 §1–§9.7 与「实施过程发现的方案缺陷」的落地代码做逐项复核，就地修正 4 处缺陷后提交。
> 一句话裁定：**方案 A′ 的四处落点全部正确落地、改的是根因而非症状、授权路径零触碰；护栏可反证。另修正 4 处一致性问题（无逻辑影响），并已提交。**

### T-1 逐项复核：改动是否命中根因

| 落点 | 代码位置 | 复核结论 |
| --- | --- | --- |
| 单一实现 | `billing_entitlements.py::display_features()` | ✅ 紧邻 `CAP_PREFIX`；与 `parse_features` 的跳过逻辑严格对称，前缀常量是唯一判据，没有第二次硬编码 |
| 公开出口 | `billing.py::_plan_out` | ✅ 纯投影层过滤；`parse_features` 的入参仍是 `features_of(plan)`，授权路与展示路不交叉 |
| 登录出口 | `billing.py::_entitlement_out` | ✅ `/me`、`/change`、`/cancel` 三个调用点共用这一个构造器，一处收口即全覆盖 |
| 禁止过滤 | `admin_billing.py::_plan_row` | ✅ 未过滤，且把 P0 理由写成现场注释（`patch_plan()` + `dumps_features` 整体覆盖链路） |
| 前端护栏 | `PlanCards.tsx::isDisplayFeature` | ✅ 第二道护栏；`is` 前缀布尔命名符合 `CLAUDE.md` §三 |

**改的是根因不是症状**：过滤落在「读之后的展示出口」，因此 `BUILTIN_PLANS` 绕过 DB 的兜底路径一并被覆盖 —— 若改数据侧（方案 E）则无 DB 时仍会吐记号。这与 §9.2 更正 3 一致。

**相邻路径回归风险**：已确认 `PlanCompare.tsx` 全文不消费 `features`（0 命中），`CreditPackCard` 读的是 `CreditPack` 自身的额度包文案（本就不含 `cap:`），故本次过滤不改变两者渲染。

### T-2 本轮就地修正的 4 处缺陷

1. **（重要）测试 docstring 引用了全仓不存在的函数名。** `test_the_admin_plan_editor_keeps_the_capability_tokens` 的 docstring 残留 `_apply_plan_patch`，而实际函数是 `patch_plan()`（§I-2 已订正文档，代码注释却漏改；全仓 grep 只剩这一处）。已改为 `patch_plan()` —— 这正是 §I-2 想消灭的「按错名去找」。
2. **冗余局部导入。** 该用例函数体内 `from app.models import Plan`，而 `Plan` 已在模块顶部第 21 行导入。已删除（`CLAUDE.md` §四：删除僵尸代码）。
3. **新增行超出 80 列。** `CLAUDE.md` §二 硬规定 80 列；`billing.py` 两处调用 82 / 83 列，`billing_entitlements.py` 推导式 87 列，已折行至 ≤80。**注意**：`api` 的 `ruff line-length = 120` 不会报这类超限，所以它只能靠人工评审发现，属于「门禁绿≠规范达标」的盲区。
4. **测试注释事实不准确。** 注释写「这里只改价格」，但 `pro.price_cents` 本来就是 `20`，`priceCents: 20` 没改任何值。按 §I-1 结论（危险路径与改哪个字段无关，features 照发即可触发）改写为「价格沿用原值，只把 features 照发」。

### T-3 护栏可反证（实测闭环，不是声明）

| 反证对象 | 注入操作 | 实测结果 |
| --- | --- | --- |
| 后端 P0 护栏 | 把 `admin_billing.py::_plan_row` 改成 `display_features(...)` | 立刻红：`assert 'cap:export' in ['每日 100 次研究报告', …]`（记号确被抹掉）；还原后 23 passed |
| 前端护栏 | 摘掉 `PlanCards.tsx` 的 `.filter(isDisplayFeature)` | 立刻红：`expected … not to contain 'cap:'`，实际渲染 `…cap:exportcap:concurrency:2…`；还原后 23 passed |

两条都跑了「注入 → 转红 → 还原 → 转绿」完整闭环，不是「跑一次绿就宣布有效」。

### T-4 门禁实测（本轮）

- 后端计费 7 个文件（entitlements / features / notify / orders / plans / settings_secret / zpay_sign）：**302 passed，0 failed**。
- `ruff check` 四个改动文件：`All checks passed!`
- `npm run typecheck`（`tsc --noEmit`）：无输出。
- `npm run lint`（`eslint .`）：无输出。
- 前端 `tests/billing-components.test.tsx`：**23 passed**。

### T-5 诚实标注

- 本轮**未**在生产复跑：修复尚未部署，`aragontrading.online` 仍是旧版本，§6.3 的线上判据须在发布后执行。
- 全量 `pytest` 的 4 条既有失败（见 §I-5）本轮**未**重跑全量复核，只确认计费相关文件全绿；「与本单无关」的判断沿用 §I-5 的 `git stash` 对照证据，不冒充本轮实测。
- 部署面另有一项既存 P0（生产落后 ≥2 个已修提交，见黑板 F-12）：本单修复不会因未部署而失效，但也不会因提交而自动上线。
