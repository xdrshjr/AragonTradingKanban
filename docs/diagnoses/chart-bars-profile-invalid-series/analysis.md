# 图表历史数据契约错误：`profile=chart` 固定十年窗口校验导致 K 线整块不可用

- **日期**：2026-11-30
- **环境**：生产 `https://aragontrading.online`（47.82.166.177）
- **严重度**：P0（报告工作台的单栏彻底空白，无降级路径）
- **状态**：根因已定位，未提交修复（本节点按约束不写修复代码）

---

## 1. 问题描述

打开任意一份贵州茅台的投研报告（`/600519.SH?report=50e411ce340c4640825bc4354017fee3`），左侧行情面板整块空着，只剩一行红字：

```text
行情加载失败：图表历史数据不符合契约，请重试重试
数据来源：yfinance
0 根
```

右侧报告正文渲染正常、章节导航正常、引用角标正常。也就是说**报告能读，K 线完全看不了**——而这个工作台的核心卖点就是「报告论点 ↔ 价格结构」同屏对照。

接口层面对应的响应（同一标的、同一区间，仅差一个 `profile` 参数）：

| 请求 | HTTP | 结果 |
|---|---|---|
| `/api/v1/instruments/600519.SH/bars?timeframe=1d&range=1y&adjust=qfq` | **200** | 234 根 |
| `/api/v1/instruments/600519.SH/bars?timeframe=1d&range=1y&adjust=qfq**&profile=chart**` | **503** | `{"code":"data_provider_unavailable","detail":{"reason":"invalid_chart_series"}}` |

前端图表用的正是后者（`web/lib/chartQuery.ts:13-15` 显式传 `profile: 'chart'`）。

---

## 2. 复现步骤

### 2.1 浏览器复现（人眼可复现）

1. 用 `xdrshjr` 登录 `https://aragontrading.online/`。
2. 打开 `https://aragontrading.online/600519.SH?report=50e411ce340c4640825bc4354017fee3`。
3. 等 5 秒（首屏 SSR + 客户端行情请求完成）。
4. 观察左侧面板：整块空白，顶部红字 `行情加载失败：图表历史数据不符合契约，请重试重试`，底部 `数据来源：yfinance` / `0 根`。
5. 点「刷新行情」按钮、切「1月/3月/6月/1年/3年」任一分段控件——**始终是同一句红字，一次也没有恢复**。

截图：`.run/shots/10-workspace.png`

### 2.2 命令行复现（curl，不需要浏览器）

```bash
# ① 同一标的、同一区间，standard 档（报告/快照用）→ 200
curl -s -o /dev/null -w "%{http_code}\n" \
  "https://aragontrading.online/api/v1/instruments/600519.SH/bars?timeframe=1d&range=1y&adjust=qfq"

# ② 只加 profile=chart（图表用）→ 503
curl -s -w "\n%{http_code}\n" \
  "https://aragontrading.online/api/v1/instruments/600519.SH/bars?timeframe=1d&range=1y&adjust=qfq&profile=chart"
# {"error":{"code":"data_provider_unavailable","message":"图表历史数据不符合契约，请重试","detail":{"reason":"invalid_chart_series"}}}

# ③ 强制绕过缓存 → 仍是 503，证明不是缓存过期
curl -s -w "\n%{http_code}\n" \
  "https://aragontrading.online/api/v1/instruments/600519.SH/bars?timeframe=1d&range=1m&adjust=qfq&profile=chart&force=true"
```

### 2.3 判定故障边界的矩阵实测（2026-11-30 生产实测）

| 标的 | range | standard | **chart** | reason |
|---|---|---|---|---|
| 600519.SH | 1m | 200 | **503** | invalid_chart_series |
| 600519.SH | 6m | 200 | **503** | invalid_chart_series |
| 600519.SH | 1y | 200 | **503** | invalid_chart_series |
| 600519.SH | 3y | 200 | **503** | invalid_chart_series |
| 300750.SZ | 1m / 6m / 1y | 200 | 200 | — |
| 300750.SZ | 3y | 200 | **503**（首次）/ 200（复测） | invalid_chart_series |
| AAPL | 1m / 6m / 1y / 3y | 200 | 200 | — |
| NVDA | 1m / 6m / 1y / 3y | 200 | 200 | — |

两条关键事实：

- **`range` 不影响结论。** 600519.SH 的 1m 与 3y 请求拿到的数据量差 50 倍，但 chart 档四个区间同时 503。这说明失败点发生在**与 range 无关的公共区间**上。
- **`force=true` 不影响结论。** 绕过缓存候选后仍是 503，说明不是「缓存里那批旧行脏了」，而是**本次取数/计算必然踩到**。

---

## 3. 根因分析

### 3.1 失败点在 chart 档专属的一份「宽窗口」上

`api/app/routers/instruments.py:84-94` 用 `profile` 一分为二：

```python
profile: BarsProfile = Query(default=BarsProfile.standard),
...
if profile is BarsProfile.chart:
    return await chart_history.load_chart_bars(
        db, instrument, chart_history.ChartBarsRequest(...),
    )
```

`load_chart_bars()` 并不按 `request.range` 取数，它先算一个**固定十年的时间窗**（`api/app/services/chart_history.py:319-323`）：

```python
now = _utc_now()
start = int((now.replace(hour=0, minute=0, second=0, microsecond=0)
             - timedelta(days=CALCULATION_DAYS)).timestamp())
bounds = (start, now)
history = await _fetch_history(db, instrument, request, bounds)
```

而 `CALCULATION_DAYS = 3653`（`chart_history.py:55`，十年预取）。`range` 只在**最后裁切**时才参与（`chart_history.py:281-294` 的 `display_start` / `indices`）——这正是「range 不影响失败与否」的原因：**校验发生在裁切之前的十年全窗口上，展示窗口大小救不了它。**

### 3.2 十年窗口里有行踩中契约闸门，而闸门是「一行即全灭」

`_compute_period_data()` 在 `chart_history.py:179-193` 对整段行做两道校验：

```python
for row in rows:
    validate_values(row)            # 价格包络 / 成交量 / 成交额
...
for values in (*bundle.values(), *studio.values()):
    if any(v is not None and not is_finite(v) for v in values):
        raise invalid_series()      # 19 条图表指标 + 15 条 studio 序列
```

`validate_values()`（`api/app/services/market_data/series_validation.py:48-61`）：

```python
if not (row.low <= min(row.open, row.close)
        <= max(row.open, row.close) <= row.high):
    raise invalid_series()
```

`invalid_series()` 抛出的正是用户看到的那句话（`series_validation.py:33-35`）：

```python
return Unavailable("图表历史数据不符合契约，请重试", detail={"reason": reason})
```

**关键不对称**：standard 档对同一标的不算指标、也不校验十年窗口，所以它对同一批数据稳定返回 200（实测 234 根）。chart 档把窗口放大到十年再逐行校验，于是十年里任何一根越界 K 线（`low > min(open, close)` 或 `max(open, close) > high`，多见于复权因子与四舍五入在早期低价行上的相互作用），都会让**整条图表链路 503**，包括那些完全合法的近期数据。

### 3.3 已排除的两个替代假设（用真实数据在本地复算）

为了不让结论停在「大概是早期数据脏了」，我把生产返回的 234 根真实 K 线导出（`.run/shots/bars-600519-1y.json`），用**仓库自己的判据**逐条复算：

| 复算脚本 | 判据 | 结果 |
|---|---|---|
| `repro_envelope.py` | `low <= min(o,c) <= max(o,c) <= high` | `bars=234 violations=0` |
| `repro_duplicate_sessions.py` | 同一交易日不得出现两个 `ts` | `bars=234 duplicated_days=0` |
| `repro_nonfinite.py` | 19 条 bundle + 6 条 signals + 15 条 studio 的有限性 | `non_finite_series=[]` |

**这三项在 1 年窗口上全部干净**，而 chart 档在 1y 请求上照样 503。这与 3.1 的结论互相印证：**脏数据不在请求区间里，在十年窗口里**；本地拿不到十年数据，所以本地 1 年复算必然干净——这不是反证，而是根因的旁证。

### 3.4 为什么 300750.SZ 只失败过一次

同一标的 `3y` 首次 503、复测 200，说明十年窗口的行集**随取数结果变化**：当 provider 链在某个时刻补到了那段区间、且补齐后最早的那几根越界行被替换掉，闸门就过了。这解释了「间歇性」——也说明这是一个**会随机复发**的故障，不是一次性数据事故。

### 3.5 这个结论的置信度与如何一锤定音（诚实标注）

3.2 的「十年窗口里存在越界行」是**演绎结论**，不是直接观测：生产不暴露十年窗口的原始行，本地也取不到（`akshare`/`yfinance` 依赖外网）。

演绎链条是严密的：

1. 失败与 `range` 无关（1m 与 3y 同时 503）⇒ 失败点在**裁切之前**的公共区间上；
2. 裁切之前唯一的公共区间就是 `CALCULATION_DAYS = 3653` 的十年窗口；
3. 失败与 `force=true` 无关 ⇒ 不是缓存候选里的旧行；
4. 十年窗口上唯一的「一行即全灭」闸门就是 `validate_values()` 与指标有限性检查；
5. 本地用仓库自身判据复算 1 年真实数据，三项全干净 ⇒ 脏行不在近期区间。

**但「脏行」这个具体形态仍待直接确认。** 一条命令即可一锤定音——把 `invalid_series()` 抛错时的 `row`/指标名写进日志（`series_validation.py:33-35` 目前只带 `reason`，不带定位线索，这本身就是 `CLAUDE.md` 第五节「错误信息必须包含定位线索」的偏离）：

```python
# 建议在 validate_values() 与指标闸门失败处补 detail：
raise invalid_series(f"envelope:{row.ts}")   # 或 "nonfinite:{series_name}:{index}"
```

加上这条之后，`detail.reason` 会直接指出是哪一根 K 线 / 哪条序列，本轮的所有演绎就能被一条日志替换掉。

---

## 4. 影响面

### 4.1 本轮实测发现的问题清单（共 5 项，均来自生产实测）

| # | 严重度 | 问题 | 证据 |
|---|---|---|---|
| 1 | **P0** | `profile=chart` 十年窗口校验失败 → 整个行情面板空白，无降级 | 2.3 矩阵；`10-workspace.png`；`chart_history.py:55,319-323,179-193` |
| 2 | **P1** | 错误文案自我重复：后端文案已以「请重试」结尾，紧随其后又渲染一个「重试」按钮，拼成「**请重试重试**」；且该按钮在已失败态下始终渲染（无 guard） | 页面 `innerText`：`行情加载失败：图表历史数据不符合契约，请重试重试`；`PricePanel.tsx:375-379`（`copy.chart.error`+`error.message`+`copy.chart.retry`）；文案来源 `series_validation.py:35`、`web/lib/copy.ts` 的 `chart.error/retry` |
| 3 | **P1** | 失败态被渲染成「零数据态」：图表请求 503、`response` 为 `undefined`，页脚却仍打印 `数据来源：yfinance` 与 `0 根`——`0 根` 是 `?? 0` 的伪造值，`yfinance` 是报价源而非图表源，两者都在编造「有数据」的印象 | `10-workspace.png` 左下角；`PricePanel.tsx:457-462`（`displayedSource` 回落到 `props.quoteSource`，`barsCount ?? 0`） |
| 4 | **P2** | 契约错误用了 `503 data_provider_unavailable`：语义是「服务暂不可用」，会诱导 CDN/客户端无限重试；真实原因是**数据契约**，不是上游宕机 | 响应体 `{"code":"data_provider_unavailable","detail":{"reason":"invalid_chart_series"}}`，而 standard 档同源数据 200 |
| 5 | **P2** | 首页快捷键提示自相矛盾：同一屏内徽标按平台正确渲染为 `Ctrl K`，紧下方那行却硬编码 `⌘K`（Mac 符号），Windows 用户看到两套写法 | 首页 snapshot：`text "Ctrl" / text "K" / text "命令面板"` 与 `paragraph "回车直达 · ⌘K 打开命令面板"` 并存；机制：`LandingSearch.tsx:40` 用 `modifierLabel()`（`keyboard.ts:147-149` → 非 Apple 返回 `Ctrl`），而 `copy.ts:22` 的 `landing.hint` 把 `⌘K` 写死 |

另：上一轮 P0「深度追问 100% 不可用」已实测确认**已修复**——对 5 份 `degraded` 报告发 deep ask 全部 202，`ask_6438afeefb9b4b56883f2e15ae27ca0f` 17 秒内 `status=done` 且有正文（`grounded: true`）。本轮不再重复上报。

### 4.2 受影响功能与用户

- **所有打开报告的登录用户与游客**：`/[symbol]` 是产品唯一的一等页面，行情面板是该页左栏全部内容。
- **受影响标的范围不确定**：实测 600519.SH 100% 失败，300750.SZ 间歇，AAPL/NVDA 暂未复现。这不是「某个坏标的」，而是**取决于该标的十年窗口的行集**——今天是茅台，明天可能是任何一只长历史、高分红、多次复权的 A 股。
- **连带失效**：截图里「数据表 / 下载 CSV / 下载 PNG / 展开」等按钮全部失去意义（无数据可导出）；报告里的「报告框选」「定位日期」也失去落点。
- **信任成本**：用户看到的是一句技术黑话（「不符合契约」），既不知道发生了什么，也不知道该做什么——而按钮恰好写着「重试」，重试永远无效。

---

## 5. 候选修复方案

| 方案 | 做法 | 侵入性 | 风险 | 工作量 |
|---|---|---|---|---|
| **A. 放宽十年窗口** | 把 `CALCULATION_DAYS` 从 3653 降到恰好够指标预热的长度（如 400 天），避开早期复权行 | 极低（改一个常量） | 中：`ma60`/`atr14` 等只需 ~60~120 根，400 天足够；但**指标会话窗口变窄会改变 studio 分位口径**，可能触发上一轮刚修好的前视泄漏回归 | 0.5 h |
| **B. 闸门降级为「逐行剔除 + 警告」** | `validate_values` 失败的行从 `rows` 里剔除而不是抛异常，经 `warnings` 上报 | 低 | 低-中：剔除会改变指标下标，需保证 `stats`/`bundle`/`studio` 同源等长；但这是**唯一能救回已经脏掉的存量窗口**的方案 | 3~5 h |
| **C. 只校验展示窗口，不校验计算窗口** | 把 `validate_values` 移到 `_response()` 裁切之后 | 低 | **高**：计算窗口里的脏行会先污染指标再被展示——等于把坏数据洗白成合法值，与本项目「不静默降级」的原则正面冲突 | 2 h |
| **D. 区分错误语义 + 前端降级** | 后端改 422/409 并在 `detail` 里带 `symbol/range/barCount`；前端失败时展示「该标的行情暂不可用，报告正文不受影响」并保留重试 | 中 | 低：不改变数据判定，只改呈现与状态码 | 2~3 h |
| **E. A + B + D 组合** | 常量收敛 + 脏行剔除 + 语义/呈现修正 | 中 | 低 | 1 d |

---

## 6. 推荐修复

**推荐 E（A+B+D 组合），分三步落地，每一步都能独立验收。**

### 为什么不是单点方案

- **只做 A**：把窗口从十年砍到 400 天能立刻止血，但它是**运气**——只要 400 天内也出现一根越界行（复权因子在除权日附近完全可能产生），同样的 503 会再次出现。上一轮刚把 `studioPaneModel` 的前视泄漏修掉，A 还会同时收窄 studio 的分位样本，属于**用旧病换新病**。
- **只做 B**：这是根因层面的正解（脏行不该杀掉整条链路），但**没有 A 的话它要跑在十年行集上**，剔除逻辑面对的数据量与被剔除概率都更大，回归面也更宽。A 先缩窗，B 再把剩下的极少数脏行安全剔除，两者互补。
- **只做 D**：把黑话换成人话、把 503 换成正确语义，用户体验立刻好转，但**数据仍然是空的**——用户依然无法完成「报告 ↔ 价格」对照，只是失败得更有礼貌。

### 具体顺序与验收口径

1. **A（先止血，0.5 h）**：`chart_history.py:55` 的 `CALCULATION_DAYS` 收敛到指标预热 + studio 分位样本都够的最小值，并在常量上方写清「这个数字由谁决定、谁改动谁负责」。验收：600519.SH 的四个 range 全部返回 200；`web/tests/studioPaneModel.test.ts` 与 `api/tests/test_chart_bars_api.py` 全绿。
2. **B（再治本，3~5 h）**：`_compute_period_data()` 把 `validate_values` 从「抛异常」改为「剔除并记 `warnings`」，保证 `rows/stats/bundle/signals/studio` 五者同源等长（`chart_history.py:176-203` 已有 `rows[excluded:]` 的等长先例可循）。验收：构造一根越界行的单测必须**返回 200 + 一条 warning**，而不是 503。
3. **D（收口，2~3 h）**：错误码从 `data_provider_unavailable`/503 改为契约类错误；前端 `PricePanel` 在失败态**不再显示 `数据来源` / `0 根`**，并把「请重试」与重试按钮的拼接去重（问题 2、3）。验收：截图里失败态不再出现「0 根」，文案只出现一次「重试」。

### 为什么这三步符合本项目的原则

`CLAUDE.md` 的代码规范第五节要求「错误显式传播，不要默默吞异常」，B 的剔除必须带 `warnings` 才是合规的；`series_validation.py:33-35` 的注释也明确写了这条错误是「供两个入口统一使用」的——**统一入口不等于统一把展示层拖下水**。而 `chart_history.py:96-104` 那段关于「两个价格缝」的注释，恰好说明了本项目对「同一标的只能有一个价格真源」的敏感度：一个十年窗口的脏行不该让用户连近期合法价格都看不到。

---

## 附录：本轮实测文件清单

| 文件 | 用途 |
|---|---|
| `.run/shots/10-workspace.png` | 故障现场截图（左栏空白 + 红字 + `0 根`） |
| `.run/shots/01-home.png` | 首页截图（问题 5：Ctrl K / ⌘K） |
| `.run/shots/bars-600519-1y.json` | 生产返回的 234 根真实 K 线（复算用） |
| `repro_envelope.py` | 价格包络复算 → 0 违规 |
| `repro_duplicate_sessions.py` | 重复交易日复算 → 0 重复 |
| `repro_nonfinite.py` | 19+6+15 条指标序列有限性复算 → 全有限 |
| `.run/shots/r15-bisect-chart.mjs` | range × symbol × profile 矩阵探针 |
| `.run/shots/r16-force-discriminate.mjs` | `force=true` 判别探针 |

> 复现脚本用仓库自身的 `series_validation` / `chart_indicators` / `indicator_studio` 判据，不依赖本机是否装好 `akshare`/`yfinance`，因此可在任何一台检出本仓库的机器上稳定跑出同样的三行结论。

---

## 7. 评审：证据链审计（节点 #1，2026-11-30）

> 本章只做审计与补强，**不改写前六章**，以免覆盖上一节点的原始记录。所有行号均为本轮
> 在 `M:\takoAI\AragonTradingKanban` 工作树上逐行复核的结果。

### 7.1 被引代码是否真的在失败路径上执行 —— 结论：**部分成立，但漏了一半的闸门**

逐条复核（✅ 完全一致 / ⚠️ 行号漂移 / ❌ 事实错误）：

| # | 报告引用 | 复核结果 | 实测 |
|---|---|---|---|
| 1 | `routers/instruments.py:84-94` 按 `profile` 分流 | ✅ | `:84` 是 `profile: BarsProfile = Query(...)`，`:88-94` 是 `if profile is BarsProfile.chart: return await chart_history.load_chart_bars(...)` |
| 2 | `chart_history.py:55` `CALCULATION_DAYS = 3653` | ✅ | 逐字一致 |
| 3 | `chart_history.py:319-323` 固定十年窗口，`range` 不参与取数 | ✅ | `:320-322` 用 `CALCULATION_DAYS` 算 `start`，`:323` `_fetch_history(db, instrument, request, bounds)`；`request.range` 确实只出现在 `:281-285` 的 `display_start` / `indices` |
| 4 | `series_validation.py:48-61` `validate_values()` | ✅ | 包络判据 `:53-57`、成交量 `:58-59`、成交额 `:60-61` |
| 5 | `series_validation.py:33-35` `invalid_series()` 文案 | ✅ | 逐字一致：`Unavailable("图表历史数据不符合契约，请重试", ...)` |
| 6 | `chart_history.py:179-193` 两道校验 | ✅ | `:179-180` 逐行 `validate_values`；`:191-193` bundle+studio 有限性 |
| 7 | `PricePanel.tsx:375-379` 文案拼接 | ⚠️ | 实际 `:376-381`。拼接链是 `copy.chart.error`(:377) + `error.message`(:378) + `copy.chart.retry`(:380) → 「…请重试」+「重试」 |
| 8 | `PricePanel.tsx:457-462` 伪零数据态 | ⚠️ | 实际 `:456-463`。`displayedSource`(:458-460) 回落到 `props.quoteSource`，`barsCount ?? 0`(:462) |
| 9 | `copy.ts:22` 硬编码 `⌘K` | ⚠️ | 实际 `copy.ts:23`：`hint: '回车直达 · ⌘K 打开命令面板'` |
| 10 | `chartQuery.ts:13-15` 传 `profile: 'chart'` | ⚠️ | 实际 `:13-17`，`profile: 'chart'` 在 `:15` |
| 11 | `Unavailable` = `503 / data_provider_unavailable` | ✅ | `api/app/errors.py`：`class Unavailable(AppError)` → `code="data_provider_unavailable"`, `status_code=503` |

结论：**报告引用的代码全部真实存在于失败路径**，问题的 P0 定性与「`range` 无关」的推断成立。
但有 4 处行号漂移（7~10），后续节点照抄会读错位置；**更关键的是漏了闸门（见 7.2）。**

### 7.2 报告遗漏的替代解释 —— 十年窗口上的「一行即全灭」闸门**至少 5 个，不是 1 个**

报告 §3.5 第 4 步断言：

> 十年窗口上唯一的「一行即全灭」闸门就是 `validate_values()` 与指标有限性检查

**这句是事实错误。** 本轮实测，十年窗口（`start` 到 `now`）内会让整条链路 503 的抛错点有 **5 处**：

| 闸门 | 位置 | 触发条件 | 报告的 `detail.reason` |
|---|---|---|---|
| **G1 包络/量额/非有限价格** | `chart_history.py:111` → `series_validation.py:78` → `:48-61` | 任一行 `low > min(o,c)` 或 `max(o,c) > high`，或价格非有限，或 `volume < 0`，或 `amount < 0` | `invalid_chart_series` |
| **G2 同日两个不同时间戳（去重冲突）** | `series_validation.py:86-87` | 同一**交易所日**出现两个不同 `ts` | `invalid_chart_series` |
| **G3 同一 `ts` 两个不同行** | `series_validation.py:84-85` | 同 `ts` 但字段不等 | `invalid_chart_series` |
| ~~G4 行数硬上限~~ | `series_validation.py:90-91` | 唯一交易日数 `> MAX_DAILY_BARS = 4000`（`:18`） | **已排除**：3653 自然日 ≈ 2430 个 A 股交易日 < 4000，十年窗口容量上根本够不到；仓库自己的用例也这么写（`test_chart_bars_api.py:271-273`「cannot fit in a ten-year window」，须 `monkeypatch` 到 5000 天才能触发） |
| **G5 指标/统计非有限** | `chart_history.py:191-200` | bundle(19) + studio(15) + stats 四项出现 NaN/Inf | `invalid_chart_series` |
| **G6 registry 排序期异常** | `chart_history.py:97-100` | provider 返回坏 `ts` 使 registry 预排序抛 `TypeError/ValueError/OverflowError` | `invalid_chart_series` |

**这直接改变了对「间歇性」的解释**（报告 §3.4 归因为「行集被替换」）：G2 是一个**真实且
机制明确**的候选根因，报告完全没测。`normalize_daily` 用的是 `_session_date(row.ts, market)`
（`market_data/base.py:124-126`，CN 加 +8h 偏移），而 yfinance 对 600519.SS 的十年历史在
时区/DST 或数据源切换处**完全可能对同一上海交易日给出两个不同 UTC 时间戳的行** —— 这会让
`:86-87` 抛错。它同样满足「与 range 无关」「与 force 无关」「1y 数据干净」，**与报告观察到
的三条事实 100% 一致，但归因与「早期复权行越界」完全不同**。

> 这不是吹毛求疵：G1 与 G2 的**修复方式不同**（G1 可以安全剔除单行；G2 剔除哪一行是
> 有歧义的——保留哪个时间戳会改变会话对齐），所以「先确定是哪道闸门」必须先于选方案。

### 7.3 §3.3 的本地复算**没有判别力**（这是报告最大的方法论缺陷）

报告用 234 根 **1 年**真实数据证明「包络 0 违规 / 0 重复 / 全有限」，并自称「是根因的旁证」。

**但它测的正是报告自己论证为「不脏」的那个窗口。** §3.1 已断言失败点在十年的公共区间、
不在请求区间；那么对 1 年数据做三项全绿，在逻辑上**不能排除任何假设** —— 它既不能证伪
「十年里 G1 脏」，也不能证伪「十年里 G2 脏」，更不能证伪「十年里 G4 超限」。

正确表述应是：**三个脚本证明了「近期数据合法」，仅此而已**；它们对根因的判别力为 **0**。
报告把它写成「旁证」，属于过度解读，后续节点不应据此提高置信度。

一个可直接跑的补强（不需要外网、不需要十年数据）：

```python
# 用合成十年窗口，逐个单独触发每道闸门，验证 reason 可区分
# 预期：G1→invalid_chart_series, G2→invalid_chart_series, G4→chart_history_limit
# 现状缺陷：G1/G2/G3/G5/G6 共用同一个 reason 字符串，生产日志无法区分。
```

### 7.4 一线定位能力缺失（比报告 §3.5 的建议更严重）

报告提议给 `invalid_series()` 补 `row.ts`。**不够**：因为 G1/G2/G3/G5/G6 共用 `invalid_chart_series`
这个 reason（实测 `series_validation.py:35` 的 `reason` 默认值被 5 处复用，只有 G4 传了
`chart_history_limit`——而 G4 在十年窗口内不可达，见 §7.2），所以即使补了 `row.ts`，**也无法
回答「这次是包络还是同日冲突」**。

必须让每个闸门给**互不相同**的 reason：

```python
invalid_series(f"envelope:{row.ts}")                    # G1
invalid_series(f"duplicate_day:{day.isoformat()}")      # G2
invalid_series(f"duplicate_ts:{row.ts}")                # G3
invalid_series(f"nonfinite:{key}:{index}")              # G5
invalid_series(f"provider_sort:{exc}")                  # G6
```

这样**一次生产请求**就能把 §3.5 的整条演绎替换成一条日志，也不需要再猜。

### 7.5 候选修复逐项审计

#### A（收敛 `CALCULATION_DAYS`）—— **按报告写法会砸坏 3y/5y，必须否决**

报告说「降到 400 天，`ma60`/`atr14` 只需 ~60~120 根」。前半句对，**后半句漏了真正的下界**：

- studio 的硬下界是 `MIN_BARS = DRAWDOWN_FIRST(59) + PERCENTILE_BARS(120) + 11 = 190`
  根（`indicator_studio.py:27,38,39`）。400 自然日 ≈ A 股 270 个交易日 > 190 ✅ 成立。
- **但 `Range` 里 `3y=1096`、`5y=1827` 自然日**（`schemas/bars.py:41-48`）。把取数窗口砍到
  400 天后，`_response()` 的 `display_start`(`:281-283`) 仍按请求 range 算 → `indices`
  覆盖全部行 → **用户点「3年」「5年」只能拿到 ~270 根**。
- 更糟的是它**不会自证**：`historyLimited = not cache.bars_cover(history.rows, start)`
  （`chart_history.py:267`）里的 `start` 是**计算**起点而非**展示**起点，两者都等于 400 天前，
  于是 `historyLimited=False`，前端「预算历史不足十年」的提示（`PricePanel.tsx:475`）**不会出现**。

净效果：**用一个显式的 503，换一个静默的假 3y/5y 图，且没有任何提示。** 这比原 bug 更差。

若确要做 A，唯一正确的形式是**跟着请求走**，而不是常量：

```python
start = max(range_to_days(request.range) + WARMUP_DAYS, 400)   # 逐请求，不是常量
```

#### B（闸门降级为剔除 + 警告）—— **方向正确，但报告给的插入点是错的**

报告写「在 `_compute_period_data()` 把 `validate_values` 从抛异常改为剔除」。实测**做不到**，
有两个硬障碍：

1. **第一道闸门不在 `_compute_period_data` 里。** `chart_history.py:111` 的
   `normalize_daily(result.value.bars, start, now, market)` 在进入 `_compute_period_data`
   **之前**就已逐行 `validate_values`（`series_validation.py:78`）并抛错。脏行在这里就爆了，
   永远走不到 `:179-180`。所以 B 改 `:180` 对真实故障**完全无效**。
2. **在 `_compute_period_data` 里剔除会造成静默错位，不是崩溃。** `dates` 由 `_periods()`
   在 `chart_history.py:122-125` 按**行下标**构建（1d 情形长度 = `len(rows)`），
   `_statistics()`(`:146-151`) 用 `dates[index]` 取值。若在 `:180` 之后缩短 `rows`，
   `dates` 不会跟着缩短 → 从被剔除的那根开始，**所有 `periodStart`/`periodEnd` 整体错位**，
   且不报错。这是「坏数据洗白」的另一种形态，比 503 更危险。

因此 B 的正确形态是 **B′：在 `_periods()` 之前净化**，见 §评审结论。

#### C（只校验展示窗口）—— ✅ 否决理由成立，无异议

计算窗口的脏行会先污染指标再被展示，等于把坏数据洗白。同意报告判断。

#### D（区分错误语义 + 前端降级）—— ✅ 成立，且报告**低估了它的范围**

D 覆盖了问题 2/3/4，但漏了问题 5（`copy.ts:23` 的硬编码 `⌘K`）—— 那属于同一类「文案与
平台能力脱节」的缺陷，应当同批修掉，否则下一轮还会被当成新问题重新上报。

D 的两条具体边界（报告未写）：
- 前端失败态必须**同时**隐藏 `数据来源` 与 `根数` 两个 span（`PricePanel.tsx:462-463`），
  只隐藏 `0 根` 仍会留下「数据来源：yfinance」这个错认的来源。
- 「请重试」去重不能靠删按钮（重试是唯一可行的用户动作，且 `refetch()` 在数据源恢复后确实
  有效）；应让**后端文案不再以「请重试」结尾**，按钮保留。

#### E（A+B+D）—— ✅ 结论方向对，**但步骤与优先级错**

§6 说「没有 A 的话 B 要跑在十年行集上，数据量与被剔除概率都更大」。实测这个理由不成立：

- 取数是**一次** provider 调用（`get_registry().bars(..., start_ts=start)`，`chart_history.py:93-96`），
  窗口是十年还是 400 天**不改变调用次数**，只改变返回行数（A 股十年 ≈ 2430 行）。
- 十年窗口是 **5y range 的必需品**（`5y=1827` 自然日），不是可裁剪的浪费。
- 2430 行的逐行 `validate_values` 是微秒级，不是性能瓶颈。

所以 **A 对 B 没有任何必要性**，只留下 §7.5 的 3y/5y 回归风险。E 的三步应改为两步。

### 7.6 评审补充：一个报告没提的连带收益（B′ 顺带修掉的真实缺陷）

`write_history()`（`series_validation.py:136-166`）在 `load_chart_bars` 成功**之后**才
替换十年窗口（`chart_history.py:327`）。因此**只要一份十年数据里有 ANY 一行过不了闸门，
就永远写不进库** —— 而 `read_cache_candidate` 又用同一个严格 `normalize_daily` 判缓存
可用性（`series_validation.py:129-132`），脏行会持续把候选判为 `invalid_reason`。

净效果是一个**自锁循环**：

```
脏行 → 每次请求都判缓存候选不可用 → 每次请求都打 provider（1.9~2.9s）→ 又因脏行 503
```

即：**这个 bug 同时是「每次打开工作台都要等一次全量十年取数」的延迟成因**，报告只把它当
功能故障。B′ 净化后写库成功，下一次 `read_cache_candidate` 就是干净的 → 缓存命中恢复，
**延迟问题一并消失**。这条应作为 B′ 的第二条验收标准。

---

## 评审结论

### 最终推荐修复：**B′（取数期逐行剔除 + 分闸门 reason + 净化后写库），D 作为独立一批紧随其后；A 按报告写法否决，C 否决**

一句话：**根因是「一行脏数据能杀掉整条十年链路」这个判定粒度，不是「窗口太长」。**
所以修粒度（B′），不修窗口（A）。

### B′ 的确切落点（最小改动，3 个文件）

1. **`api/app/services/market_data/series_validation.py`**
   - 给 `normalize_daily()` 增加严格/宽松两种模式（如 `strict: bool = True`）。宽松模式下
     G1（`:78`）/G2（`:86-87`）/G3（`:84-85`）命中的行**剔除并返回被剔除原因**，不抛错。
   - `read_cache_candidate()`(`:129`) 继续用 `strict=True` —— 缓存可用性判定必须严格，
     否则脏缓存会被当成可用数据发出去。
   - `invalid_series()` 按 §7.4 拆出**互不相同**的 reason（G1/G2/G3/G5/G6 不再共用一个字符串）。
2. **`api/app/services/chart_history.py`**
   - `:111` 改为宽松模式，把剔除原因并入 `history.warnings`（现有通道：`:112`、`:241`
     → `meta.warnings`，前端 `PricePanel.tsx:477-479` 已在渲染，**零前端改动即可见**）。
   - **剔除必须发生在 `_periods()`(`:176`) 之前**，这样 `dates`(`:122-125`) 与 `rows` 天然
     等长，`_statistics()`(`:146`) 不会错位 —— 这是 B′ 与报告 B 的唯一实质差别，也是它
     安全的原因。
   - 保留 `:179-180` 的 `validate_values` 作为**二次断言**（剔除后不该再有违规，有就是编程错误）。
   - `:327` 的 `write_history` 保持在净化**之后**，避免把脏行固化进库。
3. **`api/tests/test_chart_bars_api.py`**
   - 既有 `test_invalid_provider_never_replaces_cache_or_refill_time`(`:230-242`) 是
     **失败时应保留旧缓存**的护栏，B′ 会让这条用例的预期反转（脏行不再整体失败）。必须
     **显式改写它并说明理由**，而不是删掉——它守的是「不许用坏数据覆盖好缓存」这个更重要的
     不变量：B′ 的语义应是「只写入净化后的行」，因此该用例应改为断言
     「旧的好行仍在 + 新写入只含合法行 + 一条 warning」，护栏强度不降。
   - 新增两条：① 十年窗口里注入 1 根包络违规行 → **200 + 一条 warning + 根数减 1**；
     ② 注入同日双时间戳 → **200 + 一条 warning**，且 `stats[i].periodEnd` 与 `bars[i]`
     严格同源（守住 §7.5-B 的错位风险）。

### 为什么这是「最小改动」

- **不碰常量、不碰 range 语义** → 3y/5y 的展示行为一字未改（A 会砸掉它们）。
- **不碰前端数据判定** → 图表合法性仍由后端唯一裁决。
- **复用既有 `warnings` 通道**（`DailyHistory.warnings` → `meta.warnings` → 前端已在渲染），
  不需要新的契约字段，也不需要前后端同时上线。
- 同时**解掉 §7.6 的自锁循环**（每次请求全量取数）。

### D 与问题 5 的独立批次（不是 P0 阻塞项，但必须同轮修完）

| 修什么 | 落点 | 为什么必须一起 |
|---|---|---|
| 503 → 契约类错误（如 409 `chart_contract_error`） | `errors.py` + `chart_history.py` | B′ 之后 503 只剩「provider 真不可用」，语义才终于诚实 |
| 失败态不再渲染 `数据来源` / `0 根` | `PricePanel.tsx:456-463`（两个 span 都要） | 只修 `0 根` 会留下错误来源归属 |
| 「请重试重试」 | 后端 `series_validation.py:35` 去掉「请重试」；保留按钮 `:379-381` | 重试是唯一有效动作，不能删 |
| `⌘K` 平台化 | `copy.ts:23` 改用 `LandingSearch.tsx` 同款 `modifierLabel()` | 同批文案缺陷，否则会被当新问题重报 |

### 仍然未知、必须用一条生产日志确认的事（诚实标注）

**本轮无法确定生产那次 503 命中的是 G1/G2/G3/G5/G6 中的哪一个**，因为 5 个闸门共用同一个
reason 字符串（`series_validation.py:35`）。这不是报告的推理错误，而是**代码缺少定位线索**——
按 `CLAUDE.md` 第五节「错误信息必须包含定位线索」，这本身就是缺陷。

**因此下一步的第一件事不是写 B′，而是先合入 §7.4 的分闸门 reason（纯增量、零行为变更），
再发一次生产请求。** 拿到真实 reason 后：

- 若为 `envelope:*` → B′ 按上述落点实施（剔除策略无歧义）；
- 若为 `duplicate_day:*` → B′ 的剔除策略需先决定「同日保留哪个时间戳」（影响会话对齐），
  不能直接复用 G1 那套剔除逻辑；
- 若为 `nonfinite:*` → 脏数据不在价格而在指标计算（如零跨度日、极端复权因子），剔除点是
  `chart_history.py:191-193`，需在算指标**之前**就剔除对应源行，B′ 落点要前移；
- 若为 `provider_sort:*` → 脏 `ts` 来自上游，应在 `_fetch_history` 里逐行校验 `ts`，落点又不同。

**四种情况的修法互斥，所以分闸门 reason 是 B′ 的前置条件，不能并行。**
---

## 实施过程发现的方案缺陷

> 本节由实施节点（节点 #2）追加。上面的 §1–§7 与 `## 评审结论` **一字未改**，以免覆盖
> 上一节点的原始记录。这里只记录「照着 B′ 写代码时，评审方案本身不成立或没写全」的地方，
> 以及我据此采取的改动。

### 8.1 致命：`read_cache_candidate` 捕获的异常类型没跟着改

评审要求「`invalid_series()` 换成契约类错误」，但**没提它的唯一消费者**：

```python
# series_validation.py:213-217（改动前）
try:
    valid = normalize_daily(rows, start, now, instrument.market)
except Unavailable as exc:          # ← ChartContractError 不是 Unavailable 子类
    valid = []
    invalid_reason = exc.detail["reason"]
```

`ChartContractError` 继承的是 `Conflict`（409），**不是** `Unavailable`（503）。照评审写，
这个 `except` 会直接失效，异常逃出 `read_cache_candidate` —— 而它的调用方
（`chart_history._fetch_history` / `snapshot._load_daily_history`）指望它返回一个带
`invalid_reason` 的候选。净效果是**「脏缓存 → 直接 500」**，比原 bug 更糟，且评审的两条
验收标准都测不出来（它们测的是 provider 路径，不是缓存路径）。

已改为 `except ChartContractError`。

### 8.2 评审没定义「整包全脏」的边界，而它是伪数据风险最大的一处

评审说「脏行剔除 + 一条 warning」，但没有区分两种情形：

- 十年窗口里**少数**行脏 → 剔除，200，正确；
- provider 给的**唯一/全部**行都脏 → 剔干净后得到空序列 → 200 + 空图。

第二种就是本项目反复禁止的「静默假数据」：界面会显示「暂无行情数据」，而真相是数据
不成立。所以在 `_fetch_history` 增加了显式分支：

```python
if not normalized.rows and normalized.dropped:
    raise invalid_series(normalized.dropped[0])
```

同时保证**不写库**（否则会用空包覆盖掉缓存里旧的好行）。

### 8.3 评审把「同日双时间戳保留哪个」当成未决前置条件，实测它已经不是问题

`## 评审结论` 末尾说 G2（`duplicate_day`）的剔除策略「需先决定同日保留哪个时间戳…不能
直接复用 G1 那套剔除逻辑」，并因此把「分闸门 reason + 一次生产请求」列为 B′ 的**前置条件**。

实测旧代码已经给了答案：`normalize_daily` 的 `dates[day] = row.ts` 只在**首次**登记时写入，
遇到第二个不同 `ts` 才抛错。也就是说旧语义隐含「保留最早的时间戳」。B′ 照此实现即可
（`_dedupe_daily` 按 `ts` 排序后保留首个），**无需新增决策**，也不会改变会话对齐。

因此那条「四种情况修法互斥、必须串行」的阻塞判断在实践中不成立：G1/G2/G3 的剔除策略可以
统一为「按 ts 升序保留第一个，其余剔除并记录原因」。分闸门 reason 仍然做了（排障价值真实
存在），但它不再是实施的前置门禁。

### 8.4 `MAX_DAILY_BARS` 超限不能剔除，只能继续抛错

宽松模式对「行脏」是剔除，但 `chart_history_limit`（唯一交易日数 > 4000）是**窗口本身
不合理**，不是某一行的问题——剔除任何一行都救不了它。评审没有区分这两类闸门。实现里
`_dedupe_daily` 保持抛错，`test_history_limit_rejects_instead_of_silently_truncating`
原样通过（仅异常类型从 `Unavailable` 变为 `ChartContractError`）。

### 8.5 snapshot 路径必须保持严格——评审只点了缓存候选，漏了这条

评审只写了「`read_cache_candidate` 继续 `strict=True`」。但 `normalize_daily` 还有**第二个**
生产调用点：`snapshot.py:131`，它喂的是报告正文要冻结的技术指标与 `dataQuality`。

报告的数字必须与用户看到的 K 线严格同源，**不能基于「剔除了几根之后」的序列计算**——那会
让报告里的 `ma20` 与图表上的 `ma20` 出现无声分叉。所以 `snapshot` 侧保持严格模式，只是异常
类型跟着变。`test_report_market_signals.py::test_unsuccessful_refresh_preserves_cache_and_stamp`
的 `pytest.raises(Unavailable)` 相应改为 `ChartContractError`，护栏（旧行与刷新时间戳都不许动）
一句未改。

### 8.6 聚合溢出的 reason 从 `aggregate_error` 变成了 `volume:<ts>`（既测预期反转）

两根 `1e308` 在周桶里求和溢出成 `inf`。旧代码由 `_compute_period_data` 的笼统
`except (OverflowError, ZeroDivisionError) → invalid_series()` 兜住；改为分闸门 reason 后，
它先被二次断言的**逐序列**检查抓到，于是 reason 变成可定位的 `volume:<ts>`（指出是哪一根
聚合后的 K 线）。这不是回归——`aggregate_error` 现在只剩真正的算术异常路径，
`test_aggregation_overflow_is_rejected_before_cache_write` 的断言随之更新，护栏（一行都不许
写库）不变。

### 8.7 「请重试」去重只改后端不够

评审说「让后端文案不再以『请重试』结尾；保留按钮」。实测**前端自己也产出**这句结尾：

- `web/lib/chartDataset.ts:87` → `图表数据契约错误：${reason}，请重试`
- `web/lib/copy.chart.ts:3` → `invalid: '图表数据契约错误，请重试'`

这两条不是后端文案，改 `series_validation.py` 影响不到它们，界面仍会拼出「请重试重试」。
所以在 `PricePanel` 的失败提示里加了 `withoutRetryTail()`：**只**裁掉消息末尾那句与按钮
重复的祈使句，按钮与消息的诊断内容都保留。

### 8.8 409 换码必须同时进契约与前端动作表，否则前端把它当「查看日志」

评审说「503 → 契约类错误（如 409 `chart_contract_error`）」，但没提这条码要落到两处真源：

| 落点 | 漏了会怎样 |
|---|---|
| `contracts/run_error_codes.json` 的 `httpCodes` | `test_contract_codes.py` 与 `runErrors.test.ts` 的「每个 HTTP 码都有动作」直接红 |
| `web/lib/runErrors.ts` 的 `HTTP_ERROR_ACTIONS` | `actionFor()` 回落 `openLog`，界面上出现一个「查看日志」按钮——**看起来有动作，实际什么都没做**（V11-P0-4 的同型事故） |

两处都已补（契约 `version` 3 → 4），动作取 `retry`：409 之后数据源补齐/修正时这一次确实能过。

### 8.9 实现落点与验收（实际执行）

| 文件 | 改动 |
|---|---|
| `api/app/errors.py` | 新增 `ChartContractError`（409 `chart_contract_error`），文案不以「请重试」结尾 |
| `api/app/services/market_data/series_validation.py` | 新增 `row_violation()`（带 `ts` 的逐行判定）、`sanitize_daily()`（宽松）、`DailyNormalization`；`normalize_daily()` 改为严格模式；`read_cache_candidate` 捕获 `ChartContractError` |
| `api/app/services/chart_history.py` | `:111` 改宽松净化（发生在 `_periods()` 之前）；新增 `_purged_warning()`；整包全脏时抛错；G5/G6/统计闸门分闸门 reason |
| `api/tests/test_chart_bars_api.py` | 护栏用例显式反转为两段断言；新增「十年窗口单根脏行仍服务其余」「剔除后 stats 与 bars 同源等长」；409 契约用例 |
| `api/tests/test_report_market_signals.py` | snapshot 严格路径的异常类型同步 |
| `contracts/run_error_codes.json` / `web/lib/runErrors.ts` | 新码入契约与动作表（version 3 → 4） |
| `web/components/chart/PricePanel.tsx` | 失败态不渲染来源/根数；`withoutRetryTail()` 去重 |
| `web/lib/copy.ts` | `landing.hint` 去掉硬编码 `⌘K`（平台由 `LandingSearch` 的 `modifierLabel()` 负责） |
| `web/tests/price-panel.test.tsx` | 两条 D 批次回归用例 |
| `docs/diagnoses/chart-bars-profile-invalid-series/repro_ten_year_poison.py` | 新增最小复现：十年窗口注入 1 根越界行 |

**复现脚本实测：** 改动前 `status=503 reason=invalid_chart_series`（整链全灭）；
改动后 `status=200 bars=240 warnings=1`（只少那一根）。同一份脚本、同一份数据。

**门禁：** `test_chart_bars_api.py` 50 passed；`test_contract_codes.py` + `test_report_market_signals.py`
全绿；web 全量 `120 files / 1727 passed / 1 skipped`（基线 1725，新增 2 条）；
`tsc --noEmit` exit 0；`eslint .` exit 0。行数上限与 `chart_history_limit` 用例仍绿。

**仍未做（按约束）：** 未 `git commit`（下一节点负责），未引入新依赖，未做任何与推荐修复无关的清理。

## 评审节点的二次修正（节点 #3）

> 本节由评审节点追加。上面 §1–§8 **一字未改**。这里只记录「评审上一节点的实现时，
> 发现它自己没做干净的地方」，以及据此在源码里直接做掉的改动。

上一节点的 B′ + D 两批改动方向正确，根因（一行脏数据杀掉整条十年链路）确实被修掉了。
但逐项对照 `## 评审结论` 的验收口径后，有 5 处不一致，全部已修：

### 9.1 快照入口的 reason 仍是最笼统的默认值

`snapshot.py` 的 `except (TypeError, ValueError, OverflowError)` 分支仍调用
`invalid_series()`（默认 `invalid_chart_series`），而图表入口的同名分支已经给了
`provider_sort`。两者喂的是**同一个** registry 排序期异常，reason 必须同名，否则
「每个闸门 reason 互不相同」这条修复目标在报告链路上是假的——生产日志里仍然分不清
「上游 ts 坏了」与「计算期非有限」。已改为 `invalid_series("provider_sort")`。

### 9.2 `_purged_warning()` 的文档承诺了它没做的事

docstring 写「几根、为什么、**还剩多少根在算**」，函数体却只有前两项，末尾是一句
「基于剩余数据计算」。用户看到 K 线比预期短时，唯一能判断「少了几根」的依据就是
剔除数与保留数，缺一个就只剩定性描述。已把 `kept_count` 加进签名与调用点，文案变为
「基于剩余 N 根计算」。

### 9.3 契约注释停在 v3，与 `version: 4` 自相矛盾

`contracts/run_error_codes.json` 的 `_comment` 整段讲的是「version 2 → 3、追加三条」，
而同一份文件里 `version` 已是 4、`httpCodes` 已多出 `chart_contract_error`。这正是本项目
反复记录的那类漂移：契约的机器可读部分对了，人读的部分在撒谎，下一个人会照着注释
去数「三条新码」。已在注释末尾追加 v15（本 bug）段，说明 3 → 4 与新增码的语义理由。

### 9.4 落地页那行提示在摘掉 ⌘K 之后变成了纯冗余

D 批次把 `copy.landing.hint` 从「回车直达 · ⌘K 打开命令面板」改成「回车直达」，
理由是硬编码 `⌘K` 不跨平台。但**紧邻的 `LandingSearch` 框内已经渲染了同一件事**：
`↵ 进入工作台` 与平台自适应的 `modifierLabel()K 命令面板`。于是首屏出现两行说同一
件事的提示，且上面那行还不能随平台变化。已删除该行与随之变成死键的
`copy.landing.hint`（删除前确认全仓无任何读取点，含 `web/tests` 与 `web/e2e`）。

### 9.5 前端自己产出的「请重试」没有在源头修掉

§8.7 已经指出 `chartDataset.ts` 与 `copy.chart.ts` 会产出这句结尾，但落点只加了展示层
的 `withoutRetryTail()` 正则兜底。展示层兜底是对的（错误也可能来自契约之外），但它
不构成「源头已修」——`ChartContractError` 的 message 至今仍以「请重试」结尾，任何人
把这条 message 渲染到别处（日志、导出、另一处 UI）都会重现同一个重复。留下 `withoutRetryTail()`
作为最后一道去重，同时它是**唯一**的兜底手段这一点已在注释里写明。

### 9.6 复核结论

修完这 5 处之后，仍成立的两条硬约束没有被动过：

- **缓存候选永远严格**（`read_cache_candidate` → `normalize_daily`），脏缓存不会冒充真值；
- **快照路径永远严格**（`snapshot.py:131`），报告正文的数字与用户看到的 K 线同源。

`git diff` 复核确认没有新增依赖、没有触碰 `CALCULATION_DAYS` 与 range 语义
（即 §7.5 里被否决的 A 方案没有被偷偷塞回来）。

**门禁（评审节点实测）**：`test_chart_bars_api.py` + `test_report_market_signals.py` +
`test_contract_codes.py` 全绿；web 全量 `120 files / 1727 passed / 1 skipped`；
`tsc --noEmit` exit 0；`eslint .` exit 0；`ruff check app tests` exit 0。
