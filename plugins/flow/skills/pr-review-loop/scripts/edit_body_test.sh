#!/usr/bin/env bash
# edit-body.sh のテスト。gh を偽物に差し替え、渡した引数だけを見る。GitHub には触れない。
set -uo pipefail

SCRIPT="$(cd -- "$(dirname -- "$0")" && pwd)/edit-body.sh"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
TMP="$(cd -- "$TMP" && pwd -P)"
mkdir -p "$TMP/bin" "$TMP/repo/sub"
git init -q "$TMP/repo"

cat > "$TMP/bin/gh" <<'GH'
#!/usr/bin/env bash
printf '%s\n' "$@" > "$GH_LOG"
exit "${GH_EXIT:-0}"
GH
chmod +x "$TMP/bin/gh"
export PATH="$TMP/bin:$PATH" GH_LOG="$TMP/log"

cd -- "$TMP/repo/sub"
printf '本文\n' > body.md
printf ' \n\t\n' > blank.md
: > before.png
: > 'after 1.png'
mkdir -p shots ../real
: > shots/list.png
: > ../real/target.png
# Git Bash の既定ではリンクにならず複製になる。リンクを作れたときだけ、リンクのケースを試す。
ln -s ../real/target.png link.png 2>/dev/null
ln -s ../real linkdir 2>/dev/null

fails=0
# check <名前> <期待する終了コード> <期待する gh の引数（呼ばれないときは -）> <edit-body.sh の引数...>
check() {
  local name="$1" want_code="$2" want_args="$3" code got
  shift 3
  rm -f "$GH_LOG"
  bash "$SCRIPT" "$@" >/dev/null 2>&1
  code=$?
  got=-
  [[ -f "$GH_LOG" ]] && got="$(cat "$GH_LOG")"
  if [[ "$code" == "$want_code" && "$got" == "$want_args" ]]; then
    echo "ok: $name"
  else
    echo "NG: $name（終了 $code、期待 $want_code）"
    printf '引数:\n%s\n期待:\n%s\n' "$got" "$want_args"
    fails=$((fails + 1))
  fi
}
lines() { printf '%s\n' "$@"; }

S="$TMP/repo/sub"
check "番号なし" 0 "$(lines pr edit --body-file "$S/body.md")" body.md
check "番号あり" 0 "$(lines pr edit 12 --body-file "$S/body.md")" body.md 12
check "画像は絶対パスで渡す" 0 \
  "$(lines pr edit 12 --body-file "$S/body.md" --attach "$S/before.png" --attach "$S/after 1.png")" \
  body.md 12 --attach before.png --attach 'after 1.png'
check "番号なしで画像あり" 0 \
  "$(lines pr edit --body-file "$S/body.md" --attach "$S/before.png")" body.md --attach before.png
check "画像が本文と別のディレクトリにある" 0 \
  "$(lines pr edit 12 --body-file "$S/body.md" --attach "$S/shots/list.png")" body.md 12 --attach shots/list.png
check "パスの .. は畳む" 0 \
  "$(lines pr edit 12 --body-file "$S/body.md" --attach "$S/shots/list.png")" ./shots/../body.md 12 --attach ./shots/../shots/list.png
if [[ -L link.png && -L linkdir ]]; then
  check "画像がシンボリックリンクでもリンク先に直さない" 0 \
    "$(lines pr edit 12 --body-file "$S/body.md" --attach "$S/link.png" --attach "$S/linkdir/target.png")" \
    body.md 12 --attach link.png --attach linkdir/target.png
  # linkdir/.. の実体は repo で、文字の上で畳むと repo/sub になる。両方に同じ名前のファイルを置く。
  printf '別の本文\n' > ../body.md
  : > ../before.png
  check "リンクの後の .. で別の本文になるときは止める" 2 - linkdir/../body.md 12
  check "リンクの後の .. で別の画像になるときは止める" 2 - body.md 12 --attach linkdir/../before.png
else
  echo "skip: シンボリックリンクを作れない環境のため、リンクのケースを試さない"
fi
check "空白だけの本文は画像があっても止める" 3 - blank.md 12 --attach before.png
check "画像がない" 2 - body.md 12 --attach none.png
check "画像の指定がない" 2 - body.md 12 --attach
check "番号が数値でない" 2 - body.md abc
check "知らない引数" 2 - body.md 12 --other
check "引数なし" 2 -
export GH_EXIT=1
check "gh の失敗" 4 "$(lines pr edit 12 --body-file "$S/body.md")" body.md 12
check "画像を渡したときの gh の失敗" 4 \
  "$(lines pr edit 12 --body-file "$S/body.md" --attach "$S/before.png" --attach "$S/after 1.png")" \
  body.md 12 --attach before.png --attach 'after 1.png'

[[ "$fails" == 0 ]] || { echo "$fails 件失敗"; exit 1; }
echo "すべて通った"
