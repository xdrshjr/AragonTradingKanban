# E-RD-3 公告接口候选

- `ak.stock_individual_notice_report` 不存在（与 spec 一致）。
- 候选：`stock_notice_report(symbol='全部', date='20220511')`（按日全市场，不适合个股）、`stock_report_disclosure`、`stock_zh_a_disclosure_relation_cninfo`、**`stock_zh_a_disclosure_report_cninfo`**（可用）。
- 采用 `stock_zh_a_disclosure_report_cninfo(symbol='600519', market='沪深京', keyword='', category='', start_date='YYYYMMDD', end_date='YYYYMMDD')`。
- 列：`代码 / 简称 / 公告标题 / 公告时间 / 公告链接`；`公告时间` 仅到日（`2026-11-03`），适配层按当日中午 CST 记时间，使各时区下日期不漂移。
- 实测：31 天窗口返回 5 条（600519）；链接为 `http://www.cninfo.com.cn/new/disclosure/detail?...`（http，经 `clean_url` 允许）。
- **耗时约 10 s**（两次：9.9 / 10.0 s；内部先拉全市场 orgId 映射）。同样赶不上 8 s 预算。
- 结论：公告能做（spec 担心的“探不到就只做 news + research”不会发生）；公告占比分母 = 全部保留条目，仅当本次确实取到过公告行时才给数，否则 `—`。
