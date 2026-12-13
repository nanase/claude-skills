"""orca_cli.py — Orca CLI を呼び、--json の出力から ask_codex.py が使う値を読み取る。

確かめた版は Orca 1.4.304 である。出力の形が変わったときは OrcaError を投げ、呼び出し側で止める。
"""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from typing import Mapping, Sequence


class OrcaError(Exception):
    """Orca CLI が失敗した、または予期しない形を返した。読めた応答があれば doc に持つ。"""

    def __init__(self, message: str, doc: dict | None = None) -> None:
        super().__init__(message)
        self.doc = doc
        err = doc.get("error") if isinstance(doc, dict) else None
        self.code = err.get("code") if isinstance(err, dict) else None


class OrcaTimeout(OrcaError):
    """Orca CLI が時間内に戻らなかった。"""


@dataclass(frozen=True)
class Launch:
    kind: str
    session_id: str | None
    operation_id: str | None


@dataclass(frozen=True)
class Wait:
    status: str
    turn: str | None
    outcome: str | None


SESSION_PREFIX = "orca_session_id:"


def resolve_cli(env: Mapping[str, str]) -> str | None:
    # Orca が自分のセッションに渡す値だけを使う。Linux で素の orca を叩くと、
    # スクリーンリーダーの GNOME Orca が起動するため、推測しない。
    return env.get("ORCA_CLI_COMMAND") or None


def run_json(cli: str | Sequence[str], args: Sequence[str], timeout: float | None = None) -> dict:
    argv = [cli] if isinstance(cli, str) else list(cli)
    try:
        proc = subprocess.run([*argv, *args, "--json"], capture_output=True, shell=False, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise OrcaTimeout(f"Orca CLI が {timeout} 秒で戻りませんでした: {' '.join(args[:2])}") from e
    except OSError as e:
        raise OrcaError(f"Orca CLI を起動できません: {e}") from e
    try:
        text = proc.stdout.decode("utf-8")
    except UnicodeDecodeError as e:
        raise OrcaError(f"UTF-8 でない出力（終了 {proc.returncode}）") from e
    try:
        doc = json.loads(text)
    except json.JSONDecodeError as e:
        head = text.strip()[:200] or proc.stderr.decode("utf-8", errors="replace").strip()[:200]
        raise OrcaError(f"JSON でない出力（終了 {proc.returncode}）: {head}") from e
    if not isinstance(doc, dict) or doc.get("ok") is not True:
        err = doc.get("error") if isinstance(doc, dict) else None
        if isinstance(err, dict):
            raise OrcaError(f"{err.get('code')}: {err.get('message')}", doc)
        raise OrcaError(f"ok でない応答（終了 {proc.returncode}）", doc if isinstance(doc, dict) else None)
    # 確かめた例外は agent wait の timed_out（終了 2、ok: true）だけである。ほかの食い違いは失敗とみなす。
    if proc.returncode != 0 and not (list(args[:2]) == ["agent", "wait"] and proc.returncode == 2):
        raise OrcaError(f"ok なのに終了 {proc.returncode}: {' '.join(args[:2])}", doc)
    return doc


def retry_id(error: OrcaError, key: str) -> str | None:
    """失敗の応答の中から、やり直しに使う ID（requestId・operationId）を探す。"""

    def walk(node: object) -> str | None:
        if isinstance(node, dict):
            value = node.get(key)
            if isinstance(value, str) and value:
                return value
            node = list(node.values())
        if isinstance(node, list):
            for child in node:
                found = walk(child)
                if found:
                    return found
        return None

    return walk(error.doc)


def _result(doc: dict) -> dict:
    result = doc.get("result")
    if not isinstance(result, dict):
        raise OrcaError("result が無い応答")
    return result


def _str_or_none(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def parse_launch(doc: dict) -> Launch:
    result = _result(doc)
    outcome = result.get("outcome")
    if not isinstance(outcome, dict) or not isinstance(outcome.get("kind"), str):
        raise OrcaError("agent launch の応答に outcome.kind が無い")
    return Launch(outcome["kind"], _str_or_none(outcome.get("sessionId")), _str_or_none(result.get("operationId")))


def parse_send(doc: dict) -> str:
    receipt = _result(doc).get("receipt")
    request_id = receipt.get("requestId") if isinstance(receipt, dict) else None
    if not isinstance(request_id, str) or not request_id:
        raise OrcaError("agent send の応答に requestId が無い")
    return request_id


def parse_wait(doc: dict) -> Wait:
    result = _result(doc)
    status = result.get("status")
    if not isinstance(status, str):
        raise OrcaError("agent wait の応答に status が無い")
    return Wait(status, _str_or_none(result.get("turn")), _str_or_none(result.get("outcome")))


def send_session(doc: dict) -> str | None:
    """agent send の受付票にある orcaSessionId を返す。"""
    receipt = _result(doc).get("receipt")
    return _str_or_none(receipt.get("orcaSessionId")) if isinstance(receipt, dict) else None


def wait_ids(doc: dict) -> tuple[str | None, str | None]:
    """agent wait の応答にある requestId と orcaSessionId を返す。"""
    result = _result(doc)
    return _str_or_none(result.get("requestId")), _str_or_none(result.get("orcaSessionId"))


def find_reply(doc: dict, marker: str) -> str | None:
    """最後の空でない行が目印と一致する、いちばん新しい Codex の返事を、目印の行を除いて返す。"""
    entries = _result(doc).get("entries")
    if not isinstance(entries, list):
        raise OrcaError("agent read の応答に entries が無い")
    for entry in reversed(entries):
        if not isinstance(entry, dict) or entry.get("kind") != "message" or entry.get("role") != "assistant":
            continue
        lines = str(entry.get("text", "")).splitlines()
        while lines and not lines[-1].strip():
            lines.pop()
        if lines and lines[-1].strip() == marker:
            body = lines[:-1]
            while body and not body[-1].strip():
                body.pop()
            return "\n".join(body)
    return None


def has_codex(doc: dict) -> bool:
    agents = _result(doc).get("agents")
    return isinstance(agents, list) and any(isinstance(a, dict) and a.get("id") == "codex" for a in agents)


def codex_chat_path(doc: dict, session_id: str) -> str | None:
    """agent list の中から Codex のチャットを探し、その作業ツリーのパスを返す。無ければ None を返す。"""
    if session_id.startswith(SESSION_PREFIX):
        session_id = session_id[len(SESSION_PREFIX):]
    agents = _result(doc).get("agents")
    if not isinstance(agents, list):
        raise OrcaError("agent list の応答に agents が無い")
    for a in agents:
        if (
            isinstance(a, dict)
            and a.get("orcaSessionId") == session_id
            and a.get("agent") == "codex"
            and a.get("kind") == "chat"
        ):
            # worktreeId は <repoId>::<パス> の形である
            worktree_id = a.get("worktreeId")
            if not isinstance(worktree_id, str) or "::" not in worktree_id:
                raise OrcaError("agent list の応答に worktreeId が無い")
            return worktree_id.split("::", 1)[1]
    return None


def parse_worktree(doc: dict) -> str:
    """worktree create の応答から、作った作業ツリーのパスを返す。"""
    worktree = _result(doc).get("worktree")
    path = worktree.get("path") if isinstance(worktree, dict) else None
    if not isinstance(path, str) or not path:
        raise OrcaError("worktree create の応答に worktree.path が無い")
    return path


def transcript(doc: dict) -> str:
    """agent read の応答を Markdown にする。発言は役割の見出しを付け、ツールの呼び出しは 1 行にまとめる。"""
    entries = _result(doc).get("entries")
    if not isinstance(entries, list):
        raise OrcaError("agent read の応答に entries が無い")
    blocks: list[str] = []
    tools: list[str] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if entry.get("kind") == "tool":
            # ツールの呼び出しには本文が無く、名前と状態だけがある
            tools.append(f"- ツール {entry.get('name', '?')}（{entry.get('state', '?')}）\n")
            continue
        if tools:
            blocks.append("".join(tools))
            tools = []
        blocks.append(f"## {entry.get('role', entry.get('kind', '?'))}\n\n{str(entry.get('text', '')).rstrip()}\n")
    if tools:
        blocks.append("".join(tools))
    return "\n".join(blocks)
