#!/usr/bin/env python3
"""orca_cli_test.py — orca_cli.py が Orca CLI の JSON を取り違えずに読むことを確かめる。

`python3 orca_cli_test.py` で走る（Windows では python）。標準ライブラリだけを使い、CI には載せていない。
testdata/ の JSON は、Orca 1.4.304 の実際の出力の形をもとに、ID と本文を架空の値に替えたものである。
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import orca_cli  # noqa: E402

DATA = Path(__file__).resolve().parent / "testdata"


def load(name: str) -> dict:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def read_doc(*assistant_texts: str) -> dict:
    entries = [{"kind": "message", "role": "assistant", "text": t} for t in assistant_texts]
    return {"ok": True, "result": {"entries": entries, "state": "done"}}


class FakeCli:
    """決まった文字列を標準出力へ出して終わる、偽の Orca CLI を一時フォルダに作る。"""

    def __init__(self, output: str, code: int = 0) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        out = Path(self.tmp.name) / "out.txt"
        out.write_text(output, encoding="utf-8")
        script = Path(self.tmp.name) / "fake_orca.py"
        script.write_text(
            "import sys\n"
            f"sys.stdout.buffer.write(open({str(out)!r}, 'rb').read())\n"
            f"sys.exit({code})\n",
            encoding="utf-8",
        )
        self.argv = [sys.executable, str(script)]

    def close(self) -> None:
        self.tmp.cleanup()


class ParseTest(unittest.TestCase):
    def test_parse_launch_chat(self) -> None:
        got = orca_cli.parse_launch(load("launch_chat.json"))
        self.assertEqual(got.kind, "structured")
        self.assertEqual(got.session_id, "11111111-1111-4111-8111-111111111111")
        self.assertEqual(got.operation_id, "1797160957577-00000000000000000000000000000001")

    def test_parse_launch_terminal(self) -> None:
        got = orca_cli.parse_launch(load("launch_terminal.json"))
        self.assertEqual(got.kind, "terminal")
        self.assertIsNone(got.session_id)

    def test_parse_send(self) -> None:
        self.assertEqual(orca_cli.parse_send(load("send.json")), "33333333-3333-4333-8333-333333333333")

    def test_parse_wait_success(self) -> None:
        self.assertEqual(orca_cli.parse_wait(load("wait_success.json")), orca_cli.Wait("done", "own", "success"))

    def test_parse_wait_shared(self) -> None:
        self.assertEqual(orca_cli.parse_wait(load("wait_shared.json")).turn, "shared")

    def test_parse_wait_refused_has_no_turn(self) -> None:
        self.assertEqual(orca_cli.parse_wait(load("wait_refused.json")), orca_cli.Wait("refused", None, None))

    def test_wait_ids(self) -> None:
        self.assertEqual(orca_cli.wait_ids(load("wait_success.json")),
                         ("33333333-3333-4333-8333-333333333333", "11111111-1111-4111-8111-111111111111"))
        self.assertEqual(orca_cli.wait_ids({"ok": True, "result": {"status": "done"}}), (None, None))

    def test_send_session(self) -> None:
        self.assertEqual(orca_cli.send_session(load("send.json")), "11111111-1111-4111-8111-111111111111")
        self.assertIsNone(orca_cli.send_session({"ok": True, "result": {"receipt": {"requestId": "r"}}}))

    def test_parse_send_without_request_id_raises(self) -> None:
        with self.assertRaises(orca_cli.OrcaError):
            orca_cli.parse_send({"ok": True, "result": {"status": "accepted"}})

    def test_find_reply_takes_marked_message(self) -> None:
        self.assertEqual(orca_cli.find_reply(load("read_with_marker.json"), "SO-abc123"), "# 結果\n\n本文です。")

    def test_find_reply_ignores_previous_reply(self) -> None:
        self.assertIsNone(orca_cli.find_reply(load("read_previous_only.json"), "SO-abc123"))

    def test_marker_only_counts_on_last_line(self) -> None:
        doc = read_doc("本文に SO-abc123 と書いてあるだけ\n最後の行")
        self.assertIsNone(orca_cli.find_reply(doc, "SO-abc123"))

    def test_marker_must_match_whole_line(self) -> None:
        doc = read_doc("本文\nSO-abc1234")
        self.assertIsNone(orca_cli.find_reply(doc, "SO-abc123"))

    def test_resolve_cli_needs_env(self) -> None:
        self.assertIsNone(orca_cli.resolve_cli({}))
        self.assertIsNone(orca_cli.resolve_cli({"ORCA_CLI_COMMAND": ""}))
        self.assertEqual(orca_cli.resolve_cli({"ORCA_CLI_COMMAND": "C:/x/orca.exe"}), "C:/x/orca.exe")

    def test_has_codex(self) -> None:
        self.assertTrue(orca_cli.has_codex(load("installed.json")))
        self.assertFalse(orca_cli.has_codex({"ok": True, "result": {"agents": [{"id": "claude"}]}}))

    def test_codex_chat_path(self) -> None:
        doc = load("agent_list.json")
        self.assertEqual(orca_cli.codex_chat_path(doc, "44444444-4444-4444-8444-444444444444"), "C:/work/app")
        self.assertEqual(orca_cli.codex_chat_path(doc, "orca_session_id:44444444-4444-4444-8444-444444444444"), "C:/work/app")
        self.assertIsNone(orca_cli.codex_chat_path(doc, "55555555-5555-4555-8555-555555555555"))  # Claude
        self.assertIsNone(orca_cli.codex_chat_path(doc, "66666666-6666-4666-8666-666666666666"))  # ターミナル
        self.assertIsNone(orca_cli.codex_chat_path(doc, "no-such-id"))

    def test_codex_chat_path_without_worktree_raises(self) -> None:
        doc = {"ok": True, "result": {"agents": [{"orcaSessionId": "s", "kind": "chat", "agent": "codex"}]}}
        with self.assertRaises(orca_cli.OrcaError):
            orca_cli.codex_chat_path(doc, "s")

    def test_parse_worktree(self) -> None:
        self.assertEqual(orca_cli.parse_worktree(load("worktree_create.json")), "C:/orca/workspaces/app/so-0123abcd")
        with self.assertRaises(orca_cli.OrcaError):
            orca_cli.parse_worktree({"ok": True, "result": {"worktree": {}}})

    def test_transcript(self) -> None:
        doc = {"ok": True, "result": {"entries": [
            {"kind": "message", "role": "user", "text": "依頼です"},
            {"kind": "tool", "name": "shell", "state": "completed", "shortened": True},
            {"kind": "tool", "name": "shell", "state": "failed"},
            {"kind": "message", "role": "assistant", "text": "返事です"},
        ]}}
        self.assertEqual(orca_cli.transcript(doc), (
            "## user\n\n依頼です\n\n"
            "- ツール shell（completed）\n- ツール shell（failed）\n\n"
            "## assistant\n\n返事です\n"
        ))


class RunJsonTest(unittest.TestCase):
    def run_fake(self, output: str, code: int = 0) -> dict:
        fake = FakeCli(output, code)
        try:
            return orca_cli.run_json(fake.argv, ["agent", "list"])
        finally:
            fake.close()

    def test_run_json_returns_doc(self) -> None:
        self.assertTrue(self.run_fake((DATA / "installed.json").read_text(encoding="utf-8"))["ok"])

    def test_run_json_keeps_ok_doc_on_nonzero_exit(self) -> None:
        # agent wait は timed_out で終了コード 2 を返すが、JSON は ok: true である
        fake = FakeCli((DATA / "wait_timed_out.json").read_text(encoding="utf-8"), code=2)
        try:
            doc = orca_cli.run_json(fake.argv, ["agent", "wait", "r-1", "--timeout", "1"])
        finally:
            fake.close()
        self.assertEqual(doc["result"]["status"], "timed_out")

    def test_run_json_non_json_is_unexpected(self) -> None:
        with self.assertRaises(orca_cli.OrcaError):
            self.run_fake("not json")

    def test_run_json_ok_false(self) -> None:
        with self.assertRaises(orca_cli.OrcaError) as ctx:
            self.run_fake((DATA / "error.json").read_text(encoding="utf-8"), code=1)
        self.assertIn("invalid_argument", str(ctx.exception))

    def test_run_json_rejects_nonzero_exit_outside_wait(self) -> None:
        # ok: true でも、agent wait の timed_out（終了 2）以外の 0 でない終了は失敗とみなす
        fake = FakeCli((DATA / "installed.json").read_text(encoding="utf-8"), code=1)
        try:
            with self.assertRaises(orca_cli.OrcaError):
                orca_cli.run_json(fake.argv, ["agent", "installed"])
        finally:
            fake.close()

    def test_run_json_invalid_utf8_is_error(self) -> None:
        fake = FakeCli("", 0)
        try:
            Path(fake.tmp.name, "out.txt").write_bytes(b'{"ok": true, "result": {"x": "' + b"\xff" + b'"}}')
            with self.assertRaises(orca_cli.OrcaError):
                orca_cli.run_json(fake.argv, ["agent", "list"])
        finally:
            fake.close()

    def test_error_keeps_doc(self) -> None:
        with self.assertRaises(orca_cli.OrcaError) as ctx:
            self.run_fake((DATA / "error.json").read_text(encoding="utf-8"), code=1)
        self.assertEqual(ctx.exception.code, "invalid_argument")
        self.assertEqual(ctx.exception.doc["error"]["code"], "invalid_argument")

    def test_run_json_timeout(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        try:
            script = Path(tmp.name) / "slow.py"
            script.write_text("import time\ntime.sleep(5)\n", encoding="utf-8")
            with self.assertRaises(orca_cli.OrcaTimeout):
                orca_cli.run_json([sys.executable, str(script)], ["agent", "wait"], timeout=0.5)
        finally:
            tmp.cleanup()

    def test_retry_id_found_in_error(self) -> None:
        err = orca_cli.OrcaError("lost", doc={"ok": False, "error": {"code": "x", "data": {"requestId": "r-1"}}})
        self.assertEqual(orca_cli.retry_id(err, "requestId"), "r-1")
        self.assertIsNone(orca_cli.retry_id(orca_cli.OrcaError("lost"), "requestId"))

    def test_find_reply_empty_body_is_empty_string(self) -> None:
        self.assertEqual(orca_cli.find_reply(read_doc("\nSO-abc123"), "SO-abc123"), "")

    def test_run_json_missing_cli(self) -> None:
        with self.assertRaises(orca_cli.OrcaError):
            orca_cli.run_json(["Z:/no/such/orca.exe"], ["agent", "list"])


if __name__ == "__main__":
    unittest.main()
