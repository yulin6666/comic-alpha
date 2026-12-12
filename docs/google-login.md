# Google / Gmail 登录

使用 Google 官方 Python 库 `google-auth-oauthlib` 完成服务端 OAuth 授权码流程，`google-auth` 验证 Google ID Token。前端提供 Continue with Google 和 Continue with email；用户在 Google 页面选择账户，再返回 PanelPlay。Gmail 和符合条件的其他 Google 账户都可使用。

## 你已有 Web application OAuth 客户端，接下来这样填

1. 在本机打开 `player/.env.google`，只在本地填写：

```dotenv
GOOGLE_CLIENT_ID=你的Web客户端ID.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=你的客户端密钥
```

保存后重启 Player。文件已加入忽略规则，网站不会提供该文件，也不向前端返回 Client Secret。可公开提交的模板是 `player/.env.google.example`。这组配置与 OpenAI、Stripe 密钥分开。

2. Google Cloud → Google Auth Platform → Clients → 选择该 Web application，在 **Authorized redirect URIs** 添加精确地址：

```text
http://localhost:8101/auth/google/callback
```

没有末尾斜线。本地浏览器也使用 `http://localhost:8101`，不要混用 localhost 与 127.0.0.1。部署后再添加：

```text
https://你的实际域名/auth/google/callback
```

这版采用服务端跳转，不依赖浏览器 Google JavaScript SDK，所以只配置 Authorized JavaScript origins 不能替代回调 URI。

3. Google Auth Platform → Branding，填写自己的产品名称、支持邮箱及 Google 要求的网站信息；Data Access 仅保留基本身份权限 `openid`、`email`、`profile`。代码中的 email/profile 使用对应 userinfo 标准 scope URL，不请求 Gmail 邮件、Drive 或联系人权限。无需启用 Gmail API，也不需要 Gemini Key。
4. 在 Audience 检查发布状态和用户范围。如果是 External / Testing，先把自己的测试 Gmail 加入 Test users。对外开放时按控制台指引切换发布状态，并完成 Google 要求的品牌/域名验证。
5. 打开网站 Sign In → Continue with Google，选择测试账户。成功返回后查看账户、作品和积分，然后 Sign Out，再用 Google 登录，应回到同一账户，不重复赠送积分。

## Railway

在 Player 服务 Variables 填入相同的 `GOOGLE_CLIENT_ID` 和 `GOOGLE_CLIENT_SECRET`，并确保 `PANELPLAY_PUBLIC_URL` 与最终 HTTPS 网站域名一致。重新部署后访问实际域名。不要上传真实 `.env.google`；本地和云端可以使用同一个 Web 客户端上登记的多个回调 URI，也可以为不同环境创建独立客户端。

## 原有账户和积分

- 首次 Google 登录自动创建账户；本机第一个账户仍原位绑定原有漫画、照片和 Stripe 余额，不重新赠送已有账本的欢迎积分。
- 如果邮箱已用密码注册，Google 登录会提示先用原密码登录；然后到 Account → Google Sign-In，输入当前 PanelPlay 密码，点击 Connect Google 并选择相同邮箱的 Google 账户。绑定不改变作品、积分、订单或原密码。
- 不会仅凭邮箱相同就静默合并账户。Google 身份以稳定的 `sub` 标识绑定，Google 邮箱名称改变后仍回到同一份账户。
- 仅用 Google 创建的账户不要求设置 PanelPlay 密码；在 Google 页面输入 Google 密码。网站邮箱登录仍使用之前的 PanelPlay 密码，不会要求用户把 Google 密码填到本站。
- Sign Out 撤销 PanelPlay 当前会话；不会退出用户的整个 Google 账户。下次登录会提供 Google 账户选择。

## 验证与排查

- 按钮暂不可用：检查这两个变量是否都填写、是否已重启。不要把密钥发到聊天里。
- `redirect_uri_mismatch`：逐字核对 Google 控制台里的协议、域名、端口、路径和末尾斜线。
- `access_denied`：检查测试用户和 Audience 设置；用户主动取消也会返回取消提示。
- 回站提示过期：请从网站重新点击 Google 按钮，不复用以前的回调地址。流程的 state 与浏览器绑定、10 分钟有效且一次性使用；PKCE、nonce、ID Token 签名、issuer、audience 和有效期在服务端验证。
- 回调中的授权码、Google ID/access token 和 Client Secret 不写入作品、ZIP、账户 Cookie 或账本；应用访问日志会隐藏回调查询字符串。只保存 Google 身份标识及短期流程数据。

自动检查使用临时账户、临时密钥和本地签名的测试 ID Token，拦截 Google HTTP 响应。浏览器检查拦截 Google 页面跳转，不会操作你的 Google 账户。填写真实凭据后仍需由你在浏览器完成一次真实授权验证。

官方参考：[Google 服务端 OAuth](https://developers.google.com/identity/protocols/oauth2/web-server)、[OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect)、[Google 登录配置](https://developers.google.com/identity/gsi/web/guides/get-google-api-clientid)、[官方 Python Flow](https://google-auth-oauthlib.readthedocs.io/en/latest/reference/google_auth_oauthlib.flow.html)。
