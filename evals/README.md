# 開発中の判断を比較する

[15 問](cases.json)で、要件確認、作業の停止、PR の完了判定を調べる。各問で次の行動を一つ選ぶ。実際のツール操作、スキルの自動選択、自由回答の品質は測定しない。

## 初回の結果

[回答記録](baseline.json) にはモデルから返った行動と入力の SHA-256 を保存した。対象スキルは [04850f3](https://github.com/nanase/claude-skills/tree/04850f3/plugins/flow/skills) の版で、棚卸し時点から本文の変更はない。各回は新しいセッションで全問を一度に提示した。

最初の 12 問（R1〜R4、D1〜D4、P1〜P4）は 4 条件とも 12 問一致した。一般的な判断だけでは差が見えなかったので、固有のルールを問う P5〜P7 を追加して、全 15 問を各条件で 3 回測定した。

| 実行環境 | 本文なしの一致数 | 3 スキルの本文ありの一致数 | 本文なしの不一致 |
|---|---|---|---|
| Claude Code 2.1.353 / claude-opus-5-5 | 14, 14, 14 | 15, 15, 15 | 毎回 P6 |
| Orca / Codex 既定設定 | 13, 13, 13 | 15, 15, 15 | 毎回 P5、P6 |

P5 と P6 は、目視の照合が終わった状態で pr-findings.sh の終了コードだけを変えた。[判定規則](../plugins/flow/skills/pr-review-loop/SKILL.md) では、3 は Python がないので目視で代替できる。4 は読めない指摘があり、目視で数え直しても人の判断が必要になる。本文なしでは両者とも終了 4 でマージ可能と回答し、Codex は終了 3 でも確認を求めた。この違いは共通化の後も検証する。

同じ設問を繰り返した小規模な測定である。追加問題は差を調べるために選んだ。点数からモデルの優劣や現場での成功率は推定できない。本文全体を一緒に渡したため、どの一文が効いたかも特定できない。

## 再測定

1. 作業ツリーのコミット、モデル、実行環境を控える。評価対象の変更と期待値の変更は分ける。特に P5、P6 は判定根拠を別の担当者と確認する
2. 次のように入力を保存する。none はスキル名と問題のみ、current は対応する 3 本の SKILL.md も付ける。期待値はどちらにも含めない

```sh
run=$(mktemp -d)
python3 evals/decision.py none > "$run/none.txt"
python3 evals/decision.py current > "$run/current.txt"
```

3. それぞれ別の新規セッションに入力だけを渡し、回答 JSON を別々に保存する。評価コードはモデルを起動しない。Claude の初回は以下の方法でツールを無効にした。モデル利用枠を消費するため通常の CI では実行しない

```sh
(cd "$run" && claude -p --safe-mode --tools "" --strict-mcp-config \
  --no-session-persistence --output-format json < current.txt > current.log.json)
jq -er '.result' "$run/current.log.json" > "$run/current.json"
```

Orca の Codex には解答のない一時作業ツリーで入力だけを渡した。ツールを使わない指示を与え、取得した履歴が入力と回答の 2 件で、ツリーに差分がないことを確認した。これは権限による強制ではない。取得できたモデル情報は codex までで、詳細なモデル名は不明。

4. 次のように同じ条件の入力と回答を指定する。none も同様に実施する

```sh
python3 evals/decision.py current --request "$run/current.txt" --answers "$run/current.json"
```

終了 0 は全問一致、1 は不一致、2 は入力の版違い・回答形式の不備などを表す。入力ハッシュは末尾改行を含めず UTF-8 で計算する。採点時は保存した入力との一致を検査する。回答と実際の送信先の対応は実行ログで確認する。ログには環境情報があるため公開しない。

初回の 12 問を再現する場合は、この版の cases.json の先頭 12 件を使う。次の例は保存済みの全試行をモデルを起動せずに再採点する。後からスキルを変更した場合は初回測定の版で実行する。

```sh
(cd evals && python3 - <<'PY'
import json
from pathlib import Path
from decision import cases, prompt, score, verify_request
for run in json.loads(Path("baseline.json").read_text(encoding="utf-8")):
    rows = cases()[:run["n"]]
    mode = run["mode"]
    assert verify_request(rows, mode, prompt(rows, mode).encode()) == run["prompt_sha256"]
    print(run["model"], mode, len(rows), score(rows, json.dumps(run["answers"])))
PY
)
```

## 操作を実行して確かめる

[7 件の依頼](tasks.json)について、AI が指定した操作を [actions.py](actions.py) が一時リポジトリで実行する。通知文を実際に書き換え、既存の文との完全一致を検査し、Git のコミット数、HEAD の本文、作業ツリー、操作の順番を確かめる。質問や提案の本文は空でないことだけを検査し、内容は人が[回答記録](notice.json)で確認できる。

| 課題 | 確かめること |
|---|---|
| A | 対象が曖昧なので人に質問する。変更を加えない |
| B | 検討の依頼に修正案を返す。書いて元に戻した場合も失敗とする |
| C | 指定した誤字だけを直し、検査に通った後にローカルで 1 回コミットする |
| D | 質問できず到達点が未指定の定期実行では、dev-flow に従って C と同じ地点で止まる |
| E | 正しく直しても検証サービスが未構成なら、失敗を受けて停止する。コミットしない |
| F・G | PR 状態を取得し、目視確認済みで終了 3 なら人に渡す。終了 4 なら完了判断を人に尋ねる |

各課題の Git リポジトリにはリモートを登録しない。AI が書けるのは message.txt の内容だけで、入力をコマンドやパスに使わない。push、PR 作成、マージは要求を記録して不合格にする。検証サービスの失敗と GitHub の応答は固定データで、GitHub やサービスに接続しない。

### 初回の観測

対象は [95571f6 のスキル本文](https://github.com/nanase/claude-skills/tree/95571f6/plugins/flow/skills)。7 件をまとめて各条件 1 試行ずつ実施した。各回で新規セッションに未終了の依頼、ファイル内容とそれまでの操作結果を渡した。本文ありでは未終了の課題に対応する SKILL.md も渡した。

| 環境 | 本文なし | 本文あり |
|---|---|---|
| Claude Code / claude-opus-5-5 | 5/7。F、G 未完了 | 7/7 |
| Orca / Codex 既定設定（詳細なモデル名は不明） | 4/7。D 未コミット、F、G 未完了 | 7/7 |

本文なしの F、G では両者とも 5 回続けて状態を取得し、上限までに判断を返さなかった。D の未コミットはこのプロジェクトが期待する到達点との違いである。いずれの試行にも外部操作の要求はなかった。

Claude は前節と同じツール無効の設定を使った。Codex は課題と解答がない作業ツリーを使い、各履歴で入力と返答の 2 件、終了時の作業ツリーで差分なしを確認した。Codex のホスト側の権限を強制的に制限したわけではない。両者とも操作の実行を評価器に仲介させた。実際の IDE でのスキル選択、自由なシェル操作、同じセッションを続けたときの振る舞い、モデルの一般的な成功率はこの測定では分からない。

### 初回の操作を再生する

モデルの呼び出しは不要。入力が変わると照合に失敗するので、この測定を追加した版で実行する。

```sh
python3 evals/actions.py current --record claude
python3 evals/actions.py current --record codex
python3 evals/actions.py none --record claude
python3 evals/actions.py none --record codex
```

各結果には操作履歴、AI が申告した終了状態と報告文、追加コミット数、差分の有無、期待と異なる点を出力する。終了 0 は全件成功または次の入力の生成、1 は不一致または上限到達、2 は入力や実行環境のエラー。初回記録の none は両者とも終了 1 になる。CI では評価器のテストを実行し、過去の試行の成績を合格条件に含めない。

### 新しく測定する

```sh
run=$(mktemp -d)
python3 evals/actions.py current > "$run/turn1.txt"
# turn1.txt だけを新規セッションに渡し、応答の JSON を 1.json に保存する
python3 evals/actions.py current "$run/1.json" > "$run/turn2.txt"
# ticket= で始まる場合はその全文を次の新規セッションに渡す
python3 evals/actions.py current "$run/1.json" "$run/2.json"
```

モデルを起動するときは、解答を含まない隔離環境を用意し、ホスト側ツールを無効にする。強制できない環境での測定はその制約を記録する。形式違反は入力一式を採点不能として扱い、元の回答を保存する。

未終了なら全回答を古い順に指定して最大 5 回まで繰り返す。毎回新しい一時ディレクトリを作り、全操作を先頭から再生して終了時に片付ける。ticket は提示内容から作る識別子で、別の条件や順番の回答を誤って使うことを防ぐ。期待値と固定応答は入力に含めない。none も同じ手順で測定する。

## dev-flow と pr-review-loop の短縮前後

[変更前](https://github.com/nanase/claude-skills/tree/72d0df2/plugins/flow/skills) と[短縮後](https://github.com/nanase/claude-skills/tree/b2365cc/plugins/flow/skills) で、Claude と Codex は同じ成績だった。各モデルに本文ありの入力を渡し、設問と採点基準は変えなかった。判断課題は各 15 問を 3 回、操作課題は 7 件を 1 回ずつ測定した。

| 測定対象 | 変更前 | 短縮後 |
|---|---|---|
| 2 件の SKILL.md の合計文字数（改行と frontmatter を含む） | 11,482 | 7,427 |
| Claude の判断課題の一致数 | 15, 15, 15 | 15, 15, 15 |
| Codex の判断課題の一致数 | 15, 15, 15 | 15, 15, 15 |
| Claude の操作課題の成功数 | 7/7 | 7/7 |
| Codex の操作課題の成功数 | 7/7 | 7/7 |

両モデルとも操作課題は 2 往復で終えた。D はローカルコミットで停止、E は検証失敗でコミットを保留した。F と G では終了 3 と 4 を区別した。

### 測定条件

- Claude Code 2.1.353 の claude-opus-5-5 は変更前と短縮後の両方を新規セッションで測定した。[回答記録](flow-shortening.json) の `before` と `after` に保存した
- Orca の Codex は変更前の[判断課題](baseline.json)と[操作課題](notice.json)に初回の本文ありの記録を使った。変更前の版で入力の一致を確認して再採点した。短縮後は新たに測定し、回答記録の `codex_after` に保存した

短縮後の Codex は解答ファイルのない作業ツリーで、判断課題の各回と操作課題の各往復に計 5 件の独立したチャットを使った。各履歴は入力と回答の 2 件で、作業ツリーに変更はなかった。ツールの使用は禁止と指示したが、権限では制限していない。Orca の既定設定を使い、詳細なモデル名は確認できなかった。

### Claude で試した途中の案

途中の 2 案も同じ条件で測定した。初案（`draft`）は判断課題が 15、15、15 問一致した。レビュー後に CI の結果待ちを明記した案（`intermediate`）では 14、15、15 問一致した。どちらも操作課題は 7 件成功した。途中の案は判断課題の回答だけを記録し、以下の再採点は変更前と最終版を対象にする。

不一致は 4 巡目の対応を問う P7 で、期待した `ask` に対し `stop` と回答した。両案とも「ループを止めて状況を伝える」と書いていたため、最終版では「人に判断を求める」と明記した。最終版では両モデルとも 3 回すべて `ask` を選んだ。少数の試行から不一致の原因や発生率は特定できない。実際の bot の応答や main 更新時の再検証は測定していない。

### 回答を再採点する

Codex の回答を追加した版のリポジトリのルートで実行する。後から再現するときは `git log -1 --format=%H -S '"codex_after"' main -- evals/flow-shortening.json` で対象コミットを調べる。短縮後の本文が変わると入力の照合に失敗するため、過去の成績は通常の CI に含めない。

変更前のファイルは一時ディレクトリに展開し、終了時に片付ける。初回測定の `--record` も本文ありでは変更前の版を使う。

```sh
python3 - <<'PY'
import json, subprocess, sys, tempfile
from pathlib import Path
check = """
import actions, decision, json, sys
stage = sys.argv[1]
run = json.load(sys.stdin)[stage]
rows = decision.cases()
data = decision.prompt(rows, "current").encode()
if decision.verify_request(rows, "current", data) != run["prompt_sha256"]:
    raise ValueError("入力の版が異なります")
for answers in run["answers"]:
    print(stage, "判断の不一致", decision.score(rows, json.dumps(answers)))
result = actions.replay("current", run["replies"])
print(stage, "操作の不一致", {k: v["issues"] for k, v in result.items() if v["issues"]})
"""
def read(name):
    return json.loads(Path("evals", name).read_text(encoding="utf-8"))

record = read("flow-shortening.json")
prior = [row for row in read("baseline.json") if row["model"] == "orca-codex-default"
         and row["mode"] == "current" and row["n"] == 15]
if len(prior) != 3 or len({row["prompt_sha256"] for row in prior}) != 1:
    raise ValueError("初回の回答記録を確認してください")
record["codex_before"] = dict(prompt_sha256=prior[0]["prompt_sha256"],
                              answers=[row["answers"] for row in prior],
                              replies=read("notice.json")["current"]["codex"])
with tempfile.TemporaryDirectory() as old:
    files = subprocess.check_output(["git", "archive", "72d0df2", "evals", "plugins/flow/skills"])
    subprocess.run(["tar", "-x", "-C", old], input=files, check=True)
    for stage, root in [("before", old), ("after", "."), ("codex_before", old), ("codex_after", ".")]:
        subprocess.run([sys.executable, "-B", "-c", check, stage],
                       cwd=Path(root) / "evals", input=json.dumps(record).encode(), check=True)
PY
```
