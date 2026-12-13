#!/usr/bin/env python3
"""ask_codex.py — Orca で Codex をチャットとして起動し、依頼を渡して返事を受け取る。

使い方（Windows では python3 の代わりに python で打つ）:
  python3 ask_codex.py quota
      Codex と Claude の使用率とリセットの時刻を出す。CODEX_STATE は usable・exhausted・unknown のどれか。
  python3 ask_codex.py ask --prompt-file <依頼文> [--model <id>] [--effort <level>] [--timeout <秒>]
                           [--session <orca_session_id>] [--allow-unknown-quota] [--out <返事の置き場>]
      Codex に依頼文を渡し、返事を REPLY_FILE に書く。--session を渡すと、新しく起動せず同じチャットへ送る。
      使用率を判定できないときは止まる。人が頼んだときだけ --allow-unknown-quota で進める。
  python3 ask_codex.py collect --state-file <STATE_FILE> [--timeout <秒>] [--out <返事の置き場>]
      ask が時間切れ（RESULT=running）で終わったものを、続きから待って回収する。

既定は --model gpt-6.3-astra、--effort high、--timeout 1800 である。
出力は 1 行 1 項目の KEY=VALUE で、RESULT・REASON・SESSION・REQUEST・MARKER・STATE_FILE・REPLY_FILE・
MODEL・EFFORT を出す。返事の本文は標準出力に出さず、REPLY_FILE に書く。

終了コード（RESULT）:
  0 ok           返事を受け取れた
  2 usage        引数の誤り、依頼文のファイルが無い
  10 unavailable Orca の外・Codex が未導入・枠不足・使用率を判定できない・チャットで開けない
  11 running     時間切れ。Codex はまだ動いている。collect で回収するまで作業ツリーへ書かない
  12 failed      Codex が拒んだ・返事が失敗した・ほかの依頼と相乗りした・目印のある返事が無い
  13 changed     Codex の前後で作業ツリーが変わった、または比べられなかった。戻さずに人へ見せる
  14 unexpected  Orca CLI が予期しない形を返した（Orca の版が変わった疑い）

環境変数:
  ORCA_CLI_COMMAND                  Orca が設定する CLI のパス。無ければ Orca の外とみなす
  SECOND_OPINION_CODEX_MAX_PERCENT  Codex を使わない使用率の境目（既定 80。これ以上なら枠不足）
  SECOND_OPINION_STATE_DIR          控えと返事の置き場を作る親（既定は一時フォルダ）。依頼ごとに second-opinion-<乱数> を作る

依頼文の先頭には、リポジトリを書き換えないこと・返事の最後の行に目印を書くことを足して送る。
8000 文字を超える依頼文は、控えの置き場に BOM 付きの UTF-8 で書き、そのパスを読ませる。
Windows の PowerShell 5.1 は、BOM の無い UTF-8 を文字化けさせて読むためである。
確かめた版は Orca 1.4.304 である。標準ライブラリだけを使い、Linux・macOS・Windows で動く。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Callable, Mapping

# プラグインの置き場や作業ツリーに .pyc を残さない
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import orca_cli  # noqa: E402
import quota  # noqa: E402
import tree_state  # noqa: E402

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_UNAVAILABLE = 10
EXIT_RUNNING = 11
EXIT_FAILED = 12
EXIT_CHANGED = 13
EXIT_UNEXPECTED = 14

RESULTS = {
    EXIT_OK: "ok",
    EXIT_USAGE: "usage",
    EXIT_UNAVAILABLE: "unavailable",
    EXIT_RUNNING: "running",
    EXIT_FAILED: "failed",
    EXIT_CHANGED: "changed",
    EXIT_UNEXPECTED: "unexpected",
}

DEFAULT_MODEL = "gpt-6.3-astra"
DEFAULT_EFFORT = "high"
DEFAULT_TIMEOUT = 1800
WAIT_STEP = 590  # agent wait の --timeout は 600 秒まで
LONG_PROMPT = 8000
READ_LIMIT = 50

RULES = """[second-opinion の決まり]
- リポジトリのファイルを書き換えない、作らない、消さない。読むのはよい
- ファイルは UTF-8 として読む
- 結果は最後の返事にすべて書く
- 返事の最後の行には、次の目印だけを書く: {marker}
"""

LONG_PROMPT_POINTER = "依頼の本文は次のファイルにあります。UTF-8 として読み、その指示に従ってください: {path}\n"

Orca = Callable[[list[str]], dict]


class Done(Exception):
    """KEY=VALUE を出して終わるための合図。"""

    def __init__(self, code: int, reason: str = "") -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason


def _emit(key: str, value: object) -> None:
    # バックグラウンドで走らせている間も SESSION などを読めるよう、1 行ずつ書き出す
    print(f"{key}={' '.join(str(value).split())}", flush=True)


def _session_ref(session_id: str) -> str:
    prefix = orca_cli.SESSION_PREFIX
    return session_id if session_id.startswith(prefix) else prefix + session_id


def _new_state_dir(env: Mapping[str, str]) -> Path:
    # 共有の一時フォルダに決まった名前で作ると、ほかの利用者が先に置いたフォルダやリンクへ書きうる。
    # 依頼ごとに mkdtemp で、名前を推測できず本人だけが読み書きできるフォルダを作る。
    custom = env.get("SECOND_OPINION_STATE_DIR")
    if custom:
        Path(custom).mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="second-opinion-", dir=custom or None))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ask_codex.py", add_help=True)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("quota")
    ask = sub.add_parser("ask")
    ask.add_argument("--prompt-file", required=True)
    ask.add_argument("--model", default=DEFAULT_MODEL)
    ask.add_argument("--effort", default=DEFAULT_EFFORT)
    ask.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    ask.add_argument("--session")
    ask.add_argument("--allow-unknown-quota", action="store_true")
    ask.add_argument("--out")
    collect = sub.add_parser("collect")
    collect.add_argument("--state-file", required=True)
    collect.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    collect.add_argument("--out")
    return parser


def _rate_limits(orca: Orca) -> dict:
    result = orca(["account", "list"]).get("result")
    limits = result.get("rateLimits") if isinstance(result, dict) else None
    return limits if isinstance(limits, dict) else {}


def _compare(state: dict) -> list[str] | str:
    """変わった項目の一覧を返す。比べられなければ理由の文字列を返す。"""
    try:
        return tree_state.changed_keys(state["before"], tree_state.snapshot(Path(state["repo"])))
    except tree_state.TreeStateError as e:
        return str(e)


def _finish(state: dict, state_file: Path, orca: Orca, timeout: int, now: Callable[[], float], out: str | None) -> int:
    """依頼を送った後の、待つ・読む・比べるを行う。ask と collect で共有する。"""
    deadline = now() + timeout
    code, reason = EXIT_OK, ""
    try:
        while True:
            remaining = deadline - now()
            if remaining <= 0:
                _emit("RESULT", RESULTS[EXIT_RUNNING])
                _emit("REASON", f"{timeout} 秒待っても終わりませんでした。collect で回収してください")
                return EXIT_RUNNING
            step = max(1, min(WAIT_STEP, int(remaining)))
            wait = orca_cli.parse_wait(orca(["agent", "wait", state["request"], "--timeout", str(step)]))
            if wait.status == "timed_out":
                continue
            if wait.status == "refused":
                code, reason = EXIT_FAILED, "refused"
            elif wait.status != "done":
                code, reason = EXIT_UNEXPECTED, f"agent wait の想定外の状態: {wait.status}"
            elif wait.turn == "shared":
                code, reason = EXIT_FAILED, "shared"
            elif wait.outcome != "success":
                code, reason = EXIT_FAILED, f"outcome:{wait.outcome}"
            break
        if code == EXIT_OK:
            doc = orca(["agent", "read", _session_ref(state["session"]), "--limit", str(READ_LIMIT)])
            reply = orca_cli.find_reply(doc, state["marker"])
            if reply is None:
                code, reason = EXIT_FAILED, "目印のある返事がありません"
            else:
                reply_file = Path(out) if out else state_file.parent / "reply.md"
                reply_file.write_text(reply, encoding="utf-8", newline="\n")
                _emit("REPLY_FILE", reply_file)
    except orca_cli.OrcaError as e:
        code, reason = EXIT_UNEXPECTED, str(e)
    changed = _compare(state)
    if changed:
        what = ", ".join(changed) if isinstance(changed, list) else changed
        code, reason = EXIT_CHANGED, f"作業ツリーが変わったか、比べられません: {what}"
    _emit("RESULT", RESULTS[code])
    if reason:
        _emit("REASON", reason)
    return code


def _ask(args: argparse.Namespace, env: Mapping[str, str], orca: Orca | None, now: Callable[[], float], cwd: Path) -> int:
    try:
        body = Path(args.prompt_file).read_text(encoding="utf-8-sig")
    except OSError as e:
        raise Done(EXIT_USAGE, f"依頼文のファイルを読めません: {e}")
    body = body.replace("\r\n", "\n")

    cli = orca_cli.resolve_cli(env)
    if cli is None:
        raise Done(EXIT_UNAVAILABLE, "Orca の外です（ORCA_CLI_COMMAND がありません）")
    if orca is None:
        orca = lambda a: orca_cli.run_json(cli, a)  # noqa: E731

    try:
        if not orca_cli.has_codex(orca(["agent", "installed"])):
            raise Done(EXIT_UNAVAILABLE, "この Orca には Codex が入っていません")
        state_name, why = quota.judge(_rate_limits(orca).get("codex"), quota.max_percent(env))
        if state_name == quota.EXHAUSTED or (state_name == quota.UNKNOWN and not args.allow_unknown_quota):
            raise Done(EXIT_UNAVAILABLE, why)

        try:
            before = tree_state.snapshot(cwd)
            repo = tree_state.toplevel(cwd)
        except tree_state.TreeStateError as e:
            raise Done(EXIT_CHANGED, f"作業ツリーの控えを取れません: {e}")

        if args.session:
            if not orca_cli.codex_chat_in(orca(["agent", "list", "--worktree", "current"]), args.session):
                raise Done(EXIT_UNAVAILABLE, f"今の作業ツリーに Codex のチャット {args.session} がありません")
            session = args.session.removeprefix(orca_cli.SESSION_PREFIX)
        else:
            launch = orca_cli.parse_launch(orca([
                "agent", "launch", "--agent", "codex", "--surface", "chat",
                "--model", args.model, "--effort", args.effort,
            ]))
            if launch.kind != "structured":
                raise Done(EXIT_UNAVAILABLE, f"Codex をチャットで開けませんでした（{launch.kind}）")
            if not launch.session_id:
                raise orca_cli.OrcaError("agent launch の応答に sessionId が無い")
            session = launch.session_id
        _emit("SESSION", _session_ref(session))
        _emit("MODEL", args.model)
        _emit("EFFORT", args.effort)

        marker = f"SO-{uuid.uuid4().hex[:12]}"
        state_dir = _new_state_dir(env)
        rules = RULES.format(marker=marker)
        text = rules + "\n" + body
        if len(text) > LONG_PROMPT:
            prompt_file = state_dir / "prompt.md"
            prompt_file.write_text(text, encoding="utf-8-sig", newline="\n")
            text = rules + "\n" + LONG_PROMPT_POINTER.format(path=prompt_file)
        request = orca_cli.parse_send(orca(["agent", "send", _session_ref(session), text]))
    except orca_cli.OrcaError as e:
        raise Done(EXIT_UNEXPECTED, str(e))

    state = {
        "repo": str(repo), "before": before, "session": session, "request": request,
        "marker": marker, "model": args.model, "effort": args.effort,
    }
    state_file = state_dir / "state.json"
    state_file.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    _emit("REQUEST", request)
    _emit("MARKER", marker)
    _emit("STATE_FILE", state_file)
    return _finish(state, state_file, orca, args.timeout, now, args.out)


def _collect(args: argparse.Namespace, env: Mapping[str, str], orca: Orca | None, now: Callable[[], float]) -> int:
    state_file = Path(args.state_file)
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise Done(EXIT_USAGE, f"控えのファイルを読めません: {e}")
    if orca is None:
        cli = orca_cli.resolve_cli(env)
        if cli is None:
            raise Done(EXIT_UNAVAILABLE, "Orca の外です（ORCA_CLI_COMMAND がありません）")
        orca = lambda a: orca_cli.run_json(cli, a)  # noqa: E731
    for key in ("SESSION", "REQUEST", "MARKER"):
        value = state.get(key.lower())
        _emit(key, _session_ref(value) if key == "SESSION" else value)
    _emit("STATE_FILE", state_file)
    return _finish(state, state_file, orca, args.timeout, now, args.out)


def _quota(env: Mapping[str, str], orca: Orca | None) -> int:
    cli = orca_cli.resolve_cli(env)
    if cli is None:
        raise Done(EXIT_UNAVAILABLE, "Orca の外です（ORCA_CLI_COMMAND がありません）")
    if orca is None:
        orca = lambda a: orca_cli.run_json(cli, a)  # noqa: E731
    try:
        limits = _rate_limits(orca)
    except orca_cli.OrcaError as e:
        raise Done(EXIT_UNEXPECTED, str(e))
    for line in quota.format_lines(limits, quota.max_percent(env)):
        print(line)
    return EXIT_OK


def main(
    argv: list[str],
    env: Mapping[str, str],
    orca: Orca | None = None,
    now: Callable[[], float] = time.monotonic,
    cwd: Path | None = None,
) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as e:
        return EXIT_OK if e.code == 0 else EXIT_USAGE
    try:
        if args.command == "quota":
            return _quota(env, orca)
        if args.command == "ask":
            return _ask(args, env, orca, now, cwd or Path.cwd())
        return _collect(args, env, orca, now)
    except Done as done:
        _emit("RESULT", RESULTS[done.code])
        if done.reason:
            _emit("REASON", done.reason)
        return done.code


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:], os.environ))
