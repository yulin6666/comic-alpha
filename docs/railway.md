# Player：本地运行与 Railway 部署

这是支持邮箱密码账户的部署版。Studio 继续留在你的电脑，Railway 只运行 Player。Stripe 一次性积分充值可选接入，默认关闭，见 [Stripe 配置](stripe.md)。不要上传本地 `data/`、`.runtime/`、`.env*`、照片、Codex 登录文件或已有用户作品到 GitHub。

## 1. 本地继续使用

现有启动方式不变：根目录 `./start.sh`；Studio 为 `http://localhost:8100`，Player 为 `http://localhost:8101`。Player 在本地与 Railway 都只使用服务端官方 OpenAI API；本地仍仅允许本机访问。密钥放在 `player/.env.openai`，模板为 `.env.openai.example`，修改后重启 Player。浏览器不显示或提交 Key、接口地址、模型选项。Studio 保持原来的本地方式。

第一次打开网站，点击 **Sign In → Create Account**。本机第一个账户会原位绑定已有漫画、照片、积分和 Stripe 充值记录，不移动源分镜、不重置余额。之后用同一邮箱密码登录；其他新账户独立保存数据。请由你本人完成这次首次注册，不使用临时测试账户。

要在本机验证云端模式，独立启动 8102：

```sh
cd player
uv sync --frozen
cp .env.hosted.example .env.hosted
# 编辑 .env.hosted，填入你自己的 OpenAI Key、管理员口令和会话密钥。
# SESSION_SECRET 至少 32 字符；ADMIN_PASSWORD 至少 16 字符。
uv run --env-file .env.hosted gunicorn --config gunicorn.conf.py wsgi:application
```

打开 `http://localhost:8102/admin` 导入素材，再打开 `http://localhost:8102` 创建邮箱密码账户或登录。此模式的数据存入独立 `.runtime/hosted-data/`，不会混用 8101 的已有作品。终端 Ctrl+C 停止。

## 2. 导出本地素材

在项目根目录执行：

```sh
cd player
uv run python backend/episode_bundle.py export ../.runtime/railway-cheap-ex-episode.zip
```

首页只发布明确列入名单的 15 部故事，分为三种关系类别。分别导出时添加 `--story cheap-ex`、`--story cheating-fiance`、`--story controlling-husband`、`--story eighteen-days` 等；运行 `uv run python backend/episode_bundle.py --help` 可查看全部 slug。为每部指定不同的 ZIP 文件名，再在 `/admin` 逐个导入。导入只更新对应故事的入口，不覆盖其他作品。私有 `player-catalog.json` 记录各作品的快照选择；不在发布名单中的历史素材不会出现在首页。新增标题需要同步更新 `player/backend/story_details.py` 的公开名单、摘要及角色绑定。

素材包只包含所选故事的必要文字分镜、分支和原作漫画图。它不会包含用户照片、用户重绘作品、草稿来源标识、模型密钥或 Studio 工程。**这个 ZIP 是私有素材，通过管理页上传，不进入 GitHub。** 更新故事时重新导出、重新导入；旧作品仍使用自己的快照。

Railway 新建作品只记录该集的固定 `templateId`，生成和阅读时读取同一份共享模板，不再存分镜 JSON 或复制模板原图。新作品目录只保留生成图及阅读等状态，不写入新上传的原照。重新导入会为新作品切换模板，不会改动现有作品引用；备份或维护时应保留整个 `/data/storyboards`（包括旧版本）。此前已复制模板的作品仍按原格式读取，不会自动清理。

## 3. GitHub → Railway

可以上传整个项目源码（遵守 `.gitignore`），也可以使用 `scripts/package_railway.py` 生成仅含 Player 的源码包。后者推荐用于单独建立部署仓库，Studio 不会包含在内。

1. 将源码上传到 GitHub，仓库顶层必须直接包含 `Dockerfile` 和 `player/`，不要额外套一层文件夹。
2. Railway 新建项目，选择 **Deploy from GitHub repo**，选择仓库。Root Directory 保留仓库根目录。
3. 给 Player 服务挂载一个 **Volume**，Mount Path 为 `/data`。
4. 在 Networking 生成公共域名，在 Variables 配置下表，保存后部署。无需自定义 Build Command 或 Start Command，根目录 Dockerfile 已包含启动命令。
5. Healthcheck Path 设置 `/api/health`；保持 **1 个 replica**，关闭 Serverless / App Sleeping（后台绘图需要进程持续运行）。
6. 打开 `https://你的域名/admin`，用管理员口令导入私有素材包。再打开网站，注册邮箱密码账户体验。

| 变量 | 填写方式 |
| --- | --- |
| `OPENAI_API_KEY` | 你的 OpenAI 项目 API Key，只存在 Railway Variables |
| `PANELPLAY_SESSION_SECRET` | 随机密钥，至少 32 字符；保持不变，否则访客会话失效 |
| `PANELPLAY_ADMIN_PASSWORD` | 独立管理员口令，至少 16 字符 |
| `PANELPLAY_PUBLIC_URL` | `https://你的域名`，无路径、无末尾 `/`；不填时使用 Railway 的 `RAILWAY_PUBLIC_DOMAIN` |
| `PANELPLAY_DATA_DIR` | `/data`（必须与 Volume 挂载路径一致） |
| `PANELPLAY_MODE` | `hosted`（Dockerfile 已默认设置） |
| `PANELPLAY_IMAGE_MODEL` | 默认 `gpt-image-2`；可改成你的 API 项目已开放的图像模型 |
| `PANELPLAY_IMAGE_SIZE` | 默认 `1024x1536` |
| `PANELPLAY_IMAGE_QUALITY` | 默认 `medium` |
| `OPENAI_IMAGE_TIMEOUT` | 默认 `600` 秒；超时不自动重复提交，避免重复费用 |
| `PANELPLAY_WELCOME_CREDITS` | 默认 `600`，每个新账户两页；可设 `0`，由管理员分配 |
| `PANELPLAY_DAILY_PAGE_LIMIT` | 默认 `30`，全站每天 UTC 最多接受 30 页绘制提交，包含失败尝试 |
| `PANELPLAY_MAX_PENDING_JOBS` | 默认 `8`，全站排队及执行中的任务上限 |
| `RAILWAY_DEPLOYMENT_DRAINING_SECONDS` | 建议 `660`，给部署切换时的绘制任务留出收尾时间 |

不要在 Railway 设置本地代理 `HTTP_PROXY` / `HTTPS_PROXY`，也不要上传 `~/.codex/auth.json`。云端固定走官方 OpenAI Images API，忽略浏览器提交的 provider、Key、base URL、模型、尺寸和质量，防止用户改写付费请求。图像编辑请求发送两张角色照片和布局参考，不附带原作人物漫画以减少身份干扰；仅在上一页使用新版照片参考流程生成时，额外发送该页延续场景。任务和每个图片版本记录 `referenceAudit`，包含角色照片数量、布局/连续性图片数量和接口域名，不包含密钥或照片内容。这些记录说明本地准备的参考附件，不代表兼容接口必然遵循所有参考，也不保证人物相似度。

## 4. 积分与隐私

- 每页预扣 300 积分；成功页保留扣款，失败或重启中断的未完成页自动退回；重绘也按页计费。
- 云端关闭“免费领取积分”；Stripe 配置完成后启用充值。`/admin` 可按访客空间标识分配额度，同一次操作重复提交不会重复入账。
- Railway 每个新账户默认送 600 积分，退出、换浏览器或再次登录不重复发放。保留全站每日上限。
- 每个访客的漫画成品、历史上传照片（旧版）和账本位于 `/data/visitors/<随机标识>/`；读取、下载、切换版本与删除均限定在自己的空间。
- 邮箱密码注册与登录、退出、修改密码已实现。密码以 scrypt 哈希保存，登录会话可撤销；退出使该会话失效，修改密码会退出其他会话。账户在其他浏览器登录后找回同一份作品和积分。Google 登录已接入（配置见 [Google / Gmail 登录](google-login.md)）；尚未接入邮件验证码、邮件重置密码；可在 Account 保存备用恢复码，忘记密码时通过 Sign In → Recover with a saved key 重置。恢复码使用后失效。Stripe 配置见 [Stripe 接入说明](stripe.md)。
- `auth.sqlite`、本地 `.auth-session-secret` 与原有 JSON 账本都在私有数据目录中，备份时一起保留。已使用旧版云端邀请会话的用户，在原浏览器注册可绑定原空间；换浏览器可先通过原恢复码恢复，再注册绑定。
- 新上传的原照仅在浏览器标签页及服务端排队/生成时的内存中使用，发送给 OpenAI 生图，不写入 Volume 或备份。刷新、关页或换设备继续生成时需重选照片。成品维持私密。删除作品会删除所有生成版本与旧版作品可能留存的原照。管理员应保护 Volume 并管理备份保留期限。页脚 Privacy & reporting 提供举报；账号页提供需管理员审核的删除申请，不即时删除账号。
- 漫画 ZIP 仅导出生成图片和经过裁剪的阅读元数据，不包含人物原照片或私有绘画脚本。“全部已生成分支”不会被当前选择的路线过滤。

## 5. 运行边界和排查

这一版采用持久卷 JSON 账本 + 单进程后台队列，适合小规模体验。Gunicorn 固定 1 worker、8 请求线程、1 生图线程；持久卷文件锁阻止同一份数据被多个 worker 同时运行。不要增加 worker 或 replicas。扩容前应迁移到数据库账本、对象存储和独立任务队列。

网站 API 接收任务后立即返回，浏览器轮询状态。每页成图立即落盘。服务启动时扫描所有访客的未完成任务，标记中断、保留已完成页并退回剩余积分，由用户点击继续绘制。进程在 OpenAI 已处理请求但图片尚未落盘时被强制终止，API 费用仍可能产生；积分退回并不代表 OpenAI 费用退款。

- 启动即失败：检查口令长度、公开域名、Key、Volume 路径，Railway 日志只显示缺少哪项，不打印密钥。
- 网站提示故事准备中：前往 `/admin` 上传私有素材包。
- 403 域名/来源错误：`PANELPLAY_PUBLIC_URL` 必须与实际浏览器访问域名完全一致，自定义域名变更后同步修改。
- API 401/403：检查 OpenAI Key、项目权限、模型访问权限及图像模型所需组织验证。此环境尚未使用你的真实 Key 发起付费云端生图，首次部署后需实际验证一页。
- 生图失败/超时：看任务的安全错误分类，未完成页积分自动退回。不要连续点击重试；服务重启也不会自动重新收费提交。
- 管理上传返回 413：素材 ZIP 最大 100 MB，单张图最大 12 MB；管理页导入支持重复上传同一包，内容相同的素材复用同一不可变 ID。
- 本机 Docker 尚未运行时，可以用上面的 Gunicorn 命令验证相同应用入口；容器构建需启动 Docker 后运行 `docker build -t panelplay-player .`。

官方参考：[Railway Dockerfile 自动构建](https://docs.railway.com/builds/dockerfiles)、[持久卷与运行时挂载](https://docs.railway.com/volumes)、[部署进程收尾](https://docs.railway.com/deployments/reference)、[OpenAI 图像生成与编辑](https://developers.openai.com/api/docs/guides/image-generation)、[API 数据处理说明](https://developers.openai.com/api/docs/guides/your-data)。

## 6. 本地检查（不调用付费模型）

```sh
cd player
uv run python -m unittest discover -s tests -q
node --test tests/branch-reader.test.mjs
cd ..
PLAYWRIGHT_MODULE=/你的/playwright/模块路径 node scripts/hosted-browser-smoke.cjs
# 容器构建后，使用同一流程检查容器与持久卷重启：
PANELPLAY_TEST_CONTAINER=panelplay-player:local PLAYWRIGHT_MODULE=/你的/playwright/模块路径 node scripts/hosted-browser-smoke.cjs
```

浏览器检查使用临时目录、独立端口与测试 Key，启动真实 Gunicorn，导入测试素材、上传测试照片，生图网络提交被拦截。不会读取既有用户照片或消耗 OpenAI 额度。

## 7. Google / Gmail 登录

在 Railway Variables 设置 `GOOGLE_CLIENT_ID`、`GOOGLE_CLIENT_SECRET`，Google Web 客户端的回调登记为 `https://实际域名/auth/google/callback`。本地用独立私有 `player/.env.google`，回调为 `http://localhost:8101/auth/google/callback`。完整步骤见 [Google 登录](google-login.md)。
