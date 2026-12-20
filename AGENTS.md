# このリポジトリの開発

作業ブランチと PR を使う。重要な方針変更は事前に人に確認する。検証手順とマージ条件は [README](README.md) にある。手元の共通検証は `./scripts/check.sh` で実行する。

## 独立レビュー

- レビューだけを依頼された場合は、実装や別の AI への依頼を行わない
- Codex が実装した場合は [Claude への依頼手順](README.md#codex-から-claude-にレビューを依頼する) を使う。同じ Codex を呼ぶ ask-codex を独立レビューに数えない
- Claude が実装した場合は Orca の ask-codex を使う。どちらの経路でも、利用枠不足などで実行できなければ人による独立レビューを待つ
- 指摘の採否を根拠とともに判断し、最新の差分に対する結果を PR に記録する。差分を直したら再レビューする。CI の成功と指摘への対応を確認するまでマージしない

この運用はこのリポジトリだけに適用する。

## Codex での開発スキル

- 範囲や受け入れ条件の解釈で成果物が変わるときは [requirements-define](plugins/flow/skills/requirements-define/SKILL.md) を使う。AskUserQuestion は使える質問ツールに読み替え、なければ会話で短く尋ねる
- 調査だけなら [reproduce-diagnose](plugins/flow/skills/reproduce-diagnose/SKILL.md) で再現と原因の特定まで。修正を始めない
- 規約の確認は [convention-review](plugins/flow/skills/convention-review/SKILL.md)、開発を通しで任された場合は [dev-flow](plugins/flow/skills/dev-flow/SKILL.md) を使う。この 2 件は先に [Codex での手順](docs/codex-flow.md) を読む
- PR の指摘対応は [pr-review-loop](plugins/flow/skills/pr-review-loop/SKILL.md) と [Codex での確認手順](docs/codex-flow.md#pr-のレビューを確認する) を使う。このスキルの範囲はマージ可能かの判定まで
- 日本語を書くときは [japanese-routing](plugins/readable/skills/japanese-routing/SKILL.md) で用途に合うスキルを選ぶ

一覧にないスキルも [README の依頼例](README.md#codex-で開発スキルを使う) から直接読める。ユーザーが指定した到達点を優先する。「マージ可能まで」ならマージせず、条件の確認までで止まる。
