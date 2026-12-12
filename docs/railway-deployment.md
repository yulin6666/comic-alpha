# 把 ComicPerfect 部署到 Railway

从第 1 步开始，做到第 9 步，你就可以用两个账号验证各自的作品空间。本文使用 Railway 提供的网址、Auth0 邮箱登录和 OpenAI 生成漫画。代码已经在 GitHub，配置在 Railway 网页上完成。

## 第 1 步　在 Railway 创建空项目

1. 登录 [Railway 控制台](https://railway.com/dashboard)。
2. 点 **New Project → Empty Project**，项目名可以填 `comic-alpha`。
3. 进入项目，确认顶部选中 `production` 环境。后面所有 Railway 操作都在这张项目画布里完成。

## 第 2 步　添加数据库和图片存储

1. 在画布点 **+ New**，搜索 **PostgreSQL** 并添加。把数据库服务名设为 `Postgres`，用来存账号、草稿和任务。
2. 再点 **+ New → Bucket**，创建一个私有存储桶，显示名填 `media`，用来存漫画图片。
3. 如果画布顶部出现待发布改动，点 **Deploy**。等数据库可用，点开 **media → Credentials**，确认能看到 Bucket 名和访问凭据。

服务名的大小写按上面填写，第 6 步的配置会按这两个名字自动取值。[Railway 数据库说明](https://docs.railway.com/databases/postgresql) · [Bucket 变量说明](https://docs.railway.com/storage-buckets)

## 第 3 步　创建 Web，拿到网站地址

1. 在画布点 **+ New → Empty Service**，把服务命名为 `Web`。
2. 打开 **Web → Settings → Networking → Public Networking → Generate Domain**。如果要求填写目标端口，填 `8080`。
3. 复制生成的域名，在前面加上 `https://`，末尾不加斜线。比如域名是 `comic-production-1234.up.railway.app`，你就记下 `https://comic-production-1234.up.railway.app`。

下文的 **网站地址** 都指这一步拿到的真实地址。此时网页还没部署，先拿到域名就可以继续。[Railway 公网域名说明](https://docs.railway.com/networking/public-networking)

## 第 4 步　在 Auth0 开通登录，拿到三项 OIDC 配置

1. 注册 [Auth0](https://auth0.com/signup)，进入控制台。如果提示创建 Tenant，按页面提示完成。
2. 点 **Applications → Applications → Create Application**，名称填 `ComicPerfect`，类型选 **Regular Web Application**，点 **Create**。
3. 进入该应用的 **Settings**。假设第 3 步的网站地址是 `https://comic-production-1234.up.railway.app`，按下表填三行。**把示例域名换成自己的域名**，保留表中的路径，然后点 **Save Changes**。

   | Auth0 页面上的字段 | 填写示例 |
   | --- | --- |
   | Application Login URI | `https://comic-production-1234.up.railway.app/auth/login` |
   | Allowed Callback URLs | `https://comic-production-1234.up.railway.app/auth/callback` |
   | Allowed Web Origins | `https://comic-production-1234.up.railway.app` |

4. 在应用的 **Credentials** 里将认证方式设为 **Client Secret (Basic)** 并保存。在应用的 **Connections** 里启用邮箱密码连接，通常叫 `Username-Password-Authentication`。要让访客自行注册，在 **Authentication → Database → 对应连接** 中确认 **Disable Sign Ups** 已关闭。
5. 取出下面三项。保留 Auth0 页面，第 6 步会把它们填进 Railway。

   | 第 6 步要填的变量 | 去哪里取值 |
   | --- | --- |
   | `OIDC_ISSUER_URL` | **Settings → Domain**。例如 Domain 是 `dev-abc.us.auth0.com`，就填 `https://dev-abc.us.auth0.com/`，保留最后的 `/`。 |
   | `OIDC_CLIENT_ID` | **Settings → Client ID**，原样复制。 |
   | `OIDC_CLIENT_SECRET` | **Credentials → Client Secret**，显示后复制。真实值只填进 Railway。 |

如果想确认 issuer，在浏览器打开 `https://你的Auth0域名/.well-known/openid-configuration`，复制其中 `issuer` 字段的值。[Auth0 应用设置](https://auth0.com/docs/get-started/applications/application-settings) · [客户端凭据](https://auth0.com/docs/get-started/applications/credentials)

## 第 5 步　准备 AI 密钥和网站密钥

1. 登录 [OpenAI API Keys](https://platform.openai.com/api-keys)，在用于运营网站的项目里创建一个 Secret Key。确认该项目有 API 余额或已启用计费。
2. 从该项目有权使用的模型中，记下**一个文字模型 ID** 和**一个图片模型 ID**。文字模型需要支持 Chat Completions，图片模型需要支持 Images API 的生成和编辑。第 6 步填模型的 API 名称。[OpenAI 模型目录](https://developers.openai.com/api/docs/models)
3. 在你自己电脑的终端运行下面这行，复制输出的整串字符。它是网站自己的 `SECRET_KEY`，生成一次即可。

   ```bash
   openssl rand -hex 32
   ```

## 第 6 步　在 Railway 填变量，部署 Web

1. 回到 **Railway → Web → Variables → RAW Editor**，粘贴下面整段。把 **8 处尖括号占位符**连同尖括号一起换成自己的值，形如 `${{Postgres.DATABASE_URL}}` 的引用保留原样。这里是 Railway 的变量编辑器，密钥不用写进 GitHub。

   ```dotenv
   APP_MODE=cloud
   PORT=8080
   PUBLIC_BASE_URL=<第3步的网站地址>
   OIDC_ISSUER_URL=<第4步的issuer完整地址>
   OIDC_CLIENT_ID=<第4步的Client ID>
   OIDC_CLIENT_SECRET=<第4步的Client Secret>
   SECRET_KEY=<第5步终端生成的随机字符串>
   OPENAI_API_KEY=<第5步的OpenAI密钥>
   AI_TEXT_PROVIDER=openai
   AI_TEXT_MODEL=<第5步的文字模型ID>
   AI_IMAGE_PROVIDER=openai
   AI_IMAGE_MODEL=<第5步的图片模型ID>
   DATABASE_URL=${{Postgres.DATABASE_URL}}
   S3_BUCKET=${{media.BUCKET}}
   S3_ENDPOINT_URL=${{media.ENDPOINT}}
   S3_REGION=${{media.REGION}}
   S3_ACCESS_KEY_ID=${{media.ACCESS_KEY_ID}}
   S3_SECRET_ACCESS_KEY=${{media.SECRET_ACCESS_KEY}}
   ALLOW_REGISTRATION=true
   NEW_USER_CREDITS=0
   GENERATION_ENABLED=true
   DAILY_GENERATION_BUDGET=1000
   ```

2. 保存变量。到 **Web → Settings → Deploy**，把 **Pre-deploy Command** 填为 `alembic upgrade head`，把 **Healthcheck Path** 填为 `/api/readyz`。启动命令和构建命令都留空，Railway 会使用仓库里的 Dockerfile。
3. 到 **Web → Settings → Source → Connect Repo**，选 `yulin6666/comic-alpha`，分支选 `main`，**Root Directory** 保持仓库根目录 `/`。如果找不到仓库，按页面提示给 Railway 的 GitHub App 授予该仓库的访问权限。
4. 点画布顶部 **Deploy** 应用待发布改动。在 **Web → Deployments** 等部署成功，再用浏览器打开 **网站地址加上 `/api/readyz`**。看到 `{"status":"ok"}`，说明网站已启动且能读到数据库。

## 第 7 步　创建 Worker，让网站能生成漫画

1. 在同一画布点 **+ New → Empty Service**，命名为 `Worker`。
2. 打开 **Worker → Variables → RAW Editor**，原样粘贴并保存下面这段。它读取 Web 配好的登录密钥和 AI 配置，以及同一个数据库和图片桶。[Railway 变量引用说明](https://docs.railway.com/variables)

   ```dotenv
   APP_MODE=cloud
   PUBLIC_BASE_URL=${{Web.PUBLIC_BASE_URL}}
   SECRET_KEY=${{Web.SECRET_KEY}}
   OIDC_ISSUER_URL=${{Web.OIDC_ISSUER_URL}}
   OIDC_CLIENT_ID=${{Web.OIDC_CLIENT_ID}}
   OIDC_CLIENT_SECRET=${{Web.OIDC_CLIENT_SECRET}}
   AI_TEXT_PROVIDER=${{Web.AI_TEXT_PROVIDER}}
   AI_TEXT_MODEL=${{Web.AI_TEXT_MODEL}}
   AI_IMAGE_PROVIDER=${{Web.AI_IMAGE_PROVIDER}}
   AI_IMAGE_MODEL=${{Web.AI_IMAGE_MODEL}}
   OPENAI_API_KEY=${{Web.OPENAI_API_KEY}}
   DATABASE_URL=${{Postgres.DATABASE_URL}}
   S3_BUCKET=${{media.BUCKET}}
   S3_ENDPOINT_URL=${{media.ENDPOINT}}
   S3_REGION=${{media.REGION}}
   S3_ACCESS_KEY_ID=${{media.ACCESS_KEY_ID}}
   S3_SECRET_ACCESS_KEY=${{media.SECRET_ACCESS_KEY}}
   ALLOW_REGISTRATION=${{Web.ALLOW_REGISTRATION}}
   NEW_USER_CREDITS=${{Web.NEW_USER_CREDITS}}
   GENERATION_ENABLED=${{Web.GENERATION_ENABLED}}
   DAILY_GENERATION_BUDGET=${{Web.DAILY_GENERATION_BUDGET}}
   ```

3. 到 **Worker → Settings → Deploy**，把 **Start Command** 填为 `python -m cloud.worker`。**Pre-deploy Command**、**Healthcheck Path** 和公网域名都留空。
4. 到 **Worker → Settings → Source → Connect Repo**，同样选择 `yulin6666/comic-alpha` 的 `main` 分支，根目录保持 `/`，构建命令留空。点 **Deploy**，在 **Worker → Deployments** 确认它持续运行。

## 第 8 步　注册第一个账号，给自己加 30 点测试额度

1. 浏览器打开第 3 步的网站地址，点 **登录或创建账号**，在 Auth0 注册并登录。返回网站后点侧栏底部的 **云端账号与额度**，在「我的账号与创作空间」里复制**账号编号**。新账号显示 0 点是第 6 步设定的初始额度。
2. 在自己 Mac 的终端登录 Railway CLI。已装好 CLI 的可以跳过第一行。[Railway CLI 安装说明](https://docs.railway.com/cli)

   ```bash
   brew install railway
   railway login
   ```

3. 回到 Railway 画布，右键 **Web → Copy SSH Command**。把复制的命令粘到本机终端运行。首次连接按提示注册 SSH 密钥。连上 Web 容器后，再运行下面两行。[Railway SSH 说明](https://docs.railway.com/cli/ssh)

   ```bash
   cd /app/backend
   python -m cloud.admin check
   ```

4. 看到 `Database and private bucket: OK` 后，把下面的 `USER_UUID` 换成第 1 项复制的**账号编号**，执行一次。看到 `Credits granted` 后，回网站点 **刷新状态**，余额应为 **30**。

   ```bash
   python -m cloud.admin grant --user-id USER_UUID --credits 30
   ```

## 第 9 步　用两个账号验收，再把网址发给用户

1. **验证生成。** 用第一个账号 A 新建一个有明显标题的草稿，生成一页分镜和一张漫画图。在「我的账号与创作空间 → 最近生成任务」看到「已完成」，刷新后还能查看结果。这一步会使用你的模型 API 额度。
2. **验证账号隔离。** 用另一个浏览器配置文件注册账号 B。B 应看到自己的空白空间。把 A 的同站漫画图片地址复制到 B 的浏览器打开，应返回 `404`。再切回 A，确认同一张图仍能打开。
3. **验证保存。** 等所有生成任务完成，重新部署 Web 和 Worker。回到 A，确认草稿、图片和任务记录还在，点「导出全部作品」能下载 ZIP。
4. **决定访客能用多少。** 保持 `NEW_USER_CREDITS=0` 时，访客可注册，由你按第 8 步发点后开始生成。要让访客注册后立即试用，就在 Web 修改 `NEW_USER_CREDITS` 为你愿意赠送的点数，并发布 Web、Worker 的变量改动。该值只影响此后新建的账号。`DAILY_GENERATION_BUDGET` 的单位是全站每日点数，模型费用以供应商账单为准。
5. 为 Postgres 开启备份，为图片桶保存独立副本。确认能从备份恢复作品和图片后，把第 3 步的 **Web 网站地址** 发给用户。[Railway 备份说明](https://docs.railway.com/volumes/backups)

<details>
<summary>卡住时按现象查</summary>

| 看到的现象 | 先检查哪里 |
| --- | --- |
| 构建提示找不到 `backend` 或 `frontend` | Web 和 Worker 的 Root Directory 都应指向仓库根目录，使用根目录的 Dockerfile。 |
| `Missing required cloud configuration` | 日志会列出变量名。到报错的服务打开 Variables，检查拼写和引用的服务名，然后部署改动。 |
| 网站返回 502，或健康检查失败 | 打开 Web 的部署日志。检查迁移是否成功、域名目标端口与 `PORT` 是否同为 8080，以及健康检查路径是否为 `/api/readyz`。 |
| Auth0 显示 Callback URL mismatch | 将「Web 的 `PUBLIC_BASE_URL` 加 `/auth/callback`」完整复制进 Auth0 的 Allowed Callback URLs 并保存。 |
| 没有注册入口，或回到登录页 | 检查 Auth0 的邮箱密码连接和注册开关、Client Secret (Basic)、issuer 末尾的斜线，以及 Web 的 `ALLOW_REGISTRATION=true`。 |
| 有余额但任务一直「排队中」 | 看 Worker 的部署日志，核对启动命令和 `DATABASE_URL` 与第 7 步一致。若任务变为「未完成」，再核对模型 ID、API Key 和模型权限。 |
| `cloud.admin check` 的 Bucket 检查失败 | 打开 `media → Credentials`，确认桶使用 virtual-hosted 寻址，并核对五个 `S3_` 引用都来自这个桶。 |

</details>

<details>
<summary>上线后维护、更新和回滚</summary>

- **发布新版本。** 在 Web 将 `GENERATION_ENABLED` 临时改成 `false` 并部署。进入 Web 容器运行 `python -m cloud.admin status`，等排队和运行中的任务清空。备份数据库与图片后，先部署新 Web 完成迁移，再部署相同提交的 Worker，恢复生成开关并试跑任务。
- **回滚。** 将 Web 和 Worker 都部署到已验证的旧提交。代码回滚后数据库仍在新版本，需要先确认旧代码兼容现有表结构。需要恢复数据时，在独立环境还原 PostgreSQL 和相同对象路径的图片副本，验证通过再切换。
- **任务显示「待核对」。** 先核对供应商记录。确认需要退还账号点数时，在容器中运行 `python -m cloud.admin resolve --job-id JOB_UUID --refund`。确认保留扣点时，省略 `--refund`。
- **账号和数据清理。** `python -m cloud.admin users` 可查账号编号和余额。`cleanup` 清理过期会话与限流计数。`gc --older-days 90` 默认只统计孤立图片，审核备份与保留期后可加 `--apply` 删除。处理删号申请时，先核对身份和导出，再运行 `python -m cloud.admin delete-user --user-id USER_UUID --confirm USER_UUID`。如需禁止再次登录，也要在 Auth0 禁用该用户。

完整变量和默认值见[生产变量模板](../.env.production.example)。账号隔离、任务和额度的实现见[云端架构说明](cloud-architecture.md)。

</details>
