#!/usr/bin/env python3
"""tasks.py — HQ が持つタスクの一覧を読み書きする。ledger.sh から呼ぶ。手で打たない。

タスクは <保管先>/tasks/<台帳名>/T12.md に 1 件 1 ファイルで持つ。ledger/ の下に置かないのは、
見張り（watch.sh）と前からある Orca のパネルが、知らない種類の項目を数えないようにするためである。

frontmatter の欄:
  id・kind（task）・title・state・created
  parent    1 つ上のタスクの番号。無ければいちばん上
  sessions  担当する子の S番号。空白区切りで、いくつでも持てる
  ended     片付けた子の S番号。sessions のすべてが入っても、完了とは限らない
  steps     段階の名前を並べた JSON。下のタスクは、いちばん近い上の steps を使う
  step      今の段階。steps が無いタスクでは、自由な文
  stepped   step を書いた時刻（UNIX 秒）
state は open・done・drop（取り消し）のどれか。作業中か待機中かは書かない。Orca のパネルが子の状態から決める。
下にタスクを持つものは、状態も段階も担当も持たない。

書き込みは ledger.sh が 1 つずつ通す。途中で失敗したら、その回に足した分をすべて消す。
終了コード: 0 は成功。2 は引数か入力の誤りで、何も書き換えていない。
"""
from __future__ import annotations

import json
import os
import re
import signal
import sys
import tempfile
import time
from pathlib import Path

STORE = Path(os.environ["HQ_STORE"])
TITLE_MAX = 200
STEP_MAX = 40
STEPS_MAX = 12
DEPTH_MAX = 5
TASKS_MAX = 500


def die(message: str) -> None:
    print(f"ledger.sh: {message}", file=sys.stderr)
    sys.exit(2)


def number(task_id: str) -> int:
    return int(task_id[1:])


def write_atomic(path: Path, text: str) -> None:
    """書きかけを Orca のパネルに読ませないよう、書き終えてから名前を付ける。"""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as out:
            out.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class Task:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.fields: dict[str, str] = {}
        # 壊れた文字が混ざっていても、ほかのタスクの操作を止めず、元のバイトのまま書き戻す
        lines = path.read_text(encoding="utf-8", errors="surrogateescape").splitlines()
        if lines and lines[0] == "---":
            for line in lines[1:]:
                if line == "---":
                    break
                key, sep, value = line.partition(": ")
                if sep:
                    self.fields[key] = value
        self.id = path.stem

    def get(self, key: str) -> str:
        return self.fields.get(key, "")

    @property
    def state(self) -> str:
        return self.get("state") or "open"

    @property
    def sessions(self) -> list[str]:
        return self.get("sessions").split()

    @property
    def ended(self) -> list[str]:
        return self.get("ended").split()

    @property
    def steps(self) -> list[str]:
        try:
            value = json.loads(self.get("steps") or "[]")
        except json.JSONDecodeError:
            return []
        return [x for x in value if isinstance(x, str)] if isinstance(value, list) else []

    def save(self, **fields: str | None) -> None:
        for key, value in fields.items():
            if value:
                self.fields[key] = value
            else:
                self.fields.pop(key, None)
        write_atomic(self.path, render(self.fields))


def render(fields: dict[str, str]) -> str:
    return "---\n" + "".join(f"{k}: {v}\n" for k, v in fields.items()) + "---\n"


class Book:
    """台帳 1 つぶんのタスク。"""

    def __init__(self, name: str) -> None:
        self.dir = STORE / "tasks" / name
        self.tasks: dict[str, Task] = {}
        paths = [p for p in self.dir.glob("T*.md") if re.fullmatch(r"T[0-9]+", p.stem)]
        for path in sorted(paths, key=lambda p: number(p.stem)):
            self.tasks[path.stem] = Task(path)

    def find(self, task_id: str) -> Task:
        if not re.fullmatch(r"T[0-9]+", task_id):
            die(f"タスクの番号は T12 の形で渡してください（現在: {task_id}）")
        if task_id not in self.tasks:
            die(f"{task_id} は台帳にありません。ledger.sh list task で確かめてください")
        return self.tasks[task_id]

    def children(self, parent: str) -> list[Task]:
        """すぐ下のタスク。親が台帳に無いものは、いちばん上に置く。"""
        found = [t for t in self.tasks.values() if (t.get("parent") if t.get("parent") in self.tasks else "") == parent]
        return sorted(found, key=lambda t: number(t.id))

    def leaf(self, task_id: str) -> Task:
        """作業の単位になる、開いているタスク。"""
        task = self.find(task_id)
        if self.children(task_id):
            die(f"{task_id} は下にタスクを持つまとまりです。下のタスクの番号を渡してください")
        if task.state != "open":
            label = "完了" if task.state == "done" else "取り消し"
            die(f"{task_id} は{label}にしてあります。やり直すなら、先に ledger.sh set {task_id} open を打ってください")
        if self.dropped(task_id):
            up = next(t.id for t in self.above(task_id) if t.state == "drop")
            die(f"{task_id} の上の {up} は取り消しにしてあります。やり直すなら、先に ledger.sh set {up} open を打ってください")
        return task

    def above(self, task_id: str) -> list[Task]:
        """自分から上へたどった並び。"""
        out: list[Task] = []
        while task_id in self.tasks and self.tasks[task_id] not in out:
            out.append(self.tasks[task_id])
            task_id = self.tasks[task_id].get("parent")
        return out

    def steps_of(self, task_id: str) -> list[str]:
        return next((t.steps for t in self.above(task_id) if t.steps), [])

    def dropped(self, task_id: str) -> bool:
        return any(t.state == "drop" for t in self.above(task_id))

    def of_session(self, sid: str) -> list[Task]:
        """その子が担当する、開いているタスク。"""
        return [t for t in self.tasks.values() if sid in t.sessions and t.state == "open" and not self.children(t.id) and not self.dropped(t.id)]


def check_text(what: str, value: object, limit: int) -> str:
    if not isinstance(value, str) or not value.strip():
        die(f"{what}が空か、文字列ではありません: {json.dumps(value, ensure_ascii=False)}")
    if any(ord(c) < 32 or c in "\x7f\x85\u2028\u2029" for c in value):
        die(f"{what}に改行や制御文字を入れないでください: {json.dumps(value, ensure_ascii=False)}")
    if len(value) > limit:
        die(f"{what}は {limit} 文字までです: {value}")
    return value.strip()


def check_steps(what: str, value: object) -> list[str]:
    if not isinstance(value, list) or len(value) < 2:
        die(f"{what}は 2 つ以上の配列で書いてください")
    if len(value) > STEPS_MAX:
        die(f"{what}は {STEPS_MAX} 個までです")
    steps = [check_text(f"{what}の段階", x, STEP_MAX) for x in value]
    if len(set(steps)) != len(steps):
        die(f"{what}に同じ名前の段階があります")
    return steps


def check_step(what: str, step: object, steps: list[str]) -> str:
    text = check_text(f"{what}の段階", step, STEP_MAX)
    if steps and text not in steps:
        die(f"{what}の段階「{text}」がありません。使えるのは {'・'.join(steps)} です")
    return text


def live_sessions() -> set[str]:
    """保管先に残っているハンドオフの S番号。"""
    out = set()
    for path in STORE.glob("*.md"):
        try:
            out.add(Task(path).get("sid"))
        except (OSError, UnicodeDecodeError):
            continue
    return out


KEYS = {"title", "steps", "session", "step", "done", "tasks"}


def plan(book: Book, nodes: object, parent: str) -> list[dict]:
    """渡された木をすべて確かめ、書き込む順（親が先）に並べる。1 つでも誤りがあれば、ここで止まる。"""
    out: list[dict] = []
    live = live_sessions()
    depth0 = len(book.above(parent))

    def walk(items: object, up: int | str, where: str, steps: list[str], depth: int, taken: set[str]) -> None:
        if not isinstance(items, list) or not items:
            die(f"{where or 'いちばん上'}には、タスクを 1 つ以上の配列で書いてください")
        if depth > DEPTH_MAX:
            die(f"{where}の下が深すぎます。入れ子は {DEPTH_MAX} 段までです")
        for item in items:
            node = {"title": item} if isinstance(item, str) else item
            if not isinstance(node, dict):
                die(f"タスクは、見出しの文字列か title のあるオブジェクトで書いてください: {json.dumps(item, ensure_ascii=False)}")
            title = check_text("見出し（title）", node.get("title"), TITLE_MAX)
            here = f"「{title}」"
            unknown = sorted(set(node) - KEYS)
            if unknown:
                die(f"{here}に知らない欄があります: {'・'.join(unknown)}（使えるのは {'・'.join(sorted(KEYS))}）")
            if title in taken:
                die(f"{here}が同じ所に 2 つあるか、すでに登録されています")
            taken.add(title)
            own = check_steps(f"{here}の steps", node["steps"]) if "steps" in node else []
            entry: dict = {"up": up, "title": title, "steps": own}
            out.append(entry)
            if len(out) > TASKS_MAX:
                die(f"一度に足せるのは {TASKS_MAX} 件までです")
            index = len(out) - 1
            if "tasks" in node:
                extra = sorted({"session", "step", "done"} & set(node))
                if extra:
                    die(f"{here}は下にタスクを持つので、{'・'.join(extra)} を書けません。下のタスクに書いてください")
                walk(node["tasks"], index, here, own or steps, depth + 1, set())
                continue
            done = node.get("done", False)
            if not isinstance(done, bool):
                die(f"{here}の done は true か false で書いてください")
            sessions = node.get("session", [])
            sessions = [sessions] if isinstance(sessions, str) else sessions
            if not isinstance(sessions, list):
                die(f"{here}の session は、S12 の形か、その配列で書いてください")
            for sid in sessions:
                if not isinstance(sid, str) or not re.fullmatch(r"S[0-9]+", sid):
                    die(f"{here}の session は S12 の形で書いてください: {json.dumps(sid, ensure_ascii=False)}")
                if not done and sid not in live:
                    die(f"{here}の {sid} のハンドオフが保管先にありません。番号を確かめてください")
            if len(set(sessions)) != len(sessions):
                die(f"{here}の session に同じ番号があります")
            if done and "step" in node:
                die(f"{here}は done なので、step を書けません")
            entry["done"] = done
            entry["sessions"] = sessions
            if "step" in node:
                entry["step"] = check_step(here, node["step"], own or steps)

    taken = {t.get("title") for t in book.children(parent) if t.state != "drop"}
    walk(nodes, parent, f"{parent} " if parent else "", book.steps_of(parent), depth0 + 1, taken)
    return out


def write_plan(book: Book, entries: list[dict]) -> list[str]:
    """まとめて書く。途中で失敗したら、その回に足した分を消して、何も無かった状態に戻す。"""
    counter = STORE / "counters" / "T"
    counter.parent.mkdir(parents=True, exist_ok=True)
    book.dir.mkdir(parents=True, exist_ok=True)
    last = int(counter.read_text(encoding="utf-8").strip() or 0) if counter.exists() else 0
    # 数え直しの控えが消えていても、今ある番号とは重ねない
    last = max([last, *(number(p.stem) for p in (STORE / "tasks").glob("*/T*.md") if re.fullmatch(r"T[0-9]+", p.stem))])
    ids = [f"T{last + 1 + i}" for i in range(len(entries))]
    created = time.strftime("%F %H:%M %Z")
    placed: list[Path] = []
    try:
        for task_id, entry in zip(ids, entries):
            up = entry["up"]
            fields = {
                "id": task_id,
                "kind": "task",
                "title": entry["title"],
                "parent": ids[up] if isinstance(up, int) else up,
                "state": "done" if entry.get("done") else "open",
                "sessions": " ".join(entry.get("sessions", [])),
                "steps": json.dumps(entry["steps"], ensure_ascii=False) if entry["steps"] else "",
                "step": entry.get("step", ""),
                "stepped": str(int(time.time())) if entry.get("step") else "",
                "created": created,
            }
            # 全部を隠しファイルに書き終えてから、続けて名前を付ける。途中で止まっても、一部だけの一覧を残さない
            path = book.dir / f"{task_id}.md"
            hidden = book.dir / f".new.{task_id}"
            placed += [hidden, path]
            write_atomic(hidden, render({k: v for k, v in fields.items() if v}))
        write_atomic(counter, f"{last + len(ids)}\n")
        for task_id in ids:
            os.replace(book.dir / f".new.{task_id}", book.dir / f"{task_id}.md")
    except BaseException:
        for path in placed:
            path.unlink(missing_ok=True)
        raise
    return ids


def outline(book: Book, parent: str = "", show_all: bool = False, only: set[str] | None = None, level: int = 0) -> None:
    for task in book.children(parent):
        if task.state == "drop" and not show_all:
            continue
        below = [t for t in book.children(task.id)]
        inside = only is None or any(x in only for x in ids_below(book, task.id))
        if not inside:
            continue
        words = [task.id, task.get("title")]
        if below:
            leaves = [t for t in leaves_of(book, task.id)]
            words.append(f"{sum(t.state == 'done' for t in leaves)}/{len(leaves)}")
        else:
            if task.state == "done" and not show_all and only is None:
                continue
            words += task.sessions
            words.append({"done": "完了", "drop": ""}.get(task.state, task.get("step")))
        if task.state == "drop":
            words.append("取り消し")
        print("  " * level + "- " + " ".join(w for w in words if w))
        outline(book, task.id, show_all, only, level + 1)


def ids_below(book: Book, task_id: str) -> list[str]:
    return [task_id, *(x for t in book.children(task_id) for x in ids_below(book, t.id))]


def leaves_of(book: Book, task_id: str) -> list[Task]:
    """数えるタスク。取り消したものは入れない。"""
    task = book.tasks[task_id]
    if task.state == "drop":
        return []
    below = book.children(task_id)
    return [x for t in below for x in leaves_of(book, t.id)] if below else [task]


def can_hold(book: Book, task_id: str) -> None:
    """下にタスクを足せるか。"""
    task = book.find(task_id)
    if book.dropped(task_id):
        die(f"{task_id} は取り消しにしてあります")
    if not book.children(task_id) and (task.state == "done" or task.sessions or task.get("step")):
        die(f"{task_id} には担当か段階の記録があるため、下に足せません。同じ所に新しいタスクを足し、{task_id} は drop にしてください")


def add_tasks(book: Book, args: list[str]) -> None:
    """add tasks [--under T3] < JSON"""
    parent = ""
    if args[:1] == ["--under"] and len(args) == 2:
        parent = args[1]
        can_hold(book, parent)
    elif args:
        die(f"add tasks の引数が読めません: {args[0]}")
    try:
        nodes = json.loads(sys.stdin.read())
    except json.JSONDecodeError as e:
        die(f"標準入力を JSON として読めません（{e.lineno} 行目）: {e.msg}")
    ids = write_plan(book, plan(book, nodes, parent))
    outline(Book(book.dir.name), only=set(ids))


def add_task(book: Book, args: list[str]) -> None:
    """add task <まとまりの見出しか番号> [<タスク>...] [--steps a,b,c]"""
    steps: list[str] | None = None
    words: list[str] = []
    rest = list(args)
    while rest:
        word = rest.pop(0)
        if word == "--steps":
            if not rest:
                die("--steps には段階を「,」で区切って渡してください")
            steps = check_steps("--steps ", rest.pop(0).split(","))
        elif word.startswith("--"):
            die(f"add task の引数が読めません: {word}")
        else:
            words.append(word)
    if not words:
        die("見出しを渡してください")
    head, titles = words[0], words[1:]
    known = book.tasks.get(head)
    if known is None and re.fullmatch(r"T[0-9]+", head):
        die(f"{head} は台帳にありません。ledger.sh list task で確かめてください")
    if known is None and titles:
        same = [t for t in book.tasks.values() if t.get("title") == head and not book.dropped(t.id)]
        # 入れ子の中のまとまりも、見出しで指せる
        groups = [t for t in same if book.children(t.id)]
        if len(groups) > 1:
            die(f"見出しが「{head}」のまとまりが {len(groups)} つあります。T番号で指してください: {' '.join(t.id for t in groups)}")
        known = groups[0] if groups else next((t for t in same if t in book.children("")), None)
    if known:
        if not titles:
            die(f"{known.id} の下に足すタスクの見出しを渡してください")
        if steps:
            die(f"{known.id} はすでにあります。--steps は新しく作るときだけ使えます")
        can_hold(book, known.id)
        ids = write_plan(book, plan(book, titles, known.id))
    else:
        node: dict = {"title": head}
        if titles:
            node["tasks"] = titles
        if steps:
            node["steps"] = steps
        ids = write_plan(book, plan(book, [node], ""))
    outline(Book(book.dir.name), only=set(ids))


def check_link(book: Book, ids: list[str]) -> None:
    for task_id in ids:
        book.leaf(task_id)


def link(book: Book, sid: str, ids: list[str]) -> None:
    if not ids:
        die("結び付けるタスクの番号を渡してください")
    tasks = [book.leaf(x) for x in ids]
    for task in tasks:
        sessions = task.sessions if sid in task.sessions else [*task.sessions, sid]
        task.save(sessions=" ".join(sessions), ended=" ".join(x for x in task.ended if x != sid))


def unlink(book: Book, sid: str, ids: list[str]) -> None:
    if not ids:
        die("結び付けを外すタスクの番号を渡してください")
    tasks = [book.find(x) for x in ids]
    for task in tasks:
        if sid not in task.sessions:
            die(f"{task.id} は {sid} に結び付いていません")
    for task in tasks:
        task.save(sessions=" ".join(x for x in task.sessions if x != sid), ended=" ".join(x for x in task.ended if x != sid))


def target(book: Book, sid: str, task_id: str, step: str) -> list[Task]:
    """依頼や報告に付けた --task と --step の相手を決める。"""
    if task_id:
        task = book.leaf(task_id)
        if sid != "-" and sid not in task.sessions:
            die(f"{task_id} は {sid} に結び付いていません。先に ledger.sh link {sid} {task_id} を打ってください")
        found = [task]
    else:
        found = book.of_session(sid)
        if not found:
            die(f"{sid} に結び付いたタスクがありません。ledger.sh link {sid} <T番号> を打つか、--task で渡してください")
        if len(found) > 1:
            die(f"{sid} のタスクが {len(found)} 件あります。--task でどれかを渡してください: {' '.join(t.id for t in found)}")
    if step:
        check_step(found[0].id, step, book.steps_of(found[0].id))
    return found


def guess(book: Book, sid: str) -> None:
    """--step も --task も無い依頼の相手。1 件に決まれば番号を出し、決まらなければ知らせるだけにする。"""
    found = book.of_session(sid)
    if len(found) == 1:
        print(found[0].id)
    elif found:
        print(f"ledger.sh: {sid} のタスクが {len(found)} 件あるため、どのタスクの依頼かを記録していません。次からは --task で渡してください: {' '.join(t.id for t in found)}", file=sys.stderr)


def set_step(book: Book, task_id: str, step: str) -> None:
    task = book.leaf(task_id)
    task.save(step=check_step(task_id, step, book.steps_of(task_id)), stepped=str(int(time.time())))


def set_state(book: Book, task_id: str, state: str) -> None:
    task = book.find(task_id)
    if state not in ("open", "done", "drop"):
        die(f"タスクの状態は open・done・drop のどれかです（現在: {state}）")
    if state == "done" and book.children(task_id):
        die(f"{task_id} は下にタスクを持つまとまりです。下のタスクがすべて終わると、自動で完了になります")
    task.save(state=state)


def end_session(sid: str, merged: bool) -> None:
    """子の片付けで呼ぶ。PR のマージを確かめられた子の、1 件だけのタスクを完了にする。"""
    for folder in sorted((STORE / "tasks").glob("*/")):
        book = Book(folder.name)
        name = "" if folder.name == "main" else f"-l {folder.name} "
        found = book.of_session(sid)
        for task in found:
            ended = [*(x for x in task.ended if x != sid), sid]
            others = [x for x in task.sessions if x not in ended]
            reason = ""
            if not merged:
                reason = "PR のマージを確かめられませんでした"
            elif len(found) > 1:
                reason = f"{sid} のタスクが {len(found)} 件残っていて、どれが終わったか決まりません"
            elif others:
                reason = f"ほかの担当が残っています: {' '.join(others)}"
            task.save(ended=" ".join(ended), state="open" if reason else "done")
            if reason:
                print(f"TASK_OPEN={task.id} {task.get('title')}（{reason}。終わっていれば ledger.sh {name}set {task.id} done、やめたなら drop）")
            else:
                print(f"TASK_DONE={task.id} {task.get('title')}")


def unlinked(sid: str) -> None:
    """子の起動で呼ぶ。タスクの一覧があるのに、どれにも結び付いていない子を知らせる。"""
    books = [Book(p.name) for p in (STORE / "tasks").glob("*/")]
    if any(sid in t.sessions for b in books for t in b.tasks.values()):
        return
    names = [b.dir.name for b in books if any(t.state == "open" and not b.children(t.id) and not b.dropped(t.id) for t in b.tasks.values())]
    if names:
        name = "" if "main" in names else f"-l {names[0]} "
        print(f"TASK_NONE={sid}（どのタスクにも結び付いていません。ledger.sh {name}link {sid} <T番号> で結び付けられます）")


def main() -> None:
    # 中断されたときも、書きかけを消してから終わる
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    name, command, *args = sys.argv[1:]
    if command == "end":
        end_session(args[0], args[1] == "merged")
        return
    if command == "unlinked":
        unlinked(args[0])
        return
    book = Book(name)
    if command == "add-tasks":
        add_tasks(book, args)
    elif command == "add-task":
        add_task(book, args)
    elif command == "check-link":
        check_link(book, args)
    elif command == "link":
        link(book, args[0], args[1:])
    elif command == "unlink":
        unlink(book, args[0], args[1:])
    elif command == "target":
        print(target(book, *args)[0].id)
    elif command == "guess":
        guess(book, args[0])
    elif command == "step":
        set_step(book, *args)
    elif command == "state":
        set_state(book, *args)
    elif command == "list":
        if args not in ([], ["--all"]):
            die(f"list task の引数が読めません: {args[0]}")
        outline(book, show_all=bool(args))
    elif command == "show":
        print(book.find(args[0]).path.read_text(encoding="utf-8", errors="replace"), end="")


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    main()
