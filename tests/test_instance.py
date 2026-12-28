import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run_python(code, **env):
    full_env = {**os.environ, **env}
    return subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=full_env,
                          capture_output=True, text=True, check=True).stdout.strip()


class InstanceTests(unittest.TestCase):
    def test_separate_data_dir_moves_all_state_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = run_python(
                "import bot\n"
                "files=[bot.TRADES_FILE,bot.POSITIONS_FILE,bot.HEALTH_FILE,bot.RISK_FILE,bot.CORE_STATE_FILE,"
                "bot.PARKING_STATE_FILE,bot.DASHBOARD_STATE_FILE,bot.DASHBOARD_EVENTS_FILE,bot.DASHBOARD_FILE,"
                "bot.LOCK_FILE,bot.AI_ORDERS_FILE,bot.RESEARCH_DB_FILE,bot.UNIVERSE_FILE,bot.MIM_STATE_FILE]\n"
                "print(all(f.startswith(bot.DATA_DIR) for f in files), bot.SEPARATE_DATA_DIR,"
                " bot.DASHBOARD_BRANCH, bot.git_commit_and_push('x'))",
                QS_DATA_DIR=tmp, QS_DASHBOARD_BRANCH="dashboard-isa",
                QS_ENV_FILE=os.path.join(tmp, "missing.env"),
            )
            self.assertEqual(out, "True True dashboard-isa False")

    def test_default_instance_keeps_repo_paths(self):
        out = run_python("import bot; print(bot.DATA_DIR == bot.BASE_DIR, bot.DASHBOARD_BRANCH)",
                         QS_DATA_DIR="", QS_DASHBOARD_BRANCH="dashboard")
        self.assertEqual(out, "True dashboard")

    def test_read_only_api_never_sends_orders(self):
        out = run_python(
            "import urllib.request\n"
            "def boom(*a, **k): raise AssertionError('network')\n"
            "urllib.request.urlopen = boom\n"
            "from kiwoom_api import KiwoomRestAPI\n"
            "a = KiwoomRestAPI(app_key='k', app_secret='s', account_no='1')\n"
            "print(a.send_buy_order('114800','x',1)['status'], a.send_sell_order('114800','x',1)['status'])",
            QS_READ_ONLY="true", LIVE_TRADING_ENABLED="false",
        )
        self.assertTrue(out.endswith("error error"))


if __name__ == "__main__":
    unittest.main()
