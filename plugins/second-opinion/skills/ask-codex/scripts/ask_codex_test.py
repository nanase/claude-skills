#!/usr/bin/env python3
"""ask_codex_test.py — ask_codex.py の quota・ask・collect が、Orca の応答ごとに正しく終わることを確かめる。

`python3 ask_codex_test.py` で走る（Windows では python）。標準ライブラリと git を使い、CI には載せていない。
Orca CLI は偽物に差し替え、testdata/ の応答を返す。作業ツリーは一時フォルダの git リポジトリを使う。
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ask_codex  # noqa: E402
import orca_cli  # noqa: E402

DATA = Path(__file__).resolve().parent / "testdata"
SESSION = "11111111-1111-4111-8111-111111111111"


def load(name: str) -> dict:
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def account(session: int = 3, weekly: int = 1, status: str = "ok") -> dict:
    doc = load("account_list.json")
    codex = doc["result"]["rateLimits"]["codex"]
    codex["session"]["usedPercent"] = session
    codex["weekly"]["usedPercent"] = weekly
    codex["status"] = status
    return doc


def reply_doc(text: str) -> dict:
    return {"ok": True, "result": {"entries": [{"kind": "message", "role": "assistant", "text": text}], "state": "done"}}


class FakeOrca:
    """引数の頭 2 語ごとに、用意した応答を順に返す。応答が関数なら、引数を渡して呼ぶ。"""

    def __init__(self, **responses) -> None:
        self.responses = {k.replace("_", " "): list(v) for k, v in responses.items()}
        self.calls: list[list[str]] = []
        self.marker: str | None = None
        self.timeouts: list[float | None] = []
        self.child: Path | None = None

    def __call__(self, args: list[str], timeout: float | None = None) -> dict:
        self.calls.append(list(args))
        self.timeouts.append(timeout)
        key = " ".join(args[:2])
        if key == "agent send":
            text = next(a for a in args if "次の目印だけを書く: " in a)
            self.marker = text.split("次の目印だけを書く: ")[1].split()[0]
        queue = self.responses.get(key)
        if not queue:
            raise AssertionError(f"想定していない呼び出し: {args}")
        item = queue[0] if len(queue) == 1 else queue.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item(args, self) if callable(item) else item

    def called(self, key: str) -> list[list[str]]:
        return [c for c in self.calls if " ".join(c[:2]) == key]


def marked_reply(args: list[str], fake: FakeOrca) -> dict:
    return reply_doc(f"# 結果\n\n本文です。\n\n{fake.marker}")


def with_ids(name: str, session: str, request: str) -> dict:
    doc = load(name)
    text = json.dumps(doc).replace("11111111-1111-4111-8111-111111111111", session)
    return json.loads(text.replace("33333333-3333-4333-8333-333333333333", request))


def wait_doc(**result) -> dict:
    return {"ok": True, "result": {"requestId": "33333333-3333-4333-8333-333333333333",
                                   "orcaSessionId": SESSION, **result}}


def child_created(args: list[str], fake: FakeOrca) -> dict:
    return {"ok": True, "result": {"worktree": {"path": str(fake.child)}}}


def list_in(path_of) -> callable:
    """4444 の Codex のチャットが、path_of(fake) の作業ツリーにある一覧を返す。"""

    def make(args: list[str], fake: FakeOrca) -> dict:
        doc = load("agent_list.json")
        for a in doc["result"]["agents"]:
            a["worktreeId"] = f"repo-0000::{path_of(fake)}"
        return doc

    return make


OTHER = "44444444-4444-4444-8444-444444444444"
OTHER_REQUEST = "77777777-7777-4777-8777-777777777777"


def happy(**override) -> FakeOrca:
    responses = {
        "agent_installed": [load("installed.json")],
        "account_list": [account()],
        "worktree_create": [child_created],
        "worktree_rm": [load("worktree_rm.json")],
        "agent_launch": [load("launch_chat.json")],
        "agent_list": [list_in(lambda f: f.child)],
        "agent_send": [load("send.json")],
        "agent_wait": [load("wait_success.json")],
        "agent_read": [marked_reply],
    }
    responses.update(override)
    return FakeOrca(**responses)


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


class AskTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.repo = base / "repo"
        self.repo.mkdir()
        for args in (["init", "-q"], ["add", "."], ["commit", "-q", "--allow-empty", "-m", "init"]):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                           cwd=self.repo, check=True, capture_output=True)
        self.state_dir = base / "state"
        self.env = {"ORCA_CLI_COMMAND": "orca", "SECOND_OPINION_STATE_DIR": str(self.state_dir)}
        self.child = base / "so-child"
        self.child.mkdir()
        for args in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "init"]):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                           cwd=self.child, check=True, capture_output=True)
        self.prompt = base / "prompt.md"
        self.prompt.write_text("画面の案を 1 つ作ってください。", encoding="utf-8")
        self.clock = Clock()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_main(self, argv: list[str], fake: FakeOrca, env: dict | None = None) -> tuple[int, dict[str, str]]:
        if fake.child is None:
            fake.child = self.child
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = ask_codex.main(argv, self.env if env is None else env, orca=fake, now=self.clock, cwd=self.repo)
        lines = dict(line.split("=", 1) for line in out.getvalue().splitlines() if "=" in line)
        return code, lines

    def ask(self, fake: FakeOrca, *extra: str, env: dict | None = None) -> tuple[int, dict[str, str]]:
        return self.run_main(["ask", "--prompt-file", str(self.prompt), *extra], fake, env)

    def sent_text(self, fake: FakeOrca) -> str:
        return fake.called("agent send")[0][-1]

    # quota

    def test_quota_prints_state(self) -> None:
        code, lines = self.run_main(["quota"], happy())
        self.assertEqual(code, ask_codex.EXIT_OK)
        self.assertEqual(lines["CODEX_STATE"], "usable")
        self.assertNotIn("RESULT", lines)

    # 使えないとき

    def test_outside_orca_is_unavailable(self) -> None:
        fake = happy()
        code, lines = self.ask(fake, env={"SECOND_OPINION_STATE_DIR": str(self.state_dir)})
        self.assertEqual(code, ask_codex.EXIT_UNAVAILABLE)
        self.assertEqual(lines["RESULT"], "unavailable")
        self.assertEqual(fake.calls, [])

    def test_codex_not_installed_is_unavailable(self) -> None:
        fake = happy(agent_installed=[{"ok": True, "result": {"agents": [{"id": "claude"}]}}])
        self.assertEqual(self.ask(fake)[0], ask_codex.EXIT_UNAVAILABLE)
        self.assertEqual(fake.called("agent launch"), [])

    def test_exhausted_is_unavailable(self) -> None:
        fake = happy(account_list=[account(session=80)])
        code, lines = self.ask(fake)
        self.assertEqual(code, ask_codex.EXIT_UNAVAILABLE)
        self.assertIn("80%", lines["REASON"])
        self.assertEqual(fake.called("agent launch"), [])

    def test_unknown_quota_needs_flag(self) -> None:
        fake = happy(account_list=[account(status="error")])
        self.assertEqual(self.ask(fake)[0], ask_codex.EXIT_UNAVAILABLE)
        fake = happy(account_list=[account(status="error")])
        self.assertEqual(self.ask(fake, "--allow-unknown-quota")[0], ask_codex.EXIT_OK)

    def test_terminal_fallback_is_unavailable(self) -> None:
        fake = happy(agent_launch=[load("launch_terminal.json")])
        code, lines = self.ask(fake)
        self.assertEqual(code, ask_codex.EXIT_UNAVAILABLE)
        self.assertEqual(fake.called("agent send"), [])

    def test_session_must_be_codex_chat(self) -> None:
        fake = happy()
        code, _ = self.ask(fake, "--session", "no-such-id")
        self.assertEqual(code, ask_codex.EXIT_UNAVAILABLE)
        self.assertEqual(fake.called("agent send"), [])

    # 成功

    def test_success_writes_reply(self) -> None:
        fake = happy()
        code, lines = self.ask(fake)
        self.assertEqual(code, ask_codex.EXIT_OK)
        self.assertEqual(lines["RESULT"], "ok")
        self.assertEqual(lines["SESSION"], f"orca_session_id:{SESSION}")
        reply = Path(lines["REPLY_FILE"]).read_text(encoding="utf-8")
        self.assertEqual(reply, "# 結果\n\n本文です。")
        self.assertNotIn(lines["MARKER"], reply)

    def test_default_model_and_effort(self) -> None:
        fake = happy()
        self.ask(fake)
        launch = fake.called("agent launch")[0]
        self.assertEqual(launch[launch.index("--model") + 1], "gpt-6.1-terra")
        self.assertEqual(launch[launch.index("--effort") + 1], "medium")
        self.assertEqual(launch[launch.index("--surface") + 1], "chat")

    def test_session_reuse_skips_launch(self) -> None:
        other = OTHER
        fake = happy(agent_send=[with_ids("send.json", other, OTHER_REQUEST)],
                     agent_wait=[with_ids("wait_success.json", other, OTHER_REQUEST)])
        code, lines = self.ask(fake, "--session", "orca_session_id:44444444-4444-4444-8444-444444444444")
        self.assertEqual(code, ask_codex.EXIT_OK)
        self.assertEqual(fake.called("agent launch"), [])
        self.assertEqual(fake.called("worktree create"), [])
        self.assertEqual(fake.called("agent send")[0][2], "orca_session_id:44444444-4444-4444-8444-444444444444")

    def test_rules_are_prepended(self) -> None:
        fake = happy()
        self.ask(fake)
        text = self.sent_text(fake)
        self.assertTrue(text.startswith("[second-opinion の決まり]"))
        self.assertIn("画面の案を 1 つ作ってください。", text)

    # 失敗

    def test_shared_turn_fails(self) -> None:
        code, lines = self.ask(happy(agent_wait=[load("wait_shared.json")]))
        self.assertEqual(code, ask_codex.EXIT_FAILED)
        self.assertEqual(lines["REASON"], "shared")

    def test_failed_outcome_fails(self) -> None:
        code, lines = self.ask(happy(agent_wait=[load("wait_failed.json")]))
        self.assertEqual(code, ask_codex.EXIT_FAILED)
        self.assertEqual(lines["REASON"], "outcome:error")

    def test_refused_fails(self) -> None:
        code, lines = self.ask(happy(agent_wait=[load("wait_refused.json")]))
        self.assertEqual(code, ask_codex.EXIT_FAILED)
        self.assertEqual(lines["REASON"], "refused")

    def test_unproven_is_unexpected(self) -> None:
        self.assertEqual(self.ask(happy(agent_wait=[load("wait_unproven.json")]))[0], ask_codex.EXIT_UNEXPECTED)

    def test_missing_marker_fails(self) -> None:
        code, _ = self.ask(happy(agent_read=[load("read_previous_only.json")]))
        self.assertEqual(code, ask_codex.EXIT_FAILED)

    def test_launch_error_is_unexpected(self) -> None:
        code, lines = self.ask(happy(agent_launch=[orca_cli.OrcaError("invalid_argument: boom")]))
        self.assertEqual(code, ask_codex.EXIT_UNEXPECTED)
        self.assertIn("boom", lines["REASON"])

    # 時間切れと回収

    def test_timeout_saves_state_and_collect_resumes(self) -> None:
        clock = self.clock

        def slow(args, fake):
            clock.t += 600
            return load("wait_timed_out.json")

        fake = happy(agent_wait=[slow, slow, slow, slow])
        code, lines = self.ask(fake, "--timeout", "1000")
        self.assertEqual(code, ask_codex.EXIT_RUNNING)
        self.assertEqual(len(fake.called("agent wait")), 2)
        state_file = lines["STATE_FILE"]
        self.assertTrue(Path(state_file).is_file())

        fake.responses["agent wait"] = [load("wait_success.json")]
        code, lines = self.run_main(["collect", "--state-file", state_file], fake)
        self.assertEqual(code, ask_codex.EXIT_OK)
        self.assertEqual(Path(lines["REPLY_FILE"]).read_text(encoding="utf-8"), "# 結果\n\n本文です。")

    def test_wait_timeout_never_exceeds_limit(self) -> None:
        fake = happy()
        self.ask(fake, "--timeout", "5000")
        wait = fake.called("agent wait")[0]
        self.assertLessEqual(int(wait[wait.index("--timeout") + 1]), 590)

    def test_state_saved_before_first_wait(self) -> None:
        fake = happy(agent_wait=[KeyboardInterrupt()])
        with self.assertRaises(KeyboardInterrupt):
            self.ask(fake)
        states = list(self.state_dir.glob("*/state.json"))
        self.assertEqual(len(states), 1)
        state = json.loads(states[0].read_text(encoding="utf-8"))
        self.assertEqual(state["request"], "33333333-3333-4333-8333-333333333333")

    # 作業ツリー

    def test_tree_change_is_detected(self) -> None:
        def writes(args, fake):
            (self.repo / "codex_wrote.txt").write_text("x", encoding="utf-8")
            return load("wait_success.json")

        code, lines = self.ask(happy(agent_wait=[writes]))
        self.assertEqual(code, ask_codex.EXIT_CHANGED)
        self.assertIn("untracked", lines["REASON"])

    def test_tree_change_is_checked_on_failure(self) -> None:
        def writes(args, fake):
            (self.repo / "codex_wrote.txt").write_text("x", encoding="utf-8")
            return load("wait_refused.json")

        self.assertEqual(self.ask(happy(agent_wait=[writes]))[0], ask_codex.EXIT_CHANGED)

    # 控えの置き場

    def test_state_dirs_are_fresh_per_request(self) -> None:
        _, first = self.ask(happy())
        _, second = self.ask(happy())
        a, b = Path(first["STATE_FILE"]).parent, Path(second["STATE_FILE"]).parent
        self.assertNotEqual(a, b)
        self.assertNotIn(first["MARKER"], a.name)  # 目印から置き場の名前を推測できない
        if os.name == "posix":
            self.assertEqual(a.stat().st_mode & 0o777, 0o700)

    def test_default_state_root_is_mkdtemp_in_tempdir(self) -> None:
        env = {"ORCA_CLI_COMMAND": "orca"}
        old = tempfile.tempdir
        tempfile.tempdir = str(self.state_dir)
        self.state_dir.mkdir()
        try:
            _, lines = self.ask(happy(), env=env)
        finally:
            tempfile.tempdir = old
        parent = Path(lines["STATE_FILE"]).parent
        self.assertEqual(parent.parent, self.state_dir)
        self.assertTrue(parent.name.startswith("second-opinion-"))

    # 依頼文

    def test_long_prompt_goes_to_file(self) -> None:
        body = "あ" * 9000
        self.prompt.write_text(body, encoding="utf-8")
        fake = happy()
        self.assertEqual(self.ask(fake)[0], ask_codex.EXIT_OK)
        text = self.sent_text(fake)
        self.assertNotIn(body, text)
        self.assertIn("次の目印だけを書く", text)
        files = list(self.state_dir.glob("*/prompt.md"))
        self.assertEqual(len(files), 1)
        self.assertIn(str(files[0]), text)
        raw = files[0].read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))  # Windows の PowerShell 5.1 が UTF-8 と読めるよう BOM を付ける
        self.assertIn(body, raw.decode("utf-8-sig"))

    def test_prompt_file_with_bom_and_crlf(self) -> None:
        self.prompt.write_bytes("﻿1 行目\r\n2 行目\r\n".encode("utf-8"))
        fake = happy()
        self.ask(fake)
        text = self.sent_text(fake)
        self.assertNotIn("﻿", text)
        self.assertIn("1 行目\n2 行目", text)

    def test_missing_prompt_file_is_usage_error(self) -> None:
        fake = happy()
        code, _ = self.run_main(["ask", "--prompt-file", str(self.prompt) + ".none"], fake)
        self.assertEqual(code, ask_codex.EXIT_USAGE)
        self.assertEqual(fake.called("agent launch"), [])

    # レビューの指摘への対応

    def test_turn_missing_is_unexpected(self) -> None:
        fake = happy(agent_wait=[wait_doc(status="done", outcome="success")])
        self.assertEqual(self.ask(fake)[0], ask_codex.EXIT_UNEXPECTED)
        self.assertEqual(fake.called("agent read"), [])

    def test_turn_other_is_unexpected(self) -> None:
        fake = happy(agent_wait=[wait_doc(status="done", outcome="success", turn="other")])
        self.assertEqual(self.ask(fake)[0], ask_codex.EXIT_UNEXPECTED)

    def test_wait_request_mismatch_is_unexpected(self) -> None:
        doc = wait_doc(status="done", outcome="success", turn="own")
        doc["result"]["requestId"] = "99999999-9999-4999-8999-999999999999"
        fake = happy(agent_wait=[doc])
        self.assertEqual(self.ask(fake)[0], ask_codex.EXIT_UNEXPECTED)
        self.assertEqual(fake.called("agent read"), [])

    def test_send_session_mismatch_is_unexpected(self) -> None:
        fake = happy(agent_send=[with_ids("send.json", "99999999-9999-4999-8999-999999999999",
                                          "33333333-3333-4333-8333-333333333333")])
        self.assertEqual(self.ask(fake)[0], ask_codex.EXIT_UNEXPECTED)
        self.assertEqual(fake.called("agent wait"), [])

    def test_send_retry_with_request_id(self) -> None:
        lost = orca_cli.OrcaError("lost", doc={"ok": False, "error": {"code": "lost",
                                   "data": {"requestId": "33333333-3333-4333-8333-333333333333"}}})
        fake = happy(agent_send=[lost, load("send.json")])
        self.assertEqual(self.ask(fake)[0], ask_codex.EXIT_OK)
        retry = fake.called("agent send")[1]
        self.assertEqual(retry[retry.index("--retry-request") + 1], "33333333-3333-4333-8333-333333333333")

    def test_launch_retry_with_operation_id(self) -> None:
        lost = orca_cli.OrcaError("lost", doc={"ok": False, "error": {"code": "lost",
                                   "data": {"operationId": "op-1"}}})
        fake = happy(agent_launch=[lost, load("launch_chat.json")])
        self.assertEqual(self.ask(fake)[0], ask_codex.EXIT_OK)
        retry = fake.called("agent launch")[1]
        self.assertEqual(retry[retry.index("--retry-launch") + 1], "op-1")

    def test_send_lost_without_id_keeps_state_for_collect(self) -> None:
        fake = happy(agent_send=[orca_cli.OrcaError("lost")])
        code, lines = self.ask(fake)
        self.assertEqual(code, ask_codex.EXIT_UNEXPECTED)
        self.assertIn("作業ツリーへ書かない", lines["REASON"])
        state_file = lines["STATE_FILE"]
        self.assertTrue(Path(state_file).is_file())
        fake.marker = json.loads(Path(state_file).read_text(encoding="utf-8"))["marker"]
        code, lines = self.run_main(["collect", "--state-file", state_file], fake)
        self.assertEqual(code, ask_codex.EXIT_OK)
        self.assertEqual(fake.called("agent wait"), [])

    def test_collect_without_reply_yet_is_running(self) -> None:
        fake = happy(agent_send=[orca_cli.OrcaError("lost")], agent_read=[load("read_previous_only.json")])
        _, lines = self.ask(fake)
        code, _ = self.run_main(["collect", "--state-file", lines["STATE_FILE"]], fake)
        self.assertEqual(code, ask_codex.EXIT_RUNNING)

    def test_launch_refused_is_unavailable(self) -> None:
        refused = orca_cli.OrcaError("chat_unsupported: no chat", doc={"ok": False, "error": {"code": "chat_unsupported"}})
        fake = happy(agent_launch=[refused])
        self.assertEqual(self.ask(fake)[0], ask_codex.EXIT_UNAVAILABLE)
        self.assertEqual(fake.called("agent send"), [])

    def test_quota_account_failure_is_unknown(self) -> None:
        code, lines = self.run_main(["quota"], happy(account_list=[orca_cli.OrcaError("boom")]))
        self.assertEqual(code, ask_codex.EXIT_OK)
        self.assertEqual(lines["CODEX_STATE"], "unknown")
        self.assertEqual(self.ask(happy(account_list=[orca_cli.OrcaError("boom")]))[0], ask_codex.EXIT_UNAVAILABLE)
        fake = happy(account_list=[orca_cli.OrcaError("boom")])
        self.assertEqual(self.ask(fake, "--allow-unknown-quota")[0], ask_codex.EXIT_OK)

    def test_wait_cli_timeout_is_running(self) -> None:
        code, lines = self.ask(happy(agent_wait=[orca_cli.OrcaTimeout("hung")]))
        self.assertEqual(code, ask_codex.EXIT_RUNNING)
        self.assertTrue(Path(lines["STATE_FILE"]).is_file())

    def test_wait_call_has_process_timeout(self) -> None:
        fake = happy()
        self.ask(fake)
        i = next(n for n, c in enumerate(fake.calls) if c[:2] == ["agent", "wait"])
        self.assertIsNotNone(fake.timeouts[i])
        self.assertGreater(fake.timeouts[i], 590)

    def test_out_inside_repo_is_not_changed(self) -> None:
        out = self.repo / "reply.md"
        code, _ = self.ask(happy(), "--out", str(out))
        self.assertEqual(code, ask_codex.EXIT_OK)
        self.assertTrue(out.is_file())

    def test_out_dir_missing_is_usage(self) -> None:
        fake = happy()
        code, _ = self.ask(fake, "--out", str(self.state_dir / "no" / "such" / "reply.md"))
        self.assertEqual(code, ask_codex.EXIT_USAGE)
        self.assertEqual(fake.called("agent launch"), [])

    def test_out_is_directory_is_usage(self) -> None:
        fake = happy()
        code, _ = self.ask(fake, "--out", str(self.child.parent))
        self.assertEqual(code, ask_codex.EXIT_USAGE)
        self.assertEqual(fake.called("agent launch"), [])

    def test_state_dir_inside_repo_is_usage(self) -> None:
        fake = happy()
        env = {"ORCA_CLI_COMMAND": "orca", "SECOND_OPINION_STATE_DIR": str(self.repo / "tmp")}
        self.assertEqual(self.ask(fake, env=env)[0], ask_codex.EXIT_USAGE)
        self.assertEqual(fake.called("agent launch"), [])

    def test_collect_with_broken_state_is_usage(self) -> None:
        broken = Path(self.tmp.name) / "broken.json"
        broken.write_text("{}", encoding="utf-8")
        self.assertEqual(self.run_main(["collect", "--state-file", str(broken)], happy())[0], ask_codex.EXIT_USAGE)

    def test_paths_with_spaces_are_kept(self) -> None:
        root = Path(self.tmp.name) / "a  b\u3000c"
        env = {"ORCA_CLI_COMMAND": "orca", "SECOND_OPINION_STATE_DIR": str(root)}
        _, lines = self.ask(happy(), env=env)
        self.assertTrue(Path(lines["STATE_FILE"]).is_file())
        self.assertTrue(Path(lines["REPLY_FILE"]).is_file())

    def test_session_reuse_reports_unknown_model(self) -> None:
        other = OTHER
        fake = happy(agent_send=[with_ids("send.json", other, OTHER_REQUEST)],
                     agent_wait=[with_ids("wait_success.json", other, OTHER_REQUEST)])
        _, lines = self.ask(fake, "--session", other)
        self.assertEqual(lines["MODEL"], "unknown")
        self.assertEqual(lines["EFFORT"], "unknown")

    def test_empty_reply_fails(self) -> None:
        def empty(args, fake):
            return reply_doc(f"\n{fake.marker}")

        self.assertEqual(self.ask(happy(agent_read=[empty]))[0], ask_codex.EXIT_FAILED)

    def test_prompt_not_utf8_is_usage(self) -> None:
        self.prompt.write_bytes(b"\xff\xfe\x00")
        self.assertEqual(self.ask(happy())[0], ask_codex.EXIT_USAGE)

    def test_bad_arguments_print_usage(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, lines = self.run_main(["ask"], happy())
        self.assertEqual(code, ask_codex.EXIT_USAGE)
        self.assertEqual(lines["RESULT"], "usage")

    # 子のワークスペース

    def test_launch_in_child_workspace(self) -> None:
        fake = happy()
        code, lines = self.ask(fake)
        self.assertEqual(code, ask_codex.EXIT_OK)
        create = fake.called("worktree create")[0]
        self.assertTrue(create[create.index("--name") + 1].startswith("so-"))
        self.assertEqual(create[create.index("--parent-worktree") + 1], f"path:{ask_codex.tree_state.toplevel(self.repo)}")
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.repo, capture_output=True, text=True).stdout.strip()
        self.assertEqual(create[create.index("--base-branch") + 1], head)
        self.assertEqual(create[create.index("--setup") + 1], "skip")
        launch = fake.called("agent launch")[0]
        self.assertEqual(launch[launch.index("--worktree") + 1], f"path:{self.child}")
        self.assertEqual(lines["WORKTREE"], str(self.child))

    def test_success_removes_workspace_and_saves_transcript(self) -> None:
        fake = happy()
        code, lines = self.ask(fake)
        self.assertEqual(code, ask_codex.EXIT_OK)
        self.assertEqual(lines["CLEANUP"], "removed")
        rm = fake.called("worktree rm")
        self.assertEqual(len(rm), 1)
        self.assertEqual(rm[0][rm[0].index("--worktree") + 1], f"path:{self.child}")
        self.assertIn("--delete-branch", rm[0])
        self.assertNotIn("--force", rm[0])
        saved = Path(lines["TRANSCRIPT_FILE"]).read_text(encoding="utf-8")
        self.assertIn("本文です。", saved)
        # 消すのは、やり取りを保存した後である
        names = [" ".join(c[:2]) for c in fake.calls]
        self.assertLess(len(names) - 1 - names[::-1].index("agent read"), names.index("worktree rm"))

    def test_read_limit_within_orca_max(self) -> None:
        fake = happy()
        self.ask(fake)
        for call in fake.called("agent read"):
            self.assertLessEqual(int(call[call.index("--limit") + 1]), 100)  # Orca は 100 を超えると断る

    def test_failed_removes_workspace(self) -> None:
        fake = happy(agent_wait=[load("wait_refused.json")])
        code, lines = self.ask(fake)
        self.assertEqual(code, ask_codex.EXIT_FAILED)
        self.assertEqual(lines["CLEANUP"], "removed")

    def test_running_keeps_workspace_until_collect(self) -> None:
        clock = self.clock

        def slow(args, fake):
            clock.t += 600
            return load("wait_timed_out.json")

        fake = happy(agent_wait=[slow])
        code, lines = self.ask(fake, "--timeout", "100")
        self.assertEqual(code, ask_codex.EXIT_RUNNING)
        self.assertEqual(lines["CLEANUP"], "kept")
        self.assertEqual(fake.called("worktree rm"), [])
        fake.responses["agent wait"] = [load("wait_success.json")]
        code, lines = self.run_main(["collect", "--state-file", lines["STATE_FILE"]], fake)
        self.assertEqual(code, ask_codex.EXIT_OK)
        self.assertEqual(lines["CLEANUP"], "removed")

    def test_main_tree_change_keeps_workspace(self) -> None:
        def writes(args, fake):
            (self.repo / "codex_wrote.txt").write_text("x", encoding="utf-8")
            return load("wait_success.json")

        fake = happy(agent_wait=[writes])
        code, lines = self.ask(fake)
        self.assertEqual(code, ask_codex.EXIT_CHANGED)
        self.assertEqual(lines["CLEANUP"], "kept")
        self.assertEqual(fake.called("worktree rm"), [])

    def test_child_change_keeps_workspace_but_reply_is_ok(self) -> None:
        def writes(args, fake):
            (self.child / "codex_wrote.txt").write_text("x", encoding="utf-8")
            return load("wait_success.json")

        fake = happy(agent_wait=[writes])
        code, lines = self.ask(fake)
        self.assertEqual(code, ask_codex.EXIT_OK)
        self.assertTrue(Path(lines["REPLY_FILE"]).is_file())
        self.assertEqual(lines["CLEANUP"], "kept")
        self.assertIn("untracked", lines["CLEANUP_REASON"])
        self.assertEqual(fake.called("worktree rm"), [])

    def test_keep_then_close(self) -> None:
        fake = happy()
        code, lines = self.ask(fake, "--keep")
        self.assertEqual(code, ask_codex.EXIT_OK)
        self.assertEqual(lines["CLEANUP"], "kept")
        self.assertEqual(fake.called("worktree rm"), [])
        code, closed = self.run_main(["close", "--state-file", lines["STATE_FILE"]], fake)
        self.assertEqual(code, ask_codex.EXIT_OK)
        self.assertEqual(closed["CLEANUP"], "removed")
        self.assertTrue(Path(closed["TRANSCRIPT_FILE"]).is_file())
        self.assertEqual(len(fake.called("worktree rm")), 1)

    def test_remove_failure_keeps_workspace(self) -> None:
        fake = happy(worktree_rm=[orca_cli.OrcaError("worktree_dirty: has changes")])
        code, lines = self.ask(fake)
        self.assertEqual(code, ask_codex.EXIT_OK)
        self.assertEqual(lines["CLEANUP"], "kept")
        self.assertIn("worktree_dirty", lines["CLEANUP_REASON"])

    def test_launch_failure_removes_created_workspace(self) -> None:
        fake = happy(agent_launch=[load("launch_terminal.json")])
        code, _ = self.ask(fake)
        self.assertEqual(code, ask_codex.EXIT_UNAVAILABLE)
        self.assertEqual(len(fake.called("worktree rm")), 1)

    def test_create_refused_is_unavailable(self) -> None:
        refused = orca_cli.OrcaError("not_git: folder", doc={"ok": False, "error": {"code": "not_git"}})
        fake = happy(worktree_create=[refused])
        self.assertEqual(self.ask(fake)[0], ask_codex.EXIT_UNAVAILABLE)
        self.assertEqual(fake.called("agent launch"), [])

    def test_session_in_child_workspace_is_cleaned(self) -> None:
        fake = happy(agent_send=[with_ids("send.json", OTHER, OTHER_REQUEST)],
                     agent_wait=[with_ids("wait_success.json", OTHER, OTHER_REQUEST)])
        code, lines = self.ask(fake, "--session", OTHER)
        self.assertEqual(code, ask_codex.EXIT_OK)
        self.assertEqual(lines["WORKTREE"], str(self.child))
        self.assertEqual(lines["CLEANUP"], "removed")

    def test_session_in_main_workspace_is_never_removed(self) -> None:
        repo = ask_codex.tree_state.toplevel(self.repo)
        fake = happy(agent_list=[list_in(lambda f: repo)],
                     agent_send=[with_ids("send.json", OTHER, OTHER_REQUEST)],
                     agent_wait=[with_ids("wait_success.json", OTHER, OTHER_REQUEST)])
        code, lines = self.ask(fake, "--session", OTHER)
        self.assertEqual(code, ask_codex.EXIT_OK)
        self.assertEqual(lines["CLEANUP"], "none")
        self.assertEqual(fake.called("worktree rm"), [])


if __name__ == "__main__":
    unittest.main()
