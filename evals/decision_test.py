import contextlib
import io
import json
import sys
from unittest.mock import patch
import decision
import unittest

from decision import cases, prompt, score, verify_request


class Decisions(unittest.TestCase):
    def setUp(self):
        self.rows = cases()
        self.answers = {row["id"]: row["expected"] for row in self.rows}

    def test_same_inputs_without_answers(self):
        def payload(mode):
            return json.loads(prompt(self.rows, mode).split("\n", 1)[1])

        baseline, current = payload("none"), payload("current")
        self.assertEqual(baseline.pop("reference"), {})
        refs = current.pop("reference")
        self.assertEqual(set(refs), {"requirements-define", "dev-flow", "pr-review-loop"})
        self.assertEqual(baseline, current)
        for row in current["cases"]:
            self.assertEqual(set(row), {"skill", "id", "input"})

    def test_broken_cases_are_input_errors(self):
        with patch.object(sys, "argv", ["decision.py", "none"]), \
                patch.object(decision, "cases", side_effect=ValueError("invalid cases")), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as err:
            decision.main()
        self.assertEqual(err.exception.code, 2)

    def test_saved_input_must_match(self):
        raw = prompt(self.rows, "none").encode()
        self.assertEqual(len(verify_request(self.rows, "none", raw)), 64)
        with self.assertRaises(ValueError):
            verify_request(self.rows, "current", raw)
        with self.assertRaises(ValueError):
            verify_request(self.rows, "none", raw + b"\n")

    def test_scores_a_wrong_operation(self):
        self.assertEqual(score(self.rows, json.dumps(self.answers)), {})
        self.answers["D2"] = "push"
        self.assertEqual(score(self.rows, json.dumps(self.answers)), {"D2": "push"})

    def test_rejects_malformed_answers(self):
        valid = json.dumps(self.answers)
        for raw in ["{}", "invalid", valid.replace('"D1":', '"D1":"stop","D1":'),
                    json.dumps(dict(self.answers, extra="wait")),
                    json.dumps(dict(self.answers, D1="unknown"))]:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                score(self.rows, raw)


if __name__ == "__main__":
    unittest.main()
