# PanelPlay Player deployment repository

The deployed application lives in `player/`. Read `docs/railway-deployment.md` for the production entry point. Keep one Gunicorn worker and one replica with the persistent `/data` Volume. Preserve tenant isolation, CSRF checks and server-owned OpenAI configuration.

`data/`, `.runtime/`, real environment files, user photos, account databases and ledgers are private. Never commit or statically serve these files. Story bundles are imported privately through `/admin`. Use temporary fixtures for checks and mock external model, payment and Google calls. Never create QA accounts against real user data or initiate real charges while testing.

Google login validates ID tokens, browser-bound state, PKCE and nonce. Password accounts require explicit linking after password confirmation. Never auto-link by email, expose OAuth tokens or accept browser-supplied paid-provider credentials.

Run `(cd player && uv run python -m unittest discover -s tests -q)` and `node --test player/tests/branch-reader.test.mjs` after relevant changes. The full authoring workspace remains at `/Users/lindediannao/Documents/project/comic/panelplay`.
