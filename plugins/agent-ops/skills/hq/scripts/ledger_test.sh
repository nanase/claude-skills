#!/usr/bin/env bash
# ledger_test.sh — ledger.sh の add cleanup が、名前の空白の種類に左右されないことを確かめる。
#
# `bash ledger_test.sh` で走る。CI には載せていない。ledger.sh の名前の比べ方を触るときに手元で走らせること。
# 保管先と登録簿は一時ディレクトリに作り、本物の台帳と登録簿には触れない。
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ledger=${LEDGER:-$here/ledger.sh}
tmp=$(mktemp -d)
sleep 300 & child=$!
trap 'kill "$child" 2>/dev/null || true; rm -rf "$tmp"' EXIT

export HQ_STORE="$tmp/store" HQ_SESSIONS_DIR="$tmp/sessions"
mkdir -p "$HQ_STORE" "$HQ_SESSIONS_DIR"

# 登録簿の名前は、S 番号と題の間がノーブレークスペース（U+00A0）になっている。
. "$here/_store.sh"
start=$(hq_proc_start "$child")
printf '{"pid":%s,"procStart":"%s","name":"S45\xc2\xa0検索結果の並び順を直す"}\n' "$child" "$start" > "$HQ_SESSIONS_DIR/$child.json"

fail=0
check() { # check <説明> <期待: ok|ng> <名前>
  local out rc=0
  out=$("$ledger" add cleanup S45 "$3" 2>&1) || rc=$?
  if { [ "$2" = ok ] && [ "$rc" -eq 0 ]; } || { [ "$2" = ng ] && [ "$rc" -ne 0 ]; }; then
    echo "ok   $1"
  else
    echo "FAIL $1 (rc=$rc): $out"; fail=1
  fi
  rm -rf "$HQ_STORE/ledger"
}

check "普通の空白で渡しても見つかる" ok "S45 検索結果の並び順を直す"
check "NBSP のまま渡しても見つかる" ok $'S45\xc2\xa0検索結果の並び順を直す'
check "前後の空白があっても見つかる" ok $' S45\xc2\xa0検索結果の並び順を直す\xc2\xa0'
check "名前の頭だけでは見つからない" ng "S4"
check "別の名前は見つからない" ng "S46 検索結果の並び順を直す"

exit "$fail"
