# 复权口径控件与生效值不一致 / 行情降级把供应商原文直接抛给用户

> 诊断节点（不含修复代码）。两个 bug 都在同一条链路上：**行情降级时，「请求口径」与「生效口径」
> 的分离没有被界面表达出来**（问题 1），而**降级的原因又以内部字段字面量直出**（问题 2）。
> 证据以 2026-12-09 生产实测与仓库源码行号为准；标注「推断」的条目明确说明未实测。

---

## 1. 问题描述

### 问题 1：分段控件说「前复权」，实际口径是 `auto`

打开 <https://aragontrading.online/600519.SH>：

- 复权分段控件中 `前复权` 的 `aria-pressed="true"`，`不复权` / `后复权` 为 `false`；
- 同一页页脚写 `请求qfq / 实际auto`。

三点问题：

1. 用户点的是「前复权」，系统给的却是 `auto`（由数据源自己决定）。界面只有一行灰色小字写
   `请求qfq / 实际auto`，既没有解释 `auto` 是什么，也没有提示「图上的价格不是前复权价」。
2. 复权口径直接决定收益率与回撤。控件宣称的口径与实际不符，读者会按前复权理解、实际拿到
   自动口径的数字。
3. 该行文案是内部协议字段（`qfq` / `auto` / `none`）直出，不是用户语言。

### 问题 2：降级时把 akshare 供应商名、中文原始报错、「当前 IP 被临时限流」直接显示给用户

在 K 线加载完成后点「不复权」，页脚出现：

```
数据来源：yfinance / 242 根 / 2026-12-07 / 请求none / 实际none /
akshare: network akshare: 东方财富 push2 行情服务器断开了连接，通常是短时间内请求过多，
当前 IP 被临时限流。首…
```

五点问题：

1. 内部数据供应商标识（`akshare`、`东方财富 push2`）直接出现在产品界面上。
2. 错误信息中途被截断（结尾 `首…`），用户读不到完整原因。
3. `当前 IP 被临时限流` 会诱导用户认为「我被封了」，而实际是全站出口 IP 的上游限流。
4. 同一行同时写 `数据来源：yfinance`（成功源）与 `akshare … 断开连接`（失败源），
   用户无法判断图上的数据到底来自哪个源。
5. 状态行是唯一反馈：没有「重试」按钮，也没有把「数据暂时不可用/可能过期」关联到报告里的数字。

---

## 2. 复现步骤

### 2.1 生产复现——问题 1（无需登录，30 秒）

```bash
curl -s "https://aragontrading.online/api/v1/instruments/CN:600519.SH/bars?profile=chart&range=1y&adjust=qfq&timeframe=1d"
```

关注响应里的三个字段（2026-12-09 实测值）：

| 字段 | 实测值 | 含义 |
|---|---|---|
| `meta.adjust` | `"qfq"` | 我们**请求**的口径（原样回显，前端契约要求如此） |
| `chart.effectiveAdjust` | `"auto"` | 实际**生效**的口径 |
| `meta.source` | `"yfinance"` | 决定 `auto` 的来源 |

⇒ 请求 `qfq`、生效 `auto`，与界面截图完全一致。

Python 一行版（Windows 上 `curl` 可能不存在）：

```bash
python -c "import urllib.request,json;d=json.load(urllib.request.urlopen('https://aragontrading.online/api/v1/instruments/CN:600519.SH/bars?profile=chart&range=1y&adjust=qfq&timeframe=1d',timeout=25));print(d['meta']['source'],d['meta']['adjust'],d['chart']['effectiveAdjust'])"
# 实测输出：yfinance qfq auto
```

### 2.2 生产复现——问题 2

```bash
python -c "import urllib.request,json,sys;sys.stdout.reconfigure(encoding='utf-8');d=json.load(urllib.request.urlopen('https://aragontrading.online/api/v1/instruments/CN:600519.SH/bars?profile=chart&range=1y&adjust=none&timeframe=1d&force=true',timeout=90));print(d['meta']['source'],d['meta']['reasonCode']);[print(i,len(w),w) for i,w in enumerate(d['meta']['warnings'])]"
```

2026-12-09 实测输出（`force=true` 才会真正重走 provider 链）：

```
yfinance provider_fallback
0 134 akshare: network akshare: 东方财富 push2 行情服务器断开了连接，通常是短时间内请求过多，
      当前 IP 被临时限流。首次限流一般约 5 分钟后恢复，反复触发后可能需要 40 分钟以上；
      等待期间不要重复调用东方财富的行情接口，否则会延长限流。
1  56 已剔除 1 根不符合契约的日线（envelope:1546790400），图表与指标基于剩余 2425 根计算。
```

- `warnings[0]` 就是页脚那行原文：**供应商名出现两次**（`akshare: … akshare: …`）、
  含 `东方财富 push2`、含 `IP 被临时限流`。
- `meta.source == "yfinance"` 与 `warnings[0]` 里的 `akshare` 同时出现 ⇒ 问题 2 的第 4 条。

> 注：不带 `force=true` 时，命中缓存会直接返回，`warnings` 为空。必须加 `force=true` 复现。

### 2.3 本地离线复现（不依赖网络，推荐给修复者做回归基准）

仓库内已附最小复现脚本：

```bash
python docs/diagnoses/adjust-mode-mismatch-and-supplier-error-leak/repro_adjust_controls.py
```

它做两件事，都不联网：

1. 断言 `effective_adjust(source, requested)` 的全矩阵（问题 1 的唯一判定点）；
2. 用真实的 `ProviderRegistry._try_chain` 跑一条假 provider，打印出
   `f"{name}: {exc.kind.value} {str(exc)[:120]}"` 拼出来的那行原文（问题 2 的文案生成点）。

### 2.4 界面复现

1. 打开 <https://aragontrading.online/600519.SH>，等 K 线加载完成；
2. DevTools 读分段控件：`前复权` → `aria-pressed="true"`；
3. 读 `.chart-footer` 文本：`请求qfq / 实际auto`（无任何解释）；
4. 点「不复权」→ 页脚变成 `请求none / 实际none`，并追加 `akshare: network akshare: 东方财富 push2 …`。

---

## 3. 根因分析

### 3.1 问题 1：契约层故意把「请求口径」与「生效口径」分开，但界面只有一套词汇

#### (a) 生效口径的唯一判定点：`effective_adjust()`

`api/app/services/market_data/series_validation.py:256-262`

```python
def effective_adjust(source: str, requested: str) -> str:
    """根据请求口径与实际来源返回复权标签。"""
    if source == "synthetic":
        return "synthetic"
    if source == "yfinance" and requested != "none":
        return "auto"
    return requested
```

实测全矩阵（`repro_adjust_controls.py` 会打印同一张表）：

| source | requested | effective | 说明 |
|---|---|---|---|
| akshare | qfq | **qfq** | 东方财富自己算前复权，口径可信 |
| akshare | hfq | hfq | 同上 |
| yfinance | qfq | **auto** | ← 用户报的那一格 |
| yfinance | hfq | **auto** | 已有专门提示（但只覆盖 hfq） |
| yfinance | none | none | 不复权不涉及调整 |
| synthetic | 任意 | synthetic | 合成数据，另有徽标 |

`auto` 的来源在 `api/app/services/market_data/yfinance_provider.py:122`：

```python
frame = yf.Ticker(to_yahoo_symbol(symbol)).history(start=start, interval="1d", auto_adjust=adjust != "none")
```

yfinance 的 `auto_adjust=True` 是把**拆分与分红**一起回填到历史价，它既不是 A 股口径的
「前复权」（以最新价为基准向前等比缩放），也不是「后复权」。所以我们**无法把它冒充成 qfq**——
`effective_adjust` 返回 `auto` 是**正确的**，契约在这一点上没有 bug。bug 在界面。

#### (b) 契约把两个值分别放在两个字段，且都有测试守着

- `api/app/services/chart_history.py:264`：`BarsMeta.adjust = request.adjust`（**请求值**）
- `api/app/services/chart_history.py:295`：`ChartDetailsOut.effectiveAdjust = effective_adjust(history.source, request.adjust)`
- `web/lib/chartDataset.ts:140`：`requireCondition(response.meta?.adjust === expected.adjust, '周期或复权与请求不一致')`

也就是说 `meta.adjust` 必须等于请求值，而真实口径只存在于 `chart.effectiveAdjust`。
后端分工是清楚的；**问题在于前端把它当成一个可以「选中」的状态来呈现**。

#### (c) 分段控件只认识三个值，`auto` 根本不在选项里

`web/components/chart/ChartToolbar.tsx:46-50`

```ts
const ADJUSTS = [
  { value: 'qfq', label: '前复权' },
  { value: 'none', label: '不复权' },
  { value: 'hfq', label: '后复权' },
] as const;
```

`web/lib/types.ts:232`：`export type ChartAdjust = 'qfq' | 'none' | 'hfq';`
（而 `web/lib/types.ts:204` 的 `effectiveAdjust` 是 `'none' | 'qfq' | 'hfq' | 'auto' | 'synthetic'`）

两套类型不同、控件只实现前者。`aria-pressed` 由请求值决定：

`web/components/ui/Tabs.tsx:93,98`

```ts
const active = option.value === value;   // value 就是 view.adjust（请求值）
...
aria-pressed={active}
```

⇒ **控件是「请求控件」，却被渲染成「状态控件」**。用户读 `aria-pressed="true"` 完全合理地
理解为「现在图上是前复权」。这就是问题 1 的机制：不是前端算错了值，而是界面把
一个**意图**画成了**事实**。

#### (d) 解释文案只覆盖 `hfq`，`qfq→auto` 一格留空

`web/components/chart/PricePanel.tsx:493-494`

```tsx
{dataset?.chart.effectiveAdjust === 'auto' && view.adjust === 'hfq'
  ? <span>请求后复权；数据源返回自动复权，非可验证后复权</span> : null}
```

条件里写死了 `view.adjust === 'hfq'`。于是：

| 场景 | 是否有解释 |
|---|---|
| 请求 hfq，生效 auto | 有 |
| **请求 qfq，生效 auto** | **没有** ← 用户报的就是这一格 |
| 请求 hfq，生效 synthetic | 没有 |

顺带一个死文案：`web/lib/copy.chart.ts:17` 定义了
`hfqAuto: '请求后复权；数据源返回自动复权，非可验证后复权'`，但全仓没有任何引用
（`grep -rn "hfqAuto" web` 仅命中定义行）——`PricePanel.tsx:494` 又把这个字符串**字面量重写了一遍**。
说明这块文案曾经想过收敛到 copy 表，做了一半。

#### (e) 同一句协议字面量还被抄到了另外两个出口

`web/components/chart/PricePanel.tsx:258-260`（PNG 水印副标题）：

```ts
+ `请求${view.adjust}/实际${dataset.chart.effectiveAdjust} · `
```

`web/lib/chartExport.ts:40-41`（CSV 元数据列）：

```ts
requestedAdjust: meta.adjust,
effectiveAdjust: chart.effectiveAdjust,
```

CSV 里保留协议字面量是**对的**（导出的机器可读产物就该用协议值）；PNG 水印是**给人看的**，
再抄一遍就是同一个缺陷的第二、第三个出口。

#### (f) 为什么测试没挡住

- `web/tests/e2e/chart.spec.ts:595` 把 `effectiveAdjust` 强行改成 `'auto'`，但只在
  `:603-604` 点「后复权」后断言 `/非可验证后复权/`。**`qfq → auto` 这一格从来没有断言。**
- `web/tests/price-panel.test.tsx:89` 的夹具里 `meta.adjust === 'qfq'` 而
  `chart.effectiveAdjust === 'synthetic'`——不一致其实已经存在于夹具中，
  但没有任何用例断言页脚那行文本，所以这个不一致一直是「合法」的。

### 3.2 问题 2：`warnings` 通道既承载「机器诊断」又承载「给人看的话」，文案在唯一的拼接点成文

#### (a) 最脏的拼接点：`registry.py:114`

> **评审更正 C1（见 §8.2）**：本节标题原写「唯一的拼接点」，复核后**不成立**。
> 除 `registry.py` 内 6 处（`:97/:104/:110/:114/:122/:126`）之外，`api/app` 还有
> 5 处直接产出点：`routers/instruments.py:169`、`routers/instruments.py:191`、
> `services/chart_history.py:109`、`:122`、`:247`。实测页面上的 `warnings[1]`
> （`已剔除 1 根…`）来自 `chart_history.py:122` 的 `_purged_warning()`，**根本不经过本行**。
> 这一点直接决定候选方案 D 的落点，务必连同 §8.2 一起读。

`api/app/services/market_data/registry.py:113-114`

```python
except ProviderError as exc:
    warnings.append(f"{name}: {exc.kind.value} {str(exc)[:120]}")
```

这一行同时做了四件不该在产品界面出现的事：

1. 拼进 `{name}`（provider id，如 `akshare`）；
2. 拼进 `{exc.kind.value}`（错误分类枚举，如 `network`）；
3. 拼进 `str(exc)[:120]`——**上游原始异常的前 120 字符**；
4. `[:120]` 是裸切片，**不加省略号**，句子在任意位置被切断。

#### (b) 供应商名出现两次，是因为 `ProviderError` 自己已经加过一次前缀

`api/app/services/market_data/base.py:24-28`

```python
class ProviderError(Exception):
    def __init__(self, kind, message, *, provider: str = "") -> None:
        self.kind = kind
        self.provider = provider
        super().__init__(f"{provider}: {message}" if provider else message)
```

`akshare_provider.py:322` 抛 `ProviderError(..., provider=self.name)` ⇒ `str(exc)` 已经是
`"akshare: 东方财富 push2 …"`；`registry.py:114` 再前置一次 `"{name}: "` ⇒

```
akshare: network akshare: 东方财富 push2 行情服务器断开了连接…
└─ 前缀① ─┘ └─ kind ─┘ └──── str(exc)（自带 provider 前缀②）────┘
```

这与生产实测 `warnings[0]` 的 134 字符逐字吻合（`repro_adjust_controls.py` 会重放这一行）。

#### (c) 截断：一层可实测、一层是 CSS 裁剪

- **可实测的截断**：`str(exc)[:120]`。实测本次原始消息 `str(exc)` 长 117 字符，
  侥幸没被切；但上游消息长度随文案变动（push2 的限流提示本身就是可变长句），
  一旦超过 120 就是**无标记的句中截断**。审计快照里末尾的 `首…` 与该行为一致。
- **视觉裁剪**：`web/app/globals.css:636-640`

  ```css
  .chart-footer { ... font-size: 9px; max-height: 110px; overflow: auto; }
  ```

  页脚有 110px 高度上限，超出的部分要滚动才能看到。用户实测截图正是「句子被吃掉一半」。

> 证据等级说明：`[:120]` 的无标记截断**已由代码与实测长度确认**；快照中那个 `…` 字符
> **不是后端产生的**（后端全链路没有省略号），它来自采集/视觉裁剪。今天无法复现出
> 恰好停在「首」字的那一版，因为上游文案长度是可变的——所以这一条按「机制已确认、
> 具体断点未复现」记录，不作为唯一根因依据。

#### (d) 「当前 IP 被临时限流」是上游原话，被原样搬运

那句话来自 akshare 内部 `Push2RateLimitError` 的 message，在
`akshare_provider.py:322` 被 `str(exc)` 捕获后，经 `registry.py:114` 原样拼进 `warnings`。
没有任何一层做「用户语言化」：`services/news/sanitize.py` 只清洗新闻，
`series_validation` 只做行情数值校验，**`warnings` 通道全程没有读者意识**。

#### (e) 「成功源」与「失败源」同排显示，是页脚结构造成的

`web/components/chart/PricePanel.tsx:479-499`

```tsx
<span>{copy.chart.dataSource}：{displayedSource ?? '—'}</span>   // 胜出的源：yfinance
...
{response?.meta.warnings.map((warning, i) => <span key={i}>{warning}</span>)}  // 落败的源：akshare
```

`warnings` 是**链上失败者**的诊断，`displayedSource` 是**胜者**。两者被无差别地并排渲染，
且 `warnings` 没有任何「这是失败源旁注」的视觉或语义标记（连 `role` 都没有区分）。
于是同一行读起来像「数据来自 yfinance，但数据来自 akshare 且坏了」。

#### (f) 没有重试按钮，是因为降级是「200 成功」

`web/components/chart/PricePanel.tsx:386-394`（`PanelNotices`）：

```tsx
{s.barsQuery.isError ? <div role="status" className="chart-notice"> … <button>重试</button> </div> : null}
```

重试按钮只挂在 `isError` 上。而 provider 降级时后端返回的是 **HTTP 200 +
`reasonCode: "provider_fallback"`**（实测确认），请求本身「成功」，所以
`isError === false`，按钮永远不出现。用户手上唯一能做的动作是记住「刷新行情」在工具栏里。

#### (g) 报告里的数字没有跟着降级走

`api/app/services/snapshot.py:113,122` 生成报告快照时**固定** `adjust="qfq"`，
走的是**另一次**独立的 provider 链；`api/app/services/quant/runtime.py:85` 更是硬编码：

```python
"lastBar": last, "adjust": "qfq", "source": quality.get("source"),
```

⇒ 图上是 `auto`，报告自称 `qfq`。问题 2 第 5 条「报告仍显示基于旧数据的结论」由此成立：
两个入口各自走链、各自降级，没有任何一处把它们的一致性拉平。

---

## 4. 影响面

| 面 | 受影响程度 | 具体表现 |
|---|---|---|
| K 线页脚（所有 CN 标的） | **高** | 只要落到 yfinance，`请求qfq / 实际auto` 无解释；降级时供应商原文直出 |
| 测量工具（`PricePanel` 内「测量」） | **高** | `calculateMeasurement` 用图上收盘价算收益率；口径是 auto 时数字按 auto 理解，用户以为是 qfq |
| CSV / PNG 导出 | 中 | CSV 字段名正确、值是协议字面量（可接受）；PNG 水印副标题照抄协议字面量（不可接受） |
| 左栏选中行（`SymbolRail`） | 中 | `item.adjust` 只支持 `qfq/none/hfq`（`copy.chart.adjustApplied`），`auto` 时不显示角标 ⇒ 静默按「前复权」理解 |
| 投研报告（`quant/runtime.py:85`） | **高** | 报告自称 `adjust: "qfq"`，与图上 `auto` 不一致；报告结论的数字基础未声明真实口径 |
| 新用户/首次访问 | 中 | `600519.SH` 是生产默认与审计入口标的，撞上 yfinance 回退的概率很高 |
| 排障 | 中 | `warnings` 截断 120 字符且无标记，运维也读不到完整原因；`reasonCode` 才是可靠信号，但界面不显示 |

---

## 5. 候选修复方案

### 问题 1（口径不一致）

| # | 方案 | 侵入性 | 风险 | 工作量 | 权衡 |
|---|---|---|---|---|---|
| **A** | **纯前端**：①`copy.chart.ts` 增 `adjustLabel`（`qfq/none/hfq/auto/synthetic` → 中文）；②页脚条件从 `view.adjust === 'hfq'` 放宽为 `effective !== requested && effective !== 'synthetic'`；③文案按「请求 X / 实际 Y」分档，`auto` 明确写「数据源自动复权（含分红送转），并非前复权价」；④给 `Segmented` 的 `aria-label` 改为「复权方式（请求）」，并在不一致时用 `aria-describedby` 指向解释；⑤PNG 水印改用同一 copy | **低**：只碰 3 个前端文件，后端零改动 | **低**：不改变任何数值；新增的 `Badge` 只在口径不一致时出现 | 0.5 天 | 没有消除「auto 不在选项里」的类型裂缝，但把「意图 vs 事实」讲清楚了；`ChartAdjust` 与 `effectiveAdjust` 两套类型仍然并存 |
| **B** | 前端 + 后端**新增判定字段**：`ChartDetails` 增 `adjustDegraded: bool` 与 `adjustNote: str`，由 `chart_history.py` 统一产出，前端只渲染 | 中：改 schema（后端真源）+ `web/lib/types.ts` 镜像 + 契约校验 + 夹具 | 中：`chartDataset.validateChartMetadata` 会多一条必填校验，所有既有夹具要补字段 | 1 天 | 与项目「后端 → 前端」不变量一致，前端不再自己推导语义；但为一个纯展示判定引入了契约变更 |
| **C** | 后端让 yfinance 真的交出 qfq/hfq（自己从 unadjusted 序列算），或干脆不给 yfinance 派 `adjust != none` 的活 | **高**：改 provider 语义 | **高**：自算前复权会与 akshare 出现第三个价；已有 `series_validation` 的十年窗口与 envelope 校验都要重新标定 | 3 天+ | 能根治「口径不可信」，但正是本项目历史上反复出问题的「两个价」接缝，收益/风险比差 |

### 问题 2（供应商原文泄漏）

| # | 方案 | 侵入性 | 风险 | 工作量 | 权衡 |
|---|---|---|---|---|---|
| **D** | **后端编译 + 结构化**：新增 `services/market_data/notice.py::compile_notices(issues, winning)`，把「provider id + kind + raw」编译成 **(用户语言, issue)** 二元组；`BarsMeta` 增 `providerIssues: list[ProviderIssueOut]`（`provider` / `kind` / `retryable` / `detail` 完整不截断）；`warnings` 只放人话 | 中：改 schema + registry + 前端页脚 | 中：新必填字段要同步 `web/lib/types.ts` 与全部夹具；`runErrors.ts` 那套「契约双约束」先例可照抄 | 1.5 天 | 根治：机器诊断进 `providerIssues`，人话进 `warnings`，原文不截断且可展开。代价是一次契约变更 |
| **E** | **纯前端过滤 + 折叠**：`copy.chart.ts` 增 `providerNotice` 表；页脚解析 `warnings` 的 `"{provider}: {kind}"` 前缀，渲染成一行人话（「主数据源暂时不可用，已自动改用备用源」），原文收进 `<details>技术详情</details>`，并在 `reasonCode === 'provider_fallback'` 时补「重试」 | **低**：只碰 `PricePanel.tsx` + `copy.chart.ts` | **低**：后端零改动；但「靠解析字符串猜 provider」是脆的，且前端要维护一份 provider 名单 | 0.5 天 | 界面立刻达标，但 `[:120]` 截断仍在后端生效（技术详情里也不完整），只是不再误导 |
| **F** | 在 `registry.py` 里**只改文案**：换成 `f"数据源 {name} 暂不可用"`，原文走 `logger` | **最低**：单行 | 中：丢掉 `retryable` 与分类信息，运维排障回到翻日志；`warnings` 语义被掏空 | 0.2 天 | 最小代价止血，但不解决「成功源/失败源同排」「无重试」「报告口径」三条 |

---

## 6. 推荐修复

### 问题 1：方案 A（纯前端，0.5 天）

理由：

1. **后端没错。** `effective_adjust` 返回 `auto` 是对现实的忠实描述——yfinance 的
   `auto_adjust=True` 确实既不是 A 股前复权也不是后复权。让后端去「修」只会得到第三种价，
   这正是 `base.py:111-118` 与 `docs/diagnoses/provider-chain-divergence` 反复警告的接缝。
2. **缺陷是「词汇」和「触发器」两处，都在前端。** 词汇缺失：`copy.chart.ts` 没有
   `auto` 的中文。触发器缺失：`PricePanel.tsx:493` 把条件写死成 `hfq`。两者合起来就是用户
   看到的那一格。改这两处不需要动契约。
3. **风险最低、可回退。** 不新增字段意味着不触碰 `chartDataset.ts` 的校验、不触碰
   7 个前端夹具、不触碰 e2e。回退只需还原一个 JSX 条件。
4. **同一份 copy 顺手消灭三处重复**（`PricePanel.tsx:259`、`:494`、`copy.chart.ts:17`），
   这本身就是 `CLAUDE.md`「文案集中管理」的要求。

必须同时做的三件小事（否则等于没修）：

- `aria-label` 改成「复权方式（请求）」并在不一致时挂 `aria-describedby`；否则屏幕阅读器
  仍会宣布「前复权，已选中」。
- 把 `auto` 做成**徽标**而不是灰字：口径不一致是「你看到的数字可能不是你要的」，
  与「缓存」「数据陈旧」同级，不该继续睡在 9px 灰字里。
- 补一条 e2e：`qfq → auto` 必须出现解释。今天 `chart.spec.ts:603` 只测了 `hfq`，
  这正是这个 bug 能上线的直接原因。

### 问题 2：方案 D（后端编译 + 结构化，1.5 天），界面部分吸收 E

理由：

1. **`warnings` 通道现在同时扮演两个角色**：给人看的提示、给运维看的诊断。角色不拆，
   文案永远会在某处泄漏内部标识——今天泄漏的是 `akshare`，明天是别的。`runErrors.ts`
   已经是本项目「错误码 → 用户动作」的成功先例（且由 `contracts/run_error_codes.json`
   双向约束），行情侧照抄同一套纪律成本最低。
2. **`[:120]` 必须消失，而不是变短。** 用户读不到完整原因这一点，靠前端折叠救不回来
   （字符串已经被切掉了）。完整原文要留在 `providerIssues[].detail` 里，
   界面用 `<details>技术详情</details>` 展开——这样「不想看的人不被干扰」与
   「想看的人能看全」同时成立。
3. **「成功源 / 失败源」必须在结构上分开。** 把落败方降级为 `providerIssues`
   （语义是「我们跳过了谁、为什么」），页脚第一行就只剩胜者，第 4 条困惑自然消失。
4. **`reasonCode === 'provider_fallback'` 时要给「重试」。** 降级是 200，`isError` 永远
   是 false，把重试挂在 `isError` 上的写法注定漏。挂到 `reasonCode` 上，
   与 `PanelNotices` 现有的 `isError` 分支并列。

配套（同一轮里做，否则问题 2 第 5 条仍然成立）：

- `api/app/services/quant/runtime.py:85` 的 `"adjust": "qfq"` 改为传入真实口径，
  并让 `snapshot.py:113/122` 与图表入口共享同一次取数的 `effective_adjust` 结果；
  报告至少要能说清「本报告基于数据源自动复权」，而不是无条件自称前复权。
- 回归测试：`api/tests/test_chart_bars_api.py` 增一条断言
  ——「`warnings` 里不出现 provider id 与上游原文，`providerIssues[0].detail` 里出现且完整」。

### 实施顺序建议

1. 先落问题 1 的方案 A（0.5 天，纯前端，可立即上线）；
2. 再落问题 2 的方案 D（1.5 天，含契约变更与夹具同步）；
3. 最后补报告口径一致性（`quant/runtime.py` + `snapshot.py`），因为它依赖 D 的结构化结果。

---

## 7. 证据清单

| # | 证据 | 位置 | 等级 |
|---|---|---|---|
| E1 | 请求 `adjust=qfq` 返回 `effectiveAdjust=auto`、`source=yfinance` | 生产接口实测 2026-12-09 | **实测** |
| E2 | 降级时 `warnings[0]` 134 字符，含 `akshare: network akshare:` 双前缀与 `push2` / `IP 被临时限流` | 生产接口实测（`force=true`） | **实测** |
| E3 | `effective_adjust` 的全矩阵（yfinance × qfq/hfq → auto） | `series_validation.py:256-262` + 本地执行 | **实测** |
| E4 | `aria-pressed` 由请求值决定 | `Tabs.tsx:93,98` | **代码** |
| E5 | 复权分段只有 3 个选项，`auto` 不在其中 | `ChartToolbar.tsx:46-50`、`types.ts:232` | **代码** |
| E6 | 解释文案被写死为 `view.adjust === 'hfq'` | `PricePanel.tsx:493-494` | **代码** |
| E7 | `hfqAuto` 文案定义后全仓零引用 | `copy.chart.ts:17`（`grep -rn hfqAuto web` 仅命中定义行） | **实测** |
| E8 | `warnings` 由 `f"{name}: {kind} {str(exc)[:120]}"` 拼成 | `registry.py:113-114` | **代码** |
| E9 | 供应商名重复来自 `ProviderError` 自带前缀 | `base.py:24-28` + `akshare_provider.py:322` | **代码** |
| E10 | 页脚 9px、110px 高度上限、`overflow: auto` 造成视觉裁剪 | `globals.css:636-640` | **代码** |
| E11 | 重试按钮只挂 `isError`，而降级是 200 | `PricePanel.tsx:386-394` + E2 的 `reasonCode=provider_fallback` | **代码 + 实测** |
| E12 | 报告快照固定 `qfq`，量化运行时硬编码 `"adjust": "qfq"` | `snapshot.py:113,122`、`quant/runtime.py:85` | **代码** |
| E13 | e2e 只覆盖 `hfq → auto`，未覆盖 `qfq → auto` | `chart.spec.ts:595,603-604` | **代码** |
| E14 | 单测夹具已存在 `meta.adjust='qfq'` vs `effectiveAdjust='synthetic'` 的不一致，但无页脚断言 | `price-panel.test.tsx:82,89` | **代码** |
| E15 | 审计快照末尾 `首…` 的确切断点 | 未复现（上游文案长度可变） | **推断（机制已确认）** |
| E16 | `warnings` 在 `api/app` 共 **11** 个产出点，`registry.py:114` 之外还有 5 处直接产出、`registry.py` 内共 6 处 append | `instruments.py:169,191`；`chart_history.py:109,122,247`；`registry.py:97,104,110,114,122,126` | **代码（评审新增）** |
| E17 | 原始异常在 **provider 边界**就已被截到 200 字符，`[:120]` 之前已经丢过一次内容 | `akshare_provider.py:322`、`yfinance_provider.py:124`（均 `str(exc)[:200]`） | **代码（评审新增）** |
| E18 | 报告的 `dataQuality.stale` 是**从 warnings 文本反推**的（匹配「陈旧」或 `stale`） | `snapshot.py:60-62`，下游 `run_manager.py:587` 读取 | **代码（评审新增）** |
| E19 | 既有测试**断言** warnings 里保留 provider 名与上游原文 | `test_chart_bars_api.py:586-598`、`test_report_market_signals.py:304`、`test_market_data.py:99` | **代码（评审新增）** |
| E20 | 图表响应**内部**还有 2 处硬编码 `qfq`，与用户请求无关 | `market_signals.py:161-162`、`indicator_studio.py:617-618`（`"requestedAdjust": "qfq"` + `effective_adjust(source,"qfq")`） | **代码（评审新增）** |
| E21 | 审计快照可见文本 **73** 字符，而完整 `warnings[0]` 是 **134** 字符 ⇒ 本次「截断」发生在**渲染层**，不在后端 | 本地逐字符计数 + `globals.css:636-640`（`font-size:9px; max-height:110px; overflow:auto`） | **实测（评审新增）** |
| E22 | 契约**禁止**后端用生效值回显 `meta.adjust` | `chartDataset.ts:139-140` + `test_chart_bars_api.py:477`（`test_volume_and_adjust_metadata_are_honest`） | **代码（评审新增）** |

---

## 8. 评审结论（Review Verdict）

### 8.1 一句话结论

原文对两个 bug 的**主根因判断成立**（问题 1 的缺陷在前端语义层、问题 2 的缺陷在 `warnings` 通道角色混用），
但 §7 之外的 5 处事实需要更正。其中 **C2、C3、C4 三处若不改，推荐的修复落地后 bug 依然存在或仍会复发**：

- **问题 1 → 采纳方案 A，但按 §8.5 收窄**（纯前端，3 个源文件 + 2 个测试文件）。
- **问题 2 → 采纳方案 D 的修正版 `D′`，不是原文的 D 原样**（落点从 `registry.py` 扩到 11 处产出点，
  并先给 `ProviderError` 增加未截断的 `detail`）。
- **报告口径一致性 → 必须扩到 4 处硬编码，不是 2 处。**
- **「错误信息被截断」这一症状 → 改判为 CSS 视口裁剪，`[:120]` 降级为潜在风险。**

### 8.2 对原文的更正（C1–C5）

| # | 原文说法 | 复核结论 | 对修复的影响 |
|---|---|---|---|
| **C1** | §3.2(a)「**唯一**的拼接点：`registry.py:114`」 | **不成立**。`warnings` 在 `api/app` 有 11 个产出点；实测页面的 `warnings[1]`（`已剔除 1 根…`）来自 `chart_history.py:122` 的 `_purged_warning()`，**完全不经过** `registry.py` | **阻断性**：D 若只改 `registry.py`，问题 2 的第 1、2 条症状会从另外 5 个口子继续泄漏 |
| **C2** | §6.2(2)「完整原文要留在 `providerIssues[].detail` 里」 | **做不到**。原文到 `registry.py` 之前，在 provider 边界已被 `str(exc)[:200]` 截过一次（E17）。`registry.py` 再切 120，`detail` 即使不再截断也只有 ≤200 字符 | **阻断性**：必须同时给 `ProviderError` 加 `detail` 字段并在 `akshare_provider.py:322` / `yfinance_provider.py:124` 传未截断原文，否则「完整原因」是假的。D 的工作量因此被低估 |
| **C3** | §6.2(2)「`[:120]` 必须消失，而不是变短」；第 2 条症状归因于 `[:120]` | 本次症状**主因不是 `[:120]`**：实测 `str(exc)` 117 字符 < 120，`warnings[0]` 完整 134 字符**没有被后端切过**；快照只显示 73 字符（E21）⇒ 丢失发生在**渲染层或采集层**（`globals.css:636-640` 的 `max-height:110px` + 9px 字号，或审计快照自身的裁剪），二者都不在后端 | `[:120]` 应降级为「潜在风险」并顺手去掉；但**修复第 2 条症状的必做项在后端之外**——只改 `[:120]` 不会让用户看到完整句子 |
| **C4** | §3.2(g)「报告口径固定 qfq 是 `snapshot.py:113,122` 与 `quant/runtime.py:85`」 | 漏了 2 处，且是更糟的一类：`market_signals.py:161-162` 与 `indicator_studio.py:617-618` 在**同一个图表响应体内**硬编码 `"requestedAdjust": "qfq"`。用户请求 `none`/`hfq` 时，`chart.effectiveAdjust` 是对的，而 `chart.marketSignals.requestedAdjust` 仍写 `qfq`——**同一次响应自相矛盾** | **阻断性**：口径一致性必须改 4 处，否则修完 `snapshot`/`quant` 后页面内仍有第二个假 qfq |
| **C5** | §6.1「只碰 3 个前端文件」，且「`aria-label` 改为『复权方式（请求）』」 | `ChartToolbar.tsx:79` 现值是 `ariaLabel="复权方式"`（不是空），仍需加 `（请求）`；但真实改动面是 **3 个源文件 + 2 个测试文件**（`copy.chart.ts`、`PricePanel.tsx`、`ChartToolbar.tsx`；`chart.spec.ts`、`price-panel.test.tsx`） | 工作量从 0.5 天微调到 0.5–0.75 天；关键是别把测试漏掉——漏掉就等于重现本次 bug 能上线的路径 |

### 8.3 根因证据审计

**（1）引用的代码确实在失败路径上吗？——是，逐条成立。**

| 引用 | 是否在失败路径 | 复核 |
|---|---|---|
| `series_validation.py:256-262` | 是 | 逐字吻合；`repro_adjust_controls.py` 实跑 9 格矩阵，`yfinance×{qfq,hfq}→auto` 复现（exit 0） |
| `yfinance_provider.py:122` | 是 | `auto_adjust=adjust != "none"` 逐字吻合 |
| `chart_history.py:264 / :295` | 是 | 两字段分离逐字吻合 |
| `Tabs.tsx:93 / :98` | 是 | `active = option.value === value`，`value` 即 `view.adjust` |
| `PricePanel.tsx:493-494` | 是 | 条件写死 `view.adjust === 'hfq'` |
| `copy.chart.ts:17` | 是 | `git grep hfqAuto` 全仓只命中定义行，确认零引用 |
| `registry.py:114` | 是 | 逐字吻合（但见 C1，不是唯一入口） |
| `base.py:24-28` | 是 | 双前缀机制成立 |
| `globals.css:636-640` | 是 | 逐字吻合（但权重需上调，见 C3） |

**（2）反例与替代解释——原文漏掉的 4 个，均已排除或改写结论：**

1. **「让后端直接把 `meta.adjust` 回显成生效值」**——不可行，且原文没点明这层硬约束：
   `chartDataset.ts:139-140` 强制 `meta.adjust === expected.adjust`，`test_chart_bars_api.py:477`
   的用例名就叫 `test_volume_and_adjust_metadata_are_honest`。这条反例的排除**加强**了「修前端」的结论（新增 E22）。
2. **「方案 E 纯前端解析 `warnings` 前缀」**——原文只说「脆」，没给证据。实测该前缀**格式异构**，
   共 6 种：`"{name}: {kind} {raw}"`、`"{name}: 依赖不可用"`、`"{name}: 超时（>{n}s）"`、
   `"{name}: {ExcName} {raw}"`、`"{name}: 空结果"`，以及**完全没有 provider 前缀**的
   `str(exc)[:200]`（`instruments.py:169`、`chart_history.py:109`）。前端无法可靠区分
   「失败源原始报错」与「正常提示」。**这是否决 E 的决定性证据**，原文缺这一条。
3. **「600519 真的走 yfinance 吗」**——已被 E1 生产实测钉死（`source=yfinance`），
   且 `write_bars` 按 `adjust` 分键，缓存不会把 akshare 的 qfq 冒充成 yfinance 的数据。无反例。
4. **「`[:120]` 是截断主因」**——**被推翻**，见 C3/E21。这条不改，修复会做错方向。

**（3）证据是否解释症状？** 问题 1 的解释完整（控件是请求控件、被渲染成状态控件）。
问题 2 的解释**部分错位**：第 1、3、4、5 条成立，第 2 条（截断）归因错误。

### 8.4 候选修复复审

**问题 1**

| 方案 | 边界覆盖 | 最小性 | 新回归风险 | 裁定 |
|---|---|---|---|---|
| **A** | 覆盖 `auto` / `synthetic` × 全部请求值；PNG 水印同源 | ✅ 最小：零契约变更，回退=还原一个 JSX 条件 | 低。唯一注意：`copy.chart.ts` 已在 `web/lib/copy.ts` 之外另存一份文案（`adjustApplied` 在 `copy.ts:79`），别再把新文案散落到第三处 | **采纳** |
| B | 覆盖更彻底（后端产 `adjustDegraded`） | ❌ 为一个纯展示判定引入 schema 变更 + 7 个夹具同步 | 中：`chartDataset` 新增必填校验会让所有既有夹具变红 | 否决（与 A 收益差 < 成本差） |
| C | — | ❌ 制造第三个价 | 高：正是 `base.py:111-118` 反复警告的接缝 | 否决 |

**问题 2**

| 方案 | 边界覆盖 | 最小性 | 新回归风险 | 裁定 |
|---|---|---|---|---|
| **D′**（D + §8.5 的 4 条前置） | 唯一能覆盖「不解析字符串」+「原文完整」的组合 | 满足「充分最小」：任何更小的方案都改不动 11 个产出点的语义 | 见 §8.6，共 6 条 | **采纳（修正版）** |
| **D 原样** | ❌ 只改 `registry.py`，漏 5 处产出点（C1）；❌ `detail` 拿不到完整原文（C2） | — | 修完 bug 仍在 | 否决 |
| E | ❌ 靠解析 6 种异构前缀（§8.3-2） | 表面最小 | 前端脆弱耦合 | 否决 |
| F | ❌ 不解决「成功源/失败源同排」「无重试」「报告口径」 | 最小 | 掏空 `warnings` 语义并**打断 `snapshot.stale` 派生**（C6/E18） | 仅作止血预案 |

### 8.5 最终推荐（单一方案）

> **问题 1 用方案 A（收窄版）；问题 2 用方案 D′；报告口径与渲染层作为同一批次的收尾项。**

**A 收窄版（问题 1）——必须全做，缺一即「假修复」**

1. `web/lib/copy.chart.ts` 增 `adjustLabel: {qfq,none,hfq,auto,synthetic}` 中文映射，并**启用已有的 `hfqAuto`**（现在零引用）。
2. `PricePanel.tsx:493` 触发器从 `view.adjust === 'hfq'` 改为 **`effective !== requested && effective !== 'synthetic'`**，文案分档：请求 X / 实际 Y，`auto` 明确写「数据源自动复权（含分红送转），**并非前复权价**」。
3. `ChartToolbar.tsx:79` `ariaLabel` → `复权方式（请求）`；不一致时用 `aria-describedby` 指向第 2 步的解释节点。
4. 把 `auto` 做成 `Badge tone="warn"`（与「缓存」「数据陈旧」同级），不要留在 9px 灰字。
5. `PricePanel.tsx:259` 的 PNG 副标题改用同一 copy（人看的产物不用协议字面量）。
6. **测试**：`web/tests/e2e/chart.spec.ts` 补 `qfq → auto` 断言；`price-panel.test.tsx` 的既有不一致夹具（`:82` `adjust:'qfq'` + `:89` `effectiveAdjust:'synthetic'`）正好可以升级成页脚断言。

**D′（问题 2）——在原文 D 之上必须追加 4 条前置，否则不成立**

1. **【C1】落点扩到 11 处**：`registry.py:97/104/110/114/122/126` + `instruments.py:169/191` + `chart_history.py:109/122/247`。
   机器诊断（provider id / kind / raw）一律进 `providerIssues`；`warnings` **只**留人话。
   特别地 `chart_history.py:122` 的 `_purged_warning()` 是页面第 2 条 warning 的真源，不能漏。
2. **【C2】先修原文完整性**：`base.py:24-28` 给 `ProviderError` 增 `detail: str`（未截断），
   `akshare_provider.py:322` / `yfinance_provider.py:124` 改为
   `ProviderError(kind, str(exc)[:200], provider=self.name, detail=str(exc))` ——
   保留 200 字符的**短消息**用于 `Unavailable`/日志，原文进 `detail`。
   不做这步，`providerIssues[].detail` 只是把「残句」换个字段放。
3. **【C6/E18】迁移 `snapshot.stale` 的派生依据**：`snapshot.py:60-62` 现在是
   `any("陈旧" in w or "stale" in w.lower() for w in self.warnings)`。一旦 `warnings` 被清空为纯人话，
   **报告侧陈旧判定会静默失效**（`run_manager.py:587` 依赖它）。必须改为显式布尔字段（如 `dataQuality.stale` 由取数层直接给）。
4. **【C3/E21】截断要在渲染层收尾**：`globals.css:639` 的 `max-height:110px` 对多 warning 场景过紧，
   改为「默认折叠一行 + 可展开」，或把 `providerIssues` 的 `detail` 放进 `<details>技术详情</details>`。

**报告口径一致性——4 处，不是 2 处（C4/E20）**

- `snapshot.py:113,122`（固定 `"qfq"`）
- `quant/runtime.py:85`（`"adjust": "qfq"`）
- **`market_signals.py:161-162`**（`requestedAdjust` 硬编码，且 `effective_adjust(source,"qfq")` 也写死请求值）
- **`indicator_studio.py:617-618`**（同上）——后两处在图表响应体内，与 `chart.effectiveAdjust` 自相矛盾

**实施顺序**（采纳原文顺序，仅插入 C2 前置）：
`A` → `base.py` 加 `detail`（C2）→ `D′` 主体（C1）→ `snapshot.stale` 迁移（C6）→ 4 处口径统一 → 渲染层收尾（C3）。
报告口径必须**放在 D′ 之后**，因为它依赖结构化结果；但 `market_signals`/`indicator_studio` 两处可以**提前**，
因为它们与 D′ 无依赖、且是页面内自相矛盾的直接来源。

**验收断言（机器可判）**

1. `meta.warnings` 内**不含** `akshare` / `push2` / `限流` / `network` 等 provider 标识与分类枚举（`test_chart_bars_api.py` 新增）。
2. `providerIssues[0].detail` 长度 **> 200** 且等于 provider 抛出的原始 `str(exc)`（证明 C2 生效）。
3. `adjust=qfq` 且 `source=yfinance` 时，页脚出现含「并非前复权价」的解释节点（e2e）。
4. `adjust=qfq` 且 `source=yfinance` 时，`chart.marketSignals.requestedAdjust === 'qfq'` 但 `effectiveAdjust === 'auto'`（E20 修好后的正确形态）。
5. `repro_adjust_controls.py` 仍 exit 0。

### 8.6 D′ 的回归风险清单（原文未列全）

| # | 风险 | 触发点 | 缓解 |
|---|---|---|---|
| R1 | **报告陈旧判定静默失效** | `snapshot.py:60-62` 从 warnings 文本反推 stale | §8.5-C6，先加显式字段再清 warnings |
| R2 | **3 个既有测试按设计会红** | `test_chart_bars_api.py:586-598`（断言 provider 名保留在 warnings）、`test_report_market_signals.py:304`（`"akshare" in warning`）、`test_market_data.py:99` | 这是**预期变红**，必须改写断言而不是放宽 |
| R3 | 前端契约同步 | 新增 `providerIssues` 需进 `web/lib/types.ts` 镜像 + 7 个夹具 | 按 CLAUDE.md 不变量「后端 → 前端」，先改后端真源 |
| R4 | 旧响应 422 | 若把 `providerIssues` 设为**必填**，历史响应会校验失败 | 设为带默认值的可选字段（`list = []`），前端按空数组处理 |
| R5 | 报告 gold 夹具 | `api/tests/fixtures/quant_snapshot_gold.json` 有 4 处 `"adjust": "qfq"`（`:207/:1069/:2021/:2777`）+ `quant_gold.py:393,511` | 4 处口径统一后需同步重录 gold |
| R6 | A 与 D′ 的 copy 撞车 | `PricePanel` 的 `adjustLabel` 与 `providerNotice` 同在一个 copy 文件 | 一次设计好键名，避免第三次搬运文案 |

### 8.7 未验证 / 待确认（明确标注，不作为结论依据）

1. **未在本地复跑生产接口**：本节点只读仓库，E1/E2 沿用诊断节点的 2026-12-09 实测值，未独立复验。
2. **`首…` 的确切断点未复现**：E21 只证明了「可见 73 / 完整 134」，未证明这 73 字符正好断在「首」字之前（不同视口宽度会不同）。
3. **上游是否仍在限流未验证**：`push2` 限流是时变的，不作回归基准。
4. **未运行测试**：未执行 `pytest` / `vitest` / e2e，§8.5 的验收断言是新写的，未验证其可执行性。
5. **`repro_adjust_controls.py` 的 warnings 复现是构造的**：它用假 provider 重放拼接格式，不等价于真实 akshare 抛错栈。

### 8.8 结论

原文的**诊断质量足够进入修复阶段**，但**不能按原文的 D 原样开工**。

- 问题 1 的判断与方案均正确，直接执行 A 收窄版即可。
- 问题 2 必须按 `D′` 执行：**落点从 1 处扩到 11 处（C1）、原文完整性必须回到 provider 边界（C2）、
  渲染层才是截断症状的真正修复点（C3）**。
- 报告口径是**4 处**（C4），漏掉 `market_signals.py` 与 `indicator_studio.py` 会让同一次图表响应自相矛盾。
- `snapshot.stale` 的文本反推耦合（E18）是本轮**唯一会静默出错**的回归点，优先级高于文案美化。

---

## 9. 实施过程发现的方案缺陷（Issues Found During Implementation）

> 本节由修复节点写入。按任务要求：发现的缺陷先记录，再按更正后的做法实施。
> 已落地的改动与本节逐条对应。

### I1【阻断性】C4 的落点说错了：`market_signals` / `indicator_studio` 不在图表响应体内

§8.2-C4 与 §8.5 断言：`market_signals.py:161-162` 与 `indicator_studio.py:617-618`
在**同一个图表响应体内**硬编码 `"requestedAdjust": "qfq"`，会让一次响应自相矛盾，
并据此把口径一致性从 2 处扩到 4 处。

**实测不成立。** 这两个函数的唯一调用点是报告快照：

```
api/app/services/snapshot.py:303  "marketSignals": build_market_snapshot(bars, source, instrument.market)
api/app/services/snapshot.py:305  "indicatorStudio": studio_observations(bars, source, instrument.market)
```

`chart_history.py` 走的是 `compute_market_signals()` / `compute_indicator_studio()`（**纯序列计算**，
不产出 `requestedAdjust` 字段）。图表侧的 `requestedAdjust` 由 `BarsMeta.adjust` 承担。
全仓 `grep -rn requestedAdjust api/app` 只有这两处产出点，且都在报告路径上。

**影响**：C4 的「同一响应自相矛盾」这一症状不成立；但「报告口径写死 `qfq`」这个**原判断是对的**，
所以修复仍要做，只是归因与落点更正为：报告路径 4 处（`snapshot.py` 取数 2 处 + 这两个消费点 2 处），
而**不是**「图表响应体内还有第二个假 qfq」。

**已按更正后的做法实施**：
- 新增 `snapshot.py::REPORT_ADJUST` 单一常量，`_load_daily_history()` 的缓存读 / provider 请求 /
  写库 / `dataQuality.adjust` 全部由它派生，不再散落 `"qfq"` 字面量。
- `build_market_snapshot(..., adjust=REPORT_ADJUST)` 与 `studio_observations(..., adjust=REPORT_ADJUST)`
  改为由调用方传入请求口径，生效口径仍由 `effective_adjust(source, adjust)` 判定。
- `dataQuality` 增 `effectiveAdjust`：报告现在能说清「本次基于数据源自动复权」，
  而不是无条件自称前复权（对应问题 2 第 5 条）。

### I2【阻断性】C2 的验收阈值不可判：生产那条原文只有 108 字符

§8.5 验收断言 2 写的是「`providerIssues[0].detail` 长度 **> 200**」，理由是原文超过 200。
实测 `len(PUSH2_MESSAGE)` = **108**，被 `[:200]` 截之前就短于阈值，该断言对「是否截断」
**没有区分度**（截到 200 也照样 >200 不成立，反而恒假）。

**已按更正后的做法实施**：用同一条原话重复两遍（216 字符）作为测试的上游原文，
断言 `detail == LONG_UPSTREAM` 且 `len > 200`，这样任何 200 字符截断都会让断言失败。
生产 108 字符那条仍保留在 `PUSH2_MESSAGE` 里作为真实样本。

### I3【非阻断】`ProviderError.detail` 若只加到 `ProviderError` 上，降级路径拿不到

`warnings` 的 11 个产出点里，`registry.py` 的 6 处走 `ChainResult`，
但 `chart_history.py:109` 与 `instruments.py:169` 处理的是 **`ProviderError` 本体**，
而真正的诊断通道要跟着 `BarsResult` / `DailyHistory` / `BarsMeta` 一路传下去。

**已按更正后的做法实施**：`ChainResult`、`BarsResult`、`DailyHistory` 三处 DTO 都增 `issues`
（带默认值，历史构造点不用改），`BarsMeta` 增 `providerIssues`（同样带默认值，旧响应仍可校验，§8.6-R4）。

### I4【非阻断】「只留一句人话」需要去重，否则三个源都挂时重复三遍

§8.5 要求 `warnings` 只放人话，但没说要**去重**。链上 akshare / yfinance / synthetic
同时失败时，逐条 append 会让页脚出现三句同义的「备用数据源暂不可用」。

**已按更正后的做法实施**：`_try_chain.failed()` 在 append 前查重，同一句只留一条；
`issues` 仍然逐条保留（运维要看全）。

### I5【非阻断】`snapshot.stale` 的显式化必须与文案同源

C6 只要求「改成显式布尔」。若布尔与 `_bars_warnings()` 的文案各写一个阈值（都写 `3`），
以后改一个忘一个就会让「说有警告」和「算子自检说陈旧」打架。

**已按更正后的做法实施**：抽出 `STALE_LAG_DAYS` 常量，`_bars_warnings()` 与
`_bars_are_stale()` 都由它派生。

### I6【非阻断】前端契约校验不能把 `providerIssues` 设成必填

§8.6-R4 已提示「设为必填会让历史响应 422」。实施时同样适用于前端一侧：
`chartDataset.validateBasics()` 若要求该字段存在，旧版本 API（或缓存里的旧响应）会直接
`ChartContractError`。

**已按更正后的做法实施**：校验写成「缺省合法，出现则结构正确」；页脚按空数组处理。

### I7【非阻断】「降级给重试」不能只看 `reasonCode`

§8.5-D4 说把重试挂到 `reasonCode === 'provider_fallback'`。实施时发现 `reasonCode` 是**单值**：
报价源分歧（`divergent_source`）会覆盖掉 `provider_fallback`，于是「降级 + 报价分歧」这一
组合下按钮又消失了。

**已按更正后的做法实施**：前端判据改为「`providerIssues` 非空 且 请求未失败」——
它是降级的**结构性证据**，不受 `reasonCode` 被覆盖的影响。

### I8【非阻断】既有测试有 3 处按设计会变红，改判而非放宽

与 §8.6-R2 预告一致，实施后这 3 处需要改断言：
- `test_news_providers.py::test_registry_falls_through_a_failing_provider`：
  原文已移出 `warnings` → 改判为「`issues[0].detail` 含 `boom`，且 `warnings` 不含」。
- `test_provider_chain.py::test_provider_warnings_do_not_make_current_data_look_stale`：
  补一条「provider id 不出现在 `warnings`，只出现在 `providerIssues`」。
- `test_chart_bars_api.py`：新增两条验收断言（见 §8.5 断言 1/2 的修正版）。

没有放宽任何一条既有护栏：`stale` 仍由 `BarsMeta` 自己的判据给出，`warnings` 仍非空。

### 实施后与原文方案的差异清单（便于复审）

| # | analysis 原方案 | 实际实施 | 原因 |
|---|---|---|---|
| 1 | 口径一致性改 4 处，其中 2 处在「图表响应体内」 | 报告路径 4 处，图表侧无第二处 | I1 |
| 2 | `providerIssues[].detail` 长度 > 200 验收 | 用 216 字符原文，断言相等且 > 200 | I2 |
| 3 | 只改 `registry.py` + `BarsMeta` | 另加 `BarsResult` / `DailyHistory` 的 `issues` | I3 |
| 4 | `warnings` 只放人话 | 另加同句去重 | I4 |
| 5 | `stale` 改显式字段 | 另抽出 `STALE_LAG_DAYS` 与文案同源 | I5 |
| 6 | `providerIssues` 带默认值（后端） | 前端校验同样容忍缺省 | I6 |
| 7 | 重试挂 `reasonCode === 'provider_fallback'` | 挂 `providerIssues` 非空 | I7 |
