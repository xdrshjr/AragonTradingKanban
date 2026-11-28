# M0 数据域可得性闸门（feasibility）

> 产物对应 `spec.md` §19 的 **M0** 里程碑：在写任何 M6 生产代码之前，用真实标的
> 逐项实测四个数据域，并把结论固定下来。本文件所有「结论」列都来自**本机真实调用**，
> 没有一项是推测。

## 0. 环境与方法

| 项目 | 实测值 |
| --- | --- |
| 运行环境 | Windows 10.0.26300 · Python 3.11 · akshare 1.18.30 · pandas 已装 |
| 网络 | **可联网**（`push2.eastmoney.com` 直连 200） |
| 缺失依赖 | `yfinance` 未安装（`find_spec` 为 False） |
| 实测标的 | A 股 `600519`（贵州茅台）；港股 `00700` 仅用于三表接口探测 |
| 实测日期 | 2026-11-28 |
| 单次调用截止 | 15–60 s（`run_with_deadline` 守护线程） |
| 复现脚本 | `api/workspace/_probe_all.py`、`_probe_234.py`、`_probe_d3b.py`、`_smoke.py`（非生产代码） |

**一条必须写明的环境事实**：东财 `push2.eastmoney.com` / `82.push2.*` /
`17.push2.*` 的 `clist` 行情快照接口在本机**持续被拒**（`ProxyError` 或
`RemoteDisconnected`，重试 3 次均失败，直连与经代理都失败）。而
`emweb.securities.eastmoney.com`（财报分页）与 `datacenter`（龙虎榜、两融）
可用。这条差异直接决定了 ③ 域整体不可得、② 域部分可得。

## 1. 域① 财务三表 8 期

| 数据项 | 尝试的接口 | 实测结果 | 耗时 | 字段完整性 | 结论 |
| --- | --- | --- | --- | --- | --- |
| 营收 / 归母净利 / 经营现金流 / 净资产 / ROE | `stock_financial_abstract(symbol="600519")` | 返回 `80 × 106`，报告期 8 期齐（2026Q3…2024年报），`coverage=1.0` | 4.0 s | 齐 | **可得** |
| 资产负债率 / 息税前利润率 / 实际税率 | 同上 | 同一张表内（`资产负债率`、`息税前利润率`、`所得税/利润总额`） | — | 齐 | **可得** |
| 总资产 | 同上（无直接列） | 由 `净资产 ÷ (1 − 资产负债率)` 恒等式还原，标记 `totalAssetsDerived=true` | — | 需换算 | **可得但需换算** |
| 应收账款余额 | 同上（只有周转率/周转天数） | 无此列 | — | 缺 | **不可得**（盈利质量第 3 项恒为 `None`） |
| 三表全量（资产负债表） | `stock_balance_sheet_by_report_em("SH600519")` | 返回 `104 × 319`，但内部分页 21 次 | **26.8 s** | 齐（英文大写列名） | 可得但**过慢**，不采用 |
| 三表全量（现金流量表） | `stock_cash_flow_sheet_by_report_em("SH600519")` | `SSLError`（`emweb` 域名） | 5.7 s | — | **不可得** |
| 港股三表 | `stock_balance_sheet_by_report_em("00700")` | `TypeError: 'NoneType' object is not subscriptable` | 2.1 s | — | **不可得** |

**关键口径发现**：`stock_financial_abstract` 的中间报告期是**年初至今累计值**
（Q1 < H1 < Q3 < 年报）。因此 YoY 只能与「去年同期同一报告期」对比；若与相邻期
相减会凭空造出约 50% 的假下滑。`tables.py` 的 `note` 字段把这条口径随数据一起
下发给读者，杜邦的 `basis` 也注明「累计口径、未年化」。

## 2. 域② 北向 / 两融 / 龙虎榜

| 数据项 | 尝试的接口 | 实测结果 | 耗时 | 字段完整性 | 结论 |
| --- | --- | --- | --- | --- | --- |
| 北向持股占比序列 | `stock_hsgt_individual_em("600519")` | `1683 × 9`，含「持股日期」「持股数量占A股百分比」 | 13.6 s | 齐 | **可得但已停更**：序列最后一天为 **2024-08-16** |
| 北向排行 | `stock_hsgt_hold_stock_em(market="北向")` | `TypeError`（接口改版） | — | — | **不可得** |
| 北向市场级汇总 | `stock_hsgt_fund_flow_summary_em()` | `4 × 13`（板块级，非个股） | 1.2 s | 仅市场级 | 个股不可用 |
| 沪市融资余额 | `stock_margin_detail_sse(date=...)` | `2000 × 9`，含「标的证券代码」「融资余额」 | **17.7 s/日** | 齐 | **可得但成本极高**：21 个交易日 ≈ 6 分钟 |
| 深市融资余额 | `stock_margin_detail_szse(date=...)` | `ImportError`：需 openpyxl ≥ 3.1.0，本机 3.0.10 | — | — | **不可得**（深市标的整项缺失） |
| 龙虎榜 | `stock_lhb_detail_em(start, end)` | `2943 × 21`，含「上榜日」「上榜原因」「龙虎榜净买额」 | 19.5 s | 部分 | **可得但字段不全**：**无席位类型字段** |

**两处必须记录的偏差**：

1. **北向个股明细自 2024-08-16 起停止披露**。接口仍返回 1683 行，但最新一日
   就是该日——若照抄「最新值」，报告会把两年前的持股比例当今天的讲。因此
   `flows.py` 在 `northbound` 里带 `asOf`，块生成侧必须据此判断陈旧性。
2. **龙虎榜没有「席位类型」字段**，只有「上榜原因」与「解读」文本。`flows.py`
   用关键词（机构/基金专用/社保 → `institution`；游资/营业部/知名私募 →
   `hot_money`；两者都命中 → `mixed`）推断，**读不出时返回 `None`**，
   不默认 `mixed`——默认值会让读者以为已经识别过了。

## 3. 域③ 行业指数与可比公司

| 数据项 | 尝试的接口 | 实测结果 | 耗时 | 结论 |
| --- | --- | --- | --- | --- |
| 行业板块名单 | `stock_board_industry_name_em()` | `ProxyError` / `RemoteDisconnected`（重试 3 次） | 10.3 s | **不可得** |
| 行业指数历史 | `stock_board_industry_hist_em("白酒")` | `ProxyError` | 15.0 s | **不可得** |
| 行业成分股 | `stock_board_industry_cons_em("白酒")` | `RemoteDisconnected` | 15.0 s | **不可得** |
| 全市场行情快照（PE/PB/市值） | `stock_zh_a_spot_em()` | `ProxyError` | 90 s 超时 | **不可得** |
| 个股行业归属 | `stock_individual_info_em("600519")` | `ValueError: Length mismatch`（形状改版） | 3.3 s | **不可得** |
| 沪深300 指数历史 | `index_zh_a_hist("000300")` | `ConnectionError` | 10.0 s | **不可得** |
| 沪深300 指数历史（**新浪**） | `stock_zh_index_daily("sh000300")` | `6040 × 6`，含 close | 2.1 s | **可得** |

**结论：③ 域整体不可得。** 可比公司（PE/PB/PS/分部）依赖「全市场快照 + 行业成分」
两者，本机都拿不到，所以 `build_peers()` 恒为 `None` → `missingPeers` callout 必现。
行业指数同样拿不到，所以 `rotation_position()` 恒为 `None`。
唯一可得的是**沪深300 基准序列**（新浪源），它恰好是宏观章 `relativeStrength` 的
分母，因此域④的相对强度不受 ③ 域拖累。

## 4. 域④ 10Y 国债 / USDCNY / 商品

| 数据项 | 尝试的接口 | 实测结果 | 耗时 | 结论 |
| --- | --- | --- | --- | --- |
| 10Y 国债收益率 | `bond_zh_us_rate(start_date=...)` | `505 × 13`，含「中国国债收益率10年」 | 4.1 s | **可得** |
| USDCNY 中间价 | `currency_boc_sina("美元", start, end)` | `596 × 6`，含「央行中间价」；2 年窗口 485 点 | **21–24 s** | **可得但慢** |
| 外汇即期报价 | `fx_spot_quote()` | `25 × 3`，仅当日买卖报价 | 3.7 s | 可用但无历史，**不采用** |
| 商品主连 | `futures_main_sina("RB0")` | `461 × 8`，含「收盘价」 | 2.3 s | **可得** |

两处实现细节已写进代码：

- **USDCNY 的报价是「每 100 单位」**（实测 718.94 ≈ 7.1894）。因为只用它算
  **百分比变动**，量纲在比值里抵消，无需除 100；`_usdcny` 的 docstring 已注明。
- **截止时间必须按接口单独定**：`currency_boc_sina` 实测 21–24 s，若沿用通用
  20 s 上限会**每次都超时并静默变成 `None`**——那是最难发现的一类「假不可得」。
  因此 `macro/context.py` 为它单设 `FX_DEADLINE_SECONDS = 40.0`。

## 5. 四域结论汇总

| 域 | 结论 | 依据 |
| --- | --- | --- |
| ① 财务三表 8 期 | **可得（核心 6 项齐，应收余额缺）** | `stock_financial_abstract` 4 秒返回 8 期，`coverage=1.0` |
| ② 北向 / 两融 / 龙虎榜 | **可得但字段不全**（北向已停更、两融仅沪市且昂贵、龙虎榜无席位类型） | 各自实测见 §2 |
| ③ 行业指数与可比公司 | **不可得** | push2 系全拒 + 行业归属接口形状改版 |
| ④ 10Y 国债 / USDCNY / 商品 | **可得** | 三个序列均成功返回 |

### 端到端冒烟（`600519`，真实网络）

| 调用 | 结果 |
| --- | --- |
| `build_fundamentals("600519", market="CN")` | `statements` 有 8 期、`coverage=1.0`；`dupont.available=True`（三因子 22.99 vs 报表 ROE 24.47）；`quality` 三项均算出（`cfoToNi=1.33`、`accrualRatio=-0.062`、应收项 `None`）；`peers=None`，`missing=["可比公司"]` |
| `build_flows("600519", bars, market="CN")` | `available=True`；`northbound.latestPct=6.55`（`asOf=2024-08-16`，停更）；`margin.balance=2.007e10`（`chg20dPct=None`，仅取到 2 天）；`dragonTiger=[]`；`sentiment.score=57.51`「中性」 |
| `build_flows("00700", bars, market="HK")` | `available=False`，`reason="北向/两融/龙虎榜为 A 股专属"`；`sentiment.score=54.78`（纯量价，权重归一后仅两项） |
| `build_macro_context(snapshot, bars)` | `relativeStrength` 有值（260 样本）；`rateSensitivity` 有值（259 样本）；`fxSensitivity` 在改截止后可得（485 点）；`commodityLink=None`（白酒无商品映射） |

## 6. 对 M6 的裁剪建议与 `report_pro_enable_*` 建议值

按 §19「不可得项在 §14.3 的 `report_pro_enable_*` 里落 `False`」的要求，本机实测
下的建议值如下：

| 开关 | 建议值 | 理由 |
| --- | --- | --- |
| `report_pro_enable_flows` | **`True`** | 北向（停更但可标注时点）与龙虎榜可给；两融缺失时按子项降级，不必整章关闭 |
| `report_pro_enable_peers` | **`False`** | 全市场快照 + 行业成分都拿不到，本章只能出 `missingPeers` callout，开着只会白等 90 秒超时 |
| `report_pro_enable_macro` | **`True`** | 四项中相对强度、利率、汇率、商品**全部可得**，只是单次生成要多付约 30 秒；数值上与 §19 的「不可得落 False」不冲突 |

补充建议（不在本轮范围，供后续里程碑参考）：

1. **`peers` 的成本要单独限流**：`stock_zh_a_spot_em` 实测一次 90 秒仍超时。若将来
   要恢复本章，应改为「按行业成分逐个取 quote」而非全市场快照，并把家数上限压到 8。
2. **北向数据需要陈旧性闸门**：`northbound.asOf` 若早于 `asOf` 超过 5 个交易日，
   块生成侧应改出 callout 而不是照常渲染，否则读者会把 2024 年的持股比例当最新。
3. **两融需要日级缓存**：单日 17.7 秒、21 日 ≈ 6 分钟。`market_extra` 的
   `flows` 档 TTL 是 1 天，配合「只取最近 3 个交易日」才现实；20 日变化率在多数
   情况下会是 `None`（本次实测 `chg20dPct=None`）。

## 7. 设计文档与真实代码 / 真实数据的偏差

| 编号 | 设计文档说 | 真实情况 | 本次处理 |
| --- | --- | --- | --- |
| F-1 | §8.1 `build_flows(...) -> dict \| None` | `dict \| None` 会把「为什么不可得」丢掉，而 `flows_blocks.missing_callout` 靠 `reason` 决定措辞 | `flows.build_flows` **始终返回 dict**，不可得时 `available=False` + 中文 `reason` |
| F-2 | §8.2 `sentiment_score(bars, flows, *, lookback=250)` 四项分位 | `BarRow` 无流通股本，换手率无法算 | 增加**可选** `turnovers` 形参；不传则该项权重归零并重新归一（归一后和恒为 1） |
| F-3 | §9.4「返回 PE(TTM)/PB/PS/EV-EBITDA」 | PS 与 EV-EBITDA 需要逐家营收/EBITDA，无批量接口 | 两者输出 `None` 并在 `fieldCoverage` 写明原因，**不拿市值除概数冒充** |
| F-4 | §9.4「剔除上市不足 1 年」 | 上市日期表来自 `stock_info_sh/sz_name_code`，本机可取但需额外两次调用 | 取不到时 `filters.listedOneYear="unavailable"`，**不假装筛过** |
| F-5 | §8.3 `rotation_position(...)` 依赖行业指数 | 行业指数本机不可得 | 恒返回 `None`；象限判定函数 `quadrant_of` 已用构造序列单测覆盖，数据通了即可用 |
| F-6 | §10「样本 < 40 日 → 该项 None」 | 20 日窗口只要 21 个点就能算，容易「技术上可算但其实全是噪声」 | `relativeStrength` 同样强制 40 日门槛，按**整章统一口径**而非单项最小可行点数 |
| F-7 | §9.2 未规定 ROE 分解的口径 | `stock_financial_abstract` 是累计值，用累计周转率乘出的 ROE 是**累计 ROE**，不是年化 | `dupont.basis` 显式写明「累计口径、未年化」，避免与年化 ROE 混比 |
| F-8 | §17.1 要求「本轮新增文件不得自带年化常数 252」 | 三包都没有年化换算需求（累计口径） | 不做年化；`grep 252` 在三包内为空，无需引入 `TRADING_DAYS` |

## 8. 复现方式

```text
cd api
python workspace\_probe_all.py d1      # ① 财务三表
python workspace\_probe_all.py d2      # ② 北向/两融/龙虎榜
python workspace\_probe_all.py d3      # ③ 行业与可比公司
python workspace\_probe_all.py d4      # ④ 宏观
python workspace\_smoke.py             # 三包端到端冒烟（写出 workspace/_smoke.json）
```

> 说明：`api/workspace/` 是运行态目录（`pyproject.toml` 的 `extend-exclude` 已排除
> `workspace`），上述脚本是**一次性探测**，不属于生产代码、不被测试收集。
