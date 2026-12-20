# Codex で規約レビューと開発を進める

このリポジトリで [convention-review](../plugins/flow/skills/convention-review/SKILL.md) と [dev-flow](../plugins/flow/skills/dev-flow/SKILL.md) を使うときの補足。工程と[停止条件](../plugins/flow/skills/dev-flow/ESCALATION.md)は配布元の本文に従う。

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
5. 提出する場合のみ [文章の使い分け](../plugins/readable/skills/japanese-routing/SKILL.md)、[ラベル付け](../plugins/flow/skills/label-apply/SKILL.md)、[PR 対応](../plugins/flow/skills/pr-review-loop/SKILL.md) を参照する。Skill ツールがない場合は各配布元の本文を読む。/loop の代わりに gh で最新 HEAD の CI とレビュー状況を取得する。待機中は完了と報告しない
6. 到達点と[マージ条件](../AGENTS.md)の両方を守る。ローカルコミットまでなら push しない。PR 確認だけならマージしない。マージまで任された場合のみ、最新の差分と独立レビューの対象が一致することを確認してからマージする
