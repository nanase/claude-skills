#!/usr/bin/env bash
# hq_check.sh — HQ が返事をするたびに最初に流す確かめ。調べて出すだけで、送信・停止・他セッションの操作はしない。
# 出力の読み方と、出た後の動きは ../SKILL.md の「返事のたびに最初に確かめる」にある。
#
# 使い方:
#   hq_check.sh
#
# 自分（HQ）の sessionId は、環境変数 CLAUDE_CODE_SESSION_ID から取る。
#
# 出力は key=value の行で、次の 3 段に分かれる。
#   ① リンク   各アカウントの home/sessions が実ディレクトリなら、中身を共有先へ写してリンクに戻す
#       LINK=ok
#       LINK=fixed <home>
#       LINK=failed <home> (理由)
#   ② 自分     HQ の今の宛先と、前回の値との比較。前回値は $HQ_STORE/.hq_address/<sessionId> に残す
#       HQ_SESSION_ID=<sessionId>
#       HQ_TO=uds:<ソケット>
#       SWITCHED=yes|no|first   yes は前回と違う（切り替わった）、first は前回値が無い
#   ③ 子       ハンドオフの worktree: が残っているもの（.done は除く）ごとに 1 行
#       CHILD=<ハンドオフ> to=uds:<ソケット> name=<内部名> pid=<pid>
#       CHILD_STOPPED=<ハンドオフ> worktree=<パス>   その作業ツリーで動く Claude が無い（止まっている）
#       CHILD_STOPPED=<ハンドオフ> worktree=<パス> (作業ツリーが無い)
#       CHILD_UNKNOWN=<ハンドオフ> worktree=<パス> (登録の検索に失敗: 終了 <コード>)   止まったとは言えない。立ち上げ直さない
#
# 終了コードは、確かめを最後まで行えれば 0。CLAUDE_CODE_SESSION_ID が無いときは 2。
# 登録の置き場は _sessions.sh の環境変数、保管先は _store.sh の HQ_STORE で差し替えられる。
set -euo pipefail

# shellcheck source=_store.sh
. "$(dirname "$0")/_store.sh"
# shellcheck source=_sessions.sh
. "$(dirname "$0")/_sessions.sh"

own=${CLAUDE_CODE_SESSION_ID:-}
[ -n "$own" ] || { echo "hq_check.sh: CLAUDE_CODE_SESSION_ID が空です。HQ のセッションの中で打ってください" >&2; exit 2; }

# ① リンク
links=$(hq_relink_sessions) || true
if [ -n "$links" ]; then echo "$links"; else echo "LINK=ok"; fi

# ② 自分
echo "HQ_SESSION_ID=$own"
row=$(hq_sessions_scan --session-id "$own" | head -n 1) || true
if [ -z "$row" ]; then
  echo "HQ_TO=unknown"
  echo "SWITCHED=unknown"
else
  now=$(printf '%s' "$row" | cut -f4)
  state_dir="$HQ_STORE/.hq_address"
  state="$state_dir/$own"
  echo "HQ_TO=$now"
  if [ ! -f "$state" ]; then
    echo "SWITCHED=first"
  elif [ "$(cat "$state")" = "$now" ]; then
    echo "SWITCHED=no"
  else
    echo "SWITCHED=yes"
  fi
  mkdir -p "$state_dir"
  printf '%s\n' "$now" > "$state"
fi

# ③ 子
shopt -s nullglob
for file in "$HQ_STORE"/*.md; do
  worktree=$(hq_field "$file" worktree)
  [ -n "$worktree" ] || continue
  name=$(basename "$file")
  if [ ! -d "$worktree" ]; then
    echo "CHILD_STOPPED=$name worktree=$worktree (作業ツリーが無い)"
    continue
  fi
  # 終了 1 は「動いているものが無い」、それ以外は検索の失敗。失敗を止まった子と取り違えない（重複起動を避ける）
  if scan=$(hq_sessions_scan --cwd "$worktree"); then rc=0; else rc=$?; fi
  row=${scan%%$'\n'*}
  if [ "$rc" -ne 0 ] && [ "$rc" -ne 1 ]; then
    echo "CHILD_UNKNOWN=$name worktree=$worktree (登録の検索に失敗: 終了 $rc)"
  elif [ -z "$row" ]; then
    echo "CHILD_STOPPED=$name worktree=$worktree"
  else
    IFS=$'\t' read -r _ _ pid to child_name _ <<< "$row"
    echo "CHILD=$name to=$to name=$child_name pid=$pid"
  fi
done
