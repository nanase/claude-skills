#!/usr/bin/env bash
# orca.sh — Orca で動く HQ が、子のワークスペースを作って起動し、状態を確かめ、完了後に片付ける。
# 手順の理由は ../ORCA.md にある。環境変数 ORCA_CLI_COMMAND（Orca が設定する）の CLI を使う。
#
# 使い方:
#   orca.sh launch <ハンドオフ> <ワークスペース名> [--opus]
#       origin/main を取り直し、HQ のワークスペースの子としてワークスペースを作り、子をチャットで起動する。
#       モデルとエフォートは常に明示して渡す。既定は sonnet、--opus のときだけ opus。エフォートは high。
#       Orca の既定のモデルに任せると、Orca の設定しだいで Opus になる。起動したモデルを MODEL= で出す
#       子へ渡す 3 行は、ハンドオフの title、メインの作業ツリーからの絶対パス、HQ の宛先
#       （orca_session_id:$ORCA_AGENT_SESSION_ID）で組む
#       作った worktree に .envrc があれば、direnv allow を済ませてから子を起動する（--setup skip では
#       セットアップの中の許可が掛からず、.envrc の環境変数が読み込まれない）。失敗したら子を起動せず止める
#       ハンドオフの frontmatter に worktree:・session:（子の宛先）・surface: を書き足し、チャットの名前を title にする
#       チャットを開けずターミナルへ落ちたときは、SURFACE=terminal と Orca の理由を標準エラーへ出す
#   orca.sh relaunch <ハンドオフ> [--opus]
#       止まった子を、残っている作業ツリーで立ち上げ直す。3 行に、立ち上げ直した旨の 4 行目を足す
#   orca.sh status
#       HQ が返事のたびに流す。子ごとの宛先と状態を出し、変わった宛先をハンドオフへ書き戻す（orca_state.py）
#   orca.sh mark <ハンドオフ> <状態> [<PR 番号>]
#       子のワークスペースのカード（Orca のサイドバー）に、報告の表と同じ状態を出す。状態はコメントに書き、
#       ボードの列（in-progress・in-review）にも振り分ける。完了した子は cleanup でカードごと消すので扱わない。
#       人の番になる状態（人の操作待ち・マージ待ち）では未読の印を付け、ほかでは外す。
#       PR 番号を渡すとカードに PR をつなぐ
#   orca.sh find-hq [<HQ の宛先>]
#       子が HQ を見失ったときに打つ（orca_state.py）
#   orca.sh cleanup <ハンドオフ>
#       frontmatter の worktree: のパスで、未コミットの変更と未 push のコミットが無いことを確かめてから、
#       ワークスペース（worktree・ローカルブランチ・子のセッション）を消し、ハンドオフを .done/ へ移す。
#       子が担当するタスク（ledger.sh の T）は、PR のマージを確かめられたら完了にし、TASK_DONE= を出す。
#       確かめられなければ開いたまま残し、TASK_OPEN= に理由を出す。
#       リモートブランチは、開いている PR が無く、今の先端がマージ済みの PR の head と一致するときだけ消す。
#       消さなかったときは REMOTE_KEPT= で理由を出す（gh が失敗したときも残す）。
#       変更が残っていれば何も消さずに終了 3 で止まる。
#       HQ_CLEANUP_CACHE_DIRS（空白区切り、既定は空）に挙げたフォルダは、読み取り専用のファイルを含むキャッシュ
#       として扱う。消す前に書き込み権限を付け、worktree を消した後にそれだけが残ったら残骸として消す
#       （例: devenv を使うリポジトリなら HQ_CLEANUP_CACHE_DIRS=.devenv）
#
# <ハンドオフ> は保管先（_store.sh）の中のファイル名か、そのパス。
set -euo pipefail

# shellcheck source=_store.sh
. "$(dirname "$0")/_store.sh"

die() { echo "orca.sh: $*" >&2; exit 2; }

orca=${ORCA_CLI_COMMAND:-}
[ -n "$orca" ] || die "ORCA_CLI_COMMAND が空です。Orca の中で打ってください"

main_tree=$(cd "$HQ_STORE/../.." && pwd)

handoff_path() {
  local f=$1
  [ -f "$f" ] || f="$HQ_STORE/$1"
  [ -f "$f" ] || die "ハンドオフが見つかりません: $1"
  printf '%s/%s' "$(cd "$(dirname "$f")" && pwd)" "$(basename "$f")"
}

# frontmatter に key: value を足す。既にあれば書き換える
set_field() {
  local f=$1 k=$2 v=$3 tmp
  tmp=$(mktemp)
  awk -v k="$k" -v v="$v" '
    NR==1 && $0=="---" {print; fm=1; next}
    fm && (index($0, k": ")==1 || $0==k":") {print k": "v; done=1; next}
    fm && $0=="---" {if (!done) print k": "v; print; fm=0; next}
    {print}' "$f" > "$tmp"
  cat "$tmp" > "$f"
  rm -f "$tmp"
}

# 子へ渡す 3 行。4 行目は relaunch のときだけ足す
child_prompt() {
  local title=$1 file=$2 extra=${3:-}
  printf 'セッション名: %s\n%s を最初に読み、その指示に従って着手してください。\nHQ の宛先は %s です。' \
    "$title" "$file" "$(hq_to)"
  [ -z "$extra" ] || printf '\n%s' "$extra"
}

hq_to() { printf 'orca_session_id:%s' "$ORCA_AGENT_SESSION_ID"; }

# 起動の結果（agent launch の JSON）から、宛先と画面の種類を読んでハンドオフへ書く
record_launch() {
  local file=$1 title=$2 launched=$3 kind sid handle detail
  read -r kind sid handle < <(printf '%s' "$launched" | python3 -c '
import json, sys
o = json.load(sys.stdin)["result"]["outcome"]
print(o.get("kind") or "-", o.get("sessionId") or "-", o.get("handle") or "-")') || die "起動の結果を読めません: $launched"
  if [ "$kind" = structured ]; then
    set_field "$file" session "orca_session_id:$sid"
    set_field "$file" surface chat
    echo "SURFACE=chat TO=orca_session_id:$sid"
    # 人は Orca のタブの名前で子を見分ける。S 番号の入った title にする
    "$orca" chat rename --session "$sid" --name "$title" --json > /dev/null \
      || echo "チャットの名前を変えられませんでした。動作には影響しません" >&2
  else
    set_field "$file" session "$handle"
    set_field "$file" surface terminal
    detail=$(printf '%s' "$launched" | python3 -c 'import json,sys; print(json.load(sys.stdin)["result"]["receipt"]["detail"])' 2> /dev/null) || detail="理由を読めません"
    echo "SURFACE=terminal TO=$handle"
    echo "チャットで立ち上がりませんでした（Orca の理由: $detail）。../ORCA.md の「ターミナルで立ち上がったとき」を見てください" >&2
  fi
}

# タスクの一覧に知らせる。失敗しても、済んだ起動や片付けは取り消さない
ledger_note() {
  [[ "${2:-}" =~ ^S[0-9]+$ ]] || return 0
  HQ_STORE=$HQ_STORE "$(dirname "$0")/ledger.sh" "$@" || echo "タスクの一覧を書き換えられませんでした: ledger.sh $*" >&2
}

# 作業ツリーのブランチの PR がマージされて終わっているか。
# 開いている PR があるとき、マージした PR に入っていないコミットがあるとき、確かめられないときは、済んでいないとみなす。
branch_merged() {
  local branch=$1 head=$2 states tip sha
  [ -n "$branch" ] || return 1
  states=$(cd "$main_tree" && gh pr list --head "$branch" --state all --limit 200 \
    --json state,headRefOid --jq '.[] | "\(.state) \(.headRefOid)"' 2> /dev/null) || return 1
  grep -q '^MERGED ' <<< "$states" || return 1
  ! grep -q '^OPEN ' <<< "$states" || return 1
  tip=$(git -C "$main_tree" ls-remote --heads origin "$branch" | cut -f1) || return 1
  # リモートブランチが残っていれば、その先端がマージ済みで、手元の先端もそこに入っていること。
  # マージで消えていれば、マージした PR のどれかに手元の先端が入っていること。
  # 手元の先端を見るのは、同じ名前のブランチの前の PR と取り違えないためである
  while read -r _ sha; do
    [ -z "$tip" ] || [ "$sha" = "$tip" ] || continue
    if [ "$sha" = "$head" ] || git -C "$main_tree" merge-base --is-ancestor "$head" "$sha" 2> /dev/null; then return 0; fi
  done < <(grep '^MERGED ' <<< "$states")
  return 1
}

launch() {
  local file name model=sonnet
  [ $# -ge 2 ] || die "launch <ハンドオフ> <ワークスペース名> [--opus]"
  file=$(handoff_path "$1"); name=$2; shift 2
  while [ $# -gt 0 ]; do
    case "$1" in
      --opus) model=opus; shift ;;
      *) die "launch の引数が読めません: $1" ;;
    esac
  done
  [[ "$name" =~ ^s[0-9]+-[a-z0-9-]+$ ]] || die "ワークスペース名は s<番号>-<スラッグ>（英小文字・数字・-）にしてください（現在: $name）"
  [ -z "$(hq_field "$file" worktree)" ] || die "このハンドオフは起動済みです（worktree: $(hq_field "$file" worktree)）"
  local title
  title=$(hq_field "$file" title)
  [ -n "$title" ] || die "ハンドオフに title がありません"

  git -C "$main_tree" fetch -q origin main
  local out path
  # HQ のワークスペースの子として作る。Orca のサイドバーで HQ の下に並び、子は親から HQ を引き直せる。
  # 子を起動する前に .envrc を許可するため、作成と起動を 2 段に分ける。--agent を付けて作ると、
  # 子は create が返る前から走り、最初の Bash が未許可の環境（.envrc の環境変数が欠ける）で動いてしまう
  out=$("$orca" worktree create --name "$name" --repo "path:$main_tree" \
    --parent-worktree active --base-branch origin/main --setup skip --comment "未着手" --json)
  path=$(printf '%s' "$out" | python3 -c 'import json,sys; print(json.load(sys.stdin)["result"]["worktree"]["path"])') \
    || die "worktree の作成結果を読めません: $out"
  # worktree は作れているので、この後の失敗でもパスは記録する。cleanup で片付けられるようにするため
  set_field "$file" worktree "$path"
  echo "WORKTREE=$path"
  # --setup skip はセットアップのスクリプトを通らず、.envrc が未許可のまま残る。許可は作った直後の 1 回で足りる。
  # 失敗したときは子を起動せずに止まる。許可を済ませてから relaunch で起動できる
  if [ -f "$path/.envrc" ]; then
    command -v direnv > /dev/null || die "direnv が見つかりません。$path の .envrc は未許可で、子は起動していません"
    direnv allow "$path" || die "direnv allow に失敗しました。$path の .envrc は未許可で、子は起動していません"
  fi
  local launched
  launched=$("$orca" agent launch --worktree "path:$path" --agent claude --surface chat \
    --model "$model" --effort high --prompt "$(child_prompt "$title" "$file")" --json) \
    || die "子の起動に失敗しました。worktree は作成済みです: $path"
  echo "MODEL=$model EFFORT=high"
  record_launch "$file" "$title" "$launched"
  ledger_note unlinked "$(hq_field "$file" sid)"
}

relaunch() {
  local file model=sonnet path title
  [ $# -ge 1 ] || die "relaunch <ハンドオフ> [--opus]"
  file=$(handoff_path "$1"); shift
  [ "${1:-}" != --opus ] || model=opus
  path=$(hq_field "$file" worktree)
  [ -n "$path" ] || die "ハンドオフに worktree: がありません。launch で起動してください"
  [ -d "$path" ] || die "作業ツリーがありません: $path。../ORCA.md の「作業ツリーが無いとき」を見てください"
  title=$(hq_field "$file" title)
  local line4="前のセッションが止まったため、同じ作業ツリーで立ち上げ直しています。git status・git log と PR の状態で、途中までの作業を確かめてから続けてください。"
  [ -z "$(git -C "$path" status --short)" ] || line4="$line4 作業ツリーには未コミットの変更が残っています。"
  local launched
  launched=$("$orca" agent launch --worktree "path:$path" --agent claude --surface chat \
    --model "$model" --effort high --prompt "$(child_prompt "$title" "$file" "$line4")" --json) \
    || die "子の起動に失敗しました: $path"
  echo "MODEL=$model EFFORT=high"
  record_launch "$file" "$title" "$launched"
}

mark() {
  local file state pr path column
  [ $# -ge 2 ] || die "mark <ハンドオフ> <状態> [<PR 番号>]"
  file=$(handoff_path "$1"); state=$2; pr=${3:-}
  path=$(hq_field "$file" worktree)
  [ -n "$path" ] || die "ハンドオフに worktree: がありません"
  case "$state" in
    未着手 | 実行中 | PR\ 待ち | 人の操作待ち) column=in-progress ;;
    Ready\ 待ち | レビュー中 | マージ待ち) column=in-review ;;
    *) die "状態は 未着手・実行中・PR 待ち・Ready 待ち・レビュー中・人の操作待ち・マージ待ち のどれかです（現在: $state）" ;;
  esac
  local args=(worktree set --worktree "path:$path" --comment "$(hq_field "$file" sid) $state" --workspace-status "$column")
  case "$state" in 人の操作待ち | マージ待ち) args+=(--unread) ;; *) args+=(--read) ;; esac
  if [ -n "$pr" ]; then
    [[ "$pr" =~ ^[0-9]+$ ]] || die "PR 番号は数字で渡してください（現在: $pr）"
    args+=(--pr "$pr")
  fi
  "$orca" "${args[@]}" --json > /dev/null || die "カードを書き換えられませんでした: $path"
  echo "MARKED=$(basename "$file") $state"
}

cleanup() {
  local file path branch sid merged=unknown
  [ $# -eq 1 ] || die "cleanup <ハンドオフ>"
  file=$(handoff_path "$1")
  path=$(hq_field "$file" worktree)
  [ -n "$path" ] || die "ハンドオフに worktree: がありません"
  if [ -d "$path" ]; then
    branch=$(git -C "$path" branch --show-current)
    # push 済みかは、どのリモートブランチにも含まれないコミットが残っていないかで見る。
    # 上流では判定しない。origin/main から作った worktree は上流が origin/main になり、-u を付けずに
    # push するとそのまま残る。スカッシュマージの後は、上流との比較では必ず未 push に見えるため
    local unpushed
    git -C "$path" fetch -q origin
    unpushed=$(git -C "$path" log --oneline HEAD --not --remotes=origin)
    if [ -n "$(git -C "$path" status --short)" ] || [ -n "$unpushed" ]; then
      echo "未コミットの変更か未 push のコミットが残っています。何も消していません: $path" >&2
      git -C "$path" status --short >&2
      [ -z "$unpushed" ] || echo "$unpushed" >&2
      exit 3
    fi
    # この後でリモートブランチを消すので、先に確かめておく
    if [ -d "$HQ_STORE/tasks" ] && branch_merged "$branch" "$(git -C "$path" rev-parse HEAD)"; then merged=merged; fi
    # キャッシュの中の読み取り専用のファイルは、rm -rf が Permission denied になる
    local cache_dirs="${HQ_CLEANUP_CACHE_DIRS:-}" d
    for d in $cache_dirs; do
      [ ! -d "$path/$d" ] || chmod -R u+w "$path/$d"
    done
    local rm_out
    if ! rm_out=$("$orca" worktree rm --worktree "path:$path" --delete-branch --json 2>&1); then
      # git の worktree・ブランチ・セッションが消えた後にフォルダだけ残って失敗することがある。
      # 中身が HQ_CLEANUP_CACHE_DIRS のフォルダだけなら残骸なので消して続ける。それ以外は止めて知らせる
      # git の失敗を「未登録」と取り違えない。出力は先に変数へ取る（grep -q とのパイプは pipefail で結果が狂う）
      local registered
      registered=$(git -C "$main_tree" worktree list --porcelain) \
        || { echo "git worktree list に失敗しました。$path を確かめてください: $rm_out" >&2; exit 4; }
      local only_cache=0 left
      if [ -d "$path" ] && [ -n "$cache_dirs" ]; then
        only_cache=1
        while IFS= read -r left; do
          [[ " $cache_dirs " == *" $left "* ]] || only_cache=0
        done < <(ls -A "$path")
      fi
      if [ -d "$path" ] && ! grep -Fxq "worktree $path" <<< "$registered" && [ "$only_cache" = 1 ]; then
        chmod -R u+w "$path"
        rm -rf "$path"
      else
        echo "orca worktree rm に失敗しました。$path を確かめてください: $rm_out" >&2
        exit 4
      fi
    fi
    echo "REMOVED=$path"
    if [ -n "$branch" ] && [ -n "$(git -C "$main_tree" ls-remote --heads origin "$branch")" ]; then
      # マージ前に片付けると、push 済みのブランチを消して開いている PR も閉じる。
      # 開いている PR が無く、マージ済みの PR の head が今のリモートの先端と一致するときだけ消す。
      # 先端を見るのは、マージの後に push したコミットを、過去のマージ履歴だけで消さないため。
      # --limit は既定の 30 件では、同じブランチの古い PR を取りこぼすので広げる
      local pr_states remote_tip
      remote_tip=$(git -C "$main_tree" ls-remote --heads origin "$branch" | cut -f1)
      if ! pr_states=$(cd "$main_tree" && gh pr list --head "$branch" --state all --limit 200 \
        --json state,headRefOid --jq '.[] | "\(.state) \(.headRefOid)"' 2>&1); then
        echo "REMOTE_KEPT=$branch (PR の状態を取れませんでした: $pr_states)"
      elif grep -q '^OPEN ' <<< "$pr_states"; then
        echo "REMOTE_KEPT=$branch (開いている PR があります)"
      elif ! grep -Fxq "MERGED $remote_tip" <<< "$pr_states"; then
        echo "REMOTE_KEPT=$branch (リモートの先端が、マージ済みの PR の head と一致しません)"
      else
        # 確かめた後に別の push があっても消さないよう、先端が同じときだけ消す
        if git -C "$main_tree" push -q origin --delete "$branch" --force-with-lease="refs/heads/$branch:$remote_tip"; then
          echo "REMOTE_DELETED=$branch"
        else
          echo "REMOTE_KEPT=$branch (確かめた後に先端が変わったか、削除に失敗しました)"
        fi
      fi
    fi
  else
    echo "worktree は既にありません: $path" >&2
  fi
  sid=$(hq_field "$file" sid)
  mkdir -p "$HQ_STORE/.done"
  mv "$file" "$HQ_STORE/.done/"
  echo "DONE=$(basename "$file")"
  ledger_note end "$sid" "$merged"
}

cmd=${1:-}; shift || true
case "$cmd" in
  launch | relaunch)
    [ -n "${ORCA_AGENT_SESSION_ID:-}" ] || die "ORCA_AGENT_SESSION_ID が空です。HQ は Orca のチャットで動かしてください"
    "$cmd" "$@"
    ;;
  status) exec python3 "$(dirname "$0")/orca_state.py" status "$HQ_STORE" ;;
  find-hq) exec python3 "$(dirname "$0")/orca_state.py" find-hq "$@" ;;
  mark) mark "$@" ;;
  cleanup) cleanup "$@" ;;
  *) die "サブコマンドは launch・relaunch・status・mark・find-hq・cleanup のどれかです" ;;
esac
