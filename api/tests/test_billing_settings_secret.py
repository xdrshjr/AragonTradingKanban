"""网关密钥的 write-only 机制（spec §28.4.2 / D-28-9，AC-328b / AC-328d / AC-329）。

这是全模块**风险最高**的一处（R-2：密钥泄露 = 别人能伪造到账通知）。四条判据：

* **写进去能读到副作用**，但**出参里没有任何可还原密钥的字段**。
* **空串 = 保持不变**（不是清空）—— 否则管理员改网关地址时会顺手清掉密钥。
* **审计 `detail` 不含密钥值**（只记 `set`/`unset`）。
* **`admin` 不能经通用的 `PATCH /admin/settings` 改计费字段**（P1-4 的越权面）。
"""

from __future__ import annotations

import pytest

from app.models import AuditLog
from app.services import settings_service

ADMIN = "/api/v1/admin/billing"
SETTINGS = "/api/v1/admin/settings"

SECRET = "zpay-secret-value-0123456789"


def _admin(auth_client, make_user, login_as):  # noqa: ANN001, ANN202
    client = auth_client.__class__(auth_client.app)
    login_as(client, make_user("gw_admin", role="admin"))
    return client


def _root(auth_client, make_user, login_as, engine):  # noqa: ANN001, ANN202
    from sqlalchemy import update
    from sqlalchemy.orm import sessionmaker

    from app.models import User

    with sessionmaker(bind=engine)() as db:
        db.execute(update(User).where(User.role == "root").values(must_change_password=0))
        db.commit()
    client = auth_client.__class__(auth_client.app)
    response = client.post("/api/v1/auth/login", json={"username": "jdqqjr", "password": "13519126390"})
    assert response.status_code == 200, response.text
    return client


# ── AC-329：出参不含密钥 ─────────────────────────────────────────────────────


def test_settings_response_never_contains_the_key(auth_client, make_user, login_as, engine) -> None:  # noqa: ANN001
    """AC-329：出参只有 `zpayKeySet` / `zpayKeyMasked`，没有任何可还原密钥的字段。"""
    root = _root(auth_client, make_user, login_as, engine)
    written = root.patch(f"{ADMIN}/settings", json={"zpayKey": SECRET})
    assert written.status_code == 200, written.text

    body = root.get(f"{ADMIN}/settings").json()
    assert SECRET not in written.text
    assert SECRET not in str(body)
    assert "zpayKey" not in body
    assert body["zpayKeySet"] is True
    assert body["zpayKeyMasked"] == f"****{SECRET[-4:]}"


def test_masked_value_hides_short_secrets_entirely(auth_client, make_user, login_as, engine) -> None:  # noqa: ANN001
    """不足 8 位时只回 `****`：短密钥往往本身就是弱密钥，露末 4 位等于露一半。"""
    root = _root(auth_client, make_user, login_as, engine)
    root.patch(f"{ADMIN}/settings", json={"zpayKey": "abc"})
    assert root.get(f"{ADMIN}/settings").json()["zpayKeyMasked"] == "****"


def test_unset_key_reports_false_and_empty_mask(auth_client, make_user, login_as, engine) -> None:  # noqa: ANN001
    root = _root(auth_client, make_user, login_as, engine)
    body = root.get(f"{ADMIN}/settings").json()
    assert body["zpayKeySet"] is False and body["zpayKeyMasked"] == ""


# ── AC-328d：空串 = 保持不变 ────────────────────────────────────────────────


def test_empty_string_keeps_the_existing_key(auth_client, make_user, login_as, engine) -> None:  # noqa: ANN001
    """AC-328d 前半：传 `zpayKey=""` → **不改变**已存密钥。"""
    root = _root(auth_client, make_user, login_as, engine)
    root.patch(f"{ADMIN}/settings", json={"zpayKey": SECRET})
    response = root.patch(f"{ADMIN}/settings", json={"zpayKey": ""})
    assert response.status_code == 200
    body = response.json()
    assert body["zpayKeySet"] is True
    assert body["zpayKeyMasked"] == f"****{SECRET[-4:]}"


def test_rotating_other_fields_does_not_clear_the_key(auth_client, make_user, login_as, engine) -> None:  # noqa: ANN001
    """管理员只改网关地址时，密钥必须活着（这是"留空即保持不变"的真实场景）。"""
    root = _root(auth_client, make_user, login_as, engine)
    root.patch(f"{ADMIN}/settings", json={"zpayKey": SECRET, "zpayPid": "P-1"})
    response = root.patch(f"{ADMIN}/settings", json={"zpayGateway": "https://pay.example.com"})
    assert response.status_code == 200
    assert response.json()["zpayKeySet"] is True
    assert response.json()["zpayGateway"] == "https://pay.example.com"


# ── AC-328d 后半：审计只记 set/unset ────────────────────────────────────────


def test_audit_records_only_set_or_unset_never_the_value(
    auth_client, make_user, login_as, engine
) -> None:  # noqa: ANN001
    """AC-328d 后半 + AC-329 第二条：审计 `detail` 里不含密钥值。"""
    from sqlalchemy import select
    from sqlalchemy.orm import sessionmaker

    root = _root(auth_client, make_user, login_as, engine)
    root.patch(f"{ADMIN}/settings", json={"zpayKey": SECRET})

    with sessionmaker(bind=engine)() as db:
        rows = list(
            db.execute(select(AuditLog).where(AuditLog.action == "billing.gateway.update")).scalars()
        )
    assert rows, "网关设置变更必须留审计"
    detail = rows[-1].detail_json or ""
    assert SECRET not in detail
    assert '"from": "unset"' in detail or '"from":"unset"' in detail
    assert '"to": "set"' in detail or '"to":"set"' in detail


def test_audit_detail_never_carries_the_key_on_rotation(
    auth_client, make_user, login_as, engine
) -> None:  # noqa: ANN001
    """轮换（已 set → 再 set）也只记 `set → set`。"""
    from sqlalchemy import select
    from sqlalchemy.orm import sessionmaker

    root = _root(auth_client, make_user, login_as, engine)
    root.patch(f"{ADMIN}/settings", json={"zpayKey": "first-secret-value-1"})
    root.patch(f"{ADMIN}/settings", json={"zpayKey": "second-secret-value-2"})
    with sessionmaker(bind=engine)() as db:
        rows = list(
            db.execute(select(AuditLog).where(AuditLog.action == "billing.gateway.update")).scalars()
        )
    joined = " ".join(row.detail_json or "" for row in rows)
    assert "first-secret-value-1" not in joined
    assert "second-secret-value-2" not in joined


# ── AC-328b：admin 不能经通用设置改计费字段 ─────────────────────────────────


def test_admin_cannot_patch_billing_fields_through_generic_settings(
    auth_client, make_user, login_as, session
) -> None:  # noqa: ANN001
    """★AC-328b：`admin` 用 `PATCH /admin/settings {"billingProvider":"zpay"}` → 422。

    这条守的是 P1-4 的越权面：通用设置由 `admin.settings.manage` 守护，而 admin 持有它。
    若计费键能从这里写进去，root 专属就只是文案。
    """
    admin = _admin(auth_client, make_user, login_as)
    before = settings_service.billing_provider(session)
    response = admin.patch(SETTINGS, json={"billingProvider": "zpay"})
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "invalid_setting"
    assert response.json()["error"]["detail"]["field"] == "billingProvider"
    session.expire_all()
    assert settings_service.billing_provider(session) == before == "mock"


@pytest.mark.parametrize(
    "payload",
    [
        {"zpayKey": "leak"},
        {"zpayPid": "P"},
        {"zpayGateway": "https://evil.test"},
        {"billingOrdersEnabled": False},
        {"zpayPayAlipay": False},
    ],
)
def test_every_billing_field_is_refused_on_the_generic_endpoint(
    auth_client, make_user, login_as, payload: dict
) -> None:  # noqa: ANN001
    admin = _admin(auth_client, make_user, login_as)
    response = admin.patch(SETTINGS, json=payload)
    assert response.status_code == 422, response.text


def test_generic_settings_still_accepts_its_own_fields(auth_client, make_user, login_as) -> None:  # noqa: ANN001
    """拒绝计费字段**不能**顺手把通用设置也拒了（回归护栏）。"""
    admin = _admin(auth_client, make_user, login_as)
    response = admin.patch(SETTINGS, json={"defaultDailyReport": 5})
    assert response.status_code == 200, response.text
    assert response.json()["defaultDailyReport"] == 5


def test_generic_settings_get_does_not_expose_billing_fields(
    auth_client, make_user, login_as
) -> None:  # noqa: ANN001
    """通用设置**不**含计费字段（P1-4 的另一半）。

    出参模型 `SettingsOut` 是固定字段的：计费值的唯一读口是 root 专属的
    `GET /admin/billing/settings`。把计费键混进通用设置会让"谁能看网关配置"
    失去边界 —— 写被拒绝、读却能看见，仍然是一次权限面泄漏。
    """
    admin = _admin(auth_client, make_user, login_as)
    body = admin.get(SETTINGS).json()
    for field in ("billingProvider", "zpayKey", "zpayPid", "zpayGateway", "zpayKeySet"):
        assert field not in body, field


# ── 权限：root 专属 ────────────────────────────────────────────────────────


def test_admin_is_forbidden_on_gateway_endpoints(auth_client, make_user, login_as) -> None:  # noqa: ANN001
    """AC-328：`admin` 调 `GET/PATCH /admin/billing/settings` → 403。"""
    admin = _admin(auth_client, make_user, login_as)
    assert admin.get(f"{ADMIN}/settings").status_code == 403
    assert admin.patch(f"{ADMIN}/settings", json={"zpayPid": "P"}).status_code == 403


def test_admin_can_reach_the_other_billing_tabs(auth_client, make_user, login_as) -> None:  # noqa: ANN001
    """`admin.billing.manage` 覆盖概览/套餐/订阅/订单（只有网关是 root）。"""
    admin = _admin(auth_client, make_user, login_as)
    for path in ("overview", "plans", "subscriptions", "orders"):
        assert admin.get(f"{ADMIN}/{path}").status_code == 200, path


def test_root_can_read_and_write_gateway_settings(auth_client, make_user, login_as, engine) -> None:  # noqa: ANN001
    root = _root(auth_client, make_user, login_as, engine)
    assert root.get(f"{ADMIN}/settings").status_code == 200
    assert root.patch(f"{ADMIN}/settings", json={"zpayPid": "P-ROOT"}).status_code == 200


def test_plain_user_is_forbidden_everywhere_in_admin_billing(auth_client, make_user, login_as) -> None:  # noqa: ANN001
    user = make_user("plain_billing_user")
    client = auth_client.__class__(auth_client.app)
    login_as(client, user)
    for path in ("overview", "plans", "subscriptions", "orders", "settings"):
        assert client.get(f"{ADMIN}/{path}").status_code == 403, path


# ── 切换真支付的一致性（§28.2.9）───────────────────────────────────────────


def test_switching_to_zpay_without_credentials_is_refused(
    auth_client, make_user, login_as, engine, session
) -> None:  # noqa: ANN001
    """不允许"显示已切真、实际下不了单"的半状态（R-10）。"""
    root = _root(auth_client, make_user, login_as, engine)
    response = root.patch(f"{ADMIN}/settings", json={"billingProvider": "zpay"})
    assert response.status_code == 503, response.text
    assert response.json()["error"]["code"] == "billing_gateway_incomplete"
    session.expire_all()
    assert settings_service.billing_provider(session) == "mock", "拒绝后不得留在半状态"


def test_missing_list_drives_the_front_end_hint(
    auth_client, make_user, login_as, engine, monkeypatch: pytest.MonkeyPatch
) -> None:  # noqa: ANN001
    """`missing` 是前端提示的唯一来源（哪一项没配就直接显示哪一项）。"""
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "public_base_url", "", raising=False)
    root = _root(auth_client, make_user, login_as, engine)
    root.patch(f"{ADMIN}/settings", json={"zpayPid": "P-1"})
    body = root.get(f"{ADMIN}/settings").json()
    assert "zpayKey" in body["missing"]
    assert "publicBaseUrl" in body["missing"]
    assert "zpayPid" not in body["missing"]


def test_switching_to_zpay_with_full_config_succeeds(
    auth_client, make_user, login_as, engine, monkeypatch: pytest.MonkeyPatch
) -> None:  # noqa: ANN001
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "public_base_url", "https://trading.test", raising=False)
    root = _root(auth_client, make_user, login_as, engine)
    response = root.patch(
        f"{ADMIN}/settings",
        json={"zpayPid": "P-1", "zpayKey": SECRET, "billingProvider": "zpay"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["billingProvider"] == "zpay"
    assert response.json()["missing"] == []


def test_orders_toggle_switch_is_audited(auth_client, make_user, login_as, engine) -> None:  # noqa: ANN001
    """`billing.orders.toggle` 是独立的审计动作（附录 C）。"""
    from sqlalchemy import select
    from sqlalchemy.orm import sessionmaker

    root = _root(auth_client, make_user, login_as, engine)
    assert root.patch(f"{ADMIN}/settings", json={"billingOrdersEnabled": False}).status_code == 200
    with sessionmaker(bind=engine)() as db:
        actions = {
            row.action
            for row in db.execute(select(AuditLog)).scalars()
        }
    assert "billing.orders.toggle" in actions


def test_gateway_url_must_be_http_scheme(auth_client, make_user, login_as, engine) -> None:  # noqa: ANN001
    root = _root(auth_client, make_user, login_as, engine)
    response = root.patch(f"{ADMIN}/settings", json={"zpayGateway": "zpayz.cn"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_setting"


def test_key_length_limit_is_enforced(auth_client, make_user, login_as, engine) -> None:  # noqa: ANN001
    """`SECRET_MASK_LEN` / `SECRET_MAX_LEN` 集中在 `settings_service`（P2-3）。"""
    assert settings_service.SECRET_MAX_LEN == 128
    root = _root(auth_client, make_user, login_as, engine)
    assert root.patch(f"{ADMIN}/settings", json={"zpayKey": "x" * 200}).status_code == 422


def test_mask_helper_contract() -> None:
    assert settings_service.mask_secret("") == ""
    assert settings_service.mask_secret("short") == "****"
    assert settings_service.mask_secret("0123456789") == "****6789"
