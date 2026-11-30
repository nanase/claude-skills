#!/usr/bin/env bash
# hq_session_test.sh — hq_address.sh と hq_check.sh が、古い登録や死んだ pid を選ばず、
# リンクの掛け直し・切り替えの検知・子の対応を取り違えないことを確かめる。
#
# `bash hq_session_test.sh` で走る。CI には載せていない。これらのスクリプトを触るときに手元で走らせること。
# 登録・保管先・アカウントの home は一時ディレクトリに作り、本物には触れない。
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
tmp=$(mktemp -d)
pids=()
trap 'kill "${pids[@]}" 2>/dev/null || true; rm -rf "$tmp"' EXIT
. "$here/_store.sh"

fail=0
ok() { echo "ok   $1"; }
ng() { echo "FAIL $1${2:+: $2}"; fail=1; }
expect_eq() { # expect_eq <説明> <期待> <実際>
  if [ "$2" = "$3" ]; then ok "$1"; else ng "$1" "期待 [$2] 実際 [$3]"; fi
}

new_live() { sleep 300 & pids+=("$!"); }
last_pid() { echo "${pids[${#pids[@]}-1]}"; }

# entry <フォルダ> <sessionId> <pid> <updatedAt> <socket> <名前> [cwd] [procStart]
entry() {
  local dir=$1 sid=$2 pid=$3 upd=$4 sock=$5 name=$6 cwd=${7:-/x} start=${8:-}
  [ -n "$start" ] || start=$(hq_proc_start "$pid")
  mkdir -p "$dir"
  printf '{"pid":%s,"sessionId":"%s","cwd":"%s","procStart":"%s","messagingSocketPath":"%s","name":"%s","updatedAt":%s}\n' \
    "$pid" "$sid" "$cwd" "$start" "$sock" "$name" "$upd" > "$dir/$pid.json"
  [ -z "$sock" ] || : > "$sock"
}

# ---- A: hq_address.sh ----
d1="$tmp/a/shared" d2="$tmp/a/profile"
export HQ_SESSION_DIRS="$d1:$d2"
new_live; old=$(last_pid)
new_live; new=$(last_pid)
new_live; mismatch=$(last_pid)
new_live; nosock=$(last_pid)
dead=999999; kill -0 "$dead" 2>/dev/null && dead=999998

entry "$d1" SID-A "$old" 1000 "$tmp/old.sock" old-name
entry "$d2" SID-A "$new" 2000 "$tmp/new.sock" new-name
entry "$d2" SID-B "$mismatch" 9000 "$tmp/other.sock" other-name
entry "$d1" SID-A "$dead" 5000 "$tmp/dead.sock" dead-name /x 1
entry "$d1" SID-A "$mismatch" 6000 "$tmp/mismatch.sock" mismatch-name /x 1
entry "$d1" SID-A "$nosock" 7000 "$tmp/gone.sock" nosock-name
rm -f "$tmp/gone.sock"

expect_eq "A: 生きているもののうち updatedAt が最新を選ぶ" \
  "uds:$tmp/new.sock	new-name	$new" "$("$here/hq_address.sh" SID-A)"

kill "$new"; wait "$new" 2>/dev/null || true
expect_eq "A: 最新が死ぬと、次に新しい生きている登録を選ぶ（死んだ・開始時刻が違う・ソケットが無いは選ばない）" \
  "uds:$tmp/old.sock	old-name	$old" "$("$here/hq_address.sh" SID-A)"

rc=0; "$here/hq_address.sh" SID-NONE 2> /dev/null || rc=$?
expect_eq "A: 見つからなければ終了 1" 1 "$rc"
rc=0; "$here/hq_address.sh" 2> /dev/null || rc=$?
expect_eq "A: 引数が無ければ終了 2" 2 "$rc"
# 同じ (sessionId, pid) が複数のフォルダにあるとき、更新の新しい方を使う。先に読む方が古くても、死んでいても負けない
new_live; dup=$(last_pid)
entry "$d1" SID-D "$dup" 1000 "$tmp/dup-old.sock" dup-old
entry "$d2" SID-D "$dup" 2000 "$tmp/dup-new.sock" dup-new
expect_eq "A: 同じ pid の登録が複数あれば、後に読む新しい方を使う" \
  "uds:$tmp/dup-new.sock	dup-new	$dup" "$("$here/hq_address.sh" SID-D)"
rm -f "$tmp/dup-new.sock"
expect_eq "A: 新しい方のソケットが消えていれば、生きている古い方を使う" \
  "uds:$tmp/dup-old.sock	dup-old	$dup" "$("$here/hq_address.sh" SID-D)"
new_live; dup2=$(last_pid)
entry "$d1" SID-E "$dup2" 1000 "$tmp/e-gone.sock" e-gone
entry "$d2" SID-E "$dup2" 2000 "$tmp/e-live.sock" e-live
rm -f "$tmp/e-gone.sock"
expect_eq "A: 先に読む方のソケットが消えていても、後の生きている登録を選ぶ" \
  "uds:$tmp/e-live.sock	e-live	$dup2" "$("$here/hq_address.sh" SID-E)"
# 型の壊れた登録があっても、ほかの登録を読める（想定外の失敗にしない）
mkdir -p "$d1"; printf '{"pid":1,"sessionId":"SID-E","messagingSocketPath":["x"]}\n' > "$d1/bad.json"
expect_eq "A: 型の壊れた登録は読み飛ばす" \
  "uds:$tmp/e-live.sock	e-live	$dup2" "$("$here/hq_address.sh" SID-E)"
# 登録の検索そのものが失敗したら、「HQ が無い」（終了 1）とは言わず、終了 3 にする
stub_a="$tmp/stub-a"; mkdir -p "$stub_a"
printf '#!/bin/sh\nexit 3\n' > "$stub_a/python3"; chmod +x "$stub_a/python3"
export HQ_SESSION_DIRS="$d1:$d2"
rc=0; PATH="$stub_a:$PATH" "$here/hq_address.sh" SID-E 2> /dev/null || rc=$?
expect_eq "A: 検索が失敗したら終了 3（見つからない 1 と分ける）" 3 "$rc"
# 読めない登録ファイル（権限など）は、読み飛ばして「HQ が無い」とせず、終了 3 にする（root では権限で弾けないので飛ばす）
if [ "$(id -u)" != 0 ]; then
  d3="$tmp/a/unreadable"; mkdir -p "$d3"
  printf '{"pid":1,"sessionId":"SID-U","messagingSocketPath":"/x"}\n' > "$d3/1.json"; chmod 000 "$d3/1.json"
  export HQ_SESSION_DIRS="$d3"
  rc=0; "$here/hq_address.sh" SID-U 2> /dev/null || rc=$?
  expect_eq "A: 読めない登録ファイルがあれば終了 3（見つからない 1 と分ける）" 3 "$rc"
  chmod 600 "$d3/1.json"
fi
unset HQ_SESSION_DIRS

# ---- B: hq_check.sh ----
export HQ_STORE="$tmp/store" HQ_SHARED_SESSIONS="$tmp/b/shared" HQ_PROFILES_GLOB="$tmp/b/profiles/*/home"
export CLAUDE_CODE_SESSION_ID=SID-HQ
mkdir -p "$HQ_STORE/.done" "$HQ_SHARED_SESSIONS" "$tmp/b/profiles/p1/home" "$tmp/b/profiles/p2/home"
check() { "$here/hq_check.sh" 2>&1; }

# ① リンク: 実ディレクトリは写してリンクに戻す。無いものはリンクだけ作る。リンク済みは何もしない
new_live; hq=$(last_pid)
entry "$tmp/b/profiles/p1/home/sessions" SID-HQ "$hq" 3000 "$tmp/hq1.sock" hq-name
out=$(check)
grep -q '^LINK=fixed .*p1/home' <<< "$out" && ok "①: 実ディレクトリを直した" || ng "①: 実ディレクトリを直した" "$out"
grep -q '^LINK=fixed .*p2/home' <<< "$out" && ok "①: sessions が無いアカウントにリンクを作った" || ng "①: sessions が無いアカウントにリンクを作った" "$out"
expect_eq "①: p1 の sessions はリンクになった" "$(readlink -f "$HQ_SHARED_SESSIONS")" "$(readlink -f "$tmp/b/profiles/p1/home/sessions")"
[ -f "$HQ_SHARED_SESSIONS/$hq.json" ] && ok "①: 登録が共有先へ写った" || ng "①: 登録が共有先へ写った"
ls -d "$tmp"/b/profiles/p1/home/sessions.pre-share-* > /dev/null 2>&1 && ok "①: 元の中身は退避された" || ng "①: 元の中身は退避された"
out=$(check)
grep -qx 'LINK=ok' <<< "$out" && ok "①: 掛け直した後は LINK=ok" || ng "①: 掛け直した後は LINK=ok" "$out"

# ①: 同じ pid の登録が共有先とアカウント側にあり、アカウント側が新しければ、共有先に新しい方が残る
new_live; rl=$(last_pid)
entry "$HQ_SHARED_SESSIONS" SID-RL "$rl" 1000 "$tmp/rl.sock" rl-old
rm -rf "$tmp/b/profiles/p1/home/sessions"
entry "$tmp/b/profiles/p1/home/sessions" SID-RL "$rl" 2000 "$tmp/rl.sock" rl-new
touch -d '2 minutes ago' "$HQ_SHARED_SESSIONS/$rl.json"
check > /dev/null
grep -q '"name":"rl-new"' "$HQ_SHARED_SESSIONS/$rl.json" && ok "①: 新しい登録を古い共有先の写しで失わない" || ng "①: 新しい登録を古い共有先の写しで失わない" "$(cat "$HQ_SHARED_SESSIONS/$rl.json")"

# ①: 2 つのアカウントを順に統合しても、同じ pid の登録は更新の新しい方が共有先に残る（先に古い方、後に新しい方）
new_live; rm2=$(last_pid)
rm -rf "$tmp/b/profiles/p1/home/sessions" "$tmp/b/profiles/p2/home/sessions"
entry "$tmp/b/profiles/p1/home/sessions" SID-RM "$rm2" 1000 "$tmp/rm.sock" rm-old
entry "$tmp/b/profiles/p2/home/sessions" SID-RM "$rm2" 2000 "$tmp/rm.sock" rm-new
touch -d '5 minutes ago' "$tmp/b/profiles/p1/home/sessions/$rm2.json"
touch -d '1 minute ago' "$tmp/b/profiles/p2/home/sessions/$rm2.json"
rm -f "$HQ_SHARED_SESSIONS/$rm2.json"
check > /dev/null
grep -q '"name":"rm-new"' "$HQ_SHARED_SESSIONS/$rm2.json" && ok "①: 複数のアカウントを順に統合しても新しい登録が残る" || ng "①: 複数のアカウントを順に統合しても新しい登録が残る" "$(cat "$HQ_SHARED_SESSIONS/$rm2.json")"

# ② 切り替えの検知
grep -qx "HQ_TO=uds:$tmp/hq1.sock" <<< "$out" && ok "②: 自分の宛先を出す" || ng "②: 自分の宛先を出す" "$out"
grep -qx 'SWITCHED=no' <<< "$out" && ok "②: 前回と同じなら no（1 回目の後）" || ng "②: 前回と同じなら no" "$out"
new_live; hq2=$(last_pid)
entry "$HQ_SHARED_SESSIONS" SID-HQ "$hq2" 4000 "$tmp/hq2.sock" hq-name2
out=$(check)
grep -qx 'SWITCHED=yes' <<< "$out" && ok "②: 宛先が変わったら yes" || ng "②: 宛先が変わったら yes" "$out"
grep -qx "HQ_TO=uds:$tmp/hq2.sock" <<< "$out" && ok "②: 新しい宛先を出す" || ng "②: 新しい宛先を出す" "$out"
rm -rf "$HQ_STORE/.hq_address"
grep -qx 'SWITCHED=first' <<< "$(check)" && ok "②: 前回値が無ければ first" || ng "②: 前回値が無ければ first"

# ③ 子
mkdir -p "$tmp/wt/s1-live" "$tmp/wt/s10-other" "$tmp/wt/s2-stopped"
new_live; c1=$(last_pid)
new_live; c10=$(last_pid)
entry "$HQ_SHARED_SESSIONS" SID-C1 "$c1" 4100 "$tmp/c1.sock" child-1 "$tmp/wt/s1-live"
entry "$HQ_SHARED_SESSIONS" SID-C10 "$c10" 4200 "$tmp/c10.sock" child-10 "$tmp/wt/s10-other/app"
printf -- '---\ntitle: live\nworktree:\nworktree: %s\n---\n' "$tmp/wt/s1-live" > "$HQ_STORE/h-live.md"
printf -- '---\ntitle: stopped\nworktree: %s\n---\n' "$tmp/wt/s2-stopped" > "$HQ_STORE/h-stopped.md"
printf -- '---\ntitle: gone\nworktree: %s\n---\n' "$tmp/wt/none" > "$HQ_STORE/h-gone.md"
printf -- '---\ntitle: unlaunched\n---\n' > "$HQ_STORE/h-unlaunched.md"
printf -- '---\ntitle: done\nworktree: %s\n---\n' "$tmp/wt/s1-live" > "$HQ_STORE/.done/h-done.md"
out=$(check)
grep -qx "CHILD=h-live.md to=uds:$tmp/c1.sock name=child-1 pid=$c1" <<< "$out" && ok "③: 動いている子の宛先を出す" || ng "③: 動いている子の宛先を出す" "$out"
grep -qx "CHILD_STOPPED=h-stopped.md worktree=$tmp/wt/s2-stopped" <<< "$out" && ok "③: 止まった子を出す" || ng "③: 止まった子を出す" "$out"
grep -q "^CHILD_STOPPED=h-gone.md .*作業ツリーが無い" <<< "$out" && ok "③: 作業ツリーが無い子を出す" || ng "③: 作業ツリーが無い子を出す" "$out"
grep -q 'h-unlaunched\|h-done' <<< "$out" && ng "③: 未着手と .done は出さない" "$out" || ok "③: 未着手と .done は出さない"
grep -q 'name=child-10' <<< "$out" && ng "③: s1 の作業ツリーに s10 の子を当てない" "$out" || ok "③: s1 の作業ツリーに s10 の子を当てない"

# ③: 登録の検索そのものが失敗したら、止まった子とは言わない
stub="$tmp/stub-bin"; mkdir -p "$stub"
printf '#!/bin/sh\nexit 3\n' > "$stub/python3"; chmod +x "$stub/python3"
out=$(PATH="$stub:$PATH" check)
grep -q '^CHILD_UNKNOWN=h-stopped.md .*終了 3' <<< "$out" && ok "③: 検索が失敗したら CHILD_UNKNOWN を出す" || ng "③: 検索が失敗したら CHILD_UNKNOWN を出す" "$out"
grep -q '^CHILD_STOPPED=h-stopped.md' <<< "$out" && ng "③: 検索が失敗したときは止まったと言わない" "$out" || ok "③: 検索が失敗したときは止まったと言わない"

exit "$fail"
