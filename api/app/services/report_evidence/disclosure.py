"""数据口径与合规声明章（spec §11.2 / §3.1 的 `disclosure`）。

这一章是 12 章里**唯一保证不降级**的章节（AC-PR-38）：两块内容完全由
`snapshot["sources"]` 与契约文案生成，不受任何数据源可用性影响，模型也写不进来。

三段长文案（评级定义 / 免责 / AI 披露 / 可复现性）的唯一真源是
`contracts/report_evidence.json` 的 `disclosure` 键——报告、HTML 导出、Markdown 导出
三处都读它，这样「报告里的免责声明和导出 HTML 里的不一致」这类事故不可能发生（AC-PR-39）。
"""

from __future__ import annotations

from typing import Any

from .common import DASH, callout, callout_title, contract, fit_caption, heading, metric, metrics_block, table

#: `snapshot["sources"]` 里我们认识的 provider 说明；认不出就照原样显示 title。
SOURCE_KIND_TEXT = {
    "S1": "行情快照",
    "S2": "日线序列",
    "S3": "财务数据",
    "S4": "本地量化计算",
}
DISCLOSURE_TITLE = "重要声明"


def disclosure_spec() -> dict[str, Any]:
    return contract().get("disclosure") or {}


def _source_rows(snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    """逐行来自 `snapshot["sources"]`：顺序、id、标题都照原样，不重排不合并。"""
    rows: list[dict[str, Any]] = []
    for source in snapshot.get("sources") or []:
        if not isinstance(source, dict):
            continue
        source_id = str(source.get("id") or "")
        rows.append(
            {
                "id": source_id,
                "publisher": str(source.get("publisher") or DASH)[:40],
                "asOf": str(source.get("retrievedAt") or source.get("publishedAt") or DASH)[:24],
                "kind": SOURCE_KIND_TEXT.get(source_id, str(source.get("title") or DASH)[:24]),
            }
        )
    return rows


def _delay_text(rows: list[dict[str, Any]]) -> str:
    """延迟一列：我们**不知道**的就说不知道，绝不填 0 假装实时。"""
    if not rows:
        return "本次无可用数据源"
    return "行情为准实时快照；财务与公告按其发布日，通常滞后 1 个交易日以上"


def _metrics(snapshot: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    labels = contract()["metricsLabels"]["disclosure"]
    as_of = str(snapshot.get("asOf") or "")[:19] or DASH
    return metrics_block(
        [
            metric(labels[0], str(len(rows)), "neutral"),
            metric(labels[1], as_of[:10], "neutral"),
            metric(labels[2], "准实时" if rows else DASH, "neutral"),
            metric(labels[3], "复权价·交易所本地日", "neutral"),
        ]
    )


def _sources_table(snapshot: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    caption = fit_caption(
        contract()["captions"]["disclosure"],
        f"共 {len(rows)} 个数据源",
        "逐行来自快照，不由模型撰写",
    )
    body = rows or [{"id": DASH, "publisher": "本次无可用数据源", "asOf": DASH, "kind": DASH}]
    return table(
        caption,
        [("id", "来源"), ("publisher", "提供方"), ("asOf", "截止时间"), ("kind", "口径")],
        body,
    )


def _rating_lines() -> list[str]:
    spec = disclosure_spec()
    return [f"{item['label']}：{item['range']}" for item in spec.get("ratingDefinitions") or []]


def _disclaimer_callout() -> dict[str, Any]:
    spec = disclosure_spec()
    blocks = _rating_lines()
    parts = [
        "【评级定义】" + "；".join(blocks) if blocks else "",
        "【免责声明】" + str(spec.get("disclaimer") or ""),
        "【AI 参与披露】" + str(spec.get("aiDisclosure") or ""),
        "【可复现性】" + str(spec.get("reproducibility") or ""),
    ]
    text = "\n".join(part for part in parts if part)
    return callout("info", DISCLOSURE_TITLE, text[:1200])


def build_disclosure_section(
    snapshot: dict[str, Any],
    *_unused: Any,
) -> tuple[list[Any], dict[str, str]]:
    """返回 (章内 blocks, interpretation 记录)。

    签名与另三章构造函数一致（第三个参数是模型块、第四个是 repairs），只是因为
    本章**不接受模型内容**而忽略它们——这样 `assemble_professional` 可以统一调用。
    """
    rows = _source_rows(snapshot)
    blocks: list[Any] = [
        heading(contract()["proSections"]["disclosure"]["title"]),
        _metrics(snapshot, rows),
        _sources_table(snapshot, rows),
        _disclaimer_callout(),
    ]
    return blocks, {"disclosure": "system"}


def disclosure_texts() -> dict[str, str]:
    """三段合规文案（导出侧必须逐字复用同一份，AC-PR-39）。"""
    spec = disclosure_spec()
    return {
        "disclaimer": str(spec.get("disclaimer") or ""),
        "aiDisclosure": str(spec.get("aiDisclosure") or ""),
        "reproducibility": str(spec.get("reproducibility") or ""),
    }


def missing_callout() -> dict[str, Any]:
    return callout("info", callout_title("missingMacro"), "本章数据源表为空，请检查快照是否完整。")


__all__ = [
    "DISCLOSURE_TITLE",
    "build_disclosure_section",
    "disclosure_spec",
    "disclosure_texts",
    "missing_callout",
]
