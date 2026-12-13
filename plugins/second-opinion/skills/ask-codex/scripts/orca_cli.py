"""orca_cli.py — Orca CLI を呼び、--json の出力から ask_codex.py が使う値を読み取る。

確かめた版は Orca 1.4.304 である。出力の形が変わったときは OrcaError を投げ、呼び出し側で止める。
"""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from typing import Mapping, Sequence


class OrcaError(Exception):
    """Orca CLI が失敗した、または予期しない形を返した。"""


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


def run_json(cli: str | Sequence[str], args: Sequence[str]) -> dict:
    argv = [cli] if isinstance(cli, str) else list(cli)
    try:
        proc = subprocess.run([*argv, *args, "--json"], capture_output=True, shell=False)
    except OSError as e:
        raise OrcaError(f"Orca CLI を起動できません: {e}") from e
    text = proc.stdout.decode("utf-8", errors="replace")
    try:
        doc = json.loads(text)
    except json.JSONDecodeError as e:
        head = text.strip()[:200] or proc.stderr.decode("utf-8", errors="replace").strip()[:200]
        raise OrcaError(f"JSON でない出力（終了 {proc.returncode}）: {head}") from e
    # agent wait は timed_out で終了 2 を返すが、JSON は ok: true である。終了コードでなく ok で見る。
    if not isinstance(doc, dict) or doc.get("ok") is not True:
        err = doc.get("error") if isinstance(doc, dict) else None
        if isinstance(err, dict):
            raise OrcaError(f"{err.get('code')}: {err.get('message')}")
        raise OrcaError(f"ok でない応答（終了 {proc.returncode}）")
    return doc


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


def codex_chat_in(doc: dict, session_id: str) -> bool:
    if session_id.startswith(SESSION_PREFIX):
        session_id = session_id[len(SESSION_PREFIX):]
    agents = _result(doc).get("agents")
    if not isinstance(agents, list):
        raise OrcaError("agent list の応答に agents が無い")
    return any(
        isinstance(a, dict)
        and a.get("orcaSessionId") == session_id
        and a.get("agent") == "codex"
        and a.get("kind") == "chat"
        for a in agents
    )
