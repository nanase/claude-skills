#!/usr/bin/env bash
# edit-body.sh — PR の本文を、ファイルの中身で差し替える。中身が空なら差し替えずに止める。
#
# 使い方: edit-body.sh <本文のファイル> [PR番号] [--attach <画像>]...
#   PR 番号を省略すると、このスクリプトを打った場所（カレントディレクトリ）のブランチの PR を使う。
#   別の worktree の PR を差し替えるときは、PR 番号を渡す。
#   --attach には、本文が ![説明](./after.png) の形で参照する画像を渡す。gh が参照を URL に置き換える。
#   本文の参照は、本文のファイルの場所から見た相対パスで書く。gh 2.99 以降が要る。
#
# gh pr edit --body-file は、0 バイトのファイルでも成功して本文を空にする。取り消しは効かない。
# 空のファイルは気付かずにできる。リポジトリの外で `gh pr view ... > body.md` を打つと、
# gh はリポジトリを特定できずに失敗するが、`>` が先にファイルを切り詰めるため空のファイルが残る。
#
# 終了コード: 0 差し替えた / 2 引数の誤り / 3 本文が空（空白だけを含む） / 4 gh pr edit の失敗
#   画像を渡して 4 のときは、上げられた画像だけで本文が変わっていることがある。PR の本文を見て確かめる。
set -euo pipefail

usage() { echo "使い方: edit-body.sh <本文のファイル> [PR番号] [--attach <画像>]..." >&2; exit 2; }

# gh は、本文の場所から見た参照と --attach のパスを、シンボリックリンクをたどらずに突き合わせる。
# realpath でリンク先に直すと一致しなくなるため、リンクを残したまま絶対パスにする。
# リンクの後に .. が続くパスは、畳むと別のファイルを指すことがある。そのときは渡さずに止める。
abspath() {
  local dir path
  dir="$(CDPATH= cd -- "$(dirname -- "$1")" && pwd -L)" || return 1
  path="${dir%/}/$(basename -- "$1")"
  [[ "$path" -ef "$1" ]] || { echo "パスを一意に決められません。.. を使わずに渡してください: $1" >&2; return 1; }
  printf '%s\n' "$path"
}

[[ $# -ge 1 ]] || usage
FILE="$1"
shift
PR=""
if [[ $# -ge 1 && "$1" != --* ]]; then
  PR="$1"
  shift
fi
ATTACH=()
while [[ $# -gt 0 ]]; do
  [[ "$1" == --attach && $# -ge 2 ]] || usage
  [[ -f "$2" ]] || { echo "画像がありません: $2" >&2; exit 2; }
  # この後でディレクトリを移るため、絶対パスにしておく。
  image="$(abspath "$2")" || exit 2
  ATTACH+=(--attach "$image")
  shift 2
done

[[ -f "$FILE" ]] || { echo "ファイルがありません: $FILE" >&2; exit 2; }
[[ -z "$PR" || "$PR" =~ ^[0-9]+$ ]] || { echo "PR 番号は数値で渡してください（現在: $PR）" >&2; exit 2; }
FILE="$(abspath "$FILE")" || exit 2

# ファイル名が `-` でも標準入力を読まないよう、リダイレクトで渡す。
if ! grep -q '[^[:space:]]' < "$FILE"; then
  echo "本文が空です。差し替えません: $FILE" >&2
  exit 3
fi

# gh はリポジトリの特定に git を使うため、打った場所のリポジトリのルートで打つ。
cd -- "$(git rev-parse --show-toplevel)"
gh pr edit ${PR:+"$PR"} --body-file "$FILE" ${ATTACH[@]+"${ATTACH[@]}"} || { echo "gh pr edit が失敗しました" >&2; exit 4; }
