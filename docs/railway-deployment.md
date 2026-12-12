# Railway 部署文档：公网、多账号、独立创作空间

更新日期：2026-12-11。适用于本仓库 `main` 分支，代码来源提交 `420191b`。本文按已经落地的代码编写；架构和验证范围见 [云端实现说明](cloud-architecture.md)。

本仓库包含公网多账号版本的代码与部署配置，尚未创建 Railway 线上资源。生产身份服务、模型账号、域名和 Bucket 需要由运营方提供。

## 1. 部署后是什么系统

用户经 OIDC 身份服务登录，每个账号自动获得一个独立创作空间。作品和创作记忆保存到 PostgreSQL，图片保存在私有对象存储。用户不需要填写平台 API Key。

生成请求先落数据库，再由独立 Worker 执行。浏览器可以查看进度、下载已完成结果、导出空间和退出登录。本机 / 桌面运行方式继续保留。

需要四项 Railway 资源：

| 资源名示例 | 类型 | 职责 | 公网入口 |
| --- | --- | --- | --- |
| Web | 仓库构建的应用服务 | 前端、登录、API、私有图片读取 | 一个 HTTPS 域名 |
| Worker | 与 Web 相同的代码镜像 | AI 生成、封面、分镜和长操作 | 不配置域名 |
| Postgres | PostgreSQL | 用户、会话、空间、任务、额度 | 使用私网连接 |
| Media | 新建私有 Bucket | 图片、参考素材等二进制资产 | 不开放公共 Bucket |

另外需要一个支持 OIDC 的身份服务。当前不需要 Redis，也不需要给 Web / Worker 挂共享 Volume。

## 2. 代码仓库与后续更新

远程仓库为 `yulin6666/comic-alpha`，部署分支为 `main`。后续修改可以在本地目录提交并推送：

```bash
cd /path/to/comic-alpha
git status
git add .
git commit -m "Describe your changes"
git push -u origin main
```

远程仓库是 `yulin6666/comic-alpha`。提交并推送后，在 Railway 选择 `main` 分支。

推送后查看 GitHub 的 `Public cloud checks` 工作流。它会执行迁移、PostgreSQL 测试、前端测试、依赖审计、Docker 构建和镜像私有资料排除检查。

## 3. 提前准备

- Railway 项目权限与付费资源预算。
- 一个正式域名，或先使用 Railway 生成的 HTTPS 域名。
- OIDC 服务的 issuer、Client ID、Client Secret。
- 可正常使用所选文字与图片模型的 API Key。
- PostgreSQL、私有 Bucket 的管理权限。
- 生产与预发布环境的区分，以及账号支持 / 数据删除的联系渠道。

建议先部署预发布环境。预发布与生产使用不同数据库、Bucket、OIDC 应用及供应商额度，避免测试清理影响正式数据。

首期可从 Web 1 GiB 内存、Worker 2 GiB 内存、一个 Worker 实例开始观察。它们是起始配置建议，不是容量保证；以实际图片尺寸、队列时长和内存峰值调整。平台资源费、存储 / 流量费与 AI 供应商费用分别计算。

## 4. 配置身份服务

应用使用 OIDC Authorization Code + PKCE，默认采用 `client_secret_basic` 交换令牌。它会检查 state、nonce 与签名 ID Token，并按 issuer + subject 识别账号。

以 Auth0 为例：

1. 创建 **Regular Web Application**。
2. 开启该应用的 OIDC 与 Authorization Code，允许 `openid profile email`。
3. 启用你需要的账号连接、注册、账号验证、找回密码和 MFA 策略。
4. 在 [客户端凭据设置](https://auth0.com/docs/get-started/applications/credentials) 中配置 **Client Secret Basic**，与应用默认行为匹配。
5. 填写下表中的正式地址，并保存设置。
6. 把 Client ID、Client Secret 和准确的 issuer 写入 Railway Variables。

| 身份服务配置 | 示例 |
| --- | --- |
| Application Login URI | `https://comic.example.com/auth/login` |
| Allowed Callback URLs | `https://comic.example.com/auth/callback` |
| Allowed Web Origins | `https://comic.example.com` |
| Issuer 示例 | `https://your-tenant.us.auth0.com/` |

上述地址需要替换为真实域名。issuer 应与发现文档返回的 `issuer` 完全一致，包括结尾的斜线。不要把普通 OAuth 应用当作 OIDC 应用配置，也不要把个人 Codex OAuth 凭据填到这里。字段含义见 [Auth0 Application Settings](https://auth0.com/docs/get-started/applications/application-settings)。

应用退出会撤销 ComicPerfect 自己的会话；身份服务自己的 SSO 会话由身份服务管理。共享设备上需要切换身份时，也应在身份服务退出或选择其他账号。

## 5. 创建 Railway 项目与数据资源

1. 创建空项目，建立 `staging` / `production` 等所需环境。
2. 添加 PostgreSQL 服务，示例命名为 `Postgres`。
3. 新建 Bucket，示例命名为 `Media`，选择合适区域。
4. 在 Bucket 的 Credentials 页记录 endpoint、region、真实 bucket name 和访问凭据。
5. 创建两个空应用服务，命名为 `Web` 与 `Worker`；先完成配置，再启用仓库自动部署。

本实现使用 S3 的 virtual-hosted 寻址方式，适合新建 Railway Bucket。真实 bucket name 可能带后缀，不等于画布上的显示名。若你使用的旧 Bucket 凭据页要求 path-style，应先迁移到新 Bucket 或调整存储客户端，不能直接套用配置。参考 [Railway Storage Buckets](https://docs.railway.com/storage-buckets)。

## 6. 连接仓库与构建设置

Web 和 Worker 都连接同一仓库、同一代码分支。

**Root Directory 必须是 Git 仓库根目录。** 本项目仓库根本身就是 `comic-alpha`，因此填写 `/` 或保持默认，不要填写 `/backend`。只有把它放进更大 monorepo 的子目录时，才设置实际的 `/comic-alpha` 子目录。

镜像构建需要同时读取 `backend/`、`frontend/`、`index.html`、品牌图片和可公开的 ComicBrain 脚手架。只选择 backend 会导致 COPY 失败或前端缺失。Root Directory 行为见 [Railway Monorepo](https://docs.railway.com/deployments/monorepo)。

| 配置 | Web | Worker |
| --- | --- | --- |
| Root Directory | `/` | `/` |
| Dockerfile | 根目录 `Dockerfile` | 同一个 `Dockerfile` |
| Build Command | 留空，由 Dockerfile 安装锁定依赖 | 留空 |
| Start Command | 留空使用镜像 CMD，或填写下方 Web 命令 | 必须覆盖为下方 Worker 命令 |
| Pre-deploy Command | `alembic upgrade head` | 留空 |
| Pre-deploy Timeout | 可先设 300 秒 | 不适用 |
| Healthcheck Path | `/api/readyz` | 留空 |
| Healthcheck Timeout | 可先设 300 秒 | 不适用 |
| 公网域名 | 配置一个 | 不配置 |
| 应用 Volume | 不需要 | 不需要 |

Web 启动命令：

```text
gunicorn --config gunicorn.conf.py wsgi:app
```

Worker 启动命令：

```text
python -m cloud.worker
```

镜像的工作目录已经是 `/app/backend`，运行用户是 `10001:10001`。Gunicorn 在 Python 配置中读取 PORT 并监听 `0.0.0.0`，启动命令不依赖 shell 展开。

Railway 会检测根目录的 Dockerfile，见 [Dockerfile 构建](https://docs.railway.com/builds/dockerfiles)。无需运行 npm build、Electron 打包、macOS 公证或 `start.sh`。

截至本次核对，Railway 已用 Infrastructure as Code 取代旧 Config as Code，新项目不应再依赖 `railway.toml` / `railway.json`。本文直接使用 Dashboard 配置；若以后统一管理基础设施，可迁移到新 IaC。参考 [Railway IaC](https://docs.railway.com/infrastructure-as-code)。

## 7. 设置环境变量

复制 [生产变量模板](../.env.production.example) 中的变量名到 Railway Variables。真实密钥只填入平台，不提交到 Git。

### 7.1 Web 与 Worker 共用的必需配置

| 变量 | 填写内容 |
| --- | --- |
| `APP_MODE` | `cloud` |
| `PUBLIC_BASE_URL` | 正式 HTTPS 地址，例如 `https://comic.example.com`，末尾不加路径 |
| `SECRET_KEY` | 随机密钥，至少 32 字符；Web 各实例必须一致 |
| `DATABASE_URL` | 引用 Postgres 的私网 DATABASE_URL |
| `OIDC_ISSUER_URL` | 身份服务 issuer，保留它要求的结尾斜线 |
| `OIDC_CLIENT_ID` | 身份服务 Client ID |
| `OIDC_CLIENT_SECRET` | 身份服务 Client Secret |
| `S3_ENDPOINT_URL` | 凭据页给出的基础 endpoint，不在末尾拼 bucket 名 |
| `S3_REGION` | Bucket 凭据页给出的 region |
| `S3_BUCKET` | 真实 bucket name |
| `S3_ACCESS_KEY_ID` | Bucket 访问 Key |
| `S3_SECRET_ACCESS_KEY` | Bucket Secret |
| `AI_TEXT_PROVIDER` | `openai` 或 `google` |
| `AI_TEXT_MODEL` | 供应商账号已开通且通过验收的文字模型名 |
| `AI_IMAGE_PROVIDER` | `openai` 或 `google` |
| `AI_IMAGE_MODEL` | 供应商账号已开通且通过验收的图片模型名 |
| `OPENAI_API_KEY` | 任一 Provider 为 openai 时必填 |
| `GOOGLE_API_KEY` | 任一 Provider 为 google 时必填 |
| `OPENAI_BASE_URL` | 默认 `https://api.openai.com/v1`；只允许平台配置的 HTTPS 地址 |

生成随机 SECRET_KEY：

```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```

如果数据库服务命名为 Postgres，可以通过 Railway 的变量引用选择其 DATABASE_URL；引用表达式为 `${{Postgres.DATABASE_URL}}`。服务名不同应使用对应名称，建议直接使用界面的 Add Reference。不要复制面向外部访问的连接串给服务间通信。参考 [Railway Variables](https://docs.railway.com/variables)。

### 7.2 注册、额度与运行参数

| 变量 | 默认值 | 用途 |
| --- | --- | --- |
| `ALLOW_REGISTRATION` | `false` | 是否为首次出现的 OIDC 身份创建账号 |
| `GENERATION_ENABLED` | `true` | 是否接受新的收费生成任务；维护或成本熔断时设 false |
| `NEW_USER_CREDITS` | `0` | 仅在创建账号时发放的初始额度；修改不会追溯已有用户 |
| `DAILY_GENERATION_BUDGET` | `1000` | 平台每日提交额度上限，按 UTC 日期切换 |
| `JOB_TIMEOUT_SECONDS` | `900` | 后台任务总时限，允许 60–3600 秒 |
| `WORKSPACE_MAX_BYTES` | `104857600` | 单空间文档与图片容量，默认 100 MiB |
| `WEB_CONCURRENCY` | `2` | Gunicorn 进程数；每进程 4 个线程 |
| `PORT` | Railway 提供 | 一般不手动设置；如域名使用指定目标端口，需与服务监听端口一致 |

建议首批设置 `ALLOW_REGISTRATION=true`、`NEW_USER_CREDITS=0`。这样用户可以登录，但需要管理员发额度后才能调用模型。确认服务稳定后再决定开放多少初始额度。

布尔变量使用 `true` / `false`。不要设置 `FLASK_DEBUG=1`，也不要复制本机的 `COMICBRAIN_ROOT`、`COMIC_IMAGE_DIR`、`CODEX_AUTH_FILE` 或 `COMIC_STORE` 到云端。

## 8. 首次部署顺序

1. 确认 Postgres 和 Media 已创建完成。
2. 配置 Web / Worker 的变量、分支、Dockerfile 和启动命令。
3. 为 Web 生成 Railway 域名，或绑定正式域名；把准确的 HTTPS 地址同步到 PUBLIC_BASE_URL 和 OIDC 回调白名单。
4. 部署 Web，等待其 Pre-deploy 迁移成功。
5. 确认 Web 日志出现 Gunicorn 的 `Listening at: http://0.0.0.0:<PORT>`。
6. 确认 `/api/readyz` 返回 200，再启动 Worker。
7. 用自己的账号首次登录，进入“我的账号与创作空间”，记录内部账号编号。
8. 通过 Railway SSH 检查数据库、Bucket 并发放测试额度。
9. 在预发布完成下一节的实际验收，再开放正式注册。

迁移只由 Web 的 Pre-deploy 执行，Worker 不要同时重复迁移。Pre-deploy 在独立容器执行且不挂载应用 Volume，适合迁移数据库，不适合准备本机文件。参考 [Pre-deploy Command](https://docs.railway.com/deployments/pre-deploy-command)。

Railway 负责对外 HTTPS 与证书。自定义域名按界面给出的 DNS 记录配置，并以证书正常可用为准。参考 [Public Networking](https://docs.railway.com/networking/public-networking)。

## 9. 运维命令与首次发额度

以下命令在运行中 Web 或 Worker 的 Railway SSH 终端执行，工作目录为 `/app/backend`。可以通过 Dashboard 打开终端，或先用 Railway CLI 登录、关联项目，再进入对应服务的 SSH。

```bash
# 确认数据库结构可查询，Bucket 凭据有访问权限
python -m cloud.admin check

# 列出内部用户编号、名称、空间编号、额度
python -m cloud.admin users

# 给指定内部用户增加 30 点；替换成真实内部 user_id
python -m cloud.admin grant --user-id USER_UUID --credits 30

# 查看任务数量与最早排队时间
python -m cloud.admin status

# 清理过期会话和限流计数
python -m cloud.admin cleanup
```

这里的 USER_UUID 来自账号页面或 users 命令，不是邮箱，也不是 OIDC subject。

额度规则：图片 / 封面 5 点，定稿准备 / 保存 5 点，系列剧情每话 3 点，其余文字任务至少 1 点。普通草稿或整个系列删除准备不扣点；章节连续性整理准备为 1 点。它们是应用额度，不等于供应商实际收费金额。

## 10. 预发布与上线验收

### 10.1 基础检查

将示例域名替换为你的域名：

```bash
curl -i https://comic.example.com/api/health
curl -i https://comic.example.com/api/readyz
curl -i https://comic.example.com/api/console/workspace
```

前两项应为 200；没有登录 Cookie 时，最后一项应为 JSON 401。匿名访问图片同样不能取得图片内容。

`/api/health` 检查进程存活，`/api/readyz` 检查数据库结构可访问。它们不验证 Worker、Bucket 写入或模型权限。Railway 部署健康检查也不等于上线后的持续监测，见 [Healthchecks](https://docs.railway.com/deployments/healthchecks)。

### 10.2 两个真实账号验收

1. 在两个浏览器配置或无痕窗口分别登录账号 A、B。
2. A 创建文字草稿，B 的列表中不能出现 A 的内容。
3. A 生成一页漫画，复制其图片链接，在 B 的窗口访问，应返回 404。
4. A 的任务记录不能在 B 的任务列表或详情中读取。
5. A 在生成过程中刷新页面，仍能在账号页面看到任务及最后结果。
6. 两个窗口编辑同一账号草稿，旧版本保存应提示冲突，不能静默覆盖。
7. A 准备删除草稿后确认删除，重新登录或刷新不能恢复旧草稿。
8. 退出账号 A，旧会话不能继续访问工作区。

### 10.3 持久化与供应商验收

1. 运行一次真实文字生成和一次真实图片生成，确认模型权限、余额、图片尺寸及返回格式。
2. 确认 Bucket 内有新对象，并且图片由同源鉴权接口正常读取。
3. 重新部署 Web，再读取同一作品与图片。
4. 重新部署 Worker，确认已完成结果仍可读取；主动中断中的任务应进入需核对状态。
5. 导出空间 ZIP，检查文档、草稿和图片完整。
6. 验证低余额时返回额度不足，维护开关关闭时不会接受新收费任务。

真实生成会使用运营方 API 额度；本次代码测试没有替你执行真实供应商付费请求。全部通过后再面向公众开放。

## 11. 队列、超时与异常任务处理

HTTP 只负责提交和轮询，不应把 Gunicorn timeout 改成十几分钟来承载模型生成。Worker 默认总时限 900 秒，Web 请求超时与后台任务时限是两个设置。Railway 的代理也有请求持续与空闲限制，参考 [Networking Specs](https://docs.railway.com/networking/public-networking/specs-and-limits)。

| 状态 | 处理方式 |
| --- | --- |
| queued | 等待 Worker；用户可取消排队并退回账号额度 |
| running | 任务子进程正在执行，Worker 更新心跳 |
| succeeded | 结果、文档变更与额度结算已提交 |
| failed | 已知失败，账号预占额度退回 |
| uncertain | 进程中断或超时，供应商结果 / 费用不明确，禁止盲目自动重试 |
| cancelled | 排队任务已取消 |

管理员核对 uncertain：

```bash
# 核对供应商用量后，结束需核对状态，并退回账号额度
python -m cloud.admin resolve --job-id JOB_UUID --refund

# 如果已发生消费且按运营规则保留这次额度，则不加 --refund
python -m cloud.admin resolve --job-id JOB_UUID
```

同一任务不能重复核对退款。供应商预算和应用每日额度预算分开设置；应用按 UTC 切换预算，对应北京时间次日 08:00。取消或普通失败不会恢复平台当日预算，以防反复失败绕过限制。

## 12. 发布更新与回滚

推荐一次发布同时使用相同提交的 Web 和 Worker：

1. 将 Web 的 `GENERATION_ENABLED` 设为 false 并部署，停止接受新的收费任务。
2. 用 `python -m cloud.admin status` 等待 queued / running 清空；异常任务先核对。
3. 备份数据库与对象存储，记录当前可回滚的提交。
4. 部署新 Web，使数据库迁移完成，再部署同版本 Worker。
5. 检查 readyz、登录、作品读取和一条生成任务。
6. 恢复 `GENERATION_ENABLED=true`，确认队列继续流转。

数据库变更采用兼容旧版本的扩展方式。应用回滚到旧提交不会自动撤销数据库迁移；不要直接在生产运行不清楚影响的 downgrade。需要恢复数据时，先在独立预发布环境恢复并确认，再安排生产切换。

不等待任务排空就重启 Worker，可能使正在进行的供应商调用进入 uncertain；这不是重新启动 Worker 就会自动退款的情况。

## 13. 备份、清理与账号删除

### 13.1 备份与恢复演练

- 开启 PostgreSQL 所在 Volume 的备份，选定明确的日 / 周 / 月保留策略。参考 [Railway Backups](https://docs.railway.com/volumes/backups)。
- Bucket 需要独立的备份 / 复制安排；数据库的 Volume 备份不能代替图片备份。
- 备份应保留 object key，数据库中的 assets 行引用这些 key。
- 在另一环境恢复 PostgreSQL 和对应 Bucket 副本，替换连接配置后检查登录映射、作品、图片及任务记录。
- 从生产快照恢复出来的 running 任务不能盲目再执行；在隔离环境核对状态及消费后处理。

如果从自有受控机器导出 PostgreSQL，使用可到达的备份连接串，并安装 PostgreSQL 客户端。例如：

```bash
pg_dump --format=custom --file=comicperfect.dump "$BACKUP_DATABASE_URL"
```

BACKUP_DATABASE_URL 应使用 pg_dump 支持的普通 PostgreSQL URL，不能包含 SQLAlchemy 的 `+psycopg`。生产 Python 镜像没有预装 pg_dump，不能假定在应用 SSH 中直接执行这条命令。

### 13.2 孤立图片清理

普通删除和中断上传可能留下不可访问的旧对象。清理前使保留期覆盖你承诺的备份恢复时间。

```bash
# 默认只统计超过 90 天且不再被当前数据库引用的对象
python -m cloud.admin gc --older-days 90

# 审核统计和保留策略后才真正删除
python -m cloud.admin gc --older-days 90 --apply
```

### 13.3 撤销会话与账号数据删除

```bash
# 撤销应用会话；封禁未来登录还需在身份服务禁用对应账号
python -m cloud.admin revoke --user-id USER_UUID

# 用户要求删除账号数据时，核对身份、导出和保留规则后执行
python -m cloud.admin delete-user --user-id USER_UUID --confirm USER_UUID
```

删除命令要求重复准确 user_id，并拒绝删除仍有活动任务的空间。它会删除当前应用数据与该空间对象；身份服务账号、已留存备份的到期清理由各自流程处理。当前没有面向普通用户的自助账号删除按钮，应提供支持渠道。

## 14. 常见问题

| 现象 | 检查点 |
| --- | --- |
| 构建时找不到 backend / frontend | Root Directory 是否误填为 backend；Dockerfile 是否在有效仓库根 |
| Railway 错把项目当 Node / Electron | 确认使用根目录 Dockerfile，未覆盖成 npm 启动命令 |
| 启动报 Missing required cloud configuration | Web 与 Worker 是否都配置完整变量；没有读取本机 .env 的隐式回退 |
| 502 / Application failed to respond | Gunicorn 是否启动，监听 PORT / 0.0.0.0，域名目标端口是否一致 |
| 登录后回到错误页 | OIDC issuer、回调 URL、Client Secret Basic、授权码、签名及 nonce 配置 |
| 新用户提示注册未开放 | ALLOW_REGISTRATION=false 会阻止首次建号；已有账号仍可登录 |
| 生成提示额度不足 | 在账号页面核对内部编号，由管理员 grant 发放额度 |
| 任务一直 queued | Worker 是否使用 python -m cloud.worker 启动，是否指向相同数据库和环境 |
| 任务 uncertain | 核对供应商结果与费用后 resolve，不能直接重复发起大量任务 |
| 保存提示 409 | 空间有活动任务，或另一窗口更新过版本；等待或刷新比较 |
| 图片 404 | 是否属于当前账号，Bucket / 数据库是否配对，是否混用了预发布和生产 |
| 存储连接失败 | 凭据页 endpoint / region / 真实 bucket name、寻址方式与权限 |
| 换域名后看不到旧本机缓存 | 浏览器缓存按域名隔离；云端以账号数据库为准，本机旧作品没有自动上传 |
| 平台预算不足但用户余额仍有 | 当日平台预算与用户余额独立；检查 UTC 日期与运营预算设置 |

## 15. 最终上线清单

- [ ] 确认 GitHub 已包含最新代码，Railway 选择对应的 main 分支。
- [ ] Web、Worker、Postgres、私有 Bucket 均完成配置。
- [ ] 生产与预发布没有共用数据资源。
- [ ] 正式 HTTPS 域名、PUBLIC_BASE_URL 和 OIDC 回调完全一致。
- [ ] Web 迁移成功，Worker 正常领取任务。
- [ ] 两账号隔离、私有图片、退出、删除和重部署持久化验收通过。
- [ ] 真实模型与 Bucket 验收通过；供应商消费限制已设置。
- [ ] 初始额度、平台预算、维护开关和管理员支持流程确定。
- [ ] 数据库与图片备份已开启，并做过一次独立环境恢复。
- [ ] 运营方的用户协议、隐私说明、数据保留与支持联系方式与实际服务一致。

完成这些环境验收后即可开放注册。本次交付的是代码与本地验证结果，未声称已经完成线上部署。
