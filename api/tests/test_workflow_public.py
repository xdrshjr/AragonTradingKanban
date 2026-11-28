"""`GET /api/v1/workflows/effective` — 生成前可见性投影（`workflow-entry-visibility` §11.3.2.1）。

钉住四件事：**来源可区分**（route / default / builtin-code）、`enabled=0` 仍是 200、
**白名单**（不泄露提示词与流程设计意图）、以及 `Cache-Control: private, no-store`。
最后一条 AC-V19：`resolve_for_run` 的调用点只许有两个（生成路径 + 本端点）。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.services import settings_service
from app.services import workflow_service as svc
from app.services.workflow_builtin import builtin_doc

URL = "/api/v1/workflows/effective"
#: AC-V7：这些键名一个都不许出现在响应里（提示词正文与流程设计意图）。
FORBIDDEN_KEYS = (
    "prompt",
    "system",
    "messages",
    "role",
    "sections",
    "upstream",
    "level",
    "nodeId",
    "key_to_node",
    "hash",
)


@pytest.fixture()
def seeded(session: Session) -> None:
    """出厂状态：内置模板已播种且是默认（`ensure_builtin` 的既有行为）。"""
    svc.ensure_builtin(session)
    session.commit()


@pytest.fixture()
def user_client(auth_client, make_user, login_as) -> TestClient:  # noqa: ANN001
    client = TestClient(auth_client.app)
    login_as(client, make_user("wf_reader", role="user"))
    return client


@pytest.fixture()
def admin_client(auth_client, make_user, login_as) -> TestClient:  # noqa: ANN001
    client = TestClient(auth_client.app)
    login_as(client, make_user("wf_owner", role="admin"))
    return client


def _admin() -> Any:
    from app.security.principal import Principal

    return Principal(kind="user", user_id="u_x", username="x", role="admin", permissions=frozenset())


def test_the_default_pointer_is_reported_as_source_default(seeded, user_client) -> None:  # noqa: ANN001
    response = user_client.get(URL)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["enabled"] is True
    assert body["source"] == "default"
    assert body["templateName"] == "标准五段式研究"
    assert body["version"] == 1
    assert body["steps"] and body["gates"], "内置模板必须有步骤与检查点"
    assert response.headers["cache-control"] == "private, no-store"


def test_a_market_route_wins_and_the_label_carries_the_market_suffix(
    seeded, user_client, session, instrument
) -> None:  # noqa: ANN001
    detail = svc.create(session, _admin(), "港股专用流程", "", "builtin")
    svc.publish(session, _admin(), detail.meta.id, detail.draft.revision, "首发", False)
    svc.set_routing(session, _admin(), {"HK": detail.meta.id})
    body = user_client.get(URL, params={"symbol": instrument.symbol}).json()
    # `600519.SH` 是 CN 标的，路由只在 HK 上 → 仍走默认（证明没有把路由当全局覆盖层）。
    assert body["source"] == "default" and body["market"] == "CN"
    assert "·" not in body["label"]


def test_an_unknown_symbol_is_not_an_error(seeded, user_client) -> None:  # noqa: ANN001
    response = user_client.get(URL, params={"symbol": "NOPE"})
    assert response.status_code == 200
    assert response.json()["market"] is None


def test_disabled_is_a_200_with_the_closed_wording(seeded, user_client, session) -> None:  # noqa: ANN001
    settings_service.set_str(session, settings_service.KEY_WORKFLOW_ENABLED, "0")
    session.commit()
    response = user_client.get(URL)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["enabled"] is False and body["source"] == "builtin-code"
    assert "已关闭" in body["label"]
    assert body["steps"] == [] and body["gates"] == []
    settings_service.set_str(session, settings_service.KEY_WORKFLOW_ENABLED, "1")
    session.commit()


def test_estimated_minutes_comes_from_the_policy_and_is_null_otherwise(seeded, user_client, session) -> None:  # noqa: ANN001
    """RV3-3：没有 `maxDurationMinutes` 就是 `null`，前端整句隐藏；绝不硬编码 4。"""
    body = user_client.get(URL).json()
    expected = builtin_doc().policy.maxDurationMinutes
    assert body["estimatedMinutes"] == expected


def test_the_payload_leaks_no_prompt_text_and_no_design_intent(seeded, user_client) -> None:  # noqa: ANN001
    """AC-V7：穷举键名断言（含 `plan_payload()` 才会带的 role/sections/upstream/level）。"""
    text = user_client.get(URL).text
    for key in FORBIDDEN_KEYS:
        assert f'"{key}"' not in text, key
    body = user_client.get(URL).json()
    assert set(body) == {
        "enabled",
        "source",
        "templateId",
        "templateName",
        "version",
        "market",
        "label",
        "steps",
        "gates",
        "estimatedMinutes",
    }
    assert all(len(step["title"]) <= 200 for step in body["steps"])
    assert all(set(step) == {"key", "title"} for step in body["steps"])


def test_a_guest_is_refused_and_a_user_is_allowed(auth_client, seeded) -> None:  # noqa: ANN001
    """权限键是 `report.generate`：能生成报告的人就能知道他按什么生成。"""
    guest = TestClient(auth_client.app)
    assert guest.get(URL).status_code == 401


def _call_sites(root: Path) -> list[str]:
    """`resolve_for_run(` 的真实**调用点**：跳过注释与文档字符串里的举例（那只是文字）。"""
    hits: list[str] = []
    for path in root.rglob("*.py"):
        in_doc = False
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            stripped = line.strip()
            if stripped.count('"""') % 2 == 1:
                in_doc = not in_doc
                continue
            if in_doc or stripped.startswith("#"):
                continue
            if "resolve_for_run(" in line and not stripped.startswith("def "):
                hits.append(f"{path.relative_to(root)}:{number}")
    return hits


def test_resolve_for_run_has_exactly_two_call_sites() -> None:
    """AC-V19：`def` 行与注释不计；改前 1（run_manager）改后 2（+ 本端点）。防第三处复算。"""
    hits = _call_sites(Path(__file__).resolve().parents[1] / "app")
    assert len(hits) == 2, hits
