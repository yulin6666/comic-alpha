# Player 应用架构

`player/backend/app.py` 统一提供静态前端和 JSON API，监听 127.0.0.1:8101。Studio 保持 8100 / 5103 独立服务，双方只通过私有 `data/storyboards` 快照交换内容。

`PANELPLAY_MODE=hosted` 使用相同应用的 Gunicorn 入口，独立部署到 Railway。配置和操作步骤见 [部署说明](../docs/railway.md)。

Player 界面固定使用英文（`lang=en`、英文日期/数字、表单和错误提示）。`presentation.py` 只转换对外显示的已知标题、角色名、剧情选项和历史账本标签；私有故事快照、绘画脚本、正文语言、人物照片与内部角色绑定保持原样。用户自行填写的名字和自定义故事内容不强制改写。

## 云端邀请体验模式

- `hosting.py`：独立管理口令、签名 Cookie、CSRF、Host/Origin 检查、管理素材导入/幂等补充额度；消费者页面没有内部工具链接。
- `tenancy.py`：ContextVar 绑定当前访客，`storage` 和 `account` 的私有目录限定到 `visitors/<id>`；后台任务通过 `copy_context()` 继承所属访客，跨访客 ID 访问返回 404。
- `hosted_settings.py`：固定官方 OpenAI Images API 和服务端 Key；浏览器无法覆盖付费请求的模型、地址或凭证。缺少必要配置时启动失败。
- `episode_bundle.py`：仅导出当前故事的必要脚本与原图，去除草稿来源；管理端导入校验 ZIP 文件名单、大小、分镜和 PNG，按内容哈希存为不可变素材。
- `limits.py`：持久化全站 UTC 每日提交页数及待执行任务上限。免费领取仅在本地开放，云端只允许管理员分配额度。
- `wsgi.py`：持久卷独占进程锁；启动时遍历所有访客恢复中断任务并退回未完成页额度。单 worker、单 replica，扩容前需迁移数据库和独立队列。
- 云端可配置 Stripe Checkout；保存恢复码后可找回同一空间，邮箱密码登录已实现，Google OAuth 登录已接入，邮件发送尚未接入。Webhook 验签后核对 Stripe 当前支付状态，原子记账防止重复充值。

## 模块

| 模块 | 职责 |
| --- | --- |
| static/app.js | 用户路由、个性化漫画阅读、版本选择、生成、轮询、导出 |
| static/experience.mjs | 四列首页、免费首集成图、首个选择后立即照片选角、积分页、个人资料 |
| static/branch-reader.mjs | 明确节点跳转、实际历史回退、重选结局 |
| backend/featured.py | 十四部公开故事名单、快照固定、专属成图与选择、按作品照片绑定 |
| backend/scenarios.py | 三套原创 5 页 / 9 节点剧本、个人称呼与心声插入、后台 AI 润色 |
| backend/storage.py | 照片规范化、独立作品快照、原图、成图版本和文件白名单 |
| backend/naming.py | 姓名映射、全名/简称与大小写替换，只在生成时处理分镜副本 |
| backend/generation.py | 单队列生图、完成一页立即保存、失败恢复、追加版本、积分预占与退款 |
| backend/reading.py | 服务端验证从起点沿有效边组成的路线，并持久保存 |
| backend/account.py | 单机昵称、演示积分、幂等领取、任务预占与结算账本 |
| backend/provider.py | Player 入口固定服务端官方 OpenAI；保留的历史适配器不向用户开放；仅重试安全的连接失败，不重复提交可能仍在执行的生图 |

OpenAI 照片换角采用 `photo-identity-v2`：两张角色照 + 空白布局图，不发送带有原作人脸的漫画图；连续性参考仅接受同一流程且相同 `nameRevision` 生成的前一页，旧版本不会重新带入原作身份或旧名字。参考图全部成功解码后才允许提交 `images.edit`，任一附件失败会停止并退回未完成页积分，不会静默转成纯文字 `images.generate`。任务和图片版本保存不含密钥的 `referenceAudit`，区分 `prepared` 与 `response_received`，不将 API 返回成功等同于人物相似度通过验收。

## 私有持久化

- `data/storyboards/sb_*/storyboard.json`：Studio 发布的不可变分镜快照。
- `data/productions/pc_*/manifest.json`：角色绑定、内嵌源分镜、阅读路线、图片版本、任务状态；照片与图片同目录，通过白名单 API 提供。
- `data/player-catalog.json`：公开 slug 对应的不可变素材 ID；新的内部快照不会覆盖既有选择。`player-featured.json` 仅保留旧单故事入口兼容。
- `data/player-account.json`：本机昵称、演示积分与账本，禁止静态访问。
- API Key 只在任务内存中使用；作品不保存 token 或密钥。
- 内置复仇剧本直接嵌入新作品，不写入 Studio 的不可变分镜库。

## API

- `GET /api/catalog`：仅明确发布作品的类型、标题、短介绍、封面与专属链接。
- `GET /api/stories/<slug>`：对应故事的无结局剧透背景摘要、角色、免费开场与选项。`GET /api/stories/<slug>/cover` 提供该部开场原图封面预览；`GET /api/stories/<slug>/pages/<id>/image` 只提供对应开场。私有快照 ID 不能充当 slug。
- `POST /api/stories/<slug>/cast`：在已登录空间创建对应故事的个人版本，保留第一选择并从开场生成；姓名和照片绑定该部主角，不接收浏览器选择的素材 ID。
- `GET /api/episode`：仅开场成图 URL、首个选择与角色介绍；不返回原始文字、来源草稿 ID 或内部库路径。
- `GET /api/episode/pages/<id>/image`：仅允许免费开场页，其他原作页不对未选角读者开放。
- `POST /api/episode/cast`：从开场到第一个选择目标的有效路线 + selfPhoto / opponentPhoto + 可选 selfName / opponentName；两张照片都必填，自动绑定角色并保存首个选择。个人 reading 从开场开始，前端另行提交开场页生成任务。
- `PATCH /api/productions/<id>/characters`：`{"maleName":"…","femaleName":"…"}`，保存个人作品角色姓名；禁止在任务运行时改名，源分镜、路线及已有图片版本不变。上传页可直接设置姓名，个人作品页也可改名；点击绘制会先保存当前姓名。
- `POST /api/productions/<id>/generate`：可用 pages 精确指定当前页或路线；省略时只生成全部未完成页。
- `PUT /api/productions/<id>/reading`：`{"route":["P01","P02-B",...]}`，校验从起点沿有效边到当前页的路线。
- `GET /api/productions/<id>/download?scope=route`：仅该路线，按阅读顺序重新编号；缺页时报错，不静默丢页。附带 JSON 只含读者路线与页标题，不含原始绘画脚本、来源草稿 ID。
- `GET /api/productions/<id>/download?scope=all`：全部已生成节点各自当前版本，与路线无关。未提供 scope 保持旧版全部导出行为。
- `PATCH /api/account/preferences`：旧接口保留但拒绝修改；图像配置由站主服务端管理。
- `GET/PATCH /api/account`：单机资料与账本；`POST /api/account/claim`：幂等领取免费本地积分。
- 作品响应的 source 只返回阅读控制所需的页标题、页数及跳转；原始脚本和创作来源仅保存在私有清单中，ZIP 元数据也经过同样处理。
- `/api/storyboards` 列表、详情和文件访问默认返回 404。原生产记录、图像版本、生成、下载与删除接口保留。旧素材相关 hash 地址只跳转到首页或统一首集，不请求内部素材库。

## 验证

```sh
cd player
uv run python -m unittest discover -s tests -v
cd ..
node --test player/tests/branch-reader.test.mjs
PLAYWRIGHT_MODULE=/usr/local/lib/node_modules/openclaw/node_modules/playwright-core node scripts/catalog-browser-smoke.cjs
```

单元测试使用临时目录。浏览器测试启动独立 Gunicorn 与临时数据目录，模型请求被拦截；验证每个入口各自绑定正确故事、开场成图、首个选择立即跳转选角、从第一幕生成的照片门槛、内部素材不可见、真实上传、保存、路线和 ZIP。云端测试另覆盖会话隔离、CSRF、固定服务端 Key、额度与重启恢复；不调用付费模型。

启动管理器仅为 Player 继承当前系统代理环境，并确保 localhost API 不经过代理。任务失败保存 errorCode、errorType、elapsedSeconds，不记录凭证、原始上游响应或照片内容。

自定义姓名只保存在个人作品的 `characters` 与私有 `nameBindings` 中。生成时复制当前页并仅替换标题、场景描述及格子文字中的角色全名/简称，覆盖所有分支及大写的手机/账单/招牌文字；不会用 AI 重新编写剧情，也不改原始快照、镜头、格子、分支目标或 supporting characters。每张成图追加 `nameRevision` 与 `characterNames`，旧图仍可下载；需重绘才能更新已经烘焙在图片里的名字。

## Stripe

`payments.py` 管理服务端价格、Checkout 幂等创建、验证签名的 Webhook、归属校验、退款 / 争议同步；`account.apply_purchase` 把余额与订单的已记账积分同时原子保存。`recovery.py` 以哈希恢复码恢复访客身份。购买绑定邮箱密码账户，恢复码为可选备份。客户端购买 / 查询 / 同步接口均继承现有访客隔离与 CSRF，唯独 `/api/payments/webhook` 使用 Stripe 原始请求体验签而豁免浏览器会话验证。默认关闭支付，测试和线上凭据不混用；只有 hosted + HTTPS 允许 live。详细配置见 `docs/stripe.md`。

## 账户

`auth.py` 管理邮箱密码注册/登录/退出与改密，私有 `auth.sqlite` 保存 scrypt 密码哈希和登录令牌哈希。签名 HttpOnly/SameSite Cookie 只引用可撤销会话；写接口校验 CSRF。`tenancy.py` 将已登录账户绑定到固定私有空间。首个本地账户用 `local` 原位保留旧账本和 Stripe owner，其他账户使用独立目录。`recovery.py` 支持旧空间绑定与备用码改密；退出不会取消已提交生图任务。`hosted_settings.py` 优先读取环境变量，再读取私有 `.env.openai`，所有用户提交的模型与凭证被忽略。账户、作品 API 不返回模型设置或密钥。

`google_login.py` 使用 Google 官方 Flow 与 ID Token 验证器，固定 Google endpoints、openid/email/profile scopes、PKCE S256、nonce、浏览器绑定且一次性的 state。`google_flows` 短期记录在 `auth.sqlite`，回调消费后删除；`oauth_identities` 用 Google sub 绑定用户。Google token 只在内存中使用。已有密码账户必须先登录并确认密码，再绑定相同邮箱 Google 账户；不按邮箱静默合并。登录/绑定成功继续使用既有账户工作区和积分归属。Google 授权码查询不进入应用访问日志。

## 公开故事简介

`story_details.py` 按故事标题保存面向读者的简介、类型与角色身份；新增公开故事时补充对应条目。`featured.public_episode` 返回 `introduction`，四部首页卡片各使用自己的类型与短介绍。阅读页正文前默认展示背景并提供 Start reading 跳到漫画，既有选择、上传、路由和计费不变。简介从分镜整理，不直接暴露 guide、角色外观提示或分支结局，不修改不可变源分镜。

首页由 `story_details.GROUPS` 定义三个关系类别，`catalog_additions.py` 保存新增案例的短标题、类型、前提与双人角色；`GET /api/catalog` 同时返回 group 和 displayTitle，私有素材 ID 仍不公开。闺蜜案例的两张照片均可为女性；episode-recast 提示词按 co-star/self 显式映射照片顺序，绝不从 male/female 存储键推断性别。
