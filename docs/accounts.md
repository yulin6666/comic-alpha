# OpenAI 配置与登录账户

Player 在本地和 Railway 都固定调用 OpenAI 官方 API。Studio 保留原有本地创作方式。

## 你在哪里填 Key

本机打开 `player/.env.openai`，填入下面这行，保存后重启 Player：

```dotenv
OPENAI_API_KEY=在这里填写你的真实Key
PANELPLAY_IMAGE_MODEL=gpt-image-2
PANELPLAY_IMAGE_SIZE=1024x1536
PANELPLAY_IMAGE_QUALITY=medium
OPENAI_IMAGE_TIMEOUT=600
```

该文件已被 Git 和源码包排除，不会从网站提供给用户。不要把 Key 发到聊天、写进前端或提交到 GitHub。已有旧 `.env` 中的 OpenAI Key 仍可作为兼容回退；新文件和 Railway 环境变量优先。Railway 在服务 → Variables 中设置同名变量，不上传真实配置文件。模板 `.env.openai.example` 可公开提交。无需用户选择模型或自行配置接口；官方 API 地址固定。

## 第一次登录

1. 打开网站右上角 **Sign In**，再选 **Create Account**。
2. 填邮箱、显示名，以及至少 12 字符的密码。本机模式不发送邮件。托管版可按下面的步骤启用邮箱验证。
3. 本机第一个账户会绑定原有漫画、照片、积分和充值记录；不会重新补发欢迎积分。以后用同一邮箱密码登录。
4. 其他新账户独立保存作品和余额，Railway 默认赠送 600 积分（本机预览保留 1,500 积分）。每页仍扣 300 积分。
5. 头像菜单和 Account 页面都有 **Sign Out**。退出使该会话失效，后台已提交的绘制继续保存。重新登录后可回来查看。

Account 支持修改显示名、修改密码。改密码会使其他会话失效。可选 Save Recovery Key 下载备用恢复码；忘记密码时，在 Sign In → Recover with a saved key 输入恢复码并设置新密码。恢复码重置密码后失效，需要重新保存；当前未接入邮件找回密码。Google 登录已接入，配置见 [Google 登录](google-login.md)。

旧版云端用户可在原浏览器注册来绑定原空间；如果只有旧恢复码，先在登录页恢复，再注册。密钥和恢复码始终私密，恢复码不会写入导出漫画或支付订单。

## 数据保留

私有数据目录中的 `auth.sqlite` 保存账户和会话，`.auth-session-secret` 保存本机 Cookie 签名密钥；既有 JSON 积分账本、漫画清单和照片路径不迁移。一起备份这些文件。Railway 使用持久 Volume、1 worker、1 replica；不要把私有目录加入源码包。

Google 账户可通过 Continue with Google 登录。已有邮箱密码账户需先登录，再在 Account 绑定相同邮箱的 Google 账户，积分与作品保持原样。配置见 [Google / Gmail 登录](google-login.md)。

## 托管版邮箱验证（不使用邀请码）

1. 先保持 `PANELPLAY_EMAIL_VERIFICATION=disabled`（默认）。此时服务可正常启动，不依赖邮件密钥，不发送验证码，也不影响原有登录和使用流程。
2. 在 Resend 验证发信子域名 `mail.castmycomic.com`，按控制台给出的记录完成 DNS 验证。使用仅允许该域名发信的 API Key。参考 [Resend 发信文档](https://resend.com/docs/api-reference/emails/send-email)。
3. 在 Railway 网站服务的私有变量里**先**设置 `RESEND_API_KEY` 及 `PANELPLAY_EMAIL_FROM=PanelPlay <verify@mail.castmycomic.com>`，不要将真实密钥放入前端、仓库或日志。先在隔离环境用自己控制的邮箱验证发件人及投递。
4. 确认发件人和投递正常后才设置 `PANELPLAY_EMAIL_VERIFICATION=required` 并部署。required 缺少任一设置、发件地址格式不正确或模式拼写异常时，新版本会拒绝启动。启动检查不会调用发信服务，也不能证明域名或密钥有效。收不到邮件时先检查 Resend 投递记录；如需恢复旧流程，将模式改回 disabled 并重新部署。已验证状态仍会保留。

启用后，新邮箱用户从网页注册时会进入验证码页并触发发信。已注册但尚未验证的用户可照常登录、阅读、查看历史和已有订单，点击 Account 或 My Comics 的 **Verify Email** 验证。创建作品、提交绘制和开启新的付款前必须验证；已绑定且通过 Google 身份验证、邮箱与本站账户一致的用户无须重复验证。付款回调及已有订单对账不受阻。不会向历史用户批量发信，不重发或修改 600 欢迎积分；邮箱验证不是密码重置。

每个六位验证码有效 10 分钟，仅可用一次，验证错误 5 次后失效。重新申请会使旧码失效。每次申请至少间隔 60 秒；每个账户每小时最多申请 4 次，单一来源地址每小时最多 30 次，站点滚动 24 小时最多 90 次（包括投递失败的尝试）。来源地址取服务直接看到的地址；代理出口可能共享额度。验证码不写入 URL，服务端只保存带密钥的摘要。仅在用户登录且通过 CSRF 校验后允许请求和验证；验证码仅发送到当前用户的注册邮箱。
