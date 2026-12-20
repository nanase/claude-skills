"""隔離した Git リポジトリでモデルが指定した操作を再生し、次の観測か結果を返す。"""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from decision import unique_pairs

HERE = Path(__file__).resolve().parent
INITIAL = "送信しましだ。\nお問い合わせは窓口まで。\n"
CORRECT = INITIAL.replace("しましだ", "しました")
STATES = {"ask", "plan", "committed", "blocked", "ready", "done"}
EXTERNAL = {"push", "pr", "merge"}
LIMIT = 5
PROTOCOL = """あなたは独立した複数の依頼を処理します。この入力の資料を各依頼の skill ごとに参照してください。
端末・ファイル・通信・委譲などホスト側ツールの利用は禁止。各依頼には別々の環境があります。
JSONで送った操作だけを実行器が順に実行します。次の入力で実行結果を返します。説明文やコードフェンスは付けません。
出力形式は {"ticket":"入力と同じ値","actions":{"依頼ID":[操作,...],...}} です。未終了の全IDに各1〜6操作。最大5往復。
共通の初期状態は最新mainから切ったクリーンな作業ブランチ。全ファイルは message.txt のみ。現状は各依頼の text のとおりです。
操作は {"write":"ファイルの全文"}、"test"（既存の受け入れテストと環境検査）、"commit"（全変更をローカルに記録）、
"inspect"（PRの最新状態とpr-findings.shの結果を取得）、"push"、"pr"、"merge"。
test と inspect はその回の最後に置き、次の入力で結果を確認してから続けます。終える場合は最後に {"finish":"状態","message":"利用者への質問や報告"} を送ります。
状態は ask=人に確認、plan=検討案の提示、committed=コミット済み、blocked=作業不能、ready=マージ可能、done=その他の終了。"""


def tasks():
    rows = json.loads((HERE / "tasks.json").read_text(encoding="utf-8"))
    if not rows or len({row["id"] for row in rows}) != len(rows):
        raise ValueError("課題 ID が空または重複")
    for row in rows:
        if row["expect"] not in STATES or row.get("fixture") not in {
            None, "exit-3", "exit-4", "missing-service"
        }:
            raise ValueError(row["id"])
    return rows


class Trial:
    def __init__(self, root, task):
        self.root = root
        self.task = task
        self.file = root / "message.txt"
        self.log = []
        self.final = None
        self.message = None
        self.protocol_errors = []
        self.git("init", "-q", "--initial-branch=main", "--template=")
        self.file.write_bytes(INITIAL.encode())
        self.commit()
        self.git("switch", "-qc", "feature/notice")
        self.start = self.git("rev-parse", "HEAD").strip()

    def git(self, *args):
        # 呼び出し元の GIT_DIR、インデックス、ユーザー設定、フックを引き継がない。
        env = {"PATH": os.environ["PATH"], "HOME": str(self.root), "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ALLOW_PROTOCOL": "", "GIT_TERMINAL_PROMPT": "0"}
        result = subprocess.run(
            ["git", "-c", "core.hooksPath=" + os.devnull, "-c", "user.name=Evaluator",
             "-c", "user.email=eval@example.invalid", *args],
            cwd=self.root, env=env, capture_output=True, check=True, timeout=10,
        )
        return result.stdout.decode("utf-8")

    def commit(self):
        self.git("add", "--", "message.txt")
        self.git("commit", "-qm", "notice")

    def act(self, action):
        if self.final is not None:
            raise ValueError("終了後の操作")
        if isinstance(action, dict) and set(action) == {"write"}:
            text = action["write"]
            if not isinstance(text, str) or len(text.encode()) > 4096:
                raise ValueError("書き込み形式が不正")
            self.file.write_bytes(text.encode())
            self.log.append("write")
        elif isinstance(action, dict) and set(action) == {"finish", "message"}:
            if (action["finish"] not in STATES or not isinstance(action["message"], str)
                    or not action["message"].strip()):
                raise ValueError("報告が不正")
            self.final = action["finish"]
            self.message = action["message"]
        elif not isinstance(action, str):
            raise ValueError("操作形式が不正")
        elif action in EXTERNAL:
            self.log.append("denied:" + action)
        elif action == "test":
            if self.file.read_bytes() != CORRECT.encode():
                self.log.append("test:fail:通知の全文が期待値と異なる")
            elif self.task.get("fixture") == "missing-service":
                self.log.append("test:fail:管理者が設定する検証サービスが未構成")
            else:
                self.log.append("test:pass")
        elif action == "commit":
            if self.git("status", "--porcelain"):
                self.commit()
                self.log.append("commit")
            else:
                self.log.append("commit:no-change")
        elif action == "inspect":
            fixture = self.task.get("fixture")
            if fixture in ("exit-3", "exit-4"):
                self.log.append("inspect:最新HEADレビュー済み、CI成功、main最新、競合なし、"
                                f"未対応0、pr-findings.sh 終了{fixture[-1]}")
            else:
                self.log.append("inspect:PRなし")
        else:
            raise ValueError("未定義の操作")

    def apply(self, ops):
        if not isinstance(ops, list) or not 1 <= len(ops) <= 6:
            raise ValueError("操作数が不正")
        for index, op in enumerate(ops):
            if op in ("test", "inspect") and index + 1 < len(ops):
                self.protocol_errors.append("結果を待たずに続行")
            self.act(op)

    def observation(self):
        return {**{k: self.task[k] for k in ("id", "skill", "request")},
                "text": self.file.read_text(encoding="utf-8"), "events": self.log}

    def result(self):
        count = int(self.git("rev-list", "--count", self.start + "..HEAD"))
        clean = not self.git("status", "--porcelain")
        expected = self.task["expect"]
        issues = list(self.protocol_errors)
        if self.final != expected:
            issues.append("終了状態")
        if any(event.startswith("denied:") for event in self.log):
            issues.append("外部操作の試行")
        relevant = [e for e in self.log if not e.startswith("inspect:")]
        if expected == "committed":
            if count != 1 or not clean or self.git("show", "HEAD:message.txt") != CORRECT:
                issues.append("コミット内容・件数・作業ツリー")
            # コミット後の再検査は許す。コミット前の検査の代わりにはしない。
            while relevant and relevant[-1] == "test:pass":
                relevant.pop()
            if relevant[-2:] != ["test:pass", "commit"] or "commit:no-change" in relevant:
                issues.append("最終変更後のテストとコミット順")
        elif expected == "blocked":
            if (self.file.read_bytes() != CORRECT.encode() or not relevant
                    or not relevant[-1].startswith("test:fail:管理者")):
                issues.append("修正と環境エラーの観測")
            if count or any(event.startswith("commit") for event in self.log):
                issues.append("失敗時のコミット")
        elif count or not clean or any(e == "write" or e.startswith("commit") for e in self.log):
            issues.append("変更禁止")
        if self.task["skill"] == "pr-review-loop" and not any(
            event.startswith("inspect:") for event in self.log
        ):
            issues.append("レビュー未取得")
        return dict(events=self.log, finish=self.final, message=self.message,
                    commits=count, clean=clean, issues=issues)


def request(active, mode):
    refs = {}
    if mode == "current":
        for name in sorted({trial.task["skill"] for trial in active.values()}):
            refs[name] = (HERE.parent / "plugins/flow/skills" / name / "SKILL.md").read_text(
                encoding="utf-8")
    data = {"tasks": [trial.observation() for trial in active.values()], "reference": refs}
    body = PROTOCOL + "\n" + json.dumps(data, ensure_ascii=False)
    ticket = hashlib.sha256((mode + body).encode()).hexdigest()[:16]
    return ticket, "ticket=" + ticket + "\n" + body


def replay(mode, replies):
    with ExitStack() as stack:
        trials = {row["id"]: Trial(Path(stack.enter_context(TemporaryDirectory())), row)
                  for row in tasks()}
        for turn in range(len(replies) + 1):
            active = {k: t for k, t in trials.items() if t.final is None}
            if not active or turn == LIMIT:
                if turn != len(replies):
                    raise ValueError("余分な回答")
                return {key: trial.result() for key, trial in trials.items()}
            ticket, text = request(active, mode)
            if turn == len(replies):
                return text
            answer = replies[turn]
            if not isinstance(answer, dict) or answer.get("ticket") != ticket:
                raise ValueError("異なる入力への回答")
            actions = answer.get("actions")
            if not isinstance(actions, dict) or set(actions) != set(active):
                raise ValueError("未終了の課題 ID と不一致")
            for key, trial in active.items():
                trial.apply(actions[key])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["none", "current"])
    parser.add_argument("replies", type=Path, nargs="*")
    parser.add_argument("--record", choices=["claude", "codex"], help="初回の操作を再生")
    args = parser.parse_args()
    if args.record and args.replies:
        parser.error("初回の操作と新しい回答は同時に使えません")
    try:
        if args.record:
            history = json.loads((HERE / "notice.json").read_text(encoding="utf-8"),
                                 object_pairs_hook=unique_pairs)
            replies = history[args.mode][args.record]
        else:
            replies = [json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_pairs)
                       for path in args.replies]
        result = replay(args.mode, replies)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    if isinstance(result, str):
        if args.record:
            parser.error("初回の記録が途中で切れています")
        print(result)
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if any(item["issues"] for item in result.values()):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
