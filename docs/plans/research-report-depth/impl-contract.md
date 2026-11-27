# 实施契约：`snapshot.news` / `snapshot.quant` 的精确形状（并行实施的唯一对表依据）

> 本文补足 spec.md §5.8 / §9.1 没写死的键名。多个实施者并行写不同模块，**以本文为准**；
> 与 spec 冲突时以 spec 的语义为准、以本文的键名为准，并把差异记入 spec.md「实施过程发现的方案缺陷」。

## 0. 总纪律

- **每个进 `facts` 的数字都已按展示精度四舍五入**：价格 2 位、百分数 1 位（存百分数，如 `9.8` 表示 9.8%）、评分 / 比率 / 夏普 / 概率权重 2 位、条数 / 天数 / 根数为整数。展示层只做 `f"{v:,.2f}"` 之类的格式化，**不二次计算**，这样表格里的数字必然能被 `numeric_claims` 接地。
- 缺值一律 `None`（JSON `null`），**不用 `NaN` / `Infinity`**（`json.dumps` 默认会写出非法 JSON）。
- 负号一律 ASCII `-`，全站禁 U+2212。
- `facts` 里的字符串（`reading` / `text`）会被 `snapshot_number_corpus` 当作数字来源，因此字符串里出现的数字必须与同一 facts 里的数值字段一致。
- `plot` 子树不进接地语料（`numeric_claims.NON_FACT_KEYS`）。
- 日期一律 `YYYY-MM-DD` 字符串。
- 量化与资讯包**互不 import**；二者只依赖 `market_data.base` 与标准库（`test_boundaries` 守卫）。

## 1. `snapshot["news"]`（news 包产出；`unavailable` 时同形但为空）

```jsonc
{
  "version": "news/v1",
  "status": "ok" | "unavailable",      // unavailable 时 reason 必填
  "reason": null | "disabled" | "no_data" | "timeout" | "error",
  "source": "akshare" | "yfinance" | "synthetic" | null,
  "demo": false,
  "fusion": true,                       // §5.7 融合资格
  "stats": { "fetched": 36, "kept": 24, "dropped": 3, "flagged": 1,
             "si": 0.18, "nEff": 9.4, "n7": 8, "baselineRatio": 1.6 | null,
             "announcementShare": 21.0 | null, "eventTypes": 5 },
  "events": [ { "id": "earnings", "label": "业绩", "count": 5, "avgSentiment": 0.31 } ],   // count 降序
  "items":  [ { "id": "S5", "date": "2026-11-20", "title": "…", "summary": "…", "publisher": "…",
                "kind": "announcement"|"news"|"research", "event": "业绩", "eventId": "earnings",
                "sentiment": 0.6, "url": "https://…" | null } ],            // ≤ NEWS_KEEP(10)，按重要度降序编号 S5…
  "plot":   { "daily": [ { "date": "2026-10-27", "si": 0.2 | null } ] }   // 近 30 日逐日，无新闻日 si=null
}
```

`news` 包对外：

```python
async def build_news_pack(symbol: str, *, market: str, as_of: datetime, force: bool = False) -> NewsPack
# NewsPack.snapshot  -> 上面的 dict（落进 snapshot["news"]）
# NewsPack.audit     -> news.json 的 dict（含全部保留条目）
# NewsPack.markdown  -> news.md 文本（≤ 4 KB）
# NewsPack.unavailable(reason) -> 同形空包；NEWS_ENABLED=0 时 reason="disabled" 且**不发任何外部请求**
```

## 2. `snapshot["quant"]`

```jsonc
{
  "version": "quant/v1",
  "status": "ok" | "partial" | "unavailable",
  "inputs": { "bars": 742, "lastBar": "2026-11-24", "adjust": "qfq", "source": "akshare" },
  "facts": {
    "tech": …,  "levels": […],  "signals": […],  "backtest": …,  "assumptions": …,   // Q1 产出，见 §3
    "forecast": …, "ladder": […], "calibration": …, "fusion": …, "scenario": …, "ledger": …   // Q2 产出，见 §4
  },
  "plot": { "equity": …, "drawdown": …, "fan": … }
}
```

`unavailable` 时：`facts = {}`、`plot = {}`，另有 `"reason": "<原因码>"`。`partial` 时缺位的子键为 `None`（如 `backtest = {"status":"insufficient", …}`）。

### 2.1 quant 包对外（Q2 在 `quant/__init__.py` / `quant/runtime.py` 实现）

```python
VERSION = "quant/v1"
def build_quant_pack(*, instrument: dict, bars: list[BarRow], snapshot: dict, news: dict | None,
                     prior_ledgers: list[dict], paths: int = 3000) -> dict
    # 纯函数，返回 snapshot["quant"]；snapshot 只读（取 financials / valuation / quote）
def attach_to_snapshot(snapshot: dict, bars: list[BarRow], news: dict | None,
                       prior_ledgers: list[dict], *, paths: int = 3000) -> dict
    # try/except 全包，异常 -> status="unavailable"；写入 snapshot["quant"] 并返回之
def render_quant_md(quant: dict) -> str          # ≤ 6 KB，截断优先级见 spec §9.1
def quant_json(quant: dict) -> str               # 审计用全量（含 plot）
```

`prior_ledgers` 形如 `[{"version": 3, "reportId": "…", "rows": [<ledger 行>, …]}, …]`（最近 3 个非临时版本，读库由接线层做，quant 包不碰 DB）。

## 3. Q1 产出（技术面 + 回测）

### 3.1 `facts.tech`

```jsonc
{
  "score": 0.79 | null, "label": "偏多",          // 强多 / 偏多 / 中性 / 偏空 / 强空；score 为 null 时 label="数据不足"
  "dims": [                                         // 固定 4 项，顺序 trend, momentum, volume, position
    { "id": "trend", "label": "趋势", "weight": 0.35, "score": 1.0 | null,
      "direction": "偏多", "reading": "收盘较 MA60 高 5.2%，MA20>MA60>MA120，ADX14=27.4" }
  ],
  "volatility": { "atrPct": 1.9, "atrPctile": 62 | null, "bandwidthPctile": 71 | null,
                  "vol20": 24.6 | null, "squeeze": false, "reading": "…" },
  "adx": 27.4 | null, "rsi14": 58.3 | null,
  "momentumFlag": "overbought" | "oversold" | null
}
```

`direction`：`score ≥ 0.5 → 偏多`，`≤ -0.5 → 偏空`，否则 `中性`；score 为 null → `数据不足`。

### 3.2 `facts.levels`（≤ 8）

`[{"kind": "support"|"resistance", "price": 1780.0, "basis": "swing"|"ma60"|"ma120"|"high52w"|"low52w", "touches": 4 | null, "distPct": 3.1}]`，阻力在前（价格升序），支撑在后（价格降序）；`distPct` 带符号（相对最后收盘）。

### 3.3 `facts.signals`（0–8，已按日期降序；无事件时 1 条 `kind="none"`）

`[{"date": "2026-11-20", "kind": "ma_cross"|"macd_cross"|"rsi_reentry"|"band_break"|"new_high"|"new_low"|"volume_spike"|"none", "direction": "bull"|"bear"|"neutral", "text": "2026-11-20 MA20 上穿 MA60（金叉）"}]`

### 3.4 `facts.backtest`

```jsonc
{
  "status": "ok" | "insufficient",     // insufficient: 评估窗口 < 252 根（总根数 < 442）；§3.4 要求 <450 视为历史不足 → 以 450 根为准
  "minBars": 450,
  "window": { "start": "2024-02-14", "end": "2026-11-24", "days": 552, "warmup": 190,
              "isDays": 386, "oosDays": 166 },              // 样本内 70% / 样本外 30%
  "trials": 18,
  "strategies": [                                           // 固定 6 项，顺序 ma_cross, macd_trend, rsi_revert, boll_revert, donchian_break, tsmom
    { "id": "ma_cross", "name": "双均线趋势",
      "cumRet": 21.5, "cagr": 9.8, "vol": 18.2, "sharpe": 0.71, "sortino": 1.02, "maxDd": -14.2, "calmar": 0.69 | null,
      "trades": 7, "openTrade": true, "winRate": 57.1 | null, "profitFactor": 1.8 | null, "avgHold": 38.0 | null,
      "exposure": 61.0, "turnover": 4.1,
      "isSharpe": 0.88, "oosSharpe": 0.42, "robust": 0.67, "psr": 0.78 | null, "dsr": 0.61 | null,
      "grade": "A"|"B"|"C"|"D", "oosFailed": false,
      "state": "long"|"flat", "since": "2026-11-20", "daysInState": 3 }
  ],
  "benchmark": { "cumRet": 15.0, "cagr": 7.1, "vol": 20.0, "sharpe": 0.46, "maxDd": -27.8 },   // 买入持有（含一次建仓成本）
  "ensemble":  { "cumRet": 17.0, "cagr": 8.4, "vol": 12.0, "sharpe": 0.78, "maxDd": -12.1, "oosSharpe": 0.51,
                 "consensusLong": 4, "consensusTotal": 6 },
  "bestInSample": "ma_cross",                               // 样本内夏普最大的默认策略 id（仅作图中“事后挑选”线）
  "grade": "robust"|"mixed"|"weak"
}
```

`status="insufficient"` 时只有 `{"status","minBars","bars": N}`，其余键缺省。

### 3.5 `facts.assumptions`（回测假设与口径里每一个裸数字的来源）

```jsonc
{
  "market": "CN", "commissionBp": 3, "stampBp": 5, "slippageBp": 5, "limitPct": 9.8 | null,
  "warmup": 190, "evalMin": 252, "isShare": 70, "oosShare": 30, "trials": 18, "paramGroups": 3, "strategyCount": 6,
  "gradeDsrA": 0.90, "gradePsrB": 0.90, "gradeTradesA": 8, "gradeTradesB": 5, "gradeRobustA": 0.67,
  "paths": 3000, "alpha": 0.07, "beta": 0.91, "horizons": [5, 21, 63, 126], "calibrationOrigins": 48,
  "costsCheckedOn": "2026-11-25"
}
```

（Q1 负责回测相关键，Q2 在合并时补 forecast 相关键 `paths / alpha / beta / horizons / calibrationOrigins`；两边都只**加**键，不删对方的键。）

### 3.6 `plot.equity` / `plot.drawdown`

```jsonc
"equity":   { "labels": ["2024-02-14", …(≤200)], "series": [ {"name": "买入持有", "data": [1.0, …]}, {"name": "等权组合", …}, {"name": "样本内最优（事后挑选，仅作参照）", …} ] }
"drawdown": { "labels": […], "series": [ {"name": "买入持有", "data": [0.0, -1.2, …]}, {"name": "等权组合", …} ] }
```

下采样：等距、保留首尾与买入持有最大回撤谷点；净值保留 4 位，回撤为负百分数保留 2 位。

## 4. Q2 产出（预测 + 融合 + 复盘）

### 4.1 `facts.forecast`

```jsonc
{
  "method": "FHS-GARCH(1,1)", "paths": 3000, "seed": 2894113057, "s0": 1725.4,
  "sigmaAnnual": 24.6, "shortHistory": false, "driftWarning": false,
  "horizons": [
    { "h": 5, "label": "1周", "p5": 1668.2, "p10": …, "p25": …, "p50": …, "p75": …, "p90": …, "p95": …,
      "pUp": 50.1, "eRet": 0.1, "var95": 3.3, "cvar95": 4.6, "touchUp10": 2.0, "touchDn10": 1.0 }   // 4 项：5/21/63/126 → 1周/1月/3月/6月
  ]
}
```

`touch*` / `pUp` / `var95` 等均为百分数（1 位小数）。

### 4.2 `facts.ladder`（10 档，d 降序：+30,+20,+15,+10,+5,-5,-10,-15,-20,-30）

`[{"d": 10, "price": 1897.94, "pEnd": 21.4, "pTouch": 38.2}]`

### 4.3 `facts.calibration`

```jsonc
{ "status": "ok" | "insufficient", "h": 21, "origins": 48, "cover80": 77.0 | null, "cover50": 52.0 | null,
  "verdict": "well" | "narrow" | "wide" | null, "text": "校准良好" | "区间偏窄（低估风险）" | "区间偏宽" | "样本不足，不判断" }
```

### 4.4 `facts.fusion`

```jsonc
{
  "dims": [   // 固定 5 项，顺序 fundamentals, valuation, technicals, strategy, news
    { "id": "fundamentals", "label": "基本面", "weight": 0.30, "score": 1.2 | null, "available": true,
      "basis": "营收与净利同比均值 +23.5%，经营现金流与利润匹配" }
  ],
  "score": 0.81 | null, "coverage": 85.0, "dispersion": 0.48, "lean": "buy"|"sell"|"hold"|"watch",
  "suggestedConviction": 2
}
```

`coverage` 存百分数（85.0）。`available=false` 的维度 `score=None`、`basis="数据不足"` 及原因。

### 4.5 `facts.scenario`

```jsonc
{ "horizon": 126,
  "bear": { "price": 1512.0, "probability": 0.21, "probabilityPct": 21.0, "quantile": "P10" },
  "base": { "price": 1727.0, "probability": 0.50, "probabilityPct": 50.0, "quantile": "P50" },
  "bull": { "price": 1934.0, "probability": 0.29, "probabilityPct": 29.0, "quantile": "P90" },
  "weightedPrice": 1742.1, "weightedPct": 1.0 }
```

### 4.6 `facts.ledger`

```jsonc
{ "rows": [ { "originDate": "2026-11-24", "originPrice": 1725.4, "h": 21, "q": {"p5":…,"p25":…,"p50":…,"p75":…,"p95":…} } ],   // 本版冻结的 4 行
  "review": [ { "version": 3, "originDate": "2026-10-20", "h": 21, "p50": 1690.0, "p5": …, "p95": …, "actual": 1712.0,
                "bucket": "P25-P75", "hit50": true, "hit90": true, "dueDate": "2026-11-19" } ],   // ≤10，按 dueDate 降序
  "summary": { "n": 5, "hit50": 3, "hit90": 5 } | null }                                         // n<4 时为 null
```

`bucket ∈ {"<P5","P5-P25","P25-P75","P75-P95",">P95"}`（ASCII 连字符，便于接地与排版）。

### 4.7 `plot.fan`

```jsonc
{ "history": { "labels": ["11-24", …(≤60)], "close": [ … ] },
  "future":  { "steps": [0,5,…,126], "labels": ["T+0", "T+5", …], "p5": […], "p25": […], "p50": […], "p75": […], "p95": […] } }
```

## 5. 解读块 / 事实块 / 来源（E 实现，其余人只需知道）

- 四个解读块 + 证伪条件 + scenario assumptions 的保留词全部读 `contracts/report_evidence.json`。
- 来源：`S4` = 本地量化；`S5…` = `snapshot["news"]["items"][i]["id"]`。接线层负责把它们追加进 `snapshot["sources"]`（`SourceRef` 形：`id/title/publisher/publishedAt/url`），E 在校验阶段以快照为准重写。
- 八章闸门唯一判据：`snapshot.get("quant", {}).get("version") == "quant/v1"`（任何 status）。

## 6. 文件所有权（避免并行改同一文件）

| 实施者 | 独占的文件 |
| --- | --- |
| Q1 | `api/app/services/quant/{series,ta_extra,ta_scorecard,levels,signals,strategies,costs,backtest,perf_stats}.py` + 对应 `api/tests/test_*.py` |
| Q2 | `api/app/services/quant/{__init__,forecast,fusion,ledger,render_md,runtime}.py` + 对应测试 |
| N | `api/app/services/market_data/*`（仅加 `news`）、`api/app/services/news/*`、`api/tests/test_news_*.py` + fixtures |
| E | `api/app/schemas/report.py`、`report_validator*.py`、`report_evidence/*`、`numeric_claims.py`、`report_diff.py`、`agent/mock_runner.py`、`exporter.py`、`agent/schemas/report_doc.schema.json`、schema / boundaries / evidence 相关测试 |
| W2 | `api/app/agent/prompts/*`、`workflow_*.py`、`contracts/workflow.json`、`config.py`、`.env.example`、README、prompt / workflow 测试 |
| F | `web/**` |
| 主线（协调者） | `snapshot.py`、`run_manager.py`、集成测试、最终 CI |
