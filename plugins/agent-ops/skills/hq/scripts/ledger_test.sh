#!/usr/bin/env bash
# ledger_test.sh — ledger.sh の add cleanup が名前の空白の種類に左右されないことと、依頼の URL・選択肢・優先度の書き込みを確かめる。
#
# `bash ledger_test.sh` で走る。ledger.sh を触るときに手元で走らせること。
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

# ここから、依頼の足し方。
same() { # same <説明> <期待> <実際>
  if [ "$2" = "$3" ]; then echo "ok   $1"; else printf 'FAIL %s\n--- 期待\n%s\n--- 実際\n%s\n' "$1" "$2" "$3"; fail=1; fi
}
refuse() { # refuse <説明> <標準入力> <期待する文の一部> <引数>...
  local name=$1 input=$2 want=$3 out rc=0
  shift 3
  out=$(printf '%s' "$input" | "$ledger" "$@" 2>&1) || rc=$?
  if [ "$rc" -eq 2 ] && [[ "$out" == *"$want"* ]]; then echo "ok   $name"; else echo "FAIL $name (rc=$rc): $out"; fail=1; fi
}
field() { hq_field "$HQ_STORE/ledger/main/$1.md" "$2"; }

rm -rf "$HQ_STORE"
mkdir -p "$HQ_STORE"
prio=(--priority urgent --reason "子が答えを待って停止")
questions='[{"name":"試作","recommend":"C","options":["A","B","C","全て不採用"]},
 {"name":"ページ名","options":[{"label":"ア","text":"道具の \"一覧\""},{"label":"イ","text":"道具箱: 小"}]}]'

"$ledger" add U S12 "Ready にする" --host -- gh pr ready 103 > /dev/null
"$ledger" add merge S10 101 > /dev/null
"$ledger" add close - 99 > /dev/null
same "優先度と URL の無い依頼は、これまでと同じ形で並ぶ" '- 🙋 U1 S12 Ready にする（別の環境で打ち、終わったら「U1 打った」と伝えてください）

  ```sh
  gh pr ready 103
  ```

- 🔀 #101 のマージ（S10）
- 🔒 #99 のクローズ' "$("$ledger" list ask)"
rm -rf "$HQ_STORE/ledger"

same "画面の承認に番号が付く" U2 "$("$ledger" add ask S40 "色の変換ページの画面" "${prio[@]}" --url https://example.com/a?b=1 --about "暗い配色を見てください" < /dev/null)"
same "案の選択に番号が付く" U3 "$(printf '%s' "$questions" | "$ledger" add ask S41 "試作の選択" --priority soon --reason "次の作業が待機" --questions)"
"$ledger" add U S15 "環境変数の追加" --priority anytime --reason "急がない" --host -- fly set --url x > /dev/null
echo 詳細 | "$ledger" add R S11 "文言が無い" "${prio[@]}" > /dev/null
same "種類は U のまま、答え方を ask に持つ" "U approve urgent https://example.com/a?b=1" "$(field U2 kind) $(field U2 ask) $(field U2 priority) $(field U2 url)"
same "選ぶ項目は 1 行の JSON にそろう" "$(jq -c 'map(.options |= map(if type == "string" then {label: .} else . end))' <<< "$questions")" "$(field U3 questions)"
same "-- より後ろはコマンドのまま残る" "fly set --url x" "$(field U4 command)"
same "依頼が URL・説明・選択肢と一緒に並ぶ" '- 👀 U2 S40 色の変換ページの画面（急ぎ: 子が答えを待って停止）
  - https://example.com/a?b=1
  - 暗い配色を見てください
- 🗳️ U3 S41 試作の選択（早めに: 次の作業が待機）
  - 試作: A / B / C（おすすめ） / 全て不採用
  - ページ名: ア「道具の "一覧"」 / イ「道具箱: 小」
- 🙋 U4 S15 環境変数の追加（いつでも: 急がない）（別の環境で打ち、終わったら「U4 打った」と伝えてください）

  ```sh
  fly set --url x
  ```' "$("$ledger" list ask)"
same "報告にも優先度が付く" "- R1 S11 文言が無い（急ぎ: 子が答えを待って停止）" "$("$ledger" list R)"

"$ledger" set U4 done
same "見て答えてもらう依頼だけなら、見張る対象は無い" "WATCH=nothing" "$("$here/watch.sh" --status)"

refuse "優先度が要る" "" "--priority と --reason が要ります" add ask S1 見出し
refuse "理由の無い優先度は受けない" "" "--reason で理由を" add ask S1 見出し --priority urgent
refuse "知らない優先度は受けない" "" "urgent・soon・anytime" add ask S1 見出し --priority 急ぎ --reason 理由
refuse "http と https のほかの URL は受けない" "" "http:// か https://" add ask S1 見出し "${prio[@]}" --url file:///etc/hosts
refuse "JSON でない項目は受けない" "試作: A" "JSON として読めません" add ask S1 見出し "${prio[@]}" --questions
refuse "空の標準入力は受けない" "" "JSON を 1 つだけ" add ask S1 見出し "${prio[@]}" --questions
refuse "選択肢が 1 つの項目は受けない" '[{"name":"試作","options":["A"]}]' "2 つ以上" add ask S1 見出し "${prio[@]}" --questions
refuse "おすすめの打ち間違いを受けない" '[{"name":"試作","recommend":"D","options":["A","B"]}]' "recommend が選択肢にありません" add ask S1 見出し "${prio[@]}" --questions
refuse "おすすめは 1 つだけ受ける" '[{"name":"カード","multiple":true,"recommend":["A","B"],"options":["A","B","C"]}]' "1 つだけ書いて" add ask S1 見出し "${prio[@]}" --questions
refuse "同じ選択肢を受けない" '[{"name":"試作","options":["A","A"]}]' "同じ label" add ask S1 見出し "${prio[@]}" --questions
refuse "multiple の打ち間違いを受けない" '[{"name":"カード","multiple":"yes","options":["A","B"]}]' "true か false" add ask S1 見出し "${prio[@]}" --questions
refuse "1 つだけ選ぶ項目では exclusive を受けない" '[{"name":"カード","options":["A",{"label":"全て不採用","exclusive":true}]}]' "multiple を true にした項目でだけ" add ask S1 見出し "${prio[@]}" --questions
refuse "選ぶ項目は add ask でだけ受ける" "" "add ask でだけ" add merge S1 5 --questions
refuse "--questions の付け忘れを受けない" '[{"name":"試作","options":["A","B"]}]' "--questions を付けて" add ask S1 見出し "${prio[@]}"
refuse "パネルに出せない長さの URL を受けない" "" "1000 文字まで" add ask S1 見出し "${prio[@]}" --url "https://example.com/$(printf '%01000d' 0)"
same "弾いた依頼に番号を使わない" 4 "$(cat "$HQ_STORE/counters/U")"

"$ledger" set U2 done
"$ledger" set U3 done
multiple='[{"name":"カード","multiple":true,"recommend":"A","options":["A","B",{"label":"全て不採用","exclusive":true}]},{"name":"試作","multiple":false,"options":["A",{"label":"B","exclusive":false}]}]'
same "複数選べる依頼を足せる" U5 "$(printf '%s' "$multiple" | "$ledger" add ask S41 "カードの選択" "${prio[@]}" --questions)"
same "複数選べる印と、一緒に選べない印を持つ" '[{"name":"カード","multiple":true,"recommend":"A","options":[{"label":"A"},{"label":"B"},{"label":"全て不採用","exclusive":true}]},{"name":"試作","options":[{"label":"A"},{"label":"B"}]}]' "$(field U5 questions)"
same "複数選べる項目が一覧で分かる" '- 🗳️ U5 S41 カードの選択（急ぎ: 子が答えを待って停止）
  - カード（複数選択可）: A（おすすめ） / B / 全て不採用
  - 試作: A / B' "$("$ledger" list ask)"

for origin in https://github.com/o/r.git git@github.com:o/r.git ssh://git@github.com/o/r https://gitlab.com/o/r.git; do
  repo="$tmp/repo"
  rm -rf "$repo"
  git init -q "$repo"
  git -C "$repo" remote add origin "$origin"
  want=https://github.com/o/r/pull/7
  [[ "$origin" != *gitlab* ]] || want=""
  HQ_STORE="$repo/.claude/handoff" "$ledger" add merge S1 7 > /dev/null
  same "マージの URL: $origin" "$want" "$(hq_field "$repo/.claude/handoff/ledger/main/merge-7.md" url)"
done
# フォークでは、gh と同じリポジトリを指す
fork_url() {
  HQ_STORE="$tmp/repo/.claude/handoff" "$ledger" add merge S1 7 > /dev/null
  hq_field "$tmp/repo/.claude/handoff/ledger/main/merge-7.md" url
}
git -C "$tmp/repo" remote set-url origin https://github.com/me/r.git
git -C "$tmp/repo" remote add upstream https://github.com/o/r.git
same "フォークでは upstream を指す" https://github.com/o/r/pull/7 "$(fork_url)"
git -C "$tmp/repo" config remote.origin.gh-resolved base
same "gh で決めたリモートを優先する" https://github.com/me/r/pull/7 "$(fork_url)"
git -C "$tmp/repo" config remote.origin.gh-resolved p/r
same "gh で決めたリポジトリを優先する" https://github.com/p/r/pull/7 "$(fork_url)"
HQ_STORE="$tmp/repo/.claude/handoff" "$ledger" add close - 8 --url https://example.com/8 > /dev/null
same "渡した URL を優先する" https://example.com/8 "$(hq_field "$tmp/repo/.claude/handoff/ledger/main/close-8.md" url)"

exit "$fail"
