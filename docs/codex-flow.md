# Codex で開発と PR 対応を進める

このリポジトリで [共有スキル](../README.md#codex-で開発スキルを使う) を使うときの補足。工程と[停止条件](../plugins/flow/skills/dev-flow/ESCALATION.md)は配布元の本文に従う。

Skill ツールがない場合は一覧から該当する本文を開く。本文中の `scripts/` は各スキルのディレクトリを基準に探す。以下のコマンドはリポジトリのルートから実行する。

## 規約レビュー

- 第 1 層では [AGENTS.md](../AGENTS.md) と [README](../README.md) の該当箇所も照合する。スキル本文、参照先の指示、評価基準、CI は動作に関わる。拡張子だけで軽微と判定しない
- レビューだけを依頼された場合は確認結果を返して止める。自分が実装に関わっていない独立したレビュアーなら、第 2 層も既存実装と照合して自分で報告する。再委譲や修正はしない。自分が実装者なら自己点検と明記する
- 実装担当として第 2 層を依頼するときは、Claude の Agent やモデル名指定を下記の独立セッションに読み替える。資料は出典のファイルと行を付けた同領域の既存実装例、該当する規約、第 1 層の違反リストに限る。実装の弁護や推奨案は添えない

### 既存の慣習との照合を依頼する

対象をローカルにコミットし、比較資料を作業ツリー外の UTF-8 ファイルに用意する。下記はリポジトリのルートから、資料を置いたパスを `examples` に設定して実行する。比較元が main 以外なら [通常のレビュー手順](../README.md#codex-から-claude-にレビューを依頼する) と同様に変更する。

```sh
git fetch origin main
python3 scripts/review_with_claude.py --conventions "$examples"
```

表示された依頼文の全文を確認する。差分に加えて資料も送るので、機密情報や外部に出せない内容を含めない。比較資料を Claude に送信する権限も確認する。許可がない場合は送信せず、規約レビューが必要な差分は人に照合を依頼する。許可がある場合は確認した資料で実行する。

```sh
python3 scripts/review_with_claude.py --conventions "$examples" --send 確認したSHA256
```

結果の `scope` が `conventions` なら第 2 層だけの判定。正確性のレビューは資料を付けずに別途行う。資料不足や利用制限で判断できなければ未実施として報告し、人のレビューを待つ。

## 開発全体を任されたとき

1. 既存の作業ブランチや Orca の作業ツリーを尊重する。EnterWorktree や Claude のモデル名は指定しない。検討だけならブランチ作成やファイル変更は行わない
2. 必要な工程だけを呼ぶ。設計判断は [design-proposal](../plugins/flow/skills/design-proposal/SKILL.md) の手順で人に確認する。UI を含む場合は [design-options](../plugins/ui/skills/design-options/SKILL.md)、[visual-review](../plugins/ui/skills/visual-review/SKILL.md)、[human-check-loop](../plugins/ui/skills/human-check-loop/SKILL.md) のうち必要なものを読む。使えないツールがあれば未確認の範囲を示す
3. 手元の検証と自己点検後、レビュー対象をローカルにコミットする。このリポジトリのレビュー用コマンドはコミット済みの差分を読む。修正後は検証、コミット、再レビューの順に進める
4. 正確性の独立レビューには [Claude への依頼手順](../README.md#codex-から-claude-にレビューを依頼する) を使う。結果の `scope` は `correctness`。Codex 自身への依頼や、存在しない /code-review の実行報告はしない。ほかの工程で ask-codex と書いてあっても、自分と同じ Codex への依頼を独立レビューに数えない
5. コミットや PR の文面は [文章の使い分け](../plugins/readable/skills/japanese-routing/SKILL.md) に従う。PR を出す場合は [ラベル付け](../plugins/flow/skills/label-apply/SKILL.md) と下記の確認を行う
6. 到達点と[マージ条件](../AGENTS.md)の両方を守る。ローカルコミットまでなら push しない。PR 確認だけならマージしない。マージまで任された場合のみ、最新の差分と独立レビューの対象が一致することを確認してからマージする

## PR のレビューを確認する

[pr-review-loop](../plugins/flow/skills/pr-review-loop/SKILL.md) の `/loop` がない場合も、確認のたびに GitHub から読み直す。対象の作業ブランチで `pr` に PR 番号を設定する。

まずレビューを取得する。取得に失敗したら判定を保留し、ここで止める。

```sh
review=plugins/flow/skills/pr-review-loop/scripts
"$review/read-reviews.sh" "$pr"
```

取得に成功したら未対応の指摘を調べる。

```sh
"$review/pr-findings.sh" "$pr"
```

1. `pr-findings.sh` の終了コードだけを[本文の判定表](../plugins/flow/skills/pr-review-loop/SKILL.md#ループの判定)と照合する。未対応 0 件だけでレビュー済みとは判定しない。返信済みでも未解決のスレッドがあるため、GitHub で解決状態も確認する
2. このリポジトリでは PR に記録した独立レビューの対象と最新の差分を照合する。GitHub 上にレビューが付かない場合もこの記録が必要。修正したら再レビューする。依頼中のレビューがあれば結果を待つ
3. `gh pr checks "$pr" --watch` で CI を確認する。最新の HEAD と main の状態を [dev-flow の主軸 10](../plugins/flow/skills/dev-flow/SKILL.md) に従って確認し、マージ可否を報告して止める

## 日本語を書く

[japanese-routing](../plugins/readable/skills/japanese-routing/SKILL.md) が指定する外部スキルがなければ [readable-japanese](../plugins/readable/skills/readable-japanese/SKILL.md) で代える。禁止語の記録を頼まれたら [ng コマンドの手順](../plugins/readable/commands/ng.md) に従い、`bash plugins/readable/scripts/ng-add.sh` を使う。
