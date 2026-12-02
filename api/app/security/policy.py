"""The default-deny policy table: one row per route (spec §24.3.3, Appendix A).

Every `/api/v1` route must be listed here. `verify_against_app()` runs at the end of
`create_app()` and **refuses to start** on any difference between this table and the
application's real routes (both directions), and `tests/test_policy_table.py` asserts the
same again so the check cannot be deleted quietly. Forgetting a route is the classic
authorisation bug; this turns it into a boot failure.

Three details the spec pins down (RV-4):

* **Keys carry the `/api/v1` prefix.** Appendix A omits it for readability; `_api()` adds
  it, and `verify_against_app()` compares the full `path_format`.
* **The exemption rule is "not under `/api/v1`"**, not a hand-written list. The five root
  routes (`/`, `/docs`, `/docs/oauth2-redirect`, `/openapi.json`, `/redoc`) are exempt
  because of where they are, so a sixth FastAPI documentation route can never brick boot.
  One further prefix is exempt by design: `/api/v1/auth/_test/` (the e2e captcha hook,
  mounted only with `AUTH_TEST_HOOKS=1` and covered by its own "404 by default" test).
* **Path-parameter names are the routes' own** (`{report_id}`, `{ask_id}` …), not
  Appendix A's generic `{id}`; the check is what forces them to agree.

`PENDING_ROUTES` is the one temporary escape hatch: Appendix A lists `/me/*` (M48) and
`/admin/*` (M50) routes that do not exist yet. They are registered in the table so the
permission vocabulary and the 4-principal matrix are already pinned, and this set tells
`verify_against_app()` not to demand a matching real route. **Whoever implements a route
deletes its entry here** — leaving a stale entry for a route that now exists is itself a
startup error, so the list can only shrink.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from .permissions import API_PREFIX

#: Routes under this prefix are not subject to the table (see module docstring).
EXEMPT_PREFIXES: tuple[str, ...] = (f"{API_PREFIX}/auth/_test/",)

#: Methods Starlette adds on its own; never part of the table.
_IGNORED_METHODS = frozenset({"HEAD", "OPTIONS"})

RouteKey = tuple[str, str]


@dataclass(frozen=True, slots=True)
class Policy:
    """`permission` is a vocabulary string from `contracts/permissions.json`, or `"public"`.

    `rate` names a limiter scope applied by `enforce()` per client IP (guest-only for the
    `guest.*` scopes). `object_rule` / `public_note` are documentation for the human
    reading the table; the object rules themselves are enforced by the route through
    `security/objects.py`.
    """

    permission: str
    object_rule: str | None = None
    rate: str | None = None
    public_note: str | None = None


POLICIES: dict[RouteKey, Policy] = {}


def _api(method: str, tail: str, permission: str = "public", **kwargs: Any) -> None:
    key = (method.upper(), f"{API_PREFIX}{tail}")
    if key in POLICIES:  # pragma: no cover - a typo in this file
        raise RuntimeError(f"policy table: duplicate route {key}")
    POLICIES[key] = Policy(permission, **kwargs)


# ── ops / meta ───────────────────────────────────────────────────────────────
_api("GET", "/health", public_note="运维探针")
_api("GET", "/site/guard", public_note="微信内置浏览器拦截开关（无身份，只含一个布尔）")
_api("GET", "/capabilities", public_note="对非 engine.probe 主体脱敏（同形状）")

# ── market data (public reads) ───────────────────────────────────────────────
_api("GET", "/symbols/search")
_api("POST", "/symbols/resolve", rate="guest.resolve", public_note="公开但贵：会触发外部数据源（user 及以上不限）")
_api("GET", "/instruments")
_api("GET", "/instruments/{instrument_id}/bars")
_api("GET", "/instruments/{instrument_id}/quote")
_api("GET", "/instruments/{instrument_id}/reports", public_note="软删对象不返回")
_api("GET", "/instruments/{instrument_id}/reports/latest", public_note="软删对象不返回")
_api("GET", "/instruments/{instrument_id}/runs", public_note="RunOut 对非拥有者非管理员脱敏")

# ── reports ──────────────────────────────────────────────────────────────────
_api("GET", "/reports", public_note="scope=trash 需登录且仅“我的”（admin 全部）；starred 公开")
_api("GET", "/reports/{report_id}", public_note="软删对象对非拥有者/非管理员 404")
_api("GET", "/reports/{report_id}/blocks", public_note="软删对象对非拥有者/非管理员 404")
_api("GET", "/reports/{report_id}/diff/{other_id}", public_note="软删对象对非拥有者/非管理员 404")
# 迭代 3（workflow-entry-visibility §11.3.2.1）：用户侧只读投影。权限键是 **report.generate**
# （`report.create` 在本项目不存在）；故意不要求 `admin.workflow.manage`，否则 VG1 对 99% 用户失效。
# 纯读、高频、无副作用 → **不记审计**（记了会把 audit 表刷成日志）。
_api(
    "GET",
    "/workflows/effective",
    "report.generate",
    public_note="与生成共用的唯一解析入口；enabled=0 也 200；钉 Cache-Control: private, no-store",
)
_api("GET", "/reports/{report_id}/export", "export.read", rate="guest.export")
_api(
    "POST",
    "/instruments/{instrument_id}/reports",
    "report.generate",
    public_note="预检额度 → start(actor) 预留；202 追加 quota",
)
_api(
    "PATCH",
    "/reports/{report_id}",
    "report.manage_own",
    object_rule=(
        "拥有者 或 report.manage_any；created_by IS NULL 仅管理员；"
        "body 含 pinned/setLatest 需 report.manage_any（RV-10）"
    ),
)
_api(
    "DELETE",
    "/reports/{report_id}",
    "report.manage_own",
    object_rule="同 PATCH；管理员改他人的 → 审计 report.manage_other",
)
_api("POST", "/reports/{report_id}/restore", "report.manage_own", object_rule="同 PATCH")
# 迭代 3（workflow-entry-visibility §11.5.1）：报告级流程明细的只读投影。他人报告 → 404（不泄露
# 存在性）；无 trace 时 200 + traceAvailable:false。对象级校验在路由内（`objects.can_manage_report`）。
_api(
    "GET",
    "/reports/{report_id}/workflow-outline",
    "report.manage_own",
    object_rule="拥有者 或 report.manage_any；否则 404（不泄露存在性）",
)

# ── runs ─────────────────────────────────────────────────────────────────────
_api("POST", "/runs", public_note="恒 405（既有占位路由，不泄露存在性差异）")
_api("POST", "/runs/estimate", "report.generate", public_note="暴露成本估算")
_api("GET", "/runs/{run_id}", public_note="RunOut 对非拥有者非管理员脱敏")
_api("POST", "/runs/{run_id}/events-token")
_api("GET", "/runs/{run_id}/events", public_note="自带 ?token= 真签名校验")
_api(
    "POST",
    "/runs/{run_id}/cancel",
    "report.manage_own",
    object_rule="run.created_by == me 或 manage_any；他人 → 审计 run.cancel_other",
)

# ── asks ─────────────────────────────────────────────────────────────────────
_api(
    "POST",
    "/reports/{report_id}/ask",
    "ask.cite",
    rate="guest.ask_cite",
    public_note="mode=cite 公开；mode=deep 在路由内二次判定 ask.deep + 额度 deep_ask（guest → 401）",
)
_api("GET", "/reports/{report_id}/asks", public_note="返回“我的”（admin 全部，guest 空）")
_api("GET", "/asks/{ask_id}", "ask.cite", object_rule="拥有者或管理员；否则 404")
_api(
    "POST",
    "/asks/{ask_id}/events-token",
    "ask.cite",
    object_rule="拥有者或管理员；否则 404（对象级校验唯一发生在这里，RV-5）",
)
_api("POST", "/asks/{ask_id}/cancel", "ask.cite", object_rule="拥有者或管理员；否则 404")
_api("GET", "/asks/{ask_id}/events", "ask.cite", public_note="只验 ?token=（绑定 ask_id，60 s）；令牌即授权（RV-5）")

# ── search / watchlist ───────────────────────────────────────────────────────
_api("GET", "/search", "search.read")
_api("GET", "/watchlist", public_note="登录→个人（首次播种）；guest→精选；追加 scope")
_api("POST", "/watchlist", "watchlist.own")
_api("PATCH", "/watchlist/reorder", "watchlist.own")
_api("DELETE", "/watchlist/{instrument_id}", "watchlist.own")

# ── operations (admin / root) ────────────────────────────────────────────────
_api("GET", "/schedules", "schedule.manage")
_api("POST", "/schedules", "schedule.manage", public_note="审计 schedule.create")
_api("PATCH", "/schedules/{schedule_id}", "schedule.manage", public_note="审计 schedule.update")
_api("DELETE", "/schedules/{schedule_id}", "schedule.manage", public_note="审计 schedule.delete")
_api("GET", "/cost/summary", "cost.read")
_api("GET", "/cost/entries", "cost.read")
_api("POST", "/cost/budget", "cost.manage", public_note="仅 root")
_api("GET", "/agent/probe", "engine.probe")
_api("POST", "/agent/probe", "engine.probe")

# ── /auth (M47) ──────────────────────────────────────────────────────────────
_api("GET", "/auth/config")
_api("GET", "/auth/captcha", rate="auth.captcha")
_api("POST", "/auth/register", rate="auth.register", public_note="另有全站 60/小时与邀请码试错限速（服务内）")
_api("POST", "/auth/login", rate="auth.login", public_note="另有同用户名 10/min、全站 120/min（服务内）")
_api("POST", "/auth/logout", public_note="幂等：无会话也 204")
_api("GET", "/auth/me", public_note="永不 401")
_api("POST", "/auth/password", "account.self", public_note="强制改密态唯一可用的写接口")
_api("POST", "/auth/recover", rate="auth.recover", public_note="唯一失败响应 recovery_invalid；验证码恒必填")
_api("POST", "/auth/recovery-key", "account.self", rate="auth.password")
_api(
    "DELETE",
    "/auth/account",
    "account.self",
    object_rule="仅本人；root → 403 root_protected；授权用 assert_can_self_delete（不走管理矩阵）",
)
_api("GET", "/auth/sessions", "account.self")
_api("DELETE", "/auth/sessions/{session_id}", "account.self", object_rule="只能删自己的")
_api("POST", "/auth/sessions/revoke-others", "account.self")
_api("PATCH", "/auth/profile", "account.self")

# ── /me (M48 — not implemented yet, see PENDING_ROUTES) ──────────────────────
_api("GET", "/me/quota", "account.self")
_api("GET", "/me/quota-ledger", "account.self")
_api("POST", "/me/quota-requests", "quota.request")
_api("GET", "/me/quota-requests", "account.self")

# ── /admin (M50) ─────────────────────────────────────────────────────────────
_api("GET", "/admin/overview", "admin.overview.read")
_api("GET", "/admin/users", "admin.users.read")
_api("POST", "/admin/users", "admin.users.manage", object_rule="role=admin 仅 root 可指定（assert_can_create_user）")
_api(
    "GET",
    "/admin/users/export.csv",
    "admin.users.read",
    object_rule="限速 admin.export（按用户，服务内；不用 policy.rate——那是按 IP）+ 审计 admin.export（§25.3.5a）",
)
_api(
    "POST",
    "/admin/users/bulk-quota",
    "admin.quota.manage",
    object_rule="admin 仅 role=user；两遍制；先 404 后 403（§25.3.5b）",
)
_api("GET", "/admin/users/{user_id}", "admin.users.read")
_api(
    "PATCH",
    "/admin/users/{user_id}",
    "admin.users.manage",
    object_rule="矩阵见 §24.3.14（assert_can_manage_user）；role 字段需 admin.admins.manage",
)
_api("DELETE", "/admin/users/{user_id}", "admin.users.manage", object_rule="矩阵见 §24.3.14；需 confirm=<username>")
_api("POST", "/admin/users/{user_id}/reset-password", "admin.users.manage", object_rule="矩阵见 §24.3.14")
_api("POST", "/admin/users/{user_id}/revoke-sessions", "admin.users.manage", object_rule="矩阵见 §24.3.14")
_api("POST", "/admin/users/{user_id}/unlock", "admin.users.manage", object_rule="矩阵见 §24.3.14")
_api("POST", "/admin/users/{user_id}/quota", "admin.quota.manage", object_rule="矩阵见 §24.3.14")
_api(
    "DELETE",
    "/admin/users/{user_id}/sessions/{session_id}",
    "admin.users.manage",
    object_rule="矩阵见 §24.3.14；会话必须属于该用户否则 404；审计 auth.session.revoke（B-19，§24.3.15d 的逐条吊销）",
)
_api("GET", "/admin/invites", "admin.invites.manage")
_api("POST", "/admin/invites", "admin.invites.manage")
_api("DELETE", "/admin/invites/{invite_id}", "admin.invites.manage")
_api("GET", "/admin/quota-requests", "admin.quota.manage")
_api("POST", "/admin/quota-requests/{request_id}/resolve", "admin.quota.manage")
_api("GET", "/admin/audit", "admin.audit.read", public_note="只读")
_api(
    "GET",
    "/admin/audit/export.csv",
    "admin.audit.read",
    object_rule="限速 admin.export（按用户，服务内）+ 审计 admin.export；过滤同 GET /admin/audit",
)
_api("GET", "/admin/settings", "admin.settings.manage")
_api("PATCH", "/admin/settings", "admin.settings.manage")
_api("GET", "/admin/featured-watchlist", "admin.featured.manage")
_api("POST", "/admin/featured-watchlist", "admin.featured.manage", public_note="审计 featured.add")
_api("DELETE", "/admin/featured-watchlist/{instrument_id}", "admin.featured.manage", public_note="审计 featured.remove")

# ── /admin/workflows（研究流程图，report-workflow-graph §5.1）────────────────────
# 全站共享的管理资产，无归属 → 无对象级规则；越权/不存在一律 workflow_not_found。
_WF = "admin.workflow.manage"
_api("GET", "/admin/workflows", _WF)
_api("POST", "/admin/workflows", _WF, public_note="审计 workflow.create")
_api("PUT", "/admin/workflows/enabled", _WF, public_note="审计 settings.update（workflow.enabled）")
_api("GET", "/admin/workflows/default-summary", _WF)
# 迭代 3（§11.3.7）：后台健康卡 = 默认 / 路由 / 最近试运行 / 近 7 天用量，服务端一次聚合（C-V10）。
# 字面量 `health` 与 `default-summary` 同批，必须先于 `/{template_id}`。
_api("GET", "/admin/workflows/health", _WF, public_note="四问四答一次聚合，不缓存")
# 迭代 2（§10.5.1）：模板库与市场路由。字面量路径，注册在 `/{template_id}` 之前。
_api("GET", "/admin/workflows/starters", _WF, public_note="代码拥有的起步模板，只读（C-26）")
_api("GET", "/admin/workflows/routing", _WF)
_api("PUT", "/admin/workflows/routing", _WF, public_note="仅出现的键被改，null 清除；单事务；审计 workflow.route")
_api("GET", "/admin/workflows/{template_id}", _WF)
_api("PATCH", "/admin/workflows/{template_id}", _WF, object_rule="内置模板不可改名 409")
_api("DELETE", "/admin/workflows/{template_id}", _WF, public_note="归档；默认/内置 409；审计 workflow.archive")
_api("POST", "/admin/workflows/{template_id}/ops", _WF, public_note="草稿编辑不入审计；CAS 并发（RW-1）")
_api("PUT", "/admin/workflows/{template_id}/draft", _WF, public_note="仅用于重置损坏的草稿，不是导入（§1.5）")
_api("POST", "/admin/workflows/{template_id}/validate", _WF)
_api("GET", "/admin/workflows/{template_id}/preview", _WF)
_api("POST", "/admin/workflows/{template_id}/publish", _WF, public_note="审计 workflow.publish")
_api("POST", "/admin/workflows/{template_id}/set-default", _WF, public_note="审计 workflow.default.set")
_api("GET", "/admin/workflows/{template_id}/versions", _WF)
_api("GET", "/admin/workflows/{template_id}/versions/{version}", _WF)
_api("POST", "/admin/workflows/{template_id}/versions/{version}/restore", _WF)
_api("POST", "/admin/workflows/{template_id}/versions/{version}/rollback", _WF, public_note="审计 workflow.rollback")
_api("GET", "/admin/workflows/{template_id}/usage", _WF)
_api("GET", "/admin/workflows/trials/{trial_id}", _WF)
_api("GET", "/admin/workflows/runs/{run_id}/trace", _WF)
_api(
    "POST",
    "/admin/workflows/{template_id}/trials",
    _WF,
    public_note="真实生成但不入库（D4）；审计 workflow.trial；同时仅 1 个、每日 20 次；成本记账 kind=workflow_trial",
)
_api("GET", "/admin/workflows/{template_id}/trials", _WF)
_api("GET", "/admin/workflows/{template_id}/runs", _WF)
_api("GET", "/admin/workflows/{template_id}/chat", _WF, object_rule="仅当前管理员自己的对话")
_api("DELETE", "/admin/workflows/{template_id}/chat", _WF, object_rule="仅清空当前管理员自己的对话")
_api(
    "POST",
    "/admin/workflows/{template_id}/assist",
    _WF,
    public_note="限速 admin.workflow_assist（按用户，服务内）；同模板单并发",
)
_api("POST", "/admin/workflows/assists/{assist_id}/events-token", _WF, public_note="令牌绑定 assist_id，60 s")
_api(
    "GET",
    "/admin/workflows/assists/{assist_id}/events",
    _WF,
    public_note="只验 ?token=（绑定 assist_id，60 s）；令牌即授权（同 /asks/{ask_id}/events）",
)
_api("POST", "/admin/workflows/assists/{assist_id}/cancel", _WF)
_api(
    "POST",
    "/admin/workflows/{template_id}/findings/{message_id}/{finding_id}/apply",
    _WF,
    public_note="评审建议逐条采纳：服务端重放存档 op，冲突 409 workflow_finding_stale；草稿编辑不入审计",
)
_api("POST", "/admin/workflows/{template_id}/findings/{message_id}/{finding_id}/dismiss", _WF)


# ── /billing（用户侧计费，user-subscription-payment §28.3.1）──────────────────
# 定价页必须**游客可看**（`billing.read` 授予 guest），但下单一律 `billing.subscribe`（user）。
# `service` 主体在附录 A 里把 `billing.subscribe` 减掉 ⇒ 令牌不能拿来买东西（AC-331）。
_BR = "billing.read"
_BS = "billing.subscribe"
_api("GET", "/billing/plans", _BR, public_note="公开定价页：游客可看，但不能下单")
_api("GET", "/billing/me", _BS, public_note="钉 Cache-Control: no-store（买完立刻变）")
_api("GET", "/billing/orders", _BS)
_api(
    "POST",
    "/billing/orders",
    _BS,
    rate="billing.order",
    public_note="金额只从库里取（AC-302）；5 分钟内同套餐同类型复用旧单（AC-304）",
)
_api("GET", "/billing/orders/{order_id}", _BS, object_rule="不属于本人 → 404（不泄露存在性，AC-310）")
_api(
    "POST",
    "/billing/orders/{order_id}/mock-pay",
    _BS,
    rate="billing.mock_pay",
    object_rule="不属于本人 → 404；provider≠mock → 403 mock_pay_forbidden（★P0 护栏）",
)
_api("POST", "/billing/orders/{order_id}/sync", _BS, rate="billing.sync", object_rule="不属于本人 → 404")
_api("POST", "/billing/orders/{order_id}/cancel", _BS, object_rule="不属于本人 → 404")
_api("GET", "/billing/orders/{order_id}/receipt", _BS, object_rule="不属于本人 → 404")
# ★D-28-25（G-6）：收银台支付参数自愈。**只读幂等**（不建单、不改状态、不写事件），
# 因此用自己的 `billing.pay_params`（60/20）而不是 `billing.sync` 的 60/6。
_api(
    "GET",
    "/billing/orders/{order_id}/pay-params",
    _BS,
    rate="billing.pay_params",
    object_rule="不属于本人 → 404；已 paid/expired/closed/refunded → 422 order_not_payable",
)
# ★v4 / P1-8：余额卡片的唯一数据源。`EntitlementOut` 没有 bonus 字段（E-R27），
# 没有这条接口"充值完能看见东西"就只能显示硬编码的 0。零新表。
_api("GET", "/billing/balance", _BS, public_note="bonus 余额 + 按原因明细；钉 no-store")
_api("POST", "/billing/subscription/cancel", _BS, public_note="立即失效、不退款（AC-326）")
_api(
    "POST",
    "/billing/subscription/change",
    _BS,
    rate="billing.order",
    public_note="等价于下换套餐订单；同套餐由服务端改判为续费单（P1-8 ①）",
)

# ── /billing/zpay（网关回调，public，无 Cookie）────────────────────────────────
# ★不需要改 `csrf.py`：实测 `check_origin()` 对**无 `Origin` 头**的请求直接放行，
# 服务器之间调用不带 `Origin`。这里只保证不挂任何依赖 Cookie/Origin 的依赖项。
# notify 的规范方法是 **GET**；POST 只是容错（P0-1 ★v2 第 ④ 条）。
_api(
    "GET",
    "/billing/zpay/notify",
    rate="billing.notify",
    public_note="纯文本 success/fail，HTTP 恒 200；限速按 IP",
)
_api(
    "POST",
    "/billing/zpay/notify",
    rate="billing.notify",
    public_note="容错分支，与 GET 同一套校验与应用路径",
)
_api("GET", "/billing/zpay/return", public_note="只 302，绝不改状态（D-28-8）")

# ── /admin/billing（后台计费，§28.3.3）────────────────────────────────────────
_AB = "admin.billing.manage"
_api("GET", "/admin/billing/overview", _AB, public_note="收入 / 订阅分层 / 转化 / 待处理")
_api("GET", "/admin/billing/plans", _AB, public_note="含下架项")
_api("POST", "/admin/billing/plans", _AB, rate="billing.admin_write", public_note="审计 billing.plan.create")
_api(
    "PATCH",
    "/admin/billing/plans/{plan_id}",
    _AB,
    rate="billing.admin_write",
    public_note="free 不可改名/改价/下架 → 422 free_plan_locked",
)
_api(
    "DELETE",
    "/admin/billing/plans/{plan_id}",
    _AB,
    rate="billing.admin_write",
    public_note="恒软下架（is_active=0），响应头 X-Soft-Deleted: 1",
)
_api("GET", "/admin/billing/subscriptions", _AB)
_api("POST", "/admin/billing/subscriptions", _AB, rate="billing.admin_write", public_note="已有 active → 409")
_api("PATCH", "/admin/billing/subscriptions/{subscription_id}", _AB, rate="billing.admin_write")
_api("DELETE", "/admin/billing/subscriptions/{subscription_id}", _AB, rate="billing.admin_write", public_note="软取消")
_api("GET", "/admin/billing/orders", _AB)
_api(
    "POST",
    "/admin/billing/orders/{order_id}/mark-paid",
    _AB,
    rate="billing.admin_write",
    public_note="对账兜底；走同一个 apply_payment（P1-12）",
)
_api(
    "POST",
    "/admin/billing/orders/{order_id}/refund",
    _AB,
    rate="billing.admin_write",
    public_note="标记退款 + 撤销权益；**不打款**（§28.9-1）",
)
# ★D-28-10 / P1-4：网关设置**只授予 root**。admin 持有 `admin.settings.manage`，
# 若复用它会违背需求原文"留给根管理员配置"，所以这里用独立的 `billing.gateway.manage`。
_api("GET", "/admin/billing/settings", "billing.gateway.manage", public_note="密钥只回 zpayKeySet / zpayKeyMasked")
_api(
    "PATCH",
    "/admin/billing/settings",
    "billing.gateway.manage",
    rate="billing.admin_write",
    public_note="zpayKey 留空=保持不变；切 zpay 缺 pid/key/publicBaseUrl → 422",
)


# ── /arena（Agent 竞技台，agent-arena spec §5.1）────────────────────────────────
# 观众侧全部 `arena.read`（user 持有；游客没有 —— 需求明确"需要登录"）。
# 后台全部 `arena.manage`（admin 持有；service 在 minus 里显式排除）。
_AR = "arena.read"
_api("GET", "/arena/seasons", _AR, public_note="赛季列表，含当前赛季标记")
_api("GET", "/arena/seasons/current", _AR, public_note="无赛季时 404（前端显示空态引导）")
_api("GET", "/arena/seasons/{season_id}", _AR)
_api("GET", "/arena/seasons/{season_id}/leaderboard", _AR, public_note="读侧取每位选手 <= 上界的最后一行（R-11）")
_api("GET", "/arena/seasons/{season_id}/agents/{agent_id}", _AR)
_api("GET", "/arena/seasons/{season_id}/agents/{agent_id}/equity", _AR)
_api("GET", "/arena/seasons/{season_id}/equity", _AR, public_note="服务端对齐 + 归一 100，缺点不插值")
_api("GET", "/arena/seasons/{season_id}/agents/{agent_id}/positions", _AR)
_api("GET", "/arena/seasons/{season_id}/agents/{agent_id}/trades", _AR, public_note="含费用拆分与 reject_reason")
_api("GET", "/arena/seasons/{season_id}/agents/{agent_id}/decisions", _AR)
_api("GET", "/arena/seasons/{season_id}/commentary", _AR, public_note="seq > after_seq 续传，seq 允许不连续（R-09）")
_api("GET", "/arena/seasons/{season_id}/bars", _AR, public_note="复用 chart_history（R-19）")
_api("GET", "/arena/seasons/{season_id}/settlement", _AR, public_note="未结算 404")
_api(
    "GET",
    "/arena/seasons/{season_id}/agents/{agent_id}/attribution",
    _AR,
    public_note="收益归因四分解，服务端断言自洽（AC-A21）",
)
_api(
    "GET",
    "/arena/seasons/{season_id}/replay",
    _AR,
    public_note="回放快照；持仓由成交重放（positions_source=replay，R3-05）",
)
_api("GET", "/arena/seasons/{season_id}/result", _AR, public_note="结算结果；未结算 404")
_api(
    "GET",
    "/arena/leaderboard/all-time",
    _AR,
    public_note="跨赛季汇总，排除 comparable=0 的赛季（§13.6）",
)
_api(
    "GET",
    "/arena/seasons/{season_id}/events-token",
    _AR,
    public_note="复用 sse_token 的 60 秒 TTL，绑定串 arena:{season_id}（R-04）",
)
_api(
    "GET",
    "/arena/seasons/{season_id}/events",
    _AR,
    public_note="SSE；token 只用于握手，连接建立后由流自身保活",
)

# 后台（`arena.manage`）。审计前缀 `arena.`（§3.10）。
_AM = "arena.manage"
_api("GET", "/admin/arena/seasons", _AM)
_api("POST", "/admin/arena/seasons", _AM, public_note="审计 arena.season.create")
_api("PATCH", "/admin/arena/seasons/{season_id}", _AM, public_note="进行中只允许改名称与解说开关，其余 409")
_api("PUT", "/admin/arena/seasons/{season_id}/symbols", _AM, public_note="标的不可解析 404，不静默丢弃")
_api("POST", "/admin/arena/seasons/{season_id}/agents", _AM, public_note="审计 arena.agent.create")
_api("PATCH", "/admin/arena/agents/{agent_id}", _AM, public_note="进行中放宽风险上限 409")
_api("DELETE", "/admin/arena/agents/{agent_id}", _AM, public_note="进行中改为停赛，保留历史")
_api("POST", "/admin/arena/seasons/{season_id}/actions", _AM, public_note="审计 arena.season.transition")
_api(
    "POST",
    "/admin/arena/seasons/{season_id}/reset-clock",
    _AM,
    public_note="卡住赛季的唯一出口（不放宽 running->archived），审计 arena.season.transition",
)
_api("POST", "/admin/arena/seasons/{season_id}/tick", _AM, public_note="审计 arena.tick.manual")
_api(
    "POST",
    "/admin/arena/seasons/{season_id}/clone",
    _AM,
    public_note="克隆配置不复制历史（AC-A30），审计 arena.season.clone",
)
_api(
    "POST",
    "/admin/arena/seasons/{season_id}/symbols:import",
    _AM,
    public_note="批量导入部分成功（AC-A31）",
)
_api(
    "POST",
    "/admin/arena/seasons/{season_id}/params:validate",
    _AM,
    public_note="参数归一化 + warnings + 成本估算（AC-A32），只读",
)
_api(
    "POST",
    "/admin/arena/seasons/{season_id}/preview",
    _AM,
    public_note="影子试跑零副作用（AC-A33），独立沙箱库",
)
_api(
    "GET",
    "/admin/arena/seasons/{season_id}/readiness",
    _AM,
    public_note="开赛前检查：标的池/选手/开赛时刻/行情末端，四项只读",
)
_api(
    "POST",
    "/admin/arena/seasons:seed-demo",
    _AM,
    public_note="播种演示赛季（幂等 slug），审计 arena.season.seed_demo",
)
_api("GET", "/admin/arena/health", _AM, public_note="含 commentaryDegradedRatio（R-18）")


#: ★TEMPORARY. Table rows whose route does not exist yet. Empty since M50 (`/me/*` left with M48,
#: `/admin/*` with M50); kept as the mechanism for the next milestone that registers rows early. An entry
#: here whose route *does* exist makes `verify_against_app()` raise, so the set cannot rot.
PENDING_ROUTES: frozenset[RouteKey] = frozenset()


def policy_for(method: str, path_format: str) -> Policy | None:
    return POLICIES.get((method.upper(), path_format))


def _is_governed(path: str) -> bool:
    return path.startswith(f"{API_PREFIX}/") and not path.startswith(EXEMPT_PREFIXES)


def _iter_route_entries(route: Any) -> Iterator[tuple[str | None, Any]]:
    """Yield `(path_format, methods)` for one entry of `app.routes`.

    FastAPI >= 0.116 stores each `include_router(...)` as a single **lazy**
    `_IncludedRouter` on `app.routes`; that object carries neither `path` nor
    `methods`, so a flat scan sees zero governed routes and every row of the table
    looks stale ("策略表里有真实不存在的路由" — the whole table, not a few rows).

    `effective_route_contexts()` is the supported way to expand it: it recurses into
    nested includes and already applies the include prefix to `path_format`. Unlike
    `app.openapi()["paths"]` it also keeps `include_in_schema=False` routes, which
    matters here — bare `POST /api/v1/runs` is exactly one of those.
    """
    expand = getattr(route, "effective_route_contexts", None)
    if callable(expand):
        for context in expand():
            original = getattr(context, "original_route", None)
            yield (
                getattr(context, "path_format", None) or getattr(original, "path_format", None),
                getattr(original, "methods", None),
            )
        return
    # Plain route (Starlette Route / APIRoute / older FastAPI): read it directly.
    yield (
        getattr(route, "path_format", None) or getattr(route, "path", None),
        getattr(route, "methods", None),
    )


def route_keys(app: Any) -> set[RouteKey]:
    """`(METHOD, path_format)` of every governed route on `app` (HEAD/OPTIONS ignored)."""
    keys: set[RouteKey] = set()
    for route in getattr(app, "routes", []):
        for path, methods in _iter_route_entries(route):
            if not path or not methods or not _is_governed(path):
                continue
            for method in methods:
                if method not in _IGNORED_METHODS:
                    keys.add((method, path))
    return keys


def verify_against_app(app: Any) -> None:
    """Raise `RuntimeError` unless the table and the app's routes agree (spec §24.3.3).

    * a real governed route missing from `POLICIES` → fail (it would be un-gated);
    * a `POLICIES` key with no real route that is not in `PENDING_ROUTES` → fail (typo/stale);
    * a `PENDING_ROUTES` key whose route now exists → fail (the exemption outlived its reason).
    """
    real = route_keys(app)
    declared = set(POLICIES)
    problems: list[str] = []

    unregistered = sorted(real - declared)
    if unregistered:
        problems.append("路由未登记进策略表（security/policy.py）：" + ", ".join(f"{m} {p}" for m, p in unregistered))

    dangling = sorted(declared - real - PENDING_ROUTES)
    if dangling:
        problems.append("策略表里有真实不存在的路由：" + ", ".join(f"{m} {p}" for m, p in dangling))

    stale = sorted(PENDING_ROUTES & real)
    if stale:
        problems.append("PENDING_ROUTES 里的路由已经实现，请从中删除：" + ", ".join(f"{m} {p}" for m, p in stale))

    unknown_pending = sorted(PENDING_ROUTES - declared)
    if unknown_pending:
        problems.append("PENDING_ROUTES 含未登记键：" + ", ".join(f"{m} {p}" for m, p in unknown_pending))

    if problems:
        raise RuntimeError("策略表与应用路由不一致：\n  " + "\n  ".join(problems))
