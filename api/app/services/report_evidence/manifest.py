"""复现清单（spec §4.7 / R-17）：让任何人拿同一份快照复算出同一批量化产物。

**不写种子，只写种子的输入。** `forecast.make_seed(symbol, last_date, version, paths, salt)`
是这五个输入的确定性函数——把 `int` 写进报告是冗余的，而且会给「零新增字段」多开一个口子。
清单里记录输入四元组 + 校准侧的 `salt` 规则，读者照此重算即得同一 seed。

**边界必须写清**：可复现的是「给定同一份 `snapshot` 的量化产物」，不是「重新抓一遍行情
还能得到同样的数字」——后者由数据源决定，不在本系统控制内。这句边界会原样进入报告，
避免读者把清单当成「数据不会变」的承诺。

纯函数：只读快照与配置。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .common import table

#: `make_seed` 的输入（顺序即复算顺序）。
SEED_INPUTS: tuple[str, ...] = ("symbol", "lastBar", "version", "paths")
#: 校准侧的 salt 规则（`forecast.calibrate` 逐起点用 origin 序号做 salt）。
SALT_RULE = "按滚动起点序号（origin）逐次加盐"
REPRO_BOUNDARY = "可复现的是给定同一份快照的量化产物；重新抓取行情不在此承诺范围内。"
#: `report_*` 生效值里值得进清单的字段（越权读配置只在本模块发生）。
REPORT_KEYS: tuple[tuple[str, str], ...] = (
    ("report_depth_level", "深度档位"),
    ("report_pro_sensitivity_max_runs", "敏感性回测上限"),
    ("report_pro_event_study_min_n", "事件样本门槛"),
    ("report_pro_backtest_budget_sec", "回测预算（秒）"),
    ("report_min_reviews", "覆盖率样本门槛"),
    ("report_min_reviews_calibrated", "分箱校准门槛"),
)


def _settings() -> Any:
    """读配置；读不到就返回空映射（清单少几行，不让整块失败）。

    Returns:
        `Settings` 实例（pydantic 模型，**不是 `Mapping`**，取值必须走 `getattr`），
        或空 `dict` 表示读不到配置。上一个版本按 `Mapping` 取值，于是六行 `report_*`
        永远静默丢失——清单看起来「成功生成」，只是少了最关键的那几行（I-92 同类事故）。
    """
    try:
        from ...config import get_settings

        return get_settings()
    except Exception:  # noqa: BLE001 - 配置不可读时如实少列，不猜默认值
        return {}


def _seed_inputs(inputs: Mapping[str, Any]) -> list[dict[str, str]]:
    rows = []
    for key in SEED_INPUTS:
        value = inputs.get(key)
        rows.append({"key": key, "value": "—" if value in (None, "") else str(value)})
    rows.append({"key": "salt", "value": SALT_RULE})
    return rows


def build_manifest(snapshot: Mapping[str, Any] | None) -> dict[str, Any]:
    """产出复现清单（`TableBlock` 的 `key / value` 两列 + 不可得态）。

    Args:
        snapshot: run 快照；读 `quant.inputs`（种子输入）、`asOf`、`dataQuality.source`。

    Returns:
        `{available, reason, rows, boundary}`。`available=False` 时 `reason` 非空，
        且**不**给半张表——半张复现清单比没有更误导。

    Raises:
        无。
    """
    quant = (snapshot or {}).get("quant")
    inputs = quant.get("inputs") if isinstance(quant, Mapping) else None
    if not isinstance(inputs, Mapping) or not inputs.get("symbol"):
        return {
            "available": False,
            "reason": "量化输入缺位（无 symbol / 快照标识），本期无法给出复现清单",
            "rows": [], "boundary": REPRO_BOUNDARY,
        }
    rows = _seed_inputs(inputs)
    as_of = (snapshot or {}).get("asOf")
    if as_of:
        rows.append({"key": "asOf", "value": str(as_of)[:40]})
    source = ((snapshot or {}).get("dataQuality") or {}).get("source")
    if source:
        rows.append({"key": "数据来源", "value": str(source)[:40]})
    settings = _settings()
    for key, label in REPORT_KEYS:
        # `Settings` 是 pydantic 模型而非 `Mapping`：按 `getattr` 取，取不到即诚实跳过。
        value = (settings.get(key) if isinstance(settings, Mapping) else getattr(settings, key, None))
        if value is not None:
            rows.append({"key": label, "value": str(value)})
    return {"available": True, "reason": None, "rows": rows, "boundary": REPRO_BOUNDARY}


def manifest_block(facts: Mapping[str, Any]) -> dict[str, Any] | None:
    """把清单事实转成 `TableBlock`；不可得时返回 `None`（由软校验出 callout）。"""
    if not facts.get("available"):
        return None
    rows = [{"key": row["key"], "value": row["value"]} for row in facts.get("rows") or []]
    if not rows:
        return None
    detail = str(facts.get("boundary") or REPRO_BOUNDARY)
    return table(
        f"系统计算｜复现清单（{detail}）",
        [("key", "项目"), ("value", "取值")],
        rows,
    )


__all__ = [
    "REPORT_KEYS",
    "REPRO_BOUNDARY",
    "SALT_RULE",
    "SEED_INPUTS",
    "build_manifest",
    "manifest_block",
]
