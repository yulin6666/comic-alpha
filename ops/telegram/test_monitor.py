import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from monitor import Client, evaluate, state_load, state_save


class Fixture:
    def __init__(self):
        self.is_healthy = True
        self.stats = {"utcDate": "2026-12-15"}
        self.outbox = []
        self.reject_delivery = False

    def health(self):
        return self.is_healthy

    def summary(self):
        return self.stats

    def send(self, text):
        if self.reject_delivery:
            raise OSError("redacted")
        self.outbox.append(text)


class MonitorTest(unittest.TestCase):
    def setUp(self):
        self.client = Fixture()
        self.state = {}
        self.when = dt.datetime(2026, 12, 15, 1, 30, tzinfo=dt.timezone.utc)

    def tick(self, n=1):
        for _ in range(n):
            evaluate(self.client, self.state, lambda: None, self.when, ZoneInfo("Asia/Shanghai"))
        return self.client.outbox

    def test_outage_stable_then_recovery(self):
        self.client.is_healthy = False
        self.assertFalse(self.tick())
        self.assertEqual(len(self.tick(6)), 1)
        self.client.is_healthy = True
        self.assertEqual(len(self.tick(3)), 2)
        self.assertIn("恢复", self.client.outbox[1])

    def test_queue_unknown_does_not_clear_incident(self):
        self.client.stats.update(oldestQueuedSeconds=620, pendingJobs=2)
        self.assertEqual(len(self.tick()), 1)
        self.client.stats.update(oldestQueuedSeconds=None, pendingJobs=2)
        self.assertEqual(len(self.tick()), 1)
        self.client.stats.update(oldestQueuedSeconds=245, pendingJobs=1)
        self.assertEqual(len(self.tick()), 2)

    def test_storage_escalation_and_hysteresis(self):
        for value, sent in [(79, 0), (81, 1), (83, 1), (90, 2), (87, 2), (74, 3)]:
            self.client.stats["volumeUsedPercent"] = value
            self.assertEqual(len(self.tick(2)), sent)

    def test_payment_optional_and_no_duplicate(self):
        self.client.stats["uncreditedPaidOver5m"] = 1
        self.assertEqual(len(self.tick(2)), 1)
        del self.client.stats["uncreditedPaidOver5m"]
        self.assertEqual(len(self.tick()), 1)
        self.client.stats["uncreditedPaidOver5m"] = 0
        self.assertEqual(len(self.tick()), 2)

    def test_digest_uses_previous_utc_day_only_no_private_fields(self):
        self.client.stats["yesterday"] = {"utcDate": "2026-12-14", "submittedPages": 8,
            "freeSubmittedPages": 6, "completedPages": 5, "failedPages": 1,
            "email": "not-in-alert@example.test", "order_number": "private"}
        self.assertIn("2026-12-14（UTC）", self.tick(3)[0])
        self.assertEqual(len(self.client.outbox), 1)
        message = self.client.outbox[0]
        self.assertIn("试用提交：6", message)
        self.assertIn("新账号：无数据", message)
        self.assertNotIn("private", message)
        self.assertNotIn("example.test", message)

    def test_failed_delivery_retries(self):
        self.client.stats["uncreditedPaidOver5m"] = 1
        self.client.reject_delivery = True
        self.assertEqual(len(self.tick()), 0)
        self.client.reject_delivery = False
        self.assertEqual(len(self.tick(2)), 1)

    def test_metrics_unavailable_not_outage(self):
        self.client.stats = None
        self.assertEqual(len(self.tick(4)), 1)
        self.assertIn("运营指标", self.client.outbox[0])
        self.client.stats = {"utcDate": "2026-12-15"}
        self.assertEqual(len(self.tick()), 2)

    def test_persistent_dedupe_state(self):
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "state.json"
            self.client.stats["uncreditedPaidOver5m"] = 1
            self.tick()
            state_save(path, self.state)
            self.state = state_load(path)
            self.assertEqual(len(self.tick(3)), 1)

    def test_incidents_group_and_throttle_until_quiet(self):
        minute = int(self.when.timestamp()) // 60
        counters = self.client.stats["incidentCounters"] = {
            "request_5xx": {"total": 1, "lastMinute": minute},
            "action_email": {"total": 1, "lastMinute": minute},
            "non-allowlisted@example.test": {"total": 1, "lastMinute": minute},
        }
        self.assertEqual(len(self.tick(2)), 1)
        self.assertIn("站内服务错误", self.client.outbox[0])
        self.assertIn("验证码邮件发送失败", self.client.outbox[0])
        self.assertNotIn("example.test", self.client.outbox[0])
        self.when += dt.timedelta(minutes=5)
        counters["request_5xx"] = {"total": 3, "lastMinute": minute + 5}
        self.assertEqual(len(self.tick(3)), 1)
        self.when += dt.timedelta(minutes=17)
        self.assertEqual(len(self.tick(3)), 2)
        self.assertIn("近 15 分钟未再检测到", self.client.outbox[1])
        self.assertIn("期间另有 2 次", self.client.outbox[1])

    def test_sustained_incident_sends_one_30_minute_summary(self):
        minute = int(self.when.timestamp()) // 60
        counters = self.client.stats["incidentCounters"] = {
            "generation_provider": {"total": 1, "lastMinute": minute},
        }
        self.assertEqual(len(self.tick()), 1)
        for offset in (10, 20, 30):
            self.when += dt.timedelta(minutes=10)
            counters["generation_provider"] = {"total": offset, "lastMinute": minute + offset}
            self.tick(3)
        self.assertEqual(len(self.client.outbox), 2)
        self.assertIn("新增 29 次", self.client.outbox[1])

    def test_fresh_monitor_ignores_old_history_and_retries_new_failure(self):
        minute = int(self.when.timestamp()) // 60
        counters = self.client.stats["incidentCounters"] = {
            "request_5xx": {"total": 8, "lastMinute": minute - 60},
        }
        self.assertEqual(len(self.tick()), 0)
        self.client.reject_delivery = True
        counters["request_5xx"] = {"total": 9, "lastMinute": minute}
        self.assertEqual(len(self.tick()), 0)
        self.client.reject_delivery = False
        self.assertEqual(len(self.tick(3)), 1)
        self.assertIn("新增 1 次", self.client.outbox[0])

    def test_authorization_kept_on_correct_service_and_telegram_text(self):
        token = "a" * 32
        with patch("monitor.request_json", side_effect=[{"status": "ok"}, {"utcDate": "2026-12-15"}, {"ok": True}]) as wire:
            client = Client("https://example.test", token, "12345:" + "b" * 30, "123")
            self.assertTrue(client.health())
            client.summary()
            client.send("test")
        calls = [call.args for call in wire.call_args_list]
        self.assertEqual(calls[1][1]["Authorization"], "Bearer " + token)
        self.assertNotIn("Authorization", calls[2][1])
        self.assertEqual(json.loads(calls[2][2])["chat_id"], "123")
        self.assertEqual(json.loads(calls[2][2])["text"], "Cast My Comic\ntest")


if __name__ == "__main__":
    unittest.main()
