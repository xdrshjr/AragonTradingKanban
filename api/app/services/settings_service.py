"""Typed access to the `settings` KV table (spec §24.6.3).

It carries the whole typed surface now: raw string get/set (with `INSERT … ON CONFLICT DO
NOTHING` / upsert semantics), the key names and defaults of §24.6.3, per-field validation
(`invalid_setting`), quota defaults, the §27 switches, and — since §28 — the billing
gateway configuration. The billing fields are deliberately **not** part of
`SETTING_FIELDS`: they are root-only (`billing.gateway.manage`) and one of them is a
write-only secret, so they have their own validator (`validate_billing_field`) and their
own writer (`update_billing`).

Every read goes to the database on each call (AC-199: "改设置后无需重启立即生效") —
nothing here is cached.
"""

from __future__ import annotations

from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..errors import InvalidSetting
from ..models import Setting

KEY_REGISTRATION_MODE = "auth.registration_mode"
KEY_SESSION_SECRET = "auth.session_secret"
KEY_DEFAULT_DAILY_REPORT = "quota.default_daily.report"
KEY_DEFAULT_DAILY_DEEP_ASK = "quota.default_daily.deep_ask"
KEY_SIGNUP_BONUS = "quota.signup_bonus"
KEY_SITE_DAILY_CAP = "quota.site_daily_cap"
KEY_RECOVERY_ENABLED = "auth.recovery_enabled"
KEY_WATCHLIST_SEEDED_PREFIX = "watchlist.seeded:"
#: 研究流程图总开关（report-workflow-graph §3.6.1 / §3.9）。`"0"` 是**唯一**走旧提示词的条件。
KEY_WORKFLOW_ENABLED = "workflow.enabled"
#: §27：微信内置浏览器访问拦截。`"1"` 是**出厂默认**——全新库不点任何按钮就已生效（§27.2.2）。
KEY_SITE_WECHAT_BLOCK = "site.wechat_block_enabled"

# ── §28：计费域的网关设置（**只**经 root 专属端点写入，见下方 BILLING_FIELDS）──────
#: `mock` | `zpay`。出厂 **`mock`**：全新库不点任何按钮就能跑完整个支付流程（D-28-2）。
KEY_BILLING_PROVIDER = "billing.provider"
#: 下单总开关（紧急熔断）。
KEY_BILLING_ORDERS_ENABLED = "billing.orders_enabled"
#: 允许的支付方式。
KEY_BILLING_ZPAY_ALIPAY = "billing.zpay_alipay"
KEY_BILLING_ZPAY_WXPAY = "billing.zpay_wxpay"
#: 网关根地址（必须 `http(s)://`）。
KEY_BILLING_ZPAY_GATEWAY = "billing.zpay_gateway"
#: 商户 ID。
KEY_BILLING_ZPAY_PID = "billing.zpay_pid"
#: 商户密钥。**write-only**：能写、不能读（D-28-9）。
KEY_BILLING_ZPAY_KEY = "billing.zpay_key"

RegistrationMode = Literal["open", "invite", "closed"]
REGISTRATION_MODES: tuple[str, ...] = ("open", "invite", "closed")

DEFAULTS: dict[str, str] = {
    KEY_REGISTRATION_MODE: "open",
    KEY_DEFAULT_DAILY_REPORT: "3",
    KEY_DEFAULT_DAILY_DEEP_ASK: "10",
    KEY_SIGNUP_BONUS: "0",
    KEY_SITE_DAILY_CAP: "60",
    # AC-W37：真实引擎对照通过之前，默认值由 M65 定稿；此处是出厂默认。
    KEY_WORKFLOW_ENABLED: "1",
    # §27：**存储默认**（缺行时的有效值）。`SettingsOut.wechatBlockEnabled` 的 `True`
    # 只是出参形状的兜底，两者分工写死在 §27.3.7，禁止再造第三个默认值。
    KEY_SITE_WECHAT_BLOCK: "1",
    # §28：出厂 **mock**。需求原文"默认配置为，模拟支付"，所以这条默认值本身就是产品规则，
    # 不是兜底值（D-28-2）。
    KEY_BILLING_PROVIDER: "mock",
    KEY_BILLING_ORDERS_ENABLED: "1",
    KEY_BILLING_ZPAY_ALIPAY: "1",
    KEY_BILLING_ZPAY_WXPAY: "1",
    KEY_BILLING_ZPAY_GATEWAY: "https://zpayz.cn",
    KEY_BILLING_ZPAY_PID: "",
    KEY_BILLING_ZPAY_KEY: "",
}

#: §27：拦截页建议的开关缓存秒数（`GET /site/guard` 的 `ttlSec`）。改它会同时改
#: 「关掉开关后微信里最多还被拦多久」——文案 `copy.admin.settings.wechat.delayHint` 要跟着改。
WECHAT_GUARD_TTL_SEC = 5


def get_str(db: Session, key: str, default: str | None = None) -> str | None:
    row = db.execute(select(Setting.value).where(Setting.key == key)).scalar_one_or_none()
    if row is not None:
        return str(row)
    return default if default is not None else DEFAULTS.get(key)


def set_str(db: Session, key: str, value: str) -> None:
    """Upsert (the caller commits)."""
    existing = db.get(Setting, key)
    if existing is None:
        db.add(Setting(key=key, value=value))
    else:
        existing.value = value
    db.flush()


def _dialect_insert(db: Session):  # noqa: ANN202 - returns the dialect's `insert` constructor
    """`ON CONFLICT DO NOTHING` exists on both supported dialects, under different imports."""
    if db.get_bind().dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        return pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert

    return sqlite_insert


def insert_if_absent(db: Session, key: str, value: str) -> bool:
    """`INSERT … ON CONFLICT DO NOTHING`; True only if this call inserted the row (RV-15)."""
    statement = _dialect_insert(db)(Setting).values(key=key, value=value).on_conflict_do_nothing(index_elements=["key"])
    result = db.execute(statement)
    return bool(result.rowcount)


def get_int(db: Session, key: str, default: int = 0) -> int:
    raw = get_str(db, key)
    try:
        return int(raw) if raw is not None else default
    except ValueError:
        return default


def registration_mode(db: Session) -> RegistrationMode:
    raw = get_str(db, KEY_REGISTRATION_MODE) or "open"
    return raw if raw in REGISTRATION_MODES else "open"  # type: ignore[return-value]


def signup_bonus(db: Session) -> int:
    return max(0, get_int(db, KEY_SIGNUP_BONUS, 0))


# ── M48: quota defaults (typed readers; per-field validation is backend-3's `admin` layer) ──


def set_value(db: Session, key: str, value: str | int) -> None:
    """Upsert `key` (the caller commits). Validation of *admin-supplied* values lives in the
    admin layer (`invalid_setting`); this is the raw typed write."""
    set_str(db, key, str(value))


def default_daily(db: Session, resource: str) -> int:
    """`quota.default_daily.report|deep_ask` for the `user` role (admin/root default is -1)."""
    key = KEY_DEFAULT_DAILY_DEEP_ASK if resource == "deep_ask" else KEY_DEFAULT_DAILY_REPORT
    return max(0, get_int(db, key, int(DEFAULTS[key])))


def site_daily_cap(db: Session) -> int:
    """`quota.site_daily_cap`; `0` = no cap (RV-11)."""
    return max(0, get_int(db, KEY_SITE_DAILY_CAP, int(DEFAULTS[KEY_SITE_DAILY_CAP])))


# ── M50: the admin-facing, validated surface (spec §24.5.3 `GET/PATCH /admin/settings`) ──

#: Field name on the wire → (settings key, inclusive range) for the integer settings.
INT_FIELDS: dict[str, tuple[str, int, int]] = {
    "defaultDailyReport": (KEY_DEFAULT_DAILY_REPORT, 0, 100),
    "defaultDailyDeepAsk": (KEY_DEFAULT_DAILY_DEEP_ASK, 0, 200),
    "signupBonus": (KEY_SIGNUP_BONUS, 0, 20),
    "siteDailyCap": (KEY_SITE_DAILY_CAP, 0, 10000),
}
#: Boolean settings (§25 RV-Y8): wire field → settings key. Stored as `"1"` / `"0"`.
BOOL_FIELDS: dict[str, str] = {
    "authRecoveryEnabled": KEY_RECOVERY_ENABLED,
    # §27：微信内置浏览器拦截。新增项自动进入 validate / get_all / update 三条路径。
    "wechatBlockEnabled": KEY_SITE_WECHAT_BLOCK,
}
SETTING_FIELDS: tuple[str, ...] = ("registrationMode", *INT_FIELDS, *BOOL_FIELDS)

# ── §28：计费网关设置的三张白名单表（I-4）─────────────────────────────────────
#
# ★P1-4（越权面）：**`billing.*` 键不进 `SETTING_FIELDS`。**
# 实测 `PATCH /admin/settings` 已存在且被 `admin.settings.manage` 守护，而 `admin` 角色持有它。
# 若把计费键拼进 `SETTING_FIELDS`（或让 `get_all`/`update` 顺带接纳它们），那么 admin 就能
# 绕开 root 专属的 `/admin/billing/settings` 直接改支付通道与密钥 —— D-28-10 当场失效。
# 因此它们只走 `admin_billing` 的 root 专属端点，且 `validate_field` 对任何 `billing` 前缀
# 的字段名一律拒绝（`BILLING_FIELD_PREFIX` 的显式拒绝见下方守卫）。
BILLING_FIELD_PREFIX = "billing"

#: 枚举型计费设置：wire 字段 → (settings key, 允许值集合)。
ENUM_FIELDS: dict[str, tuple[str, frozenset[str]]] = {
    "billingProvider": (KEY_BILLING_PROVIDER, frozenset({"mock", "zpay"})),
}
#: 字符串型计费设置：wire 字段 → (settings key, 最大长度)。
#: 长度上限集中在这张表里，避免"密钥 128 / 网关 200"散落在三处（P2-3）。
STR_FIELDS: dict[str, tuple[str, int]] = {
    "zpayGateway": (KEY_BILLING_ZPAY_GATEWAY, 200),
    "zpayPid": (KEY_BILLING_ZPAY_PID, 64),
}
#: 布尔型计费设置：wire 字段 → settings key。
BILLING_BOOL_FIELDS: dict[str, str] = {
    "billingOrdersEnabled": KEY_BILLING_ORDERS_ENABLED,
    "zpayPayAlipay": KEY_BILLING_ZPAY_ALIPAY,
    "zpayPayWxpay": KEY_BILLING_ZPAY_WXPAY,
}
#: **write-only** 密钥字段：wire 字段 → settings key（D-28-9）。
#: `get_all` **不输出**它，只输出 `zpayKeySet` / `zpayKeyMasked`。
SECRET_FIELDS: dict[str, str] = {"zpayKey": KEY_BILLING_ZPAY_KEY}
#: 密钥字段的最大长度（P2-3：集中在这里，不散落）。
SECRET_MAX_LEN = 128
#: 全部计费 wire 字段（root 专属端点接受的就是这个集合）。
BILLING_FIELDS: frozenset[str] = frozenset(
    {*ENUM_FIELDS, *STR_FIELDS, *BILLING_BOOL_FIELDS, *SECRET_FIELDS}
)


def recovery_enabled(db: Session) -> bool:
    """`auth.recovery_enabled`. With no row the default is the **runtime** `AUTH_RECOVERY_ENABLED`
    (not a static `DEFAULTS` entry), so flipping the env var and restarting changes it."""
    raw = db.execute(select(Setting.value).where(Setting.key == KEY_RECOVERY_ENABLED)).scalar_one_or_none()
    if raw is None:
        return bool(get_settings().auth_recovery_enabled)
    return str(raw) == "1"


def workflow_enabled(db: Session) -> bool:
    """`workflow.enabled`: read fresh on every call (changes apply to the next run, no restart)."""
    return get_str(db, KEY_WORKFLOW_ENABLED) == "1"


def wechat_block_enabled(db: Session) -> bool:
    """库里的开关（**不叠加**运维兜底）：缺行 ⇒ 开启（§27.2.2）。

    **只有明确的假值才算关闭**（`"0"` / `"false"` / `"no"` / `"off"`，大小写与首尾空白
    都容忍），其余一律视为开启。

    为什么不是 `raw == "1"`：`get_str` 在缺行时回落到 `DEFAULTS[key]`，正常路径拿不到
    `None`；而一旦有人用 SQL 把这一行改成 `"true"`（后台面板上显示的就是 `true`，
    这是很自然的想法），`== "1"` 会**静默变成关闭**，与「默认开启」的需求口径相反，
    且没有任何日志。判据必须与默认值同向：**要关就得显式说不**（AC-WX-20）。

    Args:
        db: 请求级会话。

    Returns:
        库里的开关值（缺行 / 脏值一律视为开启）。
    """
    raw = get_str(db, KEY_SITE_WECHAT_BLOCK)
    if raw is None:
        return True
    return raw.strip().lower() not in {"0", "false", "no", "off"}


def wechat_guard_forced_allow() -> bool:
    """运维兜底：`WECHAT_GUARD_FORCE_ALLOW=1` 时强制放行（§27.3.11）。不改库里的设置。"""
    return bool(get_settings().wechat_guard_force_allow)


def wechat_block_effective(db: Session) -> bool:
    """对外的**有效值** = 库里的开关 且 未被强制放行。公开端点与拦截页只认这个。

    Args:
        db: 请求级会话。

    Returns:
        叠加运维兜底之后的有效值。
    """
    if wechat_guard_forced_allow():
        return False
    return wechat_block_enabled(db)


# ── §28：计费网关设置的读写（root 专属端点的唯一实现）─────────────────────────


def billing_provider(db: Session) -> str:
    """`billing.provider`：`mock` | `zpay`。非法值一律当 `mock`（安全侧）。"""
    raw = get_str(db, KEY_BILLING_PROVIDER)
    return raw if raw in ("mock", "zpay") else "mock"


def billing_orders_enabled(db: Session) -> bool:
    """`billing.orders_enabled`：下单总开关（紧急熔断）。缺行 ⇒ 开启。"""
    return get_str(db, KEY_BILLING_ORDERS_ENABLED) != "0"


def _bool_setting(db: Session, key: str) -> bool:
    """布尔计费项的统一读取：只有明确的 `"0"` 才算关闭。"""
    return get_str(db, key) != "0"


def billing_zpay_alipay(db: Session) -> bool:
    return _bool_setting(db, KEY_BILLING_ZPAY_ALIPAY)


def billing_zpay_wxpay(db: Session) -> bool:
    return _bool_setting(db, KEY_BILLING_ZPAY_WXPAY)


def billing_zpay_gateway(db: Session) -> str:
    """网关根地址；空/非法回落出厂默认（否则真支付会拼出一个坏 URL）。"""
    raw = (get_str(db, KEY_BILLING_ZPAY_GATEWAY) or "").strip()
    if not raw.startswith(("http://", "https://")):
        return str(DEFAULTS[KEY_BILLING_ZPAY_GATEWAY])
    return raw.rstrip("/")


def billing_zpay_pid(db: Session) -> str:
    return (get_str(db, KEY_BILLING_ZPAY_PID) or "").strip()


def billing_zpay_key(db: Session) -> str:
    """商户密钥。**只在服务端出站请求里用**：不进日志、不进错误 detail、不进任何响应。"""
    return (get_str(db, KEY_BILLING_ZPAY_KEY) or "").strip()


def mask_secret(value: str) -> str:
    """密钥的展示掩码：`"****" + 末 4 位`；不足 8 位只回 `"****"`。

    不足 8 位时不回末 4 位：那等于把半个密钥印在页面上，而短密钥往往本身就是弱密钥。
    """
    if not value:
        return ""
    return f"****{value[-4:]}" if len(value) >= 8 else "****"


def billing_settings(db: Session) -> dict[str, object]:
    """后台「网关设置」页的出参（`BillingSettingsOut` 的唯一构造点）。

    **绝不含密钥值**：只有 `zpayKeySet`（是否已设置）与 `zpayKeyMasked`（掩码）。
    这是 D-28-9 在出参侧的落点，AC-329 直接断言这一点。
    """
    secret = billing_zpay_key(db)
    out: dict[str, object] = {
        "billingProvider": billing_provider(db),
        "billingOrdersEnabled": billing_orders_enabled(db),
        "zpayPayAlipay": billing_zpay_alipay(db),
        "zpayPayWxpay": billing_zpay_wxpay(db),
        "zpayGateway": billing_zpay_gateway(db),
        "zpayPid": billing_zpay_pid(db),
        "zpayKeySet": bool(secret),
        "zpayKeyMasked": mask_secret(secret),
    }
    return out


def public_base_url() -> str:
    """`PUBLIC_BASE_URL`（拼 `notify_url` / `return_url`）。空 ⇒ 真支付不可用。

    这是配置项而不是设置 KV：它是**部署事实**（域名），不是运营可调参数，
    放进设置表会让"改域名"变成一次后台点击，而 nginx 与证书并不会跟着变。
    """
    return (get_settings().public_base_url or "").strip().rstrip("/")


def validate_billing_field(field: str, value: object) -> str:
    """校验一个计费字段，返回落库字符串；不合法抛 `422 invalid_setting`。

    与 `validate_field` 分开是**故意的**（P1-4）：通用设置与计费设置是两套权限面，
    共用一个校验入口迟早会有人把它们拼进同一张白名单。

    Args:
        field: wire 字段名（`billingProvider` / `zpayKey` / ...）。
        value: 管理员提交的值。

    Returns:
        要写库的字符串。

    Raises:
        InvalidSetting: 字段未知或值不合法。
    """
    if field in SECRET_FIELDS:
        if not isinstance(value, str) or len(value) > SECRET_MAX_LEN:
            raise InvalidSetting(field=field)
        return value
    if field in BOOL_FIELDS:
        # 复用通用布尔校验：`1` / `"true"` / `None` 一律拒绝（与 A-8 同样严格）。
        return validate_field(field, value)
    spec = ENUM_FIELDS.get(field)
    if spec is not None:
        _key, allowed = spec
        if not isinstance(value, str) or value not in allowed:
            raise InvalidSetting(field=field)
        return value
    str_spec = STR_FIELDS.get(field)
    if str_spec is not None:
        _key, max_len = str_spec
        if not isinstance(value, str) or len(value) > max_len:
            raise InvalidSetting(field=field)
        if field == "zpayGateway" and value and not value.startswith(("http://", "https://")):
            raise InvalidSetting("网关地址必须以 http:// 或 https:// 开头", field=field)
        return value
    if field in BILLING_BOOL_FIELDS:
        if not isinstance(value, bool):
            raise InvalidSetting(field=field)
        return "1" if value else "0"
    raise InvalidSetting(f"未知的计费设置项：{field}", field=field)


def update_billing(
    db: Session, patch: dict[str, object]
) -> dict[str, dict[str, object]]:
    """写入一组计费设置，返回 `{field: {"from": ..., "to": ...}}`（审计 detail）。

    三条不变量（P1-3 + D-28-9）：

    1. **SECRET 字段不回读**，也不进通用 `before[field]` 比对 —— 通用 `update()` 用
       `before[field] != new_value` 判脏，而 `get_all()` 故意不输出密钥 ⇒ 那里必然 `KeyError`。
       所以密钥走这条专用分支。
    2. **空串 = 保持不变**（不是清空）。否则管理员只改网关地址时，会把密钥一起静默清掉。
    3. `changes` 只记 `set` / `unset`，**绝不**把值写进去 ⇒ 审计 `detail` 天然不含密钥。

    调用方负责提交。

    Args:
        db: 请求级会话。
        patch: `{wire_field: value}`。

    Returns:
        实际发生变化的字段（审计用）。

    Raises:
        InvalidSetting: 任一字段非法（整批拒绝，不做半应用）。
    """
    if not patch:
        raise InvalidSetting("没有可更新的设置项", field="")
    cleaned = {field: validate_billing_field(field, value) for field, value in patch.items()}
    current = billing_settings(db)
    changes: dict[str, dict[str, object]] = {}
    for field, stored in cleaned.items():
        if field in SECRET_FIELDS:
            key = SECRET_FIELDS[field]
            if stored == "":  # ★空串 = 保持不变
                continue
            was_set = bool(billing_zpay_key(db))
            before_label = "set" if was_set else "unset"
            set_str(db, key, stored)
            changes[field] = {"from": before_label, "to": "set"}
            continue
        if field in BILLING_BOOL_FIELDS:
            key = BILLING_BOOL_FIELDS[field]
            new_value = stored == "1"
        elif field in ENUM_FIELDS:
            key = ENUM_FIELDS[field][0]
            new_value = stored
        else:
            key = STR_FIELDS[field][0]
            new_value = stored
        if current.get(field) != new_value:
            set_str(db, key, stored)
            changes[field] = {"from": current.get(field), "to": new_value}
    return changes


def validate_field(field: str, value: object) -> str:
    """Return the storage string for one admin-supplied value, or raise `422 invalid_setting`.

    Strictness is deliberate: JSON `true` is a Python `int`, `"3"` is a string, `3.0` is a
    float — none of them is silently coerced into a quota that changes who may spend money.

    ★§28 / P1-4：任何 `billing` 前缀的字段在这里**显式拒绝**。它们只经 root 专属的
    `/api/v1/admin/billing/settings` 写入；`admin` 持有 `admin.settings.manage`，
    若这条通用 PATCH 能接纳计费字段，就等于把支付通道与密钥的写权限降级给了 admin。
    这条守卫与"不把计费键拼进 `SETTING_FIELDS`"是同一件事的两面，缺一面都能绕过。
    """
    # 两道都要有：`billingProvider` 之类的**键名**以 `billing` 开头，而 `zpayKey` /
    # `zpayPid` / `zpayGateway` 的键名（`billing.zpay_*`）与字段名都**不**以 billing
    # 开头。只判前缀会让后者落到下面"未知的设置项"分支 —— 行为上同样是 422，
    # 但 `detail.field` 的语义与文案会误导排查者以为是自己拼错了字段名。
    if isinstance(field, str) and (
        field in BILLING_FIELDS or field.lower().startswith(BILLING_FIELD_PREFIX)
    ):
        raise InvalidSetting("该设置项只能由根管理员在计费设置中修改", field=field)
    if field == "registrationMode":
        if not isinstance(value, str) or value not in REGISTRATION_MODES:
            raise InvalidSetting(field=field)
        return value
    if field in BOOL_FIELDS:
        if not isinstance(value, bool):  # `1`, `"true"`, `null` are all refused (A-8's strictness)
            raise InvalidSetting(field=field)
        return "1" if value else "0"
    spec = INT_FIELDS.get(field)
    if spec is None:
        raise InvalidSetting(f"未知的设置项：{field}", field=field)
    _key, low, high = spec
    if isinstance(value, bool) or not isinstance(value, int) or not (low <= value <= high):
        raise InvalidSetting(field=field)
    return str(value)


def get_all(db: Session) -> dict[str, object]:
    """Every setting the admin page edits, read fresh from the database (AC-199)."""
    out: dict[str, object] = {"registrationMode": registration_mode(db)}
    for field, (key, _low, _high) in INT_FIELDS.items():
        out[field] = get_int(db, key, int(DEFAULTS[key]))
    out["authRecoveryEnabled"] = recovery_enabled(db)
    # §27：后台面板显示**库里**的值，不是有效值（否则管理员会把"开启"看成"关闭"，
    # 而那个差异其实来自运维兜底；AC-WX-19 有专门断言）。
    out["wechatBlockEnabled"] = wechat_block_enabled(db)
    # ★§28 / P1-4：**计费字段不在这里**。出参模型 `SettingsOut` 是固定字段的，
    # 塞进去也会被丢弃；更重要的是计费值是 root 专属信息面，它的唯一读口是
    # `GET /admin/billing/settings`（`AdminBillingSettingsOut`，密钥只有掩码）。
    # 这条注释留在原处，是为了让下一个人不要"顺手把 billing 也加进来" ——
    # 那会同时踩到 Pydantic 丢字段与权限面升级两个坑。
    return out


def update(db: Session, patch: dict[str, object]) -> dict[str, dict[str, object]]:
    """Validate **every** field first, then write: a bad field rejects the whole PATCH
    (no half-applied settings). Returns `{field: {"from": old, "to": new}}` for the fields that
    actually changed (the audit detail). The caller commits.
    """
    if not patch:
        raise InvalidSetting("没有可更新的设置项", field="")
    cleaned = {field: validate_field(field, value) for field, value in patch.items()}
    before = get_all(db)
    changes: dict[str, dict[str, object]] = {}
    for field, stored in cleaned.items():
        if field == "registrationMode":
            key, new_value = KEY_REGISTRATION_MODE, stored
        elif field in BOOL_FIELDS:
            key, new_value = BOOL_FIELDS[field], stored == "1"
        else:
            key, new_value = INT_FIELDS[field][0], int(stored)
        if before[field] != new_value:
            set_str(db, key, stored)
            changes[field] = {"from": before[field], "to": new_value}
    return changes
