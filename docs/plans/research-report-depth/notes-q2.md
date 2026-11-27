# Q2 实施笔记：与 spec / impl-contract 的偏离与缺陷（M81）

> 不直接改 spec.md；由协调者决定是否并入「实施过程发现的方案缺陷」。

| # | 位置 | 发现 | 处置 |
| --- | --- | --- | --- |
| Q2-1 | spec §8.2 风控断言 `driftWarning` | 断言写的是“P50 偏离 S0 超出 ±3·σ_h/√N”。经验残差池有偏度时，**均值为 0 的对数收益其中位数本来就不在 0**（偏态），用中位数会常态误报 | 改为检验各记录步**路径对数收益均值**是否偏离 0 超过 3 个标准误；语义仍是“实现有没有偷偷引入漂移” |
| Q2-2 | spec §8.2 `sigmaAnnual` | 公式写 `√(252·mean(h_t))`，又说“当前条件值”，二者不同 | 取**下一日条件方差** `h_next`：`√(252·h_next)`，与“当前条件值”一致 |
| Q2-3 | spec §8.2 模拟 | 经验残差池里出现极端跳变时，`α·z²` 会把条件方差放大几个数量级，路径可能 `exp` 溢出 | 加两个病态输入保护：条件方差上限 = 50 × 长期方差；`exp` 前对数收益夹在 ±50。常态路径不受影响（有测试） |
| Q2-4 | impl-contract §4.1 / spec 附录 A 的种子 | 附录样例 `seed=2894113057` 是示意；`blake2b(digest_size=8)` 是 64 位无符号数 | 种子取完整 64 位整数；`600519|2026-11-24|quant/v1|3000` 的种子钉死在 `test_forecast.py` |
| Q2-5 | spec §3.4 “日线 < 60 根” | `attach_to_snapshot` 在 < 60 根时返回 `status="partial"`，`tech / forecast / fusion / scenario / ledger = None`，`levels / signals = []`，`backtest = {"status":"insufficient","minBars":450,"bars":N}`；**不再调用 Q1** | 与契约 §2「`partial` 时缺位子键为 None」一致；E 的“仅 callout(info)”分支读 `facts.forecast is None` 判定 |
| Q2-6 | impl-contract §2 `inputs` | quant.md 头部要写“600519 贵州茅台”，但契约 `inputs` 里没有标的信息 | `inputs` 额外带 `symbol` / `name`（只加不删）。注意：`name` 也进入接地语料，名称里的数字会成为合法数字来源（可接受） |
| Q2-7 | impl-contract §4.6 ledger `review` | 契约只列了 `p50 / p5 / p95`，E 的表格还需要“期限”文案 | 每行额外带 `label`（1周 / 1月 / 3月 / 6月）；同一 `(originDate, h)` 在多个版本里只复盘一次（取最新版本） |
| Q2-8 | spec §9.1 `quant.md` 样例 | 附录 A 的价格为 1 位小数，而 §8.4 要求 2 位 | 全部按 §8.4 的 2 位；`facts` 里的价格同样是 2 位，保证 `quant.md` 与 `facts` 逐位一致 |
| Q2-9 | `quant.md` 体积 | 完整数据（六策略 + 10 档梯 + 4 行复盘）实测 4.9 KB，余量 1.2 KB；超限时的省略顺序为 复盘 → 校准 → 近期信号 → 回测基准/等权明细 → 目标空间对照精简为 ±10% / ±20%（spec 只列到“回测摘要压到 6 行”，最后一级是本实现为保证“预测分位表 / 假设与口径永远保留”追加的） | 每一步都会在末尾写“（已按体积上限省略：…）” |
| Q2-10 | 估值维度 | M85（一致预期）尚未实施，估值维度只用 `pePercentile3y` + `peTtm>0`；真实数据下多数标的为“数据不足”，这是 R-11 已登记的预期行为 | M85 落地后在 `fusion.valuation_dim` 里补第二输入（一致目标价空间） |
| Q2-11 | 接线层需知 | `attach_to_snapshot(snapshot, bars, news, prior_ledgers)`：`news` 传 `snapshot["news"]`（dict）；`prior_ledgers` 为 `[{"version", "reportId", "rows"}]`，由接线层读最近 3 个非临时版本的 `quality_json["quant"]["ledger"]`。**注意**：`quality.quant.ledger` 存的应是 `facts.ledger.rows`（4 行冻结承诺），不是整个 `facts.ledger` | 在 `quality.quant` 组装处（E / 主线）按此取值 |
