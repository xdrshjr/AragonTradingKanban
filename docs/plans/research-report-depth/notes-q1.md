# Q1 实施笔记（M80 技术面 + 回测）

范围：`api/app/services/quant/{series,ta_extra,ta_scorecard,levels,signals,strategies,costs,backtest,perf_stats,backtest_report,technical}.py`。
入口 `technical.build_technical_facts(bars, *, market, symbol, name)`，返回 `tech / levels / signals / backtest / assumptions / plot{equity,drawdown}`。

## 与 spec / impl-contract 的偏离与补充

1. **新增 `backtest_report.py`**（契约文件清单外）：把六策略回测组装成 facts 与 plot，避免 `technical.py` 超 50 行函数 / 职责过多。
2. **`facts.assumptions` 多一个键 `stampBuyBp`**（买入印花税，HK 为 13，CN/US 为 0）。契约的 `stampBp` 仍是卖出印花税。只增不减。
3. **试验夏普的缺值处理**：策略一整个窗口都空仓时日度夏普为缺值，参与试验方差计算时记 0，保持 K 恒为 18（spec 未规定）。
4. **净值曲线**：`labels` 从评估窗口第一天起，`data` 为当日收益后的净值，**没有**额外补一个“起点 = 1.0”的点（第一个值是 1.0 ± 首日收益）。
5. **`state / since / daysInState`** 基于“信号状态”（目标仓位）回溯整条历史（含热身期），不是成交后的持仓。
6. **OBV 起点**取 0.0（不是 `None`）；spec 表里“首个可用位置 1”与“起点 0”两句并存，取后者，对评分无影响。
7. **成本表**：CN 3bp 佣金 + 卖出 5bp 印花 + 5bp 滑点（2023-08-28 起的税率，确定）；HK 印花税 13bp 买卖各一次——2023-11 起曾降到 10bp、2026 预算案又提回 13bp，**本环境无法联网复核生效细节，按偏保守方向取值**，已在 `costs.py` 顶部注释写明；US 无印花税，监管费并入 3bp 滑点。
8. **PSR 的 ŝ 用样本标准差（ddof=1）、偏度 / 峰度用总体矩**（spec 只说“非超额峰度”）。radicand 在真实矩下恒 ≥ 0，仅在 ŝ 与矩口径不一致的极端情形才会 ≤ 0，测试用 monkeypatch 覆盖该分支。
9. 52 周高 / 低位在 `levels` 里只取最近 250 根；`high52w` 恒记为阻力（含收盘恰为 52 周新高、距离 0 的情形）。

## 未做 / 留给后续
- 未做 K 线联动所需的“交易明细（每策略 ≤40 笔）”输出（M87 stretch，spec 里放 `quality.quant`，不在 facts 内）。
