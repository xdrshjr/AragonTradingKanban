"""机构级 12 章的校验规则（spec §3.1 / §16.2 / AC-PR-2 / AC-PR-22 / AC-PR-35）。

**为什么是独立模块而不是塞进 `report_validator.py`**：设计文档 §16.2 把这几条校验
列在 `report_validator.py` 名下，但该文件实测已有 1210 行，而 `CLAUDE.md` 的硬阈值是
单文件 ≤800 行；把 60+ 行校验逻辑追加进去会让一项技术债变成两项。因此校验规则本体
住在这里，`report_validator` 只增加一行调用（记入 spec「实施过程发现的方案缺陷」）。

四条规则的共同原则：**只校验硬性块**（§3.1 的 `required` 列）。尽力块被预算裁剪时
`validate_doc` 仍必须通过（PR-P1-2），所以这里绝不把"敏感性矩阵缺失"判成错误。
"""

from __future__ import annotations

from typing import Any

#: §3.1 的硬性块：`required` 列里每一组都是「其中之一即可」（`|` 表示或）。
REQUIRED_BLOCKS: dict[str, tuple[tuple[str, ...], ...]] = {
    "thesis": (("execSummary",), ("metrics",)),
    "macro": (("metrics", "callout"),),
    "news": (("timeline",), ("callout",)),
    "fundamentals": (("metrics", "callout"), ("callout",)),
    "peers": (("table", "callout"),),
    "technicals": (("metrics",), ("table",), ("matrix", "callout"), ("callout",)),
    "valuation": (("table", "matrix", "callout"),),
    "flows": (("metrics", "callout"), ("callout",)),
    "outlook": (("chart", "callout"), ("metrics", "callout"), ("table", "callout")),
    "risks": (("table", "callout"), ("callout",)),
    "catalysts": (("timeline", "callout"), ("callout",)),
    "disclosure": (("table",), ("callout",)),
}

PROBABILITY_TOLERANCE = 1e-6
EXEC_SUMMARY_ITEMS = 3
#: 「硬性块不齐」的固定前缀。它不是文档错误，而是**覆盖度缺口**：
#: `report_validator` 据此前缀把它记进 `repairs` 而不是 `errors`，
#: 否则一份只是「模型少写一块」的报告会被判 failed（spec §3.2：诚实降级不等于失败）。
COVERAGE_PREFIX = "以下章节硬性块不齐"


def _blocks(section: dict[str, Any]) -> list[dict[str, Any]]:
    return [block for block in section.get("blocks") or [] if isinstance(block, dict)]


def _section_map(doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        str(section.get("id")): section
        for section in doc.get("sections") or []
        if isinstance(section, dict) and isinstance(section.get("id"), str)
    }


def missing_required_blocks(doc: dict[str, Any], depth_level: int) -> list[str]:
    """返回**硬性块不齐**的章 id 列表；`depth_level < 2` 一律返回空（向后兼容）。

    每章判定「每组至少命中一种块型」。缺一整章也算缺——但那一章缺的是硬性块，
    不是"尽力块被裁剪"，两者在 `professionalCoverage` 里分开计。
    """
    if depth_level < 2:
        return []
    sections = _section_map(doc)
    problems: list[str] = []
    for section_id, groups in REQUIRED_BLOCKS.items():
        section = sections.get(section_id)
        if section is None:
            problems.append(section_id)
            continue
        kinds = {str(block.get("type")) for block in _blocks(section)}
        if any(not (kinds & set(group)) for group in groups):
            problems.append(section_id)
    return problems


def matrix_label_problems(doc: dict[str, Any]) -> list[str]:
    """矩阵的 `rows` / `cols` 标签必须非空，且每个单元格的 `row`/`col` 必须能对上。"""
    problems: list[str] = []
    for section in doc.get("sections") or []:
        if not isinstance(section, dict):
            continue
        for block in _blocks(section):
            if block.get("type") != "matrix":
                continue
            title = str(block.get("title") or "")
            rows = [str(row) for row in block.get("rows") or []]
            cols = [str(col) for col in block.get("cols") or []]
            if not rows or not cols:
                problems.append(f"矩阵「{title}」缺少行或列标签")
                continue
            if any(not label.strip() for label in rows + cols):
                problems.append(f"矩阵「{title}」存在空标签")
                continue
            row_set, col_set = set(rows), set(cols)
            for cell in block.get("cells") or []:
                if not isinstance(cell, dict):
                    continue
                if str(cell.get("row")) not in row_set or str(cell.get("col")) not in col_set:
                    problems.append(f"矩阵「{title}」有单元格指向不存在的标签")
                    break
    return problems


def scenario_probability_problems(doc: dict[str, Any]) -> list[str]:
    """三情景概率之和必须为 1（容差 1e-6）；越界**报错**而不是静默修补（AC-PR-22）。

    只在 `scenario` 块声明了 2 条以上情景时才校验——单条情景没有"和"的语义。
    """
    problems: list[str] = []
    for section in doc.get("sections") or []:
        if not isinstance(section, dict):
            continue
        for block in _blocks(section):
            if block.get("type") != "scenario":
                continue
            rows = [row for row in block.get("scenarios") or [] if isinstance(row, dict)]
            if len(rows) < 2:
                continue
            total = 0.0
            for row in rows:
                value = row.get("probability")
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    problems.append("情景概率缺失或非数值")
                    break
                total += float(value)
            else:
                if abs(total - 1.0) > PROBABILITY_TOLERANCE:
                    problems.append(f"情景概率之和为 {total:.6f}，不等于 1")
    return problems


def exec_summary_problems(doc: dict[str, Any]) -> list[str]:
    """`execSummary` 必须 3 条理由 + 3 条风险（AC-PR-35）。"""
    problems: list[str] = []
    for section in doc.get("sections") or []:
        if not isinstance(section, dict):
            continue
        for block in _blocks(section):
            if block.get("type") != "execSummary":
                continue
            reasons = block.get("reasons") or []
            risks = block.get("risks") or []
            if len(reasons) != EXEC_SUMMARY_ITEMS:
                problems.append(f"执行摘要理由应为 {EXEC_SUMMARY_ITEMS} 条，实得 {len(reasons)}")
            if len(risks) != EXEC_SUMMARY_ITEMS:
                problems.append(f"执行摘要风险应为 {EXEC_SUMMARY_ITEMS} 条，实得 {len(risks)}")
            confidence = block.get("confidence")
            if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
                problems.append("执行摘要 confidence 缺失")
            elif not 0.0 <= float(confidence) <= 1.0:
                problems.append("执行摘要 confidence 越界")
    return problems


def professional_problems(doc: dict[str, Any], depth_level: int) -> list[str]:
    """四条规则合一，供 `report_validator.validate_doc` 一次调用。

    返回**错误**列表（非空 ⇒ 文档不合格）。`depth_level < 2` 时全部跳过：
    8 章 / 5 章报告没有四章新章，也没有执行摘要与共振矩阵。
    """
    if depth_level < 2:
        return []
    problems: list[str] = []
    missing = missing_required_blocks(doc, depth_level)
    if missing:
        problems.append(f"以下章节硬性块不齐：{', '.join(sorted(missing))}")
    problems.extend(matrix_label_problems(doc))
    problems.extend(scenario_probability_problems(doc))
    problems.extend(exec_summary_problems(doc))
    return problems


__all__ = [
    "EXEC_SUMMARY_ITEMS",
    "PROBABILITY_TOLERANCE",
    "REQUIRED_BLOCKS",
    "exec_summary_problems",
    "matrix_label_problems",
    "missing_required_blocks",
    "professional_problems",
    "scenario_probability_problems",
]
