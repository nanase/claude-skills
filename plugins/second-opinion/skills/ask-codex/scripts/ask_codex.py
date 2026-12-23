#!/usr/bin/env python3
"""ask_codex.py — Orca で Codex をチャットとして起動し、依頼を渡して返事を受け取る。

使い方（Windows では python3 の代わりに python で打つ）:
  python3 ask_codex.py quota
      Codex と Claude の使用率とリセットの時刻を出す。CODEX_STATE は usable・exhausted・unknown のどれか。
  python3 ask_codex.py ask --prompt-file <依頼文> [--model <id>] [--effort <level>] [--timeout <秒>]
                           [--session <orca_session_id>] [--allow-unknown-quota] [--keep] [--out <返事のファイル>]
      今の作業ツリーの子として so-<乱数> のワークスペースを手元の HEAD から作り、そこで Codex を起動して
      依頼文を渡し、返事を REPLY_FILE に書く。--session を渡すと、新しく起動せず同じチャットへ送る。
      使用率を判定できないときは止まる。人が頼んだときだけ --allow-unknown-quota で進める。
  python3 ask_codex.py collect --state-file <STATE_FILE> [--timeout <秒>] [--out <返事のファイル>]
      ask が時間切れ（RESULT=running）で終わったものを、続きから待って回収する。
  python3 ask_codex.py close --state-file <STATE_FILE>
      --keep で残した子のワークスペースを、やり取りを保存してから消す。

子のワークスペースは、RESULT が ok か failed のときに、やり取りを TRANSCRIPT_FILE へ保存してから消す
（ワークスペースを消すと Codex のチャットも消える）。次のときは残し、CLEANUP=kept と理由を出す。
  - running・changed・unexpected で終わったとき。collect で回収できたら、そこで消す
  - --keep を付けたとき。同じチャットへ続けて頼み終えたら close で消す
  - Codex が子の作業ツリーを変えたとき。返事は使えるが、変えた中身を人が確かめるまで残す
  - Orca が消すのを断ったとき
消すのは、このスクリプトが作った so- のワークスペースだけである。--session で本体の作業ツリーのチャットを
使ったときは、何も消さない（CLEANUP=none）。

既定は --model gpt-6.1-terra、--effort medium、--timeout 1800 である。
出力は 1 行 1 項目の KEY=VALUE で、RESULT・REASON・SESSION・REQUEST・MARKER・STATE_FILE・REPLY_FILE・
MODEL・EFFORT・WORKTREE・TRANSCRIPT_FILE・CLEANUP（removed・kept・none）・CLEANUP_REASON を出す。返事の本文は標準出力に出さず、REPLY_FILE に書く。--session で使い回したときは、
そのチャットのモデルと推論の強さを知る手段が無いため、MODEL と EFFORT は unknown になる。

終了コード（RESULT）:
  0 ok           返事を受け取れた
  2 usage        引数の誤り・依頼文を UTF-8 で読めない・控えの置き場がリポジトリの中・--out の置き場が無い・--out がフォルダ・控えの形が違う
  10 unavailable Orca の外・Codex が未導入・枠不足・使用率を判定できない・子のワークスペースを作れない・
                 Codex を起動できない・チャットで開けない
  11 running     時間切れ。Codex はまだ動いている。collect で回収するまで作業ツリーへ書かない
  12 failed      Codex が拒んだ・返事が失敗した・ほかの依頼と相乗りした・目印のある返事が無い・返事が空
  13 changed     Codex の前後で作業ツリーが変わった、または比べられなかった。戻さずに人へ見せる
  14 unexpected  Orca CLI が予期しない形を返した・別の依頼の応答が返った・送れたかどうか分からない。
                 STATE_FILE が出ていれば、collect で回収するまで作業ツリーへ書かない

環境変数:
  ORCA_CLI_COMMAND                  Orca が設定する CLI のパス。無ければ Orca の外とみなす
  SECOND_OPINION_CODEX_MAX_PERCENT  Codex を使わない使用率の境目（既定 95。これ以上なら枠不足）
  SECOND_OPINION_STATE_DIR          控えと返事の置き場を作る親（既定は一時フォルダ）。依頼ごとに second-opinion-<乱数> を作る。
                                    リポジトリの中は指定できない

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

DEFAULT_MODEL = "gpt-6.1-terra"
DEFAULT_EFFORT = "medium"
DEFAULT_TIMEOUT = 1800
WAIT_STEP = 590  # agent wait の --timeout は 600 秒まで
LONG_PROMPT = 8000
READ_LIMIT = 50
TRANSCRIPT_LIMIT = 100  # agent read の --limit は 100 まで
WORKSPACE_PREFIX = "so-"

RULES = """[second-opinion の決まり]
- リポジトリのファイルを書き換えない、作らない、消さない。読むのはよい
- ファイルは UTF-8 として読む
- 結果は最後の返事にすべて書く
- 返事の最後の行には、次の目印だけを書く: {marker}
"""

LONG_PROMPT_POINTER = "依頼の本文は次のファイルにあります。UTF-8 として読み、その指示に従ってください: {path}\n"

Orca = Callable[..., dict]


class Done(Exception):
    """KEY=VALUE を出して終わるための合図。"""

    def __init__(self, code: int, reason: str = "") -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason


def _emit(key: str, value: object) -> None:
    # バックグラウンドで走らせている間も SESSION などを読めるよう、1 行ずつ書き出す。
    # 空白をまとめるのは REASON だけである。パスの空白は消さない
    text = str(value)
    if key == "REASON":
        text = " ".join(text.split())
    print(f"{key}={text}", flush=True)


def _write(path: Path, text: str, encoding: str = "utf-8") -> None:
    # Path.write_text の newline は Python 3.10 からなので、open で改行を LF に揃える
    with open(path, "w", encoding=encoding, newline="\n") as f:
        f.write(text)


def _session_ref(session_id: str) -> str:
    prefix = orca_cli.SESSION_PREFIX
    return session_id if session_id.startswith(prefix) else prefix + session_id


def _inside(path: Path, root: Path) -> bool:
    return path.resolve().is_relative_to(root.resolve())


def _new_state_dir(env: Mapping[str, str], repo: Path) -> Path:
    # 共有の一時フォルダに決まった名前で作ると、ほかの利用者が先に置いたフォルダやリンクへ書きうる。
    # 依頼ごとに mkdtemp で、名前を推測できず本人だけが読み書きできるフォルダを作る。
    # リポジトリの中に置くと、控えそのものが作業ツリーの変化に見えるため断る。
    custom = env.get("SECOND_OPINION_STATE_DIR")
    root = Path(custom) if custom else Path(tempfile.gettempdir())
    if _inside(root, repo):
        raise Done(EXIT_USAGE, f"控えの置き場がリポジトリの中です: {root}")
    try:
        root.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix="second-opinion-", dir=str(root)))
    except OSError as e:
        raise Done(EXIT_USAGE, f"控えの置き場を作れません: {e}")


def _check_out(out: str | None) -> None:
    if out and Path(out).is_dir():
        raise Done(EXIT_USAGE, f"--out にはフォルダでなくファイルのパスを渡してください: {out}")
    if out and not Path(out).parent.is_dir():
        raise Done(EXIT_USAGE, f"--out の置き場がありません: {Path(out).parent}")


def _save_state(state_file: Path, state: dict) -> None:
    try:
        _write(state_file, json.dumps(state, ensure_ascii=False, indent=2))
    except OSError as e:
        raise Done(EXIT_FAILED, f"控えを書けません: {e}")


def _orca(env: Mapping[str, str], orca: Orca | None) -> Orca:
    cli = orca_cli.resolve_cli(env)
    if cli is None:
        raise Done(EXIT_UNAVAILABLE, "Orca の外です（ORCA_CLI_COMMAND がありません）")
    if orca is not None:
        return orca
    return lambda args, timeout=None: orca_cli.run_json(cli, args, timeout)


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
    ask.add_argument("--keep", action="store_true")
    ask.add_argument("--out")
    collect = sub.add_parser("collect")
    collect.add_argument("--state-file", required=True)
    collect.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    collect.add_argument("--out")
    close = sub.add_parser("close")
    close.add_argument("--state-file", required=True)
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


def _wait(state: dict, orca: Orca, timeout: int, now: Callable[[], float]) -> tuple[int, str]:
    request, session = state["request"], state["session"]
    deadline = now() + timeout
    while True:
        remaining = deadline - now()
        if remaining <= 0:
            return EXIT_RUNNING, f"{timeout} 秒待っても終わりませんでした。collect で回収してください"
        step = max(1, min(WAIT_STEP, int(remaining)))
        try:
            doc = orca(["agent", "wait", request, "--timeout", str(step)], timeout=step + 60)
        except orca_cli.OrcaTimeout as e:
            return EXIT_RUNNING, f"{e}。collect で回収してください"
        wait = orca_cli.parse_wait(doc)
        if wait.status == "timed_out":
            continue
        if orca_cli.wait_ids(doc) != (request, session):
            return EXIT_UNEXPECTED, "agent wait の応答が、送った依頼と別の依頼を指しています"
        if wait.status == "refused":
            return EXIT_FAILED, "refused"
        if wait.status != "done":
            return EXIT_UNEXPECTED, f"agent wait の想定外の状態: {wait.status}"
        if wait.turn == "shared":
            return EXIT_FAILED, "shared"
        if wait.turn != "own":
            return EXIT_UNEXPECTED, f"agent wait の想定外の turn: {wait.turn}"
        if wait.outcome != "success":
            return EXIT_FAILED, f"outcome:{wait.outcome}"
        return EXIT_OK, ""


def _workspace(state: dict) -> str | None:
    """片付ける子のワークスペースのパスを返す。消し終えていれば None を返す。"""
    return None if state.get("removed") else state.get("worktree")


def _owned(path: str, repo: Path) -> bool:
    # 消してよいのは、このスクリプトが作った so- のワークスペースだけである。本体の作業ツリーは消さない
    return Path(path).name.startswith(WORKSPACE_PREFIX) and Path(path).resolve() != repo.resolve()


def _compare_child(state: dict) -> str | None:
    """子の作業ツリーの変化を、理由の文字列で返す。変わっていなければ None を返す。"""
    worktree, before = _workspace(state), state.get("child_before")
    if not worktree or not isinstance(before, dict):
        return None
    try:
        keys = tree_state.changed_keys(before, tree_state.snapshot(Path(worktree)))
    except tree_state.TreeStateError as e:
        return str(e)
    return ", ".join(keys) or None


def _remove(orca: Orca, worktree: str) -> str | None:
    """子のワークスペースを消す。消せなければ理由を返す。"""
    try:
        orca(["worktree", "rm", "--worktree", f"path:{worktree}", "--delete-branch"])
    except orca_cli.OrcaError as e:
        return str(e)
    return None


def _close(state: dict, state_file: Path, orca: Orca) -> bool:
    """やり取りを保存してから、子のワークスペースを消す。消せたかを返す。"""
    worktree = _workspace(state)
    try:
        doc = orca(["agent", "read", _session_ref(state["session"]), "--limit", str(TRANSCRIPT_LIMIT)])
        transcript_file = state_file.parent / "transcript.md"
        _write(transcript_file, orca_cli.transcript(doc))
    except (orca_cli.OrcaError, OSError) as e:
        # タブを消すと経緯を読み返せなくなるので、保存できないときは消さない
        _emit("CLEANUP", "kept")
        _emit("CLEANUP_REASON", f"やり取りを保存できません: {e}")
        return False
    _emit("TRANSCRIPT_FILE", transcript_file)
    failure = _remove(orca, worktree)
    if failure:
        _emit("CLEANUP", "kept")
        _emit("CLEANUP_REASON", f"子のワークスペースを消せません: {failure}")
        return False
    state["removed"] = True
    try:
        _write(state_file, json.dumps(state, ensure_ascii=False, indent=2))
    except OSError:
        pass
    _emit("CLEANUP", "removed")
    return True


def _cleanup(state: dict, state_file: Path, orca: Orca, code: int, child_changed: str | None) -> None:
    if not _workspace(state):
        _emit("CLEANUP", "none")
        return
    if code not in (EXIT_OK, EXIT_FAILED):
        reason = f"RESULT={RESULTS[code]} のため、確かめるまで残します"
    elif state.get("keep"):
        reason = "--keep のため残します。終わったら close で消してください"
    elif child_changed:
        reason = f"Codex が子の作業ツリーを変えました: {child_changed}"
    else:
        _close(state, state_file, orca)
        return
    _emit("CLEANUP", "kept")
    _emit("CLEANUP_REASON", reason)


def _finish(state: dict, state_file: Path, orca: Orca, timeout: int, now: Callable[[], float], out: str | None) -> int:
    """依頼を送った後の、待つ・読む・比べる・返事を書くを行う。ask と collect で共有する。"""
    code, reason, reply = EXIT_OK, "", None
    try:
        if state.get("request"):
            code, reason = _wait(state, orca, timeout, now)
        if code == EXIT_OK:
            doc = orca(["agent", "read", _session_ref(state["session"]), "--limit", str(READ_LIMIT)])
            reply = orca_cli.find_reply(doc, state["marker"])
            if reply is None and not state.get("request"):
                code, reason = EXIT_RUNNING, "目印のある返事がまだありません。時間をおいて collect で回収してください"
            elif reply is None:
                code, reason = EXIT_FAILED, "目印のある返事がありません"
            elif not reply.strip():
                code, reason, reply = EXIT_FAILED, "返事の本文が空です", None
    except orca_cli.OrcaError as e:
        code, reason = EXIT_UNEXPECTED, str(e)
    except (OSError, ValueError) as e:
        code, reason = EXIT_UNEXPECTED, f"{type(e).__name__}: {e}"
    if code == EXIT_RUNNING:
        # Codex はまだ動いているので、作業ツリーはまだ比べず、子のワークスペースも残す
        _emit("CLEANUP", "kept" if _workspace(state) else "none")
        _emit("RESULT", RESULTS[code])
        _emit("REASON", reason)
        return code
    changed = _compare(state)
    if changed:
        what = ", ".join(changed) if isinstance(changed, list) else changed
        code, reason = EXIT_CHANGED, f"作業ツリーが変わったか、比べられません: {what}"
    child_changed = _compare_child(state)
    # 比べた後に書く。--out がリポジトリの中でも、返事そのものを変化と取り違えない
    if reply is not None:
        reply_file = Path(out) if out else state_file.parent / "reply.md"
        try:
            _write(reply_file, reply)
            _emit("REPLY_FILE", reply_file)
        except OSError as e:
            if code == EXIT_OK:
                code, reason = EXIT_FAILED, f"返事を書けません: {e}"
    _cleanup(state, state_file, orca, code, child_changed)
    _emit("RESULT", RESULTS[code])
    if reason:
        _emit("REASON", reason)
    return code


def _create_workspace(orca: Orca, repo: Path, head: str) -> str:
    """今の作業ツリーの子として、手元の HEAD からワークスペースを作り、そのパスを返す。"""
    try:
        return orca_cli.parse_worktree(orca([
            "worktree", "create", "--name", f"{WORKSPACE_PREFIX}{uuid.uuid4().hex[:8]}",
            "--parent-worktree", f"path:{repo}", "--base-branch", head, "--setup", "skip",
        ]))
    except orca_cli.OrcaError as e:
        if e.code:
            raise Done(EXIT_UNAVAILABLE, f"子のワークスペースを作れません: {e}")
        raise


def _launch(args: argparse.Namespace, orca: Orca, worktree: str) -> str:
    launch_args = [
        "agent", "launch", "--worktree", f"path:{worktree}", "--agent", "codex", "--surface", "chat",
        "--model", args.model, "--effort", args.effort,
    ]
    try:
        launch = orca_cli.parse_launch(orca(launch_args))
    except orca_cli.OrcaError as e:
        operation = orca_cli.retry_id(e, "operationId")
        if operation:
            # 応答だけが失われたときは、新しく起動し直さず、同じ起動を受け取り直す
            launch = orca_cli.parse_launch(orca([*launch_args, "--retry-launch", operation]))
        elif e.code:
            raise Done(EXIT_UNAVAILABLE, f"Codex を起動できません: {e}")
        else:
            raise
    if launch.kind != "structured":
        raise Done(EXIT_UNAVAILABLE, f"Codex をチャットで開けませんでした（{launch.kind}）")
    if not launch.session_id:
        raise orca_cli.OrcaError("agent launch の応答に sessionId が無い")
    return launch.session_id


def _open_session(args: argparse.Namespace, orca: Orca, repo: Path, head: str) -> dict:
    """使うチャットを決め、session・model・effort・worktree（片付ける子のワークスペース）を返す。"""
    if args.session:
        path = orca_cli.codex_chat_path(orca(["agent", "list"]), args.session)
        if path is None:
            raise Done(EXIT_UNAVAILABLE, f"Codex のチャット {args.session} がありません")
        return {
            "session": args.session.removeprefix(orca_cli.SESSION_PREFIX), "model": "unknown", "effort": "unknown",
            "worktree": path if _owned(path, repo) else None,
        }
    worktree = _create_workspace(orca, repo, head)
    try:
        session = _launch(args, orca, worktree)
    except (Done, orca_cli.OrcaError):
        # まだ何も送っていないので、作ったワークスペースは消してよい
        _remove(orca, worktree)
        raise
    return {"session": session, "model": args.model, "effort": args.effort, "worktree": worktree}


def _send(orca: Orca, session: str, text: str) -> str:
    """依頼を送り、requestId を返す。送れたかどうか分からなければ Done で止める。"""
    send_args = ["agent", "send", _session_ref(session), text]
    lost = "送れたかどうか分かりません。collect で回収するまで作業ツリーへ書かないでください"
    try:
        doc = orca(send_args)
    except orca_cli.OrcaError as e:
        request = orca_cli.retry_id(e, "requestId")
        if not request:
            raise Done(EXIT_UNEXPECTED, f"{e}。{lost}")
        try:
            # 二重に送らず、前の送信の受付票だけを受け取り直す
            doc = orca([*send_args, "--retry-request", request])
        except orca_cli.OrcaError as e2:
            raise Done(EXIT_UNEXPECTED, f"{e2}。{lost}")
    try:
        request = orca_cli.parse_send(doc)
    except orca_cli.OrcaError as e:
        raise Done(EXIT_UNEXPECTED, f"{e}。{lost}")
    if orca_cli.send_session(doc) != session:
        raise Done(EXIT_UNEXPECTED, f"agent send の受付票が、別のセッションを指しています。{lost}")
    return request


def _ask(args: argparse.Namespace, env: Mapping[str, str], orca: Orca | None, now: Callable[[], float], cwd: Path) -> int:
    try:
        body = Path(args.prompt_file).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as e:
        raise Done(EXIT_USAGE, f"依頼文のファイルを UTF-8 で読めません: {e}")
    body = body.replace("\r\n", "\n")
    _check_out(args.out)
    orca = _orca(env, orca)

    try:
        if not orca_cli.has_codex(orca(["agent", "installed"])):
            raise Done(EXIT_UNAVAILABLE, "この Orca には Codex が入っていません")
        try:
            state_name, why = quota.judge(_rate_limits(orca).get("codex"), quota.max_percent(env))
        except orca_cli.OrcaError as e:
            state_name, why = quota.UNKNOWN, f"Codex の使用率を読めません: {e}"
        if state_name == quota.EXHAUSTED or (state_name == quota.UNKNOWN and not args.allow_unknown_quota):
            raise Done(EXIT_UNAVAILABLE, why)

        try:
            before = tree_state.snapshot(cwd)
            repo = tree_state.toplevel(cwd)
        except tree_state.TreeStateError as e:
            raise Done(EXIT_CHANGED, f"作業ツリーの控えを取れません: {e}")
        state_dir = _new_state_dir(env, repo)

        opened = _open_session(args, orca, repo, before["head"])
    except orca_cli.OrcaError as e:
        raise Done(EXIT_UNEXPECTED, str(e))
    session, model, effort, worktree = opened["session"], opened["model"], opened["effort"], opened["worktree"]
    _emit("SESSION", _session_ref(session))
    _emit("MODEL", model)
    _emit("EFFORT", effort)
    child_before = None
    if worktree:
        _emit("WORKTREE", worktree)
        try:
            child_before = tree_state.snapshot(Path(worktree))
        except tree_state.TreeStateError:
            # 比べられなくても、消すときに未コミットの変更があれば Orca が断る
            child_before = None
    state = {
        "repo": str(repo), "before": before, "session": session, "request": None,
        "model": model, "effort": effort, "worktree": worktree, "child_before": child_before,
        "keep": bool(args.keep),
    }
    try:
        return _send_and_finish(args, orca, now, state_dir, body, state)
    except Done:
        if worktree and not args.session and not state.get("sending"):
            # 送る前に止まったので、作ったワークスペースは消してよい。送り始めた後は、Codex が動いているかもしれないので残す
            _remove(orca, worktree)
        raise


def _send_and_finish(args: argparse.Namespace, orca: Orca, now: Callable[[], float], state_dir: Path, body: str,
                     state: dict) -> int:
    session = state["session"]

    marker = f"SO-{uuid.uuid4().hex[:12]}"
    rules = RULES.format(marker=marker)
    text = rules + "\n" + body
    if len(text) > LONG_PROMPT:
        prompt_file = state_dir / "prompt.md"
        try:
            _write(prompt_file, text, encoding="utf-8-sig")
        except OSError as e:
            raise Done(EXIT_FAILED, f"依頼文を書けません: {e}")
        text = rules + "\n" + LONG_PROMPT_POINTER.format(path=prompt_file)

    # 送る前に控えを残す。送った応答が失われても、目印で返事を回収できる
    state["marker"] = marker
    state_file = state_dir / "state.json"
    _save_state(state_file, state)
    _emit("MARKER", marker)
    _emit("STATE_FILE", state_file)

    state["sending"] = True
    state["request"] = _send(orca, session, text)
    _save_state(state_file, state)
    _emit("REQUEST", state["request"])
    return _finish(state, state_file, orca, args.timeout, now, args.out)


def _load_state(state_file: Path) -> dict:
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise Done(EXIT_USAGE, f"控えのファイルを読めません: {e}")
    ok = (
        isinstance(state, dict)
        and all(isinstance(state.get(k), str) and state.get(k) for k in ("repo", "session", "marker"))
        and isinstance(state.get("before"), dict)
        and (state.get("request") is None or isinstance(state.get("request"), str))
        and (state.get("worktree") is None or isinstance(state.get("worktree"), str))
        and (state.get("child_before") is None or isinstance(state.get("child_before"), dict))
    )
    if not ok:
        raise Done(EXIT_USAGE, f"控えのファイルの形が違います: {state_file}")
    return state


def _collect(args: argparse.Namespace, env: Mapping[str, str], orca: Orca | None, now: Callable[[], float]) -> int:
    state_file = Path(args.state_file)
    state = _load_state(state_file)
    _check_out(args.out)
    orca = _orca(env, orca)
    _emit("SESSION", _session_ref(state["session"]))
    if state.get("request"):
        _emit("REQUEST", state["request"])
    _emit("MARKER", state["marker"])
    _emit("STATE_FILE", state_file)
    if _workspace(state):
        _emit("WORKTREE", _workspace(state))
    return _finish(state, state_file, orca, args.timeout, now, args.out)


def _close_command(args: argparse.Namespace, env: Mapping[str, str], orca: Orca | None) -> int:
    state_file = Path(args.state_file)
    state = _load_state(state_file)
    orca = _orca(env, orca)
    if not _workspace(state):
        _emit("CLEANUP", "none")
        _emit("RESULT", RESULTS[EXIT_OK])
        return EXIT_OK
    _emit("WORKTREE", _workspace(state))
    code = EXIT_OK if _close(state, state_file, orca) else EXIT_FAILED
    _emit("RESULT", RESULTS[code])
    return code


def _quota(env: Mapping[str, str], orca: Orca | None) -> int:
    orca = _orca(env, orca)
    try:
        limits = _rate_limits(orca)
    except orca_cli.OrcaError as e:
        # 読めないときは CODEX_STATE=unknown として出す
        print(f"account list を読めません: {e}", file=sys.stderr)
        limits = {}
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
        if e.code == 0:
            return EXIT_OK
        _emit("RESULT", RESULTS[EXIT_USAGE])
        return EXIT_USAGE
    try:
        if args.command == "quota":
            return _quota(env, orca)
        if args.command == "ask":
            return _ask(args, env, orca, now, cwd or Path.cwd())
        if args.command == "close":
            return _close_command(args, env, orca)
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
