# Telegram operations monitoring

Use a dedicated private bot/chat to receive alerts and aggregate usage. No Dot automation is needed. The monitor runs independently of the web app and does not take action on the app, payment orders or Telegram replies.

## Enable it

1. After the site deploys its private `GET /api/ops/summary` endpoint, set `PANELPLAY_OPS_TOKEN` on the app to a new random URL-safe string (for example, from `openssl rand -hex 32`). Keep it out of Git and never share it in a chat.
2. Create a dedicated bot with [@BotFather](https://t.me/BotFather). Open your private chat with the new bot and send `/start`. On your computer, run `python3 ops/telegram/chat_id.py` and enter the token at the hidden prompt. It outputs only the numerical chat ID. Do not put the bot token into a browser URL, terminal history or a message. [Telegram bot setup](https://core.telegram.org/bots/tutorial#obtain-your-bot-token).
3. Create a running service separate from the app, preferably on an independent host or provider if you need to detect a Railway-wide outage. Build with `docker build -t panelplay-telegram ops/telegram`. On Railway you can add an independent GitHub service, set its root directory to `/ops/telegram`, and use the supplied Dockerfile. Do not enable public networking or set up a Telegram webhook. Use one replica, keep it running (no sleeping), and attach a persistent writable state volume at `/data`. Estimate hosting and volume cost before creating a service. The existing app service and its volume are not changed.
4. Set only the following variables on the monitor service:
   - `PANELPLAY_MONITOR_ORIGIN`: the app's healthy, stable public HTTPS origin. Until the new HTTPS URL is confirmed, use the existing healthy origin.
   - `PANELPLAY_OPS_TOKEN`: the same random read-only token used on the app.
   - `TELEGRAM_BOT_TOKEN`: the new bot's credential, stored in the host's secret variables.
   - `TELEGRAM_CHAT_ID`: the intended private chat's ID.
   - Optional `PANELPLAY_REPORT_TIMEZONE`: defaults to `Asia/Shanghai` (09:00 UTC+8). The day's totals are for the **previous UTC day**. Reports with missing fields explicitly say “无数据”; if yesterday's totals are unavailable, there is no digest.
5. Test against a fixture service or use the existing synthetic tests before relying on it: outage detected after two checks, repeated checks send no duplicate, recovery once; then, with the four variables securely supplied, run `python /app/monitor.py --test-message` in the monitor container and verify the message arrives in the intended private chat, not a group. It checks once every minute plus request time; delivery is best effort (network errors retry and an ambiguous response or an interruption before checkpointing can duplicate a message).

## Alert meanings

- Site unreachable: two consecutive failures of public `/api/health`. Two consecutive private metrics errors are a separate alert when the site health check remains available.
- Queue: oldest queued job at least 10 minutes. Recovers when it drops below 5 minutes (or no tasks remain). No claim is made if age is unknown.
- Storage: 80% warning, 90% critical, recovery below 75%. Does not track backups.
- Payment: only payments the app already knows were paid but not credited after five minutes. It cannot detect a Stripe payment absent from the app because a webhook never arrived. Use Stripe's own delivery monitoring and verify that the operator reconciles paid Stripe Checkout Sessions against the ledger for full coverage.
- Usage: one message per UTC day, only aggregate submissions, gifted-credit submissions, completed/failed pages and account count if present. No IDs, email, photos, amounts or orders are transmitted. If a field is not tracked it is not reported as zero.
- If Telegram itself is unavailable, it cannot deliver an alert about its own failure. The separate monitor plus the app running on the same provider do not protect against a provider-wide outage affecting both.

Test from the repository root: `python3 -m unittest discover -s ops/telegram -p 'test_*.py' -v`. Tests mock the remote services and do not send Telegram messages.

## User-facing exceptions

The app increments one of a fixed set of counters for unexpected server 5xx,
generation/provider failure or restart interruption, verification-email delivery,
Google sign-in failures after a bound callback, and Stripe operation errors.
Routine declined cards, canceled sign-in, malformed requests and quota responses
do not notify. Counters are persisted in a small dedicated database with one row
per class and minute-rounded timing; no raw errors, URLs, ids, emails, content,
amounts, or tokens are included. Telegram groups new classes into one message,
suppresses repetitions while active, summarizes continuing incidents at most
once per class per 30 minutes, and marks 15 minutes without detected errors
as quiet, not as proof that the underlying issue was fixed.

Only failures this app can observe are counted. In particular, a lost Stripe
webhook, a delayed inbox delivery after Resend accepts email, a browser-side
failure, an upstream OAuth screen that never calls the app, or an unavailable
monitor/Telegram requires separate monitoring. Delivery is best effort; this is
not a guarantee of every individual exception reaching Telegram.
