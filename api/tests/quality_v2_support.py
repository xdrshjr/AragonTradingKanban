"""`test_quality_v2*.py` 两个文件的共用常量与助手（**不含 `test_` 函数**，pytest 不会收集它）。

为什么单独一个模块：原本 878 行的 `test_quality_v2.py` 越过 `CLAUDE.md` §二 的
单文件 800 行阈值（`scripts/check-code-budget.mjs` 本轮把 `api/tests` 也纳入扫描后
机器化拦住）。拆分按职责走 —— 校准层/漂移/三域并行与 RV-1 只标不改/边界护栏分成
两个测试文件，共用的常量、助手与补丁只留一份真源，避免第二份副本漂移。
"""

from __future__ import annotations

from typing import Any

from quant_pack_fixtures import NEWS_OK, SNAPSHOT, stub_technical, synthetic_bars

from app.services.quant import forecast as F
from app.services.quant import runtime as runtime_mod

VERSION = "quant/v1"
INSTRUMENT = SNAPSHOT["instrument"]


def _closes(count: int = 742, seed: int = 0, **kwargs: Any) -> list[float]:
    return [bar.close for bar in synthetic_bars(count, seed, **kwargs)]


def _forecast(closes: list[float], paths: int = 1000, **kwargs: Any) -> dict:
    result = F.build_forecast(
        closes, symbol="600519", last_date="2026-11-24", paths=paths, version=VERSION, **kwargs
    )
    assert result is not None
    return result


def stub_technical_patch(monkeypatch) -> None:
    """把 `quant.runtime._load_technical` 换成桩，让 `build_quant_pack` 不碰真实行情源。

    两个测试模块的 `stubbed` 夹具都只是转调这一份实现（pytest 只从**本模块**的命名空间
    发现夹具，所以夹具必须写在测试模块里；逻辑本体留在这里一份）。
    """
    monkeypatch.setattr(runtime_mod, "_load_technical", lambda: stub_technical)


def _pack(paths: int = 300) -> dict:
    return runtime_mod.build_quant_pack(
        instrument=INSTRUMENT, bars=synthetic_bars(742, 0), snapshot=SNAPSHOT,
        news=NEWS_OK, prior_ledgers=None, paths=paths,
    )
