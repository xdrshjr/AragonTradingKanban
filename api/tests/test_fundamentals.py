"""基本面包用例（spec §9）：三表不插值、杜邦恒等式、盈利质量三阈值边界。

全部用例**不联网**：`statements_from_frame` 是纯函数，直接喂构造的 DataFrame；
外部接口那一层只验证「失败收敛为 None」这一条契约。
"""

from __future__ import annotations

import pandas as pd
import pytest

from app.services.fundamentals import build_fundamentals
from app.services.fundamentals.dupont import dupont
from app.services.fundamentals.peers import (
    is_clean_peer,
    nearest_peers,
    quantiles_for,
)
from app.services.fundamentals.quality import (
    ACCRUAL_RATIO_CEILING,
    CFO_TO_NI_FLOOR,
    RECEIVABLE_GAP_CEILING,
    accrual_ratio,
    cfo_to_net_income,
    earnings_quality,
    receivable_vs_revenue_growth,
)
from app.services.fundamentals.tables import (
    period_label,
    statements_from_frame,
    year_over_year,
)


def make_frame(rows: dict[str, list[float | None]], columns: list[str]) -> pd.DataFrame:
    """按「指标 → 各期数值」构造接口形状（列名是 `YYYYMMDD`）。"""
    records = [
        {"选项": "常用指标", "指标": label, **dict(zip(columns, values, strict=True))}
        for label, values in rows.items()
    ]
    return pd.DataFrame(records)


PERIODS = ["20251231", "20241231", "20231231", "20221231"]


def base_rows() -> dict[str, list[float | None]]:
    return {
        "营业总收入": [400.0, 320.0, 260.0, 200.0],
        "归母净利润": [100.0, 80.0, 60.0, 40.0],
        "经营现金流量净额": [60.0, 70.0, 50.0, 30.0],
        "股东权益合计(净资产)": [500.0, 450.0, 400.0, 350.0],
        "净资产收益率(ROE)": [20.0, 17.8, 15.0, 11.4],
        "资产负债率": [50.0, 50.0, 50.0, 50.0],
        "息税前利润率": [30.0, 30.0, 30.0, 30.0],
        "所得税/利润总额": [20.0, 20.0, 20.0, 20.0],
        "营业总收入增长率": [25.0, 23.0, 30.0, None],
        "归属母公司净利润增长率": [25.0, 33.0, 50.0, None],
    }


# ── 三表：结构与不插值 ──────────────────────────────────────────────────────


def test_statements_keep_every_period_and_never_interpolate() -> None:
    """缺失报告期留 None，不补齐、不插值；coverage 如实下降。"""
    rows = base_rows()
    rows["经营现金流量净额"] = [60.0, None, 50.0, 30.0]
    payload = statements_from_frame(make_frame(rows, PERIODS), limit=4)

    assert payload is not None
    periods = payload["periods"]
    assert len(periods) == 4
    assert periods[1]["ocf"] is None, "缺失期必须留空，不能插值"
    assert periods[0]["ocf"] == 60.0
    assert periods[2]["ocf"] == 50.0
    # 一期 6 项里缺 1 项 → coverage = 23/24（存储时保留 4 位）
    assert payload["coverage"] == pytest.approx(23 / 24, abs=1e-4)


def test_statements_return_none_when_no_recognisable_columns() -> None:
    frame = pd.DataFrame([{"选项": "常用指标", "指标": "营业总收入"}])
    assert statements_from_frame(frame) is None


def test_statements_derive_total_assets_from_identity() -> None:
    """总资产由净资产/(1-负债率) 还原，并显式标记为派生值。"""
    payload = statements_from_frame(make_frame(base_rows(), PERIODS), limit=1)
    latest = (payload or {})["periods"][0]
    assert latest["totalAssets"] == pytest.approx(1000.0)
    assert latest["totalAssetsDerived"] is True


def test_year_over_year_is_none_on_non_positive_base() -> None:
    assert year_over_year(10.0, 0.0) is None
    assert year_over_year(10.0, -5.0) is None
    assert year_over_year(120.0, 100.0) == pytest.approx(20.0)


def test_period_label_marks_annual_vs_quarter() -> None:
    assert period_label("20251231") == "2025年报"
    assert period_label("20260930") == "2026Q3"


# ── 杜邦：恒等式 ───────────────────────────────────────────────────────────


def test_dupont_three_factor_identity_holds() -> None:
    """三因子乘积必须等于「净利率 × 周转率 × 权益乘数」本身。"""
    statements = statements_from_frame(make_frame(base_rows(), PERIODS))
    payload = dupont(statements)
    latest = payload["latest"]

    expected = (
        latest["netMargin"]
        * latest["assetTurnover"]
        * latest["equityMultiplier"]
    )
    assert latest["roeThreeFactor"] == pytest.approx(expected)
    # 净利率 25% × 周转 0.4 × 权益 2.0 = 20.0，与报表 ROE 同量级
    assert latest["netMargin"] == pytest.approx(25.0)
    assert latest["assetTurnover"] == pytest.approx(0.4)
    assert latest["equityMultiplier"] == pytest.approx(2.0)
    assert latest["roeThreeFactor"] == pytest.approx(20.0)
    assert latest["roeReported"] == pytest.approx(20.0)


def test_dupont_five_factor_adds_tax_and_ebit_layers() -> None:
    statements = statements_from_frame(make_frame(base_rows(), PERIODS))
    latest = dupont(statements)["latest"]
    # 税负 0.8 × EBIT margin 30% × 0.4 × 2.0 = 19.2
    assert latest["taxBurden"] == pytest.approx(0.8)
    assert latest["ebitMargin"] == pytest.approx(30.0)
    assert latest["roeFiveFactor"] == pytest.approx(19.2)


def test_dupont_missing_input_gives_none_not_zero() -> None:
    """缺一项因子必须是 None——写 0 会被读成「没有负债」。"""
    rows = base_rows()
    rows["息税前利润率"] = [None, None, None, None]
    rows["所得税/利润总额"] = [None, None, None, None]
    latest = dupont(statements_from_frame(make_frame(rows, PERIODS)))["latest"]
    assert latest["ebitMargin"] is None
    assert latest["roeFiveFactor"] is None
    assert latest["roeThreeFactor"] is not None, "三因子不受 EBIT 缺失影响"


def test_dupont_reports_unavailable_without_statements() -> None:
    payload = dupont(None)
    assert payload["available"] is False
    assert payload["reason"]
    assert payload["periods"] == []


def test_dupont_drivers_names_leverage_when_leverage_moves_most() -> None:
    rows = base_rows()
    rows["资产负债率"] = [80.0, 50.0, 50.0, 50.0]
    payload = dupont(statements_from_frame(make_frame(rows, PERIODS)))
    assert "权益乘数" in payload["drivers"]


# ── 盈利质量：三阈值边界 ───────────────────────────────────────────────────


def quality_statements(
    *, cfo: float, net_profit: float, total_assets: float = 1000.0
) -> dict:
    period = {
        "period": "20251231",
        "netProfit": net_profit,
        "ocf": cfo,
        "totalAssets": total_assets,
        "revenue": 400.0,
    }
    return {"periods": [period, dict(period), dict(period)]}


@pytest.mark.parametrize(
    ("ratio", "flagged"),
    [(0.79, True), (0.80, False), (0.81, False)],
)
def test_cfo_to_net_income_boundary(ratio: float, flagged: bool) -> None:
    """阈值本身不告警（`< 0.8` 才举手），边界两侧行为必须相反。"""
    payload = cfo_to_net_income(quality_statements(cfo=ratio, net_profit=1.0)["periods"])
    assert payload["value"] == pytest.approx(ratio)
    assert payload["flag"] is flagged
    assert payload["verdict"]
    if flagged:
        assert "含金量偏低" in payload["verdict"]


@pytest.mark.parametrize(
    ("net_profit", "cfo", "flagged"),
    [(160.0, 50.0, True), (150.0, 50.0, False), (100.0, 0.0, False)],
)
def test_accrual_ratio_boundary(
    net_profit: float, cfo: float, flagged: bool
) -> None:
    """`(净利-CFO)/总资产`：0.10 恰好不告警，超过才告警。"""
    payload = accrual_ratio(
        quality_statements(cfo=cfo, net_profit=net_profit)["periods"]
    )
    expected = (net_profit - cfo) / 1000.0
    assert payload["value"] == pytest.approx(expected)
    assert payload["flag"] is flagged
    assert payload["flag"] is (expected > ACCRUAL_RATIO_CEILING)


def test_receivable_growth_gap_boundary() -> None:
    """应收增速 - 营收增速：0.15 恰好不告警，0.16 告警。"""
    def periods(gap: float) -> list[dict]:
        return [
            {
                "accountsReceivable": 100.0 * (1 + 0.30 + gap),
                "accountsReceivablePrior": 100.0,
                "revenueYoy": 30.0,
            }
        ]

    exact = receivable_vs_revenue_growth(periods(0.15))
    assert exact["value"] == pytest.approx(RECEIVABLE_GAP_CEILING)
    assert exact["flag"] is False

    over = receivable_vs_revenue_growth(periods(0.16))
    assert over["flag"] is True
    assert "收入质量存疑" in over["verdict"]


def test_receivable_growth_is_none_without_receivable_balance() -> None:
    """本仓库数据源没有应收余额，必须留空而不是反推一个数。"""
    payload = receivable_vs_revenue_growth([{"revenueYoy": 30.0}])
    assert payload["value"] is None
    assert payload["flag"] is False
    assert payload["verdict"] == "输入项缺失，未评估"


def test_earnings_quality_flags_low_cash_conversion() -> None:
    statements = quality_statements(cfo=0.5, net_profit=1.0)
    payload = earnings_quality(statements)
    assert payload["available"] is True
    assert payload["cfoToNi"]["flag"] is True
    assert any("含金量偏低" in text for text in payload["flags"])
    assert CFO_TO_NI_FLOOR == 0.8


def test_earnings_quality_without_statements_is_unavailable() -> None:
    payload = earnings_quality(None)
    assert payload["available"] is False
    assert payload["reason"]
    assert payload["flags"] == []


# ── 同业：剔除规则与分位 ───────────────────────────────────────────────────


def test_clean_peer_rejects_st_and_suspended() -> None:
    assert is_clean_peer("贵州茅台", 1500.0, 1e6) is True
    assert is_clean_peer("ST 长油", 3.0, 1e6) is False
    assert is_clean_peer("某某退", 1.0, 1e6) is False
    assert is_clean_peer("停牌股", 0.0, 0.0) is False


def test_nearest_peers_sorts_by_market_cap_distance() -> None:
    subject = {"symbol": "600519", "marketCap": 2000.0}
    rows = [
        {"symbol": "600519", "marketCap": 2000.0},
        {"symbol": "A", "marketCap": 2100.0},
        {"symbol": "B", "marketCap": 5000.0},
        {"symbol": "C", "marketCap": 1900.0},
    ]
    chosen = nearest_peers(rows, subject, max_peers=2)
    assert [row["symbol"] for row in chosen] == ["A", "C"]


def test_quantiles_premium_uses_peer_median() -> None:
    subject = {"pe": 30.0, "pb": 6.0, "ps": None}
    peers = [{"pe": 10.0, "pb": 2.0}, {"pe": 20.0, "pb": 4.0}]
    payload = quantiles_for(subject, peers)
    assert payload["pe"] == pytest.approx(1.0)
    assert payload["premium"] == pytest.approx(30.0 / 15.0 - 1.0)
    assert payload["ps"] is None


# ── 包入口永不抛 ───────────────────────────────────────────────────────────


def test_build_fundamentals_never_raises_on_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """所有数据通道都失败时仍返回结构化结果，不抛异常。"""

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("接口炸了")

    monkeypatch.setattr(
        "app.services.fundamentals.tables._load_frame", boom
    )
    monkeypatch.setattr("app.services.fundamentals.peers.build_peers", boom)
    payload = build_fundamentals("600519", market="CN")

    assert payload["available"] is False
    assert payload["statements"] is None
    assert payload["peers"] is None
    assert "三表趋势" in payload["missing"]
    assert payload["reason"]


def test_build_fundamentals_reports_non_a_share_as_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.services.fundamentals.tables._load_frame", lambda *a, **k: None
    )
    monkeypatch.setattr(
        "app.services.fundamentals.peers.build_peers", lambda *a, **k: None
    )
    payload = build_fundamentals("00700.HK", market="HK")
    assert payload["available"] is False
    assert payload["dupont"] is None
    assert payload["quality"] is None
