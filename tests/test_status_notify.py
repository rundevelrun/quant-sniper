import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import status_notify as hub  # noqa: E402


class StatusNotifyTests(unittest.TestCase):
    def setUp(self):
        self.sent = []
        patcher = mock.patch.object(hub, "send", side_effect=lambda a: self.sent.append(a) or True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def levels(self):
        return [a[1] for a in self.sent if a[0] == "--level"]

    def test_disabled_by_default_so_tests_never_send(self):
        self.assertFalse(hub.ENABLED)

    def test_status_line_format(self):
        line = hub.status_line(
            True, {"KODEX 인버스 추세": {"shares": 68, "buy_price": 1247, "last_price": 1365}},
            {"daily_return_pct": 0.59, "twr_return_pct": -0.47}, 634039, False)
        self.assertEqual(line, "장중 · 인버스 68주 +9.46% · 오늘 +0.59% · TWR -0.47% · 원금 634,039원")

    def test_ok_status_is_plain_line_and_problem_is_json_with_state(self):
        import json
        self.assertEqual(hub.status_args("a · b"), ["--status", "a · b", "--stale-after", "20"])
        args = hub.status_args("a · 신규주문 중단(x)", "warn", {"halt_reason": "x"})
        payload = json.loads(args[1])
        self.assertEqual(payload["state"], "warn")
        self.assertEqual(payload["status"], "a · 신규주문 중단(x)")
        self.assertEqual(payload["details"], {"halt_reason": "x"})

    def test_halted_status_goes_as_warn_json(self):
        import json
        r = hub.Reporter(trade_count=0, halted=True)
        r.observe(0, [], True, "주문 실패", lambda: ("장중 · 신규주문 중단(주문 실패)", "warn"))
        status = [a for a in self.sent if a[0] == "--status"][0]
        self.assertEqual(json.loads(status[1])["state"], "warn")

    def test_loop_error_status_is_error_json(self):
        import json
        r = hub.Reporter(trade_count=0)
        for _ in range(3):
            r.loop_error("boom")
        args = self.sent[-1]
        self.assertEqual(json.loads(args[1])["state"], "error")
        self.assertIn("urgent", args)

    def test_quiet_loop_only_refreshes_status_every_five_minutes(self):
        r = hub.Reporter(trade_count=2)
        status = lambda: ("ok-line", "ok")
        r.observe(1000, [{}, {}], False, "", status)
        r.observe(1100, [{}, {}], False, "", status)
        r.observe(1400, [{}, {}], False, "", status)
        self.assertEqual(self.levels(), [])
        self.assertEqual(sum(1 for a in self.sent if a[0] == "--status"), 2)

    def test_new_trade_is_info_once(self):
        r = hub.Reporter(trade_count=0)
        trade = {"type": "SELL", "name": "KODEX 인버스 추세", "shares": 68,
                 "exit_price": 1400, "net_return_pct": 12.1, "reason": "추세 이탈"}
        r.observe(0, [trade], False, "", lambda: ("x", "ok"))
        r.observe(10, [trade], False, "", lambda: ("x", "ok"))
        self.assertEqual(self.levels(), ["info"])

    def test_halt_transition_is_urgent_once(self):
        r = hub.Reporter(trade_count=0)
        for t in range(3):
            r.observe(t, [], True, "주문 실패", lambda: ("x", "warn"))
        self.assertEqual(self.levels(), ["urgent"])

    def test_halt_restored_after_restart_does_not_realert(self):
        r = hub.Reporter(trade_count=0, halted=True)
        r.observe(0, [], True, "주문 실패", lambda: ("x", "warn"))
        self.assertEqual(self.levels(), [])

    def test_loop_errors_urgent_only_at_third_consecutive(self):
        r = hub.Reporter(trade_count=0)
        results = [r.loop_error("boom") for _ in range(5)]
        self.assertEqual(results, [False, False, True, False, False])
        r.observe(0, [], False, "", lambda: ("x", "ok"))
        self.assertEqual(r.loop_errors, 0)

    def test_single_transient_error_is_silent(self):
        r = hub.Reporter(trade_count=0)
        r.loop_error("timeout")
        r.observe(0, [], False, "", lambda: ("x", "ok"))
        self.assertEqual(self.levels(), [])


class WatchdogNotifyTests(unittest.TestCase):
    def test_restart_sends_urgent_as_hub_owner(self):
        import watchdog
        with mock.patch.object(watchdog.subprocess, "run") as run:
            watchdog.notify_restart("heartbeat stale for 200s", 0)
        args = run.call_args[0][0]
        self.assertEqual(args[:4], ["/usr/sbin/runuser", "-u", "niphyang", "--"])
        self.assertIn("urgent", args)


if __name__ == "__main__":
    unittest.main()
