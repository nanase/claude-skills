"""tree_state.py — Codex の前後で作業ツリーを比べ、書き換えに気付くための控えを取る。

比べるのは HEAD・git status・ステージ済みの差分・未ステージの差分・追跡していないファイルの中身である。
未追跡の対象は git ls-files が列挙するものに限る。無視されたファイルや列挙されない FIFO は見えない。パスと差分は bytes のまま扱い、改行の変換を受けない。
"""
from __future__ import annotations

import hashlib
import os
import stat
import subprocess
from pathlib import Path


class TreeStateError(Exception):
    """git が失敗した、またはコミットの無いリポジトリで比べられない。"""


def _git(repo: Path, *args: str) -> bytes:
    try:
        proc = subprocess.run(["git", *args], cwd=repo, capture_output=True, shell=False)
    except OSError as e:
        raise TreeStateError(f"git を起動できません: {e}") from e
    if proc.returncode != 0:
        message = proc.stderr.decode("utf-8", errors="replace").strip()
        raise TreeStateError(f"git {' '.join(args)} が失敗しました: {message}")
    return proc.stdout


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def toplevel(path: Path) -> Path:
    return Path(os.fsdecode(_git(path, "rev-parse", "--show-toplevel").rstrip(b"\r\n")))


def _entry_digest(path: Path) -> str:
    """追跡していないファイル 1 つのハッシュ。リンクは先を読まずリンクの中身を、ファイルは分割して読む。"""
    try:
        mode = path.lstat().st_mode
        if stat.S_ISLNK(mode):
            return "link:" + _digest(os.fsencode(os.readlink(path)))
        if not stat.S_ISREG(mode):
            raise TreeStateError(f"通常のファイルでもリンクでもないため比べられません: {path}")
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return "file:" + h.hexdigest()
    except OSError as e:
        raise TreeStateError(f"追跡していないファイルを読めません: {path}: {e}") from e


def snapshot(repo: Path) -> dict[str, str]:
    # サブフォルダから呼ばれても、作業ツリー全体を見る
    repo = toplevel(repo)
    try:
        head = _git(repo, "rev-parse", "--verify", "HEAD").decode("ascii").strip()
    except TreeStateError as e:
        raise TreeStateError(f"HEAD を取れません。コミットの無いリポジトリでは比べられません: {e}") from e
    untracked = hashlib.sha256()
    for raw in _git(repo, "ls-files", "--others", "--exclude-standard", "-z").split(b"\0"):
        if not raw:
            continue
        untracked.update(raw + b"\0" + _entry_digest(repo / os.fsdecode(raw)).encode("ascii") + b"\0")
    return {
        "head": head,
        "status": _digest(_git(repo, "status", "--porcelain=v1", "-z", "--untracked-files=all")),
        "staged": _digest(_git(repo, "diff", "--cached", "--binary", "--no-ext-diff", "--no-color")),
        "unstaged": _digest(_git(repo, "diff", "--binary", "--no-ext-diff", "--no-color")),
        "untracked": untracked.hexdigest(),
    }


def changed_keys(before: dict[str, str], after: dict[str, str]) -> list[str]:
    keys = ("head", "status", "staged", "unstaged", "untracked")
    return [k for k in keys if before.get(k) != after.get(k)]
