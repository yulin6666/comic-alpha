# PanelPlay 的 Stripe 接入

用户端选择积分包 → 服务端创建 Stripe Checkout → 跳转到 Stripe 支付 → 验证签名的 Webhook 核对实际支付 → 积分记入购买者空间。返回页面也会向服务端查询 Stripe 核对结果，重复查询与重复回调不会重复加分。Studio 不参与收款。

已固定的一次性套餐：

| 积分 | 美元价格 | 可绘制页数 |
| --- | --- | --- |
| 3,000 | $4.99 | 10 |
| 7,500 | $9.99 | 25 |
| 15,000 | $19.99 | 50 |

Railway 新账户默认赠送 600 积分，可绘制 2 页；本机预览仍赠送 1,500 积分。每张漫画页 300 积分，重绘也扣 300；失败未完成页退回。已有账户余额不因更新代码而重置或补发欢迎积分。

价格和积分量保存在 `player/backend/payments.py`，服务端使用 `price_data` 创建一次性 Checkout，无须手动创建 Product / Price ID。本地测试使用银行卡 Checkout。正式环境使用 Stripe Managed Payments（Link 为销售方，由 Stripe 计算适用间接税并提供当地货币和方式）；三档基准价以美元计并含适用税。不含订阅或优惠券。

## 本地接入测试账户

1. 在 Stripe Dashboard 切换到 Sandbox / 测试环境，取得该环境的 Secret key。不要把密钥发到聊天里。
2. 安装官方 [Stripe CLI](https://docs.stripe.com/cli/install)，在自己的终端执行 `stripe login`。
3. 运行本地转发器，并保持终端窗口打开：

```sh
stripe listen --forward-to http://localhost:8101/api/payments/webhook
```

新版 CLI 也可使用 `stripe listen --all-snapshot --forward-to http://localhost:8101/api/payments/webhook`。使用 Snapshot 事件；处理器以签名和 Stripe API 核验结果为准。

4. CLI 会给出本次转发器的 `whsec_…`。把以下配置填入本项目独立的 `player/.env.stripe`；该文件不会覆盖存放 OpenAI 配置的 `.env.openai`。模板是 [player/.env.stripe.example](../player/.env.stripe.example)。

```dotenv
PANELPLAY_STRIPE_MODE=test
STRIPE_SECRET_KEY=sk_test_替换为自己的测试密钥
STRIPE_WEBHOOK_SECRET=whsec_替换为本次CLI转发器密钥
PANELPLAY_PUBLIC_URL=http://localhost:8101
```

这里的 `whsec_` 必须来自当前 CLI 转发器；它与 Dashboard 注册的 Webhook 密钥通常不同。`pk_test_` 不能代替 `sk_test_`。前端只跳转到服务端创建的 Checkout URL，不需要公开密钥或 Stripe.js。

5. 重启 Player。若正在生图，先等任务结束。可以双击项目启动器或使用 `python3 scripts/run.py stop` 再 `python3 scripts/run.py start --no-open`。
6. 打开 [本地积分页](http://localhost:8101/#coins)。看到 **STRIPE TEST MODE** 后选择套餐。在 Stripe 托管页面输入官方测试卡 `4242 4242 4242 4242`、任意未来有效期和三位 CVC。测试环境不移动真实资金。
7. 验证支付成功后只增加对应一档积分；刷新返回页、Stripe 重发回调都不应重复到账。取消支付不加积分。断网后恢复，可返回原购买确认链接继续查询。

不要仅使用 `stripe trigger checkout.session.completed` 判断本网站充值完成：它通常创建与 PanelPlay 本地订单无关的样例付款，处理器会忽略它。请从网站的套餐按钮发起一次真实的测试 Checkout。

## Railway 配置

先按 [Railway 部署文档](railway.md) 部署 Player 并挂载持久 Volume，保持 **1 worker / 1 replica**。在 Railway Variables 中增加：

```dotenv
PANELPLAY_STRIPE_MODE=test
STRIPE_SECRET_KEY=sk_test_自己的测试密钥
STRIPE_WEBHOOK_SECRET=whsec_云端Webhook密钥
PANELPLAY_PUBLIC_URL=https://你的域名
PANELPLAY_WELCOME_CREDITS=600
```

在同一个 Stripe 测试环境的 **Workbench → Webhooks / Event destinations** 添加 Snapshot 事件目标：

```text
https://你的域名/api/payments/webhook
```

订阅以下事件：

```text
checkout.session.completed
checkout.session.async_payment_succeeded
checkout.session.async_payment_failed
checkout.session.expired
charge.refunded
charge.dispute.created
charge.dispute.updated
charge.dispute.closed
```

把这个云端目标的 Signing secret 填入 Railway 的 `STRIPE_WEBHOOK_SECRET`，不要使用本地 CLI 的密钥。事件目标选择与你安装的 Stripe Python SDK 兼容的稳定 API 版本；当前锁定 SDK 为 17.1.0，默认 API 版本为 `2026-11-18.endive`，事件目标选择同一版本。处理器接收 Snapshot 事件，并会重新读取 Checkout / PaymentIntent / Charge 的最新状态。

正式接入时，在真实环境重新创建同一路径的 Webhook，将 mode 改为 `live` 并换成 `rk_live_…`（或 `sk_live_…`）和真实目标的 `whsec_…`。只有 hosted 模式 + HTTPS 才允许 live；本机 8101 拒绝真实支付。测试环境与真实环境使用独立数据 Volume / 部署，避免混用测试积分和真实账户。完成真实测试账户联调后再切换；当前代码交付的 `.env.stripe` 密钥为空、mode 为 disabled，未连接任何商户密钥，也未做实际 Stripe Sandbox 交易。

## 账户恢复与余额

购买前需要邮箱密码登录。漫画、积分和交易记录绑定到账户；换浏览器后使用相同邮箱密码登录即可找回，不会再次发放欢迎积分。Account 中的 Save Recovery Key 是可选备份；忘记密码可在登录页用恢复码设置新密码。服务端只保存恢复码哈希，不放入 Stripe metadata、日志或 ZIP。

本机更新后，第一个注册账户原位接管旧 `local` 空间。旧 Stripe 订单的 owner 仍为 `local`，因此待确认订单和后续 Webhook 会继续记入原账本；其他本机账户用各自的隔离空间，不会共享旧余额。

## 可靠性与退款

- 只有服务端套餐白名单可决定价格和积分，客户端提交的金额、积分量和归属信息会被拒绝。
- `requestId` 在浏览器本次会话与后端订单中保持稳定，创建 Session 时带相同 Stripe idempotency key。模糊网络错误不会自动新建另一笔订单。
- Webhook 路由无需访客登录或浏览器 CSRF，但必须通过原始请求体的 Stripe 签名与时间校验；其他写操作继续要求登录与 CSRF。
- 通过 Stripe 当前 Session、PaymentIntent 和 Charge 核对币种、金额、状态、mode、metadata 和本地订单。前端 `success` 参数不会触发无凭据加分。
- 余额变化与该订单的积分记账点写入同一个原子 JSON，进程在写入前后中断都可用重放修复；图片生成和购买共同使用账本锁。
- Stripe Dashboard 发起退款后，按累计退款金额扣回对应比例积分；不足一个积分的剩余部分向下取整。已花掉的积分被退款时允许余额变负，避免重复消费。Webhook 本身不主动调用退款接口。
- 争议期间冻结该笔订单对应积分；Stripe 当前争议状态为 won / warning_closed 时恢复退款后仍有效的积分。重复或乱序事件以 Stripe 最新状态核验，不重复增加余额。
- 订单保存在私有 `data/payment-orders/`，访客账本保存在 `data/visitors/<id>/player-account.json`。不要提交、静态开放、复制进 Docker 镜像，或删除 Volume。继续使用一个进程和一个副本；多进程部署需要事务数据库。

官方依据：[Checkout 自动履约](https://docs.stripe.com/checkout/fulfillment?ui=full-page)、[Webhook 签名与本地转发](https://docs.stripe.com/webhooks)、[幂等请求](https://docs.stripe.com/api/idempotent_requests)、[测试卡](https://docs.stripe.com/testing)。

## Stripe API 兼容

SDK 17.1.0 使用 `2026-11-18.endive`。创建 Checkout 必须使用 `allowed_payment_method_types`；旧的 `payment_method_types` 自 `2026-09-30.endive` 已移除。见 [官方迁移说明](https://docs.stripe.com/changelog/endive/2026-09-30/remove-payment-method-types-checkout-sessions)。标准测试订单保存 `checkoutSchema=2`，正式 Managed Payments 订单保存 `checkoutSchema=3`；均保存版本化的 `stripeIdempotencyKey`。重试始终使用已保存的键。未知状态的旧订单保持原键，不因为超时或幂等冲突自动换键。只有明确确认旧请求被拒绝且没有产生 Session，才可迁移该失败订单的请求版本。

正式 Checkout 仅售 PanelPlay 自动云端漫画生成页数，无现金价值或转让功能。商品使用 Stripe Tax 的个人用途云端 AI 服务类目 `txcd_10105001`，账本仍按 Stripe 的美元基准价核对，购物者本地金额以 Stripe Checkout 为准。参考 [Managed Payments 官方接入要求](https://docs.stripe.com/payments/managed-payments/update-checkout)和[支持的税务类目](https://docs.stripe.com/payments/managed-payments/eligibility#eligible-tax-codes)。
