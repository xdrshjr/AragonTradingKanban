# 用户订阅与支付 · 手工走查脚本

> 对应 `spec.md` §28.6.3 与评审记录 P2-10（该文件此前只在 §28.6.3 被要求交付，
> 未进 §28.5 的文件清单，本轮补齐）。
>
> 走查的目标不是"每个按钮都能点"，而是**验证四条错一次就是事故的路径**：
> 模拟支付不可被误认为真支付、真支付下模拟支付被挡、重复回调不丢留痕、
> 网关密钥永不回显。

## 0. 准备

```bash
# 后端（单 worker 是硬约束，见 CLAUDE.md 不变量 1）
cd api && python -m uvicorn app.main:app --workers 1 --port 8000

# 前端
cd web && npm run dev

# 全新库（走查需要干净的 plans 种子与空的订阅/订单）
# 删掉 data/app.db 后重启后端，启动期会自动 upgrade head
```

出厂状态检查：

| 项 | 期望 |
| --- | --- |
| `billing.provider` | `mock`（**默认模拟支付**，需求原文） |
| `GET /api/v1/billing/plans` | 四档，价格 `0 / 10 / 20 / 50` 分 |
| `/pricing` 游客可见 | 是（`billing.read` 授予 guest） |
| 「订阅」按钮游客点击 | 弹登录框，不直接下单 |

## 1. 走查一：模拟支付全流程（AC-298 / 305 / 308 / 320）

1. 注册一个新用户 → 打开 `/pricing`。
2. **期望**：四张卡依次是免费版 / 基础版 ¥0.10 / 高级版 ¥0.20（带「推荐」角标）/ 企业版 ¥0.50。
   免费版按钮是「不可购买」而不是「立即订阅」。
3. 点基础版「立即订阅」→ 跳 `/billing/checkout/<outTradeNo>`。
4. **期望**：整页顶部有 **amber 横幅**，文案恰为
   「模拟支付模式 — 不会产生任何真实扣款，点击下方按钮即可完成订阅」；
   确认按钮文案是「**模拟支付（不扣款）**」且用 warning 配色（不是 primary）。
   *这一条是 D-28-2 的可见证据，文案改动需同步本走查截图。*
5. 点「模拟支付（不扣款）」→ 自动跳 `/billing`。
6. **期望**：订阅卡显示「生效中」+ 剩余 30 天 + 进度条；
   凭证卡可展开、可复制、可打印；订单历史里那一行是「已支付」+「查看凭证」。
7. 回工作台看额度芯片：**从 3 变成 20**（套餐层在 `effective_limit` 里生效）。

## 2. 走查二：真实通道的配置闸门（AC-306 / R-10）

1. 用 **root** 登录 → `/admin/billing` → 「网关设置」页签。
2. 把通道切到「Zpay 真实网关」→ 保存。
3. **期望**：`503 billing_gateway_incomplete`，
   页面提示「还缺这些配置，补齐后才能切换到真实支付：商户 ID、商户密钥、站点公开地址」。
   **库里仍是 `mock`** —— 不允许出现"显示已切真、实际下不了单"的半状态。
4. 填一个假 `pid` 与假 `key`，并把 `PUBLIC_BASE_URL` 配上后重启 → 再保存。
5. **期望**：保存成功，`missing` 变成空数组。
6. 用 **admin**（非 root）登录 → 「网关设置」页签**不可见**；
   直接 `curl` 该端点 → `403`。

```bash
# 断言 admin 拿不到网关设置（AC-328）
curl -s -o /dev/null -w '%{http_code}\n' -b admin.cookies \
  http://localhost:8000/api/v1/admin/billing/settings     # 期望 403
```

## 3. 走查三：真支付下模拟支付必须被挡（AC-309，★P0 护栏）

1. 保持通道为 `zpay`（fake pid/key，不要真付）。
2. 找到走查一里那张**已支付**的订单 → 订单行不再有「继续支付」（已付订单只给凭证）。
3. 直接打端点，对一张 mock 期留下的未付订单调模拟支付：

```bash
curl -s -X POST -b user.cookies \
  http://localhost:8000/api/v1/billing/orders/<orderId>/mock-pay
# 期望：403 {"error":{"code":"mock_pay_forbidden","detail":{"provider":"zpay"}}}
# 且该订单仍是 created，用户额度不变
```

> 这条是本功能**唯一**的"免费升级"漏洞。它必须被守住，否则切真支付后任何人白拿套餐。

## 4. 走查四：后台改订阅立即生效（AC-199 同义 / AC-327）

1. 用 admin 打开 `/admin/billing` → 「订阅」页签。
2. 把该用户的订阅改成「企业版」→ 保存。
3. **期望**：用户刷新 `/billing` **立刻**变成不限量（服务端读库无缓存，无需重启）。
4. 再给同一个用户「开卡」基础版 → **期望** `409 subscription_conflict`（不静默覆盖）。

## 5. 走查五：软下架不毁凭证（AC-300 / 301）

1. 后台「套餐」页签 → 下架「高级版」。
2. **期望**：`/pricing` 不再显示高级版；但该用户凭证卡里的 `planName`
   **仍是「高级版」**（快照在订单与订阅行上，D-28-11）。
3. 后台改「基础版」价格为 ¥9.90 → 历史订单的金额与凭证金额**都不变**。

## 6. 走查六：密钥 write-only（AC-328d / AC-329，★R-2）

1. root 在「网关设置」填密钥 `test-secret-12345` → 保存。
2. **期望**：输入框清空；占位文案变成「已设置（****2345）· 留空则保持不变」。
3. 刷新页面 → **期望**：密钥框仍为空，只显示掩码。HTTP 响应里搜不到明文：

```bash
curl -s -b root.cookies http://localhost:8000/api/v1/admin/billing/settings \
  | grep -c 'test-secret-12345'      # 期望 0
```

4. 只改「网关地址」再保存 → **期望**：密钥仍然存在（空串 = 保持不变，不是清空）。
5. 查审计 `billing.gateway.update` 的 `detail` → **期望**只有 `set`/`unset`，无密钥值。

## 7. 走查七：重复回调不丢留痕（AC-311 / 311c / 315）

用假网关或直接构造签名正确、金额正确的通知，**连发两次**：

```bash
curl -s "http://localhost:8000/api/v1/billing/zpay/notify?<签名正确的参数>"
# 期望 body 恰为 success（纯文本，HTTP 200，不是 JSON 信封）
# 再发一次，仍回 success（幂等）
```

断言（直接查库）：

| 查询 | 期望 |
| --- | --- |
| `payment_events WHERE event='applied'` | **恰 1 行**（幂等锁生效） |
| `payment_events WHERE event='notified'` | **2 行**（重复回调也留痕，P1-7） |
| `payment_orders.paid_cents` | 已写入（不是 NULL） |
| 订阅周期 | 只增加 1 个周期（不是 2 个） |

## 8. 走查八：回跳不改状态（AC-317，D-28-8）

```bash
curl -s -i "http://localhost:8000/api/v1/billing/zpay/return?out_trade_no=<某未付单>&trade_status=TRADE_SUCCESS&sign=forged" \
  | head -1
# 期望：302（只跳结果页）
# 再查那张单：状态仍是 created —— 伪造回跳参数不能把单变已付
```

## 9. 走查九：清扫与到期回落（AC-323 / §28.2.7）

1. 直接把某订阅的 `period_end` 改成 1 分钟前（SQL）。
2. 刷新 `/billing` **不跑清扫** → **期望**：显示「已到期」，额度回落到 3/10
   （惰性判定是真相，AC-323）。
3. 等一轮清扫（60 s）或手动调 `sweep_once()` → **期望**：库里状态变成 `expired`。

## 10. 收尾自检清单

- [ ] `mock` 模式下整页 amber 横幅**必现**，按钮写着「不扣款」
- [ ] 切到 `zpay` 而未配齐参数时，保存被拒且库里仍是 `mock`
- [ ] `zpay` 模式下 `mock-pay` 一律 403，订单与额度都不变
- [ ] `GET /admin/billing/settings` 的响应体里**搜不到**任何密钥明文
- [ ] 审计 `billing.gateway.update` 的 `detail` 里没有密钥值
- [ ] 同一通知连发 2 次：`applied` 恰 1 行、`notified` 恰 2 行
- [ ] 伪造 `/billing/zpay/return` 参数后订单状态不变
- [ ] 下架套餐后，老用户的凭证里套餐名仍是当时那个名字
- [ ] `admin` 看不到「网关设置」页签，直接打端点 403

## 附：自动化覆盖对照

本走查的每一条都有对应的自动化用例，走查只是"人眼确认产品形态"，
判定本身不依赖人工：

| 走查 | 自动化用例 |
| --- | --- |
| 1 模拟支付 | `test_billing_orders.py::test_mock_pay_activates_the_subscription`、`test_billing_components.test.tsx`（横幅文案） |
| 2 配置闸门 | `test_billing_orders.py::test_zpay_without_credentials_is_a_503_and_creates_no_order` |
| 3 P0 护栏 | `test_billing_orders.py::test_mock_pay_is_forbidden_once_real_payment_is_enabled` |
| 4 后台改订阅 | `test_billing_entitlements.py::test_active_subscription_supplies_the_limits`、`test_billing_orders.py::test_admin_create_subscription_conflicts_when_one_is_active` |
| 5 软下架 | `test_billing_plans.py::test_deleting_a_referenced_plan_only_deactivates_it`、`test_historical_orders_keep_their_snapshot_after_a_price_change` |
| 6 密钥只写 | `test_billing_settings_secret.py`（整组 26 条） |
| 7 重复回调 | `test_billing_notify.py::test_duplicate_notify_keeps_two_traces_and_never_rolls_back` |
| 8 回跳不改状态 | `test_billing_notify.py::test_return_only_redirects_and_never_changes_state` |
| 9 清扫 | `test_billing_entitlements.py::test_expired_period_falls_back_without_running_the_sweep`、`test_sweep_marks_the_row_expired` |
