#!/usr/bin/env python3
"""blind.py — 見た目の案の並び順とラベルをランダムに決め、作者が分からない名前で写す。

使い方（Windows では python3 の代わりに python で打つ）:
  python3 blind.py assign --state <控え> --out-dir <ページの置き場> --option <作者>=<案のパス> [--option ...]
      並び順をランダムに決め、案を <ページの置き場>/a.html・b.html… へ写し、A=<写した先>… を出す。
      作者と元のパスは出さない。元のファイル名から作者が分かるためである。
      控えが既にあれば、新しく割り当てない。作者の組が控えと同じなら、同じラベルのまま元のパスを
      差し替えて写し直す（案を直して再公開するとき）。作者の組が違えば止める。
  python3 blind.py reveal --state <控え>
      人が選んだ後に、A=<作者> の形で作者を出す。

控えは JSON で、{"A": {"author": ..., "source": ..., "file": ...}, ...} の形である。セッションの一時フォルダに置く。
終了コードは 0 が成功、2 が引数の誤り・案のファイルが無い・作者の組が控えと違う、である。
標準ライブラリだけを使い、Linux・macOS・Windows で動く。
"""
from __future__ import annotations

import argparse
import json
import random
import shutil
import string
import sys
from pathlib import Path

EXIT_USAGE = 2


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="blind.py")
    sub = parser.add_subparsers(dest="command", required=True)
    assign = sub.add_parser("assign")
    assign.add_argument("--state", required=True)
    assign.add_argument("--out-dir", required=True)
    assign.add_argument("--option", action="append", required=True)
    reveal = sub.add_parser("reveal")
    reveal.add_argument("--state", required=True)
    return parser


def _options(values: list[str]) -> dict[str, Path]:
    sources: dict[str, Path] = {}
    for value in values:
        author, sep, path = value.partition("=")
        if not sep or not author or not path:
            raise ValueError(f"--option は <作者>=<パス> の形で渡してください: {value}")
        if author in sources:
            raise ValueError(f"同じ作者が 2 回あります: {author}")
        if not Path(path).is_file():
            raise ValueError(f"案のファイルがありません: {path}")
        sources[author] = Path(path)
    if len(sources) > len(string.ascii_uppercase):
        raise ValueError("案が多すぎます")
    return sources


def _assign(state: Path, out_dir: Path, values: list[str], rng: random.Random | None) -> dict:
    sources = _options(values)
    if state.exists():
        saved = json.loads(state.read_text(encoding="utf-8"))
        if {v["author"] for v in saved.values()} != set(sources):
            raise ValueError("作者の組が控えと違います。新しく比べるなら、別の控えを使ってください")
        labels = {v["author"]: label for label, v in saved.items()}
    else:
        authors = list(sources)
        (rng or random.SystemRandom()).shuffle(authors)
        labels = {author: label for label, author in zip(string.ascii_uppercase, authors)}
    if not out_dir.is_dir():
        raise ValueError(f"ページの置き場がありません: {out_dir}")
    saved = {}
    for author, label in labels.items():
        source = sources[author]
        target = out_dir / f"{label.lower()}{source.suffix or '.html'}"
        shutil.copyfile(source, target)
        saved[label] = {"author": author, "source": str(source), "file": str(target)}
    state.write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding="utf-8")
    return saved


def main(argv: list[str], rng: random.Random | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else EXIT_USAGE
    state = Path(args.state)
    try:
        if args.command == "reveal":
            saved = json.loads(state.read_text(encoding="utf-8"))
        else:
            saved = _assign(state, Path(args.out_dir), args.option, rng)
    except (OSError, ValueError, KeyError, AttributeError) as e:
        print(f"blind.py: {e}", file=sys.stderr)
        return EXIT_USAGE
    key = "author" if args.command == "reveal" else "file"
    for label in sorted(saved):
        print(f"{label}={saved[label][key]}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
