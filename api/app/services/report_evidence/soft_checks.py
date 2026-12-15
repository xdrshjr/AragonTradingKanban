"""三类软失败校验（spec §3.2 / R-12）：自洽 / 校准 / 复现。

**为什么单独一个文件**：`report_validator.py` 实测 1258 行，早已越过 `CLAUDE.md` 的 800 行
阈值；上一轮正是为此把证据装配整段抽成 `stage.py`。把三类软校验继续堆进那个文件，
等于重复一遍刚被纠正过的做法。本文件因此承载全部实现，`report_validator.py` 只加一次调用。

**什么是「软失败」**：校验不通过时**不**让整份报告失败，而是降级成一条 `callout`。
这继承上一轮 D-23 的教训——把「某块不齐」当成文档错误，会把「少一块」放大成「没有报告」。
真正的硬校验（结构、接地、schema）仍在 `report_validator.py` 里，本文件不碰。

三条校验各自的判定来源：

| 校验 | 来源 | 不通过时 |
|---|---|---|
| 自洽 | `consistency.audit_consistency` | `warn` callout 列出矛盾项 |
| 校准 | `quant.calibration` 事实 | `info` callout 说明不可得原因与门槛 |
| 复现 | `facts.inputs` 与 `report_*` 生效值 | `info` callout 指出缺哪几项 |

纯函数：只读 `doc` 与 `snapshot`，不碰 DB、不发网络请求。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .common import calibration_usable, callout, quant_facts, sanitize_reason
from .consistency import AUDIT_RULES, audit_consistency

#: 一致性检查通过时展示的标题；读者据此知道系统**确实检查过**。
PASSED_TITLE = "一致性检查通过"
FAILED_TITLE = "跨章一致性告警"
CALIBRATION_TITLE = "预测校准"
REPRO_TITLE = "复现清单"
#: 本模块追加的 callout 标题集合：只用于**识别自己的块**以便幂等重跑。
SOFT_TITLES = frozenset({PASSED_TITLE, FAILED_TITLE, CALIBRATION_TITLE, REPRO_TITLE})

#: 复现清单必备的输入项（`make_seed` 的四元组 + 数据快照标识）。
REQUIRED_REPRO_KEYS = ("symbol", "lastBar", "version", "paths")


def _consistency_blocks(snapshot: Mapping[str, Any], doc: Mapping[str, Any]) -> list[dict[str, Any]]:
    """自洽审计：有矛盾列矛盾，无矛盾也要一条「已通过 N 项」。"""
    audit = audit_consistency(doc, snapshot)
    if not audit["available"]:
        return [callout("info", PASSED_TITLE, f"{sanitize_reason(audit.get('reason'))}，未判为通过")]
    blocking = [item for item in audit["findings"] if item["risk"] in ("P0", "P1")]
    notes = [item for item in audit["findings"] if item["risk"] == "info"]
    blocks: list[dict[str, Any]] = []
    if blocking:
        level = "warn" if any(item["risk"] == "P0" for item in blocking) else "info"
        text = "；".join(sanitize_reason(item["text"]) for item in blocking[:4])
        blocks.append(callout(level, FAILED_TITLE, text))
    else:
        blocks.append(
            callout(
                "insight", PASSED_TITLE,
                f"已通过 {len(AUDIT_RULES)} 项一致性检查"
                "（摘要 / 情景 / 展望 / 裁决互不矛盾）。",
            )
        )
    blocks.extend(callout("info", FAILED_TITLE, sanitize_reason(item["text"])) for item in notes[:2])
    return blocks


def _calibration_blocks(facts: Mapping[str, Any]) -> list[dict[str, Any]]:
    """校准：不可得时把门槛与缺口写清楚（「距下一档还差 N 个样本」）。"""
    calibration = facts.get("calibrationDepth")
    if not isinstance(calibration, Mapping):
        # 回退到滚动自检的 `calibration`：老快照（与 8 章路径）只有它。
        # 它的 `status != "ok"` 等价于「样本不足」，同样要说清门槛。
        legacy = facts.get("calibration")
        if isinstance(legacy, Mapping) and legacy.get("status") == "ok":
            return []
        if isinstance(legacy, Mapping) and legacy.get("text"):
            return [callout("info", CALIBRATION_TITLE, sanitize_reason(legacy["text"]))]
        return [callout("info", CALIBRATION_TITLE, "校准数据缺位，本期未给出校准结论")]
    # 门槛缺口是读者最需要的信息（「还差几个样本才有曲线」），因此即便
    # `reason` 已自带 n 与门槛，也把「还差几个」显式补一句。

    if calibration_usable(facts):
        return []
    reason = sanitize_reason(calibration.get("reason"))
    samples, need = calibration.get("samples"), calibration.get("minSamples")
    gap = ""
    if isinstance(samples, int) and isinstance(need, int) and need > samples:
        gap = f"（距门槛还差 {need - samples} 个样本）"
    return [callout("info", CALIBRATION_TITLE, f"{reason}{gap}")]


def _missing_repro(facts: Mapping[str, Any], inputs: Mapping[str, Any]) -> list[str]:
    missing = [key for key in REQUIRED_REPRO_KEYS if inputs.get(key) in (None, "")]
    if not facts.get("forecast"):
        missing.append("forecast")
    return missing


def _repro_blocks(snapshot: Mapping[str, Any], facts: Mapping[str, Any]) -> list[dict[str, Any]]:
    """复现：缺项就点名，齐了不额外占版面（清单表由 `manifest.py` 负责）。"""
    quant = snapshot.get("quant") if isinstance(snapshot.get("quant"), Mapping) else {}
    inputs = quant.get("inputs") if isinstance(quant.get("inputs"), Mapping) else {}
    missing = _missing_repro(facts, inputs)
    if not missing:
        return []
    return [
        callout(
            "info", REPRO_TITLE,
            sanitize_reason(f"复现清单缺少 {'、'.join(missing)}，本期无法完整复算量化产物"),
        )
    ]


def run_all(
    doc: Mapping[str, Any],
    snapshot: Mapping[str, Any] | None,
    repairs: list[str] | None = None,
) -> list[dict[str, Any]]:
    """跑三类软校验，返回应追加到报告末尾的 `callout` 块。

    Args:
        doc: 报告文档（自洽审计读 `rating` 与 `execSummary` 块）。
        snapshot: run 快照；缺位时返回空列表（没有量化事实就没什么可校验的）。
        repairs: 降级记录，供 `quality` 展示；可为 `None`。

    Returns:
        块列表，顺序为「自洽 → 校准 → 复现」。空列表表示三项都没意见。

    Raises:
        无。任一子校验异常都被吞掉并记进 `repairs`——软校验失败不该让文档失败。
    """
    if not isinstance(snapshot, Mapping) or not isinstance(snapshot.get("quant"), Mapping):
        return []
    facts = quant_facts(dict(snapshot))
    blocks: list[dict[str, Any]] = []
    for name, build in (
        ("自洽", lambda: _consistency_blocks(snapshot, doc)),
        ("校准", lambda: _calibration_blocks(facts)),
        ("复现", lambda: _repro_blocks(snapshot, facts)),
    ):
        try:
            blocks.extend(build())
        except Exception as exc:  # noqa: BLE001 - 软校验是增强，失败只记一笔
            if repairs is not None:
                repairs.append(f"{name}校验降级：{type(exc).__name__}")
    return blocks


__all__ = ["CALIBRATION_TITLE", "FAILED_TITLE", "PASSED_TITLE", "REPRO_TITLE", "run_all"]

def _section(doc: Mapping[str, Any], section_id: str) -> dict[str, Any] | None:
    for section in doc.get("sections") or []:
        if isinstance(section, dict) and section.get("id") == section_id:
            return section
    return None


def apply_to_doc(
    doc: dict[str, Any],
    snapshot: Mapping[str, Any] | None,
    repairs: list[str] | None = None,
) -> int:
    """把三类软校验的结果追加到 `disclosure` 章，返回追加的块数。

    追加而不是替换：`disclosure` 章已有的免责声明与数据来源说明是硬性块，
    软校验只是补充说明，覆盖它们会让报告少两块。

    Args:
        doc: 报告文档（就地追加）。
        snapshot: run 快照。
        repairs: 降级记录。

    Returns:
        实际追加的块数；0 表示三项都无意见（或没有量化事实）。
    """
    blocks = run_all(doc, snapshot, repairs)
    section = _section(doc, "disclosure") or _section(doc, "risks")
    if section is None:
        return 0
    current = section.get("blocks")
    if not isinstance(current, list):
        return 0
    # 幂等（AC-RD-22）：`validate_doc` 可能对同一文档跑两遍，重跑必须先摘掉上一轮
    # 自己追加的块，否则每跑一遍就多三条 callout，读者会以为系统报了三次警。
    kept = [
        block for block in current
        if not (isinstance(block, dict) and block.get("type") == "callout"
                and block.get("title") in SOFT_TITLES)
    ]
    section["blocks"] = [*kept, *blocks]
    return len(blocks)
