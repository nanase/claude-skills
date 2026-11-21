#!/usr/bin/env python3
"""session_names.py — 生きているセッションごとに、内部名・セッション名・状態を並べて出す。

使い方:
  python3 session_names.py            生きているセッションをすべて出す
  python3 session_names.py <語>       <語> に当たるものだけ出す（例: S44・myapp-00・HQ 残タスクの一括対応）
  python3 session_names.py --self     このコマンドを打ったセッション自身だけ出す
  Windows では python3 の代わりに python（または py）で打つ。

<語> は、内部名かセッション名と完全に一致するか、セッション名の頭の語（空白の手前）と一致すると当たる。
空白は種類を問わず（ノーブレークスペースなども）普通の空白として比べる。
S4 で S42 や S43 は当たらない。

出力は 1 セッション 1 行で、内部名・セッション名・名付け元・状態をタブで区切る。
  myapp-00	HQ 残タスクの一括対応	rename	idle
  myapp-d1	S43 注文画面のデザイン差分	auto	waiting:permission prompt
名付け元は、セッション名を /rename で付けたなら rename、自動で付いた題なら auto、どちらも無ければ none。
状態は busy・idle・waiting のどれかで、waiting のときは何を待っているか（permission prompt・input needed など）を
添える。登録簿に状態を書かない古い版では - になる。
該当するセッションが無いときは何も出さず、終了コード 1 で終わる。

内部名は ListAgents に出る名前で、宛先に使う。人には見えない。セッション名は人の画面に出る名前である。
ref はどちらのファイルにも無いため、ListAgents で内部名と突き合わせて取る。ListAgents に無い内部名は、
閉じたセッションの残りとして扱う。pid の使い回しで閉じたセッションを生きていると誤るのを防げるのは、
/proc で開始時刻を照らせる Linux だけで、macOS・Windows ではこの突き合わせで弾く。

内部名と状態はセッションの登録簿（<設定>/sessions/<pid>.json）から、セッション名は会話の記録
（<設定>/projects/*/<セッション ID>.jsonl）の custom-title・ai-title から読む。<設定> は
CLAUDE_CONFIG_DIR、無ければ ~/.claude である。どちらのファイルの形式も Claude Code の内部仕様で、
版が上がると変わりうる。読めない行は飛ばす。
標準ライブラリだけを使い、Linux・macOS・Windows で動く。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# 会話の記録は数百 MB になる。後ろから区切って読む。
CHUNK = 1 << 20
# 題の行は custom-title・ai-title がまとめて書き足される。最後から数えてこの数の ai-title までに
# custom-title が無ければ、/rename されていないと見なして読むのをやめる。
AI_TITLES_TO_SCAN = 2


def config_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def pid_alive(pid: int) -> bool:
    if os.name == "nt":
        return _pid_alive_windows(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _pid_alive_windows(pid: int) -> bool:
    # Windows の os.kill は 0 を渡してもプロセスを終了させるため使えない。
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        # 権限の違うプロセスは開けないが、生きてはいる。POSIX の PermissionError と同じ扱いにする。
        return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED
    code = wintypes.DWORD()
    ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
    kernel32.CloseHandle(handle)
    return bool(ok) and code.value == 259  # STILL_ACTIVE


def same_process(entry: dict) -> bool:
    """pid が使い回されて別のプロセスを指していないか。確かめられるのは /proc がある Linux だけ。"""
    start = entry.get("procStart")
    stat = Path(f"/proc/{entry['pid']}/stat")
    if not start or not stat.exists():
        return True
    try:
        fields = stat.read_text().rsplit(")", 1)[1].split()
    except (OSError, IndexError):
        return True
    return len(fields) > 19 and fields[19] == str(start)  # 22 番目: 開始時刻


def live_sessions(base: Path) -> list[dict]:
    sessions = []
    for path in (base / "sessions").glob("*.json"):
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
            pid = int(entry["pid"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if entry.get("name") and pid_alive(pid) and same_process(entry):
            sessions.append(entry)
    return sorted(sessions, key=lambda e: e.get("startedAt", 0))


def status_of(entry: dict) -> str:
    status = entry.get("status")
    if not isinstance(status, str):
        return "-"
    waiting_for = entry.get("waitingFor")
    return f"{status}:{waiting_for}" if status == "waiting" and isinstance(waiting_for, str) else status


def title_of(base: Path, session_id: str) -> tuple[str, str]:
    """会話の記録から (セッション名, 名付け元) を返す。/rename の名前を自動の題より優先する。"""
    paths = list((base / "projects").glob(f"*/{session_id}.jsonl"))
    if not paths:
        return "", "none"
    auto, ai_seen, cleared = "", 0, False
    for line in reversed_lines(paths[0]):
        if not cleared and b'"custom-title"' in line:
            kind, name = field(line, "custom-title", "customTitle")
            if kind and name:
                return name, "rename"
            # 空の名前は、/rename の名前を消したことを表す。それより前の名前は使わない。
            cleared = kind
        elif b'"ai-title"' in line:
            kind, name = field(line, "ai-title", "aiTitle")
            if kind:
                auto = auto or name
                ai_seen += 1
                if ai_seen >= AI_TITLES_TO_SCAN:
                    break
    return (auto, "auto") if auto else ("", "none")


def reversed_lines(path: Path):
    """ファイルの行を後ろから順に返す。CHUNK を超える長い行は題の行ではないため、読み捨てる。"""
    with path.open("rb") as f:
        f.seek(0, os.SEEK_END)
        pos, rest = f.tell(), b""
        while pos > 0:
            size = min(CHUNK, pos)
            pos -= size
            f.seek(pos)
            lines = (f.read(size) + rest).split(b"\n")
            rest = lines.pop(0) if pos > 0 else b""
            if len(rest) > CHUNK:
                rest = b""
            yield from reversed(lines)


def field(line: bytes, kind: str, key: str) -> tuple[bool, str]:
    """種類が kind の行なら (True, key の値) を返す。会話の本文に同じ文字列が出てくる行は種類で弾く。"""
    try:
        entry = json.loads(line)
    except ValueError:
        return False, ""
    if not isinstance(entry, dict) or entry.get("type") != kind:
        return False, ""
    value = entry.get(key)
    return True, value if isinstance(value, str) else ""


def norm(text: str) -> str:
    """空白類（NBSP を含む）を普通の空白 1 つにそろえる。比べるときだけに使い、表示は元の名前のまま出す。"""
    return " ".join(text.split())


def matches(query: str, name: str, title: str) -> bool:
    query, name, title = norm(query), norm(name), norm(title)
    return query in (name, title) or title.split(" ", 1)[0] == query


def main() -> int:
    args = sys.argv[1:]
    base = config_dir()
    sessions = live_sessions(base)
    if args == ["--self"]:
        own = os.environ.get("CLAUDE_CODE_SESSION_ID")
        sessions = [e for e in sessions if e.get("sessionId") == own]
        args = []
    rows = []
    for entry in sessions:
        title, source = title_of(base, entry.get("sessionId", ""))
        if args and not any(matches(a, entry["name"], title) for a in args):
            continue
        rows.append(f"{entry['name']}\t{title}\t{source}\t{status_of(entry)}")
    if not rows:
        return 1
    sys.stdout.reconfigure(encoding="utf-8")
    print("\n".join(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
