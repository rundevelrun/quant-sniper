import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import daily_brief as db  # noqa: E402


class DailyBriefTests(unittest.TestCase):
    def test_position_line_shows_stop_and_trend_line(self):
        lines = db.position_lines(
            {"KODEX 인버스 추세": {"code": "114800", "shares": 68, "buy_price": 1247,
                                 "last_price": 1271, "stop_loss_pct": 0.05}},
            {"target_code": "114800", "ma": 1216.23})
        self.assertEqual(lines, ["KODEX 인버스 추세 68주 +1.92% (현재 1,271 · 손절 1,185 · 추세선 1,228)"])

    def test_no_positions(self):
        self.assertEqual(db.position_lines({}, {}), ["추세 포지션 없음"])

    def test_close_skips_holiday(self):
        orig = db.naver_index
        db.naver_index = lambda code: ("790.00", 0.0, "2026-12-24")
        try:
            self.assertIsNone(db.close(today="2026-12-25"))
        finally:
            db.naver_index = orig


if __name__ == "__main__":
    unittest.main()
