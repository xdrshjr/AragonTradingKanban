"""公开只读守卫端点 `GET /api/v1/site/guard`（spec §27.3.6 / §27.3.7；AC-WX-1/2/13/17/19/20）。

口径要点：
- 端点**无身份**（微信里来的访客通常未登录），只吐一个布尔 + 两个排障字段；
- 「默认开启」的两层含义都要钉住：缺行 ⇒ 开启；**脏值也仍是开启**，只有明确的假值才关闭；
- `forcedAllow` 只改**有效值**，不改后台面板读到的库值（两者刻意不同口径）。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.services import settings_service

GUARD = "/api/v1/site/guard"
ADMIN = "/api/v1/admin"
KEY = settings_service.KEY_SITE_WECHAT_BLOCK


def _set_raw(session: Session, value: str) -> None:
    """直接写 KV 行（模拟"有人用 SQL 改过"的路径，绕开后台校验）。"""
    session.execute(
        text("INSERT INTO settings (key, value) VALUES (:k, :v) ON CONFLICT(key) DO UPDATE SET value = :v"),
        {"k": KEY, "v": value},
    )
    session.commit()


def _delete_row(session: Session) -> None:
    session.execute(text("DELETE FROM settings WHERE key = :k"), {"k": KEY})
    session.commit()


# ── AC-WX-1 · 全新库默认开启 ─────────────────────────────────────────────────


def test_default_enabled_on_an_empty_database(auth_client: TestClient) -> None:
    """AC-WX-1：不点任何按钮，微信里就按需求被拦（存储默认是 `"1"`）。"""
    response = auth_client.get(GUARD)
    assert response.status_code == 200, response.text
    assert response.json() == {"wechatBlockEnabled": True, "ttlSec": 5, "forcedAllow": False}


def test_the_endpoint_is_public_and_not_cached(auth_client: TestClient) -> None:
    """AC-WX-17：`public` = 不带任何 Cookie 也 200；并钉住 `no-store`。

    拦截页每 5 秒才读一次，中间任何一层缓存住这个值都会变成"开关点了没反应"。
    """
    response = TestClient(auth_client.app).get(GUARD)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    # 身份家族才是 `private, no-store`；这里是站点级只读值，与身份无关。
    assert "private" not in response.headers["cache-control"]


# ── AC-WX-2 · 关闭后有效值为假，后台读到的是库里的值 ────────────────────────


def test_admin_can_turn_it_off_and_the_endpoint_follows(auth_client: TestClient, make_user, login_as) -> None:  # noqa: ANN001
    """AC-WX-2：PATCH 之后端点立刻变 `false`（服务端每次请求读库，无需重启）。"""
    client = TestClient(auth_client.app)
    login_as(client, make_user("site_guard_admin", role="admin"))

    patched = client.patch(f"{ADMIN}/settings", json={"wechatBlockEnabled": False})
    assert patched.status_code == 200, patched.text
    assert patched.json()["wechatBlockEnabled"] is False

    assert auth_client.get(GUARD).json()["wechatBlockEnabled"] is False
    assert client.get(f"{ADMIN}/settings").json()["wechatBlockEnabled"] is False


# ── AC-WX-20 · 缺行 = 默认开启；脏值仍是开启 ────────────────────────────────


def test_deleting_the_row_returns_to_the_default(auth_client: TestClient, session: Session) -> None:
    """AC-WX-20：`DELETE` 那一行 ⇒ 回到「开启」（不是"关闭"、不是 500）。"""
    _set_raw(session, "0")
    assert auth_client.get(GUARD).json()["wechatBlockEnabled"] is False

    _delete_row(session)
    assert auth_client.get(GUARD).json()["wechatBlockEnabled"] is True


@pytest.mark.parametrize("raw", ["true", "TRUE", "yes", "on", " 1 ", "1", "anything-else"])
def test_dirty_values_are_still_enabled(auth_client: TestClient, session: Session, raw: str) -> None:
    """AC-WX-20（P1-2）：**只有明确的假值才算关闭**。

    `raw == "1"` 的写法会让手工写成 `"true"` 的库行静默变成"关闭"——与「默认开启」
    的需求口径相反，且没有任何日志。判据必须与默认值同向。
    """
    _set_raw(session, raw)
    assert auth_client.get(GUARD).json()["wechatBlockEnabled"] is True


@pytest.mark.parametrize("raw", ["0", "false", "FALSE", "no", "off", " Off "])
def test_only_explicit_false_values_disable_it(auth_client: TestClient, session: Session, raw: str) -> None:
    """显式说不才关闭：`0` / `false` / `no` / `off`，大小写与首尾空白都容忍。"""
    _set_raw(session, raw)
    assert auth_client.get(GUARD).json()["wechatBlockEnabled"] is False


# ── AC-WX-19 · 运维兜底可生效且可观测 ──────────────────────────────────────


def test_force_allow_flips_the_effective_value_only(  # noqa: ANN001
    auth_client: TestClient, make_user, login_as, monkeypatch
) -> None:
    """AC-WX-19：`WECHAT_GUARD_FORCE_ALLOW=1` ⇒ 有效值 `false` + `forcedAllow=true`，
    而后台面板仍显示库里的 `true`（两者刻意不同口径）。

    `get_settings()` 是 `@lru_cache(maxsize=1)`，`monkeypatch.setenv` **不会**改变已缓存的
    实例——必须 `setattr` 到实例上（先例 `api/tests/test_recovery.py:441`）。
    """
    admin = TestClient(auth_client.app)
    login_as(admin, make_user("site_guard_admin2", role="admin"))

    monkeypatch.setattr(get_settings(), "wechat_guard_force_allow", True, raising=False)
    body = auth_client.get(GUARD).json()
    assert body == {"wechatBlockEnabled": False, "ttlSec": 5, "forcedAllow": True}
    # 库里的值没有被兜底改掉：管理员在后台看到的仍是"开启"。
    assert admin.get(f"{ADMIN}/settings").json()["wechatBlockEnabled"] is True

    monkeypatch.setattr(get_settings(), "wechat_guard_force_allow", False, raising=False)
    assert auth_client.get(GUARD).json() == {"wechatBlockEnabled": True, "ttlSec": 5, "forcedAllow": False}


# ── 策略表：这一行必须真的登记为 public ─────────────────────────────────────


def test_the_policy_row_is_public() -> None:
    """AC-WX-17：未登记的路由会让进程起不来；登记成非 public 会让游客拿到 401。

    这里直接读策略表（部署脚本的 OpenAPI 自检只保证"路由存在"，不保证权限口径）。
    """
    from app.security.policy import POLICIES

    policy = POLICIES[("GET", f"{GUARD}")]
    assert policy.permission == "public"
