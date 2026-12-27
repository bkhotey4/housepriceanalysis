"""每週情資漏跑提醒（tools/check_intel_fresh.py）：最新紀錄超過 7 天才提醒，並正確開／關 Issue。"""
import datetime
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tools import check_intel_fresh as cf  # noqa: E402
from tools import build_mrt_official as official  # noqa: E402

D = datetime.date


class IntelFreshTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def touch(self, *names):
        for n in names:
            open(os.path.join(self.tmp, n), "w").close()

    def test_latest_date_ignores_other_files(self):
        self.touch("2026-11-09.md", "2026-11-16.md", "2026-10-26_本機.md", "README.md", "2026-12-01.txt", "2026-13-01.md")
        self.assertEqual(cf.latest_log_date(self.tmp), D(2026, 11, 16))

    def test_suffix_counts(self):
        self.touch("2026-11-16.md", "2026-11-30_補充.md")
        self.assertEqual(cf.latest_log_date(self.tmp), D(2026, 11, 30))

    def test_missed_week_of_2026_11_23(self):
        # 實際情況：11-16 之後下一份是 11-30，11-23 那週沒跑
        self.touch("2026-11-09.md", "2026-11-16.md")
        stale, last, days, text = cf.check(D(2026, 11, 24), self.tmp)   # 週二檢查
        self.assertTrue(stale)
        self.assertEqual((last, days), (D(2026, 11, 16), 8))
        self.assertTrue(text.startswith("[提醒]"))
        self.assertIn("2026-11-16", text)

    def test_normal_week_not_stale(self):
        self.touch("2026-11-30.md")
        self.assertFalse(cf.check(D(2026, 12, 1), self.tmp)[0])          # 隔天
        self.assertFalse(cf.check(D(2026, 12, 7), self.tmp)[0])          # 剛好 7 天（週一排程還沒跑完）不提醒

    def write(self, name, text):
        with open(os.path.join(self.tmp, name), "w", encoding="utf-8") as f:
            f.write(text)

    def test_blocked_run_does_not_count(self):
        # 實際情況：12-14 排程有跑、寫了紀錄，但網路被擋、一筆都沒更新
        self.touch("2026-12-07.md")
        self.write("2026-12-14.md", cf.BLOCKED_MARK + "\n# 每週情資更新紀錄\n本週無變動")
        self.assertEqual(cf.latest_log_date(self.tmp), D(2026, 12, 7))
        self.assertFalse(cf.check(D(2026, 12, 14), self.tmp)[0])          # 剛好 7 天
        stale, last, days, text = cf.check(D(2026, 12, 15), self.tmp)
        self.assertTrue(stale)
        self.assertEqual((last, days), (D(2026, 12, 7), 8))
        self.assertIn("網路被擋", text)
        self.assertIn("2026-12-14", text)

    def test_blocked_and_good_same_day_counts(self):
        self.write("2026-12-14.md", cf.BLOCKED_MARK + "\n第一次")
        self.write("2026-12-14_補充.md", "補跑成功")
        self.assertEqual(cf.latest_log_date(self.tmp), D(2026, 12, 14))

    def test_only_blocked_logs(self):
        self.write("2026-12-14.md", cf.BLOCKED_MARK)
        self.assertIsNone(cf.latest_log_date(self.tmp))
        self.assertTrue(cf.check(D(2026, 12, 15), self.tmp)[0])

    def test_mrt_only_does_not_hide_a_missed_week(self):
        self.touch("2026-12-21.md")
        self.write("2026-12-27_捷運.md", cf.MRT_ONLY_MARK)
        self.assertTrue(cf.check(D(2026, 12, 29), self.tmp)[0])

    def test_fresh_log_after_blocked_tainan_still_raises_issue(self):
        self.write("2026-12-14.md", cf.BLOCKED_MARK)
        self.touch("2026-12-21.md")
        for last, stale in [(D(2026, 11, 16), True), (D(2026, 12, 21), False)]:
            with mock.patch.object(cf, "last_mrt_check", return_value=last), \
                    mock.patch.object(cf, "sync_issue") as sync, mock.patch("builtins.print"):
                cf.main(["--today", "2026-12-22", "--log-dir", self.tmp, "--issue"])
                self.assertEqual(sync.call_args.args[0], stale)
                self.assertIn("捷運", sync.call_args.args[1])

    def test_empty_or_missing_dir(self):
        self.assertTrue(cf.check(D(2026, 12, 1), self.tmp)[0])
        self.assertTrue(cf.check(D(2026, 12, 1), os.path.join(self.tmp, "nope"))[0])

    def test_real_repo_logs_parse(self):
        self.assertIsNotNone(cf.latest_log_date())

    def test_main_returns_zero(self):
        self.touch("2026-11-16.md")
        with mock.patch("builtins.print"):
            self.assertEqual(cf.main(["--today", "2026-11-24", "--log-dir", self.tmp]), 0)


class MrtScheduleTest(unittest.TestCase):
    def test_retry_without_changing_group(self):
        last = D(2026, 11, 16)
        for day, group in [(14, 3), (21, 0)]:
            plan = cf.weekly_plan(D(2026, 12, day), last)
            self.assertEqual(plan["group"], group)
            self.assertTrue(plan["check_mrt"])
        self.assertFalse(cf.weekly_plan(D(2026, 12, 27), last)["run"])

    def test_new_year_and_consecutive_failures(self):
        monday = D(2026, 12, 28)
        for i, group in enumerate([3, 0, 1, 2, 3]):
            day = monday + datetime.timedelta(weeks=i)
            plan = cf.weekly_plan(day, D(2026, 12, 27))
            self.assertEqual(plan["group"], group)
            self.assertTrue(plan["check_mrt"])
            self.assertEqual(cf.weekly_plan(day, monday)["check_mrt"], i == 4)
        self.assertFalse(cf.weekly_plan(D(2027, 1, 18), D(2027, 1, 11))["check_mrt"])

    def test_allow_monday_then_alert_until_recovered(self):
        last = D(2026, 12, 27)
        self.assertFalse(cf.check_mrt(D(2026, 12, 28), last)[0])
        self.assertTrue(cf.check_mrt(D(2026, 12, 29), last)[0])
        self.assertTrue(cf.check_mrt(D(2027, 1, 5), last)[0])
        self.assertFalse(cf.check_mrt(D(2027, 1, 5), D(2027, 1, 4))[0])

    def test_bad_dates_request_recheck(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "mrt.json"
            path.write_text('{"as_of":"2027-02-31"}', encoding="utf-8")
            self.assertIsNone(cf.last_mrt_check(path))
        for last in [None, D(2028, 1, 1)]:
            self.assertTrue(cf.weekly_plan(D(2027, 1, 4), last)["check_mrt"])
            self.assertTrue(cf.check_mrt(D(2027, 1, 5), last)[0])


class MrtOfficialTest(unittest.TestCase):
    def test_retry_and_preserve_snapshot_on_failure(self):
        page = "".join('<div class="schedule_tit test">%s：可行性研究</div>' % n for n in official.PRIORITY)
        page += ('<a href="/RTO/Announcement/bulletin?id=abc&amp;PageType=1">'
                 '<p class="news-date">115-12-17</p><p class="news-txt">捷運公告</p></a>')
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(official.time, "sleep"), \
                mock.patch.object(official.plvr, "fetch") as fetch, mock.patch("builtins.print"):
            path = Path(folder) / "mrt_official.json"
            fetch.side_effect = [official.plvr.DownloadError("403"), page.encode()]
            official.update(path)
            raw = path.read_bytes()
            data = json.loads(raw)
            self.assertNotIn("as_of", data)
            self.assertEqual(data["news"][0]["date"], "2026-12-17")
            self.assertIn("?id=abc&PageType=1", data["news"][0]["url"])
            fetch.side_effect = None
            fetch.return_value = page.replace("紅線", "缺漏").encode()
            with self.assertRaises(ValueError):
                official.update(path)
            self.assertEqual(path.read_bytes(), raw)


class IssueTest(unittest.TestCase):
    def run_sync(self, stale, open_num):
        calls = []

        def fake_gh(*args, input_text=None):
            calls.append(args)
            if args[:2] == ("issue", "list"):
                return 0, open_num, ""
            return 0, "ok", ""
        with mock.patch.dict(os.environ, {"GH_TOKEN": "x"}), mock.patch.object(cf, "gh", fake_gh), \
                mock.patch("builtins.print"):
            cf.sync_issue(stale, "[提醒] 測試")
        return [c[:2] for c in calls]

    def test_stale_creates_issue(self):
        self.assertIn(("issue", "create"), self.run_sync(True, ""))

    def test_stale_comments_on_open_issue(self):
        c = self.run_sync(True, "7")
        self.assertIn(("issue", "comment"), c)
        self.assertNotIn(("issue", "create"), c)

    def test_fresh_closes_open_issue(self):
        self.assertIn(("issue", "close"), self.run_sync(False, "7"))

    def test_fresh_no_issue_does_nothing(self):
        self.assertEqual(self.run_sync(False, ""), [("issue", "list")])

    def test_no_token_skips(self):
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(cf, "gh") as g, mock.patch("builtins.print"):
            cf.sync_issue(True, "x")
        g.assert_not_called()


if __name__ == "__main__":
    unittest.main()
