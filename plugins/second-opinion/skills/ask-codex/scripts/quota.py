"""quota.py — orca account list の rateLimits から、Codex を呼んでよいかを判定する。

状態は 3 つである。使える（usable）、枠不足（exhausted）、判定できない（unknown）。
判定できないときは、呼び出し側が自動では Codex を呼ばない。
"""
from __future__ import annotations

from datetime import datetime, tzinfo
from typing import Mapping

USABLE = "usable"
EXHAUSTED = "exhausted"
UNKNOWN = "unknown"

LIMIT_ENV = "SECOND_OPINION_CODEX_MAX_PERCENT"
DEFAULT_LIMIT = 95

WINDOWS = (("session", "SESSION", "5 時間枠"), ("weekly", "WEEKLY", "週枠"))


def max_percent(env: Mapping[str, str]) -> int:
    try:
        return int(env.get(LIMIT_ENV, DEFAULT_LIMIT))
    except ValueError:
        return DEFAULT_LIMIT


def _used(window: object) -> int | float | None:
    if not isinstance(window, dict):
        return None
    used = window.get("usedPercent")
    ok = isinstance(used, (int, float)) and not isinstance(used, bool) and used >= 0
    return used if ok else None


def judge(codex: dict | None, limit: int) -> tuple[str, str]:
    """Codex の状態と、人に見せる理由を返す。"""
    if not isinstance(codex, dict):
        return UNKNOWN, "Codex の使用率を取得できませんでした"
    if codex.get("status") != "ok" or codex.get("error"):
        return UNKNOWN, f"Codex の使用率を取得できませんでした（status={codex.get('status')}）"
    # 読めた枠のどれかが上限に達していれば、ほかの枠が欠けていても枠不足を優先する
    missing = []
    for key, _, label in WINDOWS:
        used = _used(codex.get(key))
        if used is None:
            missing.append(label)
        elif used >= limit:
            return EXHAUSTED, f"Codex の{label}が {used}% で、上限の {limit}% に達しています"
    if missing:
        return UNKNOWN, f"Codex の{'・'.join(missing)}の使用率がありません"
    return USABLE, "Codex の枠に余裕があります"


def _resets(window: object, tz: tzinfo | None) -> str:
    if not isinstance(window, dict) or not isinstance(window.get("resetsAt"), (int, float)):
        return "-"
    try:
        when = datetime.fromtimestamp(window["resetsAt"] / 1000, tz=tz)
        if tz is None:
            when = when.astimezone()
    except (OverflowError, OSError, ValueError):
        return "-"
    return when.strftime("%Y-%m-%d %H:%M")


def _one_line(value: object) -> str:
    return " ".join(str(value).split())


def format_lines(rate_limits: dict, limit: int, tz: tzinfo | None = None) -> list[str]:
    codex = rate_limits.get("codex") if isinstance(rate_limits, dict) else None
    state, reason = judge(codex, limit)
    lines = [f"CODEX_STATE={state}", f"CODEX_REASON={_one_line(reason)}"]
    for provider in ("codex", "claude"):
        data = rate_limits.get(provider) if isinstance(rate_limits, dict) else None
        data = data if isinstance(data, dict) else {}
        for key, name, _ in WINDOWS:
            used = _used(data.get(key))
            lines.append(f"{provider.upper()}_{name}_USED={'-' if used is None else used}")
            lines.append(f"{provider.upper()}_{name}_RESETS={_resets(data.get(key), tz)}")
    return lines
