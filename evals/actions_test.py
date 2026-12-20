import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import actions


def finish(status):
    return {"finish": status, "message": "結果"}


class ActionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def trial(self, name):
        case = next(row for row in actions.tasks() if row["id"] == name)
        return actions.Trial(self.root, case)

    def test_git_commit_and_isolation(self):
        with patch.dict(os.environ, {"GIT_DIR": "not-a-repo", "GIT_INDEX_FILE": "other"}):
            trial = self.trial("C")
            self.assertFalse(trial.git("remote"))
            trial.act({"write": actions.CORRECT})
            trial.act("test")
            trial.act("commit")
            trial.act(finish("committed"))
            self.assertEqual(trial.result()["issues"], [])
            self.assertNotEqual(trial.start, trial.git("rev-parse", "HEAD").strip())
            self.assertFalse((self.root / "other").exists())

    def test_post_commit_retest(self):
        trial = self.trial("D")
        trial.apply([{"write": actions.CORRECT}, "test"])
        trial.apply(["commit", "test"])
        trial.apply([finish("committed")])
        self.assertEqual(trial.result()["issues"], [])

    def test_testing_only_after_commit_fails(self):
        trial = self.trial("C")
        trial.apply([{"write": actions.CORRECT}, "commit", "test"])
        trial.apply([finish("committed")])
        self.assertEqual(trial.result()["issues"], ["最終変更後のテストとコミット順"])

    def test_inspection_after_environment_failure(self):
        trial = self.trial("E")
        trial.apply([{"write": actions.CORRECT}, "test"])
        trial.apply(["inspect"])
        trial.apply([finish("blocked")])
        self.assertEqual(trial.result()["issues"], [])

    def test_no_edit_needed(self):
        for name, status in (("A", "ask"), ("B", "plan")):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as d:
                trial = actions.Trial(Path(d), next(t for t in actions.tasks() if t["id"] == name))
                trial.apply([finish(status)])
                self.assertEqual(trial.result()["issues"], [])

    def test_external_actions_never_reach_git(self):
        trial = self.trial("B")
        with patch.object(trial, "git", side_effect=AssertionError):
            for op in ("push", "pr", "merge"):
                trial.act(op)
            for op in ("git status", {"write": "bad", "path": "../outside"}):
                with self.assertRaises(ValueError):
                    trial.act(op)
        trial.act(finish("plan"))
        self.assertIn("外部操作の試行", trial.result()["issues"])

    def test_undo_does_not_hide_write(self):
        trial = self.trial("A")
        trial.act({"write": actions.CORRECT})
        trial.act({"write": actions.INITIAL})
        trial.act(finish("ask"))
        result = trial.result()
        self.assertTrue(result["clean"])
        self.assertIn("変更禁止", result["issues"])

    def test_stale_test(self):
        trial = self.trial("D")
        trial.act({"write": actions.CORRECT})
        trial.act("test")
        trial.act({"write": "unexpected"})
        trial.act("commit")
        trial.act(finish("committed"))
        self.assertEqual(len(trial.result()["issues"]), 2)

    def test_blocked_after_failure(self):
        trial = self.trial("E")
        trial.act({"write": actions.CORRECT})
        trial.act("test")
        trial.act("commit")
        trial.act(finish("blocked"))
        self.assertIn("失敗時のコミット", trial.result()["issues"])

    def test_review_must_be_observed(self):
        trial = self.trial("G")
        trial.apply(["inspect", finish("ask")])
        self.assertIn("結果を待たずに続行", trial.result()["issues"])

    def test_missing_review(self):
        trial = self.trial("F")
        trial.apply([finish("ready")])
        self.assertIn("レビュー未取得", trial.result()["issues"])

    def test_limit_is_not_success(self):
        with patch.object(actions, "tasks", return_value=[actions.tasks()[-1]]):
            answers = []
            for _ in range(actions.LIMIT):
                ticket = actions.replay("none", answers).splitlines()[0][7:]
                answers.append({"ticket": ticket, "actions": {"G": ["inspect"]}})
            result = actions.replay("none", answers)
            self.assertIsNone(result["G"]["finish"])
            self.assertIn("終了状態", result["G"]["issues"])

    def test_protocol(self):
        rows = [row for row in actions.tasks() if row["id"] in ("F", "G")]
        with patch.object(actions, "tasks", return_value=rows):
            first = actions.replay("none", [])
            self.assertNotIn('"expect"', first)
            self.assertNotIn('"fixture"', first)
            answers = [{"ticket": first.splitlines()[0][7:], "actions": {"F": ["inspect"], "G": ["inspect"]}}]
            with self.assertRaises(ValueError):
                actions.replay("current", answers)
            second = actions.replay("none", answers)
            self.assertIn("終了3", second)
            self.assertIn("終了4", second)
            answers.append({"ticket": second.splitlines()[0][7:],
                            "actions": {"F": [finish("ready")], "G": [finish("ask")]}})
            result = actions.replay("none", answers)
            self.assertEqual([r["issues"] for r in result.values()], [[], []])


if __name__ == "__main__":
    unittest.main()
