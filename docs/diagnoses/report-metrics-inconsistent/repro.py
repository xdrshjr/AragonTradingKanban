#!/usr/bin/env python
"""三处「报告页指标口径自相矛盾」的最小本地复现（只读，不写库、不联网）。

用法（在仓库根目录）：
    python docs/diagnoses/report-metrics-inconsistent/repro.py

复现内容：
  A. 追问可用性把「引擎能力」和「账号权限（ask.deep）」合成一个布尔；
  B. professionalCoverage 把只含 callout 的降级章算成 100% 覆盖，
     且 quality.missingSections 与 professionalCoverage.missing 不是同一个口径；
  C. 置信度分解把百分比当 0–1 用、并读旧 calibration 而不是 calibrationDepth，
     导致「校准数据不可得」的同页仍写「区间校准 100.0%」。

对应线上证据（2026-12 实测，报告 4ea1775b45dd437e819adb660d685e8f）见 analysis.md。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "api"))

from app.schemas.report import FULL_SECTION_ORDER, FULL_SECTION_ORDER_V2  # noqa: E402
from app.services.report_evidence import (  # noqa: E402
    exec_summary,
    flows_blocks,
    professional,
    sections,
)


def part_a() -> None:
    """A：guest 有「引擎已就绪」，但追问面板说「生成引擎未就绪」。"""
    print("=" * 72)
    print("Bug A：顶栏「引擎已就绪」 vs 追问面板「生成引擎未就绪」")
    print("=" * 72)
    permissions = json.loads((ROOT / "contracts" / "permissions.json").read_text(encoding="utf-8"))
    guest_perms = set(permissions["roles"]["guest"])
    user_perms = set(permissions["roles"]["user"]) - {"@guest"} | {
        p for p in permissions["roles"]["user"] if not p.startswith("@")
    }
    # 线上 /capabilities 对游客返回 agentMode=real、features.askDeep=true（见 analysis.md）。
    caps = {"agentMode": "real", "features": {"askDeep": True}}
    for who, perms in (("游客", guest_perms), ("登录用户", user_perms)):
        can_deep_ask = "ask.deep" in perms
        ask_deep_enabled = caps["features"]["askDeep"] is True and can_deep_ask
        # RunStatusBadge.tsx:132-137：非管理员只要 agentMode=real 就渲染「引擎已就绪」。
        top_badge = "引擎已就绪" if caps["agentMode"] == "real" else "其它"
        # AskPanel.tsx:167-170：deepAvailable=false 就渲染 copy.ask.deepUnavailable。
        panel_text = "深度追问暂停中（生成引擎未就绪…）" if not ask_deep_enabled else "可用"
        print(f"{who}: 拥有 ask.deep={can_deep_ask} → features.askDeep={ask_deep_enabled}")
        print(f"    顶栏徽标 = 「{top_badge}」 | 追问面板 = 「{panel_text}」")
    print("结论：引擎 agentMode=real 时，游客因缺少 ask.deep 权限而 deepAvailable=false，")
    print("      面板却把原因说成「生成引擎未就绪」；顶栏仍说「引擎已就绪」。")


def part_b() -> None:
    """B：缺 2 章却显示「覆盖 100%」，且两处 missing 列表不一致。"""
    print()
    print("=" * 72)
    print("Bug B：覆盖 100% vs 缺 2 章 / missing 两套口径")
    print("=" * 72)
    doc = {
        "sections": [
            {
                "id": sid,
                "title": sid,
                "blocks": [{"type": "paragraph", "text": "x"}]
                * professional.EXPECTED_REQUIRED.get(sid, 1),
            }
            for sid in FULL_SECTION_ORDER_V2
        ]
    }
    by_id = {s["id"]: s for s in doc["sections"]}
    # 复刻线上 NVDA v16 的最终文档形态：
    by_id["macro"]["blocks"] = [
        {"type": "callout", "tone": "info", "title": "宏观数据样本不足", "text": "…"}
    ]
    by_id["peers"]["blocks"] = [
        {"type": "callout", "tone": "info", "title": "同业可比公司数据不可得", "text": "…"}
    ]
    flows_blocks_list = flows_blocks.build_flows_section(None, market="US")
    by_id["flows"]["blocks"] = flows_blocks_list

    outcome = professional.ProfessionalOutcome(active=True, missing=["macro", "peers"])
    coverage = professional.coverage_payload(doc, outcome)
    print("professionalCoverage =")
    print(json.dumps(coverage, ensure_ascii=False, indent=2))
    print()
    print("flows 不可得时 build_flows_section 返回块类型：",
          [b.get("type") for b in flows_blocks_list])
    flagged = len(flows_blocks_list) == 1 and flows_blocks_list[0].get("type") == "callout"
    print("  → _install_professional_sections 判缺条件（len==1 且 callout）结果：", flagged,
          "（length=2，flows 因此没进 missing）")

    # 复刻 quality.missingSections 的来源：模型交付的原始 8 章文档（无 macro/peers/flows/disclosure），
    # ensure_sections(level=2) 在装配前就把这四个章 id 记进了 missing，之后装配补上也没回改。
    model_doc = {
        "sections": [{"id": sid, "title": sid, "blocks": []} for sid in FULL_SECTION_ORDER]
    }
    missing_ahead = sections.ensure_sections(model_doc, depth_level=2)
    print("ensure_sections(level=2) 在装配前记录的 missingSections（线上值）=", missing_ahead)
    print()
    print("两处 missing： professionalCoverage.missing =", coverage["missing"],
          " vs quality.missingSections =", missing_ahead)
    print("覆盖度徽标：可见文本由 score=%.1f 渲染 → 「覆盖 %d%%」" % (
        coverage["score"], round(coverage["score"] * 100)))
    print("            title 由 sectionsPresent=%d/12 + missing 渲染 → 「覆盖 12/12 章 · 缺：macro、peers」"
          % coverage["sectionsPresent"])


def part_c() -> None:
    """C：置信度依据写「区间校准 100.0%」，同页正文却说校准数据不可得。"""
    print()
    print("=" * 72)
    print("Bug C：头部「区间校准 100.0%」 vs 正文「校准数据不可得」")
    print("=" * 72)
    snapshot = {
        "quant": {
            "facts": {
                # fusion.coverage 是百分数（fusion.py:234 round(coverage * 100.0, 1)）
                "fusion": {"coverage": 64.0},
                # 旧键：滚动起点自检，status ok，80% 名义层实际覆盖 93.8%（forecast.calibrate）
                "calibration": {"status": "ok", "cover80": 93.8, "cover50": 60.4},
                # 新键：复盘台账校准，线上明确 available=false（无到期复盘记录）
                "calibrationDepth": {
                    "available": False,
                    "reason": "无已到期的复盘记录，暂不给出校准结论",
                    "samples": 0,
                    "minSamples": 8,
                },
                "walkforward": {"oosConcatenated": {"sharpe": 0.29}},
            }
        }
    }
    parts = exec_summary.confidence_parts(snapshot)
    confidence = exec_summary.compute_confidence(parts)
    basis = exec_summary.confidence_basis(parts)
    print("snapshot 原始值： fusion.coverage=64.0(%), calibration.cover80=93.8(%), "
          "calibrationDepth.available=False")
    print("confidence_parts =", parts)
    print("compute_confidence =", confidence)
    print("confidence_basis  =", basis)
    print()
    print("矛盾：原始覆盖率 64.0% 被 _ratio(64.0, 1.0) 饱和成 100%；")
    print("      cover80=93.8 被 _ratio(93.8, 0.8) 饱和成 100%，且没看 calibrationDepth.available=False。")
    print("      线上同一文档据此渲染 aria-label「置信度 82%（高）：…区间校准 100.0%…」，")
    print("      disclosure 章同时有「预测校准：无已到期的复盘记录…」和")
    print("      「跨章一致性告警：置信度未与校准对照（校准数据不可得）」。")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    part_a()
    part_b()
    part_c()
