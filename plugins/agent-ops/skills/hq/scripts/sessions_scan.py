#!/usr/bin/env python3
"""sessions_scan.py — セッションの登録ファイルを複数のフォルダから読み、生きているものを新しい順に出す。

使い方:
  python3 sessions_scan.py [--session-id <ID>] [--cwd <パス>] <登録のフォルダ>...

登録のフォルダは、Claude Code がセッションごとに <pid>.json を置く sessions/ である。
アカウントを切り替えると、同じセッションが別のフォルダにも見えることがある。
sessionId は切り替えても変わらないので、これで引く。

絞り込み:
  --session-id  この sessionId のものだけ
  --cwd         登録の cwd が、このパスと同じか、その配下のものだけ

出力は 1 セッション 1 行で、updatedAt の新しい順。タブ区切りで次の列を持つ。
  sessionId  updatedAt  pid  uds:<ソケット>  name  cwd
生きているとは、pid があり、開始時刻が /proc と一致し（Linux のみ）、ソケットのファイルがあること。
該当が無いときは何も出さず、終了コード 1 で終わる。引数の誤りは 2、想定外の失敗は 3。標準ライブラリだけを使う。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from session_names import pid_alive, same_process  # noqa: E402


def read_entries(dirs: list[Path]):
    for base in dirs:
        for path in base.glob("*.json"):
            try:
                entry = json.loads(path.read_text(encoding="utf-8"))
                entry["pid"] = int(entry["pid"])
            except FileNotFoundError:  # 検索中に登録が消えた。ほかの OSError（権限・I/O）は伝え、終了 3 にする
                continue
            except (ValueError, KeyError, TypeError):
                continue
            if (isinstance(entry, dict) and isinstance(entry.get("sessionId"), str) and entry["sessionId"]
                    and isinstance(entry.get("messagingSocketPath"), str) and entry["messagingSocketPath"]):
                yield entry


def is_live(entry: dict) -> bool:
    return pid_alive(entry["pid"]) and same_process(entry) and os.path.exists(entry["messagingSocketPath"])


def under(cwd: str, root: str) -> bool:
    root = root.rstrip("/")
    return cwd == root or cwd.startswith(root + "/")


def stamp(entry: dict) -> int:
    value = entry.get("updatedAt", entry.get("startedAt", 0))
    return value if isinstance(value, int) else 0


def clean(value: object) -> str:
    return " ".join(str(value).split())


def main(argv: list[str]) -> int:
    session_id = cwd = None
    dirs: list[Path] = []
    it = iter(argv)
    for arg in it:
        if arg == "--session-id":
            session_id = next(it, None)
        elif arg == "--cwd":
            cwd = next(it, None)
        else:
            dirs.append(Path(arg))
    if (session_id is None and "--session-id" in argv) or (cwd is None and "--cwd" in argv):
        print("sessions_scan.py: オプションの値がありません", file=sys.stderr)
        return 2
    rows = []
    for entry in read_entries(dirs):
        if session_id and entry["sessionId"] != session_id:
            continue
        if cwd and not under(str(entry.get("cwd", "")), cwd):
            continue
        if is_live(entry):
            rows.append(entry)
    # 同じ登録が複数のフォルダに見える（リンク・写し）。生きているものだけを新しい順に並べてから、
    # 同じ (sessionId, pid) は先頭（最新）の 1 件に絞る。先に読んだ古い・死んだ写しに負けないため
    rows.sort(key=stamp, reverse=True)
    seen: set[tuple[str, int]] = set()
    unique = []
    for entry in rows:
        key = (entry["sessionId"], entry["pid"])
        if key not in seen:
            seen.add(key)
            unique.append(entry)
    rows = unique
    if not rows:
        return 1
    rows.sort(key=stamp, reverse=True)
    sys.stdout.reconfigure(encoding="utf-8")
    for e in rows:
        print("\t".join([e["sessionId"], str(stamp(e)), str(e["pid"]), "uds:" + e["messagingSocketPath"],
                         clean(e.get("name", "")), clean(e.get("cwd", ""))]))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as error:  # 終了 1 は「生きているものが無い」だけを表す。想定外の失敗は 3 で返す
        print(f"sessions_scan.py: 予期しないエラー: {error}", file=sys.stderr)
        sys.exit(3)
