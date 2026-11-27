"""AC-RD-14/15：绩效指标手算；PSR / DSR 与**独立实现**的参考值一致到 1e-9；退化输入记缺值。

参考实现刻意不复用被测函数：Φ 用 `math.erf` 手写，Φ⁻¹ 用二分法，偏度 / 峰度用自己的循环。
"""

from __future__ import annotations

import math
import random

import pytest

from app.services.quant import perf_stats as ps


def ref_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def ref_inv_cdf(p: float) -> float:
    low, high = -12.0, 12.0
    for _ in range(300):
        mid = (low + high) / 2
        if ref_cdf(mid) < p:
            low = mid
        else:
            high = mid
    return (low + high) / 2


def ref_psr(returns: list[float], star: float) -> float:
    n = len(returns)
    mu = sum(returns) / n
    s_hat = mu / math.sqrt(sum((r - mu) ** 2 for r in returns) / (n - 1))
    m2 = sum((r - mu) ** 2 for r in returns) / n
    skew = sum((r - mu) ** 3 for r in returns) / n / m2 ** 1.5
    kurt = sum((r - mu) ** 4 for r in returns) / n / m2 ** 2
    denominator = math.sqrt(1 - skew * s_hat + (kurt - 1) / 4 * s_hat**2)
    return ref_cdf((s_hat - star) * math.sqrt(n - 1) / denominator)


def ref_sr0(sharpes: list[float]) -> float:
    k = len(sharpes)
    mu = sum(sharpes) / k
    variance = sum((s - mu) ** 2 for s in sharpes) / (k - 1)
    gamma = 0.5772156649015329
    return math.sqrt(variance) * ((1 - gamma) * ref_inv_cdf(1 - 1 / k) + gamma * ref_inv_cdf(1 - 1 / (k * math.e)))


def _returns(seed: int, count: int = 400, drift: float = 0.0006) -> list[float]:
    rng = random.Random(seed)
    return [rng.gauss(drift, 0.012) + (0.03 if rng.random() < 0.01 else 0.0) for _ in range(count)]


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_psr_matches_independent_reference(seed: int) -> None:
    returns = _returns(seed)
    assert ps.psr(returns) == pytest.approx(ref_psr(returns, 0.0), abs=1e-9)
    assert ps.psr(returns, 0.03) == pytest.approx(ref_psr(returns, 0.03), abs=1e-9)


@pytest.mark.parametrize("seed", [5, 6])
def test_dsr_matches_independent_reference(seed: int) -> None:
    returns = _returns(seed)
    trials = [ps.daily_sharpe(_returns(100 + i, drift=0.0002 * i)) for i in range(18)]
    assert ps.expected_max_sharpe(trials) == pytest.approx(ref_sr0(trials), abs=1e-9)
    assert ps.dsr(returns, trials) == pytest.approx(ref_psr(returns, ref_sr0(trials)), abs=1e-9)


def test_dsr_is_lower_than_psr_when_many_trials_have_dispersion() -> None:
    returns = _returns(9)
    trials = [ps.daily_sharpe(_returns(200 + i, drift=0.0004 * (i % 5))) for i in range(18)]
    assert ps.dsr(returns, trials) < ps.psr(returns)


def test_psr_degenerate_inputs_are_none_not_errors() -> None:
    assert ps.psr([0.01] * 59) is None            # T < 60
    assert ps.psr([0.0] * 100) is None            # 零波动
    assert ps.psr([0.01] * 100) is None
    assert ps.dsr([0.01] * 10, [0.1, 0.2]) is None


def test_psr_none_when_radicand_is_not_positive(monkeypatch: pytest.MonkeyPatch) -> None:
    returns = _returns(1)
    monkeypatch.setattr(ps, "_moments", lambda _r: (1000.0, 1.0))  # 1 - 1000·ŝ ≤ 0
    assert ps.psr(returns) is None


def test_expected_max_sharpe_zero_without_trial_dispersion() -> None:
    assert ps.expected_max_sharpe([0.1] * 18) == 0.0
    assert ps.expected_max_sharpe([0.1]) == 0.0


def test_summarize_matches_hand_calculation() -> None:
    stats = ps.summarize([0.1, -0.1, 0.1])
    assert stats["cumRet"] == pytest.approx(8.9)
    assert stats["maxDd"] == pytest.approx(-10.0)
    assert stats["sharpe"] == pytest.approx((0.1 / 3) / math.sqrt(0.0266666666667 / 2) * math.sqrt(252))
    assert stats["cagr"] == pytest.approx((1.089 ** (252 / 3) - 1) * 100)
    downside = math.sqrt(0.01 / 3)
    assert stats["sortino"] == pytest.approx((0.1 / 3) / downside * math.sqrt(252))
    assert stats["calmar"] == pytest.approx(stats["cagr"] / 10.0)


def test_summarize_edge_cases() -> None:
    assert ps.summarize([])["sharpe"] is None
    flat = ps.summarize([0.0] * 10)
    assert flat["sharpe"] is None and flat["sortino"] is None and flat["calmar"] is None
    assert flat["cumRet"] == 0 and flat["maxDd"] == 0


def test_drawdowns_start_from_initial_capital() -> None:
    assert ps.drawdowns([0.9, 0.99, 1.1]) == [pytest.approx(-0.1), pytest.approx(-0.01), 0.0]


def test_split_in_out_is_seventy_thirty() -> None:
    inside, outside = ps.split_in_out([0.0] * 552)
    assert (len(inside), len(outside)) == (386, 166)


def test_trade_stats() -> None:
    trades = [ps.Trade(0, 5, 0.1), ps.Trade(6, 9, -0.05), ps.Trade(10, 20, 0.2),
              ps.Trade(21, 30, 0.01), ps.Trade(31, 40, -0.02), ps.Trade(41, None, 0.03)]
    stats = ps.trade_stats(trades)
    assert stats["trades"] == 5 and stats["openTrade"] is True
    assert stats["winRate"] == pytest.approx(60.0)
    assert stats["profitFactor"] == pytest.approx(0.31 / 0.07)
    assert stats["avgHold"] == pytest.approx((5 + 3 + 10 + 9 + 9) / 5)


def test_win_rate_needs_five_closed_trades() -> None:
    stats = ps.trade_stats([ps.Trade(0, 1, 0.1), ps.Trade(2, 3, 0.1)])
    assert stats["winRate"] is None and stats["profitFactor"] is None
