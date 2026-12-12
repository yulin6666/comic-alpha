#!/usr/bin/env python3
"""Build a GitHub-ready source ZIP using a strict allowlist, excluding all user data."""
import argparse
from pathlib import Path
import zipfile

ROOT=Path(__file__).resolve().parents[1]


def package(destination):
    files=[ROOT/name for name in ('Dockerfile','.dockerignore','.gitignore','docs/railway.md','docs/railway-deployment.md','AGENTS.md','.env.production.example','docs/stripe.md','docs/accounts.md','docs/google-login.md')]
    files += [ROOT/'player'/name for name in ('pyproject.toml','uv.lock','gunicorn.conf.py','.env.hosted.example','LICENSE','ARCHITECTURE.md','.env.stripe.example','.env.openai.example','.env.google.example')]
    files += [ROOT/'scripts'/name for name in ('run.py','package_railway.py','hosted-browser-smoke.cjs','payments-browser-smoke.cjs','catalog-browser-smoke.cjs','prepare_cover_assets.py')]
    for directory in ('backend','static','tests'):
        files += [p for p in (ROOT/'player'/directory).rglob('*') if p.is_file()
                  and not any(part.startswith('.') or part=='__pycache__' for part in p.relative_to(ROOT/'player'/directory).parts)
                  and p.suffix not in {'.pyc','.log'}]
    destination.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(destination,'w',zipfile.ZIP_DEFLATED) as archive:
        for file in sorted(set(files)):
            archive.write(file,file.relative_to(ROOT).as_posix())
        archive.writestr('README.md','# PanelPlay Player\n\nAccount-based interactive comic Player for local use and Railway.\n\n部署步骤见 [docs/railway-deployment.md](docs/railway-deployment.md)。本包不包含 Studio、人物照片、用户作品、私有素材或密钥。通过 /admin 上传从本地 Studio 导出的私有素材包；云端只用服务端 OpenAI API Key。Stripe 配置见 [docs/stripe.md](docs/stripe.md)，默认未启用，需配置商户密钥和 Webhook。\n')
    return len(set(files))+1


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',nargs='?',type=Path,default=ROOT/'.runtime/panelplay-railway-source.zip')
    args=parser.parse_args()
    count=package(args.output.resolve())
    print(f'Packaged {count} source files: {args.output.resolve()}')
