"""Boundary regressions for the Seoul publication and freshness workflows."""
from datetime import date, datetime
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow_date import workflow_date


class WorkflowDateTest(unittest.TestCase):
    def test_delayed_monitor_does_not_check_not_yet_due_edition(self):
        for stamp in ("2026-12-02T02:13:14+09:00", "2026-12-02T09:59:59+09:00",
                      "2026-12-01T17:13:14+00:00"):
            self.assertEqual(workflow_date(datetime.fromisoformat(stamp), "monitor", True),
                             (date(2026, 12, 1), False))

    def test_monitor_switches_at_ten_seoul_time(self):
        self.assertEqual(workflow_date(datetime.fromisoformat("2026-12-02T01:00:00+00:00"),
                                       "monitor", True), (date(2026, 12, 2), False))

    def test_manual_monitor_can_check_today_before_ten(self):
        self.assertEqual(workflow_date(datetime.fromisoformat("2026-12-02T02:13:14+09:00"),
                                       "monitor", False), (date(2026, 12, 2), False))

    def test_publisher_skips_old_slot_before_primary(self):
        for stamp, skip in (("2026-12-02T05:29:59+09:00", True),
                            ("2026-12-02T05:30:00+09:00", False),
                            ("2026-12-02T08:30:00+09:00", False)):
            self.assertEqual(workflow_date(datetime.fromisoformat(stamp), "publish", True),
                             (date(2026, 12, 2), skip))

    def test_manual_publication_is_not_subject_to_scheduled_cutoff(self):
        self.assertEqual(workflow_date(datetime.fromisoformat("2026-12-02T02:13:14+09:00"),
                                       "publish", False), (date(2026, 12, 2), False))


if __name__ == "__main__":
    unittest.main()
