"""哪些块是“系统拼装的”（spec §4.1 / §10.2）：幂等拼装与模型评分视图共用同一份判据。

识别永远**限定在对应章节内**——模型在别的章写同名块不会被误吞（`report_market_signals`
限定在 `thesis` 同理）。系统块没有额外字段可打标（schema 禁止），所以靠结构特征识别：

- `table`：`caption` 以 `系统计算｜` 开头；`chart`：`title` 以同一前缀开头；
- `metrics`：label 序列等于契约里该章的固定序列；
- 系统小标题（要点时间线 / 近期信号 / 策略回测）及其紧随的块；
- `outlook` 里的 `scenario`（数值由引擎写，模型只贡献 assumptions）与“分位情景｜”段落；
- 系统 callout：标题在 `systemCallouts` 内。
"""

from __future__ import annotations

from typing import Any

from .common import caption_prefix, contract
from .interpretation import is_falsifier_heading


def _system_headings() -> set[str]:
    return set(contract()["systemHeadings"].values())


def _paired_headings() -> set[str]:
    """后面紧跟一个系统块的小标题（`策略回测` 是独立分隔，后面跟的是解读块，不成对）。"""
    headings = contract()["systemHeadings"]
    return {headings["timeline"], headings["signals"]}


def _system_callout_titles() -> set[str]:
    return set(contract()["systemCallouts"].values())


def is_system_block(block: Any, section_id: str) -> bool:
    """不含“跟随系统小标题的块”——那一类由 `split_system_blocks` 成对处理。

    ★本轮（spec §11.1 / PR-P1-5 / AC-PR-48）：`matrix` 与 `execSummary` **一律**判为
    系统块。它们没有可靠的“前缀/标题”特征可用（`matrix.title` 是业务标题，
    `execSummary` 根本没有标题），一旦走模型内容路径就会被接地校验批量替换为 `—`
    甚至整块剪掉：`thesis` 章首块会在没有任何报错的情况下消失。
    """
    if not isinstance(block, dict):
        return False
    kind, prefix = block.get("type"), caption_prefix()
    if kind in ("matrix", "execSummary"):
        return True
    if kind == "table":
        return str(block.get("caption") or "").startswith(prefix)
    if kind == "chart":
        return str((block.get("chart") or {}).get("title") or "").startswith(prefix)
    if kind == "metrics":
        labels = [item.get("label") for item in block.get("items") or [] if isinstance(item, dict)]
        return labels == contract()["metricsLabels"].get(section_id)
    if kind == "heading":
        return block.get("text") in _system_headings()
    if kind == "callout":
        return block.get("title") in _system_callout_titles()
    if kind == "scenario":
        return section_id == "outlook"
    if kind == "paragraph":
        return section_id == "outlook" and str(block.get("text") or "").startswith(contract()["scenarioNotePrefix"])
    return False


def split_system_blocks(blocks: list[Any], section_id: str) -> tuple[list[Any], list[Any]]:
    """返回 (模型/普通块, 系统块)。系统小标题连同其后一个块一起算系统块。"""
    plain: list[Any] = []
    system: list[Any] = []
    index = 0
    while index < len(blocks):
        block = blocks[index]
        if isinstance(block, dict) and block.get("type") == "heading" and block.get("text") in _paired_headings():
            system.append(block)
            following = blocks[index + 1] if index + 1 < len(blocks) else None
            if isinstance(following, dict) and following.get("type") in ("timeline", "bullets"):
                system.append(following)
                index += 1
            index += 1
            continue
        # 证伪条件的 heading+bullets 不是“纯系统块”，由 interpretation 层摘出；这里原样保留给它。
        if is_falsifier_heading(block):
            plain.append(block)
        elif is_system_block(block, section_id):
            system.append(block)
        else:
            plain.append(block)
        index += 1
    return plain, system


def strip_system_blocks(blocks: list[Any], section_id: str) -> list[Any]:
    """模型评分视图：剔除系统块，保留模型本人写的（含解读块、证伪条件）。"""
    return split_system_blocks(blocks, section_id)[0]
