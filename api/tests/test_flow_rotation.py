"""行业轮动四象限用例（spec §8.3）：象限必须由**两个符号**决定。

象限的判据是「相对强度」与「相对强度 20 日变化」的正负组合，不是涨跌幅。
所以这组用例全部用构造序列，逐格验证四个符号象限；外部指数接口一律 monkeypatch，
不联网。
"""

from __future__ import annotations

import pytest

from app.services.flow import rotation as rotation_mod
from app.services.flow.rotation import (
    RS_WINDOW,
    quadrant_of,
    ratio_series,
    relative_strength,
    rotation_position,
)

# ── 象限符号方向 ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("rs", "change", "quadrant"),
    [
        (5.0, 2.0, "leading"),
        (5.0, -2.0, "weakening"),
        (-5.0, -2.0, "lagging"),
        (-5.0, 2.0, "improving"),
    ],
)
def test_quadrant_follows_the_two_signs(
    rs: float, change: float, quadrant: str
) -> None:
    """四格一一对应：正正→领先，正负→走弱，负负→落后，负正→改善。"""
    assert quadrant_of(rs, change) == quadrant


@pytest.mark.parametrize(
    ("rs", "change"),
    [(None, 1.0), (1.0, None), (None, None)],
)
def test_quadrant_is_none_when_an_input_is_missing(
    rs: float | None, change: float | None
) -> None:
    """缺输入就不给象限——猜一个默认值等于凭空造结论。"""
    assert quadrant_of(rs, change) is None


def test_zero_relative_strength_falls_out_of_leading() -> None:
    """0 不算「跑赢」：只有严格为正才是强势半区。"""
    assert quadrant_of(0.0, 1.0) == "improving"
    assert quadrant_of(0.0, -1.0) == "lagging"


# ── 相对强度符号方向 ───────────────────────────────────────────────────────


def test_relative_strength_positive_when_industry_outruns() -> None:
    """行业涨得比大盘快 → 相对强度为正（数值 = 比值变化，不是行业自身涨幅）。"""
    industry = [100.0] * RS_WINDOW + [120.0]
    benchmark = [100.0] * RS_WINDOW + [105.0]
    ratios = ratio_series(industry, benchmark)
    # 120/105 ÷ (100/100) - 1 = 14.2857%
    assert relative_strength(ratios) == pytest.approx(14.2857, abs=1e-3)


def test_relative_strength_negative_when_industry_lags() -> None:
    """行业跑输大盘 → 相对强度为负。"""
    industry = [100.0] * RS_WINDOW + [95.0]
    benchmark = [100.0] * RS_WINDOW + [105.0]
    value = relative_strength(ratio_series(industry, benchmark))
    assert value is not None and value < 0


def test_relative_strength_sign_flips_with_the_ratio() -> None:
    """同一对序列，交换分子分母后符号必须相反（方向性自证）。"""
    industry = [100.0] * RS_WINDOW + [120.0]
    benchmark = [100.0] * RS_WINDOW + [110.0]
    up = relative_strength(ratio_series(industry, benchmark))
    down = relative_strength(ratio_series(benchmark, industry))
    assert up is not None and down is not None
    assert up > 0 > down


def test_relative_strength_none_on_short_sample() -> None:
    assert relative_strength([1.0] * RS_WINDOW) is None


def test_ratio_series_aligns_to_shorter_tail() -> None:
    ratios = ratio_series([10.0, 20.0, 30.0], [10.0, 10.0])
    assert ratios == pytest.approx([2.0, 3.0])


# ── 端到端（假 provider）───────────────────────────────────────────────────


def _ramp(start: float, step: float, size: int) -> list[float]:
    return [start + index * step for index in range(size)]


def _accelerating(size: int = 120) -> list[float]:
    """先平、再缓涨、最后加速：后 20 日涨幅大于前 20 日，相对强度还在走强。"""
    out = [100.0] * 80
    out += [100.0 + index * 0.5 for index in range(1, 21)]
    out += [out[-1] + index * 2.0 for index in range(1, 21)]
    assert len(out) == size
    return out


def test_rotation_position_detects_leading_industry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """行业加速上行、大盘走平 → 相对强度为正且还在走强 → leading。"""
    industry = _accelerating()
    benchmark = [100.0] * 120
    monkeypatch.setattr(
        rotation_mod, "_industry_closes", lambda name: list(industry)
    )
    monkeypatch.setattr(
        rotation_mod, "_benchmark_closes", lambda: list(benchmark)
    )
    monkeypatch.setattr(
        rotation_mod,
        "_industry_momentum_rank",
        lambda name, own: {"industryMomentumRank": 1, "peerCount": 30},
    )
    monkeypatch.setattr(rotation_mod, "_peer_count", lambda name: 30)

    payload = rotation_position("600519", "白酒")
    assert payload is not None
    assert payload["quadrant"] == "leading"
    assert payload["industryMomentumPct"] > 0
    assert payload["industryMomentumRank"] == 1
    assert payload["peerCount"] == 30


def test_rotation_position_detects_weakening_industry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """行业仍跑赢，但相对强度在回落 → weakening（正是卖出信号那一格）。"""
    rise = _ramp(100.0, 2.0, 100)
    fade = _ramp(300.0, 0.1, 20)
    monkeypatch.setattr(
        rotation_mod, "_industry_closes", lambda name: rise + fade
    )
    monkeypatch.setattr(
        rotation_mod, "_benchmark_closes", lambda: [100.0] * 120
    )
    monkeypatch.setattr(
        rotation_mod,
        "_industry_momentum_rank",
        lambda name, own: {"industryMomentumRank": 3, "peerCount": 30},
    )
    monkeypatch.setattr(rotation_mod, "_peer_count", lambda name: 30)

    payload = rotation_position("600519", "白酒")
    assert payload is not None
    assert payload["industryMomentumPct"] > 0
    assert payload["industryMomentumChg"] < 0
    assert payload["quadrant"] == "weakening"


def test_rotation_position_returns_none_without_industry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rotation_mod, "_industry_closes", lambda name: [])
    assert rotation_position("600519", "不存在的行业") is None
    assert rotation_position("600519", "") is None


def test_rotation_position_returns_none_without_benchmark(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        rotation_mod, "_industry_closes", lambda name: _ramp(100.0, 1.0, 120)
    )
    monkeypatch.setattr(rotation_mod, "_benchmark_closes", lambda: [])
    assert rotation_position("600519", "白酒") is None


def test_rotation_position_never_raises_on_provider_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """外部接口抛异常必须收敛为 None，不能冒到调用方。"""

    def boom(name: str) -> list[float]:
        raise RuntimeError("接口炸了")

    monkeypatch.setattr(rotation_mod, "_industry_closes", boom)
    assert rotation_position("600519", "白酒") is None
