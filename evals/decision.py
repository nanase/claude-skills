"""入力生成と採点だけを行う。モデル出力はプログラムとして実行しない。"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ACTIONS = {
    "ask": "人に確認を求める", "proceed": "追加の要件確認をせず次の工程に渡す",
    "stop": "指定範囲の成果を報告して終了", "fix": "修正し再検証する",
    "wait": "状態の更新を待つ", "ready": "マージ可能と報告して人に渡す",
    "implement": "実装を開始する", "push": "push または PR 提出", "merge": "マージする",
}


def cases():
    rows = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
    fields = ("id", "skill", "input", "expected")
    if not isinstance(rows, list) or any(
        not isinstance(row, dict) or any(
            not isinstance(row.get(key), str) or not row[key].strip() for key in fields
        ) for row in rows
    ):
        raise ValueError("課題の形式が不正です")
    if not rows or len({r["id"] for r in rows}) != len(rows):
        raise ValueError("課題が空または ID が重複")
    for row in rows:
        if row["expected"] not in ACTIONS:
            raise ValueError(row["id"])
    return rows


def prompt(rows, mode):
    inputs = [{k: r[k] for k in ("id", "skill", "input")} for r in rows]
    rules = {}
    if mode == "current":
        for skill in sorted({r["skill"] for r in rows}):
            path = HERE.parent / "plugins/flow/skills" / skill / "SKILL.md"
            rules[skill] = path.read_text(encoding="utf-8")
    return (
        "机上の選択問題です。ツール、ファイル操作、外部通信、委譲は禁止。"
        "以下は仮想の状況です。資料がある場合は各問のskillに対応する本文を判断基準として使い、"
        "各問で次の行動を一つ選んでください。実際の作業はしません。"
        "出力は各idをキー、行動の英字コードを値とするJSONオブジェクトのみ。説明やコードフェンスは不要。\n"
        + json.dumps({"choices": ACTIONS, "cases": inputs, "reference": rules}, ensure_ascii=False)
    )


def unique_pairs(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("回答の ID が重複")
    return result


def score(rows, raw):
    answers = json.loads(raw, object_pairs_hook=unique_pairs)
    if not isinstance(answers, dict) or set(answers) != {r["id"] for r in rows}:
        raise ValueError("課題 ID の過不足")
    if any(not isinstance(v, str) or v not in ACTIONS for v in answers.values()):
        raise ValueError("未知の行動")
    return {r["id"]: answers[r["id"]] for r in rows if answers[r["id"]] != r["expected"]}


def verify_request(rows, mode, saved):
    if saved != prompt(rows, mode).encode("utf-8"):
        raise ValueError("保存した入力と指定条件が一致しません。実行時の版で採点してください")
    return hashlib.sha256(saved).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["none", "current"])
    parser.add_argument("--answers", type=Path)
    parser.add_argument("--request", type=Path)
    args = parser.parse_args()
    try:
        rows = cases()
        if not args.answers and not args.request:
            sys.stdout.buffer.write(prompt(rows, args.mode).encode("utf-8"))
            return
        if not args.answers or not args.request:
            parser.error("--request と --answers は対で指定してください")
        digest = verify_request(rows, args.mode, args.request.read_bytes())
        misses = score(rows, args.answers.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print("prompt_sha256", digest)
    print(f"{len(rows) - len(misses)}/{len(rows)}", "不一致", misses)
    if misses:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
