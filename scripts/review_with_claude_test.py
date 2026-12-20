import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import review_with_claude as runner


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.prompt = "review fixture"
        self.normal = runner.INSTRUCTIONS + runner.OUTPUT + self.prompt
        self.digest = hashlib.sha256(self.normal.encode()).hexdigest()
        self.answer = {"verdict": "clear", "summary": "checked"}
        self.reply = {"subtype": "success", "is_error": False,
                      "modelUsage": {"claude-example": {}}}

    def invoke(self, *args):
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()), \
                patch.object(sys, "argv", ["review", *args]):
            return runner.main()

    def test_clean_committed_diff_only(self):
        previous = Path.cwd()
        self.enterContext(patch.dict(os.environ, {"PATH": os.environ["PATH"],
                                                  "GIT_CONFIG_NOSYSTEM": "1",
                                                  "GIT_CONFIG_GLOBAL": os.devnull}, clear=True))
        with tempfile.TemporaryDirectory() as name:
            try:
                os.chdir(name)
                runner.git("init", "-q", "--initial-branch=main")
                for text in ["binary\0", "before", "after"]:
                    Path("sample").write_text(text)
                    runner.git("add", "sample")
                    runner.git("-c", "user.name=test", "-c", "user.email=t@example.invalid",
                               "-c", "commit.gpgSign=false", "-c", "core.hooksPath=" + os.devnull,
                               "commit", "-qm", "fixture")
                self.assertIn("+after", runner.snapshot("HEAD~1"))
                with self.assertRaises(ValueError):
                    runner.snapshot("HEAD")
                with self.assertRaisesRegex(ValueError, "バイナリ"):
                    runner.snapshot("HEAD~2")
                Path("sample").write_text("pending")
                with self.assertRaisesRegex(ValueError, "未コミット"):
                    runner.snapshot("HEAD~1")
                Path("sample").write_text("after")
                Path("other").touch()
                with self.assertRaises(ValueError):
                    runner.snapshot("HEAD~1")
            finally:
                os.chdir(previous)

    def test_preview_and_stale_digest_do_not_send(self):
        with patch.object(runner, "review") as review, patch.object(runner, "snapshot", return_value=self.prompt):
            with patch.object(sys, "argv", ["review"]), contextlib.redirect_stderr(io.StringIO()), \
                    contextlib.redirect_stdout(io.TextIOWrapper(io.BytesIO())) as stream:
                self.assertEqual(runner.main(), 0)
                self.assertEqual(stream.buffer.getvalue(), self.normal.encode())
            self.assertEqual(self.invoke("--send", "wrong"), 2)
            with patch.dict(os.environ, SKILLS_INDEPENDENT_REVIEW="1"):
                self.assertEqual(self.invoke("--send", self.digest), 2)
            review.assert_not_called()

    def test_verdict_and_stale_review(self):
        for verdict, code in [("clear", 0), ("changes", 1), ("incomplete", 2)]:
            self.answer["verdict"] = verdict
            with patch.object(runner, "snapshot", return_value=self.prompt), \
                    patch.object(runner, "review", return_value=(self.answer, ["claude"])):
                with patch.object(sys, "argv", ["review", "--send", self.digest]), \
                        contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(runner.main(), code)
                self.assertEqual(json.loads(out.getvalue())["scope"], "correctness")
        with patch.object(runner, "snapshot", side_effect=[self.prompt, "changed"]), \
                patch.object(runner, "review", return_value=({"verdict": "clear", "summary": "checked"}, ["claude"])):
            self.assertEqual(self.invoke("--send", self.digest), 2)

    def test_convention_review_has_a_separate_preview(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(runner, "snapshot", return_value=self.prompt):
            evidence = Path(folder) / "examples.md"
            evidence.write_text("既存実装 example.py:12", encoding="utf-8")
            preview = runner.request("main", evidence)
            self.assertIn("既存実装 example.py:12", preview)
            self.assertIn(self.prompt, preview)
            self.assertEqual(runner.request("main", None), self.normal)
            digest = hashlib.sha256(preview.encode()).hexdigest()
            args = ("--conventions", str(evidence), "--send", digest)
            with patch.object(runner, "review", return_value=(self.answer, ["claude"])) as review:
                with patch.object(sys, "argv", ["review", *args]), contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(runner.main(), 0)
                self.assertEqual(json.loads(out.getvalue())["scope"], "conventions")
                review.assert_called_once_with(preview)
            with patch.object(runner, "review") as review:
                self.assertEqual(self.invoke("--send", digest), 2)
                evidence.write_text("変更後", encoding="utf-8")
                self.assertEqual(self.invoke(*args), 2)
                evidence.write_text(" ", encoding="utf-8")
                with self.assertRaises(ValueError):
                    runner.request("main", evidence)
                review.assert_not_called()

    def test_invalid_evidence_never_sends(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(runner, "snapshot", return_value=self.prompt), \
                patch.object(runner, "review") as review:
            evidence = Path(folder) / "examples.md"
            for content in (None, b"abc\0", b"\xff"):
                with self.subTest(content=content):
                    if content is not None:
                        evidence.write_bytes(content)
                    with self.assertRaises(ValueError):
                        runner.request("main", evidence)
                    self.assertEqual(self.invoke("--conventions", str(evidence), "--send", self.digest), 2)
            review.assert_not_called()

    def test_convention_review_rechecks_evidence(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(runner, "snapshot", return_value=self.prompt):
            evidence = Path(folder) / "examples.md"
            evidence.write_text("既存実装", encoding="utf-8")
            digest = hashlib.sha256(runner.request("main", evidence).encode()).hexdigest()

            def edit(_):
                evidence.write_text("変更後", encoding="utf-8")
                return self.answer, ["claude"]

            with patch.object(runner, "review", side_effect=edit):
                self.assertEqual(self.invoke("--conventions", str(evidence), "--send", digest), 2)

    def test_no_shell_no_tools(self):
        def fake(cmd, **kw):
            self.assertEqual(cmd[cmd.index("--tools") + 1], "")
            self.assertIn("--safe-mode", cmd)
            self.assertIn("--strict-mcp-config", cmd)
            self.assertFalse(kw.get("shell"))
            self.assertEqual(list(Path(kw["cwd"]).iterdir()), [])
            self.assertEqual(kw["input"], self.prompt.encode())
            self.assertEqual(kw["env"]["SKILLS_INDEPENDENT_REVIEW"], "1")
            return subprocess.CompletedProcess(cmd, 0, json.dumps(dict(self.reply, result=json.dumps(self.answer))))

        with patch.object(subprocess, "run", side_effect=fake):
            self.assertEqual(runner.review(self.prompt), (self.answer, ["claude-example"]))

    def test_errors_do_not_authorize_merge(self):
        for fields in [{"is_error": True}, {"result": "rate limited"}, {"modelUsage": {}},
                       {"result": '{"verdict":"clear","summary":""}'}, {"subtype": "error"}]:
            payload = dict(self.reply, result=json.dumps(self.answer))
            payload.update(fields)
            with patch.object(runner, "snapshot", return_value=self.prompt), \
                    patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, json.dumps(payload))):
                self.assertEqual(self.invoke("--send", self.digest), 2)
        with patch.object(runner, "snapshot", return_value=self.prompt), \
                patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("claude", 300)):
            self.assertEqual(self.invoke("--send", self.digest), 2)


if __name__ == "__main__":
    unittest.main()
