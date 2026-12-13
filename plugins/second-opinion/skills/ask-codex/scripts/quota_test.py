#!/usr/bin/env python3
"""quota_test.py — quota.py が Codex の残量を 3 つの状態に正しく分けることを確かめる。

`python3 quota_test.py` で走る（Windows では python）。標準ライブラリだけを使い、CI には載せていない。
"""
import json
import sys
import unittest
from datetime import timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import quota  # noqa: E402

DATA = Path(__file__).resolve().parent / "testdata"
JST = timezone(timedelta(hours=9))


def codex(session=0, weekly=0, status="ok", error=None) -> dict:
    return {
        "session": {"usedPercent": session, "resetsAt": 1797173612000, "windowMinutes": 300},
        "weekly": {"usedPercent": weekly, "resetsAt": 1797760412000, "windowMinutes": 10080},
        "status": status,
        "error": error,
    }


class JudgeTest(unittest.TestCase):
    def test_below_limit_is_usable(self) -> None:
        self.assertEqual(quota.judge(codex(79, 0), 80)[0], quota.USABLE)

    def test_at_limit_is_exhausted(self) -> None:
        self.assertEqual(quota.judge(codex(80, 0), 80)[0], quota.EXHAUSTED)

    def test_weekly_over_limit_is_exhausted(self) -> None:
        self.assertEqual(quota.judge(codex(0, 81), 80)[0], quota.EXHAUSTED)

    def test_missing_window_is_unknown(self) -> None:
        c = codex()
        del c["weekly"]
        self.assertEqual(quota.judge(c, 80)[0], quota.UNKNOWN)

    def test_non_number_percent_is_unknown(self) -> None:
        c = codex()
        c["session"]["usedPercent"] = None
        self.assertEqual(quota.judge(c, 80)[0], quota.UNKNOWN)

    def test_status_not_ok_is_unknown(self) -> None:
        self.assertEqual(quota.judge(codex(status="error"), 80)[0], quota.UNKNOWN)

    def test_error_is_unknown(self) -> None:
        self.assertEqual(quota.judge(codex(error="boom"), 80)[0], quota.UNKNOWN)

    def test_none_is_unknown(self) -> None:
        self.assertEqual(quota.judge(None, 80)[0], quota.UNKNOWN)

    def test_reason_names_the_window(self) -> None:
        self.assertIn("週", quota.judge(codex(0, 90), 80)[1])

    def test_exhausted_wins_over_missing_window(self) -> None:
        c = codex(0, 95)
        del c["session"]
        self.assertEqual(quota.judge(c, 80)[0], quota.EXHAUSTED)

    def test_negative_percent_is_unknown(self) -> None:
        self.assertEqual(quota.judge(codex(-1, 0), 80)[0], quota.UNKNOWN)

    def test_max_percent_env(self) -> None:
        self.assertEqual(quota.max_percent({}), 80)
        self.assertEqual(quota.max_percent({"SECOND_OPINION_CODEX_MAX_PERCENT": "60"}), 60)
        self.assertEqual(quota.max_percent({"SECOND_OPINION_CODEX_MAX_PERCENT": "abc"}), 80)


class FormatTest(unittest.TestCase):
    def rate_limits(self) -> dict:
        return json.loads((DATA / "account_list.json").read_text(encoding="utf-8"))["result"]["rateLimits"]

    def test_format_lines_in_jst(self) -> None:
        lines = quota.format_lines(self.rate_limits(), 80, tz=JST)
        self.assertIn("CODEX_STATE=usable", lines)
        self.assertIn("CODEX_SESSION_USED=3", lines)
        self.assertIn("CODEX_SESSION_RESETS=2026-12-13 23:53", lines)
        self.assertIn("CLAUDE_WEEKLY_USED=32", lines)

    def test_format_lines_missing_values(self) -> None:
        lines = quota.format_lines({}, 80, tz=JST)
        self.assertIn("CODEX_STATE=unknown", lines)
        self.assertIn("CODEX_SESSION_USED=-", lines)
        self.assertIn("CLAUDE_SESSION_RESETS=-", lines)

    def test_bad_resets_at_prints_dash(self) -> None:
        rl = self.rate_limits()
        rl["codex"]["session"]["resetsAt"] = 10 ** 20
        self.assertIn("CODEX_SESSION_RESETS=-", quota.format_lines(rl, 80, tz=JST))

    def test_values_have_no_newline(self) -> None:
        rl = self.rate_limits()
        rl["codex"]["error"] = "line1\nline2"
        for line in quota.format_lines(rl, 80, tz=JST):
            self.assertNotIn("\n", line)


if __name__ == "__main__":
    unittest.main()
