#!/usr/bin/env python3
"""option_check.py — 見た目の案の HTML を取り出し、比較のページに載せられるかを検査する。

使い方（Windows では python3 の代わりに python で打つ）:
  python3 option_check.py <入力> --out <HTML の書き出し先> [--text-file <必ず含む文言の一覧>] [--raw]
      入力が Markdown（Codex の返事など）なら ```html のブロックを取り出す。--raw なら入力をそのまま HTML とみなす。
      満たさない条件ごとに NG=<理由> を出して終了 1、すべて満たせば OK を出して終了 0。
      取り出した HTML は、検査の結果によらず --out に書く（ブロックが 1 つのときだけ）。

検査する条件:
  - HTML のブロックがちょうど 1 つ
  - <script> とイベントハンドラ（onclick= など）が無い
  - src・href・url()・@import が、http:・https:・// で始まる外部を読まない（data: はよい）
  - --text-file の各行（空行を除く）が HTML の中にある

Claude 案と Codex 案の両方に、同じ条件で使う。満たさない案は黙って直さない。
標準ライブラリだけを使い、Linux・macOS・Windows で動く。
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

BLOCK = re.compile(r"^```html[ \t]*\r?\n(.*?)\r?\n```[ \t]*$", re.DOTALL | re.MULTILINE | re.IGNORECASE)
SCRIPT = re.compile(r"<\s*script\b", re.IGNORECASE)
HANDLER = re.compile(r"<[^>]*\son[a-z]+\s*=", re.IGNORECASE)
EXTERNAL = re.compile(
    r"""(?:\b(?:src|href)\s*=\s*["']?|url\(\s*["']?|@import\s+["'])\s*(?:https?:|//)""",
    re.IGNORECASE,
)


def extract_blocks(text: str) -> list[str]:
    return [m.group(1) for m in BLOCK.finditer(text)]


def problems(html: str, texts: list[str]) -> list[str]:
    found = []
    if SCRIPT.search(html):
        found.append("<script> がある")
    if HANDLER.search(html):
        found.append("イベントハンドラ（on…=）がある")
    if EXTERNAL.search(html):
        found.append("外部のファイルを読んでいる")
    found.extend(f"文言が無い: {t}" for t in texts if t not in html)
    return found


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="option_check.py")
    parser.add_argument("source")
    parser.add_argument("--out", required=True)
    parser.add_argument("--text-file")
    parser.add_argument("--raw", action="store_true")
    args = parser.parse_args(argv)

    text = Path(args.source).read_text(encoding="utf-8-sig")
    texts = []
    if args.text_file:
        texts = [line.strip() for line in Path(args.text_file).read_text(encoding="utf-8-sig").splitlines() if line.strip()]

    blocks = [text] if args.raw else extract_blocks(text)
    if len(blocks) != 1:
        print(f"NG=HTML のブロックが {len(blocks)} 個ある（1 個であること）")
        return 1
    html = blocks[0]
    Path(args.out).write_text(html, encoding="utf-8", newline="\n")
    found = problems(html, texts)
    for p in found:
        print(f"NG={p}")
    if found:
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
