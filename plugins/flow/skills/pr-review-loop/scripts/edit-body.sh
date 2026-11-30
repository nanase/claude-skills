#!/usr/bin/env bash
# edit-body.sh — PR の本文を、ファイルの中身で差し替える。中身が空なら差し替えずに止める。
#
# 使い方: edit-body.sh <本文のファイル> [PR番号]
#   PR 番号を省略すると、このスクリプトを打った場所（カレントディレクトリ）のブランチの PR を使う。
#   別の worktree の PR を差し替えるときは、PR 番号を渡す。
#
# gh pr edit --body-file は、0 バイトのファイルでも成功して本文を空にする。取り消しは効かない。
# 空のファイルは気付かずにできる。リポジトリの外で `gh pr view ... > body.md` を打つと、
# gh はリポジトリを特定できずに失敗するが、`>` が先にファイルを切り詰めるため空のファイルが残る。
#
# 終了コード: 0 差し替えた / 2 引数の誤り / 3 本文が空（空白だけを含む） / 4 gh pr edit の失敗
set -euo pipefail

[[ $# -ge 1 && $# -le 2 ]] || { echo "使い方: edit-body.sh <本文のファイル> [PR番号]" >&2; exit 2; }
FILE="$1"
PR="${2:-}"

[[ -f "$FILE" ]] || { echo "ファイルがありません: $FILE" >&2; exit 2; }
[[ -z "$PR" || "$PR" =~ ^[0-9]+$ ]] || { echo "PR 番号は数値で渡してください（現在: $PR）" >&2; exit 2; }

# ファイル名が `-` でも標準入力を読まないよう、リダイレクトで渡す。
if ! grep -q '[^[:space:]]' < "$FILE"; then
  echo "本文が空です。差し替えません: $FILE" >&2
  exit 3
fi

FILE="$(realpath -- "$FILE")"
# gh はリポジトリの特定に git を使うため、打った場所のリポジトリのルートで打つ。
cd -- "$(git rev-parse --show-toplevel)"
gh pr edit ${PR:+"$PR"} --body-file "$FILE" || { echo "gh pr edit が失敗しました" >&2; exit 4; }
