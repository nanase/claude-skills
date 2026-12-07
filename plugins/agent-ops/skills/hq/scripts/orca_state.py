#!/usr/bin/env python3
"""orca_state.py — Orca に問い合わせて、HQ の子と HQ 自身の今の宛先を出す。orca.sh から呼ぶ。

使い方:
  orca_state.py status <保管先>
      HQ が返事のたびに流す。生きているハンドオフ（保管先の直下の *.md）ごとに、子の宛先と状態を出す。
      ハンドオフの session: が今の宛先と違えば、書き換えて ADDRESS_UPDATED を出す。
  orca_state.py find-hq [<HQ の宛先>]
      子が HQ を見失ったときに打つ。渡した宛先が今も Orca にあれば、それを HQ_TO として出す。
      無ければ、自分のワークスペースの親（HQ のワークスペース）で動くエージェントから探す。

宛先は Orca のセッション ID（orca_session_id:<id>）か、ターミナルのエージェントのハンドルである。
Claude Code の内部名・ref と違い、アカウントの切り替えや Orca の再起動・更新では変わらない。
変わったときも、子はワークスペースで、HQ は子の親のワークスペースで引き直せる。

status の出力（1 行 1 件）:
  HQ_TO=<宛先>                                  HQ 自身の宛先
  HQ_CHANGED=yes|no|first                       HQ の宛先が前回の status と違うか。前回値は <保管先>/.hq_to に残す
      yes は HQ が開き直されたなどで宛先が変わった。生きている子へ、新しい宛先を送る
  CHILD=<ハンドオフ> sid=<S番号> to=<宛先> state=<状態> pr=<#番号:状態|->
      状態は Orca が見たエージェントの状態で、working・done・waiting・blocked のどれか
      waiting と blocked は、子が人の応答（承認のダイアログなど）を待って止まっている
  ADDRESS_UPDATED=<ハンドオフ> <前の宛先> -> <今の宛先>   ハンドオフの session: を書き換えた
  QUEUED=<ハンドオフ> sid=<S番号>                まだ起動していない（worktree: が無い）
  CHILD_STOPPED=<ハンドオフ> worktree=<パス>     作業ツリーはあるが、エージェントが動いていない
  CHILD_STOPPED=<ハンドオフ> worktree=<パス> (作業ツリーが無い)
  CHILD_AMBIGUOUS=<ハンドオフ> to=<宛先>,<宛先>  作業ツリーにエージェントが複数いて、どれが子か決まらない
find-hq の出力:
  HQ_TO=<宛先> title=<チャット名>               HQ と決まった
  CANDIDATE=<宛先> title=<チャット名>            HQ の候補。名前が「HQ」で始まるものが無いときに出す
終了コード: 0 は出力どおり。1 は find-hq で候補が無い。3 は Orca への問い合わせに失敗した（何も書き換えない）。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ORCA = os.environ.get("ORCA_CLI_COMMAND", "")


def orca(*args: str) -> dict:
    """Orca CLI を --json で打ち、result を返す。失敗したら終了 3 で止まる。"""
    try:
        out = subprocess.run([ORCA, *args, "--json"], capture_output=True, text=True, timeout=60)
        data = json.loads(out.stdout)
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as e:
        print(f"orca_state.py: orca {' '.join(args)} に失敗しました: {e}", file=sys.stderr)
        sys.exit(3)
    if not data.get("ok"):
        print(f"orca_state.py: orca {' '.join(args)} に失敗しました: {data.get('error')}", file=sys.stderr)
        sys.exit(3)
    return data["result"]


def workspaces() -> list[dict]:
    result = orca("worktree", "ps", "--limit", "10000")
    if result.get("truncated"):
        print("orca_state.py: ワークスペースの一覧が途中で切れました", file=sys.stderr)
        sys.exit(3)
    return result.get("worktrees", [])


def own_address() -> str:
    sid = os.environ.get("ORCA_AGENT_SESSION_ID", "")
    return f"orca_session_id:{sid}" if sid else ""


def read_front(path: Path) -> tuple[dict, list[str]]:
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    front: dict[str, str] = {}
    if lines and lines[0].strip() == "---":
        for line in lines[1:]:
            if line.strip() == "---":
                break
            key, sep, value = line.rstrip("\n").partition(": ")
            if sep:
                front[key] = value
            elif line.rstrip("\n").endswith(":"):
                front[line.rstrip("\n")[:-1]] = ""
    return front, lines


def write_field(path: Path, lines: list[str], key: str, value: str) -> None:
    """frontmatter の key を書き換える。無ければ閉じの --- の前に足す。"""
    out, in_front, done = [], False, False
    for i, line in enumerate(lines):
        if i == 0 and line.strip() == "---":
            in_front = True
        elif in_front and line.strip() == "---":
            if not done:
                out.append(f"{key}: {value}\n")
            in_front = False
        elif in_front and (line.startswith(f"{key}: ") or line.rstrip("\n") == f"{key}:"):
            out.append(f"{key}: {value}\n")
            done = True
            continue
        out.append(line)
    tmp = path.with_suffix(".tmp")
    tmp.write_text("".join(out), encoding="utf-8")
    tmp.replace(path)


def pr_label(row: dict) -> str:
    # worktree ps は番号と状態を持つ辞書で返す。版によっては番号だけのことがある
    pr = row.get("linkedPR")
    if isinstance(pr, dict):
        return f"#{pr.get('number')}:{pr.get('state')}"
    return f"#{pr}:-" if pr else "-"


def status(store: Path) -> None:
    rows = workspaces()
    by_path = {os.path.realpath(r["path"]): r for r in rows if r.get("path")}
    me = own_address()
    print(f"HQ_TO={me or 'unknown'}")
    if me:
        last = store / ".hq_to"
        before = last.read_text(encoding="utf-8").strip() if last.exists() else ""
        print(f"HQ_CHANGED={'first' if not before else 'no' if before == me else 'yes'}")
        last.write_text(me + "\n", encoding="utf-8")
    for path in sorted(store.glob("*.md")):
        front, lines = read_front(path)
        name, sid = path.name, front.get("sid", "-")
        tree = front.get("worktree", "")
        if not tree:
            print(f"QUEUED={name} sid={sid}")
            continue
        if not os.path.isdir(tree):
            print(f"CHILD_STOPPED={name} worktree={tree} (作業ツリーが無い)")
            continue
        row = by_path.get(os.path.realpath(tree))
        agents = [a for a in (row or {}).get("agents", []) if a.get("address") and a.get("address") != me]
        if not agents:
            print(f"CHILD_STOPPED={name} worktree={tree}")
            continue
        recorded = front.get("session", "")
        match = [a for a in agents if a["address"] == recorded]
        if not match and len(agents) > 1:
            print(f"CHILD_AMBIGUOUS={name} to={','.join(a['address'] for a in agents)}")
            continue
        agent = (match or agents)[0]
        if agent["address"] != recorded:
            write_field(path, lines, "session", agent["address"])
            print(f"ADDRESS_UPDATED={name} {recorded or '(空)'} -> {agent['address']}")
        print(f"CHILD={name} sid={sid} to={agent['address']} state={agent.get('state', '-')} pr={pr_label(row)}")


def title_of(agent: dict) -> str:
    return (agent.get("displayName") or agent.get("conversationName") or "").replace("\n", " ")


def find_hq(given: str) -> None:
    if given.startswith("orca_session_id:"):
        try:
            out = subprocess.run([ORCA, "agent", "show", given.split(":", 1)[1], "--json"],
                                 capture_output=True, text=True, timeout=60)
            if json.loads(out.stdout).get("ok"):
                print(f"HQ_TO={given} title=-")
                return
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            pass
    current = orca("worktree", "current").get("worktree", {})
    parent = current.get("parentWorktreeId")
    if not parent:
        print("orca_state.py: このワークスペースに親がありません。HQ の子として起動されていません", file=sys.stderr)
        sys.exit(1)
    row = next((r for r in workspaces() if r.get("worktreeId") == parent), None)
    me = own_address()
    agents = [a for a in (row or {}).get("agents", []) if a.get("address") and a.get("address") != me]
    hq = [a for a in agents if title_of(a).startswith("HQ")]
    if len(hq) == 1:
        print(f"HQ_TO={hq[0]['address']} title={title_of(hq[0])}")
        return
    for a in hq or agents:
        print(f"CANDIDATE={a['address']} title={title_of(a)}")
    if not (hq or agents):
        sys.exit(1)


def main() -> None:
    if not ORCA:
        print("orca_state.py: ORCA_CLI_COMMAND が空です。Orca の中で打ってください", file=sys.stderr)
        sys.exit(2)
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "status" and len(sys.argv) == 3:
        status(Path(sys.argv[2]))
    elif cmd == "find-hq":
        find_hq(sys.argv[2] if len(sys.argv) > 2 else "")
    else:
        print("使い方: orca_state.py status <保管先> | find-hq [<HQ の宛先>]", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
