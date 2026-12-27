"""交叉印证四态（spec §15.4）——唯一真源。

为什么住在 `agent/`：`agent/mock_runner.py` 要复用它来让示例模式与正式报告逐字
同源，而 `agent/` 不得反向依赖 `services/`（`tests/test_boundaries.py::
test_agent_never_imports_services`）。放在这一层后，依赖方向只剩
`services → agent` 一条（`services/report_indicator_studio.py` 直接 re-export），
于是「同一条判定式只有一份实现」与「层次边界」同时成立。

`divergence20` 正号＝价格强、资金弱，负号＝价格弱、资金强；`sentimentSpread`
正号＝风险偏好占优。**严禁**「同为正＝资金偏强」这类措辞——那会把背离线读反
（P0-2）。
"""

from __future__ import annotations

from typing import Any

CROSS_VALIDATION: dict[tuple[bool, bool], str] = {
    (True, False): "同向印证：风险偏好占优，且价量同向、资金未见撤离",
    (True, True): "同向印证：风险偏好占优，但价格强于资金，量能未跟上",
    (False, True): "相互矛盾：避险占优，且资金弱于价格，双重承压",
    (False, False): "相互矛盾：避险占优，但资金仍在价格之上，跌势缺乏量能确认",
}


def cross_validation(observations: dict[str, dict[str, Any]] | None) -> str | None:
    """按冻结观测定四态；缺任一条线时返回 `None`，不猜。

    Args:
        observations: `indicatorStudio.observations`（键为指标名，值为 `{current, ...}`）。

    Returns:
        四态之一的中文判断句；`sentimentSpread` 或 `divergence20` 缺 `current` 时为 `None`。
    """
    spread = (observations or {}).get("sentimentSpread") or {}
    divergence = (observations or {}).get("divergence20") or {}
    left, right = spread.get("current"), divergence.get("current")
    if left is None or right is None:
        return None
    return CROSS_VALIDATION[(left > 0, right > 0)]


__all__ = ["CROSS_VALIDATION", "cross_validation"]
