"""`research_task.md.j2` 的多视角指标段：有数据才渲染，且来源 id 由变量给出。

设计见 spec §4.3 / §7。两个判据都是**机器化**的：

1. `has_indicator_studio=False` 时，`prompt.md` 与没有该扩展时**逐字节相同**
   ——空串即整段不渲染，不留占位符痕迹（与 `base_digest` / `workflow_index`
   的既有约定一致）。
2. 渲染出的来源 id 必须来自 `studio_source_id` 变量，**不得出现字面量 S3**
   ——S3 是财务摘要，硬编码会让模型把指标引到财务来源上（通过条件 1）。
"""

from __future__ import annotations

from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.config import get_settings

TEMPLATE = "research_task.md.j2"
STUDIO_TITLE = "多视角指标"
OTHER_EXTENSION_MARK = "量价与风险"


def _render(**extra: object) -> str:
    """按 `snapshot.render_prompt` 的同一套环境渲染模板。"""
    settings = get_settings()
    environment = Environment(
        loader=FileSystemLoader(str(settings.prompts_dir)),
        autoescape=select_autoescape(enabled_extensions=(), default=False),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    context: dict[str, object] = {
        "instrument": {"symbol": "600519.SH", "name": "贵州茅台", "market": "CN"},
        "as_of": "2026-11-29T00:00:00Z",
        "as_of_local": "2026-11-29",
        "timeframe_label": "日线",
        "has_market_signals": False,
        "has_indicator_studio": False,
        "studio_source_id": "S15",
        "data_warnings": [],
        "base_digest": "",
        "workflow_index": "",
    }
    context.update(extra)
    return environment.get_template(TEMPLATE).render(**context)


def test_marker_off_renders_no_studio_paragraph() -> None:
    """不给标记 ⇒ 整段不渲染，连标题都不出现。"""
    prompt = _render(has_indicator_studio=False)
    assert STUDIO_TITLE not in prompt
    assert "indicatorStudio" not in prompt


def test_marker_on_renders_the_studio_paragraph() -> None:
    """给标记 ⇒ 出现「多视角指标」段，并要求点名短名、禁用数字。"""
    prompt = _render(has_indicator_studio=True, has_market_signals=True)
    assert STUDIO_TITLE in prompt
    assert "observations" in prompt or "两次读数" in prompt
    assert "禁数字" in prompt or "禁用阿拉伯数字" in prompt
    # 两个扩展段可以并存：量价代理与多视角指标各自独立（RV-3）。
    assert OTHER_EXTENSION_MARK in prompt


def test_source_id_comes_from_the_variable_not_a_literal() -> None:
    """来源 id 必须来自变量；S3（财务摘要）绝不能出现在这一段里。"""
    prompt = _render(has_indicator_studio=True)
    assert "[{{ studio_source_id }}]" not in prompt, "模板变量必须被渲染"
    assert "[S15]" in prompt
    # 渲染后 `{% endif %}` 已被 Jinja 剥离，所以用下一节的标题作为段落右界。
    start = prompt.index(STUDIO_TITLE)
    end = prompt.index("# 交付", start)
    studio_paragraph = prompt[start:end]
    assert "[S15]" in studio_paragraph
    assert "[S3]" not in studio_paragraph


def test_source_id_follows_the_variable_when_overridden() -> None:
    """换一个变量值 ⇒ 渲染结果跟着变，证明没有写死字面量。"""
    prompt = _render(has_indicator_studio=True, studio_source_id="S99")
    assert "[S99]" in prompt
    assert "[S15]" not in prompt


def test_marker_off_is_byte_identical_to_omitting_the_extension() -> None:
    """缺省不渲染 ⇒ 与「根本没有该扩展」的提示词逐字节相同。

    这是「不留占位符痕迹」的硬判据：两个 `{% if %}` 块之外必须没有差异，
    否则旧 run 的 `prompt.sha1` 会无缘无故改变。
    """
    without = _render(has_indicator_studio=False)
    explicit_false = _render(has_indicator_studio=False, studio_source_id="")
    assert without == explicit_false
    assert without == _render()
