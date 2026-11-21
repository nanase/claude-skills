#!/usr/bin/env bash
# read-reviews.sh — PR レビューの所在をまとめて出力する。判定は pr-review-loop スキルが行う。
#
# 使い方: read-reviews.sh [PR番号]
#   PR 番号を省略すると現在のブランチの PR を使う。出力は 4 区画:
#     0. 現在の HEAD・PR が draft か・CodeRabbit の check run — 1〜2 の commit_id と突き合わせて
#        staleness を判定する。CodeRabbit は指摘 0 件のとき review 本文を作らず、この
#        check run の完了とサマリ（区画 3）の書き換えだけで完了を示すため、
#        review 本文の有無だけで「未レビュー」と判定しない（CODERABBIT.md 参照）。
#        古いコミット（CodeRabbit が出し先を check run へ移す前に push したもの）では、check run ではなく
#        コミットステータスで完了を示していた。その HEAD や出し先が戻ったときに備え、併記する。
#     1. review 本文 — CodeRabbit は nitpick を本文内の <details> に畳む。区画内にそのまま出るので開いて読む。
#     2. インラインコメント — path:line と id。返信は reply.sh にこの id を渡す。
#     3. サマリ / PR コメント — 先頭サマリは上書き更新されるので毎回読み直す。
#        updated_at も出す。CodeRabbit のレート制限メッセージはこのコメントを
#        上書きして出るため、解除時刻の起点として使う（CODERABBIT.md 参照）。
set -euo pipefail

R="$(gh repo view --json nameWithOwner -q .nameWithOwner)"
PR="${1:-$(gh pr view --json number -q .number)}"

# PR 番号は API パスに埋め込むため数値のみ許可する。
[[ "$PR" =~ ^[0-9]+$ ]] || { echo "PR 番号は数値で渡してください（現在: $PR）" >&2; exit 2; }

# 最新レビューが現在の HEAD を対象かは、ここで出す HEAD の SHA と各区画の commit_id を
# 突き合わせて判定する。省略・切り詰めがあると判定できない。
# draft かも出す。draft の間の skipped は待ち、Ready の後も残る skipped は異常と読み分けるため（SKILL.md）。
PR_HEAD="$(gh pr view "$PR" --json headRefOid,isDraft -q '"\(.headRefOid) \(if .isDraft then "draft" else "Ready" end)"')"
HEAD_SHA="${PR_HEAD% *}"
PR_STATE="${PR_HEAD#* }"
echo "=== 0. 現在の HEAD と CodeRabbit の check run ==="
echo "$HEAD_SHA"
echo "PR の状態: $PR_STATE"
# API は既定（filter=latest）で同じ名前の最新の 1 件だけを返す。draft の間の skipped など古い回は出ない。
gh api "repos/$R/commits/$HEAD_SHA/check-runs?check_name=CodeRabbit" --jq \
  '.check_runs | if length == 0 then "CodeRabbit check run: (なし)" else max_by(.id) | "CodeRabbit check run: \(.status) / \(.conclusion // "-") / \(.output.title // "") (started_at:\(.started_at // "-") completed_at:\(.completed_at // "-"))" end'
gh api "repos/$R/commits/$HEAD_SHA/statuses" --jq \
  'map(select(.context == "CodeRabbit")) | if length == 0 then "CodeRabbit コミットステータス: (なし)" else "CodeRabbit コミットステータス: \(.[0].state) / \(.[0].description) (updated_at:\(.[0].updated_at))" end'

# 空ボディの review（approval / changes requested）も出す。最新レビューが HEAD を対象か
# 判定するのに state・commit_id・submitted_at が必要なので、body の有無で絞らない。
echo "=== 1. review 本文（PR review の body） ==="
gh api "repos/$R/pulls/$PR/reviews" --paginate \
  --jq '.[] | "--- [\(.user.login) / \(.state)] id:\(.id) commit:\(.commit_id) at:\(.submitted_at)\n\(.body // "")\n"'

echo "=== 2. インラインコメント（コード行に付く） ==="
gh api "repos/$R/pulls/$PR/comments" --paginate \
  --jq '.[] | "--- \(.user.login) @ \(.path):\(.line // .original_line) id:\(.id) commit:\(.commit_id) in_reply_to:\(.in_reply_to_id // "") at:\(.created_at)\n\(.body)\n"'

echo "=== 3. サマリ / PR コメント ==="
gh api "repos/$R/issues/$PR/comments" --paginate \
  --jq '.[] | "--- \(.user.login) id:\(.id) updated:\(.updated_at)\n\(.body)\n"'
