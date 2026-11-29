"""相对估值位置（spec §4.8 / R-1；AC-D-11）。

`_derive_valuation()` 曾有一条**不可达分支**：`pe` 先被赋 `None`，分支体内又赋 `None`，
于是 `percentile` 永远是 `None`，估值维度在每份报告里都判「数据不足」。本轮把死分支
删掉，改用 `relativePosition`（最新收盘价在自身三年区间里的位置）作为代理量。

这三条用例分别守住三件事：死分支不再回来、`pe` 恒缺时仍能算、融合层认代理量。
"""

from __future__ import annotations

from app.services import snapshot as S
from app.services.quant import fusion as F


def test_relative_position_computed_from_price_without_pe():
    """`pe` 恒 `None` 时 `relativePosition` 仍可算：价格分位不依赖盈利数据。"""
    closes = [float(value) for value in range(100, 140)]
    position = S._relative_position(closes, 135.0)
    assert position is not None
    assert 90.0 <= position <= 100.0


def test_relative_position_refuses_short_history():
    """不足 31 个收盘价不产出分位：一个月的分位是噪声，不是结论。"""
    closes = [float(value) for value in range(100, 130)]
    assert S._relative_position(closes, 129.0) is None
    assert S._relative_position([], None) is None


def test_valuation_dim_falls_back_to_proxy_instead_of_none():
    """只有 `relativePosition` 时返回**带 proxy 标记**的结论，而不是「数据不足」。"""
    dim = F.valuation_dim({"valuation": {"peTtm": None, "pePercentile3y": None,
                                         "relativePosition": 18.0}})
    assert dim["available"] is True
    assert dim["proxy"] is True
    assert dim["score"] == 2
    assert "非 PE 分位" in dim["basis"]


def test_valuation_dim_prefers_real_pe_percentile_when_present():
    """有真实 PE 分位时优先用它，且不打代理标记。"""
    dim = F.valuation_dim({"valuation": {"peTtm": 12.0, "pePercentile3y": 75.0,
                                         "relativePosition": 10.0}})
    assert dim["available"] is True
    assert dim["proxy"] is False
    assert dim["score"] == -1
    assert "PE" in dim["basis"]


def test_proxy_dimension_votes_at_a_discount():
    """代理维度按比例降权：它仍能影响结论，但不能单独主导结论（R-1 第 3 点）。"""
    proxy_dim = {"weight": 0.15, "proxy": True}
    real_dim = {"weight": 0.15, "proxy": False}
    assert F._effective_weight(proxy_dim) == 0.15 * F.PROXY_WEIGHT_DISCOUNT
    assert F._effective_weight(real_dim) == 0.15
    assert F.PROXY_WEIGHT_DISCOUNT < 1.0


def test_valuation_unavailable_only_when_both_sources_missing():
    """两个来源都缺才判不可得——这是唯一合理的 `available=False`。"""
    dim = F.valuation_dim({"valuation": {"peTtm": None, "pePercentile3y": None}})
    assert dim["available"] is False
    assert dim["score"] is None
