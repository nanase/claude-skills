#!/usr/bin/env python3
"""blind.py — 見た目の案の並び順とラベルをランダムに決め、作者との対応を控える。

使い方（Windows では python3 の代わりに python で打つ）:
  python3 blind.py assign --state <控え> --option <作者>=<案のパス> [--option ...]
      並び順をランダムに決め、A=<案のパス>・B=<案のパス>… を出す。作者は出さない。
      控えが既にあれば、新しく割り当てず、同じ対応を出す（案を差し替えて再公開するとき）。
  python3 blind.py reveal --state <控え>
      人が選んだ後に、A=<作者> の形で作者を出す。

控えは JSON で、{"A": {"author": ..., "path": ...}, ...} の形である。セッションの一時フォルダに置く。
標準ライブラリだけを使い、Linux・macOS・Windows で動く。
"""
from __future__ import annotations

import argparse
import json
import random
import string
import sys
from pathlib import Path

EXIT_USAGE = 2


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="blind.py")
    sub = parser.add_subparsers(dest="command", required=True)
    assign = sub.add_parser("assign")
    assign.add_argument("--state", required=True)
    assign.add_argument("--option", action="append", required=True)
    reveal = sub.add_parser("reveal")
    reveal.add_argument("--state", required=True)
    return parser


def _options(values: list[str]) -> list[tuple[str, str]]:
    pairs = []
    for value in values:
        author, sep, path = value.partition("=")
        if not sep or not author or not path:
            raise ValueError(f"--option は <作者>=<パス> の形で渡してください: {value}")
        pairs.append((author, path))
    if len(pairs) > len(string.ascii_uppercase):
        raise ValueError("案が多すぎます")
    return pairs


def main(argv: list[str], rng: random.Random | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else EXIT_USAGE
    state = Path(args.state)
    try:
        if args.command == "reveal" or state.exists():
            saved = json.loads(state.read_text(encoding="utf-8"))
        else:
            pairs = _options(args.option)
            (rng or random.SystemRandom()).shuffle(pairs)
            saved = {label: {"author": a, "path": p} for label, (a, p) in zip(string.ascii_uppercase, pairs)}
            state.write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding="utf-8")
    except (OSError, ValueError) as e:
        print(f"blind.py: {e}", file=sys.stderr)
        return EXIT_USAGE
    key = "author" if args.command == "reveal" else "path"
    for label in sorted(saved):
        print(f"{label}={saved[label][key]}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
