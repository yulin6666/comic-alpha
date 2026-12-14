# PanelPlay 的 Railway 部署步骤

部署的是 PanelPlay Player。用户看漫画开场、选择剧情、上传两张照片，再生成自己出演的漫画。首页品牌为 panelplay，提供邮箱密码账户与 Google 登录，每个账号独立保存作品和积分。

## 第 1 步　确认 GitHub 中是 Player 代码

打开 `yulin6666/comic-alpha` 仓库，选择 `main` 分支。根目录应有 `Dockerfile` 和 `player/`。`player/static/index.html` 是 PanelPlay 页面，容器入口为 `wsgi:application`。仓库名称继续使用 `comic-alpha`。

## 第 2 步　设置 Railway 网站服务

打开 Railway 的 `comic-alpha` 项目，选择带网址的网站服务。

1. Source 连接 `yulin6666/comic-alpha` 的 `main` 分支，Root Directory 设为 `/`。
2. Build Command、Start Command、Pre-deploy Command 全部留空，由根目录 Dockerfile 构建启动。
3. Healthcheck Path 填 `/api/health`，Replicas 设为 `1`，关闭 App Sleeping / Serverless。
4. Networking 中使用现有网站域名或 Generate Domain。目标端口为 `8080`。
5. 如果之前按创作工作台的文档配置过，将旧的 `alembic upgrade head` 预部署命令清空，将健康检查改为上述路径，并停止旧 `worker` 服务。

## 第 3 步　给网站挂载存储卷

在项目画布添加 Volume，关联网站服务，挂载目录填 `/data`。账号数据库、生成后的漫画、积分账本与旧版可能留存的照片都在这里；一次性上传仅在生成任务中临时处理；用户单独授权保存的压缩照在 `/data/saved-portraits/<account-id>/`，不应加入应用恢复导出。当前版本使用一个 Gunicorn worker 和一个服务实例。[Railway 存储卷说明](https://docs.railway.com/volumes)

## 第 4 步　填写网站变量

到网站服务的 **Variables → RAW Editor**，粘贴下面这段，替换三处尖括号内容，保存。`PANELPLAY_PUBLIC_URL` 填你的实际网站地址。

```dotenv
PANELPLAY_MODE=hosted
PORT=8080
PANELPLAY_DATA_DIR=/data
PANELPLAY_PUBLIC_URL=https://comic-alpha-production.up.railway.app
OPENAI_API_KEY=<你的OpenAI密钥>
PANELPLAY_SESSION_SECRET=<随机会话密钥>
PANELPLAY_ADMIN_PASSWORD=<独立管理员口令>
PANELPLAY_IMAGE_MODEL=gpt-image-2
PANELPLAY_IMAGE_SIZE=1024x1536
PANELPLAY_IMAGE_QUALITY=medium
OPENAI_IMAGE_TIMEOUT=600
PANELPLAY_WELCOME_CREDITS=600
PANELPLAY_DAILY_PAGE_LIMIT=30
PANELPLAY_FREE_DAILY_PAGE_LIMIT=6
PANELPLAY_MAX_PENDING_JOBS=8
PANELPLAY_STRIPE_MODE=disabled
RAILWAY_DEPLOYMENT_DRAINING_SECONDS=660
```

在本机终端运行 `openssl rand -hex 32`，用输出填 `PANELPLAY_SESSION_SECRET`。再运行一次，作为独立的 `PANELPLAY_ADMIN_PASSWORD`，保存好管理员口令。

Player 使用图片模型重绘已有分镜。模型配置名为 `PANELPLAY_IMAGE_MODEL`，当前值为 `gpt-image-2`。邮箱密码注册由 Player 自己处理，登录会话密钥使用 `PANELPLAY_SESSION_SECRET`。在 Resend 验证发件子域（例如 `mail.castmycomic.com`）后，在 Railway Variables 填发信密钥 `RESEND_API_KEY` 与 `PANELPLAY_EMAIL_FROM`（例如 `Cast My Comic <verify@mail.castmycomic.com>`）。先确认真实邮件送达，再把 `PANELPLAY_EMAIL_VERIFICATION` 设置为 `required`；缺少发信配置时先保留 `disabled`，不要阻断邮箱登录。

## 第 5 步　启用 Google 登录

1. 打开 Google Cloud 的 **Google Auth Platform**，选择自己的 Web application OAuth 客户端。
2. 在 **Authorized redirect URIs** 添加 `https://comic-alpha-production.up.railway.app/auth/google/callback`，将域名换成实际网址。
3. 将这个 Google 客户端的 Client ID、Client Secret 填进网站服务的 Railway Variables。

```dotenv
GOOGLE_CLIENT_ID=你的Google客户端ID.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=你的Google客户端密钥
```

4. 在 Google 的 Audience 中允许目标用户访问，按控制台提示完成发布和必要验证。保存 Railway 变量后部署。

Google 的这组凭据直接填进 Player 服务。完整设置和同邮箱账号绑定说明见 [Google 登录文档](google-login.md)。

## 第 6 步　部署并确认页面

点击 Railway 的 Deploy，等网站服务部署成功。打开网站，应看到 panelplay 首页。再访问 `https://你的域名/api/health`，返回中应有 `"app":"PanelPlay Player"`。

点 **Sign In**，测试 **Continue with email** 注册登录。Google 凭据配置完成后，测试 **Continue with Google**。邮箱登录使用网站密码，账户恢复方式见 [账户说明](accounts.md)。

## 第 7 步　上传漫画素材

首页目录由已导入的故事生成。先在保留完整素材的本机 PanelPlay 目录导出私有素材包。

```bash
cd /Users/lindediannao/Documents/project/comic/panelplay/player
uv run python backend/episode_bundle.py export ../.runtime/cheap-ex.zip --story cheap-ex
```

打开 `https://你的域名/admin`，输入第 4 步的管理员口令，上传 ZIP。每部故事导出一个 ZIP，逐个导入。可运行 `uv run python backend/episode_bundle.py --help` 查看全部故事标识。素材包通过管理页传入，源码仓库只发布程序和网站封面。

## 第 8 步　检查照片生成与账户隔离

1. 用账号 A 选择故事，阅读开场、选择分支，再上传两张照片。默认赠送 600 积分，每页使用 300 积分。真实生成会使用 OpenAI API 额度。
2. 用另一浏览器注册账号 B，确认作品列表和余额独立，B 访问 A 的照片或作品地址应返回 404。
3. 生成完后重启服务，确认 A 再次登录仍能看到原有作品和余额。
4. 在 Railway 为 `/data` 存储卷配置备份。每日上限维持 30 页（UTC 00:00 重置），其中最多 6 页可用非购买积分；可将 `PANELPLAY_FREE_DAILY_PAGE_LIMIT` 设为 `0` 暂停试用，不改余额或付费容量。付款积分按账本区分，不改变旧账号余额。同一账号最多同时接受一个绘制任务。
5. 用已有管理员口令登录 `/admin/live` 查看实时运营看板。前台标签页每 30 秒更新注册、用量及订单数据；后台标签会暂停，回来后自动补刷。后台操作和导入仍在 `/admin`。告警和匿名用量汇总见 [Telegram 监控](telegram-operations.md)。

## 常见问题

| 现象 | 检查方法 |
| --- | --- |
| 仍看到创作工作台 | 检查部署提交是否为当前 `main`，Dockerfile 是否构建 `player/`，然后刷新网站。 |
| 启动时报会话密钥或管理员口令错误 | `PANELPLAY_SESSION_SECRET` 至少 32 字符，`PANELPLAY_ADMIN_PASSWORD` 至少 16 字符。 |
| 启动时报挂载路径错误 | 确认网站挂载了 Volume，挂载路径与 `PANELPLAY_DATA_DIR` 都是 `/data`。 |
| 健康检查失败 | 使用 `/api/health`，查看部署日志中的具体启动错误。 |
| 首页还没有漫画 | 用 `/admin` 导入私有故事 ZIP。 |
| Google 按钮不可用 | 检查 `GOOGLE_CLIENT_ID`、`GOOGLE_CLIENT_SECRET` 都已配置并部署。 |
| Google 回调错误 | 核对 Google 客户端登记了实际域名下的 `/auth/google/callback`。 |
| 需要找回邮箱密码 | 使用 Account 中预先保存的恢复码，步骤见账户说明。 |

更多本地运行和备份边界见 [运行说明](railway.md)，可选充值配置见 [Stripe 文档](stripe.md)。
