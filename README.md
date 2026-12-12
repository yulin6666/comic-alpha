# PanelPlay Player

照片换角互动漫画网站。读者阅读开场、选择分支、上传两张照片，生成个人漫画。支持邮箱密码账户、Google 登录、独立作品空间和积分。

## 部署

从 [Railway 分步部署文档](docs/railway-deployment.md) 开始。仓库根目录包含 Dockerfile，运行 Player，账号与作品持久化到 `/data` Volume。网站素材通过 `/admin` 导入。

## 本地启动

```bash
cd player
uv sync --frozen
cp .env.openai.example .env.openai
# 在本地 .env.openai 中填写自己的 OpenAI API Key
uv run python backend/app.py
```

打开 http://localhost:8101 。Google 配置见 [登录文档](docs/google-login.md)。

## 检查

```bash
cd player
uv run python -m unittest discover -s tests -q
node --test tests/branch-reader.test.mjs
```

[账户说明](docs/accounts.md) · [可选 Stripe 配置](docs/stripe.md)
