"""校准自检：滚动起点覆盖率（spec §8.3；AC-RD-20）。"""

from __future__ import annotations

from quant_pack_fixtures import synthetic_bars

from app.services.quant import forecast as F


def _closes(count: int, seed: int = 5, **kwargs) -> list[float]:
    return [bar.close for bar in synthetic_bars(count, seed, **kwargs)]


def _calibrate(closes: list[float]) -> dict:
    return F.calibrate(closes, symbol="600519", last_date="2026-11-24", version="quant/v1")


def test_origins_follow_the_nominal_schedule():
    # 742 根、k=21：起点 250,260,…,720 共 48 个（与 spec 附录的名义起点一致）。
    origins = F.calibration_origins(742)
    assert origins[0] == 250 and origins[-1] == 720 and len(origins) == 48
    assert all(o + F.CALIB_H <= 741 for o in origins)


def test_engine_is_reasonably_calibrated_on_its_own_series():
    result = _calibrate(_closes(742))
    assert result["status"] == "ok" and result["origins"] == 48
    assert 65.0 <= result["cover80"] <= 92.0  # 固定种子，避免偶发
    assert result["verdict"] == "well" and result["text"] == "校准良好"
    assert result["cover50"] is not None


def test_insufficient_history_says_so_instead_of_guessing():
    result = _calibrate(_closes(300))  # 起点 250,260,270,280 → 4 个 < 12
    assert result["status"] == "insufficient"
    assert result["cover80"] is None and result["cover50"] is None and result["verdict"] is None
    assert result["text"] == "样本不足，不判断"


def test_verdict_thresholds():
    assert F._verdict(64.9)[0] == "narrow"
    assert F._verdict(65.0)[0] == "well"
    assert F._verdict(92.0)[0] == "well"
    assert F._verdict(92.1)[0] == "wide"
    assert F._verdict(64.9)[1] == "区间偏窄（低估风险）"


def test_calibration_is_deterministic():
    closes = _closes(742)
    assert _calibrate(closes) == _calibrate(closes)


def test_flat_series_has_no_usable_origins():
    assert _calibrate([10.0] * 742)["status"] == "insufficient"
