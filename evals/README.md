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
