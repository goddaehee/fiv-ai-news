"""Boundary regressions for the Seoul publication and freshness workflows."""
from datetime import date, datetime
import os
import stat
import subprocess
import tempfile
import textwrap
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow_date import workflow_date, resolve, manual_publish_current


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


    def test_manual_publish_requires_canonical_valid_date(self):
        now = datetime.fromisoformat("2026-12-10T10:00:00+09:00")
        for bad in ("", "20261210", "2026-12-1", "2026-02-30", "2026-12-10 ", "../a"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                resolve(now, "publish", False, bad)

    def test_manual_pin_does_not_shift_while_queued_across_midnight(self):
        just_before = datetime.fromisoformat("2026-12-10T14:59:59+00:00")
        just_after = datetime.fromisoformat("2026-12-10T15:00:00+00:00")
        self.assertEqual(resolve(just_before, "publish", False, "2026-12-10"),
                         (date(2026, 12, 10), False, False))
        self.assertEqual(resolve(just_after, "publish", False, "2026-12-10"),
                         (date(2026, 12, 10), False, True))
        self.assertFalse(manual_publish_current(just_after, "2026-12-10"))
        self.assertTrue(manual_publish_current(just_after, "2026-12-11"))
        self.assertEqual(resolve(just_before, "publish", False, "2026-12-11"),
                         (date(2026, 12, 11), False, True))

    def test_cli_manual_mismatch_has_explicit_skip_and_bail(self):
        script = Path(__file__).resolve().parents[1] / "workflow_date.py"
        result = subprocess.run([sys.executable, str(script), "publish",
                                 "workflow_dispatch", "--issue-date", "2000-01-01"],
                                capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.splitlines(),
                         ["ISSUE_DATE=2000-01-01", "BEFORE_PRIMARY=false", "SKIP_PUBLISH=true"])
        result = subprocess.run([sys.executable, str(script), "check-manual-publish",
                                 "workflow_dispatch", "--issue-date", "2000-01-01"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 3)
        result = subprocess.run([sys.executable, str(script), "publish", "workflow_dispatch"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")

    def test_scheduled_and_read_only_monitor_unchanged(self):
        now = datetime.fromisoformat("2026-12-02T02:13:14+09:00")
        self.assertEqual(resolve(now, "publish", True), (date(2026, 12, 2), True, False))
        self.assertEqual(resolve(now, "monitor", True), (date(2026, 12, 1), False, False))
        self.assertEqual(resolve(now, "monitor", False, "2026-12-01"),
                         (date(2026, 12, 1), False, False))
        with self.assertRaises(ValueError):
            resolve(now, "monitor", False, "2026-12-03")
        with self.assertRaises(ValueError):
            resolve(now, "publish", True, "2026-12-02")


WORKFLOW = (Path(__file__).resolve().parents[3] / ".github" / "workflows" /
            "daily-issue.yml").read_text(encoding="utf-8")


def script_for(step):
    """Extract only this fixed YAML run block; no optional YAML dependency."""
    block = WORKFLOW.split(f"      - name: {step}\n", 1)[1]
    block = block.split("\n      - ", 1)[0]
    run = block.split("        run: |\n", 1)[1]
    return textwrap.dedent("\n".join(line for line in run.splitlines()
                                      if line.startswith("          ")))


class WorkflowShellTest(unittest.TestCase):
    def test_schedule_and_dispatch_share_same_serialization_group(self):
        self.assertIn('  group: daily-issue\n  cancel-in-progress: false', WORKFLOW)
        self.assertIn('  workflow_dispatch:\n    inputs:\n      issue_date:', WORKFLOW)
        self.assertIn('required: true', WORKFLOW)
        self.assertIn('TRIGGER: ${{ github.event_name }}', WORKFLOW)
        self.assertIn('MANUAL_DATE: ${{ inputs.issue_date }}', WORKFLOW)
        self.assertIn('--issue-date "$MANUAL_DATE" >> "$GITHUB_ENV"', WORKFLOW)
        # The original strict run.py path and success gating are unchanged.
        self.assertIn('python3 scripts/pipeline/run.py --date "$ISSUE_DATE" --llm --skip-collect', WORKFLOW)
        publish = WORKFLOW.split('      - name: Publish issue to main', 1)[1].split('        run: |',1)[0]
        self.assertIn("if: env.SKIP_PUBLISH != 'true'", publish)
        self.assertNotIn('always()', publish)
        self.assertIn('if: (failure() || cancelled())', WORKFLOW)

    def test_initial_guard_keeps_existing_issue_and_mismatch_skip(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            issues = root / "content" / "issues"
            issues.mkdir(parents=True)
            (issues / "2026-12-10.json").write_text("existing", encoding="utf-8")
            env_file = root / "env"
            env = {**os.environ, "ISSUE_DATE": "2026-12-10",
                   "BEFORE_PRIMARY": "false", "GITHUB_ENV": str(env_file)}
            env.pop("SKIP_PUBLISH", None)
            subprocess.run(["bash", "-e", "-c", script_for(
                "Guard the scheduled slot and preserve existing editions")],
                env=env, cwd=root, check=True, capture_output=True)
            self.assertEqual(env_file.read_text(), "SKIP_PUBLISH=true\n")
            self.assertEqual((issues / "2026-12-10.json").read_text(), "existing")
            env_file.unlink()
            env["SKIP_PUBLISH"] = "true"
            result = subprocess.run(["bash", "-e", "-c", script_for(
                "Guard the scheduled slot and preserve existing editions")],
                env=env, cwd=root, check=True, capture_output=True, text=True)
            self.assertIn("Pinned manual date", result.stdout)
            self.assertFalse(env_file.exists())  # skip already pinned by resolver

    def mock_publish(self, trigger, *, fail_check=0, remote_existing=False):
        """Actual publish shell with harmless fake command shims, no remote Git."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            issues = root / "content" / "issues"
            issues.mkdir(parents=True)
            (issues / "2026-12-10.json").write_text("candidate", encoding="utf-8")
            fake_bin = root / "bin"
            fake_bin.mkdir()
            shims = {
                "python3": """#!/bin/bash
set -eu
echo "date-check" >> "$CALLS"
n=$(grep -c '^date-check$' "$CALLS")
[ "$n" != "$FAIL_CHECK" ]
""",
                "git": """#!/bin/bash
set -eu
echo "git $*" >> "$CALLS"
if [ "$1" = cat-file ]; then [ "$REMOTE_EXISTING" = yes ]; else exit 0; fi
""",
            }
            for name, body in shims.items():
                path = fake_bin / name
                path.write_text(body)
                path.chmod(stat.S_IRWXU)
            calls = root / "calls"
            env = {**os.environ, "PATH": str(fake_bin) + ":" + os.environ["PATH"],
                   "TRIGGER": trigger, "ISSUE_DATE": "2026-12-10", "CALLS": str(calls),
                   "FAIL_CHECK": str(fail_check),
                   "REMOTE_EXISTING": "yes" if remote_existing else "no"}
            result = subprocess.run(["bash", "-e", "-c", script_for("Publish issue to main")],
                                    env=env, cwd=root, check=True, capture_output=True, text=True)
            return calls.read_text().splitlines(), result.stdout

    def test_queued_manual_mismatch_stops_before_git(self):
        calls, out = self.mock_publish("workflow_dispatch", fail_check=1)
        self.assertEqual(calls, ["date-check"])
        self.assertIn("refused publication", out)

    def test_manual_midnight_during_rebase_prevents_push(self):
        calls, out = self.mock_publish("workflow_dispatch", fail_check=2)
        self.assertEqual(calls.count("date-check"), 2)
        self.assertIn("git rebase FETCH_HEAD", calls)
        self.assertFalse(any(x.startswith("git push") for x in calls))
        self.assertIn("keeping main unchanged", out)

    def test_remote_existing_edition_preserved_for_racing_runs(self):
        calls, out = self.mock_publish("workflow_dispatch", remote_existing=True)
        self.assertIn("git fetch origin main", calls)
        self.assertFalse(any(x.startswith(("git add", "git commit", "git push")) for x in calls))
        self.assertIn("keeping published copy", out)

    def test_manual_current_and_scheduled_publish_paths(self):
        calls, _ = self.mock_publish("workflow_dispatch")
        self.assertEqual(calls[-2:], ["date-check", "git push origin HEAD:main"])
        calls, _ = self.mock_publish("schedule", fail_check=1)
        self.assertNotIn("date-check", calls)
        self.assertEqual(calls[-1], "git push origin HEAD:main")


if __name__ == "__main__":
    unittest.main()
