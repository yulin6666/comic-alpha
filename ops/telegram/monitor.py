"""PanelPlay's independent, read-only Telegram operations monitor."""
import argparse
import datetime as dt
import json
import logging
import math
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.parse import urlsplit
import urllib.request
from zoneinfo import ZoneInfo

LOG = logging.getLogger("panelplay.monitor")
MAX_BYTES = 32 * 1024
LABELS = {
    "outage": ("站点健康检查连续两次失败", "站点健康检查已恢复"),
    "metrics": ("运营指标连续两次无法获取", "运营指标重新可用"),
    "storage": ("存储使用率告警", "存储使用率已回落"),
    "queue": ("生成队列等待过久", "生成队列已恢复"),
    "payment": ("本站已记录付款，但积分逾 5 分钟未入账", "本站已知的未入账积压已清空"),
}
USAGE_FIELDS = (
    ("submittedPages", "提交"), ("freeSubmittedPages", "试用提交"),
    ("completedPages", "完成"), ("failedPages", "失败"), ("newAccounts", "新账号"),
)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request_json(url, headers=None, data=None):
    request = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.build_opener(NoRedirect()).open(request, timeout=12) as response:
        raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("Response exceeded limit")
        return json.loads(raw)


class Client:
    def __init__(self, origin, monitor_token, bot_token, chat_id):
        parsed = urlsplit(origin)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
                or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
            raise ValueError("PANELPLAY_MONITOR_ORIGIN must be a bare HTTPS origin")
        if not re.fullmatch(r"[A-Za-z0-9._~-]{32,256}", monitor_token):
            raise ValueError("PANELPLAY_OPS_TOKEN must contain 32–256 safe token characters")
        if not re.fullmatch(r"[0-9]{5,20}:[A-Za-z0-9_-]{20,100}", bot_token):
            raise ValueError("TELEGRAM_BOT_TOKEN is missing or malformed")
        if not re.fullmatch(r"-?[1-9][0-9]{0,19}", chat_id):
            raise ValueError("TELEGRAM_CHAT_ID must be the private chat or group numeric ID")
        self.origin = origin.rstrip("/")
        self.headers = {"Authorization": "Bearer " + monitor_token}
        self.telegram = "https://api.telegram.org/bot" + bot_token + "/sendMessage"
        self.chat_id = chat_id

    def health(self):
        result = request_json(self.origin + "/api/health")
        return isinstance(result, dict) and result.get("status") == "ok"

    def summary(self):
        result = request_json(self.origin + "/api/ops/summary", self.headers)
        if not isinstance(result, dict) or not isinstance(result.get("utcDate"), str):
            raise ValueError("Invalid operations summary")
        return result

    def send(self, message):
        result = request_json(
            self.telegram, {"Content-Type": "application/json"},
            json.dumps({"chat_id": self.chat_id, "text": "Cast My Comic\n" + message}).encode(),
        )
        if not isinstance(result, dict) or result.get("ok") is not True:
            raise ValueError("Telegram did not accept the message")


def state_load(path):
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(obj, dict):
        raise ValueError("Invalid monitor state")
    return obj


def state_save(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as output:
        name = output.name
        try:
            json.dump(state, output)
            output.flush()
            os.fsync(output.fileno())
            os.replace(name, path)
        finally:
            Path(name).unlink(missing_ok=True)


def safe(call):
    try:
        return call()
    except (OSError, ValueError, TypeError):
        return None


def valid_number(value):
    return (type(value) is int and 0 <= value <= 10**18
            or type(value) is float and math.isfinite(value) and 0 <= value <= 10**18)


def transition(state, key, status, send, checkpoint, details=""):
    active = state.setdefault("incidents", {})
    previous = active.get(key, 0)
    if status is None or previous == status:
        return
    label, recovery = LABELS[key]
    if status:
        message = ("🔴 " if status == 2 else "🟠 ") + label + details
    else:
        message = "🟢 " + recovery + details
    try:
        send(message)
    except (OSError, ValueError, TypeError):
        LOG.warning("Notification delivery failed for %s; will retry.", key)
        return
    active[key] = status
    checkpoint()


def cutoff(state, key, success):
    counters = state.setdefault("failures", {})
    counters[key] = 0 if success else min(counters.get(key, 0) + 1, 2)
    return 0 if success else 2 if counters[key] >= 2 else None


def evaluate(client, state, checkpoint, now, report_timezone, report_hour=9):
    health = safe(client.health) is True
    transition(state, "outage", cutoff(state, "outage", health), client.send, checkpoint)
    if not health:
        return
    summary = safe(client.summary)
    transition(state, "metrics", cutoff(state, "metrics", summary is not None),
               client.send, checkpoint)
    if summary is None:
        return
    active = state.setdefault("incidents", {})
    volume = summary.get("volumeUsedPercent")
    if valid_number(volume) and volume <= 100:
        previous = active.get("storage", 0)
        level = 2 if volume >= 90 else 1 if volume >= 80 else 0 if volume < 75 else previous
        # Don't replace a critical alert with a warning unless the volume has really recovered.
        if previous == 2 and volume >= 75:
            level = 2
        transition(state, "storage", level, client.send, checkpoint, f"：{volume:.1f}%")
    wait = summary.get("oldestQueuedSeconds")
    pending = summary.get("pendingJobs")
    if valid_number(wait) or pending == 0:
        level = 0 if pending == 0 or wait < 300 else 2 if wait >= 600 else None
        transition(state, "queue", level, client.send, checkpoint)
    paid = summary.get("uncreditedPaidOver5m")
    if type(paid) is int and paid >= 0:
        transition(state, "payment", 2 if paid else 0, client.send, checkpoint,
                   f"：{paid} 笔" if paid else "")
    report_day = now.astimezone(report_timezone)
    yesterday = summary.get("yesterday")
    expected = (now.astimezone(dt.timezone.utc).date() - dt.timedelta(days=1)).isoformat()
    if not (
        report_day.hour >= report_hour and state.get("reportedDate") != expected
        and isinstance(yesterday, dict) and yesterday.get("utcDate") == expected
        and type(yesterday.get("submittedPages")) is int and yesterday["submittedPages"] >= 0
    ):
        return
    rows = []
    for key, label in USAGE_FIELDS:
        value = yesterday.get(key)
        rows.append(f"{label}：{value}" if type(value) is int and value >= 0 else f"{label}：无数据")
    try:
        client.send(f"📊 {expected}（UTC）使用摘要\n" + "｜".join(rows))
    except (OSError, ValueError, TypeError):
        LOG.warning("Daily digest delivery failed; will retry.")
        return
    state["reportedDate"] = expected
    checkpoint()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-message", action="store_true", help="Send one test to the configured Telegram chat and exit.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        client = Client(*(os.environ.get(key, "") for key in (
            "PANELPLAY_MONITOR_ORIGIN", "PANELPLAY_OPS_TOKEN", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID",
        )))
        if args.test_message:
            client.send("✅ Telegram 通知连接测试")
            LOG.info("Telegram accepted the test message.")
            return 0
        zone = ZoneInfo(os.environ.get("PANELPLAY_REPORT_TIMEZONE", "Asia/Shanghai"))
        path = Path(os.environ.get("PANELPLAY_MONITOR_STATE", "/data/telegram-monitor.json"))
        if not path.is_absolute():
            raise ValueError("State file path must be absolute")
        state = state_load(path)
        state_save(path, state)  # Fail before emitting if persistent state isn't writable.
    except (OSError, TypeError, ValueError, KeyError):
        LOG.error("Test delivery failed; check the bot and chat ID." if args.test_message
                  else "Check monitor variables and its writable state volume.")
        return 2

    def checkpoint():
        state_save(path, state)

    LOG.info("Telegram monitor started.")
    while True:
        try:
            evaluate(client, state, checkpoint, dt.datetime.now(dt.timezone.utc), zone)
            checkpoint()
        except (OSError, ValueError, TypeError):
            LOG.error("Monitor loop interrupted; will retry without exposing details.")
        time.sleep(60)


if __name__ == "__main__":
    raise SystemExit(main())
