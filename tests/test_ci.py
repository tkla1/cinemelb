"""Regression tests for CI helpers and workflow contracts."""

from __future__ import annotations

import os
import re
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class CiHelperTests(unittest.TestCase):
    def test_iso_timestamps_are_utc_z(self):
        from scripts.refresh_status import _iso, _parse_dt
        stamp = _iso(datetime(2026, 12, 26, 18, 30, 5, tzinfo=timezone.utc))
        self.assertEqual(stamp, "2026-12-26T18:30:05Z")
        self.assertEqual(_iso(datetime(2026, 1, 2, 3, 4, 5)), "2026-01-02T03:04:05Z")
        parsed = _parse_dt(stamp)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed.tzinfo, timezone.utc)

    def test_security_gate_publishes_github_output(self):
        from scripts.security_gate import _github_output
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "output.txt"
            old = os.environ.get("GITHUB_OUTPUT")
            os.environ["GITHUB_OUTPUT"] = str(target)
            try:
                _github_output("pass", Path("security.json"))
                _github_output("fail")
            finally:
                if old is None:
                    os.environ.pop("GITHUB_OUTPUT", None)
                else:
                    os.environ["GITHUB_OUTPUT"] = old
            text = target.read_text(encoding="utf-8")
            self.assertIn("result=pass\n", text)
            self.assertIn("report=security.json\n", text)
            self.assertIn("result=fail\n", text)

    def test_no_cross_job_output_or_run_tag_in_refresh_workflow(self):
        text = (ROOT / ".github" / "workflows" / "refresh.yml").read_text(encoding="utf-8")
        self.assertNotIn("CINEMELB_RUN_TAG", text)
        self.assertNotIn("steps.", text)
        self.assertIn("uv run python -m cinemelb availability", text)
        self.assertRegex(text, r"grep -Eq .*4\\\.166\\\.0")

    def test_availability_workflow_is_hourly_and_scoped(self):
        text = (ROOT / ".github" / "workflows" / "availability.yml").read_text(encoding="utf-8")
        self.assertRegex(text, r'cron: "0 11-23 \* \* \*"')
        self.assertIn('timezone: "Australia/Melbourne"', text)
        self.assertIn("group: refresh", text)
        self.assertIn("python -m cinemelb availability", text)
        self.assertIn("scripts/check_noop.py", text)
        self.assertNotIn("cinemelb refresh", text)
        self.assertNotIn("refresh-status.json", text.replace("never writes refresh-status", ""))


if __name__ == "__main__":
    unittest.main()
