#!/usr/bin/env bash
# hq_address.sh — sessionId から、そのセッションの今の宛先を引く。調べて出すだけで、何も送らない。
#
# 使い方:
#   hq_address.sh <sessionId>
#
# アカウントを切り替えたり開き直したりすると、内部名・ref・ソケットは変わるが、sessionId は変わらない。
# 共有先と各アカウントの home/sessions のすべてを見て、その sessionId で生きているもののうち、
# updatedAt が最新の 1 件を、タブ区切りの 1 行で出す。
#   uds:<ソケット>	<内部名>	<pid>
# SendMessage の宛先には、1 列目の uds:… をそのまま使える。
# 見つからないときは、理由を stderr に出して終了 1。引数が違うときは終了 2。登録の検索そのものが失敗したときは終了 3（無いとは言えない）。
# 登録の置き場は _sessions.sh の環境変数で差し替えられる。
set -euo pipefail

# shellcheck source=_store.sh
. "$(dirname "$0")/_store.sh"
# shellcheck source=_sessions.sh
. "$(dirname "$0")/_sessions.sh"

[ $# -eq 1 ] && [ -n "$1" ] || { echo "使い方: hq_address.sh <sessionId>" >&2; exit 2; }

# 検索の終了 1 は「生きているものが無い」。それ以外は検索そのものの失敗で、無いとは言えない
if scan=$(hq_sessions_scan --session-id "$1"); then rc=0; else rc=$?; fi
if [ "$rc" -ne 0 ] && [ "$rc" -ne 1 ]; then
  echo "hq_address.sh: 登録の検索に失敗しました（終了 $rc）。生きているセッションが無いとは言えません" >&2
  exit 3
fi
row=${scan%%$'\n'*}
if [ -z "$row" ]; then
  echo "hq_address.sh: sessionId $1 の、生きているセッションが見つかりません" >&2
  exit 1
fi
printf '%s\n' "$row" | awk -F'\t' '{print $4 "\t" $5 "\t" $3}'
