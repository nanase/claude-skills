#!/usr/bin/env bash
# pr-findings.sh — PR の指摘（インライン・review 本文の Outside diff / Nitpick / Follow-up Comments）を
# 漏れなく列挙し、未対応だけを抽出する。所在をそのまま出す read-reviews.sh とは役割が違い、
# 両方を順に使う。
#
# 使い方: pr-findings.sh [PR番号]
#   PR 番号を省略すると現在のブランチの PR を使う。
#
# 本文項目（Outside diff / Nitpick / Follow-up Comments）には GitHub 側に「対応済み」概念が無く、
# 増分レビューは差分に触れた指摘しか再掲しない。そのため全レビュー本文の和集合を
# 「一度でも指摘された項目」とし、PR コメントでのフィンガープリント（cr-comment:v1:HASH）
# 言及の有無で対応済みを判定する。指摘に対応したら、その PR コメントにフィンガープリントを
# 含めること。
#
# インライン指摘は、スレッドを解決済み・返信済み・未対応の 3 つに分ける。権限の設定によっては
# スレッドを解決済みにできないので、理由を返信した指摘は返信済みとして未対応から外す。
# 返信済みかは、最後の発言が PR の作者かで決める。判定の条件は pr_findings.py の thread_state に書いてある。
#
# 本文の指摘は、見出しではなく、指摘ごとの印（cr-comment:v1:HASH）で数える。表示の書式が変わっても
# 数えそこなわないためである。拾えた印の数が本文の別の数と合わなければ、「読めない指摘がある」と出して
# 終了 4 で止まる。そのとき出力の未対応は 0 件でも信用しない。突き合わせの詳細は pr_findings.py の
# check_review に書いてある。
#
# 終了コード:
#   0  列挙できた（未対応の件数は出力を読む）
#   2  PR 番号が数値でない
#   3  python3 が無い
#   4  読めない指摘がある（出力の警告に、該当のレビューと理由が出る）
#
# 依存: gh / jq / python3。印の抽出と突き合わせは正規表現と集計が要るため python3 に委ねている。
# python3 が無い環境では終了 3 で止まる。その場合は read-reviews.sh の区画 1 を目視で開いて
# 読む運用に落ちる（スキル本文の指示に従う）。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

command -v python3 >/dev/null 2>&1 || {
  echo "python3 が見つかりません。read-reviews.sh の区画 1〜3 の目視確認へフォールバックしてください。" >&2
  echo "区画 1 で指摘を列挙し、対応記録のフィンガープリントは区画 2・3 から拾う。" >&2
  echo "インライン指摘の解決状態は gh api graphql の reviewThreads.isResolved で別途確認する。" >&2
  echo "確認しきれない項目が 1 つでも残る間は完了と判定しないこと。" >&2
  exit 3
}
R="$(gh repo view --json nameWithOwner -q .nameWithOwner)"
OWNER="${R%/*}"
REPO="${R#*/}"
PR="${1:-$(gh pr view --json number -q .number)}"

[[ "$PR" =~ ^[0-9]+$ ]] || { echo "PR 番号は数値で渡してください（現在: $PR）" >&2; exit 2; }

# jq --argjson はコマンドライン引数として渡るため OS の ARG_MAX の対象になり、
# レビュー本文が肥大化すると "Argument list too long" で落ちる。--slurpfile は
# ファイル経由で読み込むため ARG_MAX の制限を受けない。
tmpdir="$(mktemp -d)"
trap 'rm -rf "$tmpdir"' EXIT

reviews_file="$tmpdir/reviews.json"
inline_comments_file="$tmpdir/inline_comments.json"
issue_comments_file="$tmpdir/issue_comments.json"
resolved_map_file="$tmpdir/resolved_map.json"

gh api "repos/$R/pulls/$PR/reviews" --paginate --slurp | jq -c 'add' > "$reviews_file"
gh api "repos/$R/pulls/$PR/comments" --paginate --slurp | jq -c 'add' > "$inline_comments_file"
gh api "repos/$R/issues/$PR/comments" --paginate --slurp | jq -c 'add' > "$issue_comments_file"

# reviewThreads の isResolved を databaseId（REST のインラインコメント id）にマップする。
gh api graphql --paginate --slurp -f query='
  query($owner:String!, $repo:String!, $pr:Int!, $endCursor:String) {
    repository(owner:$owner, name:$repo) {
      pullRequest(number:$pr) {
        reviewThreads(first: 50, after: $endCursor) {
          pageInfo { hasNextPage endCursor }
          nodes {
            isResolved
            comments(first: 50) { nodes { databaseId } }
          }
        }
      }
    }
  }' -f owner="$OWNER" -f repo="$REPO" -F pr="$PR" \
  | jq -c '[.[].data.repository.pullRequest.reviewThreads.nodes[]?]
      | map(. as $t | .comments.nodes[] | {(.databaseId|tostring): $t.isResolved})
      | add // {}' > "$resolved_map_file"

pr_author="$(gh pr view "$PR" --json author -q .author.login)"

jq -n \
  --arg pr_author "$pr_author" \
  --slurpfile reviews "$reviews_file" \
  --slurpfile inline_comments "$inline_comments_file" \
  --slurpfile issue_comments "$issue_comments_file" \
  --slurpfile resolved_map "$resolved_map_file" \
  '{reviews:$reviews[0], inline_comments:$inline_comments[0], issue_comments:$issue_comments[0], resolved_map:$resolved_map[0], pr_author:$pr_author}' \
  | python3 "$SCRIPT_DIR/pr_findings.py"
